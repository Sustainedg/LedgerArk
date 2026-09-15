# 统一标的 / 持仓模型：现状 · 问题 · 整改方向

> 本文回答三个问题：**现在到哪里了**、**还错在哪**、**接下来按什么顺序修**。
> 与 [instrument-model-assessment.md](instrument-model-assessment.md) 的分工：
> 那份是「当初该不该做、设计对不对」的前置评估（含 Phase 1 落地记录 §十二），
> 本文是**落地后的体检报告与施工图**，只写已核实的现状和可执行的整改项。

**核对方式**：`git log` 定位提交（`a428db9` Phase 1、`eab94d0` 文档补齐）→ 逐条回到代码读实现 →
标出 `文件:行号`。**不采信提交信息与旧文档的自我宣称**。
本文所有代码引用以 `eab94d0` 为准，工作区干净。

> ⚠️ **行号是快照，会漂移**。后续几轮改造（成本结转、去除证券账户、标的类型目录化）之后，
> 文中 `文件:行号` 大多已不再指向原来的位置 —— 引用请**以符号名为准**、重新 grep 定位，
> 不要照抄行号。文中描述「写死的 `INSTRUMENT_KINDS` / `SECURITY_KINDS` frozenset」的段落
> 是**整改前**的现状记录，该机制已被 `instrument_kinds` 目录表取代（见下方整改进度表末行）。

---

## 摘要

Phase 1 把**骨架**搭起来了且能跑：标的能分类、数量有精度、买卖能记账、净资产能按「数量 × 单价」估值、
买卖不进收支统计。这些是真的，不是文档上的。

**但"盈亏"这条链是断的。** 现在能回答「我持有多少」，回答不了「我赚了多少」——
而且断点不止一处，是三处叠在一起：

| 断点 | 一句话 | 危害类型 |
| --- | --- | --- |
| 无成本基础 | 卖出按**卖出价**结转，买价与卖价之差没有科目承接 | 功能缺失（算不出盈亏） |
| 两处余额口径分叉 | 账户页按**数量**、试算平衡表按**金额**，同一只股票两个数 | 🚨 静默算错 |
| `gl_fx` 语义被复用 | 买卖差额进汇兑损益科目，被统计页当成汇兑收益并入收支 | 🚨 静默算错 |

另有三条 P1（估值换算散落 5 处、卖出不校验持仓、无持仓视图）与三条 P2 手感 / 设计缺口，
共 **9 条问题（G1~G9）**。
**这些问题里没有一条被现有测试挡住**——原因是 §3 说的：冒烟测试用的是「买卖同价、且当前价 = 成交价」的
退化数据，三个 P0 缺口在这组数据下差额**恰好都是 0**。

整改顺序不能反：**先修口径、再建成本基础、最后做行情**。反过来会把错的数搬进新表。

---

## 整改进度（阶段 A + B 已落地，另追加一批收口；仍未做 = G8 行情源）

本文写于整改前。以下条目**已落地并通过冒烟 §7g 的非退化断言**，逐条对照本文的问题编号：

| # | 整改动作 | 落点 |
| --- | --- | --- |
| G1 | 新增 `domain/cost_basis.py`：可插拔成本结转（`wavg` 默认 / `fifo`），卖出按成本价出账 | `sell_costs()` / `positions()` |
| G2 | 试算平衡表改为**成本口径**：证券科目余额 = 剩余持仓成本，借贷必等 | `double_entry.sell` 分支收 `sell_costs` |
| G3 | `gl_fx` **只认 `exchange` 来源**，买卖不再生成 `gl_fx`；`fx_pnl` 三处判据统一 | `fx_pnl._fx_lines` 按 `exchange_ids` 过滤 |
| G4 | 估值换算与证券判定收口：唯一出口 `services/balances`，新增 `unpriced_security_codes()` | 原散落 5 处 + 7 处全部收敛 |
| G5 | 卖出前校验持仓充足（排除正在编辑的那笔），超卖返 400 | `ledger._assert_position_enough()` |
| G7 | 前端买卖表单加「费用」字段：买入金额 = 数量 × 单价 **+** 费用，卖出 **−** 费用 | 费用通过金额体现，不落库 |
| G9 | 手续费与舍入差额不再流进 `gl_fx`（G3 修好后此路径自然消失） | — |
| 新 | 已实现投资损益落到 `inc_invest`「理财收益」，并进结账结转与统计（`investGain` / `investLoss`） | `domain/catalog.INVEST_PNL_ACCOUNT` |
| 新 | 成本方法可配置（`settings.cost_method` + `GET /api/meta` 下发 `costMethods`） | `db` 轻量迁移补列 |
| 新 | 持仓读模型与 `GET /api/positions` | `services/positions.py` |
| 新 | **G6 持仓视图前端**：第 8 个一级菜单「持仓」，按标的聚合数量 / 均价 / 现价 / 成本 / 市值 / 未实现 / 已实现 | 前端 `VIEWS` + `#/positions` |
| 新 | **「去除证券账户」**：持仓科目由后端按标的代码自动解析 / 创建（`meta_data.holding` 标记，挂 `ROOT_ASSET`），用户侧只有「资金账户 + 标的」；买卖只传 `accountId` + `instrument` | `ledger._resolve_instrument_account` + `seed.adopt_holding_accounts` |
| 新 | **标的代码放宽到 24 字符、允许字母与 `.` `_` `-` `:`**（`SH.600519` / `SH600519.SS` / `0700.HK` 可直接录）；老库列宽由 `LIGHT_WIDTHS` 对齐 | `schemas/contracts.CurrencyCode` + `db/models.py` + `db/engine.py` |
| 新 | 🚨 **G4 那条的唯一出口再向前一步：取价也收口**。`services.balances.valuation_price_map()` = `fx_rates` 日价 → `currencies.rate_micro` 建档价 → **证券的持仓成本均价** → 1:1 兜底。**数据库里没有价格时，市场价默认就是成本价**（市值 = 持仓成本、未实现损益为 0），不再是静默的「单价 1」；`unpriced_security_codes()` 仍列出这些标的，界面提示「按成本价估算」 | `domain/cost_basis.avg_cost_price_micro` + `services/balances.cost_price_map` / `valuation_price_map` |
| 新 | **标的类型目录化**：写死的 `INSTRUMENT_KINDS` / `SECURITY_KINDS` frozenset 退役，改为 `instrument_kinds` 表（设置页可增删改，预设 `bond`/`fund`/`stock`/`future`）；「哪些类型算标的」收口到 `balances.security_kinds()` 一处；老库遗留的 `wealth` 等类型由 `seed.seed_instrument_kinds()` 认领 | `GET/POST /api/instrument-kinds` + `PATCH/DELETE /api/instrument-kinds/{code}`、`ledger.*_instrument_kind`、`register_instrument`（手输标的首建建档） |
| 新 | 🚨 **改标的代码不留幽灵持仓**：持仓页按「名下有没有流水」过滤持仓科目。改一笔买入的 `instrument` 后，原标的整行消失（此前会留一个 `qty=0` 的「已清仓」幽灵，用户以为自己清过仓）；**真·清仓因仍有卖单而保留**，已实现损益照常可见 | `services/positions.py::positions`（`traded_codes` 判据）+ 冒烟 §7i |
| 新 | 🚨 **孤儿持仓科目不再挡住删除标的**（上一条的收口）：改掉流水的标的代码之后，旧代码下自动建的那条持仓科目会被 `seed.retire_orphan_holdings()` 回收（否则它带着 `currency = 旧代码`，让旧标的在「币种与汇率」页永远删不掉 —— 用户看到的是「我查过流水了，一条都没有」）；`repos.currencies.codes_in_use()` 与它同口径：**排除持仓科目 + 数 `transactions.instrument`（含回收站里的软删流水）**，所以「还在持仓的标的」照样删不掉 | `services/seed.retire_orphan_holdings`（挂在 `journaling.rebuild_journal` 末尾 + `delete_currency` 检查之前）+ `repositories/repos.py::codes_in_use` + 冒烟 §7j |

**仍未做**：只剩 G8（行情源）。

> ⚠️ **「阶段 C」这个名字在两处撞车，别混为一谈**：本文 §4.4 的「阶段 C」专指
> **行情与公司行为**，至今未做；而提交历史里的「阶段 C」（`8c43594`）指的是
> **标的类型目录化 / 长标的代码 / 成本价兜底 / 持仓生命周期**那一批收口 ——
> 它们不在本文最初的 A/B/C 计划里，是整改过程中追加的，对应上表标「新」的那几行。

三个语义决策（整改前必须先定的那三条）的最终结论：**手续费全部资本化进持仓成本**、
**试算平衡表走成本口径**、**成本方法支持多方法架构、默认移动加权平均**。

> ⚠️ 教训已升级：本文 §3 指出「冒烟用的是退化数据，抓不到 P0」。
> 但**仅仅换一组非退化数据还不够** —— 本轮施工时又踩到一次：
> 回放顺序按 `(date, id)` 排序，而 `new_id()` 是「6 位随机 + 3 位时间戳」，
> 同一天内 id 顺序随机，卖出偶尔排在买入之前。这依旧是靠**变异测试**
> （故意把修复点改回旧行为，确认新断言会变红）才抓出来的。
> 结论：**新断言要防的不只是「数据退化」，还有「顺序不确定」**。

---

## 一、现状盘点

### 1.1 已落地的能力（逐条回到代码核实）

| 能力 | 落点 | 核实结论 |
| --- | --- | --- |
| 标的 = 货币 + 证券 | `Currency.kind`（`backend/app/db/models.py:145`），枚举 `INSTRUMENT_KINDS`（`domain/catalog.py:30`）：`currency` / `stock` / `fund` / `wealth` | 落地。表名仍是 `currencies`，未改 `instruments`（刻意简化，零数据迁移） |
| 证券判定 | `SECURITY_KINDS = {stock, fund, wealth}`（`domain/catalog.py:38`） | 落地。但**「构造证券代码集合」这一举动散在 7 处**（`state.py:118/307`、`balances.py:38`、`ledger.py:1553`、`accounts.py:27/55`、`settings_stats.py:91`），见 §2 G4 |
| 数量维度 | `Transaction.qty_minor` / `price_micro`；`QTY_SCALE = 1e8` 与 `to_qty_minor` / `from_qty_minor`（`domain/money.py:71`） | 落地。固定 8 位小数，一份精度覆盖基金份额与加密币 |
| 买卖交易 | 新类型 `buy` / `sell`（类型 4 → 6 种）；双账户结构：资金腿 + 证券腿 | 落地。`double_entry.py:348-388` 两个分支 |
| 余额（交易法） | `compute_balances_minor`（`domain/balances.py:67`）；**证券账户存数量**：`SELL` 减 `qty_minor`（`:104`）、`BUY` 加 `qty_minor`（`:117`） | 落地，口径正确 |
| 净资产估值 | `compute_net_worth(..., security_codes=)`（`domain/balances.py:128`）；命中 → `数量(×1e8) × 单价(×1e6)`（`:167-171`） | 落地。三重过滤（跳系统科目 / 只认 asset·liability / 只按叶子）都在 |
| 统计口径 | `analytics.summarize` 只累加 `income` / `expense`（`domain/analytics.py:78-85`） | 落地。**买卖天然不进收支**——这一条守住了 |
| 校验 | 买卖方向校验（`ledger.py:628-639`）：买入转入必须证券账户、卖出转出必须证券账户 | 落地，但**不含持仓充足性**，见 §2 G5 |
| 前端 | 买卖表单（资金账户 + 类型 + 标的 + 数量 / 单价 / 金额三项联动 + 费用）、**持仓视图 `#/positions`**；设置页可创建证券标的；`/api/meta` 下发 `instrumentKinds`（5：currency + 4 类）与 `securityKinds`（4：stock / future / fund / wealth） | 落地 |
| 测试 | 冒烟 §7f「证券标的与买入 / 卖出交易」（`tests/smoke_test.py:541` 起） | 存在，但**数据退化**，见 §3 |

> ⚠️ **上表是 Phase 1 落地时的核实记录，其中「标的类型」相关的三行（标的 = 货币 + 证券、
> 证券判定、前端 `/api/meta` 下发）描述的是**当时**的写死枚举机制，**已被「标的类型目录化」取代**：
> 类型现在是 `instrument_kinds` 表（用户可增删改），`SECURITY_KINDS` frozenset 不存在了，
> 「哪些类型算标的」只剩 `services/balances.security_kinds()` 一处，`/api/meta` 每次现读目录。
> 表格其余各行的口径（数量维度、余额、估值、统计、成本结转）仍然成立。
> 另：表中行号是本文件写作时的，代码改动后已漂移，以符号名为准。

### 1.2 一笔买卖走到的三种口径

理解后面所有问题，只需要盯住这张图——**同一笔买入，被三个地方用三种方式读**：

```
        一笔 buy（qty=10, price=1680, amount=16800）
                        │
      ┌─────────────────┼──────────────────────────┐
      │                 │                          │
  transactions 表   journal_lines 表           统计 / 净资产
      │                 │                          │
  qty_minor=1e9    证券腿 amount_minor = 数量     │
  amount_minor     证券腿 base_amount_minor = 金额 │
      │            差额 → gl_fx 一行               │
      ▼                 ▼                          ▼
 ①交易法余额       ②分录法余额                  ③fx_pnl 读 gl_fx
   = 数量            = 金额（按成交价累加）        → 并入 income/expense
      │                 │
      ▼                 ▼
  账户页正确        试算平衡表 ≠ 账户页  ← G2
      │
      └─ 买价 - 卖价 的差：无处安放 ← G1
                                          gl_fx 里的买卖差额被算成汇兑损益 ← G3
```

**①交易法**（`domain/balances.compute_balances_minor`）：直接读 `transactions`，证券账户存数量。
**②分录法**（`services/journal.account_balances_minor`）：读 `journal_lines`，
而 `lines_with_account` 取的是 **`base_amount_minor`（本位币金额）**（`repositories/repos.py:502`）
——所以证券账户在分录法里退回**金额**口径。
**③汇兑损益**（`services/fx_pnl`）：只读 `gl_fx` 这一个科目的分录行。

三个口径各自内部自洽，**彼此之间没有对齐机制**。这就是后面 P0 级问题的共同根源。

### 1.3 两个刻意简化（要记住，后面会来找麻烦）

| 简化 | 代价 |
| --- | --- |
| 数量统一 `1e8`，不做「按标的配 `price_scale`」 | 单价仍需服务端手填，且单价精度 `1e6`（`price_micro`）；A 股没问题，加密币/基金净值够用 |
| 表名保留 `currencies` 而非新建 `instruments` | 命名读起来仍像「币种表」；`code` 主键同时容纳币种码与证券代码，**两者共用一个命名空间**（`ABC` 这种代码理论上会撞车） |

---

## 二、问题清单

分级：**P0** = 不报错但算错（最危险）；**P1** = 功能缺失；**P2** = 手感 / 设计。

> ⚠️ 本节每条的 `文件:行号` 都是**整改前的基线**（`eab94d0`），用于定位「当时错在哪」。
> 标 ✅ 的条目代码已改，行号不再指向现在的缺陷位置 —— 要看现状请从上面「整改进度」表里的落点进。
> 保留原行号是为了让整改前后的对比可复核。

### G1 【P0】没有成本基础 → 算不出「赚了多少」 ✅ 已整改

- **现象**：任何界面都答不出「这只标的赚了多少」。持仓浮盈、已实现收益均无数据来源。
- **根因**：`double_entry.py:369-388` 的 `sell` 分支按**卖出价**结转证券腿
  （`sec_base = to_minor(from_qty_minor(qty) * from_micro(sec_rate))`，`sec_rate` 取自
  `tx.price_micro`，即**本笔的卖出价**）。买价与卖价之差（`gain = to_base - sec_base`）
  被扔进 `gl_fx` 兜平，**没有任何"投资收益"科目承接**。
- **后果**：已实现投资收益既不在收支里（`summarize` 只认 income/expense，正确），
  也不在任何可查询的地方（错误）。差额滞留在证券账户的分录法余额里，把 G2 一起污染。
- **同时**：无 `cost_base_minor` 字段、无持仓账表，卖出时无法按成本价结转。
- **触发条件**：任何一笔**卖出价 ≠ 买入价**的卖出。

### G2 【P0】两处余额口径只改了一处 → 试算平衡表 ≠ 账户页 ✅ 已整改（改走成本口径）

- **现象**：同一只股票，账户页显示 `剩余数量 × 当前单价`，试算平衡表显示按成交价累加的金额。
  价格一变，两个数就对不上。**不报错、不告警**。
- **根因**：
  - `domain/balances.compute_balances_minor`（交易法）已改为数量口径（`balances.py:104/117`）；
  - `services/journal.account_balances_minor`（分录法）**未改**——它读
    `repos.journal.lines_with_account()`，而该方法取的是 `JournalLine.base_amount_minor`
    （`repositories/repos.py:502`），即金额。
  - 流入方：`state._balances()` → `balances_service.account_balances(repos)` 把两者拼在一起
    （真实账户走交易法、系统科目与收支科目走分录法，`journal.py:65-92`）。证券账户是
    `nature=asset` 的真实账户 → 走交易法，**账户页因此是对的**；试算平衡表走分录法，**是错的**。
- **后果**：这正是评估文档 §10.4 自己写下的纪律被违反的实例——
  「账户页对了、试算平衡表错了，而且不报错」。试算平衡表的存在意义就是发现账务异常，
  现在它自己先不准。
- **触发条件**：当前价 ≠ 成交价，或买卖价不同。**在演示数据下恰好不触发**（见 §3）。

### G3 【P0】`gl_fx` 语义被复用 → 投资损益被算成汇兑损益 ✅ 已整改

- **现象**：统计页的「汇兑收益 / 损失」包含证券买卖差额；流水页的买卖行会挂上 `fxAmount`。
  更硬的一处：**汇兑页的合计与逐笔明细对不上**——`fx_pnl.totals` 统计全部 `gl_fx` 分录行，
  而 `fx_pnl.detail` 只列 `type == "exchange"` 的交易（`fx_pnl.py:114`）。
- **根因**：
  - `double_entry.py:364-367`（buy）与 `:385-388`（sell）把 `gain` 一律写进 `GL_FX`；
  - `fx_pnl._fx_lines` 只排除结转凭证（`exclude_source_type=CLOSING`，`fx_pnl.py:47`），
    **不排除 `source_type="transaction"` 的买卖差额**；
  - `state.py:448` 拿 `fx_pnl.totals()` 作为 `fx_gain` / `fx_loss` 传给
    `analytics.summarize`，而后者直接 `income += fx_gain` / `expense += fx_loss`
    （`analytics.py:87-88`）。
- **后果**：① 统计页收支被投资损益污染；② 「Δ净资产 = 收入 − 支出 + 汇兑损益」这条恒等式
  表面上还成立，但等号右侧的两个量已不是它们名字所指的东西；③ 汇兑页合计与明细不闭合。
- **注意**：`by_source`（`fx_pnl.py:70-78`）不按类型过滤，所以 `_attach_fx`（`state.py:88-100`）
  会给买卖交易也挂上 `fxAmount`；而 `for_transactions`（`fx_pnl.py:81-99`）显式 `continue` 掉非 `exchange`。
  **同一模块内三处过滤条件三种写法**，是这轮改造留下的痕迹。
- **触发条件**：任何一笔「成交金额 ≠ 数量 × 成交价」的买卖 → 差额非 0 → 触发。
  典型是真发生手续费、或前端四舍五入（见 G9）。

### G4 【P1】「判断是不是证券」与「数量折金额」两条口径都散在各处 ✅ 已整改

> 本文写作时为「整改前现象」记录。整改后**「构造证券代码集合」这一项已再收一步**：
> 类型目录化之后，那 7 处变成 `balances.security_kinds()` 一个出口，
> `SECURITY_KINDS` frozenset 本身也已删除（见上表末行）。下面描述的是当时的样子。

- **现象**：两个本该只有一个出口的判断，各自被复制了多遍。
  - **数量 → 本位币金额**：`from_qty_minor(bal) * from_micro(rates.get(code, 1_000_000))`
    被抄了 5 遍——`services/state.py:143`、`services/state.py:158`、
    `routers/settings_stats.py:102`、`routers/accounts.py:32`、`routers/accounts.py:60`；
    权威实现在 `domain/balances.py:169`（第 6 处）。
  - **构造证券代码集合**：`frozenset(c.code for c in repos.currencies.list() if c.kind in SECURITY_KINDS)`
    被抄了 7 遍——`state.py:118`、`state.py:307`、`balances.py:38`、`ledger.py:1553`、
    `accounts.py:27`、`accounts.py:55`、`settings_stats.py:91`。
- **根因**：Phase 1 是「一处一处补数量维度」落地的，每碰到一个出口就顺手补一段，
  没有同时把它收成函数。
- **后果**：① 违反本项目既有纪律「账户余额唯一出口 = `services/balances.py`」，
  改口径要改十几处且没有编译期保障；② 后果最重的一条是**未配单价时静默按 1 估值**
  ——`rates.get(code, 1_000_000)` 的兜底是「汇率 1」，对证券而言即「单价 1」，
  1000 股会被算成 1000 元，**无任何提示**；③ 「哪些 code 算证券」的判断分散，
  将来加一种标的类型（如 `bond` / `crypto`）要逐处补 `SECURITY_KINDS`。
- **触发条件**：加新的一处余额出口时；标的创建后忘填价格时；新增标的类型时。

### G5 【P1】卖出不校验持仓 → 可以卖成负数 ✅ 已整改

- **现象**：可以把没持有的数量卖出去，证券账户余额变负，净资产跟着变负。
- **根因**：`ledger._prepare_transaction` 的 `is_trade` 分支（`ledger.py:620-639`）只校验
  「方向对（转出是证券账户）+ `qty > 0` + `price > 0`」，**不校验卖出数量 ≤ 当前持有量**；
  `compute_balances_minor` 也没有非负约束。
- **后果**：账户余额可为负且记账成功；净资产、持仓数量全部失真。若将来做盈亏，负数持仓的
  成本基础无定义。
- **对照**：§7f 的负向测试只覆盖了「方向」两条（`smoke_test.py:615-628`），
  没有「超卖」用例。

### G6 【P1】没有持仓视图 → 持仓只能"猜" ✅ 已整改（第 8 个一级菜单「持仓」`#/positions`）

- **原现象**：前端一级菜单只有 7 个（总览 / 账户 / 流水 / 汇兑 / 分期 / 统计 / 设置）。
  看持仓只能进「账户」看单个账户余额，拿不到「按标的聚合的持仓表」。
- **后果**：模型已是持仓模型，但用户界面仍是账户模型。买卖记账后的第一反应
  「我这几只票现在什么情况」无处可看。
- **落点**：前端 `VIEWS` 新增 `positions`（现 8 个一级菜单）+ 路由 `#/positions`，
  数据全部来自 `GET /api/positions`；类型筛选（现由 `instrumentKinds` 目录动态生成，
  设置页加一种类型这里就多一个筛选项）是视图内软状态。
  持仓科目既不在账户页、也不在账户下拉里，这个页面就是它**唯一的展示出口**。

### G7 【P2】前端强制 `金额 = 数量 × 单价` → 手续费记不进去 ✅ 已整改

- **现象**：`tradeLink()`（`app.js:3106-3122`）在三项之间互相反算，任填两项即锁定第三项。
- **后果**：带手续费的成交（实付 16805 买 10 股 @1680）无法在这一笔里表达，只能另开一笔支出。
  另开的那笔会把手续费算进「支出统计」——语义上手续费属于投资成本，不算生活支出。
- **附带**：`exp_fee`「手续费」（`domain/catalog.py:82`）科目**已存在**，缺的是录入路径。

### G8 【P2】标的价格无数据源，全靠手填 ⏳ 待做（阶段 C：行情源）

- **现象**：单价来自两张表——`currencies.rate_micro`（创建标的时填的"最新价"）
  与 `fx_rates` 日价；取数顺序为 `fx_rates.latest(code, before=date)`
  → `Currency.rate_micro` → `1_000_000`（`services/fx.py:23-35`）。
- **后果**：① 价格过期即估值过期，无提示；② 证券的"单价"隐含**以本位币计价**，
  美股需手工折算，不做交叉换算；③ 兜底值 1 与 G4 是同一个坑。

### G9 【P2】舍入漂移也流进 `gl_fx` ✅ 已整改（随 G3 一并消失：买卖不再产生 `gl_fx` 行）

- **现象**：前端把金额四舍五入到 2 位（`app.js:3114`：`Math.round(qty * price * 100) / 100`），
  而后端按 `Decimal` 精确计算 `qty × price`，两者可能差 1 分。
- **后果**：这 1 分差额进 `gl_fx`，被统计成汇兑损益（G3 的一个触发源）。
  即使用户**什么都没做错**，只要数量 × 单价不是整分，就会产生一条假的"汇兑损益"。

### 问题总表

| # | 问题 | 级别 | 危害 | 关键位置 | 状态 |
| --- | --- | --- | --- | --- | --- |
| G1 | 无成本基础，算不出盈亏 | P0 | 功能缺失 | `double_entry.py:369-388` | ✅ |
| G2 | 分录法仍是金额口径 | P0 | 静默算错 | `journal.py:41-62` + `repos.py:502` | ✅ 成本口径 |
| G3 | `gl_fx` 语义被复用 | P0 | 静默算错 | `fx_pnl.py:47` + `analytics.py:87-88` | ✅ |
| G4 | 估值换算与证券判定都散在各处 | P1 | 静默算错 | 估值 6 处 + 判定 7 处 | ✅ |
| G5 | 卖出不校验持仓 | P1 | 数据失真 | `ledger.py:620-639` | ✅ |
| G6 | 无持仓视图 | P1 | 功能缺失 | `app.js` `VIEWS` | ✅ |
| G7 | 手续费记不进买卖 | P2 | 手感 + 统计口径 | `app.js:3106-3122` | ✅ |
| G8 | 无行情源 | P2 | 数据时效 | `fx.py:23-35` | ⏳ |
| G9 | 舍入漂移进 `gl_fx` | P2 | 静默算错（小） | `app.js:3114` | ✅ |

---

## 三、为什么现有测试一个都没挡住

**这是本文最该被记住的一节。**

冒烟 §7f（`tests/smoke_test.py:541`）用的是这组数据：

```python
# 买入：10 股 @ 1680.0，金额 16800.0
# 卖出： 5 股 @ 1680.0，金额  8400.0
# 标的单价 rate = 1680.0（创建时就填这个价）
```

于是：

| 缺口 | 为什么抓不到 |
| --- | --- |
| G1 无成本基础 | 买入价 = 卖出价 = 1680 → `gain = to_base − sec_base = 0`，无差额可言 |
| G2 两处口径分叉 | 数量 5 × 单价 1680 = 8400；按成交价累加也 = 8400 → **两个口径的值处处相等**，断言两边都过 |
| G3 `gl_fx` 污染 | 差额恒为 0 → `gl_fx` 上没有买卖行 → `fx_pnl.totals` 也看不出异常 |
| G5 超卖 | 只测了「方向错」两条，没有「数量超持有」用例 |

**结论**：现有断言验证的是「买卖能跑通」，不是「买卖算得对」。
这三个缺口属于**静默退化**——本项目的既有教训里已经写过一次
（「编译通过 + 接口面不变抓不到静默退化，必须跑冒烟」），
这次是同一类问题的变体：**跑了冒烟，但数据是退化的，一样抓不到**。

---

## 四、整改方向

### 4.1 总原则

1. **顺序不可颠倒**：口径（阶段 A）→ 成本与盈亏（阶段 B）→ 行情（阶段 C）。
   先做成本基础会把 G2 的错误口径搬进新的成本表。
2. **每步都要能"算错就报错"**：新增断言必须用**买卖价不同 + 当前价 ≠ 成交价**的数据，
   否则同 G1~G3 一样测不出来。
3. **口径只留一个出口**：任何涉及「数量 ↔ 金额」的换算，只允许写在 `services/balances.py`。

### 4.2 阶段 A：口径修正（推荐先做，风险低、收益直接）

#### A1 估值换算收口（对应 G4）

- **目标**：全项目只保留一处「数量 → 本位币金额」的实现，以及一处「哪些 code 是证券」的判断。
- **改哪里**：在 `services/balances.py` 新增唯一出口，例如
  `security_value_minor(code, qty_minor, rate_micro) -> Decimal` /
  `account_value_minor(account, balance_minor, rates) -> Decimal`，
  并把 `_security_codes()`（`balances.py:36-38`）提升为对外可复用的唯一判定；
  顺带在**价缺失时不再静默按 1**（返回标记或抛错，由调用方决定降级还是提示）。
- **替换点**：
  - 估值式子 5 处：`state.py:143`、`state.py:158`、`settings_stats.py:102`、
    `accounts.py:32`、`accounts.py:60`（权威实现 `domain/balances.py:169` 改为调用新出口）；
  - 证券代码集合 6 处：`state.py:118`、`state.py:307`、`ledger.py:1553`、
    `accounts.py:27`、`accounts.py:55`、`settings_stats.py:91`（`balances._security_codes` 为权威）。
- **验收**：`grep -rn "from_qty_minor" backend/app` 之后，出现
  `from_qty_minor(...) * from_micro(...)` 形态的位置**只剩 `services/balances.py` 一处**；
  `grep -rn "kind in SECURITY_KINDS" backend/app` 只剩一处；
  冒烟全绿（行为不变）；新增一条「标的未配价」的断言。
- **风险**：低。纯收口，不改任何数值。
- **后续注记**：本条的 `unpriced_security_codes()` 后来从「只提示」升级为「真兜底」——
  这类标的的市价改取**持仓成本均价**（`balances.valuation_price_map()`，见上面进度表最后一行），
  不再是单价 1。判定函数本身未变，仍是这两处共用的 `balances._price_missing()`。

#### A2 分录法补数量腿（对应 G2）

- **目标**：试算平衡表与账户页对证券账户给出同一个数（或明确分开表达两个口径）。
- **改哪里**：`services/journal.py::account_balances_minor` 与
  `trial_balance`（`journal.py:98-150`）现在读 `base_amount_minor`。
  需先定语义（见 §5 决策 2），两条路线：
  - **路线甲（推荐）**：分录法保留金额口径，但**按当前单价重估**证券科目，
    使两侧都表达"现值"，从而可比。代价：分录法不再是纯历史累加，`trial_balance`
    的"借贷相等"性质需要重新论证（重估会破坏借贷平衡，需要一条重估分录或明确标注）。
  - **路线乙**：`trial_balance` 对证券科目**单列数量与金额两列**，并显式写明"两者不可相加"。
    代价：界面要改，但账务结构零风险。
- **验收**：新增断言——买入 10 股 @100、当前价改 150，断言账户页 = 1500，
  且试算平衡表的证券行与账户页**关系明确**（相等，或按文档说明的对应关系一致）。
- **风险**：中。这是本项目最容易"改完不报错但对不上"的地方，动之前先写断言。

#### A3 `gl_fx` 与投资损益分离（对应 G3、G9）

- **目标**：`gl_fx` 只装汇兑损益；买卖差额落到投资损益科目。
- **关键发现（好消息）**：**科目已经现成，不需要改 `gl_fx` 语义，也不需要新建科目**——
  `inc_invest`「理财收益」（`domain/catalog.py:89`）与 `exp_fee`「手续费」
  （`domain/catalog.py:82`）都已在种子树里。
- **改哪里**：
  - `double_entry.py:364-367` / `:385-388` 的兜平分录改投到投资损益科目
    （收益 → `inc_invest`，损失/费用 → `exp_fee`，符号按已有 `_signed` 约定）；
  - `fx_pnl._fx_lines`（`fx_pnl.py:34-48`）加一道防线：**显式只取 `exchange` 来源**，
    不再依赖"只排除 CLOSING"这种被动写法；
  - 统一 `fx_pnl` 内部三处过滤条件（`totals` 全取 / `by_source` 不筛 / `detail` 筛 exchange）为**同一套判据**。
- **验收**：断言「一笔带手续费的买入之后，统计页 `fxGain` / `fxLoss` **不变**，
  且汇兑页合计 = 逐笔明细之和」。
- **风险**：中。要先定决策 1（收益落哪个科目、损失与费用是否同科）。

### 4.3 阶段 B：成本与盈亏（对应 G1、G5、G6、G7）

#### B1 成本基础 + 已实现损益

- **目标**：卖出时按**成本价**结转，差额落投资损益科目，从而能算出「赚了多少」。
- **需要先定的语义**（§5 决策 3）：成本结转方法 = 移动加权平均 / 先进先出 / 指定批次。
  **本项目既有纪律明确禁止过「移动加权平均账面汇率」用于汇兑**，
  但那是**汇率**口径；**持仓成本用移动加权平均是业界常规**，
  两者不冲突，但必须在文档里写清"仅适用于持仓成本，不适用于汇兑"以免后人误推广。
- **落点**：`Transaction` 增 `cost_base_minor`（或新建持仓账表 `positions`），
  `double_entry` 的 `sell` 分支改为按成本结转 + 差额入 `inc_invest` / `exp_fee`。
- **验收**：断言「买 10 股 @100 → 卖 5 股 @150 → 已实现收益 = 250」，
  且该 250 出现在投资损益科目、**不出现在** `gl_fx`。

#### B2 未实现损益

- **目标**：持仓浮盈 = `当前数量 × 当前单价 − 剩余成本`。
- **落点**：`services/balances.py`（与 A1 的收口一起做，避免第二次散落）。
- **验收**：断言「恒等式：账户页市值 − 剩余成本 = 未实现损益」；
  并确认它**不进收支统计**（只进净资产）。

#### B3 卖出持仓校验（对应 G5）

- **目标**：超卖直接 400。
- **落点**：`ledger._prepare_transaction` 的 `sell` 分支（`ledger.py:634-639`）加
  「`qty_minor` ≤ 该账户当前数量」。注意必须在**同一事务内**取余额，
  避免与并发写入竞态；余额取交易法（`compute_balances_minor`）而非分录法。
- **验收**：新增负向用例「卖出超过持有量 → 400」，且断言账户余额未变。

#### B4 持仓视图（对应 G6）✅ 已落地

- **目标**：第 8 个一级菜单「持仓」，按标的聚合：数量 / 均价 / 现价 / 成本 / 市值 / 未实现 / 已实现。
- **落点**：前端 `VIEWS` 新增 `positions` + `routeHash` / `applyRoute` 补 `#/positions`；
  后端只读接口 `GET /api/positions`（`services/positions.py`，复用估值出口与成本数据）。
- **已完成**：`renderPositions` / `posCardHTML`（KPI 卡片 + 每只标的明细 + 类型筛选）。
- **注意**：本项目路由纪律——**换页用 `navTo()`（pushState）、视图内软状态用 `syncRoute(true)`**，
  不要直接写 `location.hash =`。

#### B4′ 去除证券账户（本次追加，超出原 B4 范围）

- **目标**：用户侧不再有「证券账户」概念，只有「资金账户 + 标的」。买入时先选**类型**
  （取自 `instrumentKinds` 目录，默认 债券 / 基金 / 股票 / 期货，可在设置页增删改），
  再填**标的代码**（可手输：未注册就当场建档，另附名称）。
- **落点**：`ledger._resolve_instrument_account()` 按标的代码解析 / 创建持仓科目
  （打 `meta_data.holding`，挂 `ROOT_ASSET`）；买卖入参只需 `accountId` + `instrument`；
  `state.build_state(with_holdings=False)` 与 `accounts` 列表把持仓科目摘除
  （**但净资产 / 估值 / 科目树仍按全量账户算**）；老库由 `seed.adopt_holding_accounts()`
  与 `seed.backfill_trade_instruments()` 幂等修补。**生命周期的收口**在
  `seed.retire_orphan_holdings()`：改了流水的标的代码之后，旧代码的持仓科目会被回收
  （否则它带着 `currency = 旧代码`，会让旧标的在「币种与汇率」页永远删不掉）。
- **验收**：冒烟 §7f 断言「持仓科目不进账户列表 / 不可删 / 可被 id 取」，§7g 从
  `/api/positions` 按持仓科目 id 取数；E2E 全链路（买入 → 编辑 → 卖出 → 编辑卖出）通过。

#### B5 手续费并入买卖（对应 G7）

- **目标**：买卖表单允许金额 ≠ 数量 × 单价（引入显式"手续费"输入），差额入 `exp_fee`。
- **落点**：`app.js:3106-3122` 的 `tradeLink` 增加"手续费"字段并把
  `金额 = 数量 × 单价 + 手续费` 作为联动规则；后端 `ledger.py` 的 `is_trade` 分支接受该差额。
- **验收**：断言「买入 10 股 @1680、手续费 5 元 → 资金账户减 16805、证券腿结转 16800、
  `exp_fee` +5、`gl_fx` 无行」。

### 4.4 阶段 C：行情与公司行为

| 项 | 内容 |
| --- | --- |
| 行情源 | `PriceSeries` 抽象 + 至少一个真实数据源；`fx_rates` 只留汇率，证券价独立成表（评估文档 §P2 的建议） |
| 分红 / 送股 / 拆分 | 新交易类型，且需要「数量变更但不改变成本」与「数量变更且改变成本」两类语义 |
| 价格过期提示 | 与 A1 的"缺价不静默按 1"合并设计，避免两套规则 |

---

## 五、动手前必须先定的三个语义决策（不写代码）

这三件事定不下来，写了也要返工。

1. **买卖差额落哪个科目？**
   建议：收益 → `inc_invest`（理财收益），损失与手续费 → `exp_fee`（手续费）。
   两者都已存在，零新增科目。**要确认的是**：损失该记 `exp_fee` 还是新开一个投资损失科目
   （影响统计页"支出"的构成）。
2. **试算平衡表要怎么表达证券科目？**
   路线甲（按现价重估，两侧可比，但破坏借贷平衡的纯历史性）vs
   路线乙（数量 / 金额两列并列，账务结构零风险）。
   **这一条决定 A2 怎么做，不能边写边定。**
3. **成本结转方法？**
   移动加权平均 / 先进先出 / 指定批次。
   需在文档中显式声明「**仅适用于持仓成本，不得推广到汇兑口径**」，
   因为本项目已明确禁止用移动加权平均处理汇兑。

---

## 六、验收与防回归清单

每条整改都必须配一条**能失败的**断言。统一附加到冒烟 §7f 之后（建议 `§7g`）：

| 断言 | 针对 | 数据要求 |
| --- | --- | --- |
| 买卖不同价：买 10@100、卖 5@150 → 已实现收益 = 250 | G1 | **买价 ≠ 卖价**（现有数据是同价） |
| 改价后账户页 ≠ 旧值，且试算平衡表关系符合 §5 决策 2 | G2 | **当前价 ≠ 成交价** |
| 一笔带手续费买入后 `fxGain` / `fxLoss` 不变 | G3、G9 | 成交金额 ≠ 数量 × 单价 |
| 汇兑页 `totals` = `detail` 之和 | G3 | 存在非 exchange 的 `gl_fx` 行 |
| 卖出超过持有量 → 400，且余额未变 | G5 | 超卖用例 |
| 标的未配价 → 明确提示（不静默按 1） | G4 | 新建标的时不填价 |
| 标的未配价 → **市值按持仓成本价兜底**（市值 = 成本、未实现损益 = 0；补一条日价后立刻改按行情） | G4（后续加严） | 先建不带价的标的，再买入并带一笔手续费 |
| `grep` 校验：估值式子与 `kind in SECURITY_KINDS` 各只剩一处 | G4 | — |

> 项目既往教训适用：**改完必须跑冒烟**，且要确认新断言在**未修之前是失败的**
> （否则等于没写）。本次三个 P0 全部属于"编译通过 + 接口面不变"抓不到的类型。

---

## 七、附：文件 · 行号索引（以 `eab94d0` 为准）

| 文件 | 行 | 内容 |
| --- | --- | --- |
| `backend/app/domain/catalog.py` | 30 / 38 | `INSTRUMENT_KINDS` / `SECURITY_KINDS`（**两个符号现已删除**：类型目录化后改为 `Currencies.kind` 指向 `instrument_kinds` 表，目录种子 `DEFAULT_INSTRUMENT_KINDS`，判定 `services/balances.security_kinds()`） |
| `backend/app/domain/catalog.py` | 82 / 89 | `exp_fee`「手续费」/ `inc_invest`「理财收益」（A3、B1 可直接复用） |
| `backend/app/domain/catalog.py` | 65-93 | `CATEGORY_TREE`（收入 / 支出两棵科目树的种子） |
| `backend/app/db/models.py` | 145 | `Currency.kind` |
| `backend/app/domain/money.py` | 71 | `from_qty_minor`；`QTY_SCALE = 1e8` |
| `backend/app/domain/balances.py` | 36-38 | `_security_codes()`（证券判定的权威实现，见 G4） |
| `backend/app/domain/balances.py` | 67 | `compute_balances_minor`（交易法，数量口径） |
| `backend/app/domain/balances.py` | 104 / 117 | `SELL` 减 `qty_minor` / `BUY` 加 `qty_minor` |
| `backend/app/domain/balances.py` | 128 / 167-171 | `compute_net_worth` / 证券估值分支（**权威实现**） |
| `backend/app/domain/double_entry.py` | 137-152 | `line()`：`amount_minor` 记数量、`base_amount_minor` 记金额、`rate_micro` 记单价 |
| `backend/app/domain/double_entry.py` | 348-367 | `buy` 分支，差额 → `GL_FX` |
| `backend/app/domain/double_entry.py` | 369-388 | `sell` 分支，按**卖出价**结转，差额 → `GL_FX` |
| `backend/app/services/journal.py` | 41-62 | `account_balances_minor`（**金额口径**，G2 主因） |
| `backend/app/services/journal.py` | 65-92 | `nontransaction_balances_minor`（系统 + 收支科目） |
| `backend/app/services/journal.py` | 98-150 | `trial_balance` |
| `backend/app/repositories/repos.py` | 491-509 | `lines_with_account` 取 `base_amount_minor`（G2 的取数根源） |
| `backend/app/services/fx_pnl.py` | 34-48 | `_fx_lines`：只排除 `CLOSING`（G3 主因） |
| `backend/app/services/fx_pnl.py` | 51-67 / 70-78 / 102-140 | `totals` / `by_source` / `detail`（三处过滤条件不统一） |
| `backend/app/domain/analytics.py` | 87-88 / 98-102 | `income += fx_gain` / `fxGain` 输出（G3 的传播路径） |
| `backend/app/services/state.py` | 109 / 118 / 307 | `rate_map`（原文记作「= `mid_rate_map`」；**现已改走** `balances.valuation_price_map()`，以便吃到证券的成本价兜底）/ 两处各自构造 `sec_codes`（G4） |
| `backend/app/services/state.py` | 143 / 158 | 散落的估值换算（G4） |
| `backend/app/services/state.py` | 88-100 | `_attach_fx`（会给买卖行挂 `fxAmount`） |
| `backend/app/services/state.py` | 448 / 456-459 | `fx_pnl.totals` → `summarize(fx_gain=…)`（G3 的入口） |
| `backend/app/routers/settings_stats.py` | 91 / 102 | 散落的证券判定与估值换算（G4） |
| `backend/app/routers/accounts.py` | 27 / 32 / 55 / 60 | 散落的证券判定与估值换算（G4） |
| `backend/app/services/ledger.py` | 498-519 | `_ensure_funding_leg`（资金腿校验：资产 / 负债 + 叶子 + 非系统） |
| `backend/app/services/ledger.py` | 620-639 | 买卖校验（**无持仓充足性**，G5） |
| `backend/app/services/fx.py` | 23-35 | `mid_rate_micro`：`fx_rates` → `Currency.rate` → `1e6`（G8） |
| `frontend/js/app.js` | 227-239 | `VIEWS`（G6；**整改前** 7 个一级菜单，现已 8 个，新增「持仓」） |
| `frontend/js/app.js` | 3088-3129 | `tradeLink` 三项联动（G7；现为「数量 / 单价 / 费用 / 金额」四项联动 —— **费用已移到金额之前**，买入 金额 = 数量 × 单价 + 费用、卖出 − 费用；表单还多了「标的类型」与可手输的「标的代码 / 名称」） |
| `frontend/js/app.js` | 3114 | 金额四舍五入到分（G9） |
| `backend/tests/smoke_test.py` | 542-687 | §7f：标的类型与买入 / 卖出（**没有证券账户**）、持仓科目不进账户列表 / 不可删 / 可被 id 取、余额、净资产估值、方向校验、筛选（止于 §7g 之前） |

> ⚠️ 本表 `文件:行号` 是**整改前基线**，用于回溯定位；经过阶段 A+B 与「去除证券账户」后
> 行号已普遍偏移，其中 `app.js` 的 `VIEWS`、`tradeLink` 与 `smoke_test.py` §7f 三处已在上面就地标注现状。

---

## 八、一句话版本

> **骨架立住了，「盈亏」还断着。** 断点有三个，且互相纠缠：
> 买卖差额没有科目承接（算不出赚多少）、分录法还停在金额口径（试算平衡表已经不对了、
> 而且不报错）、汇兑损益科目被顺手当成兜平账户（统计页的数字已经不是它名字所指的东西）。
> 修的顺序是**先收口估值 → 再对齐分录法 → 再把投资损益从 `gl_fx` 里摘出来**，
> 然后才谈成本基础与持仓视图。
> 每一步都要配一条「用买卖不同价、当前价 ≠ 成交价的数据才会失败」的断言——
> 否则会重演这一次：**跑了冒烟，但数据是退化的，三个问题一个都没挡住。**
