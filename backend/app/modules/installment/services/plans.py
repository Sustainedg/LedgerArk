"""分期模块的服务层：记一期 / 提前结清 / 切换状态。

**专属**部分住这里；与折旧共用的那一整套计划 CRUD（``create_installment`` /
``update_installment`` / ``delete_installment`` / ``prepare_plan`` /
``installment_with_summary`` / ``build_installment_detail``）在核心
``services/plans.py`` —— 判据是「两家共用 ⇒ 下沉核心层」「先例 ``services/asset_mix``」。

所以本文件**只 import 核心层**，对 ``modules/depreciation`` 零引用：
两个模块是对称的，谁 import 谁都会让 ``modules-no-cross`` 契约当场红。

⚠️ 「计划」与「事实」的分层（2026-10-10 确立）：

* **计划**（``domain/plans.schedule``）永远按合同口径算 —— 利率、期数、
  还款方式都是合同条款，不因任何一次记账而改写；
* **事实**是流水：银行账单与本程序口径必然有零头差（计息基准 360/365、
  月供取整方式各家不同），所以「记一期」允许用户填**实际金额**；
* 用户填了实际金额 ⇒ 该期的**剩余本金**与合同口径出现差额 ⇒ 后续期由
  ``services/plans.plan_rows`` 按实际余额自动重算（利率不动）。

这条分层是刻意的：若允许「按银行口径切换算法」，同一计划在第 100 期改口径
后前 99 期的计划表会重算、而已记账的流水不会变 ⇒ 计划表与流水悄悄对不上，
用户只会以为账错了。把差异吸收在「流水是事实」这一层，算法就永远只有一套。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ....domain.double_entry import base_minor
from ....domain.money import from_minor, to_minor
from ....domain.plans import summary
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import closing as closing_service
from ....services import fx as fx_service
from ....services import serializers as S
from ....services.ledger import default_category
from ....services.plans import (
    installment_with_summary,
    plan_rows,
    rebuild_journal,
    require_plan_kind,
    symbol_of,
    system_tag_ids,
)


def _fee_label(inst) -> str:
    """利息/手续费的展示用词：均摊叫手续费（历史语义），贷款类叫利息。"""
    return "手续费" if (getattr(inst, "repay_method", None) or "flat") == "flat" else "利息"


def _overridden_amounts(row, principal, fee) -> tuple[Decimal, Decimal]:
    """把「实际金额覆盖」与计划值合成一对 (本金, 利息)。

    规则：

    * 都不传 → 用计划值；
    * 传了哪个用哪个，另一个仍取计划值 —— 用户通常只知道自己跟银行对上的
      那一腿（银行账单同时给本金和利息，但手算时常常只核一个）；
    * 本金不得超过**实际剩余本金**（含本次），否则等于「还的比欠的多」，
      这种账不该记下来 —— 宁可报错也不要静默截断。
    """
    plan_p, plan_f = row["principal"], row["fee"]
    real_p = plan_p if principal is None else principal
    real_f = plan_f if fee is None else fee
    if real_p < 0 or real_f < 0:
        raise RepositoryError("实际金额不能为负数", 400)
    if real_p + real_f <= 0:
        raise RepositoryError("实际金额必须大于 0", 400)
    return real_p, real_f


def _create_leg(repos, inst, amount, *, category: str, note: str, tag_ids: list[str],
                leg: str, period_index: int | None = None) -> dict:
    """为计划记一笔支出腿；金额、币种、汇率、回链字段统一在这里整形。

    ``leg`` 是 ``principal`` / ``fee``：它让「按实际已还金额重算后续期」能精确
    还原每期的本金与利息，而不是靠金额或分类去猜哪条是利息。
    """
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
        "installment_leg": leg,
    })


def pay_installment_period(repos: Repositories, inst_id: str, period: int,
                           principal: Decimal | None = None,
                           fee: Decimal | None = None) -> dict:
    """为指定期数记支出流水。

    ``principal`` / ``fee`` 是**实际金额覆盖**（按银行账单填），不传则用计划值。
    当计划指定了利息分类（``interest_category``）且当期有利息时，利息拆成
    **独立一笔**流水挂到利息分类上（如「房贷利息」）；未指定则合并为一笔。
    """
    inst = require_plan_kind(repos, inst_id, "payment", "记一期")
    account = repos.accounts.get(inst.account_id)
    if account is None:
        raise RepositoryError("分期计划关联的账户已不存在", 404)
    closing_service.assert_period_open(repos, dt.date.today())

    #: 计划值可能被「实际已还金额」重算过（见 services/plans.plan_rows），
    #: 所以这里取的是**实际口径**的该期金额，而不是纯合同值。
    rows = plan_rows(repos, inst)
    row = next((r for r in rows if r["index"] == period), None)
    if row is None:
        raise RepositoryError(f"第 {period} 期不存在")

    real_p, real_f = _overridden_amounts(row, principal, fee)
    #: 本金不得超过「实际口径的剩余本金」= 总本金 − 前面各期实际已还本金。
    #: 从 rows 取而不是从 paid_periods 推：paid_periods 只记期数，
    #: 用户覆盖过实际金额后它与已还金额早就脱钩了。
    prior = sum((r["principal"] for r in rows if r["index"] < period), Decimal("0"))
    remaining = from_minor(inst.total_amount_minor) - prior
    if real_p > remaining:
        raise RepositoryError(
            f"本期本金 {real_p} 超过剩余本金 {remaining:,.2f}，请检查实际金额", 400)

    tag_ids = system_tag_ids(repos, inst, "t_inst")
    symbol = symbol_of(repos, inst.currency)
    fee_label = _fee_label(inst)
    main_category = inst.category or default_category(repos, "expense")
    fee_category = (getattr(inst, "interest_category", "") or "").strip()
    overridden = principal is not None or fee is not None
    note = f"{inst.name} 第 {row['index']}/{inst.periods} 期"

    if real_f and fee_category:
        tx = _create_leg(repos, inst, real_p, category=main_category, note=note,
                         tag_ids=tag_ids, leg="principal", period_index=row["index"])
        _create_leg(repos, inst, real_f, category=fee_category,
                    note=f"{note}{fee_label}" + ("（实际金额）" if overridden else ""),
                    tag_ids=tag_ids, leg="fee", period_index=row["index"])
    else:
        detail = f"（含{fee_label} {symbol}{real_f:,.2f}）" if real_f else ""
        tx = _create_leg(repos, inst, real_p + real_f, category=main_category,
                         note=note + detail + ("（实际金额）" if overridden else ""),
                         tag_ids=tag_ids, leg="principal", period_index=row["index"])

    if inst.paid_periods < row["index"]:
        inst.paid_periods = row["index"]
    if inst.paid_periods >= inst.periods:
        inst.status = "done"
    repos.session.flush()
    rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
        "actual": {"principal": float(real_p), "fee": float(real_f)},
    }


def settle_installment(repos: Repositories, inst_id: str,
                       amount: Decimal | None = None) -> dict:
    """提前结清：把剩余各期一次性记为支出；利息腿的拆分口径与记一期一致。

    ``amount`` = 银行实际结清金额（不传按计划余额算）。结清金额几乎必然与
    计划余额差几分到几元 —— 银行常收违约金 / 结算日利息，所以必须能填真值。
    """
    inst = require_plan_kind(repos, inst_id, "payment", "提前结清")
    account = repos.accounts.get(inst.account_id)
    if account is None:
        raise RepositoryError("分期计划关联的账户已不存在", 404)
    closing_service.assert_period_open(repos, dt.date.today())

    rows = plan_rows(repos, inst)
    unpaid = [r for r in rows if not r["paid"]]
    if not unpaid:
        raise RepositoryError("该分期已全部结清")

    principal_total = sum((r["principal"] for r in unpaid), Decimal("0"))
    fee_total = sum((r["fee"] for r in unpaid), Decimal("0"))
    planned = principal_total + fee_total
    total = planned if amount is None else amount
    if total <= 0:
        raise RepositoryError("结清金额必须大于 0", 400)
    #: 填了实际结清额 ⇒ 差额并入**本金腿**（结清差额通常是违约金 / 结算日利息，
    #: 性质上不属于「利息分类」，记在利息腿会污染利息统计）。差额大到把本金
    #: 腿压到负数时（银行给了折扣）才转记利息腿，保证两条腿都非负。
    extra = total - planned
    if extra > 0:
        principal_total = principal_total + extra
    elif extra < 0:
        if principal_total + extra >= 0:
            principal_total = principal_total + extra
        else:
            principal_total = Decimal("0.00")
            fee_total = total
    symbol = symbol_of(repos, inst.currency)
    fee_label = _fee_label(inst)
    main_category = inst.category or default_category(repos, "expense")
    fee_category = (getattr(inst, "interest_category", "") or "").strip()
    tag_ids = [t.id for t in inst.tags]

    if fee_total > 0 and fee_category:
        tx = _create_leg(repos, inst, principal_total, category=main_category,
                         note=f"{inst.name} 提前结清（共 {len(unpaid)} 期，{symbol}{principal_total:,.2f}）",
                         tag_ids=tag_ids, leg="principal")
        _create_leg(repos, inst, fee_total, category=fee_category,
                    note=f"{inst.name} 提前结清{fee_label}（{symbol}{fee_total:,.2f}）",
                    tag_ids=tag_ids, leg="fee")
    else:
        tx = _create_leg(repos, inst, total, category=main_category,
                         note=f"{inst.name} 提前结清（共 {len(unpaid)} 期，{symbol}{total:,.2f}）",
                         tag_ids=tag_ids, leg="principal")

    inst.paid_periods = inst.periods
    inst.status = "done"
    repos.session.flush()
    rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
        "settledPeriods": len(unpaid),
        "settledAmount": float(total),
        "plannedAmount": float(planned),
    }


def toggle_installment_status(repos: Repositories, inst_id: str) -> dict:
    inst = require_plan_kind(repos, inst_id, "payment", "切换状态")
    inst.status = "done" if inst.status == "active" else "active"
    repos.session.flush()
    return installment_with_summary(repos, inst)
