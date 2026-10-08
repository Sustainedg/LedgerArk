"""电子衣柜接口（可关停模块路由）。

路由前缀 ``/api/wardrobe``，由 ``main.py`` 经 ``module_runtime`` 挂载。
模块关停时路由**从运行期路由表整段摘掉**（不是运行时 404）—— 与投资 / 待办同款。

本层只做入参校验 + 调服务层 + 返回，业务规则全在 ``modules/wardrobe/services/``。

⚠️ **衣物照片没有专属端点**：它走既有的通用附件接口
（``POST /api/attachments/upload?refType=wardrobe&refId=wr_xxx``），
由 ``services/attachments.py`` 按 ``storage.engine`` 落到云存储默认路径下的
``电子衣柜/`` 子目录（映射见 ``services/storage_providers.REF_TYPE_FOLDERS``）。
不在这里再开一套上传端点 —— 那等于给「同一个附件机制」写第二份实现。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_current_user, get_repos, patch_payload
from ..db.models import User
from ..modules.wardrobe.services import items as item_service
from ..modules.wardrobe.services import tags as tag_service
from ..repositories.repos import Repositories
from ..schemas import WardrobeItemIn, WardrobeItemPatch, WardrobeTagIn, WardrobeTagPatch

router = APIRouter(prefix="/api/wardrobe", tags=["wardrobe"])


# ------------------------------------------------------------------
# 衣柜（聚合读模型）
# ------------------------------------------------------------------
@router.get("", summary="衣柜快照（衣物 + 标签 + 概览 + 枚举字典）")
def wardrobe_snapshot(
    category: str | None = None,
    status: str | None = None,
    # ⚠️ 裸查询参数必须写 Query(alias=...)：multiword 参数写成 tag_id 会被
    # FastAPI 静默忽略（当作不存在），返回全量且不报错。
    tag_id: str | None = Query(default=None, alias="tagId"),
    keyword: str | None = None,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.build_snapshot(
        repos, category=category, status=status, tag_id=tag_id, keyword=keyword,
    )


# ------------------------------------------------------------------
# 衣物
# ------------------------------------------------------------------
@router.get("/items", summary="衣物列表")
def list_items(
    category: str | None = None,
    status: str | None = None,
    tag_id: str | None = Query(default=None, alias="tagId"),
    keyword: str | None = None,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return item_service.list_items(
        repos, category=category, status=status, tag_id=tag_id, keyword=keyword,
    )


@router.get("/items/{item_id}", summary="衣物详情")
def get_item(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.get_item(repos, item_id)


@router.post("/items", status_code=201, summary="新增衣物")
def create_item(
    payload: WardrobeItemIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.create_item(repos, payload.model_dump(by_alias=False))


@router.patch("/items/{item_id}", summary="更新衣物")
def update_item(
    item_id: str,
    payload: WardrobeItemPatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.update_item(repos, item_id, patch_payload(payload))


@router.delete("/items/{item_id}", summary="删除衣物（软删除）")
def delete_item(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.delete_item(repos, item_id)


# ------------------------------------------------------------------
# 标签（季节：秋装 / 冬装 / 夏装 …）
# ------------------------------------------------------------------
@router.get("/tags", summary="衣柜标签列表")
def list_tags(
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return tag_service.list_tags(repos)


@router.post("/tags", status_code=201, summary="新增衣柜标签")
def create_tag(
    payload: WardrobeTagIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return tag_service.create_tag(repos, payload.model_dump(by_alias=False))


@router.patch("/tags/{tag_id}", summary="更新衣柜标签")
def update_tag(
    tag_id: str,
    payload: WardrobeTagPatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return tag_service.update_tag(repos, tag_id, patch_payload(payload))


@router.delete("/tags/{tag_id}", summary="删除衣柜标签（解除关联后删除）")
def delete_tag(
    tag_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return tag_service.delete_tag(repos, tag_id)
