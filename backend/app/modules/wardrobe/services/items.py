"""衣物的服务层：CRUD + 筛选 + 统计 + 聚合读模型。

🚨 **本文件不 import、也不读写任何账本表**（``accounts`` / ``transactions`` /
``journal_*``）。衣物是相册卡片、不是资产，**不生成流水、不进余额 / 净资产口径**。
想记一笔买衣服的支出，用户得自己去流水页记 —— 两件事刻意不联动，
这正是「衣柜数据不和账户数据混在一起」的实现。

模型：一张照片 = 一张卡片。槽位五分（上装 / 下装 / 外套 / 鞋子 / 配饰），
类型挂槽位下（用户自建），季节是多选枚举。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import func, or_, select

from ....db.models import WardrobeItem, wardrobe_item_seasons
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ..domain import catalog as C
from .types import list_types

#: 可由 PATCH 直接覆盖的纯文本字段（空串是合法值，代表「清空」）。
_TEXT_FIELDS = ("name", "material", "storage_location")


def _clean_text(value: Any) -> str:
    """文本字段归一化：``None`` → 空串，其余 strip 后强转字符串。

    归一化放在服务层而不是只靠 Pydantic：PATCH 的 ``exclude_unset`` 会把
    「没提交」与「提交了空串」区分开，但落库前仍需保证列里不会出现 ``None``
    （这几列是 ``nullable=False``）。
    """
    if value is None:
        return ""
    return str(value).strip()


def _sorted_seasons(seasons: list[str]) -> list[str]:
    """去重 + 按固定季节顺序排（春 → 夏 → 秋 → 冬）。

    入库（``_normalize``）与出库（``_decorate``）共用这一份排序，
    别处不许再写第二份同逻辑。
    """
    uniq = set(seasons)
    return [s for s in C.WARDROBE_SEASONS if s in uniq]


def _normalize(data: dict, *, partial: bool) -> dict:
    """入参整形成入库字段。

    ``partial=True``（PATCH）时**只处理显式提交过的键**，与项目其余 PATCH 语义
    一致（路由层用 ``patch_payload`` 丢了未提交的键，这里再按「键在不在」判断）。
    """
    out: dict = {}
    if not partial or "slot" in data:
        slot = (data.get("slot") or C.DEFAULT_SLOT).strip()
        if not C.is_valid_slot(slot):
            raise RepositoryError(
                f"未知的衣物槽位：{slot!r}（可选：{'、'.join(C.WARDROBE_SLOTS)}）"
            )
        out["slot"] = slot
    if not partial or "type_id" in data:
        out["type_id"] = data.get("type_id") or None
    for field in _TEXT_FIELDS:
        if not partial or field in data:
            out[field] = _clean_text(data.get(field))
    if not partial or "seasons" in data:
        seasons = [str(s).strip() for s in (data.get("seasons") or []) if s]
        bad = [s for s in seasons if not C.is_valid_season(s)]
        if bad:
            raise RepositoryError(
                f"未知的季节：{'、'.join(bad)}（可选：{'、'.join(C.WARDROBE_SEASONS)}）"
            )
        # 去重 + 按固定季节顺序存（春 → 夏 → 秋 → 冬），与出库共用 _sorted_seasons
        out["seasons"] = _sorted_seasons(seasons)
    if not partial or "status" in data:
        status = (data.get("status") or C.DEFAULT_STATUS).strip()
        if not C.is_valid_status(status):
            raise RepositoryError(
                f"未知的衣物状态：{status!r}（可选：{'、'.join(C.WARDROBE_STATUSES)}）"
            )
        out["status"] = status
    if not partial or "note" in data:
        out["note"] = data.get("note") or ""
    return out


def _check_type(repos: Repositories, type_id: str | None, slot: str) -> None:
    """校验类型：必须在本作用域内存在，且它的槽位与衣物一致。

    隔离校验走 ``WardrobeTypeRepository.by_ids()``（经 ``scope()``）——
    「类型怎么按用户 / 账本隔离」只有那一份判据。
    """
    if not type_id:
        return
    found = repos.wardrobe_types.by_ids([type_id])
    if not found:
        raise RepositoryError("所选衣物类型不存在")
    if found[0].slot != slot:
        raise RepositoryError(
            f"类型「{found[0].name}」属于「{C.label_for_slot(found[0].slot)}」，"
            f"不能挂在「{C.label_for_slot(slot)}」上"
        )


def _decorate(
    repos: Repositories,
    rows: list[WardrobeItem],
) -> list[dict]:
    """批量序列化：类型名与季节各查一次，避免 N+1。"""
    type_names = {t.id: t.name for t in repos.wardrobe_types.list()}
    seasons_map = repos.wardrobe_items.seasons_for([r.id for r in rows])
    return [
        S.wardrobe_item_out(
            row,
            type_name=type_names.get(row.type_id, ""),
            seasons=_sorted_seasons(seasons_map.get(row.id, [])),
        )
        for row in rows
    ]


def list_items(
    repos: Repositories,
    *,
    slot: str | None = None,
    type_id: str | None = None,
    season: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> list[dict]:
    """衣物列表（可按槽位 / 类型 / 季节 / 状态 / 关键词筛选）。"""
    filters: list[Any] = []
    if slot:
        filters.append(WardrobeItem.slot == slot)
    if type_id:
        filters.append(WardrobeItem.type_id == type_id)
    if season:
        sub = select(wardrobe_item_seasons.c.wardrobe_id).where(
            wardrobe_item_seasons.c.season == season
        )
        filters.append(WardrobeItem.id.in_(sub))
    if status:
        filters.append(WardrobeItem.status == status)
    if keyword and keyword.strip():
        like = f"%{keyword.strip().lower()}%"
        filters.append(or_(
            func.lower(WardrobeItem.name).like(like),
            func.lower(WardrobeItem.material).like(like),
            func.lower(WardrobeItem.storage_location).like(like),
            func.lower(WardrobeItem.note).like(like),
        ))
    return _decorate(repos, repos.wardrobe_items.list(filters=filters))


def get_item(repos: Repositories, item_id: str) -> dict:
    """单件衣物详情。"""
    return _decorate(repos, [repos.wardrobe_items.get_or_404(item_id, "衣物")])[0]


def create_item(repos: Repositories, data: dict) -> dict:
    """新增衣物（相册卡片）。照片走附件机制由前端另外上传。"""
    payload = _normalize(data, partial=False)
    _check_type(repos, payload.get("type_id"), payload["slot"])
    row = repos.wardrobe_items.create(payload)
    return _decorate(repos, [row])[0]


def update_item(repos: Repositories, item_id: str, data: dict) -> dict:
    """更新衣物（PATCH 语义：只改显式提交的字段）。"""
    row = repos.wardrobe_items.get_or_404(item_id, "衣物")
    payload = _normalize(data, partial=True)
    if payload:
        # 槽位一致性：用「提交后的槽位」（PATCH 没提交 slot 就用库里的现值）
        target_slot = payload.get("slot", row.slot)
        if "type_id" in payload:
            _check_type(repos, payload.get("type_id"), target_slot)
        elif payload.get("slot") and payload["slot"] != row.slot and row.type_id:
            # 槽位变了但没动类型 —— 类型还挂在旧槽位上，置空让用户重选
            payload["type_id"] = None
        repos.wardrobe_items.update(row, payload)
    return _decorate(repos, [row])[0]


def delete_item(repos: Repositories, item_id: str) -> dict:
    """删除衣物（软删除：置 ``deleted_at``，与流水 / 附件同一模式）。

    两件事同时做：
    ① **只登记删除标记，不通知外部网盘删除照片** —— 与
       ``services/attachments.delete_attachment`` 同一取舍：外部文件的清理走
       专门的清理任务，避免误删后无法恢复。
    ② **把它从所有搭配的三件套里摘掉**（位置置 NULL）—— SQLite 默认不开
       外键级联，``ondelete="SET NULL"`` 不可依赖，显式清理才可靠。
    """
    row = repos.wardrobe_items.get_or_404(item_id, "衣物")
    repos.wardrobe_items.update(row, {"deleted_at": dt.datetime.now()})
    detached = repos.wardrobe_items.detach_from_outfits(item_id)
    return {"id": item_id, "deleted": True, "outfitsDetached": detached}


def stats(repos: Repositories) -> dict:
    """衣柜概览：总数、按槽位、按状态、按季节。"""
    items = repos.wardrobe_items.list()
    by_slot = {s: 0 for s in C.WARDROBE_SLOTS}
    by_status = {s: 0 for s in C.WARDROBE_STATUSES}
    for it in items:
        if it.slot in by_slot:
            by_slot[it.slot] += 1
        if it.status in by_status:
            by_status[it.status] += 1
    return {
        "total": len(items),
        "bySlot": [
            {"value": s, "label": C.label_for_slot(s), "count": by_slot[s]}
            for s in C.WARDROBE_SLOTS
        ],
        "byStatus": [
            {"value": s, "label": C.label_for_status(s), "count": by_status[s]}
            for s in C.WARDROBE_STATUSES
        ],
    }


def build_snapshot(
    repos: Repositories,
    *,
    slot: str | None = None,
    type_id: str | None = None,
    season: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> dict:
    """衣柜页一次取齐：衣物 + 类型 + 搭配 + 概览 + 枚举字典。

    与投资 / 待办模块同一形态（一个聚合读模型），页面只负责画：
    槽位 / 季节 / 状态的**中文名由后端下发**，前端不再维护第二套映射。
    """
    from .outfits import list_outfits  # 局部导入：items ↔ outfits 各取所需不成环

    return {
        "items": list_items(
            repos, slot=slot, type_id=type_id, season=season, status=status,
            keyword=keyword,
        ),
        "types": list_types(repos),
        "outfits": list_outfits(repos),
        "stats": stats(repos),
        "slots": [
            {"value": s, "label": C.label_for_slot(s), "group": C.group_for_slot(s)}
            for s in C.WARDROBE_SLOTS
        ],
        "groups": [
            {"value": g, "label": C.label_for_group(g)}
            for g in ("clothing", "shoes", "accessory")
        ],
        "seasons": [
            {"value": s, "label": C.label_for_season(s)} for s in C.WARDROBE_SEASONS
        ],
        "statuses": [
            {"value": s, "label": C.label_for_status(s)} for s in C.WARDROBE_STATUSES
        ],
    }
