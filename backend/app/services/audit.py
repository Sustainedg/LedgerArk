"""操作日志：**记录**（中间件，自动）、**查询**（日志页，只读）。

为什么记录走中间件，而不是在每个路由里调一次
--------------------------------------------
「把每次写操作记下来」这件事有三种实现位置，取舍如下：

1. **每个路由处理函数里调一次 ``record()``** —— 全库 214 个操作，其中写操作近百。
   漏一个是**静默**的：日志页会少一类动作，而没有任何东西会变红。而且它把
   「审计」这件事的责任摊给了每一个新写的接口。
2. **仓储层钩子（``BaseRepository.after_write``）** —— 诱人，但会爆炸：
   ``services/journaling`` 每次写流水都会**整本重建**分录（先删后插），
   于是「记一笔支出」这一下会在日志里长出几十条 ``journal_line``。
   审计日志被噪音淹没的效果，等同于没有。
3. **一个 ASGI 中间件**（本模块采用）—— 只看 ``method + path``，与业务代码零耦合，
   新加的写接口**天然被覆盖**，没有「忘了埋点」这条路径。

代价是它只知道「谁、什么时候、打了哪个接口」，不知道业务细节（改成了什么值）。
那是**有意的取舍**：日志的职责是回答「谁动过这笔账」，而不是做数据版本快照 ——
后者是另一件更重的事（回滚、差异对比），本项目没做。

**业务详情丰富**（2026-10-31 增）：中间件在缓冲响应体后，对 transaction / journal /
account / recurring / installment / party / tag / currency / ledger / settings 等资源
**回查数据库**提取业务摘要（流水类型+备注 / 凭证行摘要 / 科目名称 / 计划名称 / 交易对象
名称 / 标签名称 / 币种代码 / 账本名称 / 修改的设置项），追加到 ``summary`` 字段。
判据（``domain.audit``）仍保持纯词法 —— 丰富只在 ``record()`` 里做，不影响
``is_recordable`` / ``action_of`` 等纯函数。回查走 ``Repositories`` 门面
（仓储层唯一入口），不直接拼 SQL。

三道闸（缺一条就会记错）
------------------------
1. **只记写方法**：``domain.audit.is_recordable()``（``MUTATING_METHODS``）。
2. **只记成功**（``status < 400``）：失败的写请求在业务侧已**整笔回滚**
   （``core.session_commit.py``：4xx/5xx 一律 rollback）。把回滚掉的请求记成
   「他改了数据」是**假证据**，比不记更坏 —— 排查时会照着一条根本没发生的事去查。
3. **失败不影响业务**：写日志的异常一律吞掉并记 error 日志。
   用户的操作已经成功了，不该因为「审计写不进去」而看到 500。
   代价是审计可能漏记（极端情况），这个方向的失效是**可接受**的；
   反方向（日志写失败却让业务失败）不可接受。

会话与时机
----------
写日志**必须另开一个会话**，而且必须在**业务会话提交之后**：业务回滚时不能留下日志。
中间件在 ``main.py`` 里的注册顺序把这一点钉死了 —— 它排在
``SessionCommitMiddleware`` **外层**（后注册 = 更外层），于是它的
``send_wrapper`` 跑在业务提交**之后**；同时它排在 CORS / GZip 之内，
不干扰那两个的既有行为。改 ``main.py`` 的中间件顺序会**静默**破坏这条判据。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.security import decode_token
from ..db.engine import db
from ..db.models import OperationLog, User
from ..domain import audit as audit_domain
from ..domain.money import from_minor
from ..repositories.repos import Repositories
from .serializers import operation_log_out, user_labels

log = logging.getLogger("ledger.audit")

#: 接口支持的观察范围。缺省 ``ledger``。
#: * ``mine``   —— 只看自己（跨账本）
#: * ``ledger`` —— 本账本全部成员（**缺省**；也是日志页唯一使用的档位）
#: * ``all``    —— 跨账本，**仅管理员**（在路由器层用 is_admin 把关）
#:
#: 🚨 **2026-10-15 起，日志页不再暴露 ``mine`` / ``all``** —— 那一页只认
#: 「当前账本」，与「在哪个账本就看哪个账本」对齐（见 `docs/核心/操作日志.md` §六）。
#: 这两档**在接口层保留**，留给 ``?scope=`` 直连排查与运维；别因为这里还列着，
#: 就以为页面上该有范围档位。
SCOPES: tuple[str, ...] = ("ledger", "mine", "all")

DEFAULT_SCOPE = "ledger"


# ==================================================================
# 一、记录
# ==================================================================
def _bearer_user_id(scope: dict) -> str | None:
    """从 ASGI scope 的请求头里取令牌并解出 ``sub``。

    刻意**不 import ``core.deps``**（那里是给 FastAPI 依赖注入用的，
    每个函数都要 ``Request`` 对象，而中间件层只有裸 scope）。判据本身很短，
    真正的密码学都在 ``core.security.decode_token`` —— 那才是唯一出口。
    """
    for key, value in scope.get("headers") or ():
        if key == b"authorization":
            text = value.decode("latin-1", "ignore")
            if not text.startswith("Bearer "):
                return None
            try:
                return decode_token(text.removeprefix("Bearer ").strip()).get("sub")
            except Exception:                                    # noqa: BLE001
                return None
    return None


def _client_ip(scope: dict) -> str | None:
    client = scope.get("client")
    return client[0] if client else None


def _ledger_id_from_scope(scope: dict) -> str | None:
    """取请求显式选择的账本；没有时交给 record() 回查用户默认账本。"""
    for key, value in scope.get("headers") or ():
        if key == b"x-ledger-id":
            ledger_id = value.decode("latin-1", "ignore").strip()
            return ledger_id or None
    return None


_CLOSING_PERIOD_RE = re.compile(r"/api/closings/(\d{4}-(?:0[1-9]|1[0-2]))(?:/|$)")


def _closing_target_and_detail(method: str, path: str,
                               request_body: bytes | None) -> tuple[str | None, str]:
    """结账 POST 从请求体取期间 / 备注，DELETE 从路径取期间（§13.12）。"""
    data = _json_or_none(request_body)
    period = data.get("period") if isinstance(data, dict) else None
    note = data.get("note") if isinstance(data, dict) else None
    if not period:
        matched = _CLOSING_PERIOD_RE.search(path)
        period = matched.group(1) if matched else None
    if not isinstance(period, str) or not period:
        return None, ""
    action = "反结账" if method.upper() == "DELETE" else "结账"
    note_text = str(note or "").strip() or "（空）"
    return period, f"{action} · {period} · 备注：{note_text}"


def _extract_business_detail(
    repos: Repositories,
    method: str,
    path: str,
    target_type: str,
    target_id: str | None,
    request_body: bytes | None,
    response_body: bytes | None,
) -> tuple[str | None, str]:
    """从数据库 / 请求体 / 响应体中提取业务详情，让操作日志更易读。

    :returns: ``(resolved_target_id, detail)`` —— ``resolved_target_id`` 可能与
        传入的不同（**创建操作的 id 在响应体里，不在路径里**）；``detail`` 是
        业务详情文本（拼进 ``summary`` 的 `` · `` 之后）。

    策略（按资源类型分派，全部经 ``repos`` 仓储门面回查，不直接拼 SQL）：

    * transaction / journal → ``支出 ¥35.00 · 餐饮 · 现金 · 午餐``（类型+金额+
      分类+账户+备注，凭证再加首行摘要）
    * account / recurring / installment / party / tag / currency / ledger → 名称
    * settings → **请求体**里出现的键（PATCH 的键 = 被改的键；响应体是更新后的
      全量快照，分不清改了哪项，不能用它）
    * 其余资源暂不丰富（保持原样摘要）

    :param request_body: 请求体原始字节（中间件缓冲，写请求才有）。
    :param response_body: 响应体原始字节（中间件缓冲）。
    """
    # 结账资源的期间不在主键路径里（POST 在请求体、DELETE 是 YYYY-MM），
    # 必须在通用 target_id 解析之前结构化提取，否则日志只能落下空详情。
    if target_type == "closing":
        return _closing_target_and_detail(method, path, request_body)

    # 创建操作：target_id 在响应体里（POST /api/transactions 的 id 在响应 JSON 里）
    if not target_id and response_body:
        tid = _id_from_body(response_body)
        if tid:
            target_id = tid

    if not target_id:
        # settings：从**请求体**提取改了哪些键（见上方 docstring 的理由）
        if target_type == "settings" and request_body:
            return None, _settings_detail_from_request(request_body)
        return None, ""

    if target_type in ("transaction", "journal"):
        return target_id, _tx_detail(repos, target_id)

    if target_type == "account":
        acc = repos.accounts.get(target_id)
        return target_id, (acc.name if acc else "") or ""

    if target_type == "recurring":
        plan = repos.recurring.get(target_id)
        return target_id, (plan.name if plan else "") or ""

    if target_type == "installment":
        inst = repos.installments.get(target_id)
        return target_id, (inst.name if inst else "") or ""

    if target_type == "party":
        party = repos.parties.get(target_id)
        return target_id, (party.name if party else "") or ""

    if target_type == "tag":
        tag = repos.tags.get(target_id)
        return target_id, (tag.name if tag else "") or ""

    if target_type == "currency":
        cur = repos.currencies.get(target_id)
        return target_id, (cur.code if cur else "") or ""

    if target_type == "ledger":
        ledger = repos.ledgers.get(target_id)
        return target_id, (ledger.name if ledger else "") or ""

    return target_id, ""


def _id_from_body(body: bytes) -> str | None:
    """从 JSON 响应体提取 ``id`` 字段（创建操作的响应里有它）。

    容忍两种形状：直接 ``{"id": ...}`` 与 ``{"ledger": {"id": ...}}``
    （``POST /api/ledgers`` 的响应是后者）。
    """
    data = _json_or_none(body)
    if not isinstance(data, dict):
        return None
    tid = data.get("id")
    if not tid and isinstance(data.get("ledger"), dict):
        tid = data["ledger"].get("id")
    return tid if isinstance(tid, str) and tid else None


def _json_or_none(body: bytes | None) -> Any:
    """解析 JSON，失败返回 ``None``（日志路径不因解析失败而炸）。"""
    if not body:
        return None
    try:
        return json.loads(body.decode("utf-8", "ignore"))
    except Exception:                                            # noqa: BLE001
        return None


#: ``SettingsPatch`` 键 → 中文设置名。**与契约 ``schemas/contracts.py`` 的
#: 字段一一对应、按声明顺序排列**：契约加 / 删字段时这里必须跟着改 ——
#: 由 ``audit_test.py`` 的「标签表闭合」断言钉住（漏一个 = 红，而不是日志里
#: 静默显示裸英文键名）。
_SETTINGS_KEY_LABELS: dict[str, str] = {
    "base_currency": "基准币种",
    "theme": "主题",
    "accent": "强调色",
    "wallpaper": "壁纸",
    "settlement_rate_source": "结算汇率来源",
    "cost_method": "成本结转方法",
    "return_method": "收益率计算方法",
    "investment_group_ids": "投资范围",
    "investment_include_ungrouped": "投资含未分组",
    "gain_color": "涨跌颜色",
    "income_expense_color": "收支颜色",
    "nav_order": "菜单排序",
    "sidebar_collapsed": "侧栏折叠",
    "nav_hidden": "菜单隐藏",
    "nav_groups": "菜单分组",
    "reports_name": "报表中心名称",
    "reports_panels": "报表中心面板",
    "ai_framework": "AI 框架",
    "ai_provider": "AI 提供方",
    "ai_model": "AI 模型",
    "ai_api_key": "AI API Key",
    "ai_base_url": "AI 接入地址",
    "ai_temperature": "AI 采样温度",
    "ai_system_prompt": "AI 系统提示词",
    "ai_acp_url": "ACP 端点",
    "ai_acp_token": "ACP 凭据",
    "ai_acp_cwd": "ACP 工作目录",
    "ai_acp_provider": "ACP 模型路由·提供方",
    "ai_acp_model": "ACP 模型路由·模型",
    "ai_acp_timeout": "ACP 任务超时",
    "ai_acp_approval": "ACP 审批策略",
    "ai_conversations": "AI 会话历史",
    "ai_auto_new_session": "AI 会话超时自动新开",
    "ai_auto_new_session_mins": "AI 会话超时阈值",
    "todo_notify_in_app": "站内信通知",
    "notify_bark_enabled": "Bark 推送",
    "notify_bark_server": "Bark 服务地址",
    "notify_bark_key": "Bark 设备 Key",
    "notify_bark_group": "Bark 分组",
    "notify_bark_sound": "Bark 铃声",
    "notify_bark_icon": "Bark 通知图标",
    "notify_bark_level": "Bark 推送级别",
    "notify_bark_crypto": "Bark 推送加密",
    "notify_bark_crypto_key": "Bark 加密密钥",
    "notify_bark_crypto_algo": "Bark 加密算法",
    "notify_bark_crypto_mode": "Bark 加密分组模式",
}


def _settings_detail_from_request(request_body: bytes) -> str:
    """从 ``PATCH /api/settings`` 的**请求体**提取改了哪些设置项。

    为什么看请求体而不是响应体：响应体是更新后的**全量快照**（几十个键全在），
    从它根本分不出「这次改了哪几项」；而 PATCH 请求体里出现的键 = 被改的键。
    """
    data = _json_or_none(request_body)
    if not isinstance(data, dict) or not data:
        return ""
    parts = []
    for key in data:
        parts.append(_SETTINGS_KEY_LABELS.get(key, key))
    return "改了：" + "、".join(parts)


#: 流水类型 → 中文名。与 ``domain/tx_types.py::TX_SEMANTICS`` 的 label 同源
#: （那边的 label 就是给用户看的中文，抄语义不抄引用：audit 不该依赖 tx_types
#: 之外的记账语义，且这里要的是「日志一行话」的紧凑措辞）。
_TX_TYPE_LABELS: dict[str, str] = {
    "expense": "支出", "income": "收入", "transfer": "转账",
    "exchange": "换汇", "buy": "买入", "sell": "卖出",
    "voucher": "凭证", "share_receipt": "分摊收款",
    "share_release": "摊销确认", "share_refund": "分摊退款",
}


def _fmt_amount(minor: int | None) -> str:
    """最小单位整数 → ``¥35.00`` 样式（与出参 ``_num`` 同一精度，两位小数）。"""
    if not minor:
        return ""
    return f"¥{from_minor(int(minor)):.2f}"


def _tx_detail(repos: Repositories, tx_id: str) -> str:
    """流水的业务详情：``支出 ¥35.00 · 餐饮 · 现金 · 午餐``。

    组成（按序，缺哪项跳哪项）：类型 → 金额 → 分类名 → 账户名 → 备注；
    凭证（voucher）再补**首行摘要**（「购买原材料」这类业务描述写在凭证行上，
    不在 note 里）。

    通过 ``repos``（仓储门面）读写，不直接拼 SQL —— 遵守 §二 仓储层硬规则：
    「全项目唯一的数据库读写入口」。
    """
    tx = repos.transactions.get(tx_id)
    if not tx:
        return ""
    parts: list[str] = [_TX_TYPE_LABELS.get(tx.type, tx.type or "流水")]
    amount = _fmt_amount(tx.base_amount_minor)
    if amount:
        parts.append(amount)
    # 分类 / 账户都存 Account.id（「分类 = 账户」大一统模型），逐个查名
    for acc_id in (tx.category, tx.account_id):
        if not acc_id:
            continue
        acc = repos.accounts.get(acc_id)
        if acc and acc.name:
            parts.append(acc.name)
    note = (tx.note or "").strip()
    if note:
        parts.append(note)
    # 凭证：首行摘要通常是「购买原材料」这类业务描述
    if tx.type == "voucher":
        lines = repos.voucher_lines.lines_for(tx_id)
        if lines:
            first_summary = (lines[0].summary or "").strip()
            if first_summary:
                parts.append(first_summary)
    return " · ".join(parts)


def record(
    *,
    user_id: str | None,
    ledger_id: str | None,
    method: str,
    path: str,
    status: int,
    ip: str | None = None,
    request_body: bytes | None = None,
    response_body: bytes | None = None,
) -> None:
    """落一条日志。**任何异常都不往外抛**（理由见模块文档第 3 条）。

    :param request_body: 请求体原始字节（settings 的「改了哪几项」从它提取）。
    :param response_body: 响应体原始字节（创建操作的 ``id`` 在它里面，提出后
        回填 ``target_id`` 并回查业务详情）。``None`` 表示不丰富
        （如非中间件调用方）。
    """
    try:
        action = audit_domain.action_of(method, path)
        target_type = audit_domain.resource_of(path)
        target_id = audit_domain.target_id_of(path)
        with db.transaction() as session:
            # ledger_id 由调用方给（中间件已经从 users 表读到了），给不出就回查一次 ——
            # 这是 `record()` 能被非中间件调用方（如将来的「系统事件」）复用的前提。
            if ledger_id is None and user_id:
                ledger_id = _active_ledger_id(session, user_id)
            repos = Repositories(session)
            # 提取业务详情（如流水摘要 / 设置项），同时解析出真正的 target_id
            # （创建操作的 id 在响应体里，不在路径里）—— 不回传它的话，
            # 日志行的 target_id 会是 NULL，「凭流水号追一条记录」就断了。
            target_id, detail = _extract_business_detail(
                repos, method, path, target_type, target_id,
                request_body, response_body,
            )
            repos.operation_logs.create({
                "user_id": user_id,
                "ledger_id": ledger_id,
                "action": action,
                "target_type": target_type,
                "target_id": target_id,
                "summary": audit_domain.summarize(action, target_type, target_id, detail=detail),
                "detail": detail,
                "method": method.upper(),
                "path": path,
                "status": int(status),
                "ip": ip,
            })
    except Exception:                                            # noqa: BLE001
        log.exception("操作日志写入失败（已忽略，不影响本次请求）| %s %s", method, path)


def _active_ledger_id(session: Session, user_id: str) -> str | None:
    """读用户**当前激活账本**（写入时取快照，不回查）。"""
    return session.execute(
        select(User.default_ledger_id).where(User.id == user_id)
    ).scalar_one_or_none()


class AuditMiddleware:
    """把成功的写请求记进操作日志（见模块文档）。"""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "")
        path = scope.get("path", "")
        # 第一道闸放在最前面：读请求占绝大多数，不该为它们包一层 send_wrapper
        if not audit_domain.is_recordable(method, path):
            await self.app(scope, receive, send)
            return

        status = 500
        body_chunks: list[bytes] = []
        request_chunks: list[bytes] = []

        async def receive_wrapper() -> dict:
            """缓冲请求体：``receive`` 只能消费一次，业务侧读走后再读就是空 ——
            所以先把片段攒下来，读完后照样能拼出完整请求体给 ``record()``
            （settings 的「改了哪几项」只能从**请求体**提取，见
            ``_settings_detail_from_request`` 的理由）。"""
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                if chunk:
                    request_chunks.append(chunk)
            return message

        async def send_wrapper(message: dict) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                # 缓冲响应体片段，用于提取业务详情（如流水摘要 / 创建后的 id）。
                # 只在最终片段时落日志，避免多次调用 record()。
                body_chunks.append(message.get("body", b""))
                if not message.get("more_body"):
                    # 到这里业务会话已经提交/回滚完毕（本中间件在 SessionCommitMiddleware
                    # 之外层），status 也是最终值 ⇒ 可以安全地判断「这次到底成没成」。
                    if status < 400:
                        # 合并请求 / 响应体片段，传给 record() 提取业务详情。
                        # 不认识的资源 _extract_business_detail 会快速跳过。
                        req_body = b"".join(request_chunks) if request_chunks else None
                        full_body = b"".join(body_chunks) if body_chunks else None
                        # 账本快照**由 record() 在自己的会话里取**（不在这里先开一个
                        # 会话查一次再写一次）：写一个日志行只该开一个会话。
                        record(user_id=_bearer_user_id(scope),
                               ledger_id=_ledger_id_from_scope(scope),
                               method=method, path=path, status=status,
                               ip=_client_ip(scope), request_body=req_body,
                               response_body=full_body)
            await send(message)

        await self.app(scope, receive_wrapper, send_wrapper)


# ==================================================================
# 二、查询（日志页）
# ==================================================================
def normalize_scope(value: str | None, *, is_admin: bool) -> str:
    """把请求里的 ``scope`` 收敛到合法值，并**挡住非管理员的跨账本请求**。

    非管理员传 ``all`` 时**静默降级成 ``ledger``** 而不是报 403：这个值要么来自
    手改的 ``?scope=``、要么来自日志页（页面已**不发** ``scope``，缺省就是
    ``ledger``），两种情形下弹一个错误框都没有意义 —— 回到他能看的那一档即可
    （与 ``canonicalTab`` 的兜底同一套做法）。
    """
    want = (value or "").strip()
    if want not in SCOPES:
        want = DEFAULT_SCOPE
    if want == "all" and not is_admin:
        return DEFAULT_SCOPE
    return want


def list_logs(
    repos: Repositories,
    *,
    viewer_user_id: str | None,
    viewer_ledger_id: str | None,
    scope: str = DEFAULT_SCOPE,
    user_id: str | None = None,
    actions: list[str] | None = None,
    target_types: list[str] | None = None,
    target_id: str | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    keyword: str | None = None,
    page: int = 0,
    size: int = 50,
) -> dict:
    """分页日志 + 每行附带操作人显示名。"""
    rows, total = repos.operation_logs.query(
        viewer_user_id=viewer_user_id,
        viewer_ledger_id=viewer_ledger_id,
        scope=scope,
        user_id=user_id,
        actions=actions,
        target_types=target_types,
        target_id=target_id,
        date_from=date_from,
        date_to=date_to,
        keyword=keyword,
        page=page,
        size=size,
    )
    names = _user_labels(repos.session, [r.user_id for r in rows])
    items = []
    for row in rows:
        data = operation_log_out(row)
        data["actor"] = names.get(row.user_id or "", {})
        items.append(data)
    pages = (total + size - 1) // size if size else 0
    return {
        "items": items,
        "total": total,
        "page": page,
        "pages": pages,
        "size": size,
        "scope": scope,
    }


def overview(
    repos: Repositories,
    *,
    viewer_user_id: str | None,
    viewer_ledger_id: str | None,
    scope: str = DEFAULT_SCOPE,
) -> dict:
    """日志页顶部那几格：总条数 / 今日 / 操作人榜 / 动作榜 / 资源榜。

    下拉选项（操作人 / 动作 / 资源类型）与筛选用的取值域都从**同一份分组统计**
    长出来 —— 于是「下拉里有这个选项，选出来却一条都没有」这种事不会发生。
    """
    repo = repos.operation_logs
    # 三个统计的范围条件必须逐字一致 —— 统一从这份 kw 取。
    # ``scope`` 不在 kw 里：``count_in_scope`` 把它声明成**必填**参数，
    # 若这里再塞一份就会 ``got multiple values for keyword argument 'scope'``。
    kw = {
        "viewer_user_id": viewer_user_id,
        "viewer_ledger_id": viewer_ledger_id,
    }
    actor_rows = repo.group_counts(OperationLog.user_id, scope=scope, **kw)
    names = _user_labels(repos.session, [uid for uid, _ in actor_rows])
    actors = []
    for uid, count in actor_rows:
        info = names.get(uid or "", {})
        actors.append({
            "userId": uid,
            "username": info.get("username") or "",
            "displayName": info.get("displayName") or (uid or "已删除用户"),
            "count": count,
        })
    action_rows = dict(repo.group_counts(OperationLog.action, scope=scope, **kw))
    target_rows = dict(repo.group_counts(OperationLog.target_type, scope=scope, **kw))
    today_start = dt.datetime.combine(dt.date.today(), dt.time.min)
    return {
        "scope": scope,
        "total": repo.count_in_scope(scope=scope, **kw),
        "today": repo.count_in_scope(scope=scope, since=today_start, **kw),
        "actors": actors,
        # 动作 / 资源两项按**词汇表的声明顺序**下发（不是按条数），
        # 这样下拉里的顺序稳定，不会因为今天删得多「删除」就跳到最前面。
        "actions": [
            {"action": a, "label": audit_domain.ACTION_LABELS.get(a, a),
             "count": action_rows.get(a, 0), "present": a in action_rows}
            for a in audit_domain.ACTIONS
        ],
        "targetTypes": [
            {"type": t, "label": audit_domain.TARGET_LABELS.get(t, t),
             "count": target_rows.get(t, 0), "present": t in target_rows}
            for t in audit_domain.TARGET_TYPES
        ],
    }


#: ``_user_labels`` —— 「用户名 id → 姓名」的实现已**上收**到
#: :func:`services.serializers.user_labels`：操作日志与流水两条链要显示的是
#: 同一个人的同一个名字，各留一份私有实现的代价是它们会各自漂移
#: （历史上就是「日志里叫得出名字、流水里只剩裸 id」）。这里只保留别名，
#: 调用点一处都不改。
_user_labels = user_labels


__all__ = [
    "AuditMiddleware",
    "DEFAULT_SCOPE",
    "SCOPES",
    "list_logs",
    "normalize_scope",
    "overview",
    "record",
]
