"""分期付款计划接口（可关停模块路由）。

从原 ``routers/installments.py`` 拆出，改为可关停模块路由。
服务层函数仍在 ``modules/personal/services/`` 中，Phase 3~4 再拆到 ``modules/installment/``。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import Field

from ..core.deps import get_repos, patch_payload
from ..repositories.repos import Repositories
from ..schemas import CamelModel, InstallmentIn, InstallmentPatch
from ..modules.personal.services import ledger, state

router = APIRouter(prefix="/api/installments", tags=["installments"])


class PayPeriodIn(CamelModel):
    period: int = Field(ge=1, description="要记账的期数序号")


@router.get("", summary="分期计划列表（含还款计划与汇总）")
def list_installments(
    status: str | None = None,
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    rows = repos.installments.list()
    if status:
        rows = [r for r in rows if r.status == status]
    return [ledger.installment_with_summary(repos, r) for r in rows]


@router.get("/{inst_id}", summary="分期计划详情")
def get_installment(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return state.build_installment_detail(repos, inst_id)


@router.post("", status_code=201, summary="新增分期计划")
def create_installment(payload: InstallmentIn,
                       repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.create_installment(repos, payload.model_dump(by_alias=False))


@router.patch("/{inst_id}", summary="修改分期计划")
def update_installment(inst_id: str, payload: InstallmentPatch,
                       repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_installment(repos, inst_id, patch_payload(payload))


@router.delete("/{inst_id}", summary="删除分期计划（已记账流水保留）")
def delete_installment(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_installment(repos, inst_id)


@router.post("/{inst_id}/pay", summary="记一期")
def pay_period(inst_id: str, payload: PayPeriodIn,
               repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.pay_installment_period(repos, inst_id, payload.period)


@router.post("/{inst_id}/settle", summary="提前结清")
def settle(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.settle_installment(repos, inst_id)


@router.post("/{inst_id}/toggle", summary="切换进行中 / 已结清")
def toggle(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.toggle_installment_status(repos, inst_id)