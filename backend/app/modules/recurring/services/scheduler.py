"""定期交易后台调度器。

使用 APScheduler 的 BackgroundScheduler，每天凌晨 1:00 扫描所有 active 且
``next_date <= today`` 的定期交易计划，逐个执行一期。

调度器需尊重模块开关：recurring 模块关停时调度器不执行（但调度器本身仍在运行，
只是 ``_execute_due_plans`` 内部会检查模块是否启用）。
"""
from __future__ import annotations

import datetime as dt
import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

log = logging.getLogger("ledger.recurring.scheduler")

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> None:
    """在 FastAPI lifespan 中启动调度器。"""
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = BackgroundScheduler()
    _scheduler.start()
    _scheduler.add_job(
        _execute_due_plans,
        CronTrigger(hour=1, minute=0),
        id="recurring_execute",
        replace_existing=True,
    )
    log.info("定期交易调度器已启动")


def shutdown_scheduler() -> None:
    """在 FastAPI lifespan 中关闭调度器。"""
    global _scheduler
    if _scheduler is None:
        return
    _scheduler.shutdown(wait=False)
    _scheduler = None
    log.info("定期交易调度器已关闭")


def _execute_due_plans() -> None:
    """扫描所有 active 且 next_date <= today 的定期计划，逐个执行。"""
    from ...db.engine import db
    from ...repositories.repos import Repositories
    from ...core.config import settings
    from .plans import execute_recurring_period

    if not settings.module_enabled("recurring"):
        log.debug("recurring 模块未启用，跳过调度执行")
        return

    today = dt.date.today()
    executed = 0
    failed = 0

    with db.transaction() as session:
        repos = Repositories(session)
        due = repos.recurring.due_plans(today)
        if not due:
            return

        log.info("定期交易调度：发现 %d 个到期计划", len(due))
        for plan in due:
            try:
                execute_recurring_period(repos, plan.id)
                executed += 1
            except Exception as e:
                failed += 1
                log.error("定期交易自动执行失败 | plan=%s err=%s", plan.id, e)

    log.info("定期交易调度完成 | executed=%d failed=%d", executed, failed)