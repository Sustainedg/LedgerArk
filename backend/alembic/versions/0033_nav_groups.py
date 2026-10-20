"""左侧菜单分组：settings 增加 nav_groups JSON 列（2026-10-20）

用户可在「设置 → 外观 → 左侧菜单」里新建命名分组、把若干菜单项归入分组，
侧栏按分组折叠展示。本迁移只加一列，纯增量、无回填。

结构示例（前端写、后端只存）::

    [{"id": "g1", "name": "日常", "items": ["dashboard", "tx"], "collapsed": false}]

三态语义同 ``nav_order`` / ``nav_hidden``：NULL = 从未配置；[] = 显式清空；
[...] = 有分组。后端只做结构夹取与去重，不校验视图 id 合法性。

Revision ID: 0033
Revises: 0032
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: Union[str, Sequence[str], None] = "0032"
branch_labels = None
depends_on = None

COLUMN = "nav_groups"


def _settings_columns(conn) -> set[str]:
    return {c["name"] for c in sa.inspect(conn).get_columns("settings")}


def upgrade() -> None:
    conn = op.get_bind()
    if COLUMN not in _settings_columns(conn):
        with op.batch_alter_table("settings") as batch:
            batch.add_column(sa.Column(COLUMN, sa.JSON, nullable=True))


def downgrade() -> None:
    conn = op.get_bind()
    if COLUMN in _settings_columns(conn):
        with op.batch_alter_table("settings") as batch:
            batch.drop_column(COLUMN)