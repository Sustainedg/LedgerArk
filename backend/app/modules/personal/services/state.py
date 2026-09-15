"""个人记账模块的状态读取：对账面板、仪表盘、统计页、分期明细、流水列表。

核心层的全量快照、回收站等留在 services/state.py，
本模块处理个人消费场景特有的状态读取（含流水列表的区间汇总）。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Sequence

from ....domain.balances import compute_net_worth, is_liability_nature
from ....domain.cycles import cycle_of, next_cycle, previous_cycle, resolve_period
from ....domain.money import from_minor
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import balances as balances_service
from ....services import fx_pnl
from ....services import positions as positions_service
from ....services import serializers as S
from ..domain import analytics
from ..domain import reconciliation as recon_domain
from ..domain.installments import due_soon, summary as installment_summary


def _rate_map(repos: Repositories):
    from ....services import balances as bs
    return bs.valuation_price_map(repos)


def _balances(repos: Repositories):
    from ....services import balances as bs
    return bs.account_balances(repos)


def _attach_fx(rows, fx_by_source):
    from ....services.state import _attach_fx as _af
    return _af(rows, fx_by_source)


def _json_safe(fn):
    from ....services.state import json_safe
    return json_safe(fn)


# ------------------------------------------------------------------
# 账户对账面板（账单周期）
# ------------------------------------------------------------------
@_json_safe
def build_recon_board(repos: Repositories, account_id: str,
                      on: dt.date | None = None) -> dict:
    """账户对账页的数据源：某账单周期的收支汇总 + 逐笔流水 + 核对状态。"""
    account = repos.accounts.get_or_404(account_id, "账户")
    if account.is_system:
        raise RepositoryError("系统科目是分录对手方，没有银行/平台账单可对", 400)

    today = dt.date.today()
    ref = on or today
    cycle = cycle_of(account, ref)

    transactions = repos.transactions.list()
    rows = recon_domain.cycle_rows(account, transactions, cycle.start, cycle.end)
    flows = recon_domain.cycle_flows(account, rows)

    def balance_at(day: dt.date) -> int:
        return balances_service.balance_of(repos, account.id, up_to=day)

    closing = balance_at(cycle.end)
    opening = balance_at(cycle.start - dt.timedelta(days=1))
    reconciled = sum(1 for t in rows if t.reconciled_at is not None)

    in_cycle = [
        r for r in repos.reconciliations.list()
        if r.account_id == account_id and r.date and cycle.contains(r.date)
    ]
    current = max(in_cycle, key=lambda r: r.date) if in_cycle else None

    return {
        "accountId": account.id,
        "accountName": account.name,
        "accountIcon": account.icon,
        "accountType": account.type,
        "currency": account.currency,
        "isLiability": is_liability_nature(account.nature),
        "cycleLabel": cycle.label,
        "cycle": cycle.to_dict(),
        "prevOn": previous_cycle(account, ref).end.isoformat(),
        "nextOn": next_cycle(account, ref).end.isoformat(),
        "hasNext": cycle.end < today,
        "summary": {
            "count": flows["count"],
            "income": from_minor(flows["income_minor"]),
            "expense": from_minor(flows["expense_minor"]),
            "net": from_minor(flows["net_minor"]),
            "transferNet": from_minor(flows["transfer_net_minor"]),
            "incomeCount": flows["income_count"],
            "expenseCount": flows["expense_count"],
            "openingBalance": from_minor(opening),
            "closingBalance": from_minor(closing),
            "reconciledCount": reconciled,
            "unreconciledCount": flows["count"] - reconciled,
        },
        "items": _attach_fx(rows, fx_pnl.by_source(repos)),
        "reconciliation": S.reconciliation_out(current) if current else None,
    }


# ------------------------------------------------------------------
# 总览页（仪表盘）
# ------------------------------------------------------------------
@_json_safe
def build_dashboard(repos: Repositories, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    accounts, balances_minor = _balances(repos)
    rates = _rate_map(repos)
    all_tx = repos.transactions.list()
    active_accounts = balances_service.exclude_holdings(accounts)
    active_accounts = [a for a in active_accounts if not a.archived]

    # ---- 本月 KPI ----
    month_start = today.replace(day=1)
    month_fx = fx_pnl.totals(repos, date_from=month_start, date_to=today)
    month_invest_gain, month_invest_loss = positions_service.realized_pnl(
        repos, all_tx, date_from=month_start, date_to=today
    )
    month_summary = analytics.summarize(
        all_tx, rates, date_from=month_start, date_to=today,
        fx_gain=month_fx["gain"], fx_loss=month_fx["loss"],
        invest_gain=month_invest_gain, invest_loss=month_invest_loss,
    )

    # ---- 近 6 个月趋势 ----
    trend = analytics.monthly_trend(all_tx, rates, months=6, ref_date=today)

    # ---- 本月支出构成 ----
    month_tx = [
        t for t in all_tx
        if t.type != "transfer" and month_start <= t.date <= today
    ]
    categories = analytics.category_breakdown(month_tx, rates, kind="expense", top=6)

    # ---- 账户结构 ----
    groups = repos.groups.list()
    structure = analytics.group_structure(accounts, groups, balances_minor, rates)

    # ---- 净资产 ----
    sec_codes = balances_service.security_codes(repos)
    net_worth = compute_net_worth(accounts, balances_minor, rates, security_codes=sec_codes)

    # ---- 最近 10 笔 ----
    recent = sorted(all_tx, key=lambda t: (t.date, t.id), reverse=True)[:10]

    # ---- 待办 ----
    todos = _build_todos(repos, active_accounts, today)

    reconciliations = repos.reconciliations.list()
    installments = repos.installments.list()

    return {
        "asOf": today.isoformat(),
        "kpis": {
            "netWorth": float(net_worth["net"]),
            "assets": float(net_worth["assets"]),
            "liab": float(net_worth["liab"]),
            "accountCount": len(active_accounts),
            "groupCount": len(groups),
            "currencyCount": repos.currencies.count(),
            "month": {
                **{k: float(v) if isinstance(v, Decimal) else v
                   for k, v in month_summary.items() if k in
                   ("income", "expense", "net", "incomeCount", "expenseCount",
                    "fxGain", "fxLoss", "fxNet", "investGain", "investLoss",
                    "investNet", "incomeExFx", "expenseExFx")},
                "label": f"{today.year}-{today.month:02d}",
                "fxCount": month_fx["count"],
            },
        },
        "monthlyTrend": trend,
        "categoryBreakdown": categories,
        "groupStructure": structure,
        "recentTransactions": _attach_fx(recent, fx_pnl.by_source(repos)),
        "todos": todos,
        "alerts": {
            "diffReconciliations": sum(1 for r in reconciliations if r.status == "diff"),
            "activeInstallments": sum(1 for i in installments if i.status == "active"),
            "transactionCount": len(all_tx),
            "backupRecommended": len(all_tx) >= 30,
        },
    }


def _build_todos(repos: Repositories,
                 active_accounts: Sequence,
                 today: dt.date) -> list[dict]:
    """待办事项：未对账的本期账户 + 即将/已经到期的分期。"""
    todos: list[dict] = []
    reconciliations = repos.reconciliations.list()

    latest_by_account: dict[str, dt.date] = {}
    for recon in reconciliations:
        if not recon.account_id or not recon.date:
            continue
        prev = latest_by_account.get(recon.account_id)
        if prev is None or recon.date > prev:
            latest_by_account[recon.account_id] = recon.date

    for account in active_accounts:
        cycle = cycle_of(account, today)
        last_date = latest_by_account.get(account.id)
        in_this_cycle = last_date is not None and cycle.start <= last_date <= cycle.end
        if in_this_cycle:
            continue
        overdue = today > cycle.end
        todos.append({
            "kind": "reconciliation",
            "priority": 1 if overdue else 2,
            "overdue": overdue,
            "accountId": account.id,
            "accountName": account.name,
            "cycleStart": cycle.start.isoformat(),
            "cycleEnd": cycle.end.isoformat(),
            "cycleLabel": cycle.label,
        })

    for inst in repos.installments.list():
        if inst.status != "active":
            continue
        item = due_soon(inst, today, within_days=7)
        if item:
            todos.append({
                "kind": "installment",
                "priority": 1 if item["overdue"] else 2,
                **item,
            })

    todos.sort(key=lambda t: t["priority"])
    return todos


# ------------------------------------------------------------------
# 统计页
# ------------------------------------------------------------------

@_json_safe
def build_stats(
    repos: Repositories,
    *,
    period: str | None = "month",
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    today: dt.date | None = None,
) -> dict:
    today = today or dt.date.today()
    start, end = resolve_period(period, date_from, date_to, today)
    rates = _rate_map(repos)
    all_tx = repos.transactions.list()

    in_range = [
        t for t in all_tx
        if (start is None or t.date >= start)
        and (end is None or t.date <= end)
    ]

    party_names = {p.id: p.name for p in repos.parties.list()}
    tag_meta = {t.id: (t.name, t.color) for t in repos.tags.list()}

    accounts, balances_minor = _balances(repos)
    fx = fx_pnl.totals(repos, date_from=start, date_to=end)
    invest_gain, invest_loss = positions_service.realized_pnl(
        repos, all_tx, date_from=start, date_to=end
    )

    return {
        "range": {
            "period": period,
            "from": start.isoformat() if start else None,
            "to": end.isoformat() if end else None,
        },
        "summary": analytics.summarize(
            all_tx, rates, date_from=start, date_to=end,
            fx_gain=fx["gain"], fx_loss=fx["loss"],
            invest_gain=invest_gain, invest_loss=invest_loss,
        ),
        "fx": {**fx, "items": fx_pnl.detail(repos, date_from=start, date_to=end)},
        "trend": analytics.monthly_trend(in_range, rates),
        "categories": analytics.category_breakdown(in_range, rates, kind="expense", top=6),
        "tags": analytics.ranked_breakdown(
            in_range, rates,
            lambda t: [
                {"id": tid, "name": tag_meta.get(tid, (tid, None))[0],
                 "color": tag_meta.get(tid, (tid, None))[1]}
                for tid in (x.id for x in t.tags)
            ],
            kind="expense", limit=10,
        ),
        "parties": analytics.ranked_breakdown(
            in_range, rates,
            lambda t: ([{"id": t.party_id, "name": party_names.get(t.party_id, t.party_id)}]
                       if t.party_id else []),
            kind="expense", limit=10,
        ),
        "accountStructure": analytics.account_structure(accounts, balances_minor, rates),
        "groupStructure": analytics.group_structure(
            accounts, repos.groups.list(), balances_minor, rates
        ),
        "currencies": analytics.currency_distribution(accounts, balances_minor, rates),
    }


# ------------------------------------------------------------------
# 流水列表（筛选 + 分页 + 汇总）
# ------------------------------------------------------------------
@_json_safe
def build_transaction_page(
    repos: Repositories,
    *,
    type: str | None = None,
    account_id: str | None = None,
    tag_ids: Sequence[str] | None = None,
    party_id: str | None = None,
    currency: str | None = None,
    category: str | None = None,
    keyword: str | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    page: int = 0,
    size: int = 50,
) -> dict:
    filters = repos.transactions.build_filters(
        type=type, account_id=account_id, party_id=party_id, currency=currency,
        category=category, keyword=keyword, date_from=date_from, date_to=date_to,
        tag_ids=tag_ids,
    )

    total = repos.transactions.count(filters=filters)
    size = max(1, min(size, 500))
    pages = max(1, -(-total // size))
    page = max(0, min(page, pages - 1))

    rows = repos.transactions.query(filters=filters, limit=size, offset=page * size)
    matched = repos.transactions.list(filters=filters)

    fx_gain, fx_loss = fx_pnl.for_transactions(repos, matched)
    invest_gain, invest_loss = positions_service.realized_pnl(repos, matched)

    return {
        "items": _attach_fx(rows, fx_pnl.by_source(repos)),
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
        "summary": analytics.summarize(
            matched, _rate_map(repos), fx_gain=fx_gain, fx_loss=fx_loss,
            invest_gain=invest_gain, invest_loss=invest_loss,
        ),
    }


# ------------------------------------------------------------------
# 分期计划明细
# ------------------------------------------------------------------
def installment_detail_out(row) -> dict:
    """分期计划 + 完整还款计划表 + 汇总。

    列表（``GET /api/installments``）与详情（``GET /api/installments/{id}``）
    共用这一个整形，避免「同一份数据在两个接口里长成两种形状」。
    """
    data = S.installment_out(row)
    info = installment_summary(row)
    data["schedule"] = [
        {**srow, "dueDate": srow["dueDate"].isoformat()} for srow in info["rows"]
    ]
    data["summary"] = {
        key: (float(value) if isinstance(value, Decimal) else value)
        for key, value in info.items() if key != "rows"
    }
    return data


@_json_safe
def build_installment_detail(repos: Repositories, installment_id: str) -> dict:
    inst = repos.installments.get_or_404(installment_id, "分期计划")
    return installment_detail_out(inst)