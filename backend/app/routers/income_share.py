"""收入分摊接口（可关停模块路由）。

路由层薄到能一眼看完：收参（Pydantic）→ 调服务 → 返回 dict。
异常只抛 ``RepositoryError``，由 ``main.py`` 的全局处理器翻译成 400/404。

⚠️ **本模块不自带** ``routers/`` 子包，路由一律写在核心 ``routers/`` 下、
由 ``main.py`` 统一挂载 —— 与投资 / 定期交易等模块同一条硬约定。

对应的会计动作（每一笔都在服务层落成流水 + 重建分录，本层不碰账）::

    收款（建计划时立即）  借 银行存款1200 / 贷 合同负债 1200
    每期摊销（到期自动）  借 合同负债  100 / 贷 主营业务收入  100
    提前终止退款          借 合同负债剩余 / 贷 银行存款剩余
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_current_user, get_repos, patch_payload
from ..db.models import User
from ..repositories.repos import Repositories
from ..schemas import (
    IncomeShareExecuteIn,
    IncomeShareIn,
    IncomeSharePatch,
    IncomeShareTerminateIn,
)
from ..modules.income_share.services import (
    build_list,
    create_plan,
    delete_plan,
    execute_period,
    get_detail,
    terminate_plan,
    update_plan,
)

router = APIRouter(prefix="/api/income-share", tags=["income_share"])


@router.get("", summary="收入分摊聚合（概览 + 计划列表 + 期数明细）")
def list_income_shares(
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return build_list(repos)


@router.get("/{plan_id}", summary="收入分摊计划详情（含每期凭证编号）")
def get_income_share(
    plan_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return get_detail(repos, plan_id)


@router.post("", status_code=201, summary="新建分摊计划（并立即生成收款凭证）")
def create_income_share(
    payload: IncomeShareIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return create_plan(repos, payload.model_dump(by_alias=False))


@router.patch("/{plan_id}", summary="修改分摊计划（仅名称 / 客户 / 备注）")
def update_income_share(
    plan_id: str,
    payload: IncomeSharePatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return update_plan(repos, plan_id, patch_payload(payload))


@router.post("/{plan_id}/execute", summary="执行一期摊销（手动立即执行）")
def execute_income_share(
    plan_id: str,
    payload: IncomeShareExecuteIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """不传 ``period`` 就执行**最早那个未执行**的期次。

    这是「手动立即执行本期」的后端：它取的是「该做的那一期」，而不是
    「今天对应的那一期」—— 后者在提前结账的场景下取不到（今天还没到期），
    用户就永远无法手动补上一期。
    """
    return execute_period(repos, plan_id, payload.period)


@router.post("/{plan_id}/terminate", summary="提前终止（作废剩余期次，可选退款）")
def terminate_income_share(
    plan_id: str,
    payload: IncomeShareTerminateIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return terminate_plan(repos, plan_id, payload.model_dump(by_alias=False))


@router.delete("/{plan_id}", summary="删除分摊计划（已记账流水保留）")
def delete_income_share(
    plan_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return delete_plan(repos, plan_id)
