"""月末结账：期间工具 + 损益结转计划 + 结转凭证（纯函数，零 IO）。

结账是什么
----------
一次月末结账做两件事：

1. **封存期间** —— 该自然月内的流水不能再增删改恢复（守卫在
   ``services/closing.assert_period_open``，本模块只提供期间字符串工具）；
2. **结转损益** —— 把损益类科目（``gl_income`` 收入汇总 / ``gl_expense``
   费用汇总 / ``gl_fx`` 汇兑损益）的余额结转到 ``gl_closing``（结转损益）权益科目，
   使这些科目在**该期末**归零。这是复式记账里「本期利润进权益」那一步。

两条不可动摇的口径
------------------
**① 结转额必须与分录行逐分相等。**
结转的用途是把 gl_income / gl_expense / gl_fx 的余额对冲成 0，所以金额只能取
``transactions.base_amount_minor``（写库时按**交易日**汇率冻结的那个数）与
``double_entry.exchange_gain_minor``（生成 gl_fx 行的同一个算式）。
换成统计页那套「按当前中间价重估」的口径，结账后科目就会留下残额 ——
不报错，只是试算平衡表里永远挂着余额。

**② 结转额取「累计未结转额」，不是「本期发生额」。**
计划按期间升序推进，每遇到一个已结账期间就把累计额结转掉并清零。
连续逐月结账时两者等价；中间漏结了一个月，下一次结账会把漏掉的部分一并结转，
而不是把它永久留在损益科目里。``sweepsEarlier`` 标记的就是这种情况。

金额一律用**最小单位整数**，与库内其它地方一致。
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Callable, Iterable, Mapping, Sequence

from .double_entry import (
    CLOSING,
    CLOSING_PREFIX,
    CREDIT,
    DEBIT,
    GL_CLOSING,
    GL_EXPENSE,
    GL_FX,
    GL_INCOME,
    exchange_gain_minor,
    line,
)

#: 会计期间格式：自然月 ``YYYY-MM``
PERIOD_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

#: 结账时用的本位币汇率（本位币折本位币恒为 1）
BASE_RATE_MICRO = 1_000_000

#: 交易类型常量（与 domain/balances 对齐，这里不 import 以避免同层循环引用）
EXPENSE = "expense"
INCOME = "income"
EXCHANGE = "exchange"

#: 结转计划的三个金额桶：(本期发生额 / 本次结转额) 的键
_BUCKETS = ("income", "expense", "fxGain", "fxLoss")


# ------------------------------------------------------------------
# 期间工具
# ------------------------------------------------------------------
def parse_period(value: str) -> tuple[int, int]:
    """``"2026-08"`` -> ``(2026, 8)``；格式不对抛 ``ValueError``。"""
    match = PERIOD_RE.match(str(value or "").strip())
    if match is None:
        raise ValueError(f"期间格式应为 YYYY-MM，收到：{value!r}")
    return int(match.group(1)), int(match.group(2))


def is_valid_period(value: str) -> bool:
    try:
        parse_period(value)
    except ValueError:
        return False
    return True


def period_of(value: dt.date) -> str:
    """日期 -> 其所属会计期间。"""
    return f"{value.year:04d}-{value.month:02d}"


def period_bounds(period: str) -> tuple[dt.date, dt.date]:
    """期间的起止日（含）。"""
    year, month = parse_period(period)
    start = dt.date(year, month, 1)
    if month == 12:
        end = dt.date(year, 12, 31)
    else:
        end = dt.date(year, month + 1, 1) - dt.timedelta(days=1)
    return start, end


def period_label(period: str) -> str:
    year, month = parse_period(period)
    return f"{year} 年 {month} 月"


def periods_of(dates: Iterable[dt.date]) -> list[str]:
    """一批日期的所属期间，升序去重。"""
    return sorted({period_of(d) for d in dates if d is not None})


def current_period(today: dt.date | None = None) -> str:
    return period_of(today or dt.date.today())


# ------------------------------------------------------------------
# 结转计划
# ------------------------------------------------------------------
def _empty_bucket() -> dict:
    return {key: 0 for key in _BUCKETS}


def schedule(
    accounts: Sequence,
    transactions: Iterable,
    *,
    base_currency: str,
    rate_for: Callable[[str, dt.date | None], int],
    closed_periods: Iterable[str] = (),
) -> list[dict]:
    """按月生成结转计划：每期的损益发生额 + 本次实际结转额。

    :param closed_periods: 视为**已结账**的期间集合。预览「尚未结账的某月」时
        把它临时并进来，就能得到「如果现在结账，会结转多少」——
        预览与落库因此共用同一段代码，不会出现两套口径。
    :return: 按期间升序，每项::

        {
          "period": "2026-08",
          "label": "2026 年 8 月",
          "start": date, "end": date,
          "transactionCount": 12,
          # 本期发生额（分身本位币最小单位，含汇兑损益的两个方向）
          "flows":     {"income","expense","fxGain","fxLoss"},
          "closed":    True,
          # 只有 closed=True 才有：本次结转出去的金额（累计未结转额）
          "carry":     {"income","expense","fxGain","fxLoss"},
          "sweepsEarlier": False,   # 结转额 > 本期发生额 = 顺带结掉了更早的未结账期间
          "sweptPeriods": [],       # 顺带结掉的那些更早期间（界面据此提示用户）
        }

    注意 ``flows`` / ``carry`` 都是**本位币最小单位**（方向由分录行表达的原始正数），
    与分录行一一对应，可直接相减校验。
    """
    account_map = {a.id: a for a in accounts}
    flows: dict[str, dict] = {}

    def slot(period: str) -> dict:
        return flows.setdefault(period, {**_empty_bucket(), "count": 0})

    for tx in transactions:
        bucket = slot(period_of(tx.date))
        bucket["count"] += 1
        amount = int(tx.base_amount_minor or 0)
        if tx.type == INCOME:
            bucket["income"] += amount
        elif tx.type == EXPENSE:
            bucket["expense"] += amount
        elif tx.type == EXCHANGE:
            # 兑币的损益在 gl_fx 上：正 = 收益（贷）、负 = 损失（借）
            gain = exchange_gain_minor(
                tx,
                account_map.get(tx.to_account_id) if tx.to_account_id else None,
                rate_for,
                base_currency=base_currency,
            )
            if gain > 0:
                bucket["fxGain"] += gain
            elif gain < 0:
                bucket["fxLoss"] += -gain

    closed = set(closed_periods or ())
    # 已结账但一条流水都没有的期间也要出现在计划里（空凭证会跳过，但期间状态要可见）
    for period in closed:
        slot(period)

    pending = _empty_bucket()
    pending_periods: list[str] = []
    out: list[dict] = []
    for period in sorted(flows):
        bucket = flows[period]
        for key in _BUCKETS:
            pending[key] += bucket[key]
        if bucket["count"]:
            pending_periods.append(period)
        start, end = period_bounds(period)
        item = {
            "period": period,
            "label": period_label(period),
            "start": start,
            "end": end,
            "transactionCount": bucket["count"],
            "flows": {key: bucket[key] for key in _BUCKETS},
            "closed": period in closed,
            "carry": None,
            "sweepsEarlier": False,
            "sweptPeriods": [],
        }
        if item["closed"]:
            item["carry"] = {key: pending[key] for key in _BUCKETS}
            # 结转额 ≠ 本期发生额 => 之前有期间没结账，这次一并结转了
            item["sweepsEarlier"] = any(
                item["carry"][key] != bucket[key] for key in _BUCKETS
            )
            item["sweptPeriods"] = [p for p in pending_periods if p != period]
            pending = _empty_bucket()
            pending_periods = []
        out.append(item)
    return out


def find(schedule_rows: Sequence[Mapping], period: str) -> dict | None:
    """从计划里取出某个期间的那一项。"""
    for row in schedule_rows:
        if row["period"] == period:
            return dict(row)
    return None


def net_minor(bucket: Mapping[str, int] | None) -> int:
    """损益净额（最小单位，正 = 利润）：收入 + 汇兑收益 − 费用 − 汇兑损失。"""
    if not bucket:
        return 0
    return (bucket.get("income", 0) + bucket.get("fxGain", 0)
            - bucket.get("expense", 0) - bucket.get("fxLoss", 0))


# ------------------------------------------------------------------
# 结转凭证
# ------------------------------------------------------------------
def entries_from_schedule(
    schedule_rows: Sequence[Mapping],
    *,
    base_currency: str,
) -> list[dict]:
    """把结转计划变成凭证（``source_type="closing"``）。

    一张凭证四类行，全部折本位币、汇率恒为 1：

    ==============  ======  ==========================  ==========================
    科目            方向    借贷金额                    作用
    ==============  ======  ==========================  ==========================
    gl_income       借      +本期收入累计                对冲原来贷方的收入余额
    gl_expense      贷      −本期费用累计                对冲原来借方的费用余额
    gl_fx           看符号   ±汇兑损益净额               对冲原来方向相反的汇兑损益
    gl_closing      看符号   差额                       利润进权益（贷方 = 增加）
    ==============  ======  ==========================  ==========================

    借贷必然自平：前三条之和 = 本期损益，第四条取它的相反数。
    三个金额全为 0 的期间不生成凭证（空凭证只会污染凭证明细页）。
    """
    out: list[dict] = []
    for item in schedule_rows:
        carry = item.get("carry")
        if not carry:
            continue
        income = int(carry.get("income", 0))
        expense = int(carry.get("expense", 0))
        fx = int(carry.get("fxGain", 0)) - int(carry.get("fxLoss", 0))
        if not (income or expense or fx):
            continue

        lines: list[dict] = []
        if income:
            lines.append(line(GL_INCOME, DEBIT, base_currency, income,
                              income, BASE_RATE_MICRO))
        if expense:
            lines.append(line(GL_EXPENSE, CREDIT, base_currency, expense,
                              -expense, BASE_RATE_MICRO))
        if fx:
            # gl_fx 原来的符号是「收益贷记」，结转必须反过来：收益时借记
            direction = DEBIT if fx > 0 else CREDIT
            amount = abs(fx)
            lines.append(line(GL_FX, direction, base_currency, amount,
                              amount if fx > 0 else -amount, BASE_RATE_MICRO))

        profit = income - expense + fx
        equity_signed = -profit
        if equity_signed:
            direction = DEBIT if equity_signed > 0 else CREDIT
            lines.append(line(GL_CLOSING, direction, base_currency,
                              abs(equity_signed), equity_signed, BASE_RATE_MICRO))

        out.append({
            "source_type": CLOSING,
            "source_id": CLOSING_PREFIX + item["period"],
            "date": item["end"],
            "description": f"月末结账 · {item['label']} 结转损益",
            "lines": lines,
        })
    return out


def closing_entries(
    accounts: Sequence,
    transactions: Iterable,
    *,
    base_currency: str,
    rate_for: Callable[[str, dt.date | None], int],
    closed_periods: Iterable[str] = (),
) -> list[dict]:
    """:func:`schedule` + :func:`entries_from_schedule` 的便捷组合。"""
    return entries_from_schedule(
        schedule(accounts, transactions,
                 base_currency=base_currency, rate_for=rate_for,
                 closed_periods=closed_periods),
        base_currency=base_currency,
    )
