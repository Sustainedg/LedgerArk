"""账本状态接口：全量快照 / 导入 / 导出 / 重置 / 清空。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos
from ..repositories.repos import Repositories
from ..schemas import StateImportIn
from ..services import ledger, state

router = APIRouter(prefix="/api/state", tags=["state"])


@router.get("", summary="全量状态快照（含计算后的余额与净资产）")
def read_state(repos: Repositories = Depends(get_repos)) -> dict:
    return state.build_state(repos)


@router.get("/export", summary="导出整份账本 JSON")
def export_state(repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.export_state(repos)


@router.post("/import", summary="导入 JSON 备份（整体覆盖）")
def import_state(payload: StateImportIn,
                 repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.import_state(repos, payload.model_dump(by_alias=False))


@router.post("/reset-demo", summary="重置为示例数据")
def reset_demo(repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.reset_to_demo(repos)


@router.post("/clear", summary="清空所有业务数据")
def clear_all(repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.clear_all(repos)
