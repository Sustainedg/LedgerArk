"""电子衣柜 · 衣柜专属设置服务（照片统一规格 + 陈列框格子顺序）。

🚨 这是**衣柜模块自己的设置**，不是全局设置中心：数据落在核心 ``settings``
表的 ``wardrobe_photo_size`` / ``wardrobe_photo_matting`` /
``wardrobe_outfit_order`` 三列（与 ``investment_group_ids`` 同一先例 ——
模块级偏好挂在 Setting 上），读写只走 ``GET/PUT /api/wardrobe/settings``，
全局设置页不出现这几项。

只影响**之后上传**的照片：已上传的照片不会批量重处理（要重处理可对单张
再调 normalize 端点）。陈列框顺序只决定**格子摆在哪**（内容仍绑定槽位）。
"""
from __future__ import annotations

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import module_settings

#: 统一规格画布边长的合法区间（px）。下限 256：再小缩略图就糊了；
#: 上限 2000：个人衣柜场景没必要存更大的原图副本。
SIZE_MIN, SIZE_MAX = 256, 2000

#: 陈列框的五个格子键（四个槽位 + 配饰格）。顺序 = 默认陈列顺序：
#: 左列上装 / 下装、中列外套贯通、右列鞋子 + 配饰。
OUTFIT_ORDER_DEFAULT = "top,coat,shoes,bottom,acc"
_OUTFIT_ORDER_KEYS = frozenset(OUTFIT_ORDER_DEFAULT.split(","))

#: 更新时允许写入的 Setting 列（白名单 —— 别把别的设置列顺手改了）
_EDITABLE = {"wardrobe_photo_size", "wardrobe_photo_matting", "wardrobe_outfit_order"}


def get_settings(repos: Repositories) -> dict:
    """读衣柜设置（camelCase 出参，与模块其余接口一致）。"""
    row = module_settings.view(repos)
    return {
        "photoSize": int(row.wardrobe_photo_size or 800),
        "photoMatting": bool(row.wardrobe_photo_matting),
        "outfitOrder": (row.wardrobe_outfit_order or OUTFIT_ORDER_DEFAULT).split(","),
    }


def update_settings(repos: Repositories, data: dict) -> dict:
    """更新衣柜设置（PATCH 语义：只动显式提交的字段），返回更新后的快照。"""
    payload = {k: v for k, v in (data or {}).items() if v is not None and k in _EDITABLE}
    if payload:
        if "wardrobe_photo_size" in payload:
            try:
                size = int(payload["wardrobe_photo_size"])
            except (TypeError, ValueError):
                raise RepositoryError("照片尺寸必须是整数（px）") from None
            if not SIZE_MIN <= size <= SIZE_MAX:
                raise RepositoryError(
                    f"照片尺寸须在 {SIZE_MIN}~{SIZE_MAX} px 之间，收到：{size}"
                )
            payload["wardrobe_photo_size"] = size
        if "wardrobe_outfit_order" in payload:
            raw = payload["wardrobe_outfit_order"]
            keys = [s.strip() for s in (raw if isinstance(raw, list) else str(raw).split(","))]
            keys = [k for k in keys if k]
            if len(keys) != len(_OUTFIT_ORDER_KEYS) or set(keys) != _OUTFIT_ORDER_KEYS:
                raise RepositoryError(
                    "陈列框顺序必须是五个格子的全排列（"
                    f"{','.join(sorted(_OUTFIT_ORDER_KEYS))}），收到：{keys}"
                )
            # 存成规范化的逗号串（列表入参也归一）
            payload["wardrobe_outfit_order"] = ",".join(keys)
        module_settings.patch(repos, payload)
    return get_settings(repos)
