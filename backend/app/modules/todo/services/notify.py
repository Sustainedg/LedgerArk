"""站内信通知的服务层。

第一期只有站内信一种通道，不引入 channel 字段。
任务创建 / 到期时调用 ``create_notification`` 产生通知记录。

通知清理（Retention）在 Phase 3 的调度器中实现（物理删除 90 天前已读通知）。
"""
from __future__ import annotations

import datetime as dt
import logging

from ....repositories.repos import Repositories
from ....services import serializers as S

log = logging.getLogger("ledger.todo.notify")

#: 只填了 due_date、没填具体提醒时刻时的**兜底时刻**（当天 09:00）。
#:
#: 为什么是 09:00 而不是 00:00：``_check_due`` 从「每天 08:00 跑一次」
#: 改成「每分钟跑一次」之后，00:00 会让「今天到期」的任务在午夜就弹提醒，
#: 那不是用户的意思（他要的是「今天该做了」，不是「今天刚开始」）。
#: 09:00 之后仍未处理，弹提醒正好打断一天的开头。
DEFAULT_REMIND_HOUR = 9
DEFAULT_REMIND_MINUTE = 0


def effective_remind_at(task) -> dt.datetime | None:
    """算出任务实际该在什么时刻提醒。

    优先级：

    1. ``remind_at`` 有值 —— 直接用（精确到分钟，用户显式设的）
    2. 只有 ``due_date`` —— 当天 09:00（:data:`DEFAULT_REMIND_HOUR`）
    3. 两者都没有 —— ``None``（永不提醒，如阈值类派生任务）

    再往前扣 ``remind_early_minutes`` 得到**实际触发时刻**。

    ⚠️ ``remind_at`` 与 ``due_date`` 各自可能被规则派生任务只设其一
    （时间类规则只给 due_date），所以这个函数是**全库唯一的到期时刻口径**，
    别处不许再写第二份「due_date 转 datetime」的逻辑。
    """
    if task.remind_at:
        base = task.remind_at
    elif task.due_date:
        base = dt.datetime.combine(
            task.due_date,
            dt.time(DEFAULT_REMIND_HOUR, DEFAULT_REMIND_MINUTE),
        )
    else:
        return None
    early = int(getattr(task, "remind_early_minutes", 0) or 0)
    return base - dt.timedelta(minutes=early) if early > 0 else base


def list_notifications(
    repos: Repositories,
    *,
    unread_only: bool = False,
    limit: int = 50,
) -> list[dict]:
    """通知列表，默认最近 50 条。"""
    rows = repos.notifications.list(limit=limit)
    if unread_only:
        rows = [n for n in rows if not n.is_read]
    return [S.notification_out(n) for n in rows]


def unread_count(repos: Repositories) -> int:
    """未读通知数。"""
    return repos.notifications.unread_count()


def mark_read(repos: Repositories, notification_id: str) -> dict:
    """标记单条已读。"""
    ntf = repos.notifications.get_or_404(notification_id, "通知")
    if not ntf.is_read:
        repos.notifications.update(ntf, {
            "is_read": True,
            "read_at": dt.datetime.now(),
        })
    return S.notification_out(ntf)


def mark_all_read(repos: Repositories) -> dict:
    """全部已读。"""
    rows = repos.notifications.list()
    now = dt.datetime.now()
    for ntf in rows:
        if not ntf.is_read:
            repos.notifications.update(ntf, {"is_read": True, "read_at": now})
    return {"markedAll": True}


def create_notification(
    repos: Repositories,
    *,
    todo_id: str | None,
    title: str,
    body: str = "",
) -> dict:
    """创建站内信（内部函数，任务创建 / 到期时调用）。

    受 ``Setting.todo_notify_in_app`` 开关控制：关闭时不产生通知。
    """
    setting = repos.settings.get_singleton()
    if setting.todo_notify_in_app is False:
        return {"skipped": True}

    ntf = repos.notifications.create({
        "todo_id": todo_id,
        "title": title,
        "body": body,
    })
    return S.notification_out(ntf)


# ------------------------------------------------------------------
# 到期检查（调度器与读时兜底共用）
# ------------------------------------------------------------------
def _in_app_enabled(repos: Repositories, user_id: str | None) -> bool:
    """该用户的站内信总开关是否打开。

    不能直接复用 :func:`create_notification` 里的 ``get_singleton()``：
    调度器是**跨用户**跑的（``Repositories`` 没带 user_id），
    ``get_singleton()`` 在那种情况下取的是 ``Setting.id == 1`` 那一行，
    等于拿 A 用户的开关决定 B 用户收不收得到提醒。多用户下这是错的。
    """
    if user_id:
        row = repos.settings.find_one(user_id=user_id)
    else:
        row = repos.settings.find_one(id=1)
    # 没有设置行 = 该用户还没建过设置 = 用默认值（开）
    if row is None:
        return True
    return row.todo_notify_in_app is not False


def _due_body(task, fire_at: dt.datetime) -> str:
    """到期通知正文：区分「刚到期」与「已逾期 N 天」。"""
    now = dt.datetime.now()
    days = (now.date() - fire_at.date()).days
    if days <= 0:
        return f"任务已到期（{fire_at:%m-%d %H:%M}）"
    if days == 1:
        return f"任务已逾期 1 天（原定 {fire_at:%m-%d %H:%M}）"
    return f"任务已逾期 {days} 天（原定 {fire_at:%m-%d %H:%M}）"


def check_due_tasks(
    repos: Repositories,
    *,
    now: dt.datetime | None = None,
) -> int:
    """扫描到期任务，发站内信并打幂等标记。返回本次新发的条数。

    判定三条件（缺一不可）：

    1. ``status == "open"`` —— 已完成 / 已取消的不再提醒
    2. :func:`effective_remind_at` 算出的时刻 **已过**（``<= now``）
    3. ``reminded_at IS NULL`` —— 本条任务还没提醒过

    幂等靠第 3 条（``Todo.reminded_at``），**不靠**「notifications 表里有没有
    同标题记录」—— 那种判据在用户改标题后会重复提醒，两个同名任务又会被
    误判成已提醒而漏发（这是 2026-10-07 修复前的实现）。

    本函数**不自己开事务**，由调用方给一个已开启事务的 ``repos``：
    调度器 job 与接口读时兜底都要复用它，两条路径的差别只在事务边界。
    """
    now = now or dt.datetime.now()
    created = 0
    for task in repos.todos.list():
        if task.status != "open" or task.reminded_at is not None:
            continue
        fire_at = effective_remind_at(task)
        if fire_at is None or fire_at > now:
            continue
        if not _in_app_enabled(repos, task.user_id):
            # 开关关着也**要打标记**，否则用户关掉提醒期间任务到期，
            # 之后重新打开开关会被补发一堆过期提醒（时间点已过，语义失真）。
            repos.todos.update(task, {"reminded_at": now})
            continue
        create_notification(
            repos,
            todo_id=task.id,
            title=task.title,
            body=_due_body(task, fire_at),
        )
        repos.todos.update(task, {"reminded_at": now})
        created += 1
    return created


def sweep_due(repos: Repositories) -> int:
    """读时兜底：用户看通知列表 / 未读数时，先补扫一遍到期任务。

    为什么需要这道兜底：调度器每 5 分钟跑一次，但**只在后端进程活着的时候**。
    用户建完待办就关机，第二天早上才开 —— 中间那十几个小时没人扫。
    有了这道兜底，只要他一打开应用看到铃铛，过期任务就补上提醒，
    不必等下一个轮询周期。``check_due_tasks`` 靠 ``reminded_at`` 幂等，
    调度器与兜底重复调用**不会**产生重复通知。

    异常吞掉：提醒是「锦上添花」，绝不该让通知列表接口因为它 500。
    """
    try:
        return check_due_tasks(repos)
    except Exception as exc:                          # noqa: BLE001
        log.warning("读时补扫到期任务失败（不影响通知列表） | %s: %s",
                    type(exc).__name__, exc)
        return 0

