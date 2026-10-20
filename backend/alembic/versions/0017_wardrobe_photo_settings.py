"""电子衣柜 · 照片统一规格设置（2026-10-11）

``settings`` 表加两列，承载衣柜专属设置页的「照片统一规格」：

1. ``wardrobe_photo_size`` —— 上传照片自动规格化为「边长 px 的正方形
   白底 JPEG」，默认 800。
2. ``wardrobe_photo_matting`` —— 上传时是否自动轻量抠图（边缘泛洪，
   纯色背景效果好），默认开。

> 📌 **后续去向**：这两列在 **0031 迁移**（2026-10-21）被搬进账本级的
> ``ledger_settings.module_settings`` JSON（连同其余 18 个模块键）并从``settings`` 删除。
> 本文件描述的是**当时**的操作，不要照它去找现存列。

轻量迁移：``ADD COLUMN`` + ``server_default``，老行自动落到默认值，
不需要回填脚本。

Revision ID: 0017
Revises: 0016
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: Union[str, Sequence[str], None] = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "settings",
        sa.Column("wardrobe_photo_size", sa.Integer(), nullable=False, server_default="800"),
    )
    op.add_column(
        "settings",
        sa.Column(
            "wardrobe_photo_matting", sa.Boolean(), nullable=False, server_default=sa.text("1")
        ),
    )


def downgrade() -> None:
    op.drop_column("settings", "wardrobe_photo_matting")
    op.drop_column("settings", "wardrobe_photo_size")
