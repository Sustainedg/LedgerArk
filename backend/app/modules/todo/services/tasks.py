"""待办任务的服务层：CRUD + 状态流转。

手动任务与规则派生任务统一存储，``source`` 字段区分。
状态流转调用 ``domain/task.py`` 的纯函数校验。

本文件**只 import 核心层 + 本模块 domain**，对其他模块零引用。
"""
from __future__ import annotations

import datetime as dt

from ..domain.task import (
    CANCEL,
    COMPLETE,
    MANUAL,
    OPEN,
    REOPEN,
    can_cancel,
    can_complete,
    can_reopen,
    transition,
)
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S


def list_tasks(
    repos: Repositories,
    *,
    status: str | None = None,
    source: str | None = None,
) -> list[dict]:
    """任务列表，支持按 status / source 筛选。"""
    rows = repos.todos.list()
    if status:
        rows = [t for t in rows if t.status == status]
    if source:
        rows = [t for t in rows if t.source == source]
    return [S.todo_out(t) for t in rows]


def get_task(repos: Repositories, task_id: str) -> dict:
    """任务详情。"""
    return S.todo_out(repos.todos.get_or_404(task_id, "待办任务"))


def create_task(repos: Repositories, data: dict) -> dict:
    """创建手动任务。

    ``due_date`` 与 ``remind_at`` 各自独立可填；两者都没填则永不提醒
    （见 ``notify.effective_remind_at``）。
    """
    task = repos.todos.create({
        "title": data["title"],
        "priority": data.get("priority", 2),
        "note": data.get("note", ""),
        "due_date": data.get("due_date"),
        "remind_at": data.get("remind_at"),
        "remind_early_minutes": int(data.get("remind_early_minutes") or 0),
        "source": MANUAL,
        "ref_type": data.get("ref_type", "none"),
        "ref_id": data.get("ref_id"),
        "status": OPEN,
    })
    return S.todo_out(task)


#: 改动其中任一项就要清掉 ``reminded_at``，否则改完时间也不会再提醒
_REMIND_RESET_FIELDS = ("due_date", "remind_at", "remind_early_minutes")


def update_task(repos: Repositories, task_id: str, data: dict) -> dict:
    """更新任务（标题 / 优先级 / 截止日 / 提醒时刻 / 备注）。

    ⚠️ 改了提醒相关字段就**清空 ``reminded_at``**：那是个「已提醒过」的标记，
    留着它等于「我把提醒时间从明天改到一小时后也不会响」。已发出去的站内信
    不撤回（那是历史记录），只是允许按新时刻再提醒一次。
    """
    task = repos.todos.get_or_404(task_id, "待办任务")
    payload: dict = {}
    for key in (
        "title", "priority", "note", "due_date", "remind_at",
        "remind_early_minutes", "ref_type", "ref_id",
    ):
        if key in data:
            payload[key] = data[key]
    if any(k in payload for k in _REMIND_RESET_FIELDS):
        payload["reminded_at"] = None
    if payload:
        repos.todos.update(task, payload)
    return S.todo_out(task)


def complete_task(repos: Repositories, task_id: str) -> dict:
    """标记完成。"""
    task = repos.todos.get_or_404(task_id, "待办任务")
    if not can_complete(task.status):
        raise RepositoryError(f"状态 {task.status} 不允许完成", 400)
    repos.todos.update(task, {
        "status": transition(task.status, COMPLETE),
        "completed_at": dt.datetime.now(),
    })
    return S.todo_out(task)


def cancel_task(repos: Repositories, task_id: str) -> dict:
    """取消任务。"""
    task = repos.todos.get_or_404(task_id, "待办任务")
    if not can_cancel(task.status):
        raise RepositoryError(f"状态 {task.status} 不允许取消", 400)
    repos.todos.update(task, {"status": transition(task.status, CANCEL)})
    return S.todo_out(task)


def reopen_task(repos: Repositories, task_id: str) -> dict:
    """重新激活（仅手动任务）。"""
    task = repos.todos.get_or_404(task_id, "待办任务")
    if not can_reopen(task.status, task.source):
        raise RepositoryError(
            f"状态 {task.status} / 来源 {task.source} 不允许重新激活", 400
        )
    repos.todos.update(task, {
        "status": transition(task.status, REOPEN, task.source),
        "completed_at": None,
        # 重新激活 = 用户打算再做一遍 ⇒ 允许再提醒一次
        "reminded_at": None,
    })
    return S.todo_out(task)


def delete_task(repos: Repositories, task_id: str) -> dict:
    """删除任务。"""
    task = repos.todos.get_or_404(task_id, "待办任务")
    repos.todos.delete(task)
    return {"id": task_id, "deleted": True}