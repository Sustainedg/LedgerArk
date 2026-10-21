"""会话编排：**所有框架共用**的那半段生命周期。

框架之间真正不同的只有「怎么把消息变成事件」；而下面这些是**每个框架都一样**的：

    · 取会话（给了 id 就用它，没有就新建）
    · 把用户消息记进会话
    · 发首条 conversation_id 事件（前端据此把这一轮挂到哪个会话上）
    · **把异常转成 error 事件**（响应头已发出，异常没法改成 500，只能这么兜）
    · 发末条 done 事件

早先这段在两个框架的生成器里**各抄了一份** —— 两份一旦漂移，表现就是
「其中一个框架的会话偶尔不落库 / 不自动命名」，而且不报错。现在只有这一份。

框架侧只需要实现：
    ``async runner(repos, message, cfg, conv_id) -> AsyncIterator[dict]``
产出内容类事件（content_delta / thinking / status / tool_start / tool_result /
error），并自行负责它那套**助手侧**的落库（OpenAI 要存 tool_calls 与 tool 消息，
dsh 只存正文 —— 这个差异是真实的，不该硬抹平）。
"""
from __future__ import annotations

import json
import logging
from typing import Any, AsyncIterator, Callable

from ....repositories.repos import Repositories
from . import conversation

log = logging.getLogger("ledger.ai.orchestrator")


def sse(obj: dict[str, Any]) -> str:
    """一帧 SSE（含结尾空行）。"""
    return f"data: {json.dumps(obj, ensure_ascii=False, default=str)}\n\n"


def ensure_conversation(repos: Repositories, conversation_id: str | None) -> str:
    """拿到本次要用的会话 id：给了合法 id 就用，否则新建一个。"""
    if conversation_id:
        conv = conversation.get_conversation(repos, conversation_id)
        if conv is not None:
            return conv["id"]
    return conversation.create_conversation(repos)["id"]


async def orchestrate(repos: Repositories, message: str, conversation_id: str | None,
                      cfg: dict[str, Any],
                      runner: Callable[..., AsyncIterator[dict[str, Any]]],
                      persist_mode: str = "orchestrator") -> AsyncIterator[str]:
    """把「一次用户提问」跑成一条 SSE 流。**框架无关。**

    :param persist_mode: ``"orchestrator"`` ⇒ 本函数把累积到的正文落成一条
        assistant 消息；``"runner"`` ⇒ 生成器自己已经存了（它可能需要额外历史行，
        如 OpenAI 的 ``assistant(tool_calls)`` / ``tool`` 行），本函数不再插手。
        取值来自框架注册表的 ``assistant_persistence``。
    """
    conv_id = ensure_conversation(repos, conversation_id)
    yield sse({"type": "conversation_id", "id": conv_id})
    conversation.append_message(repos, conv_id, {"role": "user", "content": message})

    parts: list[str] = []
    try:
        async for ev in runner(repos, message, cfg, conv_id):
            if not ev:
                continue
            if persist_mode == "orchestrator" and ev.get("type") == "content_delta":
                parts.append(str(ev.get("content") or ""))
            yield sse(ev)
    except Exception as exc:  # noqa: BLE001 —— 这里就是要兜住一切
        log.exception("AI 对话流异常")
        yield sse({"type": "error", "message": f"服务端处理失败：{exc}"})

    # 落库放在 done **之前**：客户端收到 done 后可能立刻重取会话，
    # 这时正文必须已经在库里（否则「刚说完就刷新，回复没了」）。
    # 出错路径也落库 —— 用户已经在屏幕上看到了那半句，丢了反而更费解。
    if persist_mode == "orchestrator" and parts:
        conversation.append_message(repos, conv_id, {
            "role": "assistant", "content": "".join(parts),
        })

    yield sse({"type": "done"})


async def sse_error_only(message: str) -> AsyncIterator[str]:
    """框架没配好时的极简流（只发一条 error + done）。"""
    yield sse({"type": "error", "message": message})
    yield sse({"type": "done"})
