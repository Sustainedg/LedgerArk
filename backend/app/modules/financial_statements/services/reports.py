# AI生成
"""财务报表的编排层：调现有出口取数，交给 domain 分组。

**不自己算余额、不自己算估值** —— 一律回 ``services/balances.py`` 取，
与仪表盘 / 试算平衡表 / 持仓页同一出口。抄一份必然和它们对不上。
"""
from __future__ import annotations

import datetime as dt

from ....repositories.repos import Repositories
from ....services import balances as balances_service
from ..domain.statements import build_balance_sheet, build_cash_flow_statement, build_income_statement


def balance_sheet(
    repos: Repositories,
    *,
    as_of: dt.date | None = None,
    standard: str = "general",
) -> dict:
    """资产负债表。

    :param as_of: 截至日期（含）；``None`` 表示全部（当前时点）
    :param standard: 会计准则（``general`` / ``small_business`` / ``non_profit``）
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    accounts, balances = balances_service.account_balances(
        repos, up_to=as_of, accounts=accounts, transactions=txs,
    )
    rates = balances_service.valuation_price_map(
        repos, accounts=accounts, transactions=txs,
    )
    codes = balances_service.security_codes(repos)

    sheet = build_balance_sheet(
        accounts, balances, rates, security_codes=codes, standard=standard,
    )
    sheet["asOf"] = as_of
    sheet["standard"] = standard
    return sheet


def income_statement(
    repos: Repositories,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    standard: str = "general",
) -> dict:
    """利润表。

    :param date_from: 期初（不含）；``None`` 表示从建账起
    :param date_to: 期末（含）；``None`` 表示至今
    :param standard: 会计准则

    本期发生额 = 期末余额 − 期初余额。
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()

    # 期末余额
    _, end_balances = balances_service.account_balances(
        repos, up_to=date_to, accounts=accounts, transactions=txs,
    )

    # 期初余额 = 截至期初前一天
    prev_balances = None
    if date_from is not None:
        prev_date = date_from - dt.timedelta(days=1)
        _, prev_balances = balances_service.account_balances(
            repos, up_to=prev_date, accounts=accounts, transactions=txs,
        )

    stmt = build_income_statement(
        accounts, end_balances, prev_balances_minor=prev_balances,
        standard=standard,
    )
    stmt["from"] = date_from
    stmt["to"] = date_to
    stmt["standard"] = standard
    return stmt


def cash_flow_statement(
    repos: Repositories,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    standard: str = "general",
) -> dict:
    """现金流量表（直接法）。

    :param date_from: 期初（不含）；``None`` 表示从建账起
    :param date_to: 期末（含）；``None`` 表示至今
    :param standard: 会计准则

    逐笔流水按类型与涉及科目归入经营活动 / 投资活动 / 筹资活动三大类，
    每类分流入与流出。
    """
    accounts = repos.accounts.list()
    txs = repos.transactions.list()

    # 按日期过滤
    if date_from is not None:
        txs = [t for t in txs if t.date >= date_from]
    if date_to is not None:
        txs = [t for t in txs if t.date <= date_to]

    stmt = build_cash_flow_statement(txs, accounts, standard=standard)
    stmt["from"] = date_from
    stmt["to"] = date_to
    stmt["standard"] = standard
    return stmt
