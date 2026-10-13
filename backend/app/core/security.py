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
#: **首选 ``pbkdf2_sha256``** —— 它是 passlib 内置的纯 Python 实现（走
#: ``hashlib.pbkdf2_hmac``），不依赖任何外部后端，也就没有「装了个新版本后端
#: 把哈希打挂」这条路径。口令长度上限问题同时消失（PBKDF2 没有 72 字节截断）。
#:
#: ``bcrypt`` 列在 schemes 里且**排在后面**（``deprecated="auto"`` 把非首选方案
#: 标成待迁移），作用只有一个：**校验历史哈希**。老库里 ``$2b$`` 开头的口令
#: 依旧能登录，登录后 passlib 会在下次设置口令时自动升到 pbkdf2。
#:
#: ⚠️ 这里曾写过一条**已被实测推翻**的告警，原文是：「passlib 1.7.4 加载 bcrypt
#:    后端时会跑 ``detect_wrap_bug()``，它故意传 72 字节以上的口令，而 bcrypt ≥ 4.1
#:    不再静默截断、直接抛 ValueError ⇒ ``hash_password()`` 必抛 ⇒ 注册页稳定 500
#:    ⇒ 必须钉 ``bcrypt<4.1``」。**该结论不成立**，保留此记录以免再被写回来：
#:    ① bcrypt 4.2.1 的 ``hashpw()`` 对 72 / 73 / 255 / 256 字节口令**全部正常**
#:       （超长是静默截断，不是抛错）；
#:    ② ``schemes`` 把 pbkdf2_sha256 放在首位，``hash_password()`` 根本不加载
#:       bcrypt 后端，不存在崩溃路径；
#:    ③ 用**真实** ``$2b$`` 哈希走 ``verify()`` 在 bcrypt 4.2.1 下校验**成功**。
#:    真正会出现的只是一条无害告警：``(trapped) error reading bcrypt version:
#:    AttributeError: module 'bcrypt' has no attribute '__about__'`` ——
#:    passlib 1.7.4 读 ``bcrypt.__about__`` 取版本，而 bcrypt 4.x 删了该属性；
#:    passlib 自己 try/except 兜住了，**不影响哈希与校验结果**。
#:    ⇒ 因此 ``requirements.txt`` **不钉** bcrypt 上限（钉了反而把可用环境挡在门外）。
#:    实测：完全不装 bcrypt 时，``hash_password`` / ``verify_password`` 均正常工作。
#:
#: 保留 bcrypt 在列表里的代价仅是那条告警日志；换来的是老库口令平滑升级。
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
