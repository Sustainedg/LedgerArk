"""收入分摊的**写操作**：建计划 / 改计划 / 执行一期 / 提前终止 / 删除。

每个写操作都以「写一条流水 → ``rebuild_journal``」收尾，没有例外。凭证是
流水的派生物（见 :mod:`.shared` 的 docstring），漏掉重建的后果是
「这笔账在试算平衡表上根本不存在」—— 不报错，只是账不平。

三条不可让步的纪律
------------------
1. **期间封存守卫**：动钱之前必调 ``assert_period_open``。它是核心层的唯一
   入口，漏一处就能改到已封存的月份，结账单与分录悄悄分叉。
2. **已执行的既成事实不可改**：金额 / 期数 / 三个科目 / 起始日一律不给改，
   要改就「终止 + 重建」。
3. **每次只执行一期**：不把欠的期数一次补完（理由见 :func:`execute_due`）。
"""
from __future__ import annotations

import datetime as dt

from ....domain.money import from_minor, to_minor
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import closing as closing_service
from ....services import recompute as recompute_service
from .shared import (
    ACTIVE,
    DONE,
    TERMINATED,
    executed_indexes,
    plan_txs,
    progress_of,
    rebuild_journal,
    require_account,
    require_plan,
    schedule_of,
    voucher_index,
    write_receipt,
    write_refund,
    write_release,
)
from .state import plan_detail


def create_plan(repos: Repositories, payload: dict) -> dict:
    """新建分摊计划，**并立即生成收款凭证**。

    「立即生成」既是业务要求也是会计要求：钱已经进了银行账户，账上必须有
    这笔存款与等额的合同负债，否则账户余额与银行对不上。等第一期摊销时再补，
    会让「收款日到第一期摊销日」这一整段时间的账都是错的。
    """
    name = str(payload.get("name") or "").strip()
    if not name:
        raise RepositoryError("请填写客户名称 / 业务摘要", 400)

    total_minor = to_minor(payload.get("total_amount"))
    if total_minor <= 0:
        raise RepositoryError("分摊总额必须大于 0", 400)
    periods = int(payload.get("periods") or 0)
    if periods < 1:
        raise RepositoryError("分摊期数至少为 1 期", 400)

    # 🚨 三个科目的性质校验是本模块全部会计正确性的地基。
    # 合同负债挂到收入科目上时，凭证照样配平、试算平衡照样是平的，
    # 只有「合同负债余额」永远对不上 —— 所以宁可在这里报错，也不放行。
    account_id = require_account(
        repos, payload.get("account_id"), "asset", "收款账户"
    )
    liability_id = require_account(
        repos, payload.get("liability_account_id"), "liability", "合同负债账户"
    )
    income_id = require_account(
        repos, payload.get("income_account_id"), "income", "目标收入账户"
    )

    received_at = payload.get("received_at") or dt.date.today()
    start_date = payload.get("start_date") or received_at
    # 硬约束：第 1 期分摊日不能早于收款日。否则第一张摊销凭证会早于那笔收款
    # —— 凭证仍配平，但合同负债余额会先负后正，且没有任何业务能解释它。
    if start_date < received_at:
        raise RepositoryError(
            "开始分摊日期不能早于收款日期：第一期还没到，合同负债不应该先被核销",
            400,
        )

    closing_service.assert_period_open(repos, received_at, start_date)

    plan = repos.income_shares.create({
        "name": name,
        "party_id": payload.get("party_id"),
        "total_amount_minor": total_minor,
        "currency": str(payload.get("currency") or "CNY").upper(),
        "account_id": account_id,
        "liability_account_id": liability_id,
        "income_account_id": income_id,
        "interval": payload.get("interval") or "monthly",
        "start_date": start_date,
        "periods": periods,
        "received_at": received_at,
        "status": ACTIVE,
        "note": payload.get("note") or "",
    })

    plan.receipt_tx_id = write_receipt(repos, plan)
    repos.session.flush()
    # 收款腿与后续的摊销 / 退款同属一个分摊组：判定层按 income_share_id 回查整组，
    # 取组内最早月份（PRD AC-4：三型同组同范围）。
    scope = recompute_service.scope_for_transactions(
        repos, plan_txs(repos, plan.id), trigger="income_share.create",
        reason=recompute_service.resolve_domain.LINKAGE_CHANGED,
        kind=recompute_service.resolve_domain.CREATE,
    )
    report = rebuild_journal(repos, scope)
    return {**plan_detail(repos, plan), **recompute_service.envelope(report)}


def update_plan(repos: Repositories, plan_id: str, patch: dict) -> dict:
    """改计划（仅名称 / 客户 / 备注）。

    金额、期数、三个科目、分摊起始日**一律不给改** —— 已执行的期次已成事实，
    改这些会让「合同负债余额」与合同对不上，且没有任何流水能解释这个差额
    （凭证仍配平，只有合同负债余额悄悄漂掉）。要改，正确做法是
    「终止 + 重建」（终止时可以把剩余负债一笔退款冲掉），账是干净的。
    """
    plan = require_plan(repos, plan_id)
    for field in ("name", "party_id", "note"):
        value = patch.get(field)
        if value is not None:
            setattr(plan, field, value)
    repos.session.flush()
    return plan_detail(repos, plan)


def execute_period(
    repos: Repositories, plan_id: str, index: int | None = None
) -> dict:
    """执行一期摊销（借 合同负债 / 贷 收入科目）—— **这一步才确认收入**。

    :param index: 指定期号；不传则执行**最早那个未执行**的期。
        「手动立即执行」用来兜底定时任务失败或提前结账 —— 两种场景都要求
        「该做的那一期」是唯一确定的，所以默认取最小未执行期号，而不是
        「今天对应的那一期」（今天未必到期，提前几天结账就得靠手动）。

    记账日期取 ``min(计划日, 今天)``：已到期的是补记（记计划日），还没到期
    的是提前结账（记今天，而这必须是业务明确允许的行为 —— 「手动立即执行
    本期」正是为此存在）。
    """
    plan = require_plan(repos, plan_id)
    if plan.status != ACTIVE:
        raise RepositoryError(
            "该分摊计划已全部摊销完成" if plan.status == DONE
            else "该分摊计划已提前终止，无法继续摊销",
            400,
        )

    txs = plan_txs(repos, plan_id)
    done = executed_indexes(txs)
    pending = [r for r in schedule_of(plan) if int(r["index"]) not in done]
    if not pending:
        raise RepositoryError("所有期次均已执行", 400)

    row = pending[0] if index is None else next(
        (r for r in pending if int(r["index"]) == int(index)), None
    )
    if row is None:
        raise RepositoryError(f"第 {index} 期不存在或已执行", 400)

    book_date = min(row["dueDate"], dt.date.today())
    # 夹住下界：万一起始日填到了未来，今天就会算出「早于收款日」的记账日。
    if book_date < plan.received_at:
        book_date = plan.received_at
    closing_service.assert_period_open(repos, book_date)

    period = int(row["index"])
    write_release(repos, plan, period, int(row["amountMinor"]), book_date)

    # 摊完即置 done。状态是「反查流水之后写回」的，所以它永远与实际一致，
    # 不存在「计划说摊完了但只摊了 3 期」的窗口。
    # 总期数 = 已执行 + 待执行（排期表可能被手改过，所以现场算而不是读 plan.periods）。
    total_periods = len(done) + len(pending)
    if len(done) + 1 >= total_periods:
        plan.status = DONE

    repos.session.flush()
    scope = recompute_service.scope_for_transactions(
        repos, plan_txs(repos, plan_id), trigger="income_share.execute",
        reason=recompute_service.resolve_domain.LINKAGE_CHANGED,
        kind=recompute_service.resolve_domain.CREATE,
    )
    report = rebuild_journal(repos, scope)
    return {**plan_detail(repos, plan), **recompute_service.envelope(report)}


def terminate_plan(repos: Repositories, plan_id: str, payload: dict) -> dict:
    """提前终止：作废剩余期次，并按需生成退款凭证。

    ``refund=True`` 时按**实际剩余合同负债**生成退款（借 合同负债 / 贷 资金账户）。

    退款金额取「总额 − 已摊销」（``progress_of`` 的同一个出口）而不是
    「剩余期次之和」：两者本该相等，但只有前者是**账上的真值**。万一数据被
    手改过（或从旧备份恢复）导致两者不等，用剩余期次之和就会退出一笔与账面
    负债对不上的钱 —— 系统不会报错，只是银行那侧永远平不了。
    """
    plan = require_plan(repos, plan_id)
    if plan.status == TERMINATED:
        raise RepositoryError("该分摊计划已经终止过了", 400)

    txs = plan_txs(repos, plan_id)
    remain = int(progress_of(plan, txs)["liabilityMinor"])

    refund_tx_id = ""
    if payload.get("refund"):
        if remain <= 0:
            # 已全部摊销完，没有剩余负债可退。此时**照常终止、不报错** ——
            # 用户看到的应该是「终止成功，无需退款」，而不是一句让他
            # 以为操作失败的报错。
            pass
        else:
            if not plan.account_id:
                raise RepositoryError("该计划没有收款账户，无法生成退款凭证", 400)
            today = dt.date.today()
            closing_service.assert_period_open(repos, today)
            refund_tx_id = write_refund(
                repos, plan, remain, today,
                (str(payload.get("note") or "").strip()
                 or f"{plan.name} · 提前终止退款"),
            )

    plan.status = TERMINATED
    plan.terminated_at = dt.datetime.now()
    note = str(payload.get("note") or "").strip()
    if note:
        plan.note = note
    repos.session.flush()
    scope = recompute_service.scope_for_transactions(
        repos, plan_txs(repos, plan_id), trigger="income_share.terminate",
        reason=recompute_service.resolve_domain.LINKAGE_CHANGED,
        kind=recompute_service.resolve_domain.UPDATE,
    )
    report = rebuild_journal(repos, scope)

    detail = plan_detail(repos, plan)
    detail["refundTxId"] = refund_tx_id
    detail["refundVoucherNo"] = (
        voucher_index(repos, [refund_tx_id]).get(refund_tx_id, "")
        if refund_tx_id else ""
    )
    detail["refundedThisTime"] = from_minor(remain if refund_tx_id else 0)
    detail.update(recompute_service.envelope(report))
    return detail


def delete_plan(repos: Repositories, plan_id: str) -> dict:
    """删除计划（**已记账流水全部保留**）。

    凭证不受影响 —— 它只认流水。已摊销的收入、已挂的负债都还在账上，
    这与定期交易 / 分期的删除语义一致。

    唯一被拒的情况是**还有未摊销的剩余负债**：直接删会让那笔负债永远挂在
    合同负债科目上、且没有任何计划能解释它 —— 账仍然配平，但用户再也答不出
    「这笔还欠多少」。此时必须先终止（终止时可顺带退款冲掉）。
    """
    plan = require_plan(repos, plan_id)
    txs = plan_txs(repos, plan_id)
    #: 用**真实剩余负债**（已扣退款）判据，与界面显示的「合同负债余额」同源：
    #: 终止并退款之后它是 0，计划可以删 —— 账上确实没有负债悬着了。
    remain = int(progress_of(plan, txs)["outstandingMinor"])

    if remain > 0:
        raise RepositoryError(
            f"该计划还有 {from_minor(remain)} 元未摊销的合同负债，"
            "请先「提前终止」并决定是否退款，再删除计划",
            400,
        )

    repos.income_shares.delete(plan)
    repos.session.flush()
    return {"id": plan_id, "keptTransactions": len(txs)}


def execute_due(
    repos: Repositories, ref: dt.date | None = None
) -> tuple[int, list[str]]:
    """把所有「已到期」的计划各执行一期。返回 ``(成功数, 失败说明)``。

    ⚠️ **每次只做一期**，不「一次把所有欠期都补上」。漏跑三个月之后一口气补
    三张凭证，会让三个月凭空多出三笔收入，用户在报表里很难看出这是补的。
    一次一期 + 下次调度继续，表现就与「一直按月正常摊销」一致；漏掉的那几个月
    由用户用「手动执行本期」逐次补上，补出来的那几期日期仍是各自的计划日。

    单个计划失败**不中断**整批 —— 一个合同的科目被删了，不该让其他合同
    这个月都不摊销。

    🚨 **每个计划都要投回它自己所属的账本**：调用方是跨账本的调度器
    （``Repositories(session)`` 不带作用域），拿它直接执行的话写出的摊销流水
    ``ledger_id`` 为空 —— ``scope()``（``ledger_id == 当前账本``）永远筛不到，
    用户看不见这笔已确认的收入，而 ``rebuild_journal`` 还会退化成「全库重算」。
    读那几步（``plan_txs`` / 排期）同样要按账本读，否则会拿别的账本的流水
    算「已执行期号」。用户手点「立即执行」时调用方本来就绑着账本，
    ``for_ledger`` 结果与原来逐字一致。

    🚨 **每个计划还要套一个保存点**：下面那个 ``except`` 是**吞掉异常继续跑**
    的，而整批共用一个事务。不套保存点的话，失败前已经 flush 的流水会被后面
    那次 commit 一起提交 —— **流水落了库、凭证却没重建**，账面从此不平，
    而且没有任何提示。保存点让「一个计划 = 一个原子单元」。
    """
    today = ref or dt.date.today()
    executed = 0
    failures: list[str] = []

    for plan in repos.income_shares.active_plans():
        target = repos.for_ledger(plan.ledger_id)
        txs = plan_txs(target, plan.id)
        done = executed_indexes(txs)
        due = [
            r for r in schedule_of(plan)
            if int(r["index"]) not in done and r["dueDate"] <= today
        ]
        if not due:
            continue
        try:
            with repos.session.begin_nested():
                execute_period(target, plan.id)
            executed += 1
        except RepositoryError as exc:
            failures.append(f"{plan.name}：{exc.message}")
        except Exception as exc:  # 调度器不能因单个计划崩掉
            failures.append(f"{plan.name}：{exc}")

    return executed, failures
