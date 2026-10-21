# AI生成
"""认证接口：注册 / 登录 / 当前用户信息 / 头像上传。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.deps import get_session
from ..core.security import create_access_token, decode_token, hash_password, verify_password
from ..db.models import User
from ..schemas import UserLoginIn, UserRegisterIn, UserPatch
from ..services.seed import seed_user_data

router = APIRouter(prefix="/api/auth", tags=["auth"])

_ALLOWED_AVATAR_TYPES = {"image/png", "image/jpeg", "image/webp"}
_ALLOWED_AVATAR_EXTS = {"png", "jpg", "jpeg", "webp"}
_MAX_AVATAR_SIZE = 2 * 1024 * 1024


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
    if not user.is_active:
        raise HTTPException(status_code=401, detail="账户已被禁用")
    token = create_access_token(subject=user.id, extra={"username": user.username})
    return {
        "token": token,
        "user": _user_dict(user),
    }


@router.get("/me", summary="获取当前用户信息")
def me(request: Request, session: Session = Depends(get_session)) -> dict:
    user = _current_user_any(request, session)
    return _user_dict(user)


@router.put("/me", summary="更新当前用户信息")
def update_me(
    payload: UserPatch,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    user = _current_user(request, session)
    data = payload.model_dump(exclude_unset=True, by_alias=False)
    if "username" in data and data["username"]:
        existing = session.execute(
            select(User).where(User.username == data["username"], User.id != user.id)
        ).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="用户名已被占用")
        user.username = data["username"]
    if "display_name" in data and data["display_name"]:
        user.display_name = data["display_name"]
    if "password" in data and data["password"]:
        user.password_hash = hash_password(data["password"])
    session.flush()
    return _user_dict(user)


@router.post("/avatar", summary="上传头像")
def upload_avatar(
    request: Request,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> dict:
    user = _current_user(request, session)

    content_type = (file.content_type or "").lower()
    if content_type not in _ALLOWED_AVATAR_TYPES:
        raise HTTPException(status_code=422, detail="仅支持 PNG/JPEG/WebP 格式")

    ext = "png"
    for e in _ALLOWED_AVATAR_EXTS:
        if e in content_type:
            ext = "jpg" if e == "jpeg" else e
            break

    data = file.file.read()
    if len(data) > _MAX_AVATAR_SIZE:
        raise HTTPException(status_code=422, detail="头像文件不可超过 2MB")

    filename = f"{user.id}_{int(time.time())}.{ext}"
    storage_dir = settings.avatar_storage_dir
    storage_dir.mkdir(parents=True, exist_ok=True)
    file_path = storage_dir / filename
    file_path.write_bytes(data)

    old_avatar_url = user.avatar_url
    user.avatar_url = f"/avatars/{filename}"
    session.flush()

    if old_avatar_url:
        old_filename = old_avatar_url.removeprefix("/avatars/")
        old_path = storage_dir / old_filename
        try:
            old_path.unlink(missing_ok=True)
        except OSError:
            pass

    return {"avatarUrl": user.avatar_url}


def _current_user(request: Request, session: Session) -> User:
    """从 JWT 解析当前用户（不接受 API Token）。

    被 ``api_tokens.py`` 的生成 / 查询 / 撤销复用 —— **刻意不接受 API Token**：
    用 API Token 管理 API Token 会让泄露的 token 能自我撤销 / 重置，
    从而把真正的用户锁在外面。token 管理只走登录态 JWT。
    """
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
    if not user.is_active:
        raise HTTPException(status_code=401, detail="账户已被禁用")
    return user


def _current_user_any(request: Request, session: Session) -> User:
    """从请求令牌解析当前用户，**同时接受 JWT 与个人 API Token**。

    供 ``GET /api/auth/me`` 等「读」端点使用 —— API Token 调用方需要能查
    自己的信息。**不**用于 token 管理（生成 / 撤销只走 ``_current_user``）。
    """
    from ..core.deps import _resolve_user_id
    user_id = _resolve_user_id(request, session)
    if not user_id:
        raise HTTPException(status_code=401, detail="令牌无效或已过期")
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    if not user.is_active:
        raise HTTPException(status_code=401, detail="账户已被禁用")
    return user


def _user_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "displayName": user.display_name,
        "isAdmin": user.is_admin,
        "isActive": user.is_active,
        "mode": user.mode,
        "modulePermissions": user.module_permissions,
        "avatarUrl": user.avatar_url,
        "defaultLedgerId": user.default_ledger_id,
        "createdAt": user.created_at.isoformat() if user.created_at else None,
    }
