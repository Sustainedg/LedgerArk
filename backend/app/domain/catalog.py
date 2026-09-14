"""静态目录常量。

这些是与业务无关的「枚举 + 展示预设」，原本硬编码在前端 ``app.js`` 顶部，
现在统一由后端提供（``GET /api/meta``），前端只做渲染，保证前后端认知一致。
"""
from __future__ import annotations

#: 账户类型
ACCOUNT_TYPES: list[dict] = [
    {"v": "cash", "lbl": "现金", "clr": "#7e8cff", "liab": False},
    {"v": "debit", "lbl": "储蓄卡", "clr": "#3a8fe0", "liab": False},
    {"v": "wallet", "lbl": "电子钱包", "clr": "#1bb99a", "liab": False},
    {"v": "credit", "lbl": "信用卡", "clr": "#e04a4a", "liab": True},
    {"v": "loan", "lbl": "贷款/花呗", "clr": "#a259e6", "liab": True},
    {"v": "invest", "lbl": "投资账户", "clr": "#d98520", "liab": False},
    {"v": "other", "lbl": "其他", "clr": "#737b95", "liab": False},
]

#: 交易类型
TRANSACTION_TYPES: list[dict] = [
    {"v": "expense", "lbl": "支出"},
    {"v": "income", "lbl": "收入"},
    {"v": "transfer", "lbl": "转账"},
    {"v": "exchange", "lbl": "换汇"},
]

#: 分类预设
CATEGORY_PRESETS: dict[str, list[dict]] = {
    "expense": [
        {"v": "food", "lbl": "餐饮", "ic": "🍽"},
        {"v": "trans", "lbl": "交通", "ic": "🚇"},
        {"v": "shop", "lbl": "购物", "ic": "🛍"},
        {"v": "house", "lbl": "居住", "ic": "🏠"},
        {"v": "tel", "lbl": "通讯", "ic": "📱"},
        {"v": "med", "lbl": "医疗", "ic": "💊"},
        {"v": "fun", "lbl": "娱乐", "ic": "🎬"},
        {"v": "learn", "lbl": "学习", "ic": "📚"},
        {"v": "social", "lbl": "人情", "ic": "🎁"},
        {"v": "travel", "lbl": "旅行", "ic": "✈"},
        {"v": "beauty", "lbl": "美容", "ic": "💄"},
        {"v": "pet", "lbl": "宠物", "ic": "🐾"},
        {"v": "kid", "lbl": "育儿", "ic": "🧸"},
        {"v": "fee", "lbl": "手续费", "ic": "💱"},
        {"v": "tax", "lbl": "税费", "ic": "🧾"},
        {"v": "other", "lbl": "其他", "ic": "•••"},
    ],
    "income": [
        {"v": "salary", "lbl": "工资", "ic": "💼"},
        {"v": "bonus", "lbl": "奖金", "ic": "🎉"},
        {"v": "parttime", "lbl": "兼职", "ic": "🧰"},
        {"v": "invest", "lbl": "理财收益", "ic": "📈"},
        {"v": "refund", "lbl": "退款", "ic": "↩"},
        {"v": "gift", "lbl": "礼金", "ic": "🧧"},
        {"v": "other", "lbl": "其他", "ic": "•••"},
    ],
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
    # tone 标注壁纸的明暗基调，供前端决定压色蒙版强度：
    #   dark/light = 壁纸固有明暗；auto = 跟随当前明暗模式（如纯色底纹）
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
]

#: 默认账户
DEFAULT_ACCOUNTS: list[dict] = [
    {"id": "a_cash", "name": "现金钱包", "type": "cash", "currency": "CNY", "groupId": "g_daily",
     "initialBalance": "1200", "icon": "💵", "note": "日常现金", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_alipay", "name": "支付宝余额", "type": "wallet", "currency": "CNY", "groupId": "g_daily",
     "initialBalance": "2150.50", "icon": "🅰", "note": "", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_wechat", "name": "微信零钱", "type": "wallet", "currency": "CNY", "groupId": "g_daily",
     "initialBalance": "680.30", "icon": "💬", "note": "", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_cmb", "name": "招行储蓄卡", "type": "debit", "currency": "CNY", "groupId": "g_savings",
     "initialBalance": "42800.50", "icon": "🏦", "note": "主工资卡", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_yuerj", "name": "余额宝", "type": "invest", "currency": "CNY", "groupId": "g_savings",
     "initialBalance": "15800", "icon": "📈", "note": "", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_cmbcc", "name": "招行信用卡", "type": "credit", "currency": "CNY", "groupId": "g_credit",
     "initialBalance": "3820", "icon": "💳", "note": "尾号 6688", "archived": False,
     "cycleStartDay": 5, "cycleEndDay": 4},
    {"id": "a_huabei", "name": "花呗", "type": "loan", "currency": "CNY", "groupId": "g_credit",
     "initialBalance": "1260", "icon": "🌸", "note": "出账 1 号 / 还款 9 号", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 9},
    {"id": "a_usd", "name": "美元活期", "type": "debit", "currency": "USD", "groupId": "g_foreign",
     "initialBalance": "3200", "icon": "🇺🇸", "note": "US Bank", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_hkd", "name": "港币账户", "type": "debit", "currency": "HKD", "groupId": "g_foreign",
     "initialBalance": "12000", "icon": "🇭🇰", "note": "", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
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

#: 账户类型 -> 是否负债
LIABILITY_TYPES: set[str] = {t["v"] for t in ACCOUNT_TYPES if t["liab"]}

#: 系统科目（复式记账的损益 / 权益 / 汇兑损益兜底科目），随启动自动补齐
SYSTEM_ACCOUNTS: list[dict] = [
    {"id": "gl_income", "name": "收入汇总", "nature": "income", "type": "system"},
    {"id": "gl_expense", "name": "费用汇总", "nature": "expense", "type": "system"},
    {"id": "gl_fx", "name": "汇兑损益", "nature": "fx", "type": "system"},
    {"id": "gl_equity", "name": "期初权益", "nature": "equity", "type": "system"},
    #: 月末结账的结转归宿：已结账期间的损益累计在这里（贷方余额 = 累计已结账利润）。
    #: 不把结转损益并进 gl_equity，否则「期初权益」这个标签会同时承担期初与留存收益
    #: 两种含义，试算平衡表里再也读不出「累计已结账利润」这个数。
    {"id": "gl_closing", "name": "结转损益", "nature": "equity", "type": "system"},
]

#: 系统科目 ID -> nature（供分录生成快速查找）
SYSTEM_ACCOUNT_IDS: dict[str, str] = {a["id"]: a["nature"] for a in SYSTEM_ACCOUNTS}


def nature_for_type(account_type: str | None) -> str:
    """由账户 type 推导复式记账科目性质。"""
    if (account_type or "") in LIABILITY_TYPES:
        return "liability"
    return "asset"


ASSET_NATURES: set[str] = {"asset"}
LIABILITY_NATURES: set[str] = {"liability"}


def is_liability_nature(nature: str | None) -> bool:
    return (nature or "") in LIABILITY_NATURES


def account_type_label(value: str) -> str:
    for t in ACCOUNT_TYPES:
        if t["v"] == value:
            return t["lbl"]
    return value


def category_label(kind: str, value: str) -> str:
    for c in CATEGORY_PRESETS.get(kind, []):
        if c["v"] == value:
            return c["lbl"]
    for c in CATEGORY_PRESETS.get("expense", []):
        if c["v"] == value:
            return c["lbl"]
    return value
