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

> ⚠️ `taxonomy.py` 与 `settings_stats.py` **没有 `router` 变量**，`main.py` 里必须逐个
> `include_router`，否则这些接口静默消失（不报错）。

---

## 接口总览（38 条）

### meta · 元数据

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/meta` | 静态目录与预设（账户类型/交易类型/分类/币种等，供前端渲染下拉框） |
| GET | `/api/meta/cycle-preview` | 账单周期预览（账户表单即时反馈） |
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
| GET | `/api/transactions/{id}` | 详情 |
| POST | `/api/transactions` | 新增（201） |
| PATCH | `/api/transactions/{id}` | 修改 |
| DELETE | `/api/transactions/{id}` | 删除 |

### installments · 分期

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/installments` | 列表（含还款计划与汇总） |
| GET | `/api/installments/{id}` | 详情 |
| POST | `/api/installments` | 新增（201） |
| PATCH / DELETE | `/api/installments/{id}` | 修改 / 删除 |
| POST | `/api/installments/{id}/pay` | 标记某期已还（入参 `{period}`，见本文件内 `PayPeriodIn`） |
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
| GET | `/api/stats?period=year` | 统计页聚合 |
| GET | `/api/net-worth?date=` | 净资产明细 |

### fx_rates · 每日汇率中间价

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/fx-rates` | 查询中间价（可按币种 / 日期范围筛选） |
| PUT | `/api/fx-rates/{currency}/{date}` | 写入 / 更新单日中间价（upsert） |
| POST | `/api/fx-rates` | 批量写入中间价 |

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
| 加一个接口 | 本文件加路由 → `services/ledger.py`（写）或 `state.py`（读）加函数 → `schemas/contracts.py` 加入参 |
| 加一个新模块文件 | 建文件后**必须**去 `app/main.py` 的 `include_router` 列表登记 |
| 改返回结构 | 优先改 `services/serializers.py`，不要在路由里手搓字典 |
| 接口 404 | 检查 `main.py` 是否漏挂（尤其 `taxonomy` / `settings_stats` 这类多 router 模块） |
