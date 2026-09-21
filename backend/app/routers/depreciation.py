"""折旧摊销计划接口（可关停模块路由）。

Phase 4 填充计提等业务端点。服务层函数仍在 ``modules/personal/services/`` 中。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos, patch_payload
from ..repositories.repos import Repositories
from ..schemas import InstallmentIn, InstallmentPatch, PayPeriodIn
from ..modules.personal.services import ledger, state
from ..services.plans import kind_of

router = APIRouter(prefix="/api/depreciations", tags=["depreciations"])


@router.get("", summary="折旧计划列表（含计提计划与汇总）")
def list_depreciations(
    status: str | None = None,
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    rows = [
        r for r in repos.installments.list()
        if kind_of(r) == "depreciation"
    ]
    if status:
        rows = [r for r in rows if r.status == status]
    return [ledger.installment_with_summary(repos, r) for r in rows]


@router.get("/{inst_id}", summary="折旧计划详情")
def get_depreciation(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return state.build_installment_detail(repos, inst_id)


@router.post("", status_code=201, summary="新增折旧计划")
def create_depreciation(payload: InstallmentIn,
                        repos: Repositories = Depends(get_repos)) -> dict:
    data = payload.model_dump(by_alias=False)
    data["kind"] = "depreciation"
    return ledger.create_installment(repos, data)


@router.patch("/{inst_id}", summary="修改折旧计划")
def update_depreciation(inst_id: str, payload: InstallmentPatch,
                        repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_installment(repos, inst_id, patch_payload(payload))


@router.delete("/{inst_id}", summary="删除折旧计划（已计提流水保留）")
def delete_depreciation(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_installment(repos, inst_id)


@router.post("/{inst_id}/accrue", summary="计提一期")
def accrue_period(inst_id: str, payload: PayPeriodIn,
                  repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.accrue_depreciation_period(repos, inst_id, payload.period)


@router.post("/{inst_id}/toggle", summary="切换进行中 / 已提完")
def toggle(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.toggle_depreciation_status(repos, inst_id)
