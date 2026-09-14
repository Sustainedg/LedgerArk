# 接口层 · routers

> **HTTP 边界**：收参数 → 调服务 → 包响应。
> 这一层应当**薄到可以一眼看完**——任何超过几行的逻辑都说明它放错层了。

---

## 职责边界

**做**
- 声明路由路径、方法、状态码、Swagger 摘要
- 用 `Depends(get_repos)` 拿仓储，用 Pydantic 模型接参
- 调用 `services` 的函数
- 少数"纯读取无需编排"的接口直接查仓储并调 serializer

**不做**
- 业务校验（→ `services`）
- 金额换算（→ `domain`）
- try/except 包异常（`RepositoryError` / `NotFound` 由 `main.py` 统一处理）

---

## 文件清单

| 文件 | 导出 | 前缀 / 标签 |
| --- | --- | --- |
| `meta.py` | `router` | `/api` · meta |
| `state.py` | `router` | `/api/state` · state |
| `accounts.py` | `router` | `/api/accounts` · accounts |
| `transactions.py` | `router` | `/api/transactions` · transactions |
| `installments.py` | `router` | `/api/installments` · installments |
| `reconciliations.py` | `router` | `/api/reconciliations` · reconciliations |
| `taxonomy.py` | **`groups` / `tags` / `parties` / `currencies`**（4 个） | `/api/groups`、`/api/tags`、`/api/parties`、`/api/currencies` |
| `settings_stats.py` | **`settings_router` / `analytics_router` / `closing_router`**（3 个） | `/api/settings`、`/api`（analytics）、`/api/closings` |
| `fx_rates.py` | `router` | `/api/fx-rates` · fx-rates |
| `journal.py` | `router` | `/api/journal` · journal（**只读**：试算平衡 + 凭证明细） |
| `database.py` | `router` | `/api/db` · database（**设置 · 数据库**：切换驱动 / 试连 / 清除账本数据） |
| `positions.py` | `router` | `/api/positions` · positions（**只读**持仓读模型：数量 / 成本 / 市值 / 已实现与未实现损益） |

> ⚠️ `taxonomy.py` 与 `settings_stats.py` **没有 `router` 变量**，`main.py` 里必须逐个
> `include_router`，否则这些接口静默消失（不报错）。`settings_stats.py` 现在导出 **3 个**
> router（`settings_router` / `analytics_router` / `closing_router`），更容易漏其中一两个。

---

## 接口总览（路径 54 条 / 操作 77 个）

> 数字随代码变动：用 `python3 -c "from app.main import app; s=app.openapi()['paths']; print(len(s), sum(len([m for m in v if m in ('get','post','put','patch','delete')]) for v in s.values()))"`
> 复核，`app.routes` 不可靠（嵌套路由是 `_IncludedRouter`）。
> **最近复核：2026-09-14，确认仍为 53 / 76。**

### meta · 元数据

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/meta` | 静态目录与预设（账户类型/交易类型/分类/币种等，供前端渲染下拉框） |
| GET | `/api/meta/cycle-preview` | 账单周期预览（账户表单即时反馈） |
| GET | `/api/meta/fx-preview` | 兑币折算预览（入参 `amount`/`toAmount`；返回折本位币与 `fxGain`，正=收益负=损失；汇率与落库口径同一批函数） |
| GET | `/api/health` | 健康检查（含数据库方言信息） |

> `GET /api/db/info` **不在**本组：数据库设定相关接口已迁到 `database.py`
> （见下方 `database · 数据库设定`）。`routers/meta.py` 仍 import `db`，但只给
> `health()` 用。

### state · 账本状态

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/state` | 全量快照（含计算后的余额与净资产）——**前端首屏与每次变更后都拉它** |
| GET | `/api/state/export` | 导出整份账本 JSON |
| POST | `/api/state/import` | 导入账本 JSON |
| POST | `/api/state/reset-demo` | 重置为示例数据 |
| POST | `/api/state/clear` | ⚠️ **清空账本** |

### accounts · 账户

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/accounts` | 列表（含余额） |
| GET | `/api/accounts/{id}` | 详情（含周期与使用统计） |
| GET | `/api/accounts/{id}/statement` | 指定日期的账面余额与账单周期 |
| GET | `/api/accounts/{id}/recon-board` | **账户对账页**数据源（`on` 锚点日期，缺省今天）：周期 + 收支汇总 + 期初 / 期末余额 + 逐笔清单 + 本期对账记录 |
| POST | `/api/accounts` | 新增（201） |
| PATCH | `/api/accounts/{id}` | 修改 |
| DELETE | `/api/accounts/{id}` | 删除（关联流水保留但解除关联） |
| POST | `/api/accounts/{id}/archive` | 切换归档状态 |

### transactions · 流水

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/transactions` | 列表：筛选 + 分页 + 区间汇总（支持 `type` `currency` `q` `tagIds` `accountId`；`type` 可选 `expense`/`income`/`transfer`/`exchange`/`buy`/`sell`） |
| GET | `/api/transactions/trash` | **回收站**列表（`keyword`/`limit`/`offset`，附按类型笔数 `byType`） |
| POST | `/api/transactions/batch-delete` | 批量删除（`TransactionBatchIn`，**软删除**进回收站，单次上限 5000） |
| POST | `/api/transactions/batch-restore` | 从回收站恢复（`TransactionIdsIn`） |
| POST | `/api/transactions/batch-purge` | ⚠️ 彻底删除回收站流水（`TransactionPurgeIn`，**不可恢复**） |
| GET | `/api/transactions/{id}` | 详情 |
| POST | `/api/transactions` | 新增（201） |
| PATCH | `/api/transactions/{id}` | 修改 |
| DELETE | `/api/transactions/{id}` | 删除（**软删除**：置 `deleted_at` 进回收站） |

> ⚠️ `/trash` 与 `/batch-*` **必须声明在 `/{tx_id}` 之前**，否则 `trash` 会被当成
> 流水 id 匹配到详情路由，静默返回 404。

### installments · 分期

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/installments` | 列表（含还款计划与汇总） |
| GET | `/api/installments/{id}` | 详情 |
| POST | `/api/installments` | 新增（201） |
| PATCH / DELETE | `/api/installments/{id}` | 修改 / 删除 |
| POST | `/api/installments/{id}/pay` | 标记某期已还（入参 `{period}`；`PayPeriodIn` **内联定义在 `routers/installments.py`**，未进 `schemas`） |
| POST | `/api/installments/{id}/settle` | 一次性结清 |
| POST | `/api/installments/{id}/toggle` | 切换 active / done |

### reconciliations · 对账

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/reconciliations` | 列表（含所属账单周期）。`accountId` 只看某个账户、`status` 只看某种状态 |
| POST | `/api/reconciliations/complete` | **完成一次账单周期对账**（`ReconciliationCompleteIn`）：落逐笔核对标记（全量同步，幂等）+ 建 / 更新本期对账记录。**对账页「完成对账」的提交口** |
| GET | `/api/reconciliations/{id}` | 详情 |
| POST | `/api/reconciliations` | 新建（自动计算系统账面与差异，201） |
| PATCH / DELETE | `/api/reconciliations/{id}` | 修改 / 删除 |
| POST | `/api/reconciliations/{id}/adjust` | 按差异生成对账调整流水 |

> ⚠️ `/complete` **必须声明在 `/{recon_id}` 之前**（与 transactions 的 `/trash`、
> closings 的 `/preview` 是同一个坑）。
>
> ⚠️ 查询参数 `accountId` 是显式 `Query(alias=...)` 出来的。**裸写 `account_id`
> 会让前端发来的 `?accountId=` 被静默忽略**，接口照常 200 但返回全部账户的记录 ——
> 不报错，只是别的账户的对账记录混进来。其余列表接口的筛选走 Pydantic 模型（自带
> `to_camel`）所以没这个问题；只有这种「孤零零一个字符串参数」的地方要手动 alias。

### taxonomy · 基础目录

`groups` / `tags` / `parties` / `currencies` **四套 CRUD 形状完全一致**，
每套都是 `GET` 列表 / `POST` 新增 / `PATCH` 修改 / `DELETE` 删除。

实现是**手写的 16 个端点**而不是工厂生成：FastAPI 靠函数签名产出 OpenAPI 与入参校验，
工厂闭包会把签名退化成 `**kwargs`，接口文档与校验都会失真。形状统一靠这四段代码
彼此对齐来维持 —— 改动其中一组时，请顺带看另外三组。
列表接口会附带使用次数，删除时自动解除各处引用。

### settings_stats · 设置与统计

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / PATCH | `/api/settings` | 读取 / 更新全局设置（主题、强调色、壁纸、基准币种、结算汇率来源） |
| GET | `/api/dashboard` | 总览页聚合 |
| GET | `/api/stats?period=year` | 统计页聚合（含 `fx` 块：`gain`/`loss`/`net`/`count`/`items`，损益已并入收入/支出） |
| GET | `/api/net-worth?date=` | 净资产明细（外币按 `fx_rates` 中间价折算） |
| GET | `/api/fx-pnl?period=` | 已实现汇兑损益（`{range, totals{gain,loss,net,count}, items[]}`）——汇兑明细页数据源。`totals` 与 `detail` **只统计 `exchange` 来源**的分录，买卖差额不再混进来 |

### positions · 持仓（只读）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/positions` | 按标的聚合的持仓读模型：数量 / 累计成本 / 现价 / 市值 / 未实现与已实现损益 / 超卖 / 未配价标的。数字全由 `services/positions.py` 算好，前端只渲染 |

### closings · 月末结账

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/closings` | 结账计划：`{items[], closedPeriods[], suggestedPeriod, today, summary}`。`items` **同时含未结账的期间**（`closed=false`），前端一次画齐「哪些月有账、哪些已封存」 |
| GET | `/api/closings/preview?period=YYYY-MM` | 结账预览（**不落库**）：结转额 + 期末净资产 + `closable` / `alreadyClosed` / `earlierOpenPeriods`。与真正结账走同一段代码，不会「预览一个数、结账另一个数」 |
| POST | `/api/closings` | 执行结账（入参 `{period, note}`，201）：封存期间 + 生成结转损益凭证。响应里的 `alreadyClosed` 语义是**调用之前就已结账**，故成功时为 `false` |
| DELETE | `/api/closings/{period}` | 反结账：删除结账记录并重建分录（结转凭证随之撤销），不阻止，永远留回头路 |

> ⚠️ `/preview` **必须声明在 `/{period}` 之前**，否则 `preview` 会被当成期间去解析
> （与 transactions 的 `/trash` 是同一个坑）。
>
> 结账的**封存**是拦在写路径上的：`services/closing.assert_period_open()` 是唯一入口，
> 任何会改动某一天账务的写操作都必须先调它。漏掉一处，用户就能改到已封存的月份，
> 结账单与分录会悄悄分叉且不报错。

### fx_rates · 每日汇率中间价

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/fx-rates` | 查询中间价（可按币种 / 日期范围筛选） |
| PUT | `/api/fx-rates/{currency}/{date}` | 写入 / 更新单日中间价（upsert） |
| POST | `/api/fx-rates` | 批量写入中间价 |

### journal · 分录只读（账务口径）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/journal/trial-balance?asOf=` | 试算平衡表：逐科目借方 / 贷方合计 + 余额 + 合计行 + `balanced`。**截至某日**（`asOf` 缺省为全部）。可直接当账务健康检查 |
| GET | `/api/journal/entries?period=&limit=` | 凭证明细（日期倒序）：每张凭证的分录行 + 借贷是否配平 + 全表 `unbalanced` 计数。期初建账凭证的 `sourceType` 为 `initial` |

> 与 `settings_stats` 的分工：那边是**业务口径**（收支统计、汇兑损益），
> 这里是**账务口径**（借贷是否配平、科目余额）。两者数据同源（都读分录），
> 但回答的问题不同 —— 这里回答的是「账有没有记错」。

### database · 数据库设定

对应前端「设置 · 数据库」标签。四个接口，其中两个是**不可逆 / 需重启**的敏感操作，
所以都走了单独的确认闸，别把它们当普通 CRUD 看。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/db/info` | 数据库总览：**老字段**（`url`/`driver`/`backend`/`capabilities`，数据管理标签在用）+ `running`/`configured`/`restartRequired`/`configPath`/`configWritable`/`envLock`/`envLockHint`/`pool`/`options[]` |
| PUT | `/api/db/driver` | 切换驱动（`DatabaseSwitchIn`）。**只写配置文件，当前进程不换库** —— 响应里 `configured` 变、`running` 不变，`restartRequired=true` 就是前端弹「需要重启」的根据 |
| POST | `/api/db/test` | 试连目标库（`DatabaseSwitchIn`），**不改任何数据、不建表**。连不上也返回 200 + `ok:false` + `error`，否则页面只会看到「加载失败」 |
| POST | `/api/db/purge` | ⚠️ **清除账本数据**（`DatabasePurgeIn`，必须 `confirm=true`，否则 400）。比 `/api/state/clear` 更彻底：连币种 / 分组 / 标签 / 对象 / 汇率中间价一起清，只重建默认目录 + 系统科目 |

> ⚠️ 两个语义坑，改这块之前先看：
> 1. **切换驱动不会迁移数据**。新库如果是空文件，首次启动会建表并灌示例数据；
>    原库文件不会被删除，切回去还在。前端必须把这两件事都写进确认弹窗。
> 2. **`purge` ≠ `clear`**。`clear` 保「用户攒下来的分类体系」（币种/分组/标签），
>    `purge` 连这个也不留，回到出厂状态。两者都不可撤销，别互相顶替。
>
> `LEDGER_DB_URL` / `LEDGER_DB_DRIVER` 一旦设置就**接管**驱动选择，此时
> `PUT /api/db/driver` 会被拒（`envLock` 非空），前端据此禁用切换并说明原因 ——
> 否则用户会以为改配置文件没生效。

---

## 依赖关系

- **依赖**：`core`（`Depends`）、`schemas`（入参）、`services`（业务）、
  `repositories`（`Repositories` 类型与少量直查）、`domain`（枚举与周期，少量）
- **被依赖**：`main.py`
- **不变式**：路由层**不能** import 别的 router，也不能直接操作 Session

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一个接口 | 本文件加路由 → `services/ledger.py`（写）、`state.py`（读聚合）或 `fx.py`（汇率推算）加函数 → `schemas/contracts.py` 加入参 |
| 加一个**查询参数** | 名字必须是 camelCase：用 Pydantic 模型（自带 `to_camel`）或 `Query(alias="xxxYyy")`。**裸写 snake_case 的后果是前端 `?xxxYyy=` 被静默忽略**（200 但筛选没生效）—— 已经踩过 |
| 加一个「表单边填边看」的预览接口 | 照 `cycle-preview` / `fx-preview` 的样子做成 `GET`，**不落库**，且必须复用落库路径上的同一批函数，保证预览口径 = 落库口径 |
| 加一个会改配置 / 换库的接口 | 照 `database.py`：独立的 `APIRouter(prefix=...)`，探测类接口永远 200 + `ok` 字段，破坏性接口必须带 `confirm` 闸 |
| 加一个新模块文件 | 建文件后**必须**去 `app/main.py` 的 `include_router` 列表登记 |
| 改返回结构 | 优先改 `services/serializers.py`，不要在路由里手搓字典 |
| 接口 404 | 检查 `main.py` 是否漏挂（尤其 `taxonomy` / `settings_stats` 这类多 router 模块） |
