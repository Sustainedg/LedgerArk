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
| `installment.py` | `router` | `/api/installments` · installments（**可关停** —— `config.yaml` 的 `modules.installment`，经 `module_runtime` 注册） |
| `depreciation.py` | `router` | `/api/depreciations` · depreciations（**可关停** —— `config.yaml` 的 `modules.depreciation`） |
| `recurring.py` | `router` | `/api/recurring` · recurring（**可关停** —— `config.yaml` 的 `modules.recurring`，经 `module_runtime` 注册） |
| `reconciliations.py` | `router` | `/api/reconciliations` · reconciliations |
| `taxonomy.py` | **`groups` / `tags` / `parties` / `currencies` / `instrument_kinds`**（5 个） | `/api/groups`、`/api/tags`、`/api/parties`、`/api/currencies`、`/api/instrument-kinds` |
| `settings_stats.py` | **`settings_router` / `analytics_router` / `closing_router`**（3 个） | `/api/settings`、`/api`（analytics）、`/api/closings` |
| `fx_rates.py` | `router` | `/api/fx-rates` · fx-rates |
| `journal.py` | `router` | `/api/journal` · journal（**只读**：试算平衡 + 凭证明细） |
| `database.py` | `router` | `/api/db` · database（**设置 · 存储与数据**：切换驱动 / 试连 / 清除账本数据） |
| `modules.py` | `router` | `/api/modules` · modules（**设置 · 模块管理**：模块清单 + 启用 / 停用。⚠️ 与 `database.py` 相反 —— 它**本进程立刻生效**） |
| `positions.py` | `router` | `/api/positions` · positions（**只读**持仓读模型：数量 / 成本 / 市值 / 已实现与未实现损益） |
| `investment.py` | `router` | `/api/investment` · investment（**投资模块**读模型：范围 / 持仓 / 现金 / 分析 / 收益率 / 已实现 / 待实现；**可关停** —— `config.yaml` 的 `modules.investment=false` 时本路由**不注册**） |
| `ai_panel.py` | `router` | `/api/ai_panel` · ai_panel（**AI 动态分析面板**：读面板状态 / 面板增删改 / `POST /chat` 走 LLM / `PUT` + `DELETE /panels/{id}/layout` 存布局 / `POST /widget_data` 刷新单组件；**可关停** —— `modules.ai_panel` 为假时不注册。⚠️ 它是**唯一带 `async def`** 的路由模块（`/chat` 要 `await` LLM），同时也是**唯一在路由层实现 `DataResolver`** 的地方 —— 模块层不许 import 别的功能模块，取数靠注入，见 [modules/ai_panel/README.md](../modules/ai_panel/README.md)） |
| `auth.py` | `router` | `/api/auth` · auth（**认证**：`setup-status` / `register` / `login` / `me`（GET + PUT）/ `avatar`。**与 `users.py` 一样直接 `session.execute()` 查 `User`** —— 账号本身不走仓储层的 `user_id` scope） |
| `users.py` | `router` | `/api/users` · users（**用户管理**：列表 / 建用户 / 禁启用 / 删除。**整组 `Depends(require_admin)`**，非管理员 403；删除是**级联硬删**该用户的全部 per-user 数据） |

> ⚠️ `taxonomy.py` 与 `settings_stats.py` **没有 `router` 变量**，`main.py` 里必须逐个
> `include_router`，否则这些接口静默消失（不报错）。`settings_stats.py` 现在导出 **3 个**
> router（`settings_router` / `analytics_router` / `closing_router`），更容易漏其中一两个。

---

## 接口总览（路径 103 条 / 操作 144 个）

> 数字随代码变动：用 `python3 -c "from app.main import app; s=app.openapi()['paths']; print(len(s), sum(len([m for m in v if m in ('get','post','put','patch','delete')]) for v in s.values()))"`
> 复核，`app.routes` 不可靠（嵌套路由是 `_IncludedRouter`）。
> **最近复核：2026-10-04，实测 103 / 144**（58 / 83 → 59 / 84 是**收益率明细表**
> `GET /api/investment/returns/series` —— 它单独开一条路径不是为了「拆接口」，
> 而是因为**必须按页取数**：明细表逐日展开有上千行，而每一行都要独立回放一次组合估值，
> 塞进那个「一次给全」的聚合接口就等于让分页只省前端渲染、不省数据库；
> 59 / 84 → 60 / 86 是**模块管理**的 `GET` + `PUT /api/modules`，
> 它同时是设置页「模块管理」标签能把开关做成**热切换**的根据；
> 60 / 86 → 64 / 91 是**认证** `auth.py` 的 5 个端点（`/api/auth/setup-status`、
> `/api/auth/register`、`/api/auth/login`、`/api/auth/me` GET + PUT）——「多用户」落地；
> 64 / 91 → 68 / 96 是**用户管理 + 头像**：`users.py` 的 4 条路径 / 4 个操作
> （`GET` + `POST /api/users`、`PATCH /api/users/{id}/status`、`DELETE /api/users/{id}`）
> ＋ `POST /api/auth/avatar` 1 条路径 / 1 个操作）；
> 68 / 96 → 72 / 103 是**折旧模块**：`depreciation.py` 的 4 条路径 / 7 个操作
> （`GET` + `POST /api/depreciations`、`GET` / `PATCH` / `DELETE /api/depreciations/{id}`、
> `POST /api/depreciations/{id}/accrue`、`POST /api/depreciations/{id}/toggle`）；
> 72 / 103 → 75 / 107 是**AI 动态分析面板**：`ai_panel.py` 的 3 条路径 / 4 个操作
> （`GET /api/ai_panel`、`POST /api/ai_panel/chat`、`PUT /api/ai_panel/layout`、
> `DELETE /api/ai_panel/layout`）。
> 75 / 107 → 81 / 114 是**AI 面板多面板重构**：`ai_panel.py` 从 3 条路径 / 4 个操作长到
> 9 条路径 / 11 个操作（净 +6 路径 / +7 操作）—— 旧的 `PUT` / `DELETE /api/ai_panel/layout`
> **让位给面板级路径后被删掉**（不是改名），并新增 7 条：
> `POST /api/ai_panel/panels`、`PUT` / `DELETE /api/ai_panel/panels/{id}`、
> `PUT /api/ai_panel/panels/{id}/layout`、`PUT /api/ai_panel/panels/{id}/time_range`、
> `DELETE /api/ai_panel/panels/{id}/widget_pool`、
> `DELETE /api/ai_panel/panels/{id}/widget_pool/{widget_id}`、
> `POST /api/ai_panel/widget_data`。
> 81 / 114 → 89 / 125 是**定期交易模块**：`recurring.py` 的 5 条路径 / 8 个操作
> （`GET` + `POST /api/recurring`、`GET` / `PATCH` / `DELETE /api/recurring/{id}`、
> `POST /api/recurring/{id}/pause`、`POST /api/recurring/{id}/resume`、
> `POST /api/recurring/{id}/skip`）—— 排期引擎 + 后台调度器全量落地。
> 89 / 125 → 103 / 144 是**待办与提醒模块**：`todo.py` 的 14 条路径 / 19 个操作
> （任务 CRUD 8 条 + 通知 4 条 + 规则引擎 6 条，含 complete/cancel/reopen/enable/disable/test）。
> ⚠️ 这一节的路径名 2026-09-30 逐条对过 `routers/ai_panel.py` —— 旧版这里写的
> `PATCH .../panels/{id}`、`PUT/DELETE /api/ai_panel/widgets`、`PUT /api/ai_panel/time-range`
> **都不存在**（实际是 `PUT`、`.../widget_pool`、`.../time_range`）。
> **错值标着「实测」，比没写复核注更危险**。改标题里的数请连带重跑一次本节命令）。
>
> ⚠️ **这两个数是「全模块开启态」**：**五个**可关停模块（投资 / 分期 / 折旧 / 定期 / AI 分析）任一关停
> 都会让对应路径从运行期路由表里整段摘掉。逐组合实测（2026-10-04）：
>
> | 关停 | 实测得到 |
> | --- | --- |
> | 投资（2 条路径 / 2 个操作） | 87 / 123 |
> | 分期（5 条 / 8 个） | 84 / 117 |
> | 折旧（4 条 / 7 个） | 85 / 118 |
> | 定期（5 条 / 8 个） | 84 / 117 |
> | AI 分析（9 条 / 11 个） | 80 / 114 |
> | **五个全关** | 64 / 89 |
>
> 断言与文档一律按**开启态**钉（关停是可选姿态，不是默认姿态）。
> 🚨 `72 / 103` 这个数**曾经就是全开态的真值**（AI 面板落地之前），现在它只在
> 「关掉 AI 分析 + 定期」时出现 —— 在**总览位置**看到它就是漂移，别拿这张表把它解释过去。
> 关停既可以是启动期的配置，也可以是设置页上点一下（热切换，见
> `app/core/modules_runtime.py`）—— 两种姿态下**路由表都真的没有它**。
>
> ⚠️ **这个数只能实测**，不要从别处推算 —— 这里曾长期挂着错值（288 / 276 / 470 / 501 都出现过）。
> 临时库起服务跑一遍 + `curl /openapi.json` 是最省事的复核方式。

### auth · 认证

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/auth/setup-status` | 检测是否需要**首次初始化**（`needsSetup`：库里是否还没有任何用户） |
| POST | `/api/auth/register` | 注册新用户；首个用户自动成为管理员；注册即播种该用户的 per-user 账本（`seed_user_data`） |
| POST | `/api/auth/login` | 登录，返回 JWT（前端挂 `Authorization: Bearer <token>`） |
| GET | `/api/auth/me` | 当前用户信息（`_current_user` 解析 Bearer 令牌） |
| PUT | `/api/auth/me` | 更新当前用户 `displayName` / `password` / `username`（`UserPatch`）；改 `username` 时会查重，重名 **409** |
| POST | `/api/auth/avatar` | 上传当前用户头像（multipart，字段名 `file`）：限 `image/png` / `image/jpeg` / `image/webp`、**≤ 2 MB**（否则 422）。落 `settings.avatar_storage_dir`，**只留新文件、顺手删旧文件**，返回 `{avatarUrl: "/avatars/<uid>_<ts>.<ext>"}` |

### users · 用户管理（**仅管理员**）

> 09-19 落地，与「用户资料」（每个人都能改自己的）是两件事。
> **整组的守卫是 `Depends(require_admin)`**（见 `core/README.md` 的 `deps.py` 一节），
> 非管理员一律 **403**；用户本体不走仓储层的 `user_id` scope，所以与 `auth.py` 一样
> 直接 `session.execute()` / `session.get()` 查 `User`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/users` | 用户列表（按 `createdAt` 升序）：`{id, username, displayName, isAdmin, isActive, avatarUrl, createdAt}` |
| POST | `/api/users` | 管理员建用户（`UserCreateIn`）。**重名 409**；新用户 `is_admin=False`（管理员只能由「首个注册者」产生）；建完当场 `seed_user_data()` 播种该用户的账本 |
| PATCH | `/api/users/{id}/status` | 禁用 / 启用（`UserStatusPatch.isActive`）。**不能操作自己**（400）；不存在 404 |
| DELETE | `/api/users/{id}` | ⚠️ **硬删**：连同该用户的**全部 per-user 数据**级联删除（流水 / 分录 / 分期 / 对账 / 结账 / 科目 / 分组 / 标签 / 对象 / 币种 / 设置），并顺带删掉头像文件。**不能删自己**（400）；不存在 404 |

> ⚠️ **删除是「不可撤销的硬删除」，不是软删除** —— 本项目其它地方一律软删（进回收站），
> 这一处是**刻意的**例外：回收站本身也是 per-user 数据，留着一个已删用户的回收站
> 只是给下一个用户制造幽灵行。前端必须在确认弹窗里说清「该用户的账本会一起消失」。
>
> ⚠️ 级联清单在 `users.py::_cascade_delete_user_data()` 里是**手写的 12 张表**，
> 与 [`docs/说明文档/业务模型/多用户.md`](../../../docs/说明文档/业务模型/多用户.md) 的 per-user 表清单必须同步。
> **新加一张带 `user_id` 的表，这里就要加一行** —— 漏掉的表现是「用户删了、数据还在」：
> 不报错，只是被导出 / 归档带出去，或被下一个复用同一 id 的账号看见。

### meta · 元数据

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/meta` | 目录与预设（账户类型/交易类型/分类等，供前端渲染下拉框）。其中 **`instrumentKinds`** = 现金 + 标的类型目录（新增标的的类型下拉）、**`securityKinds`** = 只去掉现金的可交易类型（「记一笔 · 买入」那个「类型」下拉）—— 两者都由 `domain.catalog.kind_options()` / `security_kind_options()` 现读 `instrument_kinds` 表生成。前端不再自己按 `kind !== 'currency'` 过滤。**类型可在设置页增删改，所以每次请求都要现读，不能缓存** |
| GET | `/api/meta/cycle-preview` | 账单周期预览（账户表单即时反馈） |
| GET | `/api/meta/fx-preview` | 兑币折算预览（入参 `amount`/`toAmount`；返回折本位币与 `fxGain`，正=收益负=损失；汇率与落库口径同一批函数） |
| GET | `/api/health` | 健康检查（含数据库方言信息） |

> `GET /api/db/info` **不在**本组：数据库设定相关接口已迁到 `database.py`
> （见下方 `database · 数据库设定`）。`routers/meta.py` 仍 import `db`，但只给
> `health()` 用。

### state · 账本状态

> 🚨 四个写接口（`import` / `import_json` / `reset-demo` / `clear`）都叠了
> `Depends(get_current_user)` —— 它们是「整体覆盖账本」级别，**必须知道是谁的账本**。
> 只靠 `get_repos` 时，令牌缺失 / 解析失败会静默降级成 `user_id=None` 且照常执行：
> 在 `currencies` / `period_closings` 这类把 `user_id` 并入复合主键的表上
> `IntegrityError` → **500**（前端只把 401 当「令牌失效 → 重登」，于是显示成
> 「连不上后端」），在其余表上更糟 —— 静默写出一批不属于任何人的数据。
> 口径见 `docs/说明文档/业务模型/多用户.md` §4.4。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/state` | 全量快照（含计算后的余额与净资产）——**前端首屏与每次变更后都拉它** |
| GET | `/api/state/export` | 导出整份账本 —— **zip 压缩包**（`services/backup.py`，`format=ledger-zip`），**不是 JSON** |
| POST | `/api/state/import` | 导入备份，**multipart 上传**（`file` 字段）；按后缀 / 魔数自动区分 zip 与旧版 JSON，整体覆盖 |
| POST | `/api/state/import_json` | 导入旧版 JSON 备份（请求体直接是 JSON），整体覆盖 |
| POST | `/api/state/reset-demo` | 重置为示例数据 |
| POST | `/api/state/clear` | ⚠️ **清空账本** |

### accounts · 账户

> 这一组是**资金账户**的口径：列表与详情里的「余额」都按 `services/balances.exclude_holdings()`
> 过滤后的集合给出 —— 后端按标的自动维护的**持仓科目**不在其中（它们只在 `/api/positions` 出现）。
> 但 `GET /api/accounts/{id}` 仍**可以**按 id 取到持仓科目（持仓页与试算平衡表靠它），
> 而 `DELETE /api/accounts/{id}` 对持仓科目一律 400（用户不该手工删掉一条持仓腿）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/accounts` | 列表（含余额；**不含持仓科目**） |
| GET | `/api/accounts/{id}` | 详情（含周期与使用统计；持仓科目也可按 id 取） |
| GET | `/api/accounts/{id}/statement` | 指定日期的账面余额与账单周期 |
| GET | `/api/accounts/{id}/recon-board` | **账户对账页**数据源（`on` 锚点日期，缺省今天）：周期 + 收支汇总 + 期初 / 期末余额 + 逐笔清单 + 本期对账记录 |
| GET | `/api/accounts/{id}/overview` | **账户详情页**数据源（一次取齐整户画像）：资产构成（按**资产类型**归组的 `assetGroups` —— 现金一类、每种标的类型一类，每类带小计与占比；明细行的 `cash` / `holdings` 同时保留）+ 本期账单（逐币种）+ 最近流水 + 对账记录。钱包按**整户**取数 —— 传母账户 id 会得到它全部币种科目的合计 |
| POST | `/api/accounts` | 新增（201） |
| PATCH | `/api/accounts/{id}` | 修改 |
| DELETE | `/api/accounts/{id}` | 删除（关联流水保留但解除关联）；**持仓科目 400** |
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

> 🚨 **买入 / 卖出的入参形状与其他类型不同**：只收 `accountId`（**资金账户** ——
> 买入的付款方 / 卖出的收款方）+ `instrument`（**标的代码，可手输**）+ `qty` / `price` / `amount`。
> **没有 `toAccountId`**：另一条腿是后端按标的代码解析出来的持仓科目
> （`ledger._resolve_instrument_account`），`toAccountId` 传了也会被忽略。
> 手输的代码若还没注册，另需 `instrumentKind`（类型代码）+ `instrumentName`（名称），
> 由 `ledger.register_instrument` 在**同一事务**里当场建档；已注册标的则这两个字段被忽略（以注册表为准）。
> 回参里用 **`fundAccountId`** 表达资金腿（卖出那笔的 `accountId` 存的是持仓科目，
> 渲染层不该去猜哪条腿是钱），用 **`instrument`** 表达标的。
> 编辑一笔卖出时后端会先把资金腿还原再交给 `_prepare_transaction` ——
> 否则会被「请选择资金账户」挡下（400）。

### installments · 分期

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/installments` | 列表（含还款计划与汇总） |
| GET | `/api/installments/{id}` | 详情 |
| POST | `/api/installments` | 新增（201） |
| PATCH / DELETE | `/api/installments/{id}` | 修改 / 删除 |
| POST | `/api/installments/{id}/pay` | 标记某期已还（入参 `{period}`；模型 `PayPeriodIn` 定义在 `schemas/contracts.py:475`，由 `routers/installment.py` 与 `routers/depreciation.py` 共用） |
| POST | `/api/installments/{id}/settle` | 一次性结清 |
| POST | `/api/installments/{id}/toggle` | 切换 active / done |

### depreciations · 折旧摊销

> 与 `installments` 共用同一张 `installments` 表（`kind="depreciation"` 区分），
> 摊销**不影响现金流**，计提（`accrue`）生成「费用 ↔ 累计摊销」凭证、复用 `expense` 类型，
> 不新增交易类型。计划算法在核心层 `domain/plans.py`（`schedule`），服务侧 `services/plans.py`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/depreciations` | 折旧计划列表（`kind="depreciation"`，含计提计划与汇总） |
| GET | `/api/depreciations/{id}` | 详情 |
| POST | `/api/depreciations` | 新增（201，`kind` 强制 `depreciation`） |
| PATCH / DELETE | `/api/depreciations/{id}` | 修改 / 删除（已计提流水保留） |
| POST | `/api/depreciations/{id}/accrue` | 计提一期（入参 `{period}`） |
| POST | `/api/depreciations/{id}/toggle` | 切换进行中 / 已提完 |

### recurring · 定期交易（可关停）

> 排期引擎 + 后台调度器全量落地。计划存 `recurring_plans` 表，每期到点自动生成一笔
> 流水（类型由 `tx_type` 决定），生成后 `next_date` 按 `interval` 前推、`executed_count` +1。
> `periods=0` 表示无限期；`status=done` 表示已跑完所有期数。调度器在 `main.py` 的
> `lifespan` 里启动 / 关闭，模块关停时调度器内部会跳过执行（不报错、不生成流水）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/recurring` | 定期计划列表（含已执行次数 / 下次执行日 / 状态） |
| GET | `/api/recurring/{id}` | 详情 |
| POST | `/api/recurring` | 新增（201）：`tx_type`（expense/income/transfer）、`amount_minor`（每期固定金额）、`interval`（daily/weekly/monthly/yearly）、`next_date`、`periods`（0=无限期） |
| PATCH | `/api/recurring/{id}` | 修改（改金额 / 间隔 / 下次执行日 / 期数） |
| DELETE | `/api/recurring/{id}` | 删除计划（已生成的流水保留） |
| POST | `/api/recurring/{id}/pause` | 暂停计划（`status` → `paused`，调度器跳过） |
| POST | `/api/recurring/{id}/resume` | 恢复计划（`status` → `active`） |
| POST | `/api/recurring/{id}/skip` | 跳过本期：`next_date` 前推一期、`executed_count` +1，但不生成流水 |

> ⚠️ **关停时上面每一条路径都 404**（随 `modules.recurring` 一起从运行期路由表里摘掉）。
> 关掉之后：侧栏没有入口、调度器不再执行任何计划，但**已存在的计划与已生成的流水原样保留**，
> 重新启用后一切复原。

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

`groups` / `tags` / `parties` / `currencies` / `instrument_kinds` **五套 CRUD 形状一致**，
每套都是 `GET` 列表 / `POST` 新增 / `PATCH` 修改 / `DELETE` 删除。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/instrument-kinds` | 标的类型目录，按 `sort` 升序，每项附 `usageCount`（有多少只标的正在用它） |
| POST | `/api/instrument-kinds` | 新增（201）。`code` 是**人类可读的主键**（`bond`/`fund`/…，`^[a-z][a-z0-9_]{0,15}$`），重复 400；保留代码 `currency` 不可新增 |
| PATCH | `/api/instrument-kinds/{code}` | 只改 `name` / `unit` / `sort`。**不收 `code`** —— 改代码会让引用它的标的失去类型（与 `CurrencyPatch` 同一约定）。`unit`（数量单位，股 / 份 / 张 / 手）是唯一**会被写进凭证摘要**的字段，改它会让后端重建一次分录 |
| DELETE | `/api/instrument-kinds/{code}` | 删除。**仍有标的在用则 400**（`usageCount > 0`），不存在 404 |

> 这张表是「标的类型」的**唯一真相源**：`/api/meta` 每次现读它，`currencies.kind` 与
> `transactions.kind` 存的就是这里的 `code`。此前类型是写死在 `domain/catalog.py` 的
> frozenset，加一种类型（期货当年就是这样）要在好几处同步，漏一处不报错、只是新类型被当成现金 —— 静默退化。
> 现在加类型只需在设置页点一下，不碰代码。
>
> ⚠️ 保留类型 **`currency`（现金）不在这张表里**，也不允许增删改：资金账户认币种、
> 汇率中间价、收支流水全挂在它上面，它是结构性常量（`catalog.CURRENCY_KIND`）。

实现是**手写的 20 个端点**而不是工厂生成：FastAPI 靠函数签名产出 OpenAPI 与入参校验，
工厂闭包会把签名退化成 `**kwargs`，接口文档与校验都会失真。形状统一靠这几段代码
彼此对齐来维持 —— 改动其中一组时，请顺带看另外几组。
列表接口会附带使用次数，删除时自动解除各处引用（`instrument_kinds` 例外：**有引用就拒绝删**，
因为改类型会静默改写历史流水的归类，宁可让用户先撤引用）。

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
| GET | `/api/positions` | 按标的聚合的持仓读模型：数量 / 累计成本 / 现价 / 市值 / 未实现与已实现损益 / 超卖 / `priced`（该标的是否手工配过价）。**没配过价的标的市值按持仓成本价兜底**（未实现损益为 0），同时在 `unpricedInstruments` 里列出，供界面提示「按成本价估算」。数字全由 `services/positions.py` 算好，前端只渲染。**没有流水的持仓科目不返回**（改了标的代码后原标的整行消失，不留「已清仓」幽灵） |

### investment · 投资（只读，可关停）

> 与 `positions` 的区别：`positions` 是**全账本**的持仓读模型（账户详情页 / 试算平衡表用）；
> `investment` 是**按设置里选中的分组圈定范围**之后的投资视角，多了现金行、投入产出、
> 收益率与已实现 / 待实现损益。两者共用同一批底层函数（`services/positions.py` 只多收一个
> `instrument_codes` 过滤器），所以**不会出现两套数字**。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/investment` | 一次取齐 7 块：**范围**（`scope` —— 命中的账户 / 分组 / **被排除的持仓及原因**）· **持仓**（`positions`）· **现金**（`cash`）· **投资分析**（`analysis`，按资产类型归组）· **收益率**（`returns`）· **年度分析**（`annual`，逐年一行；本年未走完则截至今天）· **已实现**（`realized`）· **待实现**（`unrealized`）。<br>**未配置分组 ⇒ `configured=false` + 空数组**（前端渲染引导态，不是 404 也不是空页面）。<br>**持仓归属靠流水派生**：持仓科目没有 `group_id`（后端按标的自动建、用户无增删改入口），所以「某只票算不算投资」由**买入流水的资金腿**（`fundAccountId`）落在哪个账户决定。同标的在范围外补仓 ⇒ 整仓仍纳入，但在 `outOfScopeBuyCount` / `outOfScopeBuyBase` 里显式披露。<br>**范围只是视图**：改分组不会动账本，净资产一分钱不变（冒烟有断言）。<br>⚠️ **关停时本路径 404（不是 500）** —— 关停是把这条路由从**运行期路由表**里真摘掉（启动期配置与设置页热切换走同一套，见 `core/modules_runtime.py`），所以 OpenAPI 里也不会出现它 |
| GET | `/api/investment/returns/series` | **收益率明细表**：`grain=day\|month\|year` × `page` × `size`（默认 50，上限 200），返回 `{grain, page, size, pages, total, start, end, items[]}`。<br>**为什么单独一条路径**：这张表逐日展开有上千行，而**每一行都要独立回放一次组合估值**（`_portfolio_value_at` 按 `up_to` 重算余额 + 取当日汇率），全量算完再切片等于让分页只省渲染、不省数据库。这里**每页只回放 `size + 1` 个日期**，翻页耗时与账本长度无关。<br>`items` 按日期**倒序**（最新在前，与流水页一致）；每一行是 `{date, value, contributed, withdrawn, profit, rate, periodProfit, periodRate}`。<br>`periodProfit = ΔV + ΔW − ΔC` —— **剔掉期间出入金后剩下的本期投资损益**，逐日粒度下就是当日盈亏（不是「两个累计值相减」的同义反复）。<br>`grain` / `page` 越界**夹取**不报错（从「逐日第 30 页」切到「逐年」只剩 1 页时，用户要的是回落而不是白屏）；`size` 超上限才是 422（不封顶等于留一个「一次要回全部明细」的后门）。<br>口径与聚合接口的 `returns` **同源**（共用 `_scope_returns_inputs` / `_portfolio_value_at`），所以表里最新一行的「期末资产 / 累计收益」与页面顶部 KPI 卡片对得上 —— 冒烟与 e2e 都钉了这条。<br>⚠️ **关停时本路径也 404**（随 `modules.investment` 一起从路由表里摘掉） |

### ai_panel · AI 动态分析面板（可关停）

> 🚨 它是**唯一带 `async def` 的路由模块**：`/chat` 要 `await` LLM。
> 它也是**唯一在路由层实现 `DataResolver`** 的地方 —— 模块层（`modules/ai_panel`）
> 不许 import 别的功能模块（`modules-no-cross` 契约），所以「AI 要读个人模块的统计」
> 这件事做成**协议 + 注入**：`services/intent.py` 只声明需要什么数据，
> 真正的取数由本文件的 `_PersonalDataResolver` 完成。
> 完整链路与已知缺口见 [modules/ai_panel/README.md](../modules/ai_panel/README.md)。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/ai_panel` | 全部面板：`{panels[], llmProvider}`。`panels` 里每个面板带自己的 `{id, name, icon, layout, widgets, widgetPool, globalTimeRange}`，都存在 `settings` 单行表的 JSON 列里（**不是独立表**）—— 一个用户可以拥有**多个**面板，每个面板各有独立布局与组件池 |
| POST | `/api/ai_panel/panels` | 新建面板（`{name, icon}`，`id` 由后端生成） |
| PUT | `/api/ai_panel/panels/{panel_id}` | 改面板名 / 图标 |
| DELETE | `/api/ai_panel/panels/{panel_id}` | 删除面板。⚠️ `len(panels) <= 1` 时 400「至少保留一个面板」 |
| PUT | `/api/ai_panel/panels/{panel_id}/layout` | 保存布局：`{layout[], widgets[]}` |
| DELETE | `/api/ai_panel/panels/{panel_id}/layout` | 清空面板（布局与组件一起清，**不影响**任何账本数据） |
| PUT | `/api/ai_panel/panels/{panel_id}/time_range` | 面板级全局时间范围：`{time_range}` ∈ `30d` / `90d` / `6m` / `1y` / `all` |
| DELETE | `/api/ai_panel/panels/{panel_id}/widget_pool` | 清空面板组件池 |
| DELETE | `/api/ai_panel/panels/{panel_id}/widget_pool/{widget_id}` | 从组件池里移除单个组件 |
| POST | `/api/ai_panel/chat` | **AI 对话**：入参 `{message, context, panel_id}`（`context.current_widgets` 会进提示词，让 AI 先查重再生成）。返回 `{reply, widgets[]}`。<br>**三条失败路径都不 500**：LLM 调用失败 ⇒ `reply` 里带原因、`widgets` 为空；LLM 输出不是 JSON ⇒ `reply` 提示重试；单个 widget 过不了 `validate_widget` ⇒ **只丢那一个**，其余照常返回。<br>⚠️ 六个 Widget 类型 / 7 个 metric / 12 个 data_source 全是**有限枚举**，AI 不能凭空造类型。这 12 个 `data_source` 在 `_PersonalDataResolver` 里**都有分支**（2026-09-30 复核；此前文档写的「有 7 个没有 resolver 分支」**已修复**）。按取数通道分三档：**2 个走核心层**（`net_worth_trend` → `services/balances.net_worth_series`，`asset_structure` → `services/asset_mix` + `domain/balances`）· **3 个直接查仓**（`recent_transactions` / `account_list` / `installment_schedule`）· **7 个真必须问 personal**（消费统计口径 `monthly_income_expense` / `category_breakdown` / `expense_trend` / `income_trend` / `expense_by_category` / `income_by_category` + 分组余额 `account_balance`）。其中 `account_balance` 留在 personal 是**故意的** —— 它与仪表盘「账户结构」是同一份数据，另起一套会让两处各说各话。投资 / 分期 / 折旧**仍没有任何通路**，见模块 README 的「已知缺口与边界」 |
| POST | `/api/ai_panel/widget_data` | 刷新单个组件的数据：`{widget}` ⇒ `{ok, widget}`；`validate_widget` 不过则 `{ok: false, errors[]}`（不 500） |

> ⚠️ **关停时上面每一条路径都 404**（随 `modules.ai_panel` 一起从运行期路由表里摘掉）。
> 关掉之后：侧栏没有入口、`#/ai_panel/**` 回退总览、
> **全局悬浮头像（FAB，任何页面可见）也一并隐藏**、
> 「模块管理」里 AI 卡片上的设置齿轮消失（该卡片只剩「启用」按钮），
> 但**已保存的面板布局、组件池与六项 LLM 凭据原样保留**。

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
| GET | `/api/journal/entries?period=&q=&sourceType=&accountId=&page=&pageSize=` | 凭证明细（日期倒序）：每张凭证的分录行 + 借贷是否配平 + **`voucherNo` 凭证号** + 全表 `unbalanced` 计数。支持关键词 `q`（模糊匹配摘要）、来源 `sourceType`、科目 `accountId`、`page`/`pageSize`（≤100）筛选与分页。期初建账凭证的 `sourceType` 为 `initial`。分录行里 `label` 是**凭证要显示的科目名**（买卖凭证由后端合成成「资金账户·腿类型」，如 `现金钱包·股票` / `现金钱包·现金`；其余就是科目本名），`isQty` 标出**数量腿**（买卖的持仓那一条）—— 它的 `amount` 是**数量**（`qty_minor` 口径）、`rate` 是成交单价、`unit` 是数量单位 |

> ⚠️ `sourceType` / `accountId` / `pageSize` 必须显式 `Query(alias=...)` ——
> 与对账接口（本文件上方）是同一类坑。裸写 `source_type` / `account_id` /
> `page_size` 会让前端发来的 camelCase 参数被**静默丢弃**：接口照常 200，
> 列表照常渲染，只有「来源 / 科目 / 每页条数」三处筛选点了没反应。
> 这类失效**不会报错**，所以 `frontend/tests/e2e_test.py` 里钉了一条
> 真实点击筛选栏的断言，改动本接口的参数名时它会红。
>

> **凭证号**（`voucherNo` / `voucherSeq` / `voucherPeriod`）由
> `services/journal.voucher_numbers()` **现算、不落库**：按会计期间（月）分组，
> 期内按「日期 → 单据创建时间 → 单据 id」升序编号，形如 `记-202608-0001`
> （**不是凭证 id** —— 分录全量重建时凭证 id 会重生成，拿它排序会让同一天几张凭证
> 每次写操作后互换号）。
> 前缀按来源分「字」——业务流水 `记`、月末结转 `结转`、对账 `对账`；
> 期初建账（日期是 `OPENING_DATE` 哨兵）不属于任何会计期间，单独成组且不带期间段，
> 即 `期初-0001`。编号扫**全表**而非当前筛选页，否则同一张凭证在「本月」与
> 「全部」下会拿到两个号。

> 与 `settings_stats` 的分工：那边是**业务口径**（收支统计、汇兑损益），
> 这里是**账务口径**（借贷是否配平、科目余额）。两者数据同源（都读分录），
> 但回答的问题不同 —— 这里回答的是「账有没有记错」。

### database · 数据库设定

对应前端「设置 · 存储与数据」标签（合并了原来的「数据库」与「数据管理」两页）。
四个接口，其中两个是**不可逆 / 需重启**的敏感操作，所以都走了单独的确认闸，
别把它们当普通 CRUD 看。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/db/info` | 数据库总览：**老字段**（`url`/`driver`/`backend`/`capabilities`，存储与数据标签在用）+ `running`/`configured`/`restartRequired`/`configPath`/`configWritable`/`envLock`/`envLockHint`/`pool`/`options[]` |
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

### modules · 功能模块管理（热切换）

对应前端「设置 · 模块管理」标签。两个接口。与上面那组最大的区别是
**开关点了立刻生效、不需要重启** —— 它真的会把路由从运行期路由表里摘掉 / 装回
（`app/core/modules_runtime.py`），写回 `config.yaml` 只是让重启后仍然记得这个选择。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/modules` | 模块清单：每项带 `label` / `summary` / `impact`（关停后用户会看到什么变化）/ `entry`（入口地址），以及 `running`（此刻路由表里挂没挂）/ `configured`（下次启动会用的值）/ `pending`（两者不一致）/ `envLocked`。外层还有 `configPath` / `configWritable` / `count` / `enabledCount` |
| PUT | `/api/modules` | 启用 / 停用（`ModuleSwitchIn`：`name` + `enabled`）。**先写 `config.yaml`、再动运行期路由表**，返回切换后的整份快照 + `changed`（幂等：配置与运行期都已是目标态就不写盘） |

> ⚠️ 三个坑，改这块之前先看：
> 1. **关停 = 路由真的消失**，不是「挂一条永远返回 404 的路由」。后者会让 OpenAPI
>    继续列出这个接口 ——「说关了、其实还在」是最难查的一类半关停。所以热切换
>    还要顺手清掉 `app.openapi_schema`（缓存不清，`/docs` 会一直展示旧接口列表）。
> 2. **路由必须插回原位置**：`main.py` 末尾挂着 `app.mount("/", StaticFiles(...))`，
>    挂在根上的静态托管会吞掉**后注册**的路径。把路由简单 append 回去的实现，
>    表现是「关掉再打开之后 404」，而启动态一切正常、极难定位。
>    位置算法见 `modules_runtime.py::_insert_at`（核心路由之后、按声明顺序排）。
> 3. **顺序不能反**：先 `write_module` 落盘、后动运行期路由。反过来的话，
>    写盘一旦失败，用户看到的是「页面说关了、重启后又自己开回来」。
>
> 关停**不删数据、不清配置**：持仓科目、流水、已选的投资分组全部原样保留，
> 重新启用后一切复原（冒烟有断言）。被 `LEDGER_MODULES_<NAME>` 接管时 `PUT`
> 会被拒（400）—— 写进文件的值重启后也会被环境变量覆盖，让用户以为开关失灵。
>
> ⚠️ **前端的开关判据是 `GET /api/meta` 的 `modules` 段，它取的是运行期状态**
> （`module_runtime.snapshot()`），不是配置里写的值。这里曾经读配置快照，
> 结果「接口 404 了、菜单还在」——**一次 e2e 才把它抓出来**。判据必须是
> 「此刻到底挂没挂」，配置只回答「下次启动该怎样」。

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
| 加一种**标的类型** | **不用改代码**：设置页「标的类型」卡片增删改即可（写进 `instrument_kinds` 表）。只有要改**默认种子**才动 `domain/catalog.DEFAULT_INSTRUMENT_KINDS`（只影响新建库） |
| 改返回结构 | 优先改 `services/serializers.py`，不要在路由里手搓字典 |
| 接口 404 | 检查 `main.py` 是否漏挂（尤其 `taxonomy` / `settings_stats` 这类多 router 模块，现在是 5 个 / 3 个） |
