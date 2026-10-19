"""per-ledger 模块开关搬到 ledger_settings（2026-10-19）

**修的 bug**：``settings.module_overrides`` 曾被当作「账本级」存储，但
``settings`` 是**用户级单行表**（``SettingRepository.ledger_scoped = False``，
``get_singleton()`` 返回该用户唯一一行）。于是：

* 在企业账本里关一个模块 ⇒ 写的是**用户共享行** ⇒ 个人账本跟着消失；
* 新建账本写「默认全关」⇒ 演示账本刚打开的全部模块瞬间被关掉；
* 共享账本里每个成员各写各的用户行，各自看到各自的开关 —— 「账本配置」
  实际上谁都没真正配过账本。

**改造**：新表 ``ledger_settings``（每账本恰好一行，``ledger_id`` 唯一索引），
``module_overrides`` JSON 搬到那里；本迁移读取老列回填后将其 DROP。

**回填语义**：把每个用户的 ``settings.module_overrides`` 原样复制到**他拥有的
每一本账本**。选择「复制到全部」而不是「只给默认账本」：迁移前所有账本读的是
同一行、看到的是同一份状态 —— 复制到全部恰好保持现状语义，任何账本的开关
都不会因为升级而变化。共享账本（多成员）取 owner 的那份 —— 迁移前 owner
与成员各看各的、以谁为准都有一半人「变了」，取 owner 是最小意外原则。

Revision ID: 0028
Revises: 0027
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: Union[str, Sequence[str], None] = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1) 新表：每账本一行的账本级设置
    op.create_table(
        "ledger_settings",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "ledger_id", sa.String(32),
            sa.ForeignKey("ledgers.id", ondelete="CASCADE"),
            nullable=False, index=True,
        ),
        # 一本账恰好一行 —— 唯一索引钉死（配合服务层的 get-or-create）
        sa.UniqueConstraint("ledger_id", name="ix_ledger_settings_ledger_unique"),
        sa.Column("module_overrides", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    # 2) 回填：用户的共享 JSON → 他拥有的每本账本各一行
    # 🚨 取的是 ``user_id`` —— settings 的 ``id`` 是自增主键（整数），
    #    拿它去对 ``ledgers.owner_user_id``（``u_`` 字符串）永远匹配不上，
    #    回填会静默空转（迁移测试 §4 抓出来的）。
    # 🚨 同一用户可能有多行 settings 都带 overrides（「47 行垃圾」事故的残留，
    #    实测真库 u_klfl3m9u9 有 2 行）—— 逐行回填会在同一本账本上插两次，
    #    撞 ``UNIQUE(ledger_id)`` 中断迁移；且 SQLite 里 DDL 已提交、失败回不去，
    #    留下「表在、版本号没推进」的半截状态。所以这里**先按 user 聚合**
    #    （取该用户最大 id 那行 —— 定序可复现），每账本只插一行。
    conn = op.get_bind()
    users = conn.execute(sa.text(
        "SELECT user_id, module_overrides FROM settings"
        " WHERE module_overrides IS NOT NULL AND user_id IS NOT NULL"
        " ORDER BY user_id, id"
    )).fetchall()
    latest: dict[str, object] = {}
    for uid, raw in users:
        latest[str(uid)] = raw  # 同用户多行时保留 id 更大的那行（ORDER BY + 覆写）
    if latest:
        ledgers = conn.execute(sa.text(
            "SELECT id, owner_user_id FROM ledgers"
        )).fetchall()
        by_owner: dict[str, list[str]] = {}
        for lid, owner in ledgers:
            by_owner.setdefault(str(owner), []).append(lid)
        import uuid

        for uid, raw in latest.items():
            # JSON 列在 SQLite 里是 TEXT，PG 里是 JSON —— 统一走 text() 读出后
            # 再 dumps 成 JSON 字符串写入，两种方言都吃得下。
            try:
                payload = raw if isinstance(raw, dict) else json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(payload, dict) or not payload:
                continue
            for lid in by_owner.get(uid, ()):
                conn.execute(sa.text(
                    "INSERT INTO ledger_settings (id, user_id, ledger_id, module_overrides,"
                    " created_at, updated_at)"
                    " VALUES (:id, :uid, :lid, :mo, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ), {
                    "id": f"ls_{uuid.uuid4().hex[:26]}",
                    "uid": uid,
                    "lid": lid,
                    "mo": json.dumps(payload),
                })

    # 3) 老列退役：留着它只会让下一个读者再次相信「Setting 是 per-ledger」
    op.drop_column("settings", "module_overrides")


def downgrade() -> None:
    # 逆操作：把每用户**拥有的第一本账本**（按 id 排序求稳）的覆盖还原回
    # settings.module_overrides，再删表。多账本各自不同的开关在降级后有损 ——
    # 用户级单行装不下 N 份，取第一本是明确取舍而非疏漏。
    conn = op.get_bind()
    op.add_column(
        "settings",
        sa.Column("module_overrides", sa.JSON(), nullable=True),
    )
    conn.execute(sa.text(
        "UPDATE settings SET module_overrides = ("
        "  SELECT ls.module_overrides FROM ledger_settings ls"
        "  JOIN ledgers l ON l.id = ls.ledger_id"
        "  WHERE l.owner_user_id = settings.user_id"
        "  ORDER BY ls.ledger_id LIMIT 1)"
        " WHERE EXISTS ("
        "  SELECT 1 FROM ledger_settings ls"
        "  JOIN ledgers l ON l.id = ls.ledger_id"
        "  WHERE l.owner_user_id = settings.user_id)"
    ))
    op.drop_table("ledger_settings")
