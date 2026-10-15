"""操作日志：**记录**（中间件，自动）、**查询**（日志页，只读）。

为什么记录走中间件，而不是在每个路由里调一次
--------------------------------------------
「把每次写操作记下来」这件事有三种实现位置，取舍如下：

1. **每个路由处理函数里调一次 ``record()``** —— 全库 214 个操作，其中写操作近百。
   漏一个是**静默**的：日志页会少一类动作，而没有任何东西会变红。而且它把
   「审计」这件事的责任摊给了每一个新写的接口。
2. **仓储层钩子（``BaseRepository.after_write``）** —— 诱人，但会爆炸：
   ``services/journaling`` 每次写流水都会**整本重建**分录（先删后插），
   于是「记一笔支出」这一下会在日志里长出几十条 ``journal_line``。
   审计日志被噪音淹没的效果，等同于没有。
3. **一个 ASGI 中间件**（本模块采用）—— 只看 ``method + path``，与业务代码零耦合，
   新加的写接口**天然被覆盖**，没有「忘了埋点」这条路径。

代价是它只知道「谁、什么时候、打了哪个接口」，不知道业务细节（改成了什么值）。
那是**有意的取舍**：日志的职责是回答「谁动过这笔账」，而不是做数据版本快照 ——
后者是另一件更重的事（回滚、差异对比），本项目没做。

三道闸（缺一条就会记错）
------------------------
1. **只记写方法**：``domain.audit.is_recordable()``（``MUTATING_METHODS``）。
2. **只记成功**（``status < 400``）：失败的写请求在业务侧已**整笔回滚**
   （``core.session_commit.py``：4xx/5xx 一律 rollback）。把回滚掉的请求记成
   「他改了数据」是**假证据**，比不记更坏 —— 排查时会照着一条根本没发生的事去查。
3. **失败不影响业务**：写日志的异常一律吞掉并记 error 日志。
   用户的操作已经成功了，不该因为「审计写不进去」而看到 500。
   代价是审计可能漏记（极端情况），这个方向的失效是**可接受**的；
   反方向（日志写失败却让业务失败）不可接受。

会话与时机
----------
写日志**必须另开一个会话**，而且必须在**业务会话提交之后**：业务回滚时不能留下日志。
中间件在 ``main.py`` 里的注册顺序把这一点钉死了 —— 它排在
``SessionCommitMiddleware`` **外层**（后注册 = 更外层），于是它的
``send_wrapper`` 跑在业务提交**之后**；同时它排在 CORS / GZip 之内，
不干扰那两个的既有行为。改 ``main.py`` 的中间件顺序会**静默**破坏这条判据。
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.security import decode_token
from ..db.engine import db
from ..db.models import OperationLog, User
from ..domain import audit as audit_domain
from ..repositories.repos import Repositories
from .serializers import operation_log_out

log = logging.getLogger("ledger.audit")

#: 接口支持的观察范围。缺省 ``ledger``。
#: * ``mine``   —— 只看自己（跨账本）
#: * ``ledger`` —— 本账本全部成员（**缺省**；也是日志页唯一使用的档位）
#: * ``all``    —— 跨账本，**仅管理员**（在路由器层用 is_admin 把关）
#:
#: 🚨 **2026-10-15 起，日志页不再暴露 ``mine`` / ``all``** —— 那一页只认
#: 「当前账本」，与「在哪个账本就看哪个账本」对齐（见 `docs/核心/操作日志.md` §六）。
#: 这两档**在接口层保留**，留给 ``?scope=`` 直连排查与运维；别因为这里还列着，
#: 就以为页面上该有范围档位。
SCOPES: tuple[str, ...] = ("ledger", "mine", "all")

DEFAULT_SCOPE = "ledger"


# ==================================================================
# 一、记录
# ==================================================================
def _bearer_user_id(scope: dict) -> str | None:
    """从 ASGI scope 的请求头里取令牌并解出 ``sub``。

    刻意**不 import ``core.deps``**（那里是给 FastAPI 依赖注入用的，
    每个函数都要 ``Request`` 对象，而中间件层只有裸 scope）。判据本身很短，
    真正的密码学都在 ``core.security.decode_token`` —— 那才是唯一出口。
    """
    for key, value in scope.get("headers") or ():
        if key == b"authorization":
            text = value.decode("latin-1", "ignore")
            if not text.startswith("Bearer "):
                return None
            try:
                return decode_token(text.removeprefix("Bearer ").strip()).get("sub")
            except Exception:                                    # noqa: BLE001
                return None
    return None


def _client_ip(scope: dict) -> str | None:
    client = scope.get("client")
    return client[0] if client else None


def record(
    *,
    user_id: str | None,
    ledger_id: str | None,
    method: str,
    path: str,
    status: int,
    ip: str | None = None,
) -> None:
    """落一条日志。**任何异常都不往外抛**（理由见模块文档第 3 条）。"""
    try:
        action = audit_domain.action_of(method, path)
        target_type = audit_domain.resource_of(path)
        target_id = audit_domain.target_id_of(path)
        with db.transaction() as session:
            # ledger_id 由调用方给（中间件已经从 users 表读到了），给不出就回查一次 ——
            # 这是 `record()` 能被非中间件调用方（如将来的「系统事件」）复用的前提。
            if ledger_id is None and user_id:
                ledger_id = _active_ledger_id(session, user_id)
            repos = Repositories(session)
            repos.operation_logs.create({
                "user_id": user_id,
                "ledger_id": ledger_id,
                "action": action,
                "target_type": target_type,
                "target_id": target_id,
                "summary": audit_domain.summarize(action, target_type, target_id),
                "method": method.upper(),
                "path": path,
                "status": int(status),
                "ip": ip,
            })
    except Exception:                                            # noqa: BLE001
        log.exception("操作日志写入失败（已忽略，不影响本次请求）| %s %s", method, path)


def _active_ledger_id(session: Session, user_id: str) -> str | None:
    """读用户**当前激活账本**（写入时取快照，不回查）。"""
    return session.execute(
        select(User.default_ledger_id).where(User.id == user_id)
    ).scalar_one_or_none()


class AuditMiddleware:
    """把成功的写请求记进操作日志（见模块文档）。"""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "")
        path = scope.get("path", "")
        # 第一道闸放在最前面：读请求占绝大多数，不该为它们包一层 send_wrapper
        if not audit_domain.is_recordable(method, path):
            await self.app(scope, receive, send)
            return

        status = 500

        async def send_wrapper(message: dict) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                # 到这里业务会话已经提交/回滚完毕（本中间件在 SessionCommitMiddleware
                # 之外层），status 也是最终值 ⇒ 可以安全地判断「这次到底成没成」。
                if status < 400:
                    # 账本快照**由 record() 在自己的会话里取**（不在这里先开一个
                    # 会话查一次再写一次）：写一个日志行只该开一个会话。
                    record(user_id=_bearer_user_id(scope), ledger_id=None, method=method,
                           path=path, status=status, ip=_client_ip(scope))
            await send(message)

        await self.app(scope, receive, send_wrapper)


# ==================================================================
# 二、查询（日志页）
# ==================================================================
def normalize_scope(value: str | None, *, is_admin: bool) -> str:
    """把请求里的 ``scope`` 收敛到合法值，并**挡住非管理员的跨账本请求**。

    非管理员传 ``all`` 时**静默降级成 ``ledger``** 而不是报 403：这个值要么来自
    手改的 ``?scope=``、要么来自日志页（页面已**不发** ``scope``，缺省就是
    ``ledger``），两种情形下弹一个错误框都没有意义 —— 回到他能看的那一档即可
    （与 ``canonicalTab`` 的兜底同一套做法）。
    """
    want = (value or "").strip()
    if want not in SCOPES:
        want = DEFAULT_SCOPE
    if want == "all" and not is_admin:
        return DEFAULT_SCOPE
    return want


def list_logs(
    repos: Repositories,
    *,
    viewer_user_id: str | None,
    viewer_ledger_id: str | None,
    scope: str = DEFAULT_SCOPE,
    user_id: str | None = None,
    actions: list[str] | None = None,
    target_types: list[str] | None = None,
    target_id: str | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    keyword: str | None = None,
    page: int = 0,
    size: int = 50,
) -> dict:
    """分页日志 + 每行附带操作人显示名。"""
    rows, total = repos.operation_logs.query(
        viewer_user_id=viewer_user_id,
        viewer_ledger_id=viewer_ledger_id,
        scope=scope,
        user_id=user_id,
        actions=actions,
        target_types=target_types,
        target_id=target_id,
        date_from=date_from,
        date_to=date_to,
        keyword=keyword,
        page=page,
        size=size,
    )
    names = _user_labels(repos.session, [r.user_id for r in rows])
    items = []
    for row in rows:
        data = operation_log_out(row)
        data["actor"] = names.get(row.user_id or "", {})
        items.append(data)
    pages = (total + size - 1) // size if size else 0
    return {
        "items": items,
        "total": total,
        "page": page,
        "pages": pages,
        "size": size,
        "scope": scope,
    }


def overview(
    repos: Repositories,
    *,
    viewer_user_id: str | None,
    viewer_ledger_id: str | None,
    scope: str = DEFAULT_SCOPE,
) -> dict:
    """日志页顶部那几格：总条数 / 今日 / 操作人榜 / 动作榜 / 资源榜。

    下拉选项（操作人 / 动作 / 资源类型）与筛选用的取值域都从**同一份分组统计**
    长出来 —— 于是「下拉里有这个选项，选出来却一条都没有」这种事不会发生。
    """
    repo = repos.operation_logs
    # 三个统计的范围条件必须逐字一致 —— 统一从这份 kw 取。
    # ``scope`` 不在 kw 里：``count_in_scope`` 把它声明成**必填**参数，
    # 若这里再塞一份就会 ``got multiple values for keyword argument 'scope'``。
    kw = {
        "viewer_user_id": viewer_user_id,
        "viewer_ledger_id": viewer_ledger_id,
    }
    actor_rows = repo.group_counts(OperationLog.user_id, scope=scope, **kw)
    names = _user_labels(repos.session, [uid for uid, _ in actor_rows])
    actors = []
    for uid, count in actor_rows:
        info = names.get(uid or "", {})
        actors.append({
            "userId": uid,
            "username": info.get("username") or "",
            "displayName": info.get("displayName") or (uid or "已删除用户"),
            "count": count,
        })
    action_rows = dict(repo.group_counts(OperationLog.action, scope=scope, **kw))
    target_rows = dict(repo.group_counts(OperationLog.target_type, scope=scope, **kw))
    today_start = dt.datetime.combine(dt.date.today(), dt.time.min)
    return {
        "scope": scope,
        "total": repo.count_in_scope(scope=scope, **kw),
        "today": repo.count_in_scope(scope=scope, since=today_start, **kw),
        "actors": actors,
        # 动作 / 资源两项按**词汇表的声明顺序**下发（不是按条数），
        # 这样下拉里的顺序稳定，不会因为今天删得多「删除」就跳到最前面。
        "actions": [
            {"action": a, "label": audit_domain.ACTION_LABELS.get(a, a),
             "count": action_rows.get(a, 0), "present": a in action_rows}
            for a in audit_domain.ACTIONS
        ],
        "targetTypes": [
            {"type": t, "label": audit_domain.TARGET_LABELS.get(t, t),
             "count": target_rows.get(t, 0), "present": t in target_rows}
            for t in audit_domain.TARGET_TYPES
        ],
    }


def _user_labels(session: Session, user_ids: list[str | None]) -> dict[str, dict]:
    """``{user_id: {username, displayName}}``；查不到的 id 由调用方降级显示原始 id。"""
    ids = sorted({u for u in user_ids if u})
    if not ids:
        return {}
    rows = session.execute(
        select(User.id, User.username, User.display_name).where(User.id.in_(ids))
    ).all()
    return {
        r[0]: {"username": r[1] or "", "displayName": r[2] or r[1] or r[0]}
        for r in rows
    }


__all__ = [
    "AuditMiddleware",
    "DEFAULT_SCOPE",
    "SCOPES",
    "list_logs",
    "normalize_scope",
    "overview",
    "record",
]
