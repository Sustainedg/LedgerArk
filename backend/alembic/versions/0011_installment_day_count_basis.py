"""分期补两个字段：计划级「计息基准」+ 流水级「记账腿标识」

1. ``installments.day_count_basis``（monthly / 360 / 365）：
   不同银行的报价口径不同（360 天 / 365 天 / 折月），这是**计划级属性** ——
   基准日改的是利率本身、影响每一期，与「用户改某一期实际还款额」（只改
   剩余本金、只影响后续期）是两件事，混在一起会让已记账期与计划期互相污染。
2. ``transactions.installment_leg``（principal / fee / NULL）：
   分期记账会把一期拆成「本金腿 + 利息腿」两条流水。没有腿标识就无法从
   流水还原某期的真实本金与利息（分类可被改、金额会因银行口径差几分钱），
   「按实际已还金额重算后续期」也就无从下手。存量行全为 NULL = 非分期腿。

Revision ID: 0011
Revises: 0010
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: Union[str, Sequence[str], None] = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "installments",
        sa.Column("day_count_basis", sa.String(length=8), nullable=False,
                  server_default="monthly"),
    )
    op.add_column(
        "transactions",
        sa.Column("installment_leg", sa.String(length=8), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch:
        batch.drop_column("installment_leg")
    with op.batch_alter_table("installments") as batch:
        batch.drop_column("day_count_basis")
