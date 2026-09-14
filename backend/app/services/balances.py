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
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Iterable

from ..domain.balances import compute_balances_minor, compute_net_worth
from ..domain.catalog import SECURITY_KINDS
from ..repositories.repos import Repositories
from . import fx as fx_service
from . import journal as journal_service


def _security_codes(repos: Repositories) -> frozenset[str]:
    """证券标的代码集合（kind 非 currency），供净资产估值区分「金额 / 数量」腿。"""
    return frozenset(c.code for c in repos.currencies.list() if c.kind in SECURITY_KINDS)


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
        security_codes=_security_codes(repos),
    )
