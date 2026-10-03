"""账本状态接口：全量快照 / 导入 / 导出 / 重置 / 清空。"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import StreamingResponse

from ..core.deps import get_repos
from ..repositories.repos import Repositories
from ..schemas import StateImportIn
from ..services import backup, ledger, state

router = APIRouter(prefix="/api/state", tags=["state"])


@router.get("", summary="全量状态快照（含计算后的余额与净资产）")
def read_state(repos: Repositories = Depends(get_repos)) -> dict:
    return state.build_state(repos)


@router.get("/export", summary="导出整份账本（zip 压缩包）")
def export_state(repos: Repositories = Depends(get_repos)):
    zip_bytes = backup.export_state_zip(repos)
    today = dt.date.today().strftime("%Y%m%d")
    filename = f"ledger-backup-{today}.zip"
    return StreamingResponse(
        iter([zip_bytes]),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/import", summary="导入备份文件（zip 或 json，整体覆盖）")
async def import_state(
    file: UploadFile = File(...),
    repos: Repositories = Depends(get_repos),
) -> dict:
    content = await file.read()
    filename = (file.filename or "").lower()

    if filename.endswith(".zip") or content[:4] == b"PK\x03\x04":
        return backup.import_state_zip(repos, content)
    else:
        import json
        payload = json.loads(content.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("导入失败：JSON 根必须是对象")
        if not isinstance(payload.get("accounts"), list):
            raise ValueError("导入失败：JSON 缺少 accounts 字段")
        return ledger.import_state(repos, payload)


@router.post("/import_json", summary="导入旧版 JSON 备份（整体覆盖）")
def import_state_json(payload: StateImportIn,
                      repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.import_state(repos, payload.model_dump(by_alias=False))


@router.post("/reset-demo", summary="重置为示例数据")
def reset_demo(repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.reset_to_demo(repos)


@router.post("/clear", summary="清空所有业务数据")
def clear_all(repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.clear_all(repos)
