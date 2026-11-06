"""定期交易模块的服务层：执行一期 / 启停 / 跳过本期。

**专属**部分住这里；与分期/折旧共用的排期算法在核心 ``domain/plans.py``，
共用 CRUD 在核心 ``services/plans.py``。

本文件**只 import 核心层**，对 ``modules/installment`` / ``modules/depreciation``
零引用（``modules-no-cross`` 契约）。
"""
from __future__ import annotations

import datetime as dt

from ....domain.double_entry import base_minor
from ....domain.plans import ScheduleContext, calculate_next_date
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import closing as closing_service
from ....services import fx as fx_service
from ....services import recompute as recompute_service
from ....services import serializers as S
from ....services.ledger import default_category
from ....services.plans import (
    recurring_with_summary,
    rebuild_journal,
    system_tag_ids,
)
from ....domain.tx_types import EXPENSE, INCOME, TRANSFER


def execute_recurring_period(repos: Repositories, plan_id: str) -> dict:
    """执行一期：按 tx_type 创建对应类型的流水，推进排期。"""
    plan = repos.recurring.get_or_404(plan_id, "定期交易计划")
    if plan.status == "done":
        raise RepositoryError("该定期交易计划已完成", 400)
    if plan.status != "active":
        raise RepositoryError("该定期交易计划已暂停，请先恢复后再执行", 400)

    account = repos.accounts.get(plan.account_id)
    if account is None:
        raise RepositoryError("定期交易计划关联的账户已不存在", 404)

    closing_service.assert_period_open(repos, dt.date.today())

    tag_ids = system_tag_ids(repos, plan, "t_rec")

    rate_micro = fx_service.resolve_settlement_rate(repos, plan.currency, dt.date.today())
    amount_minor = plan.amount_minor
    note = f"{plan.name} 第 {plan.executed_count + 1} 期"

    tx_data: dict = {
        "date": dt.date.today(),
        "amount_minor": amount_minor,
        "to_amount_minor": 0,
        "currency": plan.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(amount_minor, rate_micro),
        "category": plan.category or default_category(repos, plan.tx_type),
        "tag_ids": tag_ids,
        "note": note,
        "recurring_id": plan.id,
        "period_index": plan.executed_count + 1,
    }

    if plan.tx_type == EXPENSE:
        tx_data["type"] = "expense"
        tx_data["account_id"] = plan.account_id
        tx_data["to_account_id"] = None
        tx_data["party_id"] = plan.party_id
    elif plan.tx_type == INCOME:
        tx_data["type"] = "income"
        tx_data["account_id"] = plan.account_id
        tx_data["to_account_id"] = None
        tx_data["party_id"] = plan.party_id
    elif plan.tx_type == TRANSFER:
        tx_data["type"] = "transfer"
        tx_data["account_id"] = plan.account_id
        tx_data["to_account_id"] = plan.to_account_id
        tx_data["party_id"] = None
    else:
        raise RepositoryError(f"未知交易类型：{plan.tx_type}", 400)

    tx = repos.transactions.create(tx_data)

    plan.executed_count += 1
    plan.last_executed_at = dt.date.today()

    ctx = ScheduleContext(
        cycle=plan.interval,
        next_date=plan.next_date,
        start_date=plan.start_date,
    )
    plan.next_date = calculate_next_date(ctx)

    if plan.periods > 0 and plan.executed_count >= plan.periods:
        plan.status = "done"

    repos.session.flush()
    # 定期交易同一计划产生的多笔流水同组（recurring_id）：判定层回查整组取最早月份。
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="recurring.execute",
        reason=recompute_service.resolve_domain.LINKAGE_CHANGED,
        kind=recompute_service.resolve_domain.CREATE,
    )
    report = rebuild_journal(repos, scope)

    return {
        "transaction": S.transaction_out(tx),
        "recurring": recurring_with_summary(repos, plan),
        **recompute_service.envelope(report),
    }


def toggle_recurring_status(repos: Repositories, plan_id: str) -> dict:
    """切换 active / paused 状态。"""
    plan = repos.recurring.get_or_404(plan_id, "定期交易计划")
    if plan.status == "done":
        raise RepositoryError("已完成的计划不能切换状态", 400)
    plan.status = "paused" if plan.status == "active" else "active"
    repos.session.flush()
    return recurring_with_summary(repos, plan)


def skip_recurring_period(repos: Repositories, plan_id: str) -> dict:
    """跳过本期：推进 next_date 但不创建流水。"""
    plan = repos.recurring.get_or_404(plan_id, "定期交易计划")
    if plan.status == "done":
        raise RepositoryError("已完成的计划不能跳过", 400)

    ctx = ScheduleContext(
        cycle=plan.interval,
        next_date=plan.next_date,
        start_date=plan.start_date,
    )
    plan.next_date = calculate_next_date(ctx)
    repos.session.flush()
    return recurring_with_summary(repos, plan)