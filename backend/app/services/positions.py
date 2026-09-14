"""持仓读模型：数量 / 剩余成本 / 市价 / 市值 / 未实现损益 / 已实现损益。

三条口径各有各的权威实现，本模块**只做汇总与对账**，不重新实现任何算法：

======================  ==============================================
维度                     权威出口
======================  ==============================================
数量                     交易法 ``domain.balances.compute_balances_minor``
成本                     ``domain.cost_basis``（方法取设置项 ``cost_method``）
市价                     汇率 / 单价表（``services.fx.mid_rate_map``）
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
from ..domain.balances import SELL, WORTH_NATURES
from ..domain.hierarchy import leaf_ids
from ..domain.money import from_micro, from_minor, from_qty_minor
from ..repositories.repos import Repositories
from . import balances as balances_service
from . import fx as fx_service

ZERO = Decimal("0")
#: 持仓均价的展示精度（6 位小数，与汇率精度一致）
AVG_Q = Decimal("0.000001")


def cost_method(repos: Repositories) -> str:
    """当前生效的持仓成本结转方法（设置项 ``cost_method``，默认移动加权平均）。"""
    return cost_basis.normalize_method(
        getattr(repos.settings.get_singleton(), "cost_method", None)
    )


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


def positions(repos: Repositories) -> dict:
    """按标的汇总的持仓表（含未实现与已实现损益）。

    「是不是持仓账户」的判据与资金账户口径一致：非系统科目 + ``nature`` 属于
    ``WORTH_NATURES`` + **叶子** + 币种是证券标的。少了任何一条都会把收支科目
    或父科目算成一只持仓。
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    method = cost_method(repos)
    codes = balances_service.security_codes(repos)
    rates = fx_service.mid_rate_map(repos)
    unpriced = balances_service.unpriced_security_codes(repos)
    instruments = {c.code: c for c in repos.currencies.list()}

    _, balances = balances_service.account_balances(repos, accounts=accounts, transactions=txs)
    book = cost_basis.positions(txs, method=method)
    leaves = leaf_ids(accounts)
    info = {a.id: a for a in accounts}

    # 已实现损益按**标的代码**聚合：同一只票可能开在两个证券账户里
    costs = cost_basis.sell_costs(txs, method=method)
    realized: dict[str, Decimal] = {}
    for tx in txs:
        if tx.type != SELL or tx.id not in costs:
            continue
        acc = info.get(tx.account_id)
        code = acc.currency if acc else ""
        pnl = from_minor(int(tx.base_amount_minor or 0) - int(costs[tx.id]))
        realized[code] = realized.get(code, ZERO) + pnl

    items: list[dict] = []
    for acc in accounts:
        if acc.currency not in codes or acc.is_system:
            continue
        if acc.id not in leaves or (acc.nature or "") not in WORTH_NATURES:
            continue

        held = book.get(acc.id, {})
        # 数量以**交易法**为准（成本账本只负责成本；两者不等即数据残缺）
        qty_minor = int(balances.get(acc.id, 0))
        qty = from_qty_minor(qty_minor)
        cost = from_minor(held.get("costMinor", 0))
        # 市值走唯一出口（数量 × 单价），不自算
        market = balances_service.account_value(acc, qty_minor, rates, codes)
        instrument = instruments.get(acc.currency)
        items.append({
            "accountId": acc.id,
            "accountName": acc.name,
            "code": acc.currency,
            "name": instrument.name if instrument else acc.currency,
            "kind": instrument.kind if instrument else "",
            "qty": qty,
            "avgCost": (cost / qty).quantize(AVG_Q, rounding=ROUND_HALF_UP) if qty > 0 else ZERO,
            "cost": cost,
            "price": from_micro(rates.get(acc.currency, 1_000_000)),
            "marketValue": market,
            "unrealized": market - cost,
            "realized": realized.get(acc.currency, ZERO),
            "oversoldQty": from_qty_minor(held.get("oversoldMinor", 0)),
            #: 该标的还没配价 —— 市值是按兜底单价 1 算出来的，界面必须提示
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
        "unpricedInstruments": sorted(unpriced),
    }
