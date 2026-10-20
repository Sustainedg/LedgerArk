"""投资模块的读模型：``GET /api/investment`` **一次给全 7 块**。

为什么是一个聚合接口而不是六个
------------------------------
1. 七个子标签共享同一份**范围解析**与**成本账本回放**。拆成七个接口就是七次
   全量回放，而且并发写入时**六份数据来自六个不同的版本**；
2. 项目既有风格就是「一次给全」（``build_dashboard`` / ``build_account_overview``）；
3. 切换子标签**不打网络**，只是重渲染 —— 年度分析那块只有几十行，
    「一次给全」在这里毫无压力；真正扛不住的是逐日展开的收益率明细表，
   它才被拆成子路径（见下）。

> **反悔条件**：实测首屏（1000 笔流水 + 200 只标的）超过 300ms，再把
> ``positions`` / ``cash`` / ``analysis`` / ``returns`` 拆成子路径。
> 先做聚合、后拆，比反过来便宜。
>
> **2026-09-17：已拆出第一个子路径** —— ``GET /api/investment/returns/series``
> （收益率明细表，逐日 / 逐月 / 逐年 + 分页）。它**不是「六块之一」**，而是
> **同一块的分页明细**：逐日展开有上千行，而每一行都要独立回放一次
> ``_portfolio_value_at``，塞进这个「一次给全」的接口就等于把分页变成装饰
> （只省前端渲染、不省数据库）。聚合接口本身语义没变，仍然一次给全 7 块。
> 两条路径共用 ``_scope_returns_inputs`` / ``_portfolio_value_at``，
> 所以明细表与上面的 KPI **不可能**是两个口径。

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
from typing import Mapping, Sequence

from ....domain.balances import is_holding_account, net_worth_value, security_value
from ....domain.hierarchy import leaf_ids
from ....domain.money import from_minor, from_qty_minor
from ....repositories.repos import Repositories
from ....services import module_settings
from ....services import balances as balances_service
from ....services import fx as fx_service
from ....services import fx_pnl
from ....services import positions as positions_service
from ....services.asset_mix import build_asset_groups
from ..domain.returns import classify_flows, summarize_returns, build_cashflows, normalize_return_method
from ..domain.scope import resolve_scope
from ....domain.tx_types import SELL

ZERO = Decimal("0")


def _json_safe(fn):
    from ....services.state import json_safe
    return json_safe(fn)


@_json_safe
def build_investment(repos: Repositories) -> dict:
    """投资模块的聚合读模型 —— 7 块一次取齐。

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
    ``annual``     年度分析（逐年一行；本年未走完则截至今天）
    ============  ====================================================
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    setting = module_settings.view(repos)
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
    # 持仓科目 / 期初本金 / 现金流序列这三样收在 `_scope_returns_inputs` 一处 ——
    # 下面的明细表接口（`build_returns_table`）走的是**同一个**出口，
    # 所以「页面上方的 KPI」与「下面的明细表」不会各算各的口径。
    holding_ids, in_ids, openings, cashflows = _scope_returns_inputs(
        accounts=accounts,
        accounts_by_id=leaf_by_id,
        txs=txs,
        scope=scope,
        to_base=to_base,
    )
    # ``S`` 与 ``H`` **分开传给分类器**：买卖那两行要分别看「资金腿在不在 S」
    # 和「持仓腿在不在 H」。揉成一个集合就分不出「范围内的钱买范围内的票」
    # （内部转换，忽略）与「范围外的钱买范围内的票」（外部流入，计入投入）。
    flows = classify_flows(txs, scope.account_ids, holding_ids, openings=openings)

    #: 范围内的**已实现**汇兑损益。逐笔按「腿是否落在 In 内」过滤 ——
    #: 范围外账户换汇赚的钱不属于投资业绩。
    tx_by_id = {t.id: t for t in txs}
    gl_fx = ZERO
    for tx_id, amount in fx_pnl.by_source(repos).items():
        tx = tx_by_id.get(tx_id)
        if tx is not None and (tx.account_id in in_ids or tx.to_account_id in in_ids):
            gl_fx += amount

    #: ``cashflows``（**含期初那笔**）由 `_scope_returns_inputs` 一并给出 ——
    #: `xirr` / `twr` 看的是**带时点**的钱，少了「t0 就已在组合里的本金」
    #: 会算出一条毫无意义的曲线。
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
        #: 披露用：``contributed`` 里哪一部分来自期初余额（不参与计算）。
        #: 用户设了 1 万初始余额，就该在「累计投入」旁边看到这 1 万是哪来的。
        opening_contributed=sum((amount for _, amount in openings), ZERO),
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

    # ---- 年度分析（逐年一行，本年截至今天）----
    # 与上面 `returns` 段共用 `holding_ids` / `openings` / `cashflows` 与
    # `_window_rows` —— 所以「本年截至今天」那一行的期末资产与累计收益，
    # 与顶部 KPI 是同一个数（不是各算一遍再指望它们相等）。
    annual = build_annual_summary(
        repos=repos,
        accounts=accounts,
        txs=txs,
        scope=scope,
        holding_ids=holding_ids,
        codes=codes,
        cashflows=cashflows,
        end_date=dt.date.today(),
    )

    # ---- 已实现损益：按标的聚合 + 逐笔卖出明细 ----
    sell_costs = positions_service.sell_costs(repos)
    lots: list[dict] = []
    for tx in txs:
        if tx.type != SELL or tx.id not in sell_costs:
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
        "annual": annual,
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
# 期初余额 → 外部投入
# ------------------------------------------------------------------
def _opening_flows(
    *,
    accounts_by_id: Mapping[str, object],
    account_ids: frozenset[str],
    txs: Sequence,
    to_base,
) -> list[tuple[dt.date, Decimal]]:
    """范围内资金账户的**期初余额** → ``[(归属日, 本位币金额)]``。

    为什么需要它：期初余额**不是一笔流水** —— ``transactions`` 表里没有对应记录，
    它只是 ``accounts.initial_balance_minor`` 这个字段（只在 ``domain.double_entry``
    里生成一张 ``source_type="initial"`` 的期初建账凭证）。但
    ``compute_balances_minor`` 拿它当**余额起点** ⇒ 它已经在 ``v_end`` 里了。

    于是「遍历流水」的算法看得见钱的去向、看不见钱的来路：``contributed`` 里没有它、
    ``v_end`` 里有它，``profit = V_end + withdrawn − contributed`` 就**把这笔本金
    读成了累计收益**（用户原话：「设置了初始余额，收益率里显示成了累计收益」）。
    详见 ``domain/returns.py`` 的第三条警告。

    两处细节都不能省：

    * **折算走 ``to_base``** —— 与 ``v_end`` 里的现金是同一个出口、同一份中间价，
      所以两者的增量**恒等**：无论账户是资产还是负债、汇率怎么变，期初都会在
      ``profit`` 里精确抵消掉，因此这里**不需要**判断 ``nature``、也不需要
      另一套符号规则（多一套规则就多一处会漂的口径）。
    * **归属日 = ``min(账户创建日, 该账户最早一笔流水日)``**。期初余额没有真实日期，
      但它的语义是「这个账户里**一开始**就有的钱」，所以必须落在该账户的最早一天。
      只取创建日，会让「导入早于建户的历史流水」把它挤到流水**之后**
      （``domain.double_entry.OPENING_DATE`` 的注释记的就是这个坑）；
      只取流水日，则对「建了户、还没记过流水」的账户取不到日期 —— 而那恰恰是
      用户刚设完初始余额、马上去看收益率的那一刻。

    归属日只影响 ``xirr`` / ``twr``（累计口径不看时点）。
    """
    #: 每个账户的最早流水日：一次遍历建表，别在账户循环里再扫一遍流水。
    earliest: dict[str, dt.date] = {}
    for tx in txs:
        day = tx.date
        if day is None:
            continue
        for key in (tx.account_id, tx.to_account_id):
            if key in account_ids and (key not in earliest or day < earliest[key]):
                earliest[key] = day

    out: list[tuple[dt.date, Decimal]] = []
    for acc_id in account_ids:
        acc = accounts_by_id.get(acc_id)
        if acc is None:
            continue
        #: ``initial_balance_minor`` 只对**叶子**有意义（父科目是纯聚合文件夹，
        #: 给它设期初会让子树重复计算，``_opening_entries`` 也是这么过滤的）；
        #: ``account_ids`` 本身就是叶子资金账户集合，所以这里不必再判一次。
        minor = int(getattr(acc, "initial_balance_minor", 0) or 0)
        if not minor:
            continue
        base = to_base(acc, minor)
        if base == ZERO:
            continue
        created = getattr(acc, "created_at", None)
        candidates = [created.date()] if created is not None else []
        if acc_id in earliest:
            candidates.append(earliest[acc_id])
        out.append((min(candidates) if candidates else dt.date.today(), base))
    return out


def _scope_returns_inputs(
    *,
    accounts: list,
    accounts_by_id: Mapping[str, object],
    txs: Sequence,
    scope,
    to_base,
) -> tuple[frozenset[str], set[str], list[tuple[dt.date, Decimal]], list[tuple[dt.date, Decimal]]]:
    """收益率两条路径的**公共输入** —— ``(holding_ids, in_ids, openings, cashflows)``。

    为什么必须收成一处
    ------------------
    页面上方的 KPI（``build_investment``）与下面的收益率明细表
    （``build_returns_table``）是**两个接口**，但讲的是同一件事。各写一遍
    就会漂：只要有一边忘了把期初余额算成本金、或者少折一次汇率，界面上
    就会出现「KPI 说累计投入 15000、明细表最后一行说 10000」——
    两个数字都"看着挺合理"，谁也不会报错，用户只能凭直觉怀疑其中一个。

    * ``holding_ids`` —— ``H``：范围内的持仓科目（``is_holding_account``
      且科目代码落在 ``scope.holding_codes`` 里）。``build_value_series``
      与明细表都要用它逐日估值。
    * ``in_ids`` —— ``S ∪ H``：范围内的资金账户叶子 **加上** ``H``。
      判断「这笔流水与投资范围有没有关系」只需要它，但**分类**必须把
      ``S`` 与 ``H`` 分开传（见 ``classify_flows`` 的 docstring）。
    * ``openings`` —— 范围内**期初余额**折算成本位币的 ``[(归属日, 金额)]``，
      语义是「最初本金」。它不是流水（见 :func:`_opening_flows`）。
    * ``cashflows`` —— ``[(日期, 金额)]``，投入为负、撤出为正，**已含**
      ``openings``。``xirr`` / ``twr`` 与明细表的「累计投入 / 累计撤出」
      都从它派生，所以明细表的累计列天然与顶部 KPI 一致。
    """
    holding_ids = frozenset(
        a.id for a in accounts
        if is_holding_account(a)
        and (a.currency or "").strip().upper() in scope.holding_codes
    )
    #: 范围内的**期初余额**。它是账户属性、不是流水 —— 但它是钱：
    #: ``compute_balances_minor`` 拿它当余额起点 ⇒ 它已经在 ``v_end`` 里了。
    #: 不喂给分类器，``profit`` 就会**把这笔本金读成收益**（建户设 1 万、
    #: 什么都不做，界面上凭空赚 1 万；再转 5000 进来，收益率算出 200%）。
    openings = _opening_flows(
        accounts_by_id=accounts_by_id,
        account_ids=scope.account_ids,
        txs=txs,
        to_base=to_base,
    )
    cashflows = build_cashflows(
        txs, scope.account_ids, holding_ids, openings=openings
    )
    return holding_ids, set(scope.account_ids) | holding_ids, openings, cashflows


def _month_end(day: dt.date) -> dt.date:
    """``day`` 所在自然月的最后一天。

    月末在四处要用（净值曲线采样、明细表的月粒度、分摊、结账），
    写四遍就是四处会漂的东西 —— 其中至少一处会在闰年 2 月出错。
    """
    if day.month == 12:
        return day.replace(year=day.year + 1, month=1) - dt.timedelta(days=1)
    return day.replace(month=day.month + 1) - dt.timedelta(days=1)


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
            month_end = _month_end(cursor)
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


# ------------------------------------------------------------------
# 收益率明细表（逐日 / 逐月 / 逐年，分页）
# ------------------------------------------------------------------
#: 明细表支持的粒度，**顺序即界面按钮的顺序**（由细到粗）。
TABLE_GRAINS = ("day", "month", "year")

#: 默认每页条数。与流水页（``views/tx.js`` 的 ``TX_PAGE_SIZE``）**必须一致**：
#: 同一个应用里两处的「每页 50 条」不一样，只会让用户以为某一处坏了。
TABLE_PAGE_SIZE = 50

#: 每页条数上限。``size`` 是公开的查询参数，不封顶等于留了一个
#: 「一次把全部明细要回去」的后门 —— 那正是分页要避免的事。
TABLE_MAX_PAGE_SIZE = 200


def _period_ends(grain: str, start: dt.date, end_date: dt.date) -> list[dt.date]:
    """按粒度生成**期末日期**序列（升序，最后一期 = ``end_date``）。

    为什么是「期末」而不是「期初」：明细表每一行描述的是**这一期结束时**的
    存量与累计量。最后一行必须落在 ``end_date``（今天）上 —— 否则明细表
    最后一行的「期末资产 / 累计收益」会比页面上方的 KPI 卡片旧一期，
    两个数字对不上，而用户只会以为其中一个算错了。

    月 / 年粒度的最后一期是**未走完**的那一期，同样截断到 ``end_date``：

    * ``day``   —— 每个自然日（不是交易日：这套账本没有交易日历）。
    * ``month`` —— 每个自然月的最后一天。
    * ``year``  —— 每年 12-31。
    """
    if grain == "year":
        return [
            min(dt.date(year, 12, 31), end_date)
            for year in range(start.year, end_date.year + 1)
        ]
    if grain == "month":
        days: list[dt.date] = []
        cursor = start.replace(day=1)
        while cursor <= end_date:
            month_end = _month_end(cursor)
            days.append(min(month_end, end_date))
            cursor = month_end + dt.timedelta(days=1)
        return days
    return [
        start + dt.timedelta(days=i)
        for i in range((end_date - start).days + 1)
    ]


def _timeline_start(
    txs, cashflows: Sequence[tuple[dt.date | None, Decimal]], in_ids
) -> dt.date | None:
    """组合「存在」的第一天 = 所有**与范围有关**的日期里最早的那个。

    只取现金流的日期会漏掉「只有内部买卖、没有外部出入金」的组合
    （它的外部现金流可能是空的，但持仓早就在了）；
    只取流水又会漏掉「建了户、设了期初余额、还没记过流水」的账户 ——
    而那恰恰是用户设完初始余额、马上去看收益率的那一刻。

    收益率明细表与年度分析**共用**它：两条路径的时间轴必须从同一天开始，
    否则「逐年」的第一年与「逐日」的第一天会对不上。
    """
    days = [d for d, _ in cashflows if d is not None]
    for tx in txs:
        if tx.date is not None and (tx.account_id in in_ids or tx.to_account_id in in_ids):
            days.append(tx.date)
    return min(days) if days else None


def _window_rows(
    *,
    repos: Repositories,
    accounts,
    txs,
    scope,
    holding_ids,
    codes,
    cashflows,
    timeline: list[dt.date],
    lo: int,
    hi: int,
) -> list[dict]:
    """回放 ``timeline[lo:hi]``，返回**升序**的逐期行。

    这是收益率明细表与年度分析**唯一**的「估值 + 累计」出口。抽出来不是为了复用几行
    代码，而是为了让两张表不可能各算各的口径：``periodProfit`` / ``periodRate``
    的定义只写在这里一份。

    「当期收益」的基准点取 ``timeline[lo - 1]`` —— 每页多回放这一个点
    （共 ``size + 1`` 次），换来逐日粒度下最有用的一列。
    ``lo == 0`` 时**没有**基准点（首期 ``periodProfit`` / ``periodRate`` 为 ``None``）：
    组合开始之前既没有资产也没有收益可言，硬取一个 0 基准会让首期出现
    「凭空赚一笔」或「凭空亏一笔」，而那取决于账户期初余额的日期怎么算 ——
    一个连用户都说不清的边界。年度分析对首年另有**明确定义**的处理（见
    :func:`build_annual_summary`），但那条定义写在调用方，不污染这里。
    """
    if lo >= hi:
        return []

    def value_at(day: dt.date) -> Decimal:
        """当期组合价值 —— 与净值曲线、与顶部 KPI **同一个出口**。"""
        return _portfolio_value_at(
            repos, accounts, txs, scope.account_ids, holding_ids, codes, day
        )

    #: 累计投入 / 撤出：双指针跑一次现金流。页内日期升序 + 基准点更早，
    #: 所以每笔现金流只会被加一次，不必对每个日期重扫一遍整个序列。
    ordered_cf = sorted((d, a) for d, a in cashflows if d is not None)
    cursor = 0
    contributed = ZERO
    withdrawn = ZERO

    def flows_upto(day: dt.date) -> tuple[Decimal, Decimal]:
        nonlocal cursor, contributed, withdrawn
        while cursor < len(ordered_cf) and ordered_cf[cursor][0] <= day:
            amount = ordered_cf[cursor][1]
            if amount < 0:
                contributed += -amount   #: 投入为负 ⇒ 取反成正数累加
            else:
                withdrawn += amount
            cursor += 1
        return contributed, withdrawn

    prev_profit: Decimal | None = None
    prev_value: Decimal | None = None
    if lo > 0:
        base_day = timeline[lo - 1]
        prev_value = value_at(base_day)
        base_contributed, base_withdrawn = flows_upto(base_day)
        prev_profit = prev_value + base_withdrawn - base_contributed

    rows: list[dict] = []
    for day in timeline[lo:hi]:
        value = value_at(day)
        cum_contributed, cum_withdrawn = flows_upto(day)
        profit = value + cum_withdrawn - cum_contributed
        period_profit = (profit - prev_profit) if prev_profit is not None else None
        period_rate = (
            (period_profit / prev_value)
            if (period_profit is not None and prev_value)
            else None
        )
        rows.append({
            "date": day.isoformat(),
            "value": value,
            "contributed": cum_contributed,
            "withdrawn": cum_withdrawn,
            "profit": profit,
            #: 累计收益率 = 累计收益 ÷ 累计投入（口径同 `summarize_returns`）。
            #: 没投入过就是**无定义**，给 ``None`` 让界面显示「—」——
            #: 给 0 会被读成「不赚不赔」，那是另一个意思。
            "rate": (profit / cum_contributed) if cum_contributed else None,
            "periodProfit": period_profit,
            "periodRate": period_rate,
        })
        prev_profit = profit
        prev_value = value
    return rows


# ------------------------------------------------------------------
# 年度分析（逐年一行；本年未走完则截至今天）
# ------------------------------------------------------------------
def _year_brief(row: dict | None) -> dict | None:
    if row is None:
        return None
    return {
        "year": row["year"],
        "profit": row["yearProfit"],
        "rate": row["yearRate"],
        "partial": row["partial"],
    }


def build_annual_summary(
    *,
    repos: Repositories,
    accounts,
    txs,
    scope,
    holding_ids,
    codes,
    cashflows,
    end_date: dt.date,
) -> dict:
    """年度分析：**逐年一行**，本年未走完时该行截至今天。

    与「收益率统计 · 逐年」是什么关系
    --------------------------------
    同一份计算、两种呈现。``build_returns_table(grain="year")`` 给的是**期末存量**
    （期末资产 / 累计投入 / 累计收益 / 累计收益率），这里在此之上补了**当年增量**
    （当年投入 / 当年撤出 / 当年收益 / 当年收益率）与**跨年对比**（正负年份计数、
    最佳 / 最差年份、平均年收益）。

    两者共用 :func:`_window_rows`，所以「年末资产」「累计收益」这些数在两张表里
    **必然逐字相同** —— 不会出现「年度分析说 8 万、逐年明细说 7 万」这种局面。

    本年为什么截至今天
    ------------------
    ``_period_ends("year", ...)`` 把最后一年截断到 ``end_date``，所以本年那一行是
    「年初到今天」而不是去年的数，行里用 ``partial`` 标出来（界面显示「未走完」）。
    这是刻意的：年度分析要能回答「今年到现在赚了多少」，而不是等 12-31 之后才能看。

    首年为什么特殊
    --------------
    ``_window_rows`` 在 ``lo == 0`` 时没有基准点，首期 ``periodProfit`` 为 ``None``。
    但首年在年度视角下**有**定义：组合在 ``start`` 之前不存在，累计收益按定义是 0，
    所以

        首年收益 = 年末累计收益 − 0

    而首年收益率的分母不能用「上期末资产」（那是 0，无定义），改用**累计投入**
    （= 当年的全部本金，含账户期初余额这一块）。行里用 ``rateBasis`` 如实标出
    分母口径（``cost`` / ``prevValue``），界面据此加一行小字 —— 不藏。

    「最佳 / 最差年份」为什么按**金额**排
    ------------------------------------
    首年的收益率分母是成本、其他年份是上期末资产，两种分母**不可横向比较**。
    按金额排是全区间一致的判据；收益率仍作为列出现在表里。

    为什么不做分页
    --------------
    逐年只有几十行（账本再怎么长也是人一生的年数），一次算完 + 一次传完比引入
    分页参数更简单，也不违背「按页取数」的初衷 —— 那条规则针对的是**逐日**展开的
    上千行（每行都要独立回放估值）。这里每年只回放一次。
    """
    in_ids = set(scope.account_ids) | set(holding_ids)
    start = _timeline_start(txs, cashflows, in_ids)
    if start is None:
        return {"items": [], "totals": None}

    timeline = _period_ends("year", start, end_date)
    rows = _window_rows(
        repos=repos, accounts=accounts, txs=txs, scope=scope,
        holding_ids=holding_ids, codes=codes, cashflows=cashflows,
        timeline=timeline, lo=0, hi=len(timeline),
    )

    items: list[dict] = []
    prev: dict | None = None
    for idx, row in enumerate(rows):
        year = int(row["date"][:4])
        is_first = idx == 0
        #: 首年没有「上一年末」⇒ 累计投入 / 撤出的基准按 0 起算 ——
        #: 与「组合开始前什么都没有」一致（累计收益同理由 0 起算）。
        base_contributed = prev["contributed"] if prev else ZERO
        base_withdrawn = prev["withdrawn"] if prev else ZERO
        if is_first:
            year_profit = row["profit"]
            year_rate = (row["profit"] / row["contributed"]) if row["contributed"] else None
            basis = "cost"
        else:
            year_profit = row["periodProfit"]
            year_rate = row["periodRate"]
            basis = "prevValue"
        items.append({
            "year": year,
            #: 该行的取数日：往年为 12-31，本年为**今天**。
            "asOf": row["date"],
            "partial": row["date"] != dt.date(year, 12, 31).isoformat(),
            "value": row["value"],
            "contributed": row["contributed"],
            "withdrawn": row["withdrawn"],
            "profit": row["profit"],
            "rate": row["rate"],
            "yearContributed": row["contributed"] - base_contributed,
            "yearWithdrawn": row["withdrawn"] - base_withdrawn,
            "yearProfit": year_profit,
            "yearRate": year_rate,
            "rateBasis": basis,
        })
        prev = row

    latest = items[-1]                      # 升序 ⇒ 最后一项是最新一年（= 今天）
    scored = [it for it in items if it["yearProfit"] is not None]
    total_profit = latest["profit"]
    totals = {
        "yearCount": len(items),
        "firstYear": items[0]["year"],
        "lastYear": latest["year"],
        "partial": latest["partial"],
        #: 最新一年截至今天（= 期末）的累计收益，与顶部 KPI 的 ``returns.profit``
        #: **必然相等** —— 同一个 `_window_rows`、同一个 ``end_date``。
        "totalProfit": total_profit,
        #: 年均收益 = 累计收益 ÷ 年数。朴素的算术平均（不是年化 / 不是 IRR）：
        #: 累计口径下的总收益摊到每年，界面上标的就是这个式子。
        "avgYearProfit": (total_profit / len(items)) if items else None,
        "positiveYears": sum(1 for it in scored if it["yearProfit"] > 0),
        "negativeYears": sum(1 for it in scored if it["yearProfit"] < 0),
        "flatYears": sum(1 for it in scored if it["yearProfit"] == 0),
        "bestYear": _year_brief(max(scored, key=lambda it: it["yearProfit"])) if scored else None,
        "worstYear": _year_brief(min(scored, key=lambda it: it["yearProfit"])) if scored else None,
    }
    items.reverse()                         # 最新年份在前，与流水页 / 明细表一致
    return {"items": items, "totals": totals}


@_json_safe
def build_returns_table(
    repos: Repositories,
    *,
    grain: str = "day",
    page: int = 0,
    size: int = TABLE_PAGE_SIZE,
    end_date: dt.date | None = None,
) -> dict:
    """收益率明细表：**按期（日 / 月 / 年）分页**的净值与收益序列。

    为什么单独开一个接口，而不是塞进 ``GET /api/investment``
    --------------------------------------------------------
    ``build_investment`` 的 docstring 里写过一条**反悔条件**：
    「实测首屏（1000 笔流水 + 200 只标的）超过 300ms，再把
    ``positions`` / ``cash`` / ``analysis`` / ``returns`` 拆成子路径」。
    这张表就是触发它的东西。

    明细表按**逐日**展开：一个三年的账本有 1000+ 行，而**每一行都要独立
    回放一次组合估值**（``_portfolio_value_at``：按 ``up_to`` 重算余额 +
    按当日汇率取价）。如果全量算完再切片，分页就只是个装饰 —— 数据库压力
    一点没少，只是前端少画了几百行。所以这里**按页取数**：

    * 重的部分（逐期估值）只对**当前页**的日期做，每页 ``size + 1`` 次；
    * 轻的部分（时间轴、累计投入 / 撤出）一次算完 —— 纯日期算术与
      一次流水遍历，不碰数据库。

    翻到第 N 页的时间与第 1 页相同，不随账本变长而变慢。

    「当期收益」为什么不是一句废话
    ----------------------------
    ``periodProfit = profit(t) − profit(t−1)``，展开：

        = (V_t − V_{t−1}) + (W_t − W_{t−1}) − (C_t − C_{t−1})
        =        ΔV            +      ΔW        −      ΔC

    也就是把期间内的出入金剔掉之后剩下的**本期投资损益** —— 逐日粒度下
    它就是你真正想看的东西（当日盈亏）。这不是「两个累计值相减」那种
    同义反复，而是这张表存在的主要理由。

    ``periodRate`` 的分母取**上期末的组合价值**（期初资产）。它**没有**
    剔除「期间内出入金的时点影响」（那需要 Modified Dietz 或每个现金流
    时点的市值快照）—— 逐日粒度下这个失真可以忽略，月 / 年粒度下会偏大
    或偏小。界面上有一句专门的说明，不藏。

    ``items`` 按日期**倒序**（最新在前），与流水页一致：翻到第一页就看到
    最近的表现，不必为了看昨天的数先跳到最后一页。代价是「累计」那几列
    在表里是从大到小排列的 —— 那是视图问题，数据本身没倒。

    粒度 / 页码越界都做**夹取**而不是报错：切粒度时用户的页码可能已经
    超出新粒度的总页数（逐日第 30 页 → 逐年只有 2 页），一个 400 会让
    界面直接白掉，而「回落到最后一页」才是他想要的结果。
    """
    end_date = end_date or dt.date.today()
    if grain not in TABLE_GRAINS:
        grain = TABLE_GRAINS[0]
    size = min(max(int(size), 1), TABLE_MAX_PAGE_SIZE)

    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    setting = module_settings.view(repos)
    base_currency = setting.base_currency
    leaves = leaf_ids(accounts)

    # ---- 范围：与 `build_investment` 同一个出口（`resolve_scope`）----
    # 这里没有第二套「哪些账户算投资」的判据。重算一遍范围解析是有意的：
    # 它一次遍历流水，代价与「回放一次估值」同量级 —— 而拿它换掉
    # 「把整个聚合接口再算一遍」是划算的。
    scope = resolve_scope(
        accounts=accounts,
        groups=repos.groups.list(),
        setting=setting,
        transactions=txs,
        leaves=leaves,
    )

    def empty() -> dict:
        return {
            "grain": grain, "page": 0, "size": size, "pages": 0, "total": 0,
            "start": None, "end": end_date.isoformat(),
            "baseCurrency": base_currency, "items": [],
        }

    if not scope.account_ids:
        return empty()

    rates = balances_service.valuation_price_map(
        repos, accounts=accounts, transactions=txs
    )
    codes = balances_service.security_codes(repos)

    def to_base(account, minor: int) -> Decimal:
        return net_worth_value(
            account.currency, minor,
            rates.get(account.currency, balances_service.DEFAULT_RATE_MICRO),
            codes,
        )

    leaf_by_id = {a.id: a for a in accounts}
    holding_ids, in_ids, _openings, cashflows = _scope_returns_inputs(
        accounts=accounts,
        accounts_by_id=leaf_by_id,
        txs=txs,
        scope=scope,
        to_base=to_base,
    )

    # ---- 时间轴起点（与年度分析同一个出口）----
    start = _timeline_start(txs, cashflows, in_ids)
    if start is None:
        return empty()

    timeline = _period_ends(grain, start, end_date)
    total = len(timeline)
    pages = -(-total // size)  # 向上取整
    page = min(max(int(page), 0), pages - 1)

    #: 本页覆盖的区间 ``[lo, hi)``。最新的一页在**高索引**侧（``items`` 倒序），
    #: 所以从尾部往前切；最后一页不满时 ``hi`` 仍等于 ``total - page * size``，
    #: 天然得到剩余条数。夹取过的 ``page`` 保证 ``lo`` 不会为负。
    hi = total - page * size
    lo = max(0, hi - size)

    #: 估值**必须按时间推进**（现金流用双指针累加，只能向前走），所以先算升序、
    #: 再整体反转给界面。两次顺序都在 `_window_rows` 这一个出口里做完 ——
    #: 年度分析走的是同一个函数，所以两处的「期末资产 / 累计收益」必然一致。
    rows = _window_rows(
        repos=repos, accounts=accounts, txs=txs, scope=scope,
        holding_ids=holding_ids, codes=codes, cashflows=cashflows,
        timeline=timeline, lo=lo, hi=hi,
    )
    rows.reverse()

    return {
        "grain": grain,
        "page": page,
        "size": size,
        "pages": pages,
        "total": total,
        "start": timeline[0].isoformat(),
        "end": timeline[-1].isoformat(),
        "baseCurrency": base_currency,
        "items": rows,
    }
