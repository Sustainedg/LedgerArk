"""电子衣柜重构：相册化 + 槽位四分 + 类型目录 + 季节字段 + 搭配表

背景（2026-10-10）：衣柜从「衣物实体 + 季节标签」重构为「相册卡片」模型：

1. **``wardrobe_types``** —— 用户自建的类型目录（T恤 / 衬衫 / 运动鞋 / 项链 …），
   每个类型挂一个槽位（top / bottom / shoes / accessory）。
2. **``wardrobe_items``（重建）** —— 一张照片 = 一张卡片。槽位 ``slot`` 四分
   （服装拆成上装 / 下装两个槽位，鞋子 / 配饰各自一个），字段跟随照片：
   类型（FK → wardrobe_types）、材质、存储位置、状态、备注。
3. **``wardrobe_item_seasons``** —— 季节多选（春 / 夏 / 秋 / 冬）关联表，
   取代旧的 ``wardrobe_tags`` + ``wardrobe_item_tags`` 两张表。
4. **``wardrobe_outfits``** —— 搭配（上衣 + 下衣 + 鞋子 固定三件套）。

🚨 **用户已确认旧数据清空重来**：旧三表（``wardrobe_items`` /
``wardrobe_tags`` / ``wardrobe_item_tags``）直接 DROP，不做数据迁移。
已上传的照片仍留在云存储的「电子衣柜」目录里（附件文件不随表删除）。

Revision ID: 0014
Revises: 0013
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: Union[str, Sequence[str], None] = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 旧表清空（用户确认：清空重来） ──
    op.drop_table("wardrobe_item_tags")
    op.drop_table("wardrobe_tags")
    op.drop_table("wardrobe_items")

    # ── 类型目录（用户自建，挂在槽位下） ──
    op.create_table(
        "wardrobe_types",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), nullable=True),
        sa.Column("ledger_id", sa.String(32), nullable=True),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("slot", sa.String(16), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_wardrobe_types_user_id", "wardrobe_types", ["user_id"])
    op.create_index("ix_wardrobe_types_ledger_id", "wardrobe_types", ["ledger_id"])
    op.create_index("ix_wardrobe_types_slot", "wardrobe_types", ["slot"])
    op.create_index("ix_wardrobe_types_user_slot", "wardrobe_types", ["user_id", "slot"])

    # ── 衣物（相册卡片）：照片走附件机制，字段跟随照片 ──
    op.create_table(
        "wardrobe_items",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), nullable=True),
        sa.Column("ledger_id", sa.String(32), nullable=True),
        sa.Column("slot", sa.String(16), nullable=False, server_default="top"),
        sa.Column("type_id", sa.String(32), nullable=True),
        sa.Column("name", sa.String(120), nullable=False, server_default=""),
        sa.Column("material", sa.String(64), nullable=False, server_default=""),
        sa.Column("storage_location", sa.String(120), nullable=False, server_default=""),
        sa.Column("status", sa.String(12), nullable=False, server_default="in_use"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["type_id"], ["wardrobe_types.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_wardrobe_items_user_id", "wardrobe_items", ["user_id"])
    op.create_index("ix_wardrobe_items_ledger_id", "wardrobe_items", ["ledger_id"])
    op.create_index("ix_wardrobe_items_slot", "wardrobe_items", ["slot"])
    op.create_index("ix_wardrobe_items_type_id", "wardrobe_items", ["type_id"])
    op.create_index("ix_wardrobe_items_status", "wardrobe_items", ["status"])
    op.create_index("ix_wardrobe_items_deleted_at", "wardrobe_items", ["deleted_at"])
    op.create_index("ix_wardrobe_items_user_slot", "wardrobe_items", ["user_id", "slot"])

    # ── 季节多选关联表（spring / summer / autumn / winter，固定枚举非外键） ──
    op.create_table(
        "wardrobe_item_seasons",
        sa.Column(
            "wardrobe_id", sa.String(32),
            sa.ForeignKey("wardrobe_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("season", sa.String(8), primary_key=True),
    )

    # ── 搭配：上衣 + 下衣 + 鞋子 固定三件套 ──
    op.create_table(
        "wardrobe_outfits",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), nullable=True),
        sa.Column("ledger_id", sa.String(32), nullable=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("top_item_id", sa.String(32), nullable=True),
        sa.Column("bottom_item_id", sa.String(32), nullable=True),
        sa.Column("shoes_item_id", sa.String(32), nullable=True),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["top_item_id"], ["wardrobe_items.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["bottom_item_id"], ["wardrobe_items.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["shoes_item_id"], ["wardrobe_items.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_wardrobe_outfits_user_id", "wardrobe_outfits", ["user_id"])
    op.create_index("ix_wardrobe_outfits_ledger_id", "wardrobe_outfits", ["ledger_id"])
    op.create_index("ix_wardrobe_outfits_top_item_id", "wardrobe_outfits", ["top_item_id"])
    op.create_index("ix_wardrobe_outfits_bottom_item_id", "wardrobe_outfits", ["bottom_item_id"])
    op.create_index("ix_wardrobe_outfits_shoes_item_id", "wardrobe_outfits", ["shoes_item_id"])
    op.create_index("ix_wardrobe_outfits_deleted_at", "wardrobe_outfits", ["deleted_at"])


def downgrade() -> None:
    """回到旧「衣物 + 季节标签」结构（数据不可恢复 —— 升级时已清空）。"""
    op.drop_table("wardrobe_outfits")
    op.drop_table("wardrobe_item_seasons")
    op.drop_table("wardrobe_items")
    op.drop_table("wardrobe_types")

    op.create_table(
        "wardrobe_items",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), nullable=True),
        sa.Column("ledger_id", sa.String(32), nullable=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("category", sa.String(16), nullable=False, server_default="clothes"),
        sa.Column("color", sa.String(32), nullable=False, server_default=""),
        sa.Column("brand", sa.String(64), nullable=False, server_default=""),
        sa.Column("size", sa.String(32), nullable=False, server_default=""),
        sa.Column("status", sa.String(12), nullable=False, server_default="in_use"),
        sa.Column("acquired_at", sa.Date(), nullable=True),
        sa.Column("price_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_wardrobe_items_user_id", "wardrobe_items", ["user_id"])
    op.create_index("ix_wardrobe_items_ledger_id", "wardrobe_items", ["ledger_id"])
    op.create_index("ix_wardrobe_items_category", "wardrobe_items", ["category"])
    op.create_index("ix_wardrobe_items_status", "wardrobe_items", ["status"])
    op.create_index("ix_wardrobe_items_deleted_at", "wardrobe_items", ["deleted_at"])
    op.create_index("ix_wardrobe_items_user_category", "wardrobe_items", ["user_id", "category"])

    op.create_table(
        "wardrobe_tags",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), nullable=True),
        sa.Column("ledger_id", sa.String(32), nullable=True),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("color", sa.String(16), nullable=False, server_default="#737b95"),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_wardrobe_tags_user_id", "wardrobe_tags", ["user_id"])
    op.create_index("ix_wardrobe_tags_ledger_id", "wardrobe_tags", ["ledger_id"])

    op.create_table(
        "wardrobe_item_tags",
        sa.Column(
            "wardrobe_id", sa.String(32),
            sa.ForeignKey("wardrobe_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id", sa.String(32),
            sa.ForeignKey("wardrobe_tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
