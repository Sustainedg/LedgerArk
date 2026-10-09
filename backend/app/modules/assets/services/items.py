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

from ....db.models import AssetItem, AssetTxLink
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
    if payload:
        repos.asset_items.update(row, payload)
    return S.asset_item_out(row)


def delete_item(repos: Repositories, item_id: str) -> dict:
    """删除资产（软删除：置 ``deleted_at``，与流水 / 附件 / 衣柜同一模式）。

    ⚠️ 本方法**只登记删除标记，不通知外部网盘删除附件** —— 与
    ``services.attachments.delete_attachment`` 同一取舍：外部文件的清理走
    专门的清理任务，避免误删后无法恢复。

    🚨 但**附件分组（``asset_albums``）与流水关联（``asset_tx_links``）会一并硬删**，
    这跟附件的处理不一样：它们都是**纯数据库关系行**，既没有文件也不承载任何价值。
    资产没了，「合同 / 发票 / 产权证」这三个名字、以及「哪几笔流水算这件资产的」
    这条对应关系，留着毫无意义，只会成为指向已软删资产的孤儿行，越攒越多。
    删分组之前先把该组附件的 ``album_id`` 置空（回落未分类）—— 与删分组时的
    取舍完全一致：**文件永远留着，只摘掉归类**。

    🚨 流水关联**只删关联行，流水本身一个字都不动** —— 这是本模块对账本的
    唯一「写」，而它写的不是账本表。见 ``services/links.py`` 的模块说明。
    """
    row = repos.asset_items.get_or_404(item_id, "资产")
    for album in repos.asset_albums.list_by_asset(row.id):
        repos.attachments.detach_album(album.id)
        repos.asset_albums.delete(album.id)
    repos.asset_tx_links.delete_where(AssetTxLink.asset_id == row.id)
    repos.asset_items.update(row, {"deleted_at": dt.datetime.now()})
    return {"id": item_id, "deleted": True}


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
