"""搭配支持配饰：新增 wardrobe_outfit_accessories 关联表

背景（2026-10-11）：搭配页要求「上装 / 下装 / 鞋子纵向拼装、配饰放右侧」，
配饰要挂在搭配上显示 —— 三个固定位置是 ``wardrobe_outfits`` 的三列单值外键，
配饰数量不定（0~N），走关联表（与 ``wardrobe_item_seasons`` 同一形状）。

- ``outfit_id`` + ``wardrobe_id`` 复合主键（一件配饰在一套搭配里只出现一次）；
- ``sort`` 记录挂入顺序，前端配饰列按它排；
- 两个 FK 标 ``ondelete="CASCADE"`` 但 SQLite 默认不开外键，删衣物 / 删搭配
  由服务层显式清理（``WardrobeItemRepository.detach_from_outfits`` /
  ``WardrobeOutfitRepository`` 删除路径）。

Revision ID: 0015
Revises: 0014
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: Union[str, Sequence[str], None] = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wardrobe_outfit_accessories",
        sa.Column(
            "outfit_id", sa.String(32),
            sa.ForeignKey("wardrobe_outfits.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "wardrobe_id", sa.String(32),
            sa.ForeignKey("wardrobe_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
    )
    # 按衣物反查（删衣物时摘配饰位）是另一条高频路径
    op.create_index(
        "ix_wardrobe_outfit_acc_wardrobe_id",
        "wardrobe_outfit_accessories", ["wardrobe_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_wardrobe_outfit_acc_wardrobe_id", table_name="wardrobe_outfit_accessories",
    )
    op.drop_table("wardrobe_outfit_accessories")
