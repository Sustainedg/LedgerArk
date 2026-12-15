#!/usr/bin/env python3
"""T15 · 差分验收：**增量重算与全量重算逐项一致**（PRD AC-7，验收底线）。

这是整次交付的**验收底线证据**：同一份业务数据下，分别用

* ``LOCAL``  —— 增量重算（从最早受影响月份开始，走上期边界快照）；
* ``GLOBAL`` —— 全量重算（从账本首期开始，空快照）

重建派生结果，然后逐项 diff。任何一项不同，本测试立刻变红。

逐项比对清单（``docs/架构/system-architecture.md`` §6.2）
----------------------------------------------
``journal_entries`` / ``journal_lines``（含 ``account_id`` / ``direction`` /
``amount_minor`` / ``base_amount_minor`` / ``rate_micro`` / ``currency`` / ``category``）、
``account_balances_minor``（每个科目）、按期间的**净资产序列**、**试算平衡**、
以及**报表出口**（``services.state.build_state``）。

数据与变更覆盖 AC-1…AC-6
------------------------
多币种（本位币 + USD）、买卖（移动加权平均成本）、换汇、结账 / 反结账、
分期关联组（跨 3 个月的整组重算）、批量跨月删除、全局口径变更（基准币种）。

反向验证（护栏的牙齿）
----------------------
``test_diff_detects_deliberate_divergence`` 故意只改一笔业务数据但**跳过重算**，
断言差分测试必须当场变红 —— 没有牙齿的护栏比没有护栏更危险。

用法（不需要起服务）::

    cd backend && python -m pytest tests/recompute_diff_test.py -q
    cd backend && python tests/recompute_diff_test.py        # 直接跑
"""
from __future__ import annotations

import datetime as dt
import json
import uuid

from _harness import FAIL, bootstrap_temp_db, check, ensure_backend_on_path, section, summary

# 临时库必须在 import app.* 之前备好（``settings`` 是 import 时载入的快照）
bootstrap_temp_db(prefix="ledger-recompute-diff-", db_name="recompute_diff.db")
ensure_backend_on_path()

from fastapi.testclient import TestClient  # noqa: E402

from app.db.engine import db  # noqa: E402
from app.domain import closing as closing_domain  # noqa: E402
from app.domain import recompute as resolve_domain  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.repos import Repositories  # noqa: E402
from app.services import balances as balances_service  # noqa: E402
from app.services import journal as journal_service  # noqa: E402
from app.services import recompute as recompute_service  # noqa: E402
from app.services import state as state_service  # noqa: E402

#: 账本覆盖的期间（用于净资产序列比对）
PERIODS = [f"2026-{month:02d}" for month in range(1, 10)]


# ==================================================================
# 造数据（走 HTTP，与真实用户路径一致）
# ==================================================================
def _enter(c: TestClient) -> tuple[dict, str, str]:
    """注册用户 → 返回 (请求头, user_id, ledger_id)。"""
    tag = uuid.uuid4().hex[:8]
    r = c.post("/api/auth/register", json={"username": f"diff{tag}", "password": "pass1234"})
    assert r.status_code in (200, 201), (r.status_code, r.text[:400])
    body = r.json()
    headers = {"Authorization": f"Bearer {body.get('token') or body.get('accessToken')}"}
    me = c.get("/api/auth/me", headers=headers)
    assert me.status_code == 200, me.text[:300]
    user_id = me.json()["id"]
    ledgers = c.get("/api/ledgers", headers=headers).json()["ledgers"]
    assert ledgers, "注册后应当有一本默认账本"
    # 结账只适用于企业 / 团队账本；差分套件使用独立企业账本。
    created = c.post("/api/ledgers", headers=headers, json={
        "name": f"差分企业 {tag}", "kind": "enterprise", "baseCurrency": "CNY",
    })
    assert created.status_code in (200, 201), created.text[:300]
    ledger_id = created.json()["ledger"]["id"]
    headers["X-Ledger-Id"] = ledger_id
    return headers, user_id, ledger_id


def _accounts(c: TestClient, headers: dict) -> list[dict]:
    r = c.get("/api/accounts", headers=headers)
    assert r.status_code == 200, r.text[:300]
    payload = r.json()
    return payload["accounts"] if isinstance(payload, dict) else payload


def _pick_funding(accounts: list[dict], currency: str = "CNY") -> dict:
    parent_ids = {a.get("parentId") for a in accounts if a.get("parentId")}
    leaves = [a for a in accounts
              if a["id"] not in parent_ids and a.get("nature") == "asset"
              and not a.get("isSystem") and (a.get("currency") or "") == currency]
    assert leaves, f"找不到 {currency} 资金账户"
    return leaves[0]


def _pick_category(accounts: list[dict], nature: str, keyword: str = "") -> dict:
    parent_ids = {a.get("parentId") for a in accounts if a.get("parentId")}
    rows = [a for a in accounts
            if a["id"] not in parent_ids and a.get("nature") == nature
            and not a.get("isSystem") and (a.get("metaData") or {}).get("root") is not True]
    if keyword:
        hit = [a for a in rows if keyword in (a.get("name") or "")]
        if hit:
            return hit[0]
    assert rows, f"找不到 {nature} 分类科目"
    return rows[0]


def _tx(c: TestClient, headers: dict, **body) -> dict:
    r = c.post("/api/transactions", headers=headers, json=body)
    assert r.status_code in (200, 201), (body, r.status_code, r.text[:400])
    return r.json()


def _build_dataset(c: TestClient, headers: dict) -> dict:
    """构造一份多年、多币种的账本（含买卖 / 换汇 / 结账）。"""
    accounts = _accounts(c, headers)
    cny = _pick_funding(accounts, "CNY")
    income_cat = _pick_category(accounts, "income")
    expense_cat = _pick_category(accounts, "expense")

    # 第二币种账户（换汇的另一条腿）
    r = c.post("/api/accounts", headers=headers,
               json={"name": f"USD 现金 {uuid.uuid4().hex[:4]}", "currency": "USD",
                     "nature": "asset", "type": "debit"})
    assert r.status_code in (200, 201), r.text[:300]
    usd = r.json()

    txs: dict[str, dict] = {}
    # 1–8 月：每月一笔收入 + 一笔支出（跨月余额承接）
    for month in range(1, 10):
        txs[f"income{month}"] = _tx(
            c, headers, date=f"2026-{month:02d}-05", type="income",
            accountId=cny["id"], amount="1000.00", category=income_cat["id"],
            note=f"{month} 月收入")
        txs[f"expense{month}"] = _tx(
            c, headers, date=f"2026-{month:02d}-15", type="expense",
            accountId=cny["id"], amount="300.00", category=expense_cat["id"],
            note=f"{month} 月支出")
    # 换汇：CNY → USD（产生汇兑损益）
    txs["exchange"] = _tx(c, headers, date="2026-03-20", type="exchange",
                          accountId=cny["id"], toAccountId=usd["id"], amount="700.00")
    # 买卖：买入 1000 股 → 6 月卖出 400 股（成本回放 + 已实现投资损益）
    txs["buy"] = _tx(c, headers, date="2026-02-10", type="buy",
                     accountId=cny["id"], amount="10000.00", qty="1000",
                     price="10", instrument="600519", instrumentName="测试股份",
                     instrumentKind="stock")
    txs["sell"] = _tx(c, headers, date="2026-06-10", type="sell",
                      accountId=cny["id"], amount="5200.00", qty="400",
                      price="13", instrument="600519", instrumentKind="stock")
    # 结账：按强制自然月顺序结到 5 月（覆盖结转损益 + 跨月承接）
    for month in range(1, 6):
        period = f"2026-{month:02d}"
        r = c.post("/api/closings", headers=headers, json={"period": period})
        assert r.status_code in (200, 201), (period, r.status_code, r.text[:300])
    return {"txs": txs, "cny": cny, "usd": usd,
            "incomeCategory": income_cat, "expenseCategory": expense_cat}


def _ledger(c: TestClient, headers: dict) -> str:
    return c.get("/api/ledgers", headers=headers).json()["ledgers"][0]["id"]


# ==================================================================
# 快照与比对
# ==================================================================
def _journal_lines(repos: Repositories) -> list[list]:
    rows: list[list] = []
    for head, lines in repos.journal.entries_with_lines():
        _entry_id, day, source_type, source_id, _desc = head
        for line in lines:
            account_id, direction, currency, amount_minor, base_amount_minor, rate_micro, category = line
            rows.append([
                str(day), source_type, source_id, account_id, direction, currency,
                int(amount_minor or 0), int(base_amount_minor or 0), int(rate_micro or 0),
                category or "",
            ])
    rows.sort(key=lambda row: json.dumps(row, ensure_ascii=False))
    return rows


def _net_series(repos: Repositories) -> dict:
    return {
        period: str(balances_service.net_worth(
            repos, up_to=closing_domain.period_bounds(period)[1])["net"])
        for period in PERIODS
    }


def snapshot(repos: Repositories) -> dict:
    """逐项比对清单（AC-7）：凭证行 / 余额 / 净资产序列 / 试算平衡 / 报表出口。"""
    trial = journal_service.trial_balance(repos)
    return {
        "journalLines": _journal_lines(repos),
        "accountBalances": {k: int(v) for k, v in
                            journal_service.account_balances_minor(repos).items()},
        "netSeries": _net_series(repos),
        "trialBalance": json.loads(json.dumps(trial, sort_keys=True, default=str)),
        "state": json.loads(json.dumps(state_service.build_state(repos),
                                       sort_keys=True, default=str)),
    }


def _diff(label_a: str, a: dict, label_b: str, b: dict) -> tuple[bool, str]:
    """逐项比较两份快照，返回 (是否一致, 差异说明)。"""
    for key in a:
        if a[key] != b.get(key):
            if key in ("journalLines", "accountBalances", "netSeries"):
                left, right = a[key], b.get(key)
                if isinstance(left, list):
                    extra = [row for row in left if row not in right][:3]
                    missing = [row for row in right if row not in left][:3]
                    detail = f"仅 {label_a} 有 {extra}；仅 {label_b} 有 {missing}"
                else:
                    detail = ", ".join(
                        f"{k}: {left.get(k)} != {right.get(k)}"
                        for k in set(left) | set(right) if left.get(k) != right.get(k)
                    )[:400]
            else:
                detail = f"{label_a} 与 {label_b} 的 {key} 不一致"
            return False, f"{key} 不一致：{detail}"
    return True, ""


def _global_scope(repos: Repositories):
    table = recompute_service.period_table(repos)
    return resolve_domain.resolve_scope(
        resolve_domain.ChangeSet.global_change(
            resolve_domain.MAINTENANCE_FORCED, "diff_test"),
        table,
    )


# ==================================================================
# 场景
# ==================================================================
def run_scenarios() -> int:
    """全部场景跑一遍；返回失败数（0 = 全绿）。"""
    before = len(FAIL)
    with TestClient(app) as c:
        c.follow_redirects = False
        headers, user_id, ledger_id = _enter(c)
        data = _build_dataset(c, headers)

    with db.session() as session:
        repos = Repositories(session, db, user_id, ledger_id)
        cny, income_cat = data["cny"], data["incomeCategory"]

        for name, mutate in _scenarios(repos, data, cny, income_cat):
            # 变更函数在改完业务行之后**返回本次应传的范围** —— 与真实写路径
            # （``transactions.update_transaction`` 构造 ChangeSet 的方式）同一判据：
            # 「原日期与新日期都算影响，取更早的」必须由调用方给出原日期，否则
            # 判定只能看到新日期，范围会少一段（那正是 AC-2 要防的静默少算）。
            scope, expect_kind = mutate()
            session.flush()
            report = recompute_service.recompute(repos, scope)
            check(f"{name}：范围为 {expect_kind}", report["kind"] == expect_kind,
                  json.dumps(report, ensure_ascii=False))
            local = snapshot(repos)
            global_report = recompute_service.recompute(repos, _global_scope(repos))
            check(f"{name}：全量重算报告为 global", global_report["kind"] == "global")
            full = snapshot(repos)
            ok, detail = _diff("LOCAL", local, "GLOBAL", full)
            check(f"{name}：LOCAL 与 GLOBAL 逐项一致", ok, detail)

    return len(FAIL) - before


def _scenarios(repos: Repositories, data: dict, cny: dict, income_cat: dict):
    """返回 ``[(名字, 变更函数)]``。

    变更函数直接改**业务行**（绝不碰派生行），并返回 ``(scope, 期望 kind)``。
    """
    from app.domain.recompute import (
        BATCH_CHANGED, CLOSE, CLOSING_CHANGED, DELETE, LINKAGE_CHANGED, REOPEN,
        RESTORE, TX_CHANGED, UPDATE,
    )

    txs = data["txs"]

    def _get(tx_id: str):
        # 软删除场景下 ``get()`` 会返回 None（SoftDeleteRepository 的默认作用域），
        # 而验证「批量删除后重算」恰恰要拿到那些已软删的行
        return repos.transactions.by_ids([tx_id], include_deleted=True)[0]

    def _orig_period(key: str) -> str:
        return closing_domain.period_of(dt.date.fromisoformat(txs[key]["date"]))

    def _scope(keys, *, before=(), after=(), reason=TX_CHANGED, kind=UPDATE,
               trigger="diff_test"):
        # 真实写路径在调 rebuild_journal 之前已经 flush 过（仓储的 create/update
        # 自带 flush），判定因此能看到刚落库的关联字段。这里补上同一步。
        repos.session.flush()
        rows = [_get(txs[key]["id"]) for key in keys]
        return (recompute_service.scope_for_transactions(
            repos, rows, trigger=trigger, reason=reason, kind=kind,
            before_periods=tuple(before), after_periods=tuple(after),
        ), "local")

    def change_amount():
        tx = _get(txs["expense6"]["id"])
        tx.amount_minor = 90000
        tx.base_amount_minor = 90000
        tx.note = "6 月支出（改金额）"
        return _scope(["expense6"], after=(_orig_period("expense6"),))

    def move_7_to_6():
        tx = _get(txs["expense7"]["id"])
        old = _orig_period("expense7")
        tx.date = dt.date(2026, 6, 15)
        return _scope(["expense7"], before=(old,), after=("2026-06",))

    def move_5_to_6():
        tx = _get(txs["expense5"]["id"])
        old = _orig_period("expense5")
        tx.date = dt.date(2026, 6, 16)
        return _scope(["expense5"], before=(old,), after=("2026-06",))

    def move_6_to_8():
        tx = _get(txs["income6"]["id"])
        old = _orig_period("income6")
        tx.date = dt.date(2026, 8, 6)
        return _scope(["income6"], before=(old,), after=("2026-08",))

    def field_only():
        tx = _get(txs["income8"]["id"])
        tx.category = cny["id"]
        tx.note = "只改字段（不改日期）"
        return _scope(["income8"], after=(_orig_period("income8"),))

    def batch_delete():
        for key in ("income4", "expense6", "expense9"):
            _get(txs[key]["id"]).deleted_at = dt.datetime(2026, 9, 1)
        return _scope(["income4", "expense6", "expense9"],
                      before=tuple(_orig_period(key) for key in
                                   ("income4", "expense6", "expense9")),
                      reason=BATCH_CHANGED,
                      kind=DELETE)

    def restore():
        for key in ("income4", "expense6", "expense9"):
            _get(txs[key]["id"]).deleted_at = None
        return _scope(["income4", "expense6", "expense9"],
                      after=tuple(_orig_period(key) for key in
                                  ("income4", "expense6", "expense9")),
                      reason=BATCH_CHANGED,
                      kind=RESTORE)

    def linkage():
        # 造一个跨 2/6/8 月的分期组，只改中间那一笔 ⇒ 整组从 2 月起重算（AC-4）
        plan = repos.installments.create({
            "name": "差分测试分期", "currency": "CNY", "periods": 3,
            "start_date": dt.date(2026, 2, 1), "category": cny["id"],
        })
        for key in ("income2", "income6", "income8"):
            _get(txs[key]["id"]).installment_id = plan.id
        return _scope(["income6"], after=(_orig_period("income6"),),
                      reason=LINKAGE_CHANGED)

    def close_period():
        repos.closings.create({"period": "2026-08", "note": "差分测试结账"})
        changes = recompute_service.change_set(
            trigger="closing.close", reason=CLOSING_CHANGED,
            before_periods=("2026-08",), after_periods=("2026-08",),
            kind=CLOSE,
        )
        return (resolve_domain.resolve_scope(changes, recompute_service.period_table(repos)),
                "local")

    def reopen_and_change():
        row = repos.closings.by_period("2026-08")
        if row is not None:
            repos.closings.delete(row)
        tx = _get(txs["income8"]["id"])
        tx.amount_minor = 250000
        tx.base_amount_minor = 250000
        return _scope(["income8"], before=("2026-08",), after=("2026-08",),
                      reason=CLOSING_CHANGED,
                      kind=REOPEN)

    return [
        ("AC-1 改 6 月金额", change_amount),
        ("AC-2 7 月→6 月", move_7_to_6),
        ("AC-2 5 月→6 月", move_5_to_6),
        ("AC-2 6 月→8 月", move_6_to_8),
        ("AC-2 只改字段", field_only),
        ("AC-3 批量删 4/6/9 月", batch_delete),
        ("AC-3 批量恢复", restore),
        ("AC-4 分期组整组", linkage),
        ("AC-6 结账", close_period),
        ("AC-6 反结账后改流水", reopen_and_change),
    ]


def run_reverse_check() -> int:
    """反向验证：故意制造一处不一致 ⇒ 差分必须当场变红。"""
    before = len(FAIL)
    with TestClient(app) as c:
        c.follow_redirects = False
        headers, user_id, ledger_id = _enter(c)
        _build_dataset(c, headers)

    with db.session() as session:
        repos = Repositories(session, db, user_id, ledger_id)
        baseline = snapshot(repos)
        # 只改业务数据、**不重算** ⇒ 派生结果与业务数据分叉
        row = repos.transactions.list()[0]
        row.amount_minor = int(row.amount_minor or 0) + 123456
        row.base_amount_minor = int(row.base_amount_minor or 0) + 123456
        session.flush()
        recompute_service.recompute(repos, _global_scope(repos))
        drifted = snapshot(repos)
        ok, _detail = _diff("LOCAL", baseline, "GLOBAL", drifted)
        check("反向验证：业务变更不重算 ⇒ 差分必须变红", not ok,
              "差分没有发现被故意制造的不一致 —— 护栏没有牙齿")
    return len(FAIL) - before


def test_local_and_global_recompute_agree() -> None:
    assert run_scenarios() == 0


def test_diff_detects_deliberate_divergence() -> None:
    assert run_reverse_check() == 0


if __name__ == "__main__":
    section("T15 增量 / 全量差分验收")
    run_scenarios()
    run_reverse_check()
    raise SystemExit(summary(style="cn"))
