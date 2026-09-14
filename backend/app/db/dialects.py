"""数据库方言执行层。

设计目标
--------
上层仓储层（``app.repositories``）只调用一套统一接口，不关心底层是哪款数据库；
本模块负责把「与具体数据库相关的差异」收敛到各自的 Backend 实现里。

差异化集中在四类：
    1. 引擎参数          —— 连接池策略、线程检查等
    2. 连接期设置        —— SQLite 的 PRAGMA / PostgreSQL 的 search_path
    3. Upsert 语句       —— ``ON CONFLICT DO UPDATE`` 的方言构造
    4. 批量写入分片大小  —— 不同库对单语句绑定参数数量上限不同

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
from typing import Any, Iterable, Sequence
from urllib.parse import urlparse

from sqlalchemy import Engine, event, insert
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

    def on_session(self, session: Session) -> None:
        """会话级初始化。默认无操作。"""

    # ---------- 语句构造 ----------
    def upsert(
        self,
        session: Session,
        model: type,
        rows: Sequence[dict[str, Any]],
        *,
        index_elements: Iterable[str],
        update_columns: Iterable[str] | None = None,
        chunk_size: int | None = None,
    ) -> int:
        """按主键冲突做插入或更新，返回处理行数。"""
        rows = [r for r in rows if r]
        if not rows:
            return 0

        stmt_factory = self._insert_factory(model)
        index_cols = list(index_elements)
        update_cols = [c for c in (update_columns or []) if c not in index_cols]

        stmt = stmt_factory(model)
        if update_cols:
            stmt = stmt.on_conflict_do_update(
                index_elements=index_cols,
                set_={c: getattr(stmt.excluded, c) for c in update_cols},
            )
        else:
            stmt = stmt.on_conflict_do_nothing(index_elements=index_cols)

        limit = chunk_size or self.capabilities.max_bind_params
        # 按「列数 × 行数」估算分片
        col_count = max(1, len(rows[0].keys()))
        per_chunk = max(1, limit // col_count)

        affected = 0
        for start in range(0, len(rows), per_chunk):
            batch = rows[start : start + per_chunk]
            result = session.execute(stmt, batch)
            affected += result.rowcount or 0
        return affected

    def simple_insert(
        self,
        session: Session,
        model: type,
        rows: Sequence[dict[str, Any]],
        *,
        chunk_size: int | None = None,
    ) -> int:
        """纯插入（不处理冲突）。"""
        rows = [r for r in rows if r]
        if not rows:
            return 0
        limit = chunk_size or self.capabilities.max_bind_params
        col_count = max(1, len(rows[0].keys()))
        per_chunk = max(1, limit // col_count)
        for start in range(0, len(rows), per_chunk):
            session.execute(insert(model), rows[start : start + per_chunk])
        return len(rows)

    def _insert_factory(self, model: type):
        raise NotImplementedError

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

    def _insert_factory(self, model: type):
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        return sqlite_insert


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

    def _insert_factory(self, model: type):
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        return pg_insert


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
