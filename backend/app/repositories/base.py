# AI生成
"""通用仓储基类 —— 全项目统一的数据库操作入口。

上层（service / router）只通过这一套方法与数据库交互，不直接写 SQL、
也不感知底层是 SQLite 还是 PostgreSQL。方言差异由 ``DatabaseBackend`` 兜住。
"""
from __future__ import annotations

from typing import Any, Generic, Iterable, Sequence, TypeVar

from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session

from ..db.engine import db as _global_db
from ..domain.catalog import ledger_scope_token, user_scope_token

ModelT = TypeVar("ModelT")


class RepositoryError(Exception):
    """仓储层业务异常（会被接口层翻译成 400/404）。

    ``extra`` 是**可选的**结构化补充信息，由接口层的错误处理原样并入响应体
    （见 ``main.py::repository_error_handler``）。它是给「失败也要让前端读到
    结构化原因」这类场景留的口子 —— 例如增量重算校验失败时，出参要带上
    ``recompute.failedAt``（架构 §7）。不传时行为与从前逐字相同。
    """

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        *,
        extra: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.extra = extra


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
    #: 是否按 user_id 隔离。全局表（fx_rates / instrument_kinds）设为 False。
    user_scoped: bool = True
    #: 是否按 ledger_id 隔离。账本数据表为 True（优先于 user_id），
    #: 全局表与用户级表（user_settings）设为 False。
    ledger_scoped: bool = True

    def __init__(self, session: Session, database=None, user_id: str | None = None,
                 ledger_id: str | None = None) -> None:
        self.session = session
        self.db = database or _global_db
        self.user_id = user_id
        self.ledger_id = ledger_id

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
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

        隔离优先级：**ledger_id > user_id**。
        * 账本数据表（``ledger_scoped=True``）在有 ``ledger_id`` 时按账本隔离；
          ``ledger_id`` 为空（未迁移 / 未设默认账本）时**回退到 user_id**，
          保证改造向前兼容。
        * 用户级表（``ledger_scoped=False, user_scoped=True``）按 user_id 隔离。
        * 全局表（两者皆 False）不加过滤。
        软删除的子类（``TransactionRepository``）覆写时须调用 ``super().scope()``。
        """
        conditions: list[Any] = []
        if self.ledger_scoped and self.ledger_id and hasattr(self.model, "ledger_id"):
            conditions.append(self.model.ledger_id == self.ledger_id)
        elif self.user_scoped and self.user_id and hasattr(self.model, "user_id"):
            conditions.append(self.model.user_id == self.user_id)
        return conditions

    @property
    def scope_token(self) -> str | None:
        """播种实体 id 的**作用域 token** —— 账本优先、回退用户。

        播种出来的科目 / 分类 / 标签 / 对象 id 都长成 ``<base>__<token>``
        （见 ``domain.catalog.scoped_id``）。它的优先级必须与 :meth:`scope`
        **逐字一致**（``ledger_id > user_id``）：两处一旦分叉，
        「按 A 账本造出来的 id」就会被「按 B 账本过滤的查询」找不到，
        而症状是「新增成功了但列表里没有」——不报错，最难查。
        """
        if self.ledger_id:
            return ledger_scope_token(self.ledger_id)
        if self.user_id:
            return user_scope_token(self.user_id)
        return None

    def find_one(self, **equals: Any) -> ModelT | None:
        filters = [getattr(self.model, k) == v for k, v in equals.items()]
        rows = self.list(filters=filters, limit=1)
        return rows[0] if rows else None

    def by_ids(self, ids: Iterable[Any], *, include_deleted: bool = False) -> list[ModelT]:
        """按主键批量取（一次查询，去重 + 过滤空值）。

        ``include_deleted`` 必须显式打开才能拿到软删的行 —— 默认的
        ``scope()`` 会把它们藏起来，而「恢复」恰恰要找这些行。
        """
        clean = [i for i in dict.fromkeys(ids or []) if i]
        if not clean:
            return []
        pk_col = getattr(self.model, self.pk_field)
        return self.list(filters=[pk_col.in_(clean)], include_deleted=include_deleted)

    def name_exists(self, name: str, *, extra_filters: Sequence[Any] | None = None,
                    exclude_id: Any = None) -> bool:
        """同名查重（目录类仓储通用：标签 / 类型 / 分类 / 相册）。"""
        filters: list[Any] = [self.model.name == name, *(extra_filters or [])]
        if exclude_id:
            filters.append(getattr(self.model, self.pk_field) != exclude_id)
        return self.count(filters=filters) > 0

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

    def delete(self, obj_or_pk: ModelT | Any) -> bool:
        obj = obj_or_pk if not isinstance(obj_or_pk, (str, int)) else self.get(obj_or_pk)
        if obj is None:
            return False
        self.session.delete(obj)
        self.session.flush()
        return True

    def delete_where(self, *filters: Any, include_deleted: bool = False) -> int:
        """按条件删除，自动叠加作用域条件。

        🚨 ``include_deleted`` **不是可选的小开关**：软删除的子类
        （``TransactionRepository``）覆写的 ``scope()`` 默认会加上
        ``deleted_at IS NULL``。而「彻底删除回收站里的行」的调用方传进来的条件
        恰恰是 ``deleted_at IS NOT NULL`` —— 两者一与就永远为假，``rowcount`` 恒为 0。
        症状不生硬：接口报「这些流水已不在回收站中」，而回收站列表里明明看得见它。
        凡是要删**已软删的行**，必须显式 ``include_deleted=True``。
        """
        if not filters:
            raise RepositoryError("delete_where 必须提供至少一个条件，避免误删全表")
        scope_conditions = self.scope(include_deleted=include_deleted)
        all_conditions = [*scope_conditions, *filters]
        result = self.session.execute(delete(self.model).where(*all_conditions))
        return int(result.rowcount or 0)

    def clear(self) -> int:
        """清空当前作用域内的数据（user_scoped 时只清当前用户的）。"""
        scope_conditions = self.scope()
        stmt = delete(self.model)
        if scope_conditions:
            stmt = stmt.where(*scope_conditions)
        result = self.session.execute(stmt)
        return int(result.rowcount or 0)

    # ------------------------------------------------------------------
    # 钩子
    # ------------------------------------------------------------------
    def before_create(self, data: dict[str, Any]) -> dict[str, Any]:
        if self.ledger_scoped and self.ledger_id and "ledger_id" not in data and hasattr(self.model, "ledger_id"):
            data["ledger_id"] = self.ledger_id
        if self.user_scoped and self.user_id and "user_id" not in data and hasattr(self.model, "user_id"):
            data["user_id"] = self.user_id
        return data

    def before_update(self, obj: ModelT, data: dict[str, Any]) -> dict[str, Any]:
        return data

    def after_write(self, obj: ModelT) -> None:
        """写入后的副作用（如维护关联表）。"""


class SoftDeleteRepository(BaseRepository[ModelT]):
    """软删除仓储基类。

    在 ``scope()`` 里自动加 ``deleted_at IS NULL``，并提供作用域感知的
    ``get()`` —— ``BaseRepository.get()`` 走 ``session.get()``（主键直查），
    **不叠加 ``scope()``**，于是软删除失效 + 越权读取两个问题一起出现。
    ``get_or_404()`` / ``update()`` / ``delete()`` 全都建立在 ``get()`` 上 ——
    覆写这一处，三个下游一起被纠正。
    """

    def scope(self, *, include_deleted: bool = False) -> list[Any]:
        conditions = super().scope(include_deleted=include_deleted)
        if not include_deleted:
            conditions.append(self.model.deleted_at.is_(None))
        return conditions

    def get(self, pk: Any) -> ModelT | None:
        if pk is None:
            return None
        obj = self.session.get(self.model, pk)
        if obj is None or getattr(obj, "deleted_at", None) is not None:
            return None
        if self.ledger_id:
            if getattr(obj, "ledger_id", None) and obj.ledger_id != self.ledger_id:
                return None
        elif self.user_id and getattr(obj, "user_id", None) and obj.user_id != self.user_id:
            return None
        return obj
