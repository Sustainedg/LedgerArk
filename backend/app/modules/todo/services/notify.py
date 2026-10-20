"""通知的服务层：**站内信 + Bark 系统推送**两条通道。

任务创建 / 到期时调用 ``create_notification`` —— 它一次负责两条通道：

* **站内信** —— 写 ``notifications`` 表，受 ``ledger_settings.module_settings`` 的 ``todo_notify_in_app`` 控制（**账本级**，2026-10-21 的 0031 迁移从用户级 ``Setting`` 搬来）；
* **Bark**   —— 推到手机的系统通知，受 ``notify_bark_enabled`` 控制（**账本级**）
  （发送逻辑在核心层 ``app/services/bark.py``，本模块只负责按用户的配置调它）。

两通道互不阻塞：Bark 推失败不影响站内信落库，反之亦然。

通知清理（Retention）在 Phase 3 的调度器中实现（物理删除 90 天前已读通知）。
"""
from __future__ import annotations

import datetime as dt
import logging

from ....repositories.repos import Repositories
from ....services import module_settings
from ....services import bark as bark_service
from ....services import serializers as S

log = logging.getLogger("ledger.todo.notify")

#: 只填了 ``due_date``、没填 ``due_time`` 时的**兜底时刻**（当天 09:00）。
#:
#: 为什么是 09:00 而不是 00:00：``_check_due`` 从「每天 08:00 跑一次」
#: 改成「每分钟跑一次」之后，00:00 会让「今天到期」的任务在午夜就弹提醒，
#: 那不是用户的意思（他要的是「今天该做了」，不是「今天刚开始」）。
#: 09:00 之后仍未处理，弹提醒正好打断一天的开头。
DEFAULT_REMIND_HOUR = 9
DEFAULT_REMIND_MINUTE = 0


def effective_remind_at(task) -> dt.datetime | None:
    """算出任务实际该在什么时刻提醒。

    ``due_date`` 是日期、``due_time`` 是**当天几点**（可空）：

    1. ``due_date`` + ``due_time`` → 那一刻；
    2. 只有 ``due_date`` → 当天 09:00（:data:`DEFAULT_REMIND_HOUR`）；
    3. ``due_date`` 为空 → ``None``（永不提醒，如阈值 / 频次类派生任务）。

    ``due_time`` 单独存在（没有 ``due_date``）时不参与 —— 没有日期就无从谈起几点。

    ⚠️ 这是**全库唯一的到期时刻口径**：``due_date`` 与 ``due_time`` 两列都可能
    被规则派生任务只设其一（时间类规则只给 ``due_date``），别处不许再写第二份
    「due_date 转 datetime」的逻辑。
    """
    if not task.due_date:
        return None
    return dt.datetime.combine(
        task.due_date,
        task.due_time or dt.time(DEFAULT_REMIND_HOUR, DEFAULT_REMIND_MINUTE),
    )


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
    user_id: str | None = None,
) -> dict:
    """发通知：站内信 + Bark 系统推送（内部函数，任务创建 / 到期时调用）。

    两条通道各有自己的开关，**任一条开就发那一条**：

    * 站内信 —— ``todo_notify_in_app``（**账本级**：本账的 ``ledger_settings.module_settings``）；
    * Bark   —— ``notify_bark_enabled``（**账本级**；发送细节见 ``services/bark.py``）。

    ``user_id`` 用在**跨用户调度**路径上：不传时退回 ``get_singleton()``
    （接口路径下就是当前用户）。两条通道都关时返回 ``{"skipped": True}``。
    """
    setting = _user_setting(repos, user_id) or repos.settings.get_singleton()

    created: dict | None = None
    if setting.todo_notify_in_app is not False:
        ntf = repos.notifications.create({
            "todo_id": todo_id,
            "title": title,
            "body": body,
        })
        created = S.notification_out(ntf)

    _push_bark(setting, title=title, body=body)
    return created or {"skipped": True}


# ------------------------------------------------------------------
# 到期检查（调度器与读时兜底共用）
# ------------------------------------------------------------------
def _user_setting(repos: Repositories, user_id: str | None):
    """取「**这本账 + 这个人**」的模块设置只读外观（2026-10-21 起）。

    🚨 这里有两层作用域，别把它简化成 user_id 一个维度：

    * **这些设置属于账本**（``ledger_settings.module_settings``）—— 站内信开关与
      Bark 配置都是本账待办的投递偏好。原先它们住在**用户级** ``Setting`` 单行表
      上，一个用户的多本账共享同一份：在 A 账本关掉站内信，B 账本也收不到。
      2026-10-21 起随其余模块设置一起搬到账本级。
    * 所以这里返回 ``module_settings.view(repos)`` —— 它按 ``repos`` 当前的作用域
      **先定账本**，再取该账本的模块配置。

    因此**传入的 ``repos`` 必须已经绑好目标账本**：``check_due_tasks`` 对每条任务
    用 ``repos.for_ledger(task.ledger_id, user_id=task.user_id)`` 投作用域，正是为此；
    接口路径传进来的 ``repos`` 本来就绑着当前账本。``user_id`` 参数保留是为了维持
    调用签名与语义可读（收件人是谁），作用域由 ``repos`` 承载。

    没有账本上下文时 ``view()`` 回退到该用户的默认账本那一条（见
    ``services/module_settings._row``）；连用户都没有时各字段取到 ``None``，
    各通道的缺省语义（**站内信默认开 / Bark 默认关**）照旧生效。
    """
    _ = user_id  # 作用域已由 repos 承载；保留参数是为了调用方语义清晰
    return module_settings.view(repos)


def _push_bark(setting, *, title: str, body: str) -> bool:
    """按某行设置的配置做 Bark 推送。异常全部吞掉 —— 推送是锦上添花，
    绝不能让它把任务落库 / 站内信这条主路径带崩。"""
    try:
        return bark_service.send_from_settings(setting, title=title, body=body)
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Bark 推送异常（忽略）| %s: %s", type(exc).__name__, exc)
        return False


def _in_app_enabled(repos: Repositories, user_id: str | None) -> bool:
    """本账的站内信总开关是否打开（**未配置 = 默认开**）。

    站内信没有成本（写一行 ``notifications``），默认开是对的。
    ``todo_notify_in_app`` 未配置时 ``view()`` 取到 ``None`` ⇒ 这里判为「开」。
    """
    row = _user_setting(repos, user_id)
    return row.todo_notify_in_app is not False


def _bark_enabled(repos: Repositories, user_id: str | None) -> bool:
    """本账的 Bark 推送是否可用（开关开 **且** 服务地址 + key 都配了）。

    未配置 = 默认**关** —— 与站内信相反：Bark 没配 device key 时发出去只会
    404/400，默认开等于一上线就报错。
    （原先这里还有一句「``row is None`` ⇒ 关」：那是「找不到**用户的**设置行」的
    判据。搬迁到账本级之后 ``view()`` 永远返回对象，缺省由各字段的 ``None`` 表达，
    ``is not False`` / ``is True`` 两种比较已经把缺省语义写清楚了。）
    """
    row = _user_setting(repos, user_id)
    return row.notify_bark_enabled is True and bark_service.is_configured(
        row.notify_bark_server, row.notify_bark_key
    )


def _notify_enabled(repos: Repositories, user_id: str | None) -> bool:
    """到期提醒的总闸：站内信或 Bark **任一条**能用就值得提醒。"""
    return _in_app_enabled(repos, user_id) or _bark_enabled(repos, user_id)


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

    🚨 **站内信必须投到任务自己所属的账本 + 收件人名下**：调度器是跨账本跑的
    （``Repositories(session)`` 不带作用域），拿它直接建通知的话
    ``ledger_id`` / ``user_id`` 双空 —— ``GET /api/todo/notifications``
    按账本过滤，用户**永远收不到这条提醒，而且不报错**。所以每条任务都用
    ``for_ledger(task.ledger_id, user_id=task.user_id)`` 单独投作用域。
    （读时兜底那条路径本来就绑着账本，投进去的结果与原来一致。）
    """
    now = now or dt.datetime.now()
    created = 0
    for task in repos.todos.list():
        if task.status != "open" or task.reminded_at is not None:
            continue
        fire_at = effective_remind_at(task)
        if fire_at is None or fire_at > now:
            continue
        #: 通知是「给谁的」有明确答案：任务属于哪个账本、哪个人 —— 与请求路径
        #: 下 `before_create` 自动注入的语义相同，只是这里得自己投。
        target = repos.for_ledger(task.ledger_id, user_id=task.user_id)
        if not _notify_enabled(target, task.user_id):
            # 两条通道都关着也**要打标记**，否则用户关掉提醒期间任务到期，
            # 之后重新打开开关会被补发一堆过期提醒（时间点已过，语义失真）。
            repos.todos.update(task, {"reminded_at": now})
            continue
        create_notification(
            target,
            todo_id=task.id,
            title=task.title,
            body=_due_body(task, fire_at),
            user_id=task.user_id,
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

