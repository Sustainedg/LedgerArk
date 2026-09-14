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
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import BigInteger, DateTime, Engine, Integer, JSON, String, create_engine, inspect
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
    # 逐笔对账核对标记（老库补列；不加进这里的话，账户对账页一读就 no such column）
    ("transactions", "reconciled_at", DateTime()),
    # —— 「分类 = 账户」科目树（邻接表）所需三列 ——
    # 父指针：NULL = 根科目。同一个外键 id，复用 String(32) 与 Account.id 等长
    ("accounts", "parent_id", String(32)),
    # 同级排序（缺省 0，由 children_map 按 (sort, name) 兜底）
    ("accounts", "sort", Integer()),
    # 扩展元数据 JSON：SQLite 上落成 TEXT，PostgreSQL 上落成 JSON，
    # SQLAlchemy 的泛型 JSON 类型在两种方言下都能存取。
    ("accounts", "meta_data", JSON()),
    # —— 「统一标的 / 持仓」Phase 1：标的类别 + 证券数量 / 单价 ——
    # 标的类别（老库的币种全部回填 currency）
    ("currencies", "kind", String(16)),
    # 证券数量（份 / 股，×1e8）；货币流水恒 0
    ("transactions", "qty_minor", BigInteger()),
    # 成交单价（元 / 份，×1e6）；货币流水恒 0
    ("transactions", "price_micro", BigInteger()),
    # —— 持仓成本：结转方法（老库回填 wavg，见 seed.seed_reference_data）——
    ("settings", "cost_method", String(16)),
)

#: 轻量索引：同样不会被 ``create_all()`` 补到已存在的表上。
LIGHT_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_transactions_deleted_at", "transactions", "deleted_at"),
    # 按父查子节点是科目树最频繁的查询（渲染下拉 / 折叠树都得先按父亲分组）
    ("ix_accounts_parent_id", "accounts", "parent_id"),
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


#: 脱敏函数的公开别名：设置页要展示「切过去连的是哪个库」，也必须脱敏，
#: 但不该去碰另一个模块的下划线名字。
safe_url = _safe_url


def sqlite_file_of(url: str) -> Path | None:
    """从 sqlite 连接串里取出库文件路径。"""
    if not url.startswith("sqlite"):
        return None
    tail = url.split("///", 1)[-1]
    return Path(tail) if tail else None


def probe_target(url: str, *, driver: str, db_config: dict,
                 timeout: int = 5) -> dict:
    """试连一次**目标**数据库，只读、不改数据、不建表。

    为什么不用 `Database` 现成的引擎：探测的是**另一个**库（用户准备切过去的那个），
    而且必须满足两个条件 —— 连接超时要短（不能让一个卡住的 PG 把请求拖到 OS 默认
    的几十秒），且绝不能把这次连接留在连接池里。所以这里直接用 NullPool 现起现收。

    SQLite 不做真连接：它没有「连不上」这一说，路径不存在时首次启动会自动新建
    （并灌入示例数据），那属于正常状态而不是错误 —— 顺手建个空文件才是错的。
    """
    from sqlalchemy import text

    info: dict = {"driver": driver, "url": _safe_url(url)}

    if driver == "sqlite":
        path = sqlite_file_of(url)
        if path is None:
            return {**info, "ok": False, "error": "无法从连接串解析出库文件路径"}
        parent = path.parent
        info.update({
            "target": str(path),
            "exists": path.exists(),
            "sizeBytes": path.stat().st_size if path.exists() else 0,
            "writable": os.access(parent, os.W_OK) if parent.exists() else False,
        })
        if not parent.exists():
            return {**info, "ok": False,
                    "error": f"目录不存在：{parent}（首次启动无法建库）"}
        if not info["writable"]:
            return {**info, "ok": False, "error": f"目录不可写：{parent}"}
        return {**info, "ok": True,
                "message": ("库文件已存在，切换后将读到这份数据"
                            if info["exists"] else
                            "库文件尚不存在，首次启动会新建并灌入示例数据")}

    try:
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool

        backend = build_backend(driver, db_config)
        engine = create_engine(
            url,
            echo=False,
            future=True,
            poolclass=NullPool,
            connect_args={"connect_timeout": timeout},
        )
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                version = conn.exec_driver_sql("SHOW server_version").scalar()
        finally:
            engine.dispose()
    except Exception as exc:                       # noqa: BLE001 —— 探测要如实回报任何失败
        return {**info, "ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}

    cfg = (db_config or {}).get("postgresql", {})
    return {
        **info,
        "ok": True,
        "backend": backend.name,
        "serverVersion": str(version).strip() if version else "",
        "target": f"{cfg.get('host', '127.0.0.1')}:{cfg.get('port', 5432)}"
                  f"/{cfg.get('database', 'ledger')}",
        "message": "连接成功，切换后建表与数据迁移都在这个库上进行",
    }


#: 全局单例
db = Database()
