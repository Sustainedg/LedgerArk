# AI生成
"""发票管理表（企业账本专属模块，2026-10-31）

企业级账本新增发票管理模块，支持销项发票 / 进项发票 / 费用小票的录入与管理。

* ``invoices`` 表：独立业务登记，不直接写流水 / 分录。
* 三种类型：``sales``（销项）/ ``purchase``（进项）/ ``expense``（费用小票）。
* 金额三段式：不含税 + 税额 = 价税合计（均存最小单位）。
* 状态机：``draft`` → ``verified`` → ``void``。
* 软删除（``deleted_at``），与流水同口径。
* 可选关联交易对象（``party_id``）、科目（``account_id``）、流水（``transaction_id``）。

Revision ID: 0040
Revises: 0039
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0040"
down_revision: Union[str, Sequence[str], None] = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invoices",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("ledger_id", sa.String(32), sa.ForeignKey("ledgers.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("invoice_number", sa.String(64), nullable=False, server_default=""),
        sa.Column("invoice_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("issue_date", sa.Date, nullable=False),
        sa.Column("party_id", sa.String(32), sa.ForeignKey("parties.id", ondelete="SET NULL"), nullable=True),
        sa.Column("amount_minor", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("tax_amount_minor", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("total_amount_minor", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("tax_rate_micro", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("currency", sa.String(24), nullable=False, server_default="CNY"),
        sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("transaction_id", sa.String(32), sa.ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("category", sa.String(64), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("attachment_id", sa.String(32), nullable=True),
        sa.Column("deleted_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_invoices_user_id", "invoices", ["user_id"])
    op.create_index("ix_invoices_ledger_id", "invoices", ["ledger_id"])
    op.create_index("ix_invoices_kind", "invoices", ["kind"])
    op.create_index("ix_invoices_invoice_number", "invoices", ["invoice_number"])
    op.create_index("ix_invoices_issue_date", "invoices", ["issue_date"])
    op.create_index("ix_invoices_status", "invoices", ["status"])
    op.create_index("ix_invoices_deleted_at", "invoices", ["deleted_at"])
    op.create_index("ix_invoices_kind_date", "invoices", ["kind", "issue_date"])
    op.create_index("ix_invoices_party", "invoices", ["party_id"])


def downgrade() -> None:
    op.drop_index("ix_invoices_party", table_name="invoices")
    op.drop_index("ix_invoices_kind_date", table_name="invoices")
    op.drop_index("ix_invoices_deleted_at", table_name="invoices")
    op.drop_index("ix_invoices_status", table_name="invoices")
    op.drop_index("ix_invoices_issue_date", table_name="invoices")
    op.drop_index("ix_invoices_invoice_number", table_name="invoices")
    op.drop_index("ix_invoices_kind", table_name="invoices")
    op.drop_index("ix_invoices_ledger_id", table_name="invoices")
    op.drop_index("ix_invoices_user_id", table_name="invoices")
    op.drop_table("invoices")
