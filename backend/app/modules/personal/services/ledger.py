# AI生成
"""个人记账模块的写操作：账户对账。

核心层的账户/流水/币种等 CRUD 留在 services/ledger.py；
**分期 / 折旧**的计划写操作 2026-09-30 已迁出本文件 —— 共用的计划 CRUD 在核心
``services/plans.py``，分期专属在 ``modules/installment/services/plans.py``，
折旧专属在 ``modules/depreciation/services/plans.py``。本模块只留「对账」，
它才是个人记账特有的写操作。
"""
from __future__ import annotations

import datetime as dt

from ....domain.balances import is_liability_nature
from ....domain.double_entry import base_minor
from ....domain.money import from_minor, to_minor

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ....services import closing as closing_service
from ....services import fx as fx_service
from ....services.ledger import default_category
from ..domain import reconciliation as recon_domain
from ....domain.catalog import scoped_id

#: 「对账调整」标签的基础 id（实际库里是 ``t_adj__<scope>``，账本化之前是 ``t_adj__u_<uid>``）。
#: 建/查都必须经 ``scoped_id`` —— 裸 id 在这个库里根本不存在。
ADJ_TAG = "t_adj"


def _require(value, msg: str):
    if value is None or value == "":
        raise RepositoryError(msg, 400)


def _balance_of(repos: Repositories, account_id: str, *, up_to: dt.date | None = None) -> int:
    from ....services import balances as balances_service
    return balances_service.balance_of(repos, account_id, up_to=up_to)


def _symbol(repos: Repositories, currency: str) -> str:
    cur = repos.currencies.get(currency)
    return cur.symbol if cur else ""


def _rebuild_journal(repos: Repositories):
    from ....services import journaling
    journaling.rebuild_journal(repos)


# ==================================================================
# 对账
# ==================================================================
def create_reconciliation(repos: Repositories, payload: dict) -> dict:
    account_id = payload.get("account_id")
    _require(account_id, "请选择账户")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)

    date_value = payload.get("date") or dt.date.today()
    if isinstance(date_value, str):
        date_value = dt.date.fromisoformat(date_value)

    statement_minor = to_minor(payload.get("statement_balance") or 0)
    system_minor = _balance_of(repos, account_id, up_to=date_value)
    diff_minor = statement_minor - system_minor

    row = repos.reconciliations.create({
        "account_id": account_id,
        "date": date_value,
        "statement_balance_minor": statement_minor,
        "system_balance_minor": system_minor,
        "diff_minor": diff_minor,
        "status": "balanced" if diff_minor == 0 else "diff",
        "note": payload.get("note") or "",
    })
    return S.reconciliation_out(row)


def update_reconciliation(repos: Repositories, recon_id: str, payload: dict) -> dict:
    row = repos.reconciliations.get_or_404(recon_id, "对账记录")
    data = dict(payload)
    if "date" in data and isinstance(data["date"], str):
        data["date"] = dt.date.fromisoformat(data["date"])
    if "statement_balance" in data:
        statement_minor = to_minor(data.pop("statement_balance"))
        data["statement_balance_minor"] = statement_minor
        data["diff_minor"] = statement_minor - int(row.system_balance_minor or 0)
        data.setdefault("status", "balanced" if data["diff_minor"] == 0 else "diff")
    row = repos.reconciliations.update(row, data)
    return S.reconciliation_out(row)


def delete_reconciliation(repos: Repositories, recon_id: str) -> dict:
    row = repos.reconciliations.get_or_404(recon_id, "对账记录")
    repos.reconciliations.delete(row)
    return {"id": recon_id, "deleted": True}


def adjust_reconciliation(repos: Repositories, recon_id: str) -> dict:
    """按差异生成一笔对账调整流水，并把状态置为 adjusted。"""
    recon = repos.reconciliations.get_or_404(recon_id, "对账记录")
    account = repos.accounts.get(recon.account_id)
    if account is None:
        raise RepositoryError("对账记录关联的账户已不存在", 404)

    diff = int(recon.diff_minor or 0)
    if diff == 0:
        raise RepositoryError("无差异，无需调整")
    closing_service.assert_period_open(repos, recon.date)

    liab = is_liability_nature(account.nature)
    if diff > 0:
        tx_type = "expense" if liab else "income"
    else:
        tx_type = "income" if liab else "expense"

    symbol = _symbol(repos, account.currency)
    note = (
        f"对账调整（依据 {recon.date:%Y-%m-%d} 对账，"
        f"差异 {symbol}{abs(from_minor(diff)):,.2f}）"
    )

    rate_micro = fx_service.resolve_settlement_rate(repos, account.currency, recon.date)
    tx = repos.transactions.create({
        "date": recon.date,
        "type": tx_type,
        "account_id": account.id,
        "to_account_id": None,
        "amount_minor": abs(diff),
        "to_amount_minor": 0,
        "currency": account.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(abs(diff), rate_micro),
        "category": default_category(repos, tx_type),
        "party_id": None,
        # 🚨 标签 id 也要加域，同核心 ``services.ledger.default_category`` 里对科目做的那样。
        # 拿裸 `"t_adj"` 去查是**永远查不到**的（库里是 `t_adj__<scope>`），
        # 于是对账调整流水静默地不带「对账调整」标签 —— 不报错，只是回收站以外
        # 的列表里再也认不出哪些是系统自动补的账。
        "tag_ids": [scoped_id(ADJ_TAG, repos.scope_token)]
                    if repos.tags.exists(scoped_id(ADJ_TAG, repos.scope_token)) else [],
        "note": note,
    })
    recon.status = "adjusted"
    repos.session.flush()
    _rebuild_journal(repos)

    return {"reconciliation": S.reconciliation_out(recon), "transaction": S.transaction_out(tx)}


def complete_reconciliation(repos: Repositories, payload: dict) -> dict:
    """完成一次账单周期对账：落逐笔核对标记 + 建/更新本期对账记录。"""
    account_id = payload.get("account_id")
    _require(account_id, "请选择账户")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)
    if account.is_system:
        raise RepositoryError("系统科目是分录对手方，没有银行/平台账单可对", 400)

    start = _to_date(payload.get("cycle_start"))
    end = _to_date(payload.get("cycle_end"))
    if start is None or end is None:
        raise RepositoryError("请提供账单周期的起止日期")
    if end < start:
        raise RepositoryError("账单周期结束日不能早于起始日")

    rows = recon_domain.cycle_rows(account, repos.transactions.list(), start, end)
    allowed = {row.id for row in rows}
    picked = set(payload.get("transaction_ids") or [])
    stray = picked - allowed
    if stray:
        raise RepositoryError(
            f"有 {len(stray)} 笔流水不属于该账户的这个账单周期，请刷新页面后重试", 400
        )

    stamp = dt.datetime.now()
    marked = cleared = 0
    for row in rows:
        if row.id in picked:
            if row.reconciled_at is None:
                row.reconciled_at = stamp
                marked += 1
        elif row.reconciled_at is not None:
            row.reconciled_at = None
            cleared += 1

    system_minor = _balance_of(repos, account_id, up_to=end)
    raw_statement = payload.get("statement_balance")
    statement_minor = system_minor if raw_statement is None else to_minor(raw_statement)
    diff_minor = statement_minor - system_minor

    existing = [
        r for r in repos.reconciliations.list()
        if r.account_id == account_id and r.date and start <= r.date <= end
    ]
    record = max(existing, key=lambda r: r.date) if existing else None
    data = {
        "date": end,
        "statement_balance_minor": statement_minor,
        "system_balance_minor": system_minor,
        "diff_minor": diff_minor,
        "status": "balanced" if diff_minor == 0 else "diff",
        "note": payload.get("note") or "",
    }
    if record is None:
        record = repos.reconciliations.create({"account_id": account_id, **data})
    else:
        record = repos.reconciliations.update(record, data)

    repos.session.flush()
    return {
        "reconciliation": S.reconciliation_out(record),
        "accountId": account_id,
        "cycleStart": start.isoformat(),
        "cycleEnd": end.isoformat(),
        "marked": marked,
        "cleared": cleared,
        "reconciledCount": len(picked),
        "unreconciledCount": len(allowed) - len(picked),
    }


def _to_date(value):
    if value is None:
        return None
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(value)


