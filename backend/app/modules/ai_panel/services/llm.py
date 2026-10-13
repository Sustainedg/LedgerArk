"""LLM 调用封装（支持多 provider）。

Phase 2 实现：封装 OpenAI API 格式的调用，支持 openai / local 两种 provider。

**凭据从哪来**（`call_llm` 的三个显式入参，逐项回落）：

1. 设置页「分析报表」标签保存进 `settings` 表的值（本模块不读库，
   由路由层取出来传进来，见 `routers/ai_panel.py`）；
2. 环境变量 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL`
   （本地模型是 `LOCAL_LLM_BASE_URL` / `LOCAL_LLM_MODEL`）；
3. 下面的内置默认值。

三项**各回落各的**，不要求整组一起配：用户可以只在设置页改 `base_url`（走代理），
而 `api_key` 仍从环境变量来。

**出网走不走环境代理**不看凭据，看**目标地址**：本机 / 局域网端点一律直连，
公网端点才采信 `HTTP_PROXY` / `HTTPS_PROXY`。原因与开关见下面「出网代理策略」。
"""
from __future__ import annotations

import ipaddress
import os
from typing import Any
from urllib.parse import urlsplit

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


# ------------------------------------------------------------------
# 出网代理策略
# ------------------------------------------------------------------
#: 强制采信环境代理的开关（见 `trust_env_for`）。
TRUST_ENV_FORCE = "LEDGER_LLM_TRUST_ENV"

#: 🚨 这一节是踩出来的，别顺手删。
#:
#: `httpx` 默认 `trust_env=True`，会把环境里的 `HTTP_PROXY` / `HTTPS_PROXY` 应用到
#: **所有** 请求上，**包括本机回环和局域网地址**（httpx 不做 RFC1918 豁免）。
#: 桌面端 / 沙箱常把 `HTTP_PROXY` 设成**回环端口上的一个短命代理**；后端进程一旦继承它，
#: 连「就在同一个网段、`nc` 一下明明通」的模型网关时也会被绕进那个代理，
#: 代理不在 / 转发不了 ⇒ `httpx.ConnectError` ⇒ 用户看到「AI 服务连接失败：ConnectError」。
#: **症状最坑的地方**：设置页里的地址、端口、Key 全是对的，怎么查配置都没问题 ——
#: 错的根本不在配置里，而在进程继承到的环境变量上。
#:
#: 所以：**本机 / 内网端点一律直连**；公网端点（`api.openai.com` 这类）照旧采信环境代理，
#: 因为国内访问境外 API 常常正需要它。要让内网端点也走代理（反向代理 / 隧道场景），
#: 置 `LEDGER_LLM_TRUST_ENV=1`。


def _host_of(base_url: str) -> str:
    """取 base_url 的 host（小写、无端口 / 无凭据）；畸形 URL 返回空串。"""
    try:
        return (urlsplit(base_url).hostname or "").lower()
    except ValueError:
        # 畸形 URL（例如 `http://[::1` ）—— 不在这里判，交给 httpx 自己报错。
        return ""


def _is_local_endpoint(base_url: str) -> bool:
    """目标是本机 / 内网吗？

    域名一律算**公网**（自建网关挂域名很常见），只有 `localhost` 与 `.local`
    这种明确指向本机的后缀除外。IPv4/IPv6 字面量则按地址段判定。
    """
    host = _host_of(base_url)
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def trust_env_for(base_url: str) -> bool:
    """本次请求是否采信环境代理（`HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY`）。"""
    forced = (os.getenv(TRUST_ENV_FORCE) or "").strip().lower()
    if forced in ("1", "true", "yes", "on"):
        return True
    return not _is_local_endpoint(base_url)


def _client(base_url: str, timeout: float) -> httpx.AsyncClient:
    """按目标地址决定要不要走环境代理 —— 判定见 `trust_env_for`。"""
    return httpx.AsyncClient(timeout=timeout, trust_env=trust_env_for(base_url))


def _endpoint_label(base_url: str) -> str:
    """错误文案里只回 `scheme://host:port`。

    不带 path / query：这个字符串会原样贴进对话回复，而 base_url 有把 key 写在
    query 里的用法（`?api-key=…`）。
    """
    parts = urlsplit(base_url)
    return f"{parts.scheme}://{parts.netloc}" if parts.netloc else base_url


def _connect_error(base_url: str, exc: Exception) -> LLMError:
    """把 httpx 的传输层异常翻译成**指得出方向**的 LLMError。

    这类异常原先会落到 `routers/ai_panel.py` 的 `except Exception` 兜底，用户只看到
    「AI 服务连接失败：ConnectError」—— 没有地址、没有原因，连「配置错了」还是
    「网络不通」都分不出来。带上地址和代理提示，才够用户自己往下走一步。
    """
    where = _endpoint_label(base_url)
    if trust_env_for(base_url):
        hint = "；环境里配了 HTTP(S)_PROXY，可能被它拦下，或该代理已经失效"
    else:
        hint = "；这是直连，请确认该地址在本机可访问（同网段的模型服务要已启动、端口未被防火墙拦）"
    return LLMError(f"连不上 {where}（{type(exc).__name__}: {exc}）{hint}")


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
            "未配置 OpenAI API Key —— 请在「设置 → 模块管理 → 分析报表」里填写并保存，"
            "或设置 OPENAI_API_KEY 环境变量"
        )

    async with _client(base_url, 30) as client:
        try:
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
        except httpx.TransportError as e:
            raise _connect_error(base_url, e) from e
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

    async with _client(base_url, 60) as client:
        try:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json={
                    "model": model_name,
                    "messages": messages,
                    "temperature": 0.7,
                },
            )
        except httpx.TransportError as e:
            raise _connect_error(base_url, e) from e
        if resp.status_code != 200:
            raise LLMError(f"本地模型 API 返回 {resp.status_code}: {resp.text}")
        data = resp.json()
        return data["choices"][0]["message"]["content"]
