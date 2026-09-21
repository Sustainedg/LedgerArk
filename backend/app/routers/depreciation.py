"""折旧摊销计划接口（可关停模块路由）。

Phase 2 阶段提供空路由骨架，Phase 4 填充计提等业务端点。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos
from ..repositories.repos import Repositories

router = APIRouter(prefix="/api/depreciations", tags=["depreciations"])


@router.get("", summary="折旧计划列表")
def list_depreciations(
    status: str | None = None,
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    return []