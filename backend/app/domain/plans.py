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

# ------------------------------------------------------------------
# 还款方式（房贷等带利息的分期在此分派算式）
# ------------------------------------------------------------------
#: 均摊（历史语义）：本金均摊，费率按「全程总费率」一次算总手续费再均摊。
FLAT = "flat"
#: 等额本息：每期还款额固定，利息按剩余本金计，前期利息多、本金少。
EQUAL_PAYMENT = "equal_payment"
#: 等额本金：每期本金固定，利息按剩余本金计，月供逐期递减。
EQUAL_PRINCIPAL = "equal_principal"
#: 先息后本：前期只还利息，末期一次性还本 + 末期利息。
INTEREST_FIRST = "interest_first"

#: 还款方式目录（meta 下发 + prepare_plan 校验的唯一真相源）。
REPAY_METHODS: dict[str, str] = {
    FLAT: "均摊",
    EQUAL_PAYMENT: "等额本息",
    EQUAL_PRINCIPAL: "等额本金",
    INTEREST_FIRST: "先息后本",
}

#: 每种周期一年含多少期 —— 贷款类方式把「年利率」拆成期利率用。
_PERIODS_PER_YEAR = {
    MONTHLY: 12,
    BIWEEKLY: 26,
    WEEKLY: 52,
    QUARTERLY: 4,
    YEARLY: 1,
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


def _row(index: int, principal: Decimal, fee: Decimal, due_date: dt.date, paid: bool) -> dict:
    return {
        "index": index,
        "principal": principal,
        "fee": fee,
        "total": round2(principal + fee),
        "dueDate": due_date,
        "paid": paid,
    }


def schedule(plan) -> list[dict]:
    """产出完整还款 / 计提计划表。

    :returns: ``[{index, principal, fee, total, dueDate, paid}, ...]``

    按 ``repay_method`` 分派算式：

    * ``flat``（均摊，历史默认）：本金均摊；``fee_rate`` 是**全程总费率**，
      总手续费一次算出再均摊到各期。
    * ``equal_payment``（等额本息）：每期还款额 ``A = P·r(1+r)^n / ((1+r)^n - 1)``；
      ``fee_rate`` 是**年利率**，按周期拆成期利率 ``r``，利息按剩余本金逐期计。
    * ``equal_principal``（等额本金）：每期本金固定，利息按剩余本金逐期计，
      月供逐期递减。
    * ``interest_first``（先息后本）：前 ``n-1`` 期只还利息，末期一次还本 + 末期利息。
    """
    n = max(1, int(plan.periods or 1))
    total = from_minor(plan.total_amount_minor)
    rate = from_micro(plan.fee_rate_micro)
    paid_periods = int(plan.paid_periods or 0)
    method = getattr(plan, "repay_method", None) or FLAT

    def due(i: int) -> dt.date:
        return _add_periods(plan.start_date, i, plan.interval)

    if method == FLAT:
        per_principal = round2(total / n)
        fee_total = round2(total * rate)
        per_fee = round2(fee_total / n)
        return [
            _row(
                i,
                round2(total - per_principal * (n - 1)) if i == n else per_principal,
                round2(fee_total - per_fee * (n - 1)) if i == n else per_fee,
                due(i),
                i <= paid_periods,
            )
            for i in range(1, n + 1)
        ]

    #: 贷款类方式：年利率 → 期利率（月供按 r/12，季度按 r/4，以此类推）
    r = rate / _PERIODS_PER_YEAR.get(plan.interval, 12)

    if method == EQUAL_PRINCIPAL:
        per = round2(total / n)
        return [
            _row(
                i,
                round2(total - per * (n - 1)) if i == n else per,
                round2(round2(total - per * (i - 1)) * r),
                due(i),
                i <= paid_periods,
            )
            for i in range(1, n + 1)
        ]

    if method == EQUAL_PAYMENT:
        if r == 0:
            payment = round2(total / n)
        else:
            growth = (Decimal(1) + r) ** n
            payment = round2(total * r * growth / (growth - Decimal(1)))
        rows: list[dict] = []
        remain = total
        for i in range(1, n + 1):
            if i == n:
                principal = round2(remain)
                fee = round2(payment - principal)
            else:
                fee = round2(remain * r)
                principal = round2(payment - fee)
                remain = round2(remain - principal)
            rows.append(_row(i, principal, fee, due(i), i <= paid_periods))
        return rows

    # INTEREST_FIRST：前期只还息，末期一次还本
    fee = round2(total * r)
    return [
        _row(i, total if i == n else Decimal("0"), fee, due(i), i <= paid_periods)
        for i in range(1, n + 1)
    ]


def summary(plan) -> dict:
    """计划的汇总视图。"""
    rows = schedule(plan)
    periods = max(1, int(plan.periods or 1))
    paid_periods = int(plan.paid_periods or 0)
    total = from_minor(plan.total_amount_minor)
    fee_rate = from_micro(plan.fee_rate_micro)

    paid_sum = sum((r["total"] for r in rows if r["paid"]), Decimal("0"))
    #: 利息总额一律从排期表回算（而非 total*rate）—— 贷款类方式的利息
    #: 是逐期按剩余本金计的，只有排期表自己知道准确值；flat 的各期 fee
    #: 之和也恰好等于 round2(total*rate)，两种口径因此不会漂。
    fee_total = sum((r["fee"] for r in rows), Decimal("0"))
    grand_total = round2(total + fee_total)
    remain = round2(grand_total - paid_sum)
    next_row = next((r for r in rows if not r["paid"]), None)

    return {
        "rows": rows,
        "periods": periods,
        "paidPeriods": paid_periods,
        "repayMethod": getattr(plan, "repay_method", None) or FLAT,
        "totalAmount": total,
        "feeRate": fee_rate,
        "feeRatePercent": round2(fee_rate * 100),
        "interestTotal": round2(fee_total),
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