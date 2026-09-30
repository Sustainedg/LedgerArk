"""账户账单周期计算。

规则
----
账户有 ``cycleStartDay``（1-28）与 ``cycleEndDay``（1-31）两个字段：

* ``S <= E``（不跨月）：当月 S 号 -> 当月 E 号
* ``S >  E``（跨月）  ：当月 S 号 -> 次月 E 号
  例如信用卡 ``5 -> 4``，则 9 月 10 日属于 ``[8/5, 9/4]``，9 月 5 日属于 ``[9/5, 10/4]``

``E = 31`` 会兜底为该月最后一天（避免 2 月越界）。
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass, asdict

MAX_SAFE_START_DAY = 28   # 起始日上限，避免 2 月无 29/30/31
MAX_END_DAY = 31


# ------------------------------------------------------------------
# 日期工具（等价于 JS `new Date(y, m, d)` 的自动越界归一化）
# ------------------------------------------------------------------
def _normalize_ym(year: int, month0: int) -> tuple[int, int]:
    """把 0-based 月份归一化到合法范围，处理负数与溢出。"""
    return year + month0 // 12, month0 % 12


def days_in_month(year: int, month0: int) -> int:
    """某年某月（0-based，允许越界）的天数。"""
    y, m = _normalize_ym(year, month0)
    return calendar.monthrange(y, m + 1)[1]


def clamp_day(year: int, month0: int, day: int) -> int:
    """把日号夹到该月合法范围。"""
    return min(int(day), days_in_month(year, month0))


def make_date(year: int, month0: int, day: int) -> dt.date:
    """构造日期，自动处理月份越界与月末兜底。"""
    y, m = _normalize_ym(year, month0)
    return dt.date(y, m + 1, min(int(day), calendar.monthrange(y, m + 1)[1]))


def month_key(value: dt.date) -> str:
    """``2026-04`` —— 月度序列的键（字符串排序即时间序）。"""
    return f"{value.year:04d}-{value.month:02d}"


def month_label(value: dt.date) -> str:
    """``4月`` —— 月度序列的展示名（图表 x 轴）。"""
    return f"{value.month}月"


def shift_month(value: dt.date, months: int) -> dt.date:
    """按整月推进，日号归一到 1（月度序列用）。

    这三个函数原住在 ``modules/personal/domain/analytics.py``，2026-09-30 下沉到此
    —— 净资产月度序列（``services/balances.net_worth_series``）也要用，
    而核心层**不许** import 功能模块（``setup.cfg`` 的 ``core-no-modules``）。
    """
    return make_date(value.year, value.month - 1 + months, 1)


# ------------------------------------------------------------------
# 周期描述
# ------------------------------------------------------------------
@dataclass(frozen=True)
class Cycle:
    start: dt.date
    end: dt.date
    start_day: int
    end_day: int
    crosses_month: bool

    @property
    def label(self) -> str:
        s, e = self.start_day, self.end_day
        if not self.crosses_month:
            return f"每月 {s} 日 → {'月底' if e == 31 else str(e) + '日'}"
        return f"每月 {s} 日 → 次月 {e} 日"

    def to_dict(self) -> dict:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "startDay": self.start_day,
            "endDay": self.end_day,
            "crossesMonth": self.crosses_month,
            "label": self.label,
        }

    def contains(self, value: dt.date) -> bool:
        return self.start <= value <= self.end


def _days_of(account) -> tuple[int, int]:
    """读取并校正账户的周期起止日。"""
    start = int(getattr(account, "cycle_start_day", None)
                or (account.get("cycleStartDay") if isinstance(account, dict) else 1) or 1)
    end = int(getattr(account, "cycle_end_day", None)
              or (account.get("cycleEndDay") if isinstance(account, dict) else 31) or 31)
    return (
        min(MAX_SAFE_START_DAY, max(1, start)),
        min(MAX_END_DAY, max(1, end)),
    )


def cycle_of(account, ref_date: dt.date | None = None) -> Cycle:
    """求 ``ref_date`` 落在哪个账单周期内。"""
    ref = ref_date or dt.date.today()
    if isinstance(ref, dt.datetime):
        ref = ref.date()

    s, e = _days_of(account)
    y, m0, day = ref.year, ref.month - 1, ref.day

    if s <= e:
        if day < s:
            # 还没进入本月周期 → 归属上一周期
            return Cycle(
                start=make_date(y, m0 - 1, clamp_day(y, m0 - 1, s)),
                end=make_date(y, m0 - 1, clamp_day(y, m0 - 1, e)),
                start_day=s, end_day=e, crosses_month=False,
            )
        return Cycle(
            start=make_date(y, m0, clamp_day(y, m0, s)),
            end=make_date(y, m0, clamp_day(y, m0, e)),
            start_day=s, end_day=e, crosses_month=False,
        )

    # 跨月
    if day >= s:
        return Cycle(
            start=make_date(y, m0, s),
            end=make_date(y, m0 + 1, clamp_day(y, m0 + 1, e)),
            start_day=s, end_day=e, crosses_month=True,
        )
    return Cycle(
        start=make_date(y, m0 - 1, s),
        end=make_date(y, m0, clamp_day(y, m0, e)),
        start_day=s, end_day=e, crosses_month=True,
    )


def cycle_range_label(account) -> str:
    """人类可读的周期描述，如「每月 5 日 → 次月 4 日」。"""
    return cycle_of(account, dt.date.today()).label


def previous_cycle(account, ref_date: dt.date | None = None) -> Cycle:
    """``ref_date`` 所在周期的**上一个**周期。

    ⚠️ 锚点必须落在当前周期**之外**（``start - 1``），不能用 ``end - 1``：
    ``end - 1`` 仍然落在本周期内，``cycle_of`` 会原样返回当期本身 ——
    表现为「上一期」与「本期」显示成同一个区间。跨月周期（如 5→4）同理。
    """
    cur = cycle_of(account, ref_date)
    return cycle_of(account, cur.start - dt.timedelta(days=1))


def next_cycle(account, ref_date: dt.date | None = None) -> Cycle:
    """``ref_date`` 所在周期的**下一个**周期（锚点同理取 ``end + 1``）。"""
    cur = cycle_of(account, ref_date)
    return cycle_of(account, cur.end + dt.timedelta(days=1))


def cycle_progress(account, ref_date: dt.date | None = None) -> dict:
    """当前周期进度，供仪表盘展示。"""
    ref = ref_date or dt.date.today()
    cur = cycle_of(account, ref)
    total = max(1, (cur.end - cur.start).days + 1)
    elapsed = min(total, max(0, (ref - cur.start).days + 1))
    return {
        **cur.to_dict(),
        "daysTotal": total,
        "daysElapsed": elapsed,
        "daysLeft": max(0, (cur.end - ref).days),
        "percent": round(elapsed / total * 100, 1),
    }

# ------------------------------------------------------------------
# 预设周期解析
# ------------------------------------------------------------------
def resolve_period(
    period: str | None,
    date_from: dt.date | None,
    date_to: dt.date | None,
    today: dt.date | None = None,
) -> tuple[dt.date | None, dt.date | None]:
    """按预设周期解析区间。

    支持 month / 3m / year / custom / all 等预设值，
    将其转换为具体的日期区间。custom / all 或已提供 date_from/date_to 时
    直接返回原始值。
    """
    today = today or dt.date.today()
    if date_from or date_to or period in ("custom", "all", None):
        return date_from, date_to
    if period == "month":
        return today.replace(day=1), today
    if period == "3m":
        return make_date(today.year, today.month - 1 - 2, 1), today
    if period == "year":
        return today.replace(month=1, day=1), today
    return date_from, date_to
