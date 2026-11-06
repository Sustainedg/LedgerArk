# AI生成
"""增量重算的**影响范围判定**与**缝不变量校验**（纯函数，零 IO）。

为什么单独一层
--------------
PRD 把「最早受影响月份」定成了产品规则，而规则一旦写进 service，就只能靠
起服务 + 造数据来验证。本模块把它做成 `(变更描述, 期间事实) -> 范围` 的纯函数，
于是 AC-1…AC-5 全部可以写成不碰库、不起服务的表驱动单测。

三条不可动摇的口径
------------------
1. **原日期与新日期都算影响。** 一笔流水从 7 月改到 6 月，6 月与 7 月都受影响；
   从 5 月改到 6 月，最早受影响的是 5 月。实现上就是同时收集 ``before_period``
   与 ``after_period``，不区分方向。
2. **终点取全局最新，不是受影响流水的最新月。** 改 6 月的数据必须把 6 月之后
   所有月份的余额承接算下去。终点 = ``max(最新流水月, 最新已结账月, 登记的派生期间)``。
3. **判定拿不准一律 GLOBAL（fail-closed）。** 见 :data:`GLOBAL_REASONS`。
   「猜一个更短的区间」的表现是范围提示看着合理、结果却少了几个月的修正，
   而且不报错 —— 比报错危险得多。

本模块同时承载**运行时缝不变量**的判定（:func:`assert_seam_invariants`）：
它是重算结束、提交之前的那道闸门，也是「增量正确」唯一能在运行期自证的证据。
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from .closing import period_of

#: 影响级别
LOCAL = "local"
GLOBAL = "global"

#: 全量重算的原因码**闭集**（与 ``schemas.contracts.RecomputeReason``、
#: 前端文案表一一对应，三处缺一即拒绝合并 —— 由测试断言）。
BASE_CURRENCY_CHANGED = "base_currency_changed"
COST_METHOD_CHANGED = "cost_method_changed"
OPENING_BALANCE_CHANGED = "opening_balance_changed"
ACCOUNT_STRUCTURE_CHANGED = "account_structure_changed"
FX_RATE_CHANGED = "fx_rate_changed"
BOUNDARY_UNRESOLVABLE = "boundary_unresolvable"
CHECKPOINT_INVALID = "checkpoint_invalid"
MAINTENANCE_FORCED = "maintenance_forced"

GLOBAL_REASONS: frozenset[str] = frozenset({
    BASE_CURRENCY_CHANGED,
    COST_METHOD_CHANGED,
    OPENING_BALANCE_CHANGED,
    ACCOUNT_STRUCTURE_CHANGED,
    FX_RATE_CHANGED,
    BOUNDARY_UNRESOLVABLE,
    CHECKPOINT_INVALID,
    MAINTENANCE_FORCED,
})

#: 局部重算的原因码（面向用户，不是失败码）
TX_CHANGED = "tx_changed"
BATCH_CHANGED = "batch_changed"
LINKAGE_CHANGED = "linkage_changed"
CLOSING_CHANGED = "closing_changed"

#: 变更类型
CREATE = "create"
UPDATE = "update"
DELETE = "delete"
RESTORE = "restore"
CLOSE = "close"
REOPEN = "reopen"
GLOBAL_CHANGE = "global"


@dataclass(frozen=True)
class Change:
    """一次操作产生的一条变更描述。

    ``before_period`` / ``after_period`` 至少有一个：删除类没有 after，
    恢复 / 新增类没有 before。两者都给 = 日期被移动过。
    """

    kind: str
    before_period: str | None = None
    after_period: str | None = None
    #: 关联组键（``installment:<id>`` / ``income_share:<id>`` / ``recurring:<id>``…）
    linkages: tuple[str, ...] = ()

    def periods(self) -> tuple[str, ...]:
        return tuple(p for p in (self.before_period, self.after_period) if p)


@dataclass(frozen=True)
class PeriodTable:
    """账本的期间事实（由服务层从库里读出后注入，本模块不查库）。"""

    first_period: str | None
    latest_period: str | None
    closed_periods: frozenset[str] = frozenset()
    #: 依赖累计结果、即使没流水也需要重算的期间（当前恒为空；将来落库的报表缓存
    #: 必须登记到这里，**不允许**在业务代码里悄悄改长或改短终点）。
    latest_derived_period: str | None = None


@dataclass(frozen=True)
class ChangeSet:
    """一次写操作的全部变更描述 + 触发源登记信息。"""

    trigger: str
    reason: str = TX_CHANGED
    changes: tuple[Change, ...] = ()
    #: 关联组键 -> 该组全部流水所在期间。服务层从库里读出后注入。
    linkage_periods: Mapping[str, Iterable[str]] = field(default_factory=dict)
    #: 触发源是否在已知登记表内。False ⇒ 失败安全，一律 GLOBAL。
    registered: bool = True
    #: 显式声明的全量原因（全局口径变更）。
    global_reason: str | None = None
    #: 关联关系无法完整展开（外键悬空 / SET NULL 孤儿）⇒ 失败安全。
    dangling_linkage: bool = False

    @classmethod
    def global_change(cls, reason: str, trigger: str) -> "ChangeSet":
        """构造一个「本次写操作必然全量」的变更集。"""
        return cls(trigger=trigger, reason=reason, changes=(), global_reason=reason)


@dataclass(frozen=True)
class RecomputeScope:
    """判定结果（服务层把它转成 ``schemas.RecomputeScope`` 契约）。"""

    kind: str
    from_period: str
    to_period: str
    reason: str
    triggers: tuple[str, ...] = ()
    affected_periods: tuple[str, ...] = ()

    @property
    def is_global(self) -> bool:
        return self.kind == GLOBAL

    def periods(self) -> list[str]:
        """``[from, to]`` 内的全部期间，**连续不跳期**。"""
        return list(period_range(self.from_period, self.to_period))


# ------------------------------------------------------------------
# 期间工具（借用 domain.closing 的期间语义，不另造一份）
# ------------------------------------------------------------------
def period_range(start: str, end: str) -> Iterable[str]:
    """``from`` 到 ``to``（含）的连续期间序列。"""
    year, month = int(start[:4]), int(start[5:7])
    last_year, last_month = int(end[:4]), int(end[5:7])
    while (year, month) <= (last_year, last_month):
        yield f"{year:04d}-{month:02d}"
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def latest_period_of(dates: Iterable[dt.date | None]) -> str | None:
    periods = [period_of(d) for d in dates if d is not None]
    return max(periods) if periods else None


# ------------------------------------------------------------------
# 判定
# ------------------------------------------------------------------
def resolve_scope(changes: ChangeSet, periods: PeriodTable) -> RecomputeScope:
    """把变更集与期间事实判成一段连续区间（或全量 + 原因码）。

    纯函数：不读库、不看当前时间、不看调用者。
    """
    trigger = changes.trigger

    # ---- 失败安全（3.4）：拿不准一律 GLOBAL ----
    if changes.global_reason:
        return _global_scope(periods, changes.global_reason, trigger)
    if not changes.registered:
        return _global_scope(periods, BOUNDARY_UNRESOLVABLE, trigger)
    if changes.dangling_linkage:
        return _global_scope(periods, BOUNDARY_UNRESOLVABLE, trigger)
    if any(change.kind == GLOBAL_CHANGE for change in changes.changes):
        return _global_scope(periods, MAINTENANCE_FORCED, trigger)

    # ---- 关联展开：组内任何一笔变动都提升整组 ----
    hit: set[str] = set()
    for change in changes.changes:
        hit.update(change.periods())
        for key in change.linkages:
            group = changes.linkage_periods.get(key)
            if group is None:
                # 组键在库里查不出对应流水（外键悬空 / SET NULL 孤儿）⇒ 失败安全
                return _global_scope(periods, BOUNDARY_UNRESOLVABLE, trigger)
            hit.update(group)

    hit.discard(None)
    if not hit:
        # 变更描述缺失（调用点没传 scope 之类）⇒ 宁可多算，不可少算
        return _global_scope(periods, BOUNDARY_UNRESOLVABLE, trigger)

    start = min(hit)
    if periods.first_period:
        start = max(start, periods.first_period)
    end = max([start, *hit, *(periods.closed_periods or ()),
               periods.latest_period or start,
               periods.latest_derived_period or start])
    return RecomputeScope(
        kind=LOCAL,
        from_period=start,
        to_period=end,
        reason=changes.reason,
        triggers=(trigger,),
        affected_periods=tuple(sorted(hit)),
    )


def _global_scope(periods: PeriodTable, reason: str, trigger: str) -> RecomputeScope:
    first = periods.first_period
    if not first:
        # 空账本：没有可重算的期间。用「今天所在月」占位，重算循环自然一步不做。
        first = period_of(dt.date.today())
    end = max([first, periods.latest_period or first,
               *(periods.closed_periods or ()),
               periods.latest_derived_period or first])
    return RecomputeScope(
        kind=GLOBAL,
        from_period=first,
        to_period=end,
        reason=reason,
        triggers=(trigger,),
        affected_periods=(),
    )


# ------------------------------------------------------------------
# 运行时缝不变量（第六章）
# ------------------------------------------------------------------
class RecomputeInvariantError(RuntimeError):
    """缝不变量被破坏 —— 必须整体回滚，不允许留下半更新。"""

    def __init__(self, seam: str, period: str, detail: str) -> None:
        self.seam = seam
        self.period = period
        self.detail = detail
        super().__init__(f"重算一致性校验失败（缝 {seam}，期间 {period}）：{detail}")


def assert_balanced(entries: Sequence[Mapping], *, from_period: str, to_period: str) -> None:
    """缝 ①：重算区间内**每张凭证**的本位币金额之和必须为 0。

    余额对不上时这往往是最早暴露的一处：少一条腿的凭证会让试算平衡表挂一个差额，
    而任何单张凭证内部的行序都不影响它。
    """
    for entry in entries:
        signed = sum(int(line.get("base_amount_minor", 0) or 0) for line in entry.get("lines", []))
        if signed:
            raise RecomputeInvariantError(
                "balanced", period_of(entry.get("date") or dt.date.today()),
                f"凭证 {entry.get('source_id')!r} 借贷不平：合计 {signed} 分",
            )


def assert_net_identity(
    entries: Sequence[Mapping],
    natures: Mapping[str, str],
    *,
    period: str,
) -> None:
    """缝 ④：``Δ净资产 = 收入 − 支出 + 汇兑损益``（与 double_entry 的恒定式同源）。

    只对**业务凭证**成立：结转凭证会把损益科目反向冲平、把利润打进权益，
    期初建账凭证一次性把期初打进资产与权益 —— 两者都不属于「本期经营产生的
    净资产变动」，并入就会得到一个正确但读不懂的差额。

    对业务凭证逐行分类（科目性质取自账本科目表）：

    净资产在分录口径上 = ``Σ资产原始符号 + Σ负债原始符号``（负债贷方为负，
    与「欠款增加 = 净资产减少」一致，故两族同权重 ``+1``）。由借贷平衡

        Σ资产 + Σ负债 + Σ权益 + Σ收入 + Σ支出 + Σ汇兑 = 0

    可得 ``Δ净资产 = 收入 − 支出 + 汇兑净损益 − Σ权益原始符号``：最后那一项就是
    「权益直接变动」（实收资本投入 / 抽回）。少了它，一张
    「借银行 / 贷实收资本」的凭证会被误判为不平 —— 而那是完全正确的凭证。
    """
    worth: list[int] = []
    income = expense = fx_net = equity_raw = 0
    for entry in entries:
        if entry.get("source_type") in ("closing", "initial"):
            continue
        for line in entry.get("lines", []):
            nature = natures.get(line.get("account_id"))
            signed = int(line.get("base_amount_minor", 0) or 0)
            if nature in ("asset", "liability"):
                worth.append(signed)
            elif nature == "equity":
                equity_raw += signed
            elif nature == "income":
                income += -signed
            elif nature == "expense":
                expense += signed
            elif nature == "fx":
                fx_net += -signed
    worth_sum = sum(worth)
    expected = income - expense + fx_net - equity_raw
    worth = worth_sum
    if worth != expected:
        raise RecomputeInvariantError(
            "net_identity", period,
            f"资产/负债净变动 {worth} ≠ 收入 {income} − 支出 {expense} + 汇兑损益 {fx_net}"
            f"（差 {worth - expected} 分）",
        )
