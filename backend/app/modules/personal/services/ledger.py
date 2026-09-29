# AI生成
"""个人记账模块的写操作：对账与分期计划。

核心层的账户/流水/币种等 CRUD 留在 services/ledger.py，
本模块只处理个人消费场景特有的写操作。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ....db.base import new_id
from ....domain.balances import is_liability_nature
from ....domain.double_entry import base_minor
from ....domain.money import from_minor, to_minor, to_micro

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ....services import closing as closing_service
from ....services import fx as fx_service
from ..domain import reconciliation as recon_domain
from ....domain.catalog import scoped_id
from ....domain.plans import summary
from .state import installment_detail_out

#: 「对账调整」标签的基础 id（实际库里是 ``t_adj__u_<uid>``）。
#: 建/查都必须经 ``scoped_id`` —— 裸 id 在这个库里根本不存在。
ADJ_TAG = "t_adj"


def _require(value, msg: str):
    if value is None or value == "":
        raise RepositoryError(msg, 400)


def _balance_of(repos: Repositories, account_id: str, *, up_to: dt.date | None = None) -> int:
    from ....services import balances as balances_service
    return balances_service.balance_of(repos, account_id, up_to=up_to)


def _default_category(repos: Repositories, tx_type: str) -> str:
    from ....domain.catalog import ROOT_EXPENSE, ROOT_INCOME, scoped_id
    from ....domain.hierarchy import children_map, leaf_ids

    accounts = repos.accounts.list()
    children = children_map(accounts)
    root = scoped_id(ROOT_EXPENSE, repos.user_id) if tx_type == "expense" else scoped_id(ROOT_INCOME, repos.user_id)
    leaves = leaf_ids(accounts)
    # 只在这棵树里找：先从根往下把整棵子树摊平，再筛叶子。
    # 直接拿 leaf_ids(children, root) 是错的 —— leaf_ids 只收一个「账户列表」参数，
    # 多传一个位置参数会当场 TypeError，整条「对账调整」链路 500。
    picked: list = []
    stack, seen = [root], set()
    while stack:
        node_id = stack.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        for kid in children.get(node_id) or []:
            stack.append(kid.id)
            if kid.id in leaves:
                picked.append(kid)
    for acc in sorted(picked, key=lambda a: a.sort or 0):
        if acc.name in ("其他", "其它"):
            return acc.id
    return root


def _symbol(repos: Repositories, currency: str) -> str:
    cur = repos.currencies.get(currency)
    return cur.symbol if cur else ""


def _ensure_currency(repos: Repositories, currency: str):
    if not repos.currencies.exists(currency):
        raise RepositoryError(f"币种不存在：{currency}", 400)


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
        "category": _default_category(repos, tx_type),
        "party_id": None,
        # 🚨 标签 id 也要加域，同 `_default_category` 里对科目做的那样。
        # 拿裸 `"t_adj"` 去查是**永远查不到**的（库里是 `t_adj__u_<uid>`），
        # 于是对账调整流水静默地不带「对账调整」标签 —— 不报错，只是回收站以外
        # 的列表里再也认不出哪些是系统自动补的账。
        "tag_ids": [scoped_id(ADJ_TAG, repos.user_id)]
                    if repos.tags.exists(scoped_id(ADJ_TAG, repos.user_id)) else [],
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


# ==================================================================
# 分期计划
# ==================================================================
def create_installment(repos: Repositories, payload: dict) -> dict:
    data = _prepare_installment(repos, payload)
    inst = repos.installments.create(data)
    return installment_with_summary(repos, inst)


def update_installment(repos: Repositories, inst_id: str, payload: dict) -> dict:
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    current = S.installment_out(inst)
    merged = {**current, **payload}
    data = _prepare_installment(repos, merged, partial=True)
    inst = repos.installments.update(inst, data)
    return installment_with_summary(repos, inst)


def delete_installment(repos: Repositories, inst_id: str) -> dict:
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    for tx in repos.transactions.by_installment(inst_id, include_deleted=True):
        tx.installment_id = None
    repos.session.flush()
    repos.installments.delete(inst)
    return {"id": inst_id, "deleted": True, "transactionsKept": True}


def pay_installment_period(repos: Repositories, inst_id: str, period: int) -> dict:
    """为指定期数记一笔支出流水。"""
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    account = repos.accounts.get(inst.account_id)
    if account is None:
        raise RepositoryError("分期计划关联的账户已不存在", 404)
    closing_service.assert_period_open(repos, dt.date.today())

    info = summary(inst)
    row = next((r for r in info["rows"] if r["index"] == period), None)
    if row is None:
        raise RepositoryError(f"第 {period} 期不存在")

    tag_ids = [t.id for t in inst.tags]
    if repos.tags.exists("t_inst") and "t_inst" not in tag_ids:
        tag_ids.append("t_inst")

    symbol = _symbol(repos, inst.currency)
    note = f"{inst.name} 第 {row['index']}/{inst.periods} 期"
    if row["fee"]:
        note += f"（含手续费 {symbol}{row['fee']:,.2f}）"

    rate_micro = fx_service.resolve_settlement_rate(repos, inst.currency, dt.date.today())
    tx = repos.transactions.create({
        "date": dt.date.today(),
        "type": "expense",
        "account_id": inst.account_id,
        "to_account_id": None,
        "amount_minor": to_minor(row["total"]),
        "to_amount_minor": 0,
        "currency": inst.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(to_minor(row["total"]), rate_micro),
        "category": inst.category or _default_category(repos, "expense"),
        "party_id": inst.party_id,
        "tag_ids": tag_ids,
        "note": note,
        "installment_id": inst.id,
        "period_index": row["index"],
    })

    if inst.paid_periods < row["index"]:
        inst.paid_periods = row["index"]
    if inst.paid_periods >= inst.periods:
        inst.status = "done"
    repos.session.flush()
    _rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
    }


def settle_installment(repos: Repositories, inst_id: str) -> dict:
    """提前结清：把剩余各期一次性记为一笔支出。"""
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    account = repos.accounts.get(inst.account_id)
    if account is None:
        raise RepositoryError("分期计划关联的账户已不存在", 404)
    closing_service.assert_period_open(repos, dt.date.today())

    info = summary(inst)
    unpaid = [r for r in info["rows"] if not r["paid"]]
    if not unpaid:
        raise RepositoryError("该分期已全部结清")

    total = sum((r["total"] for r in unpaid), Decimal("0"))
    symbol = _symbol(repos, inst.currency)

    rate_micro = fx_service.resolve_settlement_rate(repos, inst.currency, dt.date.today())
    tx = repos.transactions.create({
        "date": dt.date.today(),
        "type": "expense",
        "account_id": inst.account_id,
        "to_account_id": None,
        "amount_minor": to_minor(total),
        "to_amount_minor": 0,
        "currency": inst.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(to_minor(total), rate_micro),
        "category": inst.category or _default_category(repos, "expense"),
        "party_id": inst.party_id,
        "tag_ids": [t.id for t in inst.tags],
        "note": f"{inst.name} 提前结清（共 {len(unpaid)} 期，{symbol}{total:,.2f}）",
        "installment_id": inst.id,
    })

    inst.paid_periods = inst.periods
    inst.status = "done"
    repos.session.flush()
    _rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
        "settledPeriods": len(unpaid),
        "settledAmount": float(total),
    }


def toggle_installment_status(repos: Repositories, inst_id: str) -> dict:
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    inst.status = "done" if inst.status == "active" else "active"
    repos.session.flush()
    return installment_with_summary(repos, inst)


def accrue_depreciation_period(repos: Repositories, inst_id: str, period: int) -> dict:
    """折旧计提：为指定期数记一笔 expense 流水，account_id 指向备抵科目。"""
    from ....services.plans import kind_of

    inst = repos.installments.get_or_404(inst_id, "折旧计划")
    if kind_of(inst) != "depreciation":
        raise RepositoryError("该计划不是折旧类型，请使用分期付款的记一期功能", 400)

    contra = repos.accounts.get(inst.contra_account_id)
    if contra is None:
        raise RepositoryError("折旧计划关联的备抵科目已不存在", 404)

    closing_service.assert_period_open(repos, dt.date.today())

    info = summary(inst)
    row = next((r for r in info["rows"] if r["index"] == period), None)
    if row is None:
        raise RepositoryError(f"第 {period} 期不存在")

    tag_ids = [t.id for t in inst.tags]
    if repos.tags.exists("t_dep") and "t_dep" not in tag_ids:
        tag_ids.append("t_dep")

    note = f"{inst.name} 第 {row['index']}/{inst.periods} 期计提"

    rate_micro = fx_service.resolve_settlement_rate(repos, inst.currency, dt.date.today())
    tx = repos.transactions.create({
        "date": dt.date.today(),
        "type": "expense",
        "account_id": inst.contra_account_id,
        "to_account_id": None,
        "amount_minor": to_minor(row["total"]),
        "to_amount_minor": 0,
        "currency": inst.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(to_minor(row["total"]), rate_micro),
        "category": inst.category or _default_category(repos, "expense"),
        "party_id": None,
        "tag_ids": tag_ids,
        "note": note,
        "installment_id": inst.id,
        "period_index": row["index"],
    })

    if inst.paid_periods < row["index"]:
        inst.paid_periods = row["index"]
    if inst.paid_periods >= inst.periods:
        inst.status = "done"
    repos.session.flush()
    _rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
    }


def toggle_depreciation_status(repos: Repositories, inst_id: str) -> dict:
    """切换折旧计划的 active/done 状态。"""
    from ....services.plans import kind_of

    inst = repos.installments.get_or_404(inst_id, "折旧计划")
    if kind_of(inst) != "depreciation":
        raise RepositoryError("该计划不是折旧类型", 400)
    inst.status = "done" if inst.status == "active" else "active"
    repos.session.flush()
    return installment_with_summary(repos, inst)


def _prepare_installment(repos: Repositories, payload: dict,
                         *, partial: bool = False) -> dict:
    name = payload.get("name")
    _require(name, "请填写计划名称")

    kind = payload.get("kind") or "payment"

    account_id = payload.get("account_id")
    _require(account_id, "请选择扣款账户" if kind == "payment" else "请选择原值科目")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)

    periods = int(payload.get("periods") or 0)
    if periods <= 0:
        raise RepositoryError("期数必须大于 0")

    paid_periods = int(payload.get("paid_periods") or 0)
    if paid_periods > periods:
        raise RepositoryError("已还期数不能大于总期数")
    if paid_periods < 0:
        raise RepositoryError("已还期数不能为负数")

    total_minor = to_minor(payload.get("total_amount") or 0)
    if total_minor <= 0:
        raise RepositoryError("总金额必须大于 0")

    currency = payload.get("currency") or "CNY"
    _ensure_currency(repos, currency)

    start_date = payload.get("start_date") or dt.date.today()
    if isinstance(start_date, str):
        start_date = dt.date.fromisoformat(start_date)

    interval = payload.get("interval") or "monthly"
    if interval not in {"monthly", "biweekly", "quarterly"}:
        raise RepositoryError(f"未知分期间隔：{interval}")

    fee_rate = Decimal(str(payload.get("fee_rate") or 0))

    contra_account_id = payload.get("contra_account_id")
    party_id = payload.get("party_id")

    if kind == "depreciation":
        from ....domain.balances import is_contra_account
        from ....domain.catalog import NON_FUNDING_ASSET_TYPES
        if (account.type or "") not in NON_FUNDING_ASSET_TYPES:
            raise RepositoryError("折旧计划的原值科目必须是预付费用/固定资产/无形资产类型", 400)
        if not contra_account_id:
            raise RepositoryError("折旧计划必须指定备抵科目", 400)
        contra = repos.accounts.get(contra_account_id)
        if contra is None:
            raise RepositoryError(f"备抵科目不存在：{contra_account_id}", 404)
        if not is_contra_account(contra):
            raise RepositoryError("contra_account_id 必须指向备抵科目（meta_data.contra=True）", 400)
        if fee_rate != 0:
            raise RepositoryError("折旧计划无手续费", 400)
        if party_id:
            raise RepositoryError("折旧计划无交易对手", 400)
    else:
        from ....domain.balances import is_funding_account
        if not is_funding_account(account):
            raise RepositoryError("分期付款的扣款账户必须是资金账户", 400)
        if contra_account_id:
            raise RepositoryError("分期付款计划不应指定备抵科目", 400)

    if party_id and repos.parties.get(party_id) is None:
        party_id = None

    data: dict = {
        "name": name,
        "kind": kind,
        "party_id": party_id,
        "account_id": account_id,
        "contra_account_id": contra_account_id if kind == "depreciation" else None,
        "total_amount_minor": total_minor,
        "currency": currency,
        "periods": periods,
        "paid_periods": paid_periods,
        "start_date": start_date,
        "interval": interval,
        "fee_rate_micro": to_micro(fee_rate),
        "category": payload.get("category") or "other",
        "note": payload.get("note") or "",
        "status": payload.get("status") or "active",
    }
    tag_ids = payload.get("tag_ids")
    if tag_ids is not None:
        data["tag_ids"] = tag_ids
    return data


def installment_with_summary(repos: Repositories, inst) -> dict:
    """分期计划 + 还款计划表 + 汇总。"""
    return S.decimal_payload(installment_detail_out(inst))