#!/usr/bin/env python3
"""生成 baseline 迁移（首版全量 schema）。

为什么不用 ``alembic revision --autogenerate`` 跑第一次：
    本项目使用的 Alembic 1.20 在 ``revision --autogenerate`` 比对前会先
    **把目标库 stamp 成当前 head**。对一个空库，这一步建出 ``alembic_version``
    表却**不写入任何版本行**，随后 autogenerate 拿它当基线比对 ——
    结果是 0 张表要建，生成出一份 ``upgrade()`` 里只有 ``pass`` 的空迁移。

    这个坑很难自查：命令**成功返回**、不报警告，只是迁移文件是空的，
    而后果（此后所有迁移都挂在一个不存在的基线上）要很久以后才暴露。

    所以这里直接调 Alembic 的编程接口：对着**一个全新的空库**求出
    UpgradeOps / DowngradeOps，再用 Alembic 自己的模板渲染器落盘。
    产物与 ``--autogenerate`` 等价，但不受上述 stamp 行为影响。

    渲染必须走 ``alembic.util.template_to_file``（也就是 Alembic 自己写迁移文件
    用的那个函数），**不要**自己``mako.template.Template(...).render()``：
    ``script.py.mako`` 里写了 ``${down_revision | comma,n}``，
    ``comma`` 是 Alembic 在自己的 Mako 环境里注册的过滤器
    （``alembic/script/base.py`` 里 ``comma=util.format_as_comma``）。
    裸 Mako 不认识它，模块级 ``module_directory`` 也拦不住**内联**过滤器，
    实测三种绕法全部失败，且报错（``TypeError: 'Undefined' object is not
    callable``）完全指不到「缺了个过滤器」这件事上。

用法（在 backend/ 下执行）：
    python alembic_baseline.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from alembic.autogenerate import produce_migrations, render_python_code   # noqa: E402
from alembic.migration import MigrationContext                           # noqa: E402
from alembic.util import template_to_file                                 # noqa: E402
from sqlalchemy import create_engine                                      # noqa: E402

from app.db import models as _models        # noqa: E402,F401
from app.db.base import Base                 # noqa: E402

VERSIONS_DIR = BACKEND_DIR / "alembic" / "versions"
TEMPLATE_PATH = BACKEND_DIR / "alembic" / "script.py.mako"

#: 首版迁移的版本号。固定成 ``0001`` 而不是 Alembic 默认的 12 位哈希：
#: 它是**人工基线**、不是「某次模型差异的产物」，版本号应该表达这个身份；
#: 而且 ``alembic history`` 里一眼能认出「0001 就是基线」。
#: 🚨 一旦有别的迁移引用了这个号，它就**不能再改**（改了等于改历史）。
BASELINE_REVISION = "0001"
BASELINE_FILENAME = f"{BASELINE_REVISION}_baseline.py"


def _diff_against_blank():
    """对着一个全新的空 SQLite 库求「库现状vs 模型」的差集。

    autogenerate 的语义就是「库现状vs 模型」的差集，所以库必须是空的，
    差集才等于「全部表」。用临时目录而不是固定路径：残留文件会带着
    上一次的 ``alembic_version``，让结果静默变成空迁移。
    """
    with tempfile.TemporaryDirectory() as tmp:
        engine = create_engine(f"sqlite+pysqlite:///{Path(tmp) / 'blank.db'}")
        try:
            with engine.connect() as connection:
                context = MigrationContext.configure(
                    connection,
                    opts={
                        "compare_type": True,
                        "compare_server_default": True,
                        # 与 env.py 保持一致：忽略 Alembic 自己的版本表。
                        "include_object": lambda obj, name, type_, r, c: not (
                            type_ == "table"
                            and name in {"alembic_version", "sqlite_sequence"}
                        ),
                    },
                )
                return context, produce_migrations(context, Base.metadata)
        finally:
            engine.dispose()


def render_baseline(*, message: str = "baseline: initial full schema") -> str:
    """求出 baseline 的**操作体**（不含文件头）。

    拆成两步（操作体 / 落盘）是为了让 ``main`` 能先断言「不是空迁移」
    再写文件 —— 写坏文件比不写更难收拾。
    """
    context, script = _diff_against_blank()

    if script.upgrade_ops.is_empty():
        raise SystemExit(
            "生成的迁移是空的 —— 模型元数据没有被读到。"
            "检查是否 import 了 app.db.models"
            "（只 import Base 会拿到空元数据，且不报错）。"
        )

    upgrade = render_python_code(
        script.upgrade_ops, migration_context=context,
        imports=("import sqlalchemy as sa",),
    )
    downgrade = render_python_code(
        script.downgrade_ops, migration_context=context,
        imports=("import sqlalchemy as sa",),
    )
    return upgrade.strip(), downgrade.strip()


def write_baseline(target: Path, *, upgrade: str, downgrade: str,
                   message: str = "baseline: initial full schema") -> None:
    """用 Alembic 自己的模板渲染器把操作体落成完整迁移文件。

    ``script.py.mako`` 里那句 ``${down_revision | comma,n}`` 里的 ``comma``
    **不是 Mako 过滤器，而是 Alembic 传的普通模板变量** ——
    ``alembic/script/base.py`` 里是 ``comma=util.format_as_comma``。
    所以只要把它当 kwarg 传进去就行，不需要注册任何过滤器
    （曾按「自定义 Mako 过滤器」的方向试过三条路：``Template(filters=…)``
    本机 Mako 1.4 已移除该参数、模块级 ``module_directory`` 拦不住内联过滤器、
    而 ``alembic.util.template_to_file`` 压根不接受额外变量）。
    """
    import datetime as dt

    from alembic.util import format_as_comma

    template_to_file(
        str(TEMPLATE_PATH),
        str(target),
        output_encoding="utf-8",
        message=message,
        upgrades=upgrade,
        downgrades=downgrade,
        imports="",
        up_revision=BASELINE_REVISION,
        down_revision=None,
        branch_labels=None,
        depends_on=None,
        create_date=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
        comma=format_as_comma,
    )


def main() -> None:
    if list(VERSIONS_DIR.glob("*.py")):
        raise SystemExit(
            f"{VERSIONS_DIR} 下已有迁移文件。baseline 只应存在一份；"
            "后续改动请用 alembic revision --autogenerate。"
        )
    upgrade, downgrade = render_baseline()
    target = VERSIONS_DIR / BASELINE_FILENAME
    write_baseline(target, upgrade=upgrade, downgrade=downgrade)
    print(f"已生成 baseline：{target.name}（{upgrade.count('op.create_table')} 张表）")


if __name__ == "__main__":
    main()