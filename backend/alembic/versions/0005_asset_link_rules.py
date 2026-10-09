"""asset link rules: 流水关联规则 + 关联行的手动排除标记

两处改动：

1. 新表 ``asset_link_rules`` —— 每条规则挂在某件资产下，条件可以是
   「标签 / 分类 / 关键词」（**全部满足**），命中的流水会被自动关联到这件资产。
   没有它，用户勾过三次同类流水之后就不想再勾第四次，资产页的流水列表
   永远缺着最近那几笔（详见 ``models.AssetLinkRule`` 的注释）。

2. ``asset_tx_links`` 加一列 ``excluded`` —— **用户手动解除过的标记**（软删）。

   🚨 这一列不是可选装饰，是「自动关联」能成立的前提：规则只增不改，用户手动
   解除了一笔、规则又匹配它的话，下次规则一跑它就被加回来，「解除」按钮变成摆设。
   所以解除**不删行**（置 ``excluded = true`` 当墓碑），规则见到墓碑行就跳过；
   用户重新手动关联同一笔时由服务层把墓碑复活。

⚠️ ``excluded`` 是**加在已有数据的表上**的 NOT NULL 列，必须带 ``server_default``：
   SQLite 的 ``ALTER TABLE ADD COLUMN`` 对 NOT NULL 列要求默认值，否则迁移直接失败
   （项目其余布尔列都是建表时加的，没有这个约束，所以别照抄它们的写法）。
   老行自动是 ``false`` = 「没被排除过」，正是我们要的。

Revision ID: 0005
Revises: 0004
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, Sequence[str], None] = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asset_link_rules",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=True),
        sa.Column("ledger_id", sa.String(length=32), nullable=True),
        sa.Column("asset_id", sa.String(length=32), nullable=False),
        sa.Column("tag_ids", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("category", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("keyword", sa.String(length=60), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(
            ["ledger_id"], ["ledgers.id"], name=op.f("fk_asset_link_rules_ledger_id_ledgers"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_asset_link_rules_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_link_rules")),
    )
    op.create_index(op.f("ix_asset_link_rules_asset_id"), "asset_link_rules", ["asset_id"], unique=False)
    op.create_index(op.f("ix_asset_link_rules_ledger_id"), "asset_link_rules", ["ledger_id"], unique=False)
    op.create_index(op.f("ix_asset_link_rules_user_id"), "asset_link_rules", ["user_id"], unique=False)

    # 墓碑列：server_default 是**必须**的（见文件头注释），不是「顺手补的」。
    op.add_column(
        "asset_tx_links",
        sa.Column("excluded", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    # ⚠️ 顺序与 upgrade 严格相反。
    with op.batch_alter_table("asset_tx_links") as batch:
        batch.drop_column("excluded")
    op.drop_index(op.f("ix_asset_link_rules_user_id"), table_name="asset_link_rules")
    op.drop_index(op.f("ix_asset_link_rules_ledger_id"), table_name="asset_link_rules")
    op.drop_index(op.f("ix_asset_link_rules_asset_id"), table_name="asset_link_rules")
    op.drop_table("asset_link_rules")
