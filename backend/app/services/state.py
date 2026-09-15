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

from ..modules.personal.domain import analytics
from ..modules.personal.domain import reconciliation as recon_domain
from ..domain.balances import (
    WORTH_NATURES,
    compute_balances_minor,
    compute_net_worth,
    is_holding_account,
    is_liability_nature,
)
from ..domain.hierarchy import category_presets, leaf_ids
from ..domain.cycles import cycle_of, cycle_progress, cycle_range_label, next_cycle, previous_cycle
from ..modules.personal.domain.installments import due_soon, schedule, summary
from ..domain.money import from_micro, from_minor, round2
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from . import balances as balances_service
from . import fx_pnl
from . import journal as journal_service
from . import positions as positions_service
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
    """标的代码 -> **估值单价 / 汇率**（微单位）。

    走 :func:`services.balances.valuation_price_map` 这个唯一出口：
    行情 → 建档价 → **证券的成本价兜底** → 1。名称与出参字段（``rates``）
    保持不变，前端与既有接口形状都不动。
    """
    return balances_service.valuation_price_map(repos)


def _balances(repos: Repositories) -> tuple[list, dict[str, int]]:
    """全部账户 + 余额（最小单位）。

    转发 :mod:`services.balances` —— 那里是「算余额」的唯一实现，
    系统科目补分录的逻辑只此一处。
    """
    return balances_service.account_balances(repos)


def _is_funding(account, leaves: set[str] | None = None) -> bool:
    """是否资金账户（侧栏「账户 N」的计数口径）。四重排除，缺一不可：

    * 系统科目 —— 分录对手方，从来不是账户；
    * 非资产 / 负债类 —— 收支科目是分类，不是账户；
    * **根科目与中间层** —— 它们只是聚合文件夹。根科目尤其隐蔽：
      清库后它没有子节点，按「叶子」判据会被当成真实账户数进去，
      于是侧栏凭空显示「账户 2」。靠 ``meta_data.root`` 标记识别。
    * **标的持仓科目** —— 后端按标的自动维护（``meta_data.holding``），
      用户既不创建也不选择它；算进来会让「账户 N」跟着买过几只票一起涨。
    """
    if account.is_system or (account.nature or "") not in WORTH_NATURES:
        return False
    if (account.meta_data or {}).get("root"):
        return False
    if is_holding_account(account):
        return False
    return leaves is None or account.id in leaves


def _is_category(account) -> bool:
    """是否收支科目（收入 / 支出两棵树）。"""
    return (not account.is_system
            and (account.nature or "") in ("income", "expense"))


def _attach_fx(rows: Sequence, fx_by_tx: dict) -> list[dict]:
    """给兑币交易挂上已实现汇兑损益（``fxAmount``），供流水行 / 最近流水渲染。

    ``/api/state``、``/api/dashboard``、``/api/transactions`` 三处都要挂，
    否则换个页面看同一笔兑币就是两种呈现。
    """
    items = []
    for row in rows:
        item = S.transaction_out(row)
        if row.id in fx_by_tx:
            item["fxAmount"] = float(fx_by_tx[row.id])
        items.append(item)
    return items


# ------------------------------------------------------------------
# 全量快照
# ------------------------------------------------------------------
@json_safe
def build_state(repos: Repositories, *, with_holdings: bool = False) -> dict:
    """全量快照。

    :param with_holdings: 是否把**标的持仓科目**一起下发。缺省 ``False`` ——
        它们是后端按标的自动维护的，用户既创建不了也选不中，混在 ``accounts``
        里只会让账户页、账户下拉、科目树平白多出几行「看不见的账户」。
        **只有导出备份时传 ``True``**：备份必须完整，否则买卖流水的数量腿
        会丢在半路上（见 ``ledger.export_state``）。

        注意「不下发」只影响这一份展示用的列表：净资产、试算平衡、
        持仓读模型读的都是全量账户，持仓该算的钱一分不少。
    """
    all_accounts, balances_minor = _balances(repos)
    accounts = all_accounts if with_holdings else balances_service.exclude_holdings(all_accounts)
    rates = rate_map(repos)
    today = dt.date.today()

    transactions = repos.transactions.list()
    installments = repos.installments.list()
    reconciliations = repos.reconciliations.list()
    closed_periods = repos.closings.periods()

    # 证券标的代码集合：余额是数量（qty_minor），折算时须走「数量 × 单价」。
    # 判定与算式都收口在 services.balances（唯一出口），这里只取用。
    sec_codes = balances_service.security_codes(repos)

    # 净资产、折算表、科目树层级、周期、计数一律按**全量账户**算：
    # 持仓科目是真实的资产科目，漏了它净资产就会凭空少一块（而且不报错）。
    # 只有下面 ``accounts`` 那个键用过滤后的列表 —— 它决定前端能看到哪些账户。
    net_worth = compute_net_worth(all_accounts, balances_minor, rates,
                                   security_codes=sec_codes)
    #: 每个账户的余额折算值（本位币金额）—— 账户卡片、侧栏与 balances 都读这一份
    values = balances_service.account_values(all_accounts, balances_minor, rates, sec_codes)
    #: 科目树的层级信息（depth / hasChildren），前端下拉据此缩进
    tree_info = S.tree_of(all_accounts)
    #: 资金账户的叶子集合：侧栏计数与取数口径都只认叶子
    funding_leaves = leaf_ids(all_accounts)
    # 兑币产生的已实现汇兑损益逐笔附在交易上，供流水行渲染
    fx_by_tx = fx_pnl.by_source(repos)
    cycles = {
        a.id: {
            **cycle_of(a, today).to_dict(),
            "label": cycle_range_label(a),
        }
        for a in all_accounts
    }

    return {
        "version": STATE_VERSION,
        "settings": S.settings_out(repos.settings.get_singleton()),
        "currencies": [S.currency_out(c) for c in repos.currencies.list()],
        "groups": [S.group_out(g) for g in repos.groups.list()],
        "accounts": [
            S.account_out(a, balance=values.get(a.id, Decimal("0")), tree=tree_info)
            for a in accounts
        ],
        "tags": [S.tag_out(t) for t in repos.tags.list()],
        "parties": [S.party_out(p) for p in repos.parties.list()],
        # 「标的类型」目录（债券 / 基金 / 股票 / 期货 …，可在设置页增删改）。
        # 前端据此渲染买入 / 卖出那个「类型」下拉、给流水打类型徽标 ——
        # 不再自己维护一张 kind → 中文名的映射（加一种类型就漏一处）。
        # 不含现金：现金是保留类型，由 /api/meta 的 instrumentKinds 负责呈现。
        "instrumentKinds": [S.instrument_kind_out(k) for k in repos.instrument_kinds.list()],
        # 分类下拉：**由科目树反合成**（v/lbl/ic 沿用旧契约，额外带 depth/disabled）。
        # 不再读 catalog.CATEGORY_PRESETS —— 分类已经是可增删繁殖的账户了，
        # 继续用硬编码常量会立刻变成第二个真相源。
        "categories": category_presets(all_accounts),
        "transactions": _attach_fx(transactions, fx_by_tx),
        "reconciliations": [S.reconciliation_out(r) for r in reconciliations],
        "installments": [S.installment_out(i) for i in installments],
        "balances": {a.id: float(values.get(a.id, Decimal("0"))) for a in all_accounts},
        "netWorth": {k: float(v) for k, v in net_worth.items()},
        #: **还没配价的证券标的**。它们的余额会被兜底价 1 估值（1000 股 = 1000 元），
        #: 这里显式报出来，避免「静默算错」；数值行为与改造前完全一致。
        "unpricedInstruments": sorted(balances_service.unpriced_security_codes(repos)),
        # 折算用的权威汇率（优先当日中间价）。下发给前端是为了让前端展示折算值时
        # 与后端净资产 / 汇兑损益用同一张表，不再各自读 Currency.rate 造成分叉。
        "rates": {code: float(from_micro(value)) for code, value in rates.items()},
        "cycles": cycles,
        #: 已结账（封存）的会计期间，升序。空数组 = 从未结账
        "closedPeriods": closed_periods,
        "counts": {
            # 「分类 = 账户」之后，一张 accounts 表里同时装着资金账户与收支科目，
            # 侧栏「账户 N」指的自然是**资金账户**（资产 / 负债类），
            # 收支科目单列成 counts.categories —— 否则清空流水后侧栏会显示
            # 「账户 40」这种把分类也算进去的荒谬数字。
            # 两个计数都按**全量**账户过 ``_is_funding``：判定只有那一处，
            # 别再叠一层「已经过滤掉的列表」—— 两份口径叠在一起，将来改一处就分叉。
            "accounts": sum(1 for a in all_accounts if _is_funding(a, funding_leaves)),
            "activeAccounts": sum(
                1 for a in all_accounts if _is_funding(a, funding_leaves) and not a.archived
            ),
            #: 收入 / 支出科目条数（含各级父科目），供设置页展示科目规模
            "categories": sum(1 for a in all_accounts if _is_category(a)),
            # 退役后归档的旧系统科目（gl_income / gl_expense）不该再占位
            "systemAccounts": sum(
                1 for a in all_accounts if a.is_system and not a.archived
            ),
            "transactions": len(transactions),
            # 回收站条数：侧栏「回收站」角标。transactions 已排除软删除，
            # 两者相加才是库里真实的行数。
            "trashed": repos.transactions.trashed_count(),
            "installments": len(installments),
            "reconciliations": len(reconciliations),
            #: 已结账期间数（设置 · 月末结账的角标）
            "closings": len(closed_periods),
            "groups": repos.groups.count(),
            "tags": repos.tags.count(),
            "parties": repos.parties.count(),
            "currencies": repos.currencies.count(),
        },
    }


# ------------------------------------------------------------------
# 账户对账面板（账单周期）
# ------------------------------------------------------------------
@json_safe
def build_recon_board(repos: Repositories, account_id: str,
                      on: dt.date | None = None) -> dict:
    """账户对账页的数据源：某账单周期的收支汇总 + 逐笔流水 + 核对状态。

    与 ``GET /api/accounts/{id}/statement`` 的分工：那边只回答「某一天的账面余额
    是多少」，供账户表单即时反馈；这边是**整期**的核对工作台 —— 多出周期边界、
    期初 / 期末余额、逐笔清单与已核对笔数。

    ``prevOn`` / ``nextOn`` 回的是**落在相邻周期内的锚点日期**，前端据此翻期
    就不用自己算周期（周期推算一律留在后端）。``hasNext`` 用来拦住「翻到还没
    发生的账单」：看的是当期或更早的期次才给下一期。
    """
    account = repos.accounts.get_or_404(account_id, "账户")
    if account.is_system:
        raise RepositoryError("系统科目是分录对手方，没有银行 / 平台账单可对", 400)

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

    # 本期的对账记录最多一条（完成对账是幂等的，同周期就地更新），
    # 老数据里同周期有多条时取最新那条 —— 与对账页「本期已对账」的口径一致。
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
# 总览页
# ------------------------------------------------------------------
@json_safe
def build_dashboard(repos: Repositories, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    accounts, balances_minor = _balances(repos)
    rates = rate_map(repos)
    all_tx = repos.transactions.list()
    # 「要处理的账户」= 用户自己的账户：持仓科目是后端按标的维护的，
    # 它没有银行 / 平台账单可对，也不该出现在「账户数」里。
    active_accounts = balances_service.exclude_holdings(accounts)
    active_accounts = [a for a in active_accounts if not a.archived]

    # ---- 本月 KPI ----
    month_start = today.replace(day=1)
    month_fx = fx_pnl.totals(repos, date_from=month_start, date_to=today)
    # 已实现投资损益（口径见 services/positions.py）：与汇兑损益一样是损益类，
    # 必须并入收支 —— 否则「本期净利润」与净资产变动对不上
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
    # 已实现汇兑损益：口径见 services/fx_pnl.py，读的是 gl_fx 分录行
    fx = fx_pnl.totals(repos, date_from=start, date_to=end)
    # 已实现投资损益：口径见 services/positions.py（实收 − 成本价结转成本）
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

    # 筛选后的交易集合自带的汇兑损益 —— 不按日期区间重算，避免与筛选条件打架
    fx_gain, fx_loss = fx_pnl.for_transactions(repos, matched)
    # 投资损益同理：只统计筛选出来的那些卖出（成本仍从全量流水回放）
    invest_gain, invest_loss = positions_service.realized_pnl(repos, matched)

    return {
        "items": _attach_fx(rows, fx_pnl.by_source(repos)),
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
        "summary": analytics.summarize(
            matched, rate_map(repos), fx_gain=fx_gain, fx_loss=fx_loss,
            invest_gain=invest_gain, invest_loss=invest_loss,
        ),
    }


# ------------------------------------------------------------------
# 回收站（软删除的流水）
# ------------------------------------------------------------------
@json_safe
def build_trash_page(
    repos: Repositories,
    *,
    keyword: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict:
    """回收站列表 + 分类型笔数。

    与流水列表的关键差别：这里是**唯一**允许读已删除流水的读取路径，
    必须显式 ``include_deleted`` 才能真正拿到行。
    """
    rows = repos.transactions.trashed(keyword=keyword, limit=limit, offset=offset)
    total = repos.transactions.trashed_count(keyword=keyword)

    by_type: dict[str, int] = {}
    for row in repos.transactions.trashed(keyword=keyword):
        by_type[row.type] = by_type.get(row.type, 0) + 1

    return {
        "items": [S.trash_transaction_out(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        #: 按交易类型统计的笔数，供回收站头部展示
        "byType": by_type,
    }


# ------------------------------------------------------------------
# 分期计划明细
# ------------------------------------------------------------------
@json_safe
def build_installment_detail(repos: Repositories, installment_id: str) -> dict:
    inst = repos.installments.get_or_404(installment_id, "分期计划")
    # 与列表接口共用同一个整形出口（serializers），避免两处各写一份
    return S.installment_detail_out(inst)
