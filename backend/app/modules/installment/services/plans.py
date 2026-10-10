"""分期模块的服务层：记一期 / 提前结清 / 切换状态。

**专属**部分住这里；与折旧共用的那一整套计划 CRUD（``create_installment`` /
``update_installment`` / ``delete_installment`` / ``prepare_plan`` /
``installment_with_summary`` / ``build_installment_detail``）在核心
``services/plans.py`` —— 判据是「两家共用 ⇒ 下沉核心层」「先例 ``services/asset_mix``」。

所以本文件**只 import 核心层**，对 ``modules/depreciation`` 零引用：
两个模块是对称的，谁 import 谁都会让 ``modules-no-cross`` 契约当场红。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ....domain.double_entry import base_minor
from ....domain.money import to_minor
from ....domain.plans import summary
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import closing as closing_service
from ....services import fx as fx_service
from ....services import serializers as S
from ....services.ledger import default_category
from ....services.plans import (
    installment_with_summary,
    rebuild_journal,
    require_plan_kind,
    symbol_of,
    system_tag_ids,
)


def _fee_label(inst) -> str:
    """利息/手续费的展示用词：均摊叫手续费（历史语义），贷款类叫利息。"""
    return "手续费" if (getattr(inst, "repay_method", None) or "flat") == "flat" else "利息"


def _create_leg(repos, inst, amount, *, category: str, note: str, tag_ids: list[str],
                period_index: int | None = None) -> dict:
    """为计划记一笔支出腿；金额、币种、汇率、回链字段统一在这里整形。"""
    rate_micro = fx_service.resolve_settlement_rate(repos, inst.currency, dt.date.today())
    return repos.transactions.create({
        "date": dt.date.today(),
        "type": "expense",
        "account_id": inst.account_id,
        "to_account_id": None,
        "amount_minor": to_minor(amount),
        "to_amount_minor": 0,
        "currency": inst.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(to_minor(amount), rate_micro),
        "category": category,
        "party_id": inst.party_id,
        "tag_ids": tag_ids,
        "note": note,
        "installment_id": inst.id,
        "period_index": period_index,
    })


def pay_installment_period(repos: Repositories, inst_id: str, period: int) -> dict:
    """为指定期数记支出流水。

    当计划指定了利息分类（``interest_category``）且当期有利息时，利息拆成
    **独立一笔**流水挂到利息分类上（如「房贷利息」），本金那笔挂计划分类；
    未指定利息分类则维持旧行为：本金 + 利息合并为一笔，挂计划分类。
    """
    inst = require_plan_kind(repos, inst_id, "payment", "记一期")
    account = repos.accounts.get(inst.account_id)
    if account is None:
        raise RepositoryError("分期计划关联的账户已不存在", 404)
    closing_service.assert_period_open(repos, dt.date.today())

    info = summary(inst)
    row = next((r for r in info["rows"] if r["index"] == period), None)
    if row is None:
        raise RepositoryError(f"第 {period} 期不存在")

    tag_ids = system_tag_ids(repos, inst, "t_inst")
    symbol = symbol_of(repos, inst.currency)
    fee_label = _fee_label(inst)
    main_category = inst.category or default_category(repos, "expense")
    fee_category = (getattr(inst, "interest_category", "") or "").strip()

    if row["fee"] and fee_category:
        note = f"{inst.name} 第 {row['index']}/{inst.periods} 期"
        tx = _create_leg(repos, inst, row["principal"], category=main_category,
                         note=note, tag_ids=tag_ids, period_index=row["index"])
        _create_leg(repos, inst, row["fee"], category=fee_category,
                    note=f"{note}{fee_label}", tag_ids=tag_ids,
                    period_index=row["index"])
    else:
        note = f"{inst.name} 第 {row['index']}/{inst.periods} 期"
        if row["fee"]:
            note += f"（含{fee_label} {symbol}{row['fee']:,.2f}）"
        tx = _create_leg(repos, inst, row["total"], category=main_category,
                         note=note, tag_ids=tag_ids, period_index=row["index"])

    if inst.paid_periods < row["index"]:
        inst.paid_periods = row["index"]
    if inst.paid_periods >= inst.periods:
        inst.status = "done"
    repos.session.flush()
    rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
    }


def settle_installment(repos: Repositories, inst_id: str) -> dict:
    """提前结清：把剩余各期一次性记为支出；利息腿的拆分口径与记一期一致。"""
    inst = require_plan_kind(repos, inst_id, "payment", "提前结清")
    account = repos.accounts.get(inst.account_id)
    if account is None:
        raise RepositoryError("分期计划关联的账户已不存在", 404)
    closing_service.assert_period_open(repos, dt.date.today())

    info = summary(inst)
    unpaid = [r for r in info["rows"] if not r["paid"]]
    if not unpaid:
        raise RepositoryError("该分期已全部结清")

    principal_total = sum((r["principal"] for r in unpaid), Decimal("0"))
    fee_total = sum((r["fee"] for r in unpaid), Decimal("0"))
    total = principal_total + fee_total
    symbol = symbol_of(repos, inst.currency)
    fee_label = _fee_label(inst)
    main_category = inst.category or default_category(repos, "expense")
    fee_category = (getattr(inst, "interest_category", "") or "").strip()
    tag_ids = [t.id for t in inst.tags]

    if fee_total and fee_category:
        tx = _create_leg(repos, inst, principal_total, category=main_category,
                         note=f"{inst.name} 提前结清（共 {len(unpaid)} 期，{symbol}{principal_total:,.2f}）",
                         tag_ids=tag_ids)
        _create_leg(repos, inst, fee_total, category=fee_category,
                    note=f"{inst.name} 提前结清{fee_label}（{symbol}{fee_total:,.2f}）",
                    tag_ids=tag_ids)
    else:
        tx = _create_leg(repos, inst, total, category=main_category,
                         note=f"{inst.name} 提前结清（共 {len(unpaid)} 期，{symbol}{total:,.2f}）",
                         tag_ids=tag_ids)

    inst.paid_periods = inst.periods
    inst.status = "done"
    repos.session.flush()
    rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
        "settledPeriods": len(unpaid),
        "settledAmount": float(total),
    }


def toggle_installment_status(repos: Repositories, inst_id: str) -> dict:
    inst = require_plan_kind(repos, inst_id, "payment", "切换状态")
    inst.status = "done" if inst.status == "active" else "active"
    repos.session.flush()
    return installment_with_summary(repos, inst)
