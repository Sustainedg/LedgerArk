"""资产的服务层：CRUD + 筛选 + 统计。

🚨 **本文件不 import、也不读写任何账本表**（``accounts`` / ``transactions`` /
``journal_*``）。资产不是科目、``price_minor`` 只是「购入价」这个资产属性，
**不生成流水、不进余额 / 净资产 / 试算平衡**，本模块**也不做估值 / 折旧**。
想把它记成一笔支出，用户得自己去流水页记 —— 两件事刻意不联动，
这正是「资产数据不和账户数据混在一起」的实现。
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any

from sqlalchemy import func, or_, select

from ....db.models import AssetItem, AssetLinkRule, AssetTxLink, Attachment
from ....domain.money import from_minor, to_minor
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ..domain import catalog as C
from . import albums as albums_svc
from .categories import ensure_default_categories, list_categories

#: 可由 PATCH 直接覆盖的纯文本字段（空串是合法值，代表「清空」）。
_TEXT_FIELDS = ("location", "identifier")

#: 自定义字段的硬上限。契约层已有 ``max_length=40``，这里再兜一层是因为
#: **PATCH 的 JSON 体积不受字段数以外的限制** —— 前端 bug 传进来 5000 个键时，
#: 落进 TEXT 列就是几 MB 的垃圾，还会让每一次列表查询都多读一截。
_MAX_FIELDS = 40
_MAX_KEY = 40
_MAX_VALUE = 200


def _normalize_fields(value: Any) -> str:
    """自定义字段 dict -> 落库用的 JSON 文本。

    剔掉**空键、空值、超长项** —— 前端会留下大量「用户开了一行但没填内容」的半成品，
    原样存进去就等于给每一件资产攒一列垃圾。全部为空时返回 ``""``
    （而不是 ``"{}"``）：空字符串与 NULL 在读取端都当「没有自定义字段」。
    """
    if not isinstance(value, dict):
        return ""
    out: dict[str, str] = {}
    for raw_key, raw_val in list(value.items())[:_MAX_FIELDS]:
        key = str(raw_key or "").strip()[:_MAX_KEY]
        if not key:
            continue
        val = "" if raw_val is None else str(raw_val).strip()[:_MAX_VALUE]
        if not val:
            continue
        out[key] = val
    return json.dumps(out, ensure_ascii=False) if out else ""


def _clean_text(value: Any) -> str:
    """文本字段归一化：``None`` → 空串，其余 strip 后强转字符串。

    归一化放在服务层而不是只靠 Pydantic：PATCH 的 ``exclude_unset`` 会把
    「没提交」与「提交了空串」区分开，但落库前仍需保证列里不会出现 ``None``
    （这几列是 ``nullable=False``）。
    """
    if value is None:
        return ""
    return str(value).strip()


def _resolve_category_id(repos: Repositories, category_id: Any) -> str:
    """把入参的 ``category_id`` **收敛到当前作用域内**，取不到就 400。

    ⚠️ 与 ``WardrobeItemRepository._resolve_tags`` 同一个动机：不收敛的后果不是报错，
    而是**越权写入** —— 传别人的分类 id 就能把资产挂到不属于自己的分类下。
    分类是**单值必填**外键，所以这里「查不到就拒」而不是「查不到就丢弃」——
    丢弃会让这件资产没有分类（而列是 ``nullable=False``）。
    """
    cid = (str(category_id) if category_id is not None else "").strip()
    if not cid:
        raise RepositoryError("必须指定资产分类")
    if not repos.asset_categories.by_ids([cid]):
        raise RepositoryError(f"资产分类不存在（categoryId={cid}）")
    return cid


#: 附件挂在本模块上的 `ref_type`（核心附件层认的业务实体名）
ASSET_REF = "asset"


def _resolve_cover_id(repos: Repositories, asset_id: str, raw: Any) -> str | None:
    """把入参的封面附件 id 收敛成「**确实属于这件资产**的那条附件」的 id。

    空串 / null = **取消封面**（PATCH 的「我要把它去掉」语义）。

    🚨 归属校验不能省：不校验的话，拿**别人的附件 id**（或别件资产的附件 id）
    打进来就能把它当自己的封面读出来 —— 附件出参带文件名与 `fileKey`，这是
    实打实的越权读取。`get_in_ref` 走三重约束（id + ref_type + ref_id）并自动
    叠加作用域与软删过滤，正好干这件事。
    这是本模块「软删 + 不建外键」代价的第二处兜底（第一处是 `_resolve_category_id`）。
    """
    att_id = str(raw or "").strip()
    if not att_id:
        return None
    row = repos.attachments.get_in_ref(ASSET_REF, asset_id, att_id)
    if not row:
        raise RepositoryError("封面必须选这件资产自己的附件")
    return row.id


def _normalize(repos: Repositories, data: dict, *, partial: bool) -> dict:
    """入参整形成入库字段。

    ``partial=True``（PATCH）时**只处理显式提交过的键**，与项目其余 PATCH 语义
    一致（路由层用 ``patch_payload`` 丢了未提交的键，这里再按「键在不在」判断）。
    """
    out: dict = {}
    if not partial or "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise RepositoryError("资产名称不能为空")
        out["name"] = name
    if not partial or "category_id" in data:
        out["category_id"] = _resolve_category_id(repos, data.get("category_id"))
    if not partial or "status" in data:
        status = (data.get("status") or C.DEFAULT_STATUS).strip()
        if not C.is_valid_status(status):
            raise RepositoryError(
                f"未知的资产状态：{status!r}"
                f"（可选：{'、'.join(C.ASSET_STATUSES)}）"
            )
        out["status"] = status
    for field in _TEXT_FIELDS:
        if not partial or field in data:
            out[field] = _clean_text(data.get(field))
    if not partial or "note" in data:
        out["note"] = data.get("note") or ""
    if not partial or "custom_fields" in data:
        out["custom_fields"] = _normalize_fields(data.get("custom_fields"))
    if not partial or "acquired_at" in data:
        out["acquired_at"] = data.get("acquired_at")
    if not partial or "price" in data:
        # 入参单位是「元」，落库是最小单位整数（项目统一口径）。
        # 显式传 null/空串 = 清空购入价（PATCH 的「我要把它去掉」语义）。
        out["price_minor"] = to_minor(data.get("price"))
    return out


def list_items(
    repos: Repositories,
    *,
    category_id: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> list[dict]:
    """资产列表（可按分类 / 状态 / 关键词筛选）。"""
    ensure_default_categories(repos)
    filters: list[Any] = []
    if category_id:
        filters.append(AssetItem.category_id == category_id)
    if status:
        filters.append(AssetItem.status == status)
    if keyword and keyword.strip():
        like = f"%{keyword.strip().lower()}%"
        filters.append(or_(
            func.lower(AssetItem.name).like(like),
            func.lower(AssetItem.location).like(like),
            func.lower(AssetItem.identifier).like(like),
            func.lower(AssetItem.note).like(like),
        ))
    return [S.asset_item_out(row) for row in repos.asset_items.list(filters=filters)]


def get_item(repos: Repositories, item_id: str) -> dict:
    """单件资产详情。"""
    return S.asset_item_out(repos.asset_items.get_or_404(item_id, "资产"))


def create_item(repos: Repositories, data: dict) -> dict:
    """新增资产。可选地**随资产一起建好附件分组**（合同 / 发票 / …）。

    🚨 ``albums`` 不进 ``_normalize`` —— 它不是 ``asset_items`` 的列，而是
    「顺手再建几行 ``asset_albums``」。这样「新建一件带分组的资产」是**一次请求**：
    前端不必先建空资产拿到 id 再回来补分组（那会让用户看见一件没名字的资产）。
    出参多带一个 ``albums`` 数组（含真实 id 与 ``tmpKey`` 的对应关系），
    前端拿它去 ``/api/attachments/rebind`` 一次性完成附件归位。
    """
    ensure_default_categories(repos)
    payload = _normalize(repos, data, partial=False)
    row = repos.asset_items.create(payload)
    out = S.asset_item_out(row)
    albums = data.get("albums") or []
    if albums:
        out["albums"] = albums_svc.create_albums_bulk(repos, row.id, albums)
    return out


def update_item(repos: Repositories, item_id: str, data: dict) -> dict:
    """更新资产（PATCH 语义：只改显式提交的字段）。"""
    row = repos.asset_items.get_or_404(item_id, "资产")
    payload = _normalize(repos, data, partial=True)
    if "cover_attachment_id" in data:
        # ⚠️ 封面**不进 `_normalize`**：校验附件归属要拿 `row.id` 当语境，
        # 而 `_normalize` 是「纯整形」（不参与某一行资产的语义）。见 `_resolve_cover_id`。
        payload["cover_attachment_id"] = _resolve_cover_id(repos, row.id, data.get("cover_attachment_id"))
    if payload:
        repos.asset_items.update(row, payload)
    return S.asset_item_out(row)


def delete_item(repos: Repositories, item_id: str) -> dict:
    """删除资产（软删除：置 ``deleted_at``，与流水 / 附件 / 衣柜同一模式）。

    🚨 **只置标记，什么都不连带删** —— 这条与 2026-10-08 那一版是**刻意相反**的。
    之前这里会在软删时顺手 ``hard delete`` 掉 ``asset_albums`` 与
    ``asset_tx_links``（当时的理由是「防孤儿行」）。加了回收站之后才意识到那是错的：
    软删是**可恢复**的，一旦把分组和关联删了，``restore`` 就只能还原资产本体，
    用户会发现「我建好的『合同 / 发票』分类和关联的流水全没了」——
    恢复回来的东西是残缺的，比不恢复更让人困惑。

    现在与流水回收站同一套语义：

    * ``delete_item``（软删）—— 只置 ``deleted_at``，分组 / 关联 / 附件**原地不动**
    * ``purge_items``（彻底删）—— 才连带硬删分组与关联、软删附件元数据

    孤儿行问题也就不存在了：它们只在真正「彻底删除」时才被清理，而那本来就是
    用户明确说了「不用了」的场景。

    ⚠️ 附件在任何路径下都**只软删元数据、不删物理文件**（云盘文件的清理走专门的
    任务，见 ``services/attachments.py::delete_attachment`` 的同一取舍）。
    """
    row = repos.asset_items.get_or_404(item_id, "资产")
    repos.asset_items.update(row, {"deleted_at": dt.datetime.now()})
    return {"id": item_id, "deleted": True}


def restore_items(repos: Repositories, item_ids: Any) -> dict:
    """从回收站恢复资产。

    🚨 **不需要级联恢复** —— 因为软删时分组 / 关联 / 附件全都原地未动，
    把 ``deleted_at`` 清空它们就自动回来了（这与流水恢复同源：分期、标签
    都是同表列或保留的关联行，恢复时无需额外动作）。

    真正要小心的是**分类**：资产软删期间分类可能被删掉，而「删分类」在有资产
    引用时是拒绝的（``delete_category``）—— 但**软删的资产不计入引用**
    （``category_counts`` 走 scope 过滤），所以存在「资产在回收站、分类被删掉」
    的窗口。恢复时必须校验一次，否则会留下一件指向不存在分类的资产。
    """
    clean = list(dict.fromkeys(str(i).strip() for i in (item_ids or []) if str(i or "").strip()))[:100]
    if not clean:
        raise RepositoryError("请选择要恢复的资产")
    rows = repos.asset_items.by_ids(clean, include_deleted=True)
    if not rows:
        raise RepositoryError("这些资产不存在")
    alive_cats = {c.id for c in repos.asset_categories.list()}
    for r in rows:
        if r.category_id and r.category_id not in alive_cats:
            raise RepositoryError(
                f"资产「{r.name}」所属的分类已被删除，请先在「分类管理」里重建该分类再恢复"
            )
    restored = repos.asset_items.restore(clean)
    if restored == 0:
        raise RepositoryError("这些资产已不在回收站中（可能已被恢复）")
    return {"restored": restored, "ids": clean, "trashed": repos.asset_items.trashed_count()}


def purge_items(repos: Repositories, item_ids: Any, *, all_rows: bool = False) -> dict:
    """彻底删除回收站里的资产（**不可恢复**）。

    这里才做「连带清理」：附件分组（``asset_albums``）、流水关联（``asset_tx_links``）、
    关联规则（``asset_link_rules``）硬删；附件**只软删元数据**、物理文件留在云盘 ——
    与流水回收站 ``purge_transactions`` 同一口径（附件是多态关联、无外键级联，
    两边都只能软删）。
    """
    if all_rows:
        targets = [r.id for r in repos.asset_items.trashed(limit=1000)]
    else:
        clean = list(dict.fromkeys(str(i).strip() for i in (item_ids or []) if str(i or "").strip()))[:200]
        if not clean:
            raise RepositoryError("请选择要彻底删除的资产")
        targets = [r.id for r in repos.asset_items.by_ids(clean, include_deleted=True)
                   if r.deleted_at is not None]
        if not targets:
            raise RepositoryError("这些资产已不在回收站中")

    for aid in targets:
        for album in repos.asset_albums.list_by_asset(aid):
            repos.attachments.detach_album(album.id)
            repos.asset_albums.delete(album.id)
        repos.asset_tx_links.delete_where(AssetTxLink.asset_id == aid)
        # 规则也一起清：它挂在资产下，资产都没了就没有「自动补关联」的对象，
        # 留一行孤儿只会在别处（按 asset_id 查规则时）变成一段解释不清的死数据。
        repos.asset_link_rules.delete_where(AssetLinkRule.asset_id == aid)
        for att in repos.attachments.list(filters=[Attachment.ref_type == "asset", Attachment.ref_id == aid]):
            repos.attachments.update(att, {"deleted_at": dt.datetime.now()})

    purged = repos.asset_items.purge(targets)
    return {"purged": purged, "trashed": repos.asset_items.trashed_count()}


def build_trash_page(repos: Repositories, *, keyword: str | None = None) -> dict:
    """回收站列表：已软删除的资产，按删除时间倒序。

    ⚠️ 这是**唯一**允许读已删除资产的路径 —— 必须显式 ``include_deleted``。
    """
    rows = repos.asset_items.trashed(keyword=keyword)
    total = repos.asset_items.trashed_count(keyword=keyword)
    items = [S.asset_item_out(r) for r in rows]
    for r, d in zip(rows, items):
        d["deletedAt"] = S.asset_deleted_at(r)
    return {"items": items, "total": total}


def stats(repos: Repositories) -> dict:
    """资产概览：总数、按分类、按状态、购入价合计。

    ``totalValueMinor`` 只是「这些资产当初花了多少钱」的一个**展示用汇总**，
    与账本的任何科目余额无关（它不参与净资产，也不出现在任何账务报表里）。
    """
    ensure_default_categories(repos)
    items = repos.asset_items.list()
    categories = repos.asset_categories.list()
    by_category = {c.id: 0 for c in categories}
    by_status = {s: 0 for s in C.ASSET_STATUSES}
    value_by_category = {c.id: 0 for c in categories}
    total_value_minor = 0
    for it in items:
        cid = it.category_id
        if cid in by_category:
            by_category[cid] += 1
            value_by_category[cid] += int(it.price_minor or 0)
        if it.status in by_status:
            by_status[it.status] += 1
        total_value_minor += int(it.price_minor or 0)
    return {
        "total": len(items),
        "byCategory": [
            {
                "value": c.id,
                "label": c.name,
                "icon": c.icon,
                "color": c.color,
                "count": by_category[c.id],
                "valueMinor": value_by_category[c.id],
            }
            for c in categories
        ],
        "byStatus": [
            {"value": s, "label": C.label_for_status(s), "count": by_status[s]}
            for s in C.ASSET_STATUSES
        ],
        "totalValueMinor": total_value_minor,
        "totalValue": float(from_minor(total_value_minor)),
    }


def build_snapshot(
    repos: Repositories,
    *,
    category_id: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> dict:
    """资产页一次取齐：资产 + 分类 + 概览 + 状态字典。

    与投资 / 待办 / 衣柜模块同一形态（一个聚合读模型），页面只负责画：
    状态的中文名由后端下发，前端不再维护第二套映射；分类的图标 / 颜色也随之下发。
    """
    return {
        "items": list_items(repos, category_id=category_id, status=status, keyword=keyword),
        "categories": list_categories(repos),
        "stats": stats(repos),
        "statuses": [
            {"value": s, "label": C.label_for_status(s)} for s in C.ASSET_STATUSES
        ],
    }
