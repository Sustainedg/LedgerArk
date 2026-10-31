# AI生成
"""发票管理的写操作与读模型（企业账本专属）。

三种发票类型：
  * ``sales``    —— 销项发票（我方开给客户）
  * ``purchase`` —— 进项发票（供应商开给我方）
  * ``expense``  —— 费用小票（日常消费 / 报销凭证）

发票是**独立的业务登记**，不直接写流水 / 分录 —— 它是原始凭证的数字化归档。
可关联到已记账的流水（``transaction_id``），也可以独立存在。

与借贷凭证（``vouchers.py``）同一模块（``modules/enterprise``），同一守卫：
仅企业 / 团队账本可用，个人账本回 400。

金额三段式：``amount``（不含税）+ ``tax_amount``（税额）= ``total_amount``
（价税合计）。服务层负责：
  1. 给了 ``tax_rate`` 时自动算 ``tax_amount`` 与 ``total_amount``；
  2. 三者全给时校验 ``amount + tax_amount == total_amount``（容差 1 分）。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ....db.models import Invoice
from ....domain.money import from_minor, to_minor, to_micro
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ..domain.invoices import resolve_amounts
from .vouchers import require_enterprise_ledger


#: 发票类型 → 中文标签。
KIND_LABELS: dict[str, str] = {
    "sales": "销项发票",
    "purchase": "进项发票",
    "expense": "费用小票",
}

#: 发票状态 → 中文标签。
STATUS_LABELS: dict[str, str] = {
    "draft": "草稿",
    "verified": "已验证",
    "void": "作废",
}


def _ledger_kind(repos: Repositories) -> str:
    """当前账本的 kind（与 vouchers.py 同一手法）。"""
    ledger = repos.ledgers.get(repos.ledger_id) if repos.ledger_id else None
    return getattr(ledger, "kind", None) or "personal"


def _resolve_amounts(payload: dict) -> dict:
    """金额三段式推导与校验 —— 调用 domain 层纯函数，转写异常。

    domain 层（``modules/enterprise/domain/invoices.py::resolve_amounts``）
    是纯函数、零 IO，抛 ``ValueError``；本层捕获后转写为 ``RepositoryError``
    （由 ``main.py`` 全局处理器翻译成 400）。
    """
    try:
        return resolve_amounts(payload)
    except ValueError as e:
        raise RepositoryError(str(e)) from e


def _validate_party(repos: Repositories, party_id: str | None) -> str | None:
    """交易对象存在性校验。"""
    if party_id and repos.parties.get(party_id) is None:
        return None
    return party_id


def _validate_account(repos: Repositories, account_id: str | None) -> str | None:
    """关联科目存在性校验。"""
    if account_id and repos.accounts.get(account_id) is None:
        return None
    return account_id


def create_invoice(repos: Repositories, payload: dict) -> dict:
    """录入一张发票。"""
    require_enterprise_ledger(repos)

    kind = payload.get("kind")
    if kind not in KIND_LABELS:
        raise RepositoryError("发票类型必须是 sales / purchase / expense")

    issue_date = payload.get("issue_date") or dt.date.today()
    if isinstance(issue_date, str):
        issue_date = dt.date.fromisoformat(issue_date)

    amounts = _resolve_amounts(payload)
    party_id = _validate_party(repos, payload.get("party_id"))
    account_id = _validate_account(repos, payload.get("account_id"))

    status = payload.get("status") or "draft"
    if status not in STATUS_LABELS:
        raise RepositoryError("发票状态必须是 draft / verified / void")

    inv = repos.invoices.create({
        "kind": kind,
        "invoice_number": (payload.get("invoice_number") or "").strip(),
        "invoice_code": (payload.get("invoice_code") or "").strip(),
        "issue_date": issue_date,
        "party_id": party_id,
        **amounts,
        "currency": payload.get("currency") or "CNY",
        "account_id": account_id,
        "transaction_id": payload.get("transaction_id"),
        "category": (payload.get("category") or "").strip(),
        "status": status,
        "note": payload.get("note") or "",
        "attachment_id": payload.get("attachment_id"),
    })
    return invoice_out(repos, inv)


def update_invoice(repos: Repositories, inv_id: str, payload: dict) -> dict:
    """编辑发票。"""
    require_enterprise_ledger(repos)
    inv = repos.invoices.get_or_404(inv_id, "发票")

    data: dict = {}
    if "kind" in payload:
        if payload["kind"] not in KIND_LABELS:
            raise RepositoryError("发票类型必须是 sales / purchase / expense")
        data["kind"] = payload["kind"]
    if "invoice_number" in payload:
        data["invoice_number"] = (payload["invoice_number"] or "").strip()
    if "invoice_code" in payload:
        data["invoice_code"] = (payload["invoice_code"] or "").strip()
    if "issue_date" in payload:
        d = payload["issue_date"]
        if isinstance(d, str):
            d = dt.date.fromisoformat(d) if d.strip() else inv.issue_date
        if d is not None:
            data["issue_date"] = d
    if "party_id" in payload:
        data["party_id"] = _validate_party(repos, payload["party_id"])
    if "account_id" in payload:
        data["account_id"] = _validate_account(repos, payload["account_id"])
    if "transaction_id" in payload:
        data["transaction_id"] = payload["transaction_id"]
    if "category" in payload:
        data["category"] = (payload["category"] or "").strip()
    if "status" in payload:
        if payload["status"] not in STATUS_LABELS:
            raise RepositoryError("发票状态必须是 draft / verified / void")
        data["status"] = payload["status"]
    if "note" in payload:
        data["note"] = payload["note"] or ""
    if "attachment_id" in payload:
        data["attachment_id"] = payload["attachment_id"]
    if "currency" in payload:
        data["currency"] = payload["currency"] or "CNY"

    # 金额字段任一出现就重新推导
    amount_keys = {"amount", "tax_amount", "total_amount", "tax_rate"}
    if amount_keys & set(payload):
        merged = {
            "amount": payload.get("amount", from_minor(int(inv.amount_minor or 0))),
            "tax_amount": payload.get("tax_amount", from_minor(int(inv.tax_amount_minor or 0))),
            "total_amount": payload.get("total_amount", from_minor(int(inv.total_amount_minor or 0))),
            "tax_rate": payload.get("tax_rate"),
        }
        if merged["tax_rate"] is None and int(inv.tax_rate_micro or 0) > 0:
            merged["tax_rate"] = from_minor(int(inv.tax_rate_micro or 0))  # fallback
        data.update(_resolve_amounts(merged))

    repos.invoices.update(inv, data)
    return invoice_out(repos, inv)


def delete_invoice(repos: Repositories, inv_id: str) -> dict:
    """删除发票（软删除）。"""
    require_enterprise_ledger(repos)
    inv = repos.invoices.get_or_404(inv_id, "发票")
    if repos.invoices.soft_delete([inv_id]) == 0:
        raise RepositoryError("该发票已不在正常列表中（可能已删除）")
    return {"id": inv_id, "deleted": True}


# ------------------------------------------------------------------
# 读模型
# ------------------------------------------------------------------
def invoice_out(repos: Repositories, inv: Invoice) -> dict:
    """发票出参。"""
    party_name = ""
    if inv.party_id:
        party = repos.parties.get(inv.party_id)
        if party:
            party_name = party.name

    account_name = ""
    if inv.account_id:
        account = repos.accounts.get(inv.account_id)
        if account:
            account_name = account.name

    return {
        "id": inv.id,
        "kind": inv.kind,
        "kindLabel": KIND_LABELS.get(inv.kind, inv.kind),
        "invoiceNumber": inv.invoice_number or "",
        "invoiceCode": inv.invoice_code or "",
        "issueDate": inv.issue_date.isoformat() if inv.issue_date else None,
        "partyId": inv.party_id,
        "partyName": party_name,
        "amount": from_minor(int(inv.amount_minor or 0)),
        "taxAmount": from_minor(int(inv.tax_amount_minor or 0)),
        "totalAmount": from_minor(int(inv.total_amount_minor or 0)),
        "taxRate": from_minor(int(inv.tax_rate_micro or 0)),
        "currency": inv.currency,
        "accountId": inv.account_id,
        "accountName": account_name,
        "transactionId": inv.transaction_id,
        "category": inv.category or "",
        "status": inv.status,
        "statusLabel": STATUS_LABELS.get(inv.status, inv.status),
        "note": inv.note or "",
        "attachmentId": inv.attachment_id,
        "createdAt": inv.created_at.isoformat() if inv.created_at else None,
    }


def invoices_out(repos: Repositories, rows: list[Invoice]) -> list[dict]:
    """发票列表出参。"""
    return [invoice_out(repos, r) for r in rows]
