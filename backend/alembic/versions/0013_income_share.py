"""收入分摊：新建计划表 + 给流水加归属列

背景（2026-10-10）：「一次性收取年费、按月分摊确认为收入」此前没有任何承载。
它需要三样东西：

1. **``income_shares``** —— 分摊计划本体。三笔分录里的「合同负债」科目与
   「目标收入」科目都是**用户自己指定**的既有账户，所以这里只存 id，
   **不开新科目**（另开一套科目就等于本模块自带一棵科目树，与「分类 = 账户」
   的全局模型打架）。
2. **``transactions.income_share_id`` —— 收款 / 每期摊销 / 退款流水的归属。
   「哪几期已执行」靠这张表 + ``period_index`` 反查，不落第二个真相源。
3. **索引** —— 详情页要按「本计划的全部流水」取数，是每次都走的主路径。

⚠️ 本迁移**不碰任何既有列**，也不回填：老库里 ``income_share_id`` 全为 NULL，
``share_*`` 三种流水一条都没有，因此升级后所有既有口径（余额 / 净资产 / 统计 /
试算平衡）逐字不变。这正是新增一种业务形态时该有的性质。

Revision ID: 0013
Revises: 0012
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, Sequence[str], None] = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "income_shares",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), nullable=True),
        sa.Column("ledger_id", sa.String(32), nullable=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("party_id", sa.String(32), nullable=True),
        sa.Column("total_amount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(24), nullable=False, server_default="CNY"),
        sa.Column("account_id", sa.String(32), nullable=True),
        sa.Column("liability_account_id", sa.String(32), nullable=True),
        sa.Column("income_account_id", sa.String(32), nullable=True),
        sa.Column("interval", sa.String(12), nullable=False, server_default="monthly"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("periods", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("received_at", sa.Date(), nullable=False),
        sa.Column("receipt_tx_id", sa.String(32), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("terminated_at", sa.DateTime(), nullable=True),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["party_id"], ["parties.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["liability_account_id"], ["accounts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["income_account_id"], ["accounts.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_income_shares_user_id", "income_shares", ["user_id"])
    op.create_index("ix_income_shares_ledger_id", "income_shares", ["ledger_id"])

    # 流水归属列：可空、无回填 —— 老库升级后该列全 NULL，既有口径逐字不变。
    #
    # ⚠️ 必须用 `batch_alter_table`：SQLite **不支持** ALTER TABLE ADD CONSTRAINT
    # （ alembic 直接抛 NotImplementedError），只有 batch 的「复制—搬移」策略能加。
    # 本项目 SQLite / PostgreSQL 双支持，所以凡是要给既有表加外键的迁移都得这么写
    # （见 0003 / 0006 / 0011 / 0012）。
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(
            sa.Column("income_share_id", sa.String(32), nullable=True)
        )
        batch.create_foreign_key(
            "fk_transactions_income_share_id_income_shares",
            "income_shares",
            ["income_share_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_transactions_income_share", "transactions", ["income_share_id"])


def downgrade() -> None:
    op.drop_index("ix_transactions_income_share", table_name="transactions")
    with op.batch_alter_table("transactions") as batch:
        batch.drop_constraint("fk_transactions_income_share_id_income_shares",
                              type_="foreignkey")
        batch.drop_column("income_share_id")
    op.drop_index("ix_income_shares_ledger_id", table_name="income_shares")
    op.drop_index("ix_income_shares_user_id", table_name="income_shares")
    op.drop_table("income_shares")