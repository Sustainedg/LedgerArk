"""会话管理：历史消息存储在账本级 module_settings 的 ai_conversations 键。

结构：
    ai_conversations = [
        {
            "id": "conv_xxx",
            "title": "本月支出分析",
            "createdAt": "2026-10-21T10:00:00",
            "updatedAt": "2026-10-21T10:05:00",
            "messages": [
                {"role": "user", "content": "..."},
                {"role": "assistant", "content": "..."},
                {"role": "tool", "tool_call_id": "...", "name": "...", "content": "..."},
            ],
        },
    ]
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from ....repositories.repos import Repositories
from ....services import module_settings


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _new_id() -> str:
    return f"conv_{uuid.uuid4().hex[:12]}"


def list_conversations(repos: Repositories) -> list[dict[str, Any]]:
    """列出所有会话（不含消息体，只含摘要），按更新时间倒序。"""
    data = module_settings.blob(repos)
    convs = data.get("ai_conversations") or []
    result = []
    for c in convs:
        result.append({
            "id": c.get("id", ""),
            "title": c.get("title", "新对话"),
            "createdAt": c.get("createdAt", ""),
            "updatedAt": c.get("updatedAt", ""),
            "messageCount": len(c.get("messages", [])),
        })
    result.sort(key=lambda x: x.get("updatedAt", ""), reverse=True)
    return result


def get_conversation(repos: Repositories, conv_id: str) -> dict[str, Any] | None:
    """获取单个会话（含完整消息历史）。"""
    data = module_settings.blob(repos)
    convs = data.get("ai_conversations") or []
    return next((c for c in convs if c.get("id") == conv_id), None)


def create_conversation(repos: Repositories, title: str = "新对话") -> dict[str, Any]:
    """新建一个空会话并保存。"""
    data = module_settings.blob(repos)
    convs = list(data.get("ai_conversations") or [])
    conv = {
        "id": _new_id(),
        "title": title,
        "createdAt": _now_iso(),
        "updatedAt": _now_iso(),
        "messages": [],
    }
    convs.append(conv)
    module_settings.patch(repos, {"ai_conversations": convs})
    return conv


def _save_conversation(repos: Repositories, conv: dict[str, Any]) -> None:
    data = module_settings.blob(repos)
    convs = list(data.get("ai_conversations") or [])
    found = False
    for i, c in enumerate(convs):
        if c.get("id") == conv["id"]:
            convs[i] = conv
            found = True
            break
    if not found:
        convs.append(conv)
    module_settings.patch(repos, {"ai_conversations": convs})


def append_message(repos: Repositories, conv_id: str, message: dict[str, Any]) -> dict[str, Any] | None:
    """向会话追加一条消息，返回更新后的会话。"""
    conv = get_conversation(repos, conv_id)
    if conv is None:
        return None
    conv.setdefault("messages", []).append(message)
    conv["updatedAt"] = _now_iso()
    # 第一条用户消息自动作为标题
    if message.get("role") == "user" and conv.get("title", "新对话") == "新对话":
        content = message.get("content", "")
        conv["title"] = content[:30] + ("…" if len(content) > 30 else "")
    _save_conversation(repos, conv)
    return conv


def update_messages(repos: Repositories, conv_id: str, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """替换会话的整个消息列表（用于追加多条消息的场景）。"""
    conv = get_conversation(repos, conv_id)
    if conv is None:
        return None
    conv["messages"] = messages
    conv["updatedAt"] = _now_iso()
    _save_conversation(repos, conv)
    return conv


def delete_conversation(repos: Repositories, conv_id: str) -> bool:
    """删除一个会话，返回是否删除成功。"""
    data = module_settings.blob(repos)
    convs = list(data.get("ai_conversations") or [])
    new_convs = [c for c in convs if c.get("id") != conv_id]
    if len(new_convs) == len(convs):
        return False
    module_settings.patch(repos, {"ai_conversations": new_convs})
    return True


def clear_all(repos: Repositories) -> None:
    """清空所有会话。"""
    module_settings.patch(repos, {"ai_conversations": []})


def set_meta(repos: Repositories, conv_id: str, key: str, value: Any) -> None:
    """在会话上记一个**框架侧**的元数据。

    独立于 ``messages``：它不是对话内容，重放历史时不该被当成一条消息。
    """
    conv = get_conversation(repos, conv_id)
    if conv is None:
        return
    conv[key] = value
    conv["updatedAt"] = _now_iso()
    _save_conversation(repos, conv)


def get_framework_session(repos: Repositories, conv_id: str, framework_id: str) -> str | None:
    """取某框架在这个会话上的**外部身份**（如 dsh 的 ``session-xxx``）。

    🚨 一律按 ``framework_id`` 分仓存（``conversation.frameworkSessions``），
    不要每家框架各用一个顶层键（早先是 ``dshSessionId``）—— 那样：
      · 换框架后旧键还留着，读的时候得知道「现在该看哪个键」；
      · 第三个框架再加一个键，会把「会话元数据」摊成一堆框架专属字段。
    分仓之后，一个框架一个格子，互不干扰，也不会串。
    """
    conv = get_conversation(repos, conv_id)
    if conv is None:
        return None
    return ((conv.get("frameworkSessions") or {}).get(framework_id)) or None


def set_framework_session(repos: Repositories, conv_id: str, framework_id: str,
                          session_id: str | None) -> None:
    """记下/覆盖某框架在这个会话上的外部身份。"""
    conv = get_conversation(repos, conv_id)
    if conv is None:
        return
    sessions = dict(conv.get("frameworkSessions") or {})
    if session_id:
        sessions[framework_id] = session_id
    else:
        sessions.pop(framework_id, None)
    conv["frameworkSessions"] = sessions
    conv["updatedAt"] = _now_iso()
    _save_conversation(repos, conv)


def truncate_history(messages: list[dict[str, Any]], max_history: int) -> list[dict[str, Any]]:
    """截断历史消息：保留 system prompt + 最近 max_history 条。"""
    system_msgs = [m for m in messages if m.get("role") == "system"]
    non_system = [m for m in messages if m.get("role") != "system"]
    if len(non_system) <= max_history:
        return messages
    return system_msgs + non_system[-max_history:]
