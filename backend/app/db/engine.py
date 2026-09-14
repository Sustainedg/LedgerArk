"""数据库引擎 / 会话管理。

``Database`` 是全局唯一的数据库门面，向上提供：
    * ``engine``       —— 原生 Engine
    * ``session()``    —— 会话工厂（FastAPI 依赖注入用）
    * ``backend``      —— 当前方言执行后端
    * ``create_all()`` —— 建表
    * ``health()``     —— 连通性检查
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import DateTime, Engine, create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from ..core.config import Settings, settings as default_settings
from .base import Base
from .dialects import DatabaseBackend, build_backend, resolve_backend

log = logging.getLogger("ledger.db")

#: 轻量迁移：``create_all()`` 只建「缺失的表」，**不会**给已存在的表补列。
#: 这里声明需要向后兼容补齐的列，启动时按需 ``ALTER TABLE ... ADD COLUMN``。
#: 类型用 SQLAlchemy 类型对象表达，再按当前方言编译成 DDL（SQLite→DATETIME，
#: PostgreSQL→TIMESTAMP WITHOUT TIME ZONE），保证两种数据库都能执行。
LIGHT_COLUMNS: tuple[tuple[str, str, object], ...] = (
    ("transactions", "deleted_at", DateTime()),
)

#: 轻量索引：同样不会被 ``create_all()`` 补到已存在的表上。
LIGHT_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_transactions_deleted_at", "transactions", "deleted_at"),
)


class Database:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or default_settings
        self.url: str = self.settings.build_db_url()
        self.backend: DatabaseBackend = resolve_backend(
            self.url,
            driver_hint=self.settings.driver,
            db_config=self.settings.db,
        )
        db_options = {k: v for k, v in self.settings.db.items() if k != "echo"}
        self.engine: Engine = self.backend.create_engine(
            self.url,
            echo=self.settings.echo_sql,
            **db_options,
        )
        self.backend.on_connect(self.engine)
        self._session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )
        log.info(
            "数据库已就绪：driver=%s url=%s",
            self.backend.name,
            _safe_url(self.url),
        )

    # ---------- 会话 ----------
    def session(self) -> Session:
        """新建会话（调用方负责关闭）。"""
        return self._session_factory()

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        """事务上下文：正常提交，异常回滚。"""
        session = self.session()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---------- 依赖注入 ----------
    def dependency(self) -> Iterator[Session]:
        """FastAPI Depends 用的生成器。"""
        session = self.session()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---------- 建表 & 健康检查 ----------
    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)

    def drop_all(self) -> None:
        Base.metadata.drop_all(self.engine)

    def sync_schema(self) -> list[str]:
        """把 ``LIGHT_COLUMNS`` / ``LIGHT_INDEXES`` 补到已存在的表上。

        ``create_all()`` 遇到同名的表会整表跳过，因此「老库 + 新增列」这种升级
        路径必须靠这里兜住，否则新代码一读新列就报 no such column。
        幂等：已存在的列 / 索引会被跳过。返回本次实际执行的 DDL 列表。
        """
        executed: list[str] = []
        inspector = inspect(self.engine)

        tables = set(inspector.get_table_names())
        for table, column, coltype in LIGHT_COLUMNS:
            if table not in tables:
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            if column in existing:
                continue
            ddl = (
                f"ALTER TABLE {table} ADD COLUMN {column} "
                f"{coltype.compile(dialect=self.engine.dialect)}"
            )
            with self.engine.begin() as conn:
                conn.exec_driver_sql(ddl)
            executed.append(ddl)
            log.info("轻量迁移：%s", ddl)

        # 新加过列之后需要重新取一份表结构，索引检查才准
        inspector = inspect(self.engine)
        for index_name, table, column in LIGHT_INDEXES:
            if table not in tables:
                continue
            existing_idx = {i["name"] for i in inspector.get_indexes(table)}
            if index_name in existing_idx:
                continue
            ddl = f"CREATE INDEX IF NOT EXISTS {index_name} ON {table} ({column})"
            with self.engine.begin() as conn:
                conn.exec_driver_sql(ddl)
            executed.append(ddl)
            log.info("轻量迁移：%s", ddl)

        return executed

    def health(self) -> dict:
        info = self.backend.healthcheck(self.engine)
        info["tables"] = sorted(inspect(self.engine).get_table_names())
        info["url"] = _safe_url(self.url)
        return info

    def describe(self) -> dict:
        return {
            "url": _safe_url(self.url),
            "driver": self.backend.name,
            **self.backend.describe(),
        }


def _safe_url(url: str) -> str:
    """脱敏：隐藏连接串里的密码。"""
    if "@" not in url:
        return url
    scheme, rest = url.split("://", 1)
    creds, tail = rest.split("@", 1)
    if ":" in creds:
        user = creds.split(":", 1)[0]
        creds = f"{user}:***"
    return f"{scheme}://{creds}@{tail}"


#: 全局单例
db = Database()
