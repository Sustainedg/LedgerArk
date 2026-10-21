# AI生成
"""FastAPI 依赖注入。

本层只做「请求作用域对象的装配」：会话、仓储集合、PATCH 载荷解析，
不承载任何业务判断。
"""
from __future__ import annotations

import datetime as dt
import hashlib
from typing import Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.engine import db
from ..db.models import User
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from .security import decode_token
from .session_commit import SESSION_KEY, finish_session


#: API Token 明文前缀。鉴权时见到 ``lat_`` 开头的 Bearer token 即走 API Token
#: 路径（查 ``users.api_token_hash``），不走 JWT 解码。
_API_TOKEN_PREFIX = "lat_"


def _hash_api_token(token: str) -> str:
    """API Token 的 SHA-256 哈希（十六进制，64 字符）。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _user_id_from_request(request: Request) -> str | None:
    """从 Authorization: Bearer <token> 提取 user_id，无令牌或无效时返回 None。

    支持两种 token：

    * **JWT**（登录态）—— 走 ``decode_token``，取 ``sub``。
    * **个人 API Token**（``lat_`` 前缀）—— 仅靠前缀**无法**确定身份，必须查库
      （``users.api_token_hash == sha256(token)``）。本函数只做 JWT 解码；
      API Token 的库查询在 :func:`_resolve_user_id` 里统一完成，避免在无 session
      的调用点（如 ``_bearer``）触发数据库访问。
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth.removeprefix("Bearer ").strip()
    if token.startswith(_API_TOKEN_PREFIX):
        # 标记「这是一个 API Token」，交给 _resolve_user_id 查库
        request.scope["api_token_plaintext"] = token
        return None
    try:
        claims = decode_token(token)
        return claims.get("sub")
    except Exception:
        return None


def _resolve_user_id(request: Request, session: Session) -> str | None:
    """统一的 user_id 解析：JWT 优先，API Token 次之。

    JWT 路径不碰数据库（``decode_token`` 自带签名校验）；API Token 路径按
    ``sha256(token)`` 查 ``users.api_token_hash``，命中且用户启用即返回 user_id。
    两条路径都未命中时返回 ``None``。
    """
    user_id = _user_id_from_request(request)
    if user_id is not None:
        return user_id
    plaintext = request.scope.pop("api_token_plaintext", None)
    if not plaintext:
        return None
    token_hash = _hash_api_token(plaintext)
    user = session.execute(
        select(User).where(User.api_token_hash == token_hash)
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        return None
    return user.id


def _ledger_id_from_request(request: Request, session: Session, user_id: str) -> str | None:
    """解析请求应绑定的账本 id。

    优先级：

    1. ``X-Ledger-Id`` 请求头 —— 显式指定要操作的账本（API Token 调用方跨账本用）。
       校验该用户对该账本有成员关系（owner 或 ``LedgerMember``），否则 403。
    2. ``User.default_ledger_id`` —— 未显式指定时回退到用户当前激活账本。

    ``X-Ledger-Id`` 指向不存在 / 无权限的账本时抛 403，而非静默回退到默认账本 ——
    否则调用方会以为在操作 A 账本，实际写到了默认账本，数据串了却不报错。
    """
    from ..db.models import Ledger, LedgerMember

    header_ledger_id = request.headers.get("X-Ledger-Id", "").strip() or None
    if header_ledger_id:
        ledger = session.get(Ledger, header_ledger_id)
        if ledger is None:
            raise HTTPException(status_code=403, detail="无权访问该账本")
        # owner 直接放行
        if ledger.owner_user_id == user_id:
            return header_ledger_id
        # 否则查成员关系
        member = session.execute(
            select(LedgerMember).where(
                LedgerMember.ledger_id == header_ledger_id,
                LedgerMember.user_id == user_id,
            )
        ).scalar_one_or_none()
        if member is None:
            raise HTTPException(status_code=403, detail="无权访问该账本")
        return header_ledger_id
    user = session.get(User, user_id)
    return user.default_ledger_id if user else None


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


def get_repos(request: Request, session: Session = Depends(get_session)) -> Repositories:
    """请求级仓储集合，按 user_id + ledger_id 隔离数据。

    user_id 解析支持 JWT 与个人 API Token 两条路径（见 :func:`_resolve_user_id`）；
    ledger_id 支持 ``X-Ledger-Id`` 请求头显式指定（见 :func:`_ledger_id_from_request`），
    未指定时回退到 ``User.default_ledger_id``。

    ⚠️ 令牌里的 ``sub`` 必须对应一个**真实存在且启用**的用户。库被重置 /
    用户被删之后，前端可能仍持有一张指向已消失用户的旧令牌；若直接拿这个
    幽灵 user_id 去建 ``settings``（外键指向 users 表）会触发 IntegrityError→500，
    而前端只把 401 视为「令牌失效 → 清除并重登」，于是卡在「无法连接后端」的
    错误页。这里在装配仓储前先做校验，无效令牌统一归一成 401，让前端回到登录页。
    """
    user_id = _resolve_user_id(request, session)
    ledger_id: str | None = None
    if user_id is not None:
        user = session.get(User, user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail="用户不存在或已禁用")
        ledger_id = _ledger_id_from_request(request, session, user_id)
    return Repositories(session, user_id=user_id, ledger_id=ledger_id)


def get_current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> User:
    """从令牌解析 user_id → 查 User → 校验 is_active。支持 JWT 与 API Token。"""
    user_id = _resolve_user_id(request, session)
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
