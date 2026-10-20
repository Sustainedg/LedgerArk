#!/usr/bin/env python3
"""财务报表模块回归（资产负债表恒等式 / 利润表口径 / 非企业账本行为）。

背景
----
``modules/financial_statements`` 曾是全仓**唯一零测试覆盖**的模块：全部测试脚本里
没有一处请求 ``/api/financial_statements/*``（``check_doc_counts.py`` 只按前缀核了
「2 路径 / 2 操作」这个**数量**，报表口径一个字都没核过）。它是**系统级、不可关停**
的模块，坏起来没有别的护栏接得住 —— 本文件补上。

钉住四件事
----------
1. **资产负债表恒等式**：企业账本下 ``资产 = 负债 + 所有者权益``（``balanced`` 为真、
   ``diff`` 为 0、两边合计逐分相等），且资产按**市值**口径、未实现损益作为权益插项
   参与配平 —— 少补那行权益，两边立刻对不上。
2. **利润表口径**：``收入 − 费用 = 本期净利润``，并与 ``/api/journal/trial-balance``
   **同一口径对得上**（收入按 TB 的 income 叶子科目合计、费用按 TB 的 expense 叶子
   科目合计）。⚠️ 这里同时钉住一个**实测到的真实口径**：利润表**只列叶子科目**
   （``domain/statements.py`` 设计第 1 条），所以直接记在**父科目**（如「管理费用」，
   它下面有工资 / 房租 / 办公费）上的费用**不会**出现在利润表里，却会出现在试算平衡
   表与科目余额里 —— 口径差异有 2000 元，本文件把它写成断言而不是假装没看见。
3. **区间 / 截至日真的生效**：``asOf`` 之前的余额不掺进来、``period`` 区间外归零，
   且 ``range`` 回显期初 / 期末。
4. **非企业账本的真实行为**：个人账本（``kind=personal``）调这两个接口一律 **404** +
   ``{"detail": "财务报表仅适用于企业 / 团队账本"}``（路由层直接不响应，与模块关停同姿态），
   **不是**空表、也不是 400。另钉住准则 → 标签分派（``general`` / ``small_business``）。

用法（不需要起服务，也不需要 pytest）::

    cd backend && python tests/financial_statements_test.py
    cd backend && python tests/financial_statements_test.py --keep   # 保留临时目录
    cd backend && PYTHONPATH=. python -m pytest tests/financial_statements_test.py -q

⚠️ 与 ``smoke_test.py`` / ``attachment_cache_test.py`` 同一套纪律：
**绝不碰 ``data/ledger.db``** —— 复制 ``config.yaml`` 到临时目录、改写其中的
``sqlite.path``，用 ``LEDGER_CONFIG_PATH`` 指过去（必须在 import ``app.main`` **之前**
设置：``settings`` 是 import 时载入的快照），跑完删掉临时目录。

用 ``setdefault`` 而不是无条件覆盖 ``LEDGER_CONFIG_PATH``：同一进程里已经有别的测试
模块配过临时库（pytest 收集时就是这样），``settings`` 已经建好了引擎，这里再改也只是
改个变量、改不动引擎 —— 两边会各自以为在用「自己的」临时库。判据同 ``multi_ledger_test.py``。
"""
from __future__ import annotations

import atexit
import os
import pathlib
import shutil
import sys
import tempfile
import uuid

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

# ==================================================================
# 临时实例（这一段存在的唯一理由是「别把真实账本卷进来」）
# ==================================================================
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-finstmt-"))
_KEEP = "--keep" in sys.argv


def _make_config(tmp: pathlib.Path) -> pathlib.Path:
    """复制 config.yaml，只改 sqlite.path 指向临时库（判据同 smoke_test）。"""
    out: list[str] = []
    for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
        if line.startswith("    path: ../data/ledger.db"):
            out.append(f"    path: {(tmp / 'fin_stmt.db').as_posix()}")
        else:
            out.append(line)
    cfg = tmp / "config.yaml"
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
    if (tmp / "fin_stmt.db").as_posix() not in cfg.read_text(encoding="utf-8"):
        raise SystemExit(
            "临时配置没写进 sqlite 路径（config.yaml 的 database.sqlite.path 变了？）"
        )
    return cfg


if "LEDGER_CONFIG_PATH" not in os.environ:
    os.environ["LEDGER_CONFIG_PATH"] = str(_make_config(_TMP))
    for _key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        os.environ.pop(_key, None)
    _OWNS_TMP = True
else:
    _OWNS_TMP = False
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> bool:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}"
          + (f" —— {detail}" if detail and not cond else ""))
    return cond


def _cleanup() -> None:
    if _OWNS_TMP and _TMP.exists() and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)
    if _OWNS_TMP:
        print(f"  临时目录：{_TMP}（{'保留（--keep）' if _KEEP else '已删除'}）")


atexit.register(_cleanup)

#: 报表模块的「仅企业 / 团队账本」拒绝文案（路由层 ``_require_enterprise_ledger``）
NOT_ENTERPRISE = "财务报表仅适用于企业 / 团队账本"
#: 本文件用到的凭证金额（字符串进契约，出参是 float —— 比对一律带容差）
CAPITAL, CREDIT_SALE, TAX, REVENUE, COGS, ADMIN_PARENT = 100000.0, 11300.0, 1300.0, 10000.0, 6000.0, 2000.0


# ==================================================================
# 布置工具
# ==================================================================
def _register(c: TestClient, prefix: str) -> dict:
    """注册一个全新用户，返回认证头。"""
    tag = uuid.uuid4().hex[:8]
    r = c.post("/api/auth/register", json={
        "username": f"{prefix}{tag}", "password": "finstmt12345",
        "displayName": "财务报表探针",
    })
    assert r.status_code in (200, 201), (r.status_code, r.text[:300])
    body = r.json()
    token = body.get("token") or body.get("accessToken")
    assert token, f"注册没回令牌：{body}"
    return {"Authorization": f"Bearer {token}"}


def _enterprise(c: TestClient, standard: str = "general") -> tuple[dict, str]:
    """建一本企业账本并切为默认，返回 ``(认证头, 账本 id)``。"""
    H = _register(c, "finstmt")
    r = c.post("/api/ledgers", headers=H, json={
        "name": "财务报表测试企业", "kind": "enterprise",
        "baseCurrency": "CNY", "accountingStandard": standard,
    })
    assert r.status_code == 200, (r.status_code, r.text[:300])
    ledger = r.json()["ledger"]
    assert ledger["kind"] == "enterprise"
    assert c.put(f"/api/ledgers/default/{ledger['id']}", headers=H).status_code == 200
    return H, ledger["id"]


def _accounts(c: TestClient, H: dict) -> tuple[list[dict], dict[str, dict]]:
    """科目表（列表 + 按名字索引）。"""
    accs = c.get("/api/accounts", headers=H).json()
    assert isinstance(accs, list) and accs, f"科目表为空：{str(accs)[:200]}"
    return accs, {a["name"]: a for a in accs}


def _voucher(c: TestClient, H: dict, date: str, note: str, lines: list[dict]) -> dict:
    """记一张借贷凭证（构造数据的唯一入口）。"""
    r = c.post("/api/vouchers", headers=H, json={"date": date, "note": note, "lines": lines})
    assert r.status_code == 201, (r.status_code, r.text[:300])
    return r.json()


def _book(c: TestClient, H: dict, by_name: dict[str, dict]) -> None:
    """灌四笔凭证，覆盖「资本 / 赊销 / 叶子费用 / 记在父科目上的费用」四种形状。"""
    _voucher(c, H, "2026-10-01", "投入资本", [
        {"accountId": by_name["银行存款"]["id"], "direction": "debit",
         "amount": f"{CAPITAL:.2f}"},
        {"accountId": by_name["实收资本"]["id"], "direction": "credit",
         "amount": f"{CAPITAL:.2f}"},
    ])
    _voucher(c, H, "2026-10-02", "赊销", [
        {"accountId": by_name["应收账款"]["id"], "direction": "debit",
         "amount": f"{CREDIT_SALE:.2f}"},
        {"accountId": by_name["主营业务收入"]["id"], "direction": "credit",
         "amount": f"{REVENUE:.2f}"},
        {"accountId": by_name["应交税费"]["id"], "direction": "credit",
         "amount": f"{TAX:.2f}"},
    ])
    # 叶子费用科目：主营业务成本（直接挂在支出根下）
    _voucher(c, H, "2026-10-03", "结转成本", [
        {"accountId": by_name["主营业务成本"]["id"], "direction": "debit",
         "amount": f"{COGS:.2f}"},
        {"accountId": by_name["库存商品"]["id"], "direction": "credit",
         "amount": f"{COGS:.2f}"},
    ])
    # ⚠️ 父科目上记费用：「管理费用」自己有 3 个子科目（工资 / 房租 / 办公费），
    # 台账允许直接记在它身上 —— 这一笔是下面「利润表只列叶子」那条断言的现场。
    _voucher(c, H, "2026-10-04", "管理费（记在父科目上）", [
        {"accountId": by_name["管理费用"]["id"], "direction": "debit",
         "amount": f"{ADMIN_PARENT:.2f}"},
        {"accountId": by_name["银行存款"]["id"], "direction": "credit",
         "amount": f"{ADMIN_PARENT:.2f}"},
    ])


def _row_amounts(section: dict) -> list[tuple[str, float]]:
    return [(r["name"], float(r["amount"])) for r in section["rows"]]


def _section_sum(section: dict) -> float:
    return sum(float(r["amount"]) for r in section["rows"])


def _no_new_failures(before: int, label: str) -> None:
    """本节有失败断言 ⇒ pytest 下也必须红（``check()`` 只记账、不抛）。"""
    assert len(FAIL) == before, f"{label} 有失败断言：{FAIL[before:]}"


# ==================================================================
# §1 资产负债表：资产 = 负债 + 所有者权益
# ==================================================================
def test_balance_sheet_identity() -> None:
    """企业账本：``资产 = 负债 + 所有者权益`` 恒等式 + 市值口径 + ``asOf`` 截至日。"""
    before = len(FAIL)
    with TestClient(app) as c:
        c.follow_redirects = False
        H, _ = _enterprise(c, "general")
        _, by_name = _accounts(c, H)

        # ---- 空账：三边归零也必须配平（不是 None、不是缺字段）----
        empty = c.get("/api/financial_statements/balance-sheet", headers=H)
        assert empty.status_code == 200, empty.text[:300]
        e = empty.json()
        check("§1 空账：资产 / 负债 / 权益三边都是 0",
              (float(e["assets"]["total"]), float(e["liabilities"]["total"]),
               float(e["equity"]["total"])) == (0.0, 0.0, 0.0),
              str({k: e[k]["total"] for k in ("assets", "liabilities", "equity")}))
        check("§1 空账：balanced 为真且 diff 为 0",
              e["balanced"] is True and abs(float(e["diff"])) < 0.005,
              f"balanced={e['balanced']} diff={e['diff']}")
        check("§1 空账：没有余额的科目一行都不列（空小节被摘掉）",
              e["assets"]["sections"] == [] and e["liabilities"]["sections"] == []
              and e["equity"]["sections"] == [], str(e["equity"]["sections"])[:200])

        _book(c, H, by_name)

        r = c.get("/api/financial_statements/balance-sheet", headers=H)
        assert r.status_code == 200, r.text[:300]
        bs = r.json()
        assets, liab, equity = (float(bs["assets"]["total"]),
                                float(bs["liabilities"]["total"]),
                                float(bs["equity"]["total"]))

        # ---- ① 恒等式（这就是本模块存在的理由）----
        check("§1 资产 = 负债 + 所有者权益",
              abs(assets - (liab + equity)) < 0.005,
              f"{assets} vs {liab} + {equity} = {liab + equity}")
        check("§1 balanced 为真、diff 为 0（后端自己也认为配平）",
              bs["balanced"] is True and abs(float(bs["diff"])) < 0.005,
              f"balanced={bs['balanced']} diff={bs['diff']}")
        check("§1 三边合计逐分对得上实算值",
              abs(assets - 103300.0) < 0.005 and abs(liab - 1300.0) < 0.005
              and abs(equity - 102000.0) < 0.005,
              f"assets={assets} liab={liab} equity={equity}")

        # ---- 小节合计 = 行之和（分组逻辑不许悄悄吞掉一行）----
        for key in ("assets", "liabilities", "equity"):
            for sec in bs[key]["sections"]:
                check(f"§1 小节「{sec['label']}」合计 = 行之和",
                      abs(float(sec["total"]) - _section_sum(sec)) < 0.005,
                      f"{sec['total']} vs {_section_sum(sec)}")
        check("§1 三边合计 = 各自小节合计之和",
              abs(assets - sum(float(s["total"]) for s in bs["assets"]["sections"])) < 0.005
              and abs(liab - sum(float(s["total"]) for s in bs["liabilities"]["sections"])) < 0.005
              and abs(equity - sum(float(s["total"]) for s in bs["equity"]["sections"])) < 0.005,
              str(bs["assets"]["total"]))

        # ---- 具体行：按市值 / 汇率折算后的金额必须落在报表上 ----
        asset_rows = dict(x for sec in bs["assets"]["sections"] for x in _row_amounts(sec))
        liab_rows = dict(x for sec in bs["liabilities"]["sections"] for x in _row_amounts(sec))
        eq_rows = dict(x for sec in bs["equity"]["sections"] for x in _row_amounts(sec))
        check("§1 银行存款 = 资本 − 管理费（成本那笔走库存商品）",
              abs(asset_rows.get("银行存款", -1) - (CAPITAL - ADMIN_PARENT)) < 0.005,
              str(asset_rows.get("银行存款")))
        check("§1 应收账款 = 含税赊销额", abs(asset_rows.get("应收账款", -1) - CREDIT_SALE) < 0.005,
              str(asset_rows.get("应收账款")))
        check("§1 应交税费 = 销项税", abs(liab_rows.get("应交税费", -1) - TAX) < 0.005,
              str(liab_rows.get("应交税费")))
        check("§1 实收资本 = 投入资本", abs(eq_rows.get("实收资本", -1) - CAPITAL) < 0.005,
              str(eq_rows.get("实收资本")))
        # 未实现损益是权益侧的插项：本期损益尚未结账，它吸收 收入 − 叶子费用 − 父科目费用
        check("§1 权益侧一定有「未实现损益」插项（否则两边配不平）",
              abs(eq_rows.get("持仓浮动盈亏", 0) - (REVENUE - COGS - ADMIN_PARENT)) < 0.005,
              str(eq_rows.get("持仓浮动盈亏")))

        # ---- asOf：截至日之前的余额不许掺进来 ----
        r2 = c.get("/api/financial_statements/balance-sheet?asOf=2026-10-02", headers=H)
        assert r2.status_code == 200, r2.text[:300]
        b2 = r2.json()
        a2, l2, e2 = (float(b2["assets"]["total"]), float(b2["liabilities"]["total"]),
                      float(b2["equity"]["total"]))
        check("§1 asOf=2026-10-02：恒等式照样成立",
              abs(a2 - (l2 + e2)) < 0.005 and b2["balanced"] is True,
              f"{a2} vs {l2} + {e2}")
        check("§1 asOf 真的截断了 10-03 / 10-04 的凭证（资产 = 111300）",
              abs(a2 - (CAPITAL + CREDIT_SALE)) < 0.005,
              f"{a2} vs {CAPITAL + CREDIT_SALE}")
        rows2 = dict(x for sec in b2["assets"]["sections"] for x in _row_amounts(sec))
        check("§1 asOf 之后才发生的成本 / 管理费没出现在资产侧",
              abs(rows2.get("银行存款", -1) - CAPITAL) < 0.005,
              str(rows2.get("银行存款")))
        check("§1 asOf 回显在出参里", str(b2["asOf"]) == "2026-10-02", str(b2["asOf"]))
    _no_new_failures(before, "§1")


# ==================================================================
# §2 利润表：收入 − 费用 = 本期净利润，且与试算平衡同一口径
# ==================================================================
def test_income_statement_matches_trial_balance() -> None:
    """企业账本：``收入 − 费用 = 本期利润``，并与 ``/api/journal/trial-balance`` 对齐。"""
    before = len(FAIL)
    with TestClient(app) as c:
        c.follow_redirects = False
        H, _ = _enterprise(c, "general")
        accs, by_name = _accounts(c, H)
        _book(c, H, by_name)

        r = c.get("/api/financial_statements/income-statement", headers=H)
        assert r.status_code == 200, r.text[:300]
        st = r.json()
        income, expense, net = (float(st["income"]["total"]),
                                float(st["expense"]["total"]), float(st["net"]))

        check("§2 收入 − 费用 = 本期利润",
              abs(net - (income - expense)) < 0.005,
              f"net={net} vs {income} - {expense}")
        check("§2 收入 = 主营业务收入（实算 10000）", abs(income - REVENUE) < 0.005, str(income))
        check("§2 费用 = 叶子费用科目（主营业务成本 6000）",
              abs(expense - COGS) < 0.005, str(expense))
        check("§2 本期利润 = 4000", abs(net - (REVENUE - COGS)) < 0.005, str(net))
        check("§2 利润表行只收 income / expense 两性",
              all(x["nature"] == "income" for x in st["income"]["rows"])
              and all(x["nature"] == "expense" for x in st["expense"]["rows"]),
              str([x["nature"] for x in st["income"]["rows"] + st["expense"]["rows"]]))
        check("§2 收入 / 费用小节合计 = 行之和",
              abs(income - _section_sum(st["income"])) < 0.005
              and abs(expense - _section_sum(st["expense"])) < 0.005,
              f"{income} / {expense}")

        # ---- 与试算平衡表同口径：收入 / 费用都是「叶子科目本期发生额」----
        # 叶子判据与 domain/hierarchy.leaf_ids 同源：没有任何科目的 parentId 指向它。
        parent_ids = {a.get("parentId") for a in accs if a.get("parentId")}
        leaf_ids = {a["id"] for a in accs if a["id"] not in parent_ids}

        tb = c.get("/api/journal/trial-balance", headers=H)
        assert tb.status_code == 200, tb.text[:300]
        t = tb.json()
        check("§2 试算平衡表本身借贷相等",
              t.get("balanced") is True
              and abs(float(t["totals"]["debit"]) - float(t["totals"]["credit"])) < 0.005,
              str(t.get("totals")))
        check("§2 试算平衡借贷合计 = 119300（与利润表口径同源的那份分录）",
              abs(float(t["totals"]["debit"]) - (CAPITAL + CREDIT_SALE + COGS + ADMIN_PARENT)) < 0.005,
              str(t["totals"]["debit"]))

        tb_rows = {r0["accountId"]: r0 for r0 in t["rows"]}
        tb_income = sum(float(v["balance"]) for k, v in tb_rows.items()
                        if v["nature"] == "income" and k in leaf_ids)
        tb_expense = sum(float(v["balance"]) for k, v in tb_rows.items()
                         if v["nature"] == "expense" and k in leaf_ids)
        check("§2 利润表收入 = 试算平衡表的收入叶子科目合计",
              abs(income - tb_income) < 0.005, f"{income} vs {tb_income}")
        check("§2 利润表费用 = 试算平衡表的费用叶子科目合计",
              abs(expense - tb_expense) < 0.005, f"{expense} vs {tb_expense}")

        # ⚠️ 实测口径：记在**父科目**「管理费用」上的 2000 元费用**不在**利润表里
        # （利润表只列叶子科目），但它在试算平衡表 / 科目余额里是实打实的。
        # 把它写成断言：要么承认这是叶子口径的边界，要么改代码时当场看见。
        admin = next((a for a in accs if a["name"] == "管理费用"), None)
        check("§2 「管理费用」确实是父科目（有子科目）",
              admin is not None and any(a.get("parentId") == admin["id"] for a in accs),
              str(admin and admin["id"]))
        check("§2 父科目上的费用出现在试算平衡表里",
              admin is not None and admin["id"] in tb_rows
              and abs(float(tb_rows[admin["id"]]["balance"]) - ADMIN_PARENT) < 0.005,
              str(admin and tb_rows.get(admin["id"])))
        check("§2 但它不出现在利润表里（利润表只按叶子科目成表）",
              "管理费用" not in dict(_row_amounts(st["expense"])),
              str(_row_amounts(st["expense"])))
        check("§2 口径差有据可查：账面费用合计 − 利润表费用 = 记在父科目上的那笔",
              abs((sum(float(v["balance"]) for v in tb_rows.values()
                       if v["nature"] == "expense") - expense) - ADMIN_PARENT) < 0.005,
              str(sum(float(v["balance"]) for v in tb_rows.values()
                      if v["nature"] == "expense")))

        # ---- 区间：``period`` 之外的凭证不掺进来 ----
        r3 = c.get("/api/financial_statements/income-statement"
                   "?period=month&from=2026-09-01&to=2026-09-30", headers=H)
        assert r3.status_code == 200, r3.text[:300]
        s3 = r3.json()
        check("§2 9 月区间（无凭证）收入 / 费用 / 利润全 0",
              (float(s3["income"]["total"]), float(s3["expense"]["total"]),
               float(s3["net"])) == (0.0, 0.0, 0.0),
              str({k: s3[k]["total"] for k in ("income", "expense")}))
        check("§2 range 回显期初 / 期末",
              s3["range"] == {"period": "month", "from": "2026-09-01", "to": "2026-09-30"},
              str(s3["range"]))
        r4 = c.get("/api/financial_statements/income-statement"
                   "?period=custom&from=2026-10-03&to=2026-10-03", headers=H)
        assert r4.status_code == 200, r4.text[:300]
        check("§2 只取 10-03 一天：这笔是叶子费用 ⇒ 利润为 −6000",
              abs(float(r4.json()["net"]) + COGS) < 0.005, str(r4.json()["net"]))
    _no_new_failures(before, "§2")


# ==================================================================
# §3 会计准则 → 标签分派（口径只改措辞、不改分组）
# ==================================================================
def test_accounting_standard_labels() -> None:
    """``Ledger.accounting_standard`` 决定报表标签措辞，但不改分组逻辑。"""
    before = len(FAIL)
    with TestClient(app) as c:
        c.follow_redirects = False
        H, _ = _enterprise(c, "general")
        _, by_name = _accounts(c, H)
        _book(c, H, by_name)
        bs = c.get("/api/financial_statements/balance-sheet", headers=H).json()
        st = c.get("/api/financial_statements/income-statement", headers=H).json()
        check("§3 企业会计准则：权益合计 / 收入 / 支出 / 本期净利润",
              bs["standardLabel"] == "企业会计准则" and bs["equityTotalLabel"] == "权益合计"
              and bs["liabEquityTotalLabel"] == "负债 + 权益合计"
              and st["income"]["label"] == "收入" and st["expense"]["label"] == "支出"
              and st["netLabel"] == "本期净利润",
              str({k: bs[k] for k in ("standardLabel", "equityTotalLabel")}) + str(st["netLabel"]))
        check("§3 准则回显在出参里（报表可按准则渲染）",
              bs["standard"] == "general" and st["standard"] == "general",
              f"{bs['standard']} / {st['standard']}")

        # 小企业准则：同一批科目、换一套措辞
        H2, _ = _enterprise(c, "small_business")
        _, by2 = _accounts(c, H2)
        _book(c, H2, by2)
        bs2 = c.get("/api/financial_statements/balance-sheet", headers=H2).json()
        st2 = c.get("/api/financial_statements/income-statement", headers=H2).json()
        check("§3 小企业准则：所有者权益合计 / 营业收入 / 营业成本及费用",
              bs2["standardLabel"] == "小企业会计准则"
              and bs2["equityTotalLabel"] == "所有者权益合计"
              and bs2["liabEquityTotalLabel"] == "负债和所有者权益总计"
              and st2["income"]["label"] == "营业收入"
              and st2["expense"]["label"] == "营业成本及费用",
              str({k: bs2[k] for k in ("standardLabel", "equityTotalLabel")}))
        check("§3 换准则只改措辞、不改数字（两本账本同一批凭证 ⇒ 合计相同）",
              abs(float(bs2["assets"]["total"]) - float(bs["assets"]["total"])) < 0.005
              and abs(float(st2["net"]) - float(st["net"])) < 0.005,
              f"{bs2['assets']['total']} vs {bs['assets']['total']}")
    _no_new_failures(before, "§3")


# ==================================================================
# §4 非企业账本：个人账本一律 404（路由层直接不响应）
# ==================================================================
def test_personal_ledger_is_rejected() -> None:
    """个人账本调财务报表 —— **真实行为是 404 + 中文 detail**，不是空表、不是 400。"""
    before = len(FAIL)
    with TestClient(app) as c:
        c.follow_redirects = False
        H, ent_id = _enterprise(c, "general")
        ledgers = c.get("/api/ledgers", headers=H).json()["ledgers"]
        personal = next((x["id"] for x in ledgers if x["kind"] == "personal"), None)
        assert personal, f"新用户没有个人账本：{ledgers}"
        assert c.put(f"/api/ledgers/default/{personal}", headers=H).status_code == 200

        for path in ("/api/financial_statements/balance-sheet",
                     "/api/financial_statements/income-statement"):
            r = c.get(path, headers=H)
            check(f"§4 个人账本 {path.rsplit('/', 1)[-1]} → 404",
                  r.status_code == 404, f"HTTP {r.status_code} {r.text[:160]}")
            check(f"§4 {path.rsplit('/', 1)[-1]} 的 detail 说明「仅适用于企业 / 团队账本」",
                  r.json().get("detail") == NOT_ENTERPRISE, r.text[:200])

        # 切回企业账本：立刻恢复 200（拒绝是按当前账本判的，不是永久关停）
        assert c.put(f"/api/ledgers/default/{ent_id}", headers=H).status_code == 200
        r = c.get("/api/financial_statements/balance-sheet", headers=H)
        check("§4 切回企业账本后立刻恢复 200", r.status_code == 200,
              f"HTTP {r.status_code} {r.text[:160]}")
    _no_new_failures(before, "§4")


def _main() -> int:
    print("=== §财务报表模块回归（资产负债表 / 利润表 / 非企业账本）===")
    test_balance_sheet_identity()
    test_income_statement_matches_trial_balance()
    test_accounting_standard_labels()
    test_personal_ledger_is_rejected()
    print(f"\n通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", *FAIL, sep="\n  - ")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(_main())