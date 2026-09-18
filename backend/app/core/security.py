# AI生成
"""认证安全工具：密码哈希与 JWT 签发 / 校验。"""
from __future__ import annotations

import datetime as dt
from typing import Any

from jose import JWTError, jwt
from passlib.context import CryptContext

from .config import settings

#: 密码哈希方案。
#:
#: ⚠️ **首选方案是 ``pbkdf2_sha256``，而不是 bcrypt** —— 这不是口味问题，是
#: passlib 的一个已知崩溃点：passlib 1.7.4（2020 年后未再发版）加载 bcrypt 后端时
#: 会跑一个 ``detect_wrap_bug()`` 自检，它故意传一个 **72 字节以上**的口令；
#: 而 bcrypt ≥ 4.1 起不再静默截断，直接抛
#: ``ValueError: password cannot be longer than 72 bytes``。
#: 结果是 **passlib 1.7.4 + bcrypt ≥ 4.1 下 ``hash_password()`` 必抛**：
#: 注册页（也就是首次初始化、创建管理员账户那一步）稳定返回 500。
#: ``requirements.txt`` 里写的是 ``passlib[bcrypt]``，所以全新 venv 装出来的
#: 组合必然踩中 —— 换个新环境就又坏一次。
#:
#: ``pbkdf2_sha256`` 是 passlib 内置的纯 Python 实现（走 ``hashlib.pbkdf2_hmac``），
#: 不依赖任何外部后端，也就不存在「装了个新版本后端把哈希打挂」这条路径。
#: 口令长度上限的问题同时消失（PBKDF2 没有 72 字节截断）。
#:
#: ``bcrypt`` 仍然列在 schemes 里，且 **排在后面**（``deprecated="auto"`` 会把
#: 非首选方案标成待迁移），作用是**校验历史哈希**：老库里 ``$2b$`` 开头的口令
#: 依旧能登录，登录后 passlib 会在下次设置口令时自动升到 pbkdf2。
#: 前提是那个环境里装了 bcrypt<4.1；没有历史哈希时它永远不会被用到。
_pwd = CryptContext(schemes=["pbkdf2_sha256", "bcrypt"], deprecated="auto")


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
