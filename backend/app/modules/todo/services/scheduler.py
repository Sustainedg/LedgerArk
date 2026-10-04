"""待办模块后台调度（注册到 core.scheduler 全局调度器）。

三个 job：
    - todo_scan_rules        每天 01:30  规则扫描 → 派生任务 + 通知
    - todo_check_due         每天 08:00  手动任务到期 → 通知
    - todo_cleanup_notifications 每天 03:00  清理 90 天前已读通知

模块关停时 job 内部跳过执行（与 recurring 同模式）。
"""
from __future__ import annotations

import datetime as dt
import logging

from apscheduler.triggers.cron import CronTrigger

from ....core.scheduler import add_job

log = logging.getLogger("ledger.todo.scheduler")

#: 已读通知保留天数
NOTIFICATION_RETENTION_DAYS = 90


def register_jobs() -> None:
    """往全局调度器注册 todo 模块的三个 job。"""
    add_job("todo_scan_rules", _scan_rules, CronTrigger(hour=1, minute=30))
    add_job("todo_check_due", _check_due, CronTrigger(hour=8, minute=0))
    add_job("todo_cleanup_notifications", _cleanup_notifications, CronTrigger(hour=3, minute=0))


def _scan_rules() -> None:
    """扫描所有 enabled 规则，派生任务 + 通知。"""
    from ....db.engine import db
    from ....repositories.repos import Repositories
    from ....core.config import settings
    from .rules import scan_rules

    if not settings.module_enabled("todo"):
        log.debug("todo 模块未启用，跳过规则扫描")
        return

    today = dt.date.today()
    with db.transaction() as session:
        repos = Repositories(session)
        created = scan_rules(repos, today)
    if created:
        log.info("规则扫描完成 | 新建任务=%d", created)


def _check_due() -> None:
    """检查手动任务到期，产生通知。"""
    from ....db.engine import db
    from ....repositories.repos import Repositories
    from ....core.config import settings
    from .notify import create_notification

    if not settings.module_enabled("todo"):
        log.debug("todo 模块未启用，跳过到期检查")
        return

    today = dt.date.today()
    notified = 0

    with db.transaction() as session:
        repos = Repositories(session)
        for task in repos.todos.list():
            if task.status != "open" or not task.due_date:
                continue
            if task.due_date > today:
                continue
            #: 已有通知则跳过（避免重复通知）
            existing = [
                n for n in repos.notifications.list()
                if n.todo_id == task.id and n.title == task.title
            ]
            if existing:
                continue
            create_notification(
                repos,
                todo_id=task.id,
                title=task.title,
                body="任务已到期",
            )
            notified += 1

    if notified:
        log.info("到期检查完成 | 通知=%d", notified)


def _cleanup_notifications() -> None:
    """物理删除 90 天前的已读通知。"""
    from ....db.engine import db
    from ....repositories.repos import Repositories
    from ....core.config import settings
    from ....db.models import Notification

    if not settings.module_enabled("todo"):
        return

    cutoff = dt.datetime.now() - dt.timedelta(days=NOTIFICATION_RETENTION_DAYS)
    with db.transaction() as session:
        repos = Repositories(session)
        old = [
            n for n in repos.notifications.list()
            if n.is_read and n.read_at and n.read_at < cutoff
        ]
        for n in old:
            repos.notifications.delete(n)
    if old:
        log.info("通知清理完成 | 删除=%d", len(old))