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
| `settings_stats.py` | **`settings_router` / `analytics_router`**（2 个） | `/api/settings`、`/api`（analytics） |
| `fx_rates.py` | `router` | `/api/fx-rates` · fx-rates |
| `journal.py` | `router` | `/api/journal` · journal（**只读**：试算平衡 + 凭证明细） |

> ⚠️ `taxonomy.py` 与 `settings_stats.py` **没有 `router` 变量**，`main.py` 里必须逐个
> `include_router`，否则这些接口静默消失（不报错）。

---

## 接口总览（路径 45 条 / 操作 67 个）

> 数字随代码变动：用 `python -c "from app.main import app; s=app.openapi()['paths']; print(len(s), sum(len([m for m in v if m in ('get','post','put','patch','delete')]) for v in s.values()))"`
> 复核，`app.routes` 不可靠（嵌套路由是 `_IncludedRouter`）。

### meta · 元数据

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/meta` | 静态目录与预设（账户类型/交易类型/分类/币种等，供前端渲染下拉框） |
| GET | `/api/meta/cycle-preview` | 账单周期预览（账户表单即时反馈） |
| GET | `/api/meta/fx-preview` | 兑币折算预览（入参 `amount`/`toAmount`；返回折本位币与 `fxGain`，正=收益负=损失；汇率与落库口径同一批函数） |
| GET | `/api/health` | 健康检查（含数据库方言信息） |
| GET | `/api/db/info` | 当前数据库后端与能力 |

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
| POST | `/api/accounts` | 新增（201） |
| PATCH | `/api/accounts/{id}` | 修改 |
| DELETE | `/api/accounts/{id}` | 删除（关联流水保留但解除关联） |
| POST | `/api/accounts/{id}/archive` | 切换归档状态 |

### transactions · 流水

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/transactions` | 列表：筛选 + 分页 + 区间汇总（支持 `type` `currency` `q` `tagIds` `accountId`） |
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
| GET | `/api/reconciliations` | 列表（含所属账单周期） |
| GET | `/api/reconciliations/{id}` | 详情 |
| POST | `/api/reconciliations` | 新建（自动计算系统账面与差异，201） |
| PATCH / DELETE | `/api/reconciliations/{id}` | 修改 / 删除 |
| POST | `/api/reconciliations/{id}/adjust` | 按差异生成对账调整流水 |

### taxonomy · 基础目录

`groups` / `tags` / `parties` / `currencies` **四套 CRUD 形状完全一致**，
由一组工厂函数生成，每套都是 `GET` 列表 / `POST` 新增 / `PATCH` 修改 / `DELETE` 删除。
列表接口会附带使用次数，删除时自动解除各处引用。

### settings_stats · 设置与统计

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / PATCH | `/api/settings` | 读取 / 更新全局设置（主题、强调色、壁纸、基准币种、结算汇率来源） |
| GET | `/api/dashboard` | 总览页聚合 |
| GET | `/api/stats?period=year` | 统计页聚合（含 `fx` 块：`gain`/`loss`/`net`/`count`/`items`，损益已并入收入/支出） |
| GET | `/api/net-worth?date=` | 净资产明细（外币按 `fx_rates` 中间价折算） |
| GET | `/api/fx-pnl?period=` | 已实现汇兑损益（`{range, totals{gain,loss,net,count}, items[]}`）——汇兑明细页数据源 |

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
| 加一个「表单边填边看」的预览接口 | 照 `cycle-preview` / `fx-preview` 的样子做成 `GET`，**不落库**，且必须复用落库路径上的同一批函数，保证预览口径 = 落库口径 |
| 加一个新模块文件 | 建文件后**必须**去 `app/main.py` 的 `include_router` 列表登记 |
| 改返回结构 | 优先改 `services/serializers.py`，不要在路由里手搓字典 |
| 接口 404 | 检查 `main.py` 是否漏挂（尤其 `taxonomy` / `settings_stats` 这类多 router 模块） |
