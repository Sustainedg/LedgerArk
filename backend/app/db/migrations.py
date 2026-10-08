"""数据库版本控制（Alembic）。

本模块是**启动期迁移的唯一入口** —— ``main.py`` 的 lifespan 调``upgrade_to_head()``，
不再有``create_all()`` / ``sync_schema()`` 那套手写轻量迁移。

为什么老库需要「盖章」而不是直接升
------------------------------------
引入 Alembic 之前，本项目的 schema 是被两样东西养出来的：
``create_all()``（建缺失的表）+ ``sync_schema()``（给老表补列、补索引）。
因此**已有的库早就和模型一致了**（实测33 张表零差异），但它没有``alembic_version``。

若直接对这种库跑 ``upgrade head``，Alembic 会认为「库还没到 baseline」，
于是拿baseline 去建那33 张表 —— 全部撞上「table already exists」，
启动直接失败。也就是说：**不盖章，老用户无法启动**。

所以判据是「有没有 alembic_version」：

    有版本表→ 正常 upgrade（它自己知道升到哪）
    没有、但有业务表 → 老库：**stamp** baseline，然后照常 upgrade
    没有、也没有业务表 → 全新库：upgrade（baseline 会把表建出来）

``stamp`` 只是往版本表写一行「我已经是 0001」，**不动任何业务表**。
"""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import inspect

log = logging.getLogger("ledger.db.migrations")

#: alembic.ini 与脚本目录的位置（本文件在 backend/app/db/，向上三级是 backend/）。
BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
ALEMBIC_DIR = BACKEND_DIR / "alembic"

#: 判定「这是不是一个业务库」的探针表。
#: 为什么用 ``users`` 而不是「表数 > 0」：``alembic_version`` 自己也是一张表，
#: 而某些连接池/驱动会在库上留别的辅助表。用一张**业务上必然存在**的表最稳。
_PROBE_TABLE = "users"


class MigrationError(RuntimeError):
    """迁移失败。lifespan 捕获它并给出可操作的提示。"""


def _config():
    """构造指向本项目 alembic 目录的 Config。

    刻意不读环境变量来定位 ini：路径必须由代码唯一决定，否则「在别的目录
    跑 alembic」会连到另一个库（这类故障的表现是迁移悄悄作用在了错误的库上）。
    """
    if not ALEMBIC_INI.exists():
        raise MigrationError(
            f"找不到 {ALEMBIC_INI} —— 迁移脚本目录不完整。"
            "请确认 backend/alembic/ 与backend/alembic.ini 都在（打包发布时别漏）。"
        )
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    # ini 里 script_location 用的是 %(here)s（= ini 所在目录），
    # 但显式钉死更稳：万一 ini 被搬到别处，也不会指错脚本目录。
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    return cfg


def _table_names(engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def current_revision(engine) -> str | None:
    """当前库记录的版本号；没有版本表返回 ``None``。"""
    from alembic.migration import MigrationContext

    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def _needs_stamp(engine) -> bool:
    """判断是否属于「老库接管」。

    条件：有业务表、但**没有** ``alembic_version`` —— 也就是本项目
    在引入 Alembic 之前用 ``create_all`` + ``sync_schema`` 养出来的库。
    """
    tables = _table_names(engine)
    if "alembic_version" in tables:
        return False
    return _PROBE_TABLE in tables


def upgrade_to_head(database) -> str:
    """把库升到最新版本。**幂等**，已是最新时什么都不做。

    ``database`` 是 ``db.engine`` 那个门面（只用到它的 ``.engine``），
    传对象而不是 Engine 是为了让调用方不必知道门面里还有别的门道。

    返回升到的版本号（已是最新时返回当前版本）。

    失败时抛 :class:`MigrationError` 并附上「用户该怎么办」——
    启动期抛裸Traceback 对使用者毫无帮助，而这里的失败多半是
    「库被手工改过 /磁盘满 / 库文件损坏」这类可自查的问题。
    """
    from alembic import command

    engine = database.engine
    cfg = _config()

    try:
        if _needs_stamp(engine):
            # 老库：它的 schema 早已由 create_all + sync_schema 养到与模型一致
            # （实测 33 张表零差异），所以「声明自己就是 baseline」是诚实的，
            # 而不是把一堆 ADD COLUMN 伪装成一次升级。
            log.info("检测到既有数据库（无 alembic 版本记录），正在登记为基线版本")
            command.stamp(cfg, "head")
        command.upgrade(cfg, "head")
    except Exception as exc:                        # noqa: BLE001 —— 启动期必须兜住一切
        raise MigrationError(_explain(exc)) from exc

    revision = current_revision(engine)
    log.info("数据库结构已就绪（alembic 版本 %s）", revision or "未知")
    return revision or ""


def _explain(exc: Exception) -> str:
    """把底层异常翻译成一句能照着做的话。"""
    text = f"{type(exc).__name__}: {exc}"
    lowered = text.lower()
    hints = {
        "no such table": "库文件是空的或已损坏，确认 data/ledger.db 是否被移动。",
        "already exists": "库里的表结构比迁移历史新；请检查是否手工改过库，"
                          "或用 alembic stamp head 重新登记当前结构。",
        "disk i/o error": "磁盘已满或数据库文件被占用，关掉其他占用该文件的程序后重试。",
        "unable to open database": "数据库文件不可写，确认目录权限与 data/ 是否存在。",
        "database is locked": "另一个进程正占用这个库，关掉它（或等它退出）后重启。",
    }
    for needle, hint in hints.items():
        if needle in lowered:
            return f"数据库迁移失败：{text}\n建议：{hint}"
    return f"数据库迁移失败：{text}\n详细堆栈见上方日志。"