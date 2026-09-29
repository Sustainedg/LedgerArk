"""LLM 调用封装（支持多 provider）。

Phase 2 实现：封装 OpenAI API 格式的调用，支持 openai / local 两种 provider。
- openai: 调用 OpenAI 官方 API（需要 OPENAI_API_KEY 环境变量）
- local: 调用本地模型（兼容 OpenAI API 格式，如 ollama / vllm）
"""
from __future__ import annotations

import os
from typing import Any

import httpx


class LLMError(Exception):
    """LLM 调用失败。"""


async def call_llm(
    messages: list[dict[str, str]],
    provider: str = "openai",
    model: str | None = None,
) -> str:
    """调用 LLM 并返回原始文本响应。

    Args:
        messages: OpenAI 格式的消息列表
        provider: LLM 服务商（openai / local）
        model: 模型名称（默认按 provider 选择）

    Returns:
        LLM 返回的原始文本
    """
    if provider == "openai":
        return await _call_openai(messages, model)
    elif provider == "local":
        return await _call_local(messages, model)
    else:
        raise LLMError(f"未知 LLM provider: {provider}")


async def _call_openai(messages: list[dict[str, str]], model: str | None) -> str:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise LLMError("OPENAI_API_KEY 环境变量未设置")

    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    model_name = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model_name,
                "messages": messages,
                "temperature": 0.7,
                "response_format": {"type": "json_object"},
            },
        )
        if resp.status_code != 200:
            raise LLMError(f"OpenAI API 返回 {resp.status_code}: {resp.text}")
        data = resp.json()
        return data["choices"][0]["message"]["content"]


async def _call_local(messages: list[dict[str, str]], model: str | None) -> str:
    base_url = os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    model_name = model or os.getenv("LOCAL_LLM_MODEL", "qwen2.5")

    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{base_url}/chat/completions",
            json={
                "model": model_name,
                "messages": messages,
                "temperature": 0.7,
            },
        )
        if resp.status_code != 200:
            raise LLMError(f"本地模型 API 返回 {resp.status_code}: {resp.text}")
        data = resp.json()
        return data["choices"][0]["message"]["content"]