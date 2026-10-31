# AI生成
"""operation_logs 增加 detail（业务详情）列（2026-10-31）

操作日志摘要丰富：``summary`` 从「动作 + 资源 + 目标 id」扩展为
「动作 + 资源 + 目标 id · 业务详情」。业务详情**同时单独存一列**：

* 前端按结构化字段渲染详情行，不再靠拆 ``summary`` 的 ``·`` 分隔符 ——
  账户名可以合法地含 ``·``（币种子账户名如 ``余额宝 · 人民币``），
  按分隔符拆会把名字拆断。
* ``summary`` 仍是完整人话（两处口径都由 ``domain.audit.summarize`` 保证）。

* ``operation_logs.detail`` TEXT NOT NULL DEFAULT ''。
* **回填**：把存量行 ``summary`` 里第一个 `` · `` 之后的段抄进 ``detail``
  （存量行的 summary 由老版 ``summarize`` 拼出，形状恰好是
  ``基础摘要 · detail``；基础摘要里不会出现 `` · ``，因为动作/资源中文名
  都不含该分隔符）。抄不出分隔符的行（无详情）保持空串。

Revision ID: 0041
Revises: 0040
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: Union[str, Sequence[str], None] = "0040"
branch_labels = None
depends_on = None

#: 摘要里基础部分与业务详情的分隔符。与 ``domain.audit.summarize`` 落库时
#: 用的同一字面量 —— 迁移是历史快照，**刻意不 import 应用层**（0039 同款纪律）。
_DETAIL_SEP = " · "


def upgrade() -> None:
    # 1. 加列（默认空串：老行「没有详情」就是空，不需要 NULL 语义）
    with op.batch_alter_table("operation_logs") as batch:
        batch.add_column(
            sa.Column("detail", sa.Text(), nullable=False, server_default=""),
        )

    # 2. 回填存量行：summary = "基础摘要 · detail" ⇒ 把详情段抄进新列。
    #    **逐行用 Python 切**而不是 SQL 的 substr/instr —— 项目双库
    #    （SQLite / PostgreSQL，见 docs/架构/后端架构.md §数据库切换），
    #    ``instr`` 在 PostgreSQL 上不存在，0020 那条是仅 SQLite 验证过的
    #    既有隐患，不沿用。同款先例：0032（逐行 UPDATE，跨方言都吃）。
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT id, summary FROM operation_logs"
    )).fetchall()
    for log_id, summary in rows:
        if summary and _DETAIL_SEP in summary:
            detail = summary.split(_DETAIL_SEP, 1)[1]
            conn.execute(sa.text(
                "UPDATE operation_logs SET detail = :d WHERE id = :i"
            ), {"d": detail, "i": str(log_id)})


def downgrade() -> None:
    with op.batch_alter_table("operation_logs") as batch:
        batch.drop_column("detail")
