# AI生成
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

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Engine,
    Integer,
    JSON,
    String,
    create_engine,
    inspect,
)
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
    # 标的代码（buy / sell 专用）：持仓科目由后端按它自动维护，
    # 用户看到的买卖流水只谈「标的」，不谈「证券账户」。老库回填见 seed。
    # 列宽 24 = `Currency.code`，见 LIGHT_WIDTHS 的说明。
    ("transactions", "instrument", String(24)),
    # 标的类型（老库回填：买卖取那只标的 kind，其余回填 currency，见 seed）。
    # 「统一标的」之后每笔流水都要能回答「动的是哪类标的」，现金类变动即 currency。
    ("transactions", "kind", String(16)),
    # —— 持仓成本：结转方法（老库回填 wavg，见 seed.seed_reference_data）——
    ("settings", "cost_method", String(16)),
    ("settings", "return_method", String(16)),
    # —— 投资模块（modules/investment）的范围配置 ——
    # 纳入投资范围的账户分组 id 列表。**可空是刻意的**：老库 ADD COLUMN 后为 NULL，
    # 而 NULL（从未配置 ⇒ 引导态）与 []（明确不纳入）语义不同，不能回填成一个值。
    ("settings", "investment_group_ids", JSON()),
    # 是否把未分组账户也算进投资范围。声明为**可空**（老库 ADD COLUMN 只会给 NULL，
    # 给不了 NOT NULL DEFAULT false），读取与序列化两处都用 ``bool(...)`` 兜底成 False。
    ("settings", "investment_include_ungrouped", Boolean()),
    # 涨跌颜色方案：green（绿涨红跌，默认） / red（红涨绿跌）
    ("settings", "gain_color", String(8)),
    # 左侧一级菜单的自定义顺序（视图 id 列表）。**可空**：老库 ADD COLUMN 后是 NULL，
    # 而 NULL = 「从未排过」⇒ 前端按 VIEWS 声明顺序渲染，**不需要回填脚本**。
    ("settings", "nav_order", JSON()),
    ("settings", "sidebar_collapsed", Boolean()),
    # 左侧菜单中用户主动隐藏的视图 id 列表。可空：NULL = 从未配置（全部可见），
    # [] = 明确什么都不隐藏，[...] = 列表中的视图不渲染菜单入口。
    ("settings", "nav_hidden", JSON()),
    # 标的类型的「数量单位」（股 / 份 / 张 / 手…）：只影响凭证摘要与分录副行的措辞。
    # 老库补列后为空串 —— 由 ``seed.seed_instrument_kinds`` 按默认目录回填
    # （光有 ADD COLUMN 没有回填路径，四个内置类型的摘要就会一直写「买入 1000 贵州茅台」）。
    ("instrument_kinds", "unit", String(8)),
    # —— 多用户：per-user 表的 user_id 列 ——
    ("settings", "user_id", String(32)),
    ("currencies", "user_id", String(32)),
    ("account_groups", "user_id", String(32)),
    ("accounts", "user_id", String(32)),
    ("tags", "user_id", String(32)),
    ("parties", "user_id", String(32)),
    ("transactions", "user_id", String(32)),
    ("reconciliations", "user_id", String(32)),
    ("installments", "user_id", String(32)),
    # —— 分期与折旧分离：kind 区分付款/折旧，contra_account_id 指向备抵科目 ——
    ("installments", "kind", String(16)),
    ("installments", "contra_account_id", String(32)),
    ("journal_entries", "user_id", String(32)),
    ("journal_lines", "user_id", String(32)),
    ("period_closings", "user_id", String(32)),
    # —— 多用户：users 表的 is_admin 列 ——
    ("users", "is_admin", Boolean()),
    ("users", "is_active", Boolean()),
    ("users", "avatar_url", String(256)),
    # —— AI 动态分析面板（modules/ai_panel）——
    ("settings", "ai_panel_name", String(32)),
    ("settings", "ai_panel_layout", JSON()),
    ("settings", "ai_panel_widgets", JSON()),
    ("settings", "ai_panel_llm_provider", String(16)),
    # LLM 凭据（设置页「AI 分析」标签可写）。**可空**是刻意的：老库补列天然是 NULL
    # = 「没在设置页配过」⇒ 回落环境变量，**不需要回填脚本**；
    # 回填一个内置默认值反而会把「用户配过」这个事实抹掉。
    ("settings", "ai_panel_openai_api_key", String(200)),
    ("settings", "ai_panel_openai_model", String(64)),
    ("settings", "ai_panel_openai_base_url", String(200)),
    ("settings", "ai_panel_local_api_key", String(200)),
    ("settings", "ai_panel_local_model", String(64)),
    ("settings", "ai_panel_local_base_url", String(200)),
    ("settings", "ai_panel_widget_pool", JSON()),
    ("settings", "ai_panel_global_time_range", String(8)),
    ("settings", "ai_panel_panels", JSON()),
    # —— 定期交易模块（modules/recurring）——
    ("transactions", "recurring_id", String(32)),
    # —— 待办模块（modules/todo）：站内信开关，默认 True ——
    ("settings", "todo_notify_in_app", Boolean()),
    # —— 待办模块：具体提醒时刻 + 幂等标记 + 提前量（2026-10-07）——
    # 老库这三列补齐后恒为 NULL，语义 = 「没设具体时刻 / 还没提醒过 / 不提前」，
    # 与服务层的兜底逻辑一致，因此**不需要回填脚本**。
    ("todos", "remind_at", DateTime()),
    ("todos", "reminded_at", DateTime()),
    ("todos", "remind_early_minutes", Integer()),
    # —— 多账本：17 张 per-user 表的 ledger_id 列 ——
    # 老库 ADD COLUMN 后为 NULL，迁移脚本回填后收紧 NOT NULL（设计文档 §十）。
    ("settings", "ledger_id", String(32)),
    ("currencies", "ledger_id", String(32)),
    ("account_groups", "ledger_id", String(32)),
    ("accounts", "ledger_id", String(32)),
    ("tags", "ledger_id", String(32)),
    ("parties", "ledger_id", String(32)),
    ("transactions", "ledger_id", String(32)),
    ("reconciliations", "ledger_id", String(32)),
    ("installments", "ledger_id", String(32)),
    ("recurring_plans", "ledger_id", String(32)),
    ("journal_entries", "ledger_id", String(32)),
    ("journal_lines", "ledger_id", String(32)),
    ("period_closings", "ledger_id", String(32)),
    ("todos", "ledger_id", String(32)),
    ("todo_rules", "ledger_id", String(32)),
    ("notifications", "ledger_id", String(32)),
    ("attachments", "ledger_id", String(32)),
    # —— 多账本：users 表新字段 ——
    ("users", "default_ledger_id", String(32)),
    ("users", "mode", String(16)),
)

#: 轻量迁移之二：**列宽对齐**。前两类迁移都管不到「已存在列的宽度」——
#: ``create_all()`` 整表跳过，``LIGHT_COLUMNS`` 只 ``ADD COLUMN``。
#: 标的代码从 8 放宽到 24（支持 ``SH.600519``）正属于这类改动：老 SQLite 库
#: 不迁也「看起来没事」（SQLite 不强制 VARCHAR 长度），一换成 PostgreSQL 就会
#: ``value too long for type character varying(8)`` —— 是那种上线才炸的静默退化。
#: 因此这里声明**目标列宽**，启动时只在「当前宽度更小」时执行 ``ALTER COLUMN TYPE``。
#: SQLite 不支持该语句（也不需要，见 ``DialectCapabilities.supports_alter_column_type``）。
LIGHT_WIDTHS: tuple[tuple[str, str, object], ...] = (
    ("currencies", "code", String(24)),
    ("accounts", "currency", String(24)),
    ("transactions", "currency", String(24)),
    ("transactions", "instrument", String(24)),
    ("installments", "currency", String(24)),
    ("journal_lines", "currency", String(24)),
    ("fx_rates", "currency", String(24)),
    ("settings", "base_currency", String(24)),
    # —— 分类列对齐 ``Account.id`` 宽度（32）——
    # 「分类 = 账户」之后这三列存的是科目主键；多用户版把主键加域成
    # ``<base>__u_<uid>``（``exp_food_lunch`` → 29 字符），停在 24 的话
    # 记一笔带分类的支出会被契约层 422 挡下（SQLite 不校验长度，所以只有
    # PostgreSQL 库需要这次 ``ALTER COLUMN TYPE`` 才真的对齐）。
    ("transactions", "category", String(32)),
    ("installments", "category", String(32)),
    ("journal_lines", "category", String(32)),
)

#: 轻量索引：同样不会被 ``create_all()`` 补到已存在的表上。
LIGHT_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_transactions_deleted_at", "transactions", "deleted_at"),
    # 按父查子节点是科目树最频繁的查询（渲染下拉 / 折叠树都得先按父亲分组）
    ("ix_accounts_parent_id", "accounts", "parent_id"),
    # —— 多用户：per-user 表的 user_id 索引 ——
    ("ix_settings_user_id", "settings", "user_id"),
    ("ix_currencies_user_id", "currencies", "user_id"),
    ("ix_account_groups_user_id", "account_groups", "user_id"),
    ("ix_accounts_user_id", "accounts", "user_id"),
    ("ix_tags_user_id", "tags", "user_id"),
    ("ix_parties_user_id", "parties", "user_id"),
    ("ix_transactions_user_id", "transactions", "user_id"),
    ("ix_reconciliations_user_id", "reconciliations", "user_id"),
    ("ix_installments_user_id", "installments", "user_id"),
    ("ix_journal_entries_user_id", "journal_entries", "user_id"),
    ("ix_journal_lines_user_id", "journal_lines", "user_id"),
    ("ix_period_closings_user_id", "period_closings", "user_id"),
    # 到期检查每分钟扫一次「已到提醒时刻且还没提醒过」的任务，这个索引是热路径
    ("ix_todos_remind_at", "todos", "remind_at"),
    # —— 多账本：17 张 per-ledger 表的 ledger_id 索引 ——
    ("ix_settings_ledger_id", "settings", "ledger_id"),
    ("ix_currencies_ledger_id", "currencies", "ledger_id"),
    ("ix_account_groups_ledger_id", "account_groups", "ledger_id"),
    ("ix_accounts_ledger_id", "accounts", "ledger_id"),
    ("ix_tags_ledger_id", "tags", "ledger_id"),
    ("ix_parties_ledger_id", "parties", "ledger_id"),
    ("ix_transactions_ledger_id", "transactions", "ledger_id"),
    ("ix_reconciliations_ledger_id", "reconciliations", "ledger_id"),
    ("ix_installments_ledger_id", "installments", "ledger_id"),
    ("ix_recurring_plans_ledger_id", "recurring_plans", "ledger_id"),
    ("ix_journal_entries_ledger_id", "journal_entries", "ledger_id"),
    ("ix_journal_lines_ledger_id", "journal_lines", "ledger_id"),
    ("ix_period_closings_ledger_id", "period_closings", "ledger_id"),
    ("ix_todos_ledger_id", "todos", "ledger_id"),
    ("ix_todo_rules_ledger_id", "todo_rules", "ledger_id"),
    ("ix_notifications_ledger_id", "notifications", "ledger_id"),
    ("ix_attachments_ledger_id", "attachments", "ledger_id"),
    # —— 多账本：users 表 default_ledger_id 索引 ——
    ("ix_users_default_ledger_id", "users", "default_ledger_id"),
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
        """把 ``LIGHT_COLUMNS`` / ``LIGHT_WIDTHS`` / ``LIGHT_INDEXES`` 补到已存在的表上。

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

        # ---- 列宽对齐（仅在方言支持 ALTER COLUMN TYPE 时执行）----
        if self.backend.capabilities.supports_alter_column_type:
            # 上一轮可能刚 ADD COLUMN 过，取一份新的表结构再比对宽度
            inspector = inspect(self.engine)
            for table, column, coltype in LIGHT_WIDTHS:
                if table not in tables:
                    continue
                found = {c["name"]: c for c in inspector.get_columns(table)}
                current = found.get(column)
                if current is None:
                    continue  # 列还没有：由 LIGHT_COLUMNS / create_all 负责，这里不管
                have = getattr(current["type"], "length", None)
                want = getattr(coltype, "length", None)
                if have is None or want is None or have >= want:
                    continue
                ddl = (
                    f"ALTER TABLE {table} ALTER COLUMN {column} TYPE "
                    f"{coltype.compile(dialect=self.engine.dialect)}"
                )
                with self.engine.begin() as conn:
                    conn.exec_driver_sql(ddl)
                executed.append(ddl)
                log.info("轻量迁移（列宽 %s→%s）：%s", have, want, ddl)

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

        executed.extend(self._collapse_duplicate_settings())
        return executed

    def _collapse_duplicate_settings(self) -> list[str]:
        """把 `settings` 收敛回「每个用户恰好一行」。**幂等**，返回本次动作描述。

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
        ddl = f"清理 settings 重复行 {len(doomed)} 行（保留 id={sorted(seen.values())[:5]} 等）"
        log.info("轻量迁移：%s", ddl)
        return [ddl]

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
