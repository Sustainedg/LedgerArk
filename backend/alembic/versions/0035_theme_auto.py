"""theme 列默认值改为 'auto'（2026-10-20）

新增「自动」明暗模式：跟随系统 prefers-color-scheme。``theme`` 列原本只接受
``light`` / ``dark``，现增加 ``auto``（默认）。存量用户的 ``light`` / ``dark``
是他们的显式选择，**不动**；只改列默认值，让新用户落 ``auto``。

列宽 ``String(8)`` 足够（``auto`` = 4 字符），无需扩列。

Revision ID: 0035
Revises: 0034
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: Union[str, Sequence[str], None] = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("settings") as batch:
        batch.alter_column(
            "theme",
            existing_type=sa.String(length=8),
            server_default="auto",
            nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("settings") as batch:
        batch.alter_column(
            "theme",
            existing_type=sa.String(length=8),
            server_default="light",
            nullable=False,
        )