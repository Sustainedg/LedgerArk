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

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import mcp
from .core.config import module_ids, modules_enabled, settings
from .core.deps import get_repos
from .core.modules_runtime import module_runtime
from .core.session_commit import SessionCommitMiddleware
from .core.version import VERSION, version_label
from .db.engine import db
from .db.migrations import MigrationError, upgrade_to_head
from .repositories.base import RepositoryError
from .services import attachments as attachments_service
from .services import attachment_cache
from .services.audit import AuditMiddleware
from .services.module_states import compute_module_states
from .routers import (
    accounts,
    ai_assistant,
    api_tokens,
    assets,
    attachments,
    audit,
    auth,
    database,
    depreciation,
    financial_statements,
    fx_rates,
    income_share,
    installment,
    invoices,
    investment,
    journal,
    ledgers,
    meta,
    modules,
    positions,
    reconciliations,
    recurring,
    reports,
    settings_stats,
    state,
    system,
    taxonomy,
    todo,
    transactions,
    users,
    vouchers,
    wardrobe,
)
from .services.seed import (
    seed_reference_data,
    seed_instrument_kinds,
    adopt_holding_accounts,
    adopt_orphan_accounts,
    backfill_trade_instruments,
    ensure_ledger_skeletons,
    migrate_to_ledgers,
    repair_cross_ledger_parents,
    retire_orphan_holdings,
    upgrade_accounts_to_wallets,
    ensure_enterprise_demo_for_existing_users,
)
from .modules.personal.services.seed import (
    seed_personal_reference_data,
    seed_demo_ledger,
    _has_real_ledger,
)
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
    from sqlalchemy import update
    from .db.models import User
    session.execute(update(User).where(User.is_active.is_(None)).values(is_active=True))
    session.flush()
    # 多账本迁移：为 default_ledger_id IS NULL 的老用户创建个人账本 + 回填 ledger_id
    n = migrate_to_ledgers(session)
    if n:
        log.info("多账本迁移 | 已为 %d 个老用户创建默认账本", n)

    # 账本骨架回填：**顺序是硬约束** —— 先补齐骨架（长出根科目），再收编悬空父指针
    # （它的落点就是刚补出来的根）。反过来跑，悬空科目会因为「本账本还没有根」
    # 而被卸成游离根，反而更乱。
    filled = ensure_ledger_skeletons(session)
    if filled:
        log.info("账本骨架 | 已为 %d 本缺骨架的账本补齐根科目与分类树", filled)
    moved = repair_cross_ledger_parents(session)
    if moved:
        log.info("账本骨架 | 已把 %d 个父指针指向别的账本的科目收回本账本", moved)

    # 为存量用户补建企业演示账本（幂等）。每用户独立一份，互不影响。
    ent_created = ensure_enterprise_demo_for_existing_users(session)
    if ent_created:
        log.info("企业演示账本 | 已为 %d 个用户补建", ent_created)


def _cleanup_duplicate_settings() -> None:
    """清理历史 bug 留下的 ``settings`` 重复行（幂等，每次启动都跑）。

    与 schema 迁移分开：它动的是**数据**不是结构，理由见
    ``db/engine.py::Database.collapse_duplicate_settings`` 的文档。
    独立事务：它不依赖 session 也不该和播种逻辑回滚到一起。
    """
    for action in db.collapse_duplicate_settings():
        log.info("数据清理 | %s", action)


#: `config.yaml` 没写 `auth.secret` 时的占位值。与 ``_DEFAULTS`` 里的保持一致。
INSECURE_JWT_SECRET = "change-me-in-production"


def _warn_insecure_deployment() -> None:
    """启动自检：把「能跑但不该上公网」的配置**在日志里喊出来**。

    为什么只告警、不拒绝启动：这两条都还是**本机开发的正常配置**
    （localhost 单进程、无跨域需求），直接 raise 会让本地开发被迫先配密钥。
    但它们一旦跟着部署到公网域名下就是真实漏洞，而且症状极其隐蔽 ——
    默认密钥不改变任何功能，界面完全正常，**只有知道密钥的人才能伪造任意
    用户的令牌**去登入。所以必须在启动那一刻就看见，而不是等出事。

    与 ``db/migrations.py`` 同一思路：宁可让问题早点暴露，也不留到线上。
    """
    if str(settings.auth_secret) == INSECURE_JWT_SECRET:
        log.warning(
            "⚠️  安全 | auth.secret 仍是默认占位值 '%s'。"
            "本机开发没问题，但**部署到公网前必须改**："
            "换成随机长串（python3 -c \"import secrets;"
            " print(secrets.token_urlsafe(48))\"），否则任何人可伪造任意用户的令牌。",
            INSECURE_JWT_SECRET,
        )

    origins = settings.cors_origins
    if "*" in origins and settings.serve_static:
        # 同源部署（nginx 与前端同域）根本不需要 CORS；这条警告只在
        # 「看起来真的暴露给别的站点」时才值得喊。
        log.warning(
            "⚠️  安全 | server.cors_origins 含 '*' 且启用了静态托管。"
            "前后端**同源**部署时这是多余的；公网部署建议改成实际域名或留空，"
            "因为 CORS 的 allow_credentials 与 '*' 组合等于允许任意站点"
            "发起带凭证的跨域请求（见 backend/app/main.py 的 CORSMiddleware）。",
        )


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

    # ---- 2.5 附件读缓存：扫掉上次进程被 kill -9 留下的 .part 半成品 ----
    # 缓存目录本身懒创建（第一次写入时才建），这里只做「启动时清理」，
    # 不预热、不建目录。正常写路径也会扫（_enforce_limit），这里是兜底。
    swept = attachment_cache.sweep_stale_parts()
    if swept:
        log.info("附件缓存：扫掉 %d 个上次残留的半成品临时文件", swept)

    # ---- 3. 调度器 ----
    from .core.scheduler import start_scheduler, shutdown_scheduler
    start_scheduler()
    from .modules.recurring.services.scheduler import register_jobs as register_recurring_jobs
    register_recurring_jobs()
    from .modules.income_share.services.scheduler import (
        register_jobs as register_income_share_jobs,
    )
    register_income_share_jobs()
    from .modules.todo.services.scheduler import register_jobs as register_todo_jobs
    register_todo_jobs()

    # 部署形态自检：默认密钥 / 过宽 CORS 不影响功能，漏掉就会一路带到公网
    _warn_insecure_deployment()

    # ---- 4. MCP 服务端（`/api/mcp`）----
    # 会话管理器必须**在宿主 lifespan 里**跑：Starlette 不会运行挂载子应用的
    # lifespan（1.8.0 的 `Mount` 用空实现 `_DefaultLifespan`），没起来时每条
    # MCP 请求都会抛「Task group is not initialized」。
    # 与上面的调度器**相互独立**：先起后起都不影响对方，退出时各自收尾
    # （MCP 先关，再关调度器、释放连接池）。
    async with mcp.lifespan():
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
# ⚠️ 顺序有意义，两处都要当心：
#   ① SessionCommitMiddleware 要**包在 CORS 之内**（更靠近应用），这样它看到的 send
#      就是真正发往客户端的那一层，提交时机才准确。它把「请求级会话的提交」从
#      「响应发出之后」提前到「响应体发出之前」——详见 core/session_commit.py。
#   ② GZipMiddleware 必须排在最外层：它要在**其它中间件拿到响应之后**才压缩，
#      排在里面会被 CORS 先改写响应、也会让 SessionCommit 看到的是压缩前的响应。
#      压不压缩的判据是 Accept-Encoding 与自己的 content-type 门槛（min_size=500），
#      图片/已压缩的字体不在列表里，所以不会二次压缩。
app.add_middleware(SessionCommitMiddleware)
# ✳️ 操作日志（`services/audit.py::AuditMiddleware`）：**位置是判据，不是风格**。
#    `add_middleware` 是「后加的更靠外」，最终从外到内是
#        StaticCache → GZip → CORS → **Audit** → SessionCommit → 路由
#    于是它同时满足两条硬约束：
#      ① 在 SessionCommit **之外** ⇒ 它的 send_wrapper 跑在业务会话**提交/回滚
#         之后**，拿得到最终 status。「被回滚掉的写请求不许记成已改数据」这条
#         全靠它 —— 挪到 SessionCommit 之内会**静默**记下一批「改了但库里没有」
#         的记录，排查时会照着不存在的事实去查。
#      ② 在 CORS / GZip **之内** ⇒ 不改写那两者既有行为（GZip 仍是最外层，
#         它必须在别的中间件产出响应之后才压缩，见上面 ② 那条注释）。
#    因此这三行的**相对顺序不能动**：Audit 要写在 SessionCommit 之后、CORS 之前。
app.add_middleware(AuditMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# 前端是无构建步骤的原生 ES 模块：首屏一次要拉 ~98 个 .js（实测未压缩约 674 KB），
# 全是纯文本，gzip 后只剩约 190 KB。这一个中间件就是硬刷新耗时里最大的一块。
app.add_middleware(GZipMiddleware, minimum_size=500)


# ------------------------------------------------------------------
# 静态资源缓存策略
# ------------------------------------------------------------------
# 为什么要分级，而不是给 js/css 一律挂 immutable：
#
# `index.html` 里只有 `js/app.js` 带 `?v=N` 缓存闸，**子模块的 URL 是稳定的**。
# 如果对 /js/ 发 `immutable`，改完某个子模块后浏览器会一直用老副本，
# 用户刷新多少次都看不到（这正是 sw.js 注释里警告过的那个坑的浏览器侧版本）。
# 所以分两类：
#
#   · /vendor/  第三方库，版本随目录锁定、极少变动，且同源托管 → 可以放心长缓存。
#   · /js/ /css/  我们自己的源码 → `must-revalidate`：每次都做条件请求，
#     没变就回 304（几十字节）。**改代码即时生效**这一点比省流量重要。
#
# 另：硬刷新（Shift+Command+R）本来就会绕过这些缓存，所以压缩 + 减少模块数才是
# 硬刷新的真正抓手；这里的缓存头是给上云后的**日常**访问用的。
IMMUTABLE_DIRS = ("/vendor", "/icons")

REVALIDATE_CACHE_CONTROL = "public, max-age=0, must-revalidate"
IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"


class StaticCacheControlMiddleware:
    """给静态资源补 ``Cache-Control``（Starlette 的 ``StaticFiles`` 不提供这个开关）。

    ⚠️ 这里用**纯 ASGI 中间件**而不是 ``@app.middleware("http")``：
       后者基于 ``BaseHTTPMiddleware``，而 ``StaticFiles`` 返回的是流式响应，
       在那一层改 ``response.headers`` 到不了客户端（响应头在
       ``http.response.start`` 发出时就定死了，之后再改只改到本地对象）。
       项目里``core/session_commit.py`` 踩过同一类坑，结论一致：改响应头要在
       ``send_wrapper`` 里拦``http.response.start``。

    只在响应头里**追加**、且不覆盖已有的 ``Cache-Control``：
    ``sw.js`` 那条 ``Cache-Control: no-cache`` 是有意为之（见它的文档），
    不该被这里改掉。
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        # 目录形态的路径（"/"、"/js/"）由 StaticFiles 自己处理，不动
        policy = None
        if path and not path.endswith("/"):
            if path.startswith(IMMUTABLE_DIRS):
                policy = IMMUTABLE_CACHE_CONTROL
            elif path.startswith(("/js/", "/css/")):
                policy = REVALIDATE_CACHE_CONTROL
        if policy is None:
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                # 大小写不敏感地找一次有没有现成的 Cache-Control
                has = any(k.lower() == b"cache-control" for k, _ in headers)
                if not has:
                    headers.append((b"cache-control", policy.encode("latin-1")))
            await send(message)

        await self.app(scope, receive, send_wrapper)


app.add_middleware(StaticCacheControlMiddleware)


# ------------------------------------------------------------------
# 统一错误处理
# ------------------------------------------------------------------
@app.exception_handler(RepositoryError)
async def repository_error_handler(_request: Request, exc: RepositoryError):
    content = {"detail": exc.message, "kind": type(exc).__name__}
    # 结构化补充信息（可选）：增量重算校验失败时用它回填 ``recompute`` 信封，
    # 让前端「失败也要能读出实际起止月份与原因」（架构 §7 / AC-8）。
    if getattr(exc, "extra", None):
        content.update(exc.extra)
    return JSONResponse(status_code=exc.status_code, content=content)


# ------------------------------------------------------------------
# 路由装配
# ------------------------------------------------------------------
for router_module in (meta, state, accounts, transactions, vouchers, invoices,
                      reconciliations, fx_rates, journal, database, modules,
                      positions, auth, api_tokens, users, attachments, ledgers, audit, system):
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
#    运行期路由表里整段消失（如关停投资那两条路径：开启态 160 / 232 → 关停态 158 / 230。
#    口径 = 九个可关停模块全开，即 `check_doc_counts.py` 断言的固定态）。
#    所以 ``tests/check_doc_counts.py``
#    的接口断言**固定按开启态跑**，关着模块跑它必然红 —— 那是环境问题，不是代码问题。
#    热切换只改运行期，启动形态仍由配置决定，所以这条断言不受影响。
def _module_enabled_guard(module_id: str):
    """per-ledger 模块守卫：当前账本禁用了该模块 ⇒ 404。

    路由按全局配置 app 级挂载（OpenAPI 里始终在，口径稳定）；per-ledger 差异
    在**请求期**由这个守卫拦 —— 这样「A 账本关投资、B 账本开投资」才能共存
    （路由是 app 级的，摘路由做不到 per-ledger）。与前端一致：toggle 后
    ``refreshMeta`` 拿 ``meta.modules`` 判菜单可见性，接口侧由本守卫兜底。
    """
    def _guard(repos: Repositories = Depends(get_repos)):
        if not compute_module_states(repos).get(module_id, True):
            raise HTTPException(status_code=404, detail=f"功能模块「{module_id}」未启用")
    return _guard


_MODULE_ROUTERS = {
    "investment": investment.router,
    "installment": installment.router,
    "depreciation": depreciation.router,
    "recurring": recurring.router,
    "income_share": income_share.router,
    "reports": reports.router,
    "todo": todo.router,
    "wardrobe": wardrobe.router,
    "assets": assets.router,
    "financial_statements": financial_statements.router,
    "ai_assistant": ai_assistant.router,
}
module_runtime.bind(
    app,
    _MODULE_ROUTERS,
    guards={mid: _module_enabled_guard(mid) for mid in _MODULE_ROUTERS},
)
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

# MCP 服务端（`/api/mcp`，Streamable HTTP，见 `app/mcp.py`）。
# ⚠️ 位置是硬约束：必须在核心 / 模块 / 目录路由都注册完之后、下面
#    `app.mount("/", StaticFiles(...))` **之前** —— 挂在根上的静态托管会把
#    后注册的路径整段吞掉（与 PWA 那两条路由、modules_runtime 同一条理由）。
# ⚠️ 它是裸 Starlette `Route`（**非 APIRoute**），有意为之：
#      · 鉴权在 `app/mcp.py` 的 ASGI 包装里做（协议层之前就 401/403），所以
#        `tests/auth_guard_test.py` 不会要求它注入 `get_current_user`，
#        也**不需要**把它加进那份白名单；
#      · 它不是 APIRoute ⇒ 不会被 FastAPI 收进 `app.openapi()`，
#        `check_doc_counts.py` 钉死的 169 路径 / 247 操作不漂移。
mcp.mount(app)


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
    def serve_attachment(file_path: str, request: Request):
        """托管本地附件文件（``engine=local`` 时 ``get_preview_url`` 指向此处）。

        ``file_path`` 用 ``:path`` 转换器而非默认的 ``{filename}``，因为带子目录的
        附件（待办 → ``待办/att_xxx``）里含斜杠，默认转换器匹配不到多段路径。

        ⚠️ 仍需显式做穿越校验：``file_path`` 来自 URL，``..`` 会被 Starlette
        规范化掉一部分，但 ``att_../..`` 这类拼接仍可能逃出附件目录。
        这里 resolve 后校验是否仍在 ``storage_local_dir`` 之内。

        **缓存（2026-10-12 P0）**：附件字节不可变，发长周期 ``private``
        缓存 + sha256 ETag，与 ``/view`` 的流式代理路径同一条口径
        （见 ``services/attachments.py::ATTACHMENT_CACHE_CONTROL``）。
        ``If-None-Match`` 命中即答 304 —— ``FileResponse`` 自己不做条件
        请求，这一步必须手动补（与 ``/view`` 流式代理路径同一判据）。
        """
        att_path = (settings.storage_local_dir / file_path).resolve()
        root = settings.storage_local_dir.resolve()
        # is_relative_to 要求 att_path 存在，故先比父链
        if root not in att_path.parents and att_path != root:
            raise HTTPException(status_code=400, detail="非法的附件路径")
        if not att_path.exists() or not att_path.is_file():
            raise HTTPException(status_code=404, detail="附件不存在")
        headers = {"Cache-Control": attachments_service.ATTACHMENT_CACHE_CONTROL}
        etag = attachments_service.etag_for_file_key(file_path)
        if etag:
            headers["ETag"] = etag
            if attachments_service.etag_matches(
                request.headers.get("if-none-match"), etag
            ):
                # 304 不携带 body；ETag / Cache-Control 必须回（RFC 9110 §15.4.5）
                return Response(status_code=304, headers=headers)
        return FileResponse(att_path, headers=headers)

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

# ------------------------------------------------------------------
# 移动端 PWA（``/m`` 路径下独立前端，全新设计）
# ------------------------------------------------------------------
# ⚠️ 必须在根 ``app.mount("/")`` **之前** 注册：Starlette 按注册顺序匹配，
#    挂在根上的 StaticFiles 会把后注册的路径整段吞掉（与上面 PWA 路由、
#    MCP 同一条理由）。
# 与桌面端同源托管：共享 localStorage（ledger_token / ledger_user），
# 用户在桌面登录后同设备打开移动版直接是已登录状态。
# nginx 按 User-Agent 把移动设备 rewrite 到 ``/m/``；桌面端直接命中 ``/``。
# 目录不存在时跳过挂载（fail-safe，不阻塞启动）。
    if settings.frontend_mobile_dir.exists():
        app.mount(
            "/m",
            StaticFiles(directory=str(settings.frontend_mobile_dir), html=True),
            name="frontend-mobile",
        )
        log.info("已托管移动端静态资源：%s", settings.frontend_mobile_dir)

    app.mount(
        "/",
        StaticFiles(directory=str(settings.frontend_dir), html=True),
        name="frontend",
    )
    log.info("已托管前端静态资源：%s", settings.frontend_dir)
