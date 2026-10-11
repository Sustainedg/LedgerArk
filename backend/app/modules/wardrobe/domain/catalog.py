"""电子衣柜的领域常量：槽位、季节、状态、大组。

与核心层「``Transaction.type`` / ``Account.type`` 不做枚举强校验、
业务类型硬编码在模块里」是同一条设计（见 ``docs/架构/模块化架构.md`` §四）：
核心层保持业务无关，衣柜自己的枚举只活在这个文件里。

衣柜是**相册**模型：槽位五分（服装拆成上装 / 下装 / 外套，鞋子、配饰各自一个槽位），
槽位下的**类型**（T恤 / 衬衫 / 风衣 / 运动鞋 …）是用户自建目录（``wardrobe_types`` 表），
不是这里的常量。
"""
from __future__ import annotations

#: 衣物槽位。
#: ⚠️ 必须与 ``schemas/contracts.py::WardrobeSlot`` 的 ``Literal`` **逐字一致** ——
#: 契约层负责挡住「用户没走界面直接打接口」传进来的野值，这里是服务层的第二道。
WARDROBE_SLOTS: tuple[str, ...] = ("top", "bottom", "coat", "shoes", "accessory")

#: 槽位 → 中文名。
SLOT_LABELS: dict[str, str] = {
    "top": "上装",
    "bottom": "下装",
    "coat": "外套",
    "shoes": "鞋子",
    "accessory": "配饰",
}

#: 槽位所属的大组：服装（上装 + 下装 + 外套）、鞋子、配饰。
SLOT_GROUPS: dict[str, str] = {
    "top": "clothing",
    "bottom": "clothing",
    "coat": "clothing",
    "shoes": "shoes",
    "accessory": "accessory",
}

#: 大组 → 中文名（相册按大组分区，组内再按槽位分节）。
GROUP_LABELS: dict[str, str] = {
    "clothing": "服装",
    "shoes": "鞋子",
    "accessory": "配饰",
}

#: 季节（多选枚举）。
#: ⚠️ 必须与 ``schemas/contracts.py::WardrobeSeason`` 的 ``Literal`` **逐字一致**。
WARDROBE_SEASONS: tuple[str, ...] = ("spring", "summer", "autumn", "winter")

SEASON_LABELS: dict[str, str] = {
    "spring": "春",
    "summer": "夏",
    "autumn": "秋",
    "winter": "冬",
}

#: 衣物状态。取值是**英文短码**（存库），展示文案在 ``STATUS_LABELS``。
WARDROBE_STATUSES: tuple[str, ...] = ("in_use", "idle", "retired")

STATUS_LABELS: dict[str, str] = {
    "in_use": "在穿",
    "idle": "闲置",
    "retired": "已淘汰",
}

DEFAULT_STATUS = "in_use"
DEFAULT_SLOT = "top"


def is_valid_slot(value: str) -> bool:
    """槽位白名单校验（服务层的第二道防线）。"""
    return (value or "") in WARDROBE_SLOTS


def is_valid_season(value: str) -> bool:
    """季节白名单校验。"""
    return (value or "") in WARDROBE_SEASONS


def is_valid_status(value: str) -> bool:
    """状态白名单校验。"""
    return (value or "") in WARDROBE_STATUSES


def label_for_slot(value: str) -> str:
    """槽位 → 中文名；未知值原样返回（不抛错，避免统计页因为一条脏数据整页 500）。"""
    return SLOT_LABELS.get(value, value or "")


def label_for_group(value: str) -> str:
    """大组 → 中文名；未知值原样返回。"""
    return GROUP_LABELS.get(value, value or "")


def label_for_season(value: str) -> str:
    return SEASON_LABELS.get(value, value or "")


def label_for_status(value: str) -> str:
    return STATUS_LABELS.get(value, value or "")


def group_for_slot(value: str) -> str:
    """槽位 → 大组；未知槽位归入服装组（兜底，不抛错）。"""
    return SLOT_GROUPS.get(value, "clothing")
