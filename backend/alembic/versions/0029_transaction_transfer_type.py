"""转账的往来类型（2026-10-19）

``transactions`` 表加一列 ``transfer_type``（``VARCHAR(16)``，NOT NULL，
默认 ``internal``），给「记一笔 → 转账」页签补上**类型**维度的口径：

    internal 内转 | loan 借款 | repay 还款 | advance 垫付
    | reimburse 报销 | collect 收款 | prepay 预付

内转之外的类型都表示这笔钱往来于「我」与**交易对象**（``party_id``，列已在）
之间 —— 借入 100 时把转出腿放在「应付借款」这类应付科目上，交易对象就
欠出 -100 的往来余额，应收 / 应付的概念由此落地；余额的聚合与展示留给
后续专门的往来管理模块，本次只把数据记全。

轻量迁移：``ADD COLUMN ... NOT NULL DEFAULT 'internal'`` —— 老行自动落到
「内转」，与升级前行为一致（该列只对 ``type="transfer"`` 的行有意义）。

Revision ID: 0029
Revises: 0028
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: Union[str, Sequence[str], None] = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column(
            "transfer_type", sa.String(length=16),
            nullable=False, server_default="internal",
        ),
    )


def downgrade() -> None:
    op.drop_column("transactions", "transfer_type")
