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

from ..domain.balances import account_value as _domain_account_value
from ..domain.balances import compute_balances_minor, compute_net_worth
from ..domain.catalog import SECURITY_KINDS
from ..repositories.repos import Repositories
from . import fx as fx_service
from . import journal as journal_service

#: 取不到价格 / 汇率时的兜底（1:1）。**对证券而言这就是「单价 1」**，
#: 1000 股会被算成 1000 元且不报错 —— 所以 :func:`unpriced_security_codes`
#: 必须把这种情况显式报出去。
DEFAULT_RATE_MICRO = 1_000_000


def security_codes(repos: Repositories) -> frozenset[str]:
    """**「哪些代码是证券」的唯一判定**：``kind`` 属于 ``SECURITY_KINDS``。

    这个判断在 Phase 1 落地时被抄了 7 处（``docs/instrument-model-status-and-remediation.md``
    G4），将来加一种标的类型（``bond`` / ``crypto``）要逐处补 —— 现在只改这里。
    """
    return frozenset(c.code for c in repos.currencies.list() if c.kind in SECURITY_KINDS)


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


def unpriced_security_codes(repos: Repositories) -> frozenset[str]:
    """**没有配置价格的证券标的**：既无 ``fx_rates`` 日价，创建时的 ``rate_micro`` 也仍是 1。

    这类标的会被静默按「单价 1」估值（1000 股 = 1000 元）。把它返回给接口是为了让
    这件事从「静默」变成「可见」，**而不是改变任何既有数值** ——
    改数值会让历史页面凭空变形，那是另一种静默算错。
    """
    today = dt.date.today()
    out: set[str] = set()
    for cur in repos.currencies.list():
        if cur.kind not in SECURITY_KINDS:
            continue
        if int(cur.rate_micro or DEFAULT_RATE_MICRO) != DEFAULT_RATE_MICRO:
            continue
        if repos.fx_rates.latest(cur.code, before=today) is None:
            out.add(cur.code)
    return frozenset(out)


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
    """
    accounts, balances = account_balances(repos, up_to=up_to)
    return accounts, balances, compute_net_worth(
        accounts, balances, fx_service.mid_rate_map(repos),
        security_codes=security_codes(repos),
    )
