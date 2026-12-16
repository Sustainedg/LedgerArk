#!/usr/bin/env python3
"""T9/T10/T11/T12/T13 · 写路径接入显式范围 + 范围提示信封 + 失败契约。

差分测试（``recompute_diff_test.py``）证明「引擎算得对」；本测试证明
「**真实写路径**把正确范围喂给了引擎，并且把范围/原因回给了前端」——
两者缺一，交付都不算完成（PRD AC-5 / AC-8 要求用户看得见范围与失败原因）。

逐条对应任务拆解的验收点
------------------------
* T9  AC-1/AC-2/AC-3：流水增删改 / 日期移动 / 批量删除恢复 ⇒ ``local`` 且起点正确；
      且「起点之前的派生行**一个字节未改**」；
* T11 AC-5：期初 / 科目结构 / 基准币种 / 成本方法 ⇒ ``global`` + 正确原因码；
* 架构 §3.2：纯展示偏好（侧栏折叠 / 主题）**不触发**重算，也不返回信封；
* T12 AC-6：结账 / 反结账 ⇒ ``local``，起点 = 目标期间；结账月份改流水被拒 400；
* T10 AC-4：关联组整组范围（服务层，用与写路径同一个判定口）；
* T13：失败出参含 ``failedAt.period`` + 原因码，且默认关闭诊断模式；
* §10.3：``POST/GET /api/ledgers/{id}/recompute[/preview]`` 诊断接口。

用法（不需要起服务）::

    cd backend && python -m pytest tests/recompute_api_test.py -q
    cd backend && python tests/recompute_api_test.py
"""
from __future__ import annotations

import datetime as dt
import uuid

from _harness import FAIL, bootstrap_temp_db, check, ensure_backend_on_path, section, summary

bootstrap_temp_db(prefix="ledger-recompute-api-", db_name="recompute_api.db")
ensure_backend_on_path()

from fastapi.testclient import TestClient  # noqa: E402

from app.db.engine import db  # noqa: E402
from app.domain import closing as closing_domain  # noqa: E402
from app.domain import recompute as resolve_domain  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.repos import Repositories  # noqa: E402
from app.services import recompute as recompute_service  # noqa: E402

#: 账本覆盖的期间
MONTHS = list(range(1, 10))
LATEST = "2026-09"


# ==================================================================
# 工具
# ==================================================================
def _enter(c: TestClient) -> tuple[dict, str, str]:
    tag = uuid.uuid4().hex[:8]
    r = c.post("/api/auth/register", json={"username": f"api{tag}", "password": "pass1234"})
    assert r.status_code in (200, 201), (r.status_code, r.text[:400])
    body = r.json()
    headers = {"Authorization": f"Bearer {body.get('token') or body.get('accessToken')}"}
    user_id = c.get("/api/auth/me", headers=headers).json()["id"]
    personal_id = c.get("/api/ledgers", headers=headers).json()["ledgers"][0]["id"]
    # 月末结账只对企业 / 团队开放；本套件显式使用企业账本，避免把个人账本
    # 的既有重算基线误当成结账授权。
    created = c.post("/api/ledgers", headers=headers, json={
        "name": f"重算企业 {tag}", "kind": "enterprise", "baseCurrency": "CNY",
    })
    assert created.status_code in (200, 201), created.text[:300]
    ledger_id = created.json()["ledger"]["id"]
    headers["X-Ledger-Id"] = ledger_id
    assert personal_id != ledger_id
    return headers, user_id, ledger_id


def _accounts(c: TestClient, headers: dict) -> list[dict]:
    payload = c.get("/api/accounts", headers=headers).json()
    return payload["accounts"] if isinstance(payload, dict) else payload


def _pick_funding(accounts: list[dict], currency: str = "CNY") -> dict:
    parent_ids = {a.get("parentId") for a in accounts if a.get("parentId")}
    leaves = [a for a in accounts
              if a["id"] not in parent_ids and a.get("nature") == "asset"
              and not a.get("isSystem") and (a.get("currency") or "") == currency]
    assert leaves, f"找不到 {currency} 资金账户"
    return leaves[0]


def _pick_category(accounts: list[dict], nature: str) -> dict:
    parent_ids = {a.get("parentId") for a in accounts if a.get("parentId")}
    rows = [a for a in accounts
            if a["id"] not in parent_ids and a.get("nature") == nature
            and not a.get("isSystem") and (a.get("metaData") or {}).get("root") is not True]
    assert rows, f"找不到 {nature} 分类科目"
    return rows[0]


def _env(response) -> dict:
    body = response.json()
    assert "recompute" in body, (response.status_code, str(body)[:400])
    return body["recompute"]


def _expect_env(name: str, env: dict, *, kind: str, from_period: str,
                reason: str | None = None) -> None:
    check(f"{name}：kind={kind}", env.get("kind") == kind, str(env))
    check(f"{name}：fromPeriod={from_period}", env.get("fromPeriod") == from_period, str(env))
    check(f"{name}：toPeriod={LATEST}", env.get("toPeriod") == LATEST, str(env))
    if reason:
        check(f"{name}：reason={reason}", env.get("reason") == reason, str(env))


def _month_digest(repos: Repositories, month: int) -> str:
    day_from, day_to = closing_domain.period_bounds(f"2026-{month:02d}")
    return repos.journal.range_digest(day_from, day_to, inside=True)


# ==================================================================
# 场景
# ==================================================================
def run_scenarios() -> int:
    before = len(FAIL)
    with TestClient(app) as c:
        c.follow_redirects = False
        headers, user_id, ledger_id = _enter(c)
        accounts = _accounts(c, headers)
        cny = _pick_funding(accounts, "CNY")
        income_cat = _pick_category(accounts, "income")
        expense_cat = _pick_category(accounts, "expense")

        txs: dict[str, dict] = {}
        for month in MONTHS:
            r = c.post("/api/transactions", headers=headers, json={
                "date": f"2026-{month:02d}-05", "type": "income",
                "accountId": cny["id"], "amount": "1000.00",
                "category": income_cat["id"], "note": f"{month} 月收入",
            })
            assert r.status_code in (200, 201), r.text[:300]
            txs[f"income{month}"] = r.json()

        # ---- T9 / AC-1：新增当月流水 ⇒ 该月起（不是整本）----
        _expect_env("AC-1 新增流水", _env(c.post("/api/transactions", headers=headers, json={
            "date": "2026-06-20", "type": "income", "accountId": cny["id"],
            "amount": "500.00", "category": income_cat["id"], "note": "6 月补记",
        })), kind="local", from_period="2026-06")

        # ---- AC-1：改金额（日期不变）⇒ 该月起，且**之前的派生行不变** ----
        with db.session() as session:
            repos = Repositories(session, db, user_id, ledger_id)
            digest_before = [_month_digest(repos, m) for m in range(1, 6)]
        r = c.patch(f"/api/transactions/{txs['income6']['id']}", headers=headers, json={
            "date": "2026-06-05", "type": "income", "accountId": cny["id"],
            "amount": "1500.00", "category": income_cat["id"], "note": "6 月收入（改金额）",
        })
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-1 改金额", _env(r), kind="local", from_period="2026-06")
        with db.session() as session:
            repos = Repositories(session, db, user_id, ledger_id)
            digest_after = [_month_digest(repos, m) for m in range(1, 6)]
        check("AC-1：1–5 月派生行一个字节未改", digest_before == digest_after)

        # ---- AC-2：日期 7 月 → 6 月（原/新都受影响，取更早）----
        r = c.patch(f"/api/transactions/{txs['income7']['id']}", headers=headers, json={
            "date": "2026-06-15", "type": "income", "accountId": cny["id"],
            "amount": "1000.00", "category": income_cat["id"], "note": "7→6",
        })
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-2 7→6", _env(r), kind="local", from_period="2026-06")

        # ---- AC-2：日期 5 月 → 6 月（原 5 月已受影响）----
        r = c.patch(f"/api/transactions/{txs['income5']['id']}", headers=headers, json={
            "date": "2026-06-16", "type": "income", "accountId": cny["id"],
            "amount": "1000.00", "category": income_cat["id"], "note": "5→6",
        })
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-2 5→6", _env(r), kind="local", from_period="2026-05")

        # ---- 删除单笔 ----
        r = c.delete(f"/api/transactions/{txs['income8']['id']}", headers=headers)
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-3 删除 8 月", _env(r), kind="local", from_period="2026-08")

        # ---- AC-3：批量删除跨 4/6/9 月 ⇒ 整批最小（4 月）----
        r = c.post("/api/transactions/batch-delete", headers=headers, json={
            "ids": [txs["income4"]["id"], txs["income9"]["id"]],
        })
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-3 批量删 4/9", _env(r), kind="local", from_period="2026-04")

        # ---- 恢复 ⇒ local ----
        r = c.post("/api/transactions/batch-restore", headers=headers, json={
            "ids": [txs["income8"]["id"], txs["income4"]["id"], txs["income9"]["id"]],
        })
        assert r.status_code == 200, r.text[:300]
        env = _env(r)
        check("恢复：local", env.get("kind") == "local", str(env))
        check("恢复：from=4 月", env.get("fromPeriod") == "2026-04", str(env))

        # ---- T11 / AC-5：三类全局变更 + 科目结构 ----
        r = c.patch(f"/api/accounts/{cny['id']}", headers=headers,
                    json={"initialBalance": "1234.00"})
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-5 期初余额", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.OPENING_BALANCE_CHANGED)

        r = c.post("/api/accounts", headers=headers, json={
            "name": f"央行现金 {uuid.uuid4().hex[:4]}", "currency": "CNY",
            "nature": "asset", "type": "debit",
        })
        assert r.status_code in (200, 201), r.text[:300]
        new_account = r.json()
        _expect_env("AC-5 新增科目", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.ACCOUNT_STRUCTURE_CHANGED)

        r = c.patch(f"/api/accounts/{new_account['id']}", headers=headers,
                    json={"name": f"央行现金改名 {uuid.uuid4().hex[:4]}"})
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-5 改科目", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.ACCOUNT_STRUCTURE_CHANGED)

        r = c.delete(f"/api/accounts/{new_account['id']}", headers=headers)
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-5 删科目", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.ACCOUNT_STRUCTURE_CHANGED)

        r = c.patch("/api/settings", headers=headers, json={"costMethod": "fifo"})
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-5 成本方法", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.COST_METHOD_CHANGED)

        r = c.patch("/api/settings", headers=headers, json={"baseCurrency": "CNY"})
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-5 基准币种", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.BASE_CURRENCY_CHANGED)

        # ---- 纯展示偏好不触发重算（架构 §3.2）：侧栏折叠 / 主题 ----
        with db.session() as session:
            repos = Repositories(session, db, user_id, ledger_id)
            digest_before = [_month_digest(repos, m) for m in MONTHS]

        original_recompute = recompute_service.recompute

        def _forbid_recompute(*args, **kwargs):
            raise RuntimeError("纯展示偏好设置不应触发重算")

        # 把重算入口临时换成哨兵：真被调用会当场失败，而不是只靠「信封没出现」
        # 或「摘要恰好相同」（重算的结果与原来一样时摘要仍是相等的）来猜。
        recompute_service.recompute = _forbid_recompute
        try:
            r = c.patch("/api/settings", headers=headers, json={"sidebarCollapsed": True})
            assert r.status_code == 200, r.text[:300]
            check("纯偏好 sidebarCollapsed 不带 recompute 信封",
                  "recompute" not in r.json(), r.text[:300])
            r = c.patch("/api/settings", headers=headers, json={"theme": "dark"})  # theme 是账本级键
            assert r.status_code == 200, r.text[:300]
            check("纯偏好 theme 不带 recompute 信封",
                  "recompute" not in r.json(), r.text[:300])
        finally:
            recompute_service.recompute = original_recompute

        with db.session() as session:
            repos = Repositories(session, db, user_id, ledger_id)
            digest_after = [_month_digest(repos, m) for m in MONTHS]
        check("纯偏好不改动任何期间的派生行", digest_before == digest_after)
        r = c.get("/api/settings", headers=headers)
        body = r.json()
        check("纯偏好设置照常落库（sidebarCollapsed / theme）",
              body.get("sidebarCollapsed") is True and body.get("theme") == "dark",
              str(body)[:300])

        # ---- T8：历史汇率改写 ⇒ 全局 + fx_rate_changed ----
        r = c.put("/api/fx-rates/USD/2026-03-15", headers=headers,
                  json={"rate": "7.2100"})
        assert r.status_code == 200, r.text[:300]
        _expect_env("T8 汇率改写", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.FX_RATE_CHANGED)

        # ---- T12 / AC-6：结账 / 反结账（按自然月顺序先结 1、2 月）----
        for period in ("2026-01", "2026-02", "2026-03"):
            r = c.post("/api/closings", headers=headers, json={"period": period})
            assert r.status_code in (200, 201), (period, r.text[:300])
        _expect_env("AC-6 结账 3 月", _env(r), kind="local", from_period="2026-03")

        r = c.patch(f"/api/transactions/{txs['income3']['id']}", headers=headers, json={
            "date": "2026-03-05", "type": "income", "accountId": cny["id"],
            "amount": "1100.00", "category": income_cat["id"], "note": "改已结账月",
        })
        check("AC-6：改已结账月份被拒 400", r.status_code == 400,
              f"{r.status_code} {r.text[:200]}")

        r = c.delete("/api/closings/2026-03", headers=headers)
        assert r.status_code == 200, r.text[:300]
        _expect_env("AC-6 反结账 3 月", _env(r), kind="local", from_period="2026-03")

        # ---- T10 / AC-4：关联组整组范围（用写路径同一个判定口）----
        with db.session() as session:
            repos = Repositories(session, db, user_id, ledger_id)
            plan = repos.installments.create({
                "name": "接口测试分期", "currency": "CNY", "periods": 3,
                "start_date": dt.date(2026, 3, 1), "category": cny["id"],
            })
            rows = repos.transactions.by_ids(
                [txs["income3"]["id"], txs["income6"]["id"], txs["income8"]["id"]])
            for row in rows:
                row.installment_id = plan.id
            session.flush()
            scope = recompute_service.scope_for_transactions(
                repos, [rows[1]], trigger="installment.pay",
                reason=resolve_domain.LINKAGE_CHANGED,
                kind=resolve_domain.UPDATE,
            )
        check("AC-4：分期组取组内最早月 3 月",
              scope.from_period == "2026-03", scope.from_period)
        check("AC-4：组内编号命中全部流水", len(scope.affected_periods) >= 3,
              str(scope.affected_periods))

        # ---- §10.3：诊断接口 ----
        r = c.get(f"/api/ledgers/{ledger_id}/recompute/preview", headers=headers)
        assert r.status_code == 200, r.text[:300]
        _expect_env("诊断预览", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.BOUNDARY_UNRESOLVABLE)

        r = c.post(f"/api/ledgers/{ledger_id}/recompute", headers=headers)
        assert r.status_code == 200, r.text[:300]
        _expect_env("人工全量重算", _env(r), kind="global", from_period="2026-01",
                    reason=resolve_domain.MAINTENANCE_FORCED)

    return len(FAIL) - before


def run_failure_contract() -> int:
    """T13：校验失败 ⇒ 抛错 + 出参可读出期间与原因；默认关闭诊断模式。"""
    before = len(FAIL)
    entries = [{
        "date": dt.date(2026, 6, 1), "source_id": "x1", "source_type": "expense",
        "lines": [{"account_id": "a1", "base_amount_minor": 100},
                  {"account_id": "a2", "base_amount_minor": -60}],
    }]
    try:
        resolve_domain.assert_balanced(entries, from_period="2026-06", to_period="2026-06")
        check("T13：借贷不平必须抛错", False, "没有抛错")
        return len(FAIL) - before
    except resolve_domain.RecomputeInvariantError as exc:
        check("T13：缝编号=balanced", exc.seam == "balanced", exc.seam)
        failed = recompute_service._failed_report(
            recompute_service.resolve_domain.RecomputeScope(
                kind="local", from_period="2026-06", to_period="2026-09",
                reason=resolve_domain.TX_CHANGED),
            exc,
        )
        err = recompute_service._as_repository_error(exc, failed)
        check("T13：失败响应为 500", err.status_code == 500, str(err.status_code))
        extra = (err.extra or {}).get("recompute") or {}
        check("T13：出参含 failedAt.period", (extra.get("failedAt") or {}).get("period") == "2026-06",
              str(extra))
        check("T13：出参含原因码", (extra.get("failedAt") or {}).get("reason"),
              str(extra))
        check("T13：出参含起止月份",
              extra.get("fromPeriod") == "2026-06" and extra.get("toPeriod") == "2026-09",
              str(extra))

    from app.core.config import settings as _settings
    check("T13：诊断模式默认关闭", not _settings.recompute_diagnostic,
          str(_settings.recompute_diagnostic))
    return len(FAIL) - before


def test_scopes_and_envelopes() -> None:
    assert run_scenarios() == 0


def test_failure_contract() -> None:
    assert run_failure_contract() == 0


if __name__ == "__main__":
    section("T9–T14 写路径接入 / 范围提示 / 失败契约")
    run_scenarios()
    run_failure_contract()
    raise SystemExit(summary(style="cn"))
