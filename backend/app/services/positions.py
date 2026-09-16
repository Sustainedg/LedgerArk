"""持仓读模型：数量 / 剩余成本 / 市价 / 市值 / 未实现损益 / 已实现损益。

三条口径各有各的权威实现，本模块**只做汇总与对账**，不重新实现任何算法：

======================  ==============================================
维度                     权威出口
======================  ==============================================
数量                     交易法 ``domain.balances.compute_balances_minor``
成本                     ``domain.cost_basis``（方法取设置项 ``cost_method``）
市价                     ``services.balances.valuation_price_map``（唯一出口；
                         行情 → 建档价 → **成本价兜底** → 1）
数量 → 市值               ``services.balances.account_value``（唯一出口）
======================  ==============================================

为什么「成本」与「市值」必须并列展示
------------------------------------
「统一标的」的核心改造是把证券账户的**分录法口径改成成本**：卖出按成本价结转，
于是试算平衡表里的证券余额 = **剩余成本**，借贷仍然相等，账务结构零风险。
而账户页展示的是**市值**（数量 × 当前单价）。两者本来就不该相等，
差额就是**未实现损益** —— 这个接口就是那座桥。少了它，用户会看到
「账户页 1500、试算平衡表 500」而没有任何解释。
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from ..domain import cost_basis
from ..domain.balances import BUY, SELL, WORTH_NATURES
from ..domain.hierarchy import leaf_ids
from ..domain.money import from_micro, from_minor, from_qty_minor
from ..repositories.repos import Repositories
from . import balances as balances_service

ZERO = Decimal("0")
#: 持仓均价的展示精度（6 位小数，与汇率精度一致）
AVG_Q = Decimal("0.000001")


def cost_method(repos: Repositories) -> str:
    """当前生效的持仓成本结转方法（设置项 ``cost_method``，默认移动加权平均）。

    实现在 :func:`services.balances.cost_method` —— 估值那边也要用它算成本价兜底，
    两处各写一遍迟早漂移。这里保留同名转发，免得调用方改 import。
    """
    return balances_service.cost_method(repos)


def sell_costs(repos: Repositories) -> dict[str, int]:
    """交易 id -> 该笔卖出的结转成本（本位币最小单位）。全量回放，不分区间。"""
    return cost_basis.sell_costs(repos.transactions.list(), method=cost_method(repos))


def realized_pnl(
    repos: Repositories,
    transactions=None,
    *,
    date_from=None,
    date_to=None,
) -> tuple[Decimal, Decimal]:
    """**已实现投资损益** ``(收益, 损失)``，均为正数。

    与 ``fx_pnl.totals`` 同构（``gain`` / ``loss`` 都返回正数），
    由 ``analytics.summarize`` 并入 ``income`` / ``expense``。

    :param transactions: 参与汇总的**交易子集**（如流水页筛选后的集合），
        缺省 = 全部。注意成本账本**始终从全量流水回放** ——
        卖出成本依赖更早的买入，用子集回放会把成本算成 0，
        而这正是「数据退化后测试抓不到」的那类静默错误。
    """
    txs = repos.transactions.list() if transactions is None else transactions
    costs = sell_costs(repos)
    gain = ZERO
    loss = ZERO
    for tx in txs:
        if tx.type != SELL:
            continue
        cost = costs.get(tx.id)
        if cost is None:
            continue
        if date_from is not None and tx.date < date_from:
            continue
        if date_to is not None and tx.date > date_to:
            continue
        pnl = from_minor(int(tx.base_amount_minor or 0) - int(cost))
        if pnl > ZERO:
            gain += pnl
        else:
            loss += -pnl
    return gain, loss


def positions(repos: Repositories, *, instrument_codes: set[str] | None = None) -> dict:
    """按标的汇总的持仓表（含未实现与已实现损益）。

    :param instrument_codes: 只看这些标的代码（``None`` = 全部）。**这是一个与业务
        无关的纯过滤入参** —— 核心层并不认识「投资范围」这个概念，它只是把
        「看哪几只标的」开放出来，具体给哪些代码由调用方决定
        （目前只有投资模块用：它把「分组 → 资金账户集合 → 持仓归属」派生出的
        标的清单传进来）。
        过滤落在**标的**这一层（``acc.currency``），所以 ``totals`` 与
        ``unpricedInstruments`` 都跟着变成子集口径 —— 后者尤其重要：不过滤的话
        投资页会提示「某只范围外的标的没配行情」，用户按那个代码翻遍投资页
        也找不到它。

    数据源是**标的持仓科目**：一个标的恰好一个（由
    ``ledger._resolve_instrument_account`` 按标的代码自动维护），所以这里的
    每一行也就是「一只票的持仓」。这些科目不出现在账户页 / 账户下拉里
    （``services.balances.exclude_holdings``），本接口就是它们唯一的展示出口。

    「是不是持仓」的判据与账户口径的一致，但顺序反过来了：这里**只认**
    非系统科目 + ``nature`` 属于 ``WORTH_NATURES`` + **叶子** + 币种是证券标的。
    少了任何一条都会把收支科目或父科目算成一只持仓。

    **孤儿持仓不展示**：编辑流水把标的代码改掉之后，旧代码的持仓科目还在
    （科目由后端按代码自动建，改代码不会去动它），数量归零却仍占一行
    「已清仓」。判据是「这个代码下还有没有买卖流水」——没有流水，且数量 /
    剩余成本 / 已实现损益全为 0 的，就是孤儿，跳过。**真·清仓（买过卖过、
    现在数量为 0）有流水，因此保留**：它的已实现损益是用户要看的信息。
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    method = cost_method(repos)
    codes = balances_service.security_codes(repos)
    # 取价走唯一出口：行情 → 建档价 → **成本价兜底**（没配价的标的未实现损益为 0，
    # 而不是按单价 1 把 1000 股算成 1000 元）
    rates = balances_service.valuation_price_map(
        repos, accounts=accounts, transactions=txs
    )
    unpriced = balances_service.unpriced_security_codes(repos)
    instruments = {c.code: c for c in repos.currencies.list()}

    _, balances = balances_service.account_balances(repos, accounts=accounts, transactions=txs)
    book = cost_basis.positions(txs, method=method)
    leaves = leaf_ids(accounts)
    info = {a.id: a for a in accounts}

    # 已实现损益按**标的代码**聚合：标的代码取流水自己的 ``instrument``
    # （权威来源），老数据没有它才退回「持仓科目的币种」。
    costs = cost_basis.sell_costs(txs, method=method)
    realized: dict[str, Decimal] = {}
    #: 有过买卖流水的标的代码 —— 「这个代码下面到底还有没有账」的唯一判据。
    #: 老数据没有 ``instrument`` 的由 ``seed.backfill_trade_instruments`` 回填。
    traded_codes: set[str] = set()
    for tx in txs:
        acc = info.get(tx.account_id)
        code = (tx.instrument or "").strip().upper() or (
            (acc.currency or "").upper() if acc else ""
        )
        if tx.type in (BUY, SELL) and code:
            traded_codes.add(code)
        if tx.type != SELL or tx.id not in costs:
            continue
        pnl = from_minor(int(tx.base_amount_minor or 0) - int(costs[tx.id]))
        realized[code] = realized.get(code, ZERO) + pnl

    items: list[dict] = []
    for acc in accounts:
        if acc.currency not in codes or acc.is_system:
            continue
        if acc.id not in leaves or (acc.nature or "") not in WORTH_NATURES:
            continue
        # 范围过滤（``None`` = 全部）。放在「是不是一条持仓」判定**之后**：
        # 先确认它是持仓科目，再问「在不在范围内」，顺序反过来会把范围外的
        # 普通账户也卷进来算一遍。
        if instrument_codes is not None and acc.currency not in instrument_codes:
            continue

        held = book.get(acc.id, {})
        # 数量以**交易法**为准（成本账本只负责成本；两者不等即数据残缺）
        qty_minor = int(balances.get(acc.id, 0))
        qty = from_qty_minor(qty_minor)
        cost = from_minor(held.get("costMinor", 0))
        realized_total = realized.get(acc.currency, ZERO)

        #: **改标的代码会把旧代码变成孤儿**：那笔流水已经改挂到新代码下，
        #: 旧代码的持仓科目还在但数量归零，于是持仓页永远留一行「已清仓」——
        #: 用户看到的是「我明明改掉了，它怎么还在」。判据是「这个代码下还有没有
        #: 买卖流水」：没有流水且数量 / 成本 / 已实现损益全为 0 的，就是孤儿，不展示。
        #: **真·清仓（买过卖过、现在数量为 0）有流水，靠这条保住** —— 它的已实现
        #: 损益是用户要看的信息，不能一刀切按数量过滤掉。
        if (
            acc.currency.upper() not in traded_codes
            and qty == 0
            and cost == ZERO
            and realized_total == ZERO
        ):
            continue

        # 市值走唯一出口（数量 × 单价），不自算
        market = balances_service.account_value(acc, qty_minor, rates, codes)
        instrument = instruments.get(acc.currency)
        items.append({
            #: 承载这只持仓的科目 id（后端自动维护）。留着是为了让「持仓 → 对账口径」
            #: 这类排查有据可查，前端渲染不需要它。
            "accountId": acc.id,
            "code": acc.currency,
            "name": instrument.name if instrument else acc.currency,
            "kind": instrument.kind if instrument else "",
            "qty": qty,
            "avgCost": (cost / qty).quantize(AVG_Q, rounding=ROUND_HALF_UP) if qty > 0 else ZERO,
            "cost": cost,
            "price": from_micro(rates.get(acc.currency, 1_000_000)),
            "marketValue": market,
            "unrealized": market - cost,
            "realized": realized_total,
            "oversoldQty": from_qty_minor(held.get("oversoldMinor", 0)),
            #: 该标的没手工配过价 —— 市值是按**持仓成本价**兜底的（未实现损益为 0）。
            #: 界面要标出来，用户才知道该去补一个真实行情。
            "priced": acc.currency not in unpriced,
        })

    items.sort(key=lambda row: (row["code"], row["accountId"]))
    return {
        "method": method,
        "methodLabel": cost_basis.METHODS[method]["lbl"],
        "methods": [
            {"v": key, "lbl": meta["lbl"], "desc": meta["desc"]}
            for key, meta in cost_basis.METHODS.items()
        ],
        "items": items,
        "totals": {
            "cost": sum((row["cost"] for row in items), ZERO),
            "marketValue": sum((row["marketValue"] for row in items), ZERO),
            "unrealized": sum((row["unrealized"] for row in items), ZERO),
            "realized": sum((row["realized"] for row in items), ZERO),
        },
        #: 「没手工配过价、市值按成本价兜底」的标的 —— 跟着范围一起过滤，
        #: 否则投资页会提示一只它自己列不出来的标的（用户无从排查）。
        "unpricedInstruments": sorted(
            c for c in unpriced
            if instrument_codes is None or c in instrument_codes
        ),
    }
