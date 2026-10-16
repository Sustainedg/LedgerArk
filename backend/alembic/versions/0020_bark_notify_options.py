"""Bark 推送：图标 / 多设备 Key / 推送级别 / 端到端加密

在 ``0008`` 打下的 Bark 配置（开关 / 服务地址 / 设备 Key / 分组 / 铃声）之上补齐
Bark 官方的四项能力。字段与 Bark 请求参数**逐字对应**（``icon`` / ``level`` /
``ciphertext`` / ``iv``），以免以后对着 Bark 文档还要再翻译一次。

两处需要解释的取舍：

1. ``notify_bark_key`` **``String(200)`` → ``Text``**：它从「一个设备 Key」变成
   「一行一个、可多设备」。200 字符只够 8 个左右的 Key，而 Bark 公共服务器单次
   最多推 10 台设备 —— 停在 200 的后果不是报错而是**静默截断**（SQLite 不校验
   VARCHAR 长度；PostgreSQL 会直接拒收，两边行为还不一致）。这里用
   ``batch_alter_table`` 重建，SQLite 也能改列型。

2. ``notify_bark_crypto`` 是可空表上的 NOT NULL 列，与 0008 的
   ``notify_bark_enabled`` 同一个坑：必须给 ``server_default`` 兜住存量行
   （false = 默认不加密）。

   注意**填充（padding）刻意不建列**：Bark App 的加密设置里 GCM 只允许
   ``noPadding``、CBC/ECB 只允许 ``pkcs7``，所以它由 ``mode`` 唯一决定。
   多存一个字段只会多一处能和手机对不上的地方。

Revision ID: 0020
Revises: 0019
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: Union[str, Sequence[str], None] = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. 设备 Key：单值 → 多值（一行一个）──
    with op.batch_alter_table("settings") as batch:
        batch.alter_column(
            "notify_bark_key",
            existing_type=sa.String(length=200),
            type_=sa.Text(),
            existing_nullable=True,
        )

    # ── 2. 展示与级别 ──
    op.add_column("settings", sa.Column("notify_bark_icon", sa.String(length=200), nullable=True))
    op.add_column("settings", sa.Column("notify_bark_level", sa.String(length=16), nullable=True))

    # ── 3. 端到端加密 ──
    op.add_column(
        "settings",
        sa.Column("notify_bark_crypto", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
    )
    op.add_column("settings", sa.Column("notify_bark_crypto_key", sa.String(length=64), nullable=True))
    op.add_column("settings", sa.Column("notify_bark_crypto_algo", sa.String(length=16), nullable=True))
    op.add_column("settings", sa.Column("notify_bark_crypto_mode", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("settings") as batch:
        batch.drop_column("notify_bark_crypto_mode")
        batch.drop_column("notify_bark_crypto_algo")
        batch.drop_column("notify_bark_crypto_key")
        batch.drop_column("notify_bark_crypto")
        batch.drop_column("notify_bark_level")
        batch.drop_column("notify_bark_icon")

    # 收窄回单值：超长内容会被截断，所以先把多行压成第一行 ——
    # 直接 alter 会在 PostgreSQL 上直接报错，而 SQLite 会静默截断一半 Key。
    op.execute(
        "UPDATE settings SET notify_bark_key = "
        "substr(trim(notify_bark_key), 1, instr(trim(notify_bark_key) || char(10), char(10)) - 1) "
        "WHERE notify_bark_key IS NOT NULL"
    )
    with op.batch_alter_table("settings") as batch:
        batch.alter_column(
            "notify_bark_key",
            existing_type=sa.Text(),
            type_=sa.String(length=200),
            existing_nullable=True,
        )