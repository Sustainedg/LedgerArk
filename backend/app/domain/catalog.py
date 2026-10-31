# AI生成
"""核心层静态目录常量。

只保留任何记账场景都需要的结构性常量：
标的类型、持仓标记、根科目、系统科目。
业务类型枚举（账户类型、交易类型、分类树等）由各功能模块自行定义。
"""
from __future__ import annotations

from collections.abc import Collection

#: **保留类型：现金**（即 ``Currency.kind == "currency"``）。
CURRENCY_KIND = "currency"
CURRENCY_KIND_LABEL = "现金"

#: 「标的类型」目录的种子默认值（首次启动播种到 ``instrument_kinds`` 表）。
#: ``unit`` 是这类标的**数量的计量单位**（只影响措辞：凭证摘要「买入 1000 **股** 贵州茅台」、
#: 分录副行「1000 股 · 均价 1500」）。它必须跟着类型走而不是在代码里写死 ——
#: 类型是本项目里**用户可增删改**的目录（``instrument_kinds`` 表），
#: 写死一份 ``{"stock": "股"}`` 会让用户新建的类型（crypto / 收藏品）永远没有单位，
#: 而且不报错。空串 = 不提单位，摘要写成「买入 1000 贵州茅台」。
DEFAULT_INSTRUMENT_KINDS: list[dict] = [
    {"code": "bond", "name": "债券", "sort": 1, "unit": "张"},
    {"code": "fund", "name": "基金", "sort": 2, "unit": "份"},
    {"code": "stock", "name": "股票", "sort": 3, "unit": "股"},
    {"code": "future", "name": "期货", "sort": 4, "unit": "手"},
]


def kind_options(instrument_kinds) -> list[dict]:
    """把「现金 + 标的类型目录」压成前端下拉要的 ``{v, lbl}`` 列表。

    现金不带 ``unit``：现金类流水记的是金额，没有「一个现金」这种说法。
    """
    return [{"v": CURRENCY_KIND, "lbl": CURRENCY_KIND_LABEL}] + [
        {"v": k.code, "lbl": k.name, "unit": getattr(k, "unit", "") or ""}
        for k in instrument_kinds
    ]


def security_kind_options(instrument_kinds) -> list[dict]:
    """只取可交易标的的类型选项（买入 / 卖出表单那个「类型」下拉）。"""
    return [
        {"v": k.code, "lbl": k.name, "unit": getattr(k, "unit", "") or ""}
        for k in instrument_kinds
    ]

#: 「标的持仓科目」的 ``Account.meta_data`` 标记键。
HOLDING_FLAG = "holding"

#: 「钱包母账户」的 ``Account.meta_data`` 标记键。
#: 一个真实世界的账户（招行卡）可以有好几个币种，而**复式记账里一个币种就是
#: 一个科目**（跨币种不能直接相加，必须经汇率折算）。所以这里用一个不装钱的
#: 母账户做聚合节点，每个币种挂一个叶子。
WALLET_FLAG = "wallet"

#: 「备抵科目」的 ``Account.meta_data`` 标记键（累计折旧 / 累计摊销）。
#: 备抵科目是资产的减项，本身归 asset 性质但余额方向与正常资产相反（贷方余额）。
#: 不作为资金账户、不作为转账对手方，只作为折旧计提的分录贷方腿。
CONTRA_FLAG = "contra"

#: 非资金资产子类型 —— 它们是**科目**，不是**钱包**。
#: 预付费用 / 固定资产 / 无形资产不装钱，不计入侧栏「账户 N」，不作为收支账户腿。
#: 但可以作为转账对手方（购置固定资产 = 资产内部重分类）。
NON_FUNDING_ASSET_TYPES: frozenset[str] = frozenset({"prepaid", "fixed", "intangible"})

#: 已实现投资损益的承接科目（收入树的叶子「理财收益」）。
INVEST_PNL_ACCOUNT = "inc_invest"

#: 五大会计要素（``Account.nature``）。**前端「新增科目」的性质选择器读它**，
#: 不再在前端硬编码一份中文名 —— 那种平行映射加一个要素就要改五处，迟早漏一处。
#: 顺序即选择器里的顺序（会计恒等式的书写顺序：资产 = 负债 + 权益 + 收入 − 支出）。
#: 只有这五个值允许出现在用户输入里；``fx`` 是 ``gl_fx`` 这个系统科目专用的，
#: 它连自己的树都没有（不存在 ``root_fx``），放进来只会让人建出一个孤魂野鬼。
NATURES: list[dict] = [
    {"v": "asset", "lbl": "资产", "clr": "#3a8fe0", "desc": "现金 · 存款 · 投资"},
    {"v": "liability", "lbl": "负债", "clr": "#e04a4a", "desc": "信用卡 · 贷款"},
    {"v": "equity", "lbl": "权益", "clr": "#a259e6", "desc": "所有者投入与留存"},
    {"v": "income", "lbl": "收入", "clr": "#1bb99a", "desc": "工资 · 理财收益"},
    {"v": "expense", "lbl": "支出", "clr": "#d98520", "desc": "餐饮 · 交通 · 居住"},
]

#: 五个根科目（科目树的顶层，parent_id 为 NULL）。
#: ``code`` 是科目编码（资产=1000、负债=2000、权益=4000、收入=6000、支出=5000），
#: 企业账本凭证录入时按编码检索展示。个人账本播种时也带上但前端不展示。
ROOT_ACCOUNTS: list[dict] = [
    {"id": "root_asset", "name": "资产", "nature": "asset", "code": "1000", "ic": "💰", "sort": 1},
    {"id": "root_liability", "name": "负债", "nature": "liability", "code": "2000", "ic": "🧾", "sort": 2},
    {"id": "root_equity", "name": "权益", "nature": "equity", "code": "4000", "ic": "⚖", "sort": 3},
    {"id": "root_income", "name": "收入", "nature": "income", "code": "6000", "ic": "📥", "sort": 4},
    {"id": "root_expense", "name": "支出", "nature": "expense", "code": "5000", "ic": "📤", "sort": 5},
]

#: 根科目 id 常量
ROOT_INCOME = "root_income"
ROOT_EXPENSE = "root_expense"
ROOT_ASSET = "root_asset"

#: 收支类科目的显示前缀映射。凭证分录中 income/expense 科目的 label
#: 需加上"收入-"/"支出-"前缀，使收支科目在凭证中一目了然。
#: 仅用于展示层（label 字段），不影响 accountName 或数据库存储。
NATURE_PREFIX: dict[str, str] = {
    "income": "收入-",
    "expense": "支出-",
}


#: 账本主键前缀（与 ``db.base.StrId("led_")`` 一致）。
LEDGER_ID_PREFIX = "led_"

#: **播种实体 id 的字符预算**。``Account.id`` / ``Account.parent_id`` /
#: ``Transaction.category`` / ``JournalLine.account_id`` 这些列宽一律 32
#: （SQLite 不校验、PostgreSQL 校验），而最长的种子基础 id 是
#: ``a_intangible_contra``（19 字符）。⇒ 作用域 token 一超过 11 字符，
#: ``19 + 2 + len(token)`` 就顶破 32，**只在 PostgreSQL 上**变成
#: ``value too long for type character varying(32)``（新建用户当场失败）。
#: 实测：``l_wgd48enx9``（11）→ 32 正好贴住上限；``led_wgd48enx9``（13）
#: → 34 直接超宽。改 token 形式前先算这笔账。
SCOPED_ID_COLUMN_WIDTH = 32
LONGEST_SEED_BASE_ID = 19


def ledger_scope_token(ledger_id: str) -> str:
    """账本 id → 播种实体 id 的作用域 token（``led_xwzlyvtl7`` → ``l_wgd48enx9``）。

    剥掉 ``led_`` 前缀（4 字符）而不是整段照抄，是为了守住
    :data:`SCOPED_ID_COLUMN_WIDTH`；留下 ``l_`` 标记是为了「这是账本作用域」
    一眼可辨 —— 老库的历史后缀是 ``__u_<uid>``，两者不会混淆。
    """
    body = (ledger_id[len(LEDGER_ID_PREFIX):]
            if ledger_id.startswith(LEDGER_ID_PREFIX) else ledger_id)
    return f"l_{body}"


def user_scope_token(user_id: str) -> str:
    """用户 id → 作用域 token（``u_95bmppnx7`` 原样）。

    只在「这个库还没有账本」的过渡态用到：``User.default_ledger_id`` 为 NULL 时
    ``BaseRepository.scope()`` 也回退到 ``user_id``，两边必须同源。归一化之后
    与迁移前的老 id **逐字一致**（老 id 就是 ``<base>__u_<uid>``）。
    """
    body = user_id[len("u_"):] if user_id.startswith("u_") else user_id
    return f"u_{body}"


def scoped_id(base_id: str, scope: str | None) -> str:
    """把基础 id 拼上「作用域 token」后缀，实现 per-账本（回退 per-用户）隔离。

    ``scope`` 由 :func:`ledger_scope_token` / :func:`user_scope_token` 生成，
    **账本优先**。科目树 / 收支分类 / 系统科目 / 默认分组标签对象都是**账本内**
    的数据，两本账本必须各持一份：早先按 ``user_id`` 加域时，第二本账本播种
    每个 id 都「已存在」（其实属于第一本）而整棵骨架被静默跳过 ——
    表现为「新建分类提示成功，列表里却没有」。

    ``scope`` 为 ``None`` 时返回原 id（兼容无认证场景）。
    """
    if scope is None:
        return base_id
    return f"{base_id}__{scope}"


def resolve_scoped_id(base_id: str, existing: Collection[str],
                      scope: str | None) -> str:
    """把基础常量 id 解析成**库里真实存在**的那个 id（兼容老账本的历史后缀）。

    🚨 为什么必须有这个函数：:func:`scoped_id` 是**纯推导**，它算出来的 id
    **不保证在库里**。账本化之前播种的老账本，骨架 id 的后缀是 ``__u_<uid>``；
    而运行期的 ``scope_token`` 早已是账本优先的 ``l_<账本id 短串>``。老账本里
    已经落库的 ``__u_<uid>`` 行**按设计不做改写**（见《多账本与企业级用户体系
    设计》§15.5：改写主键要同步改写全库引用，漏一处就是悬空引用）。

    于是「算出来就当它存在」的调用点会在这种库上撞
    ``journal_lines.account_id`` 外键 ⇒ **任何写操作 500**。而它在库里的判据
    （``ensure_ledger_skeletons`` 的「有根科目就够了」）恰恰把这本老账本当作
    **健康账本**，不会补骨架 —— 两处判据合起来就是「永远修不好的死局」。
    典型症状：通知设置存不进去（``PATCH /api/settings`` 500）。

    判据顺序（``existing`` 传该账本的**全部科目 id**）：

    1. ``scoped_id(base, scope)`` 命中 ⇒ 用它（新库 / 已账本化的库走这条）；
    2. 否则找 ``base + "__"`` 前缀命中的 id ⇒ 用它（老库的历史 ``__u_<uid>`` 行）；
    3. 都没有 ⇒ 返回第 1 步的值（保持旧行为：库里真缺这个科目，由上层兜底接住）。

    第 2 步用 ``"__"`` 前缀而不是 ``base`` —— 分隔符让前缀**无歧义**：
    ``exp_food__u_x`` 命中 ``exp_food``，而 ``exp_food_lunch__u_x`` **不会**
    （它接着的是 ``_l`` 不是 ``__``）。少了这个 ``__``，「餐饮」会被「工作餐」
    顶掉，而且错得毫无声息。

    多个候选时取 ``sorted`` 的第一个：set 的迭代序不稳定，凭证每次重建的行序
    不同会在凭证明细页产生一堆没有意义的 diff（与 ``entries_from_schedule``
    那里排序的理由一致）。
    """
    scoped = scoped_id(base_id, scope)
    if scope is None or scoped in existing:
        return scoped
    prefix = base_id + "__"
    hits = sorted(i for i in existing if i.startswith(prefix))
    return hits[0] if hits else scoped


def root_id_for(nature: str | None, scope: str | None = None) -> str | None:
    """该性质的根科目 id；未知性质（如系统科目专用的 ``fx``）返回 ``None``。

    「性质 → 树」的映射只此一处（数据源是 :data:`ROOT_ACCOUNTS`），
    新建科目要落到哪棵树上、游离账户该挂回哪里，都来问它。
    """
    for item in ROOT_ACCOUNTS:
        if item["nature"] == nature:
            return scoped_id(item["id"], scope)
    return None


def resolve_root_id_for(nature: str | None, existing: Collection[str],
                        scope: str | None) -> str | None:
    """该性质的根科目，取库里**真实存在**的那一个（兼容老账本的历史后缀）。

    与 :func:`root_id_for` 的唯一差别：后者是**纯推导**，算出来的
    ``root_expense__l_<账本>`` 在账本化之前播种的老账本里**并不存在**
    （那边的后缀是 ``__u_<uid>``）。拿推导值去挂新科目，``_ensure_parent``
    的存在性校验会当场 400「父科目不存在」—— 表现是**新建账户 / 收支分类
    整个功能不可用**，而这与 ``resolve_scoped_id`` 修的是同一类错。

    ``existing`` 传该账本**全部科目 id**，用法见 ``services.ledger._existing_root``。
    """
    for item in ROOT_ACCOUNTS:
        if item["nature"] == nature:
            return resolve_scoped_id(item["id"], existing, scope)
    return None

#: 系统科目（复式记账的分录专属科目），随启动自动补齐。
SYSTEM_ACCOUNTS: list[dict] = [
    {"id": "gl_fx", "name": "汇兑损益", "nature": "fx", "type": "system", "code": "6701"},
    {"id": "gl_equity", "name": "期初权益", "nature": "equity", "type": "system", "code": "4002"},
    {"id": "gl_closing", "name": "结转损益", "nature": "equity", "type": "system", "code": "4003"},
]
