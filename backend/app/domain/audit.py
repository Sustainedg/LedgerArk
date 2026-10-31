"""操作日志的**词汇表与判别规则**（纯函数，无副作用、不碰数据库）。

为什么单独一层
--------------
「一次 HTTP 写请求在日志里长什么样」这件事有**两个消费者**：

* 写入侧 ``services/audit.py::AuditMiddleware`` —— 请求结束后把 method + path 翻译成
  一条日志记录；
* 展示侧 ``routers/audit.py`` 与前端 —— 把 ``action`` / ``target_type`` 渲染成中文、
  做筛选下拉。

两者必须用**同一份**动词表与资源表。抄两份的后果不是报错，而是「写入时存的是
``update``、筛选下拉里只有『修改』选项却匹配不上」这类安静的不一致 ——
与本项目其它「唯一出口」是同一条纪律。

判别是**纯词法**的（只看 method 与 path）—— ``action_of`` / ``resource_of`` /
``target_id_of`` / ``is_recordable`` 刻意不读响应体：判据只看 method + path 就够。
**业务详情的丰富**（流水备注 / 凭证摘要）在 ``services/audit.py::record()`` 里做 ——
中间件缓冲响应体传给它，但**判据本身不依赖响应体**，保持纯词法、可单测。
"""
from __future__ import annotations

import re

# ------------------------------------------------------------------
# 动词
# ------------------------------------------------------------------
#: 全部动作。**前端筛选下拉直接照这份清单渲染**，所以增删要连文档一起改。
ACTIONS: tuple[str, ...] = (
    "create",    # 新建
    "update",    # 修改 / 切换 / 设为默认
    "delete",    # 删除（含软删除进回收站）
    "restore",   # 从回收站恢复
    "purge",     # 彻底删除（不可恢复）
    "clear",     # 清空（整个账本 / 整类数据）
    "import",    # 导入
    "export",    # 导出
    "execute",   # 手工执行一期（定期交易 / 收入分摊）
    "skip",      # 跳过一期
    "archive",   # 归档
    "other",     # 兜底：认得路径但不认得动作
)

ACTION_LABELS: dict[str, str] = {
    "create": "新增",
    "update": "修改",
    "delete": "删除",
    "restore": "恢复",
    "purge": "彻底删除",
    "clear": "清空",
    "import": "导入",
    "export": "导出",
    "execute": "执行",
    "skip": "跳过",
    "archive": "归档",
    "other": "操作",
}

# ------------------------------------------------------------------
# 资源类型
# ------------------------------------------------------------------
TARGET_TYPES: tuple[str, ...] = (
    "transaction", "account", "group", "tag", "party", "currency", "instrument_kind",
    "installment", "recurring", "income_share", "depreciation", "investment", "position",
    "todo", "wardrobe", "asset", "reports", "journal", "reconciliation", "closing",
    "ledger", "user", "settings", "attachment", "fx_rate", "module", "state",
    "database", "auth", "audit", "stats", "dashboard", "meta", "health", "other",
)

TARGET_LABELS: dict[str, str] = {
    "transaction": "流水",
    "account": "科目",
    "group": "账户分组",
    "tag": "标签",
    "party": "交易对象",
    "currency": "币种",
    "instrument_kind": "标的类型",
    "installment": "分期计划",
    "recurring": "定期交易计划",
    "income_share": "收入分摊计划",
    "depreciation": "折旧计划",
    "investment": "投资分组",
    "position": "持仓",
    "todo": "待办",
    "wardrobe": "衣柜",
    "asset": "资产",
    "reports": "报表中心",
    "journal": "凭证",
    "reconciliation": "对账记录",
    "closing": "期间结账",
    "ledger": "账本",
    "user": "用户",
    "settings": "设置",
    "attachment": "附件",
    "fx_rate": "汇率",
    "module": "功能模块",
    "state": "账本数据",
    "database": "数据库",
    "auth": "登录凭证",
    "audit": "操作日志",
    "stats": "统计",
    "dashboard": "总览",
    "meta": "元信息",
    "health": "健康检查",
    "other": "数据",
}

#: 路径前缀 → 资源类型。**顺序即优先级**（长的、更具体的必须排在前面）：
#: ``/api/instrument-kinds`` 若排在 ``/api/...`` 之后就会被吃掉。
#: ⚠️ 收官那几条（``/api/stats`` / ``/api/dashboard``）挂在 ``settings_stats.py`` 的
#: ``analytics_router``（``prefix="/api"``）下 —— 它们的路径里**没有自己的资源段**，
#: 只能按名字逐个列；后续再往 ``prefix="/api"`` 那个 router 加端点时
#: 记得回这里补一行，否则会被归到 ``other``（不报错，只是日志里名字不好读）。
_RESOURCE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("/api/instrument-kinds", "instrument_kind"),
    ("/api/income-share", "income_share"),
    ("/api/depreciations", "depreciation"),
    ("/api/reconciliations", "reconciliation"),
    ("/api/transactions", "transaction"),
    # 借贷记账凭证（企业模块）：凭证头就是一条 type="voucher" 的流水，
    # 日志资源同样归 transaction（不新增资源类型）。
    ("/api/vouchers", "transaction"),
    ("/api/installments", "installment"),
    ("/api/attachments", "attachment"),
    ("/api/currencies", "currency"),
    ("/api/investment", "investment"),
    ("/api/recurring", "recurring"),
    ("/api/reports", "reports"),
    ("/api/positions", "position"),
    ("/api/wardrobe", "wardrobe"),
    ("/api/closings", "closing"),
    ("/api/accounts", "account"),
    ("/api/settings", "settings"),
    ("/api/ledgers", "ledger"),
    ("/api/journal", "journal"),
    ("/api/modules", "module"),
    ("/api/parties", "party"),
    ("/api/groups", "group"),
    ("/api/assets", "asset"),
    ("/api/fx-rates", "fx_rate"),
    ("/api/state", "state"),
    ("/api/users", "user"),
    ("/api/audit", "audit"),
    ("/api/auth", "auth"),
    ("/api/tags", "tag"),
    ("/api/todo", "todo"),
    ("/api/meta", "meta"),
    ("/api/health", "health"),
    ("/api/db", "database"),
    ("/api/stats", "stats"),
    ("/api/dashboard", "dashboard"),
)

#: 路径里出现的**动作段**（不是主键）→ 动作动词。
#: 🚨 与 ``_ID_RE`` 是两条互相兜底的判据：这里列不全没关系，
#: 因为「不像主键的段落」本来就不会被当成 target_id（见 :func:`target_id_of`）。
_PATH_ACTIONS: dict[str, str] = {
    "batch-purge": "purge",
    "batch-restore": "restore",
    "batch-delete": "delete",
    "purge": "purge",
    "restore": "restore",
    "import": "import",
    "export": "export",
    "clear": "clear",
    "purge-all": "purge",
    "reset": "clear",
    # ``reset-demo`` = 清空并重新播种示例数据。**必须显式登记** —— 路径按 ``/`` 切段
    # 得到的是 ``reset-demo``（带连字符），不会命中上面那条 ``reset``，
    # 于是它会掉到「POST ⇒ create」的兜底上，日志里显示成「新增账本数据」。
    # 这一条正是「按方法一刀切会写错」的第二个现场（第一个是 batch-purge）。
    "reset-demo": "clear",
    "execute": "execute",
    "skip": "skip",
    "archive": "archive",
    "unarchive": "update",
    "toggle": "update",
    "activate": "update",
    "normalize": "update",
    "refresh": "update",
    "default": "update",
    "set-default": "update",
    "status": "update",
    "members": "update",
    "move": "update",
    "reorder": "update",
    "link": "update",
    "unlink": "update",
}

#: 主键形状：本项目全部主键都是 ``前缀_随机串``（``t_`` / ``a_`` / ``led_`` / ``as_`` …），
#: 另有纯数字与全大写短码（币种 / 标的代码）。**只有长得像主键的段落才写进
#: ``target_id``** —— 路径里的 ``batch-purge`` / ``trash`` / ``settings`` 这类段
#: 是子资源或动作名，写进去就是一条读不懂的日志。
_ID_RE = re.compile(r"^(?:[a-z]{1,5}_[a-z0-9]{3,}|[0-9]+|[A-Z][A-Z0-9]{2,7})$")

#: 会改数据的 HTTP 方法。GET / HEAD / OPTIONS 一律不记。
MUTATING_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})

#: 不记录的路径前缀。
#: * ``/api/audit`` —— 日志接口自己。记它只会让「看日志」这个动作把日志刷满，
#:   而且它本身就是只读的；将来加了「清空日志」，那条**有意**不记（自指悖论）。
_SKIP_PREFIXES: tuple[str, ...] = ("/api/audit",)

#: 不记录的具体路径。
#: * ``/api/auth/login`` —— 成功的登录请求**没有令牌**（令牌是它的响应），
#:   记下来只能得到一条 ``user_id = NULL`` 的「有人登录了」，没有价值；
#:   「谁登录过」属于认证审计，需要另一条链路（读请求体里的用户名），
#:   不在本期范围内 —— 见 ``docs/核心/操作日志.md`` 的已知边界。
#: * ``/api/attachments/storage-test`` / ``/api/attachments/drive/download-url`` ——
#:   两个「用 POST 表达的**只读**操作」：前者探一次存储连通性，后者签一个下载地址，
#:   **都不改任何数据**。不排除它们的话，日志里会各长出一排「新增附件」——
#:   而实际上一个附件都没新增。判据仍是「这句话在日志里说不说得通」。
#: * ``/api/mcp`` —— MCP 服务端（``app/mcp.py``）是**一条路径承载全部工具调用**的
#:   RPC 入口：纯读的 ``tools/list`` / 各查询工具与唯一的写工具 ``create_transaction``
#:   全都走 ``POST /api/mcp``。而本函数的判据**只有方法 + 路径**，分不出这一条到底是
#:   读还是写（那是请求体里的事）。不排除它的话，DSH 每同步一次工具清单就长一条
#:   「新增数据 · other」—— 实测连发 3 条纯读 ``tools/list`` 就落了 3 行假记录，
#:   且 ``user_id`` 还是 NULL（``services/audit.py`` 的 ``_bearer_user_id`` 只解 JWT，
#:   而 MCP 默认用 ``lat_`` 个人 API Token）。判据同上面两条：这句话在日志里说不说得通。
#:   代价是 MCP 那条唯一的写工具 ``create_transaction`` 也不再单独留痕。接受它，因为
#:   ①流水行自己带 ``user_id`` —— 「谁记的这笔账」仍在数据层留痕，丢的只是这次调用本身；
#:   ②``lat_`` 令牌下的 REST 写操作本来就没有操作人（既有缺口，见
#:   ``docs/核心/操作日志.md`` 的已知边界），MCP 侧并不会更差。
_SKIP_PATHS: frozenset[str] = frozenset({
    "/api/auth/login",
    "/api/attachments/storage-test",
    "/api/attachments/drive/download-url",
    "/api/mcp",
})


def resource_of(path: str) -> str:
    """路径 → 资源类型（认不出来一律 ``other``）。"""
    for prefix, target in _RESOURCE_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            return target
    return "other"


def action_of(method: str, path: str) -> str:
    """HTTP 方法 + 路径 → 动作动词。

    优先级：**路径里的动作段 > 方法本身**。
    ``DELETE /api/transactions/{id}`` 是 ``delete``，而
    ``POST /api/transactions/batch-purge`` 也应当是 ``purge`` 而不是 ``create`` ——
    后者正是「按方法一刀切」会写错的地方（"批量彻底删除"被记成"新增"）。
    """
    method = method.upper()
    segments = [s for s in path.split("/") if s]
    for seg in segments:
        hit = _PATH_ACTIONS.get(seg)
        if hit:
            return hit
    if method == "POST":
        return "create"
    if method in ("PUT", "PATCH"):
        return "update"
    if method == "DELETE":
        return "delete"
    return "other"


def target_id_of(path: str) -> str | None:
    """路径里那段**主键**（没有就返回 ``None``）。

    取第一个「长得像主键」的段落，例如 ``/api/ledgers/led_ab12/members/lm_9x``
    取的是 ``led_ab12``（外层实体），而不是成员 id —— 日志要回答的是
    「他动了哪本账本」，成员 id 只在追踪单条记录时才需要。
    """
    for seg in path.split("/"):
        if _ID_RE.match(seg):
            return seg
    return None


def summarize(action: str, target_type: str, target_id: str | None, *, detail: str = "") -> str:
    """人话摘要：``删除流水（t_ab12cdxyz）``。

    :param detail: 业务详情（如 ``支出 · ¥35.50 · 交通 · 现金 · 午餐``），
        追加在基础摘要之后。由 ``services/audit.py::record()`` 在写库时从
        数据库查得后传入 —— domain 层不碰数据库，只负责拼字符串。

    ⚠️ 落库的 ``summary`` 是「基础摘要 · detail」的拼接，但**detail 本身也
    会单独存进 ``detail`` 列**（见 ``models.OperationLog.detail``）：展示层按
    结构化字段渲染，不靠拆 ``summary`` —— 账户名里可以合法地含有 ``·``
    （币种子账户名如 ``余额宝 · 人民币``），按分隔符拆会把它们拆断。
    """
    text = f"{ACTION_LABELS.get(action, ACTION_LABELS['other'])}" \
           f"{TARGET_LABELS.get(target_type, TARGET_LABELS['other'])}"
    base = f"{text}（{target_id}）" if target_id else text
    if detail:
        return f"{base} · {detail}"
    return base


def is_recordable(method: str, path: str) -> bool:
    """这个请求该不该写进操作日志（只看方法与路径，与结果无关）。

    结果**另有一道闸**：只有响应码 < 400 才落库（见 ``services/audit.py``）。
    两道闸都在这里以外的地方判，是为了让本函数保持纯词法、可单测。
    """
    if method.upper() not in MUTATING_METHODS:
        return False
    if not path.startswith("/api"):
        return False
    if path in _SKIP_PATHS:
        return False
    return not any(path == p or path.startswith(p + "/") for p in _SKIP_PREFIXES)


__all__ = [
    "ACTIONS",
    "ACTION_LABELS",
    "MUTATING_METHODS",
    "TARGET_LABELS",
    "TARGET_TYPES",
    "action_of",
    "is_recordable",
    "resource_of",
    "summarize",
    "target_id_of",
]
