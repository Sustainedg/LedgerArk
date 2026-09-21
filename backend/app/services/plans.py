"""按期间循环记账的服务层内核。

``due_soon`` 从个人模块下沉到核心层，因为 personal 的待办要调它，
而 personal 不能 import 分期模块（``modules-no-cross`` 契约）。
"""
from __future__ import annotations

import datetime as dt

from ..domain.plans import schedule


def kind_of(plan) -> str:
    """返回计划的种类（payment / depreciation），老库默认 payment。"""
    return getattr(plan, "kind", None) or "payment"


def due_soon(plan, ref_date: dt.date | None = None, within_days: int = 7) -> dict | None:
    """若下一期在 ``within_days`` 天内（或已逾期）到期，返回提醒项。

    折旧计划（``kind="depreciation"``）不进待办 —— 它没有到期 / 逾期的概念。
    """
    if kind_of(plan) != "payment":
        return None
    ref = ref_date or dt.date.today()
    next_row = next((r for r in schedule(plan) if not r["paid"]), None)
    if next_row is None:
        return None
    days = (next_row["dueDate"] - ref).days
    if days > within_days:
        return None
    return {
        "installmentId": plan.id,
        "name": plan.name,
        "dueDate": next_row["dueDate"].isoformat(),
        "days": days,
        "overdue": days < 0,
        "period": next_row["index"],
        "periods": int(plan.periods or 0),
        "amount": next_row["total"],
        "currency": plan.currency,
    }