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
    executed = 0
    failed = 0

    with db.transaction() as session:
        #: 扫描用**无作用域**的 repos（要找的是所有账本里到期的计划），
        #: 执行时再逐个投回计划自己所属的账本 —— 见下面那行注释。
        scan = Repositories(session)
        due = scan.recurring.due_plans(today)
        if not due:
            return

        log.info("定期交易调度：发现 %d 个到期计划", len(due))
        for plan in due:
            try:
                # 🚨 两道都要，缺一不可：
                # ① ``for_ledger`` —— 拿 `scan` 直接执行的话，流水会是
                #    ``ledger_id = NULL``（``scope()`` 永远筛不到 ⇒ 用户看不见），
                #    而 ``rebuild_journal`` 更会退化成「全库重算」并在裸
                #    ``gl_equity`` 上撞外键 —— 定时记账**整笔失败**，且日志里
                #    只有一行「定期交易自动执行失败」，界面上毫无提示。
                #    user_id 留空 = 系统生成 ⇒ 前端记账人显示「系统」。
                # ② ``begin_nested`` —— 下面那个 ``except`` 是**吞掉异常继续跑**
                #    的，而整批共用一个事务。不套保存点的话，失败前已经 flush 的
                #    流水会被后面那次 commit 一起提交：**流水落了库、凭证却没重建**
                #    ⇒ 账面从此不平，而且没有任何提示（2026-10-15 在临时实例上
                #    实测到的就是这一种）。保存点让「一个计划 = 一个原子单元」。
                with session.begin_nested():
                    execute_recurring_period(scan.for_ledger(plan.ledger_id), plan.id)
                executed += 1
            except Exception as e:
                failed += 1
                log.error("定期交易自动执行失败 | plan=%s err=%s", plan.id, e)

    log.info("定期交易调度完成 | executed=%d failed=%d", executed, failed)