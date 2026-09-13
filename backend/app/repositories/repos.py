"""各资源的具体仓储实现。

统一继承 ``BaseRepository``，只在必要时覆写钩子或增加专用查询方法。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Sequence

from sqlalchemy import delete, func, or_, select

from ..db.models import (
    Account,
    AccountGroup,
    Currency,
    FxRate,
    Installment,
    JournalEntry,
    JournalLine,
    Party,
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
        """每个账户的流水条数（含转入）。"""
        rows = self.session.execute(
            select(Transaction.account_id, func.count())
            .where(Transaction.account_id.is_not(None))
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
        """标签被引用的次数（交易 + 对象 + 分期）。"""
        counts: dict[str, int] = {}

        def _accumulate(table, key_col: str) -> None:
            tag_col = table.c.tag_id
            rows = self.session.execute(
                select(tag_col, func.count()).group_by(tag_col)
            ).all()
            for tag_id, cnt in rows:
                counts[tag_id] = counts.get(tag_id, 0) + int(cnt)

        _accumulate(transaction_tags, "transaction_id")
        _accumulate(party_tags, "party_id")
        _accumulate(installment_tags, "installment_id")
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
            .where(Transaction.party_id.is_not(None))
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

    def by_installment(self, installment_id: str) -> list[Transaction]:
        return self.list(
            filters=[Transaction.installment_id == installment_id],
            order_by=[Transaction.date.asc()],
        )

    def next_period_index(self, installment_id: str) -> int:
        rows = self.session.execute(
            select(func.max(Transaction.period_index)).where(
                Transaction.installment_id == installment_id
            )
        ).scalar()
        return int(rows or 0)

    def date_bounds(self) -> tuple[dt.date | None, dt.date | None]:
        row = self.session.execute(
            select(func.min(Transaction.date), func.max(Transaction.date))
        ).one()
        return row[0], row[1]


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
    "FxRateRepository",
]
