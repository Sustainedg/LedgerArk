"""电子衣柜 · 搭配季节 + 陈列框格子顺序（2026-10-11 晚）

1. 新表 ``wardrobe_outfit_seasons`` —— 搭配 ↔ 季节 多值关联
   （与 ``wardrobe_item_seasons`` 同一形状，季节是固定四值枚举非外键）。
2. ``settings`` 表加列 ``wardrobe_outfit_order`` —— 搭配陈列框的格子顺序2. ``settings`` 表加列 ``wardrobe_outfit_order`` —— 搭配陈列框的格子顺序
   （📌 **后续去向**：该列在 **0031 迁移**（2026-10-21）搬进账本级的
   ``ledger_settings.module_settings``，本文件描述的是当时操作）
   （逗号分隔的槽位键，NULL = 从未拖过，前端按默认顺序渲染）。

Revision ID: 0018
Revises: 0017
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: Union[str, Sequence[str], None] = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wardrobe_outfit_seasons",
        sa.Column(
            "outfit_id",
            sa.String(length=32),
            sa.ForeignKey("wardrobe_outfits.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("season", sa.String(length=8), primary_key=True),
    )
    op.add_column("settings", sa.Column("wardrobe_outfit_order", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("settings", "wardrobe_outfit_order")
    op.drop_table("wardrobe_outfit_seasons")
