"""收入 / 支出颜色方案（2026-10-16）

``settings`` 表加一列 ``income_expense_color``，承载外观设置里的
「收入 / 支出颜色」：

* ``green``（默认）—— 绿收入 / 红支出，西方记账惯例，即原来的固定配色；
* ``red`` —— 红收入 / 绿支出，中国 / 亚洲记账惯例。

**刻意与 ``gain_color``（投资涨跌色）分成两列**：两者语义不同、设置入口也不同
（涨跌色在「模块管理 → 投资 → 涨跌颜色」，收支色在「设置 → 外观」）。
合成一列的话，用户就再也无法「投资红涨绿跌 + 记账绿收支」这样分开选了。

轻量迁移：``ADD COLUMN`` + ``server_default``，老行自动落到默认值（保持原来的
绿收红支观感），不需要回填脚本 —— 与 ``0017``（衣柜照片规格）同一形状。

Revision ID: 0021
Revises: 0020
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: Union[str, Sequence[str], None] = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "settings",
        sa.Column(
            "income_expense_color", sa.String(length=8), nullable=False, server_default="green"
        ),
    )


def downgrade() -> None:
    op.drop_column("settings", "income_expense_color")