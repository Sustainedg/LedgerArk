"""定期交易后台调度（注册到 core.scheduler 全局调度器）。

每天凌晨 01:00 扫描所有 active 且 ``next_date <= today`` 的定期交易计划，逐个执行一期。

调度器需尊重模块开关：recurring 模块关停时 job 内部跳过执行。
"""
from __future__ import annotations

import datetime as dt
import logging

from apscheduler.triggers.cron import CronTrigger

from ....core.scheduler import add_job

log = logging.getLogger("ledger.recurring.scheduler")


def register_jobs() -> None:
    """往全局调度器注册定期交易的 job。"""
    add_job("recurring_execute", _execute_due_plans, CronTrigger(hour=1, minute=0))


def _execute_due_plans() -> None:
    """扫描所有 active 且 next_date <= today 的定期计划，逐个执行。"""
    from ....db.engine import db
    from ....repositories.repos import Repositories
    from ....core.config import settings
    from .plans import execute_recurring_period

    if not settings.module_enabled("recurring"):
        log.debug("recurring 模块未启用，跳过调度执行")
        return

    today = dt.date.today()
    executed = +0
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