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
| `CurrencyCode` | **标的代码**：1–24 字符，`^[A-Za-z0-9][A-Za-z0-9._:-]*$`（首字符必须是字母或数字，允许 `.` `_` `-` `:`）。写成 `SH.600519` / `SH600519.SS` / `0700.HK` / `AAPL` 这类真实代码都合法；**曾经限死 8 字符**，把最普通的 `SH.600519` 挡在门外且报错像是用户输错。列宽须与 `db/models.py` 的 `String(24)` 一致 |
| `HexColor` | `#RGB` 或 `#RRGGBB` |
| `OptionalId` | 空字符串 → `None`（前端下拉框常传 `""` 表示"不选"） |
| `TxType`（含 `exchange`、`buy`、`sell`） / `Interval` / `ReconStatus` / `InstStatus` / `Theme` / `ReturnMethod`（`cumulative` / `xirr` / `twr`） / `GainColor`（投资涨跌：`green` 绿涨红跌 / `red` 红涨绿跌） / `IncomeExpenseColor`（收支金额：`green` 绿收红支 / `red` 红收绿支） / `InstallmentKind`（`payment` / `depreciation`） | `Literal` 枚举 |
| `InstrumentKindCode` | 1–16 字符；**刻意不是 `Literal`** —— 合法值由 `instrument_kinds` 目录（用户可在设置页增删改）决定，写死枚举会让「自己新建的类型」一选就 422。真正的校验在 `ledger._assert_known_kind()` |
| `CostMethod`（`wavg` / `fifo`） | 持仓成本结转方法；合法值由 `domain/cost_basis.METHODS` 定义，加方法时两处一起改 |
| `PeriodCode` | 会计期间 `YYYY-MM`（`^\d{4}-(0[1-9]\|1[0-2])$`，拒绝 `2026-13` 这类非法月份） |
| 待办规则的三套参数 | **`params` 收 `dict[str, Any]`、不直接用这三个类** —— 它们由**契约层**按 `conditionType` 分派后强校验（`TodoRuleCreate._validate_params_by_type` / `TodoRulePatch._validate_params_if_present` + 分派表 `_RULE_PARAMS_SCHEMAS`，脏 `params` **直接 422**，不必等服务层）。`ThresholdParamsSchema`（`accountId` + `operator`（`lt`/`gt`/`lte`/`gte`）+ `thresholdMinor` + `currency`）、`FrequencyParamsSchema`（`category` / `txType` 可选 + `window`（`week`/`month`/`quarter`/`year`）+ `metric`（`count`/`amount`）+ `operator`（**只有 `gt`/`gte`**）+ `threshold`）、`ScheduleParamsSchema`（`sourceType`（`installment`/`recurring`/`closing`）+ `leadDays` + `overdueOnly`）。⚠️ 判别符是 **`conditionType` 而不是 `type`** —— 契约层用 `Literal` 钉死三选一，服务层再按它选校验器 |
| `TodoPriority` | `Literal[1, 2, 3]`（1 紧急 / 2 普通 / 3 低）—— 与 `db.models.Todo.priority` 同一套值 |
| `TodoRefType` | `account` / `category` / `installment` / `recurring` / `closing` / **`none`**。跳转目标的类型判别符，**多态关联不建外键** |
| `LedgerKind` | `personal` / `team` / `enterprise`。⚠️ **当前实现**：`routers/ledgers.py::create_ledger` 只放行 `personal` / `enterprise`，`team` 因组织创建入口未落地而**直接 400**；`enterprise` 也暂以个人身份持有（`org_id = NULL`），**全库没有任何 `org_id` 校验** —— 契约层只管这三个字面量合法 |
| `LedgerMemberRole` | `owner` / `admin` / `write` / `read`（**从高到低**，成员权限判据） |
| `WardrobeSlot` | `top` 上装 / `bottom` 下装 / `coat` 外套 / `shoes` 鞋子 / `accessory` 配饰（**服装拆成上装 + 下装 + 外套三个槽位**）。⚠️ **这里刻意保留 `Literal`**（与 `InstrumentKindCode` 的松绑取舍相反）：五个槽位是**模块定义的固定枚举**，不是用户可增删的目录项 —— 用户自建的是槽位下的**类型**（`WardrobeTypeIn`） | 
| `WardrobeSeason` | `spring` / `summer` / `autumn` / `winter`（季节多选的合法值，同样是固定枚举） |
| `WardrobeStatus` | `in_use` 在穿 / `idle` 闲置 / `retired` 已淘汰 |
| `AssetStatus` | `in_use` 在用 / `idle` 闲置 / **`disposed` 已处置** —— ⚠️ 与 `WardrobeStatus` 的 `retired` **刻意用不同的词**：衣柜是「淘汰」，资产是「已处置」（卖掉/报废），语义不同 |

## 模型清单

| 资源 | 新增 | 修改（PATCH） |
| --- | --- | --- |
| 认证 | `UserRegisterIn`（`username` / `password` + 可选 `displayName`；`username` 走 `^[A-Za-z0-9_-]+$`）、`UserLoginIn`（`username` / `password`） | `UserPatch`（`username` / `displayName` / `password` 均可选；改 `username` 会查重，重名 409） |
| 用户管理（**仅管理员**，整组接口） | `UserCreateIn`（管理员建号：`username` / `password` / `displayName` / `isAdmin`） | `UserStatusPatch`（**只改 `isActive` 一个字段** —— 禁启用与改资料是两种操作，不该混在一个 PATCH 里）、`UserAdminPatch`（管理员改他人资料：`displayName` / `isAdmin` / `mode` / `isActive` / `module_permissions`，全可选 PATCH 语义；`module_permissions` 传 `null` 清空、`{}` 不限制、`{mid: bool}` 精细化授权） |
| 账户 | `AccountIn`（含 `parentId` 科目树父指针、**可选 `nature` 五大会计要素**、**可选 `currencies` + `initialBalances`（多币种钱包，见下）**） | `AccountPatch`（同上；`nature` 缺省不动，改了会连带改挂到新性质的根科目下；`currencies` 表示**最终的币种集合**，服务端做差量） |
| 分组 | `GroupIn` | `GroupPatch` |
| 标签 | `TagIn` | `TagPatch` |
| 交易对象 | `PartyIn` | `PartyPatch` |
| 币种 / 标的 | `CurrencyIn`（含 `kind`，缺省 `currency`） | `CurrencyPatch`（含 `kind`） |
| 标的类型目录 | `InstrumentKindIn`（`code` 是主键 + `name` + `unit`（数量单位，留空 = 不提单位）+ `sort`） | `InstrumentKindPatch`（**不收 `code`**，只改 `name` / `unit` / `sort`；改 `unit` 会重建分录 —— 它被写进凭证摘要） |
| 流水 | `TransactionIn`（含 `rate`、`toAmount`、`instrument`、`instrumentKind`、`instrumentName`） | `TransactionPatch` |
| 流水批量 / 回收站 | `TransactionFilterIn`（按条件整批，与 GET 查询参数同构，`extra="ignore"`）、`TransactionBatchIn`（`ids` 或 `filter` 二选一，`filter` 优先）、`TransactionIdsIn`（只按 ID）、`TransactionPurgeIn`（`ids` 或 `all=true`） | — |
| `VoucherLineIn` | 凭证的一行（企业模块）：`accountId` / `direction`(debit\|credit) / `amount`(>0，方向由借贷表达) / `currency`+`rate`(外币行可选，缺省当日中间价) / `summary` |
| `VoucherIn` | 借贷记账凭证（企业模块「记一笔」）：`lines`(≥2 且两侧都有) + `date`/`time` + `note` + `partyId` + `tagIds`。借贷合计按本位币相等在服务层校验 |
| `InvoiceIn` | 发票录入（企业模块）：`kind`(sales\|purchase\|expense) + `invoiceNumber`/`invoiceCode` + `issueDate` + `partyId` + 金额三段式(`amount`+`taxAmount`=`totalAmount`，给了`taxRate`自动算) + `accountId`/`transactionId`(可选关联) + `category` + `status` + `note` |
| `InvoicePatch` | 发票编辑（企业模块）：所有字段可选的部分更新 |
| 对账 | `ReconciliationIn`、`ReconciliationCompleteIn`（账户对账页的提交体：`accountId` + `cycleStart`/`cycleEnd` + `transactionIds` **全量**已勾选 + 可选 `statementBalance`；`cycleEnd` 早于 `cycleStart` 由 `field_validator` 拦成 422） | `ReconciliationPatch` |
| 分期 | `InstallmentIn`、**`PayPeriodIn`**（**记一期 / 计提一期共用同一个契约** —— 只有一个 `period` 字段：要记第几期。⚠️ **不要**在它里面找金额 / 日期，金额与日期来自 `InstallmentIn` 那一侧的计划数据。2026-10-10 起多两个**可选**字段 `principal` / `fee` = 按银行账单填的**实际金额覆盖**（`ge=0`，不传就用计划值）；负数在契约层就 422，服务层只管「本金不得超额」这类业务越界） | `InstallmentPatch`、**`PeriodAmountIn`**（单期金额：`principal` / `fee` 都可选，**不传的腿沿用推算值**。同一个端点按「该期有没有流水」分流 —— 已记账改流水、未记账写覆盖值）、**`CalibrationIn`**（口径校准：`periods` 选拟合依据的期号 + `dryRun` 只试算不落库）、**`SettleIn`**（提前结清：`amount` = 银行实际结清金额，`gt=0` 可选，不传按计划余额算。结清额与计划余额差几分到几元是常态 —— 违约金 / 结算日利息，所以必须能填真值） |
| 定期交易（可关停） | `RecurringIn`（`txType` 三选一 + `amountMinor` + `interval`（多出 `weekly` / `yearly`）+ `nextDate` + **`periods`（0 = 无限期）**） | `RecurringPatch` |
| 收入分摊（可关停） | `IncomeShareIn`（**三个科目 id 全必填**：`accountId` 收款（资产）/ `liabilityAccountId` 合同负债（负债）/ `incomeAccountId` 目标收入（收入），性质由服务层查库校验；+ `totalAmount` + `periods`（1..600）+ `startDate`（**第 1 期**）+ `receivedAt`（**收款日，与首期分摊日刻意分开**）） | `IncomeSharePatch`（**只有 `name` / `partyId` / `note`** —— 金额、期数、三个科目、起始日一律不给改：已执行的期次是既成事实，改了会让合同负债余额与合同对不上且没有任何流水能解释这个差额。要调整请终止后重建） |
| 收入分摊 · 执行 / 终止 | `IncomeShareTerminateIn`（`refund` **默认 `false`** —— 终止本身不动钱，退款是另一个独立决定，默认 true 等于系统替用户把钱付出去；+ `note` 写进退款凭证摘要）、`IncomeShareExecuteIn`（`period` **留空 = 执行最早那个未执行的期次**，这正是「手动立即执行本期」要的语义 —— 取「今天对应的那一期」在提前结账时取不到） | — |
| 待办任务（可关停） | `TodoCreate`（`title` / `priority`（1 紧急 / 2 普通 / 3 低）/ `note` / **`dueDate` + `dueTime`（到期判定的唯一依据 —— `dueTime` 可空，不填按当天 09:00 兜底，口径在 `notify.effective_remind_at`）** / `refType` + `refId`（**多态跳转目标，不建外键**）） | `TodoPatch`（同字段全可选） |
| 待办规则（可关停） | `TodoRuleCreate`（`name` + **`conditionType` 三选一判别符** + `params` 原始 dict）、**`TaskTemplateSchema`**（派生任务模板：`title` 占位符模板 + `priority`） | `TodoRulePatch` |
| 附件 / 对象存储 | `AttachmentBindIn`（`fileKey` + `fileName` / `mimeType` / `sizeBytes` + `refType` + `refId`）、`StorageConfigIn`（写 `config.yaml`：`engine` + 各厂商凭据。⚠️ **当前进程不换引擎**，只写配置）、`StorageTestIn`（连通性测试：**不写配置、不传文件**） | — |
| 多账本（**核心常驻**） | `LedgerCreateIn`（`name` / **`kind`（`personal` / `team` / `enterprise`，服务层校验语义约束）** / `baseCurrency` / `description` / `icon`）、`LedgerMemberAdd`（**按 `username` 加人**，不是 user_id —— 前端只有用户名） | `LedgerPatch`（只 `name` / `description` / `icon` / `isArchived` —— ⚠️ **不收 `baseCurrency`**：账本已有流水后换本位币会让历史分录的汇率失去意义）、`LedgerMemberPatch`（**只 `role` 一个字段**：`owner` / `admin` / `write` / `read`） |
| 电子衣柜（可关停） | `WardrobeItemIn`（`slot` / `typeId` / `name` 可空 / `material` / `seasons` 多选 / `storageLocation` / `status` / `note`；**没有金额字段** —— 入手价随相册化重构移除）、`WardrobeTypeIn`（`name` / `slot` / `sort`）、`WardrobeOutfitIn`（`name` / `topItemId` / `bottomItemId` / `shoesItemId` / `coatItemId` / `note` —— 四位置各位置可空，槽位一致性由服务层校验；`accessoryItemIds` 可选配饰 0~N，每件必须 slot=accessory；`seasons` 适用季节 0~N，白名单校验）、`WardrobeSettingsPatch`（衣柜专属设置：`wardrobePhotoSize`（256~2000，统一为正方形白底边长）/ `wardrobePhotoMatting`（上传自动抠图开关）/ `wardrobeOutfitOrder`（陈列框格子顺序，五键全排列；也可直接传列表，服务层归一成逗号串）） | `WardrobeItemPatch`、`WardrobeTypePatch`、`WardrobeOutfitPatch` |
| 资产管理（可关停） | `AssetCategoryIn`（`name` / `icon` / `color` / `sort` —— **分类是可自建的真表**，同用户下重名 400）、`AssetItemIn`（**`categoryId` 必填** —— 服务层校验它属于当前作用域；另有 `status`（`in_use` / `idle` / **`disposed` 已处置**，与衣柜的 `retired` 刻意不同）/ `acquiredAt` / `price` / `location` / `identifier`） | `AssetCategoryPatch`、`AssetItemPatch`、`AssetLinkRuleIn` / `AssetLinkRulePatch` / `AssetLinkRuleCondition`（关联规则：**条件行** = 主体（标签 / 标题 / 分类 / 交易对象）· 操作符（包含 / 等于 / 不等于 / 不包含）· 值，行间由 `logic` 定「同时满足 / 满足一条」，且至少要有一个条件） |
| 资产管理 · 附件分组 / 回收站 | `AssetAlbumIn`（新建分组：`name` / `icon` / `sort`；**仅新建资产时**多一个前端临时键 `tmpKey`，资产保存后再用 `/rebind` 换成真实分组 id）、`AssetAlbumPatch`（改名 / 改图标 / 改排序）、`AssetPurgeIn`（`ids` 或 `all=true`，彻底删除回收站资产） | — |
| 设置 | `WallpaperIn` | `SettingsPatch`（**28 个可选字段**，覆盖核心设置与 4 个模块的设置：`settlementRateSource` / `costMethod` / `returnMethod` / `gainColor` / `incomeExpenseColor` / `investmentGroupIds` / `reportsPanels` / `notifyBark*` / `wardrobe*`…）。🚨 **一次 PATCH 会写向两张表、由服务层按归属分派**（2026-10-21 起）：核心字段 → 用户级 `settings`；模块键 → 本账的 `ledger_settings.module_settings`。见 `services/module_settings.py::owner_of`。⚠️ **不含 `accountingStandard`**：准则只能在建账本时经 `LedgerCreateIn` 选定，之后不可变更（0032 迁移删掉了原字段与它写向的那份镜像列） |
| 月末结账 | `PeriodClosingIn`（`period` 校验 `YYYY-MM`；`note` 去首尾空白、最长 200 字；可选 `previewToken` 回传预览令牌，用于 `409 preview_stale`） | —（**没有 Patch**：改备注属于反结账后重新结账） |
| 汇率中间价 | `FxRateIn` | `FxRatePatch` |
| 数据库设定（系统设置） | `DatabaseSwitchIn`（`driver: DbDriver`，用于切驱动与试连两个接口）、`DatabasePurgeIn`（`confirm: bool = False`，**缺省即拒绝**） | — |
| 模块管理 | `ModuleSwitchIn`（`name: str` + `enabled: bool`，`PUT /api/modules` 的入参） | — |
| 账本导入 | `StateImportIn` | — |

| 增量重算（**核心常驻**） | `RecomputeScope`（范围判定：`kind`（local / global）+ `fromPeriod` / `toPeriod` + `reason`（12 个原因码）+ `triggers` + `affectedPeriods` + `checkpoint`）、`RecomputeReport`（所有触发重算的写接口统一追加的出参信封，**不改变原有字段**）、`RecomputeFailedAt`（失败位置：`period` + `reason` + `seam`）、`RecomputeCheckpointRef`（本次实际使用的快照 `period` + `status`（valid / rebuilt / absent）） | — |

| 系统架构只读页（设置 · 系统信息） | 出参契约（不是请求体）：`ArchitectureDocumentList`（`schemaVersion` + 固定 5 项 `documents`）、`ArchitectureDocument`（`id` / `title` / `kind` / `status` / `updatedAt` / `size` / `message`）、`ArchitectureDocumentDetail`（单份 `html` + `outline`）、`ArchitectureOutlineItem`（`level` / `text` / `anchor`）；闭集 `ArchitectureDocKind`（markdown / html）与 `ArchitectureDocStatus`（available / missing / unavailable / too_large）。⚠️ **不暴露文件路径**，未知 `docId` 由路由返回 404 | — |

### 账户契约的两种姿势

同一个 `AccountIn` 有两种写法，**带不带 `currencies` 决定走哪条路**：

* **单科目**（收支分类、老客户端）：写 `currency` + `initialBalance` +
  `parentId`/`nature`，建出来就是一条科目；
* **钱包（多币种资金账户）**：写 `currencies: ["CNY", "USD"]` +
  `initialBalances: {"CNY": 5000, "USD": 200}`，服务端建一个不装钱的母账户，
  再为每个币种建一个叶子子账户 —— 底层 N 条科目、界面上聚合成一张卡。
  详见 `docs/核心/分类与账户统一模型.md` 第九章。

`initialBalances` 的键是币种代码（服务端统一大写），未出现的币种表示期初为 0；
**不传 `initialBalances` 但传了 `initialBalance`** 时，后者归属到第一个币种。
`AccountPatch.currencies` 是**最终的币种集合**（差量在服务端算），删掉一个有流水
或期初的币种会被明确拒绝（400），而不是静默丢数据。

> `DbDriver = Literal["sqlite", "postgresql"]` 是驱动名的**唯一合法集合**：
> 传 `mysql` 会在契约层就被挡成 422，不必让服务层再去写一遍白名单校验。
> 加一款新数据库时，这里和 `services/database.py` 的 `DRIVERS` 要一起改。
>
> `DatabasePurgeIn` 的 `confirm` 默认 `False` 是有意的：清库这种不可逆操作，
> **漏传参数必须等于拒绝**，而不是等于执行。
>
> **买 / 卖走同一个 `TransactionIn`，但入参形状是特化的**（`type` 为 `buy` / `sell` 时）：
> 只收 `accountId`（**资金账户**）+ `instrument`（**标的代码，可手输**）+ `qty` / `price` / `amount`（+ 可选 `fee`），
> **不传 `toAccountId`** —— 持仓科目由 `services/ledger.py::_resolve_instrument_account` 按标的代码自动解析/创建，
> 前端不感知、不可见。回参则用 `fundAccountId`（资金腿）+ `instrument` 描述，持仓科目不会出现在 `accountId` 位置上。
> 编辑（PATCH）卖出时同样只传资金账户，服务层会把持仓腿还原回资金腿。
>
> 代码是手输的，于是多出两个**只在「标的首建」时被采纳**的字段：
> `instrumentKind`（标的类型代码，必须是 `instrument_kinds` 目录里的一个；
> 不传则沿用该标的已注册的类型，新标的不传按 `currency` 处理）与
> `instrumentName`（新标的的名称，缺省用代码兜底）。
> 标的**已注册**时这两个字段一律被忽略 —— 以注册表为准，避免「记一笔流水顺手把已有标的改了名 / 改了类型」。
> 首建与流水写入在**同一个事务**里（`ledger.register_instrument`），流水写失败不会留下一只孤儿标的。
>
> 标的类型代码（`kind`）在落库时**冗余快照到流水上**：标的的类型日后可以被改，
> 而流水要记住「当时那一笔是什么类型」，否则改一次标的类型就会把历史流水的归类一起改写。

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
| 系统更新 | 请求体契约：`UpdateIn`（`confirm` —— 安装新版本前的显式确认）、`RollbackIn`（`confirm` + `version`，`version` 省略表示回滚到 `releases/` 里的上一个版本；本地有该版本目录时直接切指针、不联网，本地没有则从 GitHub Release 下载） | — |
