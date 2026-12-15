# AI生成
"""增量重算的边界快照表（2026-11-06）

``recompute_checkpoints``：某账本某期间**期末**的累计状态快照，供增量重算
自该期间之后恢复时使用（``docs/架构/system-architecture.md`` §5.1 / §11.1）。

* 主键 ``(user_id, ledger_id, period)`` —— 天然去重，读快照即主键点查；
* ``payload`` / ``watermark`` 是 JSON 文本，金额一律最小单位整数；
* 快照是**可再生的派生缓存**，不是真相源：删光它仍能用 ``GLOBAL`` 算出正确结果；
* 回滚即丢弃快照表，**不丢任何业务数据**。

Revision ID: 0042
Revises: 0041
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0042"
down_revision: Union[str, Sequence[str], None] = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recompute_checkpoints",
        sa.Column("id", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "ledger_id", sa.String(32),
            sa.ForeignKey("ledgers.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("alg_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("fingerprint", sa.String(64), nullable=False, server_default=""),
        sa.Column("watermark", sa.Text, nullable=False, server_default="[]"),
        sa.Column("payload", sa.Text, nullable=False, server_default="{}"),
        sa.PrimaryKeyConstraint("user_id", "ledger_id", "period"),
    )
    op.create_index("ix_recompute_checkpoints_user_id", "recompute_checkpoints", ["user_id"])
    op.create_index("ix_recompute_checkpoints_ledger_id", "recompute_checkpoints", ["ledger_id"])


def downgrade() -> None:
    op.drop_index("ix_recompute_checkpoints_ledger_id", table_name="recompute_checkpoints")
    op.drop_index("ix_recompute_checkpoints_user_id", table_name="recompute_checkpoints")
    op.drop_table("recompute_checkpoints")
