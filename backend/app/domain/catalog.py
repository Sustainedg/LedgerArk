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
    {"v": "buy", "lbl": "买入"},
    {"v": "sell", "lbl": "卖出"},
]

#: **保留类型：现金**（即 ``Currency.kind == "currency"``）。
#: 它**不在** ``instrument_kinds`` 目录里，也不允许用户增删改 ——
#: 资金账户认币种、汇率中间价、收入 / 支出这类现金类流水全挂在它上面，
#: 它是一个结构性常量。界面上统一显示成「现金」（见 ``CURRENCY_KIND_LABEL``）。
CURRENCY_KIND = "currency"
CURRENCY_KIND_LABEL = "现金"

#: 「标的类型」目录的**种子默认值**（首次启动播种到 ``instrument_kinds`` 表）。
#: 只列**可交易标的**（买入 / 卖出表单那个「类型」下拉的初值），因此不含现金。
#: 表才是唯一真相源，这里改完只影响**新建库**；老库的增删改不会被覆盖
#: （见 ``services.seed.seed_instrument_kinds``）。
DEFAULT_INSTRUMENT_KINDS: list[dict] = [
    {"code": "bond", "name": "债券", "sort": 1},
    {"code": "fund", "name": "基金", "sort": 2},
    {"code": "stock", "name": "股票", "sort": 3},
    {"code": "future", "name": "期货", "sort": 4},
]


def kind_options(instrument_kinds) -> list[dict]:
    """把「现金 + 标的类型目录」压成前端下拉要的 ``{v, lbl}`` 列表。

    ``instrument_kinds`` 是 ORM 行（.code / .name）；领域层不 import db，
    只按属性取值，因此这里不需要（也不该）感知 ``InstrumentKind`` 这个类。

    前端拿它渲染两处：**新增标的**的类型下拉（含现金）与
    **买入 / 卖出**的类型下拉（只取非现金项，见 ``security_kind_options``）。
    """
    return [{"v": CURRENCY_KIND, "lbl": CURRENCY_KIND_LABEL}] + [
        {"v": k.code, "lbl": k.name} for k in instrument_kinds
    ]


def security_kind_options(instrument_kinds) -> list[dict]:
    """只取**可交易标的**的类型选项（买入 / 卖出表单那个「类型」下拉）。

    与 ``kind_options`` 同源、只是去掉现金；不再是写死的 ``SECURITY_KINDS``
    过滤 —— 那张 frozenset 加一种类型就要改好几处（期货当年就是这么被漏的）。
    """
    return [{"v": k.code, "lbl": k.name} for k in instrument_kinds]

#: 「标的持仓科目」的 ``Account.meta_data`` 标记键。
#: 买入 / 卖出时后端按标的代码**自动建**一个持仓科目承载数量与成本（复式记账的借方，
#: 见 ``domain/double_entry.build_journal``），但它**不是用户账户**：
#: 用户在买入表单里只选「资金账户 + 标的类型 + 标的」，既不创建也不选择它。
#: 账户页 / 账户下拉 / 侧栏计数一律按这个标记把它挡在外面（``services.state``）。
#: 与 ``meta_data.root`` 同类：靠创建时打的标记识别，因此**必须配回填路径**
#: （``services.seed.adopt_holding_accounts``）——
#: 老库里由用户手工建的证券账户、以及导入备份带回来的行，都靠它补上标记。
HOLDING_FLAG = "holding"

#: **已实现投资损益**的承接科目（收入树的叶子「理财收益」）。
#: 买卖差额一律投这里，**收益贷记、损失借记** —— 亏损表现为该科目的负余额，
#: 不另开「投资损失」科目。刻意复用现成科目而不动 ``gl_fx``：
#: ``gl_fx`` 的语义必须严格锁死为「交易日中间价点差」，一旦被当成兜平账户，
#: 汇兑页的合计与逐笔明细就再也对不上了（见 G3）。
INVEST_PNL_ACCOUNT = "inc_invest"

#: 五个**根科目**（科目树的顶层，``parent_id`` 为 NULL）。
#: 它们取代了原来的 ``gl_income`` / ``gl_expense`` 汇总科目 —— 根科目本身就承担
#: 「本期收入合计 / 本期支出合计」的职责，而且因为能无限嵌套，顺带把收支多层
#: 分类的问题一起解决了。父级只是聚合文件夹，**自身不装钱**。
ROOT_ACCOUNTS: list[dict] = [
    {"id": "root_asset", "name": "资产", "nature": "asset", "ic": "💰", "sort": 1},
    {"id": "root_liability", "name": "负债", "nature": "liability", "ic": "🧾", "sort": 2},
    {"id": "root_equity", "name": "权益", "nature": "equity", "ic": "⚖", "sort": 3},
    {"id": "root_income", "name": "收入", "nature": "income", "ic": "📥", "sort": 4},
    {"id": "root_expense", "name": "支出", "nature": "expense", "ic": "📤", "sort": 5},
]

#: 根科目 id 常量（给 double_entry / closing / ledger 引用，避免各处写死字符串）。
ROOT_INCOME = "root_income"
ROOT_EXPENSE = "root_expense"
#: 资产根。**标的持仓科目**（后端按标的自动维护的那些）挂在它下面，
#: 因此「净资产 / 试算平衡按树聚合」时它们与普通资产账户同处一棵树。
ROOT_ASSET = "root_asset"

#: **分类树种子**（邻接表扁平写法：``parent`` 指向父科目 id）。
#: 叶子才是能记账的科目，父科目随手加层即可 —— 「餐饮 → 工作餐 → 团建聚餐」
#: 这种三层以上结构和两层在实现上没有任何区别。
#: 旧的 ``food`` / ``salary`` 短码退化成历史遗留，新 id 一律带 ``exp_`` /
#: ``inc_`` 前缀，这样收入与支出各自的「其他」（旧数据里叫同一个 ``other``）
#: 才不会撞成一列。
CATEGORY_TREE: list[dict] = [
    # ---- 支出树 ----
    {"id": "exp_food", "parent": ROOT_EXPENSE, "name": "餐饮", "ic": "🍽", "sort": 1},
    {"id": "exp_food_lunch", "parent": "exp_food", "name": "工作餐", "ic": "🍱", "sort": 1},
    {"id": "exp_food_coffee", "parent": "exp_food", "name": "咖啡饮品", "ic": "☕", "sort": 2},
    {"id": "exp_trans", "parent": ROOT_EXPENSE, "name": "交通", "ic": "🚇", "sort": 2},
    {"id": "exp_shop", "parent": ROOT_EXPENSE, "name": "购物", "ic": "🛍", "sort": 3},
    {"id": "exp_house", "parent": ROOT_EXPENSE, "name": "居住", "ic": "🏠", "sort": 4},
    {"id": "exp_tel", "parent": ROOT_EXPENSE, "name": "通讯", "ic": "📱", "sort": 5},
    {"id": "exp_med", "parent": ROOT_EXPENSE, "name": "医疗", "ic": "💊", "sort": 6},
    {"id": "exp_fun", "parent": ROOT_EXPENSE, "name": "娱乐", "ic": "🎬", "sort": 7},
    {"id": "exp_learn", "parent": ROOT_EXPENSE, "name": "学习", "ic": "📚", "sort": 8},
    {"id": "exp_social", "parent": ROOT_EXPENSE, "name": "人情", "ic": "🎁", "sort": 9},
    {"id": "exp_travel", "parent": ROOT_EXPENSE, "name": "旅行", "ic": "✈", "sort": 10},
    {"id": "exp_beauty", "parent": ROOT_EXPENSE, "name": "美容", "ic": "💄", "sort": 11},
    {"id": "exp_pet", "parent": ROOT_EXPENSE, "name": "宠物", "ic": "🐾", "sort": 12},
    {"id": "exp_kid", "parent": ROOT_EXPENSE, "name": "育儿", "ic": "🧸", "sort": 13},
    {"id": "exp_fee", "parent": ROOT_EXPENSE, "name": "手续费", "ic": "💱", "sort": 14},
    {"id": "exp_tax", "parent": ROOT_EXPENSE, "name": "税费", "ic": "🧾", "sort": 15},
    {"id": "exp_other", "parent": ROOT_EXPENSE, "name": "其他", "ic": "•••", "sort": 16},
    # ---- 收入树 ----
    {"id": "inc_salary", "parent": ROOT_INCOME, "name": "工资", "ic": "💼", "sort": 1},
    {"id": "inc_bonus", "parent": ROOT_INCOME, "name": "奖金", "ic": "🎉", "sort": 2},
    {"id": "inc_parttime", "parent": ROOT_INCOME, "name": "兼职", "ic": "🧰", "sort": 3},
    {"id": "inc_invest", "parent": ROOT_INCOME, "name": "理财收益", "ic": "📈", "sort": 4},
    {"id": "inc_refund", "parent": ROOT_INCOME, "name": "退款", "ic": "↩", "sort": 5},
    {"id": "inc_gift", "parent": ROOT_INCOME, "name": "礼金", "ic": "🧧", "sort": 6},
    {"id": "inc_other", "parent": ROOT_INCOME, "name": "其他", "ic": "•••", "sort": 7},
]

#: 旧扁平分类短码 -> 新科目 id。仅用于**兼容历史导出文件与示例脚本**，
#: 正常路径里 ``transactions.category`` 存的已经是科目 id，不需要这层转换。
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

#: 默认账户。**演示用资产树**：层级用 ``parentId`` 表达，缺 ``parentId`` 的挂在对应
#: 根科目下。叶子才是真正能记账的账户，中间层只是聚合文件夹。
#: ``groupId`` 保留 —— 分组与层级是两个正交视角，用户可以只用其中一种。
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

#: 系统科目（复式记账的分录专属科目），随启动自动补齐。
#: ``gl_income`` / ``gl_expense`` 已在「分类 = 账户」改造中**退役** —— 收入 / 支出
#: 两棵树自己就是汇总科目（``root_income`` / ``root_expense`` 的上卷值即本期合计），
#: 再保留这两个汇总科目会把每一笔收入记两遍，而且试算平衡照样平、不报错。
SYSTEM_ACCOUNTS: list[dict] = [
    {"id": "gl_fx", "name": "汇兑损益", "nature": "fx", "type": "system"},
    {"id": "gl_equity", "name": "期初权益", "nature": "equity", "type": "system"},
    #: 月末结账的结转归宿：已结账期间的损益累计在这里（贷方余额 = 累计已结账利润）。
    #: 不把结转损益并进 gl_equity，否则「期初权益」这个标签会同时承担期初与留存收益
    #: 两种含义，试算平衡表里再也读不出「累计已结账利润」这个数。
    {"id": "gl_closing", "name": "结转损益", "nature": "equity", "type": "system"},
]


def nature_for_type(account_type: str | None) -> str:
    """由账户 type 推导复式记账科目性质。"""
    if (account_type or "") in LIABILITY_TYPES:
        return "liability"
    return "asset"
