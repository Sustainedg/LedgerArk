#!/usr/bin/env python3
"""企业账本模块端到端验证：企业科目表 + 借贷记账凭证。

用法：
    python backend/tests/enterprise_test.py

自起临时实例（临时库 + 随机端口），绝不碰 data/ledger.db。覆盖：

  §1  建企业账本 → 科目表按准则播种（e1_* 骨架 + 五根 + 系统科目）
  §2  记借贷凭证（N 借 M 贷）→ 流水 + 凭证行 + 分录三层数据自洽
  §3  借贷不平被拒（422/400 挡在落库前）
  §4  试算平衡：借贷合计相等
  §5  科目余额从分录反推（应收账款 / 主营业务收入）
  §6  结账分派：损益科目按凭证行结转
  §7  编辑凭证（整批替换行）→ 分录同步重建
  §8  删除凭证 → 软删除进回收站
  §9  个人账本拒绝记凭证（400）
"""
from __future__ import annotations

import atexit
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"

_passed = 0
_failed = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global _passed, _failed
    mark = "✅" if ok else "❌"
    print(f"  {mark} {label}" + (f" —— {detail}" if detail and not ok else ""))
    if ok:
        _passed += 1
    else:
        _failed += 1


def call(method: str, path: str, token: str | None = None,
         data: dict | None = None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{path}", method=method,
        headers={"Content-Type": "application/json"},
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    body = json.dumps(data).encode() if data is not None else None
    try:
        with urllib.request.urlopen(req, body, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw.decode(errors="replace")


PORT = 59880


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-ent-"))
    env = {**os.environ,
           "LEDGER_DB_URL": f"sqlite+pysqlite:///{tmp / 'ent.db'}",
           "LEDGER_CONFIG": str(tmp / "config.yaml")}
    proc = subprocess.Popen(
        [sys.executable, "run.py", "--port", str(PORT)],
        cwd=BACKEND, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    atexit.register(lambda: (proc.terminate(), proc.wait(timeout=10), shutil.rmtree(tmp, ignore_errors=True)))

    # 等服务起来
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api", timeout=5):
                break
        except Exception:
            time.sleep(0.5)
    else:
        print("服务没起来")
        return 1

    _, body = call("POST", "/api/auth/register", data={
        "username": "ent", "password": "ent12345", "displayName": "企业测试",
    })
    token = body.get("token") or (body.get("data") or {}).get("token")
    if not token:
        _, body = call("POST", "/api/auth/login", data={
            "username": "ent", "password": "ent12345"})
        token = body.get("token")
    assert token, f"登录失败：{body}"

    # ==============================================================
    print("=" * 60)
    print("  §1 建企业账本 → 科目表播种")
    print("=" * 60)
    st, body = call("POST", "/api/ledgers", token, {
        "name": "测试企业", "kind": "enterprise", "baseCurrency": "CNY",
        "accountingStandard": "small_business",
    })
    check("创建企业账本", st == 200, f"{st} {body}")
    ent_id = body["ledger"]["id"]
    # 切换到新建的企业账本（创建不会自动切 default）
    st, _ = call("PUT", f"/api/ledgers/default/{ent_id}", token)
    check("切换到企业账本", st == 200)

    st, state = call("GET", "/api/state", token)
    accounts = {a["name"]: a for a in state["accounts"]}
    # 根科目 + 企业骨架
    for name in ("库存现金", "银行存款", "应收账款", "库存商品", "固定资产",
                 "应付账款", "应交税费", "应付职工薪酬", "合同负债",
                 "实收资本", "主营业务收入", "主营业务成本",
                 "管理费用", "销售费用", "财务费用"):
        check(f"科目「{name}」已播种", name in accounts,
              f"现有：{sorted(accounts)[:30]}")
    # 收支根下的个人词汇不该有（企业账本只种企业科目表）
    check("企业账本不种个人分类树（无「餐饮」）", "餐饮" not in accounts)

    # meta：企业目录 + ledgerKind
    st, meta = call("GET", "/api/meta", token)
    check("meta.ledgerKind = enterprise", meta.get("ledgerKind") == "enterprise")
    tx_types = [t["v"] for t in meta.get("transactionTypes", [])]
    check("meta 下发 voucher 交易类型", "voucher" in tx_types, str(tx_types))
    acc_types = [t["v"] for t in meta.get("accountTypes", [])]
    check("meta 下发企业账户类型（无 loan→花呗 借款保留）", "loan" in acc_types)
    # 转账往来类型目录（负债管理页 / 记一笔转账页签的词汇表）只给个人账本 ——
    # 企业账本的「记一笔」是借贷凭证表单，没有这层语义。
    check("meta 不给企业账本下发 transferTypes（负债管理仅个人）",
          not (meta.get("transferTypes") or []), str(meta.get("transferTypes")))
    # 负债管理接口同样按账本类型分派：企业账本访问回 404，
    # 而不是一份「看起来像没有负债」的空列表。
    st, body = call("GET", "/api/liabilities", token)
    check("负债管理接口对企业账本回 404（按设计不适用，不是空列表）",
          st == 404, f"{st} {body}")

    # ==============================================================
    print()
    print("=" * 60)
    print("  §2 记借贷凭证：借 应收账款/贷 主营业务收入")
    print("=" * 60)
    by_name = {a["name"]: a["id"] for a in state["accounts"]}
    st, v = call("POST", "/api/vouchers", token, {
        "date": "2026-10-01", "note": "10 月赊销",
        "lines": [
            {"accountId": by_name["应收账款"], "direction": "debit", "amount": "11300.00",
             "summary": "赊销商品"},
            {"accountId": by_name["主营业务收入"], "direction": "credit", "amount": "10000.00",
             "summary": "确认收入"},
            {"accountId": by_name["应交税费"], "direction": "credit", "amount": "1300.00",
             "summary": "销项税"},
        ],
    })
    check("记三行凭证（1 借 2 贷）", st == 201, f"{st} {v}")
    vid = v.get("id")
    check("凭证行回显 3 行", len(v.get("lines") or []) == 3)
    check("凭证头 amount = 借方合计 11300", float(v.get("amount") or 0) == 11300.0)

    # 流水列表能筛出它
    st, page = call("GET", "/api/transactions?type=voucher", token)
    items = page.get("items") or page.get("transactions") or []
    check("流水列表 type=voucher 可筛", any(i["id"] == vid for i in items),
          f"items={len(items)}")
    mine = next((i for i in items if i["id"] == vid), None)
    check("流水项带 lines 子表", mine is not None and len(mine.get("lines") or []) == 3)

    # ==============================================================
    print()
    print("=" * 60)
    print("  §3 借贷不平被拒")
    print("=" * 60)
    st, err = call("POST", "/api/vouchers", token, {
        "lines": [
            {"accountId": by_name["库存现金"], "direction": "debit", "amount": "100.00"},
            {"accountId": by_name["主营业务收入"], "direction": "credit", "amount": "99.00"},
        ],
    })
    check("不平 → 400 且提示借贷差", st == 400 and "借贷不平" in json.dumps(err, ensure_ascii=False),
          f"{st} {err}")

    st, err = call("POST", "/api/vouchers", token, {
        "lines": [
            {"accountId": by_name["库存现金"], "direction": "debit", "amount": "100.00"},
        ],
    })
    check("单边 → 422（契约层）", st == 422, f"{st} {err}")

    # ==============================================================
    print()
    print("=" * 60)
    print("  §4 试算平衡")
    print("=" * 60)
    # 先记一笔收款：借 银行存款 / 贷 应收账款（11 月回款）
    st, v2 = call("POST", "/api/vouchers", token, {
        "date": "2026-10-15", "note": "回款",
        "lines": [
            {"accountId": by_name["银行存款"], "direction": "debit", "amount": "11300.00"},
            {"accountId": by_name["应收账款"], "direction": "credit", "amount": "11300.00"},
        ],
    })
    check("记回款凭证", st == 201, f"{st} {v2}")

    st, tb = call("GET", "/api/journal/trial-balance", token)
    if st != 200:
        # 兜底：别的路径
        st, tb = call("GET", "/api/journal/trial", token)
    check("试算平衡表可读", st == 200, f"{st}")
    balanced = tb.get("balanced") if isinstance(tb, dict) else None
    check("全账借贷相等 balanced=True", balanced is True, str(tb)[:300])

    # ==============================================================
    print()
    print("=" * 60)
    print("  §5 科目余额（分录反推）")
    print("=" * 60)
    st, state2 = call("GET", "/api/state", token)
    acc2 = {a["name"]: a for a in state2["accounts"]}
    bal = {a["name"]: float(a.get("balance") or 0) for a in state2["accounts"]}
    check("应收账款回款后归零", abs(bal.get("应收账款", -1)) < 0.005, str(bal.get("应收账款")))
    check("主营业务收入 = 10000", abs(bal.get("主营业务收入", -1) - 10000.0) < 0.005,
          str(bal.get("主营业务收入")))
    check("银行存款 = 11300", abs(bal.get("银行存款", -1) - 11300.0) < 0.005,
          str(bal.get("银行存款")))
    check("应交税费 = 1300", abs(bal.get("应交税费", -1) - 1300.0) < 0.005,
          str(bal.get("应交税费")))

    # ==============================================================
    print()
    print("=" * 60)
    print("  §6 结账分派（损益按凭证行结转）")
    print("=" * 60)
    st, plan = call("GET", "/api/closings", token)
    check("结账计划可读", st == 200, f"{st}")
    periods = plan.get("items") or plan.get("periods") or plan.get("closings") or []
    if not periods and isinstance(plan, list):
        periods = plan
    oct_ = next((p for p in periods if "2026-10" in str(p.get("period", ""))), None)
    check("2026-10 期间在计划里", oct_ is not None, str(plan)[:200])
    if oct_:
        # _snapshot 把发生额拍平在顶层（income/expense 是 float，见 services/closing）
        check("本期收入 10000（来自凭证贷方行）",
              abs(float(oct_.get("income") or 0) - 10000.0) < 0.005,
              str({k: oct_.get(k) for k in ("income", "expense")}))
        check("本期支出 0", abs(float(oct_.get("expense") or 0)) < 0.005,
              str(oct_.get("expense")))

    # ==============================================================
    print()
    print("=" * 60)
    print("  §7 编辑凭证（整批替换行）")
    print("=" * 60)
    st, v3 = call("PATCH", f"/api/vouchers/{vid}", token, {
        "date": "2026-10-01", "note": "10 月赊销（改）",
        "lines": [
            {"accountId": by_name["应收账款"], "direction": "debit", "amount": "22600.00"},
            {"accountId": by_name["主营业务收入"], "direction": "credit", "amount": "20000.00"},
            {"accountId": by_name["应交税费"], "direction": "credit", "amount": "2600.00"},
        ],
    })
    check("编辑凭证成功", st == 200, f"{st} {v3}")
    check("编辑后 3 行", len(v3.get("lines") or []) == 3)

    st, state3 = call("GET", "/api/state", token)
    bal3 = {a["name"]: float(a.get("balance") or 0) for a in state3["accounts"]}
    check("编辑后主营业务收入 = 20000",
          abs(bal3.get("主营业务收入", -1) - 20000.0) < 0.005, str(bal3.get("主营业务收入")))
    check("编辑后应收账款 = 11300（回款未动）",
          abs(bal3.get("应收账款", -1) - 11300.0) < 0.005, str(bal3.get("应收账款")))
    # 试算平衡仍然成立
    st, tb2 = call("GET", "/api/journal/trial-balance", token)
    if st != 200:
        st, tb2 = call("GET", "/api/journal/trial", token)
    check("编辑后仍借贷平衡", tb2.get("balanced") is True)

    # ==============================================================
    print()
    print("=" * 60)
    print("  §8 删除凭证 → 回收站")
    print("=" * 60)
    st, d = call("DELETE", f"/api/vouchers/{vid}", token)
    check("删除凭证成功", st == 200 and d.get("deleted"), f"{st} {d}")
    st, page = call("GET", "/api/transactions?type=voucher", token)
    items = page.get("items") or page.get("transactions") or []
    check("列表不再出现该凭证", not any(i["id"] == vid for i in items))
    st, trash = call("GET", "/api/transactions/trash", token)
    t_items = trash.get("items") or trash.get("transactions") or []
    check("回收站里有它", any(i["id"] == vid for i in t_items))

    # ==============================================================
    print()
    print("=" * 60)
    print("  §9 个人账本拒绝记凭证")
    print("=" * 60)
    st, ledgers = call("GET", "/api/ledgers", token)
    personal = next((l["id"] for l in ledgers.get("ledgers", [])
                     if l.get("kind") == "personal"), None)
    check("存在个人账本", personal is not None)
    if personal:
        call("PUT", f"/api/ledgers/default/{personal}", token)
        st, err = call("POST", "/api/vouchers", token, {
            "lines": [
                {"accountId": by_name["库存现金"], "direction": "debit", "amount": "100.00"},
                {"accountId": by_name["主营业务收入"], "direction": "credit", "amount": "100.00"},
            ],
        })
        check("个人账本记凭证 → 400", st == 400, f"{st} {err}")
        # 切回企业账本，收尾
        call("PUT", f"/api/ledgers/default/{ent_id}", token)

    # ==============================================================
    print()
    print("=" * 60)
    print(f"  通过 {_passed} 项 / 失败 {_failed} 项")
    print("=" * 60)
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())


# ==================================================================
# pytest 薄包装（2026-10-27）：instance 族原本没有 def test_，pytest 收集不到
# ⇒ -m instance 选不出它们、「彼此不得并行」只能写在散文里。加一层
# test_main 后：pytest -m instance 可选（默认经 addopts deselect，见
# pytest.ini），运行时真正执行整份脚本（断言数 / 输出形状 / 退出码与直接跑
# 完全一致 —— SystemExit(0/1) 由 pytest 转成 passed/failed）。
# ==================================================================
def test_main() -> None:
    """整份脚本作为一条用例（instance：自起临时实例，勿并行）。

    SystemExit(0)（全部通过）转成正常返回；非零才重抛 —— 否则 pytest 会把
    「脚本成功跑完」也判成 FAILED（实测：SystemExit: 0 = 1 failed）。
    """
    try:
        raise SystemExit(main())
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise
