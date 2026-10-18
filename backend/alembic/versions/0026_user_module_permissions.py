"""per-user 功能模块权限（2026-10-18）

``users`` 表加一列 ``module_permissions``（``JSON``，可空），承载管理员对
每个用户的功能模块访问授权：``{module_id: bool}``。

语义（与 ``settings.module_overrides`` 同一套三态约定）：

* ``None`` —— 从未配置（老库 ADD COLUMN 后天然 NULL）⇒ **全部模块可访问**
  （个人模式默认姿态，向后兼容）；
* ``{}``   —— 不限制任何模块 ⇒ 全部可访问；
* ``{"investment": false, "todo": true}`` —— investment 不可访问，todo 可访问，
  其余未列出的模块默认可访问。

**与 ``settings.module_overrides`` 的关系**：

| 层 | 载体 | 粒度 | 谁来配 |
| --- | --- | --- | --- |
| 账本级 | ``settings.module_overrides`` | 某账本里某模块开不开 | 账本 admin（设置页「模块管理」） |
| 用户级 | ``users.module_permissions`` | 某用户能不能用某模块 | 系统管理员（设置页「用户管理 → 编辑」） |

最终可见性 = 账本级状态 AND 用户级许可。个人模式用户通常 ``module_permissions``
为 NULL（全放行），走简单权限；企业模式用户由管理员按模块精细化授权。

Revision ID: 0026
Revises: 0025
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: Union[str, Sequence[str], None] = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("module_permissions", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "module_permissions")
