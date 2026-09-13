"""分期付款计划推算。

对应原前端 ``instSchedule``：把总额（含手续费）按 ``periods`` 均摊，
尾期用「总额 - 已分摊部分」兜底，保证各期之和严格等于总额。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from .money import from_micro, round2, to_decimal

#: 分期间隔常量
MONTHLY = "monthly"
BIWEEKLY = "biweekly"
QUARTERLY = "quarterly"

INTERVAL_LABELS = {
    MONTHLY: "按月",
    BIWEEKLY: "按双周",
    QUARTERLY: "按季",
}


def _add_periods(start: dt.date, periods: int, mode: str) -> dt.date:
    """从起始日推进 ``periods`` 期后的日期（与原 ``addPeriods`` 语义一致）。"""
    if mode == BIWEEKLY:
        return start + dt.timedelta(days=14 * periods)
    if mode == QUARTERLY:
        return _add_months_clamped(start, 3 * periods)
    return _add_months_clamped(start, periods)


def _add_months_clamped(value: dt.date, months: int) -> dt.date:
    """按月推进，日号超出目标月天数时兜底到月末。"""
    total = (value.year * 12 + value.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    import calendar

    day = min(value.day, calendar.monthrange(year, month)[1])
    return dt.date(year, month, day)


def schedule(installment) -> list[dict]:
    """产出完整还款计划表。

    :returns: ``[{index, principal, fee, total, dueDate, paid}, ...]``
    """
    n = max(1, int(installment.periods or 1))
    total = to_decimal(installment.total_amount_minor) / 100
    fee_rate = from_micro(installment.fee_rate_micro)
    paid_periods = int(installment.paid_periods or 0)

    per_principal = round2(total / n)
    fee_total = round2(total * fee_rate)
    per_fee = round2(fee_total / n)

    rows: list[dict] = []
    for i in range(1, n + 1):
        is_last = i == n
        principal = (
            round2(total - per_principal * (n - 1)) if is_last else per_principal
        )
        fee = round2(fee_total - per_fee * (n - 1)) if is_last else per_fee
        rows.append({
            "index": i,
            "principal": principal,
            "fee": fee,
            "total": round2(principal + fee),
            "dueDate": _add_periods(installment.start_date, i, installment.interval),
            "paid": i <= paid_periods,
        })
    return rows


def summary(installment) -> dict:
    """分期计划的汇总视图。"""
    rows = schedule(installment)
    periods = max(1, int(installment.periods or 1))
    paid_periods = int(installment.paid_periods or 0)
    total = to_decimal(installment.total_amount_minor) / 100
    fee_rate = from_micro(installment.fee_rate_micro)

    paid_sum = sum((r["total"] for r in rows if r["paid"]), Decimal("0"))
    grand_total = round2(total + round2(total * fee_rate))
    remain = round2(grand_total - paid_sum)
    next_row = next((r for r in rows if not r["paid"]), None)

    return {
        "rows": rows,
        "periods": periods,
        "paidPeriods": paid_periods,
        "totalAmount": total,
        "feeRate": fee_rate,
        "feeRatePercent": round2(fee_rate * 100),
        "grandTotal": grand_total,
        "paidSum": round2(paid_sum),
        "remainSum": remain,
        "percent": round(paid_periods / periods * 100),
        "perPeriod": rows[0]["total"] if rows else Decimal("0"),
        "nextDue": next_row["dueDate"].isoformat() if next_row else None,
        "nextPeriod": next_row["index"] if next_row else None,
        "nextAmount": next_row["total"] if next_row else None,
        "label": INTERVAL_LABELS.get(installment.interval, installment.interval),
    }


def due_soon(installment, ref_date: dt.date | None = None, within_days: int = 7) -> dict | None:
    """若下一期在 ``within_days`` 天内（或已逾期）到期，返回提醒项。"""
    ref = ref_date or dt.date.today()
    next_row = next((r for r in schedule(installment) if not r["paid"]), None)
    if next_row is None:
        return None
    days = (next_row["dueDate"] - ref).days
    if days > within_days:
        return None
    return {
        "installmentId": installment.id,
        "name": installment.name,
        "dueDate": next_row["dueDate"].isoformat(),
        "days": days,
        "overdue": days < 0,
        "period": next_row["index"],
        "periods": int(installment.periods or 0),
        "amount": next_row["total"],
        "currency": installment.currency,
    }


def fee_rate_from_percent(percent) -> Decimal:
    """把「百分比数字」转成小数汇率，如 1.5 -> 0.015。"""
    return to_decimal(percent) / 100
