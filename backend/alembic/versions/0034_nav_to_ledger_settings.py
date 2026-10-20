"""nav_order / nav_hidden / nav_groups 搬到账本级（2026-10-20）

与 0031 同源：左侧菜单的顺序 / 隐藏 / 分组是**账本级**配置 —— 每本账有自己的
菜单布局，切账本时分组与顺序跟着切，不会在 A 账本拖好的菜单跑到 B 账本去。

**改造**：把 ``settings`` 上的 ``nav_order`` / ``nav_hidden`` / ``nav_groups``
三列的值回填到每个用户拥有的账本的 ``ledger_settings.module_settings`` JSON，
然后 DROP 这三列。读取走 ``module_settings.view(repos)``（属性名不变）。

**回填语义**（沿用 0031 的口径）：把每个用户 ``settings`` 行上的三列原样复制到
**他拥有的每一本账本**。迁移前所有账本读的是同一行、看到的是同一份状态 ——
复制到全部恰好保持现状语义。

⚠️ 只搬**非 NULL** 的键：``None`` 在这套语义里是「从未配置」，写进 JSON 会让
「未配置」与「显式配置为 null」失去区别。

Revision ID: 0034
Revises: 0033
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: Union[str, Sequence[str], None] = "0033"
branch_labels = None
depends_on = None

COLUMNS: tuple[str, ...] = ("nav_order", "nav_hidden", "nav_groups")


def _settings_columns(conn) -> set[str]:
    return {c["name"] for c in sa.inspect(conn).get_columns("settings")}


def upgrade() -> None:
    conn = op.get_bind()
    present = [c for c in COLUMNS if c in _settings_columns(conn)]
    if not present:
        return

    # 回填：每个用户 settings 行上的三列 → 他拥有的每本账本的 module_settings JSON。
    rows = conn.execute(sa.text(
        "SELECT user_id, " + ", ".join(present) + " FROM settings"
        " WHERE user_id IS NOT NULL"
    )).fetchall()
    for row in rows:
        uid = row[0]
        values = {}
        for i, col in enumerate(present):
            val = row[i + 1]
            if val is not None:
                values[col] = val if isinstance(val, (list, dict)) else json.loads(val)
        if not values:
            continue
        # 找到该用户拥有的所有账本，把 values 合并进每本账的 module_settings。
        ledger_rows = conn.execute(sa.text(
            "SELECT id FROM ledgers WHERE owner_user_id = :uid"
        ), {"uid": str(uid)}).fetchall()
        for (ledger_id,) in ledger_rows:
            existing = conn.execute(sa.text(
                "SELECT module_settings FROM ledger_settings WHERE ledger_id = :lid"
            ), {"lid": ledger_id}).scalar()
            blob = dict(existing) if isinstance(existing, dict) else (
                json.loads(existing) if isinstance(existing, str) and existing else {}
            )
            blob.update(values)
            # upsert：有行就 UPDATE，没行就 INSERT。
            has_row = conn.execute(sa.text(
                "SELECT 1 FROM ledger_settings WHERE ledger_id = :lid"
            ), {"lid": ledger_id}).first()
            if has_row:
                conn.execute(sa.text(
                    "UPDATE ledger_settings SET module_settings = :blob,"
                    " updated_at = CURRENT_TIMESTAMP WHERE ledger_id = :lid"
                ), {"blob": json.dumps(blob), "lid": ledger_id})
            else:
                conn.execute(sa.text(
                    "INSERT INTO ledger_settings (ledger_id, module_settings, created_at, updated_at)"
                    " VALUES (:lid, :blob, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ), {"lid": ledger_id, "blob": json.dumps(blob)})

    # DROP 三列。
    with op.batch_alter_table("settings") as batch:
        for col in present:
            batch.drop_column(col)


def downgrade() -> None:
    conn = op.get_bind()
    missing = [c for c in COLUMNS if c not in _settings_columns(conn)]
    if not missing:
        return
    with op.batch_alter_table("settings") as batch:
        for col in missing:
            batch.add_column(sa.Column(col, sa.JSON, nullable=True))
    # 逆操作：从每个用户第一本账本的 module_settings 取回三列。
    conn.execute(sa.text(
        "UPDATE settings SET"
        " nav_order = (SELECT json_extract(module_settings, '$.nav_order')"
        "   FROM ledger_settings ls JOIN ledgers l ON ls.ledger_id = l.id"
        "   WHERE l.owner_user_id = settings.user_id ORDER BY l.id LIMIT 1),"
        " nav_hidden = (SELECT json_extract(module_settings, '$.nav_hidden')"
        "   FROM ledger_settings ls JOIN ledgers l ON ls.ledger_id = l.id"
        "   WHERE l.owner_user_id = settings.user_id ORDER BY l.id LIMIT 1),"
        " nav_groups = (SELECT json_extract(module_settings, '$.nav_groups')"
        "   FROM ledger_settings ls JOIN ledgers l ON ls.ledger_id = l.id"
        "   WHERE l.owner_user_id = settings.user_id ORDER BY l.id LIMIT 1)"
    ))