"""收入分摊的读模型：概览 / 计划列表 / 计划详情（含期数列表）。

只读、零写入。前端「只渲染」的纪律在这里的对应物是：**所有金额与状态都由
本层算好下发**，前端不再自己数「已执行几期」。

期数列表由「计划排期 × 已记账流水」合成 —— 计划排期说「这一期应该在几号」，
流水说「这一期到底记了没有」，两者合成才是真相。少读任何一个都会显示错。
"""
from __future__ import annotations

from ....domain.balances import SHARE_RELEASE
from ....domain.money import from_minor, to_minor
from ....repositories.repos import Repositories
from ..domain.amortization import per_period_amount
from .shared import (
    ACTIVE,
    DONE,
    INTERVAL_LABELS,
    executed_indexes,
    plan_txs,
    progress_of,
    require_plan,
    refunded_minor,
    schedule_of,
    voucher_index,
)


def period_rows(plan, txs, vouchers: dict[str, str]) -> list[dict]:
    """期数列表：计划排期 × 已执行状态（含凭证编号）。

    这是「每期预计执行时间 / 分摊金额 / 状态 / 关联凭证编号」的**唯一**出口 ——
    列表页与详情页读同一份，不会出现两处状态不一样。

    「已执行」永远从流水反查，表里不存这个状态（理由见 ``shared`` 的 docstring）。
    """
    done = executed_indexes(txs)
    #: 期号 → 流水。同一期只应有一条；多出来的是数据被手改过的痕迹，
    #: 取第一条即可，不必为此报错 —— 流水仍是真相源。
    by_index = {
        int(tx.period_index): tx
        for tx in txs
        if tx.type == SHARE_RELEASE and tx.period_index is not None
    }

    out = []
    for row in schedule_of(plan):
        index = int(row["index"])
        tx = by_index.get(index)
        executed = index in done
        out.append({
            "index": index,
            "amount": from_minor(row["amountMinor"]),
            "dueDate": row["dueDate"].isoformat(),
            "executed": executed,
            #: 记的是**实际记账日**而不是计划日 —— 提前 / 延后结账都可能，
            #: 界面上必须让用户看见真实发生的那天。
            "executedAt": tx.date.isoformat() if tx is not None else None,
            "txId": tx.id if tx is not None else None,
            "voucherNo": vouchers.get(tx.id, "") if executed and tx is not None else "",
        })
    return out


def plan_out(plan, txs, vouchers: dict[str, str]) -> dict:
    """计划的视图（列表与详情共用一份，详情另附 ``periodRows``）。

    刻意**不**拆成两个函数：列表页与详情页一旦分家，「已确认收入」这个数字
    就会在两处各算一遍，迟早漂开。
    """
    stat = progress_of(plan, txs)
    total = int(plan.total_amount_minor or 0)
    return {
        "id": plan.id,
        "name": plan.name,
        "partyId": plan.party_id,
        "totalAmount": from_minor(total),
        "currency": plan.currency,
        "accountId": plan.account_id,
        "liabilityAccountId": plan.liability_account_id,
        "incomeAccountId": plan.income_account_id,
        "interval": plan.interval,
        "intervalLabel": INTERVAL_LABELS.get(plan.interval, plan.interval),
        "startDate": plan.start_date.isoformat(),
        "periods": plan.periods,
        "receivedAt": plan.received_at.isoformat(),
        "status": plan.status,
        "note": plan.note,
        "terminatedAt": (
            plan.terminated_at.isoformat() if plan.terminated_at else None
        ),
        # ── 进度（全部由流水反查）──
        "executedCount": stat["executedCount"],
        "releasedAmount": from_minor(stat["releasedMinor"]),
        #: 合同负债**真实剩余余额** = 总额 − 已摊销 − 已退款（见 shared.progress_of）。
        #: 它就是试算平衡表里那个合同负债科目上的数 —— 两者必须相等，
        #: 退款后尤其如此：账上归零了，界面上也必须显示 0。
        "liabilityBalance": from_minor(stat["outstandingMinor"]),
        #: 已退款金额（终止时冲销的那笔）。退款本身不确认损益，只是负债与
        #: 资金账户同时减少，所以它不进「已确认收入」。
        "refundedAmount": from_minor(refunded_minor(txs)),
        "pendingAmount": from_minor(stat["pendingMinor"]),
        "perPeriodAmount": per_period_amount(total, plan.periods),
        "nextIndex": stat["nextIndex"],
        "nextDueDate": (
            stat["nextDueDate"].isoformat() if stat["nextDueDate"] else None
        ),
        "nextAmount": (
            from_minor(stat["nextAmountMinor"])
            if stat["nextAmountMinor"] is not None else None
        ),
        # ── 凭证 ──
        "receiptTxId": plan.receipt_tx_id,
        "receiptVoucherNo": vouchers.get(plan.receipt_tx_id or "", ""),
    }


def plan_detail(repos: Repositories, plan) -> dict:
    """单个计划的详情（计划视图 + 期数列表 + 可执行性标记）。"""
    txs = plan_txs(repos, plan.id)
    stat = progress_of(plan, txs)
    vouchers = voucher_index(
        repos, [tx.id for tx in txs] + [plan.receipt_tx_id]
    )
    out = plan_out(plan, txs, vouchers)
    out["periodRows"] = period_rows(plan, txs, vouchers)
    out["remainMinor"] = int(stat["outstandingMinor"])
    #: 还能不能执行 / 终止 —— 详情页据此决定按钮是否可点，而不是点了才报 400。
    has_pending = stat["pendingCount"] > 0
    out["canExecute"] = plan.status == ACTIVE and has_pending
    out["canTerminate"] = plan.status == ACTIVE and has_pending
    out["executedIndexes"] = sorted(executed_indexes(txs))
    return out


def build_list(repos: Repositories) -> dict:
    """模块聚合读模型：概览 + 计划列表（含期数列表）。

    列表页直接吃这一个接口，不为「列表要不要带期数」再开一个 —— 期数最多
    几百行，随计划一起下发省掉一次往返。真正的大数据量场景（成千上万个计划）
    该给列表页另开一个摘要接口；那是规模问题，不是现在该付的复杂度。

    概览里的三个金额是**逐计划累加**而不是另算一遍 —— 少一处口径就少一处
    「总数与明细加起来对不上」。
    """
    plans = repos.income_shares.list()
    items: list[dict] = []
    agg: dict[str, int] = {
        "total": 0, "released": 0, "liability": 0,
        "active": 0, "done": 0, "terminated": 0,
    }

    for plan in plans:
        detail = plan_detail(repos, plan)
        items.append(detail)
        agg["total"] += int(plan.total_amount_minor or 0)
        agg["released"] += to_minor(detail["releasedAmount"])
        agg["liability"] += to_minor(detail["liabilityBalance"])
        if plan.status == ACTIVE:
            agg["active"] += 1
        elif plan.status == DONE:
            agg["done"] += 1
        else:
            agg["terminated"] += 1

    return {
        "plans": items,
        "summary": {
            "planCount": len(items),
            "activeCount": agg["active"],
            "doneCount": agg["done"],
            "terminatedCount": agg["terminated"],
            "totalAmount": from_minor(agg["total"]),
            "releasedAmount": from_minor(agg["released"]),
            "liabilityBalance": from_minor(agg["liability"]),
        },
        "intervals": [{"v": k, "lbl": v} for k, v in INTERVAL_LABELS.items()],
    }


def get_detail(repos: Repositories, plan_id: str) -> dict:
    return plan_detail(repos, require_plan(repos, plan_id))
