"""任务状态机纯函数。

状态流转::

    open ──完成──> done
    open ──取消──> cancelled
    done/cancelled ──重新激活──> open（仅手动任务）

派生任务（``source="rule"``）不允许重新激活——条件是否满足由规则引擎判定，
不由用户决定。完成后条件再次满足时会重新生成（``done`` 不阻去重）。

去重判定（由 services 层调用 ``should_skip_dedup``）::

    open       → 跳过（任务还在，不重复创建）
    cancelled  → 跳过（用户主动忽略，不想被刷屏）
    done       → 允许重新创建（条件再次满足说明又出问题了）
"""
from __future__ import annotations

# ── 状态常量 ──
OPEN = "open"
DONE = "done"
CANCELLED = "cancelled"

#: 手动任务
MANUAL = "manual"
#: 规则派生任务
RULE = "rule"

VALID_STATUSES = (OPEN, DONE, CANCELLED)
VALID_SOURCES = (MANUAL, RULE)

# ── 动作常量 ──
COMPLETE = "complete"
CANCEL = "cancel"
REOPEN = "reopen"


def can_complete(status: str) -> bool:
    """是否允许标记完成。"""
    return status == OPEN


def can_cancel(status: str) -> bool:
    """是否允许取消。"""
    return status == OPEN


def can_reopen(status: str, source: str) -> bool:
    """是否允许重新激活。仅手动任务可从 done/cancelled 回到 open。"""
    return source == MANUAL and status in (DONE, CANCELLED)


def transition(status: str, action: str, source: str = MANUAL) -> str:
    """执行状态流转，返回新状态。

    :param status: 当前状态（open / done / cancelled）
    :param action: complete / cancel / reopen
    :param source: manual / rule
    :returns: 新状态
    :raises ValueError: 非法流转
    """
    if action == COMPLETE:
        if not can_complete(status):
            raise ValueError(f"状态 {status} 不允许完成")
        return DONE
    if action == CANCEL:
        if not can_cancel(status):
            raise ValueError(f"状态 {status} 不允许取消")
        return CANCELLED
    if action == REOPEN:
        if not can_reopen(status, source):
            raise ValueError(f"状态 {status} / 来源 {source} 不允许重新激活")
        return OPEN
    raise ValueError(f"未知动作 {action}")


def should_skip_dedup(status: str) -> bool:
    """去重判定：该状态的已有任务是否应跳过新任务创建。

    - ``open`` → 跳过：任务还在，不重复创建
    - ``cancelled`` → 跳过：用户主动忽略，不想被刷屏
    - ``done`` → 不跳过：允许重新创建（条件再次满足时）
    """
    return status in (OPEN, CANCELLED)