"""AI 助手接口（`ai_assistant` 模块）。

**这个路由不认识任何框架** —— 它只认识「框架注册表」
（``modules/ai_assistant/services/frameworks.py``）：

    选框架 → ``frameworks.runner_for(fid)`` 取事件生成器
    → ``orchestrator.orchestrate(...)`` 跑会话（共用生命周期）
    → 转发 SSE 事件

两条（将来 N 条）框架路径产出**同一套** SSE 事件，前端因此不必区分框架；
加一个框架**不需要改这个文件** —— 这正是把生成器从路由搬进各自模块的原因
（早先这里是 ``if cfg["framework"] == "deepseek_harness"`` 三处硬编码，
而注释却写着「路由也是数据驱动的」，属实文档与代码不一致）。
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field

from ..core.deps import get_repos
from ..repositories.repos import Repositories
from ..schemas import CamelModel
from ..modules.ai_assistant.services import conversation, frameworks, llm, orchestrator

log = logging.getLogger("ledger.ai.router")

router = APIRouter(prefix="/api/ai-assistant", tags=["ai-assistant"])

#: SSE 响应头：禁缓存 + 关掉 nginx 的响应缓冲（否则整段流会被攒着一起发）
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


# ------------------------------------------------------------------
# 请求模型
# ------------------------------------------------------------------
# 🚨 **必须继承 CamelModel，不能用裸 BaseModel**：前端一律发 camelCase
#    （``conversationId``），裸 BaseModel 只认 ``conversation_id`` —— 于是
#    ``conversationId`` 被**静默丢弃**，每条消息都新建一个会话，
#    「继续上一次对话」永远不会生效，而接口不报任何错。
class ChatRequest(CamelModel):
    message: str = Field(..., min_length=1, max_length=4000, description="用户消息")
    conversation_id: str | None = Field(default=None, description="会话 id，不传则新建")


# ------------------------------------------------------------------
# 会话管理
# ------------------------------------------------------------------
@router.get("/conversations", summary="会话列表")
def list_conversations(repos: Repositories = Depends(get_repos)) -> dict:
    return {"conversations": conversation.list_conversations(repos)}


@router.get("/conversations/{conv_id}", summary="单会话历史")
def get_conversation(conv_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    conv = conversation.get_conversation(repos, conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return conv


@router.delete("/conversations/{conv_id}", summary="删除会话")
def delete_conversation(conv_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    ok = conversation.delete_conversation(repos, conv_id)
    if not ok:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"ok": True}


@router.delete("/conversations", summary="清空所有会话")
def clear_conversations(repos: Repositories = Depends(get_repos)) -> dict:
    conversation.clear_all(repos)
    return {"ok": True}


# ------------------------------------------------------------------
# 框架清单（设置页据此**动态渲染**选择器与表单）
# ------------------------------------------------------------------
@router.get("/frameworks", summary="可选的 Agent 框架清单")
def list_frameworks(repos: Repositories = Depends(get_repos)) -> dict:
    """返回全部框架（各自需要的配置字段 + **这台机器上的可用性**）。

    ``current`` 是当前生效的框架 id。前端不写死任何框架名 —— 加一个框架只要在
    ``services/frameworks.py`` 注册。
    """
    cfg = llm.get_ai_config(repos)
    return {
        "frameworks": frameworks.all_described(cfg),
        "current": cfg["framework"],
        "default": frameworks.DEFAULT_FRAMEWORK,
    }


# ------------------------------------------------------------------
# 连接测试（按当前框架分派）
# ------------------------------------------------------------------
@router.post("/test", summary="测试所选框架的连通性")
async def test_connection(repos: Repositories = Depends(get_repos)) -> dict:
    """各框架自己实现怎么测（OpenAI 真发一条极短消息；dsh 只跑 ``--help``）。

    ⚠️ 必须先自己判「配好了没有」：没配好时框架的 tester 可能直接报底层错误，
    用户看到的是「连接失败：缺少 api_key」这种，不如给一句「请先填 API Key」。
    """
    cfg = llm.get_ai_config(repos)
    fid = cfg["framework"]
    if not frameworks.is_configured(fid, cfg):
        return {"ok": False, "error": frameworks.reason_for(fid, cfg)}
    return await frameworks.tester_for(fid)(repos, cfg)


# ------------------------------------------------------------------
# 对话（SSE 流式）
# ------------------------------------------------------------------
@router.post("/chat", summary="发送消息（SSE 流式响应）")
async def chat(req: ChatRequest, repos: Repositories = Depends(get_repos)):
    """与 AI 助手对话。驱动方式由**当前所选框架**决定，事件协议对所有框架一致：

      {"type": "conversation_id", "id": "..."}   会话 id（首条）
      {"type": "status", "phase": "..."}         进度（驱动「正在思考…」提示）
      {"type": "thinking", "text": "..."}        推理文本（可选，UI 折叠展示）
      {"type": "content_delta", "content": "..."} 正文增量
      {"type": "tool_start", "name": ..., "arguments": {...}}
      {"type": "tool_result", "name": ..., "result": {...}}
      {"type": "done"} / {"type": "error", "message": "..."}
    """
    cfg = llm.get_ai_config(repos)
    fid = cfg["framework"]

    if not frameworks.is_configured(fid, cfg):
        return StreamingResponse(orchestrator.sse_error_only(frameworks.reason_for(fid, cfg)),
                                 media_type="text/event-stream", headers=SSE_HEADERS)

    runner = frameworks.runner_for(fid)
    return StreamingResponse(
        orchestrator.orchestrate(repos, req.message, req.conversation_id, cfg, runner,
                                 persist_mode=frameworks.assistant_persistence(fid)),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
