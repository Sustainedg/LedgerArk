"""asset custom fields: 资产的自定义字段（品牌 / 车牌号 / 保险到期日…）

一列改动：``asset_items`` 加 ``custom_fields``（JSON 文本，nullable）。

为什么是**一列 JSON** 而不是「字段定义表 + 值表」两段式
------------------------------------------------------
用户要的是「随便自定义添加字段」，那就**不该有字段定义这一步** ——
一旦有了字段目录，字段就变成「要先建好才能填」，自由度立刻被砍一半，
还得额外做一套目录管理 UI（建字段、改字段类型、处理字段删除时被引用）。
字段名直接由用户当场起，key 就是字段名本身。

**这么选的代价（明说，不装作没有）**：按某个自定义字段筛选 / 排序 / 聚合做不了
—— JSON 里的 key 没有索引。将来真要「按品牌筛资产」，得改成值表
``asset_field_values(asset_id, field_id, value)`` 加一次迁移，
顺带把 ``field_id`` 指回一张 ``asset_fields`` 定义表。
当前没有这个需求（分类 / 状态 / 价格这三个结构化字段已经覆盖了筛选口径），
所以选简单的那条路。

⚠️ **不加 server_default**：老资产的这一列自动是 NULL，读取端
（``serializers._asset_fields``）把 NULL 与 ``""`` 一律当「没有自定义字段」。
回填老数据是没意义的事 —— 它们本来就没有自定义字段。

Revision ID: 0003
Revises: 0002
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite 走 ALTER TABLE ADD COLUMN（nullable 无默认值，老行自动 NULL）。
    # 渲染层已开 render_as_batch，但 ADD COLUMN 不需要它 —— 别手工展开。
    op.add_column(
        "asset_items",
        sa.Column("custom_fields", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    # 删列在 SQLite 上靠「重建表」实现，由 env.py 的 render_as_batch 提供。
    with op.batch_alter_table("asset_items") as batch:
        batch.drop_column("custom_fields")