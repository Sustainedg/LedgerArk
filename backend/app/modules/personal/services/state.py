"""个人记账模块的状态读取：对账面板、仪表盘、统计页、分期明细、流水列表。

核心层的全量快照、回收站等留在 services/state.py，
本模块处理个人消费场景特有的状态读取（含流水列表的区间汇总）。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Sequence

from ....domain.balances import (
    BUY,
    SELL,
    compute_net_worth,
    is_holding_account,
    is_liability_nature,
    is_wallet_account,
)
from ....domain.cycles import cycle_of, next_cycle, previous_cycle, resolve_period
from ....domain.money import from_micro, from_minor, from_qty_minor
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import asset_mix
from ....services import balances as balances_service
from ....services import fx_pnl
from ....services import positions as positions_service
from ....services import serializers as S
from ..domain import analytics
from ..domain import liabilities as liabilities_domain
from ..domain import reconciliation as recon_domain
from ....services.plans import due_soon, kind_of
from ....domain.tx_types import TRANSFER


def _rate_map(repos: Repositories):
    from ....services import balances as bs
    return bs.valuation_price_map(repos)


def _build_non_cash_ids(repos: Repositories) -> set[str]:
    """折旧计提关联的流水 id 集合 —— 这些 expense 流水不是现金支出。"""
    depreciation_plan_ids = {
        inst.id for inst in repos.installments.list()
        if kind_of(inst) == "depreciation"
    }
    if not depreciation_plan_ids:
        return set()
    result: set[str] = set()
    for tx in repos.transactions.list():
        if tx.installment_id and tx.installment_id in depreciation_plan_ids:
            result.add(tx.id)
    return result


def _balances(repos: Repositories):
    from ....services import balances as bs
    return bs.account_balances(repos)


def _attach_fx(rows, fx_by_source, repos=None):
    """流水出参统一漏斗的转发（见 ``services.state._attach_fx``）。

    ``repos`` 传了才下发记账人姓名 —— 转发时**必须一起转**，否则本模块的四个
    调用点会静默退化成「只有汇兑标记、没有记账人」。
    """
    from ....services.state import _attach_fx as _af
    return _af(rows, fx_by_source, repos)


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
        "items": _attach_fx(rows, fx_pnl.by_source(repos), repos),
        "reconciliation": S.reconciliation_out(current) if current else None,
    }


# ------------------------------------------------------------------
# 账户详情页（一个账户的完整画像）
# ------------------------------------------------------------------
def account_scope(accounts: Sequence, account) -> list:
    """这个「账户」在账面上覆盖的**一整套科目**。

    多币种钱包在库里是 N 条科目、在界面上是**一个账户**，所以详情页的余额构成、
    流水、账单周期都必须按整户取数 —— 只认母账户那条不装钱的壳，页面会白得像
    新账户（余额 0、零笔流水），而这正是「卡上明明有钱」时最难解释的一种错。

    非钱包（老账户 / 系统科目）就是它自己。
    """
    if is_wallet_account(account):
        kids = [a for a in accounts if a.parent_id == account.id]
        if kids:
            return sorted(kids, key=lambda a: (int(a.sort or 0), a.currency))
    return [account]


def _scope_ids(scope: Sequence) -> frozenset[str]:
    return frozenset(a.id for a in scope)


def _traded_holdings(repos: Repositories, txs: Sequence, scope_ids: frozenset[str],
                     accounts: Sequence, balances_minor, rates, codes) -> list[dict]:
    """**经由本账户买卖**、且当前仍有数量的标的。

    为什么按「资金腿」归集：持仓科目是**按标的**建的一条腿（一只票全账本只有一个），
    它天然不属于任何单一资金账户，所以「这个账户里有没有股票」只能从流水反推 ——
    买入的付款方 / 卖出的收款方就是这只标的与本账户之间那根真实的线
    （``serializers.fund_account_id`` 是这条口径的唯一出口，别自己去猜
    ``account_id`` 是资金腿还是数量腿）。

    流水**只用来回答「哪些标的」**。数量与市值一律回到持仓科目上去取
    （``账户余额`` → ``balances_service.account_value``，与持仓页同一出口）：
    拿流水里的 ``qty`` 自己累加是第二套数量算法，一旦卖空补单 / 改过流水，
    详情页就会与持仓页显示不同的股数，而且两边都不报错。

    ``base`` 与 ``value`` 恒等：**证券单价隐含以本位币计价**（``domain.balances``
    已注明），所以 ``数量 × 单价`` 出来就已经是本位币金额，**不能再乘一次汇率** ——
    拿标的代码去查 ``rates`` 拿到的是「单价」不是「汇率」，乘进去就是 12000 → 144000。

    只给**数量与市值**，不给成本与损益：成本按标的全账本结转（``domain.cost_basis``），
    把它按账户切开就是第二套算法 —— 完整口径请去持仓页。
    """
    traded: dict[str, dict] = {}
    for tx in txs:
        if tx.type not in (BUY, SELL):
            continue
        if S.fund_account_id(tx) not in scope_ids:
            continue
        code = (tx.instrument or "").strip().upper()
        if not code:
            continue
        row = traded.setdefault(code, {"lastDate": None, "count": 0})
        row["count"] += 1
        if tx.date and (row["lastDate"] is None or tx.date > row["lastDate"]):
            row["lastDate"] = tx.date

    #: 标的代码 → 承载它的持仓科目（按标的全账本唯一）
    holding_acc = {
        (a.currency or "").strip().upper(): a
        for a in accounts if is_holding_account(a)
    }
    instruments = {c.code: c for c in repos.currencies.list()}
    out: list[dict] = []
    for code, row in traded.items():
        acc = holding_acc.get(code)
        if acc is None:
            continue
        qty_minor = int(balances_minor.get(acc.id, 0))
        # 只列「现在还持有」的。已清仓的标的不进详情页的余额构成 ——
        # 这一栏回答的是「这个账户里现在有什么」，历史盈亏归持仓页。
        if qty_minor <= 0:
            continue
        meta = instruments.get(code)
        out.append({
            "code": code,
            #: 承载这只持仓的科目 id，留作排查用（前端渲染不需要）
            "accountId": acc.id,
            "name": (meta.name if meta else code),
            "symbol": (getattr(meta, "symbol", "") or "") if meta else "",
            #: 标的类型代码（stock / fund / bond …）。**不叫 ``kind``** ——
            #: 那一刻钟 ``assets`` 里的 ``kind`` 要用来区分「现金 / 持仓」这一层，
            #: 两者同名会在拼装时静默互相覆盖。
            "instrumentKind": (meta.kind if meta else ""),
            "qty": from_qty_minor(qty_minor),
            "price": from_micro(rates.get(code, balances_service.DEFAULT_RATE_MICRO)),
            # 市值走唯一出口（数量 × 单价），已是本位币口径
            "value": balances_service.account_value(acc, qty_minor, rates, codes),
            "tradeCount": row["count"],
            "lastTradeDate": row["lastDate"],
        })
    out.sort(key=lambda r: (-r["value"], r["code"]))
    return out


def asset_type_of(row: dict, kind_label: dict[str, str]) -> tuple[str, str]:
    """一行资产明细属于哪一类 —— **实现在** :func:`services.asset_mix.asset_type_of`。

    判定搬到共享层，是因为投资模块的「投资分析」也要按资产类型归组，
    而它不允许 import 个人模块。这里保留同名转发，调用点一处都不改。
    """
    return asset_mix.asset_type_of(row, kind_label)


def build_asset_groups(cash_rows: list[dict], holding_rows: list[dict],
                       denom: Decimal, kind_label: dict[str, str]) -> list[dict]:
    """把资产构成的明细行按资产类型归组 —— **实现在** :func:`services.asset_mix.build_asset_groups`。

    同上：账户详情页与投资分析必须用**同一份**归组，否则会出现
    「账户详情说股票占 60%、投资分析说 55%」而两边都不报错。
    """
    return asset_mix.build_asset_groups(cash_rows, holding_rows, denom, kind_label)


@_json_safe
def build_account_overview(repos: Repositories, account_id: str,
                           *, recent_limit: int = 20) -> dict:
    """**账户详情页**的数据源：一个账户的完整画像，一次取齐。

    页面要回答四件事，所以这里有四块：

    ================  ==========================================================
    资产构成          **整户**各币种的现金余额 + 经由本账户买入的持仓市值，
                      按**资产类型**归组（现金一类、每种标的类型一类），
                      每类给出小计与占比 —— 「这个账户里到底有什么、各占多少」
    本期账单          按币种逐条给出期初 / 收入 / 支出 / 转账净额 / 期末，
                      逐笔口径与对账页**同源**（``recon_domain.cycle_*``）
    最近流水          整户最近 N 笔（含兑币的已实现汇兑损益）
    对账记录          整户的历史对账（含所属周期），差异一眼可见
    ================  ==========================================================

    **币种分列而不是先折再合并**：「招行有人民币 + 港币」这件事，只有在各币种自己的
    币种口径下才读得懂；把原币先折成本位币再相加，用户就再也对不上自己的银行账单。
    折本位只在**合计**那一行出现（与账户卡片上那个「全币种折 CNY」同一个口径）。
    """
    accounts = repos.accounts.list()
    account = repos.accounts.get_or_404(account_id, "账户")
    scope = account_scope(accounts, account)
    scope_ids = _scope_ids(scope)

    txs = repos.transactions.list()
    _, balances_minor = balances_service.account_balances(
        repos, accounts=accounts, transactions=txs
    )
    rates = balances_service.valuation_price_map(repos, accounts=accounts, transactions=txs)
    codes = balances_service.security_codes(repos)
    base_currency = repos.settings.get_singleton().base_currency
    currency_meta = {c.code: c for c in repos.currencies.list()}
    is_liability = is_liability_nature(account.nature)

    def to_base(amount: Decimal, code: str) -> Decimal:
        """原币金额 → 本位币。汇率取估值唯一出口（与本位币相同则恒为 1）。"""
        if code == base_currency:
            return amount
        return amount * from_micro(rates.get(code, balances_service.DEFAULT_RATE_MICRO))

    # ---- 现金腿（整户，逐币种）----
    cash_rows: list[dict] = []
    for leaf in scope:
        amount = balances_service.account_value(
            leaf, balances_minor.get(leaf.id, 0), rates, codes
        )
        meta = currency_meta.get(leaf.currency)
        cash_rows.append({
            "kind": "cash",
            "accountId": leaf.id,
            "code": leaf.currency,
            "name": (meta.name if meta else leaf.currency),
            "symbol": (meta.symbol if meta else leaf.currency),
            "amount": amount,
            "base": to_base(amount, leaf.currency),
            "isBase": leaf.currency == base_currency,
        })

    # ---- 持仓腿（经由本账户买入的标的）----
    held = [] if account.is_system else _traded_holdings(
        repos, txs, scope_ids, accounts, balances_minor, rates, codes
    )
    holding_rows = [{
        "kind": "holding",
        **h,
        #: 证券单价隐含以本位币计价，``value`` 已经是本位币金额 ——
        #: 这里**不折汇率**（拿标的代码查 ``rates`` 得到的是单价，不是汇率）。
        "base": h["value"],
    } for h in held]

    cash_base = sum((r["base"] for r in cash_rows), Decimal("0"))
    holdings_base = sum((r["base"] for r in holding_rows), Decimal("0"))
    total_base = cash_base + holdings_base
    denom = abs(total_base)
    for row in (*cash_rows, *holding_rows):
        row["share"] = (abs(row["base"]) / denom) if denom > 0 else Decimal("0")

    # ---- 按资产类型归组（现金 / 股票 / 基金 / 债券 …）----
    # 「基准币」不是类型而是角色，所以本位币那行仍归「现金」，见 asset_type_of。
    asset_groups = build_asset_groups(
        cash_rows, holding_rows, denom,
        {k.code: k.name for k in repos.instrument_kinds.list()},
    )

    # ---- 本期账单（逐币种；口径与对账页同源）----
    today = dt.date.today()
    cycle = cycle_of(account, today)
    cycle_rows: list[dict] = []
    for leaf in scope:
        rows = recon_domain.cycle_rows(leaf, txs, cycle.start, cycle.end)
        flows = recon_domain.cycle_flows(leaf, rows)
        opening = balances_service.balance_of(
            repos, leaf.id, up_to=cycle.start - dt.timedelta(days=1), transactions=txs
        )
        closing = balances_service.balance_of(
            repos, leaf.id, up_to=cycle.end, transactions=txs
        )
        cycle_rows.append({
            #: 这一行对应的**科目 id**（钱包就是某个币种科目）。流水页的账户筛选
            #: 是逐科目（叶子）口径的，所以「看这个币种的流水」需要一个真实的科目 id，
            #: 不能拿钱包母账户的 id 去筛 —— 母账户自己不装钱，筛出来永远是 0 笔。
            "accountId": leaf.id,
            "currency": leaf.currency,
            "isBase": leaf.currency == base_currency,
            "opening": from_minor(opening),
            "closing": from_minor(closing),
            "closingBase": to_base(from_minor(closing), leaf.currency),
            "income": from_minor(flows["income_minor"]),
            "expense": from_minor(flows["expense_minor"]),
            "transferNet": from_minor(flows["transfer_net_minor"]),
            "count": flows["count"],
            "incomeCount": flows["income_count"],
            "expenseCount": flows["expense_count"],
            "reconciledCount": sum(1 for t in rows if t.reconciled_at is not None),
        })
    cycle_total = {
        "openingBase": sum(
            (to_base(r["opening"], r["currency"]) for r in cycle_rows), Decimal("0")
        ),
        "closingBase": sum((r["closingBase"] for r in cycle_rows), Decimal("0")),
        "count": sum(r["count"] for r in cycle_rows),
        "reconciledCount": sum(r["reconciledCount"] for r in cycle_rows),
    }

    # ---- 最近流水（整户，去重后按日期倒序）----
    touched = [t for t in txs if t.account_id in scope_ids or t.to_account_id in scope_ids]
    touched.sort(key=lambda t: (t.date, t.id), reverse=True)
    recent = touched[:recent_limit]

    # ---- 对账记录（整户）----
    recon_rows = sorted(
        (r for r in repos.reconciliations.list() if r.account_id in scope_ids),
        key=lambda r: (r.date or dt.date.min, r.id), reverse=True,
    )[:6]

    return {
        "account": S.account_out(account, balance=total_base),
        "scope": [S.account_out(a) for a in scope],
        "isWallet": is_wallet_account(account),
        "isLiability": is_liability,
        "isSystem": bool(account.is_system),
        # 系统科目是分录对手方，没有银行 / 平台账单可对（与 recon-board 同一条判据）
        "canReconcile": not account.is_system,
        "baseCurrency": base_currency,
        "totals": {
            "totalBase": total_base,
            "cashBase": cash_base,
            "holdingsBase": holdings_base,
            "currencyCount": len(cash_rows),
            "holdingCount": len(holding_rows),
            "transactionCount": len(touched),
        },
        "cash": cash_rows,
        "holdings": holding_rows,
        #: 扁平明细仍在 ``cash`` / ``holdings`` 里；``assetGroups`` 只是**同一批行**
        #: 按资产类型的归组视图（含各组小计与占比），组内元素就是上面那些行对象。
        "assetGroups": asset_groups,
        "cycle": {
            **cycle.to_dict(),
            "rows": cycle_rows,
            "total": cycle_total,
        },
        "recentTransactions": _attach_fx(recent, fx_pnl.by_source(repos), repos),
        "reconciliations": [S.reconciliation_out(r) for r in recon_rows],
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
        if t.type != TRANSFER and month_start <= t.date <= today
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
        "recentTransactions": _attach_fx(recent, fx_pnl.by_source(repos), repos),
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
        item = due_soon(repos, inst, today, within_days=7)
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
            non_cash_ids=_build_non_cash_ids(repos),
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
    user_id: str | None = None,
    page: int = 0,
    size: int = 50,
) -> dict:
    # ⚠️ 两份 filters 是**刻意**的：``facet_filters`` 不含「按记账人」那一条，
    # 它只用来算下拉的取值域。带上记账人那一条去统计的话，选中一个人之后
    # 下拉里就只剩他自己了 —— 用户看到的是「一选人就少了一半选项」。
    facet_filters = repos.transactions.build_filters(
        type=type, account_id=account_id, party_id=party_id, currency=currency,
        category=category, keyword=keyword, date_from=date_from, date_to=date_to,
        tag_ids=tag_ids,
    )
    filters = [*facet_filters, *repos.transactions.build_filters(user_id=user_id)]

    total = repos.transactions.count(filters=filters)
    size = max(1, min(size, 500))
    pages = max(1, -(-total // size))
    page = max(0, min(page, pages - 1))

    rows = repos.transactions.query(filters=filters, limit=size, offset=page * size)
    matched = repos.transactions.list(filters=filters)

    fx_gain, fx_loss = fx_pnl.for_transactions(repos, matched)
    invest_gain, invest_loss = positions_service.realized_pnl(repos, matched)

    non_cash_ids = _build_non_cash_ids(repos)

    return {
        "items": _attach_fx(rows, fx_pnl.by_source(repos), repos),
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
        # 「记账人」筛选的**取值域**（含每人的条数）。同一次请求顺带下发，
        # 前端不必再开一个接口 —— 少一个接口就少一处「两次请求口径不一致」。
        "actors": S.actor_options(
            repos.session, repos.transactions.actor_counts(filters=facet_filters)
        ),
        "summary": analytics.summarize(
            matched, _rate_map(repos), fx_gain=fx_gain, fx_loss=fx_loss,
            invest_gain=invest_gain, invest_loss=invest_loss,
            non_cash_ids=non_cash_ids,
        ),
    }



# ==================================================================
# 负债管理页（往来欠款读模型）
# ==================================================================
def _liability_leaf_ids(repos: Repositories) -> frozenset[str]:
    """负债类**叶子**科目的 id 集合。

    只认叶子：父科目是聚合文件夹，不挂流水（``_ensure_funding_leg`` 挡着），
    把它算进判据只会在「应付借款有子科目」时让同一笔账匹配两次。
    """
    from ....domain.hierarchy import leaf_ids

    accounts = repos.accounts.list()
    leaves = leaf_ids(accounts)
    return frozenset(
        a.id for a in accounts
        if is_liability_nature(a.nature) and a.id in leaves
    )


def _counterparty_transfers(repos: Repositories, party_id: str | None = None):
    """往来转账候选：``transfer`` + 非内转 + 带交易对象。

    软删除（回收站）的行已被 ``TransactionRepository.scope()`` 过滤。
    ``party_id`` 给明细接口用 —— 列表接口传 ``None`` 取全量。
    """
    txs = repos.transactions.list()
    rows = [
        t for t in txs
        if t.type == TRANSFER
        and (getattr(t, "transfer_type", None) or "internal") != "internal"
        and t.party_id
    ]
    if party_id:
        rows = [t for t in rows if t.party_id == party_id]
    return rows


def build_liabilities(repos: Repositories) -> dict:
    """负债管理页的**列表载荷**：按交易对象归组的欠款读模型 + 顶部汇总。

    口径见 ``domain/liabilities.py`` 的模块说明（只管我欠的：经过负债科目的
    往来转账；方向由账户摆位决定）。明细行不在这里 —— 按对象懒加载
    （``GET /api/liabilities/{party_id}``），列表载荷只与对象数成正比。
    """
    liab_ids = _liability_leaf_ids(repos)
    parties = {p.id: p for p in repos.parties.list()}
    rows = liabilities_domain.group_by_party(
        _counterparty_transfers(repos),
        liab_ids,
        party_name_of=lambda pid: parties[pid].name if pid in parties else "",
        party_kind_of=lambda pid: parties[pid].kind if pid in parties else "",
    )
    return S.decimal_payload({
        "totals": liabilities_domain.totals(rows),
        "items": rows,
        # 负债科目清单一并下发：前端「记一笔」的引导文案与页面说明要用
        # （「经过以下科目之一的往来转账才计入本页」），也便于用户自查口径。
        "liabilityAccounts": [
            {"id": a.id, "name": a.name}
            for a in repos.accounts.list()
            if a.id in liab_ids
        ],
    })


def build_liabilities_detail(repos: Repositories, party_id: str) -> dict:
    """某个交易对象的往来明细（负债管理页「点开一张卡」的懒加载载荷）。

    对象不存在 / 没有往来流水时返回**空列表**而不是 404：页面把「查无此人」
    渲染成空卡比弹错误更贴近「点开看看」的动作语义（对象可能刚被删）。
    """
    party = repos.parties.get(party_id)
    liab_ids = _liability_leaf_ids(repos)
    items = liabilities_domain.transactions_of_party(
        _counterparty_transfers(repos, party_id=party_id), party_id, liab_ids
    )
    acc_map = {a.id: a.name for a in repos.accounts.list()}
    for it in items:
        # 科目名在这层补（领域层不查库）；找不到的（科目已删）退空串，
        # 前端显示「—」—— 流水的账已经记了，科目名只是显示辅助。
        it["accountName"] = acc_map.get(it.pop("accountId"), "")
        it["toAccountName"] = acc_map.get(it.pop("toAccountId"), "")
    return S.decimal_payload({
        "partyId": party_id,
        "partyName": party.name if party else "",
        "items": items,
    })
