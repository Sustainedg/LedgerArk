"""账户余额与净资产的**唯一出口**。

为什么要有这一层
----------------
「算一次账户余额」这件事，曾经在四个模块里被写了八遍
（``state`` / ``ledger`` / ``closing`` / ``routers.accounts``），
而且对**系统科目**的处理出现过三种写法：

* 无条件用分录余额覆盖；
* 交易法算出来是 0 才回退到分录；
* 只有 ``is_system`` 为真时才补分录。

系统科目（收入汇总 / 费用汇总 / 汇兑损益 / 期初权益）在任何一笔交易里
都不是账户方，交易法算出来恒为 0，只能由分录反推 —— 所以三种写法
在今天恰好等价，但只要将来改动其中一两处，就会静默算错。

这里把它收口成一个实现，其余地方一律调用：

* :func:`account_balances` —— 全部账户 + 余额（真实账户交易法 + 系统科目分录法）
* :func:`balance_of`       —— 单个账户
* :func:`net_worth`        —— 净资产（跳过系统科目，见 ``domain.balances``）

「统一标的」之后又多了一件事，同样只能有一个出口：

* :func:`security_codes`           —— **哪些代码是证券**（判定）
* :func:`account_value` / :func:`account_values`
                                   —— 余额 → **账户自身口径**金额（证券按「数量 × 单价」、
                                      货币按原币；**不折汇率**）
* :func:`unpriced_security_codes`   —— 哪些证券还没配价（**不再静默按 1 估值**）
* :func:`exclude_holdings`          —— 从「用户账户」口径里剔掉**标的持仓科目**

⚠️ 「账户展示口径」（原币）与「净资产口径」（本位币）是两件事，别混：
前者由上面的 ``account_value`` 提供，后者在 ``domain.balances.net_worth_value`` 里
额外折算货币腿 —— 合并成一个函数会让「换汇转出 100 USD」在账户页显示成减少 718。
判定的权威实现在 ``domain.balances``；本模块是它的服务层包装，
供 ``state`` / ``routers`` 这类拿得到 ``repos`` 的地方调用。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Collection, Iterable, Mapping

from ..domain import cost_basis
from ..domain.balances import account_value as _domain_account_value
from ..domain.balances import compute_balances_minor, compute_net_worth
from ..domain.balances import is_holding_account
from ..domain.cycles import month_key, month_label, shift_month
from ..repositories.repos import Repositories
from . import fx as fx_service
from . import journal as journal_service

#: 取不到价格 / 汇率时的**最后**兜底（1:1）。对证券而言这是「单价 1」，但走到
#: 这一步之前会先试 :func:`cost_price_map` 的**持仓成本价**，因此它实际只在
#: 「标的没配价且没有持仓成本」时才生效。
DEFAULT_RATE_MICRO = 1_000_000


def security_kinds(repos: Repositories) -> frozenset[str]:
    """**「哪些类型算可交易标的」的唯一判定**：``instrument_kinds`` 表里的全部代码。

    取代了写死的 ``SECURITY_KINDS`` frozenset —— 类型现在可以在设置页增删改，
    写死的集合会让「用户新建的类型」不被当成标的（余额按金额算而不是数量 × 单价、
    持仓科目不被排除出账户页），**而且不报错**。
    """
    return frozenset(k.code for k in repos.instrument_kinds.list())


def security_codes(repos: Repositories) -> frozenset[str]:
    """**「哪些代码是证券」的唯一判定**：``kind`` 属于 :func:`security_kinds`。

    这个判断在 Phase 1 落地时被抄了 7 处（``docs/说明文档/业务模型/标的与持仓模型.md``
    G4），将来加一种标的类型（``bond`` / ``crypto``）要逐处补 —— 现在只改这里。
    """
    kinds = security_kinds(repos)
    return frozenset(c.code for c in repos.currencies.list() if c.kind in kinds)


def account_value(
    account,
    balance_minor: int,
    rates: Mapping[str, int],
    codes: Collection[str],
) -> Decimal:
    """单个账户余额 → **账户自身口径**的展示金额（**唯一出口**的服务层包装）。

    证券 = 数量 × 单价；货币 = 原币金额（**不折汇率**）。要本位币口径走
    ``domain.balances.net_worth_value``（净资产那条路，由 ``net_worth_detail`` 内部调用）。
    """
    return _domain_account_value(
        account.currency, balance_minor,
        rates.get(account.currency, DEFAULT_RATE_MICRO), codes,
    )


def account_values(
    accounts: Iterable,
    balances_minor: Mapping[str, int],
    rates: Mapping[str, int],
    codes: Collection[str],
) -> dict[str, Decimal]:
    """:func:`account_value` 的批量版本 —— 一次把整页账户的余额折算出来。

    返回**全量账户**（含收支科目与系统科目）的折算值，键为账户 id。
    """
    return {
        a.id: account_value(a, balances_minor.get(a.id, 0), rates, codes)
        for a in accounts
    }


def exclude_holdings(accounts: Iterable) -> list:
    """剔除**标的持仓科目**（``meta_data.holding``），得到「用户账户」口径。

    用在账户页 / 账户下拉 / 侧栏计数 / 统计结构图这些**只该看见用户自己账户**的地方。
    **不要**用在净资产与试算平衡上 —— 那两个口径必须算上持仓科目，
    否则「买入一手股票」会让净资产凭空少一块（而且不报错）。

    判定收在 ``domain.balances.is_holding_account``，本函数只是服务层包装，
    免得每处都写一遍 ``(a.meta_data or {}).get("holding")``。
    """
    return [a for a in accounts if not is_holding_account(a)]


# ------------------------------------------------------------------
# 估值单价（**唯一出口**）
# ------------------------------------------------------------------
def cost_method(repos: Repositories) -> str:
    """当前生效的持仓成本结转方法（设置项 ``cost_method``，默认移动加权平均）。

    定义在这里而不是 ``services.positions``：估值（本模块）与持仓读模型都要用它，
    放在下游会绕成循环 import。``positions.cost_method`` 保留为转发别名。
    """
    return cost_basis.normalize_method(
        getattr(repos.settings.get_singleton(), "cost_method", None)
    )


def _price_missing(repos: Repositories, cur, today: dt.date) -> bool:
    """该标的是否**一点价格都没有**：``fx_rates`` 无日价，建档价也仍是兜底 1。

    这是「未配价」的唯一判据，:func:`unpriced_security_codes` 与
    :func:`valuation_price_map` 必须同源 —— 两处各写一遍，迟早一边改一边忘。
    """
    if int(cur.rate_micro or DEFAULT_RATE_MICRO) != DEFAULT_RATE_MICRO:
        return False
    return repos.fx_rates.latest(cur.code, before=today) is None


def cost_price_map(
    repos: Repositories,
    *,
    accounts: list | None = None,
    transactions: Iterable | None = None,
) -> dict[str, int]:
    """标的代码 -> **持仓成本均价**（micro）。只含「有持仓且成本大于 0」的标的。

    成本账本的键是**持仓科目的 id**（买卖的那条腿落在科目上），所以这里要拿账户
    列表把 id 翻译回标的代码。数量与成本都取自 ``domain.cost_basis``，
    与持仓页「持仓均价」一栏是同一个数 —— 不允许第二套算法。
    """
    accounts = accounts if accounts is not None else repos.accounts.list()
    txs = transactions if transactions is not None else repos.transactions.list()
    book = cost_basis.positions(txs, method=cost_method(repos))
    out: dict[str, int] = {}
    for acc in accounts:
        if not is_holding_account(acc):
            continue
        held = book.get(acc.id)
        if not held:
            continue
        price = cost_basis.avg_cost_price_micro(
            int(held.get("costMinor", 0)), int(held.get("qtyMinor", 0)),
        )
        if price > 0:
            out[acc.currency] = price
    return out


def valuation_price_map(
    repos: Repositories,
    *,
    accounts: list | None = None,
    transactions: Iterable | None = None,
) -> dict[str, int]:
    """**估值单价的唯一出口**：标的代码 -> 用于估值 / 折算的单价（micro）。

    取价链自上而下，第一个有值的胜出：

    =====  =========================================  ==============================
    顺序    来源                                        说明
    =====  =========================================  ==============================
    1      ``fx_rates`` 该标的最近一条日价              用户填的「行情」，最权威
    2      ``currencies.rate_micro``                    建档时的价 / 汇率
    3      **持仓成本均价**（:func:`cost_price_map`）    **仅证券**，见下
    4      ``DEFAULT_RATE_MICRO``（1e6 = 1:1）          货币 1:1；无持仓的证券单价 1
    =====  =========================================  ==============================

    第 3 步就是「**数据库里没有价格，市场价默认就是成本价**」。缺了它，一只从没配过价
    的股票会被按「单价 1」估值 —— 1000 股算成 1000 元、净资产凭空少一大块，而且不报错。

    第 3 步**只对证券生效**：货币本身就是价（1 USD = 7.18 CNY 里的 7.18 就是它的
    「成本」），对 CNY / USD 谈「持仓成本均价」没有意义。

    所有「余额 → 金额」的展示路径都必须走这里，别再各自调 ``fx.mid_rate_map`` ——
    抄成两套取价链，必然出现「账户页 1500、净资产 800」这种对不上的账。
    """
    base = fx_service.mid_rate_map(repos)
    today = dt.date.today()
    kinds = security_kinds(repos)
    missing = {
        c.code for c in repos.currencies.list()
        if c.kind in kinds and _price_missing(repos, c, today)
    }
    if not missing:
        return base
    for code, price in cost_price_map(
        repos, accounts=accounts, transactions=transactions
    ).items():
        if code in missing:
            base[code] = price
    return base


def unpriced_security_codes(repos: Repositories) -> frozenset[str]:
    """**没有手工配过价的证券标的**：既无 ``fx_rates`` 日价，建档价也仍是兜底 1。

    注意语义：这些标的**不再是「按单价 1 估值」**，而是由
    :func:`valuation_price_map` 取**持仓成本均价**兜底 —— 未实现损益为 0。
    返回给接口仍然必要：界面上要标一句「按成本价估值」，
    用户才知道该去「设置 · 币种与汇率」补一个真实行情。
    """
    today = dt.date.today()
    kinds = security_kinds(repos)
    return frozenset(
        c.code for c in repos.currencies.list()
        if c.kind in kinds and _price_missing(repos, c, today)
    )


def account_balances(
    repos: Repositories,
    *,
    up_to: dt.date | None = None,
    accounts: list | None = None,
    transactions: Iterable | None = None,
) -> tuple[list, dict[str, int]]:
    """全部账户 + 余额（最小单位）。

    真实账户走交易法（``compute_balances_minor``）；**系统科目一律由分录反推**
    并覆盖交易法的结果 —— 交易法对它们恒为 0。

    :param up_to: 只统计该日期（含）之前的流水；``None`` 表示全部
    :param accounts: 已加载的账户列表（省一次查询；``None`` 时自行读取）
    :param transactions: 已加载的流水（仅影响真实账户；``None`` 时自行读取）
    """
    accounts = accounts if accounts is not None else repos.accounts.list()
    txs = transactions if transactions is not None else repos.transactions.list()
    balances = compute_balances_minor(accounts, txs, up_to=up_to)
    balances.update(journal_service.nontransaction_balances_minor(repos, as_of=up_to))
    return accounts, balances


def balance_of(
    repos: Repositories,
    account_id: str,
    *,
    up_to: dt.date | None = None,
    transactions: Iterable | None = None,
) -> int:
    """单个账户余额（最小单位）。"""
    _, balances = account_balances(repos, up_to=up_to, transactions=transactions)
    return balances.get(account_id, 0)


def net_worth(
    repos: Repositories,
    *,
    up_to: dt.date | None = None,
) -> dict[str, Decimal]:
    """按当前中间价折算的资产 / 负债 / 净资产。"""
    return net_worth_detail(repos, up_to=up_to)[2]


def net_worth_detail(
    repos: Repositories,
    *,
    up_to: dt.date | None = None,
) -> tuple[list, dict[str, int], dict[str, Decimal]]:
    """``(accounts, balances, 净资产三件套)`` —— 给既要总额又要逐账户明细的接口。

    系统科目不进净资产：它们的余额已隐含在真实账户里，再计一次就是重复计算
    （详见 ``domain.balances.compute_net_worth``）。

    账户与流水只读一次，同时喂给「算余额」与「算估值单价」——
    后者要用流水回放成本价（无行情时的兜底），各自再查一遍等于把同一份数据
    读两次，还会在并发写入下读到两个版本。
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    accounts, balances = account_balances(
        repos, up_to=up_to, accounts=accounts, transactions=txs
    )
    return accounts, balances, compute_net_worth(
        accounts, balances,
        valuation_price_map(repos, accounts=accounts, transactions=txs),
        security_codes=security_codes(repos),
    )


def net_worth_series(
    repos: Repositories,
    *,
    months: int = 6,
    ref_date: dt.date | None = None,
) -> list[dict]:
    """逐月净资产（**存量**，本位币）—— :func:`net_worth` 的时间序列版本。

    每个月按 ``up_to = 月末`` 重算一次余额；账户、流水、取价**只读一次**，
    净值走**同一个** ``compute_net_worth``、取价走**同一份** ``valuation_price_map``
    ⇒「序列最后一格」与仪表盘上的当前净值**必然相等**
    （``up_to`` 取本月末 = 未来日期，等价于全量）。

    ⚠️ **口径**：所有月份都用**当前**取价（与仪表盘一致），不是各月历史市价 ——
    本项目没有历史行情回放能力（``fx_rates`` 只有汇率日表），
    硬造一套「按当时价重估」的口径，只会让这条曲线和页面上其它数字对不上。

    为什么要有这个出口：AI 面板原先用个人模块的「月度收支趋势」顶替净资产趋势，
    取的是 ``income - expense``（**流量**）当净资产（**存量**），
    量级差一个数量级且不报错。存量序列只能由余额表反推，不能由流量累加。
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    rates = valuation_price_map(repos, accounts=accounts, transactions=txs)
    codes = security_codes(repos)

    ref = ref_date or dt.date.today()
    series: list[dict] = []
    for offset in range(months - 1, -1, -1):
        anchor = shift_month(ref, -offset)
        #: ``shift_month`` 把日号归一到 1，再跳到下个月 1 号减一天 = 本月末
        month_end = shift_month(anchor, 1) - dt.timedelta(days=1)
        _, balances = account_balances(
            repos, up_to=month_end, accounts=accounts, transactions=txs
        )
        worth = compute_net_worth(accounts, balances, rates, security_codes=codes)
        series.append({
            "ym": month_key(anchor),
            "label": month_label(anchor),
            "net": float(worth["net"]),
            "assets": float(worth["assets"]),
            "liab": float(worth["liab"]),
        })
    return series
