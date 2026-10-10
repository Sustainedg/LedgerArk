"""分期付款计划接口（可关停模块路由）。

服务层分两处，取决于函数是不是「分期 / 折旧共用」：

* **共用**的（创建 / 修改 / 删除 / 整形）在核心 ``services/plans.py``
  —— 判据是「两家共用 ⇒ 下沉核心层」，否则两家必有一家要 import 另一家；
* **分期专属**的（记一期 / 提前结清 / 切换状态）在
  ``modules/installment/services/plans.py``。

两个模块是对称的，路由层是唯一能同时看见两边的地方 —— 所以「列表要按 ``kind``
过滤、创建时要写死 ``kind="payment"``」这类**属于本路由**的分派逻辑留在这里，
模块内部对彼此零引用（``modules-no-cross``）。

2026-09-30 完成拆分（此前两者都住在 ``modules/personal/services/``）；
同日补齐与折旧侧对称的两处守卫：① 列表按 ``kind`` 过滤（此前折旧计划会混进
``GET /api/installments``，直接渲染在「分期」页上）；② 三个写操作校验计划种类
（见 ``services/plans.py::require_plan_kind``）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos, patch_payload
from ..repositories.repos import Repositories
from ..schemas import InstallmentIn, InstallmentPatch, PayPeriodIn, SettleIn
from ..modules.installment.services import plans as installment_service
from ..services import plans as plan_service
from ..services.plans import kind_of

router = APIRouter(prefix="/api/installments", tags=["installments"])


@router.get("", summary="分期计划列表（含还款计划与汇总）")
def list_installments(
    status: str | None = None,
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    rows = [
        r for r in repos.installments.list()
        if kind_of(r) == "payment"
    ]
    if status:
        rows = [r for r in rows if r.status == status]
    return [plan_service.installment_with_summary(repos, r) for r in rows]


@router.get("/{inst_id}", summary="分期计划详情")
def get_installment(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.build_installment_detail(repos, inst_id)


@router.post("", status_code=201, summary="新增分期计划")
def create_installment(payload: InstallmentIn,
                       repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.create_installment(repos, payload.model_dump(by_alias=False))


@router.patch("/{inst_id}", summary="修改分期计划")
def update_installment(inst_id: str, payload: InstallmentPatch,
                       repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.update_installment(repos, inst_id, patch_payload(payload))


@router.delete("/{inst_id}", summary="删除分期计划（已记账流水保留）")
def delete_installment(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return plan_service.delete_installment(repos, inst_id)


@router.post("/{inst_id}/pay", summary="记一期（可填实际金额）")
def pay_period(inst_id: str, payload: PayPeriodIn,
               repos: Repositories = Depends(get_repos)) -> dict:
    """记一期。``principal`` / ``fee`` 为**实际金额覆盖**（按银行账单填）。

    覆盖只改这一期的流水与剩余本金，后续期由 ``plan_rows`` 按实际余额自动重算；
    计划本身（利率 / 期数 / 还款方式）永远按合同口径不被改写。
    """
    return installment_service.pay_installment_period(
        repos, inst_id, payload.period, payload.principal, payload.fee)


@router.post("/{inst_id}/settle", summary="提前结清（可填实际金额）")
def settle(inst_id: str, payload: SettleIn | None = None,
           repos: Repositories = Depends(get_repos)) -> dict:
    """提前结清。``amount`` = 银行实际结清金额，缺省按计划余额算。"""
    return installment_service.settle_installment(
        repos, inst_id, payload.amount if payload else None)


@router.post("/{inst_id}/toggle", summary="切换进行中 / 已结清")
def toggle(inst_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return installment_service.toggle_installment_status(repos, inst_id)
