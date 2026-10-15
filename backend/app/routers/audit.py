"""操作日志接口（**只读**）。

两个端点：列表（筛选 + 分页）与概览（下拉选项 + 计数）。
没有写端点 —— 日志由 ``services/audit.py::AuditMiddleware`` 自动落库，
应用层不提供「手工补一条日志」的能力（那等于允许伪造审计记录）。

权限口径
--------
* ``scope=ledger``（缺省）：本账本的日志。**同账本成员互相可见** ——
  与「同账本成员本来就互相看得见流水」一致，也是
  ``docs/核心/多账本与企业级用户体系设计.md`` §6.1 保留 ``user_id`` 审计字段的
  原始动机（*被分享账本里能区分不同成员的操作*）。
* ``scope=mine``：只看自己（跨账本），任何人都能用。
* ``scope=all``：跨账本，**仅 ``is_admin``**。非管理员传这个值会被
  ``services.audit.normalize_scope()`` **静默降级**成 ``ledger``（不是 403）。

🚨 **2026-10-15 起日志页只发缺省（即 ``ledger``）** —— 页面永远只显示当前账本，
不再有范围档位（`frontend/js/views/audit.js` 抬头写了为什么）。上面这两档
（``mine`` / ``all``）**在接口层保留**，留给 ``?scope=`` 直连排查与运维；
别因为这里还写着就以为页面上能切。

🚨 **没有任何一个「账本 id」查询参数**，账本一律取自 ``get_repos``
（= 令牌里那个用户的 ``default_ledger_id``）。这是本接口唯一的安全边界所在：
一旦有人为了方便加一个 ``?ledgerId=``，跨账本读取就绕过了 ``scope=all`` 那道闸。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_current_user, get_repos, parse_date
from ..db.models import User
from ..repositories.repos import Repositories
from ..services import audit as audit_service

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("/logs", summary="操作日志列表（筛选 + 分页）")
def read_logs(
    scope: str | None = Query(None, description="ledger（本账本，缺省 / 日志页只用它）/ mine（只看自己）/ all（跨账本，仅管理员）"),
    user_id: str | None = Query(None, alias="userId", description="按操作人筛（叠加在 scope 之上）"),
    action: list[str] | None = Query(None, description="动作，可重复：create / update / delete …"),
    target_type: list[str] | None = Query(None, alias="targetType", description="资源类型，可重复"),
    target_id: str | None = Query(None, alias="targetId", description="追某一条记录的历史"),
    date_from: str | None = Query(None, alias="dateFrom", description="YYYY-MM-DD（含当天）"),
    date_to: str | None = Query(None, alias="dateTo", description="YYYY-MM-DD（含当天）"),
    q: str | None = Query(None, description="关键词：摘要 / 路径 / 目标 id"),
    page: int = Query(0, ge=0, description="从 0 开始的页码"),
    size: int = Query(50, ge=1, le=200),
    repos: Repositories = Depends(get_repos),
    current_user: User = Depends(get_current_user),
) -> dict:
    return audit_service.list_logs(
        repos,
        viewer_user_id=repos.user_id,
        viewer_ledger_id=repos.ledger_id,
        scope=audit_service.normalize_scope(scope, is_admin=bool(current_user.is_admin)),
        user_id=user_id,
        actions=action,
        target_types=target_type,
        target_id=target_id,
        date_from=parse_date(date_from),
        date_to=parse_date(date_to),
        keyword=q,
        page=page,
        size=size,
    )


@router.get("/overview", summary="操作日志概览（操作人清单 + 计数）")
def read_overview(
    scope: str | None = Query(None, description="与 /logs 同义；下拉选项按同一范围统计"),
    repos: Repositories = Depends(get_repos),
    current_user: User = Depends(get_current_user),
) -> dict:
    """给日志页顶部的计数与三个筛选下拉供数。

    ``isAdmin`` 与 ``scopes`` 一并下发。日志页**已经不再消费它们**（页面没有范围
    档位了，见 `frontend/js/views/audit.js` 抬头）；保留有两个理由：① ``?scope=``
    直连排查时能一眼看出有哪些合法档位；② 删字段是破坏性变更。
    """
    data = audit_service.overview(
        repos,
        viewer_user_id=repos.user_id,
        viewer_ledger_id=repos.ledger_id,
        scope=audit_service.normalize_scope(scope, is_admin=bool(current_user.is_admin)),
    )
    data["isAdmin"] = bool(current_user.is_admin)
    data["scopes"] = list(audit_service.SCOPES)
    return data
