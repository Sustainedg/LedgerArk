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

from decimal import Decimal

from ....domain.balances import BUY, EXCHANGE, EXPENSE, INCOME, SELL, TRANSFER
from ....domain.money import from_minor

ZERO = Decimal("0")

#: 恒等式的判定容差（元）。金额走 ``Decimal`` 且 ``from_minor`` 已做过精度收敛，
#: 所以这里只需要挡住浮点尾差 —— 真错一笔是几百上千元，不会被这个阈值放过。
RECONCILE_TOLERANCE = Decimal("0.01")

#: 计入收益率口径的「外部现金流」交易类型。``buy`` / ``sell`` **刻意不在**其中
#: （它们是 ``S`` 与 ``H`` 之间的内部转换，见模块 docstring）。
EXTERNAL_FLOW_TYPES = frozenset({TRANSFER, EXCHANGE})


def classify_flows(
    transactions,
    account_ids: frozenset[str] | set[str],
    holding_ids: frozenset[str] | set[str],
) -> dict:
    """按上面的分类表，把流水分成「外部现金流 / 收益 / 费用 / 忽略」。

    :param account_ids: ``S`` —— 范围内的**资金账户叶子**。
    :param holding_ids: ``H`` —— 范围内的**持仓科目**。
        两个集合**必须分开传**，不能揉成一个 ``In``：买卖那两行判据要分别看
        「资金腿在不在 ``S``」和「持仓腿在不在 ``H``」，合并之后就分不出
        「范围内的钱买范围内的票」（内部转换，忽略）与
        「范围外的钱买范围内的票」（外部流入，计入投入）——
        后者漏掉会让收益率凭空变高（见模块 docstring 的第二条警告）。

    返回的四个数都是**本位币** ``Decimal``：用流水自身的 ``base_amount_minor``
    （原币已折过一次），**不再乘汇率** —— 再乘一遍就是把外币流水折两次。
    """
    contributed = ZERO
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
) -> dict:
    """累计口径的收益率 + 恒等式自校验。

    :param v_end: 期末资产 = 范围内现金（折本位） + 范围内持仓市值。
        必须走 ``balances.account_value`` 这个唯一出口 —— 自己拿「数量 × 单价」
        再折一次汇率，会把 700 乘成 2450（证券单价**隐含以本位币计价**）。
    :param realized: 已实现损益（走 ``positions.realized_pnl``，不在这里重算）
    :param unrealized: 未实现损益（= 持仓市值 − 剩余成本）
    :param gl_fx: 范围内的**已实现**汇兑损益

    ``returnRate`` 在 ``contributed <= 0`` 时为 ``None`` —— 一分钱没投入时
    「收益率」没有定义，返回 0 会被读成「不赚不赔」。
    """
    profit = v_end + withdrawn - contributed
    #: ``contributed > 0`` 才有分母。注意分母是**净投入**（转入 − 转出取绝对值
    #: 会掩盖「先取出再投入」的时序，那是 Phase 2 的 XIRR 要解决的问题）。
    rate = (profit / contributed) if contributed > 0 else None

    right = realized + unrealized + income - expense - gl_fx
    gap = profit - right

    return {
        "contributed": contributed,
        "withdrawn": withdrawn,
        "vEnd": v_end,
        "profit": profit,
        "returnRate": rate,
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
