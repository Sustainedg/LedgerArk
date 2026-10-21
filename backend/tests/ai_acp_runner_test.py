# AI生成
"""**ACP over WebSocket 驱动**的确定性单测（对应 ``app/modules/ai_assistant/services/acp.py``）。

它守的是什么
------------
这个模块是 LedgerArk 与远端 DeepSeek Harness 之间**唯一**的协议翻译层。它出错的方式
几乎全是**静默的**，用户看到的只是「AI 不回话 / 少了一段 / 转圈到超时」：

  · 事件映射错一个 ``sessionUpdate`` 名 ⇒ 那一类内容**整段消失**，没有任何报错；
  · ``tool_call`` 的 ``toolCallId`` 没和 ``tool_call_update`` 对上 ⇒ 工具结果显示成「工具」；
  · agent 反向发来的 ``session/request_permission`` 没被应答 ⇒ **静默挂死**
    （没有 error、没有超时、就是没有下文，见模块 docstring 踩坑 ③）；
  · ``session/resume`` 失败没兜回 ``session/new`` ⇒ Agent 变空白，表现为「它怎么把
    刚说的话忘了」，日志里一切正常。

这些都没法靠「对着真服务手工点一遍」长期守住 —— 真服务在本机**没有 LLM 凭据**，
跑 prompt 只能在错误路径上验一次。所以本测试把协议**帧**搬进内存来回放。

怎么做到「不碰网络」
--------------------
``acp._connect`` 是模块里**唯一**碰网络的地方。测试把它换成假的 async context manager，
yield 出一个只有 ``send(obj)`` / ``recv() -> dict`` / ``close()`` 的对象（与 ``_Connection``
同形状）。脚本用**真实形状**的 ACP 帧驱动，并按方法名**反应式**回放响应 ——
这样即便客户端请求的 id 变了，脚本也不用跟着改。

帧的来源（协议真相源，不是照抄实现者注释）
------------------------------------------
``/opt/dsh/lib/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/dsh-acp/``：
  · ``lib/index.js`` —— ``sessionUpdate`` 的**实际构造点**（只有 5 种：
    ``agent_thought_chunk`` / ``agent_message_chunk`` / ``tool_call`` / ``tool_call_update`` /
    ``usage_update``，外加 ``config_option_update``）；
  · 权限请求的**实际选项**（``kind: "allow_once"`` / ``"reject_once"``，``optionId``
    形如 ``allow-once`` / ``reject-once``）；
  · ``@agentclientprotocol/sdk/dist/schema/zod.gen.js`` —— 哪些字段**必填**
    （``session/new`` 的 ``mcpServers`` 必填；``session/resume`` 的**可选**）。

下面 ``_REAL_*`` 常量是 2026-10-21 用裸 WebSocket 对着 ``ws://127.0.0.1:3079/acp``
**原样抄回**的线上帧 —— 用来钉住「实现里的假设与真服务一致」，而不是与文档一致。

跑法：``cd backend && python3 tests/ai_acp_runner_test.py``（不起服务、不碰数据库），
或直接 ``pytest tests/ai_acp_runner_test.py``（``pytest`` 默认同时收集 ``*_test.py``）。
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import pathlib
import sys
import urllib.parse
from types import SimpleNamespace

BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# ==================================================================
# 🚨 **必须在 import 任何 app.* 之前**把库指到临时处（见 tests/_tmpdb.py 的长注释）。
# 本测试不连数据库，但导入链会带出 app.core.config / app.db.engine —— 它们是
# import 时的模块级单例；以真实配置载入后，本进程里其它测试脚本就会把夹具写进
# 用户的真实 data/ledger.db，而且全程不报错。
# ==================================================================
from _tmpdb import ensure_temp_db_env  # noqa: E402

ensure_temp_db_env()

from app.modules.ai_assistant.services import acp  # noqa: E402
from app.modules.ai_assistant.services import frameworks as F  # noqa: E402

# ------------------------------------------------------------------
# 两条测试纪律（都是「踩过才加上」的）
# ------------------------------------------------------------------
#: 任何真实建连的**现场证据**（空列表 = 本文件从头到尾没碰过网络）
_NET_TRIPWIRE: list = []


def _forbid_network(*args, **kwargs):
    """把 ``websockets.connect`` 换成响雷。

    ``acp._connect`` 是模块里唯一调用点，而本测试**必须**替换它。漏替换的表现
    曾经是：测试「假绿」—— 真的去连了 ``ws://dsh-host:3079/acp``，连不上报
    OSError，恰好也变成一条 error 事件，断言就过了。这种情况下「不碰网络」
    这条纪律形同虚设。换成掷雷之后，同样的疏忽会当场炸。
    """
    _NET_TRIPWIRE.append((args, kwargs))
    raise AssertionError("本测试不许碰网络：acp._connect 必须被替换为假传输")


if acp.websockets is not None:
    acp.websockets.connect = _forbid_network

# 错误路径的 ``log.warning(exc_info=True)`` 会把 traceback 打到 stderr（**预期行为**），
# 但会淹没测试输出；这里只关掉本模块自己的 logger，不碰根 logger。
logging.getLogger("ledger.ai.acp").addHandler(logging.NullHandler())
logging.getLogger("ledger.ai.acp").propagate = False

# ------------------------------------------------------------------
# 线上实测抄回的帧（真服务 ws://127.0.0.1:3079/acp）
# ------------------------------------------------------------------
#: initialize 的响应（protocolVersion 是**整数** 1）
REAL_INIT_RESULT = {
    "protocolVersion": 1,
    "agentInfo": {"name": "deepseek-harness-acp", "version": "0.0.1"},
    "agentCapabilities": {
        "mcpCapabilities": {"http": True},
        "promptCapabilities": {"image": False, "audio": False, "embeddedContext": False},
        "sessionCapabilities": {"close": {}, "list": {}, "resume": {}},
    },
    "authMethods": [],
}

#: session/new 的响应（``currentValue`` 是形如 ["provider","model"] 的 **JSON 字符串**）
REAL_NEW_SESSION_RESULT = {
    "sessionId": "db30a323-9b66-4a21-8528-c65841db6801",
    "configOptions": [
        {"id": "model", "name": "Model", "category": "model", "type": "select",
         "currentValue": '["deepseek-official","deepseek-v4-flash"]',
         "options": [{"group": "deepseek-official", "name": "DeepSeek",
                      "options": [{"value": '["deepseek-official","deepseek-v4-flash"]',
                                   "name": "deepseek-v4-flash"}]}]},
        {"id": "reasoning_effort", "name": "Reasoning effort", "category": "thought_level",
         "type": "select", "currentValue": "high",
         "options": [{"value": "off", "name": "Off"}, {"value": "high", "name": "High"}]},
    ],
}

#: session/resume 的响应 —— ⚠️ **没有 sessionId 字段**（只有 configOptions）。
#: 所以恢复成功后用的 id 必须是**存下来的那个**，不能从响应里读。
REAL_RESUME_RESULT = {"configOptions": REAL_NEW_SESSION_RESULT["configOptions"]}

#: 本机无 LLM 凭据时 session/prompt 的真实错误帧
REAL_PROMPT_NO_CREDS_ERROR = {
    "code": -32603,
    "message": 'Internal error: turn failed: llm-deepseek: no API key for provider '
               'route "deepseek-official"; store DEEPSEEK_API_KEY through the credentials '
               "service (the web Models page writes it), or export DEEPSEEK_API_KEY in the "
               "launching environment",
}

#: 真服务对 session/new 省略 mcpServers 的报错（zod: requiredDefaultOnError）
REAL_MCPSERVERS_MISSING_ERROR = {
    "code": -32602, "message": "Invalid params",
    "data": {"_errors": [], "mcpServers": {"_errors": ["Required value is missing"]}},
}

#: 真服务对 protocolVersion 写字符串的报错
REAL_PROTOCOL_VERSION_STRING_ERROR = {
    "code": -32602, "message": "Invalid params",
    "data": {"_errors": [], "protocolVersion": {
        "_errors": ["Invalid input: expected number, received string"]}},
}

#: 真服务对不可恢复会话的报错（acp.py 必须据此退化成 session/new）
REAL_NOT_RESUMABLE_ERROR = {
    "code": -32602,
    "message": "Invalid params: session is not resumable: "
               "00000000-0000-4000-8000-000000000000",
}

# ------------------------------------------------------------------
# 假传输：与 acp._Connection 同形状，且**脚本用完即超时**（不真等）
# ------------------------------------------------------------------
CONF = {
    "url": "ws://dsh-host:3079/acp?token=t",
    "token": "t",
    "cwd": str(BACKEND.parent),
    "timeout": 600.0,
    "approval": "allow",
}

_CFG = {
    "acp_url": "ws://dsh-host:3079/acp",
    "acp_token": "",
    "acp_cwd": str(BACKEND.parent),
    "acp_timeout": 600,
    "acp_approval": "allow",
    "system_prompt": "你是 LedgerArk 财务助手的 AI 管家。",
}


class FakeConn:
    """替身传输：记录发出去的帧，按脚本吐出收到的帧。"""

    def __init__(self, frames=(), on_send=None):
        self._frames = list(frames)
        self.sent: list[dict] = []
        self.closed = False
        self.on_send = on_send

    async def send(self, obj: dict) -> None:
        self.sent.append(obj)
        if self.on_send is not None:
            self._frames.extend(self.on_send(obj) or ())

    async def recv(self) -> dict:
        if not self._frames:
            # 脚本播完 = 对端不说话。用 TimeoutError **精确**模拟「静默挂死」，
            # 同时保证测试不会真的等 600 秒。
            raise asyncio.TimeoutError("scripted transport exhausted")
        item = self._frames.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    async def close(self) -> None:
        self.closed = True

    # —— 断言辅助 ——
    def methods(self) -> list[str]:
        return [m.get("method") for m in self.sent if "method" in m]

    def replies(self) -> list[dict]:
        """反向应答（有 id、无 method）。"""
        return [m for m in self.sent if "method" not in m]


#: 响应帧的 id 占位符 —— 回放时由 ``_reactive`` 换成**该请求真正的 id**。
#: 这样测试不必去数 ``_new_id()`` 的顺序（数错了就是「脚本播完 ⇒ 超时」这种
#: 看不懂的假故障）。
AUTO = "__auto_rid__"


def _resp(rid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _err_frame(rid, code: int, message: str, data: dict | None = None) -> dict:
    error: dict = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": error}


def _note(update: dict, sid: str = "s-1") -> dict:
    return {"jsonrpc": "2.0", "method": "session/update",
            "params": {"sessionId": sid, "update": update}}


def _msg(text: str, sid: str = "s-1") -> dict:
    return _note({"sessionUpdate": "agent_message_chunk",
                  "messageId": "m1", "content": {"type": "text", "text": text}}, sid)


def _thought(text: str, sid: str = "s-1") -> dict:
    return _note({"sessionUpdate": "agent_thought_chunk",
                  "messageId": "m1", "content": {"type": "text", "text": text}}, sid)


def _tool_call(call_id: str, title: str, raw_input=None, sid: str = "s-1") -> dict:
    update = {"sessionUpdate": "tool_call", "toolCallId": call_id, "title": title,
              "kind": "other", "status": "in_progress"}
    if raw_input is not None:
        update["rawInput"] = raw_input
    return _note(update, sid)


def _tool_update(call_id: str, status: str, content=None, sid: str = "s-1") -> dict:
    # 真服务的形状：content 是 [{type:"content", content:{type:"text"|"image",…}}]
    return _note({"sessionUpdate": "tool_call_update", "toolCallId": call_id,
                  "status": status, "content": list(content or [])}, sid)


def _permission(rid: int, options=None, sid: str = "s-1", call_id: str = "call-1") -> dict:
    """真服务（index.js:1169）发的权限请求：allow-once / reject-once。"""
    if options is None:
        options = [{"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
                   {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}]
    return {"jsonrpc": "2.0", "id": rid, "method": "session/request_permission",
            "params": {"sessionId": sid, "toolCall": {"toolCallId": call_id},
                       "options": options}}


def _reactive(script: dict):
    """按**客户端请求的方法名**回放预置帧（id 变了也不用改脚本）。"""
    def on_send(obj: dict):
        out = []
        for frame in script.get(obj.get("method"), ()):
            if isinstance(frame, dict) and frame.get("id") == AUTO:
                frame = dict(frame, id=obj.get("id"))
            out.append(frame)
        return out
    return on_send


def _session(script=None, *, stored=None, approval="allow", timeout=600.0,
             frames=()):
    conf = dict(CONF)
    conf["approval"] = approval
    conf["timeout"] = timeout
    conn = FakeConn(list(frames), on_send=_reactive(script or {}))
    sess = acp._AcpSession(conn, conf)
    if stored is not None:
        sess._session_id = stored
    return sess, conn


async def _drain(agen) -> list[dict]:
    return [ev async for ev in agen]


def _run(coro):
    return asyncio.run(coro)


# ==================================================================
# 一、协议步骤：initialize / session/new / session/resume
# ==================================================================
def test_initialize_发整数协议版本_并解析真实响应():
    sess, conn = _session({"initialize": [_resp(AUTO, REAL_INIT_RESULT)]})
    info = _run(sess.initialize())

    sent = conn.sent[0]
    assert sent["method"] == "initialize", sent
    assert sent["params"]["protocolVersion"] == 1, sent
    # 必须是**整数**：真服务对 "1.0" 回 Invalid params（见 REAL_PROTOCOL_VERSION_STRING_ERROR）
    assert isinstance(sent["params"]["protocolVersion"], int), sent
    assert not isinstance(sent["params"]["protocolVersion"], bool), sent
    assert sent["params"]["clientInfo"]["name"] == "LedgerArk", sent
    assert info["agentInfo"]["name"] == "deepseek-harness-acp", info
    assert info["protocolVersion"] == 1, info


def test_initialize_收到错误帧时抛_AcpError_并带_code():
    sess, _ = _session({"initialize": [
        _err_frame(AUTO, 32602, "Invalid params", REAL_PROTOCOL_VERSION_STRING_ERROR["data"])]})
    try:
        _run(sess.initialize())
    except acp._AcpError as exc:
        assert exc.code == 32602, exc.code
        assert "Invalid params" in str(exc), exc
        return
    raise AssertionError("initialize 收到 error 帧必须抛 _AcpError，不能静默返回空")


def test_session_new_带_mcpServers_空数组_并能解析_sessionId():
    sess, conn = _session({"session/new": [_resp(AUTO, REAL_NEW_SESSION_RESULT)]})
    sid, resumed = _run(sess.open_session(None))

    assert sid == REAL_NEW_SESSION_RESULT["sessionId"], sid
    assert resumed is False, resumed
    req = conn.sent[0]
    assert req["method"] == "session/new", req
    # mcpServers 必填（真服务省略会回 Required value is missing）
    assert req["params"]["mcpServers"] == [], req
    assert req["params"]["cwd"] == CONF["cwd"], req
    assert sess.session_result == REAL_NEW_SESSION_RESULT, sess.session_result


def test_session_new_没返回_sessionId_时明确报错():
    sess, _ = _session({"session/new": [_resp(AUTO, {"configOptions": []})]})
    try:
        _run(sess.open_session(None))
    except acp._AcpError as exc:
        assert "sessionId" in str(exc), exc
        return
    raise AssertionError("session/new 没给 sessionId 必须报错，否则后面 prompt 会发到 None 上")


def test_session_resume_成功_用存下来的_id_而不是响应里的():
    sess, conn = _session({"session/resume": [_resp(AUTO, REAL_RESUME_RESULT)]})
    sid, resumed = _run(sess.open_session("s-old"))

    req = conn.sent[0]
    assert req["method"] == "session/resume", req
    assert req["params"]["sessionId"] == "s-old", req
    assert req["params"]["mcpServers"] == [], req
    assert req["params"]["cwd"] == CONF["cwd"], req
    # 真服务的 resume 响应**不含 sessionId**（REAL_RESUME_RESULT 就是证据）
    assert "sessionId" not in (REAL_RESUME_RESULT or {}), REAL_RESUME_RESULT
    assert (sid, resumed) == ("s-old", True), (sid, resumed)
    assert sess.session_result == REAL_RESUME_RESULT, sess.session_result


def test_session_resume_失败_退化成_session_new_而不是把这一轮打死():
    sess, conn = _session({
        "session/resume": [_err_frame(AUTO, 32602, REAL_NOT_RESUMABLE_ERROR["message"])],
        "session/new": [_resp(AUTO, {"sessionId": "s-fresh", "configOptions": []})],
    })
    sid, resumed = _run(sess.open_session("00000000-0000-4000-8000-000000000000"))

    assert conn.methods() == ["session/resume", "session/new"], conn.methods()
    assert (sid, resumed) == ("s-fresh", False), (sid, resumed)


def test_会话建立期间到达的权限请求_就地应答_不把请求吊死():
    # 真服务在 session/new 期间也可能发反向请求（approval/request 时机由 agent 决定）。
    sess, conn = _session({
        "session/new": [_permission(700), _resp(AUTO, {"sessionId": "s-1"})],
    })
    sid, _ = _run(sess.open_session(None))

    assert sid == "s-1", sid
    replies = conn.replies()
    assert len(replies) == 1, replies
    assert replies[0]["id"] == 700, replies
    assert replies[0]["result"]["outcome"] == {"outcome": "selected",
                                               "optionId": "allow-once"}, replies


# ==================================================================
# 二、通知 → SSE 事件映射（真服务的 5 种 sessionUpdate）
# ==================================================================
def test_agent_message_chunk_映射成_content_delta():
    sess, _ = _session()
    evs = sess._map_notification(_msg("你好"))
    assert evs == [{"type": "content_delta", "content": "你好"}], evs


def test_agent_thought_chunk_映射成_thinking():
    sess, _ = _session()
    evs = sess._map_notification(_thought("让我想想"))
    assert evs == [{"type": "thinking", "text": "让我想想"}], evs


def test_空文本块的_chunk_不产出空事件():
    sess, _ = _session()
    assert sess._map_notification(_msg("")) == [], "空增量不该产出空 content_delta"
    assert sess._map_notification(_thought("")) == [], "空思考不该产出空 thinking"


def test_content_为块数组时拼接_不丢内容():
    sess, _ = _session()
    evs = sess._map_notification(_note({
        "sessionUpdate": "agent_message_chunk",
        "content": [{"type": "text", "text": "结"}, {"type": "text", "text": "果"}],
    }))
    assert evs == [{"type": "content_delta", "content": "结果"}], evs


def test_tool_call_映射成_tool_start_并把_toolCallId_记进映射表():
    sess, _ = _session()
    evs = sess._map_notification(_tool_call("call-1", "read_file", {"path": "/a"}))
    assert evs == [{"type": "tool_start", "name": "read_file",
                    "arguments": {"path": "/a"}}], evs
    assert sess._tool_names["call-1"] == "read_file", sess._tool_names


def test_tool_call_的_rawInput_非字典时_降级成空字典_仍产出事件():
    sess, _ = _session()
    evs = sess._map_notification(_tool_call("call-1", "shell", "ls -la"))
    assert len(evs) == 1 and evs[0]["type"] == "tool_start", evs
    assert evs[0]["arguments"] == {}, evs


def test_tool_call_update_用真实形状的嵌套_content_且_success_为真():
    sess, _ = _session()
    sess._map_notification(_tool_call("call-1", "read_file"))
    evs = sess._map_notification(_tool_update("call-1", "completed", [
        {"type": "content", "content": {"type": "text", "text": "文件共 3 行"}}]))

    assert len(evs) == 1 and evs[0]["type"] == "tool_result", evs
    res = evs[0]["result"]
    assert evs[0]["name"] == "read_file", evs
    assert res["success"] is True, res
    assert res["summary"] == "文件共 3 行", res
    assert res["data"] == "文件共 3 行", res


def test_tool_call_update_status_failed_时_success_为假():
    sess, _ = _session()
    sess._map_notification(_tool_call("call-2", "write_file"))
    evs = sess._map_notification(_tool_update("call-2", "failed", [
        {"type": "content", "content": {"type": "text", "text": "permission denied"}}]))
    assert evs[0]["result"]["success"] is False, evs


def test_tool_call_update_没有_content_时_用_status_兜底_不丢事件():
    sess, _ = _session()
    sess._map_notification(_tool_call("call-3", "grep"))
    evs = sess._map_notification(_tool_update("call-3", "failed", []))
    assert evs[0]["result"]["success"] is False, evs
    assert evs[0]["result"]["summary"] == "failed", evs


def test_tool_call_update_缺少前置_tool_call_时_名字降级但不丢事件():
    sess, _ = _session()
    evs = sess._map_notification(_tool_update("unknown-call", "completed", [
        {"type": "content", "content": {"type": "text", "text": "ok"}}]))
    assert evs[0]["name"] == "工具", evs
    assert evs[0]["result"]["summary"] == "ok", evs


def test_图片结果不丢_也不吐_base64():
    sess, _ = _session()
    sess._map_notification(_tool_call("call-4", "screenshot"))
    evs = sess._map_notification(_tool_update("call-4", "completed", [
        {"type": "content", "content": {"type": "image",
                                        "data": "iVBORw0KGgo" * 200, "mimeType": "image/png"}}]))
    summary = evs[0]["result"]["summary"]
    assert "图片" in summary, summary
    assert "iVBORw0KGgo" not in summary, "不得把图片 base64 塞进给用户看的摘要"


def test_不认识的_sessionUpdate_被忽略_但不报错():
    sess, _ = _session()
    for kind in ("usage_update", "config_option_update", "plan", "some_future_update"):
        assert sess._map_notification(_note({"sessionUpdate": kind})) == [], kind


def test_非_session_update_的通知被忽略():
    sess, _ = _session()
    assert sess._map_notification({"jsonrpc": "2.0", "method": "$/progress",
                                   "params": {}}) == []


def test_别的会话的更新被丢弃():
    sess, _ = _session(stored="s-1")
    assert sess._map_notification(_msg("不该显示", sid="s-other")) == []
    assert sess._map_notification(_msg("该显示", sid="s-1")) != []


# ==================================================================
# 三、内容块压缩（_content_text）：边界不静默丢
# ==================================================================
def test_content_text_覆盖真服务会发出的块类型():
    assert acp._content_text({"type": "text", "text": "abc"}) == "abc"
    assert acp._content_text(None) == ""
    assert acp._content_text("裸字符串") == "裸字符串"
    assert acp._content_text([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]) == "ab"
    # ToolCallContent 的包装层（真服务 tool_call_update 就是这个形状）
    assert acp._content_text({"type": "content",
                              "content": {"type": "text", "text": "内层"}}) == "内层"


def test_content_text_对非文本块给可读占位_而不是返回空():
    assert "文件变更" in acp._content_text({"type": "diff", "path": "a.py"}), "diff 不该静默丢"
    assert acp._content_text({"type": "resource_link", "name": "账单.csv"}) == "[账单.csv]"
    assert acp._content_text({"type": "image", "data": "x"}) == "（图片）"
    assert acp._content_text({"type": "audio"}) == "（音频）"
    unknown = acp._content_text({"type": "weird", "k": "v"})
    assert "weird" in unknown, unknown


# ==================================================================
# 四、权限应答（不答 = 静默挂死）
# ==================================================================
def test_权限请求_allow_选_allow_once():
    sess, conn = _session(approval="allow")
    _run(sess._answer_request(_permission(11)))
    reply = conn.replies()[0]
    assert reply["id"] == 11, reply
    assert reply["result"] == {"outcome": {"outcome": "selected",
                                           "optionId": "allow-once"}}, reply


def test_权限请求_reject_选_reject_once():
    sess, conn = _session(approval="reject")
    _run(sess._answer_request(_permission(12)))
    reply = conn.replies()[0]
    assert reply["result"] == {"outcome": {"outcome": "selected",
                                           "optionId": "reject-once"}}, reply


def test_权限请求_选项为空时_回_cancelled_而不是不回():
    sess, conn = _session(approval="allow")
    _run(sess._answer_request(_permission(13, options=[])))
    reply = conn.replies()[0]
    assert reply["result"] == {"outcome": {"outcome": "cancelled"}}, reply


def test_权限请求_选项缺_kind_时_按位置兜底():
    sess, conn = _session(approval="reject")
    _run(sess._answer_request(_permission(14, options=[
        {"optionId": "x"}, {"optionId": "y"}])))
    assert conn.replies()[0]["result"]["outcome"]["optionId"] == "y", conn.replies()


def test_未知客户端方法回_32601_不允许沉默():
    sess, conn = _session()
    _run(sess._answer_request({"jsonrpc": "2.0", "id": 99,
                               "method": "fs/read_text_file", "params": {}}))
    reply = conn.replies()[0]
    assert reply["id"] == 99, reply
    assert reply["error"]["code"] == -32601, reply
    assert "fs/read_text_file" in reply["error"]["message"], reply


# ==================================================================
# 五、prompt：事件流、error、stopReason
# ==================================================================
def test_prompt_事件按到达顺序流出_并以响应收尾():
    sess, _ = _session({
        "session/prompt": [
            _thought("想一下"),
            _msg("你好"),
            _tool_call("c1", "read_file"),
            _tool_update("c1", "completed", [{"type": "content",
                                              "content": {"type": "text", "text": "ok"}}]),
            _resp(AUTO, {"stopReason": "end_turn"}),
        ]}, stored="s-1")
    evs = _run(_drain(sess.prompt("问题")))

    assert [e["type"] for e in evs] == [
        "thinking", "content_delta", "tool_start", "tool_result"], evs
    assert evs[1]["content"] == "你好", evs


def test_prompt_请求带_sessionId_与文本块():
    sess, conn = _session({"session/prompt": [_resp(AUTO, {"stopReason": "end_turn"})]},
                          stored="s-1")
    _run(_drain(sess.prompt("这笔账对吗？")))
    req = conn.sent[0]
    assert req["method"] == "session/prompt", req
    assert req["params"]["sessionId"] == "s-1", req
    assert req["params"]["prompt"] == [{"type": "text", "text": "这笔账对吗？"}], req


def test_prompt_收到_error_帧时抛_AcpError_带上真服务的原话():
    sess, _ = _session({"session/prompt": [
        _err_frame(AUTO, REAL_PROMPT_NO_CREDS_ERROR["code"],
                   REAL_PROMPT_NO_CREDS_ERROR["message"],
                   REAL_PROMPT_NO_CREDS_ERROR.get("data"))]}, stored="s-1")
    try:
        _run(_drain(sess.prompt("问题")))
    except acp._AcpError as exc:
        assert exc.code == -32603, exc.code
        assert "no API key for provider route" in str(exc), exc
        return
    raise AssertionError("prompt 的 error 帧必须冒泡成 _AcpError（由 stream 翻成 error 事件）")


def test_prompt_stopReason_不是_end_turn_时产出_status():
    for stop, expected in (("max_tokens", "stop_max_tokens"),
                           ("cancelled", "stop_cancelled"),
                           ("refusal", "stop_refusal")):
        sess, _ = _session({"session/prompt": [_resp(AUTO, {"stopReason": stop})]},
                           stored="s-1")
        evs = _run(_drain(sess.prompt("问题")))
        assert [e.get("phase") for e in evs] == [expected], (stop, evs)


def test_prompt_stopReason_是_end_turn_或缺席时不产出噪声_status():
    for result in ({"stopReason": "end_turn"}, {}):
        sess, _ = _session({"session/prompt": [_resp(AUTO, result)]}, stored="s-1")
        assert _run(_drain(sess.prompt("问题"))) == [], result


def test_prompt_期间的权限请求被应答_且产出权限_status():
    sess, conn = _session({
        "session/prompt": [_permission(31), _msg("继续了"),
                           _resp(AUTO, {"stopReason": "end_turn"})]},
        stored="s-1", approval="allow")
    evs = _run(_drain(sess.prompt("问题")))

    assert conn.replies()[0]["result"]["outcome"]["optionId"] == "allow-once", conn.replies()
    assert ("status", "permission_allow") in [(e["type"], e.get("phase")) for e in evs], evs
    assert "继续了" in [e.get("content") for e in evs if e["type"] == "content_delta"], evs


def test_会话建立期间攒下的通知在_prompt_开头吐出():
    sess, _ = _session(frames=[])
    sess._inbox = [{"type": "content_delta", "content": "建会话时就到了"}]
    sess._session_id = "s-1"
    sess._conn.on_send = _reactive({"session/prompt": [_resp(AUTO, {"stopReason": "end_turn"})]})

    evs = _run(_drain(sess.prompt("问题")))
    assert evs[0] == {"type": "content_delta", "content": "建会话时就到了"}, evs
    assert sess._inbox == [], "吐出后必须清空，否则下一轮会重复"


def test_对端不说话时按帧超时_不允许静默挂死():
    sess, _ = _session({"initialize": []}, timeout=0.05)
    try:
        _run(sess.initialize())
    except asyncio.TimeoutError:
        return
    raise AssertionError("对端不说话必须超时抛错 —— 静默挂死是这个模块最贵的故障")


# ==================================================================
# 六、effective_config / _validate
# ==================================================================
def test_effective_config_http_归一成_ws():
    assert acp.effective_config({"acp_url": "http://h:3079/acp"})["url"] == "ws://h:3079/acp"


def test_effective_config_https_归一成_wss():
    assert acp.effective_config({"acp_url": "https://h/acp"})["url"] == "wss://h/acp"


def test_effective_config_无_scheme_补_ws():
    assert acp.effective_config({"acp_url": "h:3079/acp"})["url"] == "ws://h:3079/acp"


def test_effective_config_令牌不进_URL_只留在_conf():
    """🔌 桥更新（2026-10-21）：凭证可以走 ``Authorization: Bearer`` 头。

    桥把这种传法标为**推荐**，理由正是「凭证进 URL 会被代理 / 访问日志记下来」。
    所以归一阶段**不许**再把 token 拼进 query —— 这条钉住该不变量（早先正是拼进去的）。
    """
    conf = acp.effective_config({"acp_url": "ws://h/acp", "acp_token": "a b/+c"})
    assert conf["url"] == "ws://h/acp", conf
    # 令牌仍然原样留在 conf 里（``_connect`` 要用它组请求头）——
    # 不能因为「不打进 URL」就把它丢了，那样会退化成匿名连接。
    assert conf["token"] == "a b/+c", conf


def test_effective_config_URL_里已有_token_时不重复拼也不删():
    """用户自己粘 ``?token=`` 是**老桥**唯一认的传法 —— 原样保留，不覆盖、不追加。"""
    conf = acp.effective_config({"acp_url": "ws://h/acp?token=preset", "acp_token": "other"})
    assert conf["url"] == "ws://h/acp?token=preset", conf
    assert conf["token"] == "other", conf


def test_effective_config_已有查询串时用_and_连接路由参数():
    conf = acp.effective_config({"acp_url": "ws://h/acp?x=1",
                                 "acp_provider": "agent2api", "acp_model": "GLM-5.2"})
    assert conf["url"] == "ws://h/acp?x=1&provider=agent2api&model=GLM-5.2", conf


def test_effective_config_路由参数转义_不破坏_query():
    conf = acp.effective_config({"acp_url": "ws://h/acp", "acp_provider": "a b",
                                 "acp_model": "glm/5.2"})
    assert conf["url"] == "ws://h/acp?provider=a%20b&model=glm%2F5.2", conf
    assert acp.effective_config({"acp_url": "ws://h/acp?",
                                 "acp_model": "m"})["url"] == "ws://h/acp?model=m"


def test_effective_config_只填一半路由时只拼一半():
    """桥的语义：只给一半 ⇒ 另一半沿用**本部署默认**（源码 ``requestedRoute``）。"""
    assert (acp.effective_config({"acp_url": "ws://h/acp", "acp_model": "m"})["url"]
            == "ws://h/acp?model=m")
    assert (acp.effective_config({"acp_url": "ws://h/acp", "acp_provider": "p"})["url"]
            == "ws://h/acp?provider=p")


def test_effective_config_配置路由替换端点里粘的同名参数():
    """🚨 桥对重复参数取**首个值**（``URLSearchParams`` 语义），所以「只补缺」会踩坑。

    实测（2026-10-21）：端点粘 ``?provider=``（空）时桥把它当 falsy 回落**部署默认**，
    而「已存在就跳过」的写法会让配置字段**静默失效**；粘半截 ``?provider=old`` 则拼出
    ``old/配置的 model`` 这种**混合路由**。⇒ 配置值一律**替换**。
    """
    conf = acp.effective_config({"acp_url": "ws://h/acp?provider=old&model=old2",
                                 "acp_provider": "cfg", "acp_model": "cfg2"})
    assert conf["url"] == "ws://h/acp?provider=cfg&model=cfg2", conf

    conf = acp.effective_config({"acp_url": "ws://h/acp?provider=&model=GLM-5.2",
                                 "acp_provider": "agent2api", "acp_model": "GLM-5.2"})
    assert conf["url"] == "ws://h/acp?provider=agent2api&model=GLM-5.2", conf

    # 没配路由时端点里的值原样保留（本模块不碰它不是自己写的参数）
    assert (acp.effective_config({"acp_url": "ws://h/acp?provider=old&model=old2"})["url"]
            == "ws://h/acp?provider=old&model=old2")
    # 其它参数原样保留、不重编码
    conf = acp.effective_config({"acp_url": "ws://h/acp?x=1&provider=old&y=2",
                                 "acp_model": "m"})
    assert conf["url"] == "ws://h/acp?x=1&y=2&model=m", conf

    # 🚨 段名要按**解码后**比对：桥（Node URL.searchParams）是解码后取值的，
    #    只比字面量会让 `%70rovider=OLD` 躲过替换 —— 重建后桥仍取到 OLD。
    conf = acp.effective_config({"acp_url": "ws://h/acp?%70rovider=OLD&model=OLD2",
                                 "acp_provider": "cfg", "acp_model": "cfg2"})
    assert conf["url"] == "ws://h/acp?provider=cfg&model=cfg2", conf

    # 半截配置会丢掉端点里粘的另一半（docstring 已写明；粒度更细的换法会重新
    # 引入混合路由，那更坏）
    conf = acp.effective_config({"acp_url": "ws://h/acp?model=hy3",
                                 "acp_provider": "agent2api"})
    assert conf["url"] == "ws://h/acp?provider=agent2api", conf


def test_effective_config_丢掉无意义的_fragment():
    """fragment **不会发给服务端**，而 websockets 遇到它直接拒连（实测
    ``InvalidURI: … fragment identifier is meaningless``）——「多写一个 # 就永远连不上」，
    且报错是一句英文。归一阶段丢掉它零损失。
    """
    assert acp.effective_config({"acp_url": "ws://h/acp#f"})["url"] == "ws://h/acp"
    assert (acp.effective_config({"acp_url": "ws://h/acp?x=1#f",
                                  "acp_model": "m"})["url"] == "ws://h/acp?x=1&model=m")
    assert acp.effective_config({"acp_url": "ws://h/acp#token=x"})["url"] == "ws://h/acp"


def test_effective_config_approval_非法值回落_allow_大小写归一():
    assert acp.effective_config({})["approval"] == "allow"
    assert acp.effective_config({"acp_approval": "yolo"})["approval"] == "allow"
    assert acp.effective_config({"acp_approval": "REJECT"})["approval"] == "reject"
    assert acp.effective_config({"acp_approval": " allow "})["approval"] == "allow"


def test_effective_config_timeout_非法值回落_且有下限():
    assert acp.effective_config({"acp_timeout": "abc"})["timeout"] == 600.0
    assert acp.effective_config({"acp_timeout": None})["timeout"] == 600.0
    assert acp.effective_config({"acp_timeout": 1})["timeout"] == 10.0
    assert acp.effective_config({"acp_timeout": "120"})["timeout"] == 120.0


def test_effective_config_cwd_留空取仓库根():
    assert acp.effective_config({})["cwd"] == str(BACKEND.parent)
    assert acp.effective_config({"acp_cwd": "  "})["cwd"] == str(BACKEND.parent)
    assert acp.effective_config({"acp_cwd": "/tmp"})["cwd"] == "/tmp"


def test_validate_能跑时返回空串():
    assert acp._validate(acp.effective_config(
        {"acp_url": "ws://h/acp", "acp_cwd": str(BACKEND.parent)})) == ""


def test_validate_空端点():
    reason = acp._validate(acp.effective_config({}))
    assert "端点" in reason or "WebSocket" in reason, reason


def test_validate_非_ws_协议被拒():
    conf = acp.effective_config({"acp_url": "ftp://h/acp", "acp_cwd": str(BACKEND.parent)})
    reason = acp._validate(conf)
    assert "ws://" in reason or "wss://" in reason, reason


def test_validate_相对路径的工作目录被拒():
    conf = acp.effective_config({"acp_url": "ws://h/acp", "acp_cwd": "relative/dir"})
    reason = acp._validate(conf)
    assert "工作目录" in reason, reason
    assert "绝对路径" in reason, reason


def test_validate_不存在的绝对路径必须通过_存在性归对端():
    """🚨 这一条钉的是 **D2-(a)** 的设计决定，不是笔误。

    ``acp_cwd`` 的语义是 **dsh-host 那一端** 的工作目录：LedgerArk 在容器里、
    DSH 在另一台机器时，本地根本没有这个目录。早先在本地查 ``isdir`` 会把
    **对的配置判成错的**（框架直接显示「不可用」）。实测（2026-10-21，
    ws://127.0.0.1:3079/acp）：不存在的绝对路径 session/new **照样成功** ——
    对端自己也不校验存在性（``validateWorkspaceParams`` 只查 isAbsolute）。
    ⇒ 本模块只管「是不是绝对路径」这条硬约束。
    """
    conf = acp.effective_config({"acp_url": "ws://h/acp",
                                 "acp_cwd": "/nonexistent-ledgerark-dir-xyz"})
    assert acp._validate(conf) == "", acp._validate(conf)
    # 相对路径仍然必须被拒（那是**硬约束**：对端会直接 invalid params）
    conf = acp.effective_config({"acp_url": "ws://h/acp", "acp_cwd": "relative/dir"})
    assert acp._validate(conf) != ""
    # 话术里要点明「它是 dsh-host 那一端的目录」，否则用户会拿本机路径去对
    reason = acp._validate(acp.effective_config({"acp_url": "ws://h/acp",
                                                 "acp_cwd": "relative/dir"}))
    assert "dsh-host" in reason, reason


def test_validate_缺少_websockets_依赖时给人话():
    saved = acp.websockets
    acp.websockets = None
    try:
        reason = acp._validate(acp.effective_config({"acp_url": "ws://h/acp"}))
        assert "websockets" in reason, reason
    finally:
        acp.websockets = saved


# ==================================================================
# 七、异常 → 用户话术
# ==================================================================
def test_error_message_把底层异常翻成人话():
    conf = dict(CONF)
    # ConnectionClosed 构造需要 (sent, received) 两个 Close 帧；这里只测映射，
    # 用 __new__ 绕过构造（isinstance 判据不受影响；本分支也不 str(exc)）。
    closed = acp.ConnectionClosed.__new__(acp.ConnectionClosed)
    assert "超时" in acp._error_message(asyncio.TimeoutError(), conf)
    # 401 ⇒ **认证**问题（桥升级后按状态码分诊，不再一律说「拒绝握手」）
    assert "认证失败" in acp._error_message(_fake_invalid_status(401), conf)
    assert "拒绝握手" in acp._error_message(_fake_invalid_status(418), conf)
    assert "被对端关闭" in acp._error_message(closed, conf)
    assert "无法连接" in acp._error_message(OSError("refused"), conf)
    assert "DeepSeek Harness 报错" in acp._error_message(acp._AcpError("boom"), conf)
    assert "DeepSeek Harness 框架异常" in acp._error_message(ValueError("boom"), conf)
    assert "boom" in acp._error_message(ValueError("boom"), conf)


def test_error_message_异常分支顺序_子类必须排在父类前面():
    """``ConnectionClosed`` / ``InvalidStatus`` / ``InvalidMessage`` **都是**
    ``WebSocketException`` 的子类。父类分支若写在前面，后面三条好话术就永远轮不到，
    用户只会看到一句英文原文 —— 这是「加了兜底分支反而把精确分支吃掉」的经典写法。
    """
    assert issubclass(acp.ConnectionClosed, acp.WebSocketException)
    assert issubclass(acp.InvalidStatus, acp.WebSocketException)
    conf = dict(CONF)
    closed = acp.ConnectionClosed.__new__(acp.ConnectionClosed)
    assert "被对端关闭" in acp._error_message(closed, conf), "ConnectionClosed 分支被父类吃掉了"
    assert "认证失败" in acp._error_message(_fake_invalid_status(401), conf), \
        "InvalidStatus 分支被父类吃掉了"
    generic = acp._error_message(acp.WebSocketException("did not receive a valid HTTP response"), conf)
    assert "握手失败" in generic, generic
    # 兜底分支要把「该往哪查」写出来，否则等于把英文原文甩给用户
    assert "/acp" in generic and "token" in generic, generic


def test_error_message_连接失败文案不含明文令牌():
    """D1：用户可能把 ``?token=…`` 直接粘在端点里，而这条文案会进 SSE / 日志。"""
    conf = acp.effective_config({"acp_url": "ws://h/acp?token=SUPER-SECRET-TOKEN",
                                 "acp_token": "SUPER-SECRET-TOKEN"})
    assert conf["token"] == "SUPER-SECRET-TOKEN", conf
    msg = acp._error_message(OSError("refused"), conf)
    assert "SUPER-SECRET-TOKEN" not in msg, msg
    assert "token=***" in msg, msg

    # 🔌 令牌只填在设置里（本模块默认路径）时：文案里**连 token 字样都不该有** ——
    #    因为归一阶段已经不再把它放进 URL 了（见 effective_config）。
    clean = acp.effective_config({"acp_url": "ws://h/acp", "acp_token": "SUPER-SECRET-TOKEN"})
    msg2 = acp._error_message(OSError("refused"), clean)
    assert "SUPER-SECRET-TOKEN" not in msg2, msg2
    assert "token=" not in msg2, msg2


def test_safe_url_只给_token_打码_其余原样():
    assert acp._safe_url("ws://h/acp?token=SECRET") == "ws://h/acp?token=***"
    assert acp._safe_url("ws://h/acp?token=SECRET&x=1") == "ws://h/acp?token=***&x=1"
    assert acp._safe_url("ws://h/acp?x=1&token=SECRET&y=2") == "ws://h/acp?x=1&token=***&y=2"
    # 只认 **token 这个参数名**，不许把别的参数名字里含 token 的也误伤
    assert acp._safe_url("ws://h/acp?xtoken=SECRET") == "ws://h/acp?xtoken=SECRET"
    assert acp._safe_url("ws://h/acp?tokens=SECRET") == "ws://h/acp?tokens=SECRET"
    # 多个 token 参数全都要打码（不能只替换第一个）
    assert acp._safe_url("ws://h/acp?token=a&token=b") == "ws://h/acp?token=***&token=***"
    # 空值也打码（否则「有没有配」会从报错里看出来）
    assert acp._safe_url("ws://h/acp?token=") == "ws://h/acp?token=***"
    # 没有查询串时原样返回
    assert acp._safe_url("ws://h/acp") == "ws://h/acp"
    assert acp._safe_url("") == ""


def test_safe_url_也能给异常文本里的_URI_打码():
    """D9 引入的 ``WebSocketException`` 分支会 ``f"{exc}"``，而 ``InvalidURI`` 的
    ``str()`` **包含完整 URI**（实测：``ws://h:notaport/acp?token=SECRET isn't a valid
    URI: …``）。所以打码函数必须能处理「夹在句子里的 URL」，不能只吃纯 URL。
    """
    text = "ws:///acp?token=SUPER-SECRET-TOKEN isn't a valid URI: hostname isn't provided"
    out = acp._safe_url(text)
    assert "SUPER-SECRET-TOKEN" not in out, out
    assert "token=***" in out, out


class _FakeResponse:
    """``InvalidStatus.response`` 的替身（``status_code`` + **可选**的 ``body``）。

    ``body`` 之所以要模拟：桥用响应体写**原因**（``authentication required`` /
    ``model not allowed: p/m``），服务端话术要靠它分诊。同时**不带 body** 的情形
    也必须能跑 —— 那正是「读 body 时不许抛」的回归点。
    """

    def __init__(self, code, body: bytes = b""):
        self.status_code = code
        self.body = body


def _fake_invalid_status(code, body: bytes = b""):
    exc = acp.InvalidStatus.__new__(acp.InvalidStatus)
    exc.response = _FakeResponse(code, body)
    return exc


def _with_fake_connect(conn):
    """把 ``acp._connect`` 换成假的 async context manager（**唯一**碰网络的地方）。"""
    @contextlib.contextmanager
    def ctx():
        saved = acp._connect

        @contextlib.asynccontextmanager
        async def fake(conf):
            yield conn

        acp._connect = fake
        try:
            yield
        finally:
            acp._connect = saved

    return ctx()


# ==================================================================
# 八、test()：连通性探测（真签名 (repos, cfg)，但实现不碰 repos）
# ==================================================================
def test_连接测试_成功时汇报_agent_与模型():
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, REAL_NEW_SESSION_RESULT)],
        "session/close": [_resp(AUTO, {})],
    }))
    with _with_fake_connect(conn):
        out = _run(acp.test(None, _CFG))
    assert out["ok"] is True, out
    # 模型取自 configOptions 里 currentValue 那个 **JSON 字符串** 的前两段；
    # 顺便把 provider 也报出来 —— 路由配错时它是唯一能对上号的线索。
    assert out["reply"] == "ACP 已连接（deepseek-harness-acp 0.0.1）；会话已建立；模型 deepseek-v4-flash（deepseek-official）", out


def test_连接测试_端点没配时直接失败_不尝试连接():
    called = []

    @contextlib.asynccontextmanager
    async def boom(conf):
        called.append(conf)
        yield FakeConn()

    saved = acp._connect
    acp._connect = boom
    try:
        out = _run(acp.test(None, {"acp_cwd": str(BACKEND.parent)}))
    finally:
        acp._connect = saved
    assert out["ok"] is False, out
    assert called == [], "端点为空时不该发起连接"


def test_连接测试_协议错误时返回人话而不是抛出去():
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_err_frame(AUTO, -32602, "Invalid params")]}))
    with _with_fake_connect(conn):
        out = _run(acp.test(None, _CFG))
    assert out["ok"] is False, out
    assert "ACP 协议错误" in out["error"], out


def test_连接测试_超时返回人话():
    conn = FakeConn([], on_send=_reactive({"initialize": []}))
    cfg = dict(_CFG)
    cfg["acp_timeout"] = 10
    with _with_fake_connect(conn):
        out = _run(acp.test(None, cfg))
    assert out["ok"] is False, out
    assert "超时" in out["error"], out


# ==================================================================
# 九、stream()：会话编排契约（落库、续接、错误兜底）
# ==================================================================


@contextlib.contextmanager
def _with_stub_repos(conv, calls):
    """顶掉 build_context / conversation.*（不起 TestClient、不连数据库）。"""
    from app.modules.ai_assistant.services import conversation as C

    saved = (acp.build_context, acp.context_to_text, C.get_conversation,
             C.get_framework_session, C.set_framework_session, C.append_message)
    acp.build_context = lambda repos: {"ledger": "演示账本"}
    acp.context_to_text = lambda ctx: "当前账本：演示账本"

    C.get_conversation = lambda repos, cid: conv

    def _get_fw(repos, cid, fid):
        return (conv.get("frameworkSessions") or {}).get(fid)

    def _set_fw(repos, cid, fid, sid):
        calls.append(("set_framework_session", fid, sid))
        fs = dict(conv.get("frameworkSessions") or {})
        if sid:
            fs[fid] = sid
        else:
            fs.pop(fid, None)
        conv["frameworkSessions"] = fs

    def _append(repos, cid, msg):
        calls.append(("append_message", msg))
        conv.setdefault("messages", []).append(msg)

    C.get_framework_session = _get_fw
    C.set_framework_session = _set_fw
    C.append_message = _append
    try:
        yield
    finally:
        (acp.build_context, acp.context_to_text, C.get_conversation,
         C.get_framework_session, C.set_framework_session, C.append_message) = saved


def _conv():
    return {"id": "c1", "title": "新对话",
            "messages": [{"role": "user", "content": "你好"}],
            "frameworkSessions": {}}


def test_stream_第一轮_建会话_产出正文_并按_runner_契约落库():
    conv, calls = _conv(), []
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, {"sessionId": "s-new", "configOptions": []})],
        "session/prompt": [_msg("你", "s-new"), _msg("好", "s-new"),
                           _resp(AUTO, {"stopReason": "end_turn"})],
    }))
    with _with_fake_connect(conn), _with_stub_repos(conv, calls):
        events = _run(_drain(acp.stream(None, "你好", _CFG, "c1")))

    assert [e["type"] for e in events] == ["status", "status", "content_delta", "content_delta"], events
    assert [e.get("phase") for e in events[:2]] == ["initialized", "session_created"], events
    assert conv["frameworkSessions"]["deepseek_harness"] == "s-new", conv
    # assistant_persistence=runner ⇒ 由 stream 自己写一条 assistant 消息
    assert ("append_message", {"role": "assistant", "content": "你好"}) in calls, calls
    assert ("set_framework_session", "deepseek_harness", "s-new") in calls, calls


def test_stream_第二轮_恢复既有会话_不重复写_session_id_也不重复灌历史():
    conv, calls = _conv(), []
    conv["frameworkSessions"]["deepseek_harness"] = "s-old"
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/resume": [_resp(AUTO, REAL_RESUME_RESULT)],
        "session/prompt": [_msg("接着聊", "s-old"), _resp(AUTO, {"stopReason": "end_turn"})],
    }))
    with _with_fake_connect(conn), _with_stub_repos(conv, calls):
        events = _run(_drain(acp.stream(None, "接着聊", _CFG, "c1")))

    assert [e.get("phase") for e in events[:2]] == ["initialized", "resumed"], events
    assert ("set_framework_session", "deepseek_harness", "s-old") not in calls, \
        "sid 与既有值相同时不该白写一次库"
    task = conn.sent[2]["params"]["prompt"][0]["text"]
    assert "--- 之前的对话 ---" not in task, "恢复成功时 agent 自己记着前文，不该重复灌历史"
    assert "接着聊" in task, task


def test_stream_恢复失败时_新建会话_且把历史补进任务_不静默失忆():
    conv, calls = _conv(), []
    conv["messages"].append({"role": "assistant", "content": "上次我说了 A"})
    conv["messages"].append({"role": "user", "content": "第二次问"})
    conv["frameworkSessions"]["deepseek_harness"] = "s-stale"
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/resume": [_err_frame(AUTO, 32602, REAL_NOT_RESUMABLE_ERROR["message"])],
        "session/new": [_resp(AUTO, {"sessionId": "s-fresh", "configOptions": []})],
        "session/prompt": [_resp(AUTO, {"stopReason": "end_turn"})],
    }))
    with _with_fake_connect(conn), _with_stub_repos(conv, calls):
        events = _run(_drain(acp.stream(None, "第二次问", _CFG, "c1")))

    phases = [e.get("phase") for e in events if e["type"] == "status"]
    assert phases == ["initialized", "session_created"], events
    assert conv["frameworkSessions"]["deepseek_harness"] == "s-fresh", conv
    task = conn.sent[3]["params"]["prompt"][0]["text"]
    assert "--- 之前的对话 ---" in task, task
    assert "上次我说了 A" in task, task
    assert "第二次问：第二次问" not in task and "用户：第二次问" not in task, \
        "本次消息不该在历史段里出现（下面单独拼）"


def test_stream_ACP_报错时_翻成_error_事件_而不是抛出去():
    conv, calls = _conv(), []
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, {"sessionId": "s-1", "configOptions": []})],
        "session/prompt": [_err_frame(AUTO, REAL_PROMPT_NO_CREDS_ERROR["code"],
                                      REAL_PROMPT_NO_CREDS_ERROR["message"])],
    }))
    with _with_fake_connect(conn), _with_stub_repos(conv, calls):
        events = _run(_drain(acp.stream(None, "问题", _CFG, "c1")))

    errs = [e for e in events if e["type"] == "error"]
    assert len(errs) == 1, events
    assert "DeepSeek Harness 报错" in errs[0]["message"], errs
    assert "no API key for provider route" in errs[0]["message"], errs
    assert not [c for c in calls if c[0] == "append_message" and c[1]["role"] == "assistant"], \
        "本轮没有正文就不该写空 assistant 消息"


def test_stream_帧超时时_翻成超时_error_事件():
    conv, calls = _conv(), []
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, {"sessionId": "s-1", "configOptions": []})],
        "session/prompt": [],          # 对端从此不说话
    }))
    with _with_fake_connect(conn), _with_stub_repos(conv, calls):
        events = _run(_drain(acp.stream(None, "问题", _CFG, "c1")))
    errs = [e for e in events if e["type"] == "error"]
    assert len(errs) == 1 and "超时" in errs[0]["message"], events


def test_stream_端点没配时_只产_error_事件_不连网():
    connected = []

    @contextlib.asynccontextmanager
    async def boom(conf):
        connected.append(conf)
        yield FakeConn()

    conv, calls = _conv(), []
    saved = acp._connect
    acp._connect = boom
    try:
        with _with_stub_repos(conv, calls):
            events = _run(_drain(acp.stream(None, "问题", {"acp_cwd": str(BACKEND.parent)}, "c1")))
    finally:
        acp._connect = saved
    assert len(events) == 1 and events[0]["type"] == "error", events
    assert connected == [], "配置不合法时不该发起连接"


def test_stream_配置缺_system_prompt_时_也必须变成_error_事件不许炸穿():
    conv, calls = _conv(), []
    cfg = dict(_CFG)
    cfg.pop("system_prompt")
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, {"sessionId": "s-1", "configOptions": []})],
    }))
    with _with_fake_connect(conn), _with_stub_repos(conv, calls):
        events = _run(_drain(acp.stream(None, "问题", cfg, "c1")))
    errs = [e for e in events if e["type"] == "error"]
    assert len(errs) == 1, events
    assert "system_prompt" in errs[0]["message"], errs


def test_stream_上游取会话失败时_翻成_error_事件_不许上抛():
    """build_context / get_conversation / get_framework_session 现在**在 try 内**
    （D6）。所以这里钉的是**更强的**结论：它们抛异常时必须产出一条 error 事件，
    而不是把异常上抛给 orchestrator（那样用户只看得到「服务端处理失败：…」）。

    ⚠️ 必须**先**进 ``_with_stub_repos`` 再替换 ``build_context`` —— 反过来会被
    它自己的 lambda 覆盖掉，测试就变成跑真 ``_connect``（曾经因此假绿过一次）。
    """
    for broken in ("build_context", "get_conversation", "get_framework_session"):
        conv, calls = _conv(), []
        connected = []

        def boom(*args, **kwargs):
            raise RuntimeError(f"上游炸了（{broken}）")

        @contextlib.asynccontextmanager
        async def spy(conf):
            connected.append(conf)
            yield FakeConn()

        saved_connect = acp._connect
        acp._connect = spy
        try:
            with _with_stub_repos(conv, calls):
                from app.modules.ai_assistant.services import conversation as C
                if broken == "build_context":
                    acp.build_context = boom
                else:
                    setattr(C, broken, boom)
                events = _run(_drain(acp.stream(None, "问题", _CFG, "c1")))
        finally:
            acp._connect = saved_connect

        errs = [e for e in events if e["type"] == "error"]
        assert len(errs) == 1, (broken, events)
        assert "上游炸了" in errs[0]["message"], (broken, errs)
        assert connected == [], f"{broken} 就炸了，不该已经去连 ACP 端点"


# ==================================================================
# 十、任务文本拼装
# ==================================================================
def test_build_task_分节清晰_含系统提示_上下文_本次任务与风格约束():
    task = acp._build_task(_CFG, {}, None, "这月花了多少", include_history=False)
    assert _CFG["system_prompt"] in task, task
    assert "本次任务" in task and "这月花了多少" in task, task
    assert "保留两位小数" in task, task


def test_build_task_注入上下文并按上限截断():
    long_ctx = "x" * 50000
    saved = acp.context_to_text
    acp.context_to_text = lambda ctx: long_ctx
    try:
        task = acp._build_task(_CFG, {}, None, "问题", include_history=False)
    finally:
        acp.context_to_text = saved
    assert "账本上下文" in task, task
    assert len(task) < 20000, f"上下文必须被截断，实际 {len(task)}"


def test_build_task_上下文构建失败时_继续跑_不挡住对话():
    saved = acp.context_to_text

    def boom(ctx):
        raise RuntimeError("上下文炸了")

    acp.context_to_text = boom
    try:
        task = acp._build_task(_CFG, {}, None, "问题", include_history=False)
    finally:
        acp.context_to_text = saved
    assert "问题" in task and "账本上下文" not in task, task


def test_build_task_灌历史时排除本次消息_并限制条数():
    messages = [{"role": "user", "content": f"q{i}"} for i in range(20)]
    messages.append({"role": "assistant", "content": "a"})
    messages.append({"role": "user", "content": "本次消息"})
    conv = {"messages": messages}
    task = acp._build_task(_CFG, {}, conv, "本次消息", include_history=True)

    assert "之前的对话" in task, task
    assert task.count("q") <= 9, "历史条数必须按 _HISTORY_LIMIT 截断"
    assert "用户：本次消息" not in task, "本次消息不该出现在历史段"


def test_build_task_不灌历史时_没有历史分节():
    conv = {"messages": [{"role": "user", "content": "老的"}, {"role": "user", "content": "新的"}]}
    task = acp._build_task(_CFG, {}, conv, "新的", include_history=False)
    assert "之前的对话" not in task, task


# ==================================================================
# 十一、与 frameworks / llm 的契约（键名对齐、判据自洽）
# ==================================================================
def test_注册表条目与_acp_模块自洽():
    entry = F.framework_by_id("deepseek_harness")
    assert entry is not None, "注册表里必须有 deepseek_harness"
    assert entry["kind"] == "acp_ws", entry["kind"]
    assert entry["assistant_persistence"] == "runner", entry["assistant_persistence"]
    assert entry["runner"] == ("acp", "stream"), entry["runner"]
    assert entry["tester"] == ("acp", "test"), entry["tester"]
    assert F.runner_for("deepseek_harness") is acp.stream, "路由必须拿到 acp.stream"
    assert F.tester_for("deepseek_harness") is acp.test, "测试按钮必须拿到 acp.test"

    keys = [f["key"] for f in entry["fields"]]
    assert keys == ["ai_acp_url", "ai_acp_token", "ai_acp_cwd", "ai_acp_provider",
                    "ai_acp_model", "ai_acp_timeout",
                    "ai_acp_approval"], keys
    assert acp.FRAMEWORK_ID == "deepseek_harness", acp.FRAMEWORK_ID


def test_configured_判据只看端点_且认环境变量兜底():
    import os
    saved = os.environ.pop("LEDGER_AI_ACP_URL", None)
    try:
        assert F.is_configured("deepseek_harness", {"acp_url": "ws://h/acp"}) is True
        assert F.is_configured("deepseek_harness", {}) is False
        os.environ["LEDGER_AI_ACP_URL"] = "ws://from-env/acp"
        assert F.is_configured("deepseek_harness", {}) is True
        # 配置优先于环境变量
        assert F._acp_url({"acp_url": "ws://cfg/acp"}) == "ws://cfg/acp"
    finally:
        os.environ.pop("LEDGER_AI_ACP_URL", None)
        if saved is not None:
            os.environ["LEDGER_AI_ACP_URL"] = saved


def test_llm_get_ai_config_的键名与_effective_config_逐一对齐():
    from app.modules.ai_assistant.services import llm
    from app.core.config import settings as gs

    blob = {"ai_framework": "deepseek_harness", "ai_acp_url": "http://h:3079/acp",
            "ai_acp_token": "tok", "ai_acp_cwd": str(BACKEND.parent),
            "ai_acp_timeout": 300, "ai_acp_approval": "reject",
            # 🔌 桥更新（2026-10-21）：连接级模型路由的两个新键
            "ai_acp_provider": "agent2api", "ai_acp_model": "GLM-5.2"}
    fake_row = SimpleNamespace(module_settings=blob)
    repos = SimpleNamespace(ledger_id="l1", user_id=None, session=None,
                            ledger_settings=SimpleNamespace(
                                peek_current=lambda: fake_row))
    cfg = llm.get_ai_config(repos)

    for key in ("acp_url", "acp_token", "acp_cwd", "acp_timeout", "acp_approval",
                "acp_provider", "acp_model", "system_prompt"):
        assert key in cfg, f"llm.get_ai_config 必须提供 {key}（effective_config 会读它）"

    conf = acp.effective_config(cfg)
    # 令牌走请求头（不进 URL）；路由参数进 query
    assert conf["url"] == "ws://h:3079/acp?provider=agent2api&model=GLM-5.2", conf
    assert conf["token"] == "tok", conf
    assert (conf["provider"], conf["model"]) == ("agent2api", "GLM-5.2"), conf
    assert conf["cwd"] == str(BACKEND.parent), conf
    assert conf["timeout"] == 300.0, conf
    assert conf["approval"] == "reject", conf
    assert cfg["framework"] == "deepseek_harness", cfg["framework"]
    assert gs is not None  # 配置单例确实被这一路径依赖


def test_dsh_旧驱动已删除_不留下双实现():
    services = pathlib.Path(acp.__file__).parent
    assert not (services / "dsh.py").exists(), \
        "旧子进程驱动 dsh.py 必须删除，否则两套实现会漂移"


# ==================================================================
# 十二、错误对象 → 人话（_error_text：别只给一句 "Invalid params"）
# ==================================================================
def test_error_text_把_data_里的字段级细节一起带上():
    text = acp._error_text({"code": -32602, "message": "Invalid params",
                            "data": {"_errors": [],
                                     "protocolVersion": {"_errors": [
                                         "Invalid input: expected number, received string"]}}})
    assert "Invalid params" in text, text
    assert "expected number, received string" in text, text
    assert "细节" in text, text


def test_error_text_没有_data_时保持干净():
    assert acp._error_text({"message": "boom"}) == "boom"
    assert acp._error_text({}) == "ACP 请求失败"
    # 空的 data 不该拼出一句光秃秃的「（细节：null）」/「（细节：{}）」
    # ⚠️ 只对**真正的** JSON 空值生效（None→null / {} / []）。data 若本身就是字符串
    #    "null"，那是「有内容」的字符串，照拼 —— 这类 data 真帧里不会出现。
    for empty in (None, {}, []):
        out = acp._error_text({"message": "boom", "data": empty})
        assert "细节" not in out, (empty, out)


def test_error_text_对超长_data_截断_对不可序列化_data_不炸():
    long_text = acp._error_text({"message": "m", "data": {"x": "y" * 2000}})
    assert len(long_text) < 400, len(long_text)
    # 真帧是 json.loads 出来的、一定可序列化；但单测直接喂不可序列化对象要能兜住
    weird = acp._error_text({"message": "m", "data": {"s": {1, 2}}})
    assert "m" in weird and "细节" in weird, weird


def test_initialize_错误帧的字段细节能到达用户():
    """端到端：协议错误帧 → _AcpError → 用户话术里能看到「是哪个字段错了」。"""
    frame = _err_frame(AUTO, REAL_PROTOCOL_VERSION_STRING_ERROR["code"],
                       REAL_PROTOCOL_VERSION_STRING_ERROR["message"],
                       REAL_PROTOCOL_VERSION_STRING_ERROR["data"])
    sess, _ = _session({"initialize": [frame]})
    try:
        _run(sess.initialize())
    except acp._AcpError as exc:
        assert "expected number, received string" in str(exc), exc
        assert exc.code == -32602, exc.code
        return
    raise AssertionError("必须抛 _AcpError")


# ==================================================================
# 十三、session/close（测试连接不再留孤儿会话）
# ==================================================================
def test_close_session_发请求_并在超时里独立兜底():
    sess, conn = _session({"initialize": [_resp(AUTO, REAL_INIT_RESULT)]})
    _run(sess.initialize())
    sess._session_id = "s-1"
    conn.on_send = _reactive({"session/close": [_resp(AUTO, {})]})
    _run(sess.close_session())

    req = [m for m in conn.sent if m.get("method") == "session/close"]
    assert len(req) == 1, conn.methods()
    assert req[0]["params"] == {"sessionId": "s-1"}, req
    assert sess._inbox == [], "close 期间没有别的通知"


def test_close_session_没有会话身份时什么都不发():
    sess, conn = _session()
    _run(sess.close_session())
    assert conn.sent == [], conn.sent


def test_close_session_失败一律吞掉_不影响结论():
    # 情形一：对端回 error 帧（真端点对未知会话就是 -32602）
    sess, _ = _session()
    sess._session_id = "s-1"
    sess._conn.on_send = _reactive({"session/close": [
        _err_frame(AUTO, -32602, "Invalid params: unknown session: s-1")]})
    _run(sess.close_session())          # 不抛 = 通过

    # 情形二：连接已经死了（recv 抛 ConnectionClosed）
    sess2, _ = _session()
    sess2._session_id = "s-1"
    sess2._conn.on_send = _reactive({"session/close": [acp.ConnectionClosed.__new__(
        acp.ConnectionClosed)]})
    _run(sess2.close_session())         # 不抛 = 通过

    # 情形三：对端根本不回（脚本播完 ⇒ 立刻 TimeoutError，测试不真的等 5 秒）
    sess3, _ = _session()
    sess3._session_id = "s-1"
    sess3._conn.on_send = _reactive({"session/close": []})
    _run(sess3.close_session())         # 不抛 = 通过


def test_连接测试_成功路径会关闭一次性会话():
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, REAL_NEW_SESSION_RESULT)],
        "session/close": [_resp(AUTO, {})],
    }))
    with _with_fake_connect(conn):
        out = _run(acp.test(None, _CFG))
    assert out["ok"] is True, out
    assert "session/close" in conn.methods(), conn.methods()
    close_req = [m for m in conn.sent if m.get("method") == "session/close"][0]
    assert close_req["params"]["sessionId"] == REAL_NEW_SESSION_RESULT["sessionId"], close_req


def test_连接测试_close_失败也算成功_不把结果染红():
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, REAL_NEW_SESSION_RESULT)],
        "session/close": [_err_frame(AUTO, -32602, "Invalid params: unknown session")],
    }))
    with _with_fake_connect(conn):
        out = _run(acp.test(None, _CFG))
    assert out["ok"] is True, out
    assert "已连接" in out["reply"], out


# ==================================================================
# 十四、test() 的各异常分支（含 D9 新增的 WebSocketException）
# ==================================================================
def _with_connect_error(exc):
    """把 ``_connect`` 换成「一进 async with 就抛 exc」的假连接。"""
    @contextlib.contextmanager
    def ctx():
        saved = acp._connect

        @contextlib.asynccontextmanager
        async def fake(conf):
            raise exc
            yield  # pragma: no cover

        acp._connect = fake
        try:
            yield
        finally:
            acp._connect = saved

    return ctx()


def test_连接测试_各异常都有对应人话():
    cases = [
        (asyncio.TimeoutError(), "超时"),
        (acp.ConnectionClosed.__new__(acp.ConnectionClosed), "被对端关闭"),
        (_fake_invalid_status(401, b"authentication required"), "认证失败"),
        (_fake_invalid_status(403, b"model not allowed: agent2api/GLM-5.2"), "allowedModels"),
        (_fake_invalid_status(503, b"too many connections"), "并发连接数"),
        (_fake_invalid_status(418), "拒绝握手"),
        (acp.WebSocketException("did not receive a valid HTTP response"), "握手失败"),
        (OSError("refused"), "无法连接"),
        (acp._AcpError("boom"), "ACP 协议错误"),
    ]
    for exc, expect in cases:
        with _with_connect_error(exc):
            out = _run(acp.test(None, _CFG))
        assert out["ok"] is False, (exc, out)
        assert expect in out["error"], (exc, out)


def test_连接测试_错路径给的是可照做的中文提示():
    with _with_connect_error(acp.WebSocketException("did not receive a valid HTTP response")):
        out = _run(acp.test(None, _CFG))
    assert "/acp" in out["error"] and "token" in out["error"], out


def test_连接测试_失败文案不含明文令牌():
    conf_cfg = dict(_CFG)
    # 端点里粘着 token（老桥传法）时必须打码
    conf_cfg["acp_url"] = _CFG["acp_url"] + "?token=SUPER-SECRET-TOKEN"
    conf_cfg["acp_token"] = "SUPER-SECRET-TOKEN"
    for exc in (OSError("refused"), asyncio.TimeoutError()):
        with _with_connect_error(exc):
            out = _run(acp.test(None, conf_cfg))
        assert "SUPER-SECRET-TOKEN" not in str(out), out
        assert "token=***" in out["error"], out

    # 🔌 令牌只填在设置里（本模块默认路径）：文案里连 token 字样都不该有
    header_only = dict(_CFG, acp_token="SUPER-SECRET-TOKEN")
    with _with_connect_error(OSError("refused")):
        out2 = _run(acp.test(None, header_only))
    assert "SUPER-SECRET-TOKEN" not in str(out2), out2
    assert "token=" not in out2["error"], out2


# ==================================================================
# 十五、权限状态只在**真的授权**时出现（D5）
# ==================================================================
def test_未知客户端方法在_prompt_期间不产_permission_状态():
    sess, conn = _session({
        "session/prompt": [
            {"jsonrpc": "2.0", "id": 900, "method": "fs/read_text_file",
             "params": {"sessionId": "s-1", "path": "/tmp/x"}},
            _resp(AUTO, {"stopReason": "end_turn"}),
        ]}, stored="s-1")
    evs = _run(_drain(sess.prompt("问题")))

    reply = conn.replies()[0]
    assert reply["error"]["code"] == -32601, reply
    assert not [e for e in evs if e["type"] == "status"], \
        f"回了 -32601 就说明什么都没授权，不该报「已授权」：{evs}"


def test_真权限请求在_prompt_期间才产_permission_状态():
    sess, conn = _session({
        "session/prompt": [_permission(901), _resp(AUTO, {"stopReason": "end_turn"})]},
        stored="s-1")
    evs = _run(_drain(sess.prompt("问题")))
    assert [e.get("phase") for e in evs if e["type"] == "status"] == ["permission_allow"], evs
    assert conn.replies()[0]["id"] == 901, conn.replies()


def test_answer_request_的返回值就是_是否真的授权了():
    sess, _ = _session()
    assert _run(sess._answer_request(_permission(1))) is True
    assert _run(sess._answer_request({"jsonrpc": "2.0", "id": 2,
                                      "method": "fs/write_text_file",
                                      "params": {}})) is False


# ==================================================================
# 十六、会话身份未建立时不收通知（D10：纪律在调用方 _pump）
# ==================================================================
def test_pump_会话身份未建立时丢弃通知():
    sess, _ = _session({"initialize": [_msg("别的会话的内容", sid="s-other"),
                                       _resp(AUTO, REAL_INIT_RESULT)]})
    _run(sess.initialize())
    assert sess._inbox == [], sess._inbox


def test_pump_会话身份已建立后通知进_inbox():
    """inbox 只在 `_session_id` 已设时收内容；本用例用 close 的 pump 走到那条路径
    （open_session 的 pump 期间 `_session_id` 还没设，通知按规矩被丢弃）。"""
    sess, conn = _session({"initialize": [_resp(AUTO, REAL_INIT_RESULT)]})
    _run(sess.initialize())
    sess._session_id = "s-1"
    conn.on_send = _reactive({"session/close": [_msg("收尾输出", sid="s-1"),
                                                _resp(AUTO, {})]})
    _run(sess.close_session())
    assert sess._inbox == [{"type": "content_delta", "content": "收尾输出"}], sess._inbox


def test_stream_initialize_期间的通知不会漏进本轮回答():
    """用户可见的后果：建会话期间混进来的**别的会话**的更新，绝不该出现在这一轮。"""
    conv, calls = _conv(), []
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_msg("别的会话的内容", sid="s-other"), _resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, {"sessionId": "s-1", "configOptions": []})],
        "session/prompt": [_msg("本轮的正文", sid="s-1"), _resp(AUTO, {"stopReason": "end_turn"})],
    }))
    with _with_fake_connect(conn), _with_stub_repos(conv, calls):
        events = _run(_drain(acp.stream(None, "问题", _CFG, "c1")))
    texts = [e.get("content") for e in events if e["type"] == "content_delta"]
    assert texts == ["本轮的正文"], events


# ==================================================================
# 十七、frameworks：缺 websockets 依赖时的判据与话术（D8）
# ==================================================================
@contextlib.contextmanager
def _without_websockets_module():
    """让 ``importlib.util.find_spec("websockets")`` 返回 None（只影响这一个名字）。"""
    import importlib.util as iu

    saved = iu.find_spec

    def fake(name, *args, **kwargs):
        if name == "websockets":
            return None
        return saved(name, *args, **kwargs)

    iu.find_spec = fake
    try:
        yield
    finally:
        iu.find_spec = saved


def test_configured_在缺_websockets_时为假_并给出依赖话术():
    import os
    saved_env = os.environ.pop("LEDGER_AI_ACP_URL", None)
    try:
        assert F.is_configured("deepseek_harness", {"acp_url": "ws://h/acp"}) is True
        with _without_websockets_module():
            assert F.is_configured("deepseek_harness", {"acp_url": "ws://h/acp"}) is False, \
                "端点填了但本进程没有 websockets 依赖，框架必须显示为不可用"
            reason = F.reason_for("deepseek_harness", {"acp_url": "ws://h/acp"})
            assert "websockets" in reason, reason
            described = F.describe("deepseek_harness", {"acp_url": "ws://h/acp"})
            assert described["available"] is False, described
            assert "websockets" in described["unavailableReason"], described
    finally:
        if saved_env is not None:
            os.environ["LEDGER_AI_ACP_URL"] = saved_env


def test_reason_for_端点为空时提示带上当前值():
    import os
    saved_env = os.environ.pop("LEDGER_AI_ACP_URL", None)
    try:
        reason = F.reason_for("deepseek_harness", {})
        assert "（空）" in reason, reason
        assert "ws://dsh-host:3079/acp?token=" in reason, reason
    finally:
        if saved_env is not None:
            os.environ["LEDGER_AI_ACP_URL"] = saved_env


def test_cwd_字段提示写明是_dsh_host_那一端的目录():
    entry = F.framework_by_id("deepseek_harness")
    field = next(f for f in entry["fields"] if f["key"] == "ai_acp_cwd")
    text = field["hint"] + field["placeholder"]
    assert "dsh-host" in text, text
    assert "绝对路径" in text, text


# ==================================================================
# 十八、终审哨兵：凭据不许从任何一条文案里漏出去（N1/N2）
# ==================================================================
#: 一个足够「刺眼」的假令牌：只要它出现在任何用户可见文案里，断言立刻红。
_TOK = "SUPER-SECRET-TOKEN"


def test_validate_非_ws_端点文案不含明文令牌():
    """N1：这条文案是「端点写错」时的**第一条 error 事件**（浏览器可见）。

    ⚠️ 大写 scheme（``HTTP://``）不会被 ``effective_config`` 归一成 ws ——
    startswith 区分大小写 —— 所以这条分支不是理论路径，粘一个大写 scheme 就命中。
    令牌现在只填在设置里的情形**本就不会出现在 URL 上**；这里守的是
    **用户把 ``?token=`` 粘在端点里**（老桥唯一认的传法）—— 那时它必须被打码。
    """
    conf = acp.effective_config({"acp_url": f"HTTP://h/acp?token={_TOK}"})
    reason = acp._validate(conf)
    assert _TOK not in reason, reason
    assert "token=***" in reason, reason
    # 小写 scheme 与别的协议同样不许漏
    for raw in ("ftp://h/acp", "://h/acp"):
        reason = acp._validate(acp.effective_config({"acp_url": f"{raw}?token={_TOK}"}))
        assert _TOK not in reason, (raw, reason)
        assert "token=***" in reason, (raw, reason)


def test_error_message_握手失败文案不含明文令牌():
    """N2：``InvalidURI.__str__`` 会把**整个 URI**（含 ``?token=…``）写进 message。"""
    conf = acp.effective_config({"acp_url": "ws://h/acp", "acp_token": _TOK})
    exc = acp.WebSocketException(
        f"ws:///acp?token={_TOK} isn't a valid URI: hostname isn't provided")
    msg = acp._error_message(exc, conf)
    assert _TOK not in msg, msg
    assert "token=***" in msg, msg
    assert "检查 WS 地址是否指向桥的 /acp 路径" in msg, msg
    # ⚠️ 已知小事（终审报告 C）：异常原文是「<uri> <解释>」时，主路径的
    #    `token=[^&]*` 会一路吃到 query 末尾，把后面那句解释也吞掉 ——
    #    安全上没问题（这正是它打码的范围），只是那句 "hostname isn't provided"
    #    不会出现在文案里。兜底正则用的是 `[^&\s]*`（见下一条），两者口径不一致。
    assert "isn't a valid URI" not in msg, msg


def test_safe_url_兜底分支保留_URI_后面的解释文字():
    """主路径（``urlsplit`` 成功）会吞掉尾句，兜底分支不会 —— 固化现状，便于对照。"""
    out = acp._safe_url("ws://[::1/acp?token=SECRET isn't a valid URI")
    assert "SECRET" not in out, out
    assert "isn't a valid URI" in out, out


def test_连接测试_握手失败文案不含明文令牌():
    conf_cfg = dict(_CFG)
    conf_cfg["acp_token"] = _TOK
    exc = acp.WebSocketException(f"ws:///acp?token={_TOK} isn't a valid URI")
    with _with_connect_error(exc):
        out = _run(acp.test(None, conf_cfg))
    assert out["ok"] is False, out
    assert _TOK not in str(out), out
    assert "token=***" in out["error"], out


def test_所有把令牌写进文案的路径_离线全扫一遍():
    """把「会拿端点/异常做文案」的入口列成表逐个跑 —— 回归哨兵，防漏修一条路径。

    ⚠️ 覆盖范围：``effective_config`` → ``_validate`` → ``_connect``（这里被换成
    抛 OSError 的假连接）→ ``_error_message``。**不含** websockets 自己在
    ``_connect`` 内部解析 URI 时抛的那些（如 ``Port out of range``）—— 那几条
    我在真机上单独扫过（20 个畸形端点，0 泄漏），无法离线复现。
    """
    endpoints = [
        "HTTP://h/acp", "WSS://h/acp", "ftp://h/acp", "://h/acp", "ws:/h/acp",
        "ws://[::1/acp", "ws://[abc/acp", "ws:///acp", "ws://", "ws://:9999/acp",
        "ws://h/acp#f", "ws://h/acp#token=SECRETISH", "h/acp", "wss//h/acp",
    ]
    for raw in endpoints:
        cfg = {"acp_url": raw, "acp_token": _TOK, "acp_cwd": str(BACKEND.parent)}
        # ① 归一 + 校验两条路径都不许上抛，且**用户可见的 reason** 不许含明文
        conf = acp.effective_config(cfg)
        reason = acp._validate(conf)
        assert _TOK not in reason, (raw, reason)
        # ② 真跑一次 test()（连接被换成 OSError）文案同样不许漏
        with _with_connect_error(OSError("refused")):
            out = _run(acp.test(None, cfg))
        assert out["ok"] is False, (raw, out)
        assert _TOK not in str(out), (raw, out)
        # ③ 通用异常话术也不许漏
        assert _TOK not in acp._error_message(OSError("refused"), conf), raw


def test_safe_url_对畸形_URL_的兜底也打码():
    """``ws://[::1/acp?token=…`` 连 ``urlsplit`` 都抛 —— 兜底正则必须接住。"""
    out = acp._safe_url(f"ws://[::1/acp?token={_TOK}")
    assert _TOK not in out, out
    assert "token=***" in out, out


# ==================================================================
# 十九、终审哨兵：畸形地址不许让按钮 500（N3）
# ==================================================================
def test_effective_config_对畸形_URL_不抛():
    for raw in ("ws://[::1/acp", "http://[::1/acp", "ws://[abc/acp"):
        conf = acp.effective_config({"acp_url": raw, "acp_token": _TOK})
        assert isinstance(conf["url"], str), (raw, conf)
        # 🔌 新不变量：令牌**不进 URL**（早期版本会把 token 拼上来，那时这条断言
        #    恰恰是「拼上了」。桥升级后拼进 URL = 主动把凭据留给代理日志）。
        assert _TOK not in conf["url"], (raw, conf["url"])
        assert conf["token"] == _TOK, (raw, conf)
        # 路由参数同样不许在这一步把畸形 URL 弄抛
        conf2 = acp.effective_config({"acp_url": raw, "acp_model": "m"})
        assert isinstance(conf2["url"], str), (raw, conf2)


def test_validate_拦下畸形地址并给具体人话():
    # 端点里粘着 token（老桥传法）时，畸形地址的报错也必须打码
    conf = acp.effective_config({"acp_url": f"ws://[::1/acp?token={_TOK}"})
    reason = acp._validate(conf)
    assert reason.startswith("ACP 端点地址非法"), reason
    assert "Invalid IPv6 URL" in reason, reason          # 把根因也带上
    assert _TOK not in reason and "token=***" in reason, reason


def test_连接测试_畸形地址返回人话而不是上抛_ValueError():
    out = _run(acp.test(None, {"acp_url": "ws://[::1/acp", "acp_token": _TOK,
                               "acp_cwd": str(BACKEND.parent)}))
    assert out["ok"] is False, out
    assert out["error"].startswith("ACP 端点地址非法"), out
    assert _TOK not in str(out), out


def test_stream_畸形地址产出_error_事件而不是上抛():
    conv, calls = _conv(), []
    events = _run(_drain(acp.stream(None, "问题", {
        "acp_url": "ws://[::1/acp", "acp_token": _TOK,
        "acp_cwd": str(BACKEND.parent), "system_prompt": "x"}, "c1")))
    assert len(events) == 1 and events[0]["type"] == "error", events
    assert events[0]["message"].startswith("ACP 端点地址非法"), events


def test_合法端点不会被新的解析校验误拒():
    """N3 新加的 ``urlsplit`` 校验只该拦**真的解析不了**的地址。"""
    for raw in ("ws://h:3079/acp", "wss://h/acp", "ws://[::1]:3079/acp",
                "ws://user@h/acp", "ws://h/acp/sub?x=1", "ws://h/acp?token=abc",
                "ws://127.0.0.1:3079/acp", "ws://h/acp[1]"):
        conf = acp.effective_config({"acp_url": raw, "acp_cwd": str(BACKEND.parent)})
        assert acp._validate(conf) == "", (raw, acp._validate(conf))


def test_连接_recv_非_JSON_帧变成_AcpError_而不是_JSONDecodeError():
    """离网：直接构造 ``_Connection`` 包一个假 ws，不碰网络。"""
    class _WS:
        def __init__(self, raw):
            self._raw = raw

        async def recv(self):
            return self._raw

        async def send(self, s):  # pragma: no cover
            raise AssertionError("不该发")

        async def close(self):
            pass

    for raw in ("{not json", "", "   ", "not-json-at-all", b"\xff\xfe"):
        conn = acp._Connection(_WS(raw))
        try:
            _run(conn.recv())
        except acp._AcpError as exc:
            assert "无法解析的帧" in str(exc), (raw, exc)
            assert exc.code is None, exc.code
            continue
        except Exception as exc:  # noqa: BLE001
            raise AssertionError(f"{raw!r} 抛的是 {type(exc).__name__}（该是 _AcpError）：{exc}")
        raise AssertionError(f"{raw!r} 居然解析成功了")


def test_坏帧在_prompt_期间冒泡成_AcpError():
    """坏帧不能被当成「正常结束」，也不能只是日志里一行。"""
    sess, conn = _session({"session/new": [_resp(AUTO, {"sessionId": "s-1"})]})
    _run(sess.open_session(None))
    conn._frames = [acp._AcpError("ACP 服务端发来了无法解析的帧：{garbage}")]
    try:
        _run(_drain(sess.prompt("hi")))
    except acp._AcpError as exc:
        assert "无法解析的帧" in str(exc), exc
        return
    raise AssertionError("坏帧必须冒泡成 _AcpError")


def test_open_session_遇到坏帧必须上抛_不许退化成新建():
    """观察 A 收窄后的契约：``_AcpError.code is None`` ⇒ 本地/传输故障 ⇒ **上抛**。

    ``_Connection.recv`` 把坏帧包成 ``code=None`` 的 ``_AcpError``；只有**服务端回的**
    带 code 的 JSON-RPC 错误才算「会话不可恢复」（对照用例：
    ``test_session_resume_失败_退化成_session_new_而不是把这一轮打死``）。
    🚨 底线：一次损坏帧不许被静默当成「会话过期了」从而新建会话 —— 那样异常只进
    ``log.info``，用户和排障的人都看不到。

    （更细的做法是给传输故障单独的异常类，见终审报告 A3；现行实现用 code 判别。）
    """
    sess, conn = _session({
        "session/resume": [acp._AcpError("ACP 服务端发来了无法解析的帧：{garbage}")],
        "session/new": [_resp(AUTO, {"sessionId": "s-fresh"})],
    })
    try:
        sid, resumed = _run(sess.open_session("s-old"))
    except acp._AcpError as exc:
        assert exc.code is None, exc.code
        assert conn.methods() == ["session/resume"], \
            f"坏帧必须直接上抛，不许再补发一个 session/new：{conn.methods()}"
        return
    raise AssertionError(f"坏帧必须上抛；实际返回 ({sid!r}, resumed={resumed})")


# ==================================================================
# 二十、终审哨兵：令牌**不许**落进 URL（N4 + 2026-10-21 桥更新）
# ==================================================================
def test_effective_config_令牌始终不进_URL():
    """🔌 桥更新后本模块改用 ``Authorization: Bearer`` 头 —— URL 里不许有 token。

    本模块**自己绝不**往 URL 里写 token；用户自己粘的 ``?token=`` 例外（那是给
    **老桥**留的口子，桥只认 query）。
    """
    conf = acp.effective_config({"acp_url": "ws://h/acp", "acp_token": _TOK})
    assert conf["url"] == "ws://h/acp", conf["url"]
    assert _TOK not in conf["url"], conf["url"]
    # 端点里本来就带 token（query 位置）时不重复拼，也不删
    conf = acp.effective_config({"acp_url": "ws://h/acp?token=preset#f", "acp_token": _TOK})
    assert conf["url"] == "ws://h/acp?token=preset", conf["url"]


def test_safe_url_对带_fragment_的_URL_打码且保留_fragment():
    # query 与 **fragment** 都要打码（观察 B 收窄）
    assert acp._safe_url(f"ws://h/acp?token={_TOK}#f") == "ws://h/acp?token=***#f"
    assert acp._safe_url(f"ws://h/acp?x=1&token={_TOK}#f") == "ws://h/acp?x=1&token=***#f"
    assert acp._safe_url(f"ws://h/acp#token={_TOK}") == "ws://h/acp#token=***"
    assert acp._safe_url(f"ws://h/acp?token={_TOK}#token=F") == "ws://h/acp?token=***#token=***"
    assert acp._safe_url(f"ws://h/acp#token=F&token=G") == "ws://h/acp#token=***&token=***"
    assert acp._safe_url("ws://h/acp?token=") == "ws://h/acp?token=***"
    assert _TOK not in acp._safe_url(f"ws://h/acp?token={_TOK}#token={_TOK}")
    # 没有 query / fragment 时原样返回（不做无谓的重渲染）
    assert acp._safe_url("ws://h/acp") == "ws://h/acp"
    assert acp._safe_url("ws://h/acp#f") == "ws://h/acp#f"
    # 非 token 参数一律不动（xtoken/TOKEN 都不是桥的凭据 —— 桥只读小写 token）
    assert acp._safe_url(f"ws://h/acp?xtoken={_TOK}") == f"ws://h/acp?xtoken={_TOK}"

    # 端点里带 ``#token=x`` 时：归一阶段会**丢掉 fragment**（它必让连接失败，见
    # ``test_effective_config_丢掉无意义的_fragment``），所以这里直接对**原始** URL
    # 调 ``_safe_url``，确认 query 与 fragment 两处都被打码。
    masked = acp._safe_url(f"ws://h/acp?token={_TOK}#token=x")
    assert _TOK not in masked and masked.endswith("#token=***"), masked
    # ⚠️ 边界（不构成凭据泄漏，故只注释、不钉死具体输出）：fragment 里 `?` 之后的
    #    token 不会被这条正则吃掉（它只认参数起始或 `&` 之后）——
    #    `_safe_url("ws://h/acp?token=Q#f?token=F")` → `...?token=***#f?token=F`。
    #    桥读的是 query 的 token，配置里的 token 也一定落在 query。


# ==================================================================
# 二十一、工作目录跨机报错 → 可照做的中文（18135b72 新增）
# ==================================================================
#: 云端跨机部署时用户踩到的真实报错（我在**真端点**上复现到同一句：
#: 只要 cwd 是 dsh-host 上不存在的路径，turn 就会以它失败 —— 且它**先于**
#: 「no API key」报错出现，所以这条路径在本机也打得通）。
_REAL_CWD_ERROR = ('Internal error: turn failed: working-directory: directory does not exist: '
                   '"/vol1/1000/同步库/python/项目/LedgerArk"')


def test_error_message_把工作目录报错翻成人话():
    conf = dict(CONF, cwd="/vol1/1000/同步库/python/项目/LedgerArk")
    msg = acp._error_message(acp._AcpError(_REAL_CWD_ERROR), conf)
    assert msg.startswith("工作目录在 dsh-host 上不存在"), msg
    assert conf["cwd"] in msg, msg                          # 点明是哪个目录
    assert "dsh-host" in msg, msg                           # 说清它在哪台机器上
    assert "不是 LedgerArk" in msg, msg                     # 排除「本机路径」的误解
    assert "/workspace" in msg and "/tmp" in msg, msg       # 给可照做的建议
    assert "directory does not exist" in msg, msg           # 原始英文报错必须留着
    assert _REAL_CWD_ERROR in msg, msg


def test_error_message_工作目录分支不会误吞别的报错():
    """只有命中 DSH **工作目录通道**标识（``working-directory``）的报错才翻译。

    这条是防「加了一条兜底翻译，把别的报错也吞进去」——那会让排障线索消失，
    而且会给出**错误的行动建议**（比不翻译更坏）。
    ⚠️ 其中两条（``tool: …`` / ``config …``）正是终审报告 ③⑦ 点出的**误判面**：
    收窄前它们会被错误归因到工作目录，现在必须走原文分支 —— 这两条是这次收窄的
    回归哨兵，别再放开。
    """
    conf = dict(CONF, cwd="/vol1/x")
    for text in (
        REAL_PROMPT_NO_CREDS_ERROR["message"],                            # ④ 没 LLM 凭据
        "Invalid params: cwd must be an absolute path: relative/x",       # ⑤ 参数不合法
        "ACP 服务端发来了无法解析的帧：{garbage}",                         # ⑥ 坏帧
        REAL_NOT_RESUMABLE_ERROR["message"],                              # 会话不可恢复
        "Invalid params",                                                 # 光秃秃的笼统话
        "Internal error: turn failed: tool: directory does not exist: /opt/foo",   # ③ 工具通道
        "session/new failed: config directory does not exist: /etc/dsh",  # ⑦ config 通道
        "Internal error: Working-Directory: Directory Does Not Exist",    # ⑧ 大小写变体
    ):
        msg = acp._error_message(acp._AcpError(text), conf)
        assert msg.startswith("DeepSeek Harness 报错："), (text, msg)
        assert "工作目录在 dsh-host 上不存在" not in msg, (text, msg)
        assert text in msg, "原文必须原样保留，否则排障线索没了"


def test_error_message_收窄后真实工作目录报错仍被翻译():
    """收窄的代价：万一 DSH 只回后半句就得回落英文 —— 所以这条正向用例是**底线**：
    真实报错（形如 ``turn failed: working-directory: directory does not exist: "…"``）
    必须仍然被翻译。② ``working-directory`` 通道的其它措辞也照翻（同一个通道，
    归因正确）；⑧ 大小写变体不翻 —— 那是刻意的：子串匹配区分大小写，
    失效时回落到英文原文（失败方向安全），好过为兼容大小写而放宽成误归因。
    """
    conf = dict(CONF, cwd="/vol1/1000/同步库/python/项目/LedgerArk")
    for text in (
        _REAL_CWD_ERROR,                                                  # ① 真实报错
        "Internal error: turn failed: working-directory: not a directory", # ② 同通道
        "turn failed: working-directory : directory does not exist: /x",   # 空白变体
    ):
        msg = acp._error_message(acp._AcpError(text), conf)
        assert msg.startswith("工作目录在 dsh-host 上不存在"), (text, msg)
        assert text in msg, (text, msg)          # 英文原文照附
    # ⑧ 大小写变体刻意不翻（设计取舍，见 docstring）
    upper = "Internal error: Working-Directory: Directory Does Not Exist"
    assert acp._error_message(acp._AcpError(upper), conf).startswith("DeepSeek Harness 报错：")


def test_error_message_工作目录分支不含明文令牌():
    conf = acp.effective_config({"acp_url": "ws://h/acp", "acp_token": _TOK,
                                 "acp_cwd": "/vol1/x"})
    msg = acp._error_message(acp._AcpError(_REAL_CWD_ERROR), conf)
    assert _TOK not in msg, msg


def test_stream_把工作目录报错翻成人话_落到_error_事件():
    """端到端（离网回放）：真端点那句报错经 ``stream()`` 变成用户能照做的中文。"""
    conv, calls = _conv(), []
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, {"sessionId": "s-1", "configOptions": []})],
        "session/prompt": [_err_frame(AUTO, -32603, _REAL_CWD_ERROR)],
    }))
    cfg = dict(_CFG, acp_cwd="/vol1/1000/同步库/python/项目/LedgerArk")
    with _with_fake_connect(conn), _with_stub_repos(conv, calls):
        events = _run(_drain(acp.stream(None, "问题", cfg, "c1")))
    errs = [e for e in events if e["type"] == "error"]
    assert len(errs) == 1, events
    assert errs[0]["message"].startswith("工作目录在 dsh-host 上不存在"), errs
    assert "directory does not exist" in errs[0]["message"], errs


def _test_conn():
    return FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, REAL_NEW_SESSION_RESULT)],
        "session/close": [_resp(AUTO, {})],
    }))


def test_连接测试_留空工作目录时把告警放在最前面():
    """🚨 真实约束：设置页只显示 ``reply`` 的**前 80 个字符**
    （``frontend/js/views/settings/ai.js``：``String(res.reply).slice(0, 80)``）。
    所以告警必须在**最前面** —— 放在后面等于没提示。
    """
    for cfg_cwd in ("", "   ", None, "  \t "):
        cfg = dict(_CFG)
        cfg["acp_cwd"] = cfg_cwd
        conn = _test_conn()
        with _with_fake_connect(conn):
            out = _run(acp.test(None, cfg))
        assert out["ok"] is True, (cfg_cwd, out)
        head = out["reply"][:80]
        assert head.startswith("⚠️"), (cfg_cwd, head)          # 最前面
        assert "工作目录留空" in head, (cfg_cwd, head)
        # 「留空 = 后端本机的哪个目录」要能看见，用户才知道该改什么
        assert str(BACKEND.parent) in out["reply"], (cfg_cwd, out["reply"])
        assert "session/close" in conn.methods(), conn.methods()


def test_连接测试_显式填了工作目录时不出现告警():
    for cwd in ("/tmp", str(BACKEND.parent), "/"):
        cfg = dict(_CFG)
        cfg["acp_cwd"] = cwd
        with _with_fake_connect(_test_conn()):
            out = _run(acp.test(None, cfg))
        assert out["ok"] is True, (cwd, out)
        assert out["reply"].startswith("ACP 已连接"), (cwd, out["reply"])
        assert "⚠️" not in out["reply"], (cwd, out["reply"])


def test_连接测试_留空工作目录的告警不含明文令牌():
    cfg = dict(_CFG)
    cfg["acp_cwd"] = ""
    cfg["acp_token"] = _TOK
    with _with_fake_connect(_test_conn()):
        out = _run(acp.test(None, cfg))
    assert out["ok"] is True, out
    assert _TOK not in str(out), out


# ==================================================================
# 二十二、🔌 桥插件更新（2026-10-21）：请求头鉴权 / 连接级模型路由 / 状态码分诊
#
# 这一节守的是「桥升级后客户端同步改了」的三件事。它们**全是静默失败**型：
#   · 令牌还被拼进 URL ⇒ 凭据进代理日志，功能却照常（没人会报错）；
#   · 路由只在第一轮带上 ⇒ 第二轮起**静默**换回默认模型（实测确认）；
#   · 401/403/503 一律说「token 不对」⇒ 用户照着错的方向改。
# ==================================================================
def _fake_websockets(kwarg_name: str):
    """造一个假 ``websockets`` 模块，``connect`` 的签名里带指定的头关键字名。

    真 ``websockets`` 13.x 只有 ``extra_headers``，14+ 改叫 ``additional_headers``；
    本仓库下限是 13.0，所以两种签名都必须能被 ``_header_kwarg`` 认出来。
    """
    seen: dict = {}

    @contextlib.asynccontextmanager
    async def connect(uri, **kwargs):
        seen["uri"] = uri
        seen["kwargs"] = kwargs

        class _WS:
            async def close(self) -> None:  # pragma: no cover —— _connect 不调它
                pass

        yield _WS()

    connect.__signature__ = inspect.Signature([       # type: ignore[attr-defined]
        inspect.Parameter("uri", inspect.Parameter.POSITIONAL_OR_KEYWORD),
        inspect.Parameter(kwarg_name, inspect.Parameter.VAR_KEYWORD),
    ])
    return SimpleNamespace(connect=connect), seen


async def _enter_connect(conf: dict) -> None:
    async with acp._connect(conf):
        pass


def test_connect_把令牌放进_Authorization_头_而不是_URL():
    for kwarg in ("additional_headers", "extra_headers"):
        module, seen = _fake_websockets(kwarg)
        saved = acp.websockets
        acp.websockets = module
        try:
            _run(_enter_connect(acp.effective_config(
                {"acp_url": "ws://h/acp", "acp_token": _TOK})))
        finally:
            acp.websockets = saved

        assert seen["uri"] == "ws://h/acp", seen
        assert _TOK not in seen["uri"], "令牌绝不许出现在 URL 上（会进代理日志）"
        assert seen["kwargs"][kwarg] == {"Authorization": f"Bearer {_TOK}"}, (kwarg, seen)
        assert seen["kwargs"]["max_size"] == acp._MAX_FRAME, seen


def test_connect_没配令牌时不发_Authorization_头():
    module, seen = _fake_websockets("additional_headers")
    saved = acp.websockets
    acp.websockets = module
    try:
        _run(_enter_connect(acp.effective_config({"acp_url": "ws://h/acp"})))
    finally:
        acp.websockets = saved
    assert "additional_headers" not in seen["kwargs"], seen
    assert "extra_headers" not in seen["kwargs"], seen


def test_connect_端点里已有_token_时以端点为准_不发头():
    """🚨 桥实现**头优先**（与它自己的注释/设置页说明相反）。

    端点里粘了非空 ``?token=`` 多半是给**只认 query 的老桥**用的 —— 这时再发头，
    一旦两者不同，头会把用户手里那条**能用**的凭证顶掉、报 401，而用户看不出原因。
    ⇒ 端点里的 token 优先：本模块就不发头了。
    """
    saved = acp.websockets
    module, seen = _fake_websockets("additional_headers")
    acp.websockets = module
    try:
        _run(_enter_connect(acp.effective_config(
            {"acp_url": f"ws://h/acp?token={_TOK}", "acp_token": "field-token"})))
    finally:
        acp.websockets = saved
    assert "additional_headers" not in seen["kwargs"], seen
    assert seen["uri"] == f"ws://h/acp?token={_TOK}", seen

    # 空值的 ?token= 不算「端点带了凭据」⇒ 仍然走请求头
    module, seen = _fake_websockets("additional_headers")
    acp.websockets = module
    try:
        _run(_enter_connect(acp.effective_config(
            {"acp_url": "ws://h/acp?token=", "acp_token": _TOK})))
    finally:
        acp.websockets = saved
    assert seen["kwargs"]["additional_headers"] == {"Authorization": f"Bearer {_TOK}"}, seen


def test_header_kwarg_按签名选_否则会_TypeError():
    for name in ("additional_headers", "extra_headers"):
        module, _ = _fake_websockets(name)
        assert acp._header_kwarg(module.connect) == name, name
    # 签名里两个都没有（拿不到信息）⇒ 回落到旧名，而不是抛
    assert acp._header_kwarg(lambda **kw: None) == "extra_headers"


def test_model_pair_解析_JSON_字符串_而不是照抄整串():
    assert acp._model_pair(REAL_NEW_SESSION_RESULT) == ("deepseek-official",
                                                        "deepseek-v4-flash")
    assert acp._model_pair(None) is None
    assert acp._model_pair({"configOptions": []}) is None
    # 没有 model 项 / 值不是 JSON 对 ⇒ 返回 None（调用方据此**不比对**，不许瞎猜）
    assert acp._model_pair({"configOptions": [
        {"id": "reasoning_effort", "currentValue": "high"}]}) is None
    assert acp._model_pair({"configOptions": [
        {"id": "model", "currentValue": "not-json"}]}) is None
    assert acp._model_pair({"configOptions": [
        {"id": "model", "currentValue": '["only-one"]'}]}) is None


def test_handshake_error_按状态码分诊并带上对端说明():
    e401 = acp._handshake_error(_fake_invalid_status(401, b"authentication required"))
    assert "认证失败" in e401 and "authentication required" in e401, e401
    assert "Bearer" in e401 and "?token=" in e401, e401

    e403 = acp._handshake_error(
        _fake_invalid_status(403, b"model not allowed: agent2api/GLM-5.2"))
    assert "模型路由" in e403, e403
    assert "model not allowed: agent2api/GLM-5.2" in e403, e403
    assert "allowedModels" in e403, e403

    e503 = acp._handshake_error(_fake_invalid_status(503, b"too many connections"))
    assert "并发连接数" in e503 and "too many connections" in e503, e503

    # 未知状态码回落通用话术，但仍带上对端说明
    e418 = acp._handshake_error(_fake_invalid_status(418, b"teapot"))
    assert "拒绝握手" in e418 and "teapot" in e418, e418


def test_handshake_error_缺_body_时不许抛():
    """测试里的假响应没有 ``body``；真响应也可能为空 —— 读取必须容错。"""
    for code in (401, 403, 503, 500):
        out = acp._handshake_error(_fake_invalid_status(code))
        assert isinstance(out, str) and out, (code, out)


def test_handshake_error_403_区分配了路由与没配路由():
    """🚨 403 有个**指错方向**的变体：客户端一句路由都不带时，桥照样拿**部署默认
    路由**去查 ``allowedModels``（源码 ``requestedRoute`` 255-263）——「我没填模型啊」
    也会吃 403，根因在桥的白名单，不在设置页那两个空字段。
    """
    exc = _fake_invalid_status(403, b"model not allowed: agent2api/GLM-5.2")
    full = acp._handshake_error(exc, {"provider": "agent2api", "model": "GLM-5.2"})
    assert "请求的路由 agent2api/GLM-5.2" in full, full
    no_route = acp._handshake_error(exc, {"provider": "", "model": ""})
    assert "部署默认" in no_route, no_route
    assert "不填" in no_route, no_route
    half = acp._handshake_error(exc, {"provider": "agent2api", "model": ""})
    assert "半截路由" in half, half
    # 不传 conf 时不许武断地说「你没配路由」（说错方向比不说更糟）
    generic = acp._handshake_error(exc)
    assert "allowedModels" in generic, generic
    assert "没有**指定" not in generic, generic


def test_handshake_error_401_说清头与端点_token_的优先关系():
    out = acp._handshake_error(_fake_invalid_status(401, b"authentication required"))
    assert "Bearer" in out, out
    assert "以它为准" in out, out
    # 修好的**动作**也要给出来：端点里那条 token 是旧的/错的时该删掉它
    assert "删掉" in out, out


def test_sync_model_route_一致时不发任何请求():
    sess, conn = _session()
    sess._session_id = "s-1"
    sess.session_result = REAL_NEW_SESSION_RESULT      # deepseek-official/deepseek-v4-flash
    assert _run(sess.sync_model_route("deepseek-official", "deepseek-v4-flash")) == ""
    assert conn.sent == [], conn.sent


def test_sync_model_route_没有会话身份时什么都不发():
    sess, conn = _session()
    assert _run(sess.sync_model_route("a", "b")) == ""
    assert conn.sent == [], conn.sent


def test_sync_model_route_不一致时用会话级开关纠偏():
    """🚨 这是本节的**核心**：ACP 的模型路由不随会话持久化，恢复出的会话会回落。

    实测（2026-10-21）：带 ``?provider=&model=`` 新建 = 指定模型；不带路由恢复同一
    会话 = 部署默认。所以每一轮都要重发参数，并在会话层再校对一次。
    """
    sess, conn = _session()
    sess._session_id = "s-1"
    sess.session_result = REAL_NEW_SESSION_RESULT
    conn.on_send = _reactive({"session/set_config_option": [_resp(AUTO, {
        "configOptions": [{"id": "model", "category": "model",
                           "currentValue": '["agent2api","GLM-5.2"]'}]})]})

    assert _run(sess.sync_model_route("agent2api", "GLM-5.2")) == ""

    req = conn.sent[0]
    assert req["method"] == "session/set_config_option", req
    assert req["params"]["sessionId"] == "s-1", req
    assert req["params"]["configId"] == "model", req
    # value 必须是 **JSON 字符串**（实测形状就是字符串，不是数组）
    assert isinstance(req["params"]["value"], str), req
    assert json.loads(req["params"]["value"]) == ["agent2api", "GLM-5.2"], req
    # 纠偏成功后 session_result 要跟着更新，否则下一轮比对会用旧的（永远不一致）
    assert acp._model_pair(sess.session_result) == ("agent2api", "GLM-5.2"), sess.session_result


def test_sync_model_route_纠偏失败不上抛_只回一句说明():
    """模型不对**不是**「把整轮回答打死」的理由 —— 只回报一句，让调用方记日志/展示。"""
    sess, conn = _session()
    sess._session_id = "s-1"
    sess.session_result = REAL_NEW_SESSION_RESULT
    conn.on_send = _reactive({"session/set_config_option": [
        _err_frame(AUTO, -32602, 'Invalid params: unknown model option: ["a","b"]')]})

    note = _run(sess.sync_model_route("a", "b"))       # 不抛 = 通过
    assert note.startswith("模型路由纠偏失败"), note
    assert "unknown model option" in note, note


def test_连接测试_配了路由时把生效模型纠到位并汇报():
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        # 对端没按 URL 参数路由（老桥会整个忽略它们）⇒ 建出来的会话仍是默认模型
        "session/new": [_resp(AUTO, REAL_NEW_SESSION_RESULT)],
        "session/set_config_option": [_resp(AUTO, {
            "configOptions": [{"id": "model", "category": "model",
                               "currentValue": '["agent2api","GLM-5.2"]'}]})],
        "session/close": [_resp(AUTO, {})],
    }))
    cfg = dict(_CFG, acp_provider="agent2api", acp_model="GLM-5.2", acp_cwd="/tmp")
    with _with_fake_connect(conn):
        out = _run(acp.test(None, cfg))

    assert out["ok"] is True, out
    assert "session/set_config_option" in conn.methods(), conn.methods()
    assert "模型 GLM-5.2（agent2api）" in out["reply"], out["reply"]
    assert "⚠️" not in out["reply"], out["reply"]


def test_连接测试_路由纠偏失败时把告警放在最前面():
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, REAL_NEW_SESSION_RESULT)],
        "session/set_config_option": [
            _err_frame(AUTO, -32602, "model not allowed: agent2api/GLM-5.2")],
        "session/close": [_resp(AUTO, {})],
    }))
    cfg = dict(_CFG, acp_provider="agent2api", acp_model="GLM-5.2", acp_cwd="/tmp")
    with _with_fake_connect(conn):
        out = _run(acp.test(None, cfg))

    assert out["ok"] is True, out       # 只是「模型没生效」，连接本身是通的
    head = out["reply"][:80]            # 设置页只显示前 80 字符
    assert head.startswith("⚠️"), head
    assert "模型路由" in head, head


def test_连接测试_路由校验超时也要关掉一次性会话():
    """🚨 路由校验是新增的一步 I/O：它超时/炸掉都不能让 ``session/close`` 被跳过
    —— 那会在 dsh-host 上留孤儿会话，而「测试连接不留孤儿」是既有纪律。

    ``FakeConn`` 在脚本播完后**立刻**抛 ``TimeoutError``（不真等），所以这条很快。
    """
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/new": [_resp(AUTO, {"sessionId": "s-1", "configOptions": []})],
        "session/set_config_option": [],          # 对端从此不说话 ⇒ 帧超时
        "session/close": [_resp(AUTO, {})],
    }))
    cfg = dict(_CFG, acp_provider="a", acp_model="b")
    with _with_fake_connect(conn):
        out = _run(acp.test(None, cfg))

    assert out["ok"] is False and "超时" in out["error"], out
    assert "session/close" in conn.methods(), conn.methods()


def _stream_with_route(conn, cfg, conv, calls):
    """跑一轮 stream()，并**记录**真正传给 ``_connect`` 的 conf（URL 上有没有路由）。"""
    captured: list[dict] = []

    @contextlib.asynccontextmanager
    async def fake(conf):
        captured.append(conf)
        yield conn

    saved = acp._connect
    acp._connect = fake
    try:
        with _with_stub_repos(conv, calls):
            _run(_drain(acp.stream(None, "问题", cfg, "c1")))
    finally:
        acp._connect = saved
    return captured


def test_stream_恢复会话时也重发路由参数_并在会话层纠偏():
    """🚨 静默失败哨兵：只在第一轮带路由 ⇒ 第二轮起跑在**默认模型**上，无人察觉。"""
    conv, calls = _conv(), []
    conv["frameworkSessions"]["deepseek_harness"] = "s-old"
    conn = FakeConn([], on_send=_reactive({
        "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
        "session/resume": [_resp(AUTO, REAL_RESUME_RESULT)],      # 恢复出来是默认模型
        "session/set_config_option": [_resp(AUTO, {
            "configOptions": [{"id": "model", "category": "model",
                               "currentValue": '["agent2api","GLM-5.2"]'}]})],
        "session/prompt": [_resp(AUTO, {"stopReason": "end_turn"})],
    }))
    captured = _stream_with_route(
        conn, dict(_CFG, acp_provider="agent2api", acp_model="GLM-5.2"), conv, calls)

    assert len(captured) == 1, captured
    assert captured[0]["url"].endswith("provider=agent2api&model=GLM-5.2"), captured[0]["url"]
    assert _TOK not in captured[0]["url"], captured[0]["url"]
    methods = conn.methods()
    assert "session/resume" in methods, methods
    assert "session/set_config_option" in methods, \
        f"恢复出的会话与配置模型不符时必须纠偏，否则静默跑在默认模型上：{methods}"
    assert methods.index("session/resume") < methods.index("session/set_config_option"), methods
    assert "session/prompt" in methods, methods


def test_stream_没配路由或路由已一致时不发会话级切换():
    for cfg_patch, value in (({}, '["deepseek-official","deepseek-v4-flash"]'),
                             ({"acp_provider": "deepseek-official",
                               "acp_model": "deepseek-v4-flash"},
                              '["deepseek-official","deepseek-v4-flash"]')):
        conv, calls = _conv(), []
        conn = FakeConn([], on_send=_reactive({
            "initialize": [_resp(AUTO, REAL_INIT_RESULT)],
            "session/new": [_resp(AUTO, {
                "sessionId": "s-new",
                "configOptions": [{"id": "model", "category": "model",
                                   "currentValue": value}]})],
            "session/prompt": [_resp(AUTO, {"stopReason": "end_turn"})],
        }))
        _stream_with_route(conn, dict(_CFG, **cfg_patch), conv, calls)
        assert "session/set_config_option" not in conn.methods(), (cfg_patch, conn.methods())


# ==================================================================
# 独立跑法（与 pytest 双轨）
# ==================================================================
_STANDALONE = [
    test_initialize_发整数协议版本_并解析真实响应,
    test_initialize_收到错误帧时抛_AcpError_并带_code,
    test_session_new_带_mcpServers_空数组_并能解析_sessionId,
    test_session_new_没返回_sessionId_时明确报错,
    test_session_resume_成功_用存下来的_id_而不是响应里的,
    test_session_resume_失败_退化成_session_new_而不是把这一轮打死,
    test_会话建立期间到达的权限请求_就地应答_不把请求吊死,
    test_agent_message_chunk_映射成_content_delta,
    test_agent_thought_chunk_映射成_thinking,
    test_空文本块的_chunk_不产出空事件,
    test_content_为块数组时拼接_不丢内容,
    test_tool_call_映射成_tool_start_并把_toolCallId_记进映射表,
    test_tool_call_的_rawInput_非字典时_降级成空字典_仍产出事件,
    test_tool_call_update_用真实形状的嵌套_content_且_success_为真,
    test_tool_call_update_status_failed_时_success_为假,
    test_tool_call_update_没有_content_时_用_status_兜底_不丢事件,
    test_tool_call_update_缺少前置_tool_call_时_名字降级但不丢事件,
    test_图片结果不丢_也不吐_base64,
    test_不认识的_sessionUpdate_被忽略_但不报错,
    test_非_session_update_的通知被忽略,
    test_别的会话的更新被丢弃,
    test_content_text_覆盖真服务会发出的块类型,
    test_content_text_对非文本块给可读占位_而不是返回空,
    test_权限请求_allow_选_allow_once,
    test_权限请求_reject_选_reject_once,
    test_权限请求_选项为空时_回_cancelled_而不是不回,
    test_权限请求_选项缺_kind_时_按位置兜底,
    test_未知客户端方法回_32601_不允许沉默,
    test_prompt_事件按到达顺序流出_并以响应收尾,
    test_prompt_请求带_sessionId_与文本块,
    test_prompt_收到_error_帧时抛_AcpError_带上真服务的原话,
    test_prompt_stopReason_不是_end_turn_时产出_status,
    test_prompt_stopReason_是_end_turn_或缺席时不产出噪声_status,
    test_prompt_期间的权限请求被应答_且产出权限_status,
    test_会话建立期间攒下的通知在_prompt_开头吐出,
    test_对端不说话时按帧超时_不允许静默挂死,
    test_effective_config_http_归一成_ws,
    test_effective_config_https_归一成_wss,
    test_effective_config_无_scheme_补_ws,
    test_effective_config_令牌不进_URL_只留在_conf,
    test_effective_config_URL_里已有_token_时不重复拼也不删,
    test_effective_config_已有查询串时用_and_连接路由参数,
    test_effective_config_路由参数转义_不破坏_query,
    test_effective_config_只填一半路由时只拼一半,
    test_effective_config_配置路由替换端点里粘的同名参数,
    test_effective_config_丢掉无意义的_fragment,
    test_effective_config_approval_非法值回落_allow_大小写归一,
    test_effective_config_timeout_非法值回落_且有下限,
    test_effective_config_cwd_留空取仓库根,
    test_validate_能跑时返回空串,
    test_validate_空端点,
    test_validate_非_ws_协议被拒,
    test_validate_相对路径的工作目录被拒,
    test_validate_不存在的绝对路径必须通过_存在性归对端,
    test_validate_缺少_websockets_依赖时给人话,
    test_error_message_把底层异常翻成人话,
    test_error_message_异常分支顺序_子类必须排在父类前面,
    test_error_message_连接失败文案不含明文令牌,
    test_safe_url_只给_token_打码_其余原样,
    test_safe_url_也能给异常文本里的_URI_打码,
    test_连接测试_成功时汇报_agent_与模型,
    test_连接测试_端点没配时直接失败_不尝试连接,
    test_连接测试_协议错误时返回人话而不是抛出去,
    test_连接测试_超时返回人话,
    test_error_text_把_data_里的字段级细节一起带上,
    test_error_text_没有_data_时保持干净,
    test_error_text_对超长_data_截断_对不可序列化_data_不炸,
    test_initialize_错误帧的字段细节能到达用户,
    test_close_session_发请求_并在超时里独立兜底,
    test_close_session_没有会话身份时什么都不发,
    test_close_session_失败一律吞掉_不影响结论,
    test_连接测试_成功路径会关闭一次性会话,
    test_连接测试_close_失败也算成功_不把结果染红,
    test_连接测试_各异常都有对应人话,
    test_连接测试_错路径给的是可照做的中文提示,
    test_连接测试_失败文案不含明文令牌,
    test_未知客户端方法在_prompt_期间不产_permission_状态,
    test_真权限请求在_prompt_期间才产_permission_状态,
    test_answer_request_的返回值就是_是否真的授权了,
    test_pump_会话身份未建立时丢弃通知,
    test_pump_会话身份已建立后通知进_inbox,
    test_stream_initialize_期间的通知不会漏进本轮回答,
    test_stream_第一轮_建会话_产出正文_并按_runner_契约落库,
    test_stream_第二轮_恢复既有会话_不重复写_session_id_也不重复灌历史,
    test_stream_恢复失败时_新建会话_且把历史补进任务_不静默失忆,
    test_stream_ACP_报错时_翻成_error_事件_而不是抛出去,
    test_stream_帧超时时_翻成超时_error_事件,
    test_stream_端点没配时_只产_error_事件_不连网,
    test_stream_配置缺_system_prompt_时_也必须变成_error_事件不许炸穿,
    test_stream_上游取会话失败时_翻成_error_事件_不许上抛,
    test_build_task_分节清晰_含系统提示_上下文_本次任务与风格约束,
    test_build_task_注入上下文并按上限截断,
    test_build_task_上下文构建失败时_继续跑_不挡住对话,
    test_build_task_灌历史时排除本次消息_并限制条数,
    test_build_task_不灌历史时_没有历史分节,
    test_注册表条目与_acp_模块自洽,
    test_configured_判据只看端点_且认环境变量兜底,
    test_llm_get_ai_config_的键名与_effective_config_逐一对齐,
    test_dsh_旧驱动已删除_不留下双实现,
    test_configured_在缺_websockets_时为假_并给出依赖话术,
    test_reason_for_端点为空时提示带上当前值,
    test_cwd_字段提示写明是_dsh_host_那一端的目录,
    test_validate_非_ws_端点文案不含明文令牌,
    test_error_message_握手失败文案不含明文令牌,
    test_safe_url_兜底分支保留_URI_后面的解释文字,
    test_连接测试_握手失败文案不含明文令牌,
    test_所有把令牌写进文案的路径_离线全扫一遍,
    test_safe_url_对畸形_URL_的兜底也打码,
    test_effective_config_对畸形_URL_不抛,
    test_validate_拦下畸形地址并给具体人话,
    test_连接测试_畸形地址返回人话而不是上抛_ValueError,
    test_stream_畸形地址产出_error_事件而不是上抛,
    test_合法端点不会被新的解析校验误拒,
    test_连接_recv_非_JSON_帧变成_AcpError_而不是_JSONDecodeError,
    test_坏帧在_prompt_期间冒泡成_AcpError,
    test_open_session_遇到坏帧必须上抛_不许退化成新建,
    test_effective_config_令牌始终不进_URL,
    test_safe_url_对带_fragment_的_URL_打码且保留_fragment,
    test_error_message_把工作目录报错翻成人话,
    test_error_message_工作目录分支不会误吞别的报错,
    test_error_message_收窄后真实工作目录报错仍被翻译,
    test_error_message_工作目录分支不含明文令牌,
    test_stream_把工作目录报错翻成人话_落到_error_事件,
    test_连接测试_留空工作目录时把告警放在最前面,
    test_连接测试_显式填了工作目录时不出现告警,
    test_连接测试_留空工作目录的告警不含明文令牌,
    # —— 二十二、桥插件更新（2026-10-21）——
    test_connect_把令牌放进_Authorization_头_而不是_URL,
    test_connect_没配令牌时不发_Authorization_头,
    test_connect_端点里已有_token_时以端点为准_不发头,
    test_header_kwarg_按签名选_否则会_TypeError,
    test_model_pair_解析_JSON_字符串_而不是照抄整串,
    test_handshake_error_按状态码分诊并带上对端说明,
    test_handshake_error_403_区分配了路由与没配路由,
    test_handshake_error_401_说清头与端点_token_的优先关系,
    test_handshake_error_缺_body_时不许抛,
    test_sync_model_route_一致时不发任何请求,
    test_sync_model_route_没有会话身份时什么都不发,
    test_sync_model_route_不一致时用会话级开关纠偏,
    test_sync_model_route_纠偏失败不上抛_只回一句说明,
    test_连接测试_配了路由时把生效模型纠到位并汇报,
    test_连接测试_路由纠偏失败时把告警放在最前面,
    test_连接测试_路由校验超时也要关掉一次性会话,
    test_stream_恢复会话时也重发路由参数_并在会话层纠偏,
    test_stream_没配路由或路由已一致时不发会话级切换,
]


def main() -> int:
    print("=" * 62)
    print("  ACP over WebSocket 驱动单测（app/modules/ai_assistant/services/acp.py）")
    print("  —— 全部离网：替换 acp._connect，回放真实形状的 ACP 帧")
    print("=" * 62)
    passed = 0
    failed: list[str] = []
    for fn in _STANDALONE:
        try:
            fn()
            passed += 1
            print(f"  ✅ {fn.__name__}")
        except Exception as exc:  # noqa: BLE001 —— 独立跑法要把任何异常都报成红色
            failed.append(f"{fn.__name__} —— {type(exc).__name__}: {exc}")
            print(f"  ❌ {fn.__name__} —— {type(exc).__name__}: {exc}")
    print()
    print("=" * 62)
    print(f"  通过 {passed} 项 / 失败 {len(failed)} 项")
    if _NET_TRIPWIRE:
        failed.append(f"不碰网络纪律被破坏：真实建连 {len(_NET_TRIPWIRE)} 次")
    else:
        print("  离网纪律：本文件全程未调用 websockets.connect ✅")
    print("=" * 62)
    if failed:
        for item in failed:
            print(f"  ✗ {item}")
        print("FAILED")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())