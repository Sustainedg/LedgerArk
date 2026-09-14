"""余额与净资产计算（后端唯一的权威实现）。

原实现散落在前端 ``app.js`` 的 ``accBalance`` / ``netWorth`` 里，且存在
「调用名 ``accountBalance`` 与定义名 ``accBalance`` 不一致」的真实缺陷；
迁移到后端后统一为这里的实现，前端只消费结果。

符号约定（与原前端保持一致）
--------------------------
* 资产类账户：``支出`` 减少余额、``收入`` 增加余额、``转出`` 减少余额、``转入`` 增加余额
* 负债类账户：乘数取 ``-1``，即 ``支出`` 增加欠款、``还款（转出）`` 减少欠款
  账户的 ``initial_balance`` 对负债类即「初始欠款」。

换汇（``exchange``）的特别之处
----------------------------
兑币的两条腿发生在**不同币种**的账户上，因此转入方不能用 ``amount_minor``
（那是转出币种金额），必须用 ``to_amount_minor``（转入币种金额）。两者缺一即回退，
以保证历史数据（``to_amount_minor`` 为 0 的旧记录）行为不变。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable, Mapping, Sequence

from .catalog import LIABILITY_TYPES
from .money import convert, from_minor

#: 交易类型常量
EXPENSE = "expense"
INCOME = "income"
TRANSFER = "transfer"
EXCHANGE = "exchange"


def is_liability(account_type: str | None) -> bool:
    return (account_type or "") in LIABILITY_TYPES


def account_sign(account_type: str | None) -> int:
    """负债类账户取 -1，资产类取 1。"""
    return -1 if is_liability(account_type) else 1


# ------------------------------------------------------------------
# 单次遍历算出全部账户余额
# ------------------------------------------------------------------
def compute_balances_minor(
    accounts: Sequence,
    transactions: Iterable,
    *,
    up_to=None,
) -> dict[str, int]:
    """一次遍历算出所有账户余额（最小单位整数），避免 N+1 查询。

    :param up_to: 只统计该日期（含）之前的流水；``None`` 表示全部
    """
    balances: dict[str, int] = {
        a.id: int(a.initial_balance_minor or 0) for a in accounts
    }
    signs: dict[str, int] = {a.id: account_sign(a.type) for a in accounts}

    for tx in transactions:
        if up_to is not None and tx.date > up_to:
            continue
        amount = int(tx.amount_minor or 0)
        tx_type = tx.type
        # 换汇的转入金额独立记录，即使本币种金额为 0 也需要处理
        if not amount and tx_type != EXCHANGE:
            continue

        src = tx.account_id
        if src in balances:
            sign = signs[src]
            if tx_type == EXPENSE:
                balances[src] -= sign * amount
            elif tx_type == INCOME:
                balances[src] += sign * amount
            elif tx_type in (TRANSFER, EXCHANGE):
                # 转出方：转账 / 换汇都让钱离开账户
                balances[src] -= sign * amount

        if tx_type in (TRANSFER, EXCHANGE):
            dst = tx.to_account_id
            if dst in balances:
                # 转入方金额：转账即同币种金额；换汇是「转入币种」金额，缺失时回退
                moved = int(tx.to_amount_minor or 0) or amount
                balances[dst] += signs[dst] * moved

    return balances


def compute_balances(
    accounts: Sequence,
    transactions: Iterable,
    *,
    up_to=None,
) -> dict[str, Decimal]:
    """同 ``compute_balances_minor``，但返回十进制金额。"""
    raw = compute_balances_minor(accounts, transactions, up_to=up_to)
    return {acc_id: from_minor(value) for acc_id, value in raw.items()}


# ------------------------------------------------------------------
# 净资产
# ------------------------------------------------------------------
def compute_net_worth(
    accounts: Sequence,
    balances_minor: Mapping[str, int],
    rate_micro: Mapping[str, int],
) -> dict[str, Decimal]:
    """按账户币种折算后汇总资产 / 负债 / 净资产。

    **系统科目（``is_system``）一律跳过**：它们是分录的对手方，不是用户持有的资产。
    它们的余额由分录反推（收入汇总 / 费用汇总 / 汇兑损益 / 期初权益），
    净资产的变动已经隐含在真实账户里了 —— 再计一次就是**重复计算**。
    """
    assets = Decimal("0")
    liabilities = Decimal("0")

    for acc in accounts:
        if getattr(acc, "is_system", False):
            continue
        amount = convert(from_minor(balances_minor.get(acc.id, 0)),
                         rate_micro.get(acc.currency, 1_000_000))
        if is_liability(acc.type):
            liabilities += amount
        else:
            assets += amount

    return {
        "assets": assets,
        "liab": liabilities,
        "net": assets - liabilities,
    }
