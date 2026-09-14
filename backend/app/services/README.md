# 服务层 · services

> **业务编排层**：把「仓储（取数/落库）」「领域（算）」和「序列化（出参）」串成一次完整用例。
> 路由层只负责收参数、调这里、包响应——所有业务规则都在这一层或更下层。

---

## 职责边界

**做**
- 校验业务规则（金额为正、转账两账户不能相同、换汇必须跨币种、基准币种不可删、重复标签被拒……）
- 把十进制金额/汇率转成整数最小单位后落库
- 解析结算汇率（显式传入 > 中间价 > Currency.rate）并计算本位币金额
- 处理跨资源副作用（删账户时解除流水关联、删分组时清空组内账户……）
- 删除一律是**软删除**：置 `deleted_at` 进回收站（`delete_transaction` 单笔与
  `batch_delete_transactions` 批量**同口径**）；批量按 `ids` 或 `filter` 二选一
  （`filter` 优先），单次上限 `MAX_BATCH = 5000`
- 任何写操作后全量重建会计分录（`_rebuild_journal`）
- 组织读接口的聚合结果（快照 / 总览 / 统计）
- 把 ORM 对象交给 `serializers` 转成前端既有结构

**不做**
- 定义 HTTP 路由与状态码（→ `routers`）
- 直接写 SQL（→ `repositories`）
- 纯算法（→ `domain`）

---

## 文件清单

| 文件 | 分工 | 关键符号 |
| --- | --- | --- |
| `ledger.py` | **写**：所有变更操作的唯一入口 | `create/update/delete_account`、`toggle_account_archive`、`*_group`、`*_tag`、`*_party`、`*_currency`、`*_transaction`（含 `exchange` 换汇）、`batch_delete_transactions` / `restore_transactions` / `purge_transactions`（回收站）、`*_reconciliation`、`adjust_reconciliation`、`pay_installment_period`、`settle_installment`、`toggle_installment_status`、`update_settings`、`reset_to_demo`、`clear_all`、`export_state`、`import_state`、`installment_with_summary`、`_prepare_transaction`、`_rebuild_journal` |
| `state.py` | **读**：状态快照与聚合 | `build_state`（下发 `rates` 权威汇率表）、`build_dashboard`、`build_stats`（含 `fx` 块）、`build_transaction_page`（经 `_attach_fx` 挂 `fxAmount`）、`build_trash_page`（唯一允许读已删除流水的路径）、`build_installment_detail`、`resolve_period`、`rate_map`（优先中间价）、`currency_symbols`、`STATE_VERSION` |
| `serializers.py` | 出参整形 | `account_out`（含 `nature`/`isSystem`）、`transaction_out`（含 `toAmount`/`rate`/`baseAmount`）、`trash_transaction_out`、`installment_out`、`reconciliation_out`、`group_out`、`tag_out`、`party_out`、`currency_out`、`settings_out`（含 `settlementRateSource`）、`money_map`、`decimal_payload` |
| `seed.py` | 首次启动引导 | `ensure_bootstrapped`、`seed_reference_data`、`seed_demo_ledger`、`_ensure_system_accounts` |
| `fx.py` | 汇率中间价、结算汇率解析、兑币折算预览 | `mid_rate_micro`、`base_rate_micro`、`resolve_settlement_rate`、`mid_rate_map`、`rate_for`（回调工厂，供 `double_entry` 注入）、`cross_rate_micro`、`preview_exchange`（返回 `toBaseAmount`/`fxGain`）、`MID_SOURCE` |
| `journaling.py` | 会计分录重建编排 | `rebuild_journal`（清空重建**全部**凭证：逐笔交易 + 期初建账；向 `build_journal` 注入 `rate_for`） |
| `fx_pnl.py` | **已实现汇兑损益的唯一读取方**（`journal_lines` 里 `gl_fx` 分录的聚合） | `totals`（区间收益/损失）、`by_source`（`{交易id: 损益}`，正=收益）、`for_transactions`、`detail`（逐笔明细，含 `fxAmount`） |
| `journal.py` | **分录的读取口径**（全账：科目余额、试算平衡、凭证明细） | `account_balances_minor`（由分录反推、已按余额方向摆正）、`system_balances_minor`（只要系统科目）、`trial_balance`、`entries` |
| `__init__.py` | — | 层说明 |

---

## 五个值得记住的设计点

### 1. 写走 ledger、读走 state

| | 入口 | 典型调用 |
| --- | --- | --- |
| 写 | `services/ledger.py` | `POST /api/accounts` → `ledger.create_account()` |
| 读 | `services/state.py` | `GET /api/state` → `state.build_state()` |

`state.py` 里的 `@json_safe` 装饰器负责在出口把 `Decimal` 等类型转成 JSON 可序列化值，
并对返回值做缓存友好的处理。

### 2. 出参不走 Pydantic，走 serializers

入参用 Pydantic（`schemas/`），**出参用 `serializers.py` 显式构造字典**。
原因：需要精确控制 JSON 形状——字段名、金额的十进制表示、`YYYY-MM-DD` 日期格式，
都要与迁移前 `app.js` 里的对象字面量**完全一致**，前端渲染代码才能原样保留。

### 3. seed 与旧前端一一对应

`seed.py` 对应迁移前的 `app.js` 的 `defaultDB` / `seedTransactions` /
`seedInstallments` / `seedReconciliations`，保证老用户升级后看到的示例数据不变。

### 4. 汇兑损益：分录是唯一真相，但要有人去读

`gl_fx` 分录由 `domain/double_entry.py` 生成、随 `_rebuild_journal()` 全量重算；
**`fx_pnl.py` 是它唯一的读取方**——在它出现之前，`gl_fx` 分录「只写不读」，
余额口径（`domain/balances.compute_balances_minor`）又是直接按 `transactions` 加减的，
于是 `gl_fx` 余额恒为 0、汇兑损益从未进过任何统计，净资产的变动对不上账。

现在四处都汇到同一个数：`fx_pnl.by_source()` 供 `state.py` 给流水挂 `fxAmount`，
`fx_pnl.totals()/detail()` 供统计页与 `/api/fx-pnl`，`domain/analytics.summarize()`
接收 `fx_gain/fx_loss` 并并入收入/支出。

> 口径一致性的红线：**净算、分录、统计、前端必须共用 `fx.rate_for()` / `rate_map()`**
> （即 `fx_rates` 日表中间价），不能有一处退回 `Currency.rate`——
> 否则会出现「净资产算一个数、汇兑损益算另一个数」的静默漂移（此坑已踩过）。

### 5. 两条余额口径：交易法与分录法，以及它们**必然**的差异

| 口径 | 实现 | 覆盖谁 |
| --- | --- | --- |
| **交易法** | `domain/balances.compute_balances_minor` | 真实账户（逐笔遍历 `transactions`） |
| **分录法** | `services/journal.account_balances_minor` | 全账（读 `journal_lines`，含系统科目） |

为什么必须两条：系统科目在任何交易里都不是账户方，交易法眼里它们不存在（余额恒为 0）。
所以 `state._balances()` 与 `routers.accounts._with_balances()` 都用交易法算真实账户，
再 **`balances.update(journal.system_balances_minor(repos))`** 把系统科目补上。

**它们在本位币账户上必须分毫不差**（smoke §7e 逐户断言）；但**外币账户上会差出一块
未实现汇兑重估**，这是设计如此、不是 bug：

- 分录的本位币金额按**交易日**汇率冻结（写库那一刻就定了，历史不可变）；
- 净资产把外币余额按**当前**中间价重估。

差额 = 未实现汇兑损益，只影响净资产，不进收支（用户口径：只算已实现）。
看到「试算平衡表里外币账户合计 ≠ 净资产」时，先想这条，别急着改代码。

---

## 依赖关系

- **依赖**：`repositories`、`domain`、`db`（仅取模型类与 `new_id`）、`core`（间接）
- **被依赖**：`routers`、`main.py`（调 `ensure_bootstrapped`）
- **不变式**：服务层**不能** import `routers`；也不能直接 `session.execute()` 写 SQL
- **分录重建**：所有写操作（交易/账户/币种/设置变更）后调用 `_rebuild_journal()`，
  它委托 `journaling.rebuild_journal()` 全量清空并重新演算分录（含汇兑损益）

---

## 一次写操作的典型流程

```python
# 路由
def create_transaction(payload: TransactionIn, repos = Depends(get_repos)):
    return ledger.create_transaction(repos, payload.model_dump())

# 服务：校验 → 换算 → 落库 → 重建分录 → 整形输出
def create_transaction(repos, payload):
    data = _prepare_transaction(repos, payload, partial=False)   # 校验 + 金额换算 + 汇率解析
    row = repos.transactions.create(data)                        # 走仓储
    _rebuild_journal(repos)                                      # 全量重建会计分录
    return S.transaction_out(row)                                # 统一出参
```

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一条业务校验 | 对应 `_prepare_*()` 私有函数，抛 `RepositoryError("…")` |
| 加一个写接口 | `ledger.py` 加函数 → `routers/` 加路由 → 契约层加 `*In` 模型 |
| 加一个删除入口 | **必须复用 `repos.transactions.soft_delete()`**，与现有单笔 / 批量删除同口径（都进回收站）。写成硬删 `delete()` 会产生"删了就找不回"的暗坑——同一件事两个入口两种语义，用户换个入口删就丢了 |
| 改某个接口的返回字段 | `serializers.py`（改完前端字段名要同步，见前端 `js/`） |
| 加一个只读聚合 | `domain/analytics.py` 算 → `state.py` 组织 → 路由暴露 |
| 改初始/示例数据 | `seed.py`（注意：仅对空库生效） |
