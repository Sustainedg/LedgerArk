# AI生成
"""个人 API Token 接口：生成 / 查询（含明文找回）/ 撤销。

每个用户至多一个个人 API Token，用于脚本 / 外部集成通过
``Authorization: Bearer lat_xxx`` 调用所有已有 API。**鉴权仍只看 SHA-256 哈希**；
另存一份 Fernet 可逆密文（``api_token_encrypted``），使明文可以在状态接口里
**再次查看 / 复制** —— 生成时忘了保存的兜底。密文缺失 / 损坏 / 密钥轮换后解不开时，
接口返回 ``readable=false``（token 为 null）而**不报 500**。

挂在 ``/api/auth/api-token`` 前缀下，复用 ``auth.py`` 的 ``_current_user``
（自解析 JWT，不走 ``Depends(get_current_user)``），因此不触发
``auth_guard_test`` 的白名单约束（``/api/auth`` 已在白名单里）。
"""
from __future__ import annotations

import datetime as dt
import secrets

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..core.deps import get_session
from ..core.security import decrypt_api_token, encrypt_api_token
from ..db.models import User
from .auth import _current_user

router = APIRouter(prefix="/api/auth/api-token", tags=["auth"])

#: 明文 token 的随机部分长度（``lat_`` + 32 位 url-safe 字符）。
_TOKEN_RANDOM_LENGTH = 32
#: 明文 token 前缀，与 ``core.deps._API_TOKEN_PREFIX`` 保持一致。
_TOKEN_PREFIX = "lat_"
#: 存储到 ``api_token_prefix`` 的明文前缀位数（用于 UI 识别）。
_PREFIX_DISPLAY_LENGTH = 8


def _generate_token() -> str:
    """生成一个明文 API Token：``lat_`` + 32 位 url-safe 随机字符。"""
    return f"{_TOKEN_PREFIX}{secrets.token_urlsafe(_TOKEN_RANDOM_LENGTH)}"


@router.get("", summary="查询当前用户的 API Token 状态")
def get_api_token_status(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """返回当前用户是否已设置 API Token，以及前缀、更新时间与**明文**（可解时）。

    ``token`` 为 Fernet 密文解出的明文；**密文缺失 / 损坏 / 密钥轮换后解不开**一律
    返回 ``null``，并由 ``readable`` 表达（= ``hasToken`` 且 ``token`` 非 null）。
    解密失败**绝不上抛 500** —— 那只说明这份密文当前读不出来，不代表请求错了。
    """
    user = _current_user(request, session)
    has_token = user.api_token_hash is not None
    token: str | None = None
    if has_token and user.api_token_encrypted:
        try:
            token = decrypt_api_token(user.api_token_encrypted)
        except InvalidToken:
            token = None
    return {
        "hasToken": has_token,
        "prefix": user.api_token_prefix,
        "updatedAt": user.api_token_updated_at.isoformat()
        if user.api_token_updated_at
        else None,
        "token": token,
        "readable": has_token and token is not None,
    }


@router.post("", summary="生成或重置当前用户的 API Token")
def create_api_token(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """生成（或重置）当前用户的个人 API Token。

    每个用户至多一个 token：再次调用即覆盖旧的（旧 token 立即失效）。
    返回的 ``token`` 是完整明文，同时**另存可逆密文**以便日后在状态接口里再看一次。
    """
    user = _current_user(request, session)
    plaintext = _generate_token()
    from ..core.deps import _hash_api_token

    user.api_token_hash = _hash_api_token(plaintext)
    user.api_token_prefix = plaintext[:_PREFIX_DISPLAY_LENGTH]
    user.api_token_updated_at = dt.datetime.now(dt.timezone.utc)
    user.api_token_encrypted = encrypt_api_token(plaintext)
    session.flush()
    return {
        "token": plaintext,
        "prefix": user.api_token_prefix,
        "updatedAt": user.api_token_updated_at.isoformat(),
    }


@router.delete("", summary="撤销当前用户的 API Token")
def revoke_api_token(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    """撤销当前用户的 API Token（清空哈希 / 前缀 / 更新时间 / 密文）。

    撤销后，使用旧 token 的请求将返回 401，状态接口的 ``token`` 也随之为 null。
    未设置 token 时调用也成功（幂等）。
    """
    user = _current_user(request, session)
    user.api_token_hash = None
    user.api_token_prefix = None
    user.api_token_updated_at = None
    user.api_token_encrypted = None
    session.flush()
    return {"revoked": True}
