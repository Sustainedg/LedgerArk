"""搭配的服务层：上衣 + 下衣 + 鞋子 + 外套 的固定四位置 + 可选配饰（0~N）+ 适用季节（0~N）。

四个位置各存一件衣物（``wardrobe_items.id``），服务层校验**槽位一致**：
上衣必须是 slot=top、下衣必须是 slot=bottom、鞋子必须是 slot=shoes、
外套必须是 slot=coat —— 不然「搭配」就没有语义了（把一条裤子搭在鞋位上
没人看得懂）。

配饰走 ``wardrobe_outfit_accessories`` 关联表（数量不定），每件必须是
slot=accessory；同一件配饰可以进多套搭配。季节走 ``wardrobe_outfit_seasons``
关联表（固定四值枚举，空 = 未设定）。前端按**网格陈列法**渲染：格子顺序是
用户可调的偏好（账本级 ``ledger_settings.module_settings`` 的 ``wardrobe_outfit_order``），陈列框只渲染有衣物的格子。

🚨 **不 import、也不读写任何账本表** —— 与本模块其余服务同一条纪律。
"""
from __future__ import annotations

import datetime as dt

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ..domain import catalog as C

#: 搭配位置 → 衣物槽位（四个位置是固定的；配饰单独走关联表）。
_POSITION_SLOTS = {
    "top_item_id": "top",
    "bottom_item_id": "bottom",
    "shoes_item_id": "shoes",
    "coat_item_id": "coat",
}
#: 配饰必须落在这个槽位上。
_ACCESSORY_SLOT = "accessory"


def _decorate(repos: Repositories, rows: list) -> list[dict]:
    """批量序列化搭配：三件套位置、配饰与季节都解析好（一次查齐，避免 N+1）。"""
    from .items import _decorate as decorate_items  # 局部导入避免 items↔outfits 环

    item_ids = []
    for row in rows:
        for col in _POSITION_SLOTS:
            v = getattr(row, col)
            if v:
                item_ids.append(v)
    acc_map = repos.wardrobe_outfits.accessory_ids([r.id for r in rows])
    for ids in acc_map.values():
        item_ids.extend(ids)
    items_by_id = {
        d["id"]: d for d in decorate_items(
            repos, repos.wardrobe_items.by_ids(list(dict.fromkeys(item_ids)))
        )
    }
    seasons_map = repos.wardrobe_outfits.season_map([r.id for r in rows])
    return [
        S.wardrobe_outfit_out(
            row, items_by_id=items_by_id, accessories_by_outfit=acc_map,
            seasons_by_outfit=seasons_map,
        )
        for row in rows
    ]


def _validate_positions(repos: Repositories, data: dict, *, partial: bool) -> dict:
    """校验四位置：衣物必须存在（本作用域内）且槽位一致。

    ``partial=True``（PATCH）时只校验显式提交过的位置键。
    """
    out: dict = {}
    for col, slot in _POSITION_SLOTS.items():
        if col not in data:
            continue
        item_id = data.get(col) or None
        if item_id:
            found = repos.wardrobe_items.by_ids([item_id])
            if not found:
                raise RepositoryError("搭配里的衣物不存在（或已被删除）")
            if found[0].slot != slot:
                raise RepositoryError(
                    f"「{C.label_for_slot(slot)}」位置只能放{C.label_for_slot(slot)}，"
                    f"选中的是「{found[0].name or '未命名'}」"
                    f"（{C.label_for_slot(found[0].slot)}）"
                )
        out[col] = item_id
    return out


def _validate_accessories(repos: Repositories, data: dict) -> list[str] | None:
    """校验配饰列表：每件必须存在（本作用域内）且槽位是配饰。

    返回去重后的 id 列表；**键没出现返回 None**（PATCH 语义 = 保持不变），
    显式提交空列表返回 ``[]``（= 清空配饰）。
    """
    if "accessory_item_ids" not in data:
        return None

    out: list[str] = []
    for item_id in dict.fromkeys(data.get("accessory_item_ids") or []):
        if not item_id:
            continue
        found = repos.wardrobe_items.by_ids([item_id])
        if not found:
            raise RepositoryError("搭配里的配饰不存在（或已被删除）")
        if found[0].slot != _ACCESSORY_SLOT:
            raise RepositoryError(
                f"配饰位只能放{C.label_for_slot(_ACCESSORY_SLOT)}，"
                f"选中的是「{found[0].name or '未命名'}」（{C.label_for_slot(found[0].slot)}）"
            )
        out.append(item_id)
    return out


def _validate_seasons(data: dict) -> list[str] | None:
    """校验季节列表：值必须在固定四枚举白名单里（与衣物季节同一把尺子）。

    返回去重后的季节列表；**键没出现返回 None**（PATCH 语义 = 保持不变），
    显式提交空列表返回 ``[]``（= 清空季节，即「未设定」）。
    """
    if "seasons" not in data:
        return None

    out: list[str] = []
    for s in dict.fromkeys(data.get("seasons") or []):
        if not s:
            continue
        if not C.is_valid_season(s):
            raise RepositoryError(
                f"未知季节「{s}」—— 可选：{' / '.join(C.WARDROBE_SEASONS)}"
            )
        out.append(s)
    return out


def list_outfits(repos: Repositories) -> list[dict]:
    """搭配列表（三件套位置与配饰都解析成卡片摘要）。"""
    return _decorate(repos, repos.wardrobe_outfits.list())


def get_outfit(repos: Repositories, outfit_id: str) -> dict:
    """单套搭配详情。"""
    return _decorate(repos, [repos.wardrobe_outfits.get_or_404(outfit_id, "搭配")])[0]


def create_outfit(repos: Repositories, data: dict) -> dict:
    """新增搭配。名称必填；四个位置可空（允许先建半套再补）；配饰 / 季节可挂 0~N。"""
    name = (data.get("name") or "").strip()
    if not name:
        raise RepositoryError("搭配名称不能为空")
    payload: dict = {"name": name, "note": data.get("note") or ""}
    payload.update(_validate_positions(repos, data, partial=False))
    row = repos.wardrobe_outfits.create(payload)
    acc_ids = _validate_accessories(repos, data)
    if acc_ids is not None:
        repos.wardrobe_outfits.set_accessories(row.id, acc_ids)
    seasons = _validate_seasons(data)
    if seasons is not None:
        repos.wardrobe_outfits.set_seasons(row.id, seasons)
    return _decorate(repos, [row])[0]


def update_outfit(repos: Repositories, outfit_id: str, data: dict) -> dict:
    """更新搭配（PATCH 语义：只改显式提交的字段；配饰 / 季节显式提交才整体替换）。"""
    row = repos.wardrobe_outfits.get_or_404(outfit_id, "搭配")
    payload: dict = {}
    if "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise RepositoryError("搭配名称不能为空")
        payload["name"] = name
    if "note" in data:
        payload["note"] = data.get("note") or ""
    payload.update(_validate_positions(repos, data, partial=True))
    if payload:
        repos.wardrobe_outfits.update(row, payload)
    acc_ids = _validate_accessories(repos, data)
    if acc_ids is not None:
        repos.wardrobe_outfits.set_accessories(row.id, acc_ids)
    seasons = _validate_seasons(data)
    if seasons is not None:
        repos.wardrobe_outfits.set_seasons(row.id, seasons)
    return _decorate(repos, [row])[0]


def delete_outfit(repos: Repositories, outfit_id: str) -> dict:
    """删除搭配（软删除；四个位置与配饰里的衣物都不受影响）。

    关联行留着无害（搭配已隐藏），但删衣物路径的
    ``detach_from_outfits`` 会顺手清掉对应配饰行，不会留悬空数据。
    """
    row = repos.wardrobe_outfits.get_or_404(outfit_id, "搭配")
    repos.wardrobe_outfits.update(row, {"deleted_at": dt.datetime.now()})
    return {"id": outfit_id, "deleted": True}
