"""DeepSeek Harness 框架驱动：把 **ACP（Agent Client Protocol）over WebSocket** 当 Agent 跑。

为什么走 ACP over WebSocket
---------------------------
DSH 自带的完整能力（模型路由、工具、安全策略、会话持久化）都在它自己的运行时里。
它对外有两条自动化接口：

  ① ``dsh --profile headless --json`` —— 本机子进程 + NDJSON（**旧实现，已废弃**：
     要求 LedgerArk 与 dsh 同机同环境，web 部署（LedgerArk 在后端容器、DSH 在
     ``dsh-host``）根本用不了）；
  ② ``dsh --profile acp`` —— **官方标准**的 Agent Client Protocol（ACP v1）stdio 服务。
     再做一层 WebSocket 桥（DSH 的 ``@local/acp-bridge`` 插件，
     ``ws://dsh-host:3079/acp?token=…``）就能**跨机器**接进来。

所以本框架改成：**每轮对话开一条 WebSocket → 说 ACP → 收 ACP 的 session/update**。
桥的每一连接会拉起一个独立的 ``dsh --profile acp`` 子进程，连接关闭时子进程自动终止。

事件映射（ACP → 本模块的 SSE 事件）
-----------------------------------
ACP 没有「事件流」这个概念，它把 agent 的输出作为**通知**推给客户端：

    {"method":"session/update","params":{"sessionId":…,"update":{...}}}

    update.sessionUpdate        → 本模块事件
    agent_message_chunk         → content_delta（正文增量；content.type == "text"）
    agent_thought_chunk         → thinking（推理文本，UI 折叠展示）
    tool_call                   → tool_start（toolCallId → title，供 tool_call_update 关联）
    tool_call_update            → tool_result（status == "failed" ⇒ success=False）
    usage_update / config_option_update / state_update …  → 忽略（不影响回答）

``session/prompt`` 的**响应**（id 匹配）才是这一轮的结束：``result.stopReason`` 是
end_turn / max_tokens / refusal / cancelled …；出错时是 ``error``（映射成 error 事件）。

🔌 桥插件更新（2026-10-21）带来的三件事
--------------------------------------
桥 ``@local/acp-bridge`` 升了一版，客户端契约多了三样东西。本模块**同步**了它们
（每一条都在本机 ``ws://127.0.0.1:3079/acp`` 上裸 WS 实测过）：

1. **凭证可以走请求头**：``Authorization: Bearer <token>``（桥标为**推荐**）。
   早先只认 ``?token=…``。凭证进 URL 会被代理 / 访问日志记下来，所以本模块改成
   **令牌只进请求头、绝不拼进 URL**（用户自己把 ``?token=`` 粘在端点里仍然照用，
   那是给老桥留的口子）。
2. **连接级模型路由**：``?provider=<p>&model=<m>`` 钉住**该连接子进程**的起始路由；
   ACP 另有**会话级**开关 ``session/set_config_option``（``configId:"model"``，
   ``value`` 是 JSON 字符串 ``'["provider","model"]'``）。
   🚨 实测结论：路由是**子进程启动期属性，不随会话持久化** —— ``session/resume``
   恢复出的会话会**静默回落到部署默认**；连显式 ``session/set_config_option``
   也**不跨连接**保留（只在这一条连接内有效）。所以本模块**每一轮（含 resume）
   都重发**这两个参数，见 ``_with_route``；老桥会忽略它们，故再加一道
   ``sync_model_route`` 用会话级开关纠偏。
3. **拒绝升级时按原因分状态码**：``401`` 凭证不对 / ``403`` 模型路由不被允许
   （``allowedModels`` 名单外，或「只给了一半且本部署没有默认路由」）/ ``503``
   并发连接打满。响应体是对端写的人话，比只报一个数字有用 —— 见 ``_handshake_error``。

⚠️ 三条**实测踩出来**的协议事实（照抄网上示例会静默失败）
---------------------------------------------------------
1. ``protocolVersion`` 必须是**整数** ``1``；写 ``"1.0"`` 会被服务端以
   ``Invalid params`` 拒绝，字段级的细节在 ``error.data.protocolVersion._errors``
   里（``expected number, received string``）—— 所以 ``_AcpError`` 会把 ``data``
   摘要一起带上，否则用户只看到光秃秃一句「Invalid params」。
2. ``session/new`` 的 ``mcpServers`` 是**必填**（至少 ``[]``）；省略 ⇒
   ``Invalid params（mcpServers: Required value is missing）``。
   ``session/resume`` 的 mcpServers 在 schema 里是**可选**的（实测省略也能恢复），
   **但 ``cwd`` 是必填的** —— ⚠️ 桥的设置页把 ``session/resume`` 的参数只写成
   ``{ sessionId }``（实测缺 cwd ⇒ ``Invalid params（cwd: expected string）``）：
   照抄它会踩。本模块两处都传 ``cwd`` + ``[]`` 只是为了两边同形、便于对照。
   本模块不挂 MCP（LedgerArk 的账本工具还没做成 MCP server；桥的 initialize 返回
   ``mcpCapabilities.http: true``，将来要做的话可以走 HTTP）。
3. agent 会**反过来**给客户端发请求 —— ``session/request_permission``。
   不回答它，整轮会**静默挂死**（没有报错、没有超时，就是没有下文）。
   本模块按 ``ai_acp_approval``（allow / reject）自动应答；其余未知的客户端方法
   一律回 ``-32601 Method not found``，宁可让它报错也不要吊死。

会话续接
--------
ACP 侧会话是**持久化**的（``session/resume`` 能跨进程恢复，已实测）。
LedgerArk 把 ACP 的 ``sessionId`` 记在会话的 ``frameworkSessions["deepseek_harness"]``
分仓里（换框架不串），下一轮先 try ``session/resume``、失败再 ``session/new`` 兜底。
**灌不灌历史跟着「这一轮是否真恢复」走**：恢复成功 ⇒ agent 自己记得前文，不再重复
注入；退化新建 ⇒ agent 是空白的，把 LedgerArk 侧历史补进任务，避免**静默失忆**。
"""
from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import os
import re
import urllib.parse
from typing import Any, AsyncIterator, Iterable

from ....core.config import BACKEND_DIR
from ....repositories.repos import Repositories
from ..domain.context import build_context, context_to_text

try:  # 可选依赖 —— 缺它只让这一个框架不可用（注册表是延迟导入的，不会带崩整张表）
    import websockets
    from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException
except ImportError:  # pragma: no cover
    websockets = None  # type: ignore[assignment]

    class WebSocketException(Exception):  # type: ignore[no-redef]
        """占位：websockets 缺失时也保证 except 子句语法成立。"""

    class InvalidStatus(WebSocketException):  # type: ignore[no-redef]
        """占位：同上。"""

    class ConnectionClosed(WebSocketException):  # type: ignore[no-redef]
        """占位：同上。"""

log = logging.getLogger("ledger.ai.acp")

#: 本框架在会话元数据（``frameworkSessions``）里的分仓名。
#: 保持 ``deepseek_harness`` 不变 —— 框架的**身份**没变（还是 DSH），换的只是接入方式；
#: 改了名字会让既有会话里的分仓变成孤儿。
FRAMEWORK_ID = "deepseek_harness"

#: ACP 协议版本。**整数 1**，不是 "1.0"（见模块 docstring 的踩坑 ①）。
_PROTOCOL_VERSION = 1

#: 单帧上限（dsh 自己给事件行封顶 32KiB，这里只是防御性放宽）。
_MAX_FRAME = 8 * 1024 * 1024
#: 建连超时（握手 + WS upgrade；走公网时别太长，否则用户盯着转圈）。
_CONNECT_TIMEOUT = 10.0

#: 注入任务里的账本上下文上限（防超长 prompt）
_CONTEXT_LIMIT = 12000
#: 注入的对话历史条数上限（ACP 侧有会话记忆 —— **只有这一轮没恢复到会话时**才灌）
_HISTORY_LIMIT = 8


def _default_cwd() -> str:
    """ACP 的工作目录：留空则用 LedgerArk 仓库根（与旧子进程实现一致）。"""
    return str(BACKEND_DIR.parent)


def _safe_url(url: str) -> str:
    """把 URL 里的 ``token`` 参数打码，**只用于给人看的地方**。

    🚨 报错文案会进 SSE 事件（浏览器可见）与日志。原始 URL 里带着
    ``?token=…`` —— 那就是接入凭据；把它原样打出来，等于绕过了设置页
    「凭据只掩码下发」的纪律（字段掩了、报错里又漏，等于没掩）。
    """
    try:
        parts = urllib.parse.urlsplit(url)
        if not parts.query and not parts.fragment:
            return url
        # 只替换 token 的值，其余查询参数原样保留（不做 parse_qsl + urlencode 往返，
        # 那会把其它参数重新编码一遍，也会把掩码本身编成 %2A%2A%2A 这种看不清的东西）。
        _TOKEN_RE = r"(^|&)token=[^&]*"
        masked = re.sub(_TOKEN_RE, r"\1token=***", parts.query)
        # fragment 也顺手打一遍：桥不会收到 fragment 里的参数（websockets 甚至直接
        # 拒收带 fragment 的 URI），但用户从别处粘来的地址里可能就带着凭据 ——
        # 它出现在我们给用户看的文案里同样是泄漏。
        frag = re.sub(_TOKEN_RE, r"\1token=***", parts.fragment) if parts.fragment else ""
        return urllib.parse.urlunsplit(parts._replace(query=masked, fragment=frag))
    except Exception:  # noqa: BLE001 —— 兜底：打码失败也必须打码
        try:
            return re.sub(r"token=[^&\s]*", "token=***", url)
        except Exception:  # noqa: BLE001
            return "（端点地址）"


class _AcpError(Exception):
    """ACP 侧的 JSON-RPC 错误（服务端 ``error`` 对象），带 code 便于日志。"""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


def _error_text(err: dict[str, Any]) -> str:
    """把 JSON-RPC 的 ``error`` 对象拼成一句**带细节**的人话。

    ``message`` 常常只是「Invalid params」这种笼统话，真正说明问题的是字段级
    细节在 ``data`` 里（如 ``data.protocolVersion._errors[0]`` =
    "expected number, received string"）。丢掉它，用户只看到一句什么都不说明的报错。
    """
    msg = str(err.get("message") or "ACP 请求失败")
    data = err.get("data")
    if data:
        try:
            detail = json.dumps(data, ensure_ascii=False)
        except (TypeError, ValueError):
            detail = str(data)
        if detail and detail not in ("null", "{}", "[]"):
            msg = f"{msg}（细节：{detail[:300]}）"
    return msg


# ------------------------------------------------------------------
# 配置：归一 + 校验（把「用户填错」变成一句人话，而不是底层异常）
# ------------------------------------------------------------------
def _query_of(url: str) -> str:
    """取 URL 的 query 串；**任何**解析失败都不许抛。

    畸形 URL（如未闭合的 IPv6 方括号 ``ws://[::1/acp``）连 ``urlsplit`` 都会抛。
    归一阶段抛出去的后果是「测试连接」按钮 500、对话流直接上抛 —— 而它本该只是一个
    **可报告的连接失败**。所以解析失败时退化成「按第一个 ? 手工切」。
    """
    base, _, _ = url.partition("#")
    try:
        return urllib.parse.urlsplit(base).query
    except ValueError:
        return base.split("?", 1)[1] if "?" in base else ""


def _url_has_token(url: str) -> bool:
    """端点自己带了**非空**的 ``?token=``。

    带了就以它为准、**不再发 Authorization 头**。理由：桥虽然**头优先**
    （``index.js`` 的 ``presentedToken``；与它自己注释里写的「query 为准」相反），
    但用户把 ``?token=`` 粘进端点，多半是为了**只认 query 的老桥** —— 两者同时
    发出且不一致时，头会把用户手里那条**能用**的凭证顶掉，报一句 401 而用户完全
    看不出为什么。本模块自己**从不**往 URL 里写 token（见 ``effective_config``）。
    """
    try:
        return bool(urllib.parse.parse_qs(_query_of(url),
                                          keep_blank_values=True).get("token", [""])[0].strip())
    except Exception:  # noqa: BLE001 —— 解析不了就当作「没带」，走请求头
        return False


def _with_route(url: str, provider: str, model: str) -> str:
    """把 ``provider`` / ``model`` 作为**连接级**路由参数写进 URL 的 query。

    🚨 **必须每一轮（含 ``session/resume``）都带上。** 实测（2026-10-21，
    ``ws://127.0.0.1:3079/acp``）：这两个参数只是**子进程启动期**的路由 ——
    带 route 建出来的会话，在**不带 route 的连接**上 resume 会**静默回落到部署
    默认**模型（连显式 ``session/set_config_option`` 都不跨连接持久化）。只在第一轮
    带上 ⇒ 第二轮起模型与配置不符，而界面上看不出任何异常。

    🚨 **设置页的值优先（替换，不是补缺）**：桥对重复参数取**首个值**
    （``URLSearchParams`` 语义，实测），所以「只在缺的时候补」会踩两个坑：
      · 端点里粘了**空值** ``?provider=`` ⇒ 桥把它当 falsy 回落部署默认，而配置字段
        被当成「已存在」跳过了 —— 用户填了却不生效；
      · 端点里粘了**半截** ``?provider=OLD`` ⇒ 拼出 ``OLD/配置的 model`` 这种
        **混合路由**，两个来源都不是用户本意。
    因此 URL 里已有的同名参数一律**替换**掉；其余参数原样保留（不做 parse/encode
    往返，免得把用户别的参数重新编码一遍）。

    段名按**解码后**的字面名比对（``%70rovider`` 也算 ``provider``）：桥是解码后
    取的（Node ``URL.searchParams``），只比字面量会让这种写法**漏过去** —— 重建后
    桥取到的仍是端点里那个旧值，用户填的设置看着生效实际没生效。

    ⚠️ **只填一半时，端点里粘的另一半会被丢掉**：替换是**两半一起**做的 ——
    端点 ``?model=hy3`` + 只配了 provider ⇒ 结果是 ``?provider=<配置>``，那个
    ``hy3`` 没了。（粒度更细的「只替换我填的那一半」会重新引入混合路由，那更坏。）
    **成对填**才不会有这种意外。
    """
    if not provider and not model:
        return url
    head, _sep, query = url.partition("?")
    keep: list[str] = []
    for seg in query.split("&"):
        if seg:
            # 解码后比名字 —— 否则 `%70rovider=OLD` 这种写法躲过替换，桥解码后
            # 仍取到 OLD（实测 Node 的 URL.searchParams 就是这么解的）。
            name = urllib.parse.unquote(seg.split("=", 1)[0])
            if name in ("provider", "model"):
                continue                  # 交给下面的配置值（见 docstring）
            keep.append(seg)
    if provider:
        keep.append("provider=" + urllib.parse.quote(provider, safe=""))
    if model:
        keep.append("model=" + urllib.parse.quote(model, safe=""))
    return f"{head}?{'&'.join(keep)}"


def effective_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """把 ``llm.get_ai_config()`` 的原始配置归一成本模块要用的形状。

    URL 归一（用户不该为了一个 scheme 去查文档）：
      · ``http(s)://`` → ``ws(s)://``
      · 没有 scheme → 补 ``ws://``
      · 配了 ``acp_provider`` / ``acp_model`` → 写进 query 的 ``?provider=…&model=…``
        （**连接级**路由；URL 里同名参数会被**替换**，见 ``_with_route``）

    🚨 ``acp_token`` **不再**被拼进 URL（桥 2026-10-21 起推荐
    ``Authorization: Bearer``）。凭证进 URL 会留在代理 / 访问日志里 ——
    所以令牌只经**请求头**送出（见 ``_connect``）。用户自己把 ``?token=`` 粘在
    端点里仍然原样使用（老桥只认那一种），本函数不重复拼、也不删除它。
    """
    cfg = cfg or {}
    url = str(cfg.get("acp_url") or "").strip()
    # 🚨 fragment 一律丢掉：它**根本不会发给服务端**，而 websockets 遇到带 fragment
    #    的 URI 直接抛 ``InvalidURI: … fragment identifier is meaningless``（实测）——
    #    也就是「只多写了一个 # 就永远连不上」，且报错是一句英文。丢掉它零损失。
    url, _, _fragment = url.partition("#")
    if url.startswith("http://"):
        url = "ws://" + url[len("http://"):]
    elif url.startswith("https://"):
        url = "wss://" + url[len("https://"):]
    elif url and "://" not in url:
        url = "ws://" + url

    provider = str(cfg.get("acp_provider") or "").strip()
    model = str(cfg.get("acp_model") or "").strip()
    url = _with_route(url, provider, model)

    token = str(cfg.get("acp_token") or "").strip()

    approval = str(cfg.get("acp_approval") or "").strip().lower()
    if approval not in ("allow", "reject"):
        approval = "allow"

    try:
        timeout = float(cfg.get("acp_timeout") or 600)
    except (TypeError, ValueError):
        timeout = 600.0

    return {
        "url": url,
        "token": token,
        "provider": provider,
        "model": model,
        "cwd": str(cfg.get("acp_cwd") or "").strip() or _default_cwd(),
        "timeout": max(10.0, timeout),
        "approval": approval,
    }


def _validate(conf: dict[str, Any]) -> str:
    """返回「不能跑」的人话原因；能跑返回空串。"""
    if websockets is None:
        return "缺少 Python 依赖 websockets（pip install -r backend/requirements.txt）。"
    if not conf["url"]:
        return ("还没配置 ACP WebSocket 端点。请在设置 → AI 助手里填，例如 "
                "ws://dsh-host:3079/acp?token=YOUR_TOKEN。")
    if not re.match(r"^wss?://", conf["url"]):
        # 🚨 这条文案是「端点写错」时的**第一条 error 事件**（浏览器可见），
        #    必须走 _safe_url —— 否则 token 明文就从这里漏出去了。
        return (f"ACP 端点必须是 ws:// 或 wss:// 开头的 WebSocket 地址："
                f"{_safe_url(conf['url'])}")
    try:
        urllib.parse.urlsplit(conf["url"])
    except ValueError as exc:
        # 形如 ``ws://[::1/acp``（IPv6 方括号没闭合）的地址**连解析都会抛**。
        # 在这里拦下来 ⇒ 测试连接返回一句人话、对话流出一条 error 事件，
        # 而不是让 websockets 在 __aenter__ 里把 ValueError 直接上抛（按钮 500）。
        return (f"ACP 端点地址非法：{_safe_url(conf['url'])}（{exc}）—— "
                f"检查地址拼写（方括号 / 百分号编码等）。")
    cwd = conf["cwd"]
    if not os.path.isabs(cwd):
        return (f"ACP 工作目录必须是**绝对路径**：{cwd}（相对路径会被对端拒绝）。"
                f"注意它是 **dsh-host 那一端** 的目录，不是 LedgerArk 本机的。")
    # 🚨 刻意**不**在本地检查「目录是否存在」：cwd 是 **dsh-host 那一端** 的工作目录
    #    —— 桥是在那台机器上拉起 ``dsh --profile acp`` 的。跨主机部署时本地根本
    #    没有这个目录，本地检查只会把**对的配置判成错的**（框架直接显示「不可用」）。
    #    而且实测对端自己也不校验存在性（不存在的绝对路径照样 session/new 成功）。
    #    ⇒ 存在性由用户与对端负责，本模块只管「是不是绝对路径」这条硬约束。
    return ""


# ------------------------------------------------------------------
# 传输层（抽出来是为了让映射逻辑能脱离网络单测：测试替换 _connect 即可）
# ------------------------------------------------------------------
class _Connection:
    """WS 连接的最小接口：``send(obj)`` / ``recv() -> dict`` / ``close()``。"""

    def __init__(self, ws: Any) -> None:
        self._ws = ws

    async def send(self, obj: dict[str, Any]) -> None:
        await self._ws.send(json.dumps(obj, ensure_ascii=False))

    async def recv(self) -> dict[str, Any]:
        raw = await self._ws.recv()
        try:
            return json.loads(raw)
        except (ValueError, TypeError) as exc:
            # 对端发了非 JSON（桥理论上只转发 NDJSON，但半帧/异常退出时可能发生）。
            # 把它变成**明确的协议错误**，而不是一个 `json.JSONDecodeError`
            # （它是 ValueError 的子类，会被上层当成「参数不合法」而误判成 URL 问题）。
            raise _AcpError(f"ACP 服务端发来了无法解析的帧：{str(raw)[:200]}（{exc}）") from exc

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self._ws.close()


def _header_kwarg(connect: Any) -> str:
    """``websockets.connect`` 传自定义请求头的关键字名。

    ``websockets`` 14 起叫 ``additional_headers``；仓库下限是 ``13.0``，而 13.x
    只认 ``extra_headers``（``additional_headers`` 根本不在签名里）。写死任一个都会
    在另一侧直接 ``TypeError`` —— 所以按**签名**选，别按记忆选。
    """
    try:
        params = inspect.signature(connect).parameters
    except (TypeError, ValueError):  # pragma: no cover —— 拿不到签名就用新名字
        return "additional_headers"
    return "additional_headers" if "additional_headers" in params else "extra_headers"


@contextlib.asynccontextmanager
async def _connect(conf: dict[str, Any]):
    """开一条到 ACP 桥的 WebSocket（``async with`` 语义：退出即关连接）。

    🚨 连接一关，桥那边的 ``dsh --profile acp`` 子进程就会被 SIGTERM —— 这是
    桥的设计（每连接一个子进程），也是本模块**每轮开一条、用完即关**能成立的原因。

    🚨 令牌走 ``Authorization: Bearer`` **请求头**（桥 2026-10-21 起推荐）：凭证
    进 URL 会留在代理 / 访问日志里（早先本模块就是把 token 拼进 query 的）。
    例外：端点里**已经**粘了非空 ``?token=``（多半是给老桥用的）⇒ 以端点为准，
    不再发头，免得头的优先级把用户能用的凭证顶掉（见 ``_url_has_token``）。
    """
    kwargs: dict[str, Any] = {}
    if conf.get("token") and not _url_has_token(conf["url"] or ""):
        kwargs[_header_kwarg(websockets.connect)] = {  # type: ignore[union-attr]
            "Authorization": f"Bearer {conf['token']}",
        }
    async with websockets.connect(  # type: ignore[union-attr]
        conf["url"],
        open_timeout=_CONNECT_TIMEOUT,
        close_timeout=5.0,
        max_size=_MAX_FRAME,
        **kwargs,
    ) as ws:
        yield _Connection(ws)


# ------------------------------------------------------------------
# 握手被拒 / 模型路由：按**原因**分诊（桥 2026-10-21 新增状态码与状态字段）
# ------------------------------------------------------------------
def _response_text(resp: Any) -> str:
    """读握手失败响应体里对端写的人话（如 ``authentication required``）。

    容错是**必须**的：测试里的假响应没有 ``body`` 字段，不能因此把一条好话术变成
    抛异常。桥只回纯文本，这里顺手压掉换行并截断。
    """
    raw = getattr(resp, "body", None)
    if not raw:
        return ""
    try:
        text = bytes(raw).decode("utf-8", "replace")
    except (TypeError, ValueError):  # pragma: no cover —— 非字节的假对象
        text = str(raw)
    return " ".join(text.split())[:200]


def _handshake_error(exc: Exception, conf: dict[str, Any] | None = None) -> str:
    """把握手被拒（``InvalidStatus``）翻成**按状态码分诊**的人话。

    桥升级时用不同的 HTTP 状态表达不同原因（``index.js`` 的 ``upgradeHandler``）：

      · **401** —— 凭证不对 / 没带（桥配了 ``authToken``）
      · **403** —— **模型路由不被允许**：``allowedModels`` 白名单不含该
        ``provider/model``，或「路由只给了一半而本部署没有默认路由」
      · **503** —— 并发连接打满（``maxConnections``）

    ⚠️ 403 有个**容易指错方向**的变体：客户端**一句路由都不带**时，桥照样会把
    **部署默认路由**拿去查白名单（``requestedRoute`` 先把两半填成部署默认，再查）。
    所以「我没填模型啊」也会吃 403，根因在桥的白名单而不在设置页那两个空字段 ——
    ``conf`` 带上生效配置才能把这话说准（不传时给通用说法）。
    """
    resp = getattr(exc, "response", None)
    status = getattr(resp, "status_code", "?")
    detail = _response_text(resp)
    where = f"（HTTP {status}）" + (f"｜对端说明：{detail}" if detail else "")
    if status == 401:
        return (
            f"ACP 端点认证失败{where}：访问令牌不对或没带。桥插件认两种传法 —— "
            f"Authorization: Bearer 头（推荐，本模块默认用这一种）或端点里的 "
            f"?token=…。若端点里已经粘了 ?token=，本模块就以它为准（不再发头）；"
            f"请核对它与桥的 authToken 是否一致 —— 若端点里那条是旧的 / 错的，"
            f"把它从端点里删掉（改用设置页的「访问令牌」）即可。"
        )
    if status == 403:
        if conf is None:
            # 调用方没给生效配置 ⇒ 不能说死「你配了哪条路由」（说错方向比不说更糟）。
            who = "本连接请求的模型路由"
        elif conf.get("provider") and conf.get("model"):
            who = f"请求的路由 {conf['provider']}/{conf['model']}"
        elif conf.get("provider") or conf.get("model"):
            who = "请求的半截路由（另一半是对端部署默认）"
        else:
            who = "本连接**没有**指定模型路由，走的是对端**部署默认**路由"
        return (
            f"ACP 端点拒绝该连接的模型路由{where}：{who} 不在桥插件的 allowedModels "
            f"白名单里 —— 白名单对**部署默认**路由同样生效，所以「不填」并不等于绕过。"
            f"请在设置 → AI 助手的「模型提供方 / 模型」里填一个名单内的路由，"
            f"或把该路由加进桥的白名单。"
        )
    if status == 503:
        return (
            f"ACP 端点并发连接数已满{where}：桥插件的 maxConnections 用尽，"
            f"请稍后重试或调大该桥配置。"
        )
    return f"ACP 端点拒绝握手{where} —— 多半是 token 不对或路径不是 /acp。"


def _model_pair(session_result: dict[str, Any] | None) -> tuple[str, str] | None:
    """从会话返回的 ``configOptions`` 里取出生效的 ``(provider, model)``。

    桥 / ACP 把它给成 **JSON 字符串**（如 ``'["agent2api","GLM-5.2"]'``）——
    实测如此，不是数组。取不到（没有 model 项 / 形状不对）返回 ``None``：
    调用方据此**不比对**，而不是拿一个猜出来的值去比。
    """
    for opt in ((session_result or {}).get("configOptions") or []):
        if isinstance(opt, dict) and opt.get("id") == "model":
            try:
                parsed = json.loads(str(opt.get("currentValue") or ""))
            except (ValueError, TypeError):
                return None
            if isinstance(parsed, list) and len(parsed) >= 2:
                return str(parsed[0]), str(parsed[1])
            return None
    return None


# ------------------------------------------------------------------
# 内容块 → 文本（ACP 的 ContentBlock / ToolCallContent 都要拆）
# ------------------------------------------------------------------
def _content_text(content: Any) -> str:
    """把 ACP 的内容块（或块数组）压成一段文本；认不出的类型给个可读占位。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(_content_text(item) for item in content)
    if not isinstance(content, dict):
        return str(content)

    ctype = content.get("type")
    if ctype == "text":
        return str(content.get("text") or "")
    if ctype == "content":                     # ToolCallContent 包了一层
        return _content_text(content.get("content"))
    if ctype == "diff":                        # 文件变更：给一行人话，别丢信息
        path = content.get("path") or ""
        return f"（文件变更：{path}）" if path else "（文件变更）"
    if ctype == "resource_link":
        name = content.get("name") or content.get("uri") or ""
        return f"[{name}]" if name else ""
    if ctype == "image":
        return "（图片）"
    if ctype == "audio":
        return "（音频）"
    # 未知类型：宁可给出 JSON 摘要也不要静默丢内容
    return json.dumps(content, ensure_ascii=False)[:500]


def _pick_option(options: Any, wanted_kinds: Iterable[str], fallback: str) -> str | None:
    """从权限选项里挑一个：优先 kind 匹配，其次第一个/最后一个（``fallback``）。"""
    items = [o for o in (options or []) if isinstance(o, dict)]
    if not items:
        return None
    wanted = tuple(wanted_kinds)
    for opt in items:
        if str(opt.get("kind") or "") in wanted:
            return str(opt.get("optionId") or "") or None
    chosen = items[0] if fallback == "first" else items[-1]
    return str(chosen.get("optionId") or "") or None


# ------------------------------------------------------------------
# ACP 会话：请求/通知/反向请求的收发与事件映射
# ------------------------------------------------------------------
class _AcpSession:
    """一条 WebSocket 上的一轮 ACP 交互（initialize → 建/恢复会话 → prompt）。"""

    def __init__(self, conn: _Connection, conf: dict[str, Any]) -> None:
        self._conn = conn
        self._conf = conf
        self._next = 0
        self._session_id: str | None = None
        #: 最近一次 session/new|resume 的返回体（含 configOptions，测试连接用来展示模型）
        self.session_result: dict[str, Any] = {}
        #: toolCallId → 工具名（tool_call 先到、tool_call_update 后到，要能对上）
        self._tool_names: dict[str, str] = {}
        #: 请求期间收到的通知先攒着，prompt 开始时先吐出来（不丢内容）
        self._inbox: list[dict[str, Any]] = []

    # —— 底层收发 ——
    def _new_id(self) -> int:
        self._next += 1
        return self._next

    async def _recv(self) -> dict[str, Any]:
        """收一帧。**按帧**计超时（与旧子进程实现一致）：Agent 任务慢没关系，
        卡住不动才是问题。"""
        return await asyncio.wait_for(self._conn.recv(), timeout=self._conf["timeout"])

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        rid = self._new_id()
        await self._conn.send({"jsonrpc": "2.0", "method": method, "id": rid, "params": params})
        return await self._pump(rid)

    async def _pump(self, rid: int) -> dict[str, Any]:
        """读到 id == rid 的**响应**为止；期间的通知收进 inbox，反向请求就地应答。

        为什么必须在这里就答反向请求：agent 是**同步等**客户端的
        ``session/request_permission`` 的，不答它就不会再产出任何东西 ——
        表现是「没有任何报错，但永远没有下文」。
        """
        while True:
            msg = await self._recv()
            if "method" in msg:                      # 通知（无 id）或反向请求（有 id）
                if msg.get("id") is None:
                    # 🚨 会话身份还没建立时（initialize ↔ session/new|resume 之间）
                    #    **不收**任何更新：本模块是「一连接一会话」，此时的更新无处
                    #    归属；收进 inbox 反而会在 prompt 开头吐出**别的会话**的内容。
                    if self._session_id is not None:
                        self._inbox.extend(self._map_notification(msg))
                else:
                    await self._answer_request(msg)
                continue
            if msg.get("id") == rid:
                if "error" in msg:
                    err = msg["error"] or {}
                    raise _AcpError(_error_text(err), code=err.get("code"))
                result = msg.get("result")
                return result if isinstance(result, dict) else {}

    async def _answer_request(self, msg: dict[str, Any]) -> bool:
        """应答 agent → client 的请求。认得的只有一个：权限申请。

        返回「这一次是不是**真的发生了权限应答**」—— 调用方据此决定要不要产
        ``permission_*`` 状态事件。早先对**任何**反向请求都产这个状态，于是
        收到一个不认识的 ``fs/read_text_file`` 时界面会显示「已授权」，
        而实际回的是 -32601（**什么都没授权**）—— 状态与事实相反。
        """
        method = msg.get("method")
        rid = msg.get("id")
        if method != "session/request_permission":
            # 未知方法：明确回「没有这个方法」。**不能沉默** —— 沉默就是把整轮吊死。
            await self._conn.send({"jsonrpc": "2.0", "id": rid,
                                   "error": {"code": -32601,
                                             "message": f"客户端未实现 {method}"}})
            log.warning("ACP 请求了本模块未实现的客户端方法：%s", method)
            return False

        params = msg.get("params") or {}
        if self._conf["approval"] == "reject":
            option_id = _pick_option(params.get("options"),
                                     ("reject_once", "reject_always"), "last")
            outcome = ({"outcome": "selected", "optionId": option_id}
                       if option_id else {"outcome": "cancelled"})
        else:
            option_id = _pick_option(params.get("options"),
                                     ("allow_once", "allow_always"), "first")
            outcome = ({"outcome": "selected", "optionId": option_id}
                       if option_id else {"outcome": "cancelled"})
        await self._conn.send({"jsonrpc": "2.0", "id": rid, "result": {"outcome": outcome}})
        log.info("ACP 权限请求已按 ai_acp_approval=%s 自动应答：%s",
                 self._conf["approval"], option_id)
        return True

    # —— 通知 → 本模块事件 ——
    def _map_notification(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        """把一条 ACP 通知翻成本模块事件。**纯函数**（不依赖会话是否已建立）——
        「会话建立前不收更新」那条纪律由调用方 ``_pump`` 把关。"""
        if msg.get("method") != "session/update":
            return []
        params = msg.get("params") or {}
        sid = params.get("sessionId")
        if self._session_id and sid and sid != self._session_id:
            return []                                # 不是本会话的更新（理论上不会）
        update = params.get("update") or {}
        kind = update.get("sessionUpdate")

        if kind in ("agent_message_chunk", "agent_message"):
            text = _content_text(update.get("content"))
            return [{"type": "content_delta", "content": text}] if text else []
        if kind in ("agent_thought_chunk", "agent_thought"):
            text = _content_text(update.get("content"))
            return [{"type": "thinking", "text": text}] if text else []
        if kind == "tool_call":
            name = str(update.get("title") or update.get("kind") or "工具")
            self._tool_names[str(update.get("toolCallId") or "")] = name
            raw_input = update.get("rawInput")
            return [{"type": "tool_start", "name": name,
                     "arguments": raw_input if isinstance(raw_input, dict) else {}}]
        if kind == "tool_call_update":
            call_id = str(update.get("toolCallId") or "")
            name = self._tool_names.get(call_id, "") or "工具"
            status = str(update.get("status") or "completed")
            text = _content_text(update.get("content"))
            return [{"type": "tool_result", "name": name,
                     "result": {"success": status != "failed",
                                "summary": (text or status)[:400],
                                "data": text[:4000]}}]
        # usage_update / config_option_update / plan / 未来新增类型：不影响回答，忽略
        return []

    # —— 协议步骤 ——
    async def initialize(self) -> dict[str, Any]:
        return await self._request("initialize", {
            "protocolVersion": _PROTOCOL_VERSION,
            "clientInfo": {"name": "LedgerArk", "version": "1.0"},
        })

    async def open_session(self, stored_id: str | None) -> tuple[str, bool]:
        """恢复既有 ACP 会话，失败则新建。返回 ``(sessionId, 是否恢复成功)``。"""
        cwd = self._conf["cwd"]
        if stored_id:
            try:
                result = await self._request("session/resume", {
                    "sessionId": stored_id, "cwd": cwd, "mcpServers": [],
                })
                self._session_id = stored_id
                self.session_result = result
                return stored_id, True
            except _AcpError as exc:
                # 🚨 只有**服务端回的 JSON-RPC 错误**（带 code）才算「会话不可恢复」。
                #    本地故障也会以 _AcpError 冒出来（``recv`` 把坏帧包成 code=None
                #    的 _AcpError）—— 那种情况**必须上抛**：否则一次损坏帧会被
                #    静默当成「会话过期了」从而新建会话，用户与日志都看不到异常。
                if exc.code is None:
                    raise
                # 会话可能已被清理 / 工作目录变过 / 上一轮没跑完。
                # 这不是错误，退化成「新建」即可 —— 历史仍由 LedgerArk 侧注入。
                log.info("ACP 会话恢复失败（%s），改为新建：%s", stored_id, exc)
        result = await self._request("session/new", {"cwd": cwd, "mcpServers": []})
        sid = str(result.get("sessionId") or "")
        if not sid:
            raise _AcpError("session/new 没有返回 sessionId")
        self._session_id = sid
        self.session_result = result
        return sid, False

    async def sync_model_route(self, provider: str, model: str) -> str:
        """确保**这一条连接**上的会话真的跑在指定模型上；返回一句说明（无误则空串）。

        🚨 为什么不能只靠 URL 上的 ``?provider=&model=``（实测 2026-10-21）：
        那两个参数只是**子进程启动期**的路由，ACP 会话本身**不持久化**模型选择 ——
        ``session/resume`` 恢复出的会话会回落到部署默认（实测：带 route 新建 = GLM-5.2，
        不带 route 恢复同一会话 = 部署默认）。本模块每轮都重发参数，正常路径下一致；
        但**老版本桥会整个忽略**这两个参数（静默改成默认模型），所以这里再比对一次
        ``configOptions``，不一致就用 ``session/set_config_option`` 纠偏 ——
        那是 ACP 的**会话级**开关，与桥版本无关（实测：resume 后切换立刻生效）。

        纠偏失败**不上抛**：这轮对话仍然能正常进行，只是模型与配置不符 ——
        为了一份「模型不对」的告警把整轮回答打死，是更坏的结果。
        """
        want = (provider, model)
        have = _model_pair(self.session_result)
        if have == want:
            return ""
        if not self._session_id:
            return ""
        try:
            result = await self._request("session/set_config_option", {
                "sessionId": self._session_id,
                "configId": "model",
                # value 必须是 **JSON 字符串**（不是数组）—— 桥 / ACP 的实际形状。
                "value": json.dumps([provider, model], ensure_ascii=False),
            })
        except _AcpError as exc:
            log.warning("ACP 模型路由纠偏失败（配置 %s/%s，对端当前 %s）：%s",
                        provider, model, have, exc)
            return f"模型路由纠偏失败：{exc}"
        if isinstance(result, dict) and result:
            self.session_result = result
        now = _model_pair(self.session_result)
        if now == want:
            log.info("ACP 模型路由已纠正为 %s/%s（原 %s）", provider, model, have)
            return ""
        return f"模型路由未能纠正：配置 {provider}/{model}，对端仍是 {now}。"

    async def prompt(self, text: str) -> AsyncIterator[dict[str, Any]]:
        """发一次 prompt，把这一轮的所有事件流出来（直到响应到达）。"""
        for ev in self._inbox:                       # 建会话期间攒下的通知
            yield ev
        self._inbox = []

        rid = self._new_id()
        await self._conn.send({"jsonrpc": "2.0", "method": "session/prompt", "id": rid,
                               "params": {"sessionId": self._session_id,
                                          "prompt": [{"type": "text", "text": text}]}})
        while True:
            msg = await self._recv()
            if "method" in msg:
                if msg.get("id") is None:
                    for ev in self._map_notification(msg):
                        yield ev
                else:
                    # 只有**真的答了一次权限申请**才报状态；未知方法回的是 -32601，
                    # 什么都没授权，那时候报「已授权」就是状态与事实相反。
                    if await self._answer_request(msg):
                        yield {"type": "status",
                               "phase": "permission_" + self._conf["approval"]}
                continue
            if msg.get("id") == rid:
                if "error" in msg:
                    err = msg["error"] or {}
                    raise _AcpError(_error_text(err), code=err.get("code"))
                stop = str((msg.get("result") or {}).get("stopReason") or "")
                if stop and stop != "end_turn":
                    yield {"type": "status", "phase": f"stop_{stop}"}
                return

    async def close_session(self) -> None:
        """尽力关闭当前会话（``session/close``）。

        只给**一次性**会话用（``test()`` 建的验证会话）：它用完就没人再 resume，
        留着只会在 dsh-host 上堆孤儿会话。``stream()`` 刻意**不**调它 ——
        那条会话要被下一轮 resume（实测 close 之后仍可 resume，但没有必要动它）。

        失败一律吞掉：关不掉孤儿会话不影响这一轮的结论，不该让它把「测试连接」
        的返回值染红。
        """
        if not self._session_id:
            return
        try:
            await asyncio.wait_for(
                self._request("session/close", {"sessionId": self._session_id}),
                timeout=min(5.0, float(self._conf["timeout"])),
            )
        except Exception:  # noqa: BLE001 —— 尽力而为
            log.info("ACP session/close 未成功（不影响结果）", exc_info=True)


# ------------------------------------------------------------------
# 连接测试（框架契约：与其他框架同签名 ``(repos, cfg)``）
# ------------------------------------------------------------------
def _describe_connection(info: dict[str, Any], session: dict[str, Any]) -> str:
    """把 initialize / session 的返回拼一句给人看的成功信息。"""
    agent = info.get("agentInfo") or {}
    name = str(agent.get("name") or "ACP agent")
    version = str(agent.get("version") or "").strip()
    bits = [f"ACP 已连接（{name}{' ' + version if version else ''}）；会话已建立"]
    pair = _model_pair(session)
    if pair:
        bits.append(f"模型 {pair[1]}（{pair[0]}）")
    return "；".join(bits)


async def test(repos: Repositories, cfg: dict[str, Any]) -> dict[str, Any]:
    """连通性测试：只验「端点可达 + ACP 握手成功 + 能建会话（+ 路由生效）」，不跑任务。"""
    conf = effective_config(cfg)
    reason = _validate(conf)
    if reason:
        return {"ok": False, "error": reason}
    try:
        async with _connect(conf) as conn:
            session = _AcpSession(conn, conf)
            try:
                info = await session.initialize()
                await session.open_session(None)
                # 配了完整路由 ⇒ 顺便验它**真的生效**（老桥会忽略 URL 上的参数，
                # 这条会话级纠偏能把它掰回来）——「测通了但模型是另一个」属于静默失败。
                route_note = ""
                if conf["provider"] and conf["model"]:
                    route_note = await session.sync_model_route(conf["provider"], conf["model"])
                reply = _describe_connection(info, session.session_result)
                if route_note:
                    # 同样**放在最前面**：设置页只显示 reply 的前 80 个字符。
                    reply = f"⚠️ {route_note.rstrip('。')}｜" + reply
                if not str(cfg.get("acp_cwd") or "").strip():
                    # ⚠️ 「测试连接」只能证明**端点/握手/建会话**通 —— ``session/new`` 不校验
                    #    目录是否存在（实测），所以留空工作目录时它会报成功、一对话才炸。
                    #    把这句话**放在最前面**：设置页只显示 reply 的前 80 个字符。
                    reply = (f"⚠️ 工作目录留空 = 后端本机 {conf['cwd']}（跨机部署会报 "
                             f"directory does not exist）｜" + reply)
            finally:
                # 测试连接建的是**一次性**会话：**无论如何**都尽力关掉，别在 dsh-host
                # 上留孤儿。放 ``finally`` 是因为上面的路由校验也可能超时（那会让
                # ``return`` 早退，跳过收尾）—— 会话一旦建出来就该有人负责关。
                # 建制失败时 ``_session_id`` 为空，close 是 no-op；它自己吞掉所有异常。
                await session.close_session()
            return {"ok": True, "reply": reply}
    except asyncio.TimeoutError:
        return {"ok": False, "error": f"连接 ACP 端点超时（{int(conf['timeout'])} 秒）："
                                      f"{_safe_url(conf['url'])}"}
    except ConnectionClosed:
        return {"ok": False, "error": f"ACP 连接被对端关闭：{_safe_url(conf['url'])}"
                                      f"（检查 dsh-host 是否在跑、桥插件是否已启用）"}
    except InvalidStatus as exc:
        # 401 / 403 / 503 各有各的原因，别一律甩「token 不对」（见 _handshake_error）。
        return {"ok": False, "error": _handshake_error(exc, conf)}
    except WebSocketException as exc:
        # 路径打错时 websockets 抛的是 InvalidMessage（英文原文），不是 InvalidStatus。
        # 这条分支把同样好用的提示补上，别让用户对着一句英文发呆。
        # ⚠️ 异常**原文**也要过 _safe_url：InvalidURI 会把整个 URI（含 ?token=…）写进 message。
        return {"ok": False, "error": f"ACP 端点握手失败：{_safe_url(str(exc))}"
                                      f"（检查 WS 地址是否指向桥的 /acp 路径、token 是否正确）"}
    except OSError as exc:
        return {"ok": False, "error": f"无法连接 ACP 端点：{_safe_url(conf['url'])}（{exc}）"}
    except _AcpError as exc:
        return {"ok": False, "error": f"ACP 协议错误：{exc}"}
    except Exception as exc:  # noqa: BLE001
        log.exception("ACP 连接测试异常")
        return {"ok": False, "error": f"ACP 连接测试失败：{exc}"}


# ------------------------------------------------------------------
# 会话感知入口（框架契约：与 openai_runner.stream 同签名）
# ------------------------------------------------------------------
def _build_task(cfg: dict[str, Any], ctx: dict[str, Any], conv: dict[str, Any] | None,
                message: str, *, include_history: bool) -> str:
    """把「系统提示词 + 账本上下文 + 对话历史 + 本次消息」拼成一次 prompt。

    ⚠️ 与 OpenAI 框架的差别：那边上下文走 system role，这边只能塞进 prompt 文本 ——
    ACP 的 ``session/prompt`` 只吃用户消息（agent 的人设由它自己决定）。
    所以要用**清晰的分节**让它分得清「指令」「上游背景」「本次问题」，
    否则它会把账本摘要当成任务去执行。

    ``include_history`` 由**这一轮是不是真的恢复了 ACP 会话**决定（不是「以前有没有
    建过会话」）：恢复成功 ⇒ agent 自己记着前文，再灌一遍历史是重复；
    恢复失败而新建 ⇒ agent 是**空白**的，此时不灌历史就会**静默失忆**
    （用户看到「它怎么把刚说的话忘了」，而日志里一切正常）。
    """
    parts: list[str] = [cfg["system_prompt"]]

    try:
        ctx_text = context_to_text(ctx)
    except Exception:  # noqa: BLE001 —— 上下文只是增强，拿不到不该挡住对话
        log.warning("构建账本上下文失败，继续不带上下文", exc_info=True)
        ctx_text = ""
    if ctx_text:
        parts.append("--- 账本上下文（仅供你回答时参考，不要把它当成任务）---\n"
                     + ctx_text[:_CONTEXT_LIMIT])

    if include_history and conv:
        hist = [m for m in (conv.get("messages") or [])
                if m.get("role") in ("user", "assistant") and m.get("content")]
        # 本次消息已由 orchestrator 追加进历史，这里排除它（下面单独拼）
        if hist and hist[-1].get("role") == "user":
            hist = hist[:-1]
        if hist:
            lines = ["--- 之前的对话 ---"]
            for m in hist[-_HISTORY_LIMIT:]:
                who = "用户" if m["role"] == "user" else "助手"
                lines.append(f"{who}：{str(m['content'])[:800]}")
            parts.append("\n".join(lines))

    parts.append(f"--- 本次任务 ---\n{message}")
    parts.append("请用简洁的中文回答。涉及金额时保留两位小数。"
                 "只回答账务问题；如需要账本数据而上下文里没有，请如实说明。")
    return "\n\n".join(p for p in parts if p)


def _error_message(exc: Exception, conf: dict[str, Any]) -> str:
    """把底层异常翻成用户能照做的一句话。

    🚨 文案里出现端点时必须走 ``_safe_url``：本模块自己不再把令牌拼进 URL，但
    用户可能把 ``?token=…`` **直接粘在端点里**（老桥只认那种传法），而这条文案会进
    SSE 事件（浏览器可见）与日志 —— 原样打出来就等于把凭据交出去了。
    异常**原文**同样要过一遍：websockets 的 ``InvalidURI`` 会把整个 URI 写进
    message（``ws:///acp?token=… isn't a valid URI``）。
    """
    url = _safe_url(str(conf.get("url") or ""))
    timeout = conf.get("timeout") or 600
    if isinstance(exc, asyncio.TimeoutError):
        return (f"ACP 响应超时（{int(timeout)} 秒无新事件）。Agent 任务可能较慢，"
                f"可在设置里调大「单次超时」。")
    if isinstance(exc, ConnectionClosed):
        return "ACP 连接被对端关闭：检查 dsh-host 是否在运行、桥插件是否已启用。"
    if isinstance(exc, InvalidStatus):
        # 401 / 403 / 503 分诊（见 _handshake_error）——一律说「token 不对」会把
        # 「模型不在白名单」这种**改对了就能跑**的情况指错方向。
        return _handshake_error(exc, conf)
    if isinstance(exc, WebSocketException):
        return (f"ACP 端点握手失败：{_safe_url(str(exc))}"
                f"（检查 WS 地址是否指向桥的 /acp 路径、token 是否正确）")
    if isinstance(exc, OSError):
        return f"无法连接 ACP 端点：{url}（{exc}）"
    if isinstance(exc, _AcpError):
        text = str(exc)
        # 只认 DSH 的**工作目录通道**标识（真实报错形如
        # ``turn failed: working-directory: directory does not exist: "…"``）。
        # 早先写成 `"directory does not exist" in text or "working-directory" in text`，
        # 会把任何字面含该短语的协议错误（如工具/config 通道）也错误归因到工作目录 ——
        # 收窄成全匹配这个 token：万一 DSH 哪天只回后半句，翻译失效会**回落到英文原文**
        # （失败方向是安全的），而误归因会给出错误的行动建议（更坏）。
        if "working-directory" in text:
            # DSH 在**它那台机器**上解析工作目录时失败。这是跨机 / 云端部署最容易踩的坑：
            # 「工作目录」留空会用 LedgerArk **后端本机**的仓库根，而 dsh-host 上根本
            # 没有这个路径 ⇒ 测试连接明明成功（session/new 不校验目录），一对话就炸。
            # 原始报错只有一句英文，用户看不出「该改哪个设置」，所以这里必须翻译。
            return (f"工作目录在 dsh-host 上不存在：{conf.get('cwd')}。"
                    f"ACP 的「工作目录」指的是**跑 DSH 那台机器**上的目录（不是 LedgerArk "
                    f"后端本机的路径）—— 请在设置 → AI 助手把「工作目录」改成 dsh-host 上"
                    f"确实存在的绝对路径（如 /workspace、/tmp），或把 DSH 与 LedgerArk "
                    f"部在同一台机器 / 同一份挂载里。原始报错：{text}")
        return f"DeepSeek Harness 报错：{text}"
    return f"DeepSeek Harness 框架异常：{exc}"


async def stream(repos: Repositories, message: str, cfg: dict[str, Any],
                 conv_id: str) -> AsyncIterator[dict[str, Any]]:
    """框架契约：跑一轮 ACP，产出内容类事件（会话生命周期由 orchestrator 负责）。

    🚨 落库责任是 ``runner``（见 frameworks.py 的 ``assistant_persistence``）：
    本函数自己把累积到的正文写成一条 assistant 消息。
    """
    from . import conversation

    conf = effective_config(cfg)
    reason = _validate(conf)
    if reason:
        yield {"type": "error", "message": reason}
        return

    ctx: dict[str, Any] = {}
    conv: dict[str, Any] | None = None
    assistant_parts: list[str] = []
    try:
        # 🚨 上游取上下文 / 会话也要在 try 内：它们也会炸（module_settings 里存了
        #    坏 JSON、账本上下文构建失败…）。放在 try 外，``stream()`` 会把异常
        #    直接上抛，用户看到的是 orchestrator 那句通用的「服务端处理失败：…」，
        #    而不是这里能给出的具体原因。
        ctx = build_context(repos)
        conv = conversation.get_conversation(repos, conv_id)
        # 该会话在这个框架下的外部身份（分仓存，换框架不串）
        fw_session = conversation.get_framework_session(repos, conv_id, FRAMEWORK_ID)

        async with _connect(conf) as conn:
            session = _AcpSession(conn, conf)
            await session.initialize()
            yield {"type": "status", "phase": "initialized"}
            sid, resumed = await session.open_session(fw_session)
            # 记住 ACP 侧会话 id，下一轮先 resume（前端不需要知道这件事）。
            # sid 与既有值相同时不写库 —— 每次对话都白写一次 module_settings 不值当。
            if sid != fw_session:
                conversation.set_framework_session(repos, conv_id, FRAMEWORK_ID, sid)
            yield {"type": "status", "phase": "resumed" if resumed else "session_created"}

            # 🚨 路由**不随会话持久化**（实测三条：① 带 route 新建 = 指定模型；
            #    ② 不带 route 恢复同一会话 = 回落部署默认；③ 连显式
            #    ``set_config_option`` 切的模型也**不跨连接**保留）。URL 上的参数每轮
            #    都重发，正常路径下已经一致；这里再比对一次并用**会话级开关**纠偏，
            #    兜住「老桥忽略参数」这一档。🚨 别为了省事改成「只在 session/new 带
            #    route」—— 那样第二轮起会**静默**换成默认模型，没有任何报错。
            #    纠偏失败**不上抛** —— 这轮回答仍然有效，只是模型与配置不符，
            #    所以记日志 + 发一条 status（连接测试会把这句话摆在最前面给人看）。
            if conf["provider"] and conf["model"]:
                route_note = await session.sync_model_route(conf["provider"], conf["model"])
                if route_note:
                    log.warning("ACP 模型路由未能按配置生效：%s", route_note)
                    # 事件流要**诚实**：模型与配置不符不该只躺在日志里。
                    # （前端目前只把 status 当成「刷新等待文案」的信号、不看 phase，
                    #  所以这条现在不改变界面；但事件流里留下痕迹，将来能直接展示。）
                    yield {"type": "status", "phase": "model_route_mismatch"}

            # 任务文本在这一步才拼：要不要灌历史，取决于**这一轮是不是真恢复了会话**
            task = _build_task(cfg, ctx, conv, message, include_history=not resumed)
            async for ev in session.prompt(task):
                if ev.get("type") == "content_delta":
                    assistant_parts.append(str(ev.get("content") or ""))
                yield ev
    except Exception as exc:  # noqa: BLE001 —— 异常必须变成事件（响应头已发出）
        log.warning("ACP 对话异常", exc_info=True)
        yield {"type": "error", "message": _error_message(exc, conf)}

    if assistant_parts:
        conversation.append_message(repos, conv_id, {
            "role": "assistant", "content": "".join(assistant_parts),
        })


#: 暴露给测试/诊断的钩子（``_connect`` 是唯一碰网络的地方，单测替换它即可）
__all__ = ["FRAMEWORK_ID", "effective_config", "stream", "test", "_connect", "_AcpSession"]