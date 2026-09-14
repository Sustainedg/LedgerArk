"""分录的**读取**口径：由 ``journal_lines`` 反推科目余额、试算平衡与凭证明细。

与 :mod:`journaling` 的分工
--------------------------
``journaling.py`` 是**写**（全量清空重建分录）；本模块是**读**，两者不要混。

读分录的第二个先例
------------------
项目里第一个读分录的是 :mod:`fx_pnl`（只取 ``gl_fx`` 一行科目，算汇兑损益）。
本模块是第一个**读全账**的：试算平衡、系统科目余额、凭证明细都从这里取数。

为什么需要它
------------
``domain/balances.py::compute_balances_minor`` 是逐笔遍历 **transactions** 算余额的，
只认 ``account_id`` / ``to_account_id``。系统科目（收入汇总 / 费用汇总 / 汇兑损益 /
期初权益）在任何一笔交易里都不是账户方，它们**只作为对手方出现在分录里**，
所以按交易法算出来永远是 0 —— 表现为「账户页那张汇兑损益卡片余额是 0」。

本模块提供第二条口径：**由分录反推**。配合 ``double_entry`` 里的期初建账凭证，
两条口径对**真实账户**必须给出同一个数（smoke 里有断言）。

哪些科目只有这一条口径见 :func:`nontransaction_balances_minor` ——
「分类 = 账户」之后收入 / 支出叶子科目也进了这个行列。
"""

from __future__ import annotations

import datetime as dt

from ..domain.balances import JOURNAL_ONLY_NATURES
from ..domain.double_entry import INITIAL, balance_direction
from ..domain.money import from_micro, from_minor
from ..repositories.repos import Repositories

ZERO = 0


# ------------------------------------------------------------------
# 由分录反推科目余额
# ------------------------------------------------------------------
def account_balances_minor(
    repos: Repositories,
    *,
    as_of: dt.date | None = None,
) -> dict[str, int]:
    """由分录反推各科目余额（最小单位）。

    返回值已按**科目余额方向**摆正：正数 = 余额落在该科目的正常方向
    （资产 / 费用在借方，负债 / 权益 / 收入 / 汇兑损益在贷方）。
    因此对真实账户来说，它与 ``compute_balances_minor`` 的符号含义一致。

    ``as_of`` 为「截至某日」（含）。期初建账凭证的日期是 ``OPENING_DATE`` 哨兵，
    任何 ``as_of`` 都不会漏掉它。
    """
    natures = {a.id: a.nature for a in repos.accounts.list()}
    signed: dict[str, int] = {}
    for account_id, value in repos.journal.lines_with_account(date_to=as_of):
        signed[account_id] = signed.get(account_id, 0) + int(value or 0)
    return {
        account_id: value * balance_direction(natures.get(account_id))
        for account_id, value in signed.items()
    }


def nontransaction_balances_minor(
    repos: Repositories,
    *,
    as_of: dt.date | None = None,
) -> dict[str, int]:
    """:func:`account_balances_minor` 里**「不参与交易法」的那部分科目**的余额。

    ``services/balances`` 用它给这些科目补上真实余额；资金类账户仍走交易法
    （两条口径结果一致，但交易法少一次全表扫描）。

    哪些科目算进来，由两条**互补**的规则决定（缺一不可）：

    * ``is_system`` —— ``gl_fx`` / ``gl_equity`` / ``gl_closing`` 这类纯分录科目；
    * ``nature in JOURNAL_ONLY_NATURES`` —— 「分类 = 账户」改造后,
      **收入 / 支出叶子科目也是不走交易法的**（它们只在分录里当对手方，
      ``transactions.account_id`` 永远指向资金账户）。少了这条，
      账户页里所有分类科目的余额都会显示成 0。
    """
    rows = repos.accounts.list()
    target = {
        a.id for a in rows
        if a.is_system or (a.nature or "") in JOURNAL_ONLY_NATURES
    }
    return {
        account_id: value
        for account_id, value in account_balances_minor(repos, as_of=as_of).items()
        if account_id in target
    }


# ------------------------------------------------------------------
# 试算平衡表
# ------------------------------------------------------------------
def trial_balance(repos: Repositories, *, as_of: dt.date | None = None) -> dict:
    """试算平衡表：逐科目借方合计 / 贷方合计 / 余额，并校验全账借贷相等。

    左侧（借）与右侧（贷）总额相等是复式记账的**结构性保证**，
    但只有当期初余额也入了账时才真正成立 —— 见 ``double_entry`` 的期初建账。
    因此本表可以作为长期的账务健康检查：``balanced`` 为 ``False`` 就说明有凭证没配平。

    :param as_of: 截至日期（含）；``None`` 表示全部
    """
    accounts = repos.accounts.list()
    info = {a.id: a for a in accounts}

    debit: dict[str, int] = {}
    credit: dict[str, int] = {}
    for account_id, value in repos.journal.lines_with_account(date_to=as_of):
        amount = int(value or 0)
        if amount >= 0:
            debit[account_id] = debit.get(account_id, 0) + amount
        else:
            credit[account_id] = credit.get(account_id, 0) - amount

    rows: list[dict] = []
    total_debit = 0
    total_credit = 0
    for account_id in sorted(set(debit) | set(credit)):
        acc = info.get(account_id)
        d = debit.get(account_id, 0)
        c = credit.get(account_id, 0)
        direction = balance_direction(acc.nature if acc else None)
        balance = (d - c) * direction
        total_debit += d
        total_credit += c
        rows.append({
            "accountId": account_id,
            "name": acc.name if acc else account_id,
            "nature": acc.nature if acc else "",
            "isSystem": bool(acc.is_system) if acc else False,
            "currency": acc.currency if acc else "",
            "debit": from_minor(d),
            "credit": from_minor(c),
            "balance": from_minor(balance),
        })

    return {
        "asOf": as_of,
        "rows": rows,
        "totals": {
            "debit": from_minor(total_debit),
            "credit": from_minor(total_credit),
            "diff": from_minor(total_debit - total_credit),
        },
        "balanced": total_debit == total_credit,
    }


# ------------------------------------------------------------------
# 凭证明细
# ------------------------------------------------------------------
def entries(
    repos: Repositories,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    limit: int = 200,
) -> dict:
    """凭证明细（按日期倒序），每张凭证带「借贷是否配平」。

    期初建账凭证的 ``sourceId`` 形如 ``initial:<账户id>``，``sourceType`` 为 ``initial``；
    业务流水的 ``sourceType`` 为 ``transaction``，``sourceId`` 即 ``transactions.id``。
    """
    names = {a.id: a.name for a in repos.accounts.list()}
    items: list[dict] = []
    unbalanced = 0

    for head, line_rows in repos.journal.entries_with_lines(
        date_from=date_from, date_to=date_to, limit=limit
    ):
        entry_id, date, source_type, source_id, description = head
        lines: list[dict] = []
        signed_total = 0
        debit_minor = 0
        credit_minor = 0

        for (account_id, direction, currency, amount_minor,
             base_amount_minor, rate_micro, category) in line_rows:
            base = int(base_amount_minor or 0)
            signed_total += base
            # 在最小单位上累加，避免「先转元、再转一次元」的重复换算
            if base >= 0:
                debit_minor += base
            else:
                credit_minor -= base
            lines.append({
                "accountId": account_id,
                "accountName": names.get(account_id, account_id),
                "direction": direction,
                "currency": currency,
                "amount": from_minor(amount_minor),
                "baseAmount": from_minor(abs(base)),
                #: 借正贷负，便于前端直接求和校验
                "baseSigned": from_minor(base),
                "rate": from_micro(rate_micro),
                "category": category,
            })

        balanced = signed_total == 0
        if not balanced:
            unbalanced += 1
        items.append({
            "id": entry_id,
            "date": date,
            "sourceType": source_type,
            "sourceId": source_id,
            "isOpening": source_type == INITIAL,
            "description": description,
            "lines": lines,
            "debit": from_minor(debit_minor),
            "credit": from_minor(credit_minor),
            "balanced": balanced,
        })

    return {
        "items": items,
        "count": len(items),
        #: 借贷不配平的凭证张数；恒应为 0，非 0 即账务异常
        "unbalanced": unbalanced,
    }
