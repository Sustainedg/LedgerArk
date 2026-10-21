"""演示/自检框架：不依赖任何外部服务，把用户消息原样回显。

存在的意义是**给可扩展性做证**：它需要的配置键是**零个**（fields=[]），
却照样能被设置页渲染、被路由分派、被前端对话 —— 全程没有改路由、
没有加 schema 字段、没有登记 module_settings 键。
"""
from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator

from ....repositories.repos import Repositories

FRAMEWORK_ID = "echo"


async def stream(repos: Repositories, message: str, cfg: dict[str, Any],
                 conv_id: str) -> AsyncIterator[dict[str, Any]]:
    yield {"type": "status", "phase": "step_start"}
    yield {"type": "thinking", "text": "（自检框架不做推理，直接回显）"}
    await asyncio.sleep(0.4)          # 模拟一点延迟，便于观察「思考中」提示
    yield {"type": "content_delta", "content": f"自检回声：{message}"}


async def test(repos: Repositories, cfg: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "reply": "自检框架就绪（无需任何配置）"}
