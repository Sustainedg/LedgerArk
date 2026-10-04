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
from ..db.base import Base
from ..db.models import User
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


def _user_scoped_tables() -> tuple:
    """所有「带 `user_id` 外键指向 `users.id`」的表，按**先子后父**排序。

    🚨 **这里刻意不维护手写清单。** 它曾经是一份手写的 12 张表清单，而库里实际有
    **17 张**：漏掉的 `todos` / `todo_rules` / `notifications` / `recurring_plans` /
    `attachments` 的 `user_id` 外键**又都没有** `ondelete="CASCADE"`，于是

        「用户一旦建过待办 / 规则 / 定期计划 / 附件，`DELETE /api/users/{id}`
          就 500 `FOREIGN KEY constraint failed`」

    —— 而且**只对建过那些数据的用户发作**（全新用户能删掉），看上去像偶发故障。
    文档当时也照抄了这 12 张，所以「文档与代码一致」并不能证明它是对的。

    改成从 `Base.metadata` 现推之后，**加一张带 `user_id` 的新表不必再回来补一行**。

    > 四张关联表（`transaction_tags` / `party_tags` / `installment_tags` /
    > `recurring_tags`）不在其中：它们没有 `user_id`，外键都带
    > `ondelete="CASCADE"`，删父行时由数据库自动清理。
    """
    tables = [
        t for t in Base.metadata.sorted_tables
        if "user_id" in t.columns
        and any(fk.column.table.name == "users"
                for fk in t.columns["user_id"].foreign_keys)
    ]
    # `sorted_tables` 是「被依赖的在前」（父表先出现），反序即「先删引用方」。
    # `notifications.todo_id → todos.id` 这类表间依赖也一并解决。
    return tuple(reversed(tables))


def _cascade_delete_user_data(session: Session, user_id: str) -> None:
    """级联删除用户的**全部** per-user 数据（表清单见 `_user_scoped_tables()`）。"""
    for table in _user_scoped_tables():
        session.execute(delete(table).where(table.c.user_id == user_id))
    session.flush()
