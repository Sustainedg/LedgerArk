"""折旧模块的服务层：计提一期 / 切换状态。

**专属**部分住这里；与分期共用的那一整套计划 CRUD 在核心 ``services/plans.py``
—— 判据是「两家共用 ⇒ 下沉核心层」。

分期的期末结转是「付钱给对手方」，折旧的期末结转是「把原值摊到费用、贷方进备抵
科目」，所以两边的记账腿完全不同，各自住自己的模块；而「创建 / 修改 / 删除 / 排期
整形」两边一字不差，住在核心层。本文件**只 import 核心层**，对
``modules/installment`` 零引用（``modules-no-cross``）。
"""
from __future__ import annotations

import datetime as dt

from ....domain.double_entry import base_minor
from ....domain.money import to_minor
from ....domain.plans import summary
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import closing as closing_service
from ....services import fx as fx_service
from ....services import recompute as recompute_service
from ....services import serializers as S
from ....services.ledger import default_category
from ....services.plans import (
    installment_with_summary,
    rebuild_journal,
    require_plan_kind,
    system_tag_ids,
)


def accrue_depreciation_period(repos: Repositories, inst_id: str, period: int) -> dict:
    """折旧计提：为指定期数记一笔 expense 流水，account_id 指向备抵科目。"""
    inst = require_plan_kind(repos, inst_id, "depreciation", "计提一期")

    contra = repos.accounts.get(inst.contra_account_id)
    if contra is None:
        raise RepositoryError("折旧计划关联的备抵科目已不存在", 404)

    closing_service.assert_period_open(repos, dt.date.today())

    info = summary(inst)
    row = next((r for r in info["rows"] if r["index"] == period), None)
    if row is None:
        raise RepositoryError(f"第 {period} 期不存在")

    tag_ids = system_tag_ids(repos, inst, "t_dep")

    note = f"{inst.name} 第 {row['index']}/{inst.periods} 期计提"

    rate_micro = fx_service.resolve_settlement_rate(repos, inst.currency, dt.date.today())
    tx = repos.transactions.create({
        "date": dt.date.today(),
        "type": "expense",
        "account_id": inst.contra_account_id,
        "to_account_id": None,
        "amount_minor": to_minor(row["total"]),
        "to_amount_minor": 0,
        "currency": inst.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(to_minor(row["total"]), rate_micro),
        "category": inst.category or default_category(repos, "expense"),
        "party_id": None,
        "tag_ids": tag_ids,
        "note": note,
        "installment_id": inst.id,
        "period_index": row["index"],
    })

    if inst.paid_periods < row["index"]:
        inst.paid_periods = row["index"]
    if inst.paid_periods >= inst.periods:
        inst.status = "done"
    repos.session.flush()
    # 折旧腿挂在同一个分期组键（installment_id）上：判定层回查整组取最早月份（AC-4）。
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="depreciation.accrue",
        kind=recompute_service.resolve_domain.CREATE,
    )
    report = rebuild_journal(repos, scope)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
        **recompute_service.envelope(report),
    }


def toggle_depreciation_status(repos: Repositories, inst_id: str) -> dict:
    """切换折旧计划的 active/done 状态。"""
    inst = require_plan_kind(repos, inst_id, "depreciation", "切换状态")
    inst.status = "done" if inst.status == "active" else "active"
    repos.session.flush()
    return installment_with_summary(repos, inst)
