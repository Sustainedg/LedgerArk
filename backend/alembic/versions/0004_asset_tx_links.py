"""asset tx links: 资产 ↔ 流水 的手动关联

一张纯关系表 ``asset_tx_links``（asset_id + tx_id + note），**不存任何流水字段**。

为什么落在这张表而不是「按账户 + 日期区间去猜」
------------------------------------------------
「哪几笔流水是这件资产来的」只有用户知道：买房那笔、首付款、三年后的维修，
账户和时间区间都推不出来（同一账户同期还有吃饭打车）。所以必须是**显式关联**，
存成一张关系表。

⚠️ **这一条打破了模块「不碰账本表」的硬边界，且必须打破**：不让用户把资产和
流水连起来，资产页就只是一本办证照片的相册。边界的**其余部分一条没破** ——
资产侧只写本表，读流水走 ``repos.transactions.by_ids``（**只读**），
**从不写** ``transactions`` / ``journal_*``，登记资产也依然不生成任何流水。

``uq_asset_tx_links(user_id, asset_id, tx_id)`` 不是摆设：唯一索引是最强的防线，
比服务层「先查后插」可靠 —— 并发双击「关联」时后者会插出两条重复行，这里是
直接 IntegrityError。

⚠️ ``asset_id`` / ``tx_id`` **都不建外键**，与 ``asset_items.category_id`` 同款理由：
两边都是软删除的，加 ``ondelete`` 约束会在对方被删时撞
``FOREIGN KEY constraint failed``（该模块实测踩过）。

Revision ID: 0004
Revises: 0003
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asset_tx_links",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=True),
        sa.Column("ledger_id", sa.String(length=32), nullable=True),
        sa.Column("asset_id", sa.String(length=32), nullable=False),
        sa.Column("tx_id", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id"], ["ledgers.id"], name=op.f("fk_asset_tx_links_ledger_id_ledgers"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_asset_tx_links_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_tx_links")),
        sa.UniqueConstraint("user_id", "asset_id", "tx_id", name="uq_asset_tx_links"),
    )
    op.create_index(op.f("ix_asset_tx_links_asset_id"), "asset_tx_links", ["asset_id"], unique=False)
    op.create_index(op.f("ix_asset_tx_links_ledger_id"), "asset_tx_links", ["ledger_id"], unique=False)
    op.create_index(op.f("ix_asset_tx_links_user_id"), "asset_tx_links", ["user_id"], unique=False)


def downgrade() -> None:
    # ⚠️ 顺序与 upgrade 严格相反：先索引 → 再表。
    op.drop_index(op.f("ix_asset_tx_links_user_id"), table_name="asset_tx_links")
    op.drop_index(op.f("ix_asset_tx_links_ledger_id"), table_name="asset_tx_links")
    op.drop_index(op.f("ix_asset_tx_links_asset_id"), table_name="asset_tx_links")
    op.drop_table("asset_tx_links")
