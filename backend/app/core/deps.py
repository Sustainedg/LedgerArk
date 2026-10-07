# AI生成
"""FastAPI 依赖注入。

本层只做「请求作用域对象的装配」：会话、仓储集合、PATCH 载荷解析，
不承载任何业务判断。
"""
from __future__ import annotations

import datetime as dt
from typing import Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..db.engine import db
from ..db.models import Setting, User
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from .security import decode_token
from .session_commit import SESSION_KEY, finish_session


def get_session(request: Request) -> Iterator[Session]:
    """请求级数据库会话，出栈时自动提交 / 回滚。

    ⚠️ **提交的真正时机不在本函数**：FastAPI 的 ``yield`` 依赖在响应发出**之后**
    才收尾，那时提交就晚了一步（客户端可能已经拿着成功响应发起了下一个请求）。
    真正的提交由 :class:`core.session_commit.SessionCommitMiddleware` 在响应体发出
    之前完成；这里保留 commit / rollback 只是兜底（例如响应流被中断时）。
    """
    session = db.session()
    request.scope[SESSION_KEY] = session
    try:
        yield session
        finish_session(session, commit=True)
    except Exception:
        finish_session(session, commit=False)
        raise
    finally:
        request.scope.pop(SESSION_KEY, None)
        session.close()


def _user_id_from_request(request: Request) -> str | None:
    """从 Authorization: Bearer <token> 提取 user_id，无令牌或无效时返回 None。"""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth.removeprefix("Bearer ").strip()
    try:
        claims = decode_token(token)
        return claims.get("sub")
    except Exception:
        return None


def get_repos(request: Request, session: Session = Depends(get_session)) -> Repositories:
    """请求级仓储集合，按 JWT 中的 user_id + User.default_ledger_id 隔离数据。

    ⚠️ 令牌里的 ``sub`` 必须对应一个**真实存在且启用**的用户。库被重置 /
    用户被删之后，前端可能仍持有一张指向已消失用户的旧令牌；若直接拿这个
    幽灵 user_id 去建 ``settings``（外键指向 users 表）会触发 IntegrityError→500，
    而前端只把 401 视为「令牌失效 → 清除并重登」，于是卡在「无法连接后端」的
    错误页。这里在装配仓储前先做校验，无效令牌统一归一成 401，让前端回到登录页。

    ``ledger_id`` 取自 ``User.default_ledger_id``：老库迁移前为 NULL，
    ``scope()`` 会回退到按 ``user_id`` 过滤（向前兼容）；迁移后按账本隔离。
    """
    user_id = _user_id_from_request(request)
    ledger_id: str | None = None
    if user_id is not None:
        user = session.get(User, user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail="用户不存在或已禁用")
        ledger_id = user.default_ledger_id
    return Repositories(session, user_id=user_id, ledger_id=ledger_id)


def get_current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> User:
    """从 JWT 解析 user_id → 查 User → 校验 is_active。"""
    user_id = _user_id_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="未认证")
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    if not user.is_active:
        raise HTTPException(status_code=401, detail="账户已被禁用")
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """管理员权限校验：非管理员返回 403。"""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="无权限")
    return current_user


def patch_payload(model) -> dict:
    """PATCH 语义：只取客户端**显式提交过**的字段。"""
    return model.model_dump(exclude_unset=True, by_alias=False)


def parse_date(value: str | None) -> dt.date | None:
    """查询参数里的 ``YYYY-MM-DD`` -> ``date``，路由层唯一的日期解析实现。

    空值返回 ``None``（= 该维度不过滤）。**格式非法一律抛 400**，
    而不是静默当成「不过滤」—— 后者会让用户以为筛选生效了，实际拿到了全量数据。
    """
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise RepositoryError(f"日期格式应为 YYYY-MM-DD，收到：{value}") from exc
