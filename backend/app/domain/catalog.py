"""核心层静态目录常量。

只保留任何记账场景都需要的结构性常量：
标的类型、持仓标记、根科目、系统科目。
业务类型枚举（账户类型、交易类型、分类树等）由各功能模块自行定义。
"""
from __future__ import annotations

#: **保留类型：现金**（即 ``Currency.kind == "currency"``）。
CURRENCY_KIND = "currency"
CURRENCY_KIND_LABEL = "现金"

#: 「标的类型」目录的种子默认值（首次启动播种到 ``instrument_kinds`` 表）。
DEFAULT_INSTRUMENT_KINDS: list[dict] = [
    {"code": "bond", "name": "债券", "sort": 1},
    {"code": "fund", "name": "基金", "sort": 2},
    {"code": "stock", "name": "股票", "sort": 3},
    {"code": "future", "name": "期货", "sort": 4},
]


def kind_options(instrument_kinds) -> list[dict]:
    """把「现金 + 标的类型目录」压成前端下拉要的 ``{v, lbl}`` 列表。"""
    return [{"v": CURRENCY_KIND, "lbl": CURRENCY_KIND_LABEL}] + [
        {"v": k.code, "lbl": k.name} for k in instrument_kinds
    ]


def security_kind_options(instrument_kinds) -> list[dict]:
    """只取可交易标的的类型选项（买入 / 卖出表单那个「类型」下拉）。"""
    return [{"v": k.code, "lbl": k.name} for k in instrument_kinds]

#: 「标的持仓科目」的 ``Account.meta_data`` 标记键。
HOLDING_FLAG = "holding"

#: 已实现投资损益的承接科目（收入树的叶子「理财收益」）。
INVEST_PNL_ACCOUNT = "inc_invest"

#: 五个根科目（科目树的顶层，parent_id 为 NULL）。
ROOT_ACCOUNTS: list[dict] = [
    {"id": "root_asset", "name": "资产", "nature": "asset", "ic": "💰", "sort": 1},
    {"id": "root_liability", "name": "负债", "nature": "liability", "ic": "🧾", "sort": 2},
    {"id": "root_equity", "name": "权益", "nature": "equity", "ic": "⚖", "sort": 3},
    {"id": "root_income", "name": "收入", "nature": "income", "ic": "📥", "sort": 4},
    {"id": "root_expense", "name": "支出", "nature": "expense", "ic": "📤", "sort": 5},
]

#: 根科目 id 常量
ROOT_INCOME = "root_income"
ROOT_EXPENSE = "root_expense"
ROOT_ASSET = "root_asset"

#: 系统科目（复式记账的分录专属科目），随启动自动补齐。
SYSTEM_ACCOUNTS: list[dict] = [
    {"id": "gl_fx", "name": "汇兑损益", "nature": "fx", "type": "system"},
    {"id": "gl_equity", "name": "期初权益", "nature": "equity", "type": "system"},
    {"id": "gl_closing", "name": "结转损益", "nature": "equity", "type": "system"},
]
