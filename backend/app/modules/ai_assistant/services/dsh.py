"""DeepSeek Harness 框架驱动：把 ``dsh --profile headless --json`` 当 Agent 跑。

为什么走子进程
--------------
DSH 的完整能力（模型、工具、安全策略、会话持久化）都在它自己的运行时里，
没有可供外部直接调用的公开 HTTP 契约。但它提供了**官方的一次性任务模式**
（``dsh-headless`` 包）：一条命令、一份 NDJSON 事件流、`--session-id` 续接会话。
对「把整个 agent 当框架用」这个诉求，这是最稳的接入面。

事件映射（dsh → 本模块的 SSE 事件）
-----------------------------------
dsh 的 NDJSON 事件（字段取自 dsh-headless 的 json-stream 投影）：
    {"type":"session","sessionId","cwd"}
    {"type":"status","phase":"turn_start|step_start|step_end|turn_end",...}
    {"type":"thinking","text"}
    {"type":"text","text"}
    {"type":"tool_call","callId","tool","input"}
    {"type":"tool_result","callId","status","result"}
    {"type":"final","text"}
    {"type":"error","message"}

映射到前端已有的协议，前端因此**不用区分**框架：
    session      → session_id（记到会话上，下次 --session-id 续接）
    status       → status（驱动「正在思考…」提示）
    thinking     → thinking（推理文本，UI 折叠展示）
    text         → content_delta
    tool_call    → tool_start（记 callId→工具名，供 tool_result 关联）
    tool_result  → tool_result
    final        → content_delta（仅在整轮没收到任何 text 时兜底）
    error        → error

⚠️ 任务用 **stdin** 传，不用位置参数：账本上下文可能很长，argv 会撞 ARG_MAX。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, AsyncIterator

from ....core.config import BACKEND_DIR
from ....repositories.repos import Repositories
from ..domain.context import build_context, context_to_text

log = logging.getLogger("ledger.ai.dsh")

#: 单行事件上限保护（dsh 自己封顶 32KiB；这里只做防御性截断）
_MAX_LINE = 128 * 1024


def _default_cwd() -> str:
    """dsh 的工作目录：留空则用 LedgerArk 仓库根。"""
    return str(BACKEND_DIR.parent)


async def _run_subprocess(message: str, dsh_session_id: str | None,
                          cfg: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    """低层：跑一次 dsh 子进程，产出与 HTTP 框架**同构**的事件。

    ⚠️ 它**不管会话**（不读不写 conversation）—— 那是 ``stream()`` 的活。
    这样子进程驱动可以脱离账本独立测试。
    """
    cmd = (cfg.get("dsh_command") or "dsh").strip()
    profile = (cfg.get("dsh_profile") or "headless").strip()
    cwd = (cfg.get("dsh_cwd") or "").strip() or _default_cwd()
    timeout = float(cfg.get("dsh_timeout") or 600)

    if not os.path.isdir(cwd):
        yield {"type": "error", "message": f"DSH 工作目录不存在：{cwd}"}
        yield {"type": "done"}
        return

    argv = [cmd, "--profile", profile, "--json"]
    if dsh_session_id:
        argv += ["--session-id", dsh_session_id]

    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=os.environ.copy(),
        )
    except FileNotFoundError:
        yield {"type": "error", "message": f"找不到可执行文件：{cmd}（请检查 dsh 是否已安装）"}
        yield {"type": "done"}
        return
    except Exception as exc:  # noqa: BLE001
        yield {"type": "error", "message": f"启动 dsh 失败：{exc}"}
        yield {"type": "done"}
        return

    # stderr 边读边攒（诊断用；不往 stdout 混）
    stderr_buf: list[str] = []

    async def _drain_stderr() -> None:
        try:
            while True:
                raw = await proc.stderr.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    stderr_buf.append(line)
                    if len(stderr_buf) > 200:
                        del stderr_buf[:100]
        except Exception:  # noqa: BLE001
            pass

    stderr_task = asyncio.ensure_future(_drain_stderr())

    # 把任务写进 stdin 并关闭
    try:
        assert proc.stdin is not None
        proc.stdin.write(message.encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("dsh stdin 写入失败：%s", exc)

    saw_text = False
    call_names: dict[str, str] = {}
    timed_out = False

    async def _consume() -> AsyncIterator[dict[str, Any]]:
        nonlocal saw_text
        assert proc.stdout is not None
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            if len(raw) > _MAX_LINE:
                raw = raw[:_MAX_LINE]
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue  # dsh 的诊断行（若有）不当作事件
            t = ev.get("type")
            if t == "session":
                sid = ev.get("sessionId") or ""
                if sid:
                    yield {"type": "session_id", "id": sid}
            elif t == "status":
                yield {"type": "status", "phase": ev.get("phase") or "", "raw": ev}
            elif t == "thinking":
                yield {"type": "thinking", "text": ev.get("text") or ""}
            elif t == "text":
                saw_text = True
                yield {"type": "content_delta", "content": ev.get("text") or ""}
            elif t == "tool_call":
                name = ev.get("tool") or ""
                call_names[ev.get("callId") or ""] = name
                yield {"type": "tool_start", "name": name,
                       "arguments": ev.get("input") if isinstance(ev.get("input"), dict) else {}}
            elif t == "tool_result":
                name = call_names.get(ev.get("callId") or "", "")
                ok = (ev.get("status") or "completed") != "error"
                res = ev.get("result")
                if not isinstance(res, str):
                    res = json.dumps(res, ensure_ascii=False)
                yield {"type": "tool_result", "name": name,
                       "result": {"success": ok, "summary": (res or "")[:400],
                                  "data": (res or "")[:4000]}}
            elif t == "final":
                # 若整轮从未出现 text（例如只有工具输出），用 final 兜底
                if not saw_text:
                    text = ev.get("text") or ""
                    if text:
                        saw_text = True
                        yield {"type": "content_delta", "content": text}
            elif t == "error":
                yield {"type": "error", "message": ev.get("message") or "dsh 运行出错"}

    try:
        agen = _consume()
        while True:
            try:
                ev = await asyncio.wait_for(agen.__anext__(), timeout=timeout)
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                timed_out = True
                yield {"type": "error",
                       "message": f"dsh 运行超时（{int(timeout)} 秒）。Agent 任务可能较慢，"
                                  f"可在设置里调大「单次超时」。"}
                break
            yield ev
    finally:
        if timed_out:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        try:
            rc = await asyncio.wait_for(proc.wait(), timeout=10)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            rc = await proc.wait()
        stderr_task.cancel()
        if rc and rc != 0:
            tail = " | ".join(stderr_buf[-3:])[:600]
            yield {"type": "error",
                   "message": f"dsh 退出码 {rc}" + (f"：{tail}" if tail else "")}
        yield {"type": "done"}


async def test(repos: Repositories, cfg: dict[str, Any]) -> dict[str, Any]:
    """连通性测试（框架契约：与其他框架同签名 ``(repos, cfg)``）。

    **刻意不跑真实任务** —— 那会消耗模型额度、还可能读写文件，不该由
    「测试连接」这个按钮触发。只验证「命令能起、profile 能解析」：
    用 ``--help``，它按设计不执行任何任务。
    """
    cmd = (cfg.get("dsh_command") or "dsh").strip()
    profile = (cfg.get("dsh_profile") or "headless").strip()
    cwd = (cfg.get("dsh_cwd") or "").strip() or _default_cwd()
    try:
        proc = await asyncio.create_subprocess_exec(
            cmd, "--profile", profile, "--help",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            cwd=cwd if os.path.isdir(cwd) else None, env=os.environ.copy(),
        )
        out, err = await asyncio.wait_for(proc.communicate(), timeout=60)
    except FileNotFoundError:
        return {"ok": False, "error": f"找不到可执行文件：{cmd}（请检查 dsh 是否已安装）"}
    except asyncio.TimeoutError:
        return {"ok": False, "error": "dsh --help 超时（60 秒）"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"启动 dsh 失败：{exc}"}

    if proc.returncode == 0:
        first = (out.decode("utf-8", "replace").splitlines() or [""])[0]
        return {"ok": True, "reply": f"dsh 就绪（profile={profile}）：{first[:80]}"}
    tail = (err.decode("utf-8", "replace") or out.decode("utf-8", "replace")).strip()[-400:]
    return {"ok": False, "error": f"dsh 退出码 {proc.returncode}：{tail}"}


# ------------------------------------------------------------------
# 会话感知入口（框架契约：与 openai_runner.stream 同签名）
# ------------------------------------------------------------------
#: 注入 dsh 任务里的账本上下文上限（防超长 prompt；dsh 事件行自己还有 32KiB 封顶）
_CONTEXT_LIMIT = 12000
#: 注入的对话历史条数上限（dsh 自带会话记忆，这里只在它还没有会话身份时兜底）
_HISTORY_LIMIT = 8
#: 本框架在会话元数据里的分仓名
FRAMEWORK_ID = "deepseek_harness"


def _build_task(cfg: dict[str, Any], ctx: dict[str, Any], conv: dict[str, Any] | None,
                message: str) -> str:
    """把「系统提示词 + 账本上下文 + 对话历史 + 本次消息」拼成 dsh 的一次性任务。

    ⚠️ 与 OpenAI 框架的差别：那边上下文走 system role，这边只能塞进任务文本 ——
    dsh 的 one-shot 模式只吃一个 task。所以要用**清晰的分节**让它分得清
    「指令」「上游背景」「本次问题」，否则它会把账本摘要当成任务去执行。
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

    # 若这个会话还没有 dsh 侧身份，就把历史补上，让它有连续感
    if conv and not (conv.get("frameworkSessions") or {}).get(FRAMEWORK_ID):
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


async def stream(repos: Repositories, message: str, cfg: dict[str, Any],
                 conv_id: str) -> AsyncIterator[dict[str, Any]]:
    """框架契约：跑一轮 dsh，产出内容类事件（会话生命周期由 orchestrator 负责）。"""
    from . import conversation

    ctx = build_context(repos)
    conv = conversation.get_conversation(repos, conv_id)
    # 该会话在这个框架下的外部身份（分仓存，换框架不串）
    fw_session = conversation.get_framework_session(repos, conv_id, FRAMEWORK_ID)
    task = _build_task(cfg, ctx, conv, message)

    assistant_parts: list[str] = []
    async for ev in _run_subprocess(task, fw_session, cfg):
        etype = ev.get("type")
        if etype == "session_id":
            # 记住 dsh 侧会话 id，下一轮用它 --session-id 续接（前端不需要知道）
            conversation.set_framework_session(repos, conv_id, FRAMEWORK_ID, ev.get("id"))
            continue
        if etype == "content_delta":
            assistant_parts.append(ev.get("content") or "")
        yield ev

    if assistant_parts:
        conversation.append_message(repos, conv_id, {
            "role": "assistant", "content": "".join(assistant_parts),
        })
