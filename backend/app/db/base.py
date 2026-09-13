"""ORM 声明基类与公共列定义。"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import DateTime, MetaData, String, func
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

    def to_dict(self, *, exclude: set[str] | None = None) -> dict:
        exclude = exclude or set()
        return {
            c.name: getattr(self, c.name)
            for c in self.__table__.columns
            if c.name not in exclude
        }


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
