"""资产管理接口（可关停模块路由）。

路由前缀 ``/api/assets``，由 ``main.py`` 经 ``module_runtime`` 挂载。
模块关停时路由**从运行期路由表整段摘掉**（不是运行时 404）—— 与投资 / 衣柜同款。

本层只做入参校验 + 调服务层 + 返回，业务规则全在 ``modules/assets/services/``。

🚨 每一条路径都**不读写任何账务表**：资产不是科目，购入价不生成流水。
   把「买车的钱」记成一笔支出请走流水页 —— 两件事刻意不联动。

⚠️ **附件「文件」没有专属端点**：文件流走既有的通用附件接口
（``POST /api/attachments/upload?refType=asset&refId=as_xxx``），
由 ``services/attachments.py`` 按 ``storage.engine`` 落到云存储默认路径下的
``资产管理/`` 子目录（映射见 ``services/storage_providers.REF_TYPE_FOLDERS``）。
不在这里再开一套上传端点 —— 那等于给「同一个附件机制」写第二份实现。

   但「附件的**分组**」是本模块自己的概念（合同 / 发票 / 保单…），所以
   ``/items/{id}/albums`` 这几个端点归本模块：它们只写 ``asset_albums`` 与
   ``attachments.album_id``，不碰文件流。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query

from ..core.deps import get_current_user, get_repos, patch_payload
from ..db.models import User
from ..modules.assets.services import albums as album_service
from ..modules.assets.services import categories as category_service
from ..modules.assets.services import items as item_service
from ..modules.assets.services import links as link_service
from ..modules.assets.services import rules as rule_service
from ..repositories.repos import Repositories
from ..schemas import (
    AssetAlbumIn,
    AssetAlbumPatch,
    AssetCategoryIn,
    AssetLinkRuleIn,
    AssetLinkRulePatch,
    AssetPurgeIn,
    AssetCategoryPatch,
    AssetItemIn,
    AssetItemPatch,
)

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
# ------------------------------------------------------------------
# 回收站
# ------------------------------------------------------------------
# 🚨 `/trash` **必须声明在 `/items/{item_id}` 之前** —— 否则 "trash" 会被
#    当成 item_id 匹配走（路径参数吃掉它），端点形同虚设。
#    项目里 `/api/transactions/trash` 有同样的坑与同样的解法。
@router.get("/trash", summary="回收站列表（已软删除的资产）")
def list_asset_trash(
    q: str | None = Query(None, description="关键字：名称 / 位置 / 标识"),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.build_trash_page(repos, keyword=q)


@router.post("/trash/restore", summary="从回收站恢复资产")
def restore_asset_items(
    payload: dict = Body(...),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.restore_items(repos, payload.get("ids"))


@router.post("/trash/purge", summary="彻底删除回收站资产（不可恢复）")
def purge_asset_items(
    payload: AssetPurgeIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return item_service.purge_items(
        repos, payload.model_dump(by_alias=False).get("ids"),
        all_rows=bool(payload.all),
    )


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


# ------------------------------------------------------------------
# 附件分组（合同 / 发票 / 保单 …，每件资产各建一套，用户可自建）
# ------------------------------------------------------------------
#: ⚠️ 路径里 ``itemId`` 必填 —— 分组是**挂在某件资产下**的（``asset_albums.asset_id``
#: 必填），不接受「不带资产的分组」。作用域判定在服务层（``get_or_404`` 叠加
#: user_id / ledger_id），所以传别人的 itemId 会得到 404 而不是空列表。
@router.get("/items/{item_id}/albums", summary="某件资产的附件分组列表")
def list_albums(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return album_service.list_albums(repos, item_id)


@router.post("/items/{item_id}/albums", status_code=201, summary="新增附件分组")
def create_album(
    item_id: str,
    payload: AssetAlbumIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return album_service.create_album(repos, item_id, payload.model_dump(by_alias=False))


@router.patch("/albums/{album_id}", summary="更新附件分组（改名 / 改图标 / 改排序）")
def update_album(
    album_id: str,
    payload: AssetAlbumPatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return album_service.update_album(repos, album_id, patch_payload(payload))


@router.delete("/albums/{album_id}", summary="删除附件分组（其下附件回落为未分类）")
def delete_album(
    album_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return album_service.delete_album(repos, album_id)


# ------------------------------------------------------------------
# 附件换组（把某个文件从「合同」挪到「发票」）
# ------------------------------------------------------------------
#: ⚠️ 路径**必须带 itemId**：这不只是个「改个标签」的操作，服务层要拿它校验
#:    「这个附件确实属于这件资产」+「目标分组也属于这件资产」——
#:    核心附件层不认识分组表，校验不了，少了这层就是越权。
@router.patch(
    "/items/{item_id}/attachments/{attachment_id}/album",
    summary="把附件移到某个分组（albumId 传空 = 未分类）",
)
def move_attachment(
    item_id: str,
    attachment_id: str,
    payload: dict = Body(...),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return album_service.move_attachment(
        repos, item_id, attachment_id, payload.get("albumId")
    )


# ------------------------------------------------------------------
# 资产 ↔ 流水 关联（**只读**账本：只写本模块的 asset_tx_links）
# ------------------------------------------------------------------
@router.get("/items/{item_id}/links",
             summary="某件资产关联的流水（明细 + 金额汇总 + 按月小计）")
def list_asset_links(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return link_service.list_links(repos, item_id)


@router.post("/items/{item_id}/links", status_code=201, summary="关联流水到资产（幂等）")
def create_asset_links(
    item_id: str,
    payload: dict = Body(...),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return link_service.create_links(
        repos, item_id, payload.get("txIds"), payload.get("note") or ""
    )


@router.delete("/items/{item_id}/links", summary="解除关联（**不删流水**）")
def delete_asset_links(
    item_id: str,
    payload: dict = Body(...),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return link_service.remove_links(repos, item_id, payload.get("linkIds"))


# ------------------------------------------------------------------
# 流水关联规则（同样是「只读账本」：匹配只读 transactions，只写本模块两张表）
# ------------------------------------------------------------------
@router.get("/items/{item_id}/rules", summary="某件资产的关联规则")
def list_asset_rules(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return rule_service.list_rules(repos, item_id)


@router.post("/items/{item_id}/rules", status_code=201, summary="新增关联规则")
def create_asset_rule(
    item_id: str,
    payload: AssetLinkRuleIn,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return rule_service.create_rule(repos, item_id, patch_payload(payload))


@router.patch("/items/{item_id}/rules/{rule_id}", summary="修改关联规则")
def update_asset_rule(
    item_id: str,
    rule_id: str,
    payload: AssetLinkRulePatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return rule_service.update_rule(repos, item_id, rule_id, patch_payload(payload))


@router.delete("/items/{item_id}/rules/{rule_id}", summary="删除关联规则（已关联的流水不动）")
def delete_asset_rule(
    item_id: str,
    rule_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return rule_service.delete_rule(repos, item_id, rule_id)


@router.post("/items/{item_id}/rules/apply", summary="立即应用规则（幂等，只增不减）")
def apply_asset_rules(
    item_id: str,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return rule_service.apply_rules(repos, item_id)
