"""定期交易计划接口（可关停模块路由）。

服务层分两处：

* **共用**的（创建 / 修改 / 删除 / 排期整形）在核心 ``services/plans.py``；
* **定期交易专属**的（执行一期 / 启停 / 跳过本期）在
  ``modules/recurring/services/plans.py``。

路由层是唯一能同时看见核心层和模块层的地方。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_current_user, get_repos, patch_payload
from ..db.models import User
from ..repositories.repos import Repositories
from ..schemas import RecurringIn, RecurringPatch
from ..modules.recurring.services import plans as recurring_service
from ..services import plans as plan_service

router = APIRouter(prefix="/api/recurring", tags=["recurring"])


@router.get("", summary="定期交易计划列表")
def list_recurring(
    status: str | None = None,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    rows = repos.recurring.list()
    if status:
        rows = [r for r in rows if r.status == status]
    return [plan_service.recurring_with_summary(repos, r) for r in rows]


@router.get("/{plan_id}", summary="定期交易计划详情")
def get_recurring(plan_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.build_recurring_detail(repos, plan_id)


@router.post("", status_code=201, summary="新增定期交易计划")
def create_recurring(payload: RecurringIn,
                     _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.create_recurring(repos, payload.model_dump(by_alias=False))


@router.patch("/{plan_id}", summary="修改定期交易计划")
def update_recurring(plan_id: str, payload: RecurringPatch,
                     _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.update_recurring(repos, plan_id, patch_payload(payload))


@router.delete("/{plan_id}", summary="删除定期交易计划（已记账流水保留）")
def delete_recurring(plan_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.delete_recurring(repos, plan_id)


@router.post("/{plan_id}/execute", summary="执行一期")
def execute_period(plan_id: str,
                   _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return recurring_service.execute_recurring_period(repos, plan_id)


@router.post("/{plan_id}/toggle", summary="切换进行中 / 已暂停")
def toggle(plan_id: str,
           _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return recurring_service.toggle_recurring_status(repos, plan_id)


@router.post("/{plan_id}/skip", summary="跳过本期")
def skip_period(plan_id: str,
                _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return recurring_service.skip_recurring_period(repos, plan_id)