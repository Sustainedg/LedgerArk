"""per-user 个人 API Token（2026-10-21）

``users`` 表加三列，承载「可撤销的长期 API 访问凭证」：

* ``api_token_hash``      — SHA-256(token)，String(64)，可空，建索引（鉴权时按
  token 哈希反查用户）。``None`` = 该用户未设置 API Token。
* ``api_token_prefix``    — 明文 token 前 8 位，String(16)，可空。仅用于在 UI
  上识别「这是哪个 token」（展示 ``lat_xxxxxxxx…``），不暴露完整值。
* ``api_token_updated_at`` — 最后一次生成 / 重置时间，可空。

明文形如 ``lat_<32位随机>``，**只在生成 / 重置时返回一次**，后端不保存明文。
鉴权链路在 ``core/deps._user_id_from_request`` 里：JWT 解码失败时，若 token 以
``lat_`` 开头，按 ``sha256(token)`` 查 ``users.api_token_hash`` 命中即认证通过。

与登录用 JWT 的区别：JWT 短期（默认 7 天）、每次登录重发；API Token 长期、
用户主动生成 / 撤销，适合脚本 / 外部集成调用 API。

Revision ID: 0036
Revises: 0035
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: Union[str, Sequence[str], None] = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("api_token_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("api_token_prefix", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("api_token_updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_users_api_token_hash",
        "users",
        ["api_token_hash"],
    )


def downgrade() -> None:
    op.drop_index("ix_users_api_token_hash", table_name="users")
    op.drop_column("users", "api_token_updated_at")
    op.drop_column("users", "api_token_prefix")
    op.drop_column("users", "api_token_hash")