"""通用仓储基类 —— 全项目统一的数据库操作入口。

上层（service / router）只通过这一套方法与数据库交互，不直接写 SQL、
也不感知底层是 SQLite 还是 PostgreSQL。方言差异由 ``DatabaseBackend`` 兜住。
"""
from __future__ import annotations

from typing import Any, Generic, Iterable, Sequence, TypeVar

from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session

from ..db.engine import db as _global_db

ModelT = TypeVar("ModelT")


class RepositoryError(Exception):
    """仓储层业务异常（会被接口层翻译成 400/404）。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class NotFound(RepositoryError):
    def __init__(self, message: str = "资源不存在") -> None:
        super().__init__(message, 404)


class BaseRepository(Generic[ModelT]):
    """单表 CRUD 的统一实现。

    子类通常只需要声明 ``model``，再按需覆写钩子方法。
    """

    #: 由子类指定
    model: type[ModelT]
    #: 默认排序：(字段名, 是否降序)
    default_order: str | None = None
    default_order_desc: bool = False
    #: 主键字段名
    pk_field: str = "id"

    def __init__(self, session: Session, database=None) -> None:
        self.session = session
        self.db = database or _global_db

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    @property
    def pk_column(self):
        return getattr(self.model, self.pk_field)

    def _base_select(self) -> Select:
        return select(self.model)

    def get(self, pk: Any) -> ModelT | None:
        if pk is None:
            return None
        return self.session.get(self.model, pk)

    def get_or_404(self, pk: Any, label: str | None = None) -> ModelT:
        obj = self.get(pk)
        if obj is None:
            name = label or self.model.__name__
            raise NotFound(f"{name} 不存在（{self.pk_field}={pk}）")
        return obj

    def exists(self, pk: Any) -> bool:
        return self.get(pk) is not None

    def list(
        self,
        *,
        filters: Sequence[Any] | None = None,
        order_by: Iterable[Any] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        include_deleted: bool = False,
    ) -> list[ModelT]:
        stmt = self._base_select()
        for expr in [*self.scope(include_deleted=include_deleted), *(filters or [])]:
            stmt = stmt.where(expr)

        order_exprs = list(order_by or [])
        if not order_exprs and self.default_order:
            col = getattr(self.model, self.default_order)
            order_exprs = [col.desc() if self.default_order_desc else col.asc()]
        if order_exprs:
            stmt = stmt.order_by(*order_exprs)
        if offset:
            stmt = stmt.offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)

        return list(self.session.execute(stmt).scalars().all())

    def count(self, *, filters: Sequence[Any] | None = None,
              include_deleted: bool = False) -> int:
        stmt = select(func.count()).select_from(self.model)
        for expr in [*self.scope(include_deleted=include_deleted), *(filters or [])]:
            stmt = stmt.where(expr)
        return int(self.session.execute(stmt).scalar_one())

    def scope(self, *, include_deleted: bool = False) -> list[Any]:
        """默认作用域条件，自动叠加到每一次 ``list()`` / ``count()`` 上。

        基类无作用域；软删除的子类（``TransactionRepository``）覆写它，
        这样上层所有 ``repos.transactions.list()`` 调用点无需逐个改，
        也不会因为漏改某一处而把「已删除的流水」算进余额 / 统计 / 分录。
        """
        return []

    def find_one(self, **equals: Any) -> ModelT | None:
        filters = [getattr(self.model, k) == v for k, v in equals.items()]
        rows = self.list(filters=filters, limit=1)
        return rows[0] if rows else None

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------
    def create(self, data: dict[str, Any]) -> ModelT:
        obj = self.model(**self.before_create(data))
        self.session.add(obj)
        self.session.flush()
        self.after_write(obj)
        return obj

    def update(self, obj_or_pk: ModelT | Any, data: dict[str, Any]) -> ModelT:
        obj = obj_or_pk if not isinstance(obj_or_pk, (str, int)) else self.get_or_404(obj_or_pk)
        payload = self.before_update(obj, data)
        for key, value in payload.items():
            setattr(obj, key, value)
        self.session.flush()
        self.after_write(obj)
        return obj

    def create_or_update(self, pk: Any, data: dict[str, Any]) -> tuple[ModelT, bool]:
        """按主键决定插入还是更新，返回 (对象, 是否新建)。"""
        existing = self.get(pk)
        if existing is None:
            payload = dict(data)
            payload[self.pk_field] = pk
            return self.create(payload), True
        return self.update(existing, data), False

    def delete(self, obj_or_pk: ModelT | Any) -> bool:
        obj = obj_or_pk if not isinstance(obj_or_pk, (str, int)) else self.get(obj_or_pk)
        if obj is None:
            return False
        self.session.delete(obj)
        self.session.flush()
        return True

    def delete_where(self, *filters: Any) -> int:
        if not filters:
            raise RepositoryError("delete_where 必须提供至少一个条件，避免误删全表")
        result = self.session.execute(delete(self.model).where(*filters))
        return int(result.rowcount or 0)

    def clear(self) -> int:
        """清空整表。"""
        result = self.session.execute(delete(self.model))
        return int(result.rowcount or 0)

    # ------------------------------------------------------------------
    # 批量（走方言层）
    # ------------------------------------------------------------------
    def bulk_upsert(
        self,
        rows: Sequence[dict[str, Any]],
        *,
        index_elements: Iterable[str] | None = None,
        update_columns: Iterable[str] | None = None,
    ) -> int:
        """按主键冲突插入或更新，跨数据库通用。"""
        index_elements = list(index_elements or [self.pk_field])
        return self.db.backend.upsert(
            self.session,
            self.model,
            list(rows),
            index_elements=index_elements,
            update_columns=update_columns,
        )

    def bulk_insert(self, rows: Sequence[dict[str, Any]]) -> int:
        return self.db.backend.simple_insert(self.session, self.model, list(rows))

    # ------------------------------------------------------------------
    # 钩子
    # ------------------------------------------------------------------
    def before_create(self, data: dict[str, Any]) -> dict[str, Any]:
        return data

    def before_update(self, obj: ModelT, data: dict[str, Any]) -> dict[str, Any]:
        return data

    def after_write(self, obj: ModelT) -> None:
        """写入后的副作用（如维护关联表）。"""
