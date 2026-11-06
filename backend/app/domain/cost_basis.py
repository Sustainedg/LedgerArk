"""持仓成本结转（纯函数，零 IO）。

为什么要有这一层
----------------
「这笔卖出赚了多少」需要两个数：**实收金额**与**结转成本**。实收金额就在
``transactions`` 上，而结转成本必须由**历史买入**推出来 —— 这是本模块唯一的职责。

在它出现之前，``double_entry`` 的 sell 分支只能按**卖出价**结转证券腿
（``qty × 本次成交价``），于是「买价与卖价之差」既不是成本也不是收入，
被顺手扔进 ``gl_fx`` 兜平。后果有三层：算不出盈亏、试算平衡表被污染、
汇兑损益里混进投资损益（详见 ``docs/核心/标的与持仓模型.md``
的 G1 / G2 / G3）。

三条口径（缺一条就会静默算错）
------------------------------
1. **成本记在「买入时实付的本位币金额」上**（``transactions.base_amount_minor``）。
   因此**买入手续费被资本化进成本基础** —— 手续费是取得资产的代价，不是消费，
   不应当出现在收支统计里。
2. **卖出按成本价结转**，差额（实收 − 结转成本）即**已实现投资损益**，
   由 ``double_entry`` 落到 ``inc_invest``「理财收益」。
3. **剩余成本 = 累计成本 − 累计已结转**，永远由减法反推。
   这样「全部清仓后剩余成本恒为 0」是结构性的，不会因为除不尽而逐年漂移；
   中途每一笔的结转额也只需要一次除法，不累积舍入误差。
4. **回放顺序 = 日期 → 创建时间 → id**（见 :func:`_order_key`）。
   这条看着像细节，却是本模块最容易静默出错的地方：同一笔买卖的先后一旦颠倒，
   卖出就找不到成本。

多方法
------
:data:`METHODS` 是「方法名 -> 展示信息」的注册表。新增一种结转方法只需要写一个
分支并登记，其余代码（分录、接口、前端下拉）都不必改动 ——
设置项 ``settings.cost_method`` 决定用哪一个，默认 :data:`DEFAULT_METHOD`。

.. warning::
   移动加权平均在**持仓成本**上是业界常规，但本项目**明确禁止**把它用到
   **汇兑口径**上：汇兑损益恒为「交易日中间价点差」（见 ``services/fx_pnl`` 的模块
   说明与 ``docs/核心/标的与持仓模型.md``）。两者不是一回事，
   不要把这个方法推广到汇兑上去。
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable

from .double_entry import base_minor

#: 交易类型常量从唯一真相源取（原先这里是一份与 ``domain.balances`` 重复的字面量，
#: 2026-10-20 收敛到 :mod:`app.domain.tx_types`）。
from .tx_types import BUY, SELL  # noqa: F401  —— 本模块只用这两个

#: 默认结转方法：移动加权平均
DEFAULT_METHOD = "wavg"

#: 可选方法注册表。改这里要同时改 ``schemas.contracts.CostMethod`` 与前端设置页下拉。
METHODS: dict[str, dict] = {
    "wavg": {"lbl": "移动加权平均", "desc": "按持仓数量占比结转，全仓一个平均成本"},
    "fifo": {"lbl": "先进先出", "desc": "先买入的先卖出，逐批核销成本"},
}


def normalize_method(value: Any) -> str:
    """把任意输入收敛成合法方法名；不认识的一律回退默认值。

    回退而不是抛错，是为了让「老库还没有这一列」与「设置被手工改坏」这两种情况
    都表现为默认行为，而不是整个账本打不开。
    """
    name = str(value or "").strip().lower()
    return name if name in METHODS else DEFAULT_METHOD


# ------------------------------------------------------------------
# 结转算法的两个原语
# ------------------------------------------------------------------
def _portion(cost_minor: int, part: int, whole: int) -> int:
    """从 ``cost_minor`` 里按 ``part / whole`` 的比例割出一份（最小单位整数）。"""
    if cost_minor <= 0 or part <= 0 or whole <= 0:
        return 0
    if part >= whole:
        return cost_minor
    return int(
        (Decimal(cost_minor) * Decimal(part) / Decimal(whole))
        .quantize(Decimal(1), rounding=ROUND_HALF_UP)
    )


def _plan(lots: list[tuple[int, int]], qty_minor: int, method: str) -> tuple[int, list]:
    """算出「卖出 ``qty_minor`` 要结转多少成本」，以及从各持仓块扣多少。

    :param lots: 某账户的持仓块列表 ``[(数量, 成本), ...]``（均为最小单位整数）。
        移动加权平均下恒为一块（买入时合并），先进先出下按买入顺序排列。
    :return: ``(结转成本合计, [(块下标, 扣数量, 扣成本), ...])``，
        各块扣成本之和**恒等于**结转成本合计 —— 这是「剩余成本由减法反推」的前提。
    """
    total_qty = sum(qty for qty, _ in lots)
    if qty_minor <= 0 or total_qty <= 0:
        return 0, []

    # 全仓卖出按整块结转而**不是**按比例折算：后者在「剩余数量为 0」时可能留下
    # 一分钱残额，试算平衡表上就是一条永远消不掉的幽灵余额。
    full = qty_minor >= total_qty
    target = total_qty if full else qty_minor

    if method == "fifo":
        plan: list[tuple[int, int, int]] = []
        remaining = target
        for index, (lot_qty, lot_cost) in enumerate(lots):
            if remaining <= 0:
                break
            if full:
                take_qty, take_cost = lot_qty, lot_cost
            else:
                take_qty = min(lot_qty, remaining)
                take_cost = lot_cost if take_qty >= lot_qty else _portion(lot_cost, take_qty, lot_qty)
            plan.append((index, take_qty, take_cost))
            remaining -= take_qty
    else:  # wavg（默认）
        total_cost = sum(cost for _, cost in lots)
        cost = total_cost if full else _portion(total_cost, target, total_qty)
        plan = [(0, target, cost)]

    return sum(cost for _, _, cost in plan), plan


def _consume(lots: list[tuple[int, int]], plan: list) -> list[tuple[int, int]]:
    """按 :func:`_plan` 的结果扣减持仓块，返回扣完的账本（丢掉已清空的块）。

    只会在「该块的数量与成本同时被整块扣完」时丢掉它 —— ``_plan`` 的全清分支保证了
    这一点，因此不会出现「数量为 0 但成本还剩几分钱」的挂账块。
    """
    for index, qty, cost in plan:
        lot_qty, lot_cost = lots[index]
        lots[index] = (lot_qty - qty, lot_cost - cost)
    return [lot for lot in lots if lot[0] > 0]


# ------------------------------------------------------------------
# 全量回放
# ------------------------------------------------------------------
def _order_key(tx) -> tuple:
    """业务顺序：**日期 → 创建时间 → id**。

    只按 ``(日期, id)`` 排是不够的。``db.base.new_id`` 生成的主键是
    「前缀 + 6 位随机 + 3 位时间戳后缀」，随机段在前，因此**同一天内的先后会被随机颠倒**
    —— 卖出一旦被排到买入之前，它就没有可用成本，结转额算成 0、差额整笔变成「已实现收益」。
    这个错误在任何页面都不报错：账户页看市值、净资产看数量，全都正常。

    改成按 ``created_at``（ORM 在 flush 时逐个赋值的微秒级时间戳）排序即可。
    同一批 flush 里若时间戳仍然相同（极端情况），退回 id 排序 —— 这是**已知的残余歧义**，
    唯一可靠的解法是给流水加自增序号列。
    """
    created = getattr(tx, "created_at", None) or dt.datetime.min
    return (tx.date, created, tx.id)


def _replay(
    transactions: Iterable,
    method: str,
    books: dict[str, list[tuple[int, int]]] | None = None,
) -> tuple[dict[str, int], dict[str, list], dict[str, int]]:
    """按业务顺序回放买卖，返回 ``(每笔卖出的结转成本, 各账户持仓账本, 超卖数量)``。

    证券账户由交易结构本身确定，不需要再查标的类型：
    买入的**转入**方是证券账户（``to_account_id``），卖出的**转出**方是证券账户（``account_id``）。

    :param books: 起始持仓账本（``账户 id -> [(数量, 成本)]``）。缺省 ``None`` = 从空仓开始
        回放（全量口径）。**增量重算传入上期期末的持仓快照**，于是「从某期开始回放」
        与「从账本首期回放到该期」得到同一份账本 —— 这是增量与全量逐项一致的结构保证，
        而不是人工比对出来的约定。
    """
    costs: dict[str, int] = {}
    books = {account_id: list(lots) for account_id, lots in (books or {}).items()}
    oversold: dict[str, int] = {}

    for tx in sorted(transactions, key=_order_key):
        tx_type = tx.type
        if tx_type not in (BUY, SELL):
            continue
        qty = int(tx.qty_minor or 0)
        if qty <= 0:
            continue
        # 买入：证券账户在转入方；卖出：证券账户在转出方
        account_id = tx.to_account_id if tx_type == BUY else tx.account_id
        if not account_id:
            continue

        lots = books.setdefault(account_id, [])

        if tx_type == BUY:
            # 成本 = 实付本位币金额（含手续费 / 前端舍入）。缺 base_amount_minor 的旧数据
            # 按「原币金额 × 结算汇率」补齐，与 double_entry 的 from_base 同一算式。
            cost = int(tx.base_amount_minor or 0) or base_minor(
                int(tx.amount_minor or 0), int(tx.rate_micro or 1_000_000)
            )
            if method == "wavg":
                # 移动加权平均的账本只有一块：新买入直接并进已有一块
                held_qty = sum(lot_qty for lot_qty, _ in lots)
                held_cost = sum(lot_cost for _, lot_cost in lots)
                books[account_id] = [(held_qty + qty, held_cost + cost)]
            else:
                lots.append((qty, cost))
            continue

        # ---- 卖出 ----
        held_qty = sum(lot_qty for lot_qty, _ in lots)
        cost, plan = _plan(lots, qty, method)
        if qty > held_qty:
            # 超卖（B3 之前的存量数据可能出现）：只结转手上真有的那部分，
            # 并把超额记下来，由持仓报表显式提示，而不是算出一个凭空的成本。
            oversold[account_id] = oversold.get(account_id, 0) + (qty - held_qty)
        costs[tx.id] = cost
        books[account_id] = _consume(lots, plan)

    return costs, books, oversold


def sell_costs(transactions: Iterable, *, method: str = DEFAULT_METHOD) -> dict[str, int]:
    """每笔卖出应结转的成本（本位币最小单位），键为交易 id。

    ``double_entry.build_journal`` 靠这份映射按**成本价**结转证券腿；
    没有它就只能退回「按卖出价结转」的旧口径。
    """
    return _replay(transactions, normalize_method(method))[0]


def replay(
    transactions: Iterable,
    *,
    method: str = DEFAULT_METHOD,
    books: dict[str, list[tuple[int, int]]] | None = None,
) -> tuple[dict[str, int], dict[str, list], dict[str, int]]:
    """带起始持仓的回放出口（增量重算用）。

    返回 ``(每笔卖出的结转成本, 期末持仓账本, 超卖数量)``。与 :func:`sell_costs`
    是**同一段实现**（:func:`_replay`），只是把期末账本也交出来 —— 重算引擎把这份
    账本存进边界快照，供下一期作为起点。第二套成本算法在这里是不允许存在的。
    """
    return _replay(transactions, normalize_method(method), books)


def positions(transactions: Iterable, *, method: str = DEFAULT_METHOD) -> dict[str, dict]:
    """各证券账户的**成本口径**持仓：``数量 / 剩余成本 / 超卖数量``。

    数量一列来自成本账本自身（它必须知道手里有多少才能算成本）。真实余额以交易法
    （``domain.balances.compute_balances_minor``）为准，两者对同一批流水必须相等；
    不等说明这份流水在成本口径下是残缺的（例如中途才开始记买入）。
    """
    method = normalize_method(method)
    _, books, oversold = _replay(transactions, method)
    return {
        account_id: {
            "qtyMinor": sum(lot_qty for lot_qty, _ in lots),
            "costMinor": sum(lot_cost for _, lot_cost in lots),
            "oversoldMinor": oversold.get(account_id, 0),
        }
        for account_id, lots in books.items()
    }


# ------------------------------------------------------------------
# 成本价（无行情时的兜底市价）
# ------------------------------------------------------------------
#: 数量（×1e8）、金额（×1e2）、单价（×1e6）三档缩放的组合，
#: 见下方函数的推导；与 ``domain.money`` 的常量同义，但本模块是纯函数层，
#: 不额外依赖那个模块的整数原语。
_PRICE_FROM_COST_FACTOR = 10 ** (8 + 6 - 2)  # = 1e12


def avg_cost_price_micro(cost_minor: int, qty_minor: int) -> int:
    """**持仓成本均价**（micro），与 ``currencies.rate_micro`` / ``fx_rates.rate_micro`` 同量纲。

    算式 = ``剩余成本 ÷ 数量``，三档缩放一起推：

    .. code-block:: text

       单价      = (cost_minor / 100) / (qty_minor / 1e8)
       单价×1e6  = cost_minor × 1e12 / qty_minor

    这个函数的用途只有一个：**数据库里没有价格时，市场价默认就是成本价**
    （``services.balances.valuation_price_map`` 是调用它的唯一出口）。
    这样持仓页的未实现损益为 0、净资产不会凭空虚增虚减，
    而不是拿兜底单价 1 把「1000 股」算成 1000 元还一声不吭。

    数量为 0（已清仓）或成本为 0 时返回 **0**，由调用方决定怎么回退 ——
    这里**刻意不返回 1e6**：那会被下游当成「这是一个真实价格」。
    """
    if qty_minor <= 0 or cost_minor <= 0:
        return 0
    price = Decimal(cost_minor) * _PRICE_FROM_COST_FACTOR / Decimal(qty_minor)
    return int(price.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
