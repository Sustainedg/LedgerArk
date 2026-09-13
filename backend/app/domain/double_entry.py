"""复式记账：分录生成与汇兑损益演算（纯函数，零 IO）。

设计要点
--------
* 每笔业务（Transaction）对应一张凭证（JournalEntry），内含若干借贷分录行。
* 分录行携带两个金额维度：**原币金额**（该行记账币种）与**本位币金额**（有符号，
  借方为正、贷方为负，凭证内求和应 ≈ 0，即借贷平衡）。
* 外币资产沿用「移动加权平均」账面汇率：流入按各自结算汇率累积本位币价值，
  流出按当前加权汇率冲减，换汇时的账面价值与结算价值的差额即**汇兑损益**，
  由 ``gl_fx``（汇兑损益）科目兜平。
* 期初余额作为账面汇率演算的起点（按当前汇率折算），但不生成分录，
  账户余额的权威口径仍由 ``balances.compute_balances_minor`` 负责。

方向约定
--------
* 「钱进账户」（收入、转入）一律记 **借**；「钱出账户」（支出、转出、换汇转出）
  一律记 **贷**。这同时满足资产「借增贷减」与负债「借减贷增」，因此借贷方向
  与科目性质（资产 / 负债）解耦，天然自洽。
* 收入科目：贷方增加；费用科目：借方增加；汇兑损益：损失借记、收益贷记。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable, Mapping, Sequence

from .money import RATE_SCALE, from_micro, from_minor, to_minor

DEBIT = "debit"
CREDIT = "credit"

ZERO = Decimal("0")

#: 系统科目 id 常量（与 catalog.SYSTEM_ACCOUNTS 对齐）
GL_INCOME = "gl_income"
GL_EXPENSE = "gl_expense"
GL_FX = "gl_fx"
GL_EQUITY = "gl_equity"


def base_minor(amount_minor: int, rate_micro: int) -> int:
    """原币金额（最小单位）× 汇率（微单位）→ 本位币金额（最小单位）。"""
    if not amount_minor:
        return 0
    return to_minor(from_minor(amount_minor) * from_micro(rate_micro))


def _signed(amount_minor: int, direction: str) -> int:
    """把（正数金额, 方向）转成有符号本位币：借 +、贷 -。"""
    return amount_minor if direction == DEBIT else -amount_minor


def _opposite(direction: str) -> str:
    return CREDIT if direction == DEBIT else DEBIT


def build_journal(
    accounts: Sequence,
    transactions: Iterable,
    *,
    base_currency: str,
    rate_map: Mapping[str, int],
) -> list[dict]:
    """按业务顺序演算并生成全部凭证的分录行。

    :param accounts: 全部科目（含系统科目）
    :param transactions: 全部交易（含 rate_micro / base_amount_minor / to_amount_minor）
    :param base_currency: 本位币代码
    :param rate_map: 币种 -> 本位币汇率（微单位，用于期初账面汇率与换汇折算）
    :return: 每项 ``{"source_id", "date", "description", "lines": [...]}``；
             每行 ``{"account_id", "direction", "currency", "amount_minor",
                     "base_amount_minor"(有符号), "rate_micro", "category"}``
    """
    account_map = {a.id: a for a in accounts}

    # 每账户每币种的加权持仓：(qty_minor, base_value_minor)，Decimal 演算避免误差
    position: dict[str, dict[str, dict[str, Decimal]]] = {}

    def _position(account_id: str, currency: str) -> dict[str, Decimal]:
        return position.setdefault(account_id, {}).setdefault(
            currency, {"qty": ZERO, "value": ZERO}
        )

    # 期初余额：外币账面汇率的起点（不生成分录）
    for acc in accounts:
        if getattr(acc, "is_system", False):
            continue
        qty = Decimal(int(getattr(acc, "initial_balance_minor", 0) or 0))
        if qty == 0:
            continue
        currency = acc.currency or base_currency
        rate = rate_map.get(currency, 1_000_000)
        pos = _position(acc.id, currency)
        pos["qty"] += qty
        pos["value"] += Decimal(base_minor(int(qty), rate))

    def book_rate_micro(account_id: str, currency: str) -> int:
        pos = _position(account_id, currency)
        qty = pos["qty"]
        if qty <= 0:
            return rate_map.get(currency, 1_000_000)
        return int((pos["value"] / qty * RATE_SCALE).quantize(Decimal(1)))

    def inflow(account_id: str, currency: str, qty_minor: int, base_value: int) -> None:
        pos = _position(account_id, currency)
        pos["qty"] += Decimal(qty_minor)
        pos["value"] += Decimal(base_value)

    def outflow(account_id: str, currency: str, qty_minor: int) -> None:
        pos = _position(account_id, currency)
        if pos["qty"] <= 0:
            return
        rate = pos["value"] / pos["qty"]
        pos["qty"] -= Decimal(qty_minor)
        pos["value"] -= rate * qty_minor

    ordered = sorted(transactions, key=lambda t: (t.date, t.id))
    entries: list[dict] = []

    for tx in ordered:
        tx_type = tx.type
        account = account_map.get(tx.account_id)
        to_account = account_map.get(tx.to_account_id) if tx.to_account_id else None
        amount = int(tx.amount_minor or 0)
        base_amount = int(tx.base_amount_minor or 0)
        currency = tx.currency or base_currency
        rate_micro = int(tx.rate_micro or 1_000_000)

        lines: list[dict] = []

        def add_line(account_id, direction, currency, amount_minor,
                     base_signed, rate_micro, category=None):
            lines.append({
                "account_id": account_id,
                "direction": direction,
                "currency": currency,
                "amount_minor": amount_minor,
                "base_amount_minor": base_signed,
                "rate_micro": rate_micro,
                "category": category,
            })

        if tx_type == "income":
            # 借 账户（钱进），贷 收入汇总
            add_line(tx.account_id, DEBIT, currency, amount,
                     _signed(base_amount, DEBIT), rate_micro, tx.category)
            add_line(GL_INCOME, CREDIT, base_currency, base_amount,
                     _signed(base_amount, CREDIT), 1_000_000, tx.category)
            if account:
                inflow(account.id, currency, amount, base_amount)

        elif tx_type == "expense":
            # 借 费用汇总，贷 账户（钱出）
            add_line(GL_EXPENSE, DEBIT, base_currency, base_amount,
                     _signed(base_amount, DEBIT), 1_000_000, tx.category)
            add_line(tx.account_id, CREDIT, currency, amount,
                     _signed(base_amount, CREDIT), rate_micro, tx.category)
            if account:
                outflow(account.id, currency, amount)

        elif tx_type == "transfer":
            # 同币种转账：贷 转出账户，借 转入账户
            add_line(tx.account_id, CREDIT, currency, amount,
                     _signed(base_amount, CREDIT), rate_micro, tx.category)
            if to_account:
                add_line(tx.to_account_id, DEBIT, to_account.currency, amount,
                         _signed(base_amount, DEBIT), rate_micro, tx.category)
            if account:
                outflow(account.id, currency, amount)
            if to_account:
                inflow(to_account.id, to_account.currency, amount, base_amount)

        elif tx_type == "exchange":
            # 贷 转出账户（换出），借 转入账户（换入），差额进汇兑损益
            from_book_base = base_minor(amount, book_rate_micro(tx.account_id, currency))
            to_amount = int(tx.to_amount_minor or 0)
            to_currency = to_account.currency if to_account else base_currency
            to_base = base_minor(to_amount, rate_map.get(to_currency, 1_000_000)) \
                if to_amount else base_amount
            gain = to_base - from_book_base

            add_line(tx.account_id, CREDIT, currency, amount,
                     -from_book_base, book_rate_micro(tx.account_id, currency), tx.category)
            if to_account:
                add_line(tx.to_account_id, DEBIT, to_currency, to_amount,
                         to_base, rate_micro, tx.category)
            if gain != 0:
                fx_dir = DEBIT if gain < 0 else CREDIT
                add_line(GL_FX, fx_dir, base_currency, abs(gain),
                         _signed(abs(gain), fx_dir), 1_000_000, None)
            if account:
                outflow(account.id, currency, amount)
            if to_account:
                inflow(to_account.id, to_currency, to_amount, to_base)

        else:
            continue

        entries.append({
            "source_id": tx.id,
            "date": tx.date,
            "description": tx.note or "",
            "lines": lines,
        })

    return entries