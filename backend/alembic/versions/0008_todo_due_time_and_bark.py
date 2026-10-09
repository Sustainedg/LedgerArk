"""todo: 到期时间（due_time）替换提醒时刻 + Bark 推送设置

两件事合在一个迁移里，因为它们同属「待办模块的通知改造」：

1. ``todos``：**取消「提醒时间」**。
   原来有两列 —— ``remind_at``（精确到分钟的时刻）与 ``remind_early_minutes``
   （提前量）。现在改成 ``due_date``（日期）+ ``due_time``（当天几点，可空）：
   时刻只在日期有值时才有意义，没填就走当天 09:00 的兜底。
   老数据不丢：``remind_at`` 的日期部分补进 ``due_date``（原来为 NULL 时）、
   时间部分补进 ``due_time``，随后把这两列删掉。

2. ``settings``：新增 **Bark 推送**配置（总开关 / 服务地址 / 设备 Key / 分组 / 铃声）。
   ``notify_bark_enabled`` 是可空表上的 NOT NULL 列，用 ``server_default`` 兜住
   存量行（false = 默认关闭）。

⚠️ ``remind_at`` 上挂着索引 ``ix_todos_remind_at``，**必须先删索引再删列**，
   否则 SQLite 的批处理重建会撞上「索引引用了不存在的列」。

Revision ID: 0008
Revises: 0007
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, Sequence[str], None] = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. settings：Bark 推送配置 ──
    op.add_column(
        "settings",
        sa.Column("notify_bark_enabled", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
    )
    op.add_column("settings", sa.Column("notify_bark_server", sa.String(length=200), nullable=True))
    op.add_column("settings", sa.Column("notify_bark_key", sa.String(length=200), nullable=True))
    op.add_column("settings", sa.Column("notify_bark_group", sa.String(length=64), nullable=True))
    op.add_column("settings", sa.Column("notify_bark_sound", sa.String(length=64), nullable=True))

    # ── 2. todos：加 due_time，回填，删两列 ──
    op.add_column("todos", sa.Column("due_time", sa.Time(), nullable=True))

    todos = sa.table(
        "todos",
        sa.column("id", sa.String),
        sa.column("due_date", sa.Date),
        sa.column("remind_at", sa.DateTime),
        sa.column("due_time", sa.Time),
    )
    conn = op.get_bind()
    rows = conn.execute(
        sa.select(todos.c.id, todos.c.due_date, todos.c.remind_at)
        .where(todos.c.remind_at.isnot(None))
    ).all()
    for row_id, due_date, remind_at in rows:
        if remind_at is None:
            continue
        values: dict = {"due_time": remind_at.time().replace(microsecond=0)}
        # 原来只有 remind_at、没设 due_date 的任务：把日期也补上，
        # 否则删掉 remind_at 之后它的到期时刻就凭空消失了。
        if due_date is None:
            values["due_date"] = remind_at.date()
        conn.execute(todos.update().where(todos.c.id == row_id).values(**values))

    op.drop_index("ix_todos_remind_at", table_name="todos")
    with op.batch_alter_table("todos") as batch:
        batch.drop_column("remind_at")
        batch.drop_column("remind_early_minutes")


def downgrade() -> None:
    with op.batch_alter_table("todos") as batch:
        batch.add_column(sa.Column("remind_early_minutes", sa.Integer(), nullable=False,
                                   server_default="0"))
        batch.add_column(sa.Column("remind_at", sa.DateTime(), nullable=True))
    op.create_index("ix_todos_remind_at", "todos", ["remind_at"], unique=False)

    # 反向回填：due_date + due_time → remind_at
    todos = sa.table(
        "todos",
        sa.column("id", sa.String),
        sa.column("due_date", sa.Date),
        sa.column("due_time", sa.Time),
        sa.column("remind_at", sa.DateTime),
    )
    conn = op.get_bind()
    rows = conn.execute(
        sa.select(todos.c.id, todos.c.due_date, todos.c.due_time)
        .where(todos.c.due_time.isnot(None))
    ).all()
    for row_id, due_date, due_time in rows:
        if due_date is None:
            continue
        conn.execute(
            todos.update().where(todos.c.id == row_id)
            .values(remind_at=sa.func.datetime(due_date, due_time))
        )

    with op.batch_alter_table("todos") as batch:
        batch.drop_column("due_time")

    with op.batch_alter_table("settings") as batch:
        batch.drop_column("notify_bark_sound")
        batch.drop_column("notify_bark_group")
        batch.drop_column("notify_bark_key")
        batch.drop_column("notify_bark_server")
        batch.drop_column("notify_bark_enabled")
