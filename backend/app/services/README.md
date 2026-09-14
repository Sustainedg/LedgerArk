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
- **任何会改动某一天账务的写操作，先过 `closing.assert_period_open()`** 拒绝已结账期间
- 删除一律是**软删除**：置 `deleted_at` 进回收站（`delete_transaction` 单笔与
  `batch_delete_transactions` 批量**同口径**）；批量按 `ids` 或 `filter` 二选一
  （`filter` 优先），单次上限 `MAX_BATCH = 5000`
- 任何写操作后全量重建会计分录（`_rebuild_journal`）
- **卖出前校验持仓充足**：`ledger._assert_position_enough()` 取交易法余额（排除正在编辑的那笔），
  数量不够直接 400。缺了它就能超卖，证券账户余额变成负数，后续成本结转全跟着错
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
| `ledger.py` | **写**：所有变更操作的唯一入口 | `create/update/delete_account`、`toggle_account_archive`、`*_group`、`*_tag`、`*_party`、`*_currency`、`*_transaction`（含 `exchange` 换汇）、`*_installment`（分期 CRUD）、`batch_delete_transactions` / `restore_transactions` / `purge_transactions`（回收站）、`*_reconciliation`、`complete_reconciliation`（账单周期对账：逐笔核对标记 + 本期对账记录，幂等）、`adjust_reconciliation`、`pay_installment_period`、`settle_installment`、`toggle_installment_status`、`update_settings`、`reset_to_demo`、`clear_all`、`purge_ledger`、`_wipe_ledger`、`export_state`、`import_state`、`installment_with_summary`、`_prepare_transaction`、`_to_date`、`_rebuild_journal` |
| `state.py` | **读**：状态快照与聚合 | `build_state`（下发 `rates` 权威汇率表）、`build_dashboard`、`build_stats`（含 `fx` 块）、`build_recon_board`（账户对账页：周期 + 收支汇总 + 期初/期末余额 + 逐笔清单 + 本期对账记录）、`build_transaction_page`（经 `_attach_fx` 挂 `fxAmount`）、`build_trash_page`（唯一允许读已删除流水的路径）、`build_installment_detail`、`resolve_period`、`rate_map`（优先中间价）、`STATE_VERSION` |
| `serializers.py` | 出参整形 | `account_out`（含 `nature`/`isSystem`/`parentId`/`depth`/`hasChildren`/`metaData`）、`transaction_out`（含 `toAmount`/`rate`/`baseAmount`/`reconciledAt`）、`trash_transaction_out`、`installment_out`、`reconciliation_out`、`period_closing_out`、`group_out`、`tag_out`、`party_out`、`currency_out`（含 `kind`）、**`tree_of`**（一次性算出全表 `{id: (depth, hasChildren)}`，供前端渲染科目树 / 缩进下拉）、`settings_out`（含 `settlementRateSource`）、`installment_detail_out`（分期明细，列表与详情共用）、`decimal_payload` |
| `seed.py` | 首次启动引导 | `ensure_bootstrapped`、`seed_reference_data`、`seed_demo_ledger`、`_ensure_system_accounts`、`seed_account_tree`、`retire_legacy_accounts` |
| `fx.py` | 汇率中间价、结算汇率解析、兑币折算预览 | `mid_rate_micro`、`base_rate_micro`、`resolve_settlement_rate`、`mid_rate_map`、`rate_for`（回调工厂，供 `double_entry` 注入）、`cross_rate_micro`、`preview_exchange`（返回 `toBaseAmount`/`fxGain`）、`MID_SOURCE` |
| `journaling.py` | 会计分录重建编排 | `rebuild_journal`（清空重建**全部**凭证：逐笔交易 + 期初建账；向 `build_journal` 注入 `rate_for` 与 **`sell_costs`**（按 `settings.cost_method` 现算），向 `closing_entries` 注入同一份映射 —— 两边必须同源，否则试算平衡与结账单对不上） |
| `fx_pnl.py` | **已实现汇兑损益的唯一读取方**（`journal_lines` 里 `gl_fx` 分录的聚合） | `totals`（区间收益/损失）、`by_source`（`{交易id: 损益}`，正=收益）、`for_transactions`、`detail`（逐笔明细，含 `fxAmount`）。三处判据**统一为只取 `exchange` 来源**的交易 —— 否则 `totals` 会把买卖差额也算进来，而 `detail` 只列兑币，两边对不上 |
| `balances.py` | **算余额与估值的唯一出口**（收口了曾散在 4 个模块 8 处的重复实现） | `account_balances`（真实账户交易法 + 系统科目分录法，支持 `up_to`）、`balance_of`（单账户）、`net_worth` / `net_worth_detail`（净资产，跳过系统科目）、**`security_codes`**（哪些标的是证券 —— 判定「余额是数量还是金额」的唯一判据）、**`account_value` / `account_values`**（账户展示口径：证券按「数量 × 单价」折算成金额、货币保持原币）、**`unpriced_security_codes`**（没配价的证券标的，供前端提示） |
| **`positions.py`** | **持仓读模型**（`/api/positions` 与统计页投资损益的数据源） | `positions`（按标的聚合：数量 / 累计成本 / 现价 / 市值 / 未实现与已实现损益 / 超卖 / 未配价）、`cost_method`（读 `settings.cost_method` 并归一化）、`sell_costs`（喂给 `double_entry` 与 `closing`）、`realized_pnl`（区间已实现损益，返回 `(gain, loss)` 两个正数） |
| `journal.py` | **分录的读取口径**（全账：科目余额、试算平衡、凭证明细） | `account_balances_minor`（由分录反推、已按余额方向摆正）、`nontransaction_balances_minor`（只要**不参与交易法**的科目：`is_system`，或 `nature ∈ JOURNAL_ONLY_NATURES` 的收入 / 支出 / 权益 / 汇兑科目）、`trial_balance`、`entries` |
| `closing.py` | **月末结账**：结账计划读出口、结账 / 反结账、期间锁定守卫 | `closed_periods`、`assert_period_open`（期间封存的唯一入口）、`list_closings`、`preview`、`close`、`reopen`、`_snapshot`（整形成结账单） |
| `database.py` | **数据库设定**：读总览、切驱动、试连目标库 | `snapshot`（`running`/`configured`/`restartRequired`/`envLock`/`options[]`）、`switch_driver`、`probe`、`DRIVERS`、`_fresh`（每次调用重读配置文件，不缓存）、`_module_available`（psycopg 是否装了） |
| `__init__.py` | — | 层说明 |

---

## 八个值得记住的设计点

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

**两个例外：下面两处不是「仅对空库生效」，而是每次启动都跑的幂等修补**，
专门消化「分类 = 账户」改造前就存在的老库（真实库上两条都命中过）：

* `retire_legacy_accounts()` —— 归档 `gl_income` / `gl_expense`。它们不再参与任何分录，
  留着会在账户页「系统科目」分组里变成点不开也删不掉的历史残留。
  **只归档不删除**：万一哪个库还有指向它们的分录行，删了会把试算平衡打歪。
* `seed_account_tree()` 里的**根科目标记回填** —— 老库的五个根先于 `meta_data.root`
  存在，创建分支会 `continue` 跳过它们；结果它们既没有标记、又没有子节点，
  按「叶子」判据被 `state._is_funding()` 当成真实账户，侧栏凭空多出「资产 / 负债」两条。

> 教训：任何「靠创建时打的标记来识别」的行，都必须配一条**回填**路径，
> 否则它只对新建库成立，老库一升级就漏。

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
所以 **`services/balances.account_balances()`** 是唯一出口：先用交易法算真实账户，
再 **`balances.update(journal.nontransaction_balances_minor(repos))`** 把系统科目补上。
`state` / `ledger` / `closing` / `routers.accounts` / `routers.settings_stats` 一律调它 ——
这段逻辑曾在这 4 个模块里被抄了 8 遍，对系统科目还有 3 种不同写法，现在只有一份。

**它们在本位币账户上必须分毫不差**（smoke §7e 逐户断言）；但**外币账户上会差出一块
未实现汇兑重估**，这是设计如此、不是 bug：

- 分录的本位币金额按**交易日**汇率冻结（写库那一刻就定了，历史不可变）；
- 净资产把外币余额按**当前**中间价重估。

差额 = 未实现汇兑损益，只影响净资产，不进收支（用户口径：只算已实现）。
看到「试算平衡表里外币账户合计 ≠ 净资产」时，先想这条，别急着改代码。

**第三条差异已在成本口径下收敛**（此前是「证券账户两条口径压根不是一个维度」的缺口）：

- 交易法存的是**数量**（`qty_minor` ×1e8：买入加数量、卖出减数量）；
- 分录法存的是**成本**（买入按实付金额入账、卖出按 `cost_basis` 结转的成本出账）。

两者依然不是一个维度，但**已实现投资损益有了自己的落点**（`inc_invest`），
不再滞留在证券账户的分录法余额里，试算平衡因此保持借贷相等。
账户页看到的市值走估值路径（`balances.account_values`），与分录法余额的差就是**未实现浮盈**，
与上面外币那一段是同一类差异。

估值换算的纪律：**任何「数量 → 金额」的换算只走 `services/balances.account_values()`**。
它曾以 `from_qty_minor(...) * from_micro(rates.get(code, 1_000_000))` 的形式散在
`state.py` / `settings_stats.py` / `routers/accounts.py` 共 5 处，其中「标的没配价就按 1 估值」
是静默错误 —— 不报错，只是市值凭空少一大截。现在 `unpriced_security_codes()` 会把未配价标的
暴露给前端提示。

### 6. 月末结账：封存期间 + 结转损益，且**必须可逆**

结账做两件事，缺一件都不算结账：

1. **封存期间** —— 该月的流水不能再新增 / 修改 / 删除 / 恢复。守卫是
   `closing.assert_period_open(repos, *dates)`，它是**唯一入口**。所有会改动某一天账务的
   写路径都得调它：新增 / 修改 / 删除 / 批量删除 / 恢复流水、对账生成调整流水、
   分期记一笔 / 提前结清。**漏掉任一处，用户就能改到已封存的月份，结账单与分录静默分叉**。
2. **结转损益** —— 把**全部损益类科目**（收入 / 支出两棵科目树的每个叶子 + `gl_fx`
   + `inc_invest`）的余额结到 `gl_closing`，使损益类科目在期末归零。
   （`gl_income` / `gl_expense` 已退役，不再是结转对象。）
   已实现投资损益按符号拆进 income / expense 桶后再结转，结账后 `inc_invest` 归零 ——
   漏掉它会在结账后留下一个冲不平的尾巴。

关键设计：**结转凭证不单独维护，而是分录全量重建的派生物**。
`domain/closing.py` 读「哪些期间已结账」，据此在重建时追加 / 不追加结转凭证；
于是 **反结账不需要任何补偿动作** —— 删掉一行 `period_closings`，重建后结转凭证自然消失。
这也是为什么 `reopen` 里只有 `delete()` + `rebuild_journal()` 两行。

两个必须记住的口径细节：

- **汇兑损益不能被结转吃掉**。`gl_fx` 的余额会被结转到 `gl_closing`，所以
  `services/fx_pnl.py` 读 `gl_fx` 时必须 `exclude_source_type=CLOSING`，
  否则结账后「已实现汇兑损益」会突然归零。smoke §12b 有专门断言。
- **结账单是分录口径，统计页是重估口径**。结账卡片里的金额按**交易日**汇率冻结，
  统计页外币按**当前**中间价重估 —— 本位币永远相等，外币会差一个未实现重估。
  与上面第 5 条是同一件事的两种说法。

### 7. 换库：**只写配置文件，当前进程绝不热切**

`services/database.py` 把三个概念分得很开，别把它们混成一个 `driver`：

| 概念 | 含义 | 来源 |
| --- | --- | --- |
| `running` | **本进程**实际连着的库 | `db.backend.name`，进程启动时定死 |
| `configured` | **下次启动**会用哪个驱动 | 环境变量 > 配置文件 > 默认值 |
| `restartRequired` | `configured != running` | 它就是前端弹「需要重启」的唯一根据 |

`switch_driver()` 只做一件事：**改配置文件里 `database.driver` 那一行**（保留全部注释、
原子写 + 回读校验）。当前进程的连接池、引擎、方言后端**一律不动** —— 这是有意的：
运行中把引擎换掉，已经开着的会话会连到一个被 dispose 的池上，出错姿势千奇百怪。
所以「要重启」不是偷懒，是设计。

三条容易踩的边界：

- **幂等**：目标驱动 == 配置文件里已有的值 → `changed=false`，**不重复写盘**
  （否则每次点一下都把文件 mtime 刷新，用户以为出了事）。
- **环境变量接管时拒绝**：`LEDGER_DB_URL` / `LEDGER_DB_DRIVER` 会覆盖配置文件，
  此时再改文件毫无意义，`switch_driver` 直接抛错，前端据此禁用切换并说明原因。
  （`LEDGER_CONFIG_PATH` 不算接管：它只是换个文件位置，改的还是「被指定的那个文件」。）
- **探测走 NullPool**：`probe()` 试连的是**另一个**库，必须短超时（默认 5s）、
  现起现收、不建表、不把连接留在池里。探测失败要返回 `ok:false` 而不是抛异常 ——
  否则前端页面只能显示「加载失败」，用户看不到「其实是 PG 连不上」这个关键信息。

`purge_ledger()`（清库）与 `clear_all()`（清空）是一对容易混的兄弟，**都不可撤销**：

| | `clear_all` | `purge_ledger` |
| --- | --- | --- |
| 账户 / 流水 / 分期 / 对账 / 结账 | 清 | 清 |
| 币种 / 分组 / 标签 / 对象 | **保留**（含用户自定义） | **清**，只留默认目录 |
| 汇率中间价 `fx_rates` | 保留 | 清 |
| 主题 / 壁纸 / 基准币种 | 保留 | 保留 |

`purge` 顺手清 `fx_rates` 是有意的：它是净资产重估的唯一真相源，留着旧汇率却没有任何流水，
统计页会凭空多出一段无主的历史汇兑损益。清完必须立刻 `seed_reference_data()` 重建默认目录与
系统科目 —— 分录要有对手方科目，否则下一次写流水就因为找不到 `gl_equity` 而炸。

### 8. 对账拆成两件东西：**逐笔核对标记** 与 **对账记录**

「对账」在这套系统里是两个层次，别把它们混成一个概念：

| | 落在哪 | 语义 | 谁写 |
| --- | --- | --- | --- |
| **逐笔核对标记** | `transactions.reconciled_at` | 「这一笔已经跟银行 / 平台账单对过了」 | `complete_reconciliation` |
| **对账记录** | `reconciliations` 一行 | 「本期账单余额 vs 系统账面，差异多少」 | `complete_reconciliation` / `create_reconciliation` |

由此派生四条规则：

1. **`complete_reconciliation` 把两者一次做完**，因为界面上它们本来就是同一个动作
   （用户在账户对账页勾完流水点「完成对账」）。它接受 `transactionIds` 的**全量**集合，
   而不是增量 —— 勾选状态就是核对结果的唯一真相，本期内未勾选的会被标回未核对，
   所以重复提交是**幂等**的。
2. **同账户同周期只维护一条对账记录**（`date ∈ [cycleStart, cycleEnd]` 的那条就地更新）。
   否则每点一次「完成对账」都新增一行，`alerts.diffReconciliations` 会越数越多。
3. **`reconciled_at` 是纯元数据，刻意不调 `closing.assert_period_open()`** ——
   它不参与任何金额演算、不触发 `_rebuild_journal()`。事后给已封存月份补核对是正常需求，
   拦它只会让人没法补账。（会改账务的 `adjust_reconciliation` 仍然照常被期间守卫拦着。）
4. **重新对账会覆盖旧的 `adjusted` 状态**：差异重新说话了，留一个「已调整」而账又对不上
   比让它回到 `diff` 更误导。

> 读侧归 `state.build_recon_board()`：周期 + 收支汇总 + 期初 / 期末余额 + 逐笔清单
> + 本期对账记录，一次给全。收支口径见 `domain/README.md` 的「账单周期对账」。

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
| 改投资损益口径 | `domain/cost_basis.py`（结转成本）+ `domain/double_entry.py`（入账科目）+ `domain/closing.py`（结转）；**别动 `fx_pnl.py` 的 `gl_fx` 过滤** |
| 改初始/示例数据 | `seed.py`（注意：仅对空库生效） |
