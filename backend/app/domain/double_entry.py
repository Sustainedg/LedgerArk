"""复式记账：分录生成与已实现汇兑损益演算（纯函数，零 IO）。

设计要点
--------
* 每笔业务（Transaction）对应一张凭证（JournalEntry），内含若干借贷分录行。
* 分录行携带两个金额维度：**原币金额**（该行记账币种）与**本位币金额**（有符号，
  借方为正、贷方为负，凭证内求和应 ≈ 0，即借贷平衡）。
* 换汇（``exchange``）两条腿的本位币价值之差即**已实现汇兑损益**，
  由 ``gl_fx``（汇兑损益）科目兜平。

汇兑损益的口径
--------------
采用**点差口径**：转出腿按该笔交易的结算汇率（``base_amount_minor``，写库时已按
交易日中间价冻结）结转，转入腿按**交易日中间价**折算，两者差额即损益。

选这个口径的两个理由都是硬约束，不是风格问题：

1. **与净资产自洽。** ``balances.compute_net_worth`` 把所有外币余额一律按中间价估值，
   因此一次换汇对净资产的贡献恒等于 ``转入折本位币 − 转出折本位币``，正是这里的损益。
   于是 ``Δ净资产 = 收入 − 支出 + 汇兑损益`` 成立 —— 统计把汇兑损益并入收支之后，
   账面与净资产才对得上。
2. **历史稳定。** 转出腿的价值取自交易行自己冻结的 ``rate_micro`` / ``base_amount_minor``，
   改币种中间价不会改写历史损益。

历史提醒：早期实现用「账户移动加权平均账面汇率」结转转出腿，与第 1 条直接冲突 ——
同一笔换汇可能算出与净资产变动**符号相反**的损益（持仓成本 6.9、当日中间价 7.18 时，
点差口径亏 46.40，账面口径却显示赚 18.40）；又因为分录每次全量重建、账面汇率按
**当前**中间价演算，改一次币种中间价历史损益就会漂移（实测 46.40 → 55.13）。已废弃。
将来若要做**未实现**汇兑损益（外币持仓重估），需另建一套持仓账，不要复用这里。

方向约定
--------
* 「钱进账户」（收入、转入）一律记 **借**；「钱出账户」（支出、转出、换汇转出）
  一律记 **贷**。这同时满足资产「借增贷减」与负债「借减贷增」，因此借贷方向
  与科目性质（资产 / 负债）解耦，天然自洽。
* 收入科目：贷方增加；费用科目：借方增加；汇兑损益：损失借记、收益贷记。

期初建账
--------
账户的 ``initial_balance_minor`` **本身也要入账**，否则分录只覆盖流水，
`gl_equity`（期初权益）永远没有分录行，而「分录反推的账户余额」会缺掉期初部分 ——
试算平衡就只剩「每张凭证自平」这个空壳，与账户余额对不上。

因此 :func:`build_journal` 会先为每个**期初余额非 0 的真实账户**生成一张
``initial:<账户id>`` 凭证：账户方按其**余额方向**记借贷，对方科目固定为
``gl_equity``。折算汇率取**当前中间价**（与 ``rate_map`` 同一取值），
理由与汇兑损益一致 —— 期初权益必须和净资产同源。
"""
from __future__ import annotations

import datetime as dt
from typing import Callable, Iterable, Sequence

from .money import from_micro, from_minor, to_minor

DEBIT = "debit"
CREDIT = "credit"

#: 系统科目 id 常量（与 catalog.SYSTEM_ACCOUNTS 对齐）
GL_INCOME = "gl_income"
GL_EXPENSE = "gl_expense"
GL_FX = "gl_fx"
GL_EQUITY = "gl_equity"

#: 期初建账凭证的日期哨兵：足够早，保证任何「截至某日」的试算平衡都包含期初。
#: 不用账户创建时间，是因为导入历史流水时账户创建时间可能晚于那些流水，
#: 会让「截至某日」的余额凭空缺掉期初部分。
OPENING_DATE = dt.date(1970, 1, 1)

#: 期初建账凭证的 ``source_id`` 前缀（不对应任何 transactions 记录）
OPENING_PREFIX = "initial:"

#: 凭证来源类型：期初建账（与 models.JournalEntry.source_type 的 vocabulary 对齐）
INITIAL = "initial"

#: 借方余额为正的科目性质；其余（负债 / 权益 / 收入 / 汇兑损益）贷方余额为正
DEBIT_BALANCE_NATURES = frozenset({"asset", "expense"})


def base_minor(amount_minor: int, rate_micro: int) -> int:
    """原币金额（最小单位）× 汇率（微单位）→ 本位币金额（最小单位）。"""
    if not amount_minor:
        return 0
    return to_minor(from_minor(amount_minor) * from_micro(rate_micro))


def balance_direction(nature: str | None) -> int:
    """科目余额方向：借方余额为正返回 ``+1``，贷方余额为正返回 ``-1``。

    分录行的 ``base_amount_minor`` 是**借贷原始符号**（借正贷负），乘以本方向系数
    才是会计意义上的「科目余额」，也才和 ``balances.compute_balances_minor``
    按交易算出来的账户余额**同号**。

    两种口径的对应关系（后面 :func:`account_balances_minor` 依赖它）：

    ============  ===========  ==================  ====================
    科目性质        余额方向      分录 signed          显示余额
    ============  ===========  ==================  ====================
    asset         借方(+)      +amount              +amount
    liability     贷方(-)      −amount              +amount
    expense       借方(+)      +amount              +amount
    income/fx/equity  贷方(-)  −amount              +amount
    ============  ===========  ==================  ====================
    """
    return 1 if (nature or "") in DEBIT_BALANCE_NATURES else -1


def _signed(amount_minor: int, direction: str) -> int:
    """把（正数金额, 方向）转成有符号本位币：借 +、贷 -。"""
    return amount_minor if direction == DEBIT else -amount_minor


def _line(account_id, direction, currency, amount_minor,
          base_signed, rate_micro, category=None) -> dict:
    return {
        "account_id": account_id,
        "direction": direction,
        "currency": currency,
        "amount_minor": amount_minor,
        "base_amount_minor": base_signed,
        "rate_micro": rate_micro,
        "category": category,
    }


def _opening_entries(
    accounts: Sequence,
    base_currency: str,
    rate_for: Callable[[str, dt.date | None], int],
) -> list[dict]:
    """为每个期初余额非 0 的真实账户生成一张「期初建账」凭证。

    账户方按**余额方向**记借贷（资产期初是借方、负债期初是贷方），
    对方科目固定为 ``gl_equity``。折算汇率取**当前中间价**（``on_date`` 传 ``None``，
    与 ``state.rate_map`` 同一取值），这样期初权益与净资产同源。
    """
    out: list[dict] = []
    for acc in sorted(accounts, key=lambda a: a.id):
        if getattr(acc, "is_system", False):
            continue
        opening = int(acc.initial_balance_minor or 0)
        if not opening:
            continue

        # 当前中间价：与本位币恒 1 的口径一致，也避免哨兵日期取不到 fx_rates 行
        rate = rate_for(acc.currency)
        signed_base = base_minor(opening, rate) * balance_direction(acc.nature)
        if not signed_base:
            continue
        acc_dir = DEBIT if signed_base > 0 else CREDIT
        opp_dir = CREDIT if acc_dir == DEBIT else DEBIT

        out.append({
            "source_type": INITIAL,
            "source_id": OPENING_PREFIX + acc.id,
            "date": OPENING_DATE,
            "description": f"期初建账 · {acc.name}",
            "lines": [
                _line(acc.id, acc_dir, acc.currency, opening, signed_base, rate),
                _line(GL_EQUITY, opp_dir, base_currency,
                      abs(signed_base), -signed_base, 1_000_000),
            ],
        })
    return out


def build_journal(
    accounts: Sequence,
    transactions: Iterable,
    *,
    base_currency: str,
    rate_for: Callable[[str, dt.date | None], int],
) -> list[dict]:
    """按业务顺序生成全部凭证的分录行。

    :param accounts: 全部科目（含系统科目）
    :param transactions: 全部交易（含 rate_micro / base_amount_minor / to_amount_minor）
    :param base_currency: 本位币代码
    :param rate_for: ``(币种, 日期) -> 该币种折本位币的汇率（微单位）``。
        由调用方注入，本模块因此保持零 IO、可单测
    :return: 每项 ``{"source_type", "source_id", "date", "description", "lines": [...]}``；
             每行 ``{"account_id", "direction", "currency", "amount_minor",
                     "base_amount_minor"(有符号), "rate_micro", "category"}``。
             首个凭证可能是期初建账（``source_type="initial"``，日期为 :data:`OPENING_DATE`）
    """
    account_map = {a.id: a for a in accounts}
    ordered = sorted(transactions, key=lambda t: (t.date, t.id))
    # 期初建账必须排在流水之前：日期是哨兵值，任何「截至某日」的查询都不会漏掉它
    entries: list[dict] = _opening_entries(accounts, base_currency, rate_for)

    for tx in ordered:
        tx_type = tx.type
        to_account = account_map.get(tx.to_account_id) if tx.to_account_id else None
        amount = int(tx.amount_minor or 0)
        base_amount = int(tx.base_amount_minor or 0)
        currency = tx.currency or base_currency
        rate_micro = int(tx.rate_micro or 1_000_000)

        lines: list[dict] = []

        def add_line(account_id, direction, currency, amount_minor,
                     base_signed, rate_micro, category=None):
            lines.append(_line(account_id, direction, currency, amount_minor,
                               base_signed, rate_micro, category))

        if tx_type == "income":
            # 借 账户（钱进），贷 收入汇总
            add_line(tx.account_id, DEBIT, currency, amount,
                     _signed(base_amount, DEBIT), rate_micro, tx.category)
            add_line(GL_INCOME, CREDIT, base_currency, base_amount,
                     _signed(base_amount, CREDIT), 1_000_000, tx.category)

        elif tx_type == "expense":
            # 借 费用汇总，贷 账户（钱出）
            add_line(GL_EXPENSE, DEBIT, base_currency, base_amount,
                     _signed(base_amount, DEBIT), 1_000_000, tx.category)
            add_line(tx.account_id, CREDIT, currency, amount,
                     _signed(base_amount, CREDIT), rate_micro, tx.category)

        elif tx_type == "transfer":
            # 同币种转账：贷 转出账户，借 转入账户
            add_line(tx.account_id, CREDIT, currency, amount,
                     _signed(base_amount, CREDIT), rate_micro, tx.category)
            if to_account:
                add_line(tx.to_account_id, DEBIT, to_account.currency, amount,
                         _signed(base_amount, DEBIT), rate_micro, tx.category)

        elif tx_type == "exchange":
            # 贷 转出账户（按本笔结算汇率结转），借 转入账户（按交易日中间价入账），
            # 差额进汇兑损益。
            from_base = base_amount or base_minor(amount, rate_micro)
            to_amount = int(tx.to_amount_minor or 0)
            to_currency = to_account.currency if to_account else base_currency
            to_rate = rate_for(to_currency, tx.date)
            to_base = base_minor(to_amount, to_rate) if to_amount else from_base
            gain = to_base - from_base

            add_line(tx.account_id, CREDIT, currency, amount,
                     -from_base, rate_micro, tx.category)
            if to_account:
                add_line(tx.to_account_id, DEBIT, to_currency, to_amount,
                         to_base, to_rate, tx.category)
            if gain != 0:
                # 损失借记、收益贷记
                fx_dir = DEBIT if gain < 0 else CREDIT
                add_line(GL_FX, fx_dir, base_currency, abs(gain),
                         _signed(abs(gain), fx_dir), 1_000_000, None)

        else:
            continue

        entries.append({
            "source_type": "transaction",
            "source_id": tx.id,
            "date": tx.date,
            "description": tx.note or "",
            "lines": lines,
        })

    return entries
