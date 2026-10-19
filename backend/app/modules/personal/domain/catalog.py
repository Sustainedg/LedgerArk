"""个人记账模块的静态目录常量。

这些常量是个人消费记账场景专属的枚举与展示预设，
核心层（domain/catalog.py）不包含任何业务类型枚举，
由各功能模块在自己的 catalog 中硬编码。
"""
from __future__ import annotations

#: 个人账户类型
ACCOUNT_TYPES: list[dict] = [
    {"v": "cash", "lbl": "现金", "clr": "#7e8cff", "liab": False},
    {"v": "debit", "lbl": "储蓄卡", "clr": "#3a8fe0", "liab": False},
    {"v": "wallet", "lbl": "电子钱包", "clr": "#1bb99a", "liab": False},
    {"v": "credit", "lbl": "信用卡", "clr": "#e04a4a", "liab": True},
    {"v": "loan", "lbl": "贷款/花呗", "clr": "#a259e6", "liab": True},
    {"v": "invest", "lbl": "投资账户", "clr": "#d98520", "liab": False},
    {"v": "prepaid", "lbl": "预付费用", "clr": "#1b9ddb", "liab": False},
    {"v": "fixed", "lbl": "固定资产", "clr": "#5f7ea6", "liab": False},
    {"v": "intangible", "lbl": "无形资产", "clr": "#8b7fd4", "liab": False},
    {"v": "other", "lbl": "其他", "clr": "#737b95", "liab": False},
]


#: 个人交易类型
TRANSACTION_TYPES: list[dict] = [
    {"v": "expense", "lbl": "支出"},
    {"v": "income", "lbl": "收入"},
    {"v": "transfer", "lbl": "转账"},
    {"v": "exchange", "lbl": "换汇"},
    {"v": "buy", "lbl": "买入"},
    {"v": "sell", "lbl": "卖出"},
]

#: 转账的**往来类型**目录（「记一笔 → 转账」页签里的类型下拉）。
#:
#: ``internal`` 是普通内部转账（两个账户都是自己的，无交易对象）；其余六种
#: 都表示这笔钱往来于「我」与某个**交易对象**之间 —— 方向由用户摆的账户决定：
#: 借入 100 时转出腿放在「应付借款」这类负债科目上，交易对象即欠出 -100 的
#: 往来余额（应付款概念）；应收方向则把「应收借款」这类资产科目摆在转入腿。
#: 余额的聚合与展示属于后续专门的往来管理模块，这里只定义词汇表。
#:
#: 单一真相源：前端下拉读 ``/api/meta`` 的 ``transferTypes``、契约层的
#: ``TransferType`` Literal 与服务层校验都以本表为准 —— 三处各抄一份的下场
#: 就是「目录加了新类型、接口还在拒」。
TRANSFER_TYPES: list[dict] = [
    {"v": "internal", "lbl": "内转"},
    {"v": "loan", "lbl": "借款"},
    {"v": "repay", "lbl": "还款"},
    {"v": "advance", "lbl": "垫付"},
    {"v": "reimburse", "lbl": "报销"},
    {"v": "collect", "lbl": "收款"},
    {"v": "prepay", "lbl": "预付"},
]

#: 个人分类树种子（邻接表扁平写法：parent 指向父科目 id）
CATEGORY_TREE: list[dict] = [
    # ---- 支出树 ----
    {"id": "exp_food", "parent": "root_expense", "name": "餐饮", "ic": "🍽", "sort": 1},
    {"id": "exp_food_lunch", "parent": "exp_food", "name": "工作餐", "ic": "🍱", "sort": 1},
    {"id": "exp_food_coffee", "parent": "exp_food", "name": "咖啡饮品", "ic": "☕", "sort": 2},
    {"id": "exp_trans", "parent": "root_expense", "name": "交通", "ic": "🚇", "sort": 2},
    {"id": "exp_shop", "parent": "root_expense", "name": "购物", "ic": "🛍", "sort": 3},
    {"id": "exp_house", "parent": "root_expense", "name": "居住", "ic": "🏠", "sort": 4},
    {"id": "exp_tel", "parent": "root_expense", "name": "通讯", "ic": "📱", "sort": 5},
    {"id": "exp_med", "parent": "root_expense", "name": "医疗", "ic": "💊", "sort": 6},
    {"id": "exp_fun", "parent": "root_expense", "name": "娱乐", "ic": "🎬", "sort": 7},
    {"id": "exp_learn", "parent": "root_expense", "name": "学习", "ic": "📚", "sort": 8},
    {"id": "exp_social", "parent": "root_expense", "name": "人情", "ic": "🎁", "sort": 9},
    {"id": "exp_travel", "parent": "root_expense", "name": "旅行", "ic": "✈", "sort": 10},
    {"id": "exp_beauty", "parent": "root_expense", "name": "美容", "ic": "💄", "sort": 11},
    {"id": "exp_pet", "parent": "root_expense", "name": "宠物", "ic": "🐾", "sort": 12},
    {"id": "exp_kid", "parent": "root_expense", "name": "育儿", "ic": "🧸", "sort": 13},
    {"id": "exp_fee", "parent": "root_expense", "name": "手续费", "ic": "💱", "sort": 14},
    {"id": "exp_tax", "parent": "root_expense", "name": "税费", "ic": "🧾", "sort": 15},
    {"id": "exp_dep", "parent": "root_expense", "name": "折旧费用", "ic": "📉", "sort": 16},
    {"id": "exp_amort", "parent": "root_expense", "name": "摊销费用", "ic": "📋", "sort": 17},
    {"id": "exp_other", "parent": "root_expense", "name": "其他", "ic": "•••", "sort": 18},
    # ---- 收入树 ----
    {"id": "inc_salary", "parent": "root_income", "name": "工资", "ic": "💼", "sort": 1},
    {"id": "inc_bonus", "parent": "root_income", "name": "奖金", "ic": "🎉", "sort": 2},
    {"id": "inc_parttime", "parent": "root_income", "name": "兼职", "ic": "🧰", "sort": 3},
    {"id": "inc_invest", "parent": "root_income", "name": "理财收益", "ic": "📈", "sort": 4},
    {"id": "inc_refund", "parent": "root_income", "name": "退款", "ic": "↩", "sort": 5},
    {"id": "inc_gift", "parent": "root_income", "name": "礼金", "ic": "🧧", "sort": 6},
    {"id": "inc_other", "parent": "root_income", "name": "其他", "ic": "•••", "sort": 7},
]

#: 旧扁平分类短码 -> 新科目 id。仅用于兼容历史导出文件与示例脚本
LEGACY_CATEGORY_IDS: dict[str, str] = {
    "food": "exp_food", "trans": "exp_trans", "shop": "exp_shop", "house": "exp_house",
    "tel": "exp_tel", "med": "exp_med", "fun": "exp_fun", "learn": "exp_learn",
    "social": "exp_social", "travel": "exp_travel", "beauty": "exp_beauty",
    "pet": "exp_pet", "kid": "exp_kid", "fee": "exp_fee", "tax": "exp_tax",
    "salary": "inc_salary", "bonus": "inc_bonus", "parttime": "inc_parttime",
    "invest": "inc_invest", "refund": "inc_refund", "gift": "inc_gift",
    "other": "exp_other",
}

#: 标签可选颜色
TAG_COLORS: list[str] = [
    "#4f6ef7", "#22a06b", "#e04a4a", "#d98520", "#a259e6", "#1b9ddb", "#7e8cff",
    "#ec4899", "#0ea5e9", "#f59e0b", "#10b981", "#ef4444", "#6366f1", "#14b8a6",
]

#: 主题色预设
ACCENT_PRESETS: list[dict] = [
    {"id": "indigo", "name": "靛蓝", "c1": "#4f6ef7", "c2": "#7e51e8"},
    {"id": "forest", "name": "森林", "c1": "#16a34a", "c2": "#0d9488"},
    {"id": "sunset", "name": "日落", "c1": "#f97316", "c2": "#ec4899"},
    {"id": "rose", "name": "玫瑰", "c1": "#ec4899", "c2": "#a855f7"},
    {"id": "ink", "name": "墨青", "c1": "#334155", "c2": "#1f2937"},
]

#: 壁纸预设
WALLPAPER_PRESETS: list[dict] = [
    {"id": "none", "name": "无（纯色）", "css": "", "tone": "auto"},
    {"id": "aurora", "name": "极光", "tone": "dark",
     "css": "linear-gradient(135deg,#667eea 0%,#764ba2 50%,#f093fb 100%)"},
    {"id": "sunset", "name": "日落", "tone": "light",
     "css": "linear-gradient(135deg,#fa709a 0%,#fee140 100%)"},
    {"id": "ocean", "name": "海洋", "tone": "light",
     "css": "linear-gradient(135deg,#2193b0 0%,#6dd5ed 100%)"},
    {"id": "forest", "name": "森林", "tone": "light",
     "css": "linear-gradient(135deg,#0ba360 0%,#3cba92 100%)"},
    {"id": "ember", "name": "余烬", "tone": "light",
     "css": "linear-gradient(135deg,#ff6e7f 0%,#bfe9ff 100%)"},
    {"id": "mesh", "name": "光斑", "tone": "light",
     "css": ("radial-gradient(at 0% 0%, #818cf8 0px, transparent 50%), "
             "radial-gradient(at 50% 0%, #f472b6 0px, transparent 50%), "
             "radial-gradient(at 100% 0%, #34d399 0px, transparent 50%), "
             "linear-gradient(180deg,#eef2ff 0%,#fdf2f8 100%)")},
    {"id": "dots", "name": "波点", "tone": "auto",
     "css": "radial-gradient(circle, #cbd5e1 1.2px, transparent 1.5px)",
     "size": "24px 24px", "bg": "#f8fafc"},
    {"id": "grid", "name": "网格", "tone": "auto",
     "css": ("linear-gradient(rgba(99,102,241,.08) 1px, transparent 1px),"
             "linear-gradient(90deg,rgba(99,102,241,.08) 1px, transparent 1px)"),
     "size": "32px 32px", "bg": "#f8fafc"},
]

#: 分期间隔
INSTALLMENT_INTERVALS: list[dict] = [
    {"v": "monthly", "lbl": "每月"},
    {"v": "biweekly", "lbl": "每两周"},
    {"v": "quarterly", "lbl": "每季度"},
]

#: 对账状态
RECON_STATUSES: list[dict] = [
    {"v": "balanced", "lbl": "已平"},
    {"v": "diff", "lbl": "有差异"},
    {"v": "adjusted", "lbl": "已调整"},
]

#: 默认币种表
DEFAULT_CURRENCIES: list[dict] = [
    {"code": "CNY", "name": "人民币", "symbol": "¥", "rate": "1"},
    {"code": "USD", "name": "美元", "symbol": "$", "rate": "7.18"},
    {"code": "HKD", "name": "港币", "symbol": "HK$", "rate": "0.92"},
    {"code": "EUR", "name": "欧元", "symbol": "€", "rate": "7.78"},
    {"code": "JPY", "name": "日元", "symbol": "¥", "rate": "0.048"},
    {"code": "GBP", "name": "英镑", "symbol": "£", "rate": "9.12"},
    {"code": "SGD", "name": "新加坡元", "symbol": "S$", "rate": "5.32"},
    {"code": "AUD", "name": "澳元", "symbol": "A$", "rate": "4.65"},
]

#: 默认账户分组
DEFAULT_GROUPS: list[dict] = [
    {"id": "g_daily", "name": "日常消费", "color": "#4f6ef7", "sort": 1},
    {"id": "g_savings", "name": "储蓄理财", "color": "#22a06b", "sort": 2},
    {"id": "g_credit", "name": "信用负债", "color": "#e04a4a", "sort": 3},
    {"id": "g_foreign", "name": "外币账户", "color": "#d98520", "sort": 4},
]

#: 默认标签
DEFAULT_TAGS: list[dict] = [
    {"id": "t_req", "name": "必要开支", "color": "#22a06b"},
    {"id": "t_cut", "name": "可削减", "color": "#d98520"},
    {"id": "t_busi", "name": "公务/报销", "color": "#1b9ddb"},
    {"id": "t_fam", "name": "家庭", "color": "#a259e6"},
    {"id": "t_heal", "name": "健康", "color": "#10b981"},
    {"id": "t_study", "name": "学习", "color": "#6366f1"},
    {"id": "t_trav", "name": "旅行", "color": "#0ea5e9"},
    {"id": "t_big", "name": "大额", "color": "#e04a4a"},
    {"id": "t_adj", "name": "对账调整", "color": "#737b95"},
    {"id": "t_inst", "name": "分期", "color": "#7e8cff"},
    {"id": "t_dep", "name": "折旧", "color": "#5f7ea6"},
]

#: 默认账户（演示用资产树）
DEFAULT_ACCOUNTS: list[dict] = [
    # ---- 资产 → 流动资产 ----
    {"id": "ast_current", "name": "流动资产", "parentId": "root_asset", "type": "other",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "🏦",
     "note": "现金与活期", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_cash", "name": "现金钱包", "parentId": "ast_current", "type": "cash", "currency": "CNY", "groupId": "g_daily",
     "initialBalance": "1200", "icon": "💵", "note": "日常现金", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_alipay", "name": "支付宝余额", "parentId": "ast_current", "type": "wallet", "currency": "CNY", "groupId": "g_daily",
     "initialBalance": "2150.50", "icon": "🅰", "note": "", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_wechat", "name": "微信零钱", "parentId": "ast_current", "type": "wallet", "currency": "CNY", "groupId": "g_daily",
     "initialBalance": "680.30", "icon": "💬", "note": "", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_cmb", "name": "招行储蓄卡", "parentId": "ast_current", "type": "debit", "currency": "CNY", "groupId": "g_savings",
     "initialBalance": "42800.50", "icon": "🏦", "note": "主工资卡", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    # ---- 资产 → 投资理财 ----
    {"id": "ast_invest", "name": "投资理财", "parentId": "root_asset", "type": "other",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "📈",
     "note": "", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_yuerj", "name": "余额宝", "parentId": "ast_invest", "type": "invest", "currency": "CNY", "groupId": "g_savings",
     "initialBalance": "15800", "icon": "📈", "note": "", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    # ---- 资产 → 外币账户 ----
    {"id": "ast_foreign", "name": "外币账户", "parentId": "root_asset", "type": "other",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "🌍",
     "note": "", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_usd", "name": "美元活期", "parentId": "ast_foreign", "type": "debit", "currency": "USD", "groupId": "g_foreign",
     "initialBalance": "3200", "icon": "🇺🇸", "note": "US Bank", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_hkd", "name": "港币账户", "parentId": "ast_foreign", "type": "debit", "currency": "HKD", "groupId": "g_foreign",
     "initialBalance": "12000", "icon": "🇭🇰", "note": "", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    # ---- 负债 → 信用负债 ----
    {"id": "lia_card", "name": "信用负债", "parentId": "root_liability", "type": "other",
     "nature": "liability", "currency": "CNY", "initialBalance": "0", "icon": "💳",
     "note": "", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_cmbcc", "name": "招行信用卡", "parentId": "lia_card", "type": "credit", "currency": "CNY", "groupId": "g_credit",
     "initialBalance": "3820", "icon": "💳", "note": "尾号 6688", "archived": False,
     "cycleStartDay": 5, "cycleEndDay": 4},
    {"id": "a_huabei", "name": "花呗", "parentId": "lia_card", "type": "loan", "currency": "CNY", "groupId": "g_credit",
     "initialBalance": "1260", "icon": "🌸", "note": "出账 1 号 / 还款 9 号", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 9},
    # ---- 资产 → 非资金资产（折旧/摊销的原值科目）----
    {"id": "ast_prepaid", "name": "预付费用", "parentId": "root_asset", "type": "prepaid",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "📋",
     "note": "预付房租等摊销的原值科目", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "ast_fixed", "name": "固定资产", "parentId": "root_asset", "type": "fixed",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "🖥",
     "note": "设备 / 车辆等折旧的原值科目", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_fixed_contra", "name": "累计折旧", "parentId": "ast_fixed", "type": "fixed",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "📉",
     "note": "备抵科目（贷方余额）", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31,
     "metaData": {"contra": True}},
    {"id": "ast_intangible", "name": "无形资产", "parentId": "root_asset", "type": "intangible",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "💡",
     "note": "软件 / 专利等摊销的原值科目", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_intangible_contra", "name": "累计摊销", "parentId": "ast_intangible", "type": "intangible",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "📉",
     "note": "备抵科目（贷方余额）", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31,
     "metaData": {"contra": True}},
]

#: 默认交易对象
DEFAULT_PARTIES: list[dict] = [
    {"id": "p_starbucks", "name": "星巴克", "kind": "商户", "tagIds": []},
    {"id": "p_meituan", "name": "美团外卖", "kind": "商户", "tagIds": ["t_cut"]},
    {"id": "p_hema", "name": "盒马鲜生", "kind": "商户", "tagIds": ["t_req"]},
    {"id": "p_didi", "name": "滴滴出行", "kind": "商户", "tagIds": []},
    {"id": "p_jd", "name": "京东", "kind": "商户", "tagIds": ["t_big"]},
    {"id": "p_apple", "name": "苹果中国", "kind": "商户", "tagIds": ["t_big", "t_inst"]},
    {"id": "p_lockfit", "name": "乐刻运动", "kind": "商户", "tagIds": ["t_heal", "t_inst"]},
    {"id": "p_sinopec", "name": "中石化加油", "kind": "商户", "tagIds": ["t_req"]},
    {"id": "p_landlord", "name": "房东王先生", "kind": "个人", "tagIds": ["t_req"]},
    {"id": "p_lina", "name": "同事李娜", "kind": "个人", "tagIds": []},
    {"id": "p_mom", "name": "妈妈", "kind": "个人", "tagIds": ["t_fam"]},
    {"id": "p_company", "name": "工资入账", "kind": "公司", "tagIds": []},
    {"id": "p_cmb", "name": "招商银行", "kind": "公司", "tagIds": []},
]

#: 个人账户类型 -> 是否负债
LIABILITY_TYPES: set[str] = {t["v"] for t in ACCOUNT_TYPES if t["liab"]}


def nature_for_type(account_type: str | None) -> str:
    """由个人账户 type 推导复式记账科目性质。"""
    if (account_type or "") in LIABILITY_TYPES:
        return "liability"
    return "asset"