# 功能模块层 · modules/personal

> **个人记账场景的功能模块**：只放「个人消费记账」这一种账本才有语义的东西 ——
> 账单周期对账、消费统计、个人目录（账户类型 / 分类树 / 交易类型）。
>
> ⚠️ **分期与折旧已各自独立**（2026-09-30）—— 它们是对等的兄弟模块
> `modules/installment` / `modules/depreciation`，不再是本模块的一部分。
>
> 核心层（`app/{core,db,domain,repositories,services,schemas}`）**不认识**这个包，
> 依赖方向严格单向：`modules/personal/ → core`。反向依赖由 import-linter 锁死，
> 见 [模块化架构.md §六](../../../../docs/架构/模块化架构.md)。

---

## 为什么要有这一层

同一套记账内核将来要支撑多种账本（个人记账 / 企业记账 / …）。**分期付款**「账单周期」
「消费分类树」这些概念对企业账没有意义，把它们留在核心层会让核心层被个人场景绑架。

拆分判据只有一条：**这个模块离开个人记账还有没有意义？** 没有 → 放进这里。

```
modules/personal/
├── domain/          # 纯函数，零 IO（与核心层 domain/ 同规格：可独立单测）
│   ├── analytics.py        消费统计聚合（月度趋势 / 分类占比 / 排行 / 账户与币种结构）
│   ├── reconciliation.py   账单周期对账（区间内收支口径 + 逐笔清单）
│   └── catalog.py          个人侧静态目录：账户类型 / 分类树 / 交易类型 / 根科目
└── services/        # 编排，可依赖核心层 services/
    ├── ledger.py           个人**写**操作：对账记录（分期 / 折旧已于 2026-09-30 迁出）
    ├── state.py            个人**读**操作：对账面板、仪表盘、统计聚合、流水列表
    └── seed.py             个人侧播种：示例流水 / 分期 / 对账 + 个人目录幂等修补
```

---

## 文件清单

| 文件 | 分工 | 关键符号 |
| --- | --- | --- |
| `domain/analytics.py` | 统计聚合（原先全在前端 `renderMonthlyBars` / `renderCategoryDonut` 里算，按「业务逻辑全量下沉」收到这里） | `summarize`（**收支口径的唯一入口**，带 `exclude_transfer`）、`monthly_trend`、`category_breakdown`、`ranked_breakdown`、`group_structure`、`currency_distribution`、`account_structure`、`base_amount`（`month_key` / `shift_month` / `month_label` 由核心 `domain/cycles.py` 定义，本文件只是转出） |
| `domain/reconciliation.py` | 账单周期对账的**区间读取口径** | `cycle_rows`（周期内该账户的逐笔清单）、`cycle_flows`（区间收支汇总）、`touches_account`。**三条必须记住的口径**：①只算收入/支出，**不算转账与换币**（与 `summarize(exclude_transfer=True)` 同源）；②金额只取该账户自己那条腿、**用账户币种**，所以这里不需要也不该拿 `rate_micro`；③余额方向沿用 `domain.balances.compute_balances_minor` |
| `domain/catalog.py` | 个人侧静态枚举与展示预设 | `ACCOUNT_TYPES`、`CATEGORY_TREE`、`TRANSACTION_TYPES`、`nature_for_type`（账户类型 → 收支性质）。**核心层 `domain/catalog.py` 不含任何业务类型枚举** —— 它只放跨账本通用的常量（标的类型、持仓标记、根科目、系统科目） |
| `services/ledger.py` | 个人**写**操作 | 对账：`create_reconciliation` / `update_reconciliation` / `delete_reconciliation` / **`complete_reconciliation`**（勾选即真相，**幂等**）/ `adjust_reconciliation`；内部 `_require` / `_symbol` / `_rebuild_journal`。**分期 / 折旧的写操作 2026-09-30 已迁出** —— 两家**共用**的在核心 `services/plans.py`，**专属**的在 `modules/{installment,depreciation}/services/plans.py` |
| `services/state.py` | 个人**读**操作 | `build_recon_board`（账户对账页：周期 + 收支汇总 + 期初/期末余额 + 逐笔清单 + 本期对账记录，一次给全）、**`build_account_overview`**（账户详情页：一次取齐整户画像 —— 资产构成 + 本期账单 + 最近流水 + 对账记录；钱包按**整户**取数，传母账户 id 得到全部币种科目的合计）、**`build_asset_groups`**（把「现金行 + 持仓行」按**资产类型**归组成 `assetGroups`，每类带小计与占比）、**`asset_type_of`**（归组判据：`currency` → 现金，其余按 `instrument_kinds` 的 `code` —— 在 `build_asset_groups` 里**只认类型，不认币种**）、`account_scope` / `_scope_ids` / `_traded_holdings`（钱包「整户」口径：母账户 + 全部币种子科目）、`build_dashboard`（含 `_build_todos` —— 里面的「分期到期」待办读的是核心 `services/plans.due_soon`）、`build_stats`（含 `fx` 块）、`build_transaction_page`（经 `_attach_fx` 挂 `fxAmount` **与逐行的 `actor` 记账人姓名** —— 转发时 `repos` 要一起传，漏传会静默退化成「只有汇兑标记、没有名字」；**入参含 `user_id`（记账人筛选）**，并在返回体里下发 **`actors`**（「记账人」下拉的取值域）——🚨 它是**第二份 filters** 算出来的（只去掉「按记账人」那一条），拿含记账人的那份去统计，选中一个人之后下拉就只剩他自己）、`_rate_map`。计划明细整形（`build_installment_detail` / `installment_detail_out`）已迁到核心 `services/plans.py` |
| `services/seed.py` | 个人侧播种 + **幂等修补** | `seed_personal_defaults`、`seed_personal_reference_data`、`seed_personal_category_tree`、**`seed_non_funding_asset_accounts`**（非资金资产 / 备抵科目骨架 `NON_FUNDING_SKELETON`：预付款 / 固定资产 / 无形资产 + 累计折旧 / 累计摊销）、`seed_demo_ledger`、`_has_real_ledger`（**只在库真的为空时**才灌示例，避免把用户账本冲掉） |

---

## 依赖方向

```
modules/personal/domain/    →  core/domain          （只借纯算法与通用常量）
modules/personal/services/  →  core/{services,repositories,domain,db,core}
                            →  modules/personal/domain
```

**允许**：单向依赖核心层，`services → domain`（本模块内）。

**禁止**：

- ❌ 核心层 import `modules`（`core / db / domain / repositories / services / schemas` 六层全被
  [setup.cfg](../../../setup.cfg) 锁死；核心层对**个人模块**只有 **3 个文件、共 12 处**函数体内的
  延迟导入（`services/ledger.py` 6 处 + `services/seed.py` 5 处 + `services/backup.py` 1 处），由 4 条 `ignore_imports`
  显式豁免；另有企业模块 2 条豁免，`core-no-modules` 合计 **6 条**，逐条见 [模块化架构.md §6.3](../../../../docs/架构/模块化架构.md)）
- ❌ `modules` import `routers`（和核心层一样，路由是边界，不属于任何业务层）
- ❌ 在本模块里直接 `session.execute()` 写 SQL（走仓储层）

> **路由去哪了？** 个人模块**没有**自己的 `routers/` 子包 —— 对账、统计的路由都在
> 核心 `app/routers/` 里（`reconciliations.py` / `settings_stats.py`）；分期与折旧是
> **可关停模块路由**（`installment.py` / `depreciation.py`），经 `module_runtime` 注册
> 而非核心元组挂载。⚠️ 它们的**服务层也不再住本模块**（2026-09-30 迁出）——
> 共用部分在核心 `services/plans.py`，专属部分在各自的 README 里。
> 这里曾经存在一个只含 0 字节 `__init__.py` 的空 `routers/` 目录，已删除：
> 一个没有任何内容的包会让人以为「这里本该有东西」，而出处却无从查起。
> 将来若真要搬迁成「模块自带路由」，请连同 `main.py` 的挂载方式一起改，并同步本节。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一条消费统计维度 | `domain/analytics.py` 加纯函数 → `services/state.py` 组织成返回结构 → 核心 `app/routers/settings_stats.py` 暴露 |
| 改「收入 / 支出」的统计口径 | `domain/analytics.py` 的 `summarize()`（**唯一入口**）。对账侧的收支口径在 `domain/reconciliation.py`，两者必须用同一个 `exclude_transfer` 语义，否则「统计聚合的总收入 ≠ 对账页总收入」 |
| 加分期间隔（如「每季度」） | **核心层** `app/domain/plans.py` 的 `_add_periods` + `INTERVAL_LABELS`（分期 / 折旧共用）；若还要改表结构则 `db/models.py` |
| 改分期金额算法 | **核心层** `app/domain/plans.py` 的 `schedule()` —— **各期之和必须严格等于总额**（尾期兜底），改完请跑 `tests/smoke_test.py` 的 §10 / §10b |
| 改计划的创建 / 校验规则 | **核心层** `app/services/plans.py` 的 `prepare_plan()`（两家共用，按 `kind` 分派两种校验） |
| 改「记一期 / 计提一期」怎么记账 | `modules/installment/services/plans.py`（折旧的对口文件在 `modules/depreciation/services/plans.py`） |
| 改对账的周期归属 / 逐笔范围 | `domain/reconciliation.py` 的 `cycle_rows` / `cycle_flows`；周期本身怎么切分在 `domain/cycles.py`（核心层） |
| 改个人账户类型 / 分类树 / 交易类型 | `domain/catalog.py`（**纯数据**，不需要改服务层）。注意只影响**新建库**；老库由 `seed.py` 的幂等修补消化 |
| 改示例数据 | `services/seed.py`（仅对空库生效，判据在 `_has_real_ledger`） |
| 加个人专属**写**接口 | `services/ledger.py` 加函数 → 核心 `app/routers/` 加路由 → `schemas/` 加入参模型 |
| 加个人专属**读**接口 | `services/state.py` 加 `build_*` → 核心 `app/routers/` 暴露 |

---

## 两个必须记住的横切点

1. **写操作后仍要重建分录。** 个人模块的写函数（对账调整）同样改动了账务，
   必须调 `_rebuild_journal(repos)`（本模块内的薄封装，转核心 `services/journaling`），
   并且**改动某一天账务前先过 `closing.assert_period_open()`** 拒绝已结账期间。
   （分期 / 折旧侧的对应纪律用核心 `services/plans.rebuild_journal`。）
2. **金额口径只能来自核心层的唯一出口。** 取价走 `services/balances.valuation_price_map()`，
   「数量 → 金额」走 `services/balances.account_values()`，汇率走 `services/fx` 的日表中间价 ——
   别在本模块里自己 `rates.get(code, 1_000_000)`（那正是「账户页 1500、净资产 800」的来源）。
