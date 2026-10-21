# AI生成
"""MCP 服务端（DeepSeek Harness 挂载入口）：把 LedgerArk 自身变成一个 MCP Server。

挂载形态
--------
* 端点路径固定 ``/api/mcp``，协议 **Streamable HTTP**（一请求一响应，无状态）。
* DSH 侧配置形态（``dsh-mcp-client`` 插件）::

      transport: streamable-http
      url: http://<host>/api/mcp
      headers:
        Authorization: Bearer <token>

* 鉴权**只认这一套**：``Authorization: Bearer <token>``，token 既可以是登录 JWT，
  也可以是个人 API Token（``lat_`` 前缀 → ``users.api_token_hash``）。解析直接复用
  ``core.deps._resolve_user_id`` / ``_hash_api_token`` / ``_ledger_id_from_request``
  —— **不新建 MCP 专用 token**，也不在 MCP 层重写业务规则：工具实现进程内直接调用
  既有 router 端点函数与 ``Repositories``，绕开的只是 HTTP 那一跳。
* **经反向代理访问**（Cursor / Claude Code 等远程客户端）时，``/api/mcp`` 的每条
  响应都追加 ``X-Accel-Buffering: no`` —— nginx 认它就对这一条响应关闭
  ``proxy_buffering``，用户不改 nginx 也能拿到流式响应（见 :class:`_NoProxyBuffering`）。
  部署侧另外两半（``proxy_read_timeout`` 会掐断长连 GET、``proxy_http_version 1.1``）
  不在代码里，由文档给用户片段。

为什么是**单文件**而不是 ``app/mcp/`` 包
------------------------------------------
``tests/check_doc_counts.py`` 有一条守卫：``truth_app_dirs()`` 数 ``backend/app/`` 下
**目录**个数，真值 8，并且要同时等于 ``backend/app/README.md`` 的「分成 8 个目录」与
``docs/架构/后端架构.md`` 的「九个单元：**8 个功能层」。新增 ``app/mcp/`` 目录 ⇒
真值变 9，两处文档也得跟着改（都在别的写范围里）。为一个新入口松动一条既有守卫
不划算，而本仓库单文件模块本就是常态（``core/config.py``、``schemas/contracts.py``
都在千行以上），故收敛成一个文件。**核心六层**的逐文件行数目录树
（``docs/核心/核心账务系统.md`` §二）只统计 core/db/domain/repositories/schemas/services
六个目录，本文件不落在其中，也不影响它。

三条装配约束（改这里之前先读完）
--------------------------------
① **必须是 ``Route`` 而不是 ``Mount``**：Starlette 的 ``Mount`` 把 ``path`` 编译成
   ``^<prefix>/(?P<path>.*)$``，**不带尾斜杠**的冻结 URL ``/api/mcp`` 匹配不到，
   只会被 Router 的 ``redirect_slashes`` 307 掉。这里直接往 ``app.router.routes``
   追加一个精确路径的 ``Route``，POST / GET / DELETE 全落在同一条路径上。
   ⚠️ 也正因为它不是 ``Mount``，内层 Streamable HTTP 应用看到的是**完整路径**
   （``root_path`` 没被改写），所以内层路由用通配 ``/{path:path}`` 兜住。
② **不得是 APIRoute**：``tests/auth_guard_test.py`` 遍历 ``app.routes``，要求每个
   ``APIRoute`` 显式注入 ``get_current_user`` 或在白名单里。本路由是裸 Starlette
   路由，鉴权在同文件的 ASGI 包装里做（比 ``Depends`` 更早：**协议层之前**就要
   401/403），因此既不需要、也**不得**往那个白名单里加 ``/api/mcp``。
③ **不进 ``app.openapi()``**：``check_doc_counts.py`` 把 169 路径 / 247 操作钉死。
   非 APIRoute 根本不会被 FastAPI 收进 OpenAPI，连 ``include_in_schema=False``
   都不必写；路由数也就不会被这条新增入口带偏。

身份为什么经 ``scope`` 传递，而不是 ContextVar
----------------------------------------------
MCP SDK 把**同步**工具丢进 AnyIO worker thread 执行（实测
``threading.current_thread().name == "AnyIO worker thread"``）。``core/session_commit.py``
已经踩过同一个坑并写下了结论：ContextVar 不能可靠地跨线程 / 跨任务边界回传，
只有 ASGI ``scope`` 这个**同一个 dict 对象**能稳定携带请求级身份。所以包装层把
:class:`McpIdentity` 写进 ``scope[IDENTITY_SCOPE_KEY]``，工具从
``ctx.request_context.request.scope`` 读回来。**别改成 ContextVar** —— 改了在
线程边界上会静默丢身份，症状是「工具偶发看不到账本」。

输出为什么统一过一遍 ``decimal_payload``
----------------------------------------
REST 那侧的出参由 FastAPI 的 ``jsonable_encoder`` 兜底（``Decimal`` / ``date`` 自动
转 JSON 安全类型）；MCP 这侧不在那条链路上（SDK 直接用 JSON 序列化返回值），
所以每个工具的出参都显式过 :func:`services.serializers.decimal_payload` ——
它就是「递归 Decimal/date → float/iso」的既有唯一出口，别在 MCP 层另写一套。
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Iterator

from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from .core.deps import _ledger_id_from_request, _resolve_user_id, parse_date
from .core.version import VERSION
from .db.engine import db
from .db.models import User
from .repositories.base import RepositoryError
from .repositories.repos import Repositories
from .routers import (
    accounts,
    journal,
    ledgers,
    modules,
    positions,
    settings_stats,
    taxonomy,
    transactions,
)
from .schemas import TransactionIn
from .services.serializers import decimal_payload

log = logging.getLogger("ledger.mcp")

#: MCP 端点路径。**冻结契约**：DSH 侧配置的 url 就是这个（不带尾斜杠）。
MCP_PATH = "/api/mcp"

#: 请求级身份在 ASGI ``scope`` 里的键（理由见模块文档「身份为什么经 scope 传递」）。
IDENTITY_SCOPE_KEY = "_ledgerark_mcp_identity"


# ------------------------------------------------------------------
# 身份：与 web 登录完全同源
# ------------------------------------------------------------------
@dataclass(frozen=True)
class McpIdentity:
    """一次 MCP 请求解析出来的身份（用户 + 生效账本）。"""

    user_id: str
    ledger_id: str | None


def _json_error(status_code: int, detail: str, *, authenticate: bool = False) -> JSONResponse:
    """错误响应。形状与 FastAPI/HTTPException 一致（``{"detail": ...}``）。

    前端与 DSH 都是按 HTTP 状态码判鉴权（401 ⇒ 令牌失效；403 ⇒ 越权账本），
    所以这里回的是 **HTTP 状态码 + JSON**，而不是 200 + JSON-RPC error。
    """
    headers = {"WWW-Authenticate": "Bearer"} if authenticate else None
    return JSONResponse({"detail": detail}, status_code=status_code, headers=headers)


def resolve_identity(request: Request) -> McpIdentity:
    """解析并校验 Bearer 令牌 → ``McpIdentity``；失败抛 ``HTTPException``。

    * 缺令牌 / 格式不对 ⇒ 401
    * JWT 签名不对、API Token 查不到、用户被禁用 / 已删除 ⇒ 401
    * ``X-Ledger-Id`` 指向不存在或无权限的账本 ⇒ 403（沿用 core.deps 的语义）
    """
    authorization = request.headers.get("Authorization", "")
    token = authorization.removeprefix("Bearer ").strip() if authorization.startswith("Bearer ") else ""
    if not token:
        raise HTTPException(status_code=401, detail="未认证")
    with db.transaction() as session:
        user_id = _resolve_user_id(request, session)
        if not user_id:
            raise HTTPException(status_code=401, detail="令牌无效或已失效")
        user = session.get(User, user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail="用户不存在或已禁用")
        # 越权 / 不存在的账本在这里抛 403，与 REST 侧逐字同源（同一条实现）
        ledger_id = _ledger_id_from_request(request, session, user_id)
    return McpIdentity(user_id=user_id, ledger_id=ledger_id)


class McpRequestMiddleware:
    """最外层 ASGI 包装：先做鉴权（401/403），再把请求交给 MCP 传输层。

    为什么放在**传输层之前**：MCP 的协商 / initialize / tools/list 都必须先过身份，
    否则未认证的客户端也能探测服务端能力（以及拿到 200 的 ``server/discover``，
    那会让 DSH 客户端把「没带 token」误判成「服务端不支持现代协议」而不是鉴权失败）。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        try:
            identity = resolve_identity(request)
        except HTTPException as exc:
            response = _json_error(
                exc.status_code, str(exc.detail), authenticate=exc.status_code == 401
            )
            await response(scope, receive, send)
            return
        # 身份写回同一个 scope dict：MCP SDK 会把同步工具丢进 worker thread，
        # 而工具拿到的 Starlette Request 与这里是**同一个 scope 对象**。
        scope[IDENTITY_SCOPE_KEY] = identity
        await self.app(scope, receive, send)


# ------------------------------------------------------------------
# 工具侧：请求 → 会话 / 仓储装配
# ------------------------------------------------------------------
def _http_request(ctx: Context) -> Request:
    """工具调用对应的 HTTP 请求对象。

    MCP SDK 为**每一条**入站消息构造请求上下文，``request_context.request`` 因此
    总是「当前这一条调用」的 Starlette Request（实测现代线协议与旧协议线都能拿到，
    请求头原样可见）。拿不到说明不是 HTTP 传输（例如 stdio 内嵌）—— 那种形态下
    没有请求头可用，只能显式报错而不是静默降级到匿名身份。
    """
    request = ctx.request_context.request
    if not isinstance(request, Request):
        raise RepositoryError("MCP 工具只能在 HTTP 传输下调用（缺少请求头身份）", 400)
    return request


def _with_ledger_header(request: Request, ledger_id: str) -> Request:
    """复制一份请求，把 ``X-Ledger-Id`` 换成工具参数指定的账本。

    工具参数 ``ledgerId`` 与请求头是同一条判据的两种入口 —— 复用
    ``core.deps._ledger_id_from_request``（越权同样 403），而不是另写一套校验：
    两套校验迟早分叉，而分叉的症状是「请求头能拦住、工具参数拦不住」。
    """
    try:
        raw = ledger_id.encode("latin-1")
    except UnicodeEncodeError as exc:  # 账本 id 由客户端给，非法值不该变成 500
        raise RepositoryError("账本 id 非法（只能是非中文可见字符）", 400) from exc
    headers = [(k, v) for k, v in request.scope.get("headers") or [] if k.lower() != b"x-ledger-id"]
    headers.append((b"x-ledger-id", raw))
    scope = dict(request.scope)
    scope["headers"] = headers
    return Request(scope)


@contextmanager
def open_repos(ctx: Context, ledger_id: str | None = None) -> Iterator[Repositories]:
    """开一个请求级数据库会话，装配出与 REST 侧同款的 ``Repositories``。

    ``user_id`` 来自令牌（包装层已解析并放进 scope）；``ledger_id`` 优先用工具的
    ``ledgerId`` 参数，其次 ``X-Ledger-Id``（包装层解析的结果），都缺省时是
    ``User.default_ledger_id``（由 ``_ledger_id_from_request`` 兜底）。
    会话出栈自动提交 / 异常回滚 —— 与 ``db.transaction()`` 同一套语义。

    🚨 **业务异常在这里翻译成 ``ToolError``**：MCP SDK 把「非 ``ToolError`` 的异常」
    一律当成崩溃，只回给模型一句 ``Error executing tool <name>``（异常的原文留在
    服务端日志里，刻意不外泄 —— 见 ``mcp/server/mcpserver/tools/base.py::run``）。
    而「交易不存在」「无权访问该账本」这类是**可预期的失败**，模型必须看见原因才能
    自我纠正。所以这里是唯一的翻译点：``RepositoryError``（仓储层的 400/404）与
    ``HTTPException``（账本越权 403）→ ``ToolError(原文)``。
    ⚠️ 其余异常**保持崩溃语义**：那是真 bug，不该被包装成「工具说你参数错了」。
    """
    try:
        request = _http_request(ctx)
        identity: McpIdentity | None = request.scope.get(IDENTITY_SCOPE_KEY)
        if identity is None:
            # 走到这里说明路由没经过 McpRequestMiddleware（装配错误）。
            # 显式炸掉，而不是回落到匿名身份去读全库 —— 那正是 auth_guard 要防的事。
            raise RepositoryError("MCP 请求缺少身份上下文（路由未经过鉴权包装）", 500)
        with db.transaction() as session:
            effective = identity.ledger_id
            if ledger_id and ledger_id != effective:
                effective = _ledger_id_from_request(
                    _with_ledger_header(request, ledger_id), session, identity.user_id
                )
            yield Repositories(session, user_id=identity.user_id, ledger_id=effective)
    except RepositoryError as exc:
        raise ToolError(exc.message) from exc
    except HTTPException as exc:
        raise ToolError(str(exc.detail)) from exc


def _check_dates(*values: str | None) -> None:
    """日期参数的**前置**校验：非法格式当场变成可读的工具错误。

    复用 ``core.deps.parse_date``（项目里唯一的日期解析实现）—— 不这么做的话
    ``"2026/10/21"`` 会在 router 里 ``date.fromisoformat`` 抛 ValueError，
    模型只会收到一句 ``Error executing tool ...``，看不出是日期格式错了。

    这是**入参**校验，发生在开数据库会话之前，所以它独立于 :func:`open_repos`
    里的那处翻译；两处抛的都是 ``ToolError``（MCP 层「可预期的失败」唯一类型，
    理由见 :func:`open_repos` 的说明）。
    """
    for value in values:
        try:
            parse_date(value)
        except RepositoryError as exc:
            raise ToolError(exc.message) from exc


def _tool(name: str, description: str):
    """注册一个 MCP 工具（名字走 snake_case，参数名保持 camelCase）。

    参数名用 camelCase 是**有线契约**：与 REST 侧的 alias 一一对应，模型侧看
    ``inputSchema`` 时和读接口文档是同一套字段名，不必在脑子里做第二次映射。
    """
    return mcp_server.tool(name=name, description=description)


# ------------------------------------------------------------------
# MCP 服务端与工具集
# ------------------------------------------------------------------
mcp_server: MCPServer = MCPServer(
    name="ledgerark",
    title="LedgerArk 记账",
    version=VERSION,
    instructions=(
        "LedgerArk（多币种记账 / 分期 / 对账 / 统计分析）的账本读写接口。"
        "所有工具都以**当前令牌所属用户 + 当前账本**的身份执行，看不到别的用户或别的账本的数据。"
        "先调用 list_ledgers 拿可访问的账本 id；数据类工具都接受可选参数 ledgerId 覆盖当前账本"
        "（不传时用请求头 X-Ledger-Id，再回退到用户的默认账本）。"
        "日期一律 YYYY-MM-DD，金额是主币种常规单位（非最小单位）。"
    ),
)


# ---- 账本与身份 ---------------------------------------------------
@_tool("list_ledgers", "列出当前令牌可访问的全部账本（含自己的角色、本位币、账本类型）")
def list_ledgers(ctx: Context) -> dict:
    with open_repos(ctx) as repos:
        user = repos.session.get(User, repos.user_id)
        # 直接调 router 端点函数：账本可见性（owner + 成员关系）的唯一实现就在那里
        return ledgers.list_ledgers(current_user=user, session=repos.session)


# ---- 账户 / 科目 --------------------------------------------------
@_tool("list_accounts", "账户 / 科目列表（资金科目与收支分类同一张表），含余额与树结构")
def list_accounts(
    ctx: Context,
    ledgerId: str | None = None,
    includeArchived: bool = True,
) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload({
            "accounts": accounts.list_accounts(include_archived=includeArchived, repos=repos)
        })


@_tool("get_account", "单个账户 / 科目的详情（含余额、周期、被多少笔流水引用）")
def get_account(ctx: Context, accountId: str, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload({"account": accounts.get_account(account_id=accountId, repos=repos)})


@_tool("get_account_balance", "某个科目的账面余额（可指定参考日期）与它所属的账单周期")
def get_account_balance(
    ctx: Context,
    accountId: str,
    on: str | None = None,
    ledgerId: str | None = None,
) -> dict:
    _check_dates(on)
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(
            accounts.account_statement(account_id=accountId, on=on, repos=repos)
        )


# ---- 流水 --------------------------------------------------------
@_tool(
    "list_transactions",
    "流水列表（筛选 + 分页 + 区间汇总）。type: expense/income/transfer/exchange/buy/sell；"
    "userId 传 __system__ 表示「没有记账人」的那一桶",
)
def list_transactions(
    ctx: Context,
    ledgerId: str | None = None,
    type: str | None = None,
    accountId: str | None = None,
    tagIds: list[str] | None = None,
    partyId: str | None = None,
    currency: str | None = None,
    category: str | None = None,
    userId: str | None = None,
    q: str | None = None,
    dateFrom: str | None = None,
    dateTo: str | None = None,
    page: int = 0,
    size: int = 50,
) -> dict:
    _check_dates(dateFrom, dateTo)
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(
            transactions.list_transactions(
                type=type,
                account_id=accountId,
                tag_ids=tagIds,
                party_id=partyId,
                currency=currency,
                category=category,
                user_id=userId,
                q=q,
                date_from=dateFrom,
                date_to=dateTo,
                page=page,
                size=size,
                repos=repos,
            )
        )


@_tool("get_transaction", "单笔流水详情（含借贷分录行、记账人、标签、转账往来类型）")
def get_transaction(ctx: Context, transactionId: str, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(
            {"transaction": transactions.get_transaction(tx_id=transactionId, repos=repos)}
        )


@_tool("list_trash", "回收站：已软删除的流水列表")
def list_trash(
    ctx: Context,
    ledgerId: str | None = None,
    q: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(
            transactions.list_trash(q=q, limit=limit, offset=offset, repos=repos)
        )


# ---- 聚合读模型 ---------------------------------------------------
@_tool("net_worth", "净资产明细：资产 / 负债合计与逐账户余额")
def net_worth(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(settings_stats.net_worth(repos=repos))


@_tool("dashboard", "总览页聚合：本期收支、净资产、最近流水、待办与提醒")
def dashboard(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(settings_stats.dashboard(repos=repos))


@_tool("stats", "分类 / 收支统计（period: month/3m/year/custom/all）")
def stats(
    ctx: Context,
    ledgerId: str | None = None,
    period: str = "month",
    dateFrom: str | None = None,
    dateTo: str | None = None,
) -> dict:
    _check_dates(dateFrom, dateTo)
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(
            settings_stats.stats(
                period=period, date_from=dateFrom, date_to=dateTo, repos=repos
            )
        )


@_tool("fx_pnl", "已实现汇兑损益（汇总 + 逐笔明细）")
def fx_pnl(
    ctx: Context,
    ledgerId: str | None = None,
    period: str = "all",
    dateFrom: str | None = None,
    dateTo: str | None = None,
) -> dict:
    _check_dates(dateFrom, dateTo)
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(
            settings_stats.fx_pnl_list(
                period=period, date_from=dateFrom, date_to=dateTo, repos=repos
            )
        )


@_tool("liabilities", "负债管理：按交易对象归组的往来欠款读模型（仅个人账本）")
def liabilities(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(settings_stats.liabilities_list(repos=repos))


@_tool("positions", "持仓表：按标的聚合的数量 / 成本 / 市值 / 已实现与未实现损益")
def positions_tool(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(positions.list_positions(repos=repos))


@_tool("list_closings", "月末结账计划：每期损益与封存状态")
def list_closings(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(settings_stats.list_closings(repos=repos))


# ---- 账务口径（借贷）----------------------------------------------
@_tool("trial_balance", "试算平衡表：各科目借贷合计与余额，balanced=false 即账没配平")
def trial_balance(
    ctx: Context,
    asOf: str | None = None,
    ledgerId: str | None = None,
) -> dict:
    _check_dates(asOf)
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(journal.trial_balance(as_of=asOf, repos=repos))


@_tool("journal_entries", "凭证明细：每张凭证的分录行（可按期间 / 来源 / 科目 / 摘要筛选）")
def journal_entries(
    ctx: Context,
    ledgerId: str | None = None,
    period: str = "all",
    dateFrom: str | None = None,
    dateTo: str | None = None,
    q: str = "",
    sourceType: str = "",
    accountId: str = "",
    page: int = 0,
    pageSize: int = 20,
) -> dict:
    _check_dates(dateFrom, dateTo)
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(
            journal.entries(
                period=period,
                date_from=dateFrom,
                date_to=dateTo,
                q=q,
                source_type=sourceType,
                account_id=accountId,
                page=page,
                page_size=pageSize,
                repos=repos,
            )
        )


# ---- 基础目录 -----------------------------------------------------
@_tool("list_currencies", "币种列表（含是否本位币、汇率）")
def list_currencies(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload({"currencies": taxonomy.list_currencies(repos=repos)})


@_tool("list_groups", "账户分组列表（含组内账户数）")
def list_groups(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload({"groups": taxonomy.list_groups(repos=repos)})


@_tool("list_tags", "标签列表（含使用次数）")
def list_tags(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload({"tags": taxonomy.list_tags(repos=repos)})


@_tool("list_parties", "交易对象列表（含使用次数）")
def list_parties(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload({"parties": taxonomy.list_parties(repos=repos)})


@_tool("list_instrument_kinds", "标的类型列表（股票 / 基金 / 加密货币等，含引用数）")
def list_instrument_kinds(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(
            {"instrumentKinds": taxonomy.list_instrument_kinds(repos=repos)}
        )


# ---- 模块状态 -----------------------------------------------------
@_tool("module_states", "当前账本的模块开关状态（哪些功能模块可用）")
def module_states(ctx: Context, ledgerId: str | None = None) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        return decimal_payload(modules.list_modules(repos=repos))


# ---- 写：仅「记一笔流水」------------------------------------------
@_tool(
    "create_transaction",
    "记一笔流水（个人账本口径）。type=expense/income/transfer/exchange/buy/sell；"
    "transfer 的 transferType 取 internal/loan/repay/advance/reimburse/collect/prepay，"
    "非 internal 必须带 partyId；buy/sell 要带 qty/price/instrument",
)
def create_transaction(
    ctx: Context,
    type: str = "expense",
    amount: float | str | None = None,
    date: str | None = None,
    time: str | None = None,
    accountId: str | None = None,
    toAccountId: str | None = None,
    toAmount: float | str | None = None,
    currency: str | None = None,
    rate: float | str | None = None,
    qty: float | str | None = None,
    price: float | str | None = None,
    instrument: str | None = None,
    instrumentName: str | None = None,
    instrumentKind: str | None = None,
    category: str | None = None,
    partyId: str | None = None,
    transferType: str | None = None,
    tagIds: list[str] | None = None,
    note: str | None = None,
    ledgerId: str | None = None,
) -> dict:
    with open_repos(ctx, ledgerId) as repos:
        # 入参校验复用 REST 侧的同一份契约模型（TransactionIn）——
        # 校验规则（金额精度、类型枚举、转账必须带对象…）只此一处。
        data: dict[str, Any] = {
            "type": type,
            "date": date,
            "time": time,
            "account_id": accountId,
            "to_account_id": toAccountId,
            "amount": amount if amount is not None else 0,
            "to_amount": toAmount,
            "currency": currency,
            "rate": rate,
            "qty": qty,
            "price": price,
            "instrument": instrument,
            "instrument_name": instrumentName,
            "instrument_kind": instrumentKind,
            "category": category if category is not None else "",
            "party_id": partyId,
            "transfer_type": transferType if transferType is not None else "internal",
            "tag_ids": tagIds or [],
            "note": note if note is not None else "",
        }
        data = {k: v for k, v in data.items() if v is not None}
        try:
            payload = TransactionIn(**data)
        except ValidationError as exc:
            # 让模型看到**哪一栏错了**，而不是一句 pydantic 长文（后者会把
            # 「字段名 + 期望类型」埋在一堆噪音里）。RepositoryError 会被
            # SDK 转成 isError 的工具结果，HTTP 仍是 200 —— 这是工具调用的
            # 正常失败路径，不是服务端故障。
            problems = "；".join(
                f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in exc.errors()[:5]
            )
            raise RepositoryError(f"流水入参不合法 —— {problems}", 400) from exc
        return decimal_payload(
            transactions.create_transaction(
                payload=payload, repos=repos
            )
        )


# ------------------------------------------------------------------
# ASGI 装配与生命周期
# ------------------------------------------------------------------
class _StreamableHttpApp:
    """可重启的 Streamable HTTP 应用：把请求转给**当前 lifespan 创建的那一份**。

    为什么要这一层间接：``StreamableHTTPSessionManager.run()`` 一个实例**只能跑一次**
    （``run()`` 里有 ``_has_started`` 一次性闸，跑完不重置），而
    ``streamable_http_app()`` 每次调用都会新建一个 manager 并挂到 ``mcp_server`` 上。
    宿主的 lifespan 在**同一进程里可以被进入多次** —— 这是本项目测试脚本的常态
    （``audit_test`` / ``bark_test`` / ``api_token_test`` 大量使用
    ``with TestClient(app) as c:``，每次都会重跑 lifespan）。若在 import 期就把
    manager 建好并 ``run()``，第二次进 lifespan 必然抛
    「.run() can only be called once per instance」，把一堆既有测试连带弄红。

    所以：应用对象在 import 期只建**这一层壳**，真正的传输层在每次 ``lifespan()``
    里新建；路由指向的端点对象因此始终是同一个，不需要改路由表。
    转发时读取 ``self._app`` —— 只在 lifespan 起停时被替换，运行期只读。
    """

    def __init__(self) -> None:
        self._app: ASGIApp | None = None

    def bind(self, app: ASGIApp | None) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        app = self._app
        if app is None:
            # lifespan 没跑（例如 TestClient 没进 with），给一条能自解释的 503，
            # 而不是让 SDK 抛「Task group is not initialized」把原因埋在栈里。
            response = _json_error(503, "MCP 服务端尚未启动（应用 lifespan 未进入）")
            await response(scope, receive, send)
            return
        await app(scope, receive, send)


#: 反代**逐响应**关闭缓冲的开关头。nginx 认它：见到 ``X-Accel-Buffering: no``
#: 就对该响应关闭 ``proxy_buffering``（等价于给这条 location 写 ``proxy_buffering off``）。
#: 其它反代（Caddy / Apache / Traefik）不认识这个头，会原样透传或忽略 —— 无害。
ACCEL_BUFFERING_HEADER = (b"x-accel-buffering", b"no")


class _NoProxyBuffering:
    """给 ``/api/mcp`` 的响应追加 ``X-Accel-Buffering: no``（反代不缓冲这一条响应）。

    为什么需要
    ----------
    MCP 的**旧协议线**是长连流：POST 回 SSE、GET 挂一条更长的 SSE（客户端用它收
    服务端通知）。而 nginx 默认 ``proxy_buffering on``，会把流攒在代理的缓冲区里
    —— 客户端表现为「握手/工具调用一直卡到超时」，而服务端日志一切正常、直连也
    一切正常（本地复现不出来，只有经反代才出现）。项目 ``deploy/nginx.conf`` 的
    ``location /api/`` 正是默认态，且全局 ``proxy_read_timeout 180s`` 会掐断长连。
    这个响应头是 **nginx 官方支持的逐响应开关**（``X-Accel-Buffering``），于是
    「用户不动 nginx 配置」也能流式工作；部署侧那一半（超时等）由文档给用户片段。

    为什么要纯 ASGI 的 ``send_wrapper``
    ----------------------------------
    响应头在 ``http.response.start`` 发出时就定死了，之后再改 ``response.headers``
    只改到本地对象、到不了客户端（``main.py::StaticCacheControlMiddleware`` 与
    ``core/session_commit.py`` 都栽过同一个坑，理由写在那两处的注释里）。
    因此这里**不是** ``@app.middleware("http")``（那层基于 ``BaseHTTPMiddleware``，
    对流式响应拿不到「发出前」这个时刻），而是拦 ``http.response.start``。

    作用域为什么是安全的（不会污染普通接口）
    ----------------------------------------
    本类**不作为全局中间件注册**，只挂在 MCP Route 的端点链上（见文件末尾的
    ``mcp_asgi_app``），所以只有 ``/api/mcp`` 的响应会带它 —— ``mcp_test.py``
    有一条对照断言钉住「普通接口不带」，防的就是「顺手做成全局」。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                # 大小写不敏感地找一次：已有同名头就**原样保留**（不覆盖上游的判断，
                # 也不追加第二个同名头 —— 重复头在部分代理上行为未定义）。
                has = any(k.lower() == ACCEL_BUFFERING_HEADER[0] for k, _ in headers)
                if not has:
                    headers.append(ACCEL_BUFFERING_HEADER)
            await send(message)

        await self.app(scope, receive, send_wrapper)


_streamable_http_app = _StreamableHttpApp()
# 从内到外：传输层 → 鉴权（401/403 在协议层之前）→ 反代缓冲开关。
# 包装放在**最外层**：连鉴权失败的那条 401 JSON 也是「经 /api/mcp 的响应」，
# 一视同仁地带上这个头，避免「哪条响应带、哪条不带」随实现分支漂移。
mcp_asgi_app: ASGIApp = _NoProxyBuffering(McpRequestMiddleware(_streamable_http_app))


def mount(app: FastAPI) -> None:
    """把 ``/api/mcp`` 挂进应用。由 ``main.py`` 在**静态托管之前**调用一次。

    ⚠️ 位置是硬约束：``app.mount("/", StaticFiles(...))`` 注册在最后，
    之后追加的任何路径都会被它吞掉（``modules_runtime`` 的注释里记过同一个坑）。
    """
    if any(getattr(route, "path", None) == MCP_PATH for route in app.router.routes):
        raise RuntimeError(f"MCP 端点被重复挂载：{MCP_PATH}")
    app.router.routes.append(Route(MCP_PATH, endpoint=mcp_asgi_app, name="mcp"))
    log.info("MCP 服务端已挂载 | %s（Streamable HTTP · 无状态 · 复用用户令牌鉴权）", MCP_PATH)


@asynccontextmanager
async def lifespan() -> AsyncIterator[None]:
    """MCP 传输层与会话管理器的启停（必须夹在宿主的 lifespan 里跑）。

    为什么不能靠子应用自己的 lifespan：Starlette 不会运行 ``Mount`` 子应用的
    lifespan（1.8.0 里 ``_DefaultLifespan`` 是空实现），而
    ``StreamableHTTPSessionManager`` 的 ``run()`` 必须在服务期间一直活着 ——
    它未启动时每条请求都会抛「Task group is not initialized」。

    ⚠️ 每次进入都**新建**传输层（理由见 :class:`_StreamableHttpApp`）：
    ``streamable_http_app()`` 建的 manager 挂在 ``mcp_server.session_manager`` 上，
    所以必须先调用它、再取 ``session_manager``，顺序反了会抛 RuntimeError。
    """
    # ⚠️ 内层路由用通配 ``/{path:path}``：本端点由 ``Route`` 精确挂载（见模块文档
    #    约束①），没有 ``Mount`` 那层 root_path 改写 ⇒ 内层应用看到的是完整路径
    #    ``/api/mcp``，只有通配路径能匹配。``streamable_http_path`` 只用于内层匹配，
    #    对外暴露的路径始终是 ``MCP_PATH``。
    inner = mcp_server.streamable_http_app(
        streamable_http_path="/{path:path}",
        # 无状态：每条请求自成一个交换，不发 Mcp-Session-Id、不需要先 initialize。
        # 这也是「前端用当前登录态直接 POST 一条 tools/list 就能出工具清单」的前提。
        stateless_http=True,
        # 传输层自带的 DNS rebinding 防护按 Host 白名单放行，而部署域名事先不可知
        # （localhost / 局域网 IP / 反代域名都可能），开在这里只会让生产环境收到
        # 421 而症状隐蔽。真正的门禁是 Authorization 鉴权（同文件的包装层）。
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    manager = mcp_server.session_manager
    _streamable_http_app.bind(inner)
    try:
        async with manager.run():
            log.info("MCP 会话管理器已启动")
            yield
    finally:
        _streamable_http_app.bind(None)
        log.info("MCP 会话管理器已关闭")