"""全局调度器（APScheduler BackgroundScheduler 单例）。

recurring / todo 等模块通过 ``add_job`` 注册自己的定时任务，
不再各自持有独立的 scheduler 实例。

调度器始终运行，模块关停时由 job 内部检查 ``settings.module_enabled()``
决定是否跳过执行（与 recurring 现有模式一致）。
"""
from __future__ import annotations

import logging
from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.base import BaseTrigger

log = logging.getLogger("ledger.scheduler")

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> None:
    """在 FastAPI lifespan 中启动全局调度器。"""
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = BackgroundScheduler()
    _scheduler.start()
    log.info("全局调度器已启动")


def shutdown_scheduler() -> None:
    """在 FastAPI lifespan 中关闭全局调度器。"""
    global _scheduler
    if _scheduler is None:
        return
    _scheduler.shutdown(wait=False)
    _scheduler = None
    log.info("全局调度器已关闭")


def add_job(job_id: str, func: Callable, trigger: BaseTrigger) -> None:
    """注册定时任务。

    ``trigger`` 收 APScheduler 的**任意** trigger 基类，不限 CronTrigger ——
    待办的到期检查用的是 ``IntervalTrigger``（每 5 分钟一次）。
    类型注解写死 CronTrigger 时，静态检查会把这个合法用法判成错。
    """
    if _scheduler is None:
        log.warning("调度器未启动，无法注册 job=%s", job_id)
        return
    _scheduler.add_job(func, trigger, id=job_id, replace_existing=True)
    log.info("已注册调度任务 | job=%s", job_id)


def remove_job(job_id: str) -> None:
    """移除定时任务。"""
    if _scheduler is None:
        return
    try:
        _scheduler.remove_job(job_id)
        log.info("已移除调度任务 | job=%s", job_id)
    except Exception:
        pass