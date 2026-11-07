"""月末结账 HTTP 验收（企业账本，inproc）。

覆盖：入口类型 / 权限、P_visible、强制顺序、预览=结账、封存矩阵、
反结账重算、审计留痕、空月份与未来月份、失败回滚。
"""
from __future__ import annotations

import calendar
import concurrent.futures
import datetime as dt
from decimal import Decimal
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from _harness import bootstrap_temp_db, ensure_backend_on_path

bootstrap_temp_db(prefix="ledger-closing-api-", db_name="closing_api.db")
ensure_backend_on_path()

from app.db.engine import db  # noqa: E402
from app.db.models import User  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.base import RepositoryError  # noqa: E402
from app.repositories.repos import Repositories  # noqa: E402
from app.services import closing as closing_service  # noqa: E402
from app.services import journaling  # noqa: E402

TODAY = dt.date.today()


def _client() -> TestClient:
    c = TestClient(app, raise_server_exceptions=False)
    c.follow_redirects = False
    return c


def _period(offset: int = 0) -> str:
    total = TODAY.year * 12 + (TODAY.month - 1) + offset
    year, month0 = divmod(total, 12)
    return f"{year:04d}-{month0 + 1:02d}"


def _day(period: str, day: int = 1) -> str:
    year, month = map(int, period.split("-"))
    return f"{period}-{min(day, calendar.monthrange(year, month)[1]):02d}"


def _bounds(period: str) -> tuple[str, str]:
    year, month = map(int, period.split("-"))
    return _day(period, 1), _day(period, calendar.monthrange(year, month)[1])


def _headers(c: TestClient, username: str | None = None) -> tuple[dict, str, str]:
    tag = username or f"cl{ uuid.uuid4().hex[:8] }"
    r = c.post("/api/auth/register", json={"username": tag, "password": "pass1234"})
    assert r.status_code in (200, 201), r.text[:400]
    token = r.json().get("token") or r.json().get("accessToken")
    h = {"Authorization": f"Bearer {token}"}
    user_id = c.get("/api/auth/me", headers=h).json()["id"]
    ledgers = c.get("/api/ledgers", headers=h).json()["ledgers"]
    personal = next((x["id"] for x in ledgers if x["kind"] == "personal"), ledgers[0]["id"])
    created = c.post("/api/ledgers", headers=h, json={
        "name": f"结账验收 {tag}", "kind": "enterprise", "baseCurrency": "CNY",
    })
    assert created.status_code in (200, 201), created.text[:400]
    ledger_id = created.json()["ledger"]["id"]
    h["X-Ledger-Id"] = ledger_id
    return h, personal, ledger_id


def _accounts(c: TestClient, h: dict) -> list[dict]:
    body = c.get("/api/accounts", headers=h).json()
    return body["accounts"] if isinstance(body, dict) else body


def _pick_funding(accounts: list[dict]) -> dict:
    parent_ids = {a.get("parentId") for a in accounts if a.get("parentId")}
    rows = [a for a in accounts if a["id"] not in parent_ids
            and a.get("nature") == "asset" and not a.get("isSystem")]
    return rows[0]


def _pick_category(accounts: list[dict], nature: str) -> dict:
    parent_ids = {a.get("parentId") for a in accounts if a.get("parentId")}
    rows = [a for a in accounts if a["id"] not in parent_ids
            and a.get("nature") == nature and not a.get("isSystem")]
    return rows[0]


def _pick_nature(accounts: list[dict], nature: str) -> dict:
    parent_ids = {a.get("parentId") for a in accounts if a.get("parentId")}
    rows = [a for a in accounts if a["id"] not in parent_ids
            and a.get("nature") == nature and not a.get("isSystem")]
    return rows[0]


def _by_base(accounts: list[dict], base_id: str) -> dict:
    return next(a for a in accounts
                if a["id"] == base_id or str(a["id"]).startswith(base_id + "__"))


def _tx_body(accounts: list[dict], period: str, amount: str = "100.00",
             tx_type: str = "income", note: str = "") -> dict:
    funding = _pick_funding(accounts)
    category = _pick_category(accounts, "income" if tx_type == "income" else "expense")
    return {
        "date": _day(period, 5), "type": tx_type, "accountId": funding["id"],
        "amount": amount, "category": category["id"], "note": note,
    }


def _tx(c: TestClient, h: dict, accounts: list[dict], period: str,
        amount: str = "100.00", tx_type: str = "income", note: str = "") -> dict:
    r = c.post("/api/transactions", headers=h,
               json=_tx_body(accounts, period, amount, tx_type, note))
    assert r.status_code in (200, 201), r.text[:400]
    return r.json()


def _list(c: TestClient, h: dict) -> dict:
    r = c.get("/api/closings", headers=h)
    assert r.status_code == 200, r.text[:400]
    return r.json()


def _preview(c: TestClient, h: dict, period: str) -> dict:
    r = c.get("/api/closings/preview", headers=h, params={"period": period})
    assert r.status_code == 200, r.text[:400]
    return r.json()


def _close(c: TestClient, h: dict, period: str, note: str = "",
           token: str | None = None):
    body = {"period": period, "note": note}
    if token:
        body["previewToken"] = token
    return c.post("/api/closings", headers=h, json=body)


def _expect_code(r, status: int, code: str, contains: tuple[str, ...] = (),
                 periods: list[str] | None = None):
    assert r.status_code == status, r.text[:500]
    body = r.json()
    if code:
        assert body.get("code") == code, body
    if periods is not None:
        assert body.get("periods") == periods, body
    text = body.get("detail", "")
    for word in contains:
        assert word in text, text
    return body


def _journal(c: TestClient, h: dict, period: str, source_type: str | None = None) -> dict:
    start, end = _bounds(period)
    params = {"period": "custom", "from": start, "to": end, "pageSize": 100}
    if source_type:
        params["sourceType"] = source_type
    r = c.get("/api/journal/entries", headers=h, params=params)
    assert r.status_code == 200, r.text[:400]
    return r.json()


def _trial(c: TestClient, h: dict, period: str) -> dict:
    r = c.get("/api/journal/trial-balance", headers=h,
              params={"asOf": _bounds(period)[1]})
    assert r.status_code == 200, r.text[:400]
    return r.json()


def _row(data: dict, period: str) -> dict:
    return next(i for i in data["items"] if i["period"] == period)


def test_personal_404_and_role_permissions():
    with _client() as c:
        h, personal, ledger_id = _headers(c)
        accounts = _accounts(c, h)

        personal_h = {"Authorization": h["Authorization"], "X-Ledger-Id": personal}
        r = c.get("/api/closings", headers=personal_h)
        _expect_code(r, 404, "closing_not_supported", ("企业",))

        data = _list(c, h)
        assert data["permissions"] == {"role": "owner", "canClose": True, "canReopen": True}

        # 成员 write：能看、不能结账。
        uname = f"write_{uuid.uuid4().hex[:6]}"
        c.post("/api/auth/register", json={"username": uname, "password": "pass1234"})
        added = c.post(f"/api/ledgers/{ledger_id}/members", headers=h,
                       json={"username": uname, "role": "write"})
        assert added.status_code == 200, added.text[:300]
        login = c.post("/api/auth/login", json={"username": uname, "password": "pass1234"}).json()
        wh = {"Authorization": f"Bearer {login['token']}", "X-Ledger-Id": ledger_id}
        wdata = _list(c, wh)
        assert wdata["permissions"]["role"] == "write"
        assert wdata["permissions"]["canClose"] is False
        _expect_code(_close(c, wh, _period(-1)), 403, "closing_role_required", ("owner", "admin"))

        # 升为 admin 后权限信封立即放开。
        uid = c.get("/api/auth/me", headers=wh).json()["id"]
        patched = c.patch(f"/api/ledgers/{ledger_id}/members/{uid}", headers=h,
                          json={"role": "admin"})
        assert patched.status_code == 200, patched.text[:300]
        adata = _list(c, wh)
        assert adata["permissions"] == {"role": "admin", "canClose": True, "canReopen": True}
        assert _accounts(c, h)


def test_list_preview_close_empty_month_and_future():
    with _client() as c:
        h, _personal, _lid = _headers(c)
        accounts = _accounts(c, h)
        p1, p2, p3 = _period(-3), _period(-2), _period(-1)
        future = _period(1)
        tx1 = _tx(c, h, accounts, p1, "1000.00", note="一月收入")
        _tx(c, h, accounts, p3, "200.00", "expense", "三月支出")
        _tx(c, h, accounts, future, "9.00", note="未来流水")

        before = _list(c, h)
        periods = [i["period"] for i in before["items"]]
        assert sorted(periods) == sorted([p1, p3])
        assert future not in periods
        assert before["selectableRange"]["toPeriod"] == _period(0)
        assert p1 in before["closedPeriods"] or before["closedPeriods"] == []

        pv1 = _preview(c, h, p1)
        assert pv1["closable"] is True and pv1["alreadyClosed"] is False
        assert pv1["previewToken"].startswith("sha256:")
        closed1 = _close(c, h, p1, "一月关账", pv1["previewToken"])
        assert closed1.status_code == 201, closed1.text[:400]
        body1 = closed1.json()
        for key in ("income", "expense", "net", "carryNet", "closingNetWorth"):
            assert body1[key] == pv1[key]

        # 空月份：不在列表，但在顺序范围里可预览、可结账，金额为 0。
        assert p2 not in [i["period"] for i in _list(c, h)["items"]]
        pv2 = _preview(c, h, p2)
        assert pv2["closable"] is True
        assert pv2["transactionCount"] == 0
        assert pv2["carryNet"] == 0 and pv2["closingNetWorth"] == pv2["openingNetWorth"]
        assert _close(c, h, p2, "空月封存", pv2["previewToken"]).status_code == 201

        # 预览后数据变化 ⇒ 旧令牌必须被拒，且不落库。
        pv3 = _preview(c, h, p3)
        _tx(c, h, accounts, p3, "33.00", "expense", "预览后新增")
        stale = _close(c, h, p3, "旧令牌", pv3["previewToken"])
        _expect_code(stale, 409, "preview_stale", ("重新预览",))
        assert p3 not in _list(c, h)["closedPeriods"]

        pv3b = _preview(c, h, p3)
        closed3 = _close(c, h, p3, "三月关账", pv3b["previewToken"])
        assert closed3.status_code == 201, closed3.text[:400]
        for key in ("income", "expense", "net", "carryNet", "closingNetWorth"):
            assert closed3.json()[key] == pv3b[key]

        data = _list(c, h)
        assert {p1, p2, p3} <= set(data["closedPeriods"])
        assert _row(data, p2)["transactionCount"] == 0
        assert _row(data, p2)["closed"] is True
        assert future not in [i["period"] for i in data["items"]]

        assert _expect_code(_close(c, h, p1), 409, "period_already_closed", ("已结账",))
        assert _expect_code(_close(c, h, future), 409, "period_not_started", ("尚未开始",))

        vouchers = _journal(c, h, p1, "closing")["items"]
        assert vouchers and all(v["balanced"] for v in vouchers)
        tb = _trial(c, h, p3)
        assert tb["balanced"] is True
        pnl = [r for r in tb["rows"] if r["nature"] in ("income", "expense", "fx")]
        assert pnl and all(abs(r["balance"]) < 0.02 for r in pnl)


def test_forced_order_both_directions():
    with _client() as c:
        h, _personal, _lid = _headers(c)
        accounts = _accounts(c, h)
        p1, p2 = _period(-2), _period(-1)
        _tx(c, h, accounts, p1)
        _tx(c, h, accounts, p2)

        _expect_code(_close(c, h, p2), 409, "earlier_period_open", (p1,),
                     periods=[p1])
        assert _close(c, h, p1).status_code == 201
        assert _close(c, h, p2).status_code == 201
        _expect_code(c.delete(f"/api/closings/{p1}", headers=h), 409,
                     "later_period_closed", (p2,), periods=[p2])
        assert c.delete(f"/api/closings/{p2}", headers=h).status_code == 200

    with _client() as c:
        h, _personal, _lid = _headers(c)
        accounts = _accounts(c, h)
        p2, p3 = _period(-1), _period(0)
        _tx(c, h, accounts, p3)
        assert _close(c, h, p3).status_code == 201
        # 3 月先结后，再把 2 月变成可见 ⇒ 补结倒序被挡。
        _tx(c, h, accounts, p2)
        _expect_code(_close(c, h, p2), 409, "later_period_closed", (p3,))
        _expect_code(c.delete(f"/api/closings/{_period(-2)}", headers=h), 404,
                     "period_not_closed")


def test_reopen_edit_reclose_and_audit():
    with _client() as c:
        h, _personal, _lid = _headers(c)
        accounts = _accounts(c, h)
        p1, p2 = _period(-2), _period(-1)
        _tx(c, h, accounts, p1, "100.00", note="一月")
        tx2 = _tx(c, h, accounts, p2, "200.00", note="二月")
        assert _close(c, h, p1, "一月关账").status_code == 201
        pv2 = _preview(c, h, p2)
        assert _close(c, h, p2, "", pv2["previewToken"]).status_code == 201

        before_vouchers = _journal(c, h, p2, "closing")["items"]
        assert before_vouchers

        reopened = c.delete(f"/api/closings/{p2}", headers=h)
        assert reopened.status_code == 200, reopened.text[:400]
        assert reopened.json()["closedPeriods"] == [p1]
        assert _journal(c, h, p2, "closing")["items"] == []
        pnl = [r for r in _trial(c, h, p2)["rows"] if r["nature"] in ("income", "expense", "fx")]
        assert any(abs(r["balance"]) > 0.01 for r in pnl)
        assert p1 in _list(c, h)["closedPeriods"]

        patched = c.patch(f"/api/transactions/{tx2['id']}", headers=h,
                          json={"amount": "500.00", "note": "反结账后改账"})
        assert patched.status_code == 200, patched.text[:400]
        pv2b = _preview(c, h, p2)
        assert pv2b["carryIncome"] != pv2["carryIncome"]
        reclosed = _close(c, h, p2, "", pv2b["previewToken"])
        assert reclosed.status_code == 201, reclosed.text[:400]
        assert reclosed.json()["carryIncome"] == pv2b["carryIncome"]
        assert _journal(c, h, p2, "closing")["items"]

        r = c.get("/api/audit/logs", headers=h,
                  params={"targetType": "closing", "targetId": p2, "size": 50})
        assert r.status_code == 200, r.text[:300]
        rows = r.json()["items"]
        creates = [x for x in rows if x["action"] == "create"]
        deletes = [x for x in rows if x["action"] == "delete"]
        assert len(creates) >= 2 and len(deletes) >= 1
        assert all(x["targetType"] == "closing" and x["targetId"] == p2 for x in rows)
        assert all(x["userId"] and x["createdAt"] for x in rows)
        assert any("备注：（空）" in x["detail"] for x in creates)
        assert any("反结账" in x["detail"] and p2 in x["detail"] for x in deletes)


def test_sealing_matrix_and_ledger_replace_block():
    with _client() as c:
        h, _personal, _lid = _headers(c)
        accounts = _accounts(c, h)
        p1, p2 = _period(-2), _period(-1)
        live = _tx(c, h, accounts, p1, "100.00", note="封存样本")
        doomed = _tx(c, h, accounts, p1, "20.00", "expense", note="将进回收站")
        assert c.delete(f"/api/transactions/{doomed['id']}", headers=h).status_code == 200
        assert _close(c, h, p1).status_code == 201

        checks = [
            ("新增", c.post("/api/transactions", headers=h,
                            json=_tx_body(accounts, p1, "1.00"))),
            ("修改", c.patch(f"/api/transactions/{live['id']}", headers=h,
                             json={"note": "x"})),
            ("删除", c.delete(f"/api/transactions/{live['id']}", headers=h)),
            ("批量删除", c.post("/api/transactions/batch-delete", headers=h,
                                json={"ids": [live["id"]]})),
            ("批量恢复", c.post("/api/transactions/batch-restore", headers=h,
                                json={"ids": [doomed["id"]]})),
        ]
        for label, resp in checks:
            _expect_code(resp, 400, "", ("该期间已结账", "请先反结账", "#/closings"))
            assert "该期间已结账" in resp.json()["detail"], label

        # 批量导入：一行命中封存 ⇒ 整批 0 写入。
        before_open = len([t for t in c.get("/api/state", headers=h).json()["transactions"]
                           if t["date"].startswith(p2)])
        imported = c.post("/api/transactions/import", headers=h, json={"items": [
            _tx_body(accounts, p1, "1.00"),
            _tx_body(accounts, p2, "2.00"),
        ]})
        _expect_code(imported, 400, "", ("该期间已结账",))
        after_open = len([t for t in c.get("/api/state", headers=h).json()["transactions"]
                          if t["date"].startswith(p2)])
        assert after_open == before_open

        # 凭证写入口命中也拒绝。
        debit = _pick_funding(accounts)
        credit = _pick_category(accounts, "income")
        voucher = c.post("/api/vouchers", headers=h, json={
            "date": _day(p1, 6), "note": "封存后凭证",
            "lines": [
                {"accountId": debit["id"], "direction": "debit", "amount": "10.00"},
                {"accountId": credit["id"], "direction": "credit", "amount": "10.00"},
            ],
        })
        _expect_code(voucher, 400, "", ("该期间已结账",))

        # 收入分摊的唯一写流水出口同样继承守卫。
        liability = _pick_nature(accounts, "liability")
        income = _pick_category(accounts, "income")
        share = c.post("/api/income-share", headers=h, json={
            "name": "封存分摊", "totalAmount": "100.00", "periods": 2,
            "accountId": debit["id"], "liabilityAccountId": liability["id"],
            "incomeAccountId": income["id"], "receivedAt": _day(p1, 7),
            "startDate": _day(p1, 7),
        })
        _expect_code(share, 400, "", ("该期间已结账",))

        # 整本账导入 / 重置 / 清空都不得以「整体覆盖」绕过封存。
        exported = c.get("/api/state/export", headers=h)
        assert exported.status_code == 200
        zipped = c.post("/api/state/import", headers=h,
                        files={"file": ("backup.zip", exported.content, "application/zip")})
        _expect_code(zipped, 409, "ledger_has_closed_periods", ("逆序反结账",))
        _expect_code(c.post("/api/state/import_json", headers=h, json={"accounts": []}),
                     409, "ledger_has_closed_periods", ("逆序反结账",))
        _expect_code(c.post("/api/state/reset-demo", headers=h), 409,
                     "ledger_has_closed_periods", ("逆序反结账",))
        _expect_code(c.post("/api/state/clear", headers=h), 409,
                     "ledger_has_closed_periods", ("逆序反结账",))
        assert p1 in _list(c, h)["closedPeriods"]


def test_recompute_failure_rolls_back_close(monkeypatch):
    with _client() as c:
        h, _personal, _lid = _headers(c)
        accounts = _accounts(c, h)
        period = _period(-1)
        _tx(c, h, accounts, period, "88.00", note="失败回滚样本")
        before_closed = _list(c, h)["closedPeriods"]
        before_entries = _journal(c, h, period)["count"]

        original = journaling.rebuild_journal

        def boom(*args, **kwargs):
            raise RuntimeError("injected closing recompute failure")

        monkeypatch.setattr(journaling, "rebuild_journal", boom)
        failed = _close(c, h, period)
        assert failed.status_code >= 500, failed.text[:500]
        monkeypatch.setattr(journaling, "rebuild_journal", original)

        assert _list(c, h)["closedPeriods"] == before_closed
        assert _journal(c, h, period)["count"] == before_entries
        assert c.get("/api/transactions", headers=h).status_code == 200


def test_recompute_failure_rolls_back_reopen(monkeypatch):
    with _client() as c:
        h, _personal, _lid = _headers(c)
        accounts = _accounts(c, h)
        period = _period(-1)
        _tx(c, h, accounts, period, "66.00", note="反结账失败回滚样本")
        assert _close(c, h, period).status_code == 201
        before_closed = _list(c, h)["closedPeriods"]
        before_entries = _journal(c, h, period)["count"]

        original = journaling.rebuild_journal

        def boom(*args, **kwargs):
            raise RuntimeError("injected reopen recompute failure")

        monkeypatch.setattr(journaling, "rebuild_journal", boom)
        failed = c.delete(f"/api/closings/{period}", headers=h)
        assert failed.status_code >= 500, failed.text[:500]
        monkeypatch.setattr(journaling, "rebuild_journal", original)

        assert _list(c, h)["closedPeriods"] == before_closed
        assert _journal(c, h, period)["count"] == before_entries
        assert _expect_code(_close(c, h, period), 409,
                            "period_already_closed", ("已结账",))


def test_system_admin_is_not_a_ledger_closing_role():
    with _client() as c:
        owner_h, _personal, ledger_id = _headers(c)
        admin_name = f"sysadmin_{uuid.uuid4().hex[:6]}"
        reg = c.post("/api/auth/register", json={
            "username": admin_name, "password": "pass1234",
        })
        assert reg.status_code in (200, 201), reg.text[:400]
        admin_token = reg.json().get("token") or reg.json().get("accessToken")
        admin_id = c.get("/api/auth/me", headers={
            "Authorization": f"Bearer {admin_token}"}).json()["id"]

        with db.session() as session:
            row = session.execute(
                select(User).where(User.id == admin_id)).scalar_one()
            row.is_admin = True
            session.commit()

        added = c.post(f"/api/ledgers/{ledger_id}/members", headers=owner_h,
                       json={"username": admin_name, "role": "write"})
        assert added.status_code == 200, added.text[:400]

        period = _period(-1)
        admin_h = {"Authorization": f"Bearer {admin_token}", "X-Ledger-Id": ledger_id}
        data = _list(c, admin_h)
        assert data["permissions"] == {
            "role": "write", "canClose": False, "canReopen": False,
        }
        _expect_code(_close(c, admin_h, period), 403,
                     "closing_role_required", ("owner", "admin"))


def test_concurrent_close_only_one_wins():
    with _client() as c:
        h, _personal, ledger_id = _headers(c)
        accounts = _accounts(c, h)
        owner_id = c.get("/api/auth/me", headers=h).json()["id"]
        period = _period(-1)
        _tx(c, h, accounts, period, "123.00", note="并发结账样本")

        barrier = threading.Barrier(2)

        def worker() -> tuple[int, dict]:
            session = db.session()
            repos = Repositories(session, user_id=owner_id, ledger_id=ledger_id)
            try:
                barrier.wait(timeout=10)
                closing_service.close(repos, period, note="并发请求")
                session.commit()
                return 201, {"closed": period}
            except RepositoryError as exc:
                session.rollback()
                return exc.status_code, {"code": (exc.extra or {}).get("code"),
                                         "detail": exc.message}
            except Exception as exc:  # noqa: BLE001
                session.rollback()
                return 500, {"detail": str(exc)}
            finally:
                session.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker) for _ in range(2)]
            results = [future.result(timeout=30) for future in futures]

        statuses = sorted(status for status, _body in results)
        assert statuses == [201, 409], results
        loser = next(body for status, body in results if status == 409)
        assert loser.get("code") == "period_already_closed", loser
        assert _list(c, h)["closedPeriods"] == [period]
        assert len(_journal(c, h, period, "closing")["items"]) == 1


def test_plan_write_paths_obey_closing_seal():
    from app.modules.depreciation.services import plans as depreciation_service
    from app.modules.installment.services import plans as installment_service
    from app.modules.recurring.services import plans as recurring_service
    from app.services import plans as plan_service

    with _client() as c:
        h, _personal, ledger_id = _headers(c)
        accounts = _accounts(c, h)
        owner_id = c.get("/api/auth/me", headers=h).json()["id"]
        funding = _pick_funding(accounts)
        expense = _pick_category(accounts, "expense")
        fixed = _by_base(accounts, "e1_fixed")
        contra = _by_base(accounts, "e1_fixed_contra")
        period = _period(0)
        start = dt.date.today()
        assert _close(c, h, period).status_code == 201

        session = db.session()
        repos = Repositories(session, user_id=owner_id, ledger_id=ledger_id)
        try:
            inst = plan_service.create_installment(repos, {
                "name": "封存分期", "kind": "payment",
                "account_id": funding["id"], "total_amount": Decimal("200.00"),
                "periods": 2, "start_date": start, "interval": "monthly",
                "category": expense["id"], "currency": "CNY",
            })
            dep = plan_service.create_installment(repos, {
                "name": "封存折旧", "kind": "depreciation",
                "account_id": fixed["id"], "contra_account_id": contra["id"],
                "total_amount": Decimal("200.00"), "periods": 2,
                "start_date": start, "interval": "monthly",
                "fee_rate": Decimal("0"), "currency": "CNY",
            })
            rec = plan_service.create_recurring(repos, {
                "name": "封存定期", "tx_type": "expense",
                "account_id": funding["id"], "amount": Decimal("10.00"),
                "interval": "monthly", "start_date": start,
                "next_date": start, "periods": 0, "currency": "CNY",
                "category": expense["id"],
            })
            session.commit()
            inst_id, dep_id, rec_id = inst["id"], dep["id"], rec["id"]
        finally:
            session.close()

        def invoke(operation) -> RepositoryError | None:
            call_session = db.session()
            call_repos = Repositories(call_session, user_id=owner_id,
                                      ledger_id=ledger_id)
            try:
                operation(call_repos)
                call_session.commit()
                return None
            except RepositoryError as exc:
                call_session.rollback()
                return exc
            finally:
                call_session.close()

        calls = [
            ("分期记一期", lambda repos: installment_service.pay_installment_period(
                repos, inst_id, 1)),
            ("折旧计提", lambda repos: depreciation_service.accrue_depreciation_period(
                repos, dep_id, 1)),
            ("定期计划执行", lambda repos: recurring_service.execute_recurring_period(
                repos, rec_id)),
        ]
        for label, operation in calls:
            error = invoke(operation)
            assert error is not None, label
            assert error.status_code == 400, (label, error.message)
            assert "该期间已结账" in error.message and "请先反结账" in error.message, label

        state = c.get("/api/state", headers=h).json()
        assert state["transactions"] == []
