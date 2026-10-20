"""账本状态接口：全量快照 / 导入 / 导出 / 重置 / 清空。"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import StreamingResponse

from ..core.deps import get_current_user, get_repos
from ..db.models import User
from ..repositories.repos import Repositories
from ..schemas import StateImportIn
from ..services import backup, ledger_maintenance, state

router = APIRouter(prefix="/api/state", tags=["state"])

# 🚨 下面四个「整体覆盖账本」的写接口都必须叠 ``Depends(get_current_user)``。
# 只靠 ``get_repos`` 时，令牌缺失 / 解析失败会静默降级成 ``user_id=None``（见
# ``core/deps.py`` 的 ``_user_id_from_request``），请求照常往下执行：
#   · 在 ``currencies`` / ``period_closings`` 这类把 ``user_id`` 并入复合主键的表上
#     直接 IntegrityError → 500；
#   · 在其余表上更糟 —— 静默写出一批不属于任何人的数据，还不报错。
# 前端只把 401 当「令牌失效 → 清 token 重登」（``frontend/js/app.js``），所以 500
# 会被显示成「连不上后端」，用户根本不知道该重新登录。
# 这正是 ``docs/核心/多用户.md`` §4.4 那条路由自检的第 ② 问。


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
    _user: User = Depends(get_current_user),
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
        return ledger_maintenance.import_state(repos, payload)


@router.post("/import_json", summary="导入旧版 JSON 备份（整体覆盖）")
def import_state_json(payload: StateImportIn,
                      repos: Repositories = Depends(get_repos),
                      _user: User = Depends(get_current_user)) -> dict:
    return ledger_maintenance.import_state(repos, payload.model_dump(by_alias=False))


@router.post("/reset-demo", summary="重置为示例数据")
def reset_demo(repos: Repositories = Depends(get_repos),
               _user: User = Depends(get_current_user)) -> dict:
    return ledger_maintenance.reset_to_demo(repos)


@router.post("/clear", summary="清空所有业务数据")
def clear_all(repos: Repositories = Depends(get_repos),
              _user: User = Depends(get_current_user)) -> dict:
    return ledger_maintenance.clear_all(repos)
