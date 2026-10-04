"""站内信通知的服务层。

第一期只有站内信一种通道，不引入 channel 字段。
任务创建 / 到期时调用 ``create_notification`` 产生通知记录。

通知清理（Retention）在 Phase 3 的调度器中实现（物理删除 90 天前已读通知）。
"""
from __future__ import annotations

import datetime as dt

from ....repositories.repos import Repositories
from ....services import serializers as S


def list_notifications(
    repos: Repositories,
    *,
    unread_only: bool = False,
    limit: int = 50,
) -> list[dict]:
    """通知列表，默认最近 50 条。"""
    rows = repos.notifications.list(limit=limit)
    if unread_only:
        rows = [n for n in rows if not n.is_read]
    return [S.notification_out(n) for n in rows]


def unread_count(repos: Repositories) -> int:
    """未读通知数。"""
    return repos.notifications.unread_count()


def mark_read(repos: Repositories, notification_id: str) -> dict:
    """标记单条已读。"""
    ntf = repos.notifications.get_or_404(notification_id, "通知")
    if not ntf.is_read:
        repos.notifications.update(ntf, {
            "is_read": True,
            "read_at": dt.datetime.now(),
        })
    return S.notification_out(ntf)


def mark_all_read(repos: Repositories) -> dict:
    """全部已读。"""
    rows = repos.notifications.list()
    now = dt.datetime.now()
    for ntf in rows:
        if not ntf.is_read:
            repos.notifications.update(ntf, {"is_read": True, "read_at": now})
    return {"markedAll": True}


def create_notification(
    repos: Repositories,
    *,
    todo_id: str | None,
    title: str,
    body: str = "",
) -> dict:
    """创建站内信（内部函数，任务创建 / 到期时调用）。

    受 ``Setting.todo_notify_in_app`` 开关控制：关闭时不产生通知。
    """
    setting = repos.settings.get_singleton()
    if setting.todo_notify_in_app is False:
        return {"skipped": True}

    ntf = repos.notifications.create({
        "todo_id": todo_id,
        "title": title,
        "body": body,
    })
    return S.notification_out(ntf)