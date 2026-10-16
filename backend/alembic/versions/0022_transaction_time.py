"""流水可选时刻（2026-10-16）

``transactions`` 表加一列 ``time``（``TIME``，可空），承载「记一笔」里
可选的当天时刻：留空 = 只记到日期；填了 = 记到具体几点几分。

与 ``date`` 拆成两列而不是合成 ``DateTime``：流水按日期分组 / 筛选 / 结账
全用 ``date``，时刻只是补充信息，合成一列会逼着所有按日期的查询都截断到
日期部分，改动面远大于加一列。与 ``Todo.due_time``（0019 之前就在）同一形状。

轻量迁移：``ADD COLUMN`` 可空，老行自动落到 NULL（不记时刻），不需要回填。

Revision ID: 0022
Revises: 0021
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: Union[str, Sequence[str], None] = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("time", sa.Time(), nullable=True))


def downgrade() -> None:
    op.drop_column("transactions", "time")
