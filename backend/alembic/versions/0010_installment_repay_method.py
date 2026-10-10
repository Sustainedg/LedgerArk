"""installments：分期支持利息 —— 新增还款方式与利息分类

房贷等贷款型分期需要真实利息核算：

1. ``repay_method``（还款方式）：
   ``flat``（均摊，历史默认，行为与升级前完全一致）/ ``equal_payment``
   （等额本息）/ ``equal_principal``（等额本金）/ ``interest_first``
   （先息后本）。存量行用 ``server_default="flat"`` 兜住，排期结果不变。
2. ``interest_category``（利息分类）：利息记账的科目 id；为空时利息并入
   计划分类记在同一笔流水（旧行为），非空且当期有利息时拆成独立流水。

Revision ID: 0010
Revises: 0009
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: Union[str, Sequence[str], None] = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "installments",
        sa.Column("repay_method", sa.String(length=16), nullable=False,
                  server_default="flat"),
    )
    op.add_column(
        "installments",
        sa.Column("interest_category", sa.String(length=32), nullable=False,
                  server_default=""),
    )


def downgrade() -> None:
    with op.batch_alter_table("installments") as batch:
        batch.drop_column("interest_category")
        batch.drop_column("repay_method")
