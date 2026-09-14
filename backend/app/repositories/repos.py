"""各资源的具体仓储实现。

统一继承 ``BaseRepository``，只在必要时覆写钩子或增加专用查询方法。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Sequence

from sqlalchemy import delete, func, or_, select, update

from ..db.models import (
    Account,
    AccountGroup,
    Currency,
    FxRate,
    Installment,
    JournalEntry,
    JournalLine,
    Party,
    PeriodClosing,
    Reconciliation,
    Setting,
    Tag,
    Transaction,
    installment_tags,
    party_tags,
    transaction_tags,
)
from .base import BaseRepository, NotFound, RepositoryError


# ------------------------------------------------------------------
# 标签同步：交易 / 交易对象 / 分期计划共用
# ------------------------------------------------------------------
class TaggedRepository(BaseRepository):
    """支持 ``tag_ids`` 字段的仓储，写入关联表。"""

    def __init__(self, session, database=None) -> None:
        super().__init__(session, database)
        self._pending_tag_ids: list[str] | None = None

    def before_create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._extract_tags(data)

    def before_update(self, obj, data: dict[str, Any]) -> dict[str, Any]:
        return self._extract_tags(data)

    def after_write(self, obj) -> None:
        if self._pending_tag_ids is not None:
            obj.tags = self._resolve_tags(self._pending_tag_ids)
            self.session.flush()
            self._pending_tag_ids = None

    # ---------- 内部 ----------
    def _extract_tags(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        if "tag_ids" in payload:
            self._pending_tag_ids = list(payload.pop("tag_ids") or [])
        return payload

    def _resolve_tags(self, tag_ids: Sequence[str]) -> list[Tag]:
        if not tag_ids:
            return []
        rows = self.session.execute(
            select(Tag).where(Tag.id.in_(list(dict.fromkeys(tag_ids))))
        ).scalars().all()
        return list(rows)


# ------------------------------------------------------------------
# 设置
# ------------------------------------------------------------------
class SettingRepository(BaseRepository):
    model = Setting
    pk_field = "id"

    def get_singleton(self) -> Setting:
        """读取全局设置，不存在则建默认行。"""
        obj = self.session.get(Setting, 1)
        if obj is None:
            obj = Setting(**Setting.defaults())
            self.session.add(obj)
            self.session.flush()
        return obj

    def to_dict(self) -> dict:
        s = self.get_singleton()
        return {
            "baseCurrency": s.base_currency,
            "theme": s.theme,
            "accent": s.accent,
            "wallpaper": {
                "id": s.wallpaper_id,
                "custom": s.wallpaper_custom,
                "opacity": s.wallpaper_opacity,
                "blur": s.wallpaper_blur,
            },
        }


# ------------------------------------------------------------------
# 币种
# ------------------------------------------------------------------
class CurrencyRepository(BaseRepository):
    model = Currency
    pk_field = "code"
    default_order = "code"

    def codes_in_use(self) -> set[str]:
        """被账户或流水引用的币种代码。"""
        used: set[str] = set()
        for model, col in ((Account, Account.currency), (Transaction, Transaction.currency)):
            used.update(
                c for c in self.session.execute(select(col).distinct()).scalars().all() if c
            )
        return used

    def ensure(self, code: str) -> Currency:
        obj = self.get(code)
        if obj is None:
            obj = self.create({"code": code, "name": code, "symbol": code, "rate_micro": 1_000_000})
        return obj


# ------------------------------------------------------------------
# 分组
# ------------------------------------------------------------------
class AccountGroupRepository(BaseRepository):
    model = AccountGroup
    default_order = "sort"

    def reorder(self, group_id: str, sort: int) -> AccountGroup:
        group = self.get_or_404(group_id, "账户分组")
        group.sort = sort
        self.session.flush()
        return group


# ------------------------------------------------------------------
# 账户
# ------------------------------------------------------------------
class AccountRepository(BaseRepository):
    model = Account
    default_order = "name"

    def find_by_name(self, name: str) -> Account | None:
        return self.find_one(name=name)

    def physical(self) -> list[Account]:
        """仅用户可见的实体账户（排除系统科目）。"""
        return self.list(filters=[Account.is_system.is_(False)])

    def system(self) -> list[Account]:
        """系统科目（收入 / 费用 / 汇兑损益 / 期初权益）。"""
        return self.list(filters=[Account.is_system.is_(True)])

    def usage_counts(self) -> dict[str, int]:
        """每个账户的流水条数（含转入）；已进回收站的流水不计入。"""
        rows = self.session.execute(
            select(Transaction.account_id, func.count())
            .where(
                Transaction.account_id.is_not(None),
                # 手写 SQL 不吃 BaseRepository.scope() 钩子，软删除条件必须自己补
                Transaction.deleted_at.is_(None),
            )
            .group_by(Transaction.account_id)
        ).all()
        return {acc_id: int(cnt) for acc_id, cnt in rows if acc_id}

    def unassign_group(self, group_id: str) -> int:
        accounts = self.list(filters=[Account.group_id == group_id])
        for acc in accounts:
            acc.group_id = None
        self.session.flush()
        return len(accounts)


# ------------------------------------------------------------------
# 标签
# ------------------------------------------------------------------
class TagRepository(BaseRepository):
    model = Tag
    default_order = "name"

    def usage_counts(self) -> dict[str, int]:
        """标签被引用的次数（交易 + 对象 + 分期）。回收站里的交易不计。"""
        counts: dict[str, int] = {}

        def _accumulate(table, join_table=None) -> None:
            tag_col = table.c.tag_id
            stmt = select(tag_col, func.count()).select_from(table)
            if join_table is not None:
                # 软删除的交易不该继续算作「标签被引用」
                stmt = stmt.join(
                    join_table, join_table.id == table.c.transaction_id
                ).where(join_table.deleted_at.is_(None))
            rows = self.session.execute(stmt.group_by(tag_col)).all()
            for tag_id, cnt in rows:
                counts[tag_id] = counts.get(tag_id, 0) + int(cnt)

        _accumulate(transaction_tags, Transaction)
        _accumulate(party_tags)
        _accumulate(installment_tags)
        return counts

    def name_exists(self, name: str, exclude_id: str | None = None) -> bool:
        filters = [Tag.name == name]
        if exclude_id:
            filters.append(Tag.id != exclude_id)
        return self.count(filters=filters) > 0


# ------------------------------------------------------------------
# 交易对象
# ------------------------------------------------------------------
class PartyRepository(TaggedRepository):
    model = Party
    default_order = "name"

    def usage_counts(self) -> dict[str, int]:
        rows = self.session.execute(
            select(Transaction.party_id, func.count())
            .where(
                Transaction.party_id.is_not(None),
                Transaction.deleted_at.is_(None),
            )
            .group_by(Transaction.party_id)
        ).all()
        return {pid: int(cnt) for pid, cnt in rows if pid}


# ------------------------------------------------------------------
# 交易流水
# ------------------------------------------------------------------
class TransactionRepository(TaggedRepository):
    model = Transaction
    default_order = "date"
    default_order_desc = True

    # ------------------------------------------------------------------
    # 软删除作用域
    # ------------------------------------------------------------------
    def scope(self, *, include_deleted: bool = False) -> list[Any]:
        """默认只返回未删除的流水。

        所有 `list()` / `count()` 都会自动带上这个条件，因此余额、统计、
        复式分录、汇兑损益、净资产等上层读取点**无需各自改一遍** ——
        这是软删除能安全落地的前提：漏改一处就会把回收站里的流水算进账。
        """
        return [] if include_deleted else [Transaction.deleted_at.is_(None)]

    def live_filters(self) -> list[Any]:
        """显式版的「未删除」条件，供裸 SQL 查询复用。"""
        return [Transaction.deleted_at.is_(None)]

    def build_filters(
        self,
        *,
        type: str | None = None,
        account_id: str | None = None,
        party_id: str | None = None,
        currency: str | None = None,
        category: str | None = None,
        keyword: str | None = None,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        tag_ids: Sequence[str] | None = None,
    ) -> list[Any]:
        filters: list[Any] = []
        if type:
            filters.append(Transaction.type == type)
        if account_id:
            filters.append(
                or_(
                    Transaction.account_id == account_id,
                    Transaction.to_account_id == account_id,
                )
            )
        if party_id:
            filters.append(Transaction.party_id == party_id)
        if currency:
            filters.append(Transaction.currency == currency)
        if category:
            filters.append(Transaction.category == category)
        if keyword:
            like = f"%{keyword.strip().lower()}%"
            account_ids = select(Account.id).where(func.lower(Account.name).like(like))
            party_ids = select(Party.id).where(func.lower(Party.name).like(like))
            tag_tx_ids = (
                select(transaction_tags.c.transaction_id)
                .join(Tag, Tag.id == transaction_tags.c.tag_id)
                .where(func.lower(Tag.name).like(like))
            )
            filters.append(
                or_(
                    func.lower(Transaction.note).like(like),
                    func.lower(Transaction.category).like(like),
                    Transaction.party_id.in_(party_ids),
                    Transaction.account_id.in_(account_ids),
                    Transaction.to_account_id.in_(account_ids),
                    Transaction.id.in_(tag_tx_ids),
                )
            )
        if date_from:
            filters.append(Transaction.date >= date_from)
        if date_to:
            filters.append(Transaction.date <= date_to)
        if tag_ids:
            sub = (
                select(transaction_tags.c.transaction_id)
                .where(transaction_tags.c.tag_id.in_(list(tag_ids)))
                .distinct()
            )
            filters.append(Transaction.id.in_(sub))
        return filters

    def query(
        self,
        *,
        filters: Sequence[Any],
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[Transaction]:
        order = [Transaction.date.desc(), Transaction.id.desc()]
        return self.list(filters=filters, order_by=order, limit=limit, offset=offset)

    def by_account(self, account_id: str, up_to: dt.date | None = None) -> list[Transaction]:
        idx = Transaction
        filters = [or_(idx.account_id == account_id, idx.to_account_id == account_id)]
        if up_to:
            filters.append(idx.date <= up_to)
        return self.list(filters=filters, order_by=[idx.date.asc(), idx.id.asc()])

    def by_ids(self, ids: Sequence[str],
               *, include_deleted: bool = False) -> list[Transaction]:
        """按 id 批量取流水（一次查询，供批量操作的期间校验 / 批量恢复复用）。

        ``include_deleted`` 必须显式打开才能拿到回收站里的行 —— 默认的
        ``scope()`` 会把它们藏起来，而「恢复」恰恰要找这些行。
        """
        clean = [i for i in dict.fromkeys(ids or []) if i]
        if not clean:
            return []
        return self.list(
            filters=[Transaction.id.in_(clean)],
            include_deleted=include_deleted,
        )

    def by_installment(self, installment_id: str,
                       *, include_deleted: bool = False) -> list[Transaction]:
        return self.list(
            filters=[Transaction.installment_id == installment_id],
            order_by=[Transaction.date.asc()],
            include_deleted=include_deleted,
        )

    def next_period_index(self, installment_id: str) -> int:
        rows = self.session.execute(
            select(func.max(Transaction.period_index)).where(
                Transaction.installment_id == installment_id,
                *self.live_filters(),
            )
        ).scalar()
        return int(rows or 0)

    def date_bounds(self) -> tuple[dt.date | None, dt.date | None]:
        row = self.session.execute(
            select(func.min(Transaction.date), func.max(Transaction.date)).where(
                *self.live_filters()
            )
        ).one()
        return row[0], row[1]

    # ------------------------------------------------------------------
    # 回收站：软删除 / 恢复 / 彻底删除
    # ------------------------------------------------------------------
    def soft_delete(self, ids: Sequence[str], at: dt.datetime | None = None) -> int:
        """把流水移入回收站（置 ``deleted_at``）。已在回收站的不重复处理。"""
        ids = list(dict.fromkeys(i for i in ids if i))
        if not ids:
            return 0
        at = at or dt.datetime.now()
        result = self.session.execute(
            update(Transaction)
            .where(Transaction.id.in_(ids), Transaction.deleted_at.is_(None))
            .values(deleted_at=at, updated_at=at)
            .execution_options(synchronize_session=False)
        )
        # 批量 UPDATE 绕过了 ORM，内存里的对象仍是旧值 —— 必须失效，
        # 否则同一请求内后续读到的是过期属性（静默错值）。
        self.session.expire_all()
        self.session.flush()
        return int(result.rowcount or 0)

    def restore(self, ids: Sequence[str]) -> int:
        """从回收站恢复流水。"""
        ids = list(dict.fromkeys(i for i in ids if i))
        if not ids:
            return 0
        result = self.session.execute(
            update(Transaction)
            .where(Transaction.id.in_(ids), Transaction.deleted_at.is_not(None))
            .values(deleted_at=None, updated_at=dt.datetime.now())
            .execution_options(synchronize_session=False)
        )
        self.session.expire_all()
        self.session.flush()
        return int(result.rowcount or 0)

    def purge(self, ids: Sequence[str]) -> int:
        """彻底删除（不可恢复）。只允许删回收站里的行，避免误删正常流水。"""
        ids = list(dict.fromkeys(i for i in ids if i))
        if not ids:
            return 0
        target = select(Transaction.id).where(
            Transaction.id.in_(ids), Transaction.deleted_at.is_not(None)
        )
        # 关联表没有数据库级联保证，显式清理，保证两种数据库行为一致
        self.session.execute(
            delete(transaction_tags).where(
                transaction_tags.c.transaction_id.in_(target)
            )
        )
        return self.delete_where(Transaction.id.in_(target))

    def purge_trash(self) -> int:
        """清空回收站。"""
        target = select(Transaction.id).where(Transaction.deleted_at.is_not(None))
        self.session.execute(
            delete(transaction_tags).where(
                transaction_tags.c.transaction_id.in_(target)
            )
        )
        return self.delete_where(Transaction.deleted_at.is_not(None))

    def trashed(
        self,
        *,
        keyword: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[Transaction]:
        """回收站列表：只含已软删除的流水，按删除时间倒序。"""
        return self.list(
            filters=[
                Transaction.deleted_at.is_not(None),
                *self.build_filters(keyword=keyword),
            ],
            order_by=[Transaction.deleted_at.desc(), Transaction.id.desc()],
            limit=limit,
            offset=offset,
            include_deleted=True,
        )

    def trashed_count(self, *, keyword: str | None = None) -> int:
        return self.count(
            filters=[
                Transaction.deleted_at.is_not(None),
                *self.build_filters(keyword=keyword),
            ],
            include_deleted=True,
        )


# ------------------------------------------------------------------
# 对账
# ------------------------------------------------------------------
class ReconciliationRepository(BaseRepository):
    model = Reconciliation
    default_order = "date"
    default_order_desc = True


# ------------------------------------------------------------------
# 分期计划
# ------------------------------------------------------------------
class InstallmentRepository(TaggedRepository):
    model = Installment
    default_order = "start_date"
    default_order_desc = True

    def active(self) -> list[Installment]:
        return self.list(filters=[Installment.status == "active"])

    def paid_amount_minor(self, installment_id: str) -> int:
        total = self.session.execute(
            select(func.coalesce(func.sum(Transaction.amount_minor), 0)).where(
                Transaction.installment_id == installment_id,
                Transaction.type == "expense",
                Transaction.deleted_at.is_(None),
            )
        ).scalar()
        return int(total or 0)


# ------------------------------------------------------------------
# 会计分录（复式记账）
# ------------------------------------------------------------------
class JournalRepository(BaseRepository):
    model = JournalEntry
    default_order = "date"
    default_order_desc = False

    def clear_lines(self) -> None:
        """清空全部分录行与凭证头（重建分录前调用）。"""
        self.session.execute(delete(JournalLine))
        self.session.execute(delete(JournalEntry))
        self.session.flush()

    def by_source(self, source_id: str) -> list[JournalEntry]:
        return self.list(
            filters=[JournalEntry.source_id == source_id],
            order_by=[JournalEntry.date.asc()],
        )

    def delete_by_source(self, source_id: str) -> int:
        """删除某业务单据对应的全部凭证（删除交易时级联清理汇兑损益）。"""
        entries = self.session.execute(
            select(JournalEntry.id).where(JournalEntry.source_id == source_id)
        ).scalars().all()
        for entry_id in entries:
            self.session.execute(
                delete(JournalLine).where(JournalLine.entry_id == entry_id)
            )
        result = self.session.execute(
            delete(JournalEntry).where(JournalEntry.source_id == source_id)
        )
        return int(result.rowcount or 0)

    def lines_by_account(
        self,
        account_id: str,
        *,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        exclude_source_type: str | None = None,
    ) -> list[tuple[dt.date, str | None, int]]:
        """按科目读取分录行：``(凭证日期, 来源单据 id, 本位币金额)``。

        ``base_amount_minor`` 带符号（借正贷负）。这是项目里「读分录」的第一个入口：
        汇兑损益、将来的试算平衡 / 损益表都从这里取数。

        :param exclude_source_type: 排除某类来源的凭证。**按科目区间取数时必须**
            排除 ``closing``（月末结转损益）—— 那类凭证的作用是把损益科目对冲成 0，
            混进来会把结转当成本期损益（汇兑损益就会在结账后突然变成 0）。
        """
        stmt = (
            select(JournalEntry.date, JournalEntry.source_id, JournalLine.base_amount_minor)
            .join(JournalLine, JournalLine.entry_id == JournalEntry.id)
            .where(JournalLine.account_id == account_id)
        )
        if date_from is not None:
            stmt = stmt.where(JournalEntry.date >= date_from)
        if date_to is not None:
            stmt = stmt.where(JournalEntry.date <= date_to)
        if exclude_source_type is not None:
            stmt = stmt.where(JournalEntry.source_type != exclude_source_type)
        stmt = stmt.order_by(JournalEntry.date.asc(), JournalEntry.source_id.asc())
        return [tuple(row) for row in self.session.execute(stmt)]

    def lines_with_account(
        self,
        *,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
    ) -> list[tuple[str, int]]:
        """全部分录行的 ``(科目 id, 本位币金额)``，金额带符号（借正贷负）。

        供试算平衡与「由分录反推科目余额」使用 —— 与 :meth:`lines_by_account`
        的区别是它一次取全部科目，避免按科目 N+1 查询。
        """
        stmt = select(JournalLine.account_id, JournalLine.base_amount_minor)
        if date_from is not None or date_to is not None:
            stmt = stmt.join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            if date_from is not None:
                stmt = stmt.where(JournalEntry.date >= date_from)
            if date_to is not None:
                stmt = stmt.where(JournalEntry.date <= date_to)
        return [tuple(row) for row in self.session.execute(stmt)]

    def entries_with_lines(
        self,
        *,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        limit: int | None = None,
    ) -> list[tuple[tuple, list[tuple]]]:
        """凭证（含分录行），按日期**倒序**；``[(entry_row, [line_row, ...]), ...]``。

        ``entry_row`` = ``(id, date, source_type, source_id, description)``；
        ``line_row``  = ``(account_id, direction, currency, amount_minor,
        base_amount_minor, rate_micro, category)``。
        先取凭证 id 再取行，避免 join + limit 把同一张凭证截断。
        """
        stmt = select(
            JournalEntry.id,
            JournalEntry.date,
            JournalEntry.source_type,
            JournalEntry.source_id,
            JournalEntry.description,
        )
        if date_from is not None:
            stmt = stmt.where(JournalEntry.date >= date_from)
        if date_to is not None:
            stmt = stmt.where(JournalEntry.date <= date_to)
        stmt = stmt.order_by(JournalEntry.date.desc(), JournalEntry.id.desc())
        if limit:
            stmt = stmt.limit(limit)

        heads = [tuple(row) for row in self.session.execute(stmt)]
        if not heads:
            return []

        ids = [head[0] for head in heads]
        line_stmt = (
            select(
                JournalLine.entry_id,
                JournalLine.account_id,
                JournalLine.direction,
                JournalLine.currency,
                JournalLine.amount_minor,
                JournalLine.base_amount_minor,
                JournalLine.rate_micro,
                JournalLine.category,
            )
            .where(JournalLine.entry_id.in_(ids))
            .order_by(JournalLine.entry_id.asc(), JournalLine.id.asc())
        )
        grouped: dict[str, list[tuple]] = {}
        for row in self.session.execute(line_stmt):
            grouped.setdefault(row[0], []).append(tuple(row[1:]))
        return [(head, grouped.get(head[0], [])) for head in heads]


# ------------------------------------------------------------------
# 月末结账（期间封存）
# ------------------------------------------------------------------
class PeriodClosingRepository(BaseRepository):
    model = PeriodClosing
    #: 主键就是期间字符串（``YYYY-MM``），天然按时间排序
    pk_field = "period"
    default_order = "period"

    def periods(self) -> list[str]:
        """已结账期间的升序列表。"""
        return [row.period for row in self.list()]

    def is_closed(self, period: str) -> bool:
        return self.get(period) is not None

    def by_period(self, period: str) -> PeriodClosing | None:
        return self.get(period)


# ------------------------------------------------------------------
# 每日汇率中间价
# ------------------------------------------------------------------
class FxRateRepository(BaseRepository):
    model = FxRate
    default_order = "date"
    default_order_desc = True

    def for_currency(self, currency: str, *, before: dt.date | None = None) -> list[FxRate]:
        filters = [FxRate.currency == currency]
        if before:
            filters.append(FxRate.date <= before)
        return self.list(filters=filters)

    def latest(self, currency: str, *, before: dt.date | None = None) -> FxRate | None:
        rows = self.for_currency(currency, before=before)
        return rows[0] if rows else None

    def upsert_rate(self, currency: str, date: dt.date, rate_micro: int) -> FxRate:
        existing = self.find_one(currency=currency, date=date)
        if existing is not None:
            existing.rate_micro = rate_micro
            self.session.flush()
            return existing
        return self.create({"currency": currency, "date": date, "rate_micro": rate_micro})


# ------------------------------------------------------------------
# 仓储集合：一次装配，随会话注入
# ------------------------------------------------------------------
class Repositories:
    """把全部仓储打包，方便按依赖注入传递。"""

    def __init__(self, session, database=None) -> None:
        self.session = session
        self.settings = SettingRepository(session, database)
        self.currencies = CurrencyRepository(session, database)
        self.groups = AccountGroupRepository(session, database)
        self.accounts = AccountRepository(session, database)
        self.tags = TagRepository(session, database)
        self.parties = PartyRepository(session, database)
        self.transactions = TransactionRepository(session, database)
        self.reconciliations = ReconciliationRepository(session, database)
        self.installments = InstallmentRepository(session, database)
        self.journal = JournalRepository(session, database)
        self.closings = PeriodClosingRepository(session, database)
        self.fx_rates = FxRateRepository(session, database)

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()


__all__ = [
    "BaseRepository",
    "NotFound",
    "RepositoryError",
    "Repositories",
    "SettingRepository",
    "CurrencyRepository",
    "AccountGroupRepository",
    "AccountRepository",
    "TagRepository",
    "PartyRepository",
    "TransactionRepository",
    "ReconciliationRepository",
    "InstallmentRepository",
    "JournalRepository",
    "PeriodClosingRepository",
    "FxRateRepository",
]
