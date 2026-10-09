"""asset_items: 封面列（cover_attachment_id）

资产列表的卡片原来按分组铺 4 张缩略图，几件资产排下来满屏都是小图。
现在每件资产只有**一张封面**：附件墙里悬停某张图 → 「设为封面」，
列表卡片只画那一张（没设过就回退到第一张图）。

⚠️ 与 `0003_asset_custom_fields` 同款：可空列、**不带 server_default**
   （老行就是 `NULL` = 没设过封面，正是我们要的语义），也不用回填。

⚠️ 不建外键 —— 附件是软删除的，`ForeignKey` 会在「删掉一件资产后再删它的附件」
   这类路径上撞 `FOREIGN KEY constraint failed`（该模块实测踩过，见
   `models.AssetItem.category_id` 的注释）。校验放在服务层
   `items._resolve_cover_id`：写入时确认那条附件确实属于本资产。

Revision ID: 0007
Revises: 0006
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, Sequence[str], None] = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "asset_items",
        sa.Column("cover_attachment_id", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("asset_items") as batch:
        batch.drop_column("cover_attachment_id")
