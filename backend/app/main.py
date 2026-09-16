"""FastAPI 应用入口。

前后端分离架构：
    * 后端：``/api/**`` REST 接口，SQLite / PostgreSQL 可切换，业务逻辑全量在此
    * 前端：``frontend/`` 纯静态资源，只负责渲染与交互

本地开发可只跑后端 + 独立的前端静态服务器（CORS 已放开）；
也可以让后端顺带托管前端（``server.serve_static: true``），单进程部署。
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .core.config import settings
from .core.session_commit import SessionCommitMiddleware
from .db.engine import db
from .repositories.base import RepositoryError
from .routers import (
    accounts,
    database,
    fx_rates,
    installments,
    journal,
    meta,
    positions,
    reconciliations,
    settings_stats,
    state,
    taxonomy,
    transactions,
)
from .services.seed import (
    seed_reference_data,
    adopt_holding_accounts,
    adopt_orphan_accounts,
    backfill_trade_instruments,
    retire_orphan_holdings,
    upgrade_accounts_to_wallets,
)
from .modules.personal.services.seed import (
    seed_personal_reference_data,
    seed_demo_ledger,
    _has_real_ledger,
)
from .services import journaling
from .repositories.repos import Repositories

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("ledger")


def _bootstrap(session) -> None:
    """启动时编排核心层和个人模块的初始化顺序。"""
    repos = Repositories(session)
    seed_reference_data(repos)
    seed_personal_reference_data(repos)
    adopt_holding_accounts(repos)
    # 挂在持仓之后：先把 `_resolve_instrument_account` 那套约定落实清楚，
    # 再统一收编游离科目（两者都会写 parent_id，顺序反了会互相覆盖）
    adopt_orphan_accounts(repos)
    backfill_trade_instruments(repos)
    if not _has_real_ledger(repos):
        seed_demo_ledger(repos)
    # 排在示例账本之后：新库走完这套 demo 播种，空库同样可以把「账户 → 币种」
    # 两层结构铺出来，不必为 demo 单独维护一份钱包种子。
    upgrade_accounts_to_wallets(repos)
    journaling.rebuild_journal(repos)
    session.flush()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时建表、补齐轻量迁移，并写入基础目录数据。"""
    db.create_all()
    # create_all 不会改动已存在的表：老库新增列靠这里补
    for ddl in db.sync_schema():
        log.info("已应用轻量迁移 | %s", ddl)
    with db.transaction() as session:
        _bootstrap(session)
    log.info("后端已就绪 | %s", db.describe()["url"])
    yield
    db.engine.dispose()
    log.info("数据库连接已释放")


app = FastAPI(
    title="LedgerArk · API",
    description=(
        "多币种记账 / 分期付款 / 对账 / 统计分析的后端服务。\n\n"
        "底层数据库支持 SQLite 与 PostgreSQL：可在「设置 · 数据库」里切换"
        "（改写 `config.yaml`，**重启后生效**），"
        "也可直接改 `config.yaml` 或用环境变量 `LEDGER_DB_URL` / `LEDGER_DB_DRIVER`。"
    ),
    version="2.0.0",
    lifespan=lifespan,
)

# ------------------------------------------------------------------
# 中间件
# ------------------------------------------------------------------
# ⚠️ 顺序有意义：SessionCommitMiddleware 要**包在 CORS 之内**（更靠近应用），
# 这样它看到的 send 就是真正发往客户端的那一层，提交时机才准确。
# 它把「请求级会话的提交」从「响应发出之后」提前到「响应体发出之前」——
# 详见 core/session_commit.py 的模块文档。
app.add_middleware(SessionCommitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ------------------------------------------------------------------
# 统一错误处理
# ------------------------------------------------------------------
@app.exception_handler(RepositoryError)
async def repository_error_handler(_request: Request, exc: RepositoryError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "kind": type(exc).__name__},
    )


# ------------------------------------------------------------------
# 路由装配
# ------------------------------------------------------------------
for module in (meta, state, accounts, transactions,
               installments, reconciliations, fx_rates, journal, database, positions):
    app.include_router(module.router)

# 基础目录：分组 / 标签 / 交易对象 / 币种 / 标的类型（一个模块内多个子路由）
for sub_router in (taxonomy.groups, taxonomy.tags, taxonomy.parties,
                   taxonomy.currencies, taxonomy.instrument_kinds):
    app.include_router(sub_router)

app.include_router(settings_stats.settings_router)
app.include_router(settings_stats.analytics_router)
app.include_router(settings_stats.closing_router)


@app.get("/api", include_in_schema=False)
def api_root() -> dict:
    return {
        "name": "LedgerArk API",
        "version": "2.0.0",
        "docs": "/docs",
        "database": db.describe(),
    }


# ------------------------------------------------------------------
# 静态前端（放在最后，避免抢占 /api 前缀）
# ------------------------------------------------------------------
if settings.serve_static and settings.frontend_dir.exists():
    app.mount(
        "/",
        StaticFiles(directory=str(settings.frontend_dir), html=True),
        name="frontend",
    )
    log.info("已托管前端静态资源：%s", settings.frontend_dir)
