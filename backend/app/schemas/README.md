# 契约层 · schemas

> **请求体（入参）** 的 Pydantic v2 校验模型。
> 只管"进来的数据长什么样、合不合法"，**不管出去的 JSON**。

---

## 职责边界

**做**
- 校验并规范化请求体字段
- 把字段名从 camelCase 映射到 snake_case（自动）
- 把空字符串等脏值归一化成 `None`
- 在 Swagger `/docs` 里生成请求体示例

**不做**
- 出参整形（→ `services/serializers.py`，需精确控制形状，不用 Pydantic）
- 业务规则校验（→ `services/ledger.py`，Pydantic 只做**格式与类型**校验）

---

## 文件清单

| 文件 | 职责 |
| --- | --- |
| `contracts.py` | 全部契约模型定义（改造前的单文件 `schemas.py`） |
| `__init__.py` | 汇总导出，保持 `app.schemas` 公开面与改造前完全一致 |
| `README.md` | 本文件 |

> 对外导入名始终是 `app.schemas`，例如 `from ..schemas import TransactionIn`。

---

## 基类

| 基类 | 配置 | 用途 |
| --- | --- | --- |
| `CamelModel` | `alias_generator=to_camel`、`populate_by_name=True`、`str_strip_whitespace=True`、`extra="forbid"` | 所有入参模型的基类 |
| `PatchModel` | 继承 `CamelModel`，语义为「所有字段可选」 | PATCH 载荷基类 |

`extra="forbid"` 意味着**前端多传一个未知字段就会 422**。改前端字段名时两边必须同步。
唯一例外是 `TransactionFilterIn`——它显式覆写为 `extra="ignore"`，让前端能把流水页的筛选状态
（含 `page`/`size` 等无关字段）整份丢过来。
`PatchModel` 本身不覆写字段，具体 `*Patch` 子类把每个字段声明成 `X | None = None`；
是否"真的没传"由 `core.deps.patch_payload()`（`exclude_unset=True`）判断。

## 类型别名

| 别名 | 约束 |
| --- | --- |
| `CurrencyCode` | 1–8 字符 |
| `HexColor` | `#RGB` 或 `#RRGGBB` |
| `OptionalId` | 空字符串 → `None`（前端下拉框常传 `""` 表示"不选"） |
| `TxType`（含 `exchange`、`buy`、`sell`） / `Interval` / `ReconStatus` / `InstStatus` / `Theme` | `Literal` 枚举 |
| `CostMethod`（`wavg` / `fifo`） | 持仓成本结转方法；合法值由 `domain/cost_basis.METHODS` 定义，加方法时两处一起改 |
| `PeriodCode` | 会计期间 `YYYY-MM`（`^\d{4}-(0[1-9]\|1[0-2])$`，拒绝 `2026-13` 这类非法月份） |

## 模型清单

| 资源 | 新增 | 修改（PATCH） |
| --- | --- | --- |
| 账户 | `AccountIn` | `AccountPatch` |
| 分组 | `GroupIn` | `GroupPatch` |
| 标签 | `TagIn` | `TagPatch` |
| 交易对象 | `PartyIn` | `PartyPatch` |
| 币种 | `CurrencyIn` | `CurrencyPatch` |
| 流水 | `TransactionIn`（含 `rate`、`toAmount`） | `TransactionPatch` |
| 流水批量 / 回收站 | `TransactionFilterIn`（按条件整批，与 GET 查询参数同构，`extra="ignore"`）、`TransactionBatchIn`（`ids` 或 `filter` 二选一，`filter` 优先）、`TransactionIdsIn`（只按 ID）、`TransactionPurgeIn`（`ids` 或 `all=true`） | — |
| 对账 | `ReconciliationIn`、`ReconciliationCompleteIn`（账户对账页的提交体：`accountId` + `cycleStart`/`cycleEnd` + `transactionIds` **全量**已勾选 + 可选 `statementBalance`；`cycleEnd` 早于 `cycleStart` 由 `field_validator` 拦成 422） | `ReconciliationPatch` |
| 分期 | `InstallmentIn` | `InstallmentPatch` |
| 设置 | `WallpaperIn` | `SettingsPatch`（含 `settlementRateSource`、`costMethod`） |
| 月末结账 | `PeriodClosingIn`（`period` + 可选 `note`；**没有 Patch** —— 改备注属于反结账后重新结账） | — |
| 汇率中间价 | `FxRateIn` | `FxRatePatch` |
| 数据库设定 | `DatabaseSwitchIn`（`driver: DbDriver`，用于切驱动与试连两个接口）、`DatabasePurgeIn`（`confirm: bool = False`，**缺省即拒绝**） | — |
| 账本导入 | `StateImportIn` | — |

> `DbDriver = Literal["sqlite", "postgresql"]` 是驱动名的**唯一合法集合**：
> 传 `mysql` 会在契约层就被挡成 422，不必让服务层再去写一遍白名单校验。
> 加一款新数据库时，这里和 `services/database.py` 的 `DRIVERS` 要一起改。
>
> `DatabasePurgeIn` 的 `confirm` 默认 `False` 是有意的：清库这种不可逆操作，
> **漏传参数必须等于拒绝**，而不是等于执行。

---

## 两条约定

1. **字段名对前端用 camelCase**，由 `alias_generator` 自动转换，
   与迁移前的 `app.js` 数据结构一致，**前端不需要做任何字段映射**。

2. **金额 / 汇率输入用 `Decimal`**
   既接受 JSON 数字也接受字符串；由服务层统一转成整数最小单位入库，杜绝浮点误差。

---

## 依赖关系

- **依赖**：无内部依赖（仅 `pydantic` + 标准库）
- **被依赖**：`routers`

---

## ⚠️ 新增模型时必须登记

`__init__.py` 是显式导出清单。在 `contracts.py` 里定义完模型后，
**还要把它加进 `__init__.py` 的 import 与 `__all__`**，否则
`from ..schemas import NewThing` 会 `ImportError`。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 给现有接口加一个可选字段 | 对应 `*In` 加字段（PATCH 记得同步 `*Patch`） |
| 加一个新的写接口的入参 | `contracts.py` 加 `XxxIn` → 登记 `__init__.py` → 路由引用 |
| 加一层格式校验 | 用 `Annotated[str, Field(pattern=...)]` 或类型别名，**不要**在这里写业务规则 |
| 前端传的字段名对不上 | 检查 `alias_generator=to_camel`，或前端字段是否真的是 camelCase |
