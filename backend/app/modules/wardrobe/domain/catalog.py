"""电子衣柜的领域常量：衣物类别、状态、默认季节标签。

与核心层「``Transaction.type`` / ``Account.type`` 不做枚举强校验、
业务类型硬编码在模块里」是同一条设计（见 ``docs/架构/模块化架构.md`` §四）：
核心层保持业务无关，衣柜自己的枚举只活在这个文件里。
"""
from __future__ import annotations

#: 衣物类别。
#: ⚠️ 必须与 ``schemas/contracts.py::WardrobeCategory`` 的 ``Literal`` **逐字一致** ——
#: 契约层负责挡住「用户没走界面直接打接口」传进来的野值，这里是服务层的第二道。
WARDROBE_CATEGORIES: tuple[str, ...] = ("clothes", "pants", "shoes")

#: 类别 → 中文名（前端渲染标签、后端统计下发的 ``label`` 都取自这里）。
CATEGORY_LABELS: dict[str, str] = {
    "clothes": "衣服",
    "pants": "裤子",
    "shoes": "鞋子",
}

#: 衣物状态。取值是**英文短码**（存库），展示文案在 ``STATUS_LABELS``。
WARDROBE_STATUSES: tuple[str, ...] = ("in_use", "idle", "retired")

STATUS_LABELS: dict[str, str] = {
    "in_use": "在穿",
    "idle": "闲置",
    "retired": "已淘汰",
}

DEFAULT_STATUS = "in_use"
DEFAULT_CATEGORY = "clothes"

#: 默认季节标签 —— 用户**第一次**打开衣柜时按用户播种（见
#: ``services/tags.py::ensure_default_tags``，幂等）。
#:
#: ``sort`` 让「夏 → 秋 → 冬」按季节顺序排（而不是按拼音 / 创建时间），
#: 颜色沿用项目主题的中性色系，避免与账务的涨跌红绿语义混淆。
DEFAULT_TAGS: tuple[dict, ...] = (
    {"name": "夏装", "color": "#f59e0b", "sort": 10},
    {"name": "秋装", "color": "#b45309", "sort": 20},
    {"name": "冬装", "color": "#3b82f6", "sort": 30},
)


def is_valid_category(value: str) -> bool:
    """类别白名单校验（服务层的第二道防线）。"""
    return (value or "") in WARDROBE_CATEGORIES


def is_valid_status(value: str) -> bool:
    """状态白名单校验。"""
    return (value or "") in WARDROBE_STATUSES


def label_for_category(value: str) -> str:
    """类别 → 中文名；未知值原样返回（不抛错，避免统计页因为一条脏数据整页 500）。"""
    return CATEGORY_LABELS.get(value, value or "")


def label_for_status(value: str) -> str:
    return STATUS_LABELS.get(value, value or "")
