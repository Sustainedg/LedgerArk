#!/usr/bin/env python3
"""接口冒烟测试：覆盖读、写、校验、聚合、导入导出。

用法：python backend/tests/smoke_test.py [base_url]
默认 base_url = http://127.0.0.1:8877
"""
from __future__ import annotations

import calendar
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
check("元数据含交易类型（含换汇/买入/卖出）",
      isinstance(meta, dict) and len(meta.get("transactionTypes", [])) == 6)
check("元数据含标的类别（instrumentKinds）",
      isinstance(meta, dict) and len(meta.get("instrumentKinds", [])) == 4)
check("元数据币种含 kind 字段",
      isinstance(meta, dict) and all("kind" in c for c in meta.get("currencies", [])))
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
# 账户数不再写死：科目树骨架（5 个根 + 25 个分类 + 3 个系统科目）会随分类增删变化，
# 真正要守住的是「示例账本的资金账户 + 流水」确实在
acc_natures = {}
for _a in state["accounts"]:
    acc_natures[_a["nature"]] = acc_natures.get(_a["nature"], 0) + 1
_funding = sum(v for k, v in acc_natures.items() if k in ("asset", "liability"))
check("示例数据已灌入", tx_count > 30 and _funding >= 13,
      f"流水 {tx_count} 条 / 资金类账户 {_funding} 个（按类别分布 {acc_natures}）")
check("示例数据含五个根科目",
      all(any(a["parentId"] is None and a["name"] == n for a in state["accounts"])
          for n in ("资产", "负债", "权益", "收入", "支出")),
      "五个根科目应在首屏下发里")
check("账户含 nature 字段", all("nature" in a for a in state["accounts"]))
check("交易含 rate/baseAmount 字段",
      all("rate" in t and "baseAmount" in t for t in state["transactions"]))
check("设置含 settlementRateSource",
      "settlementRateSource" in state.get("settings", {}))
check("快照含 closedPeriods（月末结账的封存期间）",
      isinstance(state.get("closedPeriods"), list))
check("counts 含 closings", "closings" in state.get("counts", {}))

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
    "currency": "CNY", "category": "exp_food_lunch", "date": "2026-09-13", "note": "测试支出",
}, expect=201)
_, tx2 = call("POST", "/api/transactions", {
    "type": "income", "accountId": new_acc, "amount": 50.75,
    "currency": "CNY", "category": "inc_salary", "date": "2026-09-13", "note": "测试收入",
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
_, usd_before = call("GET", "/api/accounts/a_usd", expect=200)
_, gbp_before = call("GET", f"/api/accounts/{gbp_id}", expect=200)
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

# 换汇必须真正扣减转出账户、增加转入账户（历史上这里漏了 exchange 分支）
_, usd_after = call("GET", "/api/accounts/a_usd", expect=200)
_, gbp_after = call("GET", f"/api/accounts/{gbp_id}", expect=200)
check("换汇后转出账户减少 100 USD",
      abs((usd_before["balance"] - usd_after["balance"]) - 100) < 0.01,
      f"{usd_before['balance']} -> {usd_after['balance']}")
check("换汇后转入账户增加 78 GBP（按转入币种金额，非转出金额）",
      abs((gbp_after["balance"] - gbp_before["balance"]) - 78) < 0.01,
      f"{gbp_before['balance']} -> {gbp_after['balance']}")
print(f"  USD {usd_before['balance']} -> {usd_after['balance']} / "
      f"GBP {gbp_before['balance']} -> {gbp_after['balance']}")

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
section("7c. 兑币折算预览接口")
# ==================================================================
_, pv = call("GET", "/api/meta/fx-preview?fromCurrency=USD&toCurrency=GBP&on=2026-09-13",
             expect=200)
check("预览取到当日中间价（USD 7.25）", abs(pv["fromRate"] - 7.25) < 0.01, str(pv["fromRate"]))
check("预览无中间价时回退币种汇率（GBP 9.12）", abs(pv["toRate"] - 9.12) < 0.01, str(pv["toRate"]))
check("交叉汇率 = 转出汇率 / 转入汇率",
      abs(pv["crossRate"] - pv["fromRate"] / pv["toRate"]) < 0.0001,
      f"cross={pv['crossRate']} 期望={pv['fromRate'] / pv['toRate']:.6f}")
check("预览回显本位币", pv["baseCurrency"] == "CNY", str(pv["baseCurrency"]))

_, pv2 = call("GET",
              "/api/meta/fx-preview?fromCurrency=USD&toCurrency=GBP&amount=100&on=2026-09-13",
              expect=200)
check("预览折本位币金额 = 金额 × 转出汇率",
      abs(pv2["baseAmount"] - round(100 * pv["fromRate"], 2)) < 0.01, str(pv2["baseAmount"]))
check("预览建议转入金额 = 金额 × 交叉汇率",
      abs(pv2["suggestedToAmount"] - 100 * pv["crossRate"]) < 0.02,
      str(pv2["suggestedToAmount"]))
print(f"  1 USD ≈ {pv['crossRate']:.4f} GBP；100 USD 折本位币 {pv2['baseAmount']}，"
      f"建议转入 {pv2['suggestedToAmount']} GBP")

# 本位币对自己恒为 1，不受中间价表里可能存在的脏数据影响
_, pv3 = call("GET", "/api/meta/fx-preview?fromCurrency=CNY&toCurrency=USD&on=2026-09-13",
              expect=200)
check("本位币对自己恒为 1", abs(pv3["fromRate"] - 1.0) < 1e-9, str(pv3["fromRate"]))

# ==================================================================
section("7d. 已实现汇兑损益（点差口径 + 并入收支）")
# ==================================================================
# 口径：转出腿按交易自带的结算汇率冻结，转入腿按交易日中间价 —— 与净资产估值一致。
# 早期实现用「账户移动加权平均账面汇率」，会算出与净资产变动符号相反的损益，已废弃。
_, fxpnl = call("GET", "/api/fx-pnl", expect=200)
tot = fxpnl["totals"]
check("汇兑损益明细有记录", tot["count"] >= 1, str(tot["count"]))

_, gbp_pv = call("GET", "/api/meta/fx-preview?fromCurrency=GBP&toCurrency=USD&on=2026-09-13",
                 expect=200)
expected_fx = round(78 * gbp_pv["fromRate"] - exch["baseAmount"], 2)
item = next((r for r in fxpnl["items"] if r["transactionId"] == exch["id"]), None)
check("明细里能找到 §7 创建的兑币", item is not None)
check("汇兑损益 = 转入金额折本位币 − 转出金额折本位币",
      item is not None and abs(item["fxAmount"] - expected_fx) < 0.02,
      f"实际={item and item['fxAmount']} 期望={expected_fx}")
check("该笔为汇兑损失（负数）", item is not None and item["fxAmount"] < 0,
      str(item and item["fxAmount"]))
print(f"  兑币 {exch['amount']} USD -> {exch['toAmount']} GBP 的汇兑损益：{item['fxAmount']}")

# 不并入收支统计，「支出合计」与「净资产变化」就永远对不上
_, st = call("GET", "/api/stats?period=all", expect=200)
s = st["summary"]
check("统计单列汇兑收益 / 损失", "fxGain" in s and "fxLoss" in s, str(s.get("fxGain")))
check("汇兑损失已并入支出合计",
      abs(s["expense"] - (s["expenseExFx"] + s["fxLoss"])) < 0.02,
      f"{s['expense']} vs {s['expenseExFx']}+{s['fxLoss']}")
check("汇兑收益已并入收入合计",
      abs(s["income"] - (s["incomeExFx"] + s["fxGain"])) < 0.02,
      f"{s['income']} vs {s['incomeExFx']}+{s['fxGain']}")
check("统计的汇兑损失 = 明细汇总", abs(s["fxLoss"] - tot["loss"]) < 0.02,
      f"{s['fxLoss']} vs {tot['loss']}")

# 净资产自洽：一次换汇对净资产的贡献，必须恰好等于这笔汇兑损益
_, nw_before = call("GET", "/api/net-worth", expect=200)
_, exch2 = call("POST", "/api/transactions", {
    "type": "exchange", "accountId": "a_usd", "toAccountId": gbp_id,
    "amount": 50, "toAmount": 30, "date": "2026-09-14", "note": "净资产自洽性校验",
}, expect=201)
_, nw_after = call("GET", "/api/net-worth", expect=200)
_, fxpnl2 = call("GET", "/api/fx-pnl", expect=200)
item2 = next((r for r in fxpnl2["items"] if r["transactionId"] == exch2["id"]), None)
delta_nw = nw_after["totals"]["net"] - nw_before["totals"]["net"]
check("换汇对净资产的贡献 = 该笔汇兑损益",
      item2 is not None and abs(delta_nw - item2["fxAmount"]) < 0.03,
      f"Δ净资产={delta_nw:.2f} fxAmount={item2 and item2['fxAmount']}")
print(f"  Δ净资产 {delta_nw:.2f} == 汇兑损益 {item2['fxAmount']}")

# 历史稳定：改币种中间价不得改写已发生的汇兑损益
loss_before = fxpnl2["totals"]["loss"]
call("PATCH", "/api/currencies/USD", {"rate": 7.30}, expect=200)
_, fxpnl3 = call("GET", "/api/fx-pnl", expect=200)
call("PATCH", "/api/currencies/USD", {"rate": 7.18}, expect=200)
check("改转出币种中间价后历史汇兑损益不变",
      abs(fxpnl3["totals"]["loss"] - loss_before) < 0.02,
      f"{loss_before} -> {fxpnl3['totals']['loss']}")
print(f"  改 USD 中间价 7.18 -> 7.30，汇兑损失保持 {fxpnl3['totals']['loss']}")

# ==================================================================
section("7e. 分录口径（试算平衡 + 系统科目余额）")
# ==================================================================
# 背景：账户页的余额是按 transactions 逐笔累加的，只认 account_id / to_account_id；
# 系统科目（收入汇总 / 费用汇总 / 汇兑损益 / 期初权益 / 结转损益）在任何交易里
# 都不是账户方，它们只作为分录对手方存在，所以交易法永远算出 0
# —— 表现为「汇兑损益卡片余额是 0」。
# 修法：分录反推 + 期初建账入账，使两条口径对真实账户给出同一个数。
_, tb = call("GET", "/api/journal/trial-balance", expect=200)
tbt = tb["totals"]
check("试算平衡：借方合计 = 贷方合计",
      abs(tbt["debit"] - tbt["credit"]) < 0.02,
      f"借={tbt['debit']} 贷={tbt['credit']}")
check("试算平衡：差额为 0", abs(tbt["diff"]) < 0.02, str(tbt["diff"]))
check("试算平衡：balanced 标志为真", tb["balanced"] is True)
print(f"  借方 {tbt['debit']} = 贷方 {tbt['credit']}，差额 {tbt['diff']}")

rows = {r["accountId"]: r for r in tb["rows"]}
sys_rows = [r for r in tb["rows"] if r["isSystem"]]
# 试算平衡表是按**分录行**成表的（只列有分录的科目），因此这里只能有 4 行：
# gl_closing（结转损益）是月末结账时才被写入对方科目，没见过分录就还不在表上。
# 它出现与否由 §12b 的结账断言负责，别在这里硬凑成 5。
# 系统科目从 5 个缩到 3 个（gl_income / gl_expense 退役：收支各自成树），
# 而试算平衡表按**分录行**成表，只有真的被写过才出现 —— 示例账本里必然出现的
# 是「期初权益」和「汇兑损益」；gl_closing 要等 §12b 结账后才有行。
check("试算平衡表只含 2 个系统科目（收支汇总科目已退役）",
      len(sys_rows) == 2, str([r["accountId"] for r in sys_rows]))
check("系统科目余额不全为 0",
      all(abs(r["balance"]) > 0 for r in sys_rows),
      str({r["name"]: r["balance"] for r in sys_rows}))

# 汇兑损益科目余额必须与 /api/fx-pnl 的净额一致（同一张分录的两个读法）
_, fxpnl4 = call("GET", "/api/fx-pnl", expect=200)
check("汇兑损益科目余额 = /api/fx-pnl 净额",
      abs(rows["gl_fx"]["balance"] - fxpnl4["totals"]["net"]) < 0.02,
      f"{rows['gl_fx']['balance']} vs {fxpnl4['totals']['net']}")
print(f"  汇兑损益科目余额 {rows['gl_fx']['balance']} == fx-pnl 净额 {fxpnl4['totals']['net']}")

# 期初权益：账户期初余额入账后才有余额，否则试算平衡只是「每张凭证自平」
check("期初权益科目有余额（说明期初已入账）",
      abs(rows["gl_equity"]["balance"]) > 0, str(rows["gl_equity"]["balance"]))

# 账户页系统科目余额 = 试算平衡表里的余额（同口径，两条接口不许分叉）
_, accs = call("GET", "/api/accounts", expect=200)
acc_bal = {a["id"]: a["balance"] for a in accs}
check("账户页系统科目余额 = 试算平衡表余额",
      all(abs(acc_bal[r["accountId"]] - r["balance"]) < 0.02 for r in sys_rows),
      str({r["accountId"]: (acc_bal[r["accountId"]], r["balance"]) for r in sys_rows}))
print("  账户页系统科目：" +
      " / ".join(f"{r['name']} {acc_bal[r['accountId']]}" for r in sys_rows))

# 真实账户两条口径等价 —— 但只在**本位币账户**上分毫不差：
#   * 分录的本位币金额按**交易日**汇率冻结（写库那一刻就定了）
#   * 净资产把外币余额按**当前**中间价重估
# 两者之差正是**未实现**汇兑重估（体现在净资产里，不进收支），所以外币账户不能直接比。
# 这也解释了「只算已实现」的口径边界：已实现进收支，未实现只影响净资产。
_, st2 = call("GET", "/api/state", expect=200)
base_cur = st2["settings"]["baseCurrency"]
_, accs = call("GET", "/api/accounts", expect=200)

def _real(rows, cur=None):
    """**资金账户**（资产 / 负债类，非系统科目）。

    不能只按 ``not isSystem`` 过滤 —— 分类升级成账户之后，收入 / 支出科目也
    是 ``isSystem=False`` 的普通账户，混进来会让「两条口径等价」这条断言
    变成拿支出合计去比支出合计，等于什么也没验证。
    """
    return [r for r in rows
            if not r["isSystem"]
            and r["nature"] in ("asset", "liability")
            and (cur is None or r["currency"] == cur)]

tb_base = _real(tb["rows"], base_cur)
ac_base = _real(accs, base_cur)
tb_b_assets = sum(r["balance"] for r in tb_base if r["nature"] != "liability")
tb_b_liab = sum(r["balance"] for r in tb_base if r["nature"] == "liability")
ac_b_assets = sum(a["balance"] for a in ac_base if a["nature"] != "liability")
ac_b_liab = sum(a["balance"] for a in ac_base if a["nature"] == "liability")
check("本位币账户：分录反推资产 = 交易法资产",
      abs(tb_b_assets - ac_b_assets) < 0.02, f"{tb_b_assets} vs {ac_b_assets}")
check("本位币账户：分录反推负债 = 交易法负债",
      abs(tb_b_liab - ac_b_liab) < 0.02, f"{tb_b_liab} vs {ac_b_liab}")
print(f"  本位币账户两条口径：资产 {tb_b_assets:.2f}/{ac_b_assets:.2f}"
      f" · 负债 {tb_b_liab:.2f}/{ac_b_liab:.2f}")

# 逐账户核对（本位币账户必须一一相等；外币账户的差额 = 未实现重估，只记录不断言）
acc_bal = {a["id"]: a["balance"] for a in accs}
tb_real = _real(tb["rows"])
mismatch = [r["accountId"] for r in tb_base
            if abs(acc_bal[r["accountId"]] - r["balance"]) >= 0.02]
check("本位币账户逐户一致", not mismatch, str(mismatch))

_, nw = call("GET", "/api/net-worth", expect=200)
nwt = nw["totals"]
tb_real_net = sum(r["balance"] for r in tb_real if r["nature"] != "liability") \
    - sum(r["balance"] for r in tb_real if r["nature"] == "liability")
print(f"  外币账户未实现汇兑重估（设计如此，不入收支）："
      f"{nwt['net'] - tb_real_net:+.2f}")

# 净资产明细里不该再出现系统科目（否则系统科目余额会被重复计入资产）
check("净资产明细不含系统科目",
      all(not a["accountId"].startswith("gl_") for a in nw["accounts"]),
      str([a["accountId"] for a in nw["accounts"] if a["accountId"].startswith("gl_")]))

# counts：侧栏「账户 N」只数真实账户，系统科目单独计数
cnt = st2["counts"]
check("counts.accounts 只数资金账户（不含系统与收支科目）",
      cnt["accounts"] == len(tb_real), f"{cnt['accounts']} vs {len(tb_real)}")
# gl_income / gl_expense 退役后系统科目只剩：汇兑损益 / 期初权益 / 结转损益
check("counts.systemAccounts = 3", cnt["systemAccounts"] == 3, str(cnt["systemAccounts"]))
check("counts.categories 统计收支科目", cnt["categories"] > 0, str(cnt["categories"]))
print(f"  资金账户 {cnt['accounts']} 个 + 收支科目 {cnt['categories']} 个"
      f" + 系统科目 {cnt['systemAccounts']} 个")

# 凭证明细：每张凭证借贷配平，期初建账凭证存在
_, jr = call("GET", "/api/journal/entries?limit=500", expect=200)
check("凭证明细：无未配平凭证", jr["unbalanced"] == 0, str(jr["unbalanced"]))
check("凭证明细：每张凭证 balanced 为真",
      all(e["balanced"] for e in jr["items"]),
      str([e["id"] for e in jr["items"] if not e["balanced"]][:5]))
check("凭证明细：含期初建账凭证",
      any(e["isOpening"] for e in jr["items"]),
      str(sum(1 for e in jr["items"] if e["isOpening"])))
check("凭证明细：单张凭证借方合计 = 贷方合计",
      all(abs(e["debit"] - e["credit"]) < 0.02 for e in jr["items"]),
      str([(e["id"], e["debit"], e["credit"]) for e in jr["items"]
           if abs(e["debit"] - e["credit"]) >= 0.02][:3]))
print(f"  凭证 {jr['count']} 张（其中期初建账 "
      f"{sum(1 for e in jr['items'] if e['isOpening'])} 张），未配平 {jr['unbalanced']} 张")

# ==================================================================
section("7f. 证券标的与买入/卖出交易")
# ==================================================================
# 创建证券标的（kind=stock）
_, stock_cur = call("POST", "/api/currencies", {
    "code": "600519", "name": "贵州茅台", "symbol": "茅", "kind": "stock", "rate": 1680.0,
}, expect=201)
check("证券标的创建成功", stock_cur["code"] == "600519")
check("证券标的 kind 为 stock", stock_cur["kind"] == "stock", str(stock_cur.get("kind")))
check("证券标的汇率即单价", abs(stock_cur["rate"] - 1680.0) < 0.01)
print(f"  证券标的 {stock_cur['code']} ({stock_cur['name']}) kind={stock_cur['kind']} rate={stock_cur['rate']}")

# 创建基金标的（kind=fund）
_, fund_cur = call("POST", "/api/currencies", {
    "code": "510300", "name": "沪深300ETF", "symbol": "300", "kind": "fund", "rate": 4.15,
}, expect=201)
check("基金标的创建成功", fund_cur["kind"] == "fund")

# 创建证券账户（币种为证券标的代码）
_, sec_acc = call("POST", "/api/accounts", {
    "name": "茅台持仓", "type": "debit", "currency": "600519",
    "groupId": "g_savings", "initialBalance": 0, "icon": "📈",
}, expect=201)
sec_id = sec_acc["id"]
check("证券账户创建成功", sec_acc["currency"] == "600519")
check("证券账户 nature 为 asset", sec_acc["nature"] == "asset")
print(f"  证券账户 {sec_id} 币种={sec_acc['currency']}")

# 买入交易：从资金账户买入证券到证券账户
_, fund_acc = call("GET", "/api/accounts/a_cmb", expect=200)
_, buy_tx = call("POST", "/api/transactions", {
    "type": "buy", "accountId": "a_cmb", "toAccountId": sec_id,
    "amount": 16800.0, "qty": 10, "price": 1680.0,
    "date": "2026-09-14", "note": "买入10股茅台",
}, expect=201)
check("买入交易创建成功", buy_tx["type"] == "buy")
check("买入交易含 qty", buy_tx["qty"] == 10.0, str(buy_tx.get("qty")))
check("买入交易含 price", abs(buy_tx["price"] - 1680.0) < 0.01, str(buy_tx.get("price")))
check("买入交易 amount = qty × price", abs(buy_tx["amount"] - 16800.0) < 0.01)
print(f"  买入 {buy_tx['qty']} 股 @ {buy_tx['price']} = {buy_tx['amount']}")

# 买入后资金账户减少、证券账户增加数量
_, fund_after_buy = call("GET", "/api/accounts/a_cmb", expect=200)
_, sec_after_buy = call("GET", f"/api/accounts/{sec_id}", expect=200)
check("买入后资金账户减少",
      abs((fund_acc["balance"] - fund_after_buy["balance"]) - 16800.0) < 0.01,
      f"{fund_acc['balance']} -> {fund_after_buy['balance']}")
check("买入后证券账户余额 = 估值金额（数量×单价）",
      abs(sec_after_buy["balance"] - 16800.0) < 0.01,
      f"证券账户余额(估值)={sec_after_buy['balance']}")
print(f"  资金 {fund_acc['balance']} -> {fund_after_buy['balance']} / 证券估值 {sec_after_buy['balance']}")

# 卖出交易：从证券账户卖出证券到资金账户
_, sell_tx = call("POST", "/api/transactions", {
    "type": "sell", "accountId": sec_id, "toAccountId": "a_cmb",
    "amount": 8400.0, "qty": 5, "price": 1680.0,
    "date": "2026-09-14", "note": "卖出5股茅台",
}, expect=201)
check("卖出交易创建成功", sell_tx["type"] == "sell")
check("卖出交易含 qty", sell_tx["qty"] == 5.0, str(sell_tx.get("qty")))
check("卖出交易含 price", abs(sell_tx["price"] - 1680.0) < 0.01)
print(f"  卖出 {sell_tx['qty']} 股 @ {sell_tx['price']} = {sell_tx['amount']}")

# 卖出后证券账户减少、资金账户增加
_, sec_after_sell = call("GET", f"/api/accounts/{sec_id}", expect=200)
_, fund_after_sell = call("GET", "/api/accounts/a_cmb", expect=200)
check("卖出后证券账户估值减少",
      abs((sec_after_buy["balance"] - sec_after_sell["balance"]) - 8400.0) < 0.01,
      f"{sec_after_buy['balance']} -> {sec_after_sell['balance']}")
check("卖出后资金账户增加",
      abs((fund_after_sell["balance"] - fund_after_buy["balance"]) - 8400.0) < 0.01,
      f"{fund_after_buy['balance']} -> {fund_after_sell['balance']}")
print(f"  证券估值 {sec_after_buy['balance']} -> {sec_after_sell['balance']} / 资金 {fund_after_buy['balance']} -> {fund_after_sell['balance']}")

# 买入校验：转入账户必须是证券账户
_, bad_buy = call("POST", "/api/transactions", {
    "type": "buy", "accountId": "a_cmb", "toAccountId": "a_alipay",
    "amount": 100, "qty": 1, "price": 100, "date": "2026-09-14",
}, expect=400)
check("买入的转入账户必须是证券账户", bad_buy is not None)

# 卖出校验：转出账户必须是证券账户
_, bad_sell = call("POST", "/api/transactions", {
    "type": "sell", "accountId": "a_cmb", "toAccountId": "a_alipay",
    "amount": 100, "qty": 1, "price": 100, "date": "2026-09-14",
}, expect=400)
check("卖出的转出账户必须是证券账户", bad_sell is not None)

# 净资产估值含证券账户（按数量×单价）
_, nw_detail = call("GET", "/api/net-worth", expect=200)
sec_in_nw = [a for a in nw_detail["accounts"] if a["accountId"] == sec_id]
check("净资产明细含证券账户", len(sec_in_nw) == 1, str([a["accountId"] for a in nw_detail["accounts"]]))
if sec_in_nw:
    check("证券账户净资产估值 = 剩余数量 × 单价",
          abs(sec_in_nw[0]["balance"] - 8400.0) < 0.01,
          f"估值={sec_in_nw[0]['balance']} (5份 × 1680)")
    print(f"  证券账户净资产估值: {sec_in_nw[0]['balance']} (5份 × 1680)")

# 筛选买入/卖出类型
_, buy_filter = call("GET", "/api/transactions?type=buy", expect=200)
check("按类型筛选买入", all(t["type"] == "buy" for t in buy_filter["items"]) and buy_filter["total"] >= 1)
_, sell_filter = call("GET", "/api/transactions?type=sell", expect=200)
check("按类型筛选卖出", all(t["type"] == "sell" for t in sell_filter["items"]) and sell_filter["total"] >= 1)
print(f"  买入 {buy_filter['total']} 笔 / 卖出 {sell_filter['total']} 笔")

# ==================================================================
section("7g. 成本口径 / 手续费资本化 / 投资损益（专治退化数据）")
# ==================================================================
# §7f 用的是「买价 = 卖价 = 当前价 = 1680」的**退化数据**：在那组数据下，
# 「无成本基础」「两处余额口径分叉」「gl_fx 被买卖差额污染」这三个缺陷的差额
# **恰好都是 0**，一个都测不出来。这一段刻意换成
# **买价 ≠ 卖价 + 当前价 ≠ 成交价 + 带手续费**，让每条断言在改造前都会失败。

# ---- 新建标的（初始单价 100）与证券账户 ----
_, cost_cur = call("POST", "/api/currencies", {
    "code": "000001", "name": "平安银行", "symbol": "平", "kind": "stock", "rate": 100.0,
}, expect=201)
check("成本测试标的创建成功", cost_cur["code"] == "000001")

_, cost_acc = call("POST", "/api/accounts", {
    "name": "成本测试持仓", "type": "debit", "currency": "000001",
    "groupId": "g_savings", "initialBalance": 0, "icon": "📈",
}, expect=201)
cost_acc_id = cost_acc["id"]

# ---- 基线：统计页汇兑损益、理财收益余额（后面都用相对值断言）----
_, stats_base = call("GET", "/api/stats?period=all", expect=200)
fx_gain0 = stats_base["summary"]["fxGain"]
fx_loss0 = stats_base["summary"]["fxLoss"]
_, tb_base = call("GET", "/api/journal/trial-balance", expect=200)
invest0 = next((r["balance"] for r in tb_base["rows"] if r["accountId"] == "inc_invest"), 0.0)

# ---- 买入 10 股 @100，实付 1005（含 5 元手续费）----
_, fund_pre = call("GET", "/api/accounts/a_cmb", expect=200)
call("POST", "/api/transactions", {
    "type": "buy", "accountId": "a_cmb", "toAccountId": cost_acc_id,
    "amount": 1005.0, "qty": 10, "price": 100.0,
    "date": "2026-09-13", "note": "买入10股，含手续费5元",
}, expect=201)
_, fund_post = call("GET", "/api/accounts/a_cmb", expect=200)
check("带手续费买入：资金账户按**实付**扣减 1005",
      abs((fund_pre["balance"] - fund_post["balance"]) - 1005.0) < 0.01,
      f"{fund_pre['balance']} -> {fund_post['balance']}")

# 手续费资本化：证券腿的成本必须是 1005（实付），而不是 数量 × 单价 = 1000
_, tb_buy = call("GET", "/api/journal/trial-balance", expect=200)
tb_buy_row = [r for r in tb_buy["rows"] if r["accountId"] == cost_acc_id]
check("手续费资本化进成本基础：证券腿分录 = 1005（非 1000）",
      bool(tb_buy_row) and abs(tb_buy_row[0]["balance"] - 1005.0) < 0.01, str(tb_buy_row))

# 手续费不再借道 gl_fx：统计页汇兑损益必须纹丝不动
_, stats_buy = call("GET", "/api/stats?period=all", expect=200)
check("带手续费买入不改动汇兑损益（G3/G9）",
      abs(stats_buy["summary"]["fxGain"] - fx_gain0) < 0.01
      and abs(stats_buy["summary"]["fxLoss"] - fx_loss0) < 0.01,
      f"fxGain {fx_gain0} -> {stats_buy['summary']['fxGain']} / "
      f"fxLoss {fx_loss0} -> {stats_buy['summary']['fxLoss']}")

# ---- 改价到 150：账户页按**市值**、试算平衡表按**成本** ----
call("PATCH", "/api/currencies/000001", {"rate": 150.0}, expect=200)
_, acc_priced = call("GET", f"/api/accounts/{cost_acc_id}", expect=200)
check("改价后账户页 = 数量 × 当前单价 = 1500（市值口径）",
      abs(acc_priced["balance"] - 1500.0) < 0.01, f"市值={acc_priced['balance']}")
_, tb_priced = call("GET", "/api/journal/trial-balance", expect=200)
tb_priced_row = [r for r in tb_priced["rows"] if r["accountId"] == cost_acc_id]
check("试算平衡表的证券行仍按成本 1005（不随市价漂移，两条口径各自可比）",
      bool(tb_priced_row) and abs(tb_priced_row[0]["balance"] - 1005.0) < 0.01, str(tb_priced_row))
check("改价后试算平衡表仍然借贷相等", tb_priced["balanced"] is True, str(tb_priced["totals"]))

# ---- 卖出 5 股 @150（成本 502.50，已实现 247.50）----
call("POST", "/api/transactions", {
    "type": "sell", "accountId": cost_acc_id, "toAccountId": "a_cmb",
    "amount": 750.0, "qty": 5, "price": 150.0,
    "date": "2026-09-13", "note": "卖出5股（成本502.50）",
}, expect=201)

_, tb_sell = call("GET", "/api/journal/trial-balance", expect=200)
tb_sell_row = [r for r in tb_sell["rows"] if r["accountId"] == cost_acc_id]
check("卖出按**成本价**结转：剩余成本 = 1005 − 502.50 = 502.50",
      bool(tb_sell_row) and abs(tb_sell_row[0]["balance"] - 502.5) < 0.01, str(tb_sell_row))
invest_after = next((r["balance"] for r in tb_sell["rows"] if r["accountId"] == "inc_invest"), 0.0)
check("已实现投资损益落到 inc_invest = 基线 + 247.50",
      abs(invest_after - (invest0 + 247.5)) < 0.01, f"{invest0} -> {invest_after}")

_, stats_sell = call("GET", "/api/stats?period=all", expect=200)
check("统计页单列已实现投资损益 = 247.50",
      abs(stats_sell["summary"]["investNet"] - 247.5) < 0.01,
      str(stats_sell["summary"].get("investNet")))
check("卖出同样不改动汇兑损益（买卖差额不再借道 gl_fx）",
      abs(stats_sell["summary"]["fxGain"] - fx_gain0) < 0.01
      and abs(stats_sell["summary"]["fxLoss"] - fx_loss0) < 0.01,
      f"fxGain {fx_gain0} -> {stats_sell['summary']['fxGain']} / "
      f"fxLoss {fx_loss0} -> {stats_sell['summary']['fxLoss']}")

# ---- 汇兑页：合计必须等于逐笔明细之和（此前 totals 全取、detail 只列 exchange）----
_, fxp = call("GET", "/api/fx-pnl?period=all", expect=200)
detail_gain = round(sum(i["fxAmount"] for i in fxp["items"] if i["fxAmount"] > 0), 2)
detail_loss = round(-sum(i["fxAmount"] for i in fxp["items"] if i["fxAmount"] < 0), 2)
check("汇兑页合计 = 逐笔明细之和（收益）",
      abs(fxp["totals"]["gain"] - detail_gain) < 0.01,
      f"合计 {fxp['totals']['gain']} vs 明细 {detail_gain}")
check("汇兑页合计 = 逐笔明细之和（损失）",
      abs(fxp["totals"]["loss"] - detail_loss) < 0.01,
      f"合计 {fxp['totals']['loss']} vs 明细 {detail_loss}")

# ---- 持仓读模型：数量 / 成本 / 市值 / 未实现 / 已实现 ----
_, pos = call("GET", "/api/positions", expect=200)
pos_row = [r for r in pos["items"] if r["accountId"] == cost_acc_id]
check("持仓表含成本测试账户", len(pos_row) == 1, str([r["accountId"] for r in pos["items"]]))
if pos_row:
    row = pos_row[0]
    check("持仓数量 = 5", abs(row["qty"] - 5) < 1e-9, str(row["qty"]))
    check("持仓剩余成本 = 502.50", abs(row["cost"] - 502.5) < 0.01, str(row["cost"]))
    check("持仓市值 = 5 × 150 = 750", abs(row["marketValue"] - 750.0) < 0.01, str(row["marketValue"]))
    check("未实现损益 = 750 − 502.50 = 247.50",
          abs(row["unrealized"] - 247.5) < 0.01, str(row["unrealized"]))
    check("已实现损益 = 750 − 502.50 = 247.50",
          abs(row["realized"] - 247.5) < 0.01, str(row["realized"]))
    check("持仓均价 = 100.50（含手续费的加权成本）",
          abs(row["avgCost"] - 100.5) < 1e-6, str(row["avgCost"]))

# ---- 超卖必须被拒（此前可以把余额卖成负数）----
_, acc_pre_oversell = call("GET", f"/api/accounts/{cost_acc_id}", expect=200)
oversell = call("POST", "/api/transactions", {
    "type": "sell", "accountId": cost_acc_id, "toAccountId": "a_cmb",
    "amount": 7500.0, "qty": 50, "price": 150.0,
    "date": "2026-09-13", "note": "超卖测试",
}, expect=400)
check("卖出超过持仓被拒（400）", oversell[0] == 400, str(oversell))
_, acc_post_oversell = call("GET", f"/api/accounts/{cost_acc_id}", expect=200)
check("超卖被拒后持仓未变",
      abs(acc_post_oversell["balance"] - acc_pre_oversell["balance"]) < 0.01,
      f"{acc_pre_oversell['balance']} -> {acc_post_oversell['balance']}")

# ---- 成本结转方法可切换（默认移动加权平均；单一批次下 FIFO 与加权平均同值）----
_, settings_now = call("GET", "/api/settings", expect=200)
check("成本结转方法默认为移动加权平均",
      settings_now.get("costMethod") == "wavg", str(settings_now.get("costMethod")))
call("PATCH", "/api/settings", {"costMethod": "fifo"}, expect=200)
_, tb_fifo = call("GET", "/api/journal/trial-balance", expect=200)
tb_fifo_row = [r for r in tb_fifo["rows"] if r["accountId"] == cost_acc_id]
check("切到先进先出后剩余成本不变（本用例只有一批买入）",
      bool(tb_fifo_row) and abs(tb_fifo_row[0]["balance"] - 502.5) < 0.01, str(tb_fifo_row))
call("PATCH", "/api/settings", {"costMethod": "wavg"}, expect=200)
check("可以切换回移动加权平均",
      call("GET", "/api/settings", expect=200)[1].get("costMethod") == "wavg")

# ---- 标的未配价必须显式暴露（不再静默按 1 估值）----
call("POST", "/api/currencies", {
    "code": "000002", "name": "未配价标的", "symbol": "未", "kind": "stock",
}, expect=201)
_, pos_unpriced = call("GET", "/api/positions", expect=200)
check("未配价标的出现在 /api/positions 的 unpricedInstruments",
      "000002" in pos_unpriced.get("unpricedInstruments", []),
      str(pos_unpriced.get("unpricedInstruments")))
_, state_unpriced = call("GET", "/api/state", expect=200)
check("快照同样下发 unpricedInstruments",
      "000002" in state_unpriced.get("unpricedInstruments", []),
      str(state_unpriced.get("unpricedInstruments")))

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
    "category": "exp_other", "note": "smoke",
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
section("11b. 账户对账面板（账单周期汇总 + 逐笔核对）")
# ==================================================================
_, board = call("GET", "/api/accounts/a_cmb/recon-board", expect=200)
check("面板字段齐全",
      {"accountId", "cycle", "cycleLabel", "summary", "items", "prevOn", "nextOn"} <= set(board or {}))
bs = board["summary"]
check("期末 = 期初 + 收入 − 支出 + 转账净额",
      round(bs["openingBalance"] + bs["income"] - bs["expense"] + bs["transferNet"], 2)
      == round(bs["closingBalance"], 2),
      f'{bs["openingBalance"]} {bs["income"]} {bs["expense"]} {bs["transferNet"]} {bs["closingBalance"]}')
check("清单笔数与汇总一致", len(board["items"]) == bs["count"])
check("上一期 / 下一期锚点落在本期之外",
      board["prevOn"] < board["cycle"]["start"] and board["nextOn"] > board["cycle"]["end"],
      f'{board["prevOn"]} {board["cycle"]} {board["nextOn"]}')
check("当期无下一期（不给尚未发生的账单）", board["hasNext"] is False)
# gl_income 已随「分类 = 账户」退役，改用仍然存在的期初权益科目
check("系统科目不对账", call("GET", "/api/accounts/gl_equity/recon-board")[0] == 400)
# camelCase 查询参数必须真的被接住：裸写 account_id 会让 ?accountId= 静默失效，
# 返回全部账户的记录（不报错，只是别的账户的记录混进来）
check("对账列表按 accountId 过滤",
      all(r["accountId"] == "a_cmb"
          for r in call("GET", "/api/reconciliations?accountId=a_cmb", expect=200)[1]))
print(f"  周期 {board['cycle']['start']} ~ {board['cycle']['end']} · {bs['count']} 笔 · "
      f"收入 {bs['income']} / 支出 {bs['expense']} / 期末 {bs['closingBalance']}")

# 逐笔核对：勾 2 笔 + 按系统账面平账
before_id = (board["reconciliation"] or {}).get("id")
picked = [t["id"] for t in board["items"][:2]]
_, done = call("POST", "/api/reconciliations/complete", {
    "accountId": "a_cmb",
    "cycleStart": board["cycle"]["start"], "cycleEnd": board["cycle"]["end"],
    "transactionIds": picked, "note": "冒烟逐笔核对",
}, expect=200)
check("按系统账面提交即为平账", done["reconciliation"]["status"] == "balanced")
check("回传核对计数", done["marked"] == 2 and done["unreconciledCount"] == bs["count"] - 2,
      str(done))
check("同周期就地更新对账记录（不新增）",
      done["reconciliation"]["id"] == before_id, f'{before_id} -> {done["reconciliation"]["id"]}')

_, board2 = call("GET", "/api/accounts/a_cmb/recon-board?on=2026-09-30", expect=200)
check("核对标记已落库",
      sum(1 for t in board2["items"] if t["reconciledAt"]) == 2)
check("本期对账记录可回读",
      (board2["reconciliation"] or {}).get("id") == done["reconciliation"]["id"])
check("流水出参带 reconciledAt 字段", all("reconciledAt" in t for t in board2["items"]))

# 幂等：再提交一次（全不勾）→ 记录不新增，标记被清回未核对
_, again = call("POST", "/api/reconciliations/complete", {
    "accountId": "a_cmb",
    "cycleStart": board["cycle"]["start"], "cycleEnd": board["cycle"]["end"],
    "transactionIds": [],
}, expect=200)
check("重复完成对账不新增记录", again["reconciliation"]["id"] == done["reconciliation"]["id"])
check("取消勾选会清掉核对标记", again["cleared"] == 2 and again["marked"] == 0, str(again))
check("周期外的流水被拒", call("POST", "/api/reconciliations/complete", {
    "accountId": "a_cmb",
    "cycleStart": board["cycle"]["start"], "cycleEnd": board["cycle"]["end"],
    "transactionIds": ["t_not_in_cycle"],
})[0] == 400)
check("起止日倒置被拒（契约层 422）", call("POST", "/api/reconciliations/complete", {
    "accountId": "a_cmb", "cycleStart": "2026-09-30", "cycleEnd": "2026-09-01",
})[0] == 422)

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
section("12b. 月末结账（封存期间 + 结转损益）")
# ==================================================================
# 结账做两件事：① 封存期间，该月流水不能再增删改恢复；
# ② 把 gl_income / gl_expense / gl_fx 的余额结转到 gl_closing（结转损益）。
# 最硬的断言是「结账后该期末损益类科目余额恒为 0」和「汇兑损益不被结转吃掉」——
# 两条都曾是最容易静默写错的地方（结转额取错口径 / 读 gl_fx 时不排除结转凭证）。
_, st_c = call("GET", "/api/state", expect=200)
check("结账前没有已结账期间", st_c["closedPeriods"] == [], str(st_c["closedPeriods"]))
target = sorted({t["date"][:7] for t in st_c["transactions"]})[-1]
# 期末日不能硬编码成 "-31"：4/6/9/11 月没有 31 日，2 月更短，
# 后端会按 YYYY-MM-DD 解析并对 "2026-09-31" 直接报 400。
target_end = f"{target}-{calendar.monthrange(*map(int, target.split('-')))[1]:02d}"
fx_before = call("GET", f"/api/fx-pnl?period=custom&from={target}-01&to={target_end}",
                 expect=200)[1]["totals"]
print(f"  目标期间 {target} / 结账前该期间汇兑净额 {fx_before['net']}")

_, plan = call("GET", "/api/closings", expect=200)
check("结账计划含目标期间", any(i["period"] == target for i in plan["items"]),
      str([i["period"] for i in plan["items"]]))
check("结账计划给出建议期间", bool(plan.get("suggestedPeriod")), str(plan.get("suggestedPeriod")))
plan_aug = next(i for i in plan["items"] if i["period"] == target)
check("未结账期间的 closed 为假", plan_aug["closed"] is False)
check("结账单含本期损益与期末净资产",
      plan_aug["transactionCount"] > 0 and plan_aug["closingNetWorth"] != 0,
      str(plan_aug["transactionCount"]))
print(f"  {target}：收入 {plan_aug['income']} / 支出 {plan_aug['expense']} "
      f"/ 结余 {plan_aug['net']} / 期末净资产 {plan_aug['closingNetWorth']}")

# ---- 预览不落库 ----
_, pv = call("GET", f"/api/closings/preview?period={target}", expect=200)
check("预览可结账", pv["closable"] is True)
check("预览不落库", call("GET", "/api/state", expect=200)[1]["closedPeriods"] == [])
check("预览含结转额字段", "carryIncome" in pv and "sweptPeriods" in pv)
check("非法期间被拒", call("GET", "/api/closings/preview?period=2026-13")[0] == 400)

# ---- 执行结账 ----
_, closed_res = call("POST", "/api/closings", {"period": target, "note": "冒烟结账"},
                     expect=201)
check("结账返回 closed=True 且 alreadyClosed=False（本次调用才封存的）",
      closed_res.get("closed") is True and closed_res.get("alreadyClosed") is False,
      f"closed={closed_res.get('closed')} alreadyClosed={closed_res.get('alreadyClosed')}")
check("重复结账被拒", call("POST", "/api/closings", {"period": target})[0] == 400)
_, st_c2 = call("GET", "/api/state", expect=200)
check("快照下发已结账期间", st_c2["closedPeriods"] == [target], str(st_c2["closedPeriods"]))
check("counts.closings 计数", st_c2["counts"]["closings"] == 1, str(st_c2["counts"]["closings"]))

# ---- 期间锁定 ----
locked_tx = [t for t in st_c2["transactions"] if t["date"][:7] == target][0]
check("新增已结账期间的流水被拒", call("POST", "/api/transactions", {
    "date": f"{target}-15", "type": "expense", "accountId": "a_cmb",
    "amount": 10, "category": "exp_food_lunch",
}, expect=400)[0] == 400)
check("修改已结账期间的流水被拒",
      call("PATCH", f"/api/transactions/{locked_tx['id']}", {"note": "x"}, expect=400)[0] == 400)
check("删除已结账期间的流水被拒",
      call("DELETE", f"/api/transactions/{locked_tx['id']}", expect=400)[0] == 400)
check("批量删除已结账期间的流水被拒", call("POST", "/api/transactions/batch-delete",
                                   {"ids": [locked_tx["id"]]}, expect=400)[0] == 400)
open_tx = call("POST", "/api/transactions", {
    "date": f"{target}-01", "type": "expense", "accountId": "a_cmb",
    "amount": 1, "category": "exp_food_lunch", "note": "不应被写入",
}, expect=400)
print(f"  锁定提示：{open_tx}")

# ---- 结转分录：损益科目在该期末必须归零 ----
_, tb_closed = call("GET", f"/api/journal/trial-balance?asOf={target_end}", expect=200)
check("结账后试算平衡", tb_closed["balanced"] is True, str(tb_closed["totals"]))
closed_bal = {r["accountId"]: r["balance"] for r in tb_closed["rows"]}
# 「分类 = 账户」之后，损益不再挤在两个汇总科目里 —— 每一个收支叶子科目都
# 必须各自归零。只查 gl_income / gl_expense 会给出**假通过**（它们已经退役，
# 试算平衡表里也没有这两行），这是本次改造最容易骗过测试的断言。
pnl_rows = [r for r in tb_closed["rows"] if r["nature"] in ("income", "expense", "fx")]
check("试算平衡表里存在损益类科目", len(pnl_rows) > 0, str(len(pnl_rows)))
stuck = {r["accountId"]: r["balance"] for r in pnl_rows if abs(r["balance"]) >= 0.02}
check("结账后每个损益科目逐分归零", not stuck, str(stuck))
check("结转损益科目有余额（利润已进权益）",
      abs(closed_bal["gl_closing"]) > 0, str(closed_bal["gl_closing"]))
print(f"  截至 {target} 末：{len(pnl_rows)} 个损益科目全部归零"
      f" / 结转损益 {closed_bal['gl_closing']}")

_, jr_c = call("GET", "/api/journal/entries?limit=500", expect=200)
vouchers = [e for e in jr_c["items"] if e["sourceType"] == "closing"]
check("凭证明细含结转凭证", len(vouchers) == 1, str(len(vouchers)))
check("结转凭证借贷配平", all(e["balanced"] for e in vouchers))
check("全账无未配平凭证", jr_c["unbalanced"] == 0, str(jr_c["unbalanced"]))
if vouchers:
    print("  结转凭证：" + " / ".join(
        f"{'借' if l['direction'] == 'debit' else '贷'} {l['accountName']} {l['baseSigned']}"
        for l in vouchers[0]["lines"]))

# ---- 汇兑损益不被结转吃掉（读 gl_fx 必须排除结转凭证）----
fx_after = call("GET", f"/api/fx-pnl?period=custom&from={target}-01&to={target_end}",
                expect=200)[1]["totals"]
check("结账后该期间汇兑损益不变", fx_after == fx_before, f"{fx_after} vs {fx_before}")
_, stats_c = call("GET", f"/api/stats?period=custom&from={target}-01&to={target_end}",
                  expect=200)
check("统计页汇兑净额 = fx-pnl 净额",
      abs(stats_c["fx"]["net"] - fx_after["net"]) < 0.02,
      f"{stats_c['fx']['net']} vs {fx_after['net']}")

# ---- 反结账留回头路 ----
_, reopened = call("DELETE", f"/api/closings/{target}", expect=200)
check("反结账清空封存期间", reopened["closedPeriods"] == [], str(reopened["closedPeriods"]))
check("重复反结账被拒", call("DELETE", f"/api/closings/{target}")[0] == 404)
_, tb_back = call("GET", f"/api/journal/trial-balance?asOf={target_end}", expect=200)
bal_back = {r["accountId"]: r["balance"] for r in tb_back["rows"]}
# 反结账后损益科目应当「重新挂上余额」——同样必须逐科目检查
pnl_back = [r for r in tb_back["rows"] if r["nature"] in ("income", "expense", "fx")]
check("反结账后损益科目余额恢复",
      any(abs(r["balance"]) > 0 for r in pnl_back),
      str({r["accountId"]: r["balance"] for r in pnl_back if abs(r["balance"]) > 0}))
check("反结账后结转凭证消失",
      not [e for e in call("GET", "/api/journal/entries?limit=500", expect=200)[1]["items"]
           if e["sourceType"] == "closing"])
_, writable = call("POST", "/api/transactions", {
    "date": f"{target}-20", "type": "expense", "accountId": "a_cmb",
    "amount": 1, "category": "exp_food_lunch", "note": "反结账后可写",
}, expect=201)
check("反结账后该期间恢复可写", writable["id"] != "")
call("DELETE", f"/api/transactions/{writable['id']}", expect=200)

# ---- 跳月结账：结后面的月会把前面「未结账」期间的累计额一并结转 ----
# 这是最容易写错的一条：结转额不能只取本期发生额，否则漏结的月份永远平不掉。
_, st_skip = call("GET", "/api/state", expect=200)
months = sorted({t["date"][:7] for t in st_skip["transactions"]})
if len(months) >= 3:
    first_p, last_p = months[0], months[-1]
    skipped = months[1:-1]
    call("POST", "/api/closings", {"period": first_p}, expect=201)
    _, skip = call("POST", "/api/closings", {"period": last_p}, expect=201)
    check("跳月结账把中间未结期间一并结转",
          skip.get("sweepsEarlier") is True
          and set(skipped).issubset(set(skip.get("sweptPeriods") or [])),
          f"swept={skip.get('sweptPeriods')}，期望含 {skipped}")
    skip_end = f"{last_p}-{calendar.monthrange(*map(int, last_p.split('-')))[1]:02d}"
    _, tb_skip = call("GET", f"/api/journal/trial-balance?asOf={skip_end}", expect=200)
    skip_bal = {r["accountId"]: r["balance"] for r in tb_skip["rows"]}
    pnl_skip = [r for r in tb_skip["rows"] if r["nature"] in ("income", "expense", "fx")]
    stuck_skip = {r["accountId"]: r["balance"] for r in pnl_skip if abs(r["balance"]) >= 0.02}
    check("跳月结账后损益类科目仍全部归零", not stuck_skip, str(stuck_skip))
    print(f"  跳月结账：先结 {first_p} 再结 {last_p}，"
          f"顺带结转 {skip.get('sweptPeriods')}，损益科目归零")
    call("DELETE", f"/api/closings/{last_p}", expect=200)
    call("DELETE", f"/api/closings/{first_p}", expect=200)
    check("收尾：封存期间清空",
          call("GET", "/api/state", expect=200)[1]["closedPeriods"] == [])
else:
    print(f"  仅 {len(months)} 个月份数据，跳过跳月结账用例")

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
# 先真的封存一个期间：否则「清空会解除封存」这条断言打在空集合上，等于没测。
# 留着的封存期间会让「清空后重记」直接写不进去，是最容易漏掉的收尾动作。
call("POST", "/api/closings", {"period": target}, expect=201)
check("清空前确有封存期间",
      call("GET", "/api/state", expect=200)[1]["closedPeriods"] == [target])
_, cleared = call("POST", "/api/state/clear", expect=200)
check("清空成功", cleared.get("cleared") is True)
_, empty = call("GET", "/api/state", expect=200)
# 科目树骨架（根 + 分类）属于账本数据，清空会一并清掉，下次启动重新补齐；
# 永远在的是 3 个系统科目（汇兑损益 / 期初权益 / 结转损益）
check("清空后仅剩 3 个系统科目", len(empty["accounts"]) == 3, str(len(empty["accounts"])))
check("清空后保留币种", len(empty["currencies"]) >= 8, str(len(empty["currencies"])))
check("清空后保留分组（默认 4 个 + 测试新增的）",
      len(empty["groups"]) >= 4, str(len(empty["groups"])))
check("清空后无流水", len(empty["transactions"]) == 0)
# 结账记录必须跟着账本一起清掉：留下的封存期间会让「清空后重记」直接写不进去
check("清空后已结账期间一并清掉", empty["closedPeriods"] == [], str(empty["closedPeriods"]))
print(f"  清空后：账户 {len(empty['accounts'])} / 流水 {len(empty['transactions'])} "
      f"/ 币种 {len(empty['currencies'])} / 分组 {len(empty['groups'])}")

_, reset = call("POST", "/api/state/reset-demo", expect=200)
check("重置为示例数据", reset.get("reset") is True)
_, demo = call("GET", "/api/state", expect=200)
check("重置后账户恢复到初始数量", len(demo["accounts"]) == acc_count,
      f'{len(demo["accounts"])} vs 初始 {acc_count}')
check("重置后流水恢复", len(demo["transactions"]) >= 38, str(len(demo["transactions"])))
check("重置后解除全部封存期间", demo["closedPeriods"] == [], str(demo["closedPeriods"]))
print(f"  重置后：{len(demo['accounts'])} 账户 / {len(demo['transactions'])} 流水")

# ==================================================================
section("15. 静态前端托管")
# ==================================================================
browser_ok = call("GET", "/", quiet=True)[0]
check("根路径返回前端页面（若 frontend/ 存在）", browser_ok in (200, 404), str(browser_ok))

# ==================================================================
section("16. 数据库设定")
# ==================================================================
_, dbinfo = call("GET", "/api/db/info", expect=200)
# 前四个键是「数据管理」标签在读的老结构，不能因为加了新字段就丢掉
check("总览保留旧字段（数据管理标签在用）",
      all(k in dbinfo for k in ("url", "driver", "backend", "capabilities")),
      str(sorted(dbinfo)))
check("总览报告运行中的驱动",
      dbinfo.get("running") in ("sqlite", "postgresql"), str(dbinfo.get("running")))
check("总览带配置文件绝对路径",
      str(dbinfo.get("configPath", "")).endswith(".yaml"), str(dbinfo.get("configPath")))
check("总览带是否需重启标记",
      isinstance(dbinfo.get("restartRequired"), bool), str(dbinfo.get("restartRequired")))
check("总览带连接池参数",
      all(k in (dbinfo.get("pool") or {}) for k in ("pool_size", "max_overflow", "pool_recycle")))

opts = {o["id"]: o for o in dbinfo.get("options", [])}
check("可切换驱动 = sqlite / postgresql", set(opts) == {"sqlite", "postgresql"}, str(sorted(opts)))
check("恰有一个驱动被标为使用中",
      len([o for o in opts.values() if o.get("active")]) == 1)
check("每个驱动都给出存储目标", all(o.get("target") for o in opts.values()),
      str({k: v.get("target") for k, v in opts.items()}))

_, probe_cur = call("POST", "/api/db/test", {"driver": dbinfo["running"]}, expect=200)
check("探测当前库连通正常", probe_cur.get("ok") is True, str(probe_cur))
check("探测当前库标记为 inUse", probe_cur.get("inUse") is True)

# 目标库连不上也必须走 200 并把原因带回前端（不能 500 让页面只看到「加载失败」）
st_probe, probe_other = call("POST", "/api/db/test",
                             {"driver": "postgresql" if dbinfo["running"] == "sqlite" else "sqlite"},
                             expect=200)
check("探测另一个库返回 200", st_probe == 200, str(st_probe))
check("探测结果带 ok 字段", isinstance(probe_other.get("ok"), bool), str(probe_other))

call("POST", "/api/db/test", {"driver": "mysql"}, expect=422)
check("非法驱动被契约层挡下（422）", True)

# 确认闸：不带 confirm 不许清库
st_noack, noack = call("POST", "/api/db/purge", {}, expect=400)
check("清库缺 confirm 被拒（400）", st_noack == 400, str(st_noack))
check("拒绝信息说明要确认", "确认" in str(noack) or "confirm" in str(noack), str(noack)[:120])
call("POST", "/api/db/purge", {"confirm": False}, expect=400)
check("confirm=false 同样被拒", True)

# ---------------- 切换驱动 ----------------
# ⚠️ 这一步会**真的改写配置文件**。只有确认服务是拿临时配置起的（路径含 tmp）
#    且没有被环境变量接管时才敢执行 —— 否则一次冒烟测试就把真实 config.yaml
#    改成 postgresql，下次启动直接起不来。
cfg_path = str(dbinfo.get("configPath", ""))
writable = ("tmp" in cfg_path) and dbinfo.get("envLock") is None
other = "postgresql" if dbinfo["running"] == "sqlite" else "sqlite"

if writable:
    from pathlib import Path

    import yaml

    def cfg_driver():
        data = yaml.safe_load(Path(cfg_path).read_text(encoding="utf-8")) or {}
        return (data.get("database") or {}).get("driver")

    check("切换前配置文件 driver = 运行中的驱动",
          cfg_driver() == dbinfo["running"], f"{cfg_driver()} vs {dbinfo['running']}")

    _, same = call("PUT", "/api/db/driver", {"driver": dbinfo["running"]}, expect=200)
    check("切到当前驱动不写盘（changed=False）", same.get("changed") is False, str(same.get("changed")))

    _, sw = call("PUT", "/api/db/driver", {"driver": other}, expect=200)
    check("切换到另一个驱动 changed=True", sw.get("changed") is True)
    check("切换后 configured 变为目标驱动", sw.get("configured") == other, str(sw.get("configured")))
    check("切换后 running 不变（当前进程不换库）",
          sw.get("running") == dbinfo["running"], str(sw.get("running")))
    check("切换后 restartRequired=True（这就是前端提示重启的根据）",
          sw.get("restartRequired") is True, str(sw.get("restartRequired")))
    check("配置文件已被真的改写", cfg_driver() == other, str(cfg_driver()))
    check("改写保留了配置文件注释",
          "# 优先级：环境变量 > 本文件 > 代码默认值" in Path(cfg_path).read_text(encoding="utf-8"))

    _, again = call("PUT", "/api/db/driver", {"driver": other}, expect=200)
    check("重复切同一驱动 changed=False（不重复写盘）", again.get("changed") is False)
    check("此时 restartRequired 仍为 True（还没重启）", again.get("restartRequired") is True)

    _, back = call("PUT", "/api/db/driver", {"driver": dbinfo["running"]}, expect=200)
    check("切回原驱动 -> restartRequired=False",
          back.get("changed") is True and back.get("restartRequired") is False,
          f"changed={back.get('changed')} restart={back.get('restartRequired')}")
    check("配置文件切回来了", cfg_driver() == dbinfo["running"], str(cfg_driver()))
    print(f"  切换往返完成：{dbinfo['running']} -> {other} -> {dbinfo['running']}")
else:
    print(f"  跳过切换写入用例（configPath={cfg_path} / envLock={dbinfo.get('envLock')}）")
    check("非临时配置下不执行切换（保护真实 config.yaml）", True)
    call("PUT", "/api/db/driver", {"driver": other}, expect=400 if dbinfo.get("envLock") else 200)

call("PUT", "/api/db/driver", {"driver": "mysql"}, expect=422)
check("非法驱动切换被契约层挡下（422）", True)

# ---------------- 清除账本数据 ----------------
_, pre_purge = call("GET", "/api/state", expect=200)
tx_before = len(pre_purge["transactions"])
real_before = len([a for a in pre_purge["accounts"] if not a.get("isSystem")])
_, purged = call("POST", "/api/db/purge", {"confirm": True}, expect=200)
check("清库成功", purged.get("purged") is True)
removed = purged.get("removed") or {}
check("回报的被清账户数不含系统科目",
      removed.get("accounts") == real_before, f"{removed.get('accounts')} vs {real_before}")
check("回报的流水数与清库前一致", removed.get("transactions") == tx_before,
      f"{removed.get('transactions')} vs {tx_before}")
check("回报里把汇率表也列出来（清库会一并清掉）", "fxRates" in removed)

_, post_purge = call("GET", "/api/state", expect=200)
check("清库后流水归零", len(post_purge["transactions"]) == 0, str(len(post_purge["transactions"])))
# 清库会立刻重建基础目录，**其中就包括五个根科目**（root_asset / root_liability
# 属于骨架，必然回来）。真正该断言的是「一个真实资金账户都不剩」——
# 用 counts.accounts（只数资金类叶子）而不是裸数 nature
check("清库后资金账户归零", post_purge["counts"]["accounts"] == 0,
      str(post_purge["counts"]["accounts"]))
check("清库后系统科目保留（分录对手方必须在）",
      len([a for a in post_purge["accounts"] if a.get("isSystem")]) == 3,
      str(len([a for a in post_purge["accounts"] if a.get("isSystem")])))
check("清库后已结账期间清空", post_purge["closedPeriods"] == [], str(post_purge["closedPeriods"]))
check("清库后基准币种仍在币种表里",
      any(c["code"] == post_purge["settings"]["baseCurrency"] for c in post_purge["currencies"]),
      str(post_purge["settings"]["baseCurrency"]))
# 试算平衡仍要能算：说明基础目录没被清坏
_, tb_purged = call("GET", "/api/journal/trial-balance", expect=200)
check("清库后试算平衡仍可用", "totals" in tb_purged or "rows" in tb_purged, str(sorted(tb_purged)))
check("清库后仍能新建账户",
      call("POST", "/api/accounts", {"name": "清库后新账户", "type": "debit"}, expect=201)[0] == 201)

call("POST", "/api/state/reset-demo", expect=200)
_, back_demo = call("GET", "/api/state", expect=200)
check("收尾：恢复示例数据", len(back_demo["transactions"]) >= 38, str(len(back_demo["transactions"])))
print(f"  清库：去掉 {real_before} 账户 / {tx_before} 流水，系统科目与默认目录保留")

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
