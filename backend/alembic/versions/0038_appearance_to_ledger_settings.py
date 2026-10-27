# AI生成
"""外观 8 键搬到账本级 ledger_settings（2026-10-27）

**修的 bug（用户需求「外观设置只作用于当前账本」）**：主题 / 强调色 / 壁纸×4 /
涨跌色 / 收支色 8 列住在用户级单行表 ``settings`` 上，于是**一个用户的多本账
共享同一套外观** —— 在个人账本选了深色主题，切到企业账本也跟着变。外观与左侧
菜单布局（0034 搬的 nav 3 键）同属「这本账的观感」：企业账本可以沉稳深色，
个人账本保持亮色，切账本时整套跟着切。

**改造**：把 ``settings`` 上这 8 列的值回填到每个用户拥有的账本的
``ledger_settings.module_settings`` JSON（登记在 `appearance` 名下），
然后 DROP 这 8 列。读取走 ``module_settings.view(repos)``（属性名不变）。

**回填语义**（沿用 0031 / 0034 的口径）：把每个用户 ``settings`` 行上的
8 列原样复制到**他拥有的每一本账本**。迁移前所有账本读的是同一行、看到的
是同一份外观 —— 复制到全部恰好保持现状语义，任何账本都不会因升级而变样。

⚠️ 只搬**能区分「显式设过」的键**：
  * `theme / accent / wallpaper_id / wallpaper_opacity / wallpaper_blur /
    gain_color / income_expense_color` 原列 NOT NULL + 带默认值 —— 每行都有值。
    但「值 == 列默认」意味着用户从未动过它，**不搬**（搬了会把「默认」固化成
    「显式配置」，以后改默认值时老账本不跟随）。只搬与默认不同的那些键。
  * `wallpaper_custom` 是 nullable Text —— NULL = 从未上传，**不搬**；
    非 NULL 是用户的自定义壁纸，搬。
  * 这样升级后「从未动过外观」的账本读出来仍是 `None`，由读取点兜底成
    当前默认 —— 与 0031 只搬非 NULL 的理由同源。

Revision ID: 0038
Revises: 0037
"""
from __future__ import annotations

import json
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: Union[str, Sequence[str], None] = "0037"
branch_labels = None
depends_on = None

#: 搬迁的 8 列 —— 顺序与 ``services/module_settings.MODULE_SETTINGS_OWNERS["appearance"]``
#: 一致；键名 = 原列名。迁移是历史快照，**刻意不 import 应用层**。
COLUMNS: tuple[str, ...] = (
    "theme", "accent",
    "wallpaper_id", "wallpaper_custom", "wallpaper_opacity", "wallpaper_blur",
    "gain_color", "income_expense_color",
)

#: 这 7 列在 ``settings`` 上的**列默认值**（NOT NULL 列）。值等于默认 ⇒ 用户
#: 从未动过 ⇒ 不搬（见模块 docstring 的三态语义说明）。`wallpaper_custom`
#: 默认 NULL，走「非 NULL 才搬」，不在这张表里。
COLUMN_DEFAULTS: dict[str, object] = {
    "theme": "auto",
    "accent": "indigo",
    "wallpaper_id": "none",
    "wallpaper_opacity": 0.78,
    "wallpaper_blur": 16,
    "gain_color": "green",
    "income_expense_color": "green",
}


def _settings_columns(conn) -> set[str]:
    return {c["name"] for c in sa.inspect(conn).get_columns("settings")}


def _ledger_settings_columns(conn) -> set[str]:
    insp = sa.inspect(conn)
    if "ledger_settings" not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns("ledger_settings")}


def upgrade() -> None:
    conn = op.get_bind()
    cols = _settings_columns(conn)
    present = [c for c in COLUMNS if c in cols]
    if not present:
        # 已迁过（列都删了）：迁移幂等，直接返回。
        return

    # module_settings 列必须已存在（0031 起）；防御性确保，老于 0031 的库
    # upgrade 到本版本时会先经过 0031。
    if "module_settings" not in _ledger_settings_columns(conn):
        op.add_column("ledger_settings", sa.Column("module_settings", sa.JSON(), nullable=True))

    # 回填：每个用户 settings 行上「显式设过」的外观键 → 他拥有的每本账。
    select_cols = ", ".join(["user_id"] + present)
    rows = conn.execute(sa.text(
        f"SELECT {select_cols} FROM settings WHERE user_id IS NOT NULL"
    )).fetchall()

    for row in rows:
        uid = str(row[0])
        values = {}
        for i, col in enumerate(present):
            val = row[i + 1]
            if col == "wallpaper_custom":
                # nullable：非 NULL（用户传过自定义壁纸）才搬
                if val is not None:
                    values[col] = val
            elif val != COLUMN_DEFAULTS.get(col):
                # NOT NULL 带默认：与默认不同 = 用户显式选过
                values[col] = val
        if not values:
            continue

        ledger_rows = conn.execute(sa.text(
            "SELECT id FROM ledgers WHERE owner_user_id = :uid"
        ), {"uid": uid}).fetchall()
        for (ledger_id,) in ledger_rows:
            existing = conn.execute(sa.text(
                "SELECT module_settings FROM ledger_settings WHERE ledger_id = :lid"
            ), {"lid": ledger_id}).scalar()
            blob = dict(existing) if isinstance(existing, dict) else (
                json.loads(existing) if isinstance(existing, str) and existing else {}
            )
            blob.update(values)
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
                    "INSERT INTO ledger_settings (id, user_id, ledger_id,"
                    " module_overrides, module_settings, created_at, updated_at)"
                    " VALUES (:id, :uid, :lid, NULL, :blob, CURRENT_TIMESTAMP,"
                    " CURRENT_TIMESTAMP)"
                ), {
                    "id": f"ls_{uuid.uuid4().hex[:26]}",
                    "uid": uid,
                    "lid": ledger_id,
                    "blob": json.dumps(blob),
                })

    # DROP 8 列（batch 模式兼容 SQLite）。
    with op.batch_alter_table("settings") as batch:
        for col in present:
            batch.drop_column(col)


def downgrade() -> None:
    """逆操作：把每个用户**第一本账**的外观键还原回 settings 的列。

    多账本各自不同的外观在降级后**有损**（用户级单行装不下 N 份），取第一本是
    明确取舍而非疏漏 —— 与 0031 / 0034 的降级口径一致。
    """
    conn = op.get_bind()

    types: dict[str, sa.types.TypeEngine] = {
        "theme": sa.String(8), "accent": sa.String(16),
        "wallpaper_id": sa.String(24), "wallpaper_custom": sa.Text(),
        "wallpaper_opacity": sa.Float(), "wallpaper_blur": sa.Integer(),
        "gain_color": sa.String(8), "income_expense_color": sa.String(8),
    }
    defaults: dict[str, object] = {
        "theme": "auto", "accent": "indigo", "wallpaper_id": "none",
        "wallpaper_opacity": 0.78, "wallpaper_blur": 16,
        "gain_color": "green", "income_expense_color": "green",
    }
    existing = _settings_columns(conn)
    missing = [c for c in COLUMNS if c not in existing]
    if missing:
        with op.batch_alter_table("settings") as batch:
            for col in missing:
                if col in defaults:
                    batch.add_column(sa.Column(col, types[col],
                                               nullable=False,
                                               server_default=sa.text(repr(defaults[col]))))
                else:  # wallpaper_custom：nullable，无默认
                    batch.add_column(sa.Column(col, types[col], nullable=True))

    # 回填：每个用户取他第一本账（按 ledger_id 定序）的 appearance 键。
    rows = conn.execute(sa.text(
        "SELECT ls.ledger_id, ls.module_settings, l.owner_user_id"
        " FROM ledger_settings ls JOIN ledgers l ON ls.ledger_id = l.id"
        " WHERE ls.module_settings IS NOT NULL"
        " ORDER BY ls.ledger_id"
    )).fetchall()
    first: dict[str, dict] = {}
    for lid, raw, owner in rows:
        uid = str(owner)
        if uid in first:
            continue  # ORDER BY ledger_id ⇒ 第一条就是「第一本」
        try:
            payload = raw if isinstance(raw, dict) else json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict) and payload:
            first[uid] = payload

    for uid, payload in first.items():
        sets, params = [], {"uid": uid}
        for col in COLUMNS:
            if col in payload:
                sets.append(f"{col} = :{col}")
                params[col] = payload[col]
        if not sets:
            continue
        conn.execute(
            sa.text(f"UPDATE settings SET {', '.join(sets)} WHERE user_id = :uid"),
            params,
        )

    # 从各账本的 module_settings 里摘掉 appearance 键（降级后它不再住在那里）。
    for lid, raw, _owner in rows:
        try:
            payload = raw if isinstance(raw, dict) else json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        if any(k in payload for k in COLUMNS):
            cleaned = {k: v for k, v in payload.items() if k not in COLUMNS}
            conn.execute(sa.text(
                "UPDATE ledger_settings SET module_settings = :blob WHERE ledger_id = :lid"
            ), {"blob": json.dumps(cleaned), "lid": lid})