"""投资模块的读模型：``GET /api/investment`` **一次给全 6 块**。

为什么是一个聚合接口而不是六个
------------------------------
1. 六个子标签共享同一份**范围解析**与**成本账本回放**。拆成六个接口就是六次
   全量回放，而且并发写入时**六份数据来自六个不同的版本**；
2. 项目既有风格就是「一次给全」（``build_dashboard`` / ``build_account_overview``）；
3. 切换子标签**不打网络**，只是重渲染。

> **反悔条件**：实测首屏（1000 笔流水 + 200 只标的）超过 300ms，再把
> ``positions`` / ``cash`` / ``analysis`` / ``returns`` 拆成子路径。
> 先做聚合、后拆，比反过来便宜。

**本模块一行新算法都不写**
--------------------------
数量 / 成本 / 市值 / 已实现损益全部走既有唯一出口（``services.positions`` /
``services.balances`` / ``domain.cost_basis``）。真正新写的只有
``domain/returns.py`` 里那张**资金流分类表**，而它的正确性由一条恒等式守住。

**本模块是只读的**
------------------
范围（scope）只是读模型。用户取消一个分组，**净资产总额必须一分钱都不变** ——
这里没有任何一行代码会写 ``accounts`` / ``transactions``。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ....domain.balances import is_holding_account, net_worth_value, security_value
from ....domain.hierarchy import leaf_ids
from ....domain.money import from_minor, from_qty_minor
from ....repositories.repos import Repositories
from ....services import balances as balances_service
from ....services import fx as fx_service
from ....services import fx_pnl
from ....services import positions as positions_service
from ....services.asset_mix import build_asset_groups
from ..domain.returns import classify_flows, summarize_returns, build_cashflows, normalize_return_method
from ..domain.scope import resolve_scope

ZERO = Decimal("0")


def _json_safe(fn):
    from ....services.state import json_safe
    return json_safe(fn)


@_json_safe
def build_investment(repos: Repositories) -> dict:
    """投资模块的聚合读模型 —— 6 块一次取齐。

    ============  ====================================================
    块             内容
    ============  ====================================================
    ``scope``      范围内账户 / 派生出的持仓代码 / 排除清单（含原因码）
    ``positions``  持仓数据（数量 / 成本 / 市值 / 未实现 / 已实现）
    ``cash``       投资现金（范围内资金账户，按钱包母账户归并成一行）
    ``analysis``   投资分析（按资产类型归组 + 集中度 + 现金币种分布）
    ``returns``    收益率统计（含恒等式自校验 ``reconcile``）
    ``realized``   已实现损益（按标的聚合 + 逐笔卖出明细）
    ``unrealized`` 未实现损益（浮动盈亏，含「按成本价估算」标记）
    ============  ====================================================
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    setting = repos.settings.get_singleton()
    base_currency = setting.base_currency
    leaves = leaf_ids(accounts)

    # ---- 范围（唯一的技术难点，全部收在 domain/scope.py）----
    scope = resolve_scope(
        accounts=accounts,
        groups=repos.groups.list(),
        setting=setting,
        transactions=txs,
        leaves=leaves,
    )

    _, balances_minor = balances_service.account_balances(
        repos, accounts=accounts, transactions=txs
    )
    rates = balances_service.valuation_price_map(
        repos, accounts=accounts, transactions=txs
    )
    codes = balances_service.security_codes(repos)

    def to_base(account, minor: int) -> Decimal:
        """科目余额 → 本位币。走 ``domain.balances.net_worth_value`` 这个唯一出口：
        证券是「数量 × 单价」（**不再折汇率**），现金才按中间价折算。"""
        return net_worth_value(
            account.currency, minor,
            rates.get(account.currency, balances_service.DEFAULT_RATE_MICRO),
            codes,
        )

    # ---- 持仓数据（范围内）----
    # 传 ``instrument_codes`` 而不是在这里过滤：核心层不认识「投资范围」，
    # 它只是把「看哪几只标的」开放出来（见 positions.positions 的 docstring）。
    pos = positions_service.positions(repos, instrument_codes=set(scope.holding_codes))

    def disclosure(code: str) -> dict:
        """这只持仓有多少笔买入来自范围外 —— 「搭便车」的可见化。

        归属规则是 ``any``（任一买入腿落在范围内即整仓纳入），所以范围外的钱
        会跟着进来。这条披露把它从**静默错误**变成**可操作的提示**，
        思路与 ``unpricedInstruments`` 一致。
        """
        info = scope.out_of_scope_buys.get(code)
        if not info:
            return {"outOfScopeBuyCount": 0, "outOfScopeBuyBase": ZERO}
        return {
            "outOfScopeBuyCount": info["count"],
            "outOfScopeBuyBase": from_minor(info["amountMinor"]),
        }

    # ---- 现金（范围内资金账户，逐币种 + 按钱包归并）----
    leaf_by_id = {a.id: a for a in accounts}
    currency_meta = {c.code: c for c in repos.currencies.list()}
    cash_rows: list[dict] = []
    for row in scope.accounts:
        # 钱包在库里是 N 条科目、界面上是**一张卡**：钱在币种子科目上，
        # 所以逐叶子取余额、再归并成一行展示（否则「招行储蓄卡」会出现两次）。
        amounts: list[dict] = []
        subtotal = ZERO
        for member_id in row["memberIds"]:
            leaf = leaf_by_id.get(member_id)
            if leaf is None:
                continue
            minor = int(balances_minor.get(leaf.id, 0))
            base = to_base(leaf, minor)
            meta = currency_meta.get(leaf.currency)
            amounts.append({
                "accountId": leaf.id,
                "currency": leaf.currency,
                "name": meta.name if meta else leaf.currency,
                "symbol": meta.symbol if meta else leaf.currency,
                "amount": from_minor(minor),
                "base": base,
                "isBase": leaf.currency == base_currency,
            })
            subtotal += base
        cash_rows.append({
            "kind": "cash",
            #: 归并后的宿主科目 id：钱包是母账户，普通账户是它自己
            "accountId": row["id"],
            "name": row["name"],
            "icon": row["icon"],
            "isWallet": row["kind"] == "wallet",
            "groupIds": list(row["groupIds"]),
            "memberIds": list(row["memberIds"]),
            "amounts": amounts,
            "base": subtotal,
        })

    # ---- 持仓行（归一成资产构成表要的形状）----
    holding_rows: list[dict] = [{
        "kind": "holding",
        "accountId": it["accountId"],
        "code": it["code"],
        "name": it["name"],
        "instrumentKind": it["kind"],
        "qty": it["qty"],
        "avgCost": it["avgCost"],
        "price": it["price"],
        "cost": it["cost"],
        "marketValue": it["marketValue"],
        "unrealized": it["unrealized"],
        "realized": it["realized"],
        "priced": it["priced"],
        "oversoldQty": it["oversoldQty"],
        #: 证券单价**隐含以本位币计价**，``marketValue`` 已经是本位币金额 ——
        #: 这里**不折汇率**（拿标的代码查 rates 得到的是单价，不是汇率）。
        "base": it["marketValue"],
        **disclosure(it["code"]),
    } for it in pos["items"]]

    # ---- 投资分析：资产构成 + 集中度 + 现金币种分布 ----
    cash_base = sum((r["base"] for r in cash_rows), ZERO)
    holdings_base = sum((r["base"] for r in holding_rows), ZERO)
    total_base = cash_base + holdings_base
    denom = abs(total_base)
    for row in (*cash_rows, *holding_rows):
        row["share"] = (abs(row["base"]) / denom) if denom > 0 else ZERO

    #: 归组走共享层（``services.asset_mix``）—— 账户详情页用的是**同一个函数**，
    #: 否则会出现「账户详情说股票占 60%、投资分析说 55%」而两边都不报错。
    asset_groups = build_asset_groups(
        cash_rows, holding_rows, denom,
        {k.code: k.name for k in repos.instrument_kinds.list()},
    )
    concentration = sorted(
        (
            {"code": r["code"], "name": r["name"],
             "base": r["base"], "share": r["share"]}
            for r in holding_rows
        ),
        key=lambda r: (-r["share"], r["code"]),
    )[:5]

    by_currency: dict[str, dict] = {}
    for row in cash_rows:
        for item in row["amounts"]:
            slot = by_currency.setdefault(item["currency"], {
                "currency": item["currency"],
                "name": item["name"],
                "amount": ZERO,
                "base": ZERO,
                "isBase": item["isBase"],
            })
            slot["amount"] += item["amount"]
            slot["base"] += item["base"]
    by_currency_rows = sorted(by_currency.values(), key=lambda r: -abs(r["base"]))

    # ---- 收益率 ----
    # ``In = S ∪ H``：范围内的资金账户叶子 **加上** 范围内的持仓科目。
    # 两者都要给 —— 买入的持仓腿落在 H 上，只给 S 会把每一笔买入都误判成取款。
    holding_ids = frozenset(
        a.id for a in accounts
        if is_holding_account(a)
        and (a.currency or "").strip().upper() in scope.holding_codes
    )
    # ``S`` 与 ``H`` **分开传给分类器**：买卖那两行要分别看「资金腿在不在 S」
    # 和「持仓腿在不在 H」。揉成一个集合就分不出「范围内的钱买范围内的票」
    # （内部转换，忽略）与「范围外的钱买范围内的票」（外部流入，计入投入）。
    in_ids = set(scope.account_ids) | holding_ids
    flows = classify_flows(txs, scope.account_ids, holding_ids)

    #: 范围内的**已实现**汇兑损益。逐笔按「腿是否落在 In 内」过滤 ——
    #: 范围外账户换汇赚的钱不属于投资业绩。
    tx_by_id = {t.id: t for t in txs}
    gl_fx = ZERO
    for tx_id, amount in fx_pnl.by_source(repos).items():
        tx = tx_by_id.get(tx_id)
        if tx is not None and (tx.account_id in in_ids or tx.to_account_id in in_ids):
            gl_fx += amount

    cashflows = build_cashflows(txs, scope.account_ids, holding_ids)
    returns = summarize_returns(
        contributed=flows["contributed"],
        withdrawn=flows["withdrawn"],
        #: 期末资产 = 范围内现金（折本位） + 范围内持仓市值
        v_end=cash_base + holdings_base,
        realized=pos["totals"]["realized"],
        unrealized=pos["totals"]["unrealized"],
        income=flows["income"],
        expense=flows["expense"],
        gl_fx=gl_fx,
        return_method=normalize_return_method(setting.return_method),
        cashflows=cashflows,
        end_date=dt.date.today(),
        #: 净值曲线采样点（供收益率统计页的图表）
        series=build_value_series(
            repos=repos,
            accounts=accounts,
            txs=txs,
            scope=scope,
            holding_ids=holding_ids,
            cashflows=cashflows,
            base_currency=base_currency,
            end_date=dt.date.today(),
        ),
    )

    # ---- 已实现损益：按标的聚合 + 逐笔卖出明细 ----
    sell_costs = positions_service.sell_costs(repos)
    lots: list[dict] = []
    for tx in txs:
        if tx.type != "sell" or tx.id not in sell_costs:
            continue
        code = (tx.instrument or "").strip().upper()
        # 与持仓的 realized 聚合口径一致：都按**流水自己的 instrument** 取标的
        if code not in scope.holding_codes:
            continue
        proceeds = from_minor(int(tx.base_amount_minor or 0))
        cost = from_minor(int(sell_costs[tx.id]))
        lots.append({
            "id": tx.id,
            "date": tx.date.isoformat() if tx.date else None,
            "code": code,
            "qty": from_qty_minor(int(tx.qty_minor or 0)),
            "proceeds": proceeds,
            "cost": cost,
            "pnl": proceeds - cost,
        })
    lots.sort(key=lambda r: (r["date"] or "", r["id"]), reverse=True)

    realized_items = [
        {"code": r["code"], "name": r["name"], "amount": r["realized"],
         **disclosure(r["code"])}
        for r in holding_rows if r["realized"] != ZERO
    ]
    realized_items.sort(key=lambda r: (-abs(r["amount"]), r["code"]))

    # ---- 未实现损益（浮动）----
    unrealized_items = [
        {"code": r["code"], "name": r["name"], "qty": r["qty"],
         "avgCost": r["avgCost"], "price": r["price"],
         "cost": r["cost"], "marketValue": r["marketValue"],
         "unrealized": r["unrealized"], "priced": r["priced"],
         **disclosure(r["code"])}
        for r in holding_rows
    ]
    unrealized_items.sort(key=lambda r: (-abs(r["unrealized"]), r["code"]))

    return {
        "asOf": dt.date.today().isoformat(),
        "baseCurrency": base_currency,
        #: ``False`` ⇒ 前端走**引导态**（「你还没选分组」）。注意它**不是**
        #: 「范围为空」的同义词：``[]``（明确不纳入）也是空范围，但 configured 为真。
        "configured": scope.configured,
        "scope": {
            "groupIds": list(scope.group_ids),
            "includeUngrouped": scope.include_ungrouped,
            "rule": "any",
            "accounts": [{
                **row,
                "base": next(
                    (c["base"] for c in cash_rows if c["accountId"] == row["id"]), ZERO
                ),
            } for row in scope.accounts],
            "holdingCodes": sorted(scope.holding_codes),
            "excludedHoldings": list(scope.excluded_holdings),
            "staleGroupIds": list(scope.stale_group_ids),
        },
        "positions": {
            "items": [{**r} for r in holding_rows],
            "totals": pos["totals"],
            "unpricedInstruments": pos["unpricedInstruments"],
            "costMethod": pos["method"],
            "costMethodLabel": pos["methodLabel"],
            "costMethods": pos["methods"],
        },
        "cash": {
            "rows": cash_rows,
            "totals": {"base": cash_base, "currencyCount": len(by_currency)},
            "byCurrency": by_currency_rows,
        },
        "analysis": {
            "assetGroups": asset_groups,
            "concentration": concentration,
            "byCurrency": by_currency_rows,
            "totalBase": total_base,
            "cashBase": cash_base,
            "holdingsBase": holdings_base,
        },
        "returns": returns,
        "realized": {
            "items": realized_items,
            "lots": lots,
            "totals": {"amount": pos["totals"]["realized"]},
        },
        "unrealized": {
            "items": unrealized_items,
            "totals": {
                "cost": pos["totals"]["cost"],
                "marketValue": pos["totals"]["marketValue"],
                "unrealized": pos["totals"]["unrealized"],
            },
            "unpricedInstruments": pos["unpricedInstruments"],
        },
    }

# ------------------------------------------------------------------
# 净值曲线采样（收益率统计页图表的数据源）
# ------------------------------------------------------------------
#: 净值曲线最多采样多少个点（再多会压扁 X 轴、让曲线失去可读性）
_SERIES_MAX_POINTS = 120


def _sample_dates(
    cashflows: list[tuple[dt.date, Decimal]],
    end_date: dt.date,
) -> list[dt.date]:
    """采样日期 = 现金流发生日 ∪ 每月月末 ∪ 今天，升序去重，超上限均匀抽稀。"""
    days = {d for d, _ in cashflows}
    if days:
        start = min(days)
        cursor = start.replace(day=1)
        while cursor <= end_date:
            if cursor.month == 12:
                month_end = cursor.replace(year=cursor.year + 1, month=1) - dt.timedelta(days=1)
            else:
                month_end = cursor.replace(month=cursor.month + 1) - dt.timedelta(days=1)
            if start <= month_end <= end_date:
                days.add(month_end)
            cursor = month_end + dt.timedelta(days=1)
    days.add(end_date)
    ordered = sorted(days)

    if len(ordered) > _SERIES_MAX_POINTS:
        step = len(ordered) / _SERIES_MAX_POINTS
        ordered = [ordered[int(i * step)] for i in range(_SERIES_MAX_POINTS)]
        if ordered[-1] != end_date:
            ordered[-1] = end_date
    return ordered


def _portfolio_value_at(
    repos: Repositories,
    accounts: list,
    txs: list,
    account_ids: frozenset[str],
    holding_ids: frozenset[str],
    codes: frozenset[str],
    day: dt.date,
) -> Decimal:
    """截至某日的投资组合价值（本位币）= 范围内现金 + 范围内持仓市值。

    现金按「当日/最近中间价」折本位；持仓按「当日/最近单价 × 数量」估值，
    缺失行情的证券回退持仓成本均价 —— 与 ``valuation_price_map`` 同一条取价链。
    """
    cut = [t for t in txs if t.date <= day]
    _, balances = balances_service.account_balances(
        repos, up_to=day, accounts=accounts, transactions=cut
    )

    rates = {c.code: fx_service.mid_rate_micro(repos, c.code, day)
             for c in repos.currencies.list()}
    for code, price in balances_service.cost_price_map(
        repos, accounts=accounts, transactions=cut
    ).items():
        if int(rates.get(code, 0)) == balances_service.DEFAULT_RATE_MICRO:
            rates[code] = price

    account_by_id = {a.id: a for a in accounts}
    total = ZERO
    for acc_id in account_ids:
        acc = account_by_id.get(acc_id)
        if acc is None:
            continue
        total += net_worth_value(
            acc.currency, int(balances.get(acc_id, 0)),
            rates.get(acc.currency, balances_service.DEFAULT_RATE_MICRO),
            codes,
        )
    for acc_id in holding_ids:
        acc = account_by_id.get(acc_id)
        if acc is None:
            continue
        total += security_value(
            int(balances.get(acc_id, 0)),
            rates.get(acc.currency, balances_service.DEFAULT_RATE_MICRO),
        )
    return total


def build_value_series(
    *,
    repos: Repositories,
    accounts: list,
    txs: list,
    scope,
    holding_ids: frozenset[str],
    cashflows: list[tuple[dt.date, Decimal]],
    base_currency: str,
    end_date: dt.date,
) -> list[dict]:
    """投资组合历史净值采样点：``[{date, value}, ...]``（值已折本位币）。

    采样日 = 外部现金流发生日 ∪ 每月月末 ∪ 今天。每个采样日按
    :func:`_portfolio_value_at` 回放估值 —— 与当前时点的口径一致
    （现金中间价折算 + 持仓按单价估值、缺行情用成本均价兜底）。
    """
    codes = balances_service.security_codes(repos)
    return [
        {"date": day.isoformat(),
         "value": float(_portfolio_value_at(
             repos, accounts, txs,
             scope.account_ids, holding_ids, codes, day,
         ))}
        for day in _sample_dates(cashflows, end_date)
    ]
