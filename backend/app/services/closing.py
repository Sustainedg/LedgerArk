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

from sqlalchemy.exc import IntegrityError

from ..domain import closing as closing_domain
from ..domain.ledger_roles import can_manage_closing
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


def _error(code: str, message: str,
           periods: list[str] | None = None) -> RepositoryError:
    """构造带稳定 ``code`` 的业务错误（状态码来自 domain 的唯一闭集）。"""
    extra: dict = {"code": code}
    if periods:
        extra["periods"] = list(periods)
    return RepositoryError(
        message,
        closing_domain.CLOSING_ERROR_CODES[code],
        extra=extra,
    )


def _current_ledger(repos: Repositories):
    """校验当前账本类型：仅 enterprise / team 支持月末结账。"""
    if not repos.ledger_id:
        raise _error("closing_not_supported", "月末结账仅适用于企业 / 团队账本")
    ledger = repos.ledgers.get(repos.ledger_id)
    if ledger is None or ledger.kind not in ("enterprise", "team"):
        raise _error("closing_not_supported", "月末结账仅适用于企业 / 团队账本")
    return ledger


def _role(repos: Repositories) -> str | None:
    return repos.ledger_members.role_of(repos.ledger_id, repos.user_id)


def _permissions(role: str | None) -> dict:
    can = can_manage_closing(role)
    return {"role": role, "canClose": can, "canReopen": can}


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
            f"该期间已结账（{'、'.join(hit)}），该期间的流水不能再新增 / 修改 / 删除 / 恢复。"
            "请先反结账：侧栏「月末结账」（#/closings）。"
        )


def assert_ledger_open(repos: Repositories) -> None:
    """整本账替换 / 清空前检查是否存在任何已结账期间（架构 §13.7-7）。"""
    closed = sorted(closed_periods(repos))
    if closed:
        raise RepositoryError(
            f"账本仍有已结账期间（{'、'.join(closed)}），不能整体覆盖。"
            "请先在「月末结账」（#/closings）按逆序反结账。",
            closing_domain.CLOSING_ERROR_CODES["ledger_has_closed_periods"],
            extra={"code": "ledger_has_closed_periods", "periods": closed},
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
    """结账列表 + 汇总 + 权限 + 下一步可结期间（架构 §13.8.3）。"""
    _current_ledger(repos)
    role = _role(repos)
    permissions = _permissions(role)
    closed = closed_periods(repos)
    row_map = _row_map(repos)
    schedule_rows, visible_periods, current_period, today = _period_context(repos, closed)

    items: list[dict] = []
    for scheduled in schedule_rows:
        period = scheduled["period"]
        if period > current_period:
            continue
        data = _snapshot(repos, scheduled, row_map)
        close_decision = closing_domain.evaluate_close_order(
            period, closed, visible_periods, today)
        reopen_decision = closing_domain.evaluate_reopen_order(
            period, closed, visible_periods)
        data["closeBlock"] = _block(close_decision)
        data["reopenBlock"] = _block(reopen_decision)
        data["canClose"] = bool(permissions["canClose"]
                                and not data["closed"]
                                and data["closeBlock"] is None)
        data["canReopen"] = bool(permissions["canReopen"]
                                 and data["closed"]
                                 and data["reopenBlock"] is None)
        items.append(data)

    open_items = [i for i in items if not i["closed"]]
    # 建议结账的期间：最后一个「已结束的月份」里有账、且还没结账的那个
    suggested = None
    for item in reversed(open_items):
        if dt.date.fromisoformat(item["periodEnd"]) < today:
            suggested = item["period"]
            break
    if suggested is None and open_items:
        suggested = open_items[-1]["period"]

    next_closable = None
    for item in items:
        if item["closed"]:
            continue
        decision = closing_domain.evaluate_close_order(
            item["period"], closed, visible_periods, today)
        if decision["allowed"]:
            next_closable = item["period"]
            break

    closed_items = [i for i in items if i["closed"]]
    earliest_visible = min(visible_periods) if visible_periods else current_period
    return {
        "items": items,
        "closedPeriods": sorted(closed),
        "suggestedPeriod": suggested,
        "nextClosablePeriod": next_closable,
        "selectableRange": {
            "fromPeriod": earliest_visible,
            "toPeriod": current_period,
        },
        "permissions": permissions,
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
    _current_ledger(repos)
    role = _role(repos)
    closed = closed_periods(repos)
    _rows, visible_periods, _current_period, today = _period_context(repos, closed)
    return _preview_data(repos, period, closed, visible_periods, today, role)


# ------------------------------------------------------------------
# 对外：结账 / 反结账
# ------------------------------------------------------------------
def close(repos: Repositories, period: str, note: str = "",
          preview_token: str | None = None) -> dict:
    """执行月末结账：封存期间 + 生成结转损益凭证。"""
    from . import journaling

    _validate_period(period)
    _current_ledger(repos)
    role = _role(repos)
    if not can_manage_closing(role):
        raise _error("closing_role_required", "仅账本 owner / admin 可结账 / 反结账")

    clean_note = (note or "").strip()
    if len(clean_note) > 200:
        raise RepositoryError("结账备注最长 200 字", 400)

    # 先取账本写锁，再在锁内重新读取已结账集合做顺序判定。
    repos.ledgers.lock_for_closing(repos.ledger_id)
    closed = closed_periods(repos)
    _rows, visible_periods, _current_period, today = _period_context(repos, closed)
    decision = closing_domain.evaluate_close_order(
        period, closed, visible_periods, today)
    if not decision["allowed"]:
        raise _error(decision["code"], decision["message"],
                     decision.get("periods"))

    if preview_token:
        before = _preview_data(repos, period, closed, visible_periods, today, role)
        if before["previewToken"] != preview_token:
            raise _error("preview_stale", "账务数据已变化，请重新预览")

    try:
        repos.closings.create({"period": period, "note": clean_note})
    except IntegrityError as exc:
        raise _error("period_already_closed", "该期间已结账") from exc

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

    data = _snapshot_for_period(repos, period, closed | {period})
    data["closed"] = True
    # 返回字段语义 = 调用之前是否已结账；本次是首次结账，故恒为 False。
    data["alreadyClosed"] = False
    data["closable"] = False
    data["closeBlock"] = None
    data["permissions"] = _permissions(role)
    return {**data, **recompute_service.envelope(report)}


def reopen(repos: Repositories, period: str) -> dict:
    """反结账：解除期间封存并撤销该期间的结转凭证。

    不阻止反结账 —— 结账是「封存」不是「销毁」，必须留一条回头路。
    """
    from . import journaling

    _validate_period(period)
    _current_ledger(repos)
    role = _role(repos)
    if not can_manage_closing(role):
        raise _error("closing_role_required", "仅账本 owner / admin 可结账 / 反结账")

    repos.ledgers.lock_for_closing(repos.ledger_id)
    closed = closed_periods(repos)
    _rows, visible_periods, _current_period, _today = _period_context(repos, closed)
    decision = closing_domain.evaluate_reopen_order(period, closed, visible_periods)
    if not decision["allowed"]:
        raise _error(decision["code"], decision["message"],
                     decision.get("periods"))

    row = repos.closings.by_period(period)
    if row is None:
        raise _error("period_not_closed", "该期间尚未结账")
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
        "permissions": _permissions(role),
        **recompute_service.envelope(report),
    }


# ------------------------------------------------------------------
# 内部工具
# ------------------------------------------------------------------
def _period_context(repos: Repositories, closed: set[str]):
    """读取 P_visible（唯一口径，架构 §13.5.1）与当前自然月。"""
    rows = _schedule(repos, closed)
    today = dt.date.today()
    current_period = closing_domain.period_of(today)
    visible = {row["period"] for row in rows if row["period"] <= current_period}
    return rows, visible, current_period, today


def _block(decision: dict) -> dict | None:
    if decision.get("allowed"):
        return None
    return {
        "code": decision.get("code"),
        "message": decision.get("message") or "",
        "periods": list(decision.get("periods") or []),
    }


def _snapshot_for_period(repos: Repositories, period: str,
                         closed_for_calc: set[str]) -> dict:
    item = closing_domain.find(_schedule(repos, closed_for_calc), period)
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
    return _snapshot(repos, item, _row_map(repos))


def _preview_data(repos: Repositories, period: str, closed: set[str],
                  visible_periods: set[str], today: dt.date,
                  role: str | None) -> dict:
    decision = closing_domain.evaluate_close_order(
        period, closed, visible_periods, today)
    already = period in closed
    data = _snapshot_for_period(repos, period, closed | {period})
    data["closed"] = already
    data["alreadyClosed"] = already
    data["closable"] = decision["allowed"]
    data["closeBlock"] = _block(decision)
    data["earlierOpenPeriods"] = (
        list(decision["periods"])
        if decision["reason"] == "earlier_period_open" else []
    )
    data["permissions"] = _permissions(role)
    data["previewToken"] = closing_domain.preview_token(data, closed)
    return data


def _validate_period(period: str) -> None:
    try:
        closing_domain.parse_period(period)
    except ValueError as exc:
        raise _error("invalid_period", "期间格式应为 YYYY-MM") from exc
