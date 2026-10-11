"""搭配支持外套位：wardrobe_outfits 加 coat_item_id 列

背景（2026-10-11）：搭配页改「网格陈列法」—— 上面一行上装、下面一行下装 +
鞋子、右侧一列外套、右下角配饰。外套从「上装槽位里的一种类型」升格为搭配的
**第 4 个固定位置**（独立格子），数据上就是 ``wardrobe_outfits`` 加一列单值外键
（与 top/bottom/shoes 三列同形状）。

- ``ADD COLUMN`` 不带默认值 ⇒ 老库补出来全是 ``NULL``（= 未配外套，语义正确）；
- FK 标 ``ondelete="SET NULL"`` 但 SQLite 默认不开外键，删衣物仍由服务层
  ``WardrobeItemRepository.detach_from_outfits`` 显式置 NULL（四个位置一起）。

Revision ID: 0016
Revises: 0015
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: Union[str, Sequence[str], None] = "0015"
branch_labels = None
depends_on = None


def _has_column(conn, table: str, column: str) -> bool:
    insp = sa.inspect(conn)
    return column in [c["name"] for c in insp.get_columns(table)]


def _has_index(conn, table: str, name: str) -> bool:
    insp = sa.inspect(conn)
    return name in [i["name"] for i in insp.get_indexes(table)]


def upgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name == "sqlite":
        # SQLite 的 ALTER TABLE 不支持加约束（alembic 会把内联 FK 拆成
        # add_constraint ⇒ NotImplementedError）。SQLite 默认也不开外键，
        # 引用完整性本就由服务层 detach_from_outfits 显式置 NULL 兜底，
        # 所以这里只加裸列；语义与另外三列完全一致。
        if not _has_column(conn, "wardrobe_outfits", "coat_item_id"):
            op.add_column(
                "wardrobe_outfits",
                sa.Column("coat_item_id", sa.String(32), nullable=True),
            )
    else:
        if not _has_column(conn, "wardrobe_outfits", "coat_item_id"):
            op.add_column(
                "wardrobe_outfits",
                sa.Column(
                    "coat_item_id", sa.String(32),
                    sa.ForeignKey("wardrobe_items.id", ondelete="SET NULL"),
                    nullable=True,
                ),
            )
    # 幂等：早前一次失败升级可能已把列/索引留下（版本号却没推进）。
    if not _has_index(conn, "wardrobe_outfits", "ix_wardrobe_outfits_coat_item_id"):
        op.create_index(
            "ix_wardrobe_outfits_coat_item_id", "wardrobe_outfits", ["coat_item_id"],
        )


def downgrade() -> None:
    op.drop_index("ix_wardrobe_outfits_coat_item_id", table_name="wardrobe_outfits")
    op.drop_column("wardrobe_outfits", "coat_item_id")
