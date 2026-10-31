# AI生成
"""企业记账模块的静态目录常量。

企业账本（``Ledger.kind == "enterprise"``）专属的科目表种子与类型目录。
核心层（``domain/catalog.py``）保持业务无关，个人侧目录在
``modules/personal/domain/catalog.py`` —— 本模块是企业侧的对位物。

设计判据（与个人模块同一条，见 ``docs/架构/模块化架构.md`` 开头）：
**这段代码离开企业记账还有没有意义？** 没有意义 ⇒ 留在这里。
"""
from __future__ import annotations

#: 企业账本的交易类型目录：``voucher`` 是企业侧新增的「借贷记账凭证」——
#: 记账人直接指定 N 借 M 贷，不经过「消费 / 收入」那种业务化封装。
#: 其余五种与个人侧同值（核心 ``TxType`` 契约），兼容既有的简化记账入口。
TRANSACTION_TYPES: list[dict] = [
    {"v": "voucher", "lbl": "记账凭证"},
    {"v": "expense", "lbl": "支出"},
    {"v": "income", "lbl": "收入"},
    {"v": "transfer", "lbl": "转账"},
    {"v": "exchange", "lbl": "换汇"},
]

#: 企业账户类型目录。企业账本里「新增科目」仍走科目树（五要素 nature），
#: 这张表只服务**资金科目**（库存现金 / 银行存款）的业务子类型选择。
ACCOUNT_TYPES: list[dict] = [
    {"v": "cash", "lbl": "库存现金", "clr": "#7e8cff", "liab": False},
    {"v": "debit", "lbl": "银行存款", "clr": "#3a8fe0", "liab": False},
    {"v": "wallet", "lbl": "第三方支付", "clr": "#1bb99a", "liab": False},
    {"v": "credit", "lbl": "信用卡", "clr": "#e04a4a", "liab": True},
    {"v": "loan", "lbl": "借款", "clr": "#a259e6", "liab": True},
    {"v": "other", "lbl": "其他", "clr": "#737b95", "liab": False},
]

# ------------------------------------------------------------------
# 企业科目表（chart of accounts）
# ------------------------------------------------------------------
#: 科目树种子（邻接表扁平写法，与个人侧 ``CATEGORY_TREE`` 同构）。
#: ``parent`` 指向根科目或中间层科目 id；``nature`` 五要素；
#: ``type`` 是业务子类型（资金叶子用 ACCOUNT_TYPES 的取值，非资金资产沿用
#: 核心 ``NON_FUNDING_ASSET_TYPES``，收支 / 权益科目恒 ``none``）。
#:
#: id 采用 ``e1_`` 前缀的助记式，播种时由 ``scoped_id`` 加域。
#: **故意不与个人侧共用 id 空间** —— 企业账本和个人账本的科目树
#: 各自独立，互不干扰。
#:
#: 三套准则的差异只体现在**标签与披露口径**（``Ledger.accounting_standard``
#: 由 ``modules/financial_statements`` 读取），科目骨架本身通用。
#: 需要按准则裁剪时在 ``CATEGORY_TREES`` 的 key 上分派。
CHART_TEMPLATE: list[dict] = [
    # ---- 资产根下的资金科目（type 走 ACCOUNT_TYPES） ----
    {"id": "e1_cash", "parent": "root_asset", "nature": "asset", "type": "cash",
     "code": "1001", "name": "库存现金", "ic": "💵", "sort": 1},
    {"id": "e1_bank", "parent": "root_asset", "nature": "asset", "type": "debit",
     "code": "1002", "name": "银行存款", "ic": "🏦", "sort": 2},
    {"id": "e1_wallet", "parent": "root_asset", "nature": "asset", "type": "wallet",
     "code": "1012", "name": "第三方支付账户", "ic": "📱", "sort": 3},
    # ---- 资产根下的经营性科目（type 走核心非资金资产类型） ----
    {"id": "e1_ar", "parent": "root_asset", "nature": "asset", "type": "none",
     "code": "1122", "name": "应收账款", "ic": "📄", "sort": 4},
    {"id": "e1_inventory", "parent": "root_asset", "nature": "asset", "type": "none",
     "code": "1405", "name": "库存商品", "ic": "📦", "sort": 5},
    {"id": "e1_prepaid", "parent": "root_asset", "nature": "asset", "type": "prepaid",
     "code": "1123", "name": "预付账款", "ic": "🧾", "sort": 6},
    {"id": "e1_fixed", "parent": "root_asset", "nature": "asset", "type": "fixed",
     "code": "1601", "name": "固定资产", "ic": "🏢", "sort": 7},
    {"id": "e1_fixed_contra", "parent": "e1_fixed", "nature": "asset", "type": "none",
     "code": "1602", "name": "累计折旧", "ic": "📉", "sort": 1, "contra": True},
    {"id": "e1_intangible", "parent": "root_asset", "nature": "asset", "type": "intangible",
     "code": "1701", "name": "无形资产", "ic": "Ⓝ", "sort": 8},
    {"id": "e1_intangible_contra", "parent": "e1_intangible", "nature": "asset", "type": "none",
     "code": "1702", "name": "累计摊销", "ic": "📉", "sort": 1, "contra": True},
    # ---- 负债根 ----
    {"id": "e1_ap", "parent": "root_liability", "nature": "liability", "type": "none",
     "code": "2202", "name": "应付账款", "ic": "📄", "sort": 1},
    {"id": "e1_tax_payable", "parent": "root_liability", "nature": "liability", "type": "none",
     "code": "2221", "name": "应交税费", "ic": "🏛", "sort": 2},
    {"id": "e1_payroll_payable", "parent": "root_liability", "nature": "liability", "type": "none",
     "code": "2211", "name": "应付职工薪酬", "ic": "👥", "sort": 3},
    {"id": "e1_contract_liab", "parent": "root_liability", "nature": "liability", "type": "none",
     "code": "2203", "name": "合同负债", "ic": "📜", "sort": 4},
    {"id": "e1_loan", "parent": "root_liability", "nature": "liability", "type": "loan",
     "code": "2001", "name": "短期借款", "ic": "🏦", "sort": 5},
    # ---- 权益根 ----
    {"id": "e1_paid_in", "parent": "root_equity", "nature": "equity", "type": "none",
     "code": "4001", "name": "实收资本", "ic": "🏛", "sort": 1},
    # ---- 收入根 ----
    {"id": "e1_rev_main", "parent": "root_income", "nature": "income", "type": "none",
     "code": "6001", "name": "主营业务收入", "ic": "💰", "sort": 1},
    {"id": "e1_rev_other", "parent": "root_income", "nature": "income", "type": "none",
     "code": "6051", "name": "其他业务收入", "ic": "➕", "sort": 2},
    {"id": "e1_rev_invest", "parent": "root_income", "nature": "income", "type": "none",
     "code": "6111", "name": "投资收益", "ic": "📈", "sort": 3},
    # ---- 支出根（成本与期间费用） ----
    {"id": "e1_cogs", "parent": "root_expense", "nature": "expense", "type": "none",
     "code": "6401", "name": "主营业务成本", "ic": "🏭", "sort": 1},
    {"id": "e1_tax_surcharge", "parent": "root_expense", "nature": "expense", "type": "none",
     "code": "6403", "name": "税金及附加", "ic": "🏛", "sort": 2},
    {"id": "e1_selling_exp", "parent": "root_expense", "nature": "expense", "type": "none",
     "code": "6601", "name": "销售费用", "ic": "📣", "sort": 3},
    {"id": "e1_admin_exp", "parent": "root_expense", "nature": "expense", "type": "none",
     "code": "6602", "name": "管理费用", "ic": "🗂", "sort": 4},
    {"id": "e1_admin_salary", "parent": "e1_admin_exp", "nature": "expense", "type": "none",
     "code": "660201", "name": "工资", "ic": "👥", "sort": 1},
    {"id": "e1_admin_rent", "parent": "e1_admin_exp", "nature": "expense", "type": "none",
     "code": "660202", "name": "房租", "ic": "🏠", "sort": 2},
    {"id": "e1_admin_office", "parent": "e1_admin_exp", "nature": "expense", "type": "none",
     "code": "660203", "name": "办公费", "ic": "🖊", "sort": 3},
    {"id": "e1_finance_exp", "parent": "root_expense", "nature": "expense", "type": "none",
     "code": "6603", "name": "财务费用", "ic": "💳", "sort": 5},
    {"id": "e1_dep_exp", "parent": "root_expense", "nature": "expense", "type": "none",
     "code": "6604", "name": "折旧费用", "ic": "📉", "sort": 6},
    {"id": "e1_amort_exp", "parent": "root_expense", "nature": "expense", "type": "none",
     "code": "6605", "name": "摊销费用", "ic": "📋", "sort": 7},
    {"id": "e1_nonop_exp", "parent": "root_expense", "nature": "expense", "type": "none",
     "code": "6711", "name": "营业外支出", "ic": "⚠️", "sort": 8},
]

#: 按会计准则分派的科目表。当前三套准则共用一套骨架
#: （general / small_business / non_profit 的差异在报表标签层，
#: 见 ``modules/financial_statements``），将来需要裁剪时在这里分派。
CATEGORY_TREES: dict[str, list[dict]] = {
    "general": CHART_TEMPLATE,
    "small_business": CHART_TEMPLATE,
    "non_profit": CHART_TEMPLATE,
}


def chart_for(standard: str | None) -> list[dict]:
    """按会计准则取科目表种子；未知准则回退通用骨架。"""
    return CATEGORY_TREES.get(standard or "general", CHART_TEMPLATE)
