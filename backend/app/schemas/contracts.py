# AI生成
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

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel
from ..domain.tx_types import TRANSFER

#: 标的代码。允许字母、数字与 ``. _ - :`` —— 真实世界的证券代码几乎都长这样：
#: ``600519``（A 股）、``SH.600519`` / ``SH600519.SS``（带交易所前缀 / 后缀）、
#: ``AAPL``、``0700.HK``、``BTC-USD``。**曾经限死 8 个字符**，于是 ``SH.600519``
#: 这种最普通的写法会被 422 拒掉，而报错落在「字符太长」上，看起来像用户输错了。
#: 上限放宽到 24（与 ``db/models.py`` 的 ``Currency.code`` 列宽**必须一致**，
#: 否则 SQLite 能存、PostgreSQL 直接报 overflow）。
#: 首字符必须是字母或数字：排除 ``.`` / ``-`` 开头的代码，那类值进了 URL 路径
#: （``/api/currencies/{code}``）或 CSV 之后很难分辨是不是笔误。
CurrencyCode = Annotated[
    str,
    Field(min_length=1, max_length=24, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"),
]
HexColor = Annotated[str, Field(pattern=r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")]


def _empty_to_none(value: Any) -> Any:
    """前端未选择的下拉框会传空字符串，统一归一化为 None。"""
    if isinstance(value, str) and not value.strip():
        return None
    return value


#: 可空关联 ID：``''`` / ``null`` 都视为「无」
OptionalId = Annotated[str | None, BeforeValidator(_empty_to_none)]

#: 科目性质（五大会计要素，``Account.nature``）。取值必须与
#: ``domain.catalog.NATURES`` 对齐 —— 那是前端「性质选择器」的数据源，
#: 这里负责拦住用户没走界面直接打接口时传进来的野值。
#: ``fx`` 不给用户输入：它只属于系统科目 ``gl_fx``，且没有对应的根科目。
AccountNature = Literal["asset", "liability", "equity", "income", "expense"]

TxType = Literal["expense", "income", "transfer", "exchange", "buy", "sell"]
#: 转账的**往来类型**（仅 ``type="transfer"`` 时有意义）。取值必须与
#: ``modules/personal/domain/catalog.TRANSFER_TYPES`` 对齐 —— 那是前端
#: 「记一笔 → 转账」类型下拉的数据源，这里负责拦住没走界面的野值。
#: ``internal`` 之外的类型都会要求携带 ``party_id``（服务层校验）。
TransferType = Literal[
    "internal", "loan", "repay", "advance", "reimburse", "collect", "prepay",
]
#: 标的类型代码（现金 ``currency`` / 债券 / 基金 / 股票 / 期货 …）。
#: **刻意不再是 ``Literal``**：类型由 ``instrument_kinds`` 目录决定，而那张表
#: 是用户可以在设置页增删改的 —— 写死的枚举会让「自己新建的类型」一选就 422，
#: 而那种报错看起来像前端传错了参数，很难联想到是枚举该松绑了。
#: 合法值改由服务层校验（``ledger._assert_known_kind``），保留 ``currency`` 这个
#: 结构性常量（现金）。
InstrumentKindCode = Annotated[str, Field(min_length=1, max_length=16)]
#: 持仓成本结转方法（须与 ``domain.cost_basis.METHODS`` 的键一致）
CostMethod = Literal["wavg", "fifo"]
ReturnMethod = Literal["cumulative", "xirr", "twr"]
Interval = Literal["monthly", "biweekly", "quarterly", "weekly", "yearly"]
ReconStatus = Literal["balanced", "diff", "adjusted"]
InstStatus = Literal["active", "done"]
InstallmentKind = Literal["payment", "depreciation"]
#: 还款方式（与 ``domain.plans.REPAY_METHODS`` 一一对应）
RepayMethod = Literal["flat", "equal_payment", "equal_principal", "interest_first"]
#: 计息基准（与 ``domain.plans.DAY_COUNT_BASES`` 一一对应）
DayCountBasis = Literal["monthly", "360", "365"]
RecurringTxType = Literal["expense", "income", "transfer"]
RecurringStatus = Literal["active", "paused", "done"]
Theme = Literal["auto", "light", "dark"]
GainColor = Literal["green", "red"]
#: 收入 / 支出颜色方案。**与 ``GainColor`` 是两个字段、两套 CSS 变量**：
#: 前者管收支金额（``--amt-inc`` / ``--amt-exp``），后者管投资涨跌（``--gain`` / ``--loss``）。
IncomeExpenseColor = Literal["green", "red"]
#: 会计准则（财务报表模块）。``general`` = 企业会计准则，``small_business`` = 小企业会计准则，
#: ``non_profit`` = 事业单位会计准则。影响资产负债表与利润表的格式与披露口径。
AccountingStandard = Literal["general", "small_business", "non_profit"]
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
    #: 科目编码（企业账本用，如 1001 / 1122）。个人账本可留空。
    code: str = Field(default="", max_length=32)
    type: str = Field(default="debit", max_length=16)
    currency: CurrencyCode = "CNY"
    group_id: OptionalId = None
    #: 科目树的父指针。**它是「这个科目属于哪棵树」的真相源** —— 子科目的
    #: ``nature`` 由父科目决定（同一棵树内性质必须一致），省略则由下面
    #: ``nature`` 或业务子类型推导，并自动挂到该性质对应的根科目下。
    parent_id: OptionalId = None
    #: 【维度一】财务元类别。**省略时的优先级**：父科目 > 业务子类型推导 >
    #: ``asset``。省略 ``parent_id`` 时给一个显式值才有意义（否则子科目会被
    #: 父科目的性质覆盖）—— 新建「收入 / 支出 / 权益」科目就靠它。
    nature: AccountNature | None = None
    sort: int = Field(default=0, ge=0, le=9999)
    meta_data: dict = Field(default_factory=dict)
    initial_balance: Decimal = Decimal("0")
    icon: str = Field(default="", max_length=8)
    note: str = ""
    archived: bool = False
    cycle_start_day: int = Field(default=1, ge=1, le=28)
    cycle_end_day: int = Field(default=31, ge=1, le=31)
    #: **握手的第二种姿势：一次开一个多币种账户**（此时本表单描述的是「母账户」）。
    #: 非空即进入钱包模式 —— 服务端会建一个不装钱的母账户，再为每个币种建一个
    #: 叶子子账户；底层是 N 个分立科目，界面上聚合成一张卡。
    #: 空列表 = 单科目模式（``currency`` 生效），这是收支科目与历史客户端的写法。
    currencies: list[CurrencyCode] = Field(default_factory=list)
    #: 按币种的期初 / 初始欠款，键是币种代码。钱包模式下取代 ``initial_balance``：
    #: 「招行的人民币里一开始有 5000、美元里一开始有 200」是两笔互不相等的期初，
    #: 压成一个数字必然丢一半信息。
    initial_balances: dict[str, Decimal] = Field(default_factory=dict)


class AccountPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    #: 科目编码（企业账本用）。改编码不影响已有流水（流水挂的是 id 不是 code）。
    code: str | None = Field(default=None, max_length=32)
    type: str | None = Field(default=None, max_length=16)
    currency: CurrencyCode | None = None
    group_id: OptionalId = None
    #: 改父指针等于「移动整棵子树」，服务端会顺带校验环与类别一致性
    parent_id: OptionalId = None
    #: 改性质会带走整棵子树的口径，服务端只允许在**没有子科目**时改
    nature: AccountNature | None = None
    sort: int | None = Field(default=None, ge=0, le=9999)
    meta_data: dict | None = None
    initial_balance: Decimal | None = None
    icon: str | None = Field(default=None, max_length=8)
    note: str | None = None
    archived: bool | None = None
    cycle_start_day: int | None = Field(default=None, ge=1, le=28)
    cycle_end_day: int | None = Field(default=None, ge=1, le=31)
    #: 钱包模式下这是**最终的币种集合**（服务端据此做差量：缺的建、多的删）。
    #: 删币种会把那个科目的流水一并摘掉，所以「已经有流水或期初」的子账户会被
    #: 明确拒绝（400），而不是静默丢数据；不传 = 不动币种。
    currencies: list[CurrencyCode] | None = None
    #: 按币种的期初，语义同 :attr:`AccountIn.initial_balances`；未出现的币种不改。
    initial_balances: dict[str, Decimal] | None = None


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
    kind: InstrumentKindCode = "currency"

    @field_validator("code")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.strip().upper()


class CurrencyPatch(PatchModel):
    name: str | None = None
    symbol: str | None = Field(default=None, max_length=8)
    rate: Decimal | None = None
    kind: InstrumentKindCode | None = None


# ==================================================================
# 标的类型（可自定义目录）
# ==================================================================
class InstrumentKindIn(CamelModel):
    """新增一个标的类型。

    ``code`` 用**小写短代码**（``bond`` / ``crypto`` …）：它会落到
    ``currencies.kind`` 上参与 ``security_kinds()`` 判定，全大写会与
    ``Currency.code`` 的书写习惯混淆（那才是大写标的代码）。
    """

    code: InstrumentKindCode
    name: str = Field(min_length=1, max_length=24)
    #: 这类标的的**数量单位**（股 / 份 / 张 / 手…）：只影响措辞，
    #: 凭证摘要写「买入 1000 股 贵州茅台」、分录副行写「1000 股 · 均价 1500」。
    #: 留空 = 不提单位（摘要退化成「买入 1000 贵州茅台」）。
    unit: str = Field(default="", max_length=8)
    #: 下拉顺序；可为负（seed 认领的历史遗留类型排在前面）
    sort: int = Field(default=0, ge=-9999, le=9999)


class InstrumentKindPatch(PatchModel):
    """改类型：**只允许改名称、单位与顺序**。

    ``code`` 不在可改字段里 —— 它已经落到 ``currencies.kind`` /
    ``transactions.kind`` 上，改掉会让引用它的标的瞬间失去类型。
    ``unit`` 是唯一一个会被写进凭证摘要的字段，改它会让后端重建一次分录。
    """

    name: str | None = Field(default=None, min_length=1, max_length=24)
    unit: str | None = Field(default=None, max_length=8)
    sort: int | None = Field(default=None, ge=-9999, le=9999)


# ==================================================================
# 交易流水
# ==================================================================
class TransactionIn(CamelModel):
    date: dt.date | None = None
    #: 可选当天时刻（``HH:MM``）。留空 = 只记到日期；与 Todo.due_time 同构。
    time: dt.time | None = None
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
    #: **买卖的标的代码**（仅 buy / sell 使用）。买入 / 卖出只谈「资金账户 + 标的」；
    #: 承载数量与成本的那条腿是后端按标的自动维护的持仓科目，不进这个契约。
    #: **代码是手输的**：可以在「记一笔」里直接敲一只从没录过的票，见下两个字段。
    instrument: CurrencyCode | None = None
    #: 标的**名称**。只在「这只标的还没注册过」时被采用（当场建档）；
    #: 已注册的标的一律以注册表里的名称为准 —— 记账顺手改掉别人的名字是另一种静默。
    instrument_name: str | None = Field(default=None, max_length=32)
    #: 标的**类型**。同样只在新建标的那一次用到（已注册的标的以自己的 kind 为准）。
    instrument_kind: InstrumentKindCode | None = None
    #: 分类 = 科目 id（``accounts.id``）。宽度必须跟 ``Account.id`` 一样是 32 ——
    #: 播种实体把科目 id 加域成 ``<base>__<scope>``，卡在 24 会让
    #: ``exp_food_lunch__l_xxxxxxxxx``（27）这类**合法**分类被 422 拒掉。
    #:
    #: 🚨 **默认值是空串，不是 ``"other"``。** 曾经的 ``default="other"`` 是一个
    #: 历史短码，改造后它**不是任何科目的 id** —— 于是「不选分类」的请求会带着
    #: 一个非空但无效的 category 进入服务层，把 ``payload.get("category") or
    #: default_category(...)`` 那层兜底整个绕过去：交易路径上它撞
    #: ``_ensure_category_leg`` 直接 400「分类不存在：other」；分期 / 折旧路径
    #: 不走那道校验，于是**静默**写入一个指向虚空的分类。空串才让兜底轮得到。
    category: str = Field(default="", max_length=32)
    party_id: OptionalId = None
    #: 转账的往来类型（借款 / 还款 / 垫付 / 报销 / 收款 / 预付）。
    #: 仅 ``type="transfer"`` 时被采用，其余类型由服务层归一为 ``internal``。
    #: ``internal`` 之外的取值要求 ``party_id`` 非空 —— 没有交易对象的
    #: 「借款」在后续的往来模块里没法归集余额，与其进去了再清，不如挡在门口。
    transfer_type: TransferType = "internal"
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


# ------------------------------------------------------------------
# 借贷记账凭证（企业账本「记一笔」）
# ------------------------------------------------------------------
class VoucherLineIn(CamelModel):
    """凭证的一行：借或贷一个科目。

    ``amount`` 恒正 —— 方向由 ``direction`` 表达，与流水「金额非负 +
    type 表达方向」同一约定。外币行给 ``currency`` + 可选 ``rate``
    （缺省按当日中间价），本位币行两项都可省。
    """
    account_id: str = Field(min_length=1, max_length=32)
    direction: Literal["debit", "credit"]
    amount: Decimal = Field(gt=0)
    currency: CurrencyCode | None = None
    rate: Decimal | None = None
    summary: str = Field(default="", max_length=200)


class VoucherIn(CamelModel):
    """借贷记账凭证：N 借 M 贷，借贷合计必须相等（服务层按本位币校验）。"""
    date: dt.date | None = None
    time: dt.time | None = None
    lines: list[VoucherLineIn] = Field(min_length=2)
    note: str = ""
    party_id: OptionalId = None
    tag_ids: list[str] = Field(default_factory=list)

    @field_validator("lines")
    @classmethod
    def _at_least_one_each_side(cls, value: list[VoucherLineIn]) -> list[VoucherLineIn]:
        directions = {line.direction for line in value}
        if directions != {"debit", "credit"}:
            raise ValueError("凭证必须同时有借方行与贷方行")
        return value


# ------------------------------------------------------------------
# 发票管理（企业账本专属）
# ------------------------------------------------------------------
#: 发票类型：销项 / 进项 / 费用小票。
InvoiceKind = Literal["sales", "purchase", "expense"]
#: 发票状态：草稿 / 已验证 / 作废。
InvoiceStatus = Literal["draft", "verified", "void"]


class InvoiceIn(CamelModel):
    """发票录入：销项 / 进项 / 费用小票。

    金额三段式：``amount``（不含税）+ ``tax_amount``（税额）= ``total_amount``
    （价税合计）。服务层会校验三者一致性 —— 给了 ``amount`` + ``tax_rate``
    时自动算 ``tax_amount`` 与 ``total_amount``，也接受三者全给但校验和。
    """
    kind: InvoiceKind
    invoice_number: str = Field(default="", max_length=64)
    invoice_code: str = Field(default="", max_length=64)
    issue_date: dt.date | None = None
    party_id: OptionalId = None
    amount: Decimal = Field(default=Decimal("0"), ge=0)
    tax_amount: Decimal = Field(default=Decimal("0"), ge=0)
    total_amount: Decimal = Field(default=Decimal("0"), ge=0)
    tax_rate: Decimal | None = None
    currency: CurrencyCode = "CNY"
    account_id: OptionalId = None
    transaction_id: OptionalId = None
    category: str = Field(default="", max_length=64)
    status: InvoiceStatus = "draft"
    note: str = ""
    attachment_id: OptionalId = None


class InvoicePatch(PatchModel):
    """发票编辑：所有字段可选。"""
    kind: InvoiceKind | None = None
    invoice_number: str | None = Field(default=None, max_length=64)
    invoice_code: str | None = Field(default=None, max_length=64)
    issue_date: dt.date | None = None
    party_id: OptionalId = None
    amount: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None
    tax_rate: Decimal | None = None
    currency: CurrencyCode | None = None
    account_id: OptionalId = None
    transaction_id: OptionalId = None
    category: str | None = Field(default=None, max_length=64)
    status: InvoiceStatus | None = None
    note: str | None = None
    attachment_id: OptionalId = None


class TransactionPatch(PatchModel):
    date: dt.date | None = None
    time: dt.time | None = None
    type: TxType | None = None
    account_id: OptionalId = None
    to_account_id: OptionalId = None
    amount: Decimal | None = None
    to_amount: Decimal | None = None
    currency: CurrencyCode | None = None
    rate: Decimal | None = None
    qty: Decimal | None = None
    price: Decimal | None = None
    instrument: CurrencyCode | None = None
    instrument_name: str | None = Field(default=None, max_length=32)
    instrument_kind: InstrumentKindCode | None = None
    category: str | None = Field(default=None, max_length=32)
    party_id: OptionalId = None
    transfer_type: TransferType | None = None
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
    #: 上限 600 期：**房贷按月还就是 30 年 360 期**，原来的 240 期
    #: （20 年）会把 30 年期房贷直接 422 掉 —— 而分期模块的主要用途就是房贷。
    #: 600 期 = 50 年，够任何贷款；再多则失去「人工可核对」的意义。
    periods: int = Field(default=1, ge=1, le=600)
    paid_periods: int = Field(default=0, ge=0)
    start_date: dt.date = Field(default_factory=dt.date.today)
    interval: Interval = "monthly"
    #: 手续费率，小数形式：0.015 表示 1.5%（沿用迁移前前端语义）
    #: flat（均摊）下是全程总费率；等额本息/等额本金/先息后本下是**年利率**。
    fee_rate: Decimal = Decimal("0")
    #: 还款方式，默认均摊（历史行为）
    repay_method: RepayMethod = "flat"
    #: 利息分类（科目 id）。为空时利息并入 ``category`` 同一笔记账。
    interest_category: str = Field(default="", max_length=32)
    #: 计息基准，默认按月（年利率 ÷ 期数）。等额本息强制 monthly。
    day_count_basis: DayCountBasis = "monthly"
    #: 分类 = 科目 id（``accounts.id``）。宽度必须跟 ``Account.id`` 一样是 32 ——
    #: 播种实体把科目 id 加域成 ``<base>__<scope>``，卡在 24 会让
    #: ``exp_food_lunch__l_xxxxxxxxx``（27）这类**合法**分类被 422 拒掉。
    #:
    #: 🚨 默认值是**空串**，理由同 ``TransactionIn.category``：写死 ``"other"``
    #: 会让 ``prepare_plan`` 存下一个无效科目 id，而计划记账那一步
    #: ``inst.category or default_category(...)`` 看到非空就**不再兜底**
    #: ⇒ 每一笔分期 / 折旧流水都挂着指向虚空的分类，不报错、试算也平。
    category: str = Field(default="", max_length=32)
    tag_ids: list[str] = Field(default_factory=list)
    note: str = ""
    status: InstStatus = "active"
    kind: InstallmentKind = "payment"
    contra_account_id: OptionalId = None

    @field_validator("total_amount")
    @classmethod
    def _positive_total(cls, value: Decimal) -> Decimal:
        if value < 0:
            raise ValueError("总额不能为负数")
        return value

    @model_validator(mode="after")
    def _depreciation_requires_contra(self) -> "InstallmentIn":
        if self.kind == "depreciation" and not self.contra_account_id:
            raise ValueError("折旧摊销计划必须指定备抵科目（contraAccountId）")
        return self


class InstallmentPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    party_id: OptionalId = None
    account_id: OptionalId = None
    total_amount: Decimal | None = None
    currency: CurrencyCode | None = None
    periods: int | None = Field(default=None, ge=1, le=600)
    paid_periods: int | None = Field(default=None, ge=0)
    start_date: dt.date | None = None
    interval: Interval | None = None
    fee_rate: Decimal | None = None
    repay_method: RepayMethod | None = None
    interest_category: str | None = Field(default=None, max_length=32)
    day_count_basis: DayCountBasis | None = None
    category: str | None = Field(default=None, max_length=32)
    tag_ids: list[str] | None = None
    note: str | None = None
    status: InstStatus | None = None
    kind: InstallmentKind | None = None
    contra_account_id: OptionalId = None

    @model_validator(mode="after")
    def _depreciation_requires_contra(self) -> "InstallmentPatch":
        if self.kind == "depreciation" and not self.contra_account_id:
            raise ValueError("折旧摊销计划必须指定备抵科目（contraAccountId）")
        return self


# ==================================================================
# 设置
# ==================================================================
class PayPeriodIn(CamelModel):
    """记一期 / 计提一期的请求体（分期与折旧共用）。

    ``principal`` / ``fee`` 是**实际金额覆盖**：银行账单与本程序口径差几分钱到
    几元（计息基准、月供取整方式各家不同），用户按账单填真实数字即可。覆盖只
    影响这一期的**流水**与**剩余本金**；后续期由服务层按实际余额重算（见
    ``services.plans.plan_rows``）—— 计划本身永远按合同口径算，不被改写。
    """
    period: int = Field(ge=1, description="要记账的期数序号")
    #: 实际归还本金（不传 = 用计划值）
    principal: Decimal | None = Field(default=None, ge=0)
    #: 实际支付利息（不传 = 用计划值）
    fee: Decimal | None = Field(default=None, ge=0)


class PeriodAmountIn(CamelModel):
    """**单期金额**（本金 / 利息），两边都可只填一个。

    同一个端点覆盖两种情形，靠「该期有没有流水」分流：

    * **已记账** ⇒ 改那一期已记流水的金额（钱已经出账了，改的是**事实**）；
    * **未记账** ⇒ 写成**单期覆盖值**，参与后续期的推算。

    不传的腿 = 「沿用推算值」，所以可以只调本金或只调利息。
    """

    principal: Decimal | None = Field(default=None, ge=0)
    fee: Decimal | None = Field(default=None, ge=0)


class CalibrationIn(CamelModel):
    """按指定的若干期**实测金额**拟合银行的推算参数。

    ``periods`` 是拿来做拟合的期号（至少一期；期数越多越抗手抄误差）。
    ``dryRun`` = 只试算不落库 —— 前端先展示拟合出的有效年利率与**残差**，
    用户确认了再不带 ``dryRun`` 提交。残差必须回传：用户要判断的是
    「能不能完全对齐」，不告诉他对齐到什么程度就等于让他盲信一套新参数。
    """

    periods: list[int] = Field(min_length=1)
    dry_run: bool = False


class SettleIn(CamelModel):
    """提前结清请求体：``amount`` = 银行实际结清金额（不传 = 按计划余额算）。

    结清金额几乎必然与计划余额差几分到几元（银行常收违约金 / 结算日利息），
    所以必须允许填真实数字 —— 这也是「计划是预测、流水是事实」的分层。
    """

    amount: Decimal | None = Field(default=None, gt=0)


# ==================================================================
# 定期交易计划
# ==================================================================
class RecurringIn(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    tx_type: RecurringTxType = "expense"
    account_id: OptionalId = None
    to_account_id: OptionalId = None
    amount: Decimal = Decimal("0")
    currency: CurrencyCode = "CNY"
    interval: Interval = "monthly"
    start_date: dt.date = Field(default_factory=dt.date.today)
    next_date: dt.date | None = None
    periods: int = Field(default=0, ge=0, description="0 = 无限期")
    executed_count: int = Field(default=0, ge=0)
    category: str = Field(default="", max_length=32)
    party_id: OptionalId = None
    tag_ids: list[str] = Field(default_factory=list)
    note: str = ""
    status: RecurringStatus = "active"

    @field_validator("amount")
    @classmethod
    def _positive_amount(cls, value: Decimal) -> Decimal:
        if value <= 0:
            raise ValueError("每期金额必须大于 0")
        return value

    @model_validator(mode="after")
    def _transfer_requires_to_account(self) -> "RecurringIn":
        if self.tx_type == TRANSFER and not self.to_account_id:
            raise ValueError("转账类型必须指定转入账户（toAccountId）")
        return self


class RecurringPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    tx_type: RecurringTxType | None = None
    account_id: OptionalId = None
    to_account_id: OptionalId = None
    amount: Decimal | None = None
    currency: CurrencyCode | None = None
    interval: Interval | None = None
    start_date: dt.date | None = None
    next_date: dt.date | None = None
    periods: int | None = Field(default=None, ge=0)
    executed_count: int | None = Field(default=None, ge=0)
    category: str | None = Field(default=None, max_length=32)
    party_id: OptionalId = None
    tag_ids: list[str] | None = None
    note: str | None = None
    status: RecurringStatus | None = None


# ==================================================================
# 收入分摊计划（income_share 模块）
# ==================================================================
class IncomeShareIn(CamelModel):
    """新建一份分摊计划（一次性收款 → 按期摊销确认收入）。

    三个科目各司其职，缺一即构不出复合分录，因此**全部必填**：

    * ``accountId`` 收款账户（借方腿，必须是**资产**叶子）
    * ``liabilityAccountId`` 合同负债（收款时贷方、每期摊销时借方，**负债**叶子）
    * ``incomeAccountId`` 目标收入（每期摊销的贷方腿，**收入**叶子）

    性质校验在服务层做（它要查账户表才知道 ``nature``），契约层只管存在性 ——
    理由与 ``TransactionIn`` 一致：``nature`` 不是用户能凭空声明的东西。
    """

    name: str = Field(min_length=1, max_length=64)
    total_amount: Decimal = Decimal("0")
    currency: CurrencyCode = "CNY"
    account_id: str = ""
    liability_account_id: str = ""
    income_account_id: str = ""
    periods: int = Field(default=12, ge=1, le=600)
    #: 第 1 期的分摊日（用户填的「开始分摊日期」）。
    start_date: dt.date = Field(default_factory=dt.date.today)
    interval: Interval = "monthly"
    party_id: OptionalId = None
    note: str = ""
    #: 收款日；不传按今天（计划一建就生成收款凭证，那天就是收款日）。
    received_at: dt.date | None = None

    @field_validator("total_amount")
    @classmethod
    def _positive_total(cls, value: Decimal) -> Decimal:
        if value <= 0:
            raise ValueError("分摊总额必须大于 0")
        return value


class IncomeSharePatch(PatchModel):
    """改计划。

    ⚠️ **只允许改「还没摊出去的部分**」：``totalAmount`` / ``periods`` /
    ``startDate`` / 三个科目都不在这里。

    理由：改总额会让「已确认收入之和 ≠ 新总额」，合同负债凭空多出或少掉一笔，
    而这笔差额没有任何流水解释 —— 试算平衡表照样配平，只是合同负债的余额
    与合同对不上。要改，正确做法是**终止当前计划再新建一个**（终止时可以把
    剩余负债一笔退款冲掉），账是干净的。
    """

    name: str | None = Field(default=None, min_length=1, max_length=64)
    party_id: OptionalId = None
    note: str | None = None


class IncomeShareTerminateIn(CamelModel):
    """提前终止：作废剩余期次，并按需为剩余合同负债生成退款凭证。

    ``refund`` 是**显式意图**而不是默认行为：终止本身不碰钱（用户可能只是
    停止履约、钱不退），退款是另一个独立决定。默认值 ``False`` 意味着
    「不动钱」，宁可让人少拿钱也不要系统替他把钱付出去。
    """

    refund: bool = False
    note: str = ""


class IncomeShareExecuteIn(CamelModel):
    """手动执行一期。

    ``period`` 留空 = 执行**最早那个未执行**的期次（「手动立即执行本期」按钮
    走的就是这条）。带上它则只能执行**尚未执行**的那一期 —— 已执行的再执行
    一次会让合同负债被核销两次，而系统不会报错，只是收入多确认了一期。
    """

    period: int | None = Field(default=None, ge=1)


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
    #: 收益率计算方法；切换不影响账本数据，只影响投资页收益率统计的展示口径
    return_method: ReturnMethod | None = None
    #: 纳入投资模块（``modules/investment``）的账户分组 id 列表。**三态**：
    #: 不传该字段 = 不改；``[]`` = 明确配置为「什么都不纳入」；``[...]`` = 正常范围。
    #: 服务端逐个校验 id 确实存在 —— 否则会存下一批指向已删分组的幽灵 id，
    #: 表现是投资范围**静默变窄**（页面上只是「少了几只票」），无从排查。
    investment_group_ids: list[str] | None = Field(default=None, max_length=64)
    #: 是否把「未分组」的账户也算进投资范围（缺省 false，见 ``Setting`` 上的说明）
    investment_include_ungrouped: bool | None = None
    #: 涨跌颜色方案：``green`` = 绿涨红跌（默认），``red`` = 红涨绿跌（中国/亚洲惯例）
    gain_color: GainColor | None = None
    #: 收入 / 支出颜色方案：``green`` = 绿收入 / 红支出（默认，西方记账惯例），
    #: ``red`` = 红收入 / 绿支出（中国 / 亚洲记账惯例）。**不影响投资页的涨跌颜色**，
    #: 那是上面 ``gain_color`` 的事。
    income_expense_color: IncomeExpenseColor | None = None
    #: 🚨 **会计准则不能经本接口修改**（0032 迁移起删掉了这个字段）：
    #: 它是**账本的固有属性**，只能在建账本时经 ``LedgerCreateIn`` 选定，
    #: 之后**不可变更**（权威 = ``Ledger.accounting_standard``）。
    #: 本契约里曾有一个同名可选字段，写向 ``Setting`` 上一份从未被读取的镜像列 ——
    #: 它让人以为「准则可以按用户随意切」，而切换其实一点效果都没有。
    #: 左侧一级菜单的自定义顺序（视图 id 列表）。**不传 = 不改**；``[]`` = 恢复默认顺序
    #: （前端把空列表当成「没排过」，回落到 ``VIEWS`` 的声明顺序）。
    #: 服务端只做去重与长度夹取，**不校验 id 合法性** —— 视图是前端的概念，
    #: 后端跟着校验就得在前端每加一个视图时同步改一次，得不偿失。
    nav_order: list[str] | None = Field(default=None, max_length=32)
    #: 左侧菜单栏折叠状态。不传 = 不改；True = 折叠（只显示图标）；False = 展开
    sidebar_collapsed: bool | None = None
    #: 左侧菜单中用户主动隐藏的视图 id 列表。不传 = 不改；``[]`` = 全部可见；
    #: ``[...]`` = 列表中的视图不渲染菜单入口。服务端只去重 + 夹取，不校验 id 合法性
    #:（视图是前端概念，同 ``nav_order``）。
    nav_hidden: list[str] | None = Field(default=None, max_length=32)
    #: 左侧菜单分组定义。不传 = 不改；None = 清空（回到无分组平铺）；[...] = 有分组。
    #: 每个元素形如 ``{"id": str, "name": str, "items": [str, ...], "collapsed": bool}``。
    #: 服务端只做结构夹取与去重，不校验视图 id 合法性（视图是前端概念，同 ``nav_order``）。
    nav_groups: list | None = None

    #: —— 报表中心（reports，2026-10-20 由 ai_panel 更名并去 AI 化）——
    #: 模块自定义名称。不传 = 不改。
    reports_name: str | None = Field(default=None, max_length=32)
    #: 多面板列表（每个面板含 id/name/icon/layout/widgets/mobileLayout/globalTimeRange）。
    #: 三态：不传=不改；None=清空；[...]=有面板。
    reports_panels: list | None = None
    #: （历史注：AI 时代的 ai_panel_llm_provider / 6 个 LLM 凭据 /
    #:  ai_panel_layout / ai_panel_widgets 等字段已随 0030 迁移整体退役。）

    #: —— AI 助手（modules/ai_assistant，账本级配置）——
    #: **Agent 框架**选择。不传 = 不改；空串 / 未知值 = 归一成默认（openai）。
    #: 可选值见 `modules/ai_assistant/services/frameworks.py` 的注册表。
    ai_framework: str | None = Field(default=None, max_length=32)
    #: LLM 提供方标识。不传 = 不改；空串 = 用全局默认（openai）。
    ai_provider: str | None = Field(default=None, max_length=32)
    #: 模型名。不传 = 不改；空串 = 用全局默认。
    ai_model: str | None = Field(default=None, max_length=64)
    #: API Key，**空串 = 清空**（服务层归一成 None）。不传 = 不改。
    ai_api_key: str | None = Field(default=None, max_length=256)
    #: API Base URL（OpenAI 兼容端点）。空串 = 用提供方默认地址。
    ai_base_url: str | None = Field(default=None, max_length=256)
    #: 采样温度，0.0~2.0。不传 = 不改。
    ai_temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    #: 自定义系统提示词（覆盖默认）。空串 = 用默认提示词。
    ai_system_prompt: str | None = Field(default=None, max_length=4000)
    #: —— DeepSeek Harness 框架（ai_framework=deepseek_harness 时生效）——
    #: 2026-10-21 起该框架由「子进程 dsh --profile headless --json」改为
    #: **ACP over WebSocket**：旧的 ai_dsh_command / ai_dsh_profile 随驱动方式一起
    #: 退役 —— 没有子进程可起，也就没有可执行文件与 profile 可配。
    #: ACP 端点（``ws://`` / ``wss://``）。空串 = 未配置（框架报「未配置」）。
    ai_acp_url: str | None = Field(default=None, max_length=256)
    #: ACP 接入凭据（连接时提交）。**空串 = 清空**（服务层归一成 ``None``）。
    #: 与 ai_api_key 同一口径：**只掩码下发**，接口里不回明文 —— 见 serializers。
    ai_acp_token: str | None = Field(default=None, max_length=256)
    #: ACP 会话的工作目录（Agent 读写文件的根）。空串 = LedgerArk 仓库根。
    ai_acp_cwd: str | None = Field(default=None, max_length=512)
    #: —— 连接级模型路由（桥 2026-10-21 起支持 ``?provider=&model=``）——
    #: 留空 = 用 dsh-host 上 DSH 当前的模型路由；只填一半时另一半沿用对端默认。
    #: 桥配了 ``allowedModels`` 白名单时，名单外的路由会被拒（HTTP 403）。
    ai_acp_provider: str | None = Field(default=None, max_length=32)
    ai_acp_model: str | None = Field(default=None, max_length=64)
    #: 单次任务超时秒数（Agent 任务慢，给宽裕）。
    ai_acp_timeout: int | None = Field(default=None, ge=10, le=7200)
    #: 审批策略（服务端对 ACP 的「请求确认」怎么答复）。空串 = 用默认。
    ai_acp_approval: str | None = Field(default=None, max_length=16)
    #: 会话历史列表。不传 = 不改；None = 清空所有会话；[...] = 有会话。
    ai_conversations: list | None = None
    #: 会话超时自动新开（2026-10-26）。None = 不改；True/False = 开/关。
    #: 默认开（前端按 None 兜底成开）—— 点 AI 图标时若当前会话超过阈值则新开一条。
    ai_auto_new_session: bool | None = None
    #: 自动新开的阈值（分钟）。None = 不改；默认 60。范围 1~10080（最长 7 天）。
    ai_auto_new_session_mins: int | None = Field(default=None, ge=1, le=10080)

    #: —— 通知设置（设置页「系统设置 → 通知设置」卡片）——
    #: 站内信开关（todo 模块）。不传 = 不改。
    todo_notify_in_app: bool | None = None
    #: Bark 推送总开关。不传 = 不改。
    notify_bark_enabled: bool | None = None
    #: Bark 服务地址，空串 = 回落官方地址（服务层归一成 ``None``）
    notify_bark_server: str | None = Field(default=None, max_length=200)
    #: Bark 设备 Key，**空串 = 清空**（服务层归一成 ``None``）。
    #: **多设备**：一行一个，也认逗号 / 空格 / 分号（服务层 ``parse_keys`` 归一）。
    #: 上限 1000 字符纯粹是防滥用；Bark 公共服务器单次最多 10 台，超了由服务端
    #: 拒绝 —— 不在契约层替它定这个业务上限，否则自建服务器（无上限）会被误伤。
    notify_bark_key: str | None = Field(default=None, max_length=1000)
    #: Bark 推送分组，空串 = 不分组
    notify_bark_group: str | None = Field(default=None, max_length=64)
    #: Bark 推送铃声，空串 = 用 Bark 默认铃声
    notify_bark_sound: str | None = Field(default=None, max_length=64)
    #: 通知图标（图片 URL），空串 = 用 Bark 默认图标。iOS 15+ 生效。
    notify_bark_icon: str | None = Field(default=None, max_length=200)
    #: 推送级别。**取值大小写敏感**（``timeSensitive`` 是驼峰），用 Literal 钉死
    #: 比手写白名单更早报错；空串 = 回落 Bark 默认（active）。
    #: ``critical`` 需要在手机 App 里授权「重要警告」，没授权时 Bark 自行降级。
    notify_bark_level: Literal["", "active", "timeSensitive", "passive", "critical"] | None = None

    #: —— Bark 端到端加密（可选）——
    #: 打开后推送内容整体加密，Bark 服务器与 APNs 都看不到明文。
    notify_bark_crypto: bool | None = None
    #: 加密密钥，**必须与 Bark App「推送加密 → 加密设置」里填的那一份逐字一致**，
    #: 否则手机上只显示 ``Decryption Failed``。长度按算法校验（16 / 24 / 32），
    #: 那是服务层的事（要结合 algo 才知道期望长度），这里只设上限。空串 = 清空。
    notify_bark_crypto_key: str | None = Field(default=None, max_length=64)
    #: 加密算法，与 Bark App 的选项逐字对应（``AES128`` / ``AES192`` / ``AES256``）。
    notify_bark_crypto_algo: Literal["", "AES128", "AES192", "AES256"] | None = None
    #: 分组模式。``GCM`` 在 Bark App 里只允许 noPadding、其余只允许 pkcs7 ——
    #: 填充由模式唯一决定，所以刻意**没有**单独的 padding 字段可配错。
    notify_bark_crypto_mode: Literal["", "CBC", "ECB", "GCM"] | None = None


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
    #: 结账备注：去首尾空白后最长 200 字（PRD §6-5）
    note: str = Field(default="", max_length=200)
    #: 预览令牌（可选，兼容旧客户端；新前端必须回传）。服务端在锁内重算比对。
    preview_token: str | None = Field(default=None, max_length=128)

    @field_validator("note", mode="before")
    @classmethod
    def _strip_note(cls, value: Any) -> str:
        return str(value or "").strip()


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
# 功能模块管理（设置页的「模块管理」标签）
# ==================================================================
class ModuleSwitchIn(CamelModel):
    """启用 / 停用一个可关停模块。

    与 ``DatabaseSwitchIn`` 的关键差别：切数据库是「写配置 + 重启生效」，
    而这里是「写配置 + **本进程立即生效**」—— 路由会真的从运行期路由表里
    摘掉或装回（``core/modules_runtime.py``）。

    ``name`` 必须在 ``core/config.py`` 的 ``MODULES`` 白名单里，否则 400：
    路由表是按模块 id 索引的，不认识的名字既挂不上也摘不掉。
    """

    name: str
    enabled: bool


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


# ==================================================================
# 认证
# ==================================================================
class UserRegisterIn(CamelModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    password: str = Field(min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=64)


class UserLoginIn(CamelModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserPatch(PatchModel):
    username: str | None = Field(default=None, min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    display_name: str | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)


class UserCreateIn(CamelModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    password: str = Field(min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=64)
    #: 是否管理员（仅管理员创建用户时可指定，默认 False）。
    is_admin: bool = False
    #: 用户主模式：personal（默认）/ enterprise。
    mode: Literal["personal", "enterprise"] = "personal"


class UserStatusPatch(CamelModel):
    is_active: bool


class UserAdminPatch(PatchModel):
    """管理员编辑其他用户：可改显示名 / 管理员标记 / 主模式 / 启用状态 / 模块权限。

    所有字段可选（PATCH 语义）。``module_permissions`` 传 ``null`` 清空（回到
    「全部可访问」的简单权限）；传 ``{}`` 表示不限制；传 ``{mid: bool}`` 表示
    精细化授权。仅系统管理员可调，由路由层 ``require_admin`` 守门。
    """
    display_name: str | None = Field(default=None, max_length=64)
    is_admin: bool | None = None
    mode: Literal["personal", "enterprise"] | None = None
    is_active: bool | None = None
    #: per-user 功能模块权限。``None`` = 清空（全放行）；``{}`` = 不限制；
    #: ``{module_id: bool}`` = 精细化授权。
    module_permissions: dict[str, bool] | None = None

# ==================================================================
# 待办任务（todo 模块）
# ==================================================================
TodoPriority = Literal[1, 2, 3]
TodoRefType = Literal["account", "category", "installment", "recurring", "closing", "none"]


class TodoCreate(CamelModel):
    title: str = Field(min_length=1, max_length=200)
    priority: TodoPriority = 2
    note: str = Field(default="", max_length=2000)
    #: 到期日（可空 = 不设到期，永不提醒）
    due_date: dt.date | None = None
    #: 到期当天的时刻（精确到分钟，**可空**）。不填就是当天 09:00，
    #: 口径见 ``modules/todo/services/notify.py::effective_remind_at``。
    due_time: dt.time | None = None
    ref_type: TodoRefType = "none"
    ref_id: OptionalId = None


class TodoPatch(PatchModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    priority: TodoPriority | None = None
    note: str | None = Field(default=None, max_length=2000)
    due_date: dt.date | None = None
    due_time: dt.time | None = None
    ref_type: TodoRefType | None = None
    ref_id: OptionalId = None

# ==================================================================
# 待办规则（todo 模块 · 规则引擎）
# ==================================================================
class ThresholdParamsSchema(CamelModel):
    account_id: str
    operator: Literal["lt", "gt", "lte", "gte"]
    threshold_minor: int
    currency: str


class FrequencyParamsSchema(CamelModel):
    category: str | None = None
    tx_type: Literal["expense", "income"] | None = None
    window: Literal["week", "month", "quarter", "year"]
    metric: Literal["count", "amount"]
    operator: Literal["gt", "gte"]
    threshold: int


class ScheduleParamsSchema(CamelModel):
    source_type: Literal["installment", "recurring", "closing"]
    lead_days: int | None = None
    overdue_only: bool = False


class TaskTemplateSchema(CamelModel):
    title: str = Field(max_length=200)
    priority: TodoPriority = 2


_RULE_PARAMS_SCHEMAS = {
    "threshold": ThresholdParamsSchema,
    "frequency": FrequencyParamsSchema,
    "schedule": ScheduleParamsSchema,
}


class TodoRuleCreate(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    condition_type: Literal["threshold", "frequency", "schedule"]
    params: dict[str, Any]
    template: TaskTemplateSchema

    @model_validator(mode="after")
    def _validate_params_by_type(self) -> "TodoRuleCreate":
        """根据 condition_type 强校验 params 结构，脏 JSON 直接 422。"""
        schema = _RULE_PARAMS_SCHEMAS[self.condition_type]
        schema(**self.params)
        return self


class TodoRulePatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    condition_type: Literal["threshold", "frequency", "schedule"] | None = None
    params: dict[str, Any] | None = None
    template: TaskTemplateSchema | None = None

    @model_validator(mode="after")
    def _validate_params_if_present(self) -> "TodoRulePatch":
        """更新 params 时必须同时提供 condition_type，并校验结构。"""
        if self.params is not None and self.condition_type is None:
            raise ValueError("更新 params 时必须同时提供 condition_type")
        if self.condition_type is not None and self.params is not None:
            schema = _RULE_PARAMS_SCHEMAS[self.condition_type]
            schema(**self.params)
        return self

# ==================================================================
# 附件（对象存储）
# ==================================================================
#: 多态关联类型。**刻意不写死 Literal**：``ref_type`` 是开放集合
#: （transaction / todo / installment / …），新业务实体挂附件时不必改契约层。
#: 与 ``InstrumentKindCode`` 同一设计哲学。
AttachmentRefType = Annotated[str, Field(min_length=1, max_length=32)]
#: 存储商标识。同样不写死枚举（webdav / local / s3 / minio … 可扩展）。
AttachmentProvider = Annotated[str, Field(min_length=1, max_length=32)]


class AttachmentBindIn(CamelModel):
    """前端直传网盘成功后，回调 bind 接口的入参。

    红线 1：本 schema 只收元数据，**不收文件内容**。``file_key`` 是网盘
    返回的唯一文件 ID / Object Key，前端直传成功后带回。
    """

    #: 网盘返回的唯一文件 ID / Object Key
    file_key: str = Field(min_length=1, max_length=255)
    #: 上传时用的存储商。缺省取当前 ``STORAGE_ENGINE`` 配置。
    #: 前端从 ``upload-token`` 响应里原样带回 ``provider`` 字段即可。
    provider: AttachmentProvider | None = None
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(default="application/octet-stream", max_length=64)
    size_bytes: int = Field(default=0, ge=0)
    #: 关联的业务实体类型（transaction / todo / installment …）
    ref_type: AttachmentRefType = "transaction"
    #: 关联的业务实体 ID
    ref_id: str = Field(min_length=1, max_length=32)

class StorageConfigIn(CamelModel):
    """保存云存储配置的入参（``PUT /api/attachments/storage-config``）。

    与 ``write_storage`` 同一语义：``None``（省略）= 不改这个键，
    空串 = 清空。``webdav_password`` 是敏感值，前端传空串表示「清空密码」，
    省略表示「不动」—— 调用方需区分这两种语义。

    WebDAV 用 HTTP Basic Auth（username + password）。写入只改 ``config.yaml``，
    **当前进程不跟着换**（重启后生效），与 ``DatabaseSwitchIn`` 同一模式。

    字段命名：WebDAV 字段以 ``webdav_`` 前缀标注（``webdav_base_url`` /
    ``webdav_username`` …）。前缀是为将来接入的其它存储商预留的 ——
    字段名一旦发布就是 API 契约，不能因为「目前只有一家」就改名。
    """

    #: 存储引擎（local / webdav / s3 …）。省略 = 不改。
    #: 合法值由 ``storage_providers.available_engines()`` 在服务层校验，
    #: 不写死枚举（与 ``InstrumentKindCode`` 同一设计哲学）。
    engine: str | None = Field(default=None, min_length=1, max_length=32)
    #: WebDAV 端点。省略 = 不改；空串 = 清空。
    webdav_base_url: str | None = Field(default=None, max_length=512)
    #: WebDAV 用户名。省略 = 不改；空串 = 清空。
    webdav_username: str | None = Field(default=None, max_length=256)
    #: WebDAV 密码。省略 = 不改；空串 = 清空。
    webdav_password: str | None = Field(default=None, max_length=256)
    #: WebDAV 默认存储路径。省略 = 不改；空串 = 清空（回到根目录）。
    webdav_base_path: str | None = Field(default=None, max_length=512)


class StorageTestIn(CamelModel):
    """测试云存储连接的入参（``POST /api/attachments/storage-test``）。

    前端把表单里填的 WebDAV（``webdavBaseUrl`` / ``webdavUsername`` /
    ``webdavPassword``）字段带过来，后端按 ``engine`` 实例化对应 Provider
    做连通性检查。**不写配置、不传文件**。省略的字段回退到当前配置的值。
    """

    #: 指定测哪个引擎（local / webdav）。省略时按当前配置的 engine。
    engine: str | None = Field(default=None, max_length=32)
    #: WebDAV 测试字段。省略 = 用已保存配置的值。
    webdav_base_url: str | None = Field(default=None, max_length=512)
    webdav_username: str | None = Field(default=None, max_length=256)
    webdav_password: str | None = Field(default=None, max_length=256)

# ==================================================================
# 账本（Ledger）
# ==================================================================
LedgerKind = Literal["personal", "team", "enterprise"]
LedgerMemberRole = Literal["owner", "admin", "write", "read"]


class LedgerCreateIn(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    kind: LedgerKind = "personal"
    base_currency: str = Field(default="CNY", max_length=24)
    description: str = Field(default="", max_length=500)
    icon: str = Field(default="", max_length=8)
    #: 会计准则（创建时选定，不可变更）。仅企业 / 团队账本有意义；
    #: 个人账本忽略此字段（恒为 general）。
    accounting_standard: AccountingStandard = "general"


class LedgerPatch(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=500)
    icon: str | None = Field(default=None, max_length=8)
    is_archived: bool | None = None


class LedgerMemberAdd(CamelModel):
    username: str = Field(min_length=2, max_length=64)
    role: LedgerMemberRole = "read"


class LedgerMemberPatch(CamelModel):
    role: LedgerMemberRole


# ==================================================================
# 电子衣柜（wardrobe 模块）—— 相册模型
# ==================================================================
#: 衣物槽位 —— 必须与 ``modules/wardrobe/domain/catalog.py::WARDROBE_SLOTS``
#: 对齐。这里**保留 Literal**（与 ``InstrumentKindCode`` 的松绑取舍相反）：
#: 「上装 / 下装 / 外套 / 鞋子 / 配饰」是模块定义的固定五槽位，不是用户可以增删的
#: 目录项（用户自建的是槽位下的**类型**，如 T恤 / 衬衫 / 风衣 / 运动鞋）。
WardrobeSlot = Literal["top", "bottom", "coat", "shoes", "accessory"]
#: 季节（多选枚举，白名单在模块 domain 层）。
WardrobeSeason = Literal["spring", "summer", "autumn", "winter"]
#: 衣物状态：在穿 / 闲置 / 已淘汰。
WardrobeStatus = Literal["in_use", "idle", "retired"]


class WardrobeTypeIn(CamelModel):
    """衣柜类型（T恤 / 衬衫 / 运动鞋 …）—— 用户可自建，同用户同槽位重名 400。"""
    name: str = Field(min_length=1, max_length=32)
    slot: WardrobeSlot
    sort: int = 0


class WardrobeTypePatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=32)
    slot: WardrobeSlot | None = None
    sort: int | None = None


class WardrobeItemIn(CamelModel):
    """一张相册卡片：照片走附件机制（refType=wardrobe），字段跟随照片。"""
    slot: WardrobeSlot = "top"
    #: 类型（``wardrobe_types.id``）—— 可空，允许先传照片后补类型；
    #: 传入时校验类型存在且槽位一致。
    type_id: str | None = None
    #: 名称可空 —— 相册卡片可以只有照片 + 类型。
    name: str = Field(default="", max_length=120)
    material: str = Field(default="", max_length=64)
    #: 季节（多选，spring / summer / autumn / winter）
    seasons: list[WardrobeSeason] = Field(default_factory=list)
    storage_location: str = Field(default="", max_length=120)
    status: WardrobeStatus = "in_use"
    note: str = Field(default="", max_length=2000)


class WardrobeItemPatch(PatchModel):
    slot: WardrobeSlot | None = None
    type_id: str | None = None
    name: str | None = Field(default=None, max_length=120)
    material: str | None = Field(default=None, max_length=64)
    seasons: list[WardrobeSeason] | None = None
    storage_location: str | None = Field(default=None, max_length=120)
    status: WardrobeStatus | None = None
    note: str | None = Field(default=None, max_length=2000)


class WardrobeOutfitIn(CamelModel):
    """一套搭配：上衣 + 下衣 + 鞋子 + 外套 固定四位置（每个位置可空，允许先建半套）。

    ``accessory_item_ids`` 是**可选配饰**（0~N 件，挂进陈列框的配饰格）——
    每件必须是 slot=accessory 的衣物（服务层校验），同一件配饰可以进多套搭配。
    ``seasons`` 是**适用季节**（0~N 个，spring / summer / autumn / winter 白名单，
    服务层校验；空 = 未设定季节）。
    """
    name: str = Field(min_length=1, max_length=120)
    top_item_id: str | None = None
    bottom_item_id: str | None = None
    shoes_item_id: str | None = None
    #: 外套（必须是 slot=coat 的衣物；2026-10-11 网格陈列法：右侧一格）
    coat_item_id: str | None = None
    accessory_item_ids: list[str] = Field(default_factory=list)
    #: 适用季节（多选；值域 = WARDROBE_SEASONS，服务层白名单校验）
    seasons: list[str] = Field(default_factory=list)
    note: str = Field(default="", max_length=2000)


class WardrobeOutfitPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    top_item_id: str | None = None
    bottom_item_id: str | None = None
    shoes_item_id: str | None = None
    coat_item_id: str | None = None
    #: PATCH 语义：**显式提交**才动配饰 —— 提交空列表 = 清空配饰，不提交 = 保持不变
    accessory_item_ids: list[str] | None = None
    #: PATCH 语义同配饰：显式提交才动季节 —— 提交空列表 = 清空季节，不提交 = 保持不变
    seasons: list[str] | None = None
    note: str | None = Field(default=None, max_length=2000)


class WardrobeSettingsPatch(PatchModel):
    """衣柜专属设置（照片统一规格 + 陈列框格子顺序）—— PATCH 语义，字段都可选。

    落在**账本级** ``ledger_settings.module_settings`` 的 ``wardrobe_photo_size`` / ``wardrobe_photo_matting`` /
    ``wardrobe_outfit_order`` **三个键**（读改走 ``GET/PUT /api/wardrobe/settings``），
    照片规格只影响**之后上传**的照片。
    """

    #: 统一规格画布边长（px），256~2000，默认 800
    wardrobe_photo_size: int | None = Field(default=None, ge=256, le=2000)
    #: 上传时是否自动轻量抠图
    wardrobe_photo_matting: bool | None = None
    #: 陈列框格子顺序（五键全排列；也可直接传列表，服务层归一成逗号串）
    wardrobe_outfit_order: str | list[str] | None = None


# ==================================================================
# 资产管理（assets 模块）
# ==================================================================
#: 资产状态：在用 / 闲置 / 已处置。
#: ⚠️ 必须与 ``modules/assets/domain/catalog.py::ASSET_STATUSES`` **逐字一致** ——
#: 这里**保留 Literal**：三种状态是模块定义的固定枚举，不是用户可增删的目录项，
#: 所以野值应该在契约层就被挡成 **422**（与 ``WardrobeStatus`` 同款取舍）。
AssetStatus = Literal["in_use", "idle", "disposed"]


class AssetCategoryIn(CamelModel):
    """资产分类（房产 / 汽车 / 数码…）—— 用户可自建，同用户下重名 400。"""

    name: str = Field(min_length=1, max_length=32)
    icon: str = Field(default="📦", max_length=8)
    color: HexColor = "#737b95"
    sort: int = 0


class AssetCategoryPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=32)
    icon: str | None = Field(default=None, max_length=8)
    color: HexColor | None = None
    sort: int | None = None


class AssetAlbumIn(CamelModel):
    """资产下的**自定义附件类型**（合同 / 发票 / 保单 / 产权证…）。同一资产下重名 400。"""

    name: str = Field(min_length=1, max_length=32)
    icon: str = Field(default="📁", max_length=8)
    sort: int = 0
    #: 🚨 **仅「新建分组」用**：前端临时键（``t1`` / ``t2``…）。
    #: 新建资产时分组必须挂到某个资产上（``asset_id`` 必填），而资产保存前还没有 id，
    #: 所以弹窗里先用临时键上传附件、存好资产后再用 ``/rebind`` 的 ``albumMap``
    #: 换成真实分组 id。**编辑态不传**（直接用真实 id）。
    tmp_key: str | None = Field(default=None, max_length=32, alias="tmpKey")


class AssetAlbumPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=32)
    icon: str | None = Field(default=None, max_length=8)
    sort: int | None = None


class AssetPurgeIn(CamelModel):
    """彻底删除回收站里的资产；``all=True`` 时清空整个回收站。

    与 ``TransactionPurgeIn`` 同一形状，保持两个回收站的手感一致。
    """

    ids: list[str] = Field(default_factory=list)
    all: bool = False


class AssetItemIn(CamelModel):
    name: str = Field(min_length=1, max_length=120)
    #: 所属分类 id（``asset_categories.id``）。**必填** —— 服务层校验它属于当前作用域。
    category_id: str = Field(min_length=1, max_length=32)
    status: AssetStatus = "in_use"
    acquired_at: dt.date | None = None
    #: 购入价（元）。**纯资产属性，不入账** —— 服务层转成最小单位整数存
    #: ``price_minor``，但**不生成任何流水、不进账面口径**（与账本数据解耦）。
    price: Decimal | None = None
    location: str = Field(default="", max_length=120)
    identifier: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=2000)
    #: 🚨 **自定义字段**：``{"品牌": "索尼", "保险到期日": "2027-01-01"}``。
    #:
    #: 刻意**不做「字段定义表 + 值表」两段式** —— 那样字段就变成「要先建好才能填」，
    #: 自由度被砍一半，还得额外做一套目录管理 UI。用户要的是「随便自定义」，
    #: 所以字段名直接由用户当场起，key 就是字段名本身。
    #:
    #: 长度限制在契约层卡住（key ≤ 40、value ≤ 200），别指望前端自觉 ——
    #: 这一列是 JSON 文本，没有约束的话几百个空键就能把它撑到几 MB。
    #: 空值 / 空键在服务层 ``_normalize_fields`` 里剔掉。
    custom_fields: dict[str, str] | None = Field(default=None, max_length=40)
    #: 🚨 **仅创建时可用**：随资产一起建的附件分组（合同 / 发票 / …）。
    #: 有了它，「新建一件带分组的资产」是**一次请求** —— 前端不必先建空资产
    #: 拿到 id 再回来补分组。出参里会带上真实分组 id 与 ``tmpKey`` 的对应关系，
    #: 前端拿它去 ``/api/attachments/rebind`` 一次性完成附件归位。
    #: PATCH **没有**这个字段：分组增删改走自己的端点，语义更清楚。
    albums: list[AssetAlbumIn] = Field(default_factory=list, max_length=30)


class AssetLinkRuleCondition(CamelModel):
    """一条**条件行**：主体 · 操作符 · 值。

    · ``field``：``tag`` 标签 / ``title`` 标题 / ``category`` 分类 / ``party`` 交易对象
      —— ``title`` 是**界面上那行标题**的口径：有交易对象就用交易对象名，
      没有就用分类名（与前端 ``ui/tx-common.js::txTitle`` 同款定义）。
    · ``op``：``contains`` 包含 / ``eq`` 等于 / ``ne`` 不等于 / ``not_contains`` 不包含
    · ``value``：**只有一个值**。要「同时含 A 和 B」就写两行 —— 行内塞多值会让
      「同时满足 / 满足一条」失去意义（分不清「A 或 B」到底要不要跟别的条件一起 AND）。
    """

    field: Literal["tag", "title", "category", "party"]
    op: Literal["contains", "eq", "ne", "not_contains"]
    value: str = Field(default="", max_length=60)


class AssetLinkRuleIn(CamelModel):
    """流水关联规则（挂在某件资产下，见 ``modules/assets/services/rules.py``）。

    一条规则 = **多行条件** + 一个**组合逻辑**（``logic``）：

    · ``all`` **同时满足**（AND，默认）—— 行的顺序无关，空条件表示不限
    · ``any`` **满足一条**（OR）

    🚨 **至少要有一个条件** —— 服务层校验，一个都没有就是 400。理由不是洁癖：
    那种规则会把**全部流水**关联到这件资产上，用户点一下保存就等于把账本灌进资产页。

    旧格式（``tagIds`` / ``category`` / ``keyword`` 三个固定列）**不再接受**：
    唯一消费方是前端规则弹窗，已随本契约一起改。库里的旧数据仍读得出来 ——
    出参会把它们翻译成 ``conditions``（见 ``services/serializers.py``）。
    """

    conditions: list[AssetLinkRuleCondition] = Field(default_factory=list, max_length=10)
    logic: Literal["all", "any"] = "all"
    enabled: bool = True
    sort: int = 0


class AssetLinkRulePatch(PatchModel):
    """改规则。**PATCH 语义**：省略的字段保持原样（``exclude_unset``）。

    ⚠️ 条件是**整体替换**（前端一次发全量条件行），没有「只改第 2 行」这种粒度 ——
    为了让「至少要有一个条件」这条校验有个明确的判点：改完之后 ``conditions``
    为空就是 400，不必去拼「保留第几行」的逻辑。
    """

    conditions: list[AssetLinkRuleCondition] | None = Field(default=None, max_length=10)
    logic: Literal["all", "any"] | None = None
    enabled: bool | None = None
    sort: int | None = None


class AssetItemPatch(PatchModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    category_id: str | None = Field(default=None, min_length=1, max_length=32)
    status: AssetStatus | None = None
    acquired_at: dt.date | None = None
    price: Decimal | None = None
    location: str | None = Field(default=None, max_length=120)
    identifier: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=2000)
    #: 自定义字段。传 ``{}`` = 清空全部（PATCH 的「我要把它去掉」语义）；
    #: **省略不传** = 保持原样不动 —— 与本模型其余字段同一套语义。
    custom_fields: dict[str, str] | None = Field(default=None, max_length=40)
    #: 封面附件 id（列表卡片只画这一张）。传 ``null`` / 空串 = 取消封面。
    #: ⚠️ 服务层会校验这条附件**确实属于本资产**（`items._resolve_cover_id`），
    #: 否则拿别人的附件 id 就能把它当封面读出来。
    #:
    #: 🚨 只在 PATCH 上：新建资产时它还没有任何附件，没有可当封面的东西。
    cover_attachment_id: str | None = Field(default=None, max_length=32)


# ==================================================================
# 增量重算：范围与报告信封
# ==================================================================
#: 影响级别。``local`` = 一段连续期间；``global`` = 整本账，必须携带原因码。
RecomputeKind = Literal["local", "global"]

#: 全量重算的原因码**闭集**。与 ``domain.recompute.GLOBAL_REASONS``、前端文案表
#: 一一对应 —— 三处缺一即拒绝合并（由护栏测试断言）。
RecomputeReason = Literal[
    # ---- 局部重算的业务码 ----
    "tx_changed",          # 单笔流水新增 / 修改 / 删除 / 恢复
    "batch_changed",       # 批量流水操作（取整批最小月份）
    "linkage_changed",     # 关联业务（分期 / 收入分摊 / 定期 / 凭证）整组
    "closing_changed",     # 结账 / 反结账（from = 目标期间）
    # ---- 全量重算的原因码 ----
    "base_currency_changed",
    "cost_method_changed",
    "opening_balance_changed",
    "account_structure_changed",
    "fx_rate_changed",
    "boundary_unresolvable",   # 失败安全：无法可靠界定影响边界
    "checkpoint_invalid",      # 无可用边界快照
    "maintenance_forced",      # 人工全量重算
]


class RecomputeCheckpointRef(CamelModel):
    """本次重算实际使用的边界快照与状态。"""

    period: str | None = Field(default=None, max_length=7)
    #: ``valid`` 命中既有快照 | ``rebuilt`` 从更早快照前推 / 重建 | ``absent`` 无快照
    status: Literal["valid", "rebuilt", "absent"] = "absent"


class RecomputeScope(CamelModel):
    """影响范围判定结果 —— 重算的技术契约，后续所有代码只引用它，不各自造字段。"""

    kind: RecomputeKind
    from_period: str = Field(min_length=7, max_length=7)
    to_period: str = Field(min_length=7, max_length=7)
    reason: RecomputeReason
    #: 命中的触发源（用于日志与诊断），如 ``tx.update``
    triggers: list[str] = Field(default_factory=list)
    #: 判定中直接命中的期间（供前端说明；不是区间本身）
    affected_periods: list[str] = Field(default_factory=list)
    checkpoint: RecomputeCheckpointRef = Field(default_factory=RecomputeCheckpointRef)


class RecomputeFailedAt(CamelModel):
    """失败位置：实际起止月份 + 原因码（PRD AC-8 要求可读出）。"""

    period: str = Field(max_length=7)
    reason: RecomputeReason
    #: 缝编号（1..4），失败不变量
    seam: str = ""


class RecomputeReport(CamelModel):
    """所有触发重算的写接口统一追加的出参信封（**不改变原有字段**）。

    ``kind=local`` → 前端展示「本次重算范围：YYYY-MM 至 YYYY-MM」；
    ``kind=global`` → 展示原因码对应的中文与「整本账重算」提示。
    """

    kind: RecomputeKind
    from_period: str = Field(min_length=7, max_length=7)
    to_period: str = Field(min_length=7, max_length=7)
    reason: RecomputeReason
    triggers: list[str] = Field(default_factory=list)
    affected_periods: list[str] = Field(default_factory=list)
    #: 实际重算的期间个数（``[from, to]`` 的闭区间长度）
    recomputed_periods: int = 0
    checkpoint: RecomputeCheckpointRef = Field(default_factory=RecomputeCheckpointRef)
    #: 失败时才有值；成功为 ``None``
    failed_at: RecomputeFailedAt | None = None


# ==================================================================
# 设置 ·「系统架构」只读查看页（NIH-219 / NIH-225）
# ==================================================================
#: 文档种类闭集。值由服务端固定清单决定，前端只按它选择渲染方式。
ArchitectureDocKind = Literal["markdown", "html"]
#: 逐份文档状态闭集。缺文件不删项，以状态表达（AC-5）。
ArchitectureDocStatus = Literal["available", "missing", "unavailable", "too_large"]


class ArchitectureOutlineItem(CamelModel):
    """Markdown 文档的目录项。``anchor`` 是服务端生成的稳定 HTML id。"""

    level: int = Field(ge=1, le=6)
    text: str
    anchor: str


class ArchitectureDocument(CamelModel):
    """清单里的一份文档。**不暴露文件路径**，只暴露 id 与状态。"""

    id: str
    title: str
    kind: ArchitectureDocKind
    status: ArchitectureDocStatus
    updated_at: dt.datetime | None = None
    size: int | None = None
    message: str | None = None


class ArchitectureDocumentList(CamelModel):
    """``GET /api/meta/architecture`` 的出参。``documents`` 固定 5 项、顺序固定。"""

    schema_version: int = 1
    documents: list[ArchitectureDocument]


class ArchitectureDocumentDetail(CamelModel):
    """``GET /api/meta/architecture/{docId}`` 的出参。

    ``html`` 只来自服务端对当前源文件的渲染与消毒结果；非 available 时为 ``None``。
    """

    id: str
    title: str
    kind: ArchitectureDocKind
    status: ArchitectureDocStatus
    html: str | None = None
    outline: list[ArchitectureOutlineItem] = Field(default_factory=list)
    message: str | None = None


# ==================================================================
# 系统更新
# ==================================================================
class UpdateIn(CamelModel):
    """``POST /api/system/update`` 的入参（安装新版本）。

    ``confirm`` 是显式确认位：更新会替换运行中的代码并重启进程，
    必须是**一次有意的动作**，不能由误触或重放触发。
    """

    confirm: bool = False


class RollbackIn(CamelModel):
    """``POST /api/system/rollback`` 的入参（回滚到旧版本）。

    ``version`` 省略时回滚到 ``releases/`` 里的上一个版本；
    指定时回滚到该版本 —— **本地有该目录就直接切指针（离线可用）**，
    本地没有则从 GitHub 下载那个 tag 的产物。
    """

    confirm: bool = False
    version: str | None = Field(default=None, max_length=32)
