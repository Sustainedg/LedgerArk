# AI生成
"""认证接口：注册 / 登录 / 当前用户信息。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.deps import get_session
from ..core.security import create_access_token, decode_token, hash_password, verify_password
from ..db.models import User
from ..schemas import UserLoginIn, UserRegisterIn, UserPatch
from ..services.seed import seed_user_data

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/setup-status", summary="检测是否需要首次初始化")
def setup_status(session: Session = Depends(get_session)) -> dict:
    user_count = session.execute(select(User)).scalars().all()
    return {
        "needsSetup": len(user_count) == 0,
        "userCount": len(user_count),
    }


def _bearer(request: Request) -> str:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="缺少 Bearer 令牌")
    return auth.removeprefix("Bearer ").strip()


@router.post("/register", summary="注册新用户")
def register(payload: UserRegisterIn, session: Session = Depends(get_session)) -> dict:
    exists = session.execute(
        select(User).where(User.username == payload.username)
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=409, detail="用户名已被占用")

    # 首个注册用户自动成为管理员
    user_count = len(session.execute(select(User)).scalars().all())
    user = User(
        username=payload.username,
        display_name=payload.display_name or payload.username,
        password_hash=hash_password(payload.password),
        is_admin=(user_count == 0),
    )
    session.add(user)
    session.flush()
    seed_user_data(session, user.id)
    token = create_access_token(subject=user.id, extra={"username": user.username})
    return {
        "token": token,
        "user": _user_dict(user),
    }


@router.post("/login", summary="登录")
def login(payload: UserLoginIn, session: Session = Depends(get_session)) -> dict:
    user = session.execute(
        select(User).where(User.username == payload.username)
    ).scalar_one_or_none()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    token = create_access_token(subject=user.id, extra={"username": user.username})
    return {
        "token": token,
        "user": _user_dict(user),
    }


@router.get("/me", summary="获取当前用户信息")
def me(request: Request, session: Session = Depends(get_session)) -> dict:
    user = _current_user(request, session)
    return _user_dict(user)


@router.put("/me", summary="更新当前用户信息")
def update_me(
    payload: UserPatch,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    user = _current_user(request, session)
    data = payload.model_dump(exclude_unset=True, by_alias=False)
    if "display_name" in data and data["display_name"]:
        user.display_name = data["display_name"]
    if "password" in data and data["password"]:
        user.password_hash = hash_password(data["password"])
    session.flush()
    return _user_dict(user)


def _current_user(request: Request, session: Session) -> User:
    token = _bearer(request)
    try:
        claims = decode_token(token)
    except Exception:
        raise HTTPException(status_code=401, detail="令牌无效或已过期")
    user_id = claims.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="令牌缺少用户标识")
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    return user


def _user_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "displayName": user.display_name,
        "isAdmin": user.is_admin,
        "createdAt": user.created_at.isoformat() if user.created_at else None,
    }
