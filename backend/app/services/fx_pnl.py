# AI生成
"""已实现汇兑损益的读取口径（项目里第一处真正读 ``journal_lines`` 的代码）。

口径
----
* 数据源：``journal_lines`` 里 ``gl_fx`` 科目的分录行，**且该行所属交易必须是兑币
  （``exchange``）**。分录行的 ``base_amount_minor`` 带符号（借正贷负）：
  **借方 = 汇兑损失，贷方 = 汇兑收益**。
* **必须排除月末结转凭证**（``source_type="closing"``）：那张凭证会把 gl_fx 的余额
  冲成 0，混进来只会让已结账月份的汇兑损益显示为 0。见 :func:`_fx_lines`。
* ``gl_fx`` 的语义是**排他的**：已实现投资损益走 ``inc_invest``「理财收益」，
  买卖差额不再借道这里。本模块因此只需要认「兑币」这一种来源，
  合计与逐笔明细天然相等。
* 只含**已实现**部分 —— 兑币时结转产生的损益。外币持仓按中间价重估的未实现浮盈亏
  不计入（它体现在净资产里，不体现在收支里）。
* 与 ``balances.compute_net_worth`` 严格自洽：一次换汇对净资产的贡献恒等于这笔损益，
  所以 ``Δ净资产 = 收入 − 支出 + 汇兑损益`` 成立。统计把汇兑损益并入收支后，
  「账面」与「净资产」才对得上 —— 这是本模块存在的理由。

对外符号约定
------------
``gain`` / ``loss`` 一律返回**正数金额**；逐笔的 ``fxAmount`` 与预览的 ``fxGain``
一律 **正 = 收益、负 = 损失**，与净资产变动同向。分录行是相反的借贷符号，
翻转集中在本模块内完成，不要泄漏给上层。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ..domain.balances import EXCHANGE
from ..domain.catalog import resolve_scoped_id
from ..domain.double_entry import CLOSING, GL_FX
from ..domain.money import from_micro, from_minor
from ..repositories.repos import Repositories

ZERO = Decimal("0")


def _fx_lines(
    repos: Repositories,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
) -> list[tuple[dt.date, str | None, int]]:
    """区间内的 gl_fx 分录行，**只保留源交易是兑币（exchange）的那些**。

    两道防线，缺一不可：

    1. **排除月末结转凭证**（``source_type="closing"``）。它借记 / 贷记 gl_fx 把余额
       冲成 0；按科目区间取数时若不排除，已结账月份的汇兑损益会「原始行 + 对冲行 = 0」，
       页面上表现为结账后汇兑损益凭空消失。
    2. **只认源交易类型为 ``exchange`` 的行**。``gl_fx`` 的语义被严格锁死为
       「交易日中间价点差」，任何别的来源都不该混进来 —— 历史上买卖差额曾借道这里，
       结果是「汇兑页合计 ≠ 逐笔明细之和」（合计把买卖差额算进去、明细只列兑币）。
       按来源过滤之后，两者相等成了**结构性保证**而不是巧合。

    第 2 条同时还让 :func:`totals` / :func:`by_source` / :func:`detail` 三处
    共用同一套判据（此前是「全取 / 不筛 / 筛 exchange」三种写法）。
    """
    # 🚨 必须解析成库里**真实存在**的 gl_fx：老账本的骨架后缀是历史 ``__u_<uid>``，
    # 拿纯推导的 ``gl_fx__l_<账本>`` 去按科目取行**永远查不到** ⇒ 汇兑损益页恒显示 0。
    # 这是**读**路径，不会报错，只会静默给出一个错的数（与写路径的外键 500 同源）。
    gl_fx = resolve_scoped_id(
        GL_FX, {a.id for a in repos.accounts.list()}, repos.scope_token
    )
    rows = repos.journal.lines_by_account(
        gl_fx, date_from=date_from, date_to=date_to, exclude_source_type=CLOSING
    )
    exchange_ids = {t.id for t in repos.transactions.list() if t.type == EXCHANGE}
    return [row for row in rows if row[1] in exchange_ids]


def totals(
    repos: Repositories,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
) -> dict:
    """区间内的已实现汇兑损益：``gain`` / ``loss`` 均为正数，``net`` 正为净收益。"""
    rows = _fx_lines(repos, date_from=date_from, date_to=date_to)
    # 借方（正）= 损失，贷方（负）= 收益；对外一律返回正数金额
    gain = sum((-int(value) for _, _, value in rows if value < 0), 0)
    loss = sum((int(value) for _, _, value in rows if value > 0), 0)
    return {
        "gain": from_minor(gain),
        "loss": from_minor(loss),
        "net": from_minor(gain - loss),
        "count": len(rows),
    }


def by_source(
    repos: Repositories,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
) -> dict[str, Decimal]:
    """交易 id -> 该笔的汇兑损益（正为收益、负为损失）。"""
    rows = _fx_lines(repos, date_from=date_from, date_to=date_to)
    return {source_id: from_minor(-int(value)) for _, source_id, value in rows if source_id}


def for_transactions(repos: Repositories, transactions) -> tuple[Decimal, Decimal]:
    """给定一批交易，返回其 ``(汇兑收益, 汇兑损失)``，均为正数。

    供流水页的筛选汇总用 —— 那里拿到的是筛后的交易集合，不该再按日期区间重算。
    """
    amounts = by_source(repos)
    gain = ZERO
    loss = ZERO
    for tx in transactions:
        if tx.type != EXCHANGE:
            continue
        value = amounts.get(tx.id)
        if value is None:
            continue
        if value > 0:
            gain += value
        else:
            loss += -value
    return gain, loss


def detail(
    repos: Repositories,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
) -> list[dict]:
    """逐笔列示兑币产生的已实现汇兑损益，按日期倒序。"""
    amounts = by_source(repos)
    accounts = {a.id: a for a in repos.accounts.list()}

    rows: list[dict] = []
    for tx in repos.transactions.list():
        if tx.type != EXCHANGE or tx.id not in amounts:
            continue
        if date_from is not None and tx.date < date_from:
            continue
        if date_to is not None and tx.date > date_to:
            continue
        from_acc = accounts.get(tx.account_id)
        to_acc = accounts.get(tx.to_account_id)
        rows.append({
            "transactionId": tx.id,
            "date": tx.date,
            "fromAccountId": tx.account_id,
            "fromAccountName": from_acc.name if from_acc else "",
            "fromCurrency": tx.currency,
            "amount": from_minor(tx.amount_minor),
            "toAccountId": tx.to_account_id,
            "toAccountName": to_acc.name if to_acc else "",
            "toCurrency": to_acc.currency if to_acc else "",
            "toAmount": from_minor(tx.to_amount_minor),
            "rate": from_micro(tx.rate_micro),
            "baseAmount": from_minor(tx.base_amount_minor),
            "fxAmount": amounts[tx.id],
            "note": tx.note,
        })

    rows.sort(key=lambda row: (row["date"], row["transactionId"]), reverse=True)
    return rows
