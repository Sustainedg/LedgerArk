"""电子衣柜接口（可关停模块路由）—— 相册模型。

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
from ..modules.wardrobe.services import outfits as outfit_service
from ..modules.wardrobe.services import photos as photo_service
from ..modules.wardrobe.services import settings as settings_service
from ..modules.wardrobe.services import types as type_service
from ..repositories.repos import Repositories
from ..schemas import (
    WardrobeItemIn,
    WardrobeItemPatch,
    WardrobeOutfitIn,
    WardrobeOutfitPatch,
    WardrobeSettingsPatch,
    WardrobeTypeIn,
    WardrobeTypePatch,
)

router = APIRouter(prefix="/api/wardrobe", tags=["wardrobe"])


# ------------------------------------------------------------------
# 衣柜（聚合读模型）
# ------------------------------------------------------------------
@router.get("", summary="衣柜快照（衣物 + 类型 + 搭配 + 概览 + 枚举字典）")
def wardrobe_snapshot(
    slot: str | None = None,
    type_id: str | None = Query(default=None, alias="typeId"),
    season: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.build_snapshot(
        repos, slot=slot, type_id=type_id, season=season, status=status,
        keyword=keyword,
    )


# ------------------------------------------------------------------
# 衣物（相册卡片：一张照片 = 一条衣物）
# ------------------------------------------------------------------
@router.get("/items", summary="衣物列表")
def list_items(
    slot: str | None = None,
    type_id: str | None = Query(default=None, alias="typeId"),
    season: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return item_service.list_items(
        repos, slot=slot, type_id=type_id, season=season, status=status,
        keyword=keyword,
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


@router.delete("/items/{item_id}", summary="删除衣物（软删除，并从搭配里摘掉）")
def delete_item(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.delete_item(repos, item_id)


# ------------------------------------------------------------------
# 衣柜专属设置（照片统一规格）—— 只属于电子衣柜，不在全局设置中心
# ------------------------------------------------------------------
@router.get("/settings", summary="衣柜设置（照片统一规格）")
def get_wardrobe_settings(
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return settings_service.get_settings(repos)


@router.put("/settings", summary="更新衣柜设置（PATCH 语义）")
def update_wardrobe_settings(
    payload: WardrobeSettingsPatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return settings_service.update_settings(repos, patch_payload(payload))


# ------------------------------------------------------------------
# 照片归一化：抠图 + 统一尺寸（上传成功后由前端紧接着调用一次）
# ------------------------------------------------------------------
@router.post(
    "/attachments/{attachment_id}/normalize",
    summary="衣柜照片规格化（自动抠图 + 统一为正方形白底）",
)
def normalize_wardrobe_photo(
    attachment_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return photo_service.normalize_attachment(repos, attachment_id)


# ------------------------------------------------------------------
# 类型目录（T恤 / 衬衫 / 运动鞋 …，用户可自建，挂在槽位下）
# ------------------------------------------------------------------
@router.get("/types", summary="衣柜类型列表（带 usageCount）")
def list_types(
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return type_service.list_types(repos)


@router.post("/types", status_code=201, summary="新增衣柜类型")
def create_type(
    payload: WardrobeTypeIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return type_service.create_type(repos, payload.model_dump(by_alias=False))


@router.patch("/types/{type_id}", summary="更新衣柜类型")
def update_type(
    type_id: str,
    payload: WardrobeTypePatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return type_service.update_type(repos, type_id, patch_payload(payload))


@router.delete("/types/{type_id}", summary="删除衣柜类型（在用时 400）")
def delete_type(
    type_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return type_service.delete_type(repos, type_id)


# ------------------------------------------------------------------
# 搭配（上装 + 下装 + 鞋子 + 外套 固定四位置）
# ------------------------------------------------------------------
@router.get("/outfits", summary="搭配列表（三件套位置解析成卡片摘要）")
def list_outfits(
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return outfit_service.list_outfits(repos)


@router.get("/outfits/{outfit_id}", summary="搭配详情")
def get_outfit(
    outfit_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return outfit_service.get_outfit(repos, outfit_id)


@router.post("/outfits", status_code=201, summary="新增搭配")
def create_outfit(
    payload: WardrobeOutfitIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return outfit_service.create_outfit(repos, payload.model_dump(by_alias=False))


@router.patch("/outfits/{outfit_id}", summary="更新搭配")
def update_outfit(
    outfit_id: str,
    payload: WardrobeOutfitPatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return outfit_service.update_outfit(repos, outfit_id, patch_payload(payload))


@router.delete("/outfits/{outfit_id}", summary="删除搭配（软删除）")
def delete_outfit(
    outfit_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return outfit_service.delete_outfit(repos, outfit_id)
