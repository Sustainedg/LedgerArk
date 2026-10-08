"""资产管理接口（可关停模块路由）。

路由前缀 ``/api/assets``，由 ``main.py`` 经 ``module_runtime`` 挂载。
模块关停时路由**从运行期路由表整段摘掉**（不是运行时 404）—— 与投资 / 衣柜同款。

本层只做入参校验 + 调服务层 + 返回，业务规则全在 ``modules/assets/services/``。

🚨 每一条路径都**不读写任何账务表**：资产不是科目，购入价不生成流水。
   把「买车的钱」记成一笔支出请走流水页 —— 两件事刻意不联动。

⚠️ **资产附件没有专属端点**：它走既有的通用附件接口
（``POST /api/attachments/upload?refType=asset&refId=as_xxx``），
由 ``services/attachments.py`` 按 ``storage.engine`` 落到云存储默认路径下的
``资产管理/`` 子目录（映射见 ``services/storage_providers.REF_TYPE_FOLDERS``）。
不在这里再开一套上传端点 —— 那等于给「同一个附件机制」写第二份实现。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_current_user, get_repos, patch_payload
from ..db.models import User
from ..modules.assets.services import categories as category_service
from ..modules.assets.services import items as item_service
from ..repositories.repos import Repositories
from ..schemas import AssetCategoryIn, AssetCategoryPatch, AssetItemIn, AssetItemPatch

router = APIRouter(prefix="/api/assets", tags=["assets"])


# ------------------------------------------------------------------
# 资产（聚合读模型）
# ------------------------------------------------------------------
@router.get("", summary="资产快照（资产 + 分类 + 概览 + 枚举字典）")
def assets_snapshot(
    category_id: str | None = Query(default=None, alias="categoryId"),
    status: str | None = None,
    keyword: str | None = None,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.build_snapshot(
        repos, category_id=category_id, status=status, keyword=keyword,
    )


# ------------------------------------------------------------------
# 资产
# ------------------------------------------------------------------
@router.get("/items", summary="资产列表")
def list_items(
    category_id: str | None = Query(default=None, alias="categoryId"),
    status: str | None = None,
    keyword: str | None = None,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return item_service.list_items(
        repos, category_id=category_id, status=status, keyword=keyword,
    )


@router.get("/items/{item_id}", summary="资产详情")
def get_item(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.get_item(repos, item_id)


@router.post("/items", status_code=201, summary="新增资产")
def create_item(
    payload: AssetItemIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.create_item(repos, payload.model_dump(by_alias=False))


@router.patch("/items/{item_id}", summary="更新资产")
def update_item(
    item_id: str,
    payload: AssetItemPatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.update_item(repos, item_id, patch_payload(payload))


@router.delete("/items/{item_id}", summary="删除资产（软删除）")
def delete_item(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.delete_item(repos, item_id)


# ------------------------------------------------------------------
# 分类（房产 / 汽车 / 数码 …，用户可自建）
# ------------------------------------------------------------------
@router.get("/categories", summary="资产分类列表")
def list_categories(
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return category_service.list_categories(repos)


@router.post("/categories", status_code=201, summary="新增资产分类")
def create_category(
    payload: AssetCategoryIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return category_service.create_category(repos, payload.model_dump(by_alias=False))


@router.patch("/categories/{category_id}", summary="更新资产分类")
def update_category(
    category_id: str,
    payload: AssetCategoryPatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return category_service.update_category(repos, category_id, patch_payload(payload))


@router.delete("/categories/{category_id}", summary="删除资产分类（仍有资产在用则拒绝）")
def delete_category(
    category_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return category_service.delete_category(repos, category_id)
