# AI生成
"""数据库引擎 / 会话管理。

``Database`` 是全局唯一的数据库门面，向上提供：
    * ``engine``       —— 原生Engine
    * ``session()``    —— 会话工厂（FastAPI 依赖注入用）
    * ``backend``      —— 当前方言执行后端
    * ``health()``     —— 连通性检查

**建表与版本迁移不在这里** —— 由 Alembic 负责，入口是
``db/migrations.py::upgrade_to_head``（``main.py`` 的 lifespan 调它）。
本文件曾有一整套手写轻量迁移（``LIGHT_COLUMNS`` / ``LIGHT_WIDTHS`` /
``LIGHT_INDEXES`` + ``sync_schema()``），已随 Alembic 引入一并删除；
原因与新规矩见模块文档末尾的「为什么不再手写迁移」。
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from ..core.config import Settings, settings as default_settings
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

    # ---------- 健康检查 ----------
    def collapse_duplicate_settings(self) -> list[str]:
        """把 `settings` 收敛回「每个用户恰好一行」。**幂等**，返回本次动作描述。

        🚨 这段**数据清理**刻意没有随``sync_schema()`` 一起删掉，但也不再由
        Alembic 迁移承担 —— 它修的是「历史上某版本代码有bug 导致脏数据」，
        而不是「schema 该长成什么样」。混进schema 迁移会有两个坏处：
        一是 Alembic 的定位是版本化的 DDL，往里塞数据 DML 会让
        「这个版本做了什么」变得不可知；二是它对**每个**库都跑一遍清理 SQL，
        而基线迁移只该在老库接管时执行一次。

        为什么要有一段数据清理（不只是改代码）：`SettingRepository` 一度漏了
        `ledger_scoped = False`，而 `Setting` 上有个从不使用的 `ledger_id` 列 ⇒
        `scope()` 按账本过滤、`get_singleton()` 建行时又只写 `user_id` ⇒
        **每次读取设置都判定「没有行」并新建一行默认**。实测真实账本里堆了 47 行。

        只删**与保留行逐列完全相同**的重复行 —— 这条清理不是在「猜哪一行是对的」，
        而是在删「同一行被复制出来的副本」：值有任何不同的一律保留，交给人判断。
        因此它既幂等，也不可能删掉真正的用户配置。
        """
        if "settings" not in inspect(self.engine).get_table_names():
            return []

        with self.engine.begin() as conn:
            cols = [c["name"] for c in inspect(self.engine).get_columns("settings")]
            # 比较用的列：排除主键与时间戳 —— 副本之间只有它们不同
            cmp_cols = [c for c in cols if c not in ("id", "created_at", "updated_at")]
            rows = conn.exec_driver_sql(
                "SELECT " + ", ".join(cols) + " FROM settings ORDER BY id"
            ).fetchall()

        seen: dict[tuple, int] = {}
        doomed: list[int] = []
        for row in rows:
            values = dict(zip(cols, row))
            key = tuple(repr(values.get(c)) for c in cmp_cols)
            if key in seen:
                doomed.append(int(values["id"]))
            else:
                seen[key] = int(values["id"])

        if not doomed:
            return []
        # 直接拼整数列表：这些 id 是从库里读出来的 int，拼进 SQL 不可能注入；
        # 而 `exec_driver_sql` 的占位符是**驱动相关**的（SQLite `?` / psycopg `%s`），
        # 用任何一种都会在另一种库上炸 —— 本项目两库都要能跑。
        id_list = ",".join(str(i) for i in doomed)
        with self.engine.begin() as conn:
            conn.exec_driver_sql(f"DELETE FROM settings WHERE id IN ({id_list})")
        action = f"清理 settings 重复行 {len(doomed)} 行（保留 id={sorted(seen.values())[:5]} 等）"
        log.info("数据清理：%s", action)
        return [action]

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


# ------------------------------------------------------------------
# 为什么不再手写迁移（历史说明，别再加回来）
# ------------------------------------------------------------------
# 本文件曾有三张手工登记表：``LIGHT_COLUMNS``（补列）、``LIGHT_WIDTHS``（列宽对齐）、
# ``LIGHT_INDEXES``（补索引），外加 ``sync_schema()`` 在每次启动时幂等执行。
# 现在全部由 Alembic 接管（``db/migrations.py``）。它们的问题不是"写得不对"，
# 而是**结构上做不到**：
#
# 1. **删列 / 改列名 / 改列类型无处表达。**
#    登记表只增不减 —— 想删一个列，只能写一次性脚本手改，
#    于是"库结构变更"这件事分裂成两套机制（Alembic 之外的影子脚本）。
# 2. **没有版本号。** 只有一个布尔式的「补齐了没有」，
#    无法回答"这个库现在处于哪个版本""上一步改了什么"，
#    也无法 ``downgrade``。备份恢复、跨环境对齐都缺一个基准。
# 3. **每次启动全表扫描。** ``sync_schema()`` 启动时对每张表
#    ``get_columns`` + ``get_indexes``，随库增长线性变慢，而绝大多数时候什么也不用改。
# 4. **静默失败。** SQLite 上 ``ALTER COLUMN TYPE`` 不支持（靠方言能力位跳过），
#    但"该做的事没做"这件事本身没有任何提示。
#
# 唯一保留下来的是 :meth:`Database.collapse_duplicate_settings` —— 它是**数据**清理
# （历史 bug 造成的重复行），不是 schema 变更，理由见它的 docstring。
