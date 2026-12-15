# AI生成
"""边界快照的**纯算术**与**口径指纹**（纯函数，零 IO）。

快照是什么
----------
某期间 ``P`` 期末，重算在第 ``P+1`` 期恢复时所需的全部累计状态。没有它，
「从 6 月开始重算」在数学上不成立 —— 中间期间的结果依赖它之前全部期间的累计量
（见 ``docs/架构/system-architecture.md`` §1.2 的四条链）。

本模块只做两件事：
1. **指纹**：把口径（基准币种 / 成本结转方法 / 科目集合 / 汇率数据 / 算法版本）
   摘要成一个 sha256。任一项变了指纹就变，快照一律作废 —— 这是「全量变更必触发全量」
   在数据层的兜底判据。
2. **推进**：``advance(state, 本期流水) -> 新 state``。它**不自己算金额**：
   持仓成本走 :func:`domain.cost_basis.replay`，未结转损益走
   :func:`domain.closing.apply_flows` —— 与全量重建是同一段实现，因此
   「从快照继续」与「从首期开始」不可能分叉。

快照永远不是第二真相源：可丢弃（删光仍能 GLOBAL 算对）、可验证（三重校验）、
只加速不权威（读取路径只认 ``journal_*``）。
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Callable

from . import closing as closing_domain
from . import cost_basis as cost_basis_domain

#: 重算算法版本。**纯函数逻辑一改就必须 +1**，否则老快照会被当成有效而静默用错口径。
ALG_VERSION = 1

#: 快照状态三段的键
LOTS = "lots"
PENDING = "pendingPnl"
PENDING_PERIODS = "pendingPeriods"
BALANCES = "balances"
WATERMARK = "watermark"


# ------------------------------------------------------------------
# 指纹
# ------------------------------------------------------------------
def _digest(rows: Iterable[tuple]) -> str:
    """对一组**顺序无关**的元组做定长摘要（先排序再序列化）。"""
    payload = json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def accounts_digest(accounts: Sequence) -> str:
    """科目集合摘要：id / 性质 / 父科目 / 是否系统 / 币种 / 期初余额。

    为什么期初余额也在里面：期初建账凭证影响其后**全部**余额，改期初必然全量。
    把它并进指纹，就能让「忘了显式报 GLOBAL」的写路径至少不会复用一份过期快照。
    """
    rows = [
        (
            str(getattr(acc, "id", "")),
            str(getattr(acc, "nature", "") or ""),
            str(getattr(acc, "parent_id", "") or ""),
            bool(getattr(acc, "is_system", False)),
            str(getattr(acc, "currency", "") or ""),
            int(getattr(acc, "initial_balance_minor", 0) or 0),
        )
        for acc in accounts
    ]
    return _digest(rows)


def rates_digest(rows: Iterable[tuple]) -> str:
    """历史汇率摘要：(币种, 日期, 中间价)。改一个历史汇率 ⇒ 全部相关快照失效。"""
    return _digest(
        (str(currency), str(day), int(rate or 0)) for currency, day, rate in rows
    )


def fingerprint(
    *,
    base_currency: str,
    cost_method: str,
    accounts_hash: str,
    rates_hash: str,
    alg_version: int = ALG_VERSION,
) -> str:
    """口径指纹（sha256 hex）：基准币种 / 成本结转方法 / 科目集合 / 汇率数据 / 算法版本。"""
    payload = json.dumps(
        {
            "algVersion": int(alg_version),
            "baseCurrency": str(base_currency or ""),
            "costMethod": str(cost_method or ""),
            "accounts": accounts_hash,
            "rates": rates_hash,
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------
# 状态
# ------------------------------------------------------------------
def empty_state() -> dict:
    """空快照 = 全量重算的起始状态。"""
    return {
        LOTS: {},
        PENDING: closing_domain.empty_pending(),
        PENDING_PERIODS: [],
        WATERMARK: [],
        BALANCES: {},
    }


def normalize_state(payload: Mapping[str, Any] | None) -> dict:
    """把库里的 JSON payload 归一到内存状态形状（缺项按空处理，不抛错）。"""
    state = empty_state()
    if not payload:
        return state
    lots = payload.get(LOTS) or {}
    state[LOTS] = {
        str(account_id): [[int(qty), int(cost)] for qty, cost in lots_list]
        for account_id, lots_list in lots.items()
    }
    state[PENDING] = closing_domain.pending_from(payload.get(PENDING))
    state[PENDING_PERIODS] = [str(p) for p in (payload.get(PENDING_PERIODS) or [])]
    state[WATERMARK] = sorted({str(p) for p in (payload.get(WATERMARK) or [])})
    state[BALANCES] = {
        str(account_id): int(value)
        for account_id, value in (payload.get(BALANCES) or {}).items()
    }
    return state


def state_payload(state: Mapping[str, Any]) -> dict:
    """内存状态 -> 可落库的 JSON（金额全为最小单位整数，禁止浮点）。"""
    return {
        LOTS: {
            str(account_id): [[int(qty), int(cost)] for qty, cost in lots]
            for account_id, lots in (state.get(LOTS) or {}).items()
        },
        PENDING: closing_domain.pending_from(state.get(PENDING)),
        PENDING_PERIODS: [str(p) for p in (state.get(PENDING_PERIODS) or [])],
        WATERMARK: sorted({str(p) for p in (state.get(WATERMARK) or [])}),
        BALANCES: {
            str(account_id): int(value)
            for account_id, value in (state.get(BALANCES) or {}).items()
        },
    }


def lots_for_replay(state: Mapping[str, Any]) -> dict[str, list[tuple[int, int]]]:
    """把快照里的持仓转成 ``cost_basis.replay`` 认的起始账本。"""
    return {
        str(account_id): [(int(qty), int(cost)) for qty, cost in lots]
        for account_id, lots in (state.get(LOTS) or {}).items()
    }


# ------------------------------------------------------------------
# 推进
# ------------------------------------------------------------------
@dataclass
class Advanced:
    """一个期间推进后的结果（服务层据此落库）。"""

    state: dict
    sell_costs: dict[str, int] = field(default_factory=dict)
    #: 该期间的结转计划项（``closing.schedule`` 的原始形状），未结账/无发生额时为 None
    item: dict | None = None
    oversold: dict[str, int] = field(default_factory=dict)

    @property
    def carry(self) -> dict | None:
        return (self.item or {}).get("carry")


def advance(
    state: Mapping[str, Any],
    *,
    period: str,
    transactions: Sequence,
    method: str,
    accounts: Sequence,
    base_currency: str,
    rate_for: Callable[[str, Any], int],
    scope: str | None = None,
    voucher_lines_of: Callable[[str], list] | None = None,
    closed: bool = False,
    closed_periods: Iterable[str] = (),
) -> Advanced:
    """把状态从 ``period-1`` 期末推进到 ``period`` 期末（纯函数）。

    :param transactions: **仅本期**的流水（含已结账期间内的流水；软删的已过滤）。
    :param closed_periods: 全量已结账期间集合 —— 传给 ``closing.schedule`` 是为了
        让「空月份封存」也出现在计划里；本期的结账与否由 ``closed`` 单独表达。
    """
    # ① 持仓成本：从快照账本继续回放（与全量同一实现）
    sell_costs, lots, oversold = cost_basis_domain.replay(
        transactions, method=method, books=lots_for_replay(state)
    )

    # ② 未结转损益：从快照累计桶继续累加（与全量同一实现）
    plan = closing_domain.schedule(
        accounts, transactions,
        base_currency=base_currency,
        rate_for=rate_for,
        closed_periods=(period,) if closed else (),
        sell_costs=sell_costs,
        scope=scope,
        voucher_lines_of=voucher_lines_of,
        seed_pending=state.get(PENDING),
        forced_periods=(period,),
    )
    item = closing_domain.find(plan, period)
    pending = closing_domain.pending_from(state.get(PENDING))
    pending_periods = list(state.get(PENDING_PERIODS) or [])
    if item:
        closing_domain.apply_flows(
            pending, {**item["flows"], "accounts": item.get("flowAccounts") or {}}
        )
        if item.get("transactionCount"):
            pending_periods.append(period)

    new_closed = sorted({*(state.get(WATERMARK) or []), *((period,) if closed else ())})
    if closed:
        item = dict(item) if item else {"period": period}
        # 结转后累计桶清零 —— 与全量 schedule 的语义逐字一致
        pending = closing_domain.empty_pending()
        pending_periods = []

    new_state = {
        LOTS: {account_id: [list(lot) for lot in lots_list]
               for account_id, lots_list in lots.items()},
        PENDING: pending,
        PENDING_PERIODS: pending_periods,
        WATERMARK: new_closed,
        BALANCES: dict(state.get(BALANCES) or {}),
    }
    return Advanced(state=new_state, sell_costs=sell_costs, item=item, oversold=oversold)


def watermark_matches(snapshot_watermark: Iterable[str], closed_now: Iterable[str], period: str) -> bool:
    """快照的 ``watermark`` 是否与库中 ``period_closings`` 一致（只比 ≤ 该期间的部分）。"""
    expected = {p for p in closed_now if p <= period}
    return set(snapshot_watermark) == expected
