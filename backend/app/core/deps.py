"""FastAPI 依赖注入。

本层只做「请求作用域对象的装配」：会话、仓储集合、PATCH 载荷解析，
不承载任何业务判断。
"""
from __future__ import annotations

import datetime as dt
from typing import Iterator

from fastapi import Depends
from sqlalchemy.orm import Session

from ..db.engine import db
from ..db.models import Setting
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories


def get_session() -> Iterator[Session]:
    """请求级数据库会话，出栈时自动提交 / 回滚。"""
    yield from db.dependency()


def get_repos(session: Session = Depends(get_session)) -> Repositories:
    """请求级仓储集合。"""
    return Repositories(session)


def patch_payload(model) -> dict:
    """PATCH 语义：只取客户端**显式提交过**的字段。"""
    return model.model_dump(exclude_unset=True, by_alias=False)


def parse_date(value: str | None) -> dt.date | None:
    """查询参数里的 ``YYYY-MM-DD`` -> ``date``，路由层唯一的日期解析实现。

    空值返回 ``None``（= 该维度不过滤）。**格式非法一律抛 400**，
    而不是静默当成「不过滤」—— 后者会让用户以为筛选生效了，实际拿到了全量数据。
    """
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise RepositoryError(f"日期格式应为 YYYY-MM-DD，收到：{value}") from exc
