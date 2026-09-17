"""收益率 —— 先定义「哪笔钱算投入」，再谈公式。

收益率算错的根源从来不是数学，是**没把「投入」定义清楚**。所以本模块的第一件
产物不是公式，而是下面这张**资金流分类表**（它是全模块的唯一口径）：

记 ``S`` = 范围内的资金账户叶子，``H`` = 范围内持仓科目，``In = S ∪ H``。

==========================  ===========================  ==================  ==============
交易类型                    判定                         分类                对收益率的作用
==========================  ===========================  ==================  ==============
``transfer``                恰好一条腿落在 ``S`` 内      **外部现金流**      转入 = 投入，
                                                                            转出 = 取出
``transfer``                两条腿都在 ``S`` 内          内部搬移            **忽略**
``transfer``                两条腿都在 ``S`` 外          无关                忽略
``exchange``                恰好一条腿落在 ``S`` 内      **外部现金流**      同 ``transfer``
``buy``                     资金腿 ∈ ``S``               内部形态转换        **忽略**（见下）
``buy``                     资金腿 ∉ ``S``、持仓腿 ∈ ``H`` **外部现金流**      **投入**（见下）
``sell``                    资金腿 ∈ ``S``               内部形态转换        **忽略**
``sell``                    资金腿 ∉ ``S``、持仓腿 ∈ ``H`` **外部现金流**     **取出**
``income``                  任一腿 ∈ ``S ∪ H``           **收益**            计收益，不计投入
``expense``                 任一腿 ∈ ``S ∪ H``           **费用**            冲减收益
任意                        无腿落在 ``S ∪ H`` 内        无关                忽略
—————————— 以下不是流水，是**账户属性** ——————————
``initial_balance_minor``   范围内资金账户叶子           **外部现金流**      **投入**（见下）
==========================  ===========================  ==================  ==============

⚠️ **最容易错的一条：把 ``buy`` 的金额一律当成「投入」。**

转账进券商账户 → 买入股票，这笔钱**从一开始就在投资口袋里**，只是形态从
「现金」变成了「持仓」。把它计成投入会把分母翻倍、收益率腰斩 ——
而且**看数字完全合理**，不报错、不告警。所以范围**内**的买入是 ``S`` 与 ``H``
之间的内部转换，必须忽略。

⚠️ **第二条同样隐蔽：范围外买入的持仓，那笔钱是「投入」。**

范围规则是 ``any`` —— 一只票只要有过**任一**范围内买入，整仓都纳入。于是
「在投资卡买了 100 股、又在日常卡补了 50 股」时，那 50 股（连同它背后的钱）
也进了投资组合。它的资金腿不在 ``S`` 里，但持仓腿落在 ``H`` 上 ⇒
**钱是真进了投资口袋的**，必须计成外部流入。

漏掉它的后果非常干净、非常难查：``v_end`` 涨了而 ``contributed`` 没涨，
于是**收益率凭空变高**，且恒等式的 ``gap`` 恰好等于那笔补仓金额 ——
恒等式在这里的价值就体现出来了：它把「少记了一笔投入」直接怼到脸上。
（这条正是靠恒等式在冒烟里被抓出来的，不是靠读代码。）

⚠️ **第三条：期初余额不是流水，但它是钱 —— 必须计成投入。**

账户的初始余额（``accounts.initial_balance_minor``）**在 ``transactions`` 表里没有对应记录**：
它只在 ``domain.double_entry._opening_entries`` 里生成一张 ``source_type="initial"`` 的
期初建账凭证（日期是 :data:`OPENING_DATE` 哨兵）。而 ``compute_balances_minor`` 把它作为
余额起点 ⇒ **它进了 ``v_end``**。

于是「遍历流水」的算法看得见钱的**去向**、看不见钱的**来路**：
``contributed`` 里没有它，``v_end`` 里有它 ⇒ ``profit = V_end + withdrawn − contributed``
**把这个本金读成了收益**。用户建户时设 1 万初始余额、什么都不做，界面上就凭空赚 1 万；
再加上一笔 5000 的外部转入，分母只有 5000、分子 10000，**收益率算出 200%** ——
真实答案是 0%。和上面两条一样：不报错、不告警，数字看上去还挺合理。

恒等式在这里照样报警（``gap`` 恰好等于那笔期初、``balanced=False``），
所以本模块把期初显式喂给分类器（:data:`OpeningFlow`），而不是指望调用方记得加。

**为什么用「同一个折算出口」就能自动对**：期初金额与 ``v_end`` 里的现金余额都走
``state.to_base``（即 ``domain.balances.net_worth_value``），取同一个当前中间价、
同一个符号约定。所以无论账户是资产还是负债、无论汇率怎么变，两者**增量恒等** ——
它们精确抵消，``profit`` 只反映真实的盈亏，不需要在这里判断 ``nature``。

累计口径与恒等式
----------------
``profit = V_end + withdrawn − contributed``（累计口径，从账本建立算起）。

它必须等于下面这条**恒等式**的右边，否则说明有一笔钱被分错类、或某个账户被漏算：

.. code-block:: text

    profit == realized + unrealized + income − expense − gl_fx

:func:`reconcile` 就是这条恒等式的实现，返回 ``{left, right, gap, balanced}``。
它**要像 ``oversoldQty`` 一样在界面上可见**，而不是只活在测试里 ——
一条只在测试里成立的不变式，第一次被违反时没人看得见。

关于不平衡：多币种现金与外币持仓会带来「**未实现**汇兑变动」，它不在上述五项里，
所以范围里有外币时 ``gap`` 会真实地非零（不是浮点尾差）。这不是 bug，
是这条路线的已知边界；恒等式的作用正是**把这件事显示出来**，而不是假装它是 0。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Sequence

from ....domain.balances import BUY, EXCHANGE, EXPENSE, INCOME, SELL, TRANSFER
from ....domain.money import from_minor

ZERO = Decimal("0")

#: 恒等式的判定容差（元）。金额走 ``Decimal`` 且 ``from_minor`` 已做过精度收敛，
#: 所以这里只需要挡住浮点尾差 —— 真错一笔是几百上千元，不会被这个阈值放过。
RECONCILE_TOLERANCE = Decimal("0.01")

#: 计入收益率口径的「外部现金流」交易类型。``buy`` / ``sell`` **刻意不在**其中
#: （它们是 ``S`` 与 ``H`` 之间的内部转换，见模块 docstring）。
EXTERNAL_FLOW_TYPES = frozenset({TRANSFER, EXCHANGE})

#: 期初建账带来的**外部注入**：``(归属日, 本位币金额)``。
#:
#: 金额**带符号且已折本位币** —— 正数是投入（资产账户的期初），负数等价于
#: 「负投入」。之所以让调用方折好再传，是为了与 ``v_end`` 的现金口径**同源**：
#: 两边都走 ``state.to_base`` ⇒ 增量恒等 ⇒ ``profit`` 里不会残留期初的痕迹。
#: 详见模块 docstring 的第三条警告。
OpeningFlow = tuple[dt.date, Decimal]

#: 收益率计算方法注册表。与 ``domain.cost_basis.METHODS`` 同构：
#: 新增一种方法只需写一个分支并登记，其余代码（设置下拉、序列化）不必改动。
RETURN_METHODS: dict[str, dict] = {
    "cumulative": {"lbl": "累计口径（净值法）", "desc": "总收益 ÷ 总投入，不考虑资金进出时点"},
    "xirr": {"lbl": "内部收益率（IRR）", "desc": "考虑资金进出时点的年化收益率"},
    "twr": {"lbl": "时间加权（TWR）", "desc": "Modified Dietz 近似，剔除大额出入金时点的影响"},
}

DEFAULT_RETURN_METHOD = "cumulative"


def normalize_return_method(value) -> str:
    """把任意输入收敛成合法方法名；不认识的一律回退默认值。"""
    name = str(value or "").strip().lower()
    return name if name in RETURN_METHODS else DEFAULT_RETURN_METHOD


def classify_flows(
    transactions,
    account_ids: frozenset[str] | set[str],
    holding_ids: frozenset[str] | set[str],
    *,
    openings: Sequence[OpeningFlow] = (),
) -> dict:
    """按上面的分类表，把流水分成「外部现金流 / 收益 / 费用 / 忽略」。

    :param account_ids: ``S`` —— 范围内的**资金账户叶子**。
    :param holding_ids: ``H`` —— 范围内的**持仓科目**。
        两个集合**必须分开传**，不能揉成一个 ``In``：买卖那两行判据要分别看
        「资金腿在不在 ``S``」和「持仓腿在不在 ``H``」，合并之后就分不出
        「范围内的钱买范围内的票」（内部转换，忽略）与
        「范围外的钱买范围内的票」（外部流入，计入投入）——
        后者漏掉会让收益率凭空变高（见模块 docstring 的第二条警告）。
    :param openings: 范围内资金账户的**期初余额**（已折本位币，见 :data:`OpeningFlow`）。
        它不是流水，但**是钱** —— 漏掉它会让 ``v_end`` 单方面多出一块、
        被 ``profit`` 读成收益（模块 docstring 的第三条警告）。
        这里**只加总额、不看日期**：累计口径不需要时点，需要时点的
        ``xirr`` / ``twr`` 走 :func:`build_cashflows`（那边带日期）。

    返回的四个数都是**本位币** ``Decimal``：用流水自身的 ``base_amount_minor``
    （原币已折过一次），**不再乘汇率** —— 再乘一遍就是把外币流水折两次。
    """
    #: 期初余额与「转入」在收益率口径里是同一件事：钱从投资口袋外面进来。
    contributed = sum((amount for _, amount in openings), ZERO)
    withdrawn = ZERO
    income = ZERO
    expense = ZERO
    in_ids = set(account_ids) | set(holding_ids)

    for tx in transactions:
        amount = from_minor(int(tx.base_amount_minor or 0))

        if tx.type in EXTERNAL_FLOW_TYPES:
            # 转账 / 兑币：两条腿都在 ``S`` 内 = 投资口袋内部搬移（券商之间转钱）；
            # 都在外 = 与投资无关。两者都**不计入**投入 / 取出。
            src_in = tx.account_id in account_ids
            dst_in = tx.to_account_id in account_ids
            if src_in == dst_in:
                continue
            if dst_in:
                contributed += amount
            else:
                withdrawn += amount
            continue

        if tx.type == BUY:
            # 买入的两条腿：``account_id`` = 资金腿，``to_account_id`` = 持仓腿
            # （``fund_account_id`` 对 buy 返回 ``account_id``）。
            if tx.account_id in account_ids:
                continue                      # 范围内的钱 → 范围内的持仓：内部转换
            if tx.to_account_id in holding_ids:
                # 范围外的钱 → 范围内的持仓：那笔钱真的进了投资组合 ⇒ **投入**。
                contributed += amount
            continue

        if tx.type == SELL:
            # 卖出反过来：``to_account_id`` = 资金腿，``account_id`` = 持仓腿。
            if tx.to_account_id in account_ids:
                continue                      # 范围内的持仓 → 范围内的现金：内部转换
            if tx.account_id in holding_ids:
                withdrawn += amount           # 卖到范围外 ⇒ **取出**
            continue

        if tx.type == INCOME and (tx.account_id in in_ids or tx.to_account_id in in_ids):
            # 分红 / 利息：算收益，**不算投入**（它不是用户新掏的钱）。
            income += amount
        elif tx.type == EXPENSE and (tx.account_id in in_ids or tx.to_account_id in in_ids):
            expense += amount

    return {
        "contributed": contributed,
        "withdrawn": withdrawn,
        "income": income,
        "expense": expense,
    }


def summarize_returns(
    *,
    contributed: Decimal,
    withdrawn: Decimal,
    v_end: Decimal,
    realized: Decimal,
    unrealized: Decimal,
    income: Decimal,
    expense: Decimal,
    gl_fx: Decimal,
    opening_contributed: Decimal = ZERO,
    return_method: str = "cumulative",
    cashflows: list[tuple[dt.date, Decimal]] | None = None,
    end_date: dt.date | None = None,
    series: list[dict] | None = None,
) -> dict:
    """收益率统计 —— 按设置中的 ``return_method`` 选择计算口径。

    :param v_end: 期末资产 = 范围内现金（折本位） + 范围内持仓市值。
    :param realized: 已实现损益（走 ``positions.realized_pnl``，不在这里重算）
    :param unrealized: 未实现损益（= 持仓市值 − 剩余成本）
    :param gl_fx: 范围内的**已实现**汇兑损益
    :param opening_contributed: ``contributed`` 里**来自账户期初余额**的那一部分
        （已含在 ``contributed`` 内，这里只为了让它在前端可见）。
        它不参与任何计算，纯粹是**披露** —— 用户设了 1 万初始余额，
        就该在「累计投入」旁边看到这 1 万是哪来的，而不是只看到一个总数。
    :param return_method: ``cumulative``（累计口径）/ ``xirr``（内部收益率）/
        ``twr``（时间加权 Modified Dietz 近似）
    :param cashflows: ``(日期, 金额)`` 序列（**不含期末**），`xirr` / `twr` 需要；
        投入为负、取出为正
    :param end_date: 统计截止日（缺省取现金流最后一天）
    :param series: 净值曲线的采样点（``[{date, value}, ...]``），透传前端渲染图表

    ``returnRate`` 在 ``contributed <= 0`` 时为 ``None`` —— 一分钱没投入时
    「收益率」没有定义，返回 0 会被读成「不赚不赔」。
    """
    profit = v_end + withdrawn - contributed

    method = normalize_return_method(return_method)

    if method == "xirr" and cashflows:
        rate = xirr(cashflows, v_end=v_end, end_date=end_date)
    elif method == "twr" and cashflows:
        rate = twr(cashflows, v_end=v_end, end_date=end_date)
    else:
        rate = (profit / contributed) if contributed > 0 else None

    right = realized + unrealized + income - expense - gl_fx
    gap = profit - right

    return {
        "contributed": contributed,
        #: ``contributed`` 里来自账户期初余额的部分。前端据此在「累计投入」
        #: 下面写一行「其中期初余额 X」——没有它，用户会以为那笔钱是自己转进来的。
        "openingContributed": opening_contributed,
        "withdrawn": withdrawn,
        "vEnd": v_end,
        "profit": profit,
        "returnRate": rate,
        "returnMethod": method,
        "series": series or [],
        **reconcile(profit, right, gap=gap),
    }


def reconcile(left: Decimal, right: Decimal, *, gap: Decimal | None = None) -> dict:
    """恒等式自校验：``left``（由现金流推出的收益）应当等于 ``right``（五项累加）。

    返回的 ``balanced`` 只是「差额小于 1 分钱」；真正该看的是 ``gap`` ——
    **界面要把 gap 显示出来**（即便 balanced 为真），因为多币种现金的
    未实现汇兑变动会让它稳定地非零，而那是真实信息不是噪声。
    """
    if gap is None:
        gap = left - right
    return {
        "reconcile": {
            "left": left,
            "right": right,
            "gap": gap,
            "balanced": abs(gap) <= RECONCILE_TOLERANCE,
        }
    }

# ------------------------------------------------------------------
# XIRR —— 资金加权收益率（考虑现金流时点）
# ------------------------------------------------------------------
def build_cashflows(
    transactions,
    account_ids: frozenset[str] | set[str],
    holding_ids: frozenset[str] | set[str],
    *,
    openings: Sequence[OpeningFlow] = (),
) -> list[tuple[dt.date, Decimal]]:
    """构建收益率的 ``(日期, 金额)`` 序列（**不含期末**）。

    约定：投入为负（钱从口袋出去）、取出为正（钱回到口袋）。

    与 :func:`classify_flows` 共用同一张资金流分类表，但逐笔保留日期
    （而不是只累加总额）。同一天多笔现金流按日期合并、金额累加。

    :param openings: 期初余额（带归属日）。**必须传**，否则 ``xirr`` / ``twr``
        会把期初本金当成「没有本金却凭空存在的期末资产」，算出一条毫无意义的曲线 ——
        与 ``cumulative`` 漏掉它是同一个错，只是换了个口径露出来。
        归属日的选取见 ``state._opening_flows``。
    """
    by_date: dict[dt.date, Decimal] = {}

    #: 期初余额：符号与流水相反（投入为**负**现金流）。放在遍历流水之前，
    #: 但日期由 ``openings`` 自己带 —— 它通常早于（或等于）账户的第一笔流水，
    #: 于是 ``xirr`` 的 ``t0`` 会锚在它上面，「本金从一开始就在」这件事才成立。
    for day, amount in openings:
        if amount == ZERO:
            continue
        by_date[day] = by_date.get(day, ZERO) - amount

    in_ids = set(account_ids) | set(holding_ids)

    for tx in transactions:
        amount = from_minor(int(tx.base_amount_minor or 0))
        if amount == ZERO:
            continue
        tx_date = tx.date
        if tx_date is None:
            continue

        signed: Decimal | None = None

        if tx.type in EXTERNAL_FLOW_TYPES:
            src_in = tx.account_id in account_ids
            dst_in = tx.to_account_id in account_ids
            if src_in == dst_in:
                continue
            signed = -amount if dst_in else amount

        elif tx.type == BUY:
            if tx.account_id in account_ids:
                continue
            if tx.to_account_id in holding_ids:
                signed = -amount

        elif tx.type == SELL:
            if tx.to_account_id in account_ids:
                continue
            if tx.account_id in holding_ids:
                signed = amount

        if signed is not None and signed != ZERO:
            by_date[tx_date] = by_date.get(tx_date, ZERO) + signed

    return sorted(by_date.items(), key=lambda x: x[0])


def xirr(
    cashflows: list[tuple[dt.date, Decimal]],
    *,
    v_end: Decimal = ZERO,
    end_date: dt.date | None = None,
) -> Decimal | None:
    """求解 XIRR（年化内部收益率）。

    :param cashflows: ``[(日期, 金额), ...]``，投入为负、取出为正（**不含期末**）。
    :param v_end: 期末资产（>0 且 ``end_date`` 给定时补在序列末尾，视为今天的正现金流）。
    :param end_date: 期末估值日；**必须给出**才能把 ``v_end`` 折现进 NPV ——
        否则期末会被塞在最后一条现金流当天，days=0 不折现，NPV 恒为正、求解必然发散。
    :return: 年化收益率（如 ``0.05`` = 5%），无解时 ``None``。

    算法：二分法。``r ∈ [-0.9999, 10]``，迭代 200 次足够收敛。
    无解条件：现金流全同号（全正或全负），NPV 不可能为零。
    """
    if len(cashflows) < 1:
        return None

    full = list(cashflows)
    if v_end > 0 and end_date is not None:
        full.append((end_date, v_end))

    if len(full) < 2:
        return None

    has_positive = any(amt > 0 for _, amt in full)
    has_negative = any(amt < 0 for _, amt in full)
    if not (has_positive and has_negative):
        return None

    #: 全部现金流落在**同一天** ⇒ 没有时间跨度，「年化」无从谈起。
    #: 二分法在这里不会发散，但会**收敛到一个假值**：所有 ``days`` 都是 0 时
    #: ``npv(r)`` 恒等于 0，第一次迭代就命中 ``abs(val) < 1e-6`` 并原样返回
    #: 区间中点 ``49.5``（= 4950%）。这比显示「—」糟糕得多 —— 那个数字会
    #: 像真实结果一样被信以为真。触发场景一点都不罕见：
    #: 今天建户、今天设期初余额、今天看收益率，就会出现「投入 1 万、年化 4950%」。
    if len({day for day, _ in full}) == 1:
        return None

    t0 = full[0][0]

    def npv(rate: Decimal) -> Decimal:
        total = ZERO
        for date, amount in full:
            days = (date - t0).days
            if days == 0:
                total += amount
            else:
                total += amount / ((Decimal(1) + rate) ** (Decimal(days) / Decimal(365)))
        return total

    r_lo = Decimal("-0.9999")
    r_hi = Decimal("100.0")

    for _ in range(200):
        r_mid = (r_lo + r_hi) / Decimal(2)
        val = npv(r_mid)
        if abs(val) < Decimal("0.000001"):
            return r_mid
        if val > 0:
            r_lo = r_mid
        else:
            r_hi = r_mid

    #: 迭代 200 次仍未收敛到 0 ⇒ NPV 在整个可行域内同号。可能是收益率超出
    #: 搜索区间（``[-0.9999, 100]``），也可能是「只投不取且亏损」这类数学上无解。
    #: 两者都返回 ``None`` —— 显示「—」比捏造一个边界值（-99.99% / 1000%）
    #: 诚实得多，那个数字会像「真实结果」一样被用户信以为真。
    r_guess = (r_lo + r_hi) / Decimal(2)
    if abs(npv(r_guess)) > Decimal("1"):
        return None
    return r_guess


def twr(
    cashflows: list[tuple[dt.date, Decimal]],
    *,
    v_end: Decimal,
    end_date: dt.date | None = None,
) -> Decimal | None:
    """时间加权收益率（Modified Dietz 近似）。

    :param cashflows: ``[(日期, 金额), ...]``，投入为负、取出为正（**不含期末**）。
    :param v_end: 期末资产。
    :param end_date: 截止日（缺省取现金流最后一天）。

    公式（投资视角现金流，投入为负 / 取出为正）：

    .. code-block:: text

        R = (V_end + Σc_i) / Σ(−w_i · c_i)        w_i = (end − t_i) / (end − t_0)

    分子 = 累计收益；分母 = 按「距期末天数占比」加权的净投入 ——
    早期投入权重高、近期投入权重低，从而剔除「恰好在上涨前补一笔大额」的时点扰动。
    这是严格 TWR 的务实近似：严格 TWR 需要每个现金流时点的组合市值快照，
    当前账本没有历史估值序列，Modified Dietz 只需要现金流日期与期末市值。
    """
    if not cashflows:
        return None
    end = end_date or cashflows[-1][0]
    t0 = cashflows[0][0]
    span = max((end - t0).days, 1)

    weighted = ZERO   # Σ(−w_i · c_i)：加权净投入（分母）
    net = ZERO        # Σ c_i：净取出（负 = 净投入）
    for date, amount in cashflows:
        if date >= end:
            continue
        w = Decimal((end - date).days) / Decimal(span)
        weighted += -w * amount
        net += amount

    if weighted <= 0:
        return None
    return (v_end + net) / weighted
