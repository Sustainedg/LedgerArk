"""Alembic 运行环境。

四个要点（都对应本项目踩过的坑，改之前先读）：

1. **URL 从配置来，不从 ``alembic.ini`` 来。**
   ``alembic.ini`` 里那行 ``sqlalchemy.url`` 被**留空**（而不是填一个假地址）：
   本项目支持 SQLite / PostgreSQL 无缝切换，连接串的真身在
   ``core/config.py::Settings.build_db_url()``（含环境变量覆盖与相对路径解析）。
   在 ini 里写死一份必然会漂移 —— 命令行 ``alembic upgrade head`` 改的是 A 组库，
   后端启动时 ``db`` 单例连的是 B 组库，而且**两边都不报错**。
   唯一出口是 ``set_main_option("sqlalchemy.url", ...)``，
   并允许 ``-x url=...`` 临时覆盖（冒烟 / e2e 用它把迁移打到临时库）。

2. **``render_as_batch=True``。**
   SQLite 不支持绝大多数 ``ALTER TABLE``（改列名、删列、改类型都没有对应语句），
   批处理模式让 Alembic 把这类操作翻译成「建新表 → 拷数据 → 换名」，
   这是在 SQLite 上做 schema 演进的**唯一**可行路径。
   不开这个开关，第一个「删列」的迁移就会在 SQLite 上炸
   ``UnsupportedCompilationError``；非 SQLite 方言下该参数无副作用
   （PostgreSQL 仍走原生 ALTER）。

3. **``include_object`` 挡掉 ``alembic_version``。**
   autogenerate 会把 Alembic 自己的版本表当成「库里有、模型里没有」的表，
   于是每次生成迁移都建议 ``DROP TABLE alembic_version`` —— 照做就**删掉了迁移历史**，
   之后任何 upgrade 都从 base 重跑。这里显式排除。

4. **复用「后端自己的那套连接参数」这件事由调用方负责**（见 ``db/migrations.py``）。
   本文件用 ``engine_from_config`` 独立建引擎，是因为 alembic 命令行与
   FastAPI lifespan 两种入口都要能跑；代价是 WAL / PRAGMA 这些连接期设置在这里不生效
   （迁移期间独占库，不需要并发，``NullPool`` 反而是安全的选择）。
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

#: 本文件在 backend/alembic/env.py，向上两级是 backend/。
#: ``app`` 包在 backend/ 下，不把 backend/ 放进 sys.path 就 import 不到。
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings                     # noqa: E402
from app.db import models as _models                     # noqa: E402,F401
from app.db.base import Base                             # noqa: E402

# ↑ 只 import ``Base`` 拿到的是**空元数据**（autogenerate 会说「没有表可删」）。
#   必须 import models 让所有映射类完成注册，target_metadata 才有内容。

#: autogenerate 比对时要忽略的表。
#: alembic_version 是迁移历史本身；sqlite_sequence 是 SQLite 自动建的内置表。
_IGNORED_TABLES = {"alembic_version", "sqlite_sequence"}

#: 单条 SQL 超过这个长度就在日志里截断。
_SQL_LOG_LIMIT = 200


def _ignored_object(obj, name, type_, reflected, compare_to) -> bool:  # noqa: ANN001
    if type_ == "table" and name in _IGNORED_TABLES:
        return True
    return False


def _render_item(item: str, obj, autogen_context) -> str:   # noqa: ANN001
    """日志友好化：建表 / 建索引这类长 SQL 只留头尾。

    Alembic 默认会把整段 DDL 打进日志，一份 33 张表的 baseline 能刷出几百行
    ``INFO``，真正有用的「升了哪个版本」反而被埋掉。
    返回 ``None`` 表示「沿用默认渲染」，只在 SQL 特别长时才介入。
    """
    text = str(item)
    if len(text) <= _SQL_LOG_LIMIT:
        return None
    head = text[: _SQL_LOG_LIMIT // 2]
    tail = text[-_SQL_LOG_LIMIT // 2:]
    return f"{head}\n    ...（中间 {_SQL_LOG_LIMIT} 字符已折叠，设 ALEMBIC_VERBOSE=1 看全文）...\n{tail}"


def get_url() -> str:
    """本次迁移要作用在哪个库上。

    优先级：``-x url=...`` > ``LEDGER_DB_URL`` / 配置文件（``build_db_url()``）。
    前者是给自动化用的逃生口 —— 冒烟与 e2e 要把迁移打到临时库上。
    """
    override = context.get_x_argument(as_dictionary=True).get("url")
    return override or settings.build_db_url()


config = context.config

# ⚠️ 这里**刻意不调用** ``fileConfig(config.config_file_name)``。
# alembic 的标准 env.py 模板会这么做，但本项目里它有两个真实危害：
#
#   1) 破坏应用日志（不可接受）：
#      ``logging.config.fileConfig`` 在解析出任何 logger 之前会先跑
#      ``_clearExistingHandlers()``，它 ``logging.shutdown()`` 掉全部既有 handler
#      并 ``del logging.root.handlers[:]``。本文件是被 FastAPI lifespan
#      在**进程内**调用的（见 app/db/migrations.py），那时 main.py 的
#      basicConfig 刚装好 handler —— 一次 fileConfig 就把它们全摘了，
#      用户看到的是「后端日志全没了」，而迁移本身是成功的。
#   2) 它要求 ini 里有 ``root`` logger：``_install_loggers`` 无条件执行
#      ``llist.remove("root")``，缺了就抛 ``ValueError``。本项目只想给
#      alembic 装一个 handler，并不想改root 的 level（那会盖掉应用自己的设置）。
#
# 所以改为「非破坏性」地给 alembic logger 挂一个 stderr handler：
# 只在自己没有 handler、且 root 也没有 handler 时才挂（= 命令行独立跑的场景）。
def _attach_alembic_handler() -> None:
    root = logging.getLogger()
    if root.handlers:
        return# 应用已经配好了（lifespan 内运行）：沿用应用的，不重复挂
    logger = logging.getLogger("alembic")
    if logger.handlers:
        return                      # 已经有人配过
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)-5.5s [%(name)s] %(message)s"))
    logger.addHandler(handler)


_attach_alembic_handler()

# ⚠️ ``%`` 在 ConfigParser 里是插值语法，连接串里百分号编码过的密码会让 ini 解析直接崩。
#    转义后再写回，而不是简单赋值。
config.set_main_option("sqlalchemy.url", get_url().replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL 脚本，不连库（``alembic upgrade head --sql``）。"""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        render_as_batch=True,
        include_object=_ignored_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：连库并真正执行。"""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # SQLite 上做删列 / 改列名 / 改类型的唯一通路，见模块文档第 2 条。
            render_as_batch=True,
            compare_type=True,
            compare_server_default=True,
            include_object=_ignored_object,
            render_item=None if os.getenv("ALEMBIC_VERBOSE") else _render_item,
        )
        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()