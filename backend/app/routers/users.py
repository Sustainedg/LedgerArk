# AI生成
"""用户管理接口：列表 / 创建 / 禁用启用 / 删除（仅管理员）。"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.deps import get_session, require_admin
from ..core.security import hash_password
from ..db.models import (
    Account,
    AccountGroup,
    Currency,
    Installment,
    JournalEntry,
    JournalLine,
    Party,
    PeriodClosing,
    Reconciliation,
    Setting,
    Tag,
    Transaction,
    User,
)
from ..schemas import UserCreateIn, UserStatusPatch
from ..services.seed import seed_user_data

log = logging.getLogger("ledger.users")

router = APIRouter(prefix="/api/users", tags=["users"])


def _user_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "displayName": user.display_name,
        "isAdmin": user.is_admin,
        "isActive": user.is_active,
        "avatarUrl": user.avatar_url,
        "createdAt": user.created_at.isoformat() if user.created_at else None,
    }


@router.get("", summary="获取用户列表")
def list_users(
    current_user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    users = session.execute(select(User).order_by(User.created_at)).scalars().all()
    return {"users": [_user_dict(u) for u in users]}


@router.post("", summary="管理员创建新用户")
def create_user(
    payload: UserCreateIn,
    current_user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    exists = session.execute(
        select(User).where(User.username == payload.username)
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=409, detail="用户名已被占用")

    user = User(
        username=payload.username,
        display_name=payload.display_name or payload.username,
        password_hash=hash_password(payload.password),
        is_admin=False,
    )
    session.add(user)
    session.flush()
    seed_user_data(session, user.id)
    return {"user": _user_dict(user)}


@router.patch("/{user_id}/status", summary="禁用或启用用户")
def update_user_status(
    user_id: str,
    payload: UserStatusPatch,
    current_user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="不可禁用/启用自己的账户")

    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    user.is_active = payload.is_active
    session.flush()
    return _user_dict(user)


@router.delete("/{user_id}", summary="删除用户")
def delete_user(
    user_id: str,
    current_user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="不可删除自己的账户")

    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    _cascade_delete_user_data(session, user_id)

    avatar_url = user.avatar_url
    session.delete(user)
    session.flush()

    if avatar_url:
        old_filename = avatar_url.removeprefix("/avatars/")
        old_path = settings.avatar_storage_dir / old_filename
        try:
            old_path.unlink(missing_ok=True)
        except OSError:
            log.warning("删除头像文件失败：%s", old_path)

    return {"deleted": True, "id": user_id}


def _cascade_delete_user_data(session: Session, user_id: str) -> None:
    """级联删除用户的所有 per-user 数据。"""
    session.execute(delete(Transaction).where(Transaction.user_id == user_id))
    session.execute(delete(JournalLine).where(JournalLine.user_id == user_id))
    session.execute(delete(JournalEntry).where(JournalEntry.user_id == user_id))
    session.execute(delete(Installment).where(Installment.user_id == user_id))
    session.execute(delete(Reconciliation).where(Reconciliation.user_id == user_id))
    session.execute(delete(PeriodClosing).where(PeriodClosing.user_id == user_id))
    session.execute(delete(Account).where(Account.user_id == user_id))
    session.execute(delete(AccountGroup).where(AccountGroup.user_id == user_id))
    session.execute(delete(Tag).where(Tag.user_id == user_id))
    session.execute(delete(Party).where(Party.user_id == user_id))
    session.execute(delete(Setting).where(Setting.user_id == user_id))
    session.execute(delete(Currency).where(Currency.user_id == user_id))
    session.flush()
