"""规则引擎 domain 层：三类条件的评估纯函数。

零 IO，数据由 services 层查好注入。参照 ``ScheduleContext`` 的 frozen dataclass 风格。

三类条件：
    - threshold：账户余额越过阈值 → 派生 1 个任务
    - frequency：时间窗口内流水笔数/金额越线 → 派生 1 个任务
    - schedule：某来源实体即将/已经到期 → 每个命中实体派生 1 个任务（一对多）

template 占位符填充做 KeyError 容错：缺失占位符保留原 ``{xxx}`` 文本而非崩溃。
"""
from __future__ import annotations

import datetime as dt
import string
from dataclasses import dataclass


# ── 条件参数（frozen dataclass，与 ORM 解耦）──

@dataclass(frozen=True)
class ThresholdParams:
    account_id: str
    operator: str           # lt | gt | lte | gte
    threshold_minor: int
    currency: str


@dataclass(frozen=True)
class FrequencyParams:
    category: str | None
    tx_type: str | None
    window: str             # week | month | quarter | year
    metric: str             # count | amount
    operator: str           # gt | gte
    threshold: int


@dataclass(frozen=True)
class ScheduleParams:
    source_type: str        # installment | recurring | closing
    lead_days: int | None
    overdue_only: bool


# ── 派生任务模板 ──

@dataclass(frozen=True)
class TaskTemplate:
    title: str
    priority: int = 2


# ── 派生结果 ──

@dataclass(frozen=True)
class DerivedTask:
    dedup_key: str
    title: str              # 已填充占位符
    priority: int
    due_date: dt.date | None
    source_rule_id: str
    ref_type: str
    ref_id: str | None


# ── 数据快照（services 层查好注入）──

@dataclass(frozen=True)
class AccountBalance:
    account_id: str
    name: str
    balance_minor: int
    currency: str


@dataclass(frozen=True)
class FrequencyStat:
    category: str | None
    tx_type: str | None
    window_bucket: str      # "2026-10"
    count: int
    amount_minor: int


@dataclass(frozen=True)
class DueItem:
    entity_id: str
    entity_type: str        # installment | recurring | closing
    due_date: dt.date
    title: str              # 实体标题（如"花呗分期第3期"）


# ── 工具函数 ──

def _compare(value: int, operator: str, threshold: int) -> bool:
    """通用比较。"""
    if operator == "lt":
        return value < threshold
    if operator == "gt":
        return value > threshold
    if operator == "lte":
        return value <= threshold
    if operator == "gte":
        return value >= threshold
    return False


def _window_bucket(today: dt.date, window: str) -> str:
    """根据窗口类型计算当前窗口标识。"""
    if window == "week":
        iso = today.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    if window == "month":
        return f"{today.year}-{today.month:02d}"
    if window == "quarter":
        q = (today.month - 1) // 3 + 1
        return f"{today.year}-Q{q}"
    if window == "year":
        return str(today.year)
    return f"{today.year}-{today.month:02d}"


class _SafeFormatter(string.Formatter):
    """KeyError 容错：缺失占位符保留原 ``{xxx}`` 文本。"""

    def get_value(self, key, args, kwargs):
        if isinstance(key, str):
            return kwargs.get(key, "{" + key + "}")
        return super().get_value(key, args, kwargs)


_formatter = _SafeFormatter()


def _format_title(template_str: str, **kwargs) -> str:
    """填充模板占位符，缺失占位符保留原文本。"""
    return _formatter.format(template_str, **kwargs)


# ── 评估纯函数 ──

def evaluate_threshold(
    params: ThresholdParams,
    rule_id: str,
    template: TaskTemplate,
    balances: dict[str, AccountBalance],
    today: dt.date,
) -> list[DerivedTask]:
    """阈值类评估：账户余额越过阈值时派生 1 个任务。

    账户已删除（balances 中查不到）→ 静默跳过，返回空列表。
    """
    acc = balances.get(params.account_id)
    if acc is None:
        return []

    if not _compare(acc.balance_minor, params.operator, params.threshold_minor):
        return []

    threshold_yuan = params.threshold_minor / 100
    balance_yuan = acc.balance_minor / 100
    title = _format_title(
        template.title,
        account_name=acc.name,
        threshold=f"{threshold_yuan:.2f}",
        balance=f"{balance_yuan:.2f}",
    )
    return [DerivedTask(
        dedup_key=f"{rule_id}:{params.account_id}",
        title=title,
        priority=template.priority,
        due_date=None,
        source_rule_id=rule_id,
        ref_type="account",
        ref_id=params.account_id,
    )]


def evaluate_frequency(
    params: FrequencyParams,
    rule_id: str,
    template: TaskTemplate,
    stats: list[FrequencyStat],
    today: dt.date,
) -> list[DerivedTask]:
    """频次类评估：时间窗口内流水笔数/金额越线时派生 1 个任务。

    services 层传入的 stats 已按 category + tx_type 过滤好，
    这里只需匹配当前窗口桶。
    """
    bucket = _window_bucket(today, params.window)
    matched = [
        s for s in stats
        if s.window_bucket == bucket
        and s.category == params.category
        and s.tx_type == params.tx_type
    ]
    if not matched:
        return []

    stat = matched[0]
    value = stat.count if params.metric == "count" else stat.amount_minor
    if not _compare(value, params.operator, params.threshold):
        return []

    amount_yuan = stat.amount_minor / 100
    cat_label = params.category or "全部分类"
    title = _format_title(
        template.title,
        category=cat_label,
        count=stat.count,
        amount=f"{amount_yuan:.2f}",
        window=bucket,
    )
    return [DerivedTask(
        dedup_key=f"{rule_id}:{params.category or '*'}:{bucket}",
        title=title,
        priority=template.priority,
        due_date=None,
        source_rule_id=rule_id,
        ref_type="category",
        ref_id=params.category,
    )]


def evaluate_schedule(
    params: ScheduleParams,
    rule_id: str,
    template: TaskTemplate,
    due_items: list[DueItem],
    today: dt.date,
) -> list[DerivedTask]:
    """时间类评估：遍历到期实体，每个命中实体派生 1 个任务（一对多）。

    - ``overdue_only=True``：仅匹配已逾期（days < 0）
    - ``lead_days`` 为非负整数：匹配 days <= lead_days（含到期当天）
    - ``lead_days=None``：只匹配已逾期
    """
    results: list[DerivedTask] = []
    for item in due_items:
        if item.entity_type != params.source_type:
            continue
        days = (item.due_date - today).days
        is_overdue = days < 0

        if params.overdue_only:
            if not is_overdue:
                continue
        elif params.lead_days is not None:
            if days > params.lead_days:
                continue
        else:
            if not is_overdue:
                continue

        title = _format_title(
            template.title,
            entity_title=item.title,
            due_date=item.due_date.isoformat(),
            days=abs(days),
            overdue="是" if is_overdue else "否",
        )
        results.append(DerivedTask(
            dedup_key=f"{rule_id}:{params.source_type}:{item.entity_id}:{item.due_date.isoformat()}",
            title=title,
            priority=template.priority,
            due_date=item.due_date,
            source_rule_id=rule_id,
            ref_type=params.source_type,
            ref_id=item.entity_id,
        ))
    return results