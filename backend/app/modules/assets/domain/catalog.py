"""资产的领域常量：状态白名单 + 默认分类种子。

与核心层「``Transaction.type`` / ``Account.type`` 不做枚举强校验、
业务类型硬编码在模块里」是同一条设计（见 ``docs/架构/模块化架构.md`` §四）：
核心层保持业务无关，本模块自己的枚举只活在这个文件里。

⚠️ 这里**只有「状态」是写死的枚举**。「分类」是**用户可以增删改的目录**
（``asset_categories`` 表，同投资模块的 ``instrument_kinds``）——
所以本文件只提供默认分类的**种子**，不是分类的合法值白名单。
"""
from __future__ import annotations

#: 资产状态。取值是**英文短码**（存库），展示文案在 ``STATUS_LABELS``。
#: ⚠️ 必须与 ``schemas/contracts.py::AssetStatus`` 的 ``Literal`` **逐字一致** ——
#: 契约层负责挡住「用户没走界面直接打接口」传进来的野值，这里是服务层的第二道。
ASSET_STATUSES: tuple[str, ...] = ("in_use", "idle", "disposed")

STATUS_LABELS: dict[str, str] = {
    "in_use": "在用",
    "idle": "闲置",
    "disposed": "已处置",
}

DEFAULT_STATUS = "in_use"

#: 默认资产分类 —— 用户**第一次**打开资产管理时按用户播种（见
#: ``services/categories.py::ensure_default_categories``，幂等）。
#:
#: 与衣柜的固定三分类（衣服 / 裤子 / 鞋子）不同，分类是**用户可以自己增删改**的
#: 目录（同 ``instrument_kinds``）。这里给的只是「开箱可用」的六个最常见类别：
#: 房产 / 汽车 / 数码 / 家电 / 收藏品 / 其他。
#:
#: ``sort`` 让常见大件排在前面；``icon`` 是一个 emoji；颜色沿用项目主题的中性色系，
#: 避免与账务的涨跌红绿语义混淆。
DEFAULT_CATEGORIES: tuple[dict, ...] = (
    {"name": "房产", "icon": "🏠", "color": "#3b82f6", "sort": 10},
    {"name": "汽车", "icon": "🚗", "color": "#ef4444", "sort": 20},
    {"name": "数码", "icon": "💻", "color": "#8b5cf6", "sort": 30},
    {"name": "家电", "icon": "📺", "color": "#14b8a6", "sort": 40},
    {"name": "收藏品", "icon": "🏺", "color": "#f59e0b", "sort": 50},
    {"name": "其他", "icon": "📦", "color": "#737b95", "sort": 60},
)


def is_valid_status(value: str) -> bool:
    """状态白名单校验（服务层的第二道防线）。"""
    return (value or "") in ASSET_STATUSES


def label_for_status(value: str) -> str:
    """状态 → 中文名；未知值原样返回（不抛错，避免统计页因为一条脏数据整页 500）。"""
    return STATUS_LABELS.get(value, value or "")
