"""收入分摊后台调度（注册到 ``core.scheduler`` 全局调度器）。

每天凌晨 02:00 扫描所有「已到期的下一期」的分摊计划，逐个执行一期摊销。

为什么是 02:00 而不是 01:00（定期交易用的那个点）
-------------------------------------------------
两个 job 都会在「本期该做的账还没做」这件事上动手，撞在一起时后跑的那个会
看到前一个刚写下的流水 —— 虽然不会算错（幂等靠「已执行期号反查」），
但日志里两条记录混在同一个事务边界里，排查时很难看出是谁写的。
错开一小时是最便宜的手段。

⚠️ job 内部**必须自判模块开关**：模块被关停时 job 要安静跳过，而不是
继续往账上写流水 —— 用户关掉模块的语义是「别再自动动了」。
"""
from __future__ import annotations

import logging

from apscheduler.triggers.cron import CronTrigger

from ....core.scheduler import add_job

log = logging.getLogger("ledger.income_share.scheduler")


def register_jobs() -> None:
    """往全局调度器注册收入分摊的 job。"""
    add_job("income_share_execute", _execute_due_shares, CronTrigger(hour=2, minute=0))


def _execute_due_shares() -> None:
    """扫描所有已到期的分摊计划，逐个执行一期。"""
    from ....core.config import settings
    from ....db.engine import db
    from ....repositories.repos import Repositories
    from .plans import execute_due

    if not settings.module_enabled("income_share"):
        log.debug("income_share 模块未启用，跳过调度执行")
        return

    with db.transaction() as session:
        repos = Repositories(session)
        executed, failures = execute_due(repos)

    for message in failures:
        log.error("收入分摊自动摊销失败 | %s", message)
    if executed:
        log.info("收入分摊调度完成 | executed=%d", executed)
    else:
        log.debug("收入分摊调度：本期没有到期的分摊计划")
