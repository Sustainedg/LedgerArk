"""操作日志表 ``operation_logs``（审计留痕）

背景与取舍见 ``app/db/models.py::OperationLog`` 与 ``docs/核心/操作日志.md``。
本迁移只做一件事：建这张表。

🚨 **刻意不建任何外键**（``user_id`` / ``ledger_id`` 都是裸列）：
本项目「带 ``ledger_id`` 外键的表 = 账本数据」这条判据是
``routers/ledgers.py::_ledger_scoped_tables()`` 从 ``Base.metadata`` **现推**的
（刻意不写死表名）。给 ``operation_logs`` 建上到 ``ledgers`` 的外键 ⇒
删账本时会把「谁删了这本账本」那条日志一起级联删掉，审计链正好断在最该留痕的一步。
``user_id`` 同理：删用户不该抹掉他做过的事。两列都留索引，查询照样走索引。

Revision ID: 0019
Revises: 0018
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: Union[str, Sequence[str], None] = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "operation_logs",
        sa.Column("id", sa.String(length=32), nullable=False),
        # 操作人 / 账本：**裸列**（无 FK），理由见模块文档
        sa.Column("user_id", sa.String(length=32), nullable=True),
        sa.Column("ledger_id", sa.String(length=32), nullable=True),
        # 动作动词与资源类型：取值域由 app/domain/audit.py 的枚举钉住
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("target_type", sa.String(length=24), nullable=False),
        sa.Column("target_id", sa.String(length=32), nullable=True),
        # 后端生成的人话摘要 + 原始请求要素
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("method", sa.String(length=8), nullable=False),
        sa.Column("path", sa.String(length=200), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("affected", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operation_logs")),
    )
    # 单列索引：`index=True` 在模型上声明，名字由命名约定生成
    op.create_index(op.f("ix_operation_logs_user_id"), "operation_logs", ["user_id"], unique=False)
    op.create_index(op.f("ix_operation_logs_ledger_id"), "operation_logs", ["ledger_id"], unique=False)
    op.create_index(op.f("ix_operation_logs_action"), "operation_logs", ["action"], unique=False)
    op.create_index(
        op.f("ix_operation_logs_target_type"), "operation_logs", ["target_type"], unique=False
    )
    op.create_index(op.f("ix_operation_logs_created_at"), "operation_logs", ["created_at"], unique=False)
    # 复合索引：日志页的三条主查询路径（按账本倒序 / 按人倒序 / 追一条记录的历史）
    op.create_index(
        "ix_operation_logs_ledger_created", "operation_logs", ["ledger_id", "created_at"], unique=False
    )
    op.create_index(
        "ix_operation_logs_user_created", "operation_logs", ["user_id", "created_at"], unique=False
    )
    op.create_index(
        "ix_operation_logs_target", "operation_logs", ["target_type", "target_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_operation_logs_target", table_name="operation_logs")
    op.drop_index("ix_operation_logs_user_created", table_name="operation_logs")
    op.drop_index("ix_operation_logs_ledger_created", table_name="operation_logs")
    op.drop_index(op.f("ix_operation_logs_created_at"), table_name="operation_logs")
    op.drop_index(op.f("ix_operation_logs_target_type"), table_name="operation_logs")
    op.drop_index(op.f("ix_operation_logs_action"), table_name="operation_logs")
    op.drop_index(op.f("ix_operation_logs_ledger_id"), table_name="operation_logs")
    op.drop_index(op.f("ix_operation_logs_user_id"), table_name="operation_logs")
    op.drop_table("operation_logs")
