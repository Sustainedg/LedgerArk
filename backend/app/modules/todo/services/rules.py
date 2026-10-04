"""规则引擎的服务层：规则 CRUD + 评估调度 + 去重落库。

评估流程：遍历 enabled 规则 → 按 condition_type 查数据快照 → domain 层 evaluate
→ 去重判定（dedup_key 已存在且 status in open/cancelled → 跳过）→ 落库 + 通知。

本文件 import 核心层 repos（accounts / transactions / installments / recurring），
不 import 其他模块的 services，不违反 modules-no-cross 契约。
"""
from __future__ import annotations

import datetime as dt

from ..domain.rules import (
    AccountBalance,
    DerivedTask,
    DueItem,
    FrequencyParams,
    FrequencyStat,
    ScheduleParams,
    TaskTemplate,
    ThresholdParams,
    evaluate_frequency,
    evaluate_schedule,
    evaluate_threshold,
)
from ..domain.task import OPEN, RULE
from .notify import create_notification
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ....domain.balances import compute_balances_minor
from ....schemas.contracts import (
    FrequencyParamsSchema,
    ScheduleParamsSchema,
    ThresholdParamsSchema,
)

_RULE_SCHEMAS = {
    "threshold": ThresholdParamsSchema,
    "frequency": FrequencyParamsSchema,
    "schedule": ScheduleParamsSchema,
}


def _normalize_params(condition_type: str, params: dict) -> dict:
    """用 Pydantic schema 校验并转换为 snake_case 存库。"""
    schema = _RULE_SCHEMAS[condition_type]
    return schema(**params).model_dump(by_alias=False)


# ── 工具：日期计算 ──

def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return 31
    return (dt.date(year, month + 1, 1) - dt.timedelta(days=1)).day


def _add_months(d: dt.date, months: int) -> dt.date:
    year = d.year + (d.month + months - 1) // 12
    month = (d.month + months - 1) % 12 + 1
    day = min(d.day, _days_in_month(year, month))
    return dt.date(year, month, day)


def _installment_next_due(inst) -> dt.date | None:
    """分期下一期到期日。已结清或非 active 返回 None。"""
    if inst.status != "active" or inst.paid_periods >= inst.periods:
        return None
    n = inst.paid_periods
    if inst.interval == "biweekly":
        return inst.start_date + dt.timedelta(days=14 * n)
    if inst.interval == "quarterly":
        return _add_months(inst.start_date, 3 * n)
    return _add_months(inst.start_date, n)


# ── 数据快照查询 ──

def _build_threshold_snapshot(
    repos: Repositories,
    account_id: str,
) -> dict[str, AccountBalance]:
    """查账户余额快照。"""
    acc = repos.accounts.get(account_id)
    if acc is None:
        return {}
    balances = compute_balances_minor(
        repos.accounts.list(),
        repos.transactions.list(),
    )
    return {
        acc.id: AccountBalance(
            account_id=acc.id,
            name=acc.name,
            balance_minor=balances.get(acc.id, 0),
            currency=acc.currency,
        )
    }


def _build_frequency_snapshot(
    repos: Repositories,
    params: FrequencyParams,
    today: dt.date,
) -> list[FrequencyStat]:
    """查当前窗口的流水统计。"""
    if params.window == "week":
        start = today - dt.timedelta(days=today.weekday())
    elif params.window == "month":
        start = dt.date(today.year, today.month, 1)
    elif params.window == "quarter":
        q = (today.month - 1) // 3
        start = dt.date(today.year, q * 3 + 1, 1)
    else:
        start = dt.date(today.year, 1, 1)

    rows = [
        t for t in repos.transactions.list()
        if t.date >= start
        and (params.category is None or t.category == params.category)
        and (params.tx_type is None or t.type == params.tx_type)
    ]
    count = len(rows)
    amount_minor = sum(int(t.amount_minor or 0) for t in rows)

    bucket = _window_bucket(today, params.window)
    return [FrequencyStat(
        category=params.category,
        tx_type=params.tx_type,
        window_bucket=bucket,
        count=count,
        amount_minor=amount_minor,
    )]


def _window_bucket(today: dt.date, window: str) -> str:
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


def _build_schedule_snapshot(
    repos: Repositories,
    source_type: str,
) -> list[DueItem]:
    """查到期实体快照。"""
    items: list[DueItem] = []
    if source_type == "installment":
        for inst in repos.installments.list():
            if inst.status != "active":
                continue
            due = _installment_next_due(inst)
            if due is None:
                continue
            items.append(DueItem(
                entity_id=inst.id,
                entity_type="installment",
                due_date=due,
                title=inst.name,
            ))
    elif source_type == "recurring":
        for plan in repos.recurring.list():
            if plan.status != "active" or not plan.next_date:
                continue
            items.append(DueItem(
                entity_id=plan.id,
                entity_type="recurring",
                due_date=plan.next_date,
                title=plan.name,
            ))
    return items


# ── 规则 CRUD ──

def list_rules(repos: Repositories) -> list[dict]:
    """规则列表。"""
    return [S.todo_rule_out(r) for r in repos.todo_rules.list()]


def create_rule(repos: Repositories, data: dict) -> dict:
    """创建规则。"""
    rule = repos.todo_rules.create({
        "name": data["name"],
        "condition_type": data["condition_type"],
        "params": _normalize_params(data["condition_type"], data["params"]),
        "template": data["template"],
        "enabled": True,
    })
    return S.todo_rule_out(rule)


def update_rule(repos: Repositories, rule_id: str, data: dict) -> dict:
    """更新规则。"""
    rule = repos.todo_rules.get_or_404(rule_id, "待办规则")
    payload: dict = {}
    if "name" in data:
        payload["name"] = data["name"]
    if "condition_type" in data and "params" in data:
        payload["condition_type"] = data["condition_type"]
        payload["params"] = _normalize_params(data["condition_type"], data["params"])
    if "template" in data:
        payload["template"] = data["template"]
    if payload:
        repos.todo_rules.update(rule, payload)
    return S.todo_rule_out(rule)


def enable_rule(repos: Repositories, rule_id: str) -> dict:
    """启用规则。"""
    rule = repos.todo_rules.get_or_404(rule_id, "待办规则")
    repos.todo_rules.update(rule, {"enabled": True})
    return S.todo_rule_out(rule)


def disable_rule(repos: Repositories, rule_id: str) -> dict:
    """禁用规则。"""
    rule = repos.todo_rules.get_or_404(rule_id, "待办规则")
    repos.todo_rules.update(rule, {"enabled": False})
    return S.todo_rule_out(rule)


def delete_rule(repos: Repositories, rule_id: str) -> dict:
    """删除规则。"""
    rule = repos.todo_rules.get_or_404(rule_id, "待办规则")
    repos.todo_rules.delete(rule)
    return {"id": rule_id, "deleted": True}


# ── 评估调度 ──

def _evaluate_single(
    repos: Repositories,
    rule,
    today: dt.date,
) -> list[DerivedTask]:
    """评估单条规则，返回候选派生任务列表。"""
    template = TaskTemplate(
        title=rule.template.get("title", ""),
        priority=rule.template.get("priority", 2),
    )

    if rule.condition_type == "threshold":
        params = ThresholdParams(**rule.params)
        snapshot = _build_threshold_snapshot(repos, params.account_id)
        return evaluate_threshold(params, rule.id, template, snapshot, today)

    if rule.condition_type == "frequency":
        params = FrequencyParams(**rule.params)
        snapshot = _build_frequency_snapshot(repos, params, today)
        return evaluate_frequency(params, rule.id, template, snapshot, today)

    if rule.condition_type == "schedule":
        params = ScheduleParams(**rule.params)
        snapshot = _build_schedule_snapshot(repos, params.source_type)
        return evaluate_schedule(params, rule.id, template, snapshot, today)

    return []


def test_rule(repos: Repositories, rule_id: str, today: dt.date | None = None) -> list[dict]:
    """试运行：返回当前会派生哪些任务，不落库。"""
    rule = repos.todo_rules.get_or_404(rule_id, "待办规则")
    today = today or dt.date.today()
    candidates = _evaluate_single(repos, rule, today)
    return [
        {
            "dedupKey": c.dedup_key,
            "title": c.title,
            "priority": c.priority,
            "dueDate": c.due_date.isoformat() if c.due_date else None,
            "refType": c.ref_type,
            "refId": c.ref_id,
        }
        for c in candidates
    ]


def scan_rules(repos: Repositories, today: dt.date | None = None) -> int:
    """扫描所有 enabled 规则，派生任务 + 通知，返回新建任务数。

    去重：dedup_key 已存在且 status in (open, cancelled) → 跳过。
    """
    today = today or dt.date.today()
    existing_keys = repos.todos.existing_dedup_keys()
    created = 0

    for rule in repos.todo_rules.enabled_rules():
        candidates = _evaluate_single(repos, rule, today)
        for c in candidates:
            if c.dedup_key in existing_keys:
                continue
            task = repos.todos.create({
                "title": c.title,
                "priority": c.priority,
                "note": "",
                "due_date": c.due_date,
                "source": RULE,
                "source_rule_id": c.source_rule_id,
                "dedup_key": c.dedup_key,
                "ref_type": c.ref_type,
                "ref_id": c.ref_id,
                "status": OPEN,
            })
            existing_keys.add(c.dedup_key)
            created += 1
            create_notification(
                repos,
                todo_id=task.id,
                title=c.title,
                body=f"规则「{rule.name}」触发",
            )

        repos.todo_rules.update(rule, {"last_evaluated_at": dt.datetime.now()})

    return created