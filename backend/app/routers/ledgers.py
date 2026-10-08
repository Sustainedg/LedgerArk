"""账本管理接口：CRUD / 成员管理 / 切换默认账本。

设计文档：``docs/多账本与企业级用户体系设计.md`` §八。
"""
from __future__ import annotations

import datetime as dt
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core.deps import get_current_user, get_session
from ..db.base import Base
from ..db.models import Ledger, LedgerMember, User
from ..schemas import LedgerCreateIn, LedgerPatch, LedgerMemberAdd, LedgerMemberPatch

log = logging.getLogger("ledger.ledgers")

router = APIRouter(prefix="/api/ledgers", tags=["ledgers"])

#: 权限等级
_ROLE_RANK = {"read": 0, "write": 1, "admin": 2, "owner": 3}


# ------------------------------------------------------------------
# 辅助
# ------------------------------------------------------------------
def _ledger_dict(ledger: Ledger, role: str | None = None) -> dict:
    return {
        "id": ledger.id,
        "name": ledger.name,
        "kind": ledger.kind,
        "ownerUserId": ledger.owner_user_id,
        "orgId": ledger.org_id,
        "baseCurrency": ledger.base_currency,
        "description": ledger.description,
        "icon": ledger.icon,
        "isArchived": ledger.is_archived,
        "isActive": ledger.is_active,
        "createdAt": ledger.created_at.isoformat() if ledger.created_at else None,
        "role": role,
    }


def _member_dict(member: LedgerMember, username: str | None = None) -> dict:
    return {
        "id": member.id,
        "ledgerId": member.ledger_id,
        "userId": member.user_id,
        "username": username,
        "role": member.role,
        "invitedBy": member.invited_by,
        "joinedAt": member.joined_at.isoformat() if member.joined_at else None,
    }


def _resolve_role(session: Session, ledger: Ledger, user_id: str) -> str | None:
    """解析用户在某账本中的角色（owner 短路）。"""
    if ledger.owner_user_id == user_id:
        return "owner"
    member = session.execute(
        select(LedgerMember).where(
            LedgerMember.ledger_id == ledger.id,
            LedgerMember.user_id == user_id,
        )
    ).scalar_one_or_none()
    return member.role if member else None


def _require_role(session: Session, ledger_id: str, user_id: str, min_role: str) -> str:
    """校验权限，返回实际角色。不通过则抛 403。"""
    ledger = session.get(Ledger, ledger_id)
    if ledger is None:
        raise HTTPException(status_code=404, detail="账本不存在")
    role = _resolve_role(session, ledger, user_id)
    if role is None or _ROLE_RANK.get(role, -1) < _ROLE_RANK[min_role]:
        raise HTTPException(status_code=403, detail=f"需要 {min_role} 权限")
    return role


def _ledger_scoped_tables() -> tuple:
    """所有带 ``ledger_id`` 外键指向 ``ledgers.id`` 的表，按先子后父排序。"""
    tables = [
        t for t in Base.metadata.sorted_tables
        if "ledger_id" in t.columns
        and any(fk.column.table.name == "ledgers"
                for fk in t.columns["ledger_id"].foreign_keys)
    ]
    return tuple(reversed(tables))


def _cascade_delete_ledger_data(session: Session, ledger_id: str) -> None:
    """级联删除账本的**全部**数据（17 张 per-ledger 表 + 成员记录）。"""
    for table in _ledger_scoped_tables():
        session.execute(delete(table).where(table.c.ledger_id == ledger_id))
    session.execute(delete(LedgerMember).where(LedgerMember.ledger_id == ledger_id))
    session.flush()


# ------------------------------------------------------------------
# 账本 CRUD
# ------------------------------------------------------------------
@router.get("", summary="列出我能访问的账本")
def list_ledgers(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    owned = session.execute(
        select(Ledger).where(Ledger.owner_user_id == current_user.id)
    ).scalars().all()
    shared_ids = select(LedgerMember.ledger_id).where(
        LedgerMember.user_id == current_user.id
    )
    shared = session.execute(
        select(Ledger).where(Ledger.id.in_(shared_ids))
    ).scalars().all()
    seen: set[str] = set()
    ledgers: list[dict] = []
    for ledger in list(owned) + list(shared):
        if ledger.id in seen:
            continue
        seen.add(ledger.id)
        role = _resolve_role(session, ledger, current_user.id)
        ledgers.append(_ledger_dict(ledger, role))
    return {"ledgers": ledgers}


@router.post("", summary="创建账本")
def create_ledger(
    payload: LedgerCreateIn,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    if payload.kind != "personal":
        raise HTTPException(status_code=400, detail="目前仅支持创建个人账本")
    ledger = Ledger(
        name=payload.name,
        kind=payload.kind,
        owner_user_id=current_user.id,
        base_currency=payload.base_currency,
        description=payload.description,
        icon=payload.icon,
    )
    session.add(ledger)
    session.flush()
    member = LedgerMember(
        ledger_id=ledger.id,
        user_id=current_user.id,
        role="owner",
        joined_at=dt.datetime.now(),
    )
    session.add(member)
    session.flush()

    from ..repositories.repos import Repositories
    from ..services.seed import seed_reference_data
    from ..services.journaling import rebuild_journal
    from ..modules.personal.services.seed import seed_personal_reference_data

    repos = Repositories(session, user_id=current_user.id, ledger_id=ledger.id)
    seed_reference_data(repos)
    seed_personal_reference_data(repos)
    rebuild_journal(repos)
    session.flush()

    return {"ledger": _ledger_dict(ledger, "owner")}


@router.get("/{ledger_id}", summary="账本详情")
def get_ledger(
    ledger_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    ledger = session.get(Ledger, ledger_id)
    if ledger is None:
        raise HTTPException(status_code=404, detail="账本不存在")
    role = _resolve_role(session, ledger, current_user.id)
    if role is None:
        raise HTTPException(status_code=403, detail="无权访问该账本")
    return {"ledger": _ledger_dict(ledger, role)}


@router.patch("/{ledger_id}", summary="修改账本")
def patch_ledger(
    ledger_id: str,
    payload: LedgerPatch,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    _require_role(session, ledger_id, current_user.id, "admin")
    ledger = session.get(Ledger, ledger_id)
    data = payload.model_dump(exclude_unset=True, by_alias=False)
    for key, value in data.items():
        setattr(ledger, key, value)
    session.flush()
    role = _resolve_role(session, ledger, current_user.id)
    return {"ledger": _ledger_dict(ledger, role)}


@router.post("/{ledger_id}/archive", summary="归档账本")
def archive_ledger(
    ledger_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    _require_role(session, ledger_id, current_user.id, "owner")
    ledger = session.get(Ledger, ledger_id)
    ledger.is_archived = True
    session.flush()
    return {"ledger": _ledger_dict(ledger, "owner")}


@router.delete("/{ledger_id}", summary="删除账本（级联硬删）")
def delete_ledger(
    ledger_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    _require_role(session, ledger_id, current_user.id, "owner")
    ledger = session.get(Ledger, ledger_id)
    _cascade_delete_ledger_data(session, ledger_id)
    session.delete(ledger)
    session.flush()
    if current_user.default_ledger_id == ledger_id:
        current_user.default_ledger_id = None
    return {"deleted": True, "id": ledger_id}


# ------------------------------------------------------------------
# 切换默认账本
# ------------------------------------------------------------------
@router.put("/default/{ledger_id}", summary="切换当前激活账本")
def set_default_ledger(
    ledger_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    ledger = session.get(Ledger, ledger_id)
    if ledger is None:
        raise HTTPException(status_code=404, detail="账本不存在")
    role = _resolve_role(session, ledger, current_user.id)
    if role is None:
        raise HTTPException(status_code=403, detail="无权访问该账本")
    current_user.default_ledger_id = ledger_id
    session.flush()
    return {"defaultLedgerId": ledger_id}


# ------------------------------------------------------------------
# 账本成员管理
# ------------------------------------------------------------------
@router.get("/{ledger_id}/members", summary="账本成员列表")
def list_members(
    ledger_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    _require_role(session, ledger_id, current_user.id, "read")
    rows = session.execute(
        select(LedgerMember, User.username)
        .join(User, LedgerMember.user_id == User.id, isouter=True)
        .where(LedgerMember.ledger_id == ledger_id)
    ).all()
    return {"members": [_member_dict(m, uname) for m, uname in rows]}


@router.post("/{ledger_id}/members", summary="添加成员")
def add_member(
    ledger_id: str,
    payload: LedgerMemberAdd,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    _require_role(session, ledger_id, current_user.id, "admin")
    target = session.execute(
        select(User).where(User.username == payload.username)
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    existing = session.execute(
        select(LedgerMember).where(
            LedgerMember.ledger_id == ledger_id,
            LedgerMember.user_id == target.id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="该用户已是账本成员")
    ledger = session.get(Ledger, ledger_id)
    if target.id == ledger.owner_user_id:
        raise HTTPException(status_code=400, detail="owner 无需添加为成员")
    member = LedgerMember(
        ledger_id=ledger_id,
        user_id=target.id,
        role=payload.role,
        invited_by=current_user.id,
        joined_at=dt.datetime.now(),
    )
    session.add(member)
    session.flush()
    return {"member": _member_dict(member, target.username)}


@router.patch("/{ledger_id}/members/{user_id}", summary="修改成员角色")
def patch_member(
    ledger_id: str,
    user_id: str,
    payload: LedgerMemberPatch,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    _require_role(session, ledger_id, current_user.id, "admin")
    ledger = session.get(Ledger, ledger_id)
    if user_id == ledger.owner_user_id:
        raise HTTPException(status_code=400, detail="不能修改 owner 的角色")
    member = session.execute(
        select(LedgerMember).where(
            LedgerMember.ledger_id == ledger_id,
            LedgerMember.user_id == user_id,
        )
    ).scalar_one_or_none()
    if member is None:
        raise HTTPException(status_code=404, detail="成员不存在")
    member.role = payload.role
    session.flush()
    target = session.get(User, user_id)
    return {"member": _member_dict(member, target.username if target else None)}


@router.delete("/{ledger_id}/members/{user_id}", summary="移除成员")
def remove_member(
    ledger_id: str,
    user_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    _require_role(session, ledger_id, current_user.id, "admin")
    ledger = session.get(Ledger, ledger_id)
    if user_id == ledger.owner_user_id:
        raise HTTPException(status_code=400, detail="不能移除 owner")
    result = session.execute(
        delete(LedgerMember).where(
            LedgerMember.ledger_id == ledger_id,
            LedgerMember.user_id == user_id,
        )
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="成员不存在")
    session.flush()
    return {"deleted": True, "userId": user_id}