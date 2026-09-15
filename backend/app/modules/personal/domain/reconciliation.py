"""账单周期对账：把「某账户在一个账单周期里发生了什么」收成一份可核对的清单。

纯函数，零 IO。单开一个模块而不塞进 ``cycles.py``：那边只管**日期区间**怎么算，
这里管**区间里的账该怎么读**。

三条口径，改之前先想清楚：

1. **只算收入与支出，不算转账与换币。** 转账 / 换币是账户之间的搬运，
   不是账单上的收支；把它们计进「总收入 / 总支出」，期末余额就与账单对不上。
   与 ``domain/analytics.summarize(exclude_transfer=True)`` 同一口径。
2. **金额只取该账户自己那条腿、用账户币种。** 换币的转入方是另一个币种，
   先折成本位币再相加会得到一个银行账单上根本不存在的数 —— 对账是逐笔对，
   币种必须与账单一致。所以这里**不需要** ``rate_micro``。
3. **余额方向沿用 ``balances.compute_balances_minor``。** 负债账户的
   「期末余额」是欠款额（正数），不要在这里再翻一次符号，否则就与账户卡片上
   那个数不一致了。

对账的**核对结果**（哪几笔已勾选）不在这里 —— 它落在
``transactions.reconciled_at`` 上，由 ``services/ledger.complete_reconciliation`` 写。
"""
from __future__ import annotations

import datetime as dt
from typing import Iterable, Sequence

from ....domain.balances import BUY, EXCHANGE, EXPENSE, INCOME, SELL, TRANSFER


def touches_account(tx, account_id: str) -> bool:
    """这笔流水是否「经过」该账户（转账 / 换币的任一条腿都算）。"""
    return tx.account_id == account_id or tx.to_account_id == account_id


def cycle_rows(account, transactions: Iterable, start: dt.date, end: dt.date) -> list:
    """某账户在 ``[start, end]`` 内发生的流水，按日期倒序（同日按 id 倒序）。

    倒序与流水页一致：最新的一笔在最上面，对账时先看最近的。
    """
    rows = [
        tx for tx in transactions
        if start <= tx.date <= end and touches_account(tx, account.id)
    ]
    rows.sort(key=lambda t: (t.date, t.id), reverse=True)
    return rows


def cycle_flows(account, rows: Sequence) -> dict:
    """对 ``cycle_rows()`` 的结果做收支汇总（账户币种，最小单位整数）。

    ``transfer_net_minor`` 是转账 / 换币对该账户余额的净影响，单独给出：
    它让「期初 + 收入 − 支出 + 转账净额 = 期末」这条等式在界面上可自证，
    而不用把转账塞进收入或支出里。
    """
    income = expense = 0
    income_count = expense_count = 0
    transfer_net = 0

    for tx in rows:
        amount = int(tx.amount_minor or 0)
        if tx.type == INCOME:
            income += amount
            income_count += 1
        elif tx.type == EXPENSE:
            expense += amount
            expense_count += 1
        elif tx.type in (TRANSFER, EXCHANGE):
            if tx.account_id == account.id:
                transfer_net -= amount          # 转出方：钱离开本账户
            else:
                # 转入方金额：转账即同币种金额；换币是「转入币种」金额，缺失时回退
                transfer_net += int(tx.to_amount_minor or 0) or amount
        elif tx.type in (BUY, SELL):
            # 买入/卖出对资金账户的影响等同于转账：资金离开或进入
            if tx.account_id == account.id:
                # buy: 资金账户是转出方（钱离开）；sell: 证券账户是转出方（不影响资金账户余额）
                if tx.type == BUY:
                    transfer_net -= amount
            else:
                # buy: 证券账户是转入方（不影响资金账户余额）；sell: 资金账户是转入方（钱进入）
                if tx.type == SELL:
                    transfer_net += amount

    return {
        "count": len(rows),
        "income_minor": income,
        "expense_minor": expense,
        "net_minor": income - expense,
        "income_count": income_count,
        "expense_count": expense_count,
        "transfer_net_minor": transfer_net,
    }