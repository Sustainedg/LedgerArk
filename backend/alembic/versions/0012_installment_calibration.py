"""分期补「口径校准 + 单期覆盖」四列

背景（2026-10-10）：银行的报价口径（360/365 天、促销利率、月供取整到元）
与合同条款必然有差，而这种差异**不是**「某一期多还了几块钱」，而是**参数不同**。
原先只有「记一期时手填实际金额」这一个口子，且它改的只是剩余本金、利率始终
用合同值 —— 于是银行的真实利率与合同利率不同时，后面每一期都按同一个比例偏差，
永远对不齐。

本迁移加的四个可空列让「用合同值还是用实测值推算」这件事**显式且可撤销**：

1. ``installments.calib_rate_micro`` —— 校准有效年利率（贷款类）
2. ``installments.calib_payment_minor`` —— 校准每期应还额（等额本息的独立未知量）
3. ``installments.calib_fixed_fee_minor`` —— 每期固定费用（与余额无关的一次性项）
4. ``installments.calib_per_fee_minor`` —— 均摊类的每期手续费
5. ``installments.period_overrides`` —— 单期手填覆盖（JSON 稀疏映射）

🚨 **合同条款一个都没动**（``fee_rate_micro`` / ``total_amount_minor`` /
``periods`` / ``repay_method`` 全部保持原样）。这是刻意的：合同条款不可被记账
污染，否则「合同写的是多少」会被实测值永久覆盖，再也答不出「程序和合同差在哪」。
五列全为 NULL / 空 ⇒ 排期与升级前**逐字等价**，老库不需要任何回填。

Revision ID: 0012
Revises: 0011
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: Union[str, Sequence[str], None] = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "installments",
        sa.Column("calib_rate_micro", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column("calib_payment_minor", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column("calib_fixed_fee_minor", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column("calib_per_fee_minor", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column("period_overrides", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("installments") as batch:
        batch.drop_column("period_overrides")
        batch.drop_column("calib_per_fee_minor")
        batch.drop_column("calib_fixed_fee_minor")
        batch.drop_column("calib_payment_minor")
        batch.drop_column("calib_rate_micro")
