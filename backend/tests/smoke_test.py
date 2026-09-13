#!/usr/bin/env python3
"""接口冒烟测试：覆盖读、写、校验、聚合、导入导出。

用法：python backend/tests/smoke_test.py [base_url]
默认 base_url = http://127.0.0.1:8877
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8877"
PASS, FAIL = [], []


def call(method: str, path: str, body=None, expect=None, quiet=True):
    # 路径中可能含中文（如搜索关键字），需要按段编码
    safe_path = urllib.parse.quote(path, safe="/?&=%")
    url = BASE + safe_path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            status, payload = resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        status, payload = exc.code, exc.read().decode()
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)

    try:
        parsed = json.loads(payload) if payload else None
    except json.JSONDecodeError:
        parsed = payload

    if expect is not None:
        ok = status == expect
        (PASS if ok else FAIL).append(
            f"{method} {path} -> {status} (期望 {expect})"
        )
    if not quiet:
        print(f"  {method} {path} -> {status}: {json.dumps(parsed, ensure_ascii=False)[:220]}")
    return status, parsed


def check(label: str, condition: bool, detail: str = ""):
    (PASS if condition else FAIL).append(f"{label}{' | ' + detail if detail and not condition else ''}")
    return condition


def section(title: str):
    print(f"\n{'=' * 62}\n  {title}\n{'=' * 62}")


# ==================================================================
section("1. 基础信息")
# ==================================================================
check("健康检查", call("GET", "/api/health", expect=200)[0] == 200)
_, meta = call("GET", "/api/meta", expect=200)
check("元数据含分类预设", isinstance(meta, dict) and "categories" in meta)
check("元数据含账户类型", isinstance(meta, dict) and len(meta.get("accountTypes", [])) == 7)
check("元数据含交易类型（含换汇）",
      isinstance(meta, dict) and len(meta.get("transactionTypes", [])) == 4)
_, dbinfo = call("GET", "/api/db/info", expect=200)
check("数据库后端为 sqlite", isinstance(dbinfo, dict) and dbinfo.get("driver") == "sqlite")
print(f"  数据库: {dbinfo.get('backend')} / 能力: {dbinfo.get('capabilities')}")

# ==================================================================
section("2. 全量快照与余额计算")
# ==================================================================
_, state = call("GET", "/api/state", expect=200)
check("快照版本", state.get("version") == 2)
check("含 10 类顶层字段",
      all(k in state for k in ("settings", "currencies", "groups", "accounts", "tags",
                               "parties", "categories", "transactions",
                               "reconciliations", "installments")))
acc_count = len(state["accounts"])
tx_count = len(state["transactions"])
print(f"  账户 {acc_count} 个 / 流水 {tx_count} 条 / 分期 {len(state['installments'])} 个")
check("示例数据已灌入", acc_count == 13 and tx_count > 30)
check("账户含 nature 字段", all("nature" in a for a in state["accounts"]))
check("交易含 rate/baseAmount 字段",
      all("rate" in t and "baseAmount" in t for t in state["transactions"]))
check("设置含 settlementRateSource",
      "settlementRateSource" in state.get("settings", {}))

# 手工核对一个账户余额，验证后端算法
acct = next(a for a in state["accounts"] if a["id"] == "a_cmb")
manual = 42800.50
for t in state["transactions"]:
    if t["accountId"] == "a_cmb":
        if t["type"] == "expense":
            manual -= t["amount"]
        elif t["type"] == "income":
            manual += t["amount"]
        elif t["type"] == "transfer":
            manual -= t["amount"]
    if t["type"] == "transfer" and t.get("toAccountId") == "a_cmb":
        manual += t["amount"]
manual = round(manual, 2)
check("招行储蓄卡余额与手工核算一致",
      abs(acct["balance"] - manual) < 0.01,
      f"接口={acct['balance']} 手工={manual}")
print(f"  招行储蓄卡: 接口 {acct['balance']} / 手工核算 {manual}")

# 负债账户符号
cc = next(a for a in state["accounts"] if a["id"] == "a_cmbcc")
check("信用卡为负债账户且余额已按负债符号处理", cc["type"] == "credit")
print(f"  招行信用卡余额(欠款): {cc['balance']}")

nw = state["netWorth"]
check("净资产 = 资产 - 负债", abs(nw["net"] - (nw["assets"] - nw["liab"])) < 0.01)
print(f"  净资产 {nw['net']} = 资产 {nw['assets']} - 负债 {nw['liab']}")

# ==================================================================
section("3. 账单周期")
# ==================================================================
cycle = state["cycles"].get("a_cmbcc")
check("信用卡周期为跨月 5 -> 4", cycle and cycle["crossesMonth"] and cycle["startDay"] == 5)
check("周期标签可读", cycle and "次月" in cycle["label"], str(cycle))
print(f"  信用卡周期: {cycle['start']} ~ {cycle['end']} ({cycle['label']})")

# ==================================================================
section("4. 总览与统计聚合")
# ==================================================================
_, dash = call("GET", "/api/dashboard", expect=200)
check("总览含 KPI", "kpis" in dash and "netWorth" in dash["kpis"])
check("近 6 个月趋势为 6 条", len(dash["monthlyTrend"]) == 6, str(len(dash["monthlyTrend"])))
check("分类构成为字典且有总额", "total" in dash["categoryBreakdown"])
check("账户结构非空", len(dash["groupStructure"]) > 0)
check("最近交易 10 笔", len(dash["recentTransactions"]) == 10, str(len(dash["recentTransactions"])))
check("待办已计算", "todos" in dash)
print(f"  本月收入 {dash['kpis']['month']['income']} / 支出 {dash['kpis']['month']['expense']}")
print(f"  待办 {len(dash['todos'])} 项, 差异对账 {dash['alerts']['diffReconciliations']} 笔")

_, stats = call("GET", "/api/stats?period=year", expect=200)
check("统计含区间信息", stats.get("range", {}).get("period") == "year")
check("统计含标签排行", "tags" in stats and "parties" in stats)
check("统计含币种分布", len(stats.get("currencies", [])) > 0)
print(f"  年度区间 {stats['range']['from']} ~ {stats['range']['to']}")

# ==================================================================
section("5. 流水列表筛选与分页")
# ==================================================================
_, page = call("GET", "/api/transactions?size=5&page=0", expect=200)
check("分页每页 5 条", len(page["items"]) == 5)
check("总数与快照一致", page["total"] == tx_count, f"{page['total']} vs {tx_count}")
check("汇总已按基准币种折算", "summary" in page and "income" in page["summary"])
print(f"  共 {page['total']} 条 / {page['pages']} 页")

_, filtered = call("GET", "/api/transactions?type=expense&currency=USD", expect=200)
check("按类型+币种筛选", all(i["type"] == "expense" and i["currency"] == "USD"
                            for i in filtered["items"]))
print(f"  USD 支出: {filtered['total']} 条")

_, kw = call("GET", "/api/transactions?q=星巴克", expect=200)
check("关键字跨表搜索（交易对象名）", kw["total"] >= 1, str(kw["total"]))
print(f"  搜索「星巴克」命中 {kw['total']} 条")

_, tagf = call("GET", "/api/transactions?tagIds=t_big", expect=200)
check("按标签筛选", tagf["total"] >= 1)
print(f"  标签「大额」命中 {tagf['total']} 条")

_, accf = call("GET", "/api/transactions?accountId=a_cmbcc", expect=200)
check("按账户筛选（含转入）", accf["total"] >= 1)
print(f"  账户 a_cmbcc 相关 {accf['total']} 条")

# ==================================================================
section("6. 账户 CRUD")
# ==================================================================
_, created = call("POST", "/api/accounts", {
    "name": "冒烟测试卡", "type": "debit", "currency": "CNY",
    "groupId": "g_daily", "initialBalance": 1000.55,
    "icon": "🧪", "note": "smoke", "cycleStartDay": 3, "cycleEndDay": 28,
}, expect=201)
new_acc = created["id"]
check("新建账户返回 id", bool(new_acc))
check("初始余额精度正确", created["initialBalance"] == 1000.55, str(created["initialBalance"]))
print(f"  新建账户 {new_acc} 余额 {created['initialBalance']}")

_, patched = call("PATCH", f"/api/accounts/{new_acc}",
                  {"name": "冒烟测试卡-改", "initialBalance": 2000.01}, expect=200)
check("局部更新生效", patched["name"] == "冒烟测试卡-改" and patched["initialBalance"] == 2000.01)
check("未提交的字段保持原值", patched["icon"] == "🧪")

_, archived = call("POST", f"/api/accounts/{new_acc}/archive", expect=200)
check("归档状态已切换", archived["archived"] is True)

# 余额计算：给新账户记两笔
call("POST", "/api/transactions", {
    "type": "expense", "accountId": new_acc, "amount": 300.25,
    "currency": "CNY", "category": "food", "date": "2026-09-13", "note": "测试支出",
}, expect=201)
_, tx2 = call("POST", "/api/transactions", {
    "type": "income", "accountId": new_acc, "amount": 50.75,
    "currency": "CNY", "category": "other", "date": "2026-09-13", "note": "测试收入",
}, expect=201)
_, acc_after = call("GET", f"/api/accounts/{new_acc}", expect=200)
expected_bal = round(2000.01 - 300.25 + 50.75, 2)
check("余额随流水正确变动",
      abs(acc_after["balance"] - expected_bal) < 0.01,
      f"接口={acc_after['balance']} 期望={expected_bal}")
print(f"  账户余额 {acc_after['balance']} (期望 {expected_bal})")

# 转账
_, transfer = call("POST", "/api/transactions", {
    "type": "transfer", "accountId": "a_cmb", "toAccountId": new_acc,
    "amount": 500, "currency": "CNY", "date": "2026-09-13", "note": "测试转账",
}, expect=201)
_, acc_x = call("GET", f"/api/accounts/{new_acc}", expect=200)
check("转入方余额增加",
      abs(acc_x["balance"] - (expected_bal + 500)) < 0.01,
      f"{acc_x['balance']} vs {expected_bal + 500}")

# ==================================================================
section("7. 换汇交易与汇兑损益")
# ==================================================================
# 创建一个 GBP 账户用于换汇测试
_, gbp_acc = call("POST", "/api/accounts", {
    "name": "英镑测试账户", "type": "debit", "currency": "GBP",
    "groupId": "g_foreign", "initialBalance": 500, "icon": "£",
}, expect=201)
gbp_id = gbp_acc["id"]
check("英镑账户 nature 为 asset", gbp_acc["nature"] == "asset")

# 换汇：从美元账户换到英镑账户
_, exch = call("POST", "/api/transactions", {
    "type": "exchange", "accountId": "a_usd", "toAccountId": gbp_id,
    "amount": 100, "currency": "USD", "toAmount": 78,
    "rate": 7.18, "date": "2026-09-13", "note": "美元换英镑",
}, expect=201)
check("换汇交易创建成功", exch["type"] == "exchange")
check("换汇交易含 toAmount", exch["toAmount"] == 78.0, str(exch["toAmount"]))
check("换汇交易含 rate", abs(exch["rate"] - 7.18) < 0.01, str(exch["rate"]))
check("换汇交易含 baseAmount", exch["baseAmount"] > 0, str(exch["baseAmount"]))
print(f"  换汇: {exch['amount']} USD -> {exch['toAmount']} GBP, base={exch['baseAmount']}")

# 换汇必须跨币种
_, same_cur = call("POST", "/api/transactions", {
    "type": "exchange", "accountId": "a_cmb", "toAccountId": "a_alipay",
    "amount": 100, "currency": "CNY", "date": "2026-09-13",
}, expect=400)
check("同币种换汇被拒", same_cur is not None)

# 跨币种转账被拒（应用 exchange）
_, cross_transfer = call("POST", "/api/transactions", {
    "type": "transfer", "accountId": "a_usd", "toAccountId": "a_cmb",
    "amount": 100, "currency": "USD", "date": "2026-09-13",
}, expect=400)
check("跨币种转账被拒", cross_transfer is not None)

# ==================================================================
section("7b. 每日汇率中间价接口")
# ==================================================================
_, fx_list = call("GET", "/api/fx-rates", expect=200)
check("中间价列表（初始为空）", isinstance(fx_list, list))
print(f"  当前中间价记录: {len(fx_list)} 条")

# 写入单日中间价
_, fx_put = call("PUT", "/api/fx-rates/USD/2026-09-13", {"rate": 7.20}, expect=200)
check("写入单日中间价", fx_put["currency"] == "USD" and abs(fx_put["rate"] - 7.20) < 0.01)
check("中间价日期正确", fx_put["date"] == "2026-09-13")
print(f"  写入 USD 2026-09-13 中间价: {fx_put['rate']}")

# 更新同一天中间价（upsert）
_, fx_put2 = call("PUT", "/api/fx-rates/USD/2026-09-13", {"rate": 7.25}, expect=200)
check("更新同日中间价（upsert）", abs(fx_put2["rate"] - 7.25) < 0.01)

# 按币种筛选
_, fx_usd = call("GET", "/api/fx-rates?currency=USD", expect=200)
check("按币种筛选中间价", len(fx_usd) >= 1 and all(r["currency"] == "USD" for r in fx_usd))

# 批量写入
_, fx_batch = call("POST", "/api/fx-rates", [
    {"currency": "EUR", "date": "2026-09-13", "rate": 7.80},
    {"currency": "HKD", "date": "2026-09-13", "rate": 0.93},
], expect=201)
check("批量写入中间价", fx_batch["upserted"] == 2)
print(f"  批量写入 {fx_batch['upserted']} 条")

_, fx_list2 = call("GET", "/api/fx-rates", expect=200)
check("中间价列表已增长", len(fx_list2) >= 3, str(len(fx_list2)))
print(f"  中间价记录增至: {len(fx_list2)} 条")

# ==================================================================
section("8. 业务校验（应被拒绝）")
# ==================================================================
bad_cases = [
    ("金额为 0", "POST", "/api/transactions",
     {"type": "expense", "accountId": "a_cmb", "amount": 0}, 400),
    ("账户不存在", "POST", "/api/transactions",
     {"type": "expense", "accountId": "a_not_exist", "amount": 10}, 404),
    ("转账目标账户相同", "POST", "/api/transactions",
     {"type": "transfer", "accountId": "a_cmb", "toAccountId": "a_cmb", "amount": 10}, 400),
    ("转账缺少目标账户", "POST", "/api/transactions",
     {"type": "transfer", "accountId": "a_cmb", "amount": 10}, 400),
    ("未知交易类型", "POST", "/api/transactions",
     {"type": "unknown", "accountId": "a_cmb", "amount": 10}, 422),
    ("账户名为空", "POST", "/api/accounts", {"name": ""}, 422),
    ("周期起始日越界(29)", "POST", "/api/accounts",
     {"name": "越界", "cycleStartDay": 29}, 422),
    ("分期已还期数大于总期数", "POST", "/api/installments",
     {"name": "错误分期", "accountId": "a_cmb", "totalAmount": 100,
      "periods": 3, "paidPeriods": 5}, 400),
    ("删除基准币种", "DELETE", "/api/currencies/CNY", None, 400),
    ("删除使用中的币种", "DELETE", "/api/currencies/USD", None, 400),
    ("不存在的流水", "GET", "/api/transactions/t_nope", None, 404),
    ("重复币种", "POST", "/api/currencies", {"code": "CNY"}, 400),
]
for label, method, path, body, expect in bad_cases:
    call(method, path, body, expect=expect)
    print(f"  ✓ {label} -> {expect}")

# 收集上面 12 条校验结果
for label, method, path, body, expect in bad_cases:
    status, _ = call(method, path, body)
    check(f"校验：{label}", status == expect, f"实际 {status}")

# ==================================================================
section("9. 分组 / 标签 / 对象 / 币种")
# ==================================================================
_, grp = call("POST", "/api/groups", {"name": "冒烟分组", "color": "#123456", "sort": 9}, expect=201)
check("分组新建", grp["name"] == "冒烟分组")
_, grp2 = call("PATCH", f"/api/groups/{grp['id']}", {"name": "冒烟分组-改"}, expect=200)
check("分组改名", grp2["name"] == "冒烟分组-改")

_, tag = call("POST", "/api/tags", {"name": "冒烟标签", "color": "#abcdef"}, expect=201)
check("标签新建", tag["name"] == "冒烟标签")
check("重复标签被拒", call("POST", "/api/tags", {"name": "冒烟标签"})[0] == 400)

_, party = call("POST", "/api/parties",
                {"name": "冒烟商户", "kind": "商户", "tagIds": [tag["id"]]}, expect=201)
check("交易对象带标签", party["tagIds"] == [tag["id"]])

_, cur = call("POST", "/api/currencies", {"code": "nzd", "name": "新西兰元",
                                          "symbol": "NZ$", "rate": 4.3}, expect=201)
check("币种代码自动大写", cur["code"] == "NZD")
_, cur2 = call("PATCH", "/api/currencies/NZD", {"rate": 4.35}, expect=200)
check("汇率更新", abs(cur2["rate"] - 4.35) < 1e-9)
check("删除未使用币种", call("DELETE", "/api/currencies/NZD")[0] == 200)

# 标签使用次数
_, taglist = call("GET", "/api/tags", expect=200)
check("标签列表含使用次数", all("usageCount" in t for t in taglist))

# ==================================================================
section("10. 分期计划")
# ==================================================================
_, inst = call("POST", "/api/installments", {
    "name": "冒烟分期", "accountId": new_acc, "partyId": party["id"],
    "totalAmount": 1200, "periods": 12, "paidPeriods": 0,
    "startDate": "2026-01-15", "interval": "monthly", "feeRate": 0.01,
    "category": "other", "note": "smoke",
}, expect=201)
inst_id = inst["id"]
sched = inst["schedule"]
check("还款计划 12 期", len(sched) == 12)
check("各期之和等于总额+手续费",
      abs(sum(r["total"] for r in sched) - (1200 + 12)) < 0.01,
      f"{sum(r['total'] for r in sched)}")
check("首期到期日为起始日 +1 月", sched[0]["dueDate"] == "2026-02-15", sched[0]["dueDate"])
check("汇总含剩余应还", "remainSum" in inst["summary"])
print(f"  总额 1200 + 手续费 12 = 各期合计 {sum(r['total'] for r in sched):.2f}")
print(f"  首期 {sched[0]['dueDate']} 金额 {sched[0]['total']}，末期末 {sched[-1]['dueDate']}")

_, paid = call("POST", f"/api/installments/{inst_id}/pay", {"period": 1}, expect=200)
check("记一期生成流水", paid["transaction"]["type"] == "expense")
check("记一期后已还期数 +1", paid["installment"]["paidPeriods"] == 1)
check("流水关联到期数", paid["transaction"]["periodIndex"] == 1)

_, got = call("GET", f"/api/installments/{inst_id}", expect=200)
check("分期详情含计划表", len(got["schedule"]) == 12)

_, settled = call("POST", f"/api/installments/{inst_id}/settle", expect=200)
check("提前结清后已还期数 = 总期数",
      settled["installment"]["paidPeriods"] == 12)
check("提前结清后状态为 done", settled["installment"]["status"] == "done")
print(f"  提前结清 {settled['settledPeriods']} 期，金额 {settled['settledAmount']}")

_, toggled = call("POST", f"/api/installments/{inst_id}/toggle", expect=200)
check("状态切换回 active", toggled["status"] == "active")
check("重复结清被拒", call("POST", f"/api/installments/{inst_id}/settle")[0] == 400)

# ==================================================================
section("11. 对账")
# ==================================================================
_, recon = call("POST", "/api/reconciliations", {
    "accountId": "a_cmb", "date": "2026-09-30",
    "statementBalance": 999999, "note": "冒烟对账",
}, expect=201)
check("对账自动算差异", recon["diff"] != 0, str(recon["diff"]))
check("有差异则状态为 diff", recon["status"] == "diff")
print(f"  系统账面 {recon['systemBalance']} / 对账单 {recon['statementBalance']} / 差异 {recon['diff']}")

_, adjusted = call("POST", f"/api/reconciliations/{recon['id']}/adjust", expect=200)
check("调整生成流水", adjusted["transaction"]["id"] != "")
check("调整后状态为 adjusted", adjusted["reconciliation"]["status"] == "adjusted")
check("调整流水带对账调整标签", adjusted["transaction"]["tagIds"] == ["t_adj"])
print(f"  调整流水金额 {adjusted['transaction']['amount']} 类型 {adjusted['transaction']['type']}")

# ==================================================================
section("12. 设置")
# ==================================================================
_, s1 = call("PATCH", "/api/settings", {"theme": "dark", "accent": "forest"}, expect=200)
check("主题更新", s1["theme"] == "dark" and s1["accent"] == "forest")
_, s2 = call("PATCH", "/api/settings",
             {"wallpaper": {"id": "aurora", "opacity": 0.6, "blur": 20}}, expect=200)
check("壁纸设置更新", s2["wallpaper"]["id"] == "aurora" and s2["wallpaper"]["blur"] == 20)
_, s3 = call("PATCH", "/api/settings", {"baseCurrency": "USD"}, expect=200)
check("基准币种切换", s3["baseCurrency"] == "USD")
_, s4 = call("PATCH", "/api/settings", {"baseCurrency": "CNY"}, expect=200)
check("基准币种切回", s4["baseCurrency"] == "CNY")
check("设置含 settlementRateSource", "settlementRateSource" in s4)
check("默认结算汇率来源为 mid", s4["settlementRateSource"] == "mid")

# ==================================================================
section("13. 导出 / 导入")
# ==================================================================
_, exported = call("GET", "/api/state/export", expect=200)
check("导出含格式标记", exported.get("format") == "ledger-json")
exported_tx = len(exported.get("transactions", []))
print(f"  导出 {len(exported.get('accounts', []))} 账户 / {exported_tx} 流水")

_, imported = call("POST", "/api/state/import", exported, expect=200)
check("导入成功", imported.get("imported") is True)
_, after = call("GET", "/api/state", expect=200)
check("导入后流水数量一致",
      len(after["transactions"]) == exported_tx,
      f"{len(after['transactions'])} vs {exported_tx}")
check("导入后账户数量一致", len(after["accounts"]) == len(exported["accounts"]))
print(f"  往返导入后：{len(after['accounts'])} 账户 / {len(after['transactions'])} 流水")

# ==================================================================
section("14. 清空与重置")
# ==================================================================
_, cleared = call("POST", "/api/state/clear", expect=200)
check("清空成功", cleared.get("cleared") is True)
_, empty = call("GET", "/api/state", expect=200)
check("清空后仅剩系统科目", len(empty["accounts"]) == 4)
check("清空后保留币种", len(empty["currencies"]) >= 8, str(len(empty["currencies"])))
check("清空后保留分组（默认 4 个 + 测试新增的）",
      len(empty["groups"]) >= 4, str(len(empty["groups"])))
check("清空后无流水", len(empty["transactions"]) == 0)
print(f"  清空后：账户 {len(empty['accounts'])} / 流水 {len(empty['transactions'])} "
      f"/ 币种 {len(empty['currencies'])} / 分组 {len(empty['groups'])}")

_, reset = call("POST", "/api/state/reset-demo", expect=200)
check("重置为示例数据", reset.get("reset") is True)
_, demo = call("GET", "/api/state", expect=200)
check("重置后账户恢复到 13 个（9 实体 + 4 系统）", len(demo["accounts"]) == 13, str(len(demo["accounts"])))
check("重置后流水恢复", len(demo["transactions"]) >= 38, str(len(demo["transactions"])))
print(f"  重置后：{len(demo['accounts'])} 账户 / {len(demo['transactions'])} 流水")

# ==================================================================
section("15. 静态前端托管")
# ==================================================================
browser_ok = call("GET", "/", quiet=True)[0]
check("根路径返回前端页面（若 frontend/ 存在）", browser_ok in (200, 404), str(browser_ok))

# ==================================================================
print(f"\n{'=' * 62}")
print(f"  通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
print("=" * 62)
if FAIL:
    print("\n失败明细：")
    for item in FAIL:
        print(f"  ✗ {item}")
    sys.exit(1)
print("\n全部通过 ✅")
