"""per-user API Token 可逆密文列（2026-10-21）

``users`` 表加一列 ``api_token_encrypted``，让个人 API Token 除了 SHA-256 哈希
（鉴权用、不可逆）之外，**再存一份可逆密文**，从而支持生成后「再次查看 / 复制」
明文 —— 解决「生成时没保存、之后再也拿不到」的死角。

* ``api_token_encrypted`` — Fernet(明文 token) 密文，``String(512)``，可空。
  ``None`` = 该用户未设置 API Token（或旧库尚未回填）。

密钥由 ``auth_secret`` 经 SHA-256 派生（见 ``core/security._api_token_fernet``），
**不硬编码、不落本文件**。哈希 ``api_token_hash`` 仍是鉴权唯一依据；本列只服务
展示，密文损坏 / 换密钥后解密失败时接口返回 ``readable=false``，不报 500。

🚨 本列为可空且**不回填**：历史 token 的明文在库里根本不存在（生成时就只留哈希），
无法凭空还原 —— 老用户需重新生成一次才会拥有可读密文。

Revision ID: 0037
Revises: 0036
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: Union[str, Sequence[str], None] = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("api_token_encrypted", sa.String(length=512), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "api_token_encrypted")
