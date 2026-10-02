"""按期间循环记账的纯算法内核。

分期付款与折旧摊销共用「按期间排期 + 均摊推算」这一机制，
算法本身与业务类型无关，因此下沉核心层。

对应原前端 ``instSchedule``：把总额（含手续费）按 ``periods`` 均摊，
尾期用「总额 - 已分摊部分」兜底，保证各期之和严格等于总额。

2026-10-02 扩展：新增 ``ScheduleContext`` 协议和 ``calculate_next_date`` 纯函数，
供定期交易模块（recurring）按周期推算下一次执行日。同时扩展 ``_add_periods``
支持 ``weekly`` 和 ``yearly`` 两种周期。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from .cycles import make_date
from .money import from_micro, from_minor, round2, to_decimal

#: 分期间隔常量
MONTHLY = "monthly"
BIWEEKLY = "biweekly"
QUARTERLY = "quarterly"
WEEKLY = "weekly"
YEARLY = "yearly"

INTERVAL_LABELS = {
    MONTHLY: "按月",
    BIWEEKLY: "按双周",
    QUARTERLY: "按季",
    WEEKLY: "按周",
    YEARLY: "按年",
}


def _add_periods(start: dt.date, periods: int, mode: str) -> dt.date:
    """从起始日推进 ``periods`` 期后的日期（与原 ``addPeriods`` 语义一致）。"""
    if mode == BIWEEKLY:
        return start + dt.timedelta(days=14 * periods)
    if mode == WEEKLY:
        return start + dt.timedelta(days=7 * periods)
    if mode == QUARTERLY:
        return make_date(start.year, start.month - 1 + 3 * periods, start.day)
    if mode == YEARLY:
        return make_date(start.year + periods, start.month - 1, start.day)
    return make_date(start.year, start.month - 1 + periods, start.day)


@dataclass(frozen=True)
class ScheduleContext:
    """排期引擎的唯一输入——无论什么业务，只要给我这个上下文，我就能算出下一个日期。

    分期/折旧和定期交易都用同一个排期引擎，但它们的 ORM 模型不同。
    本协议把"排期所需的最小信息集"抽出来，让 ``calculate_next_date`` 不碰任何 ORM。
    """
    cycle: str
    next_date: dt.date
    start_date: dt.date


def calculate_next_date(ctx: ScheduleContext) -> dt.date:
    """纯函数：从当前执行日推算下一次执行日。

    内部复用 ``_add_periods``，处理月末对齐、季度/年度跨年等边界情况。
    """
    return _add_periods(ctx.next_date, 1, ctx.cycle)


def schedule(plan) -> list[dict]:
    """产出完整还款 / 计提计划表。

    :returns: ``[{index, principal, fee, total, dueDate, paid}, ...]``
    """
    n = max(1, int(plan.periods or 1))
    total = from_minor(plan.total_amount_minor)
    fee_rate = from_micro(plan.fee_rate_micro)
    paid_periods = int(plan.paid_periods or 0)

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
            "dueDate": _add_periods(plan.start_date, i, plan.interval),
            "paid": i <= paid_periods,
        })
    return rows


def summary(plan) -> dict:
    """计划的汇总视图。"""
    rows = schedule(plan)
    periods = max(1, int(plan.periods or 1))
    paid_periods = int(plan.paid_periods or 0)
    total = from_minor(plan.total_amount_minor)
    fee_rate = from_micro(plan.fee_rate_micro)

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
        "label": INTERVAL_LABELS.get(plan.interval, plan.interval),
    }


def fee_rate_from_percent(percent) -> Decimal:
    """把「百分比数字」转成小数汇率，如 1.5 -> 0.015。"""
    return to_decimal(percent) / 100