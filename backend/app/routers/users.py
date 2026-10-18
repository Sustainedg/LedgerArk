# AI生成
"""用户管理接口：列表 / 创建 / 权限编辑 / 禁用启用 / 删除（仅管理员）。

**权限编辑**（``PATCH /api/users/{id}``）是本模块的核心：管理员可以改其他
用户的显示名、管理员标记、主模式（personal / enterprise）、启用状态，以及
**功能模块权限**（``module_permissions``）。

* 个人模式用户走**简单权限**：``module_permissions`` 留 NULL ⇒ 全部模块可访问；
* 企业模式用户走**精细化授权**：管理员按模块逐个开关，未列出的默认可访问。

约束：
* 不可编辑自己的管理员标记（避免误把自己降级后无人可管）；
* 不可把**最后一个管理员**降级（系统至少要留一个管理员入口）；
* 不可禁用 / 删除自己（已有端点守着，这里复用同一判据）。
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.deps import get_session, require_admin
from ..core.security import hash_password
from ..db.base import Base
from ..db.models import User
from ..schemas import UserCreateIn, UserStatusPatch, UserAdminPatch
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
        "mode": user.mode,
        "modulePermissions": user.module_permissions,
        "avatarUrl": user.avatar_url,
        "createdAt": user.created_at.isoformat() if user.created_at else None,
    }


@router.get("/modules", summary="可授权的功能模块目录")
def list_authorizable_modules(
    current_user: User = Depends(require_admin),
) -> dict:
    """返回全部可按模块授权的功能模块清单（id / label / summary）。

    与 ``GET /api/modules`` 的区别：那个是**账本视角**（按账本类型过滤、
    带运行状态）；这个是**用户视角**（全量目录，不受账本类型限制），
    供管理员在「用户管理 → 编辑」里给企业用户做精细化模块授权。
    系统级模块（如财务报表）不返回 —— 它们不可关停，授权无意义。
    """
    from ..core.config import MODULES
    items = [
        {"id": m["id"], "label": m["label"], "summary": m["summary"]}
        for m in MODULES
        if not m.get("system")
    ]
    return {"modules": items}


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
        is_admin=payload.is_admin,
        mode=payload.mode,
    )
    session.add(user)
    session.flush()
    seed_user_data(session, user.id)
    return {"user": _user_dict(user)}


@router.patch("/{user_id}", summary="管理员编辑用户权限")
def update_user(
    user_id: str,
    payload: UserAdminPatch,
    current_user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict:
    """管理员编辑其他用户：显示名 / 管理员标记 / 主模式 / 启用状态 / 模块权限。

    * 不可改自己的 ``is_admin``（避免误降级后无人可管）；
    * 不可把最后一个管理员降级；
    * 个人模式 → 企业模式时 ``module_permissions`` 保持原值（管理员可随后细化）；
    * 企业模式 → 个人模式时自动清空 ``module_permissions``（个人走简单权限）。
    """
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    data = payload.model_dump(exclude_unset=True, by_alias=False)

    # —— is_admin：保护最后一个管理员 ——
    if "is_admin" in data and data["is_admin"] is not None:
        if user_id == current_user.id and not data["is_admin"]:
            raise HTTPException(status_code=400, detail="不可取消自己的管理员权限")
        if user.is_admin and not data["is_admin"]:
            admin_count = session.execute(
                select(func.count()).select_from(User).where(User.is_admin.is_(True))
            ).scalar()
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="系统至少需要保留一个管理员")
        user.is_admin = data["is_admin"]

    # —— mode：企业→个人时清空模块权限 ——
    new_mode = data.get("mode")
    if new_mode is not None and new_mode != user.mode:
        user.mode = new_mode
        if new_mode == "personal":
            # 个人模式走简单权限，精细化授权无意义
            user.module_permissions = None

    if "is_active" in data and data["is_active"] is not None:
        if user_id == current_user.id and not data["is_active"]:
            raise HTTPException(status_code=400, detail="不可禁用自己的账户")
        user.is_active = data["is_active"]

    if "display_name" in data and data["display_name"] is not None:
        user.display_name = data["display_name"]

    # —— module_permissions：None 清空，dict 覆盖 ——
    if "module_permissions" in data:
        user.module_permissions = data["module_permissions"]

    session.flush()
    return _user_dict(user)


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
