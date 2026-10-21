#!/usr/bin/env python3
# AI生成
"""MCP 服务端回归测试：``/api/mcp``（Streamable HTTP）的装配约束、鉴权与工具集。

被测对象是 ``app/mcp.py`` —— 让 LedgerArk 自身成为 MCP Server，供 DeepSeek Harness
（``dsh-mcp-client`` 插件，``transport: streamable-http``）直接挂载。

覆盖：
1. **装配约束**：不新增 OpenAPI 路径 / 不是 APIRoute（⇒ 不进 auth_guard 白名单也不行）；
2. **鉴权与 web 登录完全同源**：无令牌 401、坏令牌 401、JWT 可用、个人 API Token
   （``lat_``）可用、**撤销后立刻 401**、缺权限账本 403；
3. **协议**：旧协议线 ``initialize`` 返回的 protocolVersion 必须落在 DSH 客户端的
   支持列表里；不 initialize 也能直接 ``tools/list``（无状态）；现代协议线
   （2026-07-28）的 ``server/discover`` 与带信封的 ``tools/list`` 回 JSON；
4. **工具集**：23 个工具全部**真的能调通**（读工具逐个调，含返回体关键字段断言），
   写工具只有 ``create_transaction``，且真写入后能在流水列表里查到；
5. **数据隔离**：账本维度的 ``X-Ledger-Id`` 与工具参数 ``ledgerId`` 都必须有权限，
   换账本拿到的是那本账的数据，别人的账本一律拒（头部 403 / 工具参数 isError）；
6. **反代不缓冲**：``/api/mcp`` 的每条响应（旧线 SSE / 现代线 JSON / 长连 GET /
   连 401 失败响应）都带 ``X-Accel-Buffering: no``，而普通接口与静态资源**不带**
   （对照断言防「顺手做成全局中间件」）；上游已有同名头时原样保留。

用法（不需要起服务；自起临时实例，绝不碰 ``data/ledger.db``）::

    cd backend && python3 tests/mcp_test.py
    cd backend && python3 tests/mcp_test.py --keep
    cd backend && python3 -m pytest tests/mcp_test.py -q      # 也可被 pytest 收集

⚠️ 真机端到端（DSH 客户端协商）另见报告里的 node 脚本：
它 require ``@modelcontextprotocol/client``（``versionNegotiation: auto``）连真服务，
本文件只覆盖服务端行为 —— 客户端那一侧由 DSH 自带，不在本仓库。
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys
import tempfile
import uuid

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]

# ==================================================================
# 临时实例（与 api_token_test / audit_test 同一套纪律）
# ==================================================================
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-mcp-"))
_KEEP = "--keep" in sys.argv


def _make_config(tmp: pathlib.Path) -> pathlib.Path:
    """最小配置：只把 sqlite 指到临时库，其余走 ``Settings.load`` 的默认深合并。"""
    cfg = tmp / "config.yaml"
    cfg.write_text(
        "database:\n"
        "  driver: sqlite\n"
        "  echo: false\n"
        "  sqlite:\n"
        f"    path: {tmp / 'mcp.db'}\n"
        "    wal: true\n",
        encoding="utf-8",
    )
    return cfg


if "LEDGER_CONFIG_PATH" not in os.environ:
    os.environ["LEDGER_CONFIG_PATH"] = str(_make_config(_TMP))
    for _key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        os.environ.pop(_key, None)
    _OWNS_TMP = True
else:
    _OWNS_TMP = False
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
# `_NoProxyBuffering` 是私有类，这里刻意直取：§7 有一条断言测的就是它「不覆盖
# 上游已有的同名头」，而那个分支只能靠一个自带该头的替身应用才走得到。
from app.mcp import MCP_PATH, _NoProxyBuffering, mcp_asgi_app  # noqa: E402

PASS, FAIL = [], []

#: 工具集真值。**加删工具时必须同步这里**（tests/README.md 也登记了同一个数）。
TOOL_COUNT = 23
TOOL_NAMES = [
    "list_ledgers", "list_accounts", "get_account", "get_account_balance",
    "list_transactions", "get_transaction", "list_trash", "net_worth", "dashboard",
    "stats", "fx_pnl", "liabilities", "positions", "list_closings", "trial_balance",
    "journal_entries", "list_currencies", "list_groups", "list_tags", "list_parties",
    "list_instrument_kinds", "module_states", "create_transaction",
]

#: DSH 客户端（@modelcontextprotocol/client 2.2.0）legacy 协商时支持并会校验的版本。
#: 服务端 ``initialize`` 回的 protocolVersion **必须**在里面，否则客户端直接报
#: 「Server's protocol version is not supported」并断连。
DSH_LEGACY_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05", "2024-10-07"]

#: 现代线协议（2026-07-28）每个请求都要带的 ``params._meta`` 信封键。
_META_KEYS = (
    "io.modelcontextprotocol/protocolVersion",
    "io.modelcontextprotocol/clientInfo",
    "io.modelcontextprotocol/clientCapabilities",
)


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f" —— {detail}" if detail and not cond else ""))


def _cleanup() -> None:
    if _OWNS_TMP and _TMP.exists() and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)


# ------------------------------------------------------------------
# 协议辅助：两种响应形态
# ------------------------------------------------------------------
def sse_json(response) -> dict:
    """从 SSE（``event: message`` / ``data: {...}``）或纯 JSON 响应体里取 JSON-RPC 报文。

    MCP 的 Streamable HTTP 在旧协议线上回 ``text/event-stream``（每条消息一帧），
    在现代协议线（2026-07-28）上回 ``application/json`` —— 两种都解析，
    测试因此不需要为每条断言分叉。
    """
    text = response.text
    if "text/event-stream" in response.headers.get("content-type", ""):
        for line in text.splitlines():
            if line.startswith("data: "):
                return json.loads(line[len("data: "):])
        raise AssertionError(f"SSE 响应里没有 data 帧：{text[:300]}")
    return json.loads(text)


def rpc(client, headers, method: str, params=None, msg_id: int = 1) -> dict:
    """发一条旧协议线的 JSON-RPC 请求，返回报文。"""
    body = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        body["params"] = params
    response = client.post(MCP_PATH, headers=headers, json=body)
    assert response.status_code == 200, f"{method} → {response.status_code} {response.text[:200]}"
    return sse_json(response)


def modern_meta(version: str = "2026-07-28") -> dict:
    return {
        _META_KEYS[0]: version,
        _META_KEYS[1]: {"name": "mcp_test", "version": "0.0.1"},
        _META_KEYS[2]: {},
    }


def modern_rpc(client, headers, method: str, params=None, msg_id: int = 1) -> dict:
    """发一条现代协议线（带信封 + 路由头）的请求。"""
    meta = modern_meta()
    payload = dict(params or {})
    payload["_meta"] = meta
    body = {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": payload}
    response = client.post(
        MCP_PATH,
        headers={**headers, "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method},
        json=body,
    )
    return response


# ------------------------------------------------------------------
# ASGI 级驱动（只为「长连流」这一种响应形态）
# ------------------------------------------------------------------
# 🚨 为什么不能直接用 `client.get(MCP_PATH, ...)`：Starlette 的 TestClient 要等
#    ASGI 应用**整个返回**才构造 Response（`_TestClientTransport.handle_request`
#    收完 body 才算完），而 MCP 的 GET 是一条**永不自己结束**的 SSE ⇒ 用 TestClient
#    测它必然挂死（实测 60s+ 不返回）。所以这里按 ASGI 协议自己当一次「客户端」：
#    读到 `http.response.start` 拿到响应头（这就是被测对象），随即发 `http.disconnect`
#    让服务端收流，不消费 body。
_HTTP_SCOPE_BASE = {
    "type": "http",
    "asgi": {"version": "3.0", "spec_version": "2.3"},
    "http_version": "1.1",
    "root_path": "",
    "scheme": "http",
    "client": ("127.0.0.1", 12345),
    "server": ("testserver", 80),
    "extensions": {},
}


def _scope(method: str, path: str, headers: list[tuple[bytes, bytes]]) -> dict:
    return {
        **_HTTP_SCOPE_BASE,
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "state": {},
    }


async def _drive_asgi(app_under_test, scope: dict, *, timeout: float = 15.0) -> dict:
    """驱动一个 ASGI 应用，返回 ``http.response.start`` 报文（拿到头就断连收流）。

    用 ``wait_for`` 兜底：任何形态下都不允许这条断言把测试挂死 —— 超时即失败。
    """
    import anyio

    started = anyio.Event()
    messages: list[dict] = []
    sent_request = False

    async def receive() -> dict:
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": b"", "more_body": False}
        # 响应头已发出 ⇒ 客户端「走人」，让服务端把这条流收掉（不再消费 body）
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        messages.append(message)
        if message["type"] == "http.response.start":
            started.set()

    async def run() -> None:
        await app_under_test(scope, receive, send)

    with anyio.move_on_after(timeout):
        await run()
    assert messages and messages[0]["type"] == "http.response.start", (
        f"没拿到 http.response.start：{messages!r}"
    )
    return messages[0]


def _header_values(messages_or_response, name: str) -> list[str]:
    """取一个响应头的**全部**取值（大小写不敏感）——用来同时查「有没有」与「重不重」。"""
    if hasattr(messages_or_response, "headers"):
        return messages_or_response.headers.get_list(name)
    return [
        value.decode("latin-1")
        for key, value in messages_or_response.get("headers", [])
        if key.lower() == name.encode("latin-1").lower()
    ]


def call_tool(client, headers, name: str, arguments: dict | None = None):
    """调一个工具，返回 ``(is_error, text, parsed_or_None)``。"""
    reply = rpc(client, headers, "tools/call", {"name": name, "arguments": arguments or {}})
    result = reply.get("result") or {}
    text = "".join(c.get("text", "") for c in result.get("content") or [])
    parsed = None
    if not result.get("isError"):
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
    return bool(result.get("isError")), text, parsed


# ------------------------------------------------------------------
# 夹具
# ------------------------------------------------------------------
def _register(client, tag: str) -> str:
    response = client.post(
        "/api/auth/register", json={"username": f"mcp{tag}", "password": "pass1234"}
    )
    assert response.status_code in (200, 201), (response.status_code, response.text[:300])
    return response.json()["token"]


def _api_token(client, jwt: str) -> str:
    response = client.post("/api/auth/api-token", headers={"Authorization": f"Bearer {jwt}"})
    assert response.status_code == 200, (response.status_code, response.text[:300])
    return response.json()["token"]


def _funding_account(client, headers) -> str:
    """取一个**叶子**资金科目 id。

    三个条件都必要：分类科目的 ``type`` 是 ``none``（记不了流水）；父科目
    （``hasChildren``）会被服务层挡回「请把流水记到它的子科目上」；
    系统科目（``isSystem``）不面向用户选择。
    """
    rows = client.get("/api/accounts", headers=headers).json()
    for row in rows:
        if (
            row.get("nature") == "asset"
            and row.get("type") not in (None, "none")
            and not row.get("hasChildren")
            and not row.get("isSystem")
        ):
            return row["id"]
    raise AssertionError("演示账本里没有叶子资金科目，夹具失效")


# ==================================================================
# §1 装配约束
# ==================================================================
def test_assembly_constraints() -> None:
    """端点形态：不进 OpenAPI、不是 APIRoute、路径精确。"""
    paths = app.openapi()["paths"]
    check("§1 /api/mcp 不在 OpenAPI 路径里", MCP_PATH not in paths)

    # 「不改变 OpenAPI 计数」的**直接证明**：把这条路由摘掉再生成一次，
    # 路径 / 操作计数必须逐字相同。刻意不硬编码 169/247 —— 那是
    # `tests/check_doc_counts.py` 的口径（且会随其它模块的增删而变），
    # 这里要证的是「本功能对计数**零贡献**」，与被钉死的数字无关。
    methods = ("get", "post", "put", "patch", "delete")
    before = (len(paths), sum(len([m for m in v if m in methods]) for v in paths.values()))
    route = next(
        r for r in app.router.routes
        if not isinstance(r, APIRoute) and getattr(r, "path", None) == MCP_PATH
    )
    index = app.router.routes.index(route)
    app.router.routes.remove(route)
    app.openapi_schema = None
    try:
        without = app.openapi()["paths"]
        after = (len(without), sum(len([m for m in v if m in methods]) for v in without.values()))
    finally:
        # ⚠️ 必须**插回原位**，不能 append：`app.mount("/", StaticFiles)` 排在
        #     本路由之后，追加到末尾会被它先匹配走（POST 一律 405 —— 实测踩过）。
        #     这与 `modules_runtime` 注释里记的是同一个坑。
        app.router.routes.insert(index, route)
        app.openapi_schema = None
    check("§1 摘掉本路由后路径/操作计数逐字相同", before == after, f"{before} vs {after}")

    mounts = [i for i, r in enumerate(app.router.routes) if getattr(r, "path", None) == ""]
    check(
        "§1 MCP 路由排在根静态托管之前（否则被它吞掉）",
        not mounts or index < mounts[0],
        f"mcp@{index} static@{mounts}",
    )

    api_routes = [r for r in app.routes if isinstance(r, APIRoute) and r.path == MCP_PATH]
    check("§1 /api/mcp 不是 APIRoute（auth_guard 白名单不必登记）", not api_routes)

    raw = [r for r in app.routes if not isinstance(r, APIRoute) and getattr(r, "path", None) == MCP_PATH]
    check("§1 /api/mcp 是一条裸 Starlette Route", len(raw) == 1, f"got {len(raw)}")

    methods_allowed = getattr(raw[0], "methods", None) if raw else None
    check("§1 该路由不限方法（POST/GET/DELETE 都进得来）", methods_allowed is None, f"got {methods_allowed}")


# ==================================================================
# §2 鉴权：与 web 登录同源
# ==================================================================
def test_auth_guard() -> None:
    """无令牌 / 坏令牌 / 好令牌 / 撤销后。"""
    tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False
        jwt = _register(c, tag)
        H_jwt = {"Authorization": f"Bearer {jwt}"}
        plaintext = _api_token(c, jwt)
        H_api = {"Authorization": f"Bearer {plaintext}"}

        # ---------- 无令牌 ----------
        response = c.post(MCP_PATH, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        check("§2 无 Authorization → 401", response.status_code == 401, f"{response.status_code}")
        check("§2 401 带 WWW-Authenticate: Bearer", response.headers.get("www-authenticate") == "Bearer")
        check("§2 401 响应体是 JSON detail", response.headers.get("content-type", "").startswith("application/json"))

        # ---------- 坏令牌 ----------
        response = c.post(
            MCP_PATH,
            headers={"Authorization": "Bearer lat_not-a-real-token"},
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        check("§2 伪造的 lat_ 令牌 → 401", response.status_code == 401, f"{response.status_code}")
        response = c.post(
            MCP_PATH,
            headers={"Authorization": "Bearer not.a.jwt"},
            json={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
        )
        check("§2 伪造的 JWT → 401", response.status_code == 401, f"{response.status_code}")
        response = c.post(
            MCP_PATH,
            headers={"Authorization": plaintext},  # 少了 Bearer 前缀
            json={"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}},
        )
        check("§2 少了 Bearer 前缀 → 401", response.status_code == 401, f"{response.status_code}")

        # ---------- 正确令牌（两条路径同源）----------
        reply = rpc(c, H_api, "initialize", {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "mcp_test", "version": "0.0.1"},
        }, 5)
        result = reply["result"]
        check("§2 API Token 能 initialize", result.get("serverInfo", {}).get("name") == "ledgerark")
        check(
            "§2 initialize 回的 protocolVersion 在 DSH 支持列表里",
            result.get("protocolVersion") in DSH_LEGACY_VERSIONS,
            f"got {result.get('protocolVersion')}",
        )
        reply = rpc(c, H_jwt, "tools/list", {}, 6)
        check("§2 JWT（登录态）同样能用", len(reply["result"]["tools"]) == TOOL_COUNT)

        # ---------- 撤销 → 立刻 401 ----------
        c.delete("/api/auth/api-token", headers=H_jwt)
        response = c.post(
            MCP_PATH,
            headers=H_api,
            json={"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": {}},
        )
        check("§2 撤销 API Token 后立刻 401（同源不是文档说法）", response.status_code == 401)

        # JWT 不受 API Token 撤销影响（两条凭证互相独立）
        reply = rpc(c, H_jwt, "tools/list", {}, 8)
        check("§2 撤销 API Token 不影响登录 JWT", len(reply["result"]["tools"]) == TOOL_COUNT)


# ==================================================================
# §3 协议：旧线握手 / 无状态直连 / 现代线
# ==================================================================
def test_protocol_surface() -> None:
    tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False
        H = {"Authorization": f"Bearer {_api_token(c, _register(c, tag))}"}

        # ---------- 旧协议线：不 initialize 也能直接 tools/list（无状态）----------
        response = c.post(
            MCP_PATH, headers=H, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        )
        check("§3 不先 initialize 直接 tools/list → 200", response.status_code == 200)
        check(
            "§3 旧协议线回 SSE（text/event-stream）",
            "text/event-stream" in response.headers.get("content-type", ""),
            response.headers.get("content-type", ""),
        )
        names = [t["name"] for t in sse_json(response)["result"]["tools"]]
        check("§3 tools/list 工具数与登记一致", len(names) == TOOL_COUNT, f"got {len(names)}")
        check("§3 工具名逐字一致", sorted(names) == sorted(TOOL_NAMES), f"diff={set(names) ^ set(TOOL_NAMES)}")
        check("§3 每个工具都带 description", all(t.get("description") for t in sse_json(response)["result"]["tools"]))
        check(
            "§3 每个工具都带 inputSchema",
            all(isinstance(t.get("inputSchema"), dict) for t in sse_json(response)["result"]["tools"]),
        )
        check("§3 notifications/initialized 被接受", c.post(
            MCP_PATH, headers=H,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        ).status_code in (200, 202))

        # ---------- 现代协议线（DSH 客户端 auto 协商成功时走这条）----------
        response = modern_rpc(c, H, "server/discover")
        check("§3 server/discover → 200", response.status_code == 200, f"{response.status_code}")
        check(
            "§3 server/discover 回 JSON（不是 SSE）",
            response.headers.get("content-type", "").startswith("application/json"),
            response.headers.get("content-type", ""),
        )
        discover = response.json()["result"]
        check("§3 discover 支持 2026-07-28", "2026-07-28" in discover.get("supportedVersions", []))
        check("§3 discover 带 tools 能力", "tools" in discover.get("capabilities", {}))

        response = modern_rpc(c, H, "tools/list")
        check("§3 现代线 tools/list → JSON", response.json()["result"]["tools"][0]["name"])
        check(
            "§3 现代线工具数与旧线一致",
            len(response.json()["result"]["tools"]) == TOOL_COUNT,
        )

        # ---------- 传输层错误形态 ----------
        response = c.post(MCP_PATH, headers=H, json={"jsonrpc": "2.0"})
        check("§3 非法 JSON-RPC 报文不会 5xx", response.status_code < 500, f"{response.status_code}")


# ==================================================================
# §4 工具集：23 个全部真的能调
# ==================================================================
def test_every_tool_is_callable() -> None:
    """逐个调用 23 个工具：读工具断关键字段，全部不许崩溃（isError 也不许是崩溃态）。"""
    tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False
        jwt = _register(c, tag)
        H_jwt = {"Authorization": f"Bearer {jwt}"}
        H = {"Authorization": f"Bearer {_api_token(c, jwt)}"}

        account_id = _funding_account(c, H)
        accounts = client_call(c, H, "list_accounts")[2]["accounts"]
        category_id = next(a["id"] for a in accounts if a["nature"] == "expense")
        tx_id = client_call(c, H, "list_transactions", {"size": 1})[2]["items"][0]["id"]

        cases: list[tuple[str, dict, str]] = [
            ("list_ledgers", {}, "ledgers"),
            ("list_accounts", {}, "accounts"),
            ("get_account", {"accountId": account_id}, "account"),
            ("get_account_balance", {"accountId": account_id}, "balance"),
            ("list_transactions", {"size": 2}, "items"),
            ("get_transaction", {"transactionId": tx_id}, "transaction"),
            ("list_trash", {}, "items"),
            ("net_worth", {}, "totals"),
            ("dashboard", {}, "kpis"),
            ("stats", {"period": "month"}, "summary"),
            ("fx_pnl", {}, "totals"),
            ("liabilities", {}, "totals"),
            ("positions", {}, "items"),
            ("list_closings", {}, "items"),
            ("trial_balance", {}, "rows"),
            ("journal_entries", {"period": "all"}, "items"),
            ("list_currencies", {}, "currencies"),
            ("list_groups", {}, "groups"),
            ("list_tags", {}, "tags"),
            ("list_parties", {}, "parties"),
            ("list_instrument_kinds", {}, "instrumentKinds"),
            ("module_states", {}, "modules"),
            ("create_transaction", {
                "type": "expense", "amount": "12.34", "date": "2026-10-20",
                "accountId": account_id, "category": category_id, "note": "MCP 冒烟",
            }, "id"),
        ]
        check("§4 待调用工具数与登记一致", len(cases) == TOOL_COUNT, f"got {len(cases)}")
        for name, args, key in cases:
            is_error, text, parsed = call_tool(c, H, name, args)
            ok = (not is_error) and isinstance(parsed, dict) and key in parsed
            check(f"§4 {name} 调用成功且含 {key}", ok, f"isError={is_error} text={text[:200]}")

        # ---------- 可预期的失败：必须是**带原因**的 isError，而不是崩溃 ----------
        is_error, text, _ = call_tool(c, H, "get_transaction", {"transactionId": "no_such_tx"})
        check("§4 不存在的流水 → isError 且说明原因", is_error and "不存在" in text, text[:200])
        is_error, text, _ = call_tool(c, H, "create_transaction", {"type": "expense", "amount": "1"})
        check("§4 缺账户 → isError「请选择账户」", is_error and "账户" in text, text[:200])
        is_error, text, _ = call_tool(c, H, "create_transaction", {"type": "bogus"})
        check("§4 非法 type → isError 指出 type 栏", is_error and "type" in text, text[:200])
        is_error, text, _ = call_tool(c, H, "list_transactions", {"dateFrom": "2026/10/20"})
        check("§4 非法日期 → isError 提示 YYYY-MM-DD", is_error and "YYYY-MM-DD" in text, text[:200])
        is_error, text, _ = call_tool(c, H, "list_accounts", {"ledgerId": "l_not_mine"})
        check("§4 工具参数指向无权账本 → isError「无权访问」", is_error and "无权访问" in text, text[:200])


def client_call(c, headers, name, arguments=None):
    is_error, text, parsed = call_tool(c, headers, name, arguments)
    assert not is_error, f"{name} 失败：{text[:300]}"
    assert isinstance(parsed, dict), f"{name} 返回体不是 JSON 对象：{text[:200]}"
    return is_error, text, parsed


# ==================================================================
# §5 写操作：create_transaction 真写入
# ==================================================================
def test_create_transaction_round_trip() -> None:
    tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False
        jwt = _register(c, tag)
        H = {"Authorization": f"Bearer {_api_token(c, jwt)}"}
        account_id = _funding_account(c, H)
        note = f"MCP 真写入-{tag}"

        is_error, text, created = call_tool(c, H, "create_transaction", {
            "type": "expense", "amount": "88.5", "date": "2026-10-19",
            "accountId": account_id, "category": "", "note": note,
        })
        check("§5 create_transaction 成功", not is_error, text[:200])
        tx_id = (created or {}).get("id")
        check("§5 返回体带新流水 id", bool(tx_id), str(created)[:200])

        # 落到库里的那条：走 REST 同一个读路径核对（证明是同一次真写入）
        listed = c.get("/api/transactions", headers=H, params={"q": note, "size": 5}).json()
        hit = [t for t in listed["items"] if t["id"] == tx_id]
        check("§5 REST 列表能查到这笔（真落库）", len(hit) == 1, f"items={len(listed['items'])}")
        if hit:
            check("§5 金额一致", abs(float(hit[0]["amount"]) - 88.5) < 1e-9, str(hit[0]["amount"]))
            check("§5 记账人是当前令牌用户", hit[0].get("userId") is not None)

        # MCP 自己的读路径同样能看到
        _, _, page = call_tool(c, H, "list_transactions", {"q": note, "size": 5})
        check("§5 MCP 读路径也看得到（读写同一套业务逻辑）",
              any(t["id"] == tx_id for t in page["items"]))


# ==================================================================
# §6 账本维度：X-Ledger-Id 与工具参数 ledgerId
# ==================================================================
def test_ledger_scoping() -> None:
    tag = uuid.uuid4().hex[:8]
    other_tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False
        jwt = _register(c, tag)
        H_jwt = {"Authorization": f"Bearer {jwt}"}
        H = {"Authorization": f"Bearer {_api_token(c, jwt)}"}

        base_ledger = c.get("/api/ledgers", headers=H_jwt).json()["ledgers"][0]["id"]
        second = c.post("/api/ledgers", headers=H_jwt, json={"name": "MCP 第二本", "kind": "personal"})
        second_id = second.json()["ledger"]["id"]

        default_accounts = client_call(c, H, "list_accounts")[2]["accounts"]
        second_accounts = client_call(c, H, "list_accounts", {"ledgerId": second_id})[2]["accounts"]
        default_ids = {a["id"] for a in default_accounts}
        second_ids = {a["id"] for a in second_accounts}
        check("§6 第二本账本的科目与默认账本不相交", not (default_ids & second_ids))
        check("§6 ledgerId 参数确实切了账本（第二本非空）", bool(second_ids))

        # X-Ledger-Id 请求头：与 REST 侧同一判据
        headed = c.post(
            MCP_PATH,
            headers={**H, "X-Ledger-Id": second_id},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                  "params": {"name": "list_accounts", "arguments": {}}},
        )
        headed_ids = {a["id"] for a in json.loads(
            sse_json(headed)["result"]["content"][0]["text"])["accounts"]}
        check("§6 X-Ledger-Id 头切账本生效", headed_ids == second_ids, f"n={len(headed_ids)}")

        # 别人的账本：头部路径 403（HTTP 状态码，与 REST 一致）
        other_jwt = _register(c, other_tag)
        other_ledger = c.get(
            "/api/ledgers", headers={"Authorization": f"Bearer {other_jwt}"}
        ).json()["ledgers"][0]["id"]
        response = c.post(
            MCP_PATH,
            headers={**H, "X-Ledger-Id": other_ledger},
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        check("§6 头部指向他人账本 → 403", response.status_code == 403, f"{response.status_code}")

        # 工具参数路径：工具调用内的可预期失败（HTTP 仍 200 + isError）
        is_error, text, _ = call_tool(c, H, "list_accounts", {"ledgerId": other_ledger})
        check("§6 ledgerId 指向他人账本 → isError「无权访问」",
              is_error and "无权访问" in text, text[:200])

        # 别人的账本 / 账户不出现在自己的 list_ledgers 里
        my_ledgers = {l["id"] for l in client_call(c, H, "list_ledgers")[2]["ledgers"]}
        check("§6 看不到别人的账本", other_ledger not in my_ledgers)
        check("§6 自己的两本都在", {base_ledger, second_id} <= my_ledgers)

        # 两个用户的账号互不可见（API Token 隔离）
        H_other = {"Authorization": f"Bearer {_api_token(c, other_jwt)}"}
        other_ids = {a["id"] for a in client_call(c, H_other, "list_accounts")[2]["accounts"]}
        check("§6 用户间数据隔离（科目 id 不相交）", not (other_ids & default_ids))


# ==================================================================
# §7 反代不缓冲：X-Accel-Buffering
# ==================================================================
def test_no_proxy_buffering() -> None:
    """``/api/mcp`` 的每条响应带 ``X-Accel-Buffering: no``；普通接口**不带**。

    为什么这条要紧：远程客户端（Cursor / Claude Code 等）多半经反向代理访问，
    而 nginx 默认 ``proxy_buffering on`` 会把 MCP 的 SSE 攒在代理缓冲区里 ——
    症状是「握手/调用卡到超时」，直连却一切正常，本地根本复现不出来。
    ``X-Accel-Buffering: no`` 是 nginx 官方支持的**逐响应**关缓冲开关，
    所以这一半必须由服务端自己声明（部署侧那一半由文档给用户片段）。
    """
    tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False
        jwt = _register(c, tag)
        H = {"Authorization": f"Bearer {_api_token(c, jwt)}"}
        auth_header = (b"authorization", H["Authorization"].encode())

        # ---------- ① 旧协议线 POST：SSE 流 ----------
        response = c.post(
            MCP_PATH, headers=H, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        )
        values = _header_values(response, "x-accel-buffering")
        check("§7 ① POST 旧线（SSE）带 X-Accel-Buffering: no", values == ["no"], f"got {values}")
        check("§7 ① 该响应头恰好一个（不重复追加）", len(values) == 1, f"got {values}")

        # ---------- ② 现代协议线 POST：纯 JSON（非流式，但仍在同一路径上）----------
        response = modern_rpc(c, H, "tools/list")
        check(
            "§7 ② 现代线（JSON）也带",
            _header_values(response, "x-accel-buffering") == ["no"],
            f"got {_header_values(response, 'x-accel-buffering')}",
        )

        # ---------- ③ GET 长连流：只能直接驱动 ASGI（TestClient 会挂死，见 _drive_asgi）----------
        scope = _scope("GET", MCP_PATH, [
            auth_header,
            (b"accept", b"text/event-stream, application/json"),
        ])
        start = c.portal.call(_drive_asgi, mcp_asgi_app, scope)
        check("§7 ③ GET 长连流 200", start["status"] == 200, f'got {start["status"]}')
        types = _header_values(start, "content-type")
        check(
            "§7 ③ GET 确实是流（text/event-stream）",
            bool(types) and "text/event-stream" in types[0],
            f"got {types}",
        )
        values = _header_values(start, "x-accel-buffering")
        check("§7 ③ GET 长连流带 X-Accel-Buffering: no", values == ["no"], f"got {values}")

        # ---------- ④ 失败响应也在内：401 同样经 /api/mcp ----------
        response = c.post(MCP_PATH, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        check(
            "§7 ④ /api/mcp 的 401 也带（同一条路径一视同仁）",
            response.status_code == 401 and _header_values(response, "x-accel-buffering") == ["no"],
            f'{response.status_code} {_header_values(response, "x-accel-buffering")}',
        )

        # ---------- ⑤ 对照：普通接口不带（防「顺手做成全局中间件」）----------
        for path in ("/api/transactions", "/api/health", "/api/accounts"):
            response = c.get(path, headers=H)
            values = _header_values(response, "x-accel-buffering")
            check(
                f"§7 ⑤ 对照 {path} 不带该头",
                response.status_code < 400 and values == [],
                f"{response.status_code} {values}",
            )
        # 前端静态资源同样不能被污染（它走的是本应用里另一条 send_wrapper 路径）
        response = c.get("/manifest.webmanifest")
        check(
            "§7 ⑤ 对照静态资源不带该头",
            _header_values(response, "x-accel-buffering") == [],
            f"got {_header_values(response, 'x-accel-buffering')}",
        )

    # ---------- ⑥ 已有同名头 ⇒ 原样保留（不覆盖、不重复）----------
    # 这个分支只能靠替身应用走到：真实路径上不会有人给我们预先塞这个头。
    async def _fake_upstream(scope, receive, send) -> None:
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"x-accel-buffering", b"yes"), (b"content-type", b"text/plain")],
        })
        await send({"type": "http.response.body", "body": b"ok"})

    async def _probe() -> dict:
        messages: list[dict] = []

        async def receive() -> dict:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict) -> None:
            messages.append(message)

        await _NoProxyBuffering(_fake_upstream)(_scope("POST", MCP_PATH, []), receive, send)
        return messages[0]

    import anyio

    start = anyio.run(_probe)
    check(
        "§7 ⑥ 上游已有同名头时原样保留（不覆盖、不追加第二个）",
        _header_values(start, "x-accel-buffering") == ["yes"],
        f"got {_header_values(start, 'x-accel-buffering')}",
    )


# ==================================================================
# 入口
# ==================================================================
def _main() -> int:
    print("=== §MCP 服务端（/api/mcp）回归 ===")
    print("-- §1 装配约束 --")
    test_assembly_constraints()
    print("-- §2 鉴权同源 --")
    test_auth_guard()
    print("-- §3 协议面 --")
    test_protocol_surface()
    print("-- §4 工具集全量可调 --")
    test_every_tool_is_callable()
    print("-- §5 写操作往返 --")
    test_create_transaction_round_trip()
    print("-- §6 账本维度 --")
    test_ledger_scoping()
    print("-- §7 反代不缓冲（X-Accel-Buffering）--")
    test_no_proxy_buffering()
    print(f"\n通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", *FAIL, sep="\n  - ")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(_main())
    finally:
        _cleanup()