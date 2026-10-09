"""待办模块后台调度（注册到 core.scheduler 全局调度器）。

三个 job：
    - todo_scan_rules        每天 01:30  规则扫描 → 派生任务 + 通知
    - todo_check_due         **每 5 分钟** 到期检查 → 站内信
    - todo_cleanup_notifications 每天 03:00  清理 90 天前已读通知

模块关停时 job 内部跳过执行（与 recurring 同模式）。

⚠️ ``todo_check_due`` 曾经是 ``CronTrigger(hour=8)`` —— 每天早上八点扫一次。
   对**常驻服务**没问题，但这是个本地应用：后端不开机的日子 job 根本不跑，
   等第二天开机补扫时任务早就过期，用户看到的是「到期了但一条提醒都没有」。
   实测 2026-10-07 就是这个状态：``todos`` 表里两个任务分别于 10-05 / 10-06
   到期，``notifications`` 表却一条都没有。所以改成分钟级轮询 ——
   轮询的代价只是每 5 分钟一次极轻的 SELECT，而漏提醒的代价是提醒功能形同虚设。
"""
from __future__ import annotations

import datetime as dt
import logging

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from ....core.scheduler import add_job

log = logging.getLogger("ledger.todo.scheduler")

#: 已读通知保留天数
NOTIFICATION_RETENTION_DAYS = 90

#: 到期检查轮询间隔（秒）。5 分钟 = 提醒最迟晚 5 分钟到，可接受。
DUE_CHECK_INTERVAL_SECONDS = 300


def register_jobs() -> None:
    """往全局调度器注册 todo 模块的三个 job。"""
    add_job("todo_scan_rules", _scan_rules, CronTrigger(hour=1, minute=30))
    add_job("todo_check_due", _check_due, IntervalTrigger(seconds=DUE_CHECK_INTERVAL_SECONDS))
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
    """检查到期任务，产生通知（站内信 + Bark 推送）。

    跨用户跑（``Repositories`` 不带 user_id），所以**不能**用
    ``repos.settings.get_singleton()`` 取总开关 —— 那取的是 ``Setting.id == 1``
    那一行。逐任务的开关判定在 ``notify._user_setting`` 里按 ``task.user_id`` 做
    （站内信看 ``todo_notify_in_app``、Bark 看 ``notify_bark_enabled``）。
    """
    from ....db.engine import db
    from ....repositories.repos import Repositories
    from ....core.config import settings
    from .notify import check_due_tasks

    if not settings.module_enabled("todo"):
        log.debug("todo 模块未启用，跳过到期检查")
        return

    with db.transaction() as session:
        repos = Repositories(session)
        notified = check_due_tasks(repos)

    if notified:
        log.info("到期检查完成 | 通知=%d", notified)


def _cleanup_notifications() -> None:
    """物理删除 90 天前的已读通知。"""
    from ....db.engine import db
    from ....repositories.repos import Repositories
    from ....core.config import settings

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
