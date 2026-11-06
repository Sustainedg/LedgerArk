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
from ....domain.money import from_minor, to_minor, to_micro
from ....domain.plans import (
    fit_schedule,
    periods_per_year,
    summary,
)
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....domain.closing import period_of
from ....services import closing as closing_service
from ....services import fx as fx_service
from ....services import recompute as recompute_service
from ....services import serializers as S
from ....services.ledger import default_category
from ....services.plans import (
    installment_with_summary,
    plan_rows,
    rebuild_journal,
    require_plan_kind,
    symbol_of,
    sync_paid_periods,
    system_tag_ids,
    period_observations,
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

    if real_f > 0:
        #: 🚨 **只要有利息就必须拆两条腿**，哪怕没配利息分类 ——
        #: ``installment_leg`` 这一列存在的意义就是「精确还原每期的本金与利息」
        #: （``services/plans.py::_recorded_legs`` 全靠它反读）。合并成一笔的话，
        #: 流水里只剩「本金 + 利息」的合计，**用户明明分两栏填了却被丢掉**，
        #: 口径校准永远拟合不出有效利率 —— 而那正是「按银行账单对齐金额」
        #: 这条需求的全部前提。
        #:
        #: 未配利息分类时利息腿挂到主分类：统计口径与合并时**逐项相同**
        #: （同账户、同分类、同金额），只是流水多一行。
        tx = _create_leg(repos, inst, real_p, category=main_category, note=note,
                         tag_ids=tag_ids, leg="principal", period_index=row["index"])
        _create_leg(repos, inst, real_f, category=fee_category or main_category,
                    note=f"{note}{fee_label}" + ("（实际金额）" if overridden else ""),
                    tag_ids=tag_ids, leg="fee", period_index=row["index"])
    else:
        tx = _create_leg(repos, inst, real_p, category=main_category,
                         note=note + ("（实际金额）" if overridden else ""),
                         tag_ids=tag_ids, leg="principal", period_index=row["index"])

    #: 进度按**实际流水**重算，不做「记第 N 期 ⇒ paid_periods = N」——
    #: 那是计数器语义，跳记会把前面未还的期一并标成已付、从而永久锁死。
    sync_paid_periods(repos, inst)
    repos.session.flush()
    # 记一期的两腿（本金 / 利息）同属一个分期组 ⇒ 判定层回查整组，取组内最早月份
    # （PRD AC-4）。只传本次动到的这一笔，组键负责把同组其余流水带进来。
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="installment.pay",
        kind=recompute_service.resolve_domain.CREATE,
    )
    report = rebuild_journal(repos, scope)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
        "actual": {"principal": float(real_p), "fee": float(real_f)},
        **recompute_service.envelope(report),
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
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="installment.settle",
        kind=recompute_service.resolve_domain.UPDATE,
    )
    report = rebuild_journal(repos, scope)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
        "settledPeriods": len(unpaid),
        "settledAmount": float(total),
        "plannedAmount": float(planned),
        **recompute_service.envelope(report),
    }


def toggle_installment_status(repos: Repositories, inst_id: str) -> dict:
    inst = require_plan_kind(repos, inst_id, "payment", "切换状态")
    inst.status = "done" if inst.status == "active" else "active"
    repos.session.flush()
    return installment_with_summary(repos, inst)


# ------------------------------------------------------------------
# 单期金额 / 口径校准（2026-10-10）
# ------------------------------------------------------------------
def _period_transactions(repos: Repositories, inst_id: str, period: int) -> list:
    """该期已记的流水（默认已过滤软删除 ⇒ 回收站里的不算「已记」）。"""
    return [tx for tx in repos.transactions.by_installment(inst_id)
            if tx.period_index == period]


def _leg_of(tx) -> str:
    """``principal`` / ``fee``；老数据没有该列时整笔算本金腿（与读侧同口径）。"""
    return getattr(tx, "installment_leg", None) or "principal"


def _set_leg_amount(tx, amount: Decimal, rate_micro: int) -> None:
    """改一条腿的金额，**本币与本位币同时改**。

    ``base_amount_minor`` 必须一起重算：只改 ``amount_minor`` 会让这条流水
    的原币与折本位对不上，试算平衡表当场不平 —— 而症状是「某个账户余额莫名
    偏了几毛」，报错点离原因很远。
    """
    tx.amount_minor = to_minor(amount)
    tx.base_amount_minor = base_minor(to_minor(amount), rate_micro)


def _effective_amounts(row: dict, principal, fee) -> tuple[Decimal, Decimal]:
    """不传的腿沿用该期**当前**取值（推算值或已有覆盖值）。"""
    real_p = row["principal"] if principal is None else principal
    real_f = row["fee"] if fee is None else fee
    if real_p < 0 or real_f < 0:
        raise RepositoryError("金额不能为负数", 400)
    if real_p + real_f <= 0:
        raise RepositoryError("金额必须大于 0", 400)
    return real_p, real_f


def _row_of(repos: Repositories, inst, period: int) -> dict:
    row = next((r for r in plan_rows(repos, inst) if r["index"] == period), None)
    if row is None:
        raise RepositoryError(f"第 {period} 期不存在", 404)
    return row


def set_period_amount(repos: Repositories, inst_id: str, period: int,
                      principal: Decimal | None = None,
                      fee: Decimal | None = None) -> dict:
    """设置某一期的本金 / 利息。

    **同一个入口，两种语义**，按「该期有没有流水」分流：

    ==================  ==========================================================
    情形                做什么
    ==================  ==========================================================
    **已记账**          改那一期已记流水的金额（钱已出账，改的是**事实**）
    **未记账**          写进 ``period_overrides``，参与后续期的推算
    ==================  ==========================================================

    为什么要有「未记账也能填」：银行账单往往一次给全年，而用户是**逐期记账**的。
    若只能记账时填，那么「按账单把整张排期表先校准好」这件事就永远做不到。
    """
    inst = require_plan_kind(repos, inst_id, "payment", "修改单期金额")
    row = _row_of(repos, inst, period)
    real_p, real_f = _effective_amounts(row, principal, fee)

    txs = _period_transactions(repos, inst_id, period)
    if txs:
        rate_micro = fx_service.resolve_settlement_rate(
            repos, inst.currency, dt.date.today())
        principal_leg = next((t for t in txs if _leg_of(t) == "principal"), None)
        fee_leg = next((t for t in txs if _leg_of(t) == "fee"), None)
        if principal_leg is None:
            raise RepositoryError("该期的本金腿流水已不存在，请先撤销这一期再重记", 400)
        if fee_leg is not None:
            _set_leg_amount(principal_leg, real_p, rate_micro)
            _set_leg_amount(fee_leg, real_f, rate_micro)
        else:
            #: 单腿口径：那一笔是「本金 + 利息」合并的（与记一期的合并分支同源）
            _set_leg_amount(principal_leg, real_p + real_f, rate_micro)
        repos.session.flush()
        scope = recompute_service.scope_for_transactions(
            repos, txs, trigger="installment.amount",
            kind=recompute_service.resolve_domain.UPDATE,
        )
        report = rebuild_journal(repos, scope)
        return {
            "installment": installment_with_summary(repos, inst),
            "period": period,
            "recorded": True,
            "actual": {"principal": float(real_p), "fee": float(real_f)},
            **recompute_service.envelope(report),
        }

    #: 未记账 ⇒ 写覆盖值。**只写显式传了的腿**：不传的那一腿保持「沿用推算值」，
    #: 这样「只调本金」不会顺手把利息也钉死成今天的推算值。
    overrides = dict(getattr(inst, "period_overrides", None) or {})
    entry = dict(overrides.get(str(period)) or {})
    if principal is not None:
        entry["principalMinor"] = to_minor(principal)
    if fee is not None:
        entry["feeMinor"] = to_minor(fee)
    overrides[str(period)] = entry
    inst.period_overrides = overrides
    repos.session.flush()
    return {
        "installment": installment_with_summary(repos, inst),
        "period": period,
        "recorded": False,
        "actual": {"principal": float(real_p), "fee": float(real_f)},
    }


def clear_period(repos: Repositories, inst_id: str, period: int) -> dict:
    """撤销某一期：已记账的**删流水**（进回收站，可恢复），未记账的**清覆盖值**。

    删流水走**软删**而不是硬删 —— 它是一笔真实的账，误删要能找回来。
    而且删完必须 ``rebuild_journal``：分录是从流水重建的，留着旧分录会让
    账户余额与流水对不上。
    """
    inst = require_plan_kind(repos, inst_id, "payment", "撤销单期")
    txs = _period_transactions(repos, inst_id, period)
    removed = 0
    if txs:
        #: 已结账期间不许动账 —— 判据取**流水自己的日期**而不是今天：
        #: 上月结账后补记的一期，日期在上月，用 today 判会漏掉。
        for tx in txs:
            closing_service.assert_period_open(repos, tx.date)
        repos.transactions.soft_delete([tx.id for tx in txs])
        removed = len(txs)

    overrides = dict(getattr(inst, "period_overrides", None) or {})
    had_override = str(period) in overrides
    if had_override:
        overrides.pop(str(period))
        inst.period_overrides = overrides

    sync_paid_periods(repos, inst)
    repos.session.flush()
    report = None
    if removed:
        scope = recompute_service.scope_for_transactions(
            repos, txs, trigger="installment.clear",
            reason=recompute_service.resolve_domain.BATCH_CHANGED,
            kind=recompute_service.resolve_domain.DELETE,
            before_periods=tuple(period_of(t.date) for t in txs),
        )
        report = rebuild_journal(repos, scope)
    return {
        "installment": installment_with_summary(repos, inst),
        "period": period,
        "removedTransactions": removed,
        "removedOverride": had_override,
        **recompute_service.envelope(report),
    }


def _fit_payload(fit: dict) -> dict:
    """``Decimal`` → ``float``，供接口下发（与 ``decimal_payload`` 同口径）。"""
    out = {}
    for key, value in fit.items():
        out[key] = float(value) if isinstance(value, Decimal) else value
    return out


def calibrate_installment(repos: Repositories, inst_id: str,
                          periods: list[int], *, dry_run: bool = False) -> dict:
    """按指定的若干期**实测金额**反解银行口径的推算参数。

    银行报价口径与合同条款之间的差是**参数差**：360/365 天、促销利率、
    月供取整到元⋯⋯原先「按实际余额重算」只传导了余额、利率始终用合同值，
    于是后面每期都按同一比例偏差。现在把若干期实测值交给
    ``domain.plans.fit_schedule`` 拟合出 ``{有效年利率, 月供, 每期费用}``，
    未还期改用这组参数推算 —— 这就是「改了前面几期、后面自动对齐」。

    ``dry_run=True`` 时**只试算不落库**：前端先展示拟合值与**残差**，
    用户认可了再不带该参数提交一次。残差是刻意回传的 ——
    用户要判断的正是「能不能完全对齐」。
    """
    inst = require_plan_kind(repos, inst_id, "payment", "口径校准")
    wanted = sorted({int(p) for p in (periods or []) if p})
    if not wanted:
        raise RepositoryError("请至少选择一期作为校准依据", 400)
    if getattr(inst, "kind", None) != "payment":
        raise RepositoryError("只有分期付款计划支持口径校准", 400)

    observations = period_observations(repos, inst, wanted)
    missing = sorted(set(wanted) - {o["index"] for o in observations})
    if missing:
        raise RepositoryError(f"第 {'、'.join(map(str, missing))} 期不存在", 404)

    method = getattr(inst, "repay_method", None) or "flat"
    fit = fit_schedule(
        observations,
        method=method,
        periods_per_year=periods_per_year(inst.interval),
    )
    if not dry_run:
        #: 只写本次拟合**真的产出**的项，其余一律置空 ⇒ 「取消校准」不是
        #: 把上次的值留着不管，而是真的回到合同口径。
        inst.calib_rate_micro = (to_micro(fit["annualRate"])
                                 if fit["annualRate"] is not None else None)
        inst.calib_payment_minor = (to_minor(fit["payment"])
                                    if fit["payment"] is not None else None)
        inst.calib_per_fee_minor = (to_minor(fit["perFee"])
                                    if fit["perFee"] is not None else None)
        inst.calib_fixed_fee_minor = (to_minor(fit["fixedFee"])
                                      if fit["fixedFee"] is not None else None)
        repos.session.flush()

    return {
        "fit": _fit_payload(fit),
        "usedPeriods": [o["index"] for o in observations],
        "saved": not dry_run,
        "installment": installment_with_summary(repos, inst),
    }


def reset_calibration(repos: Repositories, inst_id: str) -> dict:
    """清除校准参数，一键还原成合同口径。

    覆盖值（``period_overrides``）**不动** —— 那是用户逐期手填的，
    与「用哪组参数推算」是两件独立的事，混在一起清会连带丢掉手填的金额。
    """
    inst = require_plan_kind(repos, inst_id, "payment", "还原校准")
    inst.calib_rate_micro = None
    inst.calib_payment_minor = None
    inst.calib_fixed_fee_minor = None
    inst.calib_per_fee_minor = None
    repos.session.flush()
    return installment_with_summary(repos, inst)
