# AI生成
"""借贷记账凭证接口（企业账本「记一笔」）。

路由层薄到能一眼看完：收参（Pydantic）→ 调服务 → 返回 dict。
异常只抛 ``RepositoryError``，由 ``main.py`` 的全局处理器翻译成 400/404。

凭证的增删改走本路由；**读取**复用流水列表（``GET /api/transactions?type=voucher``
带出 ``lines``），凭证号复用 ``services.journal.voucher_numbers`` —— 凭证头
就是一条流水，没必要另开一套列表口径。

⚠️ **本模块不自带** ``routers/`` 子包，路由一律写在核心 ``routers/`` 下、
由 ``main.py`` 统一挂载 —— 与投资 / 收入分摊等模块同一条硬约定。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos, patch_payload
from ..repositories.repos import Repositories
from ..schemas import VoucherIn
from ..modules.enterprise.services import vouchers

router = APIRouter(prefix="/api/vouchers", tags=["vouchers"])


@router.post("", status_code=201, summary="记一张借贷凭证（N 借 M 贷）")
def create_voucher(
    payload: VoucherIn,
    repos: Repositories = Depends(get_repos),
) -> dict:
    return vouchers.create_voucher(repos, payload.model_dump(by_alias=False))


@router.patch("/{tx_id}", summary="修改凭证（日期 / 备注 / 凭证行整批替换）")
def update_voucher(
    tx_id: str,
    payload: VoucherIn,
    repos: Repositories = Depends(get_repos),
) -> dict:
    return vouchers.update_voucher(repos, tx_id, payload.model_dump(by_alias=False))


@router.delete("/{tx_id}", summary="删除凭证（软删除进回收站）")
def delete_voucher(tx_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return vouchers.delete_voucher(repos, tx_id)
