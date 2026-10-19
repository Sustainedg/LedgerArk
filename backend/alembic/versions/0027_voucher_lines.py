"""借贷记账凭证行（2026-10-19）

企业账本「记一笔」改为借贷记账凭证：新增 ``voucher_lines`` 表，承载
``type="voucher"`` 流水的 N 借 M 贷分录行。

设计要点（见 ``db/models.py::VoucherLine`` 的 docstring）：

* **流水是唯一真相源** —— 凭证头是 ``transactions`` 里一条 ``type="voucher"``
  的行（沿用收入分摊 ``share_*`` 三型的先例），凭证行是它的子表；
* ``journal_*`` 仍是派生物，由 ``rebuild_journal`` 全量重建，voucher 行
  是 ``double_entry.build_journal`` 的输入之一；
* ``user_id`` / ``ledger_id`` 两列必须跟着凭证头写 —— 与 ``JournalLine``
  同样的教训：漏写会被 ``scope()`` 永久挡在列表外，且**不报错**。

Revision ID: 0027
Revises: 0026
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: Union[str, Sequence[str], None] = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "voucher_lines",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "ledger_id", sa.String(32),
            sa.ForeignKey("ledgers.id", ondelete="CASCADE"),
            nullable=True, index=True,
        ),
        sa.Column(
            "transaction_id", sa.String(32),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False, index=True,
        ),
        sa.Column("line_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "account_id", sa.String(32),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(24), nullable=False, server_default="CNY"),
        sa.Column("rate_micro", sa.BigInteger(), nullable=False, server_default="1000000"),
        sa.Column("base_amount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("voucher_lines")
