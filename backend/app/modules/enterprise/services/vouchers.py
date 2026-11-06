# AI生成
"""借贷记账凭证的写操作与读模型（企业账本「记一笔」）。

承载方式（与收入分摊 ``write_tx`` 同一先例）：**流水是唯一真相源** ——
凭证头是一条 ``type="voucher"`` 的 ``transactions`` 行（``amount_minor``
记借贷合计、``account_id`` / ``to_account_id`` 恒空），N 借 M 贷的腿在
``voucher_lines`` 子表。会计分录（``journal_*``）仍由 ``rebuild_journal``
全量派生 —— 直接写 journal 会被下一次重建静默抹掉。

校验层次：

1. 契约层（``schemas.contracts.VoucherIn``）—— 行数 ≥ 2、借贷两侧都有、
   行金额 > 0；
2. 本模块（服务层）—— 借贷合计按**本位币**相等（逐行折算后比对）、
   科目必须存在且属于本账本、期间未结账；
3. 核心层（``double_entry.build_journal`` 的 voucher 分支）—— 不做金额
   算术，只做**转写**（恒正 → 有符号），借贷平衡由 1+2 在落库前保证。

⚠️ **为什么借贷平衡校验在本模块而不是契约层**：跨币种凭证的平衡是
「折成**本位币**之后相等」，而本位币要读账本设置（``base_currency``）
与当日中间价 —— 契约层没有 IO，放那里会逼着它猜一个币种。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ....db.models import Transaction, VoucherLine
from ....domain.closing import period_of
from ....domain.double_entry import VOUCHER, base_minor
from ....domain.money import from_minor, from_micro, to_micro, to_minor
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import closing as closing_service
from ....services import fx as fx_service
from ....services import recompute as recompute_service
from ....services.journaling import rebuild_journal


def _resolve_rate(
    repos: Repositories,
    currency: str,
    date: dt.date,
    given_rate: Decimal | None,
    base_currency: str,
) -> int:
    """凭证行的结算汇率：显式给了就用，缺省按当日中间价。"""
    if given_rate is not None:
        rate = to_micro(given_rate)
        if rate <= 0:
            raise RepositoryError("凭证行汇率必须大于 0")
        return rate
    if currency == base_currency:
        return 1_000_000
    resolved = fx_service.rate_for(repos, base_currency)(currency, date)
    return int(resolved or 1_000_000)


def _validate_lines(
    repos: Repositories,
    lines: list[dict],
    *,
    date: dt.date,
    base_currency: str,
) -> list[dict]:
    """校验并整形凭证行：科目存在、金额 > 0、借贷按本位币配平。

    返回**可直接落库**的行字典列表（amount_minor / rate_micro /
    base_amount_minor / currency / summary / account_id / direction）。
    """
    account_ids = {line.get("account_id") for line in lines}
    accounts = {
        a.id: a for a in repos.accounts.list() if a.id in account_ids
    }
    debit_total = 0
    credit_total = 0
    prepared: list[dict] = []

    for line in lines:
        account_id = line.get("account_id") or ""
        account = accounts.get(account_id)
        if account is None:
            raise RepositoryError(f"凭证科目不存在：{account_id}", 404)
        if getattr(account, "archived", False):
            raise RepositoryError(f"科目已归档：{getattr(account, 'name', account_id)}", 400)
        direction = line.get("direction")
        if direction not in ("debit", "credit"):
            raise RepositoryError("凭证行方向必须是 debit 或 credit")

        amount_minor = to_minor(line.get("amount") or 0)
        if amount_minor <= 0:
            raise RepositoryError("凭证行金额必须大于 0")

        currency = line.get("currency") or base_currency
        rate_micro = _resolve_rate(
            repos, currency, date, line.get("rate"), base_currency,
        )
        row_base = base_minor(amount_minor, rate_micro)

        prepared.append({
            "account_id": account_id,
            "direction": direction,
            "amount_minor": amount_minor,
            "currency": currency,
            "rate_micro": rate_micro,
            "base_amount_minor": row_base,
            "summary": (line.get("summary") or "").strip(),
        })
        if direction == "debit":
            debit_total += row_base
        else:
            credit_total += row_base

    if debit_total != credit_total:
        raise RepositoryError(
            f"借贷不平：借方合计 {from_minor(debit_total)}、"
            f"贷方合计 {from_minor(credit_total)}（本位币）"
        )
    return prepared


def _ledger_kind(repos: Repositories) -> str:
    """当前账本的 kind。读不到（异常上下文）回退 personal —— 与
    ``services.module_states`` 同一回退姿态。"""
    ledger = repos.ledgers.get(repos.ledger_id) if repos.ledger_id else None
    return getattr(ledger, "kind", None) or "personal"


def require_enterprise_ledger(repos: Repositories) -> None:
    """借贷记账凭证只在企业 / 团队账本开放。

    个人账本走「记一笔」业务化表单（expense / income / …），
    借贷凭证对企业是效率、对个人是门槛。
    """
    if _ledger_kind(repos) not in ("enterprise", "team"):
        raise RepositoryError("借贷记账凭证仅企业 / 团队账本可用", 400)


def create_voucher(repos: Repositories, payload: dict) -> dict:
    """记一张借贷凭证：一条 voucher 流水 + N 行凭证行，然后重建分录。"""
    require_enterprise_ledger(repos)

    date_value = payload.get("date") or dt.date.today()
    if isinstance(date_value, str):
        date_value = dt.date.fromisoformat(date_value)
    time_value = payload.get("time")
    if isinstance(time_value, str):
        time_value = dt.time.fromisoformat(time_value) if time_value.strip() else None

    lines = list(payload.get("lines") or [])
    if len(lines) < 2:
        raise RepositoryError("凭证至少需要两行（一借一贷）")

    base_currency = repos.settings.get_singleton().base_currency
    prepared = _validate_lines(repos, lines, date=date_value, base_currency=base_currency)
    total_minor = sum(line["base_amount_minor"] for line in prepared if line["direction"] == "debit")

    party_id = payload.get("party_id")
    if party_id and repos.parties.get(party_id) is None:
        party_id = None

    closing_service.assert_period_open(repos, date_value)

    tx = repos.transactions.create({
        "date": date_value,
        "time": time_value,
        "type": VOUCHER,
        # 凭证头不指向任何单一账户：N 借 M 贷的腿在子表里
        "account_id": None,
        "to_account_id": None,
        "amount_minor": total_minor,
        "to_amount_minor": 0,
        "currency": base_currency,
        "rate_micro": 1_000_000,
        "base_amount_minor": total_minor,
        "kind": "currency",
        "instrument": "",
        "category": "",
        "party_id": party_id,
        "note": payload.get("note") or "",
        "tag_ids": list(payload.get("tag_ids") or []),
    })

    # 🚨 user_id / ledger_id 必须显式写：VoucherLine 不经 ``before_create``
    # 的自动注入路径（``replace_for`` 直接 ``session.add``），漏写会被
    # ``scope()`` 永久挡在列表外，且不报错 —— JournalLine 栽过同一个坑。
    repos.voucher_lines.replace_for(tx.id, [
        {**line, "user_id": repos.user_id, "ledger_id": repos.ledger_id}
        for line in prepared
    ])

    # 凭证的 N 借 M 贷全部腿挂在同一笔流水上，天然同组 ⇒ 从该笔所在月起算（架构 §4.4）。
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="voucher.create",
        kind=recompute_service.resolve_domain.CREATE,
    )
    report = rebuild_journal(repos, scope)
    return {**voucher_out(repos, tx), **recompute_service.envelope(report)}


def update_voucher(repos: Repositories, tx_id: str, payload: dict) -> dict:
    """编辑凭证：改日期 / 备注 / 凭证行，整批替换子表后重建分录。"""
    require_enterprise_ledger(repos)
    tx = repos.transactions.get_or_404(tx_id, "凭证")
    if tx.type != VOUCHER:
        raise RepositoryError("该流水不是借贷记账凭证", 400)

    date_value = payload.get("date") or tx.date
    if isinstance(date_value, str):
        date_value = dt.date.fromisoformat(date_value)
    time_value = payload.get("time", getattr(tx, "time", None))
    if isinstance(time_value, str):
        time_value = dt.time.fromisoformat(time_value) if time_value.strip() else None

    base_currency = repos.settings.get_singleton().base_currency
    lines = payload.get("lines")
    if lines is not None:
        if len(lines) < 2:
            raise RepositoryError("凭证至少需要两行（一借一贷）")
        prepared = _validate_lines(
            repos, list(lines), date=date_value, base_currency=base_currency,
        )
    else:
        # 不改行时沿用现有行（只改日期 / 备注等头字段）
        prepared = None

    closing_service.assert_period_open(repos, tx.date, date_value)

    total_minor = (
        sum(l["base_amount_minor"] for l in prepared if l["direction"] == "debit")
        if prepared is not None
        else int(tx.amount_minor or 0)
    )

    party_id = payload.get("party_id", tx.party_id)
    if party_id and repos.parties.get(party_id) is None:
        party_id = None

    repos.transactions.update(tx, {
        "date": date_value,
        "time": time_value,
        "amount_minor": total_minor,
        "base_amount_minor": total_minor,
        "party_id": party_id,
        "note": payload.get("note", tx.note or ""),
    })

    old_date = tx.date
    if prepared is not None:
        repos.voucher_lines.replace_for(tx.id, [
            {**line, "user_id": repos.user_id, "ledger_id": repos.ledger_id}
            for line in prepared
        ])

    # 原日期与新日期**都算影响**（PRD AC-2）：改日期要从更早的月份起重算。
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="voucher.update",
        before_periods=(period_of(old_date),),
        after_periods=(period_of(date_value),),
    )
    report = rebuild_journal(repos, scope)
    return {**voucher_out(repos, tx), **recompute_service.envelope(report)}


def delete_voucher(repos: Repositories, tx_id: str) -> dict:
    """删除凭证 —— 与流水同一口径：软删除进回收站，凭证行保留。"""
    require_enterprise_ledger(repos)
    tx = repos.transactions.get_or_404(tx_id, "凭证")
    if tx.type != VOUCHER:
        raise RepositoryError("该流水不是借贷记账凭证", 400)
    closing_service.assert_period_open(repos, tx.date)
    if repos.transactions.soft_delete([tx_id]) == 0:
        raise RepositoryError("该凭证已不在正常流水中（可能已在回收站里）")
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="voucher.delete",
        kind=recompute_service.resolve_domain.DELETE,
        before_periods=(period_of(tx.date),),
    )
    report = rebuild_journal(repos, scope)
    return {
        "id": tx_id,
        "deleted": True,
        "trashed": repos.transactions.trashed_count(),
        **recompute_service.envelope(report),
    }


# ------------------------------------------------------------------
# 读模型
# ------------------------------------------------------------------
def voucher_lines_out(rows: list[VoucherLine]) -> list[dict]:
    """凭证行出参（行序稳定）。"""
    return [
        {
            "accountId": row.account_id,
            "direction": row.direction,
            "amount": from_minor(int(row.amount_minor or 0)),
            "currency": row.currency,
            "rate": from_micro(int(row.rate_micro or 1_000_000)),
            "baseAmount": from_minor(int(row.base_amount_minor or 0)),
            "summary": row.summary or "",
        }
        for row in sorted(rows, key=lambda r: r.line_no)
    ]


def voucher_out(repos: Repositories, tx: Transaction) -> dict:
    """凭证头出参：流水字段 + 凭证行。"""
    return {
        "id": tx.id,
        "date": tx.date.isoformat() if tx.date else None,
        "time": tx.time.isoformat() if getattr(tx, "time", None) else None,
        "type": tx.type,
        "userId": getattr(tx, "user_id", None),
        "amount": from_minor(int(tx.amount_minor or 0)),
        "currency": tx.currency,
        "partyId": tx.party_id,
        "tagIds": [t.id for t in tx.tags],
        "note": tx.note or "",
        "lines": voucher_lines_out(repos.voucher_lines.lines_for(tx.id)),
    }
