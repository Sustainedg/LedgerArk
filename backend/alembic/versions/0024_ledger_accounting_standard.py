"""账本会计准则（2026-10-18）

``ledgers`` 表加一列 ``accounting_standard``（``String(16)``，非空，默认
``general``），在创建账本时选定，**不可变更**：

* ``general``      —— 企业会计准则（默认）
* ``small_business`` —— 小企业会计准则
* ``non_profit``   —— 事业单位会计准则

个人账本恒为 ``general``（不使用此字段）；企业 / 团队账本在创建时选定。

同时移除 ``settings.accounting_standard`` 列（上一轮加在 Setting 上的）——
准则是账本的固有属性，不是可随意切换的偏好，应放在 Ledger 上。

Revision ID: 0024
Revises: 0023
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: Union[str, Sequence[str], None] = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ledgers",
        sa.Column("accounting_standard", sa.String(16), nullable=False, server_default="general"),
    )


def downgrade() -> None:
    op.drop_column("ledgers", "accounting_standard")