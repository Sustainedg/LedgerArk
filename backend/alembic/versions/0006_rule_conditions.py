"""asset link rules: 条件行（conditions + logic）

原来的规则只有三个**固定**条件列（``tag_ids`` / ``category`` / ``keyword``），
且行与行之间硬编码 **AND** —— 用户没法写「不包含」「等于」，也没法表达「满足一条」。
这两列把条件升级成**条件行**：

    conditions = [{"field": "tag", "op": "contains", "value": "t_xxx"}, ...]
    logic      = "all"（同时满足） | "any"（满足一条）

⚠️ **刻意不做数据迁移**，两个新列都用 ``server_default`` 兜住老行：

  · ``conditions`` 默认 ``"[]"``（= 这条规则还是旧格式）
  · ``logic`` 默认 ``"all"``（与旧行为「全部满足」一致）

旧行读出来时由 ``services/serializers.asset_link_rule_out`` 把三个旧列**翻译成
条件行**给界面看，匹配时 ``rules.match_tx_ids`` 见到空 ``conditions`` 就走老路径。
这样旧规则（尤其 ``keyword`` 那种跨五个字段的模糊口径）在用户主动保存之前
行为一个字都不变 —— 如果这里硬迁移，``keyword`` 只能收窄成「标题包含」，
等于悄悄改掉了用户的规则。

⚠️ 加在已有数据的表上的 NOT NULL 列必须带 ``server_default``（SQLite 的
   ``ALTER TABLE ADD COLUMN`` 要求），与 0005 的 ``excluded`` 同一个坑。

Revision ID: 0006
Revises: 0005
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "asset_link_rules",
        sa.Column("conditions", sa.Text(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "asset_link_rules",
        sa.Column("logic", sa.String(length=8), nullable=False, server_default="all"),
    )


def downgrade() -> None:
    with op.batch_alter_table("asset_link_rules") as batch:
        batch.drop_column("logic")
        batch.drop_column("conditions")
