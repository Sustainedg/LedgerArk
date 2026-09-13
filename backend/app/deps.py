"""FastAPI 依赖注入。"""
from __future__ import annotations

from typing import Iterator

from fastapi import Depends
from sqlalchemy.orm import Session

from .db.engine import db
from .db.models import Setting
from .repositories.repos import Repositories


def get_session() -> Iterator[Session]:
    """请求级数据库会话，出栈时自动提交 / 回滚。"""
    yield from db.dependency()


def get_repos(session: Session = Depends(get_session)) -> Repositories:
    """请求级仓储集合。"""
    return Repositories(session)


def patch_payload(model) -> dict:
    """PATCH 语义：只取客户端**显式提交过**的字段。"""
    return model.model_dump(exclude_unset=True, by_alias=False)
