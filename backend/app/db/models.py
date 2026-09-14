"""ORM 模型定义。

约定
----
* **主键**：全部使用字符串 ID（由 ``new_id()`` 生成），不依赖各数据库自增序列，
  从而保证 SQLite / PostgreSQL 行为完全一致，也便于导入导出时保留原始 ID。
* **金额**：所有金额字段一律存为 ``BigInteger``，单位为「最小单位」（minor unit，
  即 ×100 后的值，例：89.50 元 -> 8950）。这是为了保证跨数据库的精确性——
  SQLite 没有原生 DECIMAL，直接用浮点会引入误差；整数存储在任何数据库上都精确。
  字段名统一以 ``_minor`` 结尾作为提醒。
* **汇率**：存为 ``BigInteger``，缩放 ``1e6``（字段名以 ``_micro`` 结尾）。
* **标签关联**：使用关联表而非 JSON 数组，保证两种数据库下都能高效筛选。
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, new_id

# ------------------------------------------------------------------
# 关联表
# ------------------------------------------------------------------
transaction_tags = Table(
    "transaction_tags",
    Base.metadata,
    Column(
        "transaction_id",
        String(32),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        String(32),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

party_tags = Table(
    "party_tags",
    Base.metadata,
    Column(
        "party_id",
        String(32),
        ForeignKey("parties.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        String(32),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

installment_tags = Table(
    "installment_tags",
    Base.metadata,
    Column(
        "installment_id",
        String(32),
        ForeignKey("installments.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        String(32),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


# ------------------------------------------------------------------
# 设置（单行表）
# ------------------------------------------------------------------
class Setting(TimestampMixin, Base):
    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    base_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    theme: Mapped[str] = mapped_column(String(8), nullable=False, default="light")
    accent: Mapped[str] = mapped_column(String(16), nullable=False, default="indigo")
    #: 结算汇率来源：mid（中间价），预留后续扩展（如 bank 牌价 / manual）
    settlement_rate_source: Mapped[str] = mapped_column(String(16), nullable=False, default="mid")

    wallpaper_id: Mapped[str] = mapped_column(String(24), nullable=False, default="none")
    wallpaper_custom: Mapped[str | None] = mapped_column(Text, nullable=True)
    wallpaper_opacity: Mapped[float] = mapped_column(Float, nullable=False, default=0.78)
    wallpaper_blur: Mapped[int] = mapped_column(Integer, nullable=False, default=16)

    @classmethod
    def defaults(cls) -> dict:
        return {
            "id": 1,
            "base_currency": "CNY",
            "theme": "light",
            "accent": "indigo",
            "settlement_rate_source": "mid",
            "wallpaper_id": "none",
            "wallpaper_custom": None,
            "wallpaper_opacity": 0.78,
            "wallpaper_blur": 16,
        }


# ------------------------------------------------------------------
# 币种
# ------------------------------------------------------------------
class Currency(Base):
    __tablename__ = "currencies"

    code: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    #: 相对基准币种的汇率，缩放 1e6
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)


# ------------------------------------------------------------------
# 账户分组
# ------------------------------------------------------------------
class AccountGroup(Base):
    __tablename__ = "account_groups"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("g_"))
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    color: Mapped[str] = mapped_column(String(16), nullable=False, default="#4f6ef7")
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    accounts: Mapped[list["Account"]] = relationship(back_populates="group")


# ------------------------------------------------------------------
# 账户
# ------------------------------------------------------------------
class Account(TimestampMixin, Base):
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("a_"))
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False, default="debit")
    #: 复式记账科目性质：asset | liability | equity | income | expense | fx
    nature: Mapped[str] = mapped_column(String(16), nullable=False, default="asset", index=True)
    #: 系统自动科目（收入汇总 / 费用汇总 / 汇兑损益 / 期初权益），不面向用户列表
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    group_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("account_groups.id", ondelete="SET NULL"), nullable=True
    )
    initial_balance_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    icon: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: 账单周期起始日 1-28（28 兜底避免 2 月越界）
    cycle_start_day: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: 账单周期结束日 1-31；小于起始日表示跨月
    cycle_end_day: Mapped[int] = mapped_column(Integer, nullable=False, default=31)

    group: Mapped["AccountGroup | None"] = relationship(back_populates="accounts")


# ------------------------------------------------------------------
# 标签
# ------------------------------------------------------------------
class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("t_"))
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    color: Mapped[str] = mapped_column(String(16), nullable=False, default="#737b95")


# ------------------------------------------------------------------
# 交易对象
# ------------------------------------------------------------------
class Party(Base):
    __tablename__ = "parties"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("p_"))
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="商户")

    tags: Mapped[list[Tag]] = relationship(secondary=party_tags, lazy="selectin")


# ------------------------------------------------------------------
# 交易流水
# ------------------------------------------------------------------
class Transaction(TimestampMixin, Base):
    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("t_"))
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    #: expense | income | transfer | exchange
    type: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    to_account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: 原币金额（最小单位）
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 转入金额（最小单位），换汇 / 跨币种转账时用于记录目标币种金额
    to_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    #: 结算汇率（原币 → 本位币，微单位 ×1e6）
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)
    #: 本位币金额（最小单位），落库时按结算汇率折算
    base_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="other")
    party_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("parties.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    installment_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("installments.id", ondelete="SET NULL"), nullable=True
    )
    period_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 软删除时间戳（NULL = 正常；非 NULL = 已进回收站，所有读取路径都必须过滤掉）
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )
    #: 逐笔核对时间戳（NULL = 未核对）。**纯对账元数据，不参与任何金额计算**：
    #: 它只回答「这一笔已经和银行 / 平台账单逐笔核对过」，因此不需要
    #: ``assert_period_open``，也不会触发分录重建。
    reconciled_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    tags: Mapped[list[Tag]] = relationship(secondary=transaction_tags, lazy="selectin")

    __table_args__ = (
        Index("ix_transactions_account_date", "account_id", "date"),
        Index("ix_transactions_installment", "installment_id"),
    )


# ------------------------------------------------------------------
# 对账记录
# ------------------------------------------------------------------
class Reconciliation(TimestampMixin, Base):
    __tablename__ = "reconciliations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("r_"))
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=True
    )
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    statement_balance_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    system_balance_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    diff_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: balanced | diff | adjusted
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="balanced")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


# ------------------------------------------------------------------
# 分期付款计划
# ------------------------------------------------------------------
class Installment(TimestampMixin, Base):
    __tablename__ = "installments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("inst_"))
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    party_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("parties.id", ondelete="SET NULL"), nullable=True
    )
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    total_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    periods: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    paid_periods: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    #: monthly | biweekly | quarterly
    interval: Mapped[str] = mapped_column(String(12), nullable=False, default="monthly")
    #: 手续费率，缩放 1e6
    fee_rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="other")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: active | done
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")

    tags: Mapped[list[Tag]] = relationship(secondary=installment_tags, lazy="selectin")


# ------------------------------------------------------------------
# 会计分录（复式记账框架）
# ------------------------------------------------------------------
class JournalEntry(TimestampMixin, Base):
    """一笔业务对应的凭证头（借贷平衡的根）。"""

    __tablename__ = "journal_entries"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("j_"))
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    #: 业务单据来源类型：transaction | initial | reconcile
    source_type: Mapped[str] = mapped_column(String(16), nullable=False, default="transaction")
    #: 业务单据 id（如 transactions.id），用于级联删除
    source_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    lines: Mapped[list["JournalLine"]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", lazy="selectin"
    )


class JournalLine(Base):
    """凭证分录行：一行 = 借或贷一个科目，携带原币与折本位币两个金额维度。"""

    __tablename__ = "journal_lines"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("l_"))
    entry_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("journal_entries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: 会计科目
    account_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    #: debit | credit
    direction: Mapped[str] = mapped_column(String(8), nullable=False, default="debit")
    #: 原币（该行的记账币种）
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    #: 原币金额（最小单位，恒为正数，方向由 direction 表达）
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 折本位币金额（最小单位，带符号：借为正、贷为负，凭证内求和应≈0）
    base_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 该行使用的汇率（微单位 ×1e6）
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)
    #: 分类（费用 / 收入明细，透传 transaction.category）
    category: Mapped[str] = mapped_column(String(24), nullable=True)

    entry: Mapped["JournalEntry"] = relationship(back_populates="lines")

    __table_args__ = (Index("ix_journal_lines_entry", "entry_id"),)


# ------------------------------------------------------------------
# 月末结账
# ------------------------------------------------------------------
class PeriodClosing(TimestampMixin, Base):
    """已结账的会计期间（``YYYY-MM``）。

    结账做两件事，缺一不可：

    1. **封存期间**：该期间内的流水不能再新增 / 修改 / 删除 / 恢复
       （守卫在 ``services/closing.assert_period_open``）；
    2. **结转损益**：把收入汇总 / 费用汇总 / 汇兑损益的余额结转到
       ``gl_closing``（结转损益）权益科目。

    第 2 条**不在本表里存金额**：分录是 ``transactions`` 的全量派生物
    （``journaling.rebuild_journal``），结转金额由 ``domain/closing`` 按同一批
    数据重新算出。存一份快照就会变成第二个真相源，反结账 / 改账后必然分叉。
    本行因此只记录「这个期间被结过账」这个事实与备注。
    """

    __tablename__ = "period_closings"

    #: 会计期间，``YYYY-MM``（自然月）。主键即期间，天然去重
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


# ------------------------------------------------------------------
# 每日汇率中间价
# ------------------------------------------------------------------
class FxRate(Base):
    """每日汇率中间价（1 单位外币 = rate 单位本位币，微单位 ×1e6）。

    作为「结算汇率」默认数据源；后续可通过接口批量导入每日中间价。
    """

    __tablename__ = "fx_rates"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("fx_"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    rate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1_000_000)

    __table_args__ = (Index("uq_fx_rates_currency_date", "currency", "date", unique=True),)


ALL_TABLES = [
    Setting,
    Currency,
    AccountGroup,
    Account,
    Tag,
    Party,
    Transaction,
    Reconciliation,
    Installment,
    JournalEntry,
    JournalLine,
    PeriodClosing,
    FxRate,
]
