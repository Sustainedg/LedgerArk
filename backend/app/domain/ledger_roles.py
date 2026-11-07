# AI生成
"""账本角色判据（唯一出口）。

权限等级只在这里定义一次：router / service / repository 都调用本模块，
禁止再写 ``role in ("owner", "admin")`` 或第二份 rank 表。
系统管理员 ``users.is_admin`` 与账本角色正交，**不**参与这里的判据。
"""
from __future__ import annotations

#: 账本角色等级（从低到高）
ROLE_RANK: dict[str, int] = {"read": 0, "write": 1, "admin": 2, "owner": 3}


def role_at_least(role: str | None, minimum: str) -> bool:
    """角色是否达到 ``minimum``；未知 / 空角色一律不通过。"""
    if role not in ROLE_RANK or minimum not in ROLE_RANK:
        return False
    return ROLE_RANK[role] >= ROLE_RANK[minimum]


def can_manage_closing(role: str | None) -> bool:
    """月末结账 / 反结账只允许账本 owner / admin。"""
    return role_at_least(role, "admin")


__all__ = ["ROLE_RANK", "role_at_least", "can_manage_closing"]
