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
        # 会计准则：创建时选定，不可变更。老库 ADD COLUMN 后有 server_default 兜底。
        "accountingStandard": getattr(ledger, "accounting_standard", None) or "general",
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


#: 有 ``ledger_id`` 列、但**不是账本数据**的表 —— 删账本时**不能**连带清掉。
#:
#: 2026-10-21（0032 迁移）起这份名单**空了**，而且是**结构性地**空了：
#: 唯一在册的 ``settings`` 之所以会出现在下面的推导结果里，只因为 `a3e21b5`
#: 批量加列时它跟着拿到了一个 ``ledger_id`` 列 + 外键，而那个列**从未被读写**
#: （本表 ``ledger_scoped = False``）。0032 迁移把它 DROP 掉了
#: ⇒ 「用户级表单行被误当账本数据、删账本时连主题一起删掉」这件事
#: **不再可能存在**，这份手写豁免也就不必再维护 ——
#: 让名单不需要存在，比记得维护名单可靠。
#:
#: ⚠️ 若将来又给某张用户级表加了 ``ledger_id``，**先问它该不该加**；
#: 真需要豁免时再加回这里，并在 ``Setting`` 的类注释里记下原因。
LEDGER_CASCADE_SKIP = frozenset()


def _ledger_scoped_tables() -> tuple:
    """所有带 ``ledger_id`` 外键指向 ``ledgers.id`` 的表，按先子后父排序。

    用户级表（`LEDGER_CASCADE_SKIP`，当前为空）不在其中 —— 用户级表**不该有**
    ``ledger_id`` 列；历史上 ``settings`` 有一份残留列，0032 迁移已删除。
    """
    tables = [
        t for t in Base.metadata.sorted_tables
        if "ledger_id" in t.columns
        and t.name not in LEDGER_CASCADE_SKIP
        and any(fk.column.table.name == "ledgers"
                for fk in t.columns["ledger_id"].foreign_keys)
    ]
    return tuple(reversed(tables))


def _cascade_delete_ledger_data(session: Session, ledger_id: str) -> None:
    """级联删除账本的**全部**数据（表清单由 `_ledger_scoped_tables()` 现推 + 成员记录）。

    ⚠️ 刻意**不写死表数**：这份清单必须是 `Base.metadata` 的投影，
    写死的数字每加一张账本表就腐烂一次（`users.py` 那侧的手写清单就栽过 ——
    漏掉后加的表 ⇒ 「建过待办的用户删不掉」，而且只对建过数据的用户发作）。
    """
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
    # team 账本必须挂在组织下（org_id 必填），目前没有组织创建入口，
    # 所以暂时只放行 personal / enterprise。enterprise 暂以个人身份持有
    # （org_id=NULL），等组织管理接口落地后再补 org_id 绑定。
    if payload.kind == "team":
        raise HTTPException(status_code=400, detail="团队账本需先创建组织，暂不支持")
    if payload.kind not in ("personal", "enterprise"):
        raise HTTPException(status_code=400, detail=f"不支持的账本类型：{payload.kind}")
    ledger = Ledger(
        name=payload.name,
        kind=payload.kind,
        owner_user_id=current_user.id,
        base_currency=payload.base_currency,
        description=payload.description,
        icon=payload.icon,
        # 会计准则在创建时选定，不可变更。个人账本恒为 general。
        accounting_standard=payload.accounting_standard if payload.kind != "personal" else "general",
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
    from ..services import recompute as recompute_service
    from ..services.module_states import (
        default_overrides_for_new_ledger,
        write_ledger_overrides,
    )
    from ..modules.personal.services.seed import (
        seed_personal_defaults,
        seed_personal_reference_data,
    )
    from ..modules.enterprise.services.seed import seed_enterprise_reference_data

    repos = Repositories(session, user_id=current_user.id, ledger_id=ledger.id)
    seed_reference_data(repos)
    # 科目表按账本类型分派：个人账本种个人分类树；企业账本种企业科目表
    # （按创建时选定的会计准则）。币种 / 分组 / 标签两类账本同源，
    # 由 seed_personal_defaults 播（它是「任何账本都要」的基础目录，
    # 不含个人分类词汇）。
    seed_personal_defaults(repos)
    if ledger.kind == "enterprise":
        seed_enterprise_reference_data(
            repos, standard=payload.accounting_standard,
        )
    else:
        seed_personal_reference_data(repos)
    # 新建账本：科目树播种完毕，首次生成分录（科目结构整体确定 ⇒ 全局）。
    rebuild_journal(repos, recompute_service.seed_scope(repos, "ledger.create"))
    # 新账本默认所有非系统模块 OFF，保持纯净状态。
    # 用户按需在设置页启用。🚨 覆盖写**这本账自己的** ledger_settings 行 ——
    # 曾经写到用户级 settings 单行上，建一本新账会把用户其它账本刚开的
    # 模块全部关掉（见 0028 迁移的修复说明）。
    write_ledger_overrides(repos, default_overrides_for_new_ledger())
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

# ------------------------------------------------------------------
# 增量重算诊断（架构 §10.3）
# ------------------------------------------------------------------
def _scoped_repos(session: Session, user_id: str, ledger_id: str):
    from ..repositories.repos import Repositories

    return Repositories(session, user_id=user_id, ledger_id=ledger_id)


@router.post("/{ledger_id}/recompute", summary="人工触发全量重算（诊断）")
def trigger_recompute(
    ledger_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    """人工兜底：对本账本做一次**全量**重算，返回 ``RecomputeReport``。

    用途（PRD P2）：怀疑派生结果与业务数据不一致时的一条修复路径 ——
    ``GLOBAL`` + 原因码 ``maintenance_forced``，**不**试图界定更短的区间。
    """
    from ..services import recompute as recompute_service

    _require_role(session, ledger_id, current_user.id, "admin")
    repos = _scoped_repos(session, current_user.id, ledger_id)
    scope = recompute_service.scope_global(
        repos, recompute_service.resolve_domain.MAINTENANCE_FORCED, "recompute.manual")
    report = recompute_service.recompute(repos, scope)
    return {"recompute": report}


@router.get("/{ledger_id}/recompute/preview", summary="预览本次变更将重算的范围")
def preview_recompute(
    ledger_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    """预览范围与原因（执行前提示，架构 §9.2）。

    调用方没有给出「具体动了哪几笔流水」时，判定层按失败安全把范围判成
    ``global``（原因码 ``boundary_unresolvable``）—— 这正是架构 §10.3 描述的
    「不含 local 的具体流水时会退化为 global 预览」。
    """
    from ..services import recompute as recompute_service

    _require_role(session, ledger_id, current_user.id, "read")
    repos = _scoped_repos(session, current_user.id, ledger_id)
    scope = recompute_service.scope_for_changes(
        repos, recompute_service.change_set(trigger="recompute.preview", registered=False))
    return {"recompute": recompute_service.scope_out(scope)}
