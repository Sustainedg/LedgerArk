"""attachments: 新增 sha256 内容摘要列 + 去重索引（附件内容去重）

上传链路改为「先算 SHA-256 → 同作用域内已有相同摘要则跳过落盘、
直接指向已有 file_key」。本迁移只补结构与索引：

1. ``attachments.sha256``：可空 ``String(64)``（hex 摘要）。可空是因为
   存量行没有摘要 —— 由 ``backend/backfill_attachment_sha256.py``
   从存储读回文件补算；NULL 行不参与去重，不影响存量行为。
2. ``ix_attachments_user_sha256``（user_id, sha256）：去重查询走它。
   刻意**非唯一**：并发上传同一文件时最坏结果只是少省一份空间
   （与去重之前行为一致），不值得引入唯一约束的冲突分支。

Revision ID: 0009
Revises: 0008
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: Union[str, Sequence[str], None] = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attachments", sa.Column("sha256", sa.String(length=64), nullable=True))
    op.create_index(
        "ix_attachments_user_sha256", "attachments", ["user_id", "sha256"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_attachments_user_sha256", table_name="attachments")
    # SQLite 不支持 DROP COLUMN，走批处理重建（render_as_batch）
    with op.batch_alter_table("attachments") as batch:
        batch.drop_column("sha256")
