"""数据库设定接口（设置页的「数据库」标签）。

四件事：看当前用的是哪个库、切到另一个库、探测目标库能不能连上、清除账本数据。

⚠️ 切换驱动**只写配置文件**，当前进程不会跟着换库 —— 前端必须提示重启。
   这不是实现偷懒，见 ``services/database.py`` 的模块文档。
⚠️ ``POST /purge`` 不可撤销。与 ``transactions/batch-purge`` 同级危险：
   对着真实账本调一次就没了，走查时必须把 ``LEDGER_DB_URL`` 指向临时库。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.config import settings
from ..core.deps import get_repos
from ..db.engine import db
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from ..schemas import DatabasePurgeIn, DatabaseSwitchIn
from ..services import database as database_service
from ..services import ledger_maintenance

router = APIRouter(prefix="/api/db", tags=["database"])


@router.get("/info", summary="数据库设定总览（当前后端 / 待生效驱动 / 可切换项）")
def db_info() -> dict:
    return database_service.snapshot(settings, db)


@router.put("/driver", summary="切换数据库驱动（写 config.yaml，重启后生效）")
def switch_driver(payload: DatabaseSwitchIn) -> dict:
    return database_service.switch_driver(settings, db, payload.driver)


@router.post("/test", summary="探测目标数据库连通性（只读，不改数据）")
def test_driver(payload: DatabaseSwitchIn) -> dict:
    return database_service.probe(settings, db, payload.driver)


@router.post("/purge", summary="清除账本数据（不可撤销，需显式确认）")
def purge_ledger(payload: DatabasePurgeIn,
                 repos: Repositories = Depends(get_repos)) -> dict:
    # 刻意要一道确认闸：这个接口会把当前库的业务数据全清掉。
    # 前端已经有二次确认，但接口自己也得挡住手滑的脚本调用。
    if not payload.confirm:
        raise RepositoryError("清除账本数据不可撤销，请在请求体里带上 confirm=true 以确认")
    return ledger_maintenance.purge_ledger(repos)
