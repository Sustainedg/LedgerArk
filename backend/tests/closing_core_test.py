"""月末结账纯规则：顺序、反结账顺序、预览令牌、角色（表驱动）。

不读数据库、不起服务；先把最容易写错且最应只写一份的判据钉住。
"""
from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from app.domain import closing as C
from app.domain.ledger_roles import ROLE_RANK, can_manage_closing, role_at_least
from app.schemas.contracts import PeriodClosingIn

TODAY = dt.date(2026, 11, 7)


@pytest.mark.parametrize(
    ("period", "closed", "visible", "code", "periods"),
    [
        ("2026-02", {"2026-01"}, {"2026-01", "2026-02"}, None, []),
        ("2026-03", set(), {"2026-02", "2026-03"}, "earlier_period_open", ["2026-02"]),
        ("2026-02", {"2026-03"}, {"2026-02", "2026-03"}, "later_period_closed", ["2026-03"]),
        ("2026-01", {"2026-01"}, {"2026-01"}, "period_already_closed", []),
        ("2026-12", set(), {"2026-11"}, "period_not_started", []),
    ],
)
def test_close_order(period, closed, visible, code, periods):
    decision = C.evaluate_close_order(period, closed, visible, TODAY)
    assert decision["allowed"] is (code is None)
    assert decision["code"] == code
    assert decision["periods"] == periods


def test_close_order_checks_earlier_before_later():
    """两个方向同时命中时先报「更早未结账」，补结倒序不会掩盖跳月。"""
    decision = C.evaluate_close_order(
        "2026-03", {"2026-05"}, {"2026-01", "2026-03", "2026-05"}, TODAY)
    assert decision["code"] == "earlier_period_open"
    assert decision["periods"] == ["2026-01"]


@pytest.mark.parametrize(
    ("period", "closed", "visible", "code", "periods"),
    [
        ("2026-03", {"2026-02", "2026-03"}, {"2026-02", "2026-03"}, None, []),
        ("2026-02", {"2026-02", "2026-03"}, {"2026-02", "2026-03"},
         "later_period_closed", ["2026-03"]),
        ("2026-01", set(), {"2026-01"}, "period_not_closed", []),
        # 已结账但不可见的期间不应阻塞可见期间的反结账。
        ("2026-02", {"2026-02", "2027-01"}, {"2026-02"}, None, []),
    ],
)
def test_reopen_order(period, closed, visible, code, periods):
    decision = C.evaluate_reopen_order(period, closed, visible)
    assert decision["allowed"] is (code is None)
    assert decision["code"] == code
    assert decision["periods"] == periods


def test_preview_token_is_canonical_and_sensitive():
    snapshot = {
        "period": "2026-10", "periodStart": "2026-10-01", "periodEnd": "2026-10-31",
        "transactionCount": 3, "income": 100.0, "expense": 40.0, "net": 60.0,
        "fxGain": 0.0, "fxLoss": 0.0, "fxNet": 0.0,
        "carryIncome": 100.0, "carryExpense": 40.0, "carryNet": 60.0,
        "openingNetWorth": 1000.0, "closingNetWorth": 1060.0,
        "sweptPeriods": ["2026-09", "2026-08"],
    }
    a = C.preview_token(snapshot, {"2026-07", "2026-06"})
    b = C.preview_token({**snapshot, "sweptPeriods": ["2026-08", "2026-09"]},
                        {"2026-06", "2026-07"})
    assert a == b and a.startswith("sha256:")
    assert C.preview_token({**snapshot, "carryNet": 60.01}, {"2026-06", "2026-07"}) != a
    assert C.preview_token(snapshot, {"2026-06"}) != a


def test_ledger_role_truth_table():
    assert ROLE_RANK == {"read": 0, "write": 1, "admin": 2, "owner": 3}
    cases = [
        ("owner", True), ("admin", True), ("write", False),
        ("read", False), (None, False), ("unknown", False),
    ]
    for role, expected in cases:
        assert can_manage_closing(role) is expected
    assert role_at_least("owner", "admin")
    assert role_at_least("admin", "write")
    assert not role_at_least("read", "write")


def test_closing_dto_strips_note_and_rejects_overlong():
    assert PeriodClosingIn(period="2026-11", note="  关账  ").note == "关账"
    with pytest.raises(ValidationError):
        PeriodClosingIn(period="2026-11", note="x" * 201)
    with pytest.raises(ValidationError):
        PeriodClosingIn(period="2026-13")
