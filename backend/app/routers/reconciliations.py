"""对账接口。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos, patch_payload
from ..domain.cycles import cycle_of
from ..repositories.repos import Repositories
from ..schemas import ReconciliationIn, ReconciliationPatch
from ..services import ledger
from ..services.serializers import reconciliation_out

router = APIRouter(prefix="/api/reconciliations", tags=["reconciliations"])


def _enrich(repos: Repositories, rows: list) -> list[dict]:
    """附上「对账日所属账单周期」——周期推算属业务逻辑，放后端算。"""
    accounts = {a.id: a for a in repos.accounts.list()}
    out = []
    for row in rows:
        data = reconciliation_out(row)
        account = accounts.get(row.account_id)
        if account is not None:
            cycle = cycle_of(account, row.date)
            data["cycle"] = cycle.to_dict()
            data["accountName"] = account.name
            data["accountIcon"] = account.icon
            data["currency"] = account.currency
            data["isLiability"] = account.type in {"credit", "loan"}
        else:
            data["cycle"] = None
        out.append(data)
    return out


@router.get("", summary="对账记录列表（含所属账单周期）")
def list_reconciliations(
    account_id: str | None = None,
    status: str | None = None,
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    rows = repos.reconciliations.list()
    if account_id:
        rows = [r for r in rows if r.account_id == account_id]
    if status:
        rows = [r for r in rows if r.status == status]
    return _enrich(repos, rows)


@router.get("/{recon_id}", summary="对账记录详情")
def get_reconciliation(recon_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return reconciliation_out(repos.reconciliations.get_or_404(recon_id, "对账记录"))


@router.post("", status_code=201, summary="新建对账（自动计算系统账面与差异）")
def create_reconciliation(payload: ReconciliationIn,
                          repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.create_reconciliation(repos, payload.model_dump(by_alias=False))


@router.patch("/{recon_id}", summary="修改对账记录")
def update_reconciliation(recon_id: str, payload: ReconciliationPatch,
                          repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_reconciliation(repos, recon_id, patch_payload(payload))


@router.delete("/{recon_id}", summary="删除对账记录")
def delete_reconciliation(recon_id: str,
                          repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_reconciliation(repos, recon_id)


@router.post("/{recon_id}/adjust", summary="按差异生成对账调整流水")
def adjust_reconciliation(recon_id: str,
                          repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.adjust_reconciliation(repos, recon_id)
