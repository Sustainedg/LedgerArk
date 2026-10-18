"""per-ledger 模块开关覆盖（2026-10-18）

``settings`` 表加一列 ``module_overrides``（``JSON``，可空），承载每个账本
独立控制的功能模块开关：``{module_id: bool}``。

* ``None`` —— 从未配置（老库 ADD COLUMN 后天然 NULL）⇒ 回退全局配置；
* ``{}``   —— 不覆盖任何模块 ⇒ 全部用全局配置；
* ``{investment: false}`` —— 该账本里投资模块关，其余用全局配置。

系统级模块不受此字段影响（始终启用）。

新账本创建时默认所有非系统模块 OFF（写入 ``{module_id: false, ...}``），
保持纯净状态；用户按需在设置页启用。

Revision ID: 0025
Revises: 0024
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: Union[str, Sequence[str], None] = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "settings",
        sa.Column("module_overrides", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("settings", "module_overrides")