"""请求体校验模型（Pydantic v2）。

约定
----
* 字段名对前端使用 **camelCase**（通过 ``alias_generator`` 自动转换），
  与迁移前的 ``app.js`` 数据结构保持一致，前端几乎无需改动。
* 金额 / 汇率输入用 ``Decimal``（既接受 JSON 数字也接受字符串），
  由服务层统一转成整数最小单位入库，杜绝浮点误差。
* 只用于「入参」；出参由 ``app.services.serializers`` 显式构造字典，
  以保证 JSON 形状精确可控。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

CurrencyCode = Annotated[str, Field(min_length=1, max_length=8)]
HexColor = Annotated[str, Field(pattern=r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")]


def _empty_to_none(value: Any) -> Any:
    """前端未选择的下拉框会传空字符串，统一归一化为 None。"""
    if isinstance(value, str) and not value.strip():
        return None
    return value


#: 可空关联 ID：``''`` / ``null`` 都视为「无」
OptionalId = Annotated[str | None, BeforeValidator(_empty_to_none)]

TxType = Literal["expense", "income", "transfer", "exchange", "buy", "sell"]
#: 标的类别（「统一标的」Phase 1：货币是 kind=currency 的特例）
InstrumentKind = Literal["currency", "stock", "fund", "wealth"]
#: 持仓成本结转方法（须与 ``domain.cost_basis.METHODS`` 的键一致）
CostMethod = Literal["wavg", "fifo"]
Interval = Literal["monthly", "biweekly", "quarterly"]
ReconStatus = Literal["balanced", "diff", "adjusted"]
InstStatus = Literal["active", "done"]
Theme = Literal["light", "dark"]
#: 可切换的数据库驱动。加新库时先扩这里，再补 db/dialects 的后端实现。
DbDriver = Literal["sqlite", "postgresql"]


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )


class PatchModel(CamelModel):
    """部分更新：所有字段可选。"""


# ==================================================================
# 账户
# ==================================================================
class AccountIn(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    type: str = Field(default="debit", max_length=16)
    currency: CurrencyCode = "CNY"
    group_id: OptionalId = None
    #: 科目树的父指针。省略 = 新建根科目；**资金账户建议显式挂在某棵资产 /
    #: 负债子树下**，只有叶子才能记流水（见 Account.nature 的树约定）
    parent_id: OptionalId = None
    sort: int = Field(default=0, ge=0, le=9999)
    meta_data: dict = Field(default_factory=dict)
    initial_balance: Decimal = Decimal("0")
    icon: str = Field(default="", max_length=8)
    note: str = ""
    archived: bool = False
    cycle_start_day: int = Field(default=1, ge=1, le=28)
    cycle_end_day: int = Field(default=31, ge=1, le=31)


class AccountPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    type: str | None = Field(default=None, max_length=16)
    currency: CurrencyCode | None = None
    group_id: OptionalId = None
    #: 改父指针等于「移动整棵子树」，服务端会顺带校验环与类别一致性
    parent_id: OptionalId = None
    sort: int | None = Field(default=None, ge=0, le=9999)
    meta_data: dict | None = None
    initial_balance: Decimal | None = None
    icon: str | None = Field(default=None, max_length=8)
    note: str | None = None
    archived: bool | None = None
    cycle_start_day: int | None = Field(default=None, ge=1, le=28)
    cycle_end_day: int | None = Field(default=None, ge=1, le=31)


# ==================================================================
# 分组 / 标签 / 交易对象 / 币种
# ==================================================================
class GroupIn(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    color: HexColor = "#4f6ef7"
    sort: int = 1


class GroupPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    color: HexColor | None = None
    sort: int | None = None


class TagIn(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    color: HexColor = "#737b95"


class TagPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    color: HexColor | None = None


class PartyIn(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    kind: str = Field(default="商户", max_length=16)
    tag_ids: list[str] = Field(default_factory=list)


class PartyPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    kind: str | None = Field(default=None, max_length=16)
    tag_ids: list[str] | None = None


class CurrencyIn(CamelModel):
    code: CurrencyCode
    name: str | None = None
    symbol: str | None = Field(default=None, max_length=8)
    rate: Decimal | None = None
    kind: InstrumentKind = "currency"

    @field_validator("code")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.strip().upper()


class CurrencyPatch(PatchModel):
    name: str | None = None
    symbol: str | None = Field(default=None, max_length=8)
    rate: Decimal | None = None
    kind: InstrumentKind | None = None


# ==================================================================
# 交易流水
# ==================================================================
class TransactionIn(CamelModel):
    date: dt.date | None = None
    type: TxType = "expense"
    account_id: OptionalId = None
    to_account_id: OptionalId = None
    amount: Decimal = Decimal("0")
    #: 换汇 / 跨币种时的转入金额（目标币种，可选，缺省由后端按结算汇率折算）
    to_amount: Decimal | None = None
    currency: CurrencyCode = "CNY"
    #: 结算汇率（1 主币种 = rate 本位币），缺省按设置中的结算汇率来源解析（如中间价）
    rate: Decimal | None = None
    #: 证券数量（份 / 股，仅 buy / sell 使用）
    qty: Decimal | None = None
    #: 成交单价（元 / 份，仅 buy / sell 使用）
    price: Decimal | None = None
    category: str = Field(default="other", max_length=24)
    party_id: OptionalId = None
    tag_ids: list[str] = Field(default_factory=list)
    note: str = ""
    installment_id: OptionalId = None
    period_index: int | None = None

    @field_validator("amount")
    @classmethod
    def _non_negative(cls, value: Decimal) -> Decimal:
        if value < 0:
            raise ValueError("金额不能为负数，请用 type 表达收支方向")
        return value


class TransactionPatch(PatchModel):
    date: dt.date | None = None
    type: TxType | None = None
    account_id: OptionalId = None
    to_account_id: OptionalId = None
    amount: Decimal | None = None
    to_amount: Decimal | None = None
    currency: CurrencyCode | None = None
    rate: Decimal | None = None
    qty: Decimal | None = None
    price: Decimal | None = None
    category: str | None = Field(default=None, max_length=24)
    party_id: OptionalId = None
    tag_ids: list[str] | None = None
    note: str | None = None
    installment_id: OptionalId = None
    period_index: int | None = None


class TransactionFilterIn(CamelModel):
    """按筛选条件整批操作时的条件体，与 ``GET /api/transactions`` 的查询参数同构。

    ``extra=ignore``：前端可以直接把流水页的筛选状态整体丢过来，
    多出来的 ``page`` / ``size`` 不影响解析。
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="ignore",
    )

    type: TxType | None = None
    account_id: OptionalId = None
    tag_ids: list[str] = Field(default_factory=list)
    party_id: OptionalId = None
    currency: CurrencyCode | None = None
    category: str | None = None
    #: 与 GET 的 ``?q=`` 对齐
    keyword: str | None = Field(default=None, alias="q")
    #: 与 GET 的 ``?from=`` / ``?to=`` 对齐
    date_from: dt.date | None = Field(default=None, alias="from")
    date_to: dt.date | None = Field(default=None, alias="to")


class TransactionBatchIn(CamelModel):
    """批量删除流水：勾选 ``ids`` 与按条件整批 ``filter`` 二选一（``filter`` 优先）。"""

    ids: list[str] = Field(default_factory=list)
    filter: TransactionFilterIn | None = None


class TransactionIdsIn(CamelModel):
    """只按 ID 批量操作的请求体。"""

    ids: list[str] = Field(default_factory=list)


class TransactionPurgeIn(CamelModel):
    """彻底删除回收站流水；``all=True`` 时清空整个回收站。"""

    ids: list[str] = Field(default_factory=list)
    all: bool = False


# ==================================================================
# 对账
# ==================================================================
class ReconciliationIn(CamelModel):
    account_id: str
    date: dt.date | None = None
    statement_balance: Decimal = Decimal("0")
    note: str = ""


class ReconciliationPatch(PatchModel):
    date: dt.date | None = None
    statement_balance: Decimal | None = None
    status: ReconStatus | None = None
    note: str | None = None


class ReconciliationCompleteIn(CamelModel):
    """完成一次「账单周期对账」（账户对账页的提交体）。

    ``transaction_ids`` 是**本周期已勾选核对的流水全量**，不是增量 ——
    提交后本周期内不在这个集合里的流水会被标回「未核对」，
    勾选状态就是核对结果的唯一真相，重复提交幂等。

    ``statement_balance`` 不传就按系统账面记（视为平账），
    这样「只逐笔核对、不抄账单余额」的用法也能留一条对账记录。
    """

    account_id: str
    cycle_start: dt.date
    cycle_end: dt.date
    transaction_ids: list[str] = Field(default_factory=list)
    statement_balance: Decimal | None = None
    note: str = ""

    @field_validator("cycle_end")
    @classmethod
    def _end_after_start(cls, value: dt.date, info) -> dt.date:
        start = info.data.get("cycle_start")
        if start is not None and value < start:
            raise ValueError("周期结束日不能早于起始日")
        return value


# ==================================================================
# 分期计划
# ==================================================================
class InstallmentIn(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    party_id: OptionalId = None
    account_id: OptionalId = None
    total_amount: Decimal = Decimal("0")
    currency: CurrencyCode = "CNY"
    periods: int = Field(default=1, ge=1, le=240)
    paid_periods: int = Field(default=0, ge=0)
    start_date: dt.date = Field(default_factory=dt.date.today)
    interval: Interval = "monthly"
    #: 手续费率，小数形式：0.015 表示 1.5%（沿用迁移前前端语义）
    fee_rate: Decimal = Decimal("0")
    category: str = Field(default="other", max_length=24)
    tag_ids: list[str] = Field(default_factory=list)
    note: str = ""
    status: InstStatus = "active"

    @field_validator("total_amount")
    @classmethod
    def _positive_total(cls, value: Decimal) -> Decimal:
        if value < 0:
            raise ValueError("总额不能为负数")
        return value


class InstallmentPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    party_id: OptionalId = None
    account_id: OptionalId = None
    total_amount: Decimal | None = None
    currency: CurrencyCode | None = None
    periods: int | None = Field(default=None, ge=1, le=240)
    paid_periods: int | None = Field(default=None, ge=0)
    start_date: dt.date | None = None
    interval: Interval | None = None
    fee_rate: Decimal | None = None
    category: str | None = Field(default=None, max_length=24)
    tag_ids: list[str] | None = None
    note: str | None = None
    status: InstStatus | None = None


# ==================================================================
# 设置
# ==================================================================
class WallpaperIn(CamelModel):
    id: str = "none"
    custom: str | None = None
    opacity: float = Field(default=0.78, ge=0.4, le=0.95)
    blur: int = Field(default=16, ge=0, le=28)


class SettingsPatch(PatchModel):
    base_currency: CurrencyCode | None = None
    theme: Theme | None = None
    accent: str | None = Field(default=None, max_length=16)
    wallpaper: WallpaperIn | None = None
    #: 结算汇率来源，目前支持 "mid"（人民币/每日中间价），预留后续扩展
    settlement_rate_source: str | None = Field(default=None, max_length=16)
    #: 持仓成本结转方法；改动会触发分录重建（历史卖出的结转成本随之重算）
    cost_method: CostMethod | None = None


# ==================================================================
# 每日汇率中间价
# ==================================================================
class FxRateIn(CamelModel):
    currency: CurrencyCode
    date: dt.date
    #: 1 单位外币 = rate 单位本位币
    rate: Decimal = Decimal("1")

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.strip().upper()


class FxRatePatch(PatchModel):
    rate: Decimal = Decimal("1")


# ==================================================================
# 月末结账
# ==================================================================
#: 会计期间：自然月 ``YYYY-MM``
PeriodCode = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


class PeriodClosingIn(CamelModel):
    """执行月末结账。

    出参不用这个模型（是「结账单」快照），入参也只有这一个动作，
    所以没有对应的 Patch 模型 —— 改备注属于反结账后重新结账。
    """

    period: PeriodCode
    note: str = ""


# ==================================================================
# 数据库设定（设置页的「数据库」标签）
# ==================================================================
class DatabaseSwitchIn(CamelModel):
    """切换底层数据库驱动（写 ``config.yaml``，**重启后生效**）。

    出参是切换后的整份数据库设定快照，所以没有对应的 Patch 模型。
    """

    driver: DbDriver


class DatabasePurgeIn(CamelModel):
    """清除账本数据。

    ``confirm`` 是刻意留的一道闸：这个接口会把当前库的业务数据清空且不可撤销，
    要求显式带上 ``confirm=true``，免得一个手滑的请求（或脚本里的循环变量）
    就把整本账清掉。
    """

    confirm: bool = False


# ==================================================================
# 状态导入
# ==================================================================
class StateImportIn(CamelModel):
    """兼容旧版前端导出的整份 JSON。"""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="allow",          # 旧备份可能带冗余字段，宽松放行
    )

    accounts: list[dict] = Field(default_factory=list)
    transactions: list[dict] = Field(default_factory=list)
    installments: list[dict] = Field(default_factory=list)
    reconciliations: list[dict] = Field(default_factory=list)
    currencies: list[dict] = Field(default_factory=list)
    groups: list[dict] = Field(default_factory=list)
    tags: list[dict] = Field(default_factory=list)
    parties: list[dict] = Field(default_factory=list)
    settings: dict | None = None
    version: int | None = None
