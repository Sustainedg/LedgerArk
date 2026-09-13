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

from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from ..core.config import Settings, settings as default_settings
from .base import Base
from .dialects import DatabaseBackend, build_backend, resolve_backend

log = logging.getLogger("ledger.db")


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
