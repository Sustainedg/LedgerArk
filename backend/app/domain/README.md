# 领域层 · domain

> **纯函数业务算法**：不碰数据库、不碰 HTTP、不碰全局状态。
> 输入是普通值/ORM 对象，输出是 `Decimal`、`dict`、`list`。
> 这一层是**可以单独拿去写单元测试**的层——因为它没有任何 IO。

---

## 职责边界

**做**
- 金额与汇率的精确换算、格式化
- 余额、净资产、账户符号规则
- 账单周期推算与周期内对账清单 / 收支汇总
- 分期 / 摊销的期间推算（`plans.py`）
- 统计聚合（月度趋势、分类占比、排行、结构分布）
- 复式记账分录生成（借贷方向、交易日中间价点差口径的汇兑损益演算）
- **持仓成本结转**（卖出时按成本价反推已实现投资损益）

**不做**
- 读写数据库（→ `repositories`）
- 编排多个步骤 / 抛业务异常（→ `services`）
- 决定 JSON 长什么样（→ `services/serializers.py`）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `money.py` | `MONEY_SCALE=100`、`RATE_SCALE=1_000_000`、**`QTY_SCALE=100_000_000`**、`to_decimal`（任意输入→`Decimal` 的收敛入口）、`to_minor`、`to_micro`、**`to_qty_minor` / `from_qty_minor`**、`from_minor`、`from_micro`、`convert`、`round2` | 金额 / 汇率 / **证券数量**的唯一换算出入口（数量固定 8 位小数，覆盖基金份额与加密币精度） |
| `balances.py` | `compute_balances_minor`、`compute_net_worth`（**跳过系统科目**；`security_codes` 命中则按「数量 × 单价」估值）、**`security_value`**（数量 × 单价 → 金额）、**`account_value`**（账户展示口径：证券折算成金额、货币**保持原币不折汇率**）、**`net_worth_value`**（净资产口径：在 `account_value` 之上再对货币腿折汇率）、**`is_holding_account`**（是不是「按标的自动维护的持仓科目」）、**`is_wallet_account`**（是不是**钱包母账户** —— 那层壳自己不装钱，只为让「招行有人民币 + 美元」在底层是两个分立科目、在界面上是一张卡）、**`is_funding_account(account, leaves=None)`**（**「算不算一个资金账户」的唯一判据**：侧栏「账户 N」与投资模块的「投资现金」共用它，才不会两边各报一个数）、**`fund_account_id(tx)`**（买卖流水的**资金腿**账户 id：买入取 `account_id`、卖出取 `to_account_id`，**「某笔买卖经由哪个账户」的唯一判据**）、`is_liability_nature`、`account_sign_of`、`is_worth_account`、`EXCHANGE`、**`BUY` / `SELL`**、`WORTH_NATURES`、`JOURNAL_ONLY_NATURES` | 余额与净资产的**权威实现**（真实账户走交易法）；四个「账户口径」判据的唯一出口见下文「账户口径的四个唯一出口」 |
| **`cost_basis.py`** | **`METHODS`**（方法注册表：**`wavg`** 移动加权平均 / **`fifo`** 先进先出）、`DEFAULT_METHOD`、`normalize_method`（非法值静默回退默认）、**`sell_costs`**（交易 id → 该笔卖出的结转成本）、**`positions`**（账户 → `{qtyMinor, costMinor, oversoldMinor}`）、**`avg_cost_price_micro`**（剩余成本 ÷ 数量 → 与 `rate_micro` 同量纲的**成本均价**，供「没有行情时按成本价估值」用） | **持仓成本结转**：决定卖出按什么成本价出账，进而决定已实现投资损益。**减法反推**（剩余成本 = 累计成本 − 累计已结转）保证清仓后归零，不会因浮点累积留下尾差 、**`replay`**（从边界快照的持仓状态前推重放后续期间，产出与全文重算一致的 `sell_costs`）|
| `cycles.py` | `Cycle`、`cycle_of`、`previous_cycle`、`next_cycle`、`cycle_range_label`、`make_date`、`days_in_month`、`clamp_day`、**`resolve_period`** | 账单周期 + **月份算术的唯一出口**（`make_date`）；`resolve_period` 从个人模块下沉到核心层 |
| `catalog.py` | **`CURRENCY_KIND`**（`"currency"`，现金这个**保留类型**）、`CURRENCY_KIND_LABEL`（「现金」）、**`DEFAULT_INSTRUMENT_KINDS`**（标的类型目录的**种子默认值**：`bond`/`fund`/`stock`/`future`，含各自的**数量单位** `unit`（张 / 份 / 股 / 手）—— 只影响新建库，老库由 `seed.seed_instrument_kinds` 按 NULL 回填）、**`kind_options(instrument_kinds)`** / **`security_kind_options(instrument_kinds)`**（把目录压成前端下拉要的 `{v,lbl,unit}`，后者去掉现金，给「记一笔 · 买入」的类型下拉用）、**`HOLDING_FLAG`**（`"holding"`，持仓科目的标识）、**`ROOT_ASSET`**（持仓科目挂靠的资产根）、**`root_id_for(nature)`**（**「性质 → 根科目」的唯一映射**，数据源是 `ROOT_ACCOUNTS`；新建科目挂哪棵树、游离账户挂回哪里都问它，未知性质返回 `None`）、`ROOT_ACCOUNTS`、`DEFAULT_*`、`SYSTEM_ACCOUNTS`、**`INVEST_PNL_ACCOUNT`**（`inc_invest`「理财收益」，已实现投资损益的落点）、**`WALLET_FLAG`**（钱包母账户标记）、**`CONTRA_FLAG`**（备抵科目标记，累计折旧 / 累计摊销）、**`NON_FUNDING_ASSET_TYPES`**（不算资金账户的资产类型） | 核心层静态目录常量：标的类型、持仓 / 钱包 / 备抵标记、根科目、系统科目。业务类型枚举（账户类型、交易类型、分类树、`LIABILITY_TYPES` / `nature_for_type` 等）已迁至 `modules/personal/domain/catalog.py` |
| **`tx_types.py`** | **`TX_TYPES`**（全部已知类型，= 用户可建 + 引擎生成 + 企业专属）、**`USER_TX_TYPES`**（用户可建六型，与 `schemas.TxType` 契约**逐字互校**）、`ENGINE_TX_TYPES`、`ENTERPRISE_TX_TYPES`、逐型常量 `EXPENSE` / `INCOME` / `TRANSFER` / `EXCHANGE` / `BUY` / `SELL` / `SHARE_RECEIPT` / `SHARE_RELEASE` / `SHARE_REFUND` / `VOUCHER`、**`TX_SEMANTICS`**（逐型事实表，`TxSemantics`：`pnl` / `cash` / `security` / `engine_only` / `user_facing`）、语义集合 `SHARE_TYPES` / `ENGINE_ONLY_TYPES` / `SECURITY_TYPES` / `PNL_INCOME_TYPES` / `PNL_EXPENSE_TYPES` / `PNL_TYPES` / `CASH_INCOME_TYPES` / `CASH_EXPENSE_TYPES` / `FUND_MOVING_TYPES`、谓词 **`is_known`** / **`is_user_facing`** / **`is_engine_only`** / **`is_share`** / **`is_security_trade`** / **`is_income_pnl`** / **`is_expense_pnl`** / **`is_cash_income`** / **`is_fund_moving`** | **交易类型名与语义的唯一真相源**（见下文「交易类型（`tx_types.py`）」）。任何地方都不得再写 `tx.type == "expense"` 这类字面量比较 —— `backend/tests/tx_types_test.py` 用 AST 扫描冻结这一点 |
| `hierarchy.py` | `index_by_id`、`children_map`、`parent_map`、`leaf_ids`、**`is_leaf`**、`rollup_balances`、`depth_map`、`descendants_of`、`cycle_error`、`same_class_error`、`can_delete`、`category_presets` | 科目树（邻接表）纯函数工具：索引、结构查询、余额上卷、合法性校验 |
| `double_entry.py` | `DEBIT`、`CREDIT`、`GL_FX`、`GL_EQUITY`、`GL_CLOSING`、`FALLBACK_INCOME`、`FALLBACK_EXPENSE`、`INITIAL`、`CLOSING`、`CLOSING_PREFIX`、`OPENING_DATE`、`OPENING_PREFIX`、`DEBIT_BALANCE_NATURES`、`SUMMARY_VERBS`、`base_minor`、`balance_direction`、`quantity_text`、`entry_summary`、`line`、`exchange_gain_minor`、`pnl_account_id`、`build_journal`（收 `sell_costs` 与 `kind_units` 映射） | 复式记账分录生成（含**期初建账**）与汇兑损益演算；结转凭证由 `closing.py` 生成后并入。**凭证摘要的唯一出口** `entry_summary`：备注优先，没填就按业务形态生成（`买入 1000 股 贵州茅台` / `转账 A → B` / 收支退回分类名）—— 摘要为空在会计上不合格，而买卖自带全部信息 |
| `closing.py` | `PERIOD_RE`、`parse_period`、`period_of`、`period_label`、`period_bounds`、**`CLOSING_ERROR_CODES`**、**`evaluate_close_order`**、**`evaluate_reopen_order`**、**`preview_token`**、`net_minor`、`schedule`（收 `sell_costs`）、`find`、`entries_from_schedule`、`closing_entries` | 会计期间工具 + **结账 / 反结账顺序判定** + **预览令牌**（canonical SHA-256）+ **结转计划**（逐期损益 / 结转额）+ **结转凭证**生成 、**`empty_pending` / `apply_flows` / `pending_from`**（结转累计额跨期状态机：空态 → 累加一期发生额 → 从封面额恢复，供 `schedule` 逐期结转复用）|
| **`release_version.py`** | **`VERSION_PREFIX`**、**`normalize_version(tag)`**、**`version_key(version)`**、**`version_gt(left, right)`**、**`version_eq(left, right)`**、**`sort_versions(versions)`** | **发布版本号判据的唯一出口**：tag 归一（`v0.06` / `V0.06` → `V0.06`，非版本 tag 返回 `None`）、**数值元组比较**（`V0.10 > V0.9` —— 字符串比会把 `0.10` 判成比 `0.9` 小）、**缺省段补 0**（`V0.06` 与 `V0.06.0` 是同一版本，否则更新器会反复提示有新版却装不上）、排序。系统更新机制（检测 / 安装 / 回滚）与版本号展示都调这里，**任何地方都不得再写第二份版本比较** |
| **`ledger_roles.py`** | **`ROLE_RANK`**、**`role_at_least(role, minimum)`**、**`can_manage_closing(role)`** | **账本角色判据的唯一出口**：`owner` / `admin` / `write` / `read` 的等级比较只在这里定义；月末结账只允许 owner / admin。系统管理员 `users.is_admin` 与账本角色正交，不参与本层判据 |
| **`plans.py`** | **`schedule`**（各期之和**严格等于**总额：尾期用「总额 − 已分摊」兜底）、`_add_periods`、`MONTHLY` / `BIWEEKLY` / `QUARTERLY` / `WEEKLY` / `YEARLY`、`INTERVAL_LABELS` | **按期间循环记账的纯算法内核**：分期付款与折旧摊销共用「按期间排期 + 均摊推算」，算法与业务类型无关 —— 原 `modules/personal/domain/installments.py` 的 `schedule` 下沉到这里 |
| **`audit.py`** | **`ACTIONS`**（12 种动作：create / update / delete / restore / purge / clear / import / export / execute / skip / archive / other）、**`ACTION_LABELS`**、**`TARGET_TYPES`**（35 种资源）、**`TARGET_LABELS`**、`_RESOURCE_PREFIXES`（路径前缀 → 资源，**长的排前面**）、`_PATH_ACTIONS`（路径尾段 → 动作的覆盖表）、`MUTATING_METHODS`、**`resource_of(path)`**、**`action_of(method, path)`**、**`target_id_of(path)`**、**`summarize(action, target_type, target_id)`**、**`is_recordable(method, path)`** | **操作日志的词汇表与判据**（纯函数、零 IO）：把一次 HTTP 请求压成 `(动作, 资源, 目标 id, 中文摘要)` 四元组，并判定「这次要不要记」。🚨 它是**中间件的唯一判据来源** —— `services/audit.py::AuditMiddleware` 只做「何时调用」，**不做任何字符串判断**；把这套 `if path.startswith(...)` 抄进服务层，两处就会各有一套口径，症状是「日志页里某些操作悄悄归到了 other」。⚠️ `MUTATING_METHODS` 只含 `POST/PUT/PATCH/DELETE`（读请求不记），`/api/auth/login` 在 `_SKIP_PATHS` 里被显式排除（**它不是「写数据」而是「发令牌」**，记下来只会在日志里堆一排登录记录；同一条理由下还排除了 `POST /api/attachments/storage-test` 与 `POST /api/attachments/drive/download-url` —— 两个「用 POST 表达的只读操作」，不排除就会在日志里长出「新增附件」而其实一个都没新增），`/api/audit` 整个前缀在 `_SKIP_PREFIXES` 里（**否则翻一页日志就多一条日志**）。设计与取舍见 [操作日志.md](../../../docs/核心/操作日志.md) |
| `checkpoint.py` | `accounts_digest`、`rates_digest`、**`fingerprint`**、`empty_state`、`normalize_state`、`state_payload`、`lots_for_replay`、**`advance`**、`watermark_matches` | **边界快照**（纯函数）：口径指纹（科目集合 / 汇率数据摘要）、累计状态 JSON 的归一与序列化、`advance()` 把一期（转账 / 买卖 / 结转）推进一步、`watermark_matches()` 校验快照水位与当前结账状态一致 |
| `recompute.py` | `GLOBAL_REASONS`、`period_range`、`latest_period_of`、**`resolve_scope`**、`assert_balanced`、`assert_net_identity` | **影响范围判定**（纯函数）：由变更集 `ChangeSet` + 期间表 `PeriodTable` 推出 `RecomputeScope`（LOCAL 局部 / GLOBAL 全账 + 12 个原因码）；`assert_balanced` / `assert_net_identity` 是四条缝不变量里的两条断言 |
| `__init__.py` | — | 层说明 |

> **已迁移的文件**：
> - `reconciliation.py` → `modules/personal/domain/reconciliation.py`（账单周期对账，个人消费场景特有）
> - `analytics.py` → `modules/personal/domain/analytics.py`（统计聚合，个人消费分析维度）
> - `installments.py` → 已下沉为**本层的 `plans.py`**（分期 / 折旧共用的期间推算内核，业务无关故留在核心层）

---

## 几个关键规则

### 交易类型（`tx_types.py`）—— 唯一真相源

「交易类型」（`Transaction.type`）的**名字**与**语义**只有一份：`tx_types.py`。
2026-10-20 收敛前实测，全后端有 **47 处**把类型名当字符串字面量比较
（`tx.type == "expense"`），其中两处是**不报错的静默错误** —— 结账后试算平衡表
挂消不掉的残额、导出再导入静默丢字段。

| 谁来问 | 问什么 | 不要做什么 |
| --- | --- | --- |
| `balances.py` / `closing.py` / `double_entry.py` | `EXPENSE` / `INCOME` / `SHARE_TYPES` 等常量 | 不要重新定义（三个文件现在都只是 re-export，测试会校验**同一对象**） |
| `modules/personal/domain/analytics.py` | `is_income_pnl(type)`（**损益口径**：`share_release` 算收入） | 不要写成「收入集合」一把抓 |
| `modules/personal/domain/reconciliation.py` | 逐型常量（**现金口径**：只认 `income`） | 不要把 `analytics` 的口径搬过来 |
| 任何新代码 | 常量 + 谓词 | **不得**再写 `type == "字面量"`（护栏会红） |

⚠️ **同一类型在不同口径下可以不同，这是事实差异不是分叉。** 典型是
`share_release`（摊销确认收入）：损益口径里它是收入（钱在 `share_receipt`
那天到账，那天净资产不变），现金口径里它不是现金流入。所以本文件给的是
**事实**（`TX_SEMANTICS` 的 `pnl` / `cash` / `security` 字段），由各处按需挑用；
把两个口径合并成一个集合是错的。

护栏：`backend/tests/tx_types_test.py`（18 项，不起服务）钉住四件事 ——
契约 `TxType` ↔ `USER_TX_TYPES` ↔ 两侧模块目录逐字一致、逐型语义齐备、
**全后端不得再有字面量比较**（AST 判定）、前端 `forms/tx-form.js` 与
`views/tx.js` 必须覆盖全部用户可建类型。

### 账户口径的四个唯一出口

「什么算账户」「某笔买卖经由哪个账户」这四件事**只在这里定义一次**。别在服务层或前端
另写一份判据 —— 两边判据一分叉，症状是**两边都不报错的错**（侧栏说 8 个账户、投资模块列 9 个；
账户详情说你有茅台、投资页说没有）。

| 判据 | 出口 | 谁在读 | 定义 |
| --- | --- | --- | --- |
| 算不算**资金账户** | `balances.is_funding_account(account, leaves=None)` | 侧栏「账户 N」计数、投资模块的「投资现金」（只多套一层「分组在范围内」） | 四重排除：系统科目、非资产 / 负债性质、根与中间层（`meta_data.root`）、持仓科目（`meta_data.holding`）；`leaves` 给叶子集则再按叶子过滤 |
| 是不是**钱包母账户** | `balances.is_wallet_account(account)` | 账户页分组、记流水下拉的整户聚合 | 只看 `meta_data.wallet` 标记（创建时打的：`ledger.create_wallet` / `seed.upgrade_accounts_to_wallets`） |
| 某笔买卖**经由哪个账户** | `balances.fund_account_id(tx)` | 个人模块「本账户买卖过哪些标的」、投资模块把持仓派生归属到账户集合 | 买入取 `account_id`、卖出取 `to_account_id`，其余类型 `None` |
| 算不算**备抵科目** | `balances.is_contra_account(account)` | 折旧 / 摊销计提分录的贷方腿 | 只看 `meta_data[CONTRA_FLAG]`（累计折旧 / 累计摊销）。它是资产的减项，**余额方向与正常资产相反**，既不是资金账户也不是转账目标 |

> 这四个 `balances` 判据都是**只看标记**的纯函数，没有任何数据库访问。
> 改判据时改这里一处即可。
> ⚠️ **这四条目前没有独立的单测断言**（`smoke_test.py` 里查不到 `is_funding_account` /
> `fund_account_id` / `is_wallet_account` / `is_contra_account` 的引用），它们是被账务断言
> **间接**覆盖的 —— 改判据后必须跑完整冒烟，不能只跑单测。
>
> 📌 `is_transfer_counterparty`（「能不能当转账对手方」）**全仓库已不存在**：
> 2026-10-18 作为死函数随 `4393957 refactor: 消除前后端冗余代码` 删除，
> `balances.py` 里已没有任何「转账对手方」判据 —— 别再照着旧文档找它。
> 「谁算资金账户」一律以 `is_funding_account` 为准。

### 播种实体的 ID 作用域（`catalog.scoped_id`）

| 符号 | 作用 | 谁在用 |
| --- | --- | --- |
| `catalog.scoped_id(base_id, scope)` | 给基础 ID 拼上作用域 token（`f"{base_id}__{scope}"`）；**`scope is None` 时原样返回**（向后兼容无认证场景） | `closing.py`（结转分录的各系统科目）、`double_entry.py`（期初权益 / 投资损益 / 汇兑分录）、`catalog.py` 自身 |
| `catalog.ledger_scope_token(ledger_id)` | 账本 id → token（`led_xwzlyvtl7` → `l_wgd48enx9`）。剥掉 `led_` 前缀是为了守住 32 字符列宽（见 `SCOPED_ID_COLUMN_WIDTH`） | `repositories.base.BaseRepository.scope_token`（唯一取 token 的出口） |
| `catalog.user_scope_token(user_id)` | 用户 id → token（`u_95bmppnx7` 原样，与账本化之前的老 id 逐字一致） | 同上，只在「这个库还没有账本」的过渡态用 |
| `catalog.root_id_for(nature, scope)` | 「性质 → 根科目」的唯一映射，内部调 `scoped_id` | `services/ledger.py` 新建科目 / 改性质 / 收编游离账户、`services/seed.py` |
| `catalog.resolve_scoped_id(base_id, existing, scope)` | 把**纯推导**的基础 id 解析成库里**真实存在**的那个 id：先试 `scoped_id(base, scope)`，再按 `base + "__"` 前缀找（老账本的历史 `__u_<uid>` 行），都没有才退回推导值。`existing` 传该账本全部科目 id | `domain/double_entry.py`（`gl_equity` / 投资损益 / `gl_fx`）、`domain/closing.py`（`gl_fx` / `gl_closing`）、`services/fx_pnl.py`（按 `gl_fx` 取数） |
| `catalog.resolve_root_id_for(nature, existing, scope)` | 同上的「根科目」版本（内部对 `ROOT_ACCOUNTS` 里那个基础 id 调 `resolve_scoped_id`）。未知性质返回 `None` | `services/ledger.py` 的 `_existing_root`（新建科目 / 改性质 / 钱包 / 持仓科目的兜底父指针、无分类兜底） |

> 这是**系统科目 / 科目树 / 分类树 / 默认分组标签对象能按账本各存一份**的底层机制：
> `ROOT_*` / `GL_*` / `FALLBACK_*` 都是常量 id，落到库里必须经它加后缀。
> ⚠️ **凡是在分录 / 结转里写系统科目 id，都必须走 `scoped_id`** ——
> 漏一层会让不同账本（或不同用户）的系统科目串到同一行，是那种「不报错、
> 只是余额慢慢不对」的坑。同族的 `root_id_for(nature, scope)` 已经内部调它。
>
> 🚨 **作用域基准是账本，不是用户**（2026-10-14 修）。按 `user_id` 加域的年代，
> 第二本账本播种时**每个 id 都判定为已存在**（其实属于第一本账本）⇒ 整棵骨架被
> 静默跳过 ⇒ 新账本连五个根科目都没有，表现为「新增分类提示成功却看不到」。
> 取 token 一律走 `Repositories.scope_token`（= `BaseRepository.scope_token`），
> 它与 `scope()` 的隔离优先级（`ledger_id > user_id`）**逐字一致**；
> 两处一旦分叉，造出来的 id 和查出来的条件就会错开。
>
> 🚨 **`scoped_id` 是纯推导，推导值不保证在库里**（2026-10-16 修）。账本化之前
> 播种的老账本，骨架 id 的后缀是 `__u_<uid>`；而 `scope_token` 早已是账本优先的
> `l_<账本id 短串>`。老账本的历史行**按设计不改写**（见《多账本与企业级用户体系
> 设计》§15.5），于是「算出来就当它存在」的调用点必然踩空：
> 写分录 → `journal_lines.account_id` 外键 500（**任何写操作都挂**，典型症状是
> 通知设置存不进去）；挂新科目 → `_ensure_parent` 报 400「父科目不存在」
> （新建账户 / 收支分类整个不可用）；按 `gl_fx` 取数 → **静默返回 0**（读路径不报错）。
> **写分录 / 挂科目 / 按科目取数一律先解析**：`resolve_scoped_id` /
> `resolve_root_id_for`（`services/ledger.py` 的 `_existing_root` 是后者的一层包装）。

**结构图 / 资产构成取数口径**：`worth_leaves(accounts, *, include_holdings=False)`
把「未归档、非系统、资产/负债类、叶子、非持仓科目」五条过滤收在一处
（结构图用默认口径；「资产构成」传 `include_holdings=True` 把标的持仓收回来）。
凡是要画树 / 求和的地方都从这里取集合，别各写一份过滤。

### 金额符号（`balances.py`）

| 交易类型 | 资产类账户 | 负债类账户（乘数 `-1`） |
| --- | --- | --- |
| `expense` 支出 | 减少余额 | **增加欠款** |
| `income` 收入 | 增加余额 | 减少欠款 |
| `transfer` 转出 | 减少余额 | 减少欠款（即还款） |
| `transfer` 转入 | 增加余额 | — |
| `exchange` 转出 | 减少 `amount`（转出币种金额） | 减少欠款 |
| `exchange` 转入 | 增加 `toAmount`（**转入币种**金额） | — |
| `buy` 资金腿（转出） | 减少 `amount`（付出的资金） | 减少欠款 |
| `buy` 持仓腿（转入） | 增加 **`qty`**（标的**数量**，×1e8） | — |
| `sell` 持仓腿（转出） | 减少 **`qty`** | — |
| `sell` 资金腿（转入） | 增加 `amount`（收回的资金） | — |

> ⚠️ **买入 / 卖出的两条腿一个是金额、一个是数量**，所以它是唯一不能靠 `amount_minor`
> 一刀切的类型（兑币靠 `to_amount_minor`，买卖靠 `qty_minor`）。由此推出的硬约束：
> **持仓科目的余额是「数量」，不是钱**——`compute_net_worth` 靠 `security_codes` 识别出它，
> 走「数量 × 单价」估值；任何新增的持仓 / 估值求和也必须先估值再相加，
> 直接对余额求和会把「1000 份」和「1000 元」加在一起，**不报错、但结果是错的**。
>
> 🤖 **那条「数量腿」的科目由后端按标的自动维护**（`ledger._resolve_instrument_account`），
> 用户侧只谈「资金账户 + 标的类型 + 标的代码」，没有「证券账户」这个概念。
> 判据是 `meta_data.holding`（`catalog.HOLDING_FLAG`），`balances.is_holding_account()`
> 是唯一出口；`balances.worth_leaves()` 也要把它排掉，否则持仓会以「账户」的身份
> 混进结构图与币种分布。

负债类账户的 `initial_balance` 语义是「初始欠款」。

> **入参契约**：`compute_balances_minor(accounts, transactions, ...)` 拿到的 `transactions`
> 必须是**已经过滤好的**。域层是纯函数、不认识 `deleted_at`，回收站里的流水由调用方
> （`repos.transactions.list()`）在仓储层就剔掉了。手工传全量行进来，已删除的流水会被
> 重新算进余额——不报错，只是数错了。`compute_net_worth`、`analytics.summarize` 同理。

> ⚠️ 兑币（`exchange`）两条腿**币种不同**，所以转入方不能用 `amount_minor`
> （那是转出币种金额），必须用 `to_amount_minor`；缺失时回退 `amount_minor`，
> 以保证 `to_amount_minor` 为 0 的历史数据行为不变。

### 账单周期（`cycles.py`）

账户有 `cycleStartDay`（1–28）与 `cycleEndDay`（1–31）：

- `S <= E`（不跨月）：当月 S 号 → 当月 E 号
- `S > E`（跨月）：当月 S 号 → **次月** E 号
  例：信用卡 `5 → 4`，则 9 月 10 日属于 `[8/5, 9/4]`
- `E = 31` 兜底为该月最后一天（避免 2 月越界）
- 起始日上限 28（`MAX_SAFE_START_DAY`），避免 2 月无 29/30/31

> ⚠️ `previous_cycle` / `next_cycle` 的锚点必须取本期**之外**（`start - 1` / `end + 1`）。
> 曾经写成 `end - 1` / `start + 1` —— 那两个日期**仍落在本期区间内**，`cycle_of` 原样返回当期，
> 于是「上一期 / 下一期」显示成同一个区间（跨月周期 `5→4` 同样中招）。
> 这个错不报错、不抛异常，只是翻页翻不动。

#### `make_date`：月份算术的唯一出口

`make_date(year, month0, day)` 收 **0-based 月份**，越界自动归一化（`month0=12` → 次年 1 月，
`month0=-1` → 上年 12 月），并把 `day` 夹到该月最后一天（`clamp_day` / `days_in_month`）。

域内所有「加减 N 个月」都必须走它：`plans.py` 的期间推进、
`closing.py::period_bounds`（`make_date(y, m, 1) - 1 天` 直接拿到月末，不必再分叉 12 月）。
之前这两处各有一份自己的月份加法（一份私有函数 + 一份内联的 `calendar.monthrange`），
已全部收敛。月份算术的三个小工具也在这层：`shift_month`（按 0-based 月份平移）、
`month_key`（`YYYY-MM` 键，账单分组用）、`month_label`（`YYYY年M月` 展示文案）。

### 账单周期对账（`modules/personal/domain/reconciliation.py`）

对账页要的两件事：**逐笔清单**（`cycle_rows`）与**收支汇总**（`cycle_flows`）。
三条口径：

1. **只算收入与支出**。转账 / 换币是账户之间的搬运，不是账单上的收支；
   计进「总收入 / 总支出」会让期末余额与账单对不上。与
   `analytics.summarize(exclude_transfer=True)` 同口径。转账的净影响单独给
   （`transfer_net_minor`），让「期初 + 收入 − 支出 + 转账净额 = 期末」在界面上可自证。
2. **只取该账户自己那条腿，用账户币种**。换币的转入方是另一个币种，先折本位币再相加
   会得到一个银行账单上不存在的数 —— 对账是逐笔对，币种必须与账单一致。
   所以这里**不需要** `rate_micro`。
3. **余额方向沿用 `balances.compute_balances_minor`**，负债账户的「期末余额」就是欠款额
   （正数），这里不再翻一次符号。

> 核对结果（哪几笔打了勾）**不在这一层**：它落在 `transactions.reconciled_at`，
> 由 `services/ledger.complete_reconciliation` 写。域层保持无状态。

### 分期计划（`plans.py`）

把总额（含手续费）按 `periods` 均摊，**尾期用「总额 − 已分摊」兜底**，
保证各期之和严格等于总额，不会因四舍五入丢分。
间隔支持 `monthly` / `biweekly` / `quarterly`。

这一层还是**全部计划类模块共用的排期内核**（分期 / 折旧 / 定期交易 / 待办的时间规则都调它）：
`kind_of(plan)`（`payment` 分期 / `depreciation` 折旧，按 kind 分派业务语义）、
`calculate_next_date(start, n, interval)`（第 n 期的到期日，待办时间规则复用）、
`fit_schedule(...)`（把旧数据适配成排期行）、`summary(plan, rows=None)`（把计划 + 各期行
压成一份「已还 / 待还 / 期数 / 进度」统计，`rows` 省略时只回计划自身字段 ——
`services/plans.py` / `routers/meta.py` 的试算预览 / 折旧模块的 `plans.py` 都调它）、
`ScheduleContext`（费率 / 期数 / 周期数的
上下文快照，`periods_per_year` / `period_rate` / `fee_rate_from_percent` 是它的配套纯函数）。

> ⚠️ **`summary` 这个名字在别处还有两个同名的**，别混：
> `domain/plans.py::summary`（本节，排期统计）、`modules/income_share/domain/amortization.py::summary`
> （分摊摊销统计）。两者算法完全不同，只是都叫「把一堆行压成统计」。
> 而**记账摘要**的唯一出口是 `double_entry.entry_summary()`（见下节），**不叫 `summary`**。

### 统计聚合（`modules/personal/domain/analytics.py`）

原先全部在前端算（`renderMonthlyBars` / `renderCategoryDonut` / …），
现已下沉到后端，前端只负责把返回数组画成图。配色常量 `CHART_PALETTE` 也在这里。

### 复式记账（`double_entry.py`）

每笔交易对应一张凭证（`JournalEntry`），内含若干借贷分录行（`JournalLine`）。

**方向约定**：钱进账户 = 借（debit），钱出账户 = 贷（credit），与科目性质解耦。

| 交易类型 | 借方 | 贷方 |
| --- | --- | --- |
| `income` | 账户 | **收入科目**（科目树叶子，如 `inc_salary`） |
| `expense` | **支出科目**（科目树叶子，如 `exp_food_lunch`） | 账户 |
| `transfer` | 转入账户 | 转出账户 |
| `exchange` | 转入账户 + 汇兑损益（若有） | 转出账户 |
| `buy` | **持仓科目**（按**实付本位币金额**入账，含手续费） | 资金账户 |
| `sell` | 资金账户（按**实收本位币金额**入账）+ 投资损失（若亏） | **持仓科目**（按**结转成本**出账）+ 投资收益（若赚） |

> 「持仓科目」= 后端按标的代码自动维护的那个科目（`meta_data.holding`），
> 不是用户建出来的账户。下表里与之对应的「证券」字样是同义。

**汇兑损益（点差口径）**：两条腿都用**交易日中间价**折算本位币，差额由 `gl_fx` 兜平——
损失借记、收益贷记。

- 转出腿：金额固定，本位币金额取交易上冻结的 `base_amount_minor`（即按成交时的结算汇率折算，
  `rate_micro` 语义是「转出币种 → 本位币」）。**不做移动加权平均**，所以历史损益不会随外币中间价变动而漂移。
- 转入腿：按 `rate_for(to_currency, tx.date)`（交易日中间价）折算本位币，再与转出腿相减得 `gain`。
- 两条腿同用中间价 → 损益 = 「实际成交 vs 当日中间价」的点差，与净资产口径同源，
  满足恒等式 `Δ净资产 = 收入 − 支出 + 汇兑损益`。

> 历史教训：早期版本对转出腿用「移动加权平均账面汇率」、转入腿用当日中间价，
> 结果是损益与净资产**符号相反**，且外币中间价一改，历史损益重算后跟着变。
> 现已统一为「两条腿同取交易日中间价」。`build_journal` 因此不再收 `rate_map`，
> 而是收一个 `rate_for(code, on_date) -> int` 回调（由 `services` 注入 `fx_service.rate_for`），
> 这样纯函数层不必自己拼汇率表。

**损益的读取方**：`gl_fx` 分录由 `services/fx_pnl.py` 聚合后并入收支统计
（详见 `services/README.md` 与 `routers/README.md` 的 `/api/fx-pnl`）。

> ⚠️ **`gl_fx` 的语义严格锁死为「交易日中间价点差」，只认 `exchange` 来源**。
> 早期版本把买卖差额也塞进 `gl_fx`，于是「买 10 元卖 15 元」被当成汇兑收益并进收支统计，
> 汇兑页的合计与逐笔明细还对不上（明细只列 `type=="exchange"` 的行）。现在 `build_journal`
> 不再为 `buy` / `sell` 生成 `gl_fx` 行，`services/fx_pnl.py` 也按来源二次过滤。

### 买入 / 卖出口径：成本口径（`cost_basis.py`）

证券的两条腿一个是金额、一个是数量，所以**卖出时「出掉多少成本」必须由成本结转方法决定**，
不能沿用成交价。三条已定型的规则：

1. **手续费资本化**。买入的持仓腿按**实付**本位币金额入账（= 数量 × 单价 + 手续费），
   两条腿本位币金额恒等、**不产生 `gl_fx`**。手续费因此变成持仓成本的一部分，
   既不会污染生活支出统计，也不必另开科目承接。
   卖出反之：资金腿按**实收**金额入账（= 数量 × 单价 − 手续费），手续费冲减处置收入。
   > 前端不存「手续费」字段：金额本身就是含费后的数，编辑时按 `|金额 − 数量 × 单价|` 反推，
   > 方向按买卖各取一次（卖出那笔金额更小，照搬买入的减法会反推出一个负数手续费）。
2. **已实现损益 = 实收 − 结转成本**，全部投向 `INVEST_PNL_ACCOUNT`（`inc_invest`「理财收益」）：
   赚了贷记（余额为正）、亏了借记（余额为负）。不碰任何收支科目，也不新建系统科目。
   结转成本由 `cost_basis.sell_costs()` 按 `settings.cost_method` 算出后注入 `build_journal`。
3. **试算平衡表因此是「成本口径」**：持仓科目的分录法余额 = **剩余持仓的成本**，
   而不是市值。卖出按成本价结转 → 借贷两边必然相等 → 试算平衡保得住。
   市值与未实现浮盈走估值路径（`balances.account_value` / `services/positions.py`），
   不进复式账。
4. **成本价还有第二个用途：没有行情时的兜底市价**。`avg_cost_price_micro(cost_minor,
   qty_minor)` 把「剩余成本 ÷ 数量」换算成与 `rate_micro` 同量纲的单价，供
   `services.balances.valuation_price_map` 在「`fx_rates` 无日价、`currencies.rate_micro`
   也还是兜底 1」时使用 —— 也就是「**数据库里没有价格，市场价默认就是成本价**」。
   数量为 0（已清仓）或成本为 0 时返回 0（**刻意不返回 1e6**，那会被下游当成真实价格）。

> ⚠️ **回放顺序必须是 `date → created_at → id`**，不能只按 `(date, id)`。
> `new_id()` 是「6 位随机 + 3 位时间戳」，同一天里的 id 顺序是**随机**的；
> 只按日期排序会让卖出偶尔排在买入之前，成本算成 0、差额全变成已实现收益。
> 这个 bug 不报错、只在部分数据下现形，是变异测试（故意注入非退化买卖价）才抓出来的。

> ⚠️ **移动加权平均只用于持仓成本**，绝不能推广到汇兑口径。
> 汇兑损益坚持「两条腿同取交易日中间价」，历史损益才不会随中间价变动而漂移
> （上面「汇兑损益（点差口径）」那节的历史教训）。

**期初建账**：账户的 `initial_balance_minor` 也要入账，否则 `gl_equity` 永远没有分录行、
「由分录反推的账户余额」会缺掉期初部分、试算平衡只是个空壳。`build_journal` 因此会先为
每个期初余额非 0 的真实账户生成一张 `initial:<账户id>` 凭证（`source_type="initial"`，
日期为 `OPENING_DATE` = `1970-01-01` 哨兵，保证任何「截至某日」的查询都包含它）：

| 账户类型 | 账户方 | 对方科目 |
| --- | --- | --- |
| 资产（期初是借方） | 借 账户 | 贷 `gl_equity` |
| 负债（期初是贷方） | 贷 账户 | 借 `gl_equity` |

折算汇率取**当前中间价**（与 `state.rate_map` 同一取值），理由和汇兑损益一样：期初权益
必须与净资产同源。**不要**用 `OPENING_DATE` 去查汇率 —— 那天之前没有 `fx_rates` 行，
会静默回退到 `currencies.rate_micro` 建档价（汇率口径分叉的老坑）。

**余额方向（`balance_direction`）**：分录行的 `base_amount_minor` 是借贷原始符号（借正贷负），
要乘上余额方向系数才是会计意义上的「科目余额」：

| 科目性质 | 余额方向 | 分录 signed | 显示余额 |
| --- | --- | --- | --- |
| `asset` | 借（+1） | `+amount` | `+amount` |
| `liability` | 贷（−1） | `−amount` | `+amount` |
| `expense` | 借（+1） | `+amount` | `+amount` |
| `income` / `fx` / `equity` | 贷（−1） | `−amount` | `+amount` |

乘上方向后，**分录反推的真实账户余额与 `compute_balances_minor` 的同号同值**
（smoke §7e 有逐户断言）。所以系统科目的卡片显示才符合直觉：
`gl_fx` 为正 = 净收益，为负 = 净损失。

> ⚠️ **净资产必须跳过系统科目**（`compute_net_worth` 已内置该判断）。系统科目是分录对手方，
> 净资产的变动早已隐含在真实账户里；再把它们的余额算进 `assets` 就是重复计算。
> 同理 `analytics.currency_distribution` / `account_structure` 也一律跳过。

**系统科目**（`catalog.SYSTEM_ACCOUNTS`，3 个）：
`gl_fx`（汇兑损益）、`gl_equity`（期初权益）、`gl_closing`（结转损益），
随启动自动补齐，不面向用户列表。

> `gl_income` / `gl_expense` 已在「分类 = 账户」改造中**退役** —— 收入 / 支出
> 各自成树，两棵树的根（`root_income` / `root_expense`）承担「本期合计」的职责。
> 老库里残留的这两行由 `seed.retire_legacy_accounts()` 在启动时**归档**（不删除：
> 万一还有分录行指向它们，删了会把试算平衡打歪）。

> `gl_closing` 是月末结账的落点：结转凭证把**全部损益类科目**（收入 / 支出两棵树的
> 每个叶子 + `gl_fx`）的余额转到它身上，
> 于是「本期损益」从损益类科目搬进了权益类科目。
> 它**在结过账之前没有任何分录行**，所以不会出现在按分录成表的试算平衡表里
> （`counts.systemAccounts` 是按账户表数的，恒为 3 —— 两个数字口径不同）。

### 月末结账（`closing.py`）

三件事，都是纯函数：

1. **期间工具** —— `parse_period("2026-08")` / `period_of(date)` / `period_bounds(period)` /
   `period_label`（转成「2026 年 8 月」给界面用）。月份边界一律用
   `date(y + (m == 12), m % 12 + 1, 1) - 1 天` 推算，**不要手写 `-31`**。
2. **结转计划** —— `schedule(accounts, transactions, ..., closed_periods, sell_costs)` 逐期给出
   本期收入 / 支出 / 汇兑损益发生额，以及**已结账期间实际结转了多少**（`carry`）。
   `sell` 期间也要走 `sell_costs`：已实现投资损益按**符号**折进 income / expense 桶，
   同时逐科目累积 `invest_account`（`inc_invest`），保证结账后该科目归零 —— 否则它会有余额
   却不在损益类科目清单里，结账后留下一个冲不平的尾巴。
   未结账的期间 `carry` 留空；一旦某期结账，此前所有未结账期间的累计额会**一并结转**
   到该期（`sweepsEarlier` + `sweptPeriods`）—— 这就是「跳过 7 月直接结 9 月」也能结平的原因。
3. **结转凭证** —— `entries_from_schedule(schedule_rows, base_currency=…)`：一张凭证四类行，
   损益科目反向清账、差额进对方科目 `gl_closing`。本期有余额才生成行，
   全 0 的空期间只占用「已结账」状态、**不产生空凭证**（空凭证只会污染凭证明细页）。
   `closing_entries(...)` 是 `schedule + entries_from_schedule` 的便捷组合。

**结账顺序与预览令牌也在这层。** `evaluate_close_order` 必须同时挡住「更早可见期间未结账」
和「更晚期间已结账」，`evaluate_reopen_order` 只允许撤销最后一个已结账的可见期间；
稳定错误码闭集是 `CLOSING_ERROR_CODES`。`preview_token` 把结账单的金额、期间与已结账集合
做 canonical JSON 后取 SHA-256，供「预览后数据变了就不许确认」这一条使用。

> 这一层**只算不落库**：`closed_periods` 由 `services/closing.py` 从库里读出来喂进来，
> 生成的凭证再由 `services/journaling.py` 写进 `journal_lines`。
> `schedule` 内部仍按「累计未结转额」推进，是为了让增量重算与空月份共用同一段算法；
> **对外 API 已强制按月顺序**，正常路径不会跳结更早的可见期间，`sweepsEarlier` 不应被当成
> 「允许跳月」的依据。

---

## 依赖关系

- **依赖**：仅标准库 + `decimal`，以及**同层内部**互相引用
  （`balances → catalog, money`；`double_entry → money, hierarchy, catalog`；
  `balances → hierarchy`；`closing → hierarchy, catalog`；`cost_basis → money, catalog`）
- **被依赖**：`services`、少数 `routers`（`meta` 取枚举与方法注册表，`accounts` 取周期）、`modules/personal/`
- **不变式**：**不得出现任何 `from ..db` / `from ..repositories` 导入**。
  一旦领域层开始读库，它就不再可单测了。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 新增账户类型 / 交易分类 | `catalog.py` 加枚举（会自动通过 `GET /api/meta` 供前端渲染） |
| 改金额精度或缩放 | `money.py` 的 `MONEY_SCALE` / `RATE_SCALE`（改动会波及全库，谨慎） |
| 加一条统计维度 | `modules/personal/domain/analytics.py` 加纯函数 → `modules/personal/services/state.py` 组织成接口返回 |
| 调整余额符号规则 | `balances.py`（这是唯一权威实现，前端不再参与计算） |
| 加一种成本结转方法 | `cost_basis.py` 的 `METHODS` 注册表加一项 → `schemas/contracts.py` 的 `CostMethod` 加字面量 → 前端设置页下拉自动跟着 `GET /api/meta` 长出来 |
