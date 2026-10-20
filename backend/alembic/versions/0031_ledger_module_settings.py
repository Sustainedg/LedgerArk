"""模块设置搬到账本级 ledger_settings（2026-10-21）

**修的 bug**：与 0028 同源 —— 20 个**模块设置**列住在用户级单行表 ``settings``
（``SettingRepository.ledger_scoped = False``）上，于是**一个用户的多本账共享
同一份模块配置**：

* 在 A 账本设的投资范围（``investment_group_ids`` 引用的是**本账**的分组 id）
  跑到 B 账本去 —— 那些分组在 B 账本根本不存在，表现为「投资页少了几只票」；
* 报表面板（``reports_panels``）看的是**本账**的数据，却只有一份布局；
* 衣柜照片规格 / 陈列顺序属于**本账**的衣柜；
* 站内信与 Bark 推送开关是本账待办的投递偏好 —— 在 A 账本关掉，B 账本也收不到。

**改造**：``ledger_settings`` 新增 ``module_settings`` JSON 列，把 20 个键
（``investment`` 3 / ``wardrobe`` 3 / ``reports`` 2 / ``todo`` 12）搬进去，
然后 DROP 掉 ``settings`` 上的这 20 列。读取点通过
``services/module_settings.view(repos)`` 取 —— 属性名与旧列**逐字相同**，
所以读取代码一字未改。

**回填语义**（沿用 0028 的口径）：把每个用户 ``settings`` 行上的模块列原样复制到
**他拥有的每一本账本**。迁移前所有账本读的是同一行、看到的是同一份状态 ——
复制到全部恰好保持现状语义，任何账本的配置都不会因为升级而变化。
共享账本（多成员）取 **owner** 的那份：迁移前 owner 与成员各看各的，取谁为准
都有一半人「变了」，取 owner 是最小意外原则。

⚠️ 只搬**非 NULL** 的键：``None`` 在这套语义里是「从未配置」（尤其
``investment_group_ids``：``None`` = 引导态 / ``[]`` = 明确空范围），
把 NULL 也写进 JSON 会让「未配置」与「显式配置为 null」失去区别。

Revision ID: 0031
Revises: 0030
"""
from __future__ import annotations

import json
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: Union[str, Sequence[str], None] = "0030"
branch_labels = None
depends_on = None

#: 搬迁的 20 列 —— **顺序与 ``services/module_settings.MODULE_SETTINGS_OWNERS``
#: 一致**；键名 = 原列名（见该模块的说明）。迁移是历史快照，**刻意不 import
#: 应用层**（应用层会随代码演进，而本文件必须永远能独立跑）。
MOVED_COLUMNS: tuple[str, ...] = (
    # investment
    "return_method", "investment_group_ids", "investment_include_ungrouped",
    # wardrobe
    "wardrobe_photo_size", "wardrobe_photo_matting", "wardrobe_outfit_order",
    # reports
    "reports_name", "reports_panels",
    # todo / Bark
    "todo_notify_in_app",
    "notify_bark_enabled", "notify_bark_server", "notify_bark_key",
    "notify_bark_group", "notify_bark_sound", "notify_bark_icon",
    "notify_bark_level", "notify_bark_crypto", "notify_bark_crypto_key",
    "notify_bark_crypto_algo", "notify_bark_crypto_mode",
)


def _settings_columns(conn) -> set[str]:
    """当前 ``settings`` 表的列名（两种方言都走 SQLAlchemy inspector）。"""
    insp = sa.inspect(conn)
    return {c["name"] for c in insp.get_columns("settings")}


def _ledger_settings_columns(conn) -> set[str]:
    insp = sa.inspect(conn)
    if "ledger_settings" not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns("ledger_settings")}


def upgrade() -> None:
    conn = op.get_bind()

    # 1) ledger_settings 加 module_settings 列（幂等：已存在就跳过）
    if "module_settings" not in _ledger_settings_columns(conn):
        op.add_column(
            "ledger_settings",
            sa.Column("module_settings", sa.JSON(), nullable=True),
        )

    # 2) 回填：settings 行 → 该用户拥有的每一本账本
    cols = _settings_columns(conn)
    present = [c for c in MOVED_COLUMNS if c in cols]
    if not present:
        # 已经迁过（或本就无这些列）：只确保列存在即可，别重复回填
        _drop_moved_columns(conn, cols)
        return

    # 🚨 取 ``user_id`` 而不是 ``id``：settings.id 是自增整数，拿它去对
    #    ``ledgers.owner_user_id``（u_ 字符串）永远匹配不上，回填会静默空转
    #    （0028 迁移测试 §4 抓出来的同款）。同用户多行 settings（47 行垃圾事故
    #    残留）时**先按 user 聚合**，取 id 最大那行 —— 定序可复现，且避免
    #    同一账本插两次撞 UNIQUE(ledger_id)。
    select_cols = ", ".join(["id", "user_id"] + present)
    rows = conn.execute(sa.text(
        f"SELECT {select_cols} FROM settings"
        " WHERE user_id IS NOT NULL ORDER BY user_id, id"
    )).fetchall()

    latest: dict[str, dict] = {}
    for row in rows:
        mapping = dict(zip(["id", "user_id"] + present, row))
        uid = str(mapping.pop("user_id"))
        mapping.pop("id", None)
        # 只保留**非 None** 的键（None = 从未配置，语义上不该落进 JSON）
        payload = {k: v for k, v in mapping.items() if v is not None}
        if payload:
            latest[uid] = payload  # ORDER BY + 覆写 ⇒ 留下 id 最大的那行

    if latest:
        ledgers = conn.execute(sa.text("SELECT id, owner_user_id FROM ledgers")).fetchall()
        by_owner: dict[str, list[str]] = {}
        for lid, owner in ledgers:
            by_owner.setdefault(str(owner), []).append(lid)

        existing = {
            str(r[0]) for r in conn.execute(
                sa.text("SELECT ledger_id FROM ledger_settings")
            ).fetchall()
        }
        for uid, payload in latest.items():
            blob = json.dumps(payload)
            for lid in by_owner.get(uid, ()):
                if lid in existing:
                    # 已有该账本的行：只补 module_settings（别动 module_overrides）
                    conn.execute(sa.text(
                        "UPDATE ledger_settings SET module_settings = :ms,"
                        " updated_at = CURRENT_TIMESTAMP WHERE ledger_id = :lid"
                    ), {"ms": blob, "lid": lid})
                else:
                    conn.execute(sa.text(
                        "INSERT INTO ledger_settings (id, user_id, ledger_id,"
                        " module_overrides, module_settings, created_at, updated_at)"
                        " VALUES (:id, :uid, :lid, NULL, :ms, CURRENT_TIMESTAMP,"
                        " CURRENT_TIMESTAMP)"
                    ), {
                        "id": f"ls_{uuid.uuid4().hex[:26]}",
                        "uid": uid,
                        "lid": lid,
                        "ms": blob,
                    })

    # 3) 老列退役
    _drop_moved_columns(conn, cols)


def _drop_moved_columns(conn, cols: set[str]) -> None:
    """DROP 掉 settings 上的 20 个模块列（batch 模式兼容 SQLite）。"""
    with op.batch_alter_table("settings") as batch:
        for col in MOVED_COLUMNS:
            if col in cols:
                batch.drop_column(col)


def downgrade() -> None:
    """逆操作：把每用户**拥有的第一本账本**的模块设置还原回 settings 的列。

    多账本各自不同的配置在降级后**有损**（用户级单行装不下 N 份），取第一本是
    明确取舍而非疏漏 —— 与 0028 的降级口径一致。
    """
    conn = op.get_bind()

    # 1) 重建 20 列（类型与迁移前一致；NOT NULL 的按原缺省补）
    types: dict[str, sa.types.TypeEngine] = {
        "return_method": sa.String(16), "investment_group_ids": sa.JSON(),
        "investment_include_ungrouped": sa.Boolean(),
        "wardrobe_photo_size": sa.Integer(), "wardrobe_photo_matting": sa.Boolean(),
        "wardrobe_outfit_order": sa.String(64),
        "reports_name": sa.String(64), "reports_panels": sa.JSON(),
        "todo_notify_in_app": sa.Boolean(),
        "notify_bark_enabled": sa.Boolean(), "notify_bark_server": sa.String(200),
        "notify_bark_key": sa.Text(), "notify_bark_group": sa.String(64),
        "notify_bark_sound": sa.String(64), "notify_bark_icon": sa.String(200),
        "notify_bark_level": sa.String(32), "notify_bark_crypto": sa.Boolean(),
        "notify_bark_crypto_key": sa.String(64), "notify_bark_crypto_algo": sa.String(16),
        "notify_bark_crypto_mode": sa.String(16),
    }
    existing = _settings_columns(conn)
    with op.batch_alter_table("settings") as batch:
        for col in MOVED_COLUMNS:
            if col not in existing:
                batch.add_column(sa.Column(col, types[col], nullable=True))

    # 2) 回填：每个用户取他第一本账本的 module_settings（按 ledger_id 定序）
    rows = conn.execute(sa.text(
        "SELECT ls.ledger_id, ls.module_settings, l.owner_user_id"
        " FROM ledger_settings ls JOIN ledgers l ON l.id = ls.ledger_id"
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
        sets = ", ".join(f"{k} = :{k}" for k in payload if k in MOVED_COLUMNS)
        if not sets:
            continue
        conn.execute(
            sa.text(f"UPDATE settings SET {sets} WHERE user_id = :uid"),
            {**{k: v for k, v in payload.items() if k in MOVED_COLUMNS}, "uid": uid},
        )

    # 3) 删掉账本级列
    if "module_settings" in _ledger_settings_columns(conn):
        with op.batch_alter_table("ledger_settings") as batch:
            batch.drop_column("module_settings")