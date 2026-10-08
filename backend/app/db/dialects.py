"""数据库方言执行层。

设计目标
--------
上层仓储层（``app.repositories``）只调用一套统一接口，不关心底层是哪款数据库；
本模块负责把「与具体数据库相关的差异」收敛到各自的 Backend 实现里。

差异化集中在两类：
    1. 引擎参数    —— 连接池策略、线程检查等
    2. 连接期设置  —— SQLite 的 PRAGMA / PostgreSQL 的 search_path

（``DialectCapabilities`` 里的 ``supports_upsert`` / ``max_bind_params`` 是为
批量 upsert 预留的能力位，当前仓储层没有批量写入调用点，故未实现对应语句构造。）

新增一款数据库（如 MySQL）只需：
    - 继承 ``DatabaseBackend`` 实现抽象方法
    - 在 ``build_backend()`` 里加一个分支，并在 ``resolve_backend()`` 的
      探测元组里登记新类（两者是仅有的「注册点」，没有单独的注册表）
    - 同步 ``core/config.py`` 的 ``database.<driver>`` 段、
      ``schemas/contracts.py`` 的 ``DbDriver``、``services/database.py`` 的 ``DRIVERS``
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

log = logging.getLogger("ledger.db.dialects")


# ------------------------------------------------------------------
# 能力描述
# ------------------------------------------------------------------
@dataclass(frozen=True)
class DialectCapabilities:
    """当前数据库支持的能力，供上层做降级决策。"""

    name: str
    supports_json: bool = True
    supports_returning: bool = True
    supports_upsert: bool = True
    supports_schema: bool = False
    #: 是否支持 ``ALTER TABLE ... ALTER COLUMN ... TYPE ...``（就地改列宽 / 改类型）。
    #: SQLite **不支持**，而它恰好也不强制 VARCHAR 长度，所以「放宽标的代码列宽」
    #: 这件事在 SQLite 上是天然成立的；PostgreSQL 会严格拒绝超长值，
    #: 靠 Alembic 迁移里的 ``op.alter_column(...)`` 补上（PostgreSQL 走原生 ALTER）。
    #:
    #: ⚠️ 这个能力位**只用于展示与降级决策**（``describe()`` 会把它报给设置页），
    #: 不再参与任何建表/改表动作 —— 那些已全部交给 Alembic。
    #: Alembic 自己判断能否就地改：SQLite 上开 ``render_as_batch``，
    #: 它会自动把 ``ALTER COLUMN`` 翻译成「建新表→拷数据→换名」。
    supports_alter_column_type: bool = False
    #: 单条 INSERT 允许的最大绑定参数个数，用于批量写入分片
    max_bind_params: int = 30000


# ------------------------------------------------------------------
# 抽象基类
# ------------------------------------------------------------------
class DatabaseBackend(ABC):
    """一款数据库的执行后端。"""

    name: str = "base"
    capabilities: DialectCapabilities

    # ---------- 识别 ----------
    @classmethod
    @abstractmethod
    def matches(cls, url: str) -> bool:
        """该连接串是否由本后端处理。"""

    # ---------- 引擎 ----------
    @abstractmethod
    def create_engine(self, url: str, *, echo: bool, **options: Any) -> Engine:
        """按方言创建 Engine。"""

    def on_connect(self, engine: Engine) -> None:
        """注册连接期钩子（PRAGMA / search_path 等）。默认无操作。"""

    # ---------- 维护 ----------
    def healthcheck(self, engine: Engine) -> dict[str, Any]:
        from sqlalchemy import text

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"dialect": self.capabilities.name, "ok": True}

    def describe(self) -> dict[str, Any]:
        return {
            "backend": self.name,
            "capabilities": {
                "json": self.capabilities.supports_json,
                "returning": self.capabilities.supports_returning,
                "upsert": self.capabilities.supports_upsert,
                "schema": self.capabilities.supports_schema,
                # 新增位：老字段一律保留，只加不改（设置页的「数据库」标签在读它）
                "alterColumnType": self.capabilities.supports_alter_column_type,
            },
        }


# ------------------------------------------------------------------
# SQLite
# ------------------------------------------------------------------
class SqliteBackend(DatabaseBackend):
    name = "sqlite"
    capabilities = DialectCapabilities(
        name="sqlite",
        supports_json=True,
        supports_returning=True,   # SQLite >= 3.35
        supports_upsert=True,
        supports_schema=False,
        max_bind_params=999,       # 老版本 SQLite 变量上限，保守取值
    )

    def __init__(self, *, wal: bool = True) -> None:
        self.wal = wal

    @classmethod
    def matches(cls, url: str) -> bool:
        return url.startswith("sqlite")

    def create_engine(self, url: str, *, echo: bool, **options: Any) -> Engine:
        from sqlalchemy import create_engine
        from sqlalchemy.pool import QueuePool

        # SQLite 多线程访问需放开 check_same_thread，并使用可跨线程的池
        opts: dict[str, Any] = {
            "echo": echo,
            "future": True,
            "connect_args": {"check_same_thread": False, "timeout": 30},
            "poolclass": QueuePool,
        }
        return create_engine(url, **opts)

    def on_connect(self, engine: Engine) -> None:
        wal = self.wal

        @event.listens_for(engine, "connect")
        def _set_pragma(dbapi_conn, _rec):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.execute("PRAGMA synchronous=NORMAL")
            if wal:
                cur.execute("PRAGMA journal_mode=WAL")
            cur.close()


# ------------------------------------------------------------------
# PostgreSQL
# ------------------------------------------------------------------
class PostgresBackend(DatabaseBackend):
    name = "postgresql"
    capabilities = DialectCapabilities(
        name="postgresql",
        supports_json=True,
        supports_returning=True,
        supports_upsert=True,
        supports_schema=True,
        # 唯一的「就地改列宽」方言。SQLite 那条路走不通（不支持 ALTER COLUMN TYPE），
        # 但它不强制长度，所以两边都不需要重建表。
        supports_alter_column_type=True,
        max_bind_params=32000,
    )

    def __init__(self, *, schema: str | None = None) -> None:
        self.schema = schema

    @classmethod
    def matches(cls, url: str) -> bool:
        return url.startswith("postgresql") or url.startswith("postgres")

    def create_engine(self, url: str, *, echo: bool, **options: Any) -> Engine:
        from sqlalchemy import create_engine

        opts: dict[str, Any] = {
            "echo": echo,
            "future": True,
            "pool_pre_ping": True,
            "pool_size": int(options.get("pool_size", 5)),
            "max_overflow": int(options.get("max_overflow", 10)),
            "pool_recycle": int(options.get("pool_recycle", 1800)),
        }
        return create_engine(url, **opts)

    def on_connect(self, engine: Engine) -> None:
        schema = self.schema
        if not schema:
            return

        @event.listens_for(engine, "connect")
        def _set_search_path(dbapi_conn, _rec):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute(f'SET search_path TO "{schema}"')
            cur.close()


# ------------------------------------------------------------------
# 注册表 & 解析
# ------------------------------------------------------------------
_SQLITE_ALIASES = {"sqlite", "sqlite3", "sqlite+pysqlite"}


def build_backend(driver: str, db_config: dict[str, Any]) -> DatabaseBackend:
    """按配置产出后端实例。"""
    key = (driver or "sqlite").strip().lower()
    if key in _SQLITE_ALIASES:
        return SqliteBackend(wal=bool(db_config.get("sqlite", {}).get("wal", True)))
    if key.startswith("postgres"):
        return PostgresBackend(schema=db_config.get("postgresql", {}).get("schema"))
    raise ValueError(
        f"不支持的数据库驱动：{driver!r}。可用：sqlite, postgresql"
    )


def resolve_backend(url: str, *, driver_hint: str | None = None,
                    db_config: dict[str, Any] | None = None) -> DatabaseBackend:
    """从连接串反推后端；反推不出时回退到 driver_hint。"""
    for backend_cls in (SqliteBackend, PostgresBackend):
        if backend_cls.matches(url):
            db_config = db_config or {}
            if backend_cls is SqliteBackend:
                return SqliteBackend(
                    wal=bool(db_config.get("sqlite", {}).get("wal", True))
                )
            return PostgresBackend(
                schema=db_config.get("postgresql", {}).get("schema")
            )

    scheme = urlparse(url).scheme or driver_hint or ""
    raise ValueError(
        f"无法识别数据库连接串 {url!r}（scheme={scheme!r}）。"
        "请在 config.yaml 或 LEDGER_DB_DRIVER 中指定 sqlite / postgresql。"
    )
