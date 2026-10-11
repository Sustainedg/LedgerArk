"""衣柜类型目录的服务层：CRUD（T恤 / 衬衫 / 运动鞋 / 项链 …，用户可自建）。

类型挂在**槽位**下：上装下的 T恤 / 衬衫、鞋子下的运动鞋 / 皮鞋、
配饰下的项链 / 手表。同用户、同槽位内重名 400（类型靠名字辨认）。

🚨 **不 import、也不读写任何账本表** —— 与本模块其余服务同一条纪律。
"""
from __future__ import annotations

from typing import Any

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S
from ..domain import catalog as C


def _normalize(data: dict, *, partial: bool) -> dict:
    out: dict = {}
    if not partial or "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise RepositoryError("类型名称不能为空")
        if len(name) > 32:
            raise RepositoryError("类型名称最长 32 个字")
        out["name"] = name
    if not partial or "slot" in data:
        slot = (data.get("slot") or "").strip()
        if not C.is_valid_slot(slot):
            raise RepositoryError(
                f"未知的槽位：{slot!r}（可选：{'、'.join(C.WARDROBE_SLOTS)}）"
            )
        out["slot"] = slot
    if not partial or "sort" in data:
        try:
            out["sort"] = int(data.get("sort") or 0)
        except (TypeError, ValueError):
            out["sort"] = 0
    return out


def list_types(repos: Repositories) -> list[dict]:
    """类型列表（带 ``usageCount``：该类型下有几件衣物）。"""
    usage = repos.wardrobe_items.type_usage_counts()
    return [
        S.wardrobe_type_out(t, usage=usage.get(t.id, 0))
        for t in repos.wardrobe_types.list()
    ]


def create_type(repos: Repositories, data: dict) -> dict:
    """新增类型。同用户、同槽位重名 ⇒ 400。"""
    payload = _normalize(data, partial=False)
    if repos.wardrobe_types.name_exists(payload["name"], payload["slot"]):
        raise RepositoryError(
            f"「{C.label_for_slot(payload['slot'])}」下已有同名类型「{payload['name']}」"
        )
    row = repos.wardrobe_types.create(payload)
    return S.wardrobe_type_out(row, usage=0)


def update_type(repos: Repositories, type_id: str, data: dict) -> dict:
    """更新类型（PATCH 语义）。

    两个约束：
    ① 同槽位重名 ⇒ 400（改名 / 改槽位都可能撞名，按**提交后的组合**查）。
    ② 改槽位时该类型必须**没有衣物在用** —— 否则那些衣物的类型就挂错了槽位。
    """
    row = repos.wardrobe_types.get_or_404(type_id, "类型")
    payload = _normalize(data, partial=True)
    if payload:
        name = payload.get("name", row.name)
        slot = payload.get("slot", row.slot)
        if repos.wardrobe_types.name_exists(name, slot, exclude_id=type_id):
            raise RepositoryError(
                f"「{C.label_for_slot(slot)}」下已有同名类型「{name}」"
            )
        if slot != row.slot:
            usage = repos.wardrobe_items.type_usage_counts().get(type_id, 0)
            if usage:
                raise RepositoryError(
                    f"该类型下还有 {usage} 件衣物，先把它们的类型改掉再调整槽位"
                )
        repos.wardrobe_types.update(row, payload)
    return S.wardrobe_type_out(row)


def delete_type(repos: Repositories, type_id: str) -> dict:
    """删除类型（**硬删** —— 类型不是可恢复实体）。

    在用 ⇒ 400：宁可让用户先改衣物上的类型，也不留下悬空 ``type_id``
    （SQLite 默认不开外键，``ondelete="SET NULL"`` 并不可依赖）。
    """
    row = repos.wardrobe_types.get_or_404(type_id, "类型")
    usage = repos.wardrobe_items.type_usage_counts().get(type_id, 0)
    if usage:
        raise RepositoryError(f"该类型下还有 {usage} 件衣物，先改掉再删除")
    repos.wardrobe_types.delete(row)
    return {"id": type_id, "deleted": True}
