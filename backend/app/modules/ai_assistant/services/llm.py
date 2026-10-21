"""LLM 客户端：调用 OpenAI 兼容 API（支持流式 SSE）。

用 httpx 异步发请求，支持 function calling（tool_calls）。
凭据从账本级 module_settings 读取（ai_api_key / ai_base_url / ai_model 等）。
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, AsyncIterator

import httpx

from ....core.config import settings as global_settings
from ....repositories.repos import Repositories
from ....services import module_settings

log = logging.getLogger("ledger.ai")

#: OpenAI 官方默认端点
DEFAULT_BASE_URL = "https://api.openai.com/v1"

#: 默认系统提示词
DEFAULT_SYSTEM_PROMPT = (
    "你是 LedgerArk 财务助手的 AI 管家。用户会用自然语言问你账务问题或要求操作账本。\n\n"
    "你可以调用工具来查账、记账、修改设置、操作报表中心。\n"
    "规则：\n"
    "1. 查询类问题优先调用对应工具获取真实数据，不要凭空编造数字。\n"
    "2. 写操作（记账、改设置）前，如果用户提供的信息不完整，先追问缺失的必填项。\n"
    "3. 工具返回的结果用简洁中文向用户汇报，金额保留两位小数。\n"
    "4. 如果工具返回错误，把错误原因用通俗语言告诉用户，不要暴露技术细节。\n"
    "5. 你只能通过工具操作账本，不要尝试直接执行代码或 SQL。\n"
)


def get_ai_config(repos: Repositories) -> dict[str, Any]:
    """读取当前账本的 AI 配置（合并全局默认 + 账本覆盖）。

    **框架感知**：``framework`` 决定实际驱动方式，其余键按框架各自取用。
    老配置里没有 ``ai_framework`` 时归一到 ``openai`` —— 与既有行为逐字一致。
    """
    from . import frameworks as fw

    blob = module_settings.blob(repos)
    g = global_settings.ai_assistant
    return {
        # —— 框架选择（新增；缺省 openai）——
        "framework": fw.normalize_framework(blob.get("ai_framework")),
        # —— OpenAI 兼容框架 ——
        "provider": blob.get("ai_provider") or g.get("default_provider", "openai"),
        "model": blob.get("ai_model") or g.get("default_model", "gpt-4o-mini"),
        "api_key": blob.get("ai_api_key"),
        "base_url": (blob.get("ai_base_url") or "").strip() or DEFAULT_BASE_URL,
        # —— DeepSeek Harness 框架（ACP over WebSocket）——
        # 端点优先取账本级配置，其次环境变量（容器化部署可免登录界面直接配）。
        "acp_url": ((blob.get("ai_acp_url") or "").strip()
                    or (os.getenv("LEDGER_AI_ACP_URL") or "").strip()),
        "acp_token": (blob.get("ai_acp_token") or "").strip(),
        "acp_cwd": (blob.get("ai_acp_cwd") or "").strip(),
        # 连接级模型路由（桥 2026-10-21 起支持 ?provider=&model=）。
        # 留空 = 用 dsh-host 上 DSH 当前的模型路由。只填一半时另一半沿用对端默认。
        "acp_provider": (blob.get("ai_acp_provider") or "").strip(),
        "acp_model": (blob.get("ai_acp_model") or "").strip(),
        "acp_timeout": blob.get("ai_acp_timeout") or 600,
        "acp_approval": (blob.get("ai_acp_approval") or "").strip() or "allow",
        # —— 通用 ——
        "temperature": blob.get("ai_temperature"),
        "system_prompt": (blob.get("ai_system_prompt") or "").strip() or DEFAULT_SYSTEM_PROMPT,
        "timeout": g.get("timeout", 120),
        "max_history": g.get("max_history", 20),
    }


def is_configured(repos: Repositories) -> bool:
    """当前所选框架是否**配好了**（能不能真的跑起来）。按框架各判各的。

    🚨 判据要拿**当前生效的配置**去问框架（``cfg``），不能像早先那样空手调
    ``fw.availability("deepseek_harness")`` —— 那个写法只在「判据恰好是全局的
    PATH 上有没有某个可执行文件」时才对；ACP 框架的判据是**每本账自己的端点**，
    空手问必然一直返回「没配置」。
    """
    from . import frameworks as fw

    cfg = get_ai_config(repos)
    return fw.is_configured(cfg["framework"], cfg)


async def chat_stream(
    repos: Repositories,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """调用 LLM 并流式产出事件。

    产出两种事件：
      {"type": "tool_calls", "tool_calls": [...]}  — LLM 要调工具
      {"type": "content_delta", "content": "..."}   — 文本增量
      {"type": "done"}                              — 流结束
      {"type": "error", "message": "..."}           — 出错

    支持工具调用：如果 LLM 返回 tool_calls，先产出 tool_calls 事件，
    调用方执行工具后把结果追加到 messages 再次调用本函数。
    """
    cfg = get_ai_config(repos)
    api_key = cfg["api_key"]
    if not api_key:
        yield {"type": "error", "message": "尚未配置 AI API Key，请在设置 → AI 助手里填写。"}
        return

    base_url = cfg["base_url"].rstrip("/")
    url = f"{base_url}/chat/completions"
    model = cfg["model"]
    temperature = cfg["temperature"]

    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
    }
    if temperature is not None:
        body["temperature"] = float(temperature)
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    timeout = httpx.Timeout(cfg["timeout"], connect=10.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", url, json=body, headers=headers) as resp:
                if resp.status_code != 200:
                    text = await resp.aread()
                    msg = f"LLM 请求失败（{resp.status_code}）"
                    try:
                        err = json.loads(text)
                        msg = err.get("error", {}).get("message", msg)
                    except Exception:
                        pass
                    yield {"type": "error", "message": msg}
                    return

                # 累积 tool_calls（流式分片到达，需拼合）
                tool_calls_acc: dict[int, dict[str, Any]] = {}
                has_tool_calls = False

                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue

                    choices = chunk.get("choices", [])
                    if not choices:
                        continue
                    delta = choices[0].get("delta", {})

                    # 文本增量
                    content = delta.get("content")
                    if content:
                        yield {"type": "content_delta", "content": content}

                    # 工具调用增量（分片拼合）
                    tc_delta = delta.get("tool_calls")
                    if tc_delta:
                        has_tool_calls = True
                        for tc in tc_delta:
                            idx = tc.get("index", 0)
                            if idx not in tool_calls_acc:
                                tool_calls_acc[idx] = {
                                    "id": tc.get("id", ""),
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                }
                            entry = tool_calls_acc[idx]
                            if tc.get("id"):
                                entry["id"] = tc["id"]
                            fn = tc.get("function", {})
                            if fn.get("name"):
                                entry["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                entry["function"]["arguments"] += fn["arguments"]

                if has_tool_calls:
                    yield {
                        "type": "tool_calls",
                        "tool_calls": [tool_calls_acc[k] for k in sorted(tool_calls_acc)],
                    }

                yield {"type": "done"}
    except httpx.ConnectError:
        yield {"type": "error", "message": "无法连接 LLM 服务，请检查 API Base URL 或网络。"}
    except httpx.ReadTimeout:
        yield {"type": "error", "message": "LLM 响应超时，请稍后重试或增大超时设置。"}
    except Exception as exc:
        log.exception("LLM 调用异常")
        yield {"type": "error", "message": f"LLM 调用异常：{exc}"}


async def chat_simple(
    repos: Repositories,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """非流式调用：收集完整响应（用于测试连接）。

    返回 {"content": str, "tool_calls": list | None, "error": str | None}
    """
    content_parts: list[str] = []
    tool_calls: list[dict[str, Any]] | None = None
    error: str | None = None

    async for event in chat_stream(repos, messages, tools):
        if event["type"] == "content_delta":
            content_parts.append(event["content"])
        elif event["type"] == "tool_calls":
            tool_calls = event["tool_calls"]
        elif event["type"] == "error":
            error = event["message"]

    return {
        "content": "".join(content_parts),
        "tool_calls": tool_calls,
        "error": error,
    }
