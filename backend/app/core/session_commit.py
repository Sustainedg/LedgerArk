"""把「请求级会话的提交」提到**响应体发给客户端之前**。

为什么需要它
------------
FastAPI 的 ``yield`` 依赖是在**响应发出之后**才收尾的（``fastapi/routing.py``：
``await response(scope, receive, send)`` 写在 ``async with AsyncExitStack()``
**之外**）。于是 ``get_session`` 里的 ``session.commit()`` 排在响应之后 ——
「接口返回 201」与「事务真正落库」之间存在一个窗口。

这个窗口是真实可观测的：客户端拿到成功响应后立刻发下一个请求（uvicorn 会并发
处理新连接，同步端点又跑在线程池里），后一个请求可能读不到刚写的数据。实测
表现为「重复月末结账偶发返回 500（``UNIQUE constraint failed: period_closings.period``）
而不是 400」—— 第二次结账没读到第一次刚写的那行，于是再插一次。

修法
----
包一层纯 ASGI 中间件，在**最后一个响应体分片发出之前**先把会话收尾
（2xx/3xx 提交，4xx/5xx 回滚）。这样客户端看到成功时，数据一定已经落库。

为什么不用 ``BaseHTTPMiddleware``：它自己也拿不到「响应发出前」这个精确时刻；
纯 ASGI 中间件包 ``send`` 是唯一干净的做法。
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

log = logging.getLogger("ledger")

#: 请求级会话挂在 ASGI scope 上的键。同步端点跑在线程池里，ContextVar 不会
#: 传回事件循环线程，所以只能借 scope 这个同一个 dict 对象来传递。
SESSION_KEY = "_ledger_session"
#: 会话已收尾的标记（放在 ``session.info`` 里，保证提交 / 回滚只做一次）
FINISHED_KEY = "_ledger_finished"


def finish_session(session: Session, *, commit: bool) -> None:
    """提交或回滚请求级会话。**幂等** —— 重复调用不会二次提交。"""
    if session.info.get(FINISHED_KEY):
        return
    session.info[FINISHED_KEY] = True
    if commit:
        session.commit()
    else:
        session.rollback()


class SessionCommitMiddleware:
    """在响应体发给客户端之前收尾请求级数据库会话（见模块文档）。"""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        status = 500

        async def send_wrapper(message: dict) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                session = scope.get(SESSION_KEY)
                if session is not None:
                    try:
                        finish_session(session, commit=status < 400)
                    except Exception:  # noqa: BLE001
                        # 走到这里响应头已经发出去了，改不了状态码，只能回滚并记日志
                        log.exception("响应前提交失败，已回滚该请求的改动")
                        try:
                            session.rollback()
                        except Exception:  # noqa: BLE001
                            log.exception("回滚也失败了")
            await send(message)

        await self.app(scope, receive, send_wrapper)
