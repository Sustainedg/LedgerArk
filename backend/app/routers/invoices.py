# AI生成
"""发票管理接口（企业账本专属）。

路由层薄到能一眼看完：收参（Pydantic）→ 调服务 → 返回 dict。
异常只抛 ``RepositoryError``，由 ``main.py`` 的全局处理器翻译成 400/404。

与借贷凭证（``routers/vouchers.py``）同一条约定：路由写在核心 ``routers/``
下、由 ``main.py`` 统一挂载。发票是企业账本的常驻功能（不是可关停模块），
守卫在服务层用 ``require_enterprise_ledger`` 把关（个人账本 → 400）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_repos, patch_payload
from ..repositories.repos import Repositories
from ..schemas import InvoiceIn, InvoicePatch
from ..modules.enterprise.services import invoices

router = APIRouter(prefix="/api/invoices", tags=["invoices"])


@router.get("", summary="发票列表（按类型 / 状态筛选）")
def list_invoices(
    kind: str | None = Query(None, description="发票类型：sales / purchase / expense"),
    status: str | None = Query(None, description="状态：draft / verified / void"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    from ..db.models import Invoice
    filters = []
    if kind:
        filters.append(Invoice.kind == kind)
    if status:
        filters.append(Invoice.status == status)
    rows = repos.invoices.list(filters=filters)
    return {"items": invoices.invoices_out(repos, rows), "total": len(rows)}


@router.post("", status_code=201, summary="录入一张发票")
def create_invoice(
    payload: InvoiceIn,
    repos: Repositories = Depends(get_repos),
) -> dict:
    return invoices.create_invoice(repos, payload.model_dump(by_alias=False))


@router.get("/{inv_id}", summary="发票详情")
def get_invoice(inv_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    inv = repos.invoices.get_or_404(inv_id, "发票")
    return invoices.invoice_out(repos, inv)


@router.patch("/{inv_id}", summary="编辑发票")
def update_invoice(
    inv_id: str,
    payload: InvoicePatch,
    repos: Repositories = Depends(get_repos),
) -> dict:
    return invoices.update_invoice(repos, inv_id, payload.model_dump(by_alias=False, exclude_unset=True))


@router.delete("/{inv_id}", summary="删除发票（软删除）")
def delete_invoice(inv_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return invoices.delete_invoice(repos, inv_id)
