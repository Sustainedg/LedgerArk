"""待办任务与通知接口（可关停模块路由）。

路由前缀 ``/api/todo``，由 ``main.py`` 经 ``module_runtime`` 挂载。
模块关停时路由从运行期路由表摘掉（不是运行时 404）。

服务层在 ``modules/todo/services/``，本路由层只做入参校验 + 调服务层 + 序列化。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_current_user, get_repos, patch_payload
from ..db.models import User
from ..repositories.repos import Repositories
from ..schemas import TodoCreate, TodoPatch, TodoRuleCreate, TodoRulePatch
from ..modules.todo.services import tasks as task_service
from ..modules.todo.services import notify as notify_service
from ..modules.todo.services import rules as rule_service

router = APIRouter(prefix="/api/todo", tags=["todo"])


# ------------------------------------------------------------------
# 任务
# ------------------------------------------------------------------
@router.get("/tasks", summary="待办任务列表")
def list_tasks(
    status: str | None = None,
    source: str | None = None,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return task_service.list_tasks(repos, status=status, source=source)


@router.get("/tasks/{task_id}", summary="待办任务详情")
def get_task(task_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return task_service.get_task(repos, task_id)


@router.post("/tasks", status_code=201, summary="创建手动任务")
def create_task(payload: TodoCreate, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return task_service.create_task(repos, payload.model_dump(by_alias=False))


@router.patch("/tasks/{task_id}", summary="更新任务")
def update_task(
    task_id: str,
    payload: TodoPatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return task_service.update_task(repos, task_id, patch_payload(payload))


@router.post("/tasks/{task_id}/complete", summary="标记完成")
def complete_task(task_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return task_service.complete_task(repos, task_id)


@router.post("/tasks/{task_id}/cancel", summary="取消任务")
def cancel_task(task_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return task_service.cancel_task(repos, task_id)


@router.post("/tasks/{task_id}/reopen", summary="重新激活（仅手动任务）")
def reopen_task(task_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return task_service.reopen_task(repos, task_id)


@router.delete("/tasks/{task_id}", summary="删除任务")
def delete_task(task_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return task_service.delete_task(repos, task_id)


# ------------------------------------------------------------------
# 通知（站内信）
# ------------------------------------------------------------------
@router.get("/notifications", summary="通知列表")
def list_notifications(
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    notify_service.sweep_due(repos)
    return notify_service.list_notifications(repos, unread_only=unread_only, limit=limit)


@router.get("/notifications/unread_count", summary="未读通知数")
def unread_count(_user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    notify_service.sweep_due(repos)
    return {"count": notify_service.unread_count(repos)}


@router.patch("/notifications/{notification_id}/read", summary="标记已读")
def mark_read(notification_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return notify_service.mark_read(repos, notification_id)


@router.post("/notifications/read_all", summary="全部已读")
def mark_all_read(_user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return notify_service.mark_all_read(repos)

# ------------------------------------------------------------------
# 规则（规则引擎）
# ------------------------------------------------------------------
@router.get("/rules", summary="规则列表")
def list_rules(_user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> list[dict]:
    return rule_service.list_rules(repos)


@router.post("/rules", status_code=201, summary="创建规则")
def create_rule(payload: TodoRuleCreate, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return rule_service.create_rule(repos, payload.model_dump(by_alias=False))


@router.patch("/rules/{rule_id}", summary="更新规则")
def update_rule(
    rule_id: str,
    payload: TodoRulePatch,
    _user: User = Depends(get_current_user),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return rule_service.update_rule(repos, rule_id, patch_payload(payload))


@router.post("/rules/{rule_id}/enable", summary="启用规则")
def enable_rule(rule_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return rule_service.enable_rule(repos, rule_id)


@router.post("/rules/{rule_id}/disable", summary="禁用规则")
def disable_rule(rule_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return rule_service.disable_rule(repos, rule_id)


@router.delete("/rules/{rule_id}", summary="删除规则")
def delete_rule(rule_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> dict:
    return rule_service.delete_rule(repos, rule_id)


@router.post("/rules/{rule_id}/test", summary="试运行（返回会派生的任务，不落库）")
def test_rule(rule_id: str, _user: User = Depends(get_current_user), repos: Repositories = Depends(get_repos)) -> list[dict]:
    return rule_service.test_rule(repos, rule_id)