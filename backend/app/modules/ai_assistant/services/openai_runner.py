"""OpenAI 兼容框架的事件生成器（HTTP /chat/completions + Function Calling）。

**为什么是个独立模块而不是写在路由里**：路由只应该认识「框架注册表」，
不该认识任何一个具体框架。把实现搬到这里之后，路由那句
``runner_for(cfg["framework"])`` 才对得起它文档里的承诺 —— 加框架不用改路由。

事件契约（与 dsh 框架**完全一致**，前端因此不必区分框架）：
    content_delta / thinking / status / tool_start / tool_result / error
会话生命周期（conversation_id / done / 异常兜底）**不在这里**，
由 ``orchestrator`` 统一负责。
"""
from __future__ import annotations

import json
import logging
from typing import Any, AsyncIterator

from ....repositories.repos import Repositories
from ..domain.context import build_context, context_to_text
from ..domain.tools import tool_definitions
from . import conversation, executor, llm

log = logging.getLogger("ledger.ai.openai")

#: 工具调用的最大轮数（防模型来回调工具把对话卡死）
MAX_TOOL_ROUNDS = 5


async def stream(repos: Repositories, message: str, cfg: dict[str, Any],
                 conv_id: str) -> AsyncIterator[dict[str, Any]]:
    """跑一轮对话：LLM ↔ 工具多轮交互，产出内容类事件。

    签名与所有框架一致：``(repos, message, cfg, conv_id)``。
    ⚠️ ``message`` 在本框架里**用不到** —— 用户消息已由 orchestrator 落进会话，
    这里从会话历史里读；保留形参只是为了与其他框架（dsh 要用它拼任务）签名一致。
    """
    # 1. 构建 messages（system + 账本上下文 + 历史）
    ctx = build_context(repos)
    system_content = cfg["system_prompt"] + "\n\n--- 账本上下文 ---\n" + context_to_text(ctx)

    conv = conversation.get_conversation(repos, conv_id)
    raw_messages = conv.get("messages", []) if conv else []
    messages = [{"role": "system", "content": system_content}] + raw_messages
    messages = conversation.truncate_history(messages, cfg["max_history"])

    tools = tool_definitions()

    for _round in range(MAX_TOOL_ROUNDS):
        content_parts: list[str] = []
        tool_calls = None
        error = None

        async for event in llm.chat_stream(repos, messages, tools):
            if event["type"] == "content_delta":
                content_parts.append(event["content"])
                yield {"type": "content_delta", "content": event["content"]}
            elif event["type"] == "tool_calls":
                tool_calls = event["tool_calls"]
            elif event["type"] == "error":
                error = event["message"]

        if error:
            yield {"type": "error", "message": error}
            return

        # 没有工具调用 → 本轮文本就是最终回复
        if not tool_calls:
            final_content = "".join(content_parts)
            if final_content:
                conversation.append_message(repos, conv_id, {
                    "role": "assistant", "content": final_content,
                })
            return

        # 有工具调用 → 记下 assistant(tool_calls)，执行工具，继续下一轮
        assistant_msg = {
            "role": "assistant",
            "content": "".join(content_parts) or None,
            "tool_calls": tool_calls,
        }
        messages.append(assistant_msg)
        conversation.append_message(repos, conv_id, assistant_msg)

        for tc in tool_calls:
            fn = tc.get("function", {})
            name = fn.get("name", "")
            args_str = fn.get("arguments", "{}")
            try:
                args = json.loads(args_str) if args_str else {}
            except json.JSONDecodeError:
                args = {}

            yield {"type": "tool_start", "name": name, "arguments": args}

            result = executor.execute_tool(repos, name, args)
            result_str = json.dumps(result, ensure_ascii=False, default=str)

            yield {"type": "tool_result", "name": name, "result": result}

            tool_msg = {
                "role": "tool",
                "tool_call_id": tc.get("id", ""),
                "name": name,
                "content": result_str,
            }
            messages.append(tool_msg)
            conversation.append_message(repos, conv_id, tool_msg)

    log.warning("工具调用轮数超出上限 %d，提前收尾", MAX_TOOL_ROUNDS)


async def test(repos: Repositories, cfg: dict[str, Any]) -> dict[str, Any]:
    """连接测试：真发一条极短消息（验证 Key / 地址 / 模型三者都对得上）。"""
    result = await llm.chat_simple(
        repos,
        [{"role": "user", "content": "请回复「连接成功」四个字。"}],
    )
    if result.get("error"):
        return {"ok": False, "error": result["error"]}
    return {"ok": True, "reply": result.get("content", "")}
