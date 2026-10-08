# AI生成
"""FastAPI 应用入口。

前后端分离架构：
    * 后端：``/api/**`` REST 接口，SQLite / PostgreSQL 可切换，业务逻辑全量在此
    * 前端：``frontend/`` 纯静态资源，只负责渲染与交互

本地开发可只跑后端 + 独立的前端静态服务器（CORS 已放开）；
也可以让后端顺带托管前端（``server.serve_static: true``），单进程部署。

数据库结构由 **Alembic** 版本控制，启动时自动升到最新（用户无感，
不需要手动跑任何命令）—— 见 ``db/migrations.py``。
"""
from __future__ import annotations

import logging
import mimetypes
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .core.config import module_ids, modules_enabled, settings
from .core.modules_runtime import module_runtime
from .core.session_commit import SessionCommitMiddleware
from .core.version import VERSION, version_info, version_label
from .db.engine import db
from .db.migrations import MigrationError, upgrade_to_head
from .repositories.base import RepositoryError
from .routers import (
    accounts,
    ai_panel,
    assets,
    attachments,
    auth,
    database,
    depreciation,
    fx_rates,
    installment,
    investment,
    journal,
    ledgers,
    meta,
    modules,
    positions,
    reconciliations,
    recurring,
    settings_stats,
    state,
    taxonomy,
    todo,
    transactions,
    users,
    wardrobe,
)
from .services.seed import (
    seed_reference_data,
    seed_instrument_kinds,
    adopt_holding_accounts,
    adopt_orphan_accounts,
    backfill_trade_instruments,
    migrate_to_ledgers,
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
    """启动时播种全局数据 + 迁移老用户到多账本体系。per-user 目录数据在注册时播种。"""
    repos = Repositories(session)
    seed_instrument_kinds(repos)
    # 老库补列后 users.is_active 为 NULL，回填为 True
    from sqlalchemy import select, update
    from .db.models import User
    session.execute(update(User).where(User.is_active.is_(None)).values(is_active=True))
    session.flush()
    # 多账本迁移：为 default_ledger_id IS NULL 的老用户创建个人账本 + 回填 ledger_id
    n = migrate_to_ledgers(session)
    if n:
        log.info("多账本迁移 | 已为 %d 个老用户创建默认账本", n)


def _cleanup_duplicate_settings() -> None:
    """清理历史 bug 留下的 ``settings`` 重复行（幂等，每次启动都跑）。

    与 schema 迁移分开：它动的是**数据**不是结构，理由见
    ``db/engine.py::Database.collapse_duplicate_settings`` 的文档。
    独立事务：它不依赖 session 也不该和播种逻辑回滚到一起。
    """
    for action in db.collapse_duplicate_settings():
        log.info("数据清理 | %s", action)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时把数据库结构升到最新，并写入基础目录数据。

    🚨 **顺序是硬约束**：必须先迁移、后跑任何依赖 schema 的逻辑。
    迁移之前，库里可能连 ``users`` 表都没有（全新库）；此时任何查询都会炸
    「no such table」，而报错点离真正的原因很远。
    """
    # ---- 1. 数据库迁移（Alembic，用户无感）----
    # 取代原来的 create_all() + sync_schema()：那套手写轻量迁移无法表达
    # 删列 / 改列名，也没有版本号。详见 db/engine.py 末尾的说明。
    #
    # 失败时**不让服务带着坏结构起来**：抛出去由 uvicorn 报出来，
    # 好过「服务起来了但一读就no such column」——那种症状会被误判成数据坏了。
    try:
        revision = upgrade_to_head(db)
    except MigrationError as exc:
        # 迁移失败通常是可自查的问题（库被占用 / 文件损坏 / 磁盘满），
        # 所以给一条能照着做的提示，而不是裸 Traceback。
        log.error("%s", exc)
        raise

    # ---- 2. 基础目录数据 ----
    with db.transaction() as session:
        _bootstrap(session)
    _cleanup_duplicate_settings()

    # ---- 3. 调度器 ----
    from .core.scheduler import start_scheduler, shutdown_scheduler
    start_scheduler()
    from .modules.recurring.services.scheduler import register_jobs as register_recurring_jobs
    register_recurring_jobs()
    from .modules.todo.services.scheduler import register_jobs as register_todo_jobs
    register_todo_jobs()
    log.info("后端已就绪 | %s | schema=%s", db.describe()["url"], revision)
    yield
    shutdown_scheduler()
    db.engine.dispose()
    log.info("数据库连接已释放")


app = FastAPI(
    title="LedgerArk · API",
    description=(
        "多币种记账 / 分期付款 / 对账 / 统计分析的后端服务。\n\n"
        "底层数据库支持 SQLite 与 PostgreSQL：可在「设置 · 系统设置」里切换"
        "（改写 `config/config.yaml`，**重启后生效**），"
        "也可直接改 `config/config.yaml` 或用环境变量 `LEDGER_DB_URL` / `LEDGER_DB_DRIVER`。"
    ),
    version=VERSION,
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
for router_module in (meta, state, accounts, transactions,
                      reconciliations, fx_rates, journal, database, modules,
                      positions, auth, users, attachments, ledgers):
    app.include_router(router_module.router)

# 功能模块（**可关停**）。开关落在 ``config.yaml`` 的 ``modules`` 段，
# 但真正的执行者是 ``core/modules_runtime.py`` —— 设置页「模块管理」标签能在
# 运行期热切换，不必重启。
#
# 关停 ⇒ 路由**从运行期路由表里摘掉**，而不是运行时返回 404 —— 这样 OpenAPI 里
# 也不会出现它，「说关了、其实还在」会立刻在接口计数上暴露。
#
# ⚠️ bind() 的位置是硬约束：核心路由刚注册完、静态托管还没挂。
#    早一步会数错「核心路由条数」，晚一步模块路由就排到 ``app.mount("/")``
#    后面去了（根路径的静态托管会把后注册的路径全吞掉，而且只在「关掉再打开」
#    的序列下复现）。细节见 modules_runtime 的模块文档。
# ⚠️ 代价是**接口计数有了「开关态依赖」**：关停任一功能模块都会让对应路径从
#    运行期路由表里整段消失（如关停投资那两条路径：开启态 134 / 191 → 关停态 132 / 189。
#    口径 = 八个可关停模块全开，即 `check_doc_counts.py` 断言的固定态）。
#    所以 ``tests/check_doc_counts.py``
#    的接口断言**固定按开启态跑**，关着模块跑它必然红 —— 那是环境问题，不是代码问题。
#    热切换只改运行期，启动形态仍由配置决定，所以这条断言不受影响。
module_runtime.bind(app, {
    "investment": investment.router,
    "installment": installment.router,
    "depreciation": depreciation.router,
    "recurring": recurring.router,
    "ai_panel": ai_panel.router,
    "todo": todo.router,
    "wardrobe": wardrobe.router,
    "assets": assets.router,
})
for _module_id in module_ids():
    if modules_enabled(_module_id):
        module_runtime.enable(_module_id)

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
        #版本号来自 core/version.py（唯一真相源），不硬编码
        "version": VERSION,
        "versionLabel": version_label(),
        "docs": "/docs",
        "database": db.describe(),
    }


# ------------------------------------------------------------------
# 静态前端（放在最后，避免抢占 /api 前缀）
# ------------------------------------------------------------------
# ⚠️ 下面两条 PWA 路由必须注册在 `app.mount("/")` **之前**：Starlette 按注册顺序
# 匹配路由，挂在根上的 StaticFiles 会把后注册的路径一并吞掉。
# 两者都 `include_in_schema=False` —— 它们不是接口，也不该让
# `routers/README.md` 里那个「接口总览（路径 89 条 / 操作 125 个）」的实测值漂移。
if settings.serve_static and settings.frontend_dir.exists():
    mimetypes.add_type("application/manifest+json", ".webmanifest")

    settings.avatar_storage_dir.mkdir(parents=True, exist_ok=True)
    settings.storage_local_dir.mkdir(parents=True, exist_ok=True)

    @app.get("/avatars/{filename}", include_in_schema=False)
    def serve_avatar(filename: str):
        avatar_path = settings.avatar_storage_dir / filename
        if not avatar_path.exists():
            raise HTTPException(status_code=404, detail="头像不存在")
        return FileResponse(avatar_path)

    @app.get("/attachments-static/{file_path:path}", include_in_schema=False)
    def serve_attachment(file_path: str):
        """托管本地附件文件（``engine=local`` 时 ``get_preview_url`` 指向此处）。

        ``file_path`` 用 ``:path`` 转换器而非默认的 ``{filename}``，因为带子目录的
        附件（待办 → ``待办/att_xxx``）里含斜杠，默认转换器匹配不到多段路径。

        ⚠️ 仍需显式做穿越校验：``file_path`` 来自 URL，``..`` 会被 Starlette
        规范化掉一部分，但 ``att_../..`` 这类拼接仍可能逃出附件目录。
        这里 resolve 后校验是否仍在 ``storage_local_dir`` 之内。
        """
        att_path = (settings.storage_local_dir / file_path).resolve()
        root = settings.storage_local_dir.resolve()
        # is_relative_to 要求 att_path 存在，故先比父链
        if root not in att_path.parents and att_path != root:
            raise HTTPException(status_code=400, detail="非法的附件路径")
        if not att_path.exists() or not att_path.is_file():
            raise HTTPException(status_code=404, detail="附件不存在")
        return FileResponse(att_path)

    def _frontend_file(name: str, media_type: str, headers: dict | None = None):
        path = settings.frontend_dir / name
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"缺少前端资源：{name}")
        return FileResponse(path, media_type=media_type, headers=headers or {})

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def pwa_manifest():
        """Web App Manifest（「添加到主屏幕」用的那份声明）。"""
        return _frontend_file("manifest.webmanifest", "application/manifest+json")

    @app.get("/sw.js", include_in_schema=False)
    def pwa_service_worker():
        """Service Worker 脚本。

        `Cache-Control: no-cache` —— 浏览器查更新时本来就会绕过 HTTP 缓存，
        但中间有代理 / 反向缓存时不一定，显式声明更保险；
        `Service-Worker-Allowed: /` —— 把作用域钉在根路径，别人挪动这个文件时
        不会静默缩小作用域（脚本不在根下时，作用域会退到它所在目录）。
        """
        return _frontend_file(
            "sw.js",
            "text/javascript",
            {"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    app.mount(
        "/",
        StaticFiles(directory=str(settings.frontend_dir), html=True),
        name="frontend",
    )
    log.info("已托管前端静态资源：%s", settings.frontend_dir)
