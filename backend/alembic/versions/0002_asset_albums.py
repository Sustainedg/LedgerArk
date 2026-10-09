"""asset albums: 资产附件的自定义类型（合同 / 发票 / 保单…）

两处改动，缺一不可：

1. ``attachments`` 加一列 ``album_id``（nullable）—— 只有资产模块用，其余
   ``ref_type``（流水 / 待办 / 衣柜）恒为 NULL，所以**不加 server_default**：
   老库已有的附件行自动是 NULL = 未分类，不需要回填。
2. 新表 ``asset_albums`` —— 分组定义本身（名称 / 图标 / 排序 / 归属资产）。

⚠️ ``asset_albums.asset_id`` **刻意不建外键到 ``asset_items.id``**，与
``asset_items.category_id`` 同款取舍：资产是**软删除**的，删掉一件资产后那行仍在
物理表里并指着它；一旦加了 ``ForeignKey(ondelete="RESTRICT")``，删资产就会撞
``FOREIGN KEY constraint failed``（该模块**实测踩过**：软删一件资产后再删它的
分类 ⇒ 500）。同理 ``attachments.album_id`` 也不建外键 —— 删分组时该组附件
会「回落成未分类」而不是被级联删掉，那些行会继续存在一段时间。

``ix_attachments_album_id`` 不是摆设：删分组要把该组附件整体置空，那是一条
``WHERE album_id = ?`` 的批量 UPDATE，走不上 ``ix_attachments_ref``。

Revision ID: 0002
Revises: 0001
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. attachments 加分组列 ──
    # ⚠️ SQLite 走 ALTER TABLE ADD COLUMN（nullable 无默认值，老行自动 NULL）。
    #    渲染层已开 render_as_batch，但 ADD COLUMN 不需要它 —— 别手工展开。
    op.add_column(
        "attachments",
        sa.Column("album_id", sa.String(length=32), nullable=True),
    )
    op.create_index(
        op.f("ix_attachments_album_id"), "attachments", ["album_id"], unique=False
    )

    # ── 2. 分组定义表 ──
    op.create_table(
        "asset_albums",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=True),
        sa.Column("ledger_id", sa.String(length=32), nullable=True),
        sa.Column("asset_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("icon", sa.String(length=8), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id"], ["ledgers.id"], name=op.f("fk_asset_albums_ledger_id_ledgers"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_asset_albums_user_id_users")),
        # ⚠️ 这里**没有** asset_id 的 ForeignKey —— 见模块头「刻意不建外键」那段。
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_albums")),
    )
    op.create_index(op.f("ix_asset_albums_asset_id"), "asset_albums", ["asset_id"], unique=False)
    op.create_index(op.f("ix_asset_albums_ledger_id"), "asset_albums", ["ledger_id"], unique=False)
    op.create_index(op.f("ix_asset_albums_user_id"), "asset_albums", ["user_id"], unique=False)


def downgrade() -> None:
    # ⚠️ 顺序与 upgrade 严格相反：先索引 → 再表 → 最后列。
    #    drop_table 会连带删掉它上面的索引，但索引先显式删掉更清楚；
    #    删列则必须走 batch（SQLite 靠重建表实现），由 env.py 的 render_as_batch 提供。
    op.drop_index(op.f("ix_asset_albums_user_id"), table_name="asset_albums")
    op.drop_index(op.f("ix_asset_albums_ledger_id"), table_name="asset_albums")
    op.drop_index(op.f("ix_asset_albums_asset_id"), table_name="asset_albums")
    op.drop_table("asset_albums")

    op.drop_index(op.f("ix_attachments_album_id"), table_name="attachments")
    with op.batch_alter_table("attachments") as batch:
        batch.drop_column("album_id")