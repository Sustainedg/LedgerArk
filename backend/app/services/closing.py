"""月末结账的编排层：结账计划读出口、结账 / 反结账、期间锁定守卫。

与相邻模块的分工
----------------
* ``domain/closing.py``  —— 纯函数：期间工具 + 结转计划 + 结转凭证，零 IO
* ``services/closing.py`` —— 本模块：把 IO（已结账期间、净资产、汇率）喂给 domain，
  并把结果整形给接口层
* ``services/journaling.py`` —— 落库：把结转凭证写进 ``journal_lines``

结账 = 两件事
-------------
1. **封存期间**：写操作一律先过 :func:`assert_period_open`，命中已结账期间就拒绝；
2. **结转损益**：新增 / 删除一行 ``period_closings`` 后全量重建分录，
   ``domain/closing`` 会据此生成 / 撤销该期间的结转凭证。

所以「反结账」不需要任何补偿动作 —— 重建分录是全量的，撤销一行记录即撤销结转。

⚠️ 一处必须记住的口径差异：结账卡片里的金额是**分录口径**（``base_amount_minor``，
写库时按交易日汇率冻结），统计页是**重估口径**（外币按当前中间价折）。本位币流水
两者永远相等，外币流水会差一个未实现重估 —— 这是设计如此，不是 bug。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ..domain import closing as closing_domain
from ..domain.money import from_minor
from ..repositories.base import NotFound, RepositoryError
from ..repositories.repos import Repositories
from . import fx as fx_service
from . import recompute as recompute_service
from . import serializers as S


# ------------------------------------------------------------------
# 已结账期间
# ------------------------------------------------------------------
def closed_periods(repos: Repositories) -> set[str]:
    return set(repos.closings.periods())


def assert_period_open(repos: Repositories, *dates: dt.date | None) -> None:
    """校验这些日期所属期间均未结账，否则抛 400。

    这是**期间封存的唯一入口**。任何会改动某一天账务的写操作都必须先调它：
    漏掉一处，用户就能改到已封存的月份，结账单与分录悄悄分叉且不报错。
    """
    closed = closed_periods(repos)
    if not closed:
        return
    hit = sorted({closing_domain.period_of(d) for d in dates
                  if d is not None and closing_domain.period_of(d) in closed})
    if hit:
        raise RepositoryError(
            f"期间 {'、'.join(hit)} 已结账，该期间的流水不能再新增 / 修改 / 删除 / 恢复。"
            "如需改动，请先在「设置 · 月末结账」中反结账。"
        )


# ------------------------------------------------------------------
# 结账计划（列表 / 预览共用同一段计算）
# ------------------------------------------------------------------
def _schedule(repos: Repositories, closed: set[str]) -> list[dict]:
    base_currency = repos.settings.get_singleton().base_currency
    return closing_domain.schedule(
        repos.accounts.list(),
        repos.transactions.list(),
        base_currency=base_currency,
        rate_for=fx_service.rate_for(repos, base_currency),
        closed_periods=closed,
        # scope 必须传：domain 层拿它给兜底科目加域（不加域 ⇒ 结账挂到空科目 ⇒ 500）
        scope=repos.scope_token,
        # 借贷记账凭证的损益腿在子表里（个人账本恒空，不影响既有口径）
        voucher_lines_of=lambda tx_id: repos.voucher_lines.lines_for(tx_id),
    )


def _net_worth_at(repos: Repositories, day: dt.date) -> Decimal:
    """截至某日的净资产（按当前中间价重估，与 /api/net-worth 同口径）。"""
    from . import balances as balances_service

    return balances_service.net_worth(repos, up_to=day)["net"]


def _snapshot(repos: Repositories, item: dict, row_map: dict) -> dict:
    """把计划里的一项 + 结账记录 + 净资产，整形成一张「结账单」。"""
    flows = item["flows"]
    carry = item.get("carry") or flows
    row = row_map.get(item["period"])
    start, end = item["start"], item["end"]
    # 期初净资产 = 上一天收市（含），期初余额也在这份余额表里，所以期初是有数的
    opening = _net_worth_at(repos, start - dt.timedelta(days=1))
    closing = _net_worth_at(repos, end)

    return {
        "period": item["period"],
        "label": item["label"],
        "periodStart": start.isoformat(),
        "periodEnd": end.isoformat(),
        "transactionCount": item["transactionCount"],
        # ---- 本期发生额（分录口径：按交易日汇率冻结）----
        "income": float(from_minor(flows["income"])),
        "expense": float(from_minor(flows["expense"])),
        "net": float(from_minor(closing_domain.net_minor(flows))),
        "fxGain": float(from_minor(flows["fxGain"])),
        "fxLoss": float(from_minor(flows["fxLoss"])),
        "fxNet": float(from_minor(flows["fxGain"] - flows["fxLoss"])),
        # ---- 本次实际结转额（含更早未结账期间的累计额）----
        "carryIncome": float(from_minor(carry["income"])),
        "carryExpense": float(from_minor(carry["expense"])),
        "carryNet": float(from_minor(closing_domain.net_minor(carry))),
        "sweepsEarlier": bool(item.get("sweepsEarlier")),
        #: 本次结转顺带结掉的更早期间（界面据此提示，避免用户以为只结了本期）
        "sweptPeriods": list(item.get("sweptPeriods") or []),
        # ---- 净资产 ----
        "openingNetWorth": float(opening),
        "closingNetWorth": float(closing),
        "netWorthDelta": float(closing - opening),
        # ---- 封存状态 ----
        "closed": item["closed"],
        "closedAt": (row["closedAt"] if row else None),
        "note": (row["note"] if row else ""),
    }


def _row_map(repos: Repositories) -> dict:
    """已结账期间 -> 序列化后的记录（``{period, note, closedAt}``）。"""
    return {row["period"]: row
            for row in (S.period_closing_out(r) for r in repos.closings.list())}


# ------------------------------------------------------------------
# 对外：列表
# ------------------------------------------------------------------
def list_closings(repos: Repositories) -> dict:
    """已结账期间列表 + 待结账期间建议 + 汇总。

    ``items`` 同时包含**未结账**的期间（``closed=false``），因为前端要把
    「哪些月份有账、哪些已封存」一次画齐 —— 但接口不会给出未来的空月份。
    """
    closed = closed_periods(repos)
    rows = _row_map(repos)
    items = [_snapshot(repos, item, rows) for item in _schedule(repos, closed)]

    today = dt.date.today()
    open_items = [i for i in items if not i["closed"]]
    # 建议结账的期间：最后一个「已结束的月份」里有账、且还没结账的那个
    suggested = None
    for item in reversed(open_items):
        if dt.date.fromisoformat(item["periodEnd"]) < today:
            suggested = item["period"]
            break
    if suggested is None and open_items:
        suggested = open_items[-1]["period"]

    closed_items = [i for i in items if i["closed"]]
    return {
        "items": items,
        "closedPeriods": sorted(closed),
        "suggestedPeriod": suggested,
        "today": today.isoformat(),
        "summary": {
            "closedCount": len(closed_items),
            "openCount": len(open_items),
            "lastClosedPeriod": closed_items[-1]["period"] if closed_items else None,
            "carriedNet": float(sum(Decimal(str(i["carryNet"])) for i in closed_items)),
            #: 有账可结的最早 / 最晚期间（供前端月份选择器限制范围）
            "firstPeriod": items[0]["period"] if items else None,
            "lastPeriod": items[-1]["period"] if items else None,
        },
    }


# ------------------------------------------------------------------
# 对外：预览
# ------------------------------------------------------------------
def preview(repos: Repositories, period: str) -> dict:
    """结账预览（**不落库**）：如果现在结账，会结转多少、期末净资产是多少。

    实现上把目标期间临时并进「已结账集合」再走一遍 :func:`_schedule`，
    因此预览与真正结账用的是同一段代码，不会出现「预览一个数、结账另一个数」。
    """
    _validate_period(period)
    closed = closed_periods(repos)
    already = period in closed
    item = closing_domain.find(_schedule(repos, closed | {period}), period)
    if item is None:
        # 期间内既没有流水也没有结账记录：给一份全 0 的账单，让用户能「封存空月份」
        start, end = closing_domain.period_bounds(period)
        item = {
            "period": period,
            "label": closing_domain.period_label(period),
            "start": start,
            "end": end,
            "transactionCount": 0,
            "flows": {k: 0 for k in ("income", "expense", "fxGain", "fxLoss")},
            "closed": True,
            "carry": {k: 0 for k in ("income", "expense", "fxGain", "fxLoss")},
            "sweepsEarlier": False,
            "sweptPeriods": [],
        }
    data = _snapshot(repos, item, _row_map(repos))
    # 预览时该期间被临时当成「已结账」才能算出结转额，但展示上要还原真实状态，
    # 否则前端会把「正在预览」误显示成「已结账」。
    data["closed"] = already
    data["alreadyClosed"] = already
    data["closable"] = not already
    #: 该期间之后（含该期间末）还没结账的更早月份 —— 决定要不要提醒用户
    data["earlierOpenPeriods"] = sorted(
        p for p in _open_periods_before(repos, closed, period) if p != period
    )
    return data


def _open_periods_before(repos: Repositories, closed: set[str], period: str) -> list[str]:
    rows = _schedule(repos, closed)
    return [r["period"] for r in rows if r["period"] <= period and not r["closed"]]


# ------------------------------------------------------------------
# 对外：结账 / 反结账
# ------------------------------------------------------------------
def close(repos: Repositories, period: str, note: str = "") -> dict:
    """执行月末结账：封存期间 + 生成结转损益凭证。"""
    from . import journaling

    _validate_period(period)
    if repos.closings.is_closed(period):
        raise RepositoryError(f"{period} 已经结账，无需重复操作")
    start, _end = closing_domain.period_bounds(period)
    if start > dt.date.today():
        raise RepositoryError(f"{period} 尚未开始，不能对未来的期间结账")

    repos.closings.create({"period": period, "note": (note or "").strip()})
    # 分录是派生数据：新增一行结账记录后重算，结转凭证随之出现。
    # 影响范围 = 该期间起至最新（PRD AC-6）：本期结转出现后，其后每一期的
    # 余额承接都要跟着更新；它之前的期间一个字节都不动。
    scope = recompute_service.scope_from_periods(
        repos, (period,),
        trigger="closing.close",
        reason=recompute_service.resolve_domain.CLOSING_CHANGED,
        kind=recompute_service.resolve_domain.CLOSE,
    )
    report = journaling.rebuild_journal(repos, scope)

    data = preview(repos, period)
    # preview 是按「调用后」的状态算的，此刻该期间必然已在已结账集合里，
    # 于是会报 alreadyClosed=True —— 读起来像「本次调用什么也没做」。
    # 结账结果里这个字段的语义必须是「调用**之前**就已结账」，故显式还原。
    data["alreadyClosed"] = False
    return {**data, **recompute_service.envelope(report)}


def reopen(repos: Repositories, period: str) -> dict:
    """反结账：解除期间封存并撤销该期间的结转凭证。

    不阻止反结账 —— 结账是「封存」不是「销毁」，必须留一条回头路。
    """
    from . import journaling

    row = repos.closings.by_period(period)
    if row is None:
        raise NotFound(f"{period} 尚未结账，无法反结账")
    repos.closings.delete(row)
    # 反结账 ⇒ fromPeriod = 被反结账期间（架构 §4.6）：该期结转凭证被撤销，
    # 其后期间逐期承接（PRD AC-6）。
    scope = recompute_service.scope_from_periods(
        repos, (period,),
        trigger="closing.reopen",
        reason=recompute_service.resolve_domain.CLOSING_CHANGED,
        kind=recompute_service.resolve_domain.REOPEN,
    )
    report = journaling.rebuild_journal(repos, scope)
    return {
        "period": period,
        "closed": False,
        "closedPeriods": sorted(closed_periods(repos)),
        **recompute_service.envelope(report),
    }


# ------------------------------------------------------------------
# 内部工具
# ------------------------------------------------------------------
def _validate_period(period: str) -> None:
    try:
        closing_domain.parse_period(period)
    except ValueError as exc:
        raise RepositoryError(str(exc)) from exc
