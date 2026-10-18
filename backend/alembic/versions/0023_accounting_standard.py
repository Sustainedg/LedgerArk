"""会计准则设置（2026-10-17）

``settings`` 表加一列 ``accounting_standard``（``String(16)``，非空，默认
``general``），承载财务报表模块的会计准则选择：

* ``general``      —— 企业会计准则（默认）
* ``small_business`` —— 小企业会计准则
* ``non_profit``   —— 事业单位会计准则

可空迁移：``ADD COLUMN ... DEFAULT 'general'``，老行自动落到默认值，不需要回填。

Revision ID: 0023
Revises: 0022
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: Union[str, Sequence[str], None] = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "settings",
        sa.Column("accounting_standard", sa.String(16), nullable=False, server_default="general"),
    )


def downgrade() -> None:
    op.drop_column("settings", "accounting_standard")
