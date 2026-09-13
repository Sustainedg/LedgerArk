"""状态快照与统计聚合服务。

前端不再自己做任何业务计算：
    * ``build_state``     —— 首屏 / 每次变更后的全量快照
    * ``build_dashboard`` —— 总览页聚合
    * ``build_stats``     —— 统计页聚合
"""
from __future__ import annotations

import datetime as dt
import functools
from decimal import Decimal
from typing import Sequence

from ..domain import analytics
from ..domain.balances import compute_balances_minor, compute_net_worth
from ..domain.catalog import CATEGORY_PRESETS
from ..domain.cycles import cycle_of, cycle_progress, cycle_range_label
from ..domain.installments import due_soon, schedule, summary
from ..domain.money import from_minor, round2
from ..repositories.repos import Repositories
from . import fx as fx_service
from . import serializers as S

STATE_VERSION = 2


def json_safe(fn):
    """把返回值里的 ``Decimal`` / ``date`` 递归转成 JSON 可直接序列化的类型。"""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return S.decimal_payload(fn(*args, **kwargs))

    return wrapper


# ------------------------------------------------------------------
# 公共辅助
# ------------------------------------------------------------------
def rate_map(repos: Repositories) -> dict[str, int]:
    """币种 -> 汇率（微单位），优先当日中间价，回退 Currency.rate。"""
    return fx_service.mid_rate_map(repos)


def currency_symbols(repos: Repositories) -> dict[str, str]:
    return {c.code: c.symbol for c in repos.currencies.list()}


def _balances(repos: Repositories) -> tuple[list, dict[str, int]]:
    accounts = repos.accounts.list()
    balances = compute_balances_minor(accounts, repos.transactions.list())
    return accounts, balances


# ------------------------------------------------------------------
# 全量快照
# ------------------------------------------------------------------
@json_safe
def build_state(repos: Repositories) -> dict:
    accounts, balances_minor = _balances(repos)
    rates = {c.code: c.rate_micro for c in repos.currencies.list()}
    today = dt.date.today()

    transactions = repos.transactions.list()
    installments = repos.installments.list()
    reconciliations = repos.reconciliations.list()

    net_worth = compute_net_worth(accounts, balances_minor, rates)
    cycles = {
        a.id: {
            **cycle_of(a, today).to_dict(),
            "label": cycle_range_label(a),
        }
        for a in accounts
    }

    return {
        "version": STATE_VERSION,
        "settings": S.settings_out(repos.settings.get_singleton()),
        "currencies": [S.currency_out(c) for c in repos.currencies.list()],
        "groups": [S.group_out(g) for g in repos.groups.list()],
        "accounts": [
            S.account_out(a, balance=from_minor(balances_minor.get(a.id, 0))) for a in accounts
        ],
        "tags": [S.tag_out(t) for t in repos.tags.list()],
        "parties": [S.party_out(p) for p in repos.parties.list()],
        "categories": CATEGORY_PRESETS,
        "transactions": [S.transaction_out(t) for t in transactions],
        "reconciliations": [S.reconciliation_out(r) for r in reconciliations],
        "installments": [S.installment_out(i) for i in installments],
        "balances": {a.id: float(from_minor(balances_minor.get(a.id, 0))) for a in accounts},
        "netWorth": {k: float(v) for k, v in net_worth.items()},
        "cycles": cycles,
        "counts": {
            "accounts": len(accounts),
            "activeAccounts": sum(1 for a in accounts if not a.archived),
            "transactions": len(transactions),
            "installments": len(installments),
            "reconciliations": len(reconciliations),
            "groups": repos.groups.count(),
            "tags": repos.tags.count(),
            "parties": repos.parties.count(),
            "currencies": repos.currencies.count(),
        },
    }


# ------------------------------------------------------------------
# 总览页
# ------------------------------------------------------------------
@json_safe
def build_dashboard(repos: Repositories, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    accounts, balances_minor = _balances(repos)
    rates = rate_map(repos)
    all_tx = repos.transactions.list()
    active_accounts = [a for a in accounts if not a.archived]

    # ---- 本月 KPI ----
    month_start = today.replace(day=1)
    month_summary = analytics.summarize(
        all_tx, rates, date_from=month_start, date_to=today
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
    net_worth = compute_net_worth(accounts, balances_minor, rates)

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
                   ("income", "expense", "net", "incomeCount", "expenseCount")},
                "label": f"{today.year}-{today.month:02d}",
            },
        },
        "monthlyTrend": trend,
        "categoryBreakdown": categories,
        "groupStructure": structure,
        "recentTransactions": [S.transaction_out(t) for t in recent],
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

    # 1) 本期内尚未对账的账户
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

    # 2) 分期到期提醒（7 天内）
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
def resolve_period(
    period: str | None,
    date_from: dt.date | None,
    date_to: dt.date | None,
    today: dt.date | None = None,
) -> tuple[dt.date | None, dt.date | None]:
    """按预设周期解析区间。"""
    today = today or dt.date.today()
    if date_from or date_to or period in ("custom", "all", None):
        return date_from, date_to
    if period == "month":
        return today.replace(day=1), today
    if period == "3m":
        return analytics.shift_month(today.replace(day=1), -2), today
    if period == "year":
        return today.replace(month=1, day=1), today
    return date_from, date_to


@json_safe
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
    rates = rate_map(repos)
    all_tx = repos.transactions.list()

    in_range = [
        t for t in all_tx
        if (start is None or t.date >= start)
        and (end is None or t.date <= end)
    ]

    party_names = {p.id: p.name for p in repos.parties.list()}
    tag_meta = {t.id: (t.name, t.color) for t in repos.tags.list()}

    accounts, balances_minor = _balances(repos)

    return {
        "range": {
            "period": period,
            "from": start.isoformat() if start else None,
            "to": end.isoformat() if end else None,
        },
        "summary": analytics.summarize(all_tx, rates, date_from=start, date_to=end),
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
@json_safe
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

    return {
        "items": [S.transaction_out(t) for t in rows],
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
        "summary": analytics.summarize(matched, rate_map(repos)),
    }


# ------------------------------------------------------------------
# 分期计划明细
# ------------------------------------------------------------------
@json_safe
def build_installment_detail(repos: Repositories, installment_id: str) -> dict:
    inst = repos.installments.get_or_404(installment_id, "分期计划")
    data = S.installment_out(inst)
    info = summary(inst)
    data["schedule"] = [
        {**row, "dueDate": row["dueDate"].isoformat()}
        for row in info["rows"]
    ]
    data["summary"] = {
        k: (float(v) if isinstance(v, Decimal) else v)
        for k, v in info.items() if k != "rows"
    }
    return data
