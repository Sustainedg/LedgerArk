"""ORM 声明基类与公共列定义。"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import DateTime, ForeignKey, MetaData, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

#: 统一命名约定，保证跨数据库生成一致的约束名（Alembic 迁移友好）
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def new_id(prefix: str) -> str:
    """与前端原 ``uid()`` 语义一致的短 ID 生成器。

    形如 ``t_ab12cdxyz``：前缀 + 6 位随机 + 3 位时间戳后缀。
    全库使用字符串主键，避免依赖各数据库自增序列的差异。
    """
    import random
    import string
    import time

    rand = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    stamp = base36(int(time.time() * 1000))[-3:]
    return f"{prefix}{rand}{stamp}"


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def base36(value: int) -> str:
    if value <= 0:
        return "0"
    out = []
    while value:
        value, rem = divmod(value, 36)
        out.append(_B36[rem])
    return "".join(reversed(out))


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)

class TimestampMixin:
    """创建/更新时间戳，由数据库侧默认值与 ORM 事件共同维护。"""

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, default=dt.datetime.now, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=dt.datetime.now,
        onupdate=dt.datetime.now,
        server_default=func.now(),
    )


def StrId(prefix: str = "", length: int = 32):
    """字符串主键列工厂。"""
    return mapped_column(String(length), primary_key=True, default=lambda: new_id(prefix))


class UserLedgerScopeMixin:
    """``user_id`` / ``ledger_id`` 作用域列 —— **24 个模型**共有的两列（2026-10-21 实测）。

    ``ledger_id`` 带 ``ondelete="CASCADE"``：删账本时连带清掉该账本下的数据。
    两列均可空（全局表如 ``Currency`` 不需要它们，不混入此 Mixin 即可）。

    🚨 **``Setting`` 刻意不在此列**（0032 迁移起）：它只需要 ``user_id``，
    那份 ``ledger_id`` 是批量加列的残留、从未被读写，却会让「有 ``ledger_id``
    外键 ⇒ 是账本数据」的级联删除推导把用户设置误当账本数据（删一本账连主题一起删）。
    需要**账本级**设置请用 :class:`LedgerSetting`（它用本 Mixin 是对的）。
    ⚠️ 这个「24 个」是**实测数**，会随表增减而漂 —— 引用时请重新数一遍。
    """

    user_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id"), nullable=True, index=True
    )
    ledger_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("ledgers.id", ondelete="CASCADE"), nullable=True, index=True
    )
