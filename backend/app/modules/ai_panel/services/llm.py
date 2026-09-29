"""LLM 调用封装（支持多 provider）。

Phase 2 实现：封装 OpenAI API 格式的调用，支持 openai / local 两种 provider。

**凭据从哪来**（`call_llm` 的三个显式入参，逐项回落）：

1. 设置页「AI 分析」标签保存进 `settings` 表的值（本模块不读库，
   由路由层取出来传进来，见 `routers/ai_panel.py`）；
2. 环境变量 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL`
   （本地模型是 `LOCAL_LLM_BASE_URL` / `LOCAL_LLM_MODEL`）；
3. 下面的内置默认值。

三项**各回落各的**，不要求整组一起配：用户可以只在设置页改 `base_url`（走代理），
而 `api_key` 仍从环境变量来。
"""
from __future__ import annotations

import os
from typing import Any

import httpx


class LLMError(Exception):
    """LLM 调用失败。"""


#: 各 provider 的内置默认（第三优先级）。base_url 不带结尾斜杠 ——
#: 拼接写的是 `f"{base_url}/chat/completions"`，用户从浏览器地址栏复制粘贴过来
#: 常常带一个尾斜杠，于是变成 `//chat/completions`：多数网关忍了，少数会 404。
DEFAULT_BASE_URL = {
    "openai": "https://api.openai.com/v1",
    "local": "http://127.0.0.1:11434/v1",
}
DEFAULT_MODEL = {
    "openai": "gpt-4o-mini",
    "local": "qwen2.5",
}


async def call_llm(
    messages: list[dict[str, str]],
    provider: str = "openai",
    model: str | None = None,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> str:
    """调用 LLM 并返回原始文本响应。

    Args:
        messages: OpenAI 格式的消息列表
        provider: LLM 服务商（openai / local）
        model: 模型名称（None ⇒ 环境变量 ⇒ 内置默认）
        api_key: 设置页保存的 API Key（None / 空串 ⇒ 回落环境变量）
        base_url: 设置页保存的 API 地址（同上）

    Returns:
        LLM 返回的原始文本
    """
    if provider == "openai":
        return await _call_openai(messages, model, api_key, base_url)
    elif provider == "local":
        return await _call_local(messages, model, api_key, base_url)
    else:
        raise LLMError(f"未知 LLM provider: {provider}")


def _resolve(provider: str, model: str | None, api_key: str | None,
             base_url: str | None) -> tuple[str, str, str]:
    """把「设置页 → 环境变量 → 内置默认」三级回落拍平成 (api_key, base_url, model)。

    空串一律当「没配」：设置页清空输入框保存时，服务层已经把空串归一成 NULL 入库，
    但环境变量那侧仍可能给出空串（`OPENAI_API_KEY=""`），只在 `os.getenv` 后面
    判 falsy 一处收口，比让调用方各自小心可靠。
    """
    if provider == "openai":
        env_key, env_base, env_model = "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL"
    else:
        env_key, env_base, env_model = "LOCAL_LLM_API_KEY", "LOCAL_LLM_BASE_URL", "LOCAL_LLM_MODEL"

    key = (api_key or os.getenv(env_key) or "").strip()
    base = (base_url or os.getenv(env_base) or DEFAULT_BASE_URL[provider]).strip().rstrip("/")
    name = (model or os.getenv(env_model) or DEFAULT_MODEL[provider]).strip()
    return key, base, name


async def _call_openai(messages: list[dict[str, str]], model: str | None,
                       api_key: str | None, base_url: str | None) -> str:
    api_key, base_url, model_name = _resolve("openai", model, api_key, base_url)
    if not api_key:
        # 报错文案要指路：这是最常见的一道坎，用户看到「未设置」得知道去哪儿设。
        raise LLMError(
            "未配置 OpenAI API Key —— 请在「设置 → AI 分析」里填写并保存，"
            "或设置 OPENAI_API_KEY 环境变量"
        )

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


async def _call_local(messages: list[dict[str, str]], model: str | None,
                      api_key: str | None, base_url: str | None) -> str:
    """调用本地模型（兼容 OpenAI API 格式，如 ollama / vllm / one-api）。

    **key 是可选的**：Ollama 不校验 `Authorization`，但 vLLM / one-api 这类
    网关默认要。所以这里「有就带上、没有就不带」—— 不能恒发一个空 Bearer，
    有些网关会把「带了但为空」判成鉴权失败，而用户明明是匿名可用的。
    """
    api_key, base_url, model_name = _resolve("local", model, api_key, base_url)

    headers: dict[str, Any] = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{base_url}/chat/completions",
            headers=headers,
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
