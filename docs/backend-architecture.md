# 后端架构

> **本文只讲"大架构"和"该去哪看"，不重复各层的实现细节。**
> 每一层的完整说明（文件清单、对外接口、约束、改动指引）都在该层目录下的 `README.md` 里，
> 本文通过下面的**分层指引表**直接引用，查证时点进去即可。

---

## 一、后端全景

```
个人记账工作台/
├── frontend/          纯渲染层：无业务计算，只消费 /api/state 等接口的结果
├── backend/           后端工程（本文主角）
└── docs/              文档中心（本文件所在处）
```

后端是**单体 FastAPI 应用 + 分层架构**：所有业务逻辑在服务端，前端不做任何金额计算、
余额推导或统计聚合。同一套后端代码支持 SQLite 与 PostgreSQL，切换只改配置。

---

## 二、分层模型

八个单元，七个是功能层（各自一个目录 + 一个 README），外加一个组装根。

| # | 层 | 目录 | 一句话职责 | 详细文档 |
| --- | --- | --- | --- | --- |
| — | 组装根 | `app/main.py` | 唯一知道"有哪些层"的地方：中间件、错误处理、路由装配、静态托管 | [app/README.md](../backend/app/README.md) |
| ① | 内核层 | `app/core/` | 配置加载（`Settings`）+ 请求级依赖装配（`get_repos`）+ **提交时机中间件** | [core/README.md](../backend/app/core/README.md) |
| ② | 数据层 | `app/db/` | 方言差异收敛 + Engine/会话/事务 + ORM 模型 | [db/README.md](../backend/app/db/README.md) |
| ③ | 仓储层 | `app/repositories/` | 全项目唯一的数据库读写入口，一套接口屏蔽两种库 | [repositories/README.md](../backend/app/repositories/README.md) |
| ④ | 领域层 | `app/domain/` | **纯函数**业务算法：金额、余额、周期、分期、统计（无 IO，可单测） | [domain/README.md](../backend/app/domain/README.md) |
| ⑤ | 服务层 | `app/services/` | 业务编排：校验 → 换算 → 落库 → 副作用 → 整形出参 | [services/README.md](../backend/app/services/README.md) |
| ⑥ | 契约层 | `app/schemas/` | 请求体（入参）校验模型 | [schemas/README.md](../backend/app/schemas/README.md) |
| ⑦ | 接口层 | `app/routers/` | HTTP 边界：薄到一眼看完 | [routers/README.md](../backend/app/routers/README.md) |
| — | 测试 | `tests/` | 接口冒烟测试（604 项断言） | [tests/README.md](../backend/tests/README.md) |
| — | 工程根 | `backend/` | 启动脚本、配置、依赖 | [backend/README.md](../backend/README.md) |

---

## 三、依赖方向：严格单向，无环

```mermaid
flowchart TD
    FE["前端 frontend/<br/>纯渲染"] -->|"HTTP /api/**"| RT

    subgraph APP["app/ 应用包"]
        RT["⑦ 接口层 routers/"]
        SV["⑤ 服务层 services/"]
        DM["④ 领域层 domain/"]
        RP["③ 仓储层 repositories/"]
        DB["② 数据层 db/"]
        SC["⑥ 契约层 schemas/"]
        CO["① 内核层 core/"]

        RT --> SV
        RT --> RP
        RT --> SC
        SV --> RP
        SV --> DM
        RP --> DB
        DB --> CO
    end

    DB --> DS[("SQLite / PostgreSQL")]
```

文字版依赖树（`←` 读作"被依赖"）：

```
core     ← db, routers, main            【无内部依赖】
schemas  ← routers, main                【无内部依赖】
domain   ← services, routers(少量)      【无内部依赖，只有同层互引（含 hierarchy）】
db       ← repositories, routers(少量), main
repositories ← services, routers
services ← routers, main
routers  ← main
```

### 三条不变式

| 不变式 | 为什么 |
| --- | --- |
| 依赖只能**自上而下**（接口 → 服务 → 仓储 → 数据），反向引用一律禁止 | 保证换数据库、换传输方式时改动范围可控 |
| `domain/` **不得** import `db/` 或 `repositories/` | 它必须保持零 IO，才能被单独拿去做单元测试 |
| `repositories/` **不得** import `services/` | 一旦反向，仓储层就会开始夹带业务规则 |

`main.py` 是唯一例外：它处于最顶端，需要感知全部层才能完成装配。

---

## 四、一次请求怎么走

### 写操作（以"新增流水"为例）

```
POST /api/transactions
  │
  ├─ routers/transactions.py   声明路由，TransactionIn 校验入参，Depends(get_repos) 拿仓储
  │                            ⚠️ 不 try/except：异常由 main.py 统一翻译
  ├─ services/ledger.py        _prepare_transaction() 校验业务规则 + 金额转最小单位整数
  │                            repos.transactions.create() 落库
  ├─ repositories/repos.py     统一 CRUD（不写 SQL）
  ├─ db/engine.py              请求级会话；出栈时 commit，异常时 rollback
  ├─ db/dialects.py            方言执行（upsert / 分片等跨库差异在这里被吃掉）
  ├─ services/serializers.py   ORM 对象 → 精确控制形状的 camelCase 字典
  └─ core/session_commit.py    ⚠️ 在**响应体发出之前**提交（不是在依赖出栈时）——
                               否则「返回 201」和「真正落库」之间有窗口，
                               客户端紧接着的下一个请求会读不到刚写的数据
```

### 读操作（以"首屏快照"为例）

```
GET /api/state
  ├─ routers/state.py          → services/state.py::build_state()
  ├─ services/state.py         组织：调仓储取数 → 调 domain 计算 → serializers 整形
  ├─ domain/balances.py        余额与净资产（后端唯一权威实现）
  └─ domain/analytics.py       统计聚合（原先前端算，现已全量下沉）
```

**关键点**：`/api/state` 是前端唯一的"数据真相"来源——首屏拉一次，每次变更后再拉一次。

---

## 五、贯穿全栈的七条强约束

改任何代码前请先确认没有违反这几条：

| # | 约束 | 原因 |
| --- | --- | --- |
| 1 | **金额一律存最小单位整数**（`_minor`，×100）；汇率存 `_micro`（×1e6） | SQLite 没有原生 DECIMAL，浮点会引入误差；整数在两种库上都精确 |
| 2 | **主键一律 `new_id(prefix)` 字符串**，不用数据库自增序列 | 两种库行为一致，导入导出能保留原始 ID |
| 3 | **多值关系用关联表**，不存 JSON 数组 | 保证两种库下都能高效筛选 |
| 4 | **业务逻辑只在后端**：余额、账单周期、分期计划、统计聚合 | 前端只做渲染 + 表单必填校验 + 展示格式化 |
| 5 | **接口字段一律 camelCase**，前端不做字段映射 | 与迁移前 `app.js` 的数据结构保持一致 |
| 6 | **汇率只有一个出口：`services/fx.py` 的 `fx_rates` 日表中间价** | 净资产、复式分录、汇兑损益、统计、前端都必须走 `mid_rate_micro()` / `rate_map()` / `rate_for()`。唯一出口内部的取价顺序是「`fx_rates` 日价 → `currencies.rate_micro` 建档价」——**日价缺失时确实会回退建档价，这是设计而非缺陷**。真正的红线是：别在别处自己读 `currencies.rate_micro`，也别拿一个必然没有日价的日期（如 `OPENING_DATE`）去查中间价；那次回退是**静默**的，一退就变成「净资产算一个数、汇兑损益算另一个数」 |
| 7 | **删除一律软删除**：置 `deleted_at` 时间戳进回收站，**不 `DELETE` 行**；唯一例外是回收站的「彻底删除」（`batch-purge`） | 过滤靠 `BaseRepository.scope()` 钩子（`TransactionRepository` 默认只返回 `deleted_at IS NULL`），新增读取路径自动生效；但**在 `repositories` 里手写 SQL 时钩子不生效，必须自己补 `deleted_at IS NULL`**。漏了不报错，只是已删除的流水重新参与余额与统计 |

### 复式记账与汇兑损益（一个易踩的横切点）

- `journal_entries` / `journal_lines` 两张表由 `domain/double_entry.build_journal()`（纯函数）
  生成，`services/journaling.rebuild_journal()` 全量清空重建，挂在 ledger 层**所有写操作**之后。
- **期初余额也要入账**：`build_journal` 会为每个期初余额非 0 的真实账户生成一张
  `source_type="initial"` 的「期初建账」凭证，对方科目是 `gl_equity`。
  没有这一步，`gl_equity` 永远没有分录行，试算平衡就只是「每张凭证自平」的空壳，
  而「由分录反推的账户余额」会缺掉期初部分。
- 汇兑损益走 `gl_fx` 系统科目，**点差口径**：两条腿同取交易日中间价，差额即「实际成交 vs 当日中间价」，
  与净资产同源，满足 `Δ净资产 = 收入 − 支出 + 汇兑损益`。改交易类型时务必同步
  `domain/balances.compute_balances_minor`（见下）并确认该恒等式仍成立。
- **系统科目是分录对手方，不是用户账户**：汇兑损益 / 期初权益 / 结转损益
  在任何交易里都不是账户方，所以**交易法算出来恒为 0** —— 它们只有「分录法」这一条口径。
  由此派生出两条硬约束：

  1. `state._balances()` / `routers.accounts._with_balances()` 必须
     `balances.update(journal.nontransaction_balances_minor(repos))` 把系统科目补上；
  2. `compute_net_worth` 与统计聚合**必须跳过系统科目**，否则重复计算。

- **分录只写不读是历史陷阱**：`compute_balances_minor` 直接按 `transactions` 加减，
  若没人去读 `journal_lines`，`gl_fx` 余额就恒为 0，汇兑损益永远不会进统计。
  读取方现在有两个：`services/fx_pnl.py`（只取 `gl_fx`，算汇兑损益）与
  `services/journal.py`（读全账：试算平衡 + 系统科目余额 + 凭证明细）。
- **两条余额口径必然的差异**：分录的本位币金额按**交易日**汇率冻结，净资产按**当前**中间价重估。
  本位币账户分毫不差（smoke §7e 有逐户断言），外币账户的差额就是**未实现**汇兑重估 ——
  只影响净资产，不进收支。看到两边不等时先想这条，不要急着改代码。

### 月末结账（第二个横切点）

结账 = **封存期间** + **把损益结转到 `gl_closing`**，两者缺一不可。关键在于它是
**分录全量重建的派生物**，而不是一组需要手工补偿的操作：

```
period_closings  ←── 唯一的封存真相源（有行 = 该期间已结账）
      │
      ├─→ services/closing.assert_period_open()   拦在**所有**写路径上（增/改/删/恢复、对账调整、分期记账）
      └─→ domain/closing.schedule() + entries_from_schedule()  →  重建时多出一张 source_type="closing" 的凭证
```

于是**反结账不需要任何补偿动作**：删掉那行记录，`journaling.rebuild_journal()` 全量重算，
结转凭证自然消失。这也是为什么「跳过某月直接结后面的月」能把前面的累计额一并结转清平。

改结账相关代码时的三条红线：

1. **`assert_period_open()` 是唯一入口**。漏掉一处写路径，用户就能改到已封存的月份，
   结账单与分录**静默分叉且不报错**。加新写接口时务必先接上它。
2. **读 `gl_fx` 必须排除结转凭证**（`exclude_source_type=CLOSING`），否则结账后
   「已实现汇兑损益」会突然归零 —— 因为 `gl_fx` 的余额已被结转到 `gl_closing`。
3. **结账单是分录口径、统计页是重估口径**，外币上必然有差（同上面第 2 条的口径差异）。

> `gl_closing`（结转损益）是第 3 个系统科目。它**在结过账之前没有分录行**，
> 所以不会出现在按分录成表的试算平衡表里；而 `counts.systemAccounts` 是按账户表数的，恒为 3。
> 两个数字口径不同，不是矛盾。

> ⚠️ 加/改交易类型时，除了 `double_entry`，还必须同步 `domain/balances.py::compute_balances_minor`。
> 当前 6 种交易类型：`expense`（支出）、`income`（收入）、`transfer`（转账）、`exchange`（换汇）、`buy`（买入）、`sell`（卖出）。
> `exchange` 是唯一两条腿币种不同的类型：转出账户按 `amount_minor` 减，转入账户必须按
> `to_amount_minor` 加。漏改的表现是「记账成功但余额不动」，且不报错。

### 统一标的 / 证券持仓（第三个横切点）

「统一标的」= **账户持有的不是钱，而是某个标的的数量；货币只是「价格为 1 的那种标的」**。
Phase 1 已落地（`a428db9`），成本与盈亏部分（Phase 2 的 B1~B4，含前端持仓视图）也已落地，
另已完成「**去除证券账户**」（用户侧只有资金账户 + 标的，持仓科目由后端自动维护），
评估与剩余待办见 `docs/instrument-model-assessment.md` 与
`docs/instrument-model-status-and-remediation.md`（只剩行情源未做）。

| 维度 | 货币（`kind=currency`，现金） | 证券（`kind` ∈ **`instrument_kinds` 表**，默认 `bond`/`fund`/`stock`/`future`） |
| --- | --- | --- |
| 账户余额 | **金额** `amount_minor`（×100） | **数量** `qty_minor`（×1e8，8 位小数） |
| 价格 | `fx_rates` 日表汇率，兜底 1:1 | `fx_rates` 同表，**语义是单价**；没有行情时**兜底取持仓成本价** |
| 净资产 | 金额 × 汇率 | **数量 × 单价**（单价同上，见 `valuation_price_map`） |
| 买入 / 卖出 | — | **资金腿 + 持仓腿**：资金腿用 `amount`，持仓腿用 `qty` |

> **持仓腿不是用户账户**：买卖时用户只选「资金账户 + 标的」，持仓那条腿由
> `services/ledger._resolve_instrument_account()` 按标的代码**自动解析 / 创建**，
> 打 `meta_data.holding` 标记并挂到 `ROOT_ASSET`。所以前端**没有「证券账户」概念**，
> 持仓科目也不出现在账户列表与账户下拉里（`state.build_state(with_holdings=False)`），
> 只在 `GET /api/positions` 与持仓页 `#/positions` 露出。
>
> **持仓科目一旦名下没有流水就不再展示**：把一笔买入的 `instrument` 从 `600519` 改成
> `600518` 之后，`600519` 会整行消失，而不是留一个 `qty=0` 的「已清仓」幽灵 ——
> 判据是「这个代码下面还有没有流水」，所以**真·清仓（卖光了但有已实现损益）仍然保留**。
>
> **同一条判据也要管删除**：孤儿持仓科目若留在库里，`codes_in_use()` 会把它当成
> 「还有东西引用 600519」，于是「币种与汇率」页拒绝删除该标的（用户只见「我没有它的流水」）。
> `seed.retire_orphan_holdings()` 在 `journaling.rebuild_journal` 末尾与 `delete_currency`
> 检查之前各跑一次回收它；`codes_in_use()` 自身也把持仓科目排除 —— 两边口径同源。
> 反向不能失守：`transactions.instrument` 必须数（含回收站里的软删流水），
> 否则「还在持仓的标的」也会被判成可以删。

> **标的代码是自由文本，不是数字编号**。合法字符集 = 字母 / 数字 / `.` `_` `-` `:`，
> 首字符必须是字母或数字，最长 24 字符（契约 `schemas.contracts.CurrencyCode`）。
> 于是 `600519`、`SH.600519`、`SH600519.SS`、`0700.HK`、`AAPL`、`BTC-USD` 都能直接用 ——
> 曾经的 8 字符上限会把 `SH.600519` 这种最普通的写法 422 掉。代码统一 `strip().upper()`
> 归一化；它同时也是 `accounts.currency` / `transactions.currency` / `transactions.instrument` /
> `journal_lines.currency` / `fx_rates.currency` 的取值，**这些列的宽度必须与契约保持一致**
> （`db/models.py` 写 24，`db/engine.py` 的 `LIGHT_WIDTHS` 给老库做列宽对齐）。

> **标的类型是可配置目录，不再是枚举**。旧的 `SECURITY_KINDS` frozenset 已退役，改为
> `instrument_kinds` 表（设置页「标的类型」卡片可增删改，`code` 即 `currencies.kind` 与
> `transactions.kind` 存的那个值）。「哪些类型算标的」的判定只剩
> `services/balances.security_kinds()` **一处**（`security_codes()` 由它推出）；
> `GET /api/meta` 每次请求现读目录，绝不缓存。加一种类型（`bond`/`crypto`…）不必改代码 ——
> 这正是为了消除「加期货时漏改一处 → 新类型被静默当成现金、余额按金额算而不是数量 × 单价」那类退化。
> 现金 `currency` 是保留类型，不在目录里、不可增删改。

三条由此派生的硬约束：

1. **数量不能与金额同维求和**。任何持仓 / 估值汇总都必须先估值再相加；`compute_net_worth`
   靠 `security_codes` 识别证券腿。直接对余额求和会把「1000 份」和「1000 元」加在一起，
   **不报错、但结果全错**。
2. **买入 / 卖出不是收支**。`analytics.summarize` 只认 `income` / `expense`，
   买卖天然不进统计（若建成 `expense`，买 10 万股票会让「本月支出」暴涨 10 万）。
3. **两条余额口径在持仓科目上是「数量 vs 成本」，不是「数量 vs 市值」**：
   `domain/balances`（交易法）存数量，`services/journal`（分录法）存**剩余成本** ——
   见 `services/README.md` 第 5 点。差额 = 未实现浮盈，走估值路径，不进复式账。

### 成本结转与已实现投资损益

卖出时「出掉多少成本」由 `domain/cost_basis.py` 决定，方法可在设置页切换
（`settings.cost_method`，默认 `wavg` 移动加权平均，另支持 `fifo`）。已定型的三条语义：

| 决策 | 结论 |
| --- | --- |
| 手续费 | **资本化** —— 买入的证券腿按实付金额入账（含手续费），不再触碰任何收支科目 |
| 已实现损益 | 实收 − 结转成本，**全部投向 `inc_invest`「理财收益」**，赚贷记、亏借记 |
| 试算平衡表 | **成本口径** —— 证券科目余额 = 剩余持仓成本，卖出按成本价结转 → 借贷必等 |

由此产生的硬约束：

- **`gl_fx` 只认 `exchange` 来源**。`buy` / `sell` 不再生成 `gl_fx` 行，`services/fx_pnl.py`
  也按来源二次过滤。否则买卖差额会被当成汇兑损益并进收支统计，且汇兑页「合计 ≠ 明细之和」。
- **卖出前校验持仓充足**（`ledger._assert_position_enough()`），否则可超卖致余额为负，
  后续所有成本结转跟着错。
- **取价只有一个出口：`services/balances.valuation_price_map()`**（估值换算则是
  `account_values()` / `net_worth_detail()`）。取价链自下而上为
  **`fx_rates` 日价 → `currencies.rate_micro` 建档价 → 证券的「持仓成本均价」→ 1:1 兜底**。
  它曾散在 5 处、且「标的没配价就按 1 估值」是静默错误（1000 股算成 1000 元）；
  现在 **数据库里没有价格时，市场价默认取成本价** —— 市值 = 持仓成本、未实现损益为 0，
  同时 `unpriced_security_codes()` 仍把这类标的列出来，让界面能提示「按成本价估算」。
  货币不走成本价兜底（它自己就是价）；`fx.mid_rate_map()` 已经降级为它的内部实现，
  不要绕过它直接调用。

> ⚠️ 回放卖出顺序必须是 `date → created_at → id`，不能只按 `(date, id)`：
> `new_id()` 是「6 位随机 + 3 位时间戳」，同一天内 id 顺序随机，
> 排序错乱会让卖出偶尔排在买入之前、成本算成 0。此坑由变异测试抓出。

> ⚠️ **移动加权平均只用于持仓成本**。汇兑损益坚持「两条腿同取交易日中间价」，
> 两者口径不可混用 —— 混用会让历史汇兑损益随中间价变动而漂移。

---

## 六、多数据库是怎么做到的

切换数据库**只改 `backend/config.yaml` 的 `database.driver`**（`sqlite` | `postgresql`），
或用环境变量 `LEDGER_DB_DRIVER` / `LEDGER_DB_URL` 覆盖。业务层代码一行都不用动。

实现方式是把「与具体数据库相关的差异」全部收敛到 `app/db/dialects.py` 的 Backend 实现里，
只处理**两类差异**：引擎参数、连接期设置（PRAGMA / search_path）。
（Upsert 构造与批量分片大小曾登记为差异点 3/4，但仓储层没有批量写入调用点，
已随死代码清理移除，`DialectCapabilities` 里保留了预留能力位。）

新增一款数据库（如 MySQL）= 继承 `DatabaseBackend` + 在 `build_backend()` 加分支 +
把新类登记进 `resolve_backend()` 的探测元组（**没有单独的注册表**），
**不需要碰 repositories / services / routers / domain**。

详见 [db/README.md](../backend/app/db/README.md)。

---

## 七、前端如何对接

| 部署方式 | 做法 |
| --- | --- |
| 同源（默认） | `config.yaml` 里 `server.serve_static: true`，后端顺带托管 `frontend/`，单进程部署 |
| 分离 | `cors_origins` 填实际前端地址，前端设 `window.LEDGER_API_BASE` 指向后端 |

前端的接口出口**只有一个文件**：`frontend/js/api.js`（`API` 对象），页面代码不直接 `fetch`。
其中 `GET /api/state`（数据真相，含权威汇率表 `rates` 与已结账期间 `closedPeriods`）与
`GET /api/meta`（枚举与预设）是首屏引导，
其余接口按视图懒加载：`/api/dashboard`、`/api/stats`、`/api/net-worth`、`/api/fx-pnl`、
`/api/journal/trial-balance`、`/api/journal/entries`、`/api/closings`、`/api/transactions` 等。
完整接口清单见 [routers/README.md](../backend/app/routers/README.md)。

> **前端有 8 个一级菜单**（总览 / 账户 / **持仓** / 流水 / 汇兑 / 分期 / 统计 / 设置）。
> 「账户」只列**资金账户**：承载持仓数量与成本的那些科目由后端按标的自动维护，
> 不进账户列表也不进账户下拉，它们的唯一展示出口是「持仓」页（`#/positions`）。
> 「回收站」「凭证」「月末结账」「数据库」都在**设置页的标签页**里 ——
> 它们是「偶尔进去处理一下」的账务工具，常驻左侧只会稀释天天要点的入口。
> **「对账」没有独立菜单**：它已经收进**账户卡片上的「对账」按钮**，点进去是该账户专属的
> 对账页（账单周期汇总 + 逐笔核对 + 完成对账 + 历史记录）。`VIEWS` 里的 `recon` 项仍保留
> （带 `hidden: true`），只用于标题 / 面包屑查表，不再出现在侧栏。
> 设置页的标签由 `frontend/js/app.js` 的 `SETTINGS_TABS` 声明（现 8 个，分 `config` /
> `ledger` 两组），只有结账 / 回收站 / 凭证 / 数据库这几个标签会在切进去时额外发请求
> （`loadSettingsTabData`）。
> 「**标的类型**」是「币种与汇率」标签里的一张卡片（`mountSetCurrency`），不单独占一个标签 ——
> 它管理的是买入 / 卖出那个「类型」下拉的选项来源（`instrument_kinds` 表），与币种是同一层目录。

### 附：「设置 · 数据库」的能力与约束

这个标签把两件**不可逆 / 需重启**的事暴露给了用户，所以接口设计上刻意保守：

| 能力 | 接口 | 关键约束 |
| --- | --- | --- |
| 看当前库 / 下次启动会用哪个库 | `GET /api/db/info` | `running` 与 `configured` 分开；`restartRequired = configured != running` |
| 切换驱动 | `PUT /api/db/driver` | **只改配置文件一行**，当前进程不换库；幂等（值相同不写盘）；被环境变量接管时拒绝 |
| 试连目标库 | `POST /api/db/test` | NullPool + 5s 超时，只 `SELECT 1`，不建表；连不上返回 200 + `ok:false` |
| 清除账本数据 | `POST /api/db/purge` | 必须 `confirm=true`；比 `/api/state/clear` 更彻底（连币种/分组/标签/对象/中间价一起清） |

> 改这块前务必记住**切换驱动不会迁移数据**：原库文件不动，新库为空则首次启动建表并灌示例数据。
> 前端确认弹窗必须同时讲清「要重启」和「数据不会跟过去」这两件事。

---

## 八、新增功能该动哪几处

### 场景 A：新增一个"写"接口

1. `app/schemas/contracts.py` — 加入参模型，**并登记到 `app/schemas/__init__.py` 的导出清单**
2. `app/services/ledger.py` — 加业务函数（校验 + 换算 + 落库 + 副作用）
3. `app/services/serializers.py` — 如需新出参结构，加 `xxx_out()`
4. `app/routers/xxx.py` — 加路由（找已有模块，不要新建文件）
5. 若新建了 router 文件 → **必须去 `app/main.py` 的 `include_router` 登记**
6. `tests/smoke_test.py` — 补断言

### 场景 B：新增一张表 / 一个字段

`app/db/models.py`（模型，金额字段记得 `_minor`、主键记得 `StrId`）
→ `app/repositories/repos.py`（加 Repository 并挂到 `Repositories` 门面）
→ 后续按场景 A 走。

> **给已有表加字段**必须同时登记到 `app/db/engine.py` 的 `LIGHT_COLUMNS`（索引则登记 `LIGHT_INDEXES`）：
> `create_all()` 只建缺失的表、**不会给老表补列**，靠启动时 `sync_schema()` 幂等执行
> `ALTER TABLE ADD COLUMN` / `CREATE INDEX` 补上。漏登记的后果是老库直接报 `no such column`。
> **不要再靠删 `data/*.db` 重建来加字段** —— 那会连真实账目一起清掉。
> 加一张新表不受影响（`create_all()` 会建）；删列 / 改类型 `sync_schema()` 不管，仍需手工迁移。

### 场景 C：新增一个统计维度

`app/domain/analytics.py`（纯函数算）→ `app/services/state.py`（组织成接口返回）
→ `app/routers/settings_stats.py`（暴露）。
注意：`domain/` 里不能出现任何数据库调用。

### 场景 D：新增 / 修改交易类型，或调整会计口径

四处必须一起动，漏一处就「静默算错」：

1. `app/db/models.py` 枚举 / 校验（`schemas/contracts.py` 的入参校验）
2. `app/domain/balances.py::compute_balances_minor` —— **余额加减规则**（`exchange` 走双币种特例）
3. `app/domain/double_entry.py::build_journal` —— **分录生成**
4. `app/domain/analytics.py` —— **统计口径**（是否并入收入/支出）

改完跑 `tests/smoke_test.py`（含恒等式断言），并确认 `Δ净资产 = 收入 − 支出 + 汇兑损益` 仍成立。

### 场景 E：新增一款数据库驱动（如 MySQL）

驱动名是**四处联动的白名单**，漏一处就要么选不到、要么切过去起不来：

1. `app/db/dialects.py` — 新增 `DatabaseBackend` 子类（收敛引擎参数 / 连接期设置），在 `build_backend()` 加分支并登记进 `resolve_backend()` 的探测元组
2. `app/core/config.py` — 配置文件里加 `database.<driver>` 段，`build_url_for()` 能拼出连接串
3. `app/schemas/contracts.py` — 扩展 `DbDriver = Literal[...]`
4. `app/services/database.py` — 往 `DRIVERS` 里加一项（含 `module`，用于检查驱动包是否已安装）

前端不用改：驱动卡片由 `/api/db/info` 的 `options[]` 渲染。

### 场景 F：调整设置页的标签

`frontend/js/app.js` 的 `SETTINGS_TABS`（`{t, lbl, grp}`）+ 一个 `mountSetXxx(body)` 挂载函数，
新标签若需要额外数据就补进 `loadSettingsTabData()`。业务逻辑一律不放在前端。

### 场景 G：新增一种标的类型（如 `bond`、`crypto`）

**不需要改任何代码** —— 这是「标的类型目录化」的目的所在。

用户在**设置 · 币种与汇率 · 标的类型**卡片里新增即可（落 `instrument_kinds` 表），
买入 / 卖出的类型下拉、持仓页的类型筛选、流水的类型徽标都会立刻跟着长出来。

只有两种情况才动代码：

1. 想改**新建库**的默认种子 → `app/domain/catalog.py::DEFAULT_INSTRUMENT_KINDS`
   （已存在的库不受影响，见 `seed.seed_instrument_kinds` 的「已存在一律不动」纪律）。
2. 想给类型加**额外语义**（例如「加密币数量用更多小数位」）→ 那要碰 `domain/money.py` 与估值路径。

> ⚠️ 唯一红线：**不要在别处再写一个 `kind in (...)` 集合**。
> 「哪些类型算标的」只认 `services/balances.security_kinds()` 一处 ——
> 这正是这条改造要消灭的东西：写死的 frozenset 加一种类型要同步好几处，
> 漏一处不报错，只是新类型被当成现金（余额按金额算而不是数量 × 单价）。

---

## 九、文档索引

| 想了解 | 去看 |
| --- | --- |
| 后端怎么启动、怎么配、怎么测 | [backend/README.md](../backend/README.md) |
| 组装根 `main.py` 做了什么 | [app/README.md](../backend/app/README.md) |
| 配置项与环境变量、依赖注入 | [core/README.md](../backend/app/core/README.md) |
| 数据表结构、金额存储约定、方言适配 | [db/README.md](../backend/app/db/README.md) |
| 怎么查/增/改数据、仓储基类有哪些方法 | [repositories/README.md](../backend/app/repositories/README.md) |
| 余额规则、账单周期、分期算法、统计口径、复式记账与汇兑损益演算 | [domain/README.md](../backend/app/domain/README.md) |
| 写操作走哪条链、出参为什么不用 Pydantic、汇兑损益怎么被读出来 | [services/README.md](../backend/app/services/README.md) |
| 入参模型、camelCase 映射、PATCH 语义 | [schemas/README.md](../backend/app/schemas/README.md) |
| 有哪些接口、路径和状态码 | [routers/README.md](../backend/app/routers/README.md) |
| 冒烟测试覆盖了什么、怎么跑 | [tests/README.md](../backend/tests/README.md) |
| 交互式接口文档 | 启动后访问 `http://127.0.0.1:8877/docs` |
