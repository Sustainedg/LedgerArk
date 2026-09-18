# AI生成
"""认证安全工具：密码哈希与 JWT 签发 / 校验。"""
from __future__ import annotations

import datetime as dt
from typing import Any

from jose import JWTError, jwt
from passlib.context import CryptContext

from .config import settings

_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain: str) -> str:
    return _pwd.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return _pwd.verify(plain, hashed)


def create_access_token(*, subject: str, extra: dict[str, Any] | None = None) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    expire_hours = settings.auth_token_expire_hours
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + dt.timedelta(hours=expire_hours),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.auth_secret, algorithm=settings.auth_algorithm)


def decode_token(token: str) -> dict[str, Any]:
    """解码并校验 JWT；过期或签名不对会抛 ``JWTError``。"""
    return jwt.decode(token, settings.auth_secret, algorithms=[settings.auth_algorithm])


__all__ = ["JWTError", "hash_password", "verify_password", "create_access_token", "decode_token"]
