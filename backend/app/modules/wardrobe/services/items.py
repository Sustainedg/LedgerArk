"""衣物的服务层：CRUD + 筛选 + 统计。

🚨 **本文件不 import、也不读写任何账本表**（``accounts`` / ``transactions`` /
``journal_*``）。衣物不是资产、``price_minor`` 只是「入手价」这个衣柜属性，
**不生成流水、不进余额 / 净资产口径**。想把它记成一笔支出，用户得自己去流水页记 ——
两件事刻意不联动，这正是「衣柜数据不和账户数据混在一起」的实现。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import func, or_, select

from ....db.models import WardrobeItem, wardrobe_item_tags
from ....domain.money import from_minor, to_minor
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ..domain import catalog as C
from .tags import ensure_default_tags, list_tags

#: 可由 PATCH 直接覆盖的纯文本字段（空串是合法值，代表「清空」）。
_TEXT_FIELDS = ("color", "brand", "size")


def _clean_text(value: Any) -> str:
    """文本字段归一化：``None`` → 空串，其余 strip 后强转字符串。

    归一化放在服务层而不是只靠 Pydantic：PATCH 的 ``exclude_unset`` 会把
    「没提交」与「提交了空串」区分开，但落库前仍需保证列里不会出现 ``None``
    （这几列是 ``nullable=False``）。
    """
    if value is None:
        return ""
    return str(value).strip()


def _normalize(data: dict, *, partial: bool) -> dict:
    """入参整形成入库字段。

    ``partial=True``（PATCH）时**只处理显式提交过的键**，与项目其余 PATCH 语义
    一致（路由层用 ``patch_payload`` 丢了未提交的键，这里再按「键在不在」判断）。
    """
    out: dict = {}
    if not partial or "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise RepositoryError("衣物名称不能为空")
        out["name"] = name
    if not partial or "category" in data:
        category = (data.get("category") or C.DEFAULT_CATEGORY).strip()
        if not C.is_valid_category(category):
            raise RepositoryError(
                f"未知的衣物类别：{category!r}"
                f"（可选：{'、'.join(C.WARDROBE_CATEGORIES)}）"
            )
        out["category"] = category
    if not partial or "status" in data:
        status = (data.get("status") or C.DEFAULT_STATUS).strip()
        if not C.is_valid_status(status):
            raise RepositoryError(
                f"未知的衣物状态：{status!r}"
                f"（可选：{'、'.join(C.WARDROBE_STATUSES)}）"
            )
        out["status"] = status
    for field in _TEXT_FIELDS:
        if not partial or field in data:
            out[field] = _clean_text(data.get(field))
    if not partial or "note" in data:
        out["note"] = data.get("note") or ""
    if not partial or "acquired_at" in data:
        out["acquired_at"] = data.get("acquired_at")
    if not partial or "price" in data:
        # 入参单位是「元」，落库是最小单位整数（项目统一口径）。
        # 显式传 null/空串 = 清空入手价（PATCH 的「我要把它去掉」语义）。
        out["price_minor"] = to_minor(data.get("price"))
    return out


def list_items(
    repos: Repositories,
    *,
    category: str | None = None,
    status: str | None = None,
    tag_id: str | None = None,
    keyword: str | None = None,
) -> list[dict]:
    """衣物列表（可按类别 / 状态 / 标签 / 关键词筛选）。"""
    ensure_default_tags(repos)
    filters: list[Any] = []
    if category:
        filters.append(WardrobeItem.category == category)
    if status:
        filters.append(WardrobeItem.status == status)
    if tag_id:
        sub = select(wardrobe_item_tags.c.wardrobe_id).where(
            wardrobe_item_tags.c.tag_id == tag_id
        )
        filters.append(WardrobeItem.id.in_(sub))
    if keyword and keyword.strip():
        like = f"%{keyword.strip().lower()}%"
        filters.append(or_(
            func.lower(WardrobeItem.name).like(like),
            func.lower(WardrobeItem.brand).like(like),
            func.lower(WardrobeItem.color).like(like),
            func.lower(WardrobeItem.note).like(like),
        ))
    return [S.wardrobe_item_out(row) for row in repos.wardrobe_items.list(filters=filters)]


def get_item(repos: Repositories, item_id: str) -> dict:
    """单件衣物详情。"""
    return S.wardrobe_item_out(repos.wardrobe_items.get_or_404(item_id, "衣物"))


def create_item(repos: Repositories, data: dict) -> dict:
    """新增衣物。``tag_ids`` 走 ``wardrobe_item_tags``（由仓储层同步）。"""
    ensure_default_tags(repos)
    payload = _normalize(data, partial=False)
    payload["tag_ids"] = list(data.get("tag_ids") or [])
    row = repos.wardrobe_items.create(payload)
    return S.wardrobe_item_out(row)


def update_item(repos: Repositories, item_id: str, data: dict) -> dict:
    """更新衣物（PATCH 语义：只改显式提交的字段）。"""
    row = repos.wardrobe_items.get_or_404(item_id, "衣物")
    payload = _normalize(data, partial=True)
    if "tag_ids" in data:
        payload["tag_ids"] = list(data.get("tag_ids") or [])
    if payload:
        repos.wardrobe_items.update(row, payload)
    return S.wardrobe_item_out(row)


def delete_item(repos: Repositories, item_id: str) -> dict:
    """删除衣物（软删除：置 ``deleted_at``，与流水 / 附件同一模式）。

    ⚠️ 本方法**只登记删除标记，不通知外部网盘删除照片** —— 与
    ``services/attachments.delete_attachment`` 同一取舍：外部文件的清理走
    专门的清理任务，避免误删后无法恢复。
    """
    row = repos.wardrobe_items.get_or_404(item_id, "衣物")
    repos.wardrobe_items.update(row, {"deleted_at": dt.datetime.now()})
    return {"id": item_id, "deleted": True}


def stats(repos: Repositories) -> dict:
    """衣柜概览：总数、按类别、按状态、入手价合计。

    ``totalValueMinor`` 只是「这些衣物当初花了多少钱」的一个**展示用汇总**，
    与账本的任何科目余额无关（它不参与净资产，也不出现在任何账务报表里）。
    """
    items = repos.wardrobe_items.list()
    by_category = {c: 0 for c in C.WARDROBE_CATEGORIES}
    by_status = {s: 0 for s in C.WARDROBE_STATUSES}
    total_value_minor = 0
    for it in items:
        if it.category in by_category:
            by_category[it.category] += 1
        if it.status in by_status:
            by_status[it.status] += 1
        total_value_minor += int(it.price_minor or 0)
    return {
        "total": len(items),
        "byCategory": [
            {"value": c, "label": C.label_for_category(c), "count": by_category[c]}
            for c in C.WARDROBE_CATEGORIES
        ],
        "byStatus": [
            {"value": s, "label": C.label_for_status(s), "count": by_status[s]}
            for s in C.WARDROBE_STATUSES
        ],
        "totalValueMinor": total_value_minor,
        "totalValue": float(from_minor(total_value_minor)),
    }


def build_snapshot(
    repos: Repositories,
    *,
    category: str | None = None,
    status: str | None = None,
    tag_id: str | None = None,
    keyword: str | None = None,
) -> dict:
    """衣柜页一次取齐：衣物 + 标签 + 概览 + 两个枚举字典。

    与投资 / 待办模块同一形态（一个聚合读模型），页面只负责画：
    类别 / 状态的**中文名由后端下发**，前端不再维护第二套映射。
    """
    return {
        "items": list_items(
            repos, category=category, status=status, tag_id=tag_id, keyword=keyword,
        ),
        "tags": list_tags(repos),
        "stats": stats(repos),
        "categories": [
            {"value": c, "label": C.label_for_category(c)} for c in C.WARDROBE_CATEGORIES
        ],
        "statuses": [
            {"value": s, "label": C.label_for_status(s)} for s in C.WARDROBE_STATUSES
        ],
    }
