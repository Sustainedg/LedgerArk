"""折旧摊销计划接口（可关停模块路由）。

服务层分两处，取决于函数是不是「分期 / 折旧共用」：

* **共用**的（创建 / 修改 / 删除 / 整形）在核心 ``services/plans.py``；
* **折旧专属**的（计提一期 / 切换状态）在
  ``modules/depreciation/services/plans.py``。

两个模块是对称的，路由层是唯一能同时看见两边的地方 —— 所以「列表要按
``kind`` 过滤、创建时要写死 ``kind="depreciation"``」这类**属于本路由**的分派
逻辑留在这里，模块内部对彼此零引用（``modules-no-cross``）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos, patch_payload
from ..repositories.repos import Repositories
from ..schemas import InstallmentIn, InstallmentPatch, PayPeriodIn
from ..modules.depreciation.services import plans as depreciation_service
from ..services import plans as plan_service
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
    return [plan_service.installment_with_summary(repos, r) for r in rows]


@router.get("/{inst_id}", summary="折旧计划详情")
def get_depreciation(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.build_installment_detail(repos, inst_id)


@router.post("", status_code=201, summary="新增折旧计划")
def create_depreciation(payload: InstallmentIn,
                        repos: Repositories = Depends(get_repos)) -> dict:
    data = payload.model_dump(by_alias=False)
    data["kind"] = "depreciation"
    return plan_service.create_installment(repos, data)


@router.patch("/{inst_id}", summary="修改折旧计划")
def update_depreciation(inst_id: str, payload: InstallmentPatch,
                        repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.update_installment(repos, inst_id, patch_payload(payload))


@router.delete("/{inst_id}", summary="删除折旧计划（已计提流水保留）")
def delete_depreciation(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.delete_installment(repos, inst_id)


@router.post("/{inst_id}/accrue", summary="计提一期")
def accrue_period(inst_id: str, payload: PayPeriodIn,
                  repos: Repositories = Depends(get_repos)) -> dict:
    return depreciation_service.accrue_depreciation_period(repos, inst_id, payload.period)


@router.post("/{inst_id}/toggle", summary="切换进行中 / 已提完")
def toggle(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return depreciation_service.toggle_depreciation_status(repos, inst_id)
