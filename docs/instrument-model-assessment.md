# 「统一标的 / 持仓」模型评估报告

> 评估对象：把「库存」抽象为统一概念——账户流入 1000 CNY 即持有 1000 个单位名为 `CNY` 的东西，
> 持有 1000 股某股票是同一件事，只是单位从 `CNY` 换成某个代码。
>
> 结论先行：**方向正确，且与本项目既有的 `exchange` 设计同构；但「换个单位名」这一步不足以支撑投资记账，
> 必须同时补齐数量精度、成本基础、估值口径三件事。**

---

## 一、先给这个设计正名

你描述的东西在会计与账务系统里有一个成熟名字，不是「库存」，而是 **标的（instrument）/ 商品（commodity）模型**。

它的核心命题只有一句：

> **账户持有的不是「钱」，而是「某种东西的数量」。货币只是「价格为 1（对基准币种）的那种东西」。**

这个模型不是臆想，有两处旁证：

| 旁证 | 说明 |
| --- | --- |
| 本项目已有雏形 | `Transaction.type = "exchange"` 是**唯一两条腿币种不同**的类型：转出腿减 `amount_minor`、转入腿加 `to_amount_minor`。这已经是「A 单位 → B 单位」的搬运。买基金 = `CNY → 510300` 的一次 exchange。 |
| 成熟实现先例 | Beancount / Ledger 的账本里，`AAPL`、`USD`、`510300` 都是平级的 commodity，余额天生是 `(数量, 商品)` 二元组，换算用 `@` 报价。这是被长期验证过的设计。 |

所以这不是「引入一个新模式」，而是**把一个已经存在于 `exchange` 里的隐含假设，显式提升为一等公民**。

---

## 二、当前模型：单位被硬编码成了「币种」

现状是「标的模型的一个特例」——单位只能是 `currencies` 表里的行。

```
currencies(code PK, name, symbol, rate_micro)          ← 单位注册表
        ▲
        │ Account.currency  (String(24))                ← 账户绑定唯一单位
        │ Transaction.currency / .rate_micro
        ▼
fx_rates(currency, date, rate_micro)  唯一索引(currency,date)  ← 「单位 → 本位币」的日价格序列
```

> ⚠️ **2026-09-14「分类 = 账户」重构后，上图的「单位」维度一行没动，但「账户」本身
> 已经质变**：`Account` 在 `currency` 之外新增了 `nature`（asset / liability / equity /
> income / expense / fx 五大会计要素 + 系统科目专用的 `fx`）、`parent_id`（邻接表层级）、
> `meta_data`（JSON 扩展元数据）、`is_system`。账户集合里现在混入了 **income / expense /
> equity 科目**与**根科目（`root_*`）+ 中间聚合层**，不再全是「资金账户」。
> 单位注册表仍叫 `currencies`，`Transaction` 的金额/汇率字段也没变。这对「统一标的」
> 模型的正反面影响见 §十一。

关键事实（均在代码中核实）：

| 事实 | 位置 |
| --- | --- |
| 账户绑定唯一单位：`Account.currency` | `app/db/models.py:205` |
| 账户同时带 `nature` / `parent_id` / `meta_data` 三个新维度 | `app/db/models.py:192-204` |
| 金额一律 ×100 存整数（`MONEY_SCALE = 100`） | `app/domain/money.py:17` |
| 汇率一律 ×1e6 存整数（`RATE_SCALE`） | `app/domain/money.py:19` |
| 「单位 → 本位币」的日价格序列 | `fx_rates` 表，唯一键 `(currency, date)` — `models.py:427-440` |
| 净资产 = Σ(余额 × 该账户币种汇率)，三重过滤（系统科目 + asset/liability + 叶子） | `app/domain/balances.py:114-155` |
| 唯一的汇率真相源 | `services/fx.py`：`mid_rate_micro` / `mid_rate_map` / `rate_for`（**注记**：估值取价后来再收口了一层 —— `services/balances.valuation_price_map()` 在汇率之外还要处理「证券没有行情 ⇒ 取持仓成本价」，见 `docs/backend-architecture.md` 与 `services/README.md`） |
| 唯一的跨单位搬运类型 | `double_entry.py:325` 起的 `exchange` 分支 |
| 已预留的「投资账户」类型 | `domain/catalog.py:15` `{"v": "invest", "lbl": "投资账户"}` |

**一个重要观察**：`fx_rates` 的形状（`(标的, 日期) → 单价`）已经**就是**股票行情表的形状。
`rate_micro` 的语义「1 单位该标的 = N 本位币」，也**已经就是**「1 股 = N 元」的股价语义。

也就是说：**你要统一的两边，在数据结构上本来就是同一个东西。** 这是这个设计最大的可行性依据。

---

## 三、这个设计对在哪（四条实打实的收益）

| # | 收益 | 为什么成立 |
| --- | --- | --- |
| 1 | **不再需要「并行持仓表」** | 如果另建 `positions` 表存「持股 1000 股」，数量就有两个真相源（流水推导 vs 持仓表快照），必然分叉。账户余额统一为「数量」后，持仓天然由流水推导——与本项目「分录是 `transactions` 的全量派生物、不存快照」的既有哲学一致。 |
| 2 | **复用 `exchange` 的全部机制** | 两腿异单位、`to_amount_minor` 目标腿、`gl_fx` 兜差额、`cross_rate_micro` 换算、`preview_exchange` 表单预览——买/卖可以直接套用，不新造交易类型。 |
| 3 | **复用汇率/价格的既有链路** | `fx_service` 已经是「按 (标的, 日期) 取最近一条价格」的实现，接到行情源只需扩展取数来源，不动上层。 |
| 4 | **对账语义自然升级** | 现在对账是「抄账单金额比系统金额」；统一后变成「核对数量」——持 1000 股对 1000 股，比金额对账更抗价格波动。 |

---

## 四、这个设计不够的地方（五个必须补齐的点）

这是报告的核心。**只看「cny → 代码」这一层，会得到一个能记账、但算不出盈亏的持仓表。**

### P1 精度：`MONEY_SCALE = 100` 撑不住证券数量 ⚠️ 最易低估

现在金额一律 ×100 存整数，即**固定两位小数**。而：

- A 股最小 100 股/手（勉强够），但**基金份额常到 0.001 份**；
- 理财/债券有 0.01 份的；加密货币 8 位小数。

`to_minor` 固定 ×100（`money.py:42`），买入 0.5 份基金会被静默量化成 0.50。**这条不改，"数字精度"就是这个设计的头号事故源。**

> 结论：不能复用「最小单位 = 分」。需要**按标的引入精度 `price_scale`**（该标的数量保留几位小数），
> 数量用 `qty` + `scale`，或统一用高精度整数 `qty_micro`（如 ×1e8）。

### P2 语义：汇率不是股价，别把两张表合成一张 ⚠️

`rate_micro` 是「1 外币 = N 本位币」，股价是「1 股 = N 元」，**形式上同构**，但语义有三点不同：

| 维度 | 货币汇率 | 证券价格 |
| --- | --- | --- |
| 相对性 | **双向相对价**，可交叉相除（`cross_rate_micro`） | 单向标价，**「茅台兑人民币」没有意义** |
| 数据源 | 中间价，日频单值 | 行情，可能有多档（开/收/高/低）、需复权 |
| 参照 | 可任意两个币种互算 | 只有「标的 → 计价币种」一个方向 |

> 结论：抽成同一套 `PriceSeries(标的, 日期, 单价)` 接口是对的，
> 但**不要合并成一张表、不要对证券开放交叉换算、不要把 `settlement_rate_source` 套到股票上**。
> 否则「汇率唯一真相源」这条硬约束会被稀释（见 `docs/backend-architecture.md` 第五节第 6 条）。

### P3 成本口径：`gl_fx` 的点差口径不能直接当投资损益 ⚠️ 设计里最大的陷阱

**这不是我猜的，是代码里写明的预警。** `domain/double_entry.py:29`：

> 「将来若要做**未实现**汇兑损益（外币持仓重估），需另建一套持仓账，不要复用这里。」

套到股票上会立刻出现歧义：

- **买入时**：成本 ≈ 市值，点差损益 ≈ 手续费 —— 看起来"能用"；
- **卖出时**：`股票 → CNY` 是一次 exchange，两腿差 = 已实现投资收益 —— 此时 `gl_fx`（就是个"兑换损益"科目）**确实能承接**；
- **持仓期间**：成本 12 元/股、现价 15 元 → **未实现盈亏 300 元**，而现有系统**完全没有「每股成本」的概念**。

现有 `journal_lines` 里 `amount_minor` 是**金额**，不是「数量 × 单价」的分解。所以：

> 结论：**必须显式新增「数量」维度**，而不是把股数当金额塞进 `amount_minor`。
> 建议买入时同时冻结 `qty`、`price`、`cost_base`，另立成本账；
> `gl_fx` 若要承接已实现收益，应改名/新增为「投资收益」科目，避免语义污染。

### P4 灾难性陷阱：数量与金额不能在同一个维度里求和 🚨

这是「统一概念」这个说法最容易误导的地方。

如果 1000 份 `510300` 和 1000 元人民币，都以 `amount_minor` 的形式存在（都是整数、都叫「余额」），
那么 `compute_net_worth` 对 `balances_minor` 直接求和时，**会把「1000.00 份」和「1000.00 元」当成同类相加**——
结果完全错误，而且**不报错**。

> 这正是本项目文档反复强调的那种「静默算错」。
>
> 结论：统一的是**「账户持有某标的的数量」这个概念**，
> 但**净资产/统计里的求和必须一律先估值（`数量 × 单价`）再相加，绝不能对数量直接求和**。
> 每个账户只允许装**一种**标的——这条不变式必须写死并加断言。

### P5 统计口径：买入不是支出

`analytics.summarize`（`analytics.py:45-107`）只把 `transfer` 排除，`income` / `expense` 计入收支，
且已单列 `fxGain` / `fxLoss` / `incomeExFx` / `expenseExFx` 两个口径。

- 若把买入建成 `expense`：**买入 10 万股票 → 「本月支出」暴涨 10 万**，统计页彻底失真；
- 若复用 `exchange`：买入天然不进收支（`summarize` 里 exchange 既非 income 也非 expense）✅ **这是对的**；
- 但**手续费应计入支出**——叶子科目 `exp_fee`（手续费）/ `exp_tax`（税费）已存在
  （`catalog.py:69-70`）→ 需要拆一笔；
- 卖出收益应计入「投资收益」——income 树已有 `inc_invest`（理财收益）叶子
  （`catalog.py:76`），`gl_fx` 仍可承接已实现损益。

> 结论：**买 / 卖定义为 exchange 的语义变体（标的互换），而非 expense/income**；手续费单列；收益单列。

---

## 五、模型对照图

```
【现状】单位 = 币种（特例）
    Account ──currency──> Currency ──rate_micro──> 本位币
                                  fx_rates(日价格)
    只有 exchange 一条腿跨单位；其余类型都假设「同一单位内部搬运」

【提案】单位 = 标的（通用）
    Account ──instrument──> Instrument(kind: currency|stock|fund|wealth)
                                    │
                                    ├─ price_scale   (数量精度，解决 P1)
                                    └─ PriceSeries(标的,日期,单价) ──> 本位币   (解决 P2)
    净资产 = Σ ( 数量 × 单价 )        ← 必须先估值再求和      (规避 P4)
    买卖   = exchange(标的A → 标的B)  ← 复用两腿 + gl_fx     (解决 P5)
    成本账 = 另立，冻结 qty/price/cost_base                  (解决 P3)
```

---

## 六、改动波及面（实测数据，非估算）

在写代码前，先看清这块改动会碰到多少地方：

> ⚠️ **本节数据是重构前（`6c87e71`）的实测值。** 2026-09-14 的冗余整改已把「余额口径 8 处」收口为
> 1 处、手写 SQL 从 6 处降到 3 处 —— 详见文末 **§十 重构后复评（2026-09-14）**；
> 随后「分类 = 账户」重构（`efc6e5a`）让余额收口**更进一步**，见 **§十一**。
> 下面的缺口分析（P1–P5）与算法结论**依然成立**，只有成本与风险结构需要下修。

| 指标 | 实测值 |
| --- | --- |
| 后端 `currency` / `rate_micro` / `amount_minor` / `to_amount_minor` 命中 | **约 409 处，分布在 27 个文件** |
| 「账户余额」实现散落处 | **8 处**（见下，现已全部收口为 `services/balances.py` 转发） |
| 系统科目 / 根科目 | 系统科目 3 个（`gl_fx` / `gl_equity` / `gl_closing`）＋根科目 5 个（`root_*`）；重构前为 5 个（含已退役的 `gl_income` / `gl_expense`） |
| 前端规模 | `app.js` 3931 行 + `api.js` 189 行 + `index.html` + `style.css` |
| 现有接口 | 53 路径 / 76 操作 / 374 冒烟断言（**记录时**；标的模型整改后为 **54 路径 / 77 操作 / 470 断言**，新增 `GET /api/positions`；「去除证券账户 + 持仓视图」落地后为 **54 路径 / 77 操作 / 501 断言**；「标的类型目录化」落地后为 **56 路径 / 81 操作 / 549 断言**，新增 `GET/POST /api/instrument-kinds` 与 `PATCH/DELETE /api/instrument-kinds/{code}`；「长标的代码 + 无行情按成本价估值」落地后为 **56 路径 / 81 操作 / 571 断言**，接口面不变；「改标的代码不留幽灵持仓」落地后为 **56 路径 / 81 操作 / 586 断言**，接口面不变） |

**重构前的 8 处余额口径（行号已校准为当前代码，现全部是 `services/balances.py` 的转发）：**

| # | 原位置 | 当前行号 | 现状 |
| --- | --- | --- | --- |
| 1 | `services/state.py:_balances` | `state.py:56` | 转发 `account_balances` |
| 2 | `services/state.py` 对账看板 `balance_at` | `state.py:220` | 走 `balance_of` |
| 3 | `services/ledger.py:_balance_of` | `ledger.py:1524` | 转发 `balance_of` |
| 4 | `services/closing.py:_net_worth_at` | `closing.py:74` | 转发 `net_worth` |
| 5 | `routers/accounts.py:_with_balances` | `accounts.py:24` | 转发 `account_balances` |
| 6 | `routers/accounts.py:get_account` | `accounts.py:47` | 转发 `balance_of` |
| 7 | `routers/accounts.py:_balance_as_of` | `accounts.py:85` | 转发 `balance_of` |
| 8 | `routers/settings_stats.py:net_worth` | `settings_stats.py:85` | 转发 `net_worth` |

> 统一标的之后，这些收口点仍会从「1 个口径」变成「**数量 / 估值 2 个口径**」；
> 但现在**只需改 `services/balances.py`（+ `services/journal.py`）两处真实实现**，
> 其余转发层不动 —— 见 §十 10.4 与 §十一。

**其他必改点：**

| 层 | 位置 | 改什么 |
| --- | --- | --- |
| 数据层 | `models.py`：`Currency` → `Instrument`；`Account.currency` → `instrument_code` | 加 `kind` / `price_scale` |
| 数据层 | `models.py`：`Transaction` | 加 `qty_minor` / `price_micro` / `cost_base_minor` |
| 数据层 | `db/engine.py`：`LIGHT_COLUMNS` / `LIGHT_INDEXES` | **给老表加列必须登记**，否则报 `no such column` |
| 领域层 | `balances.compute_balances_minor` | 数量维度；跨标的不可加 |
| 领域层 | `balances.compute_net_worth` | `qty × price` 估值 |
| 领域层 | `double_entry.build_journal` | exchange 分支推广为 buy/sell 模板 |
| 领域层 | `analytics.summarize` | 买卖不进收支；手续费入支出；收益单列 |
| 领域层 | `closing` 结转 | 卖出收益的结转科目要同步 |
| 服务层 | `ledger._prepare_transaction` | 跨标的校验从「币种不同」泛化为「标的不同」 |
| 服务层 | `fx.py` | 抽象 `PriceSeries`；货币与证券分源 |
| 契约层 | `schemas/contracts.py` | 入参模型 + 别名 |
| 接口层 | `routers/*` | **列表接口的 camelCase 参数必须 `Query(alias=...)`**，否则静默忽略 |
| 前端 | 账户表单 / 记一笔 / 流水行 / 统计分布 / 对账页 / 设置页「币种与汇率」 | 标的选择器、数量展示、精度格式化 |

---

## 七、风险清单（每条都写明「漏了会怎样」）

| # | 风险 | 漏掉的后果 |
| --- | --- | --- |
| 1 | 数量精度仍用 ×100 | 0.001 份被截断 → **静默少记持仓** |
| 2 | 数量与金额混在同一维度求和 | 净值把「份」和「元」相加 → **数字全错，不报错** |
| 3 | 新增裸 SQL 忘补 `deleted_at IS NULL` | 已删流水重新参与持仓聚合（现余 3 处手工 SQL，全在 `repositories` 且已补条件；`routers/accounts._transaction_count` 已随整改删除） |
| 4 | 买卖写路径漏接 `assert_period_open` | 能修改**已封存月份**，结账单与分录静默分叉 |
| 5 | 股价绕过 `fx_service` 自成一套 | 重演「净资产一个数、损益另一个数」的静默分叉 |
| 6 | 列表接口 camelCase 参数写成 `snake_case` | FastAPI 静默忽略 → 返回全量不报错 |
| 7 | 复用 `gl_fx` 未区分已实现/未实现 | 持仓期损益与卖出损益混算 |
| 8 | 验证时用只读连接直读运行中的 WAL 库 | 读到陈旧帧 → **假失败**（本项目已踩过） |

---

## 八、分期落地建议

### Phase 0 —— 先定语义（不写代码）

必须先把三件事写成契约，否则后面每步都会回头返工：

1. **标的正交性**：一个账户只装一种标的（写死 + 断言）；
2. **数量精度**：`price_scale` 按标的配置（货币=2，基金=3~6，股票=0~2，加密=8）；
3. **成本口径**：明确「成本基础成本法」还是「市价重估法」，已实现与未实现是否分表。

### Phase 1 —— 最小可用（收益最大、架构收益也最大）

- `currencies` 升级为 `instruments`（`code` 保留主键，加 `kind` / `price_scale`）；
- `Account.instrument_code`；
- `Transaction` 加 `qty_minor` / `price_micro`；
- **只支持「买入 / 卖出」两种 exchange 变体**；
- 净资产改为 `Σ(数量 × 单价)`；
- 统计口径不改（买卖不进收支）—— 先保证不把账搅乱。

### Phase 2 —— 成本与盈亏

- 成本账：冻结 `cost_base_minor`；已实现损益在卖出时结算；
- 未实现损益：持仓页按最新价重估（**独立于 `gl_fx`**）；
- 新增「持仓」视图（对应前端第 8 个一级菜单，或并入账户页）。

### Phase 3 —— 行情与公司行为

- 价格序列接入行情源（`PriceSeries` 实现）；
- 分红、拆分、送股等公司行为；
- 手续费/税费的独立分类与统计。

---

## 九、总体结论

| 问题 | 结论 |
| --- | --- |
| 这个设计怎么样？ | **方向正确**。它把一个已存在于 `exchange` 与 `fx_rates` 里的隐含模型显式化，与本项目「分录全量推导、不存快照」「价格有唯一真相源」的既有哲学一致。 |
| 可以直接照做吗？ | **不能只做「cny → 代码」这一步**。那样会得到一个能记账、但算不出盈亏、且净值求和会静默出错的持仓表。 |
| 最大的三个坑 | ①数量精度（P1）；②数量与金额混维求和（P4）；③成本口径被 `gl_fx` 的点差口径误导（P3）。 |
| 建议做法 | 按 Phase 0→1 先立「标的 + 数量维度」，成本与行情随后；**两处余额口径一起改**（`services/balances.py` + `services/journal.py`，见 §十 10.4 / §十一），并用冒烟断言守住「数量不可求和」这条不变式。 |
| 工作量定性 | **中大型改造**（跨 7 层 + 前端 + 数据迁移），但**不是重写**——复式分录、汇兑损益、月末结账的骨架可直接复用。 |

---

## 十、重构后复评（2026-09-14）

> 触发：用户对 `backend/` 做了一轮**冗余整改**（未提交，工作区改动 32 文件 / 净删 343 行）。
> 本节是复评结论。核对方式：**逐文件读代码 + 独立跑冒烟**，不采信整改文档的自我宣称。

### 10.1 实际改了什么（已核实）

| 项 | 结论 |
| --- | --- |
| **数据库 schema** | （本列为「冗余整改」时点的结论）当时**完全未变**；金额 / 汇率 / `fx_rates` 字段至今原样。但随后「分类 = 账户」重构（`efc6e5a`）给 `accounts` 表新增了 `parent_id` / `sort` / `meta_data` 三列 + `ix_accounts_parent_id` 索引，见 §十一 |
| 交易类型 | 仍是 4 种（`expense` / `income` / `transfer` / `exchange`），未收敛 |
| 账户类型 | `ACCOUNT_TYPES` 仍含 `invest`（投资账户），未增删 |
| 🆕 `services/balances.py` | **余额唯一出口**：`account_balances` / `balance_of` / `net_worth` / `net_worth_detail`（支持 `up_to`）。原 8 处收口为 1 处 |
| 🆕 `core.deps.parse_date` | **日期解析唯一出口**，非法格式一律 400（原 `routers/journal.py` 那份静默返回 `None`） |
| `db/base.py::StrId(prefix)` | 改为被 10 张「生成 ID」的表实际采用（此前无任何模型用它） |
| 死代码清理 | `models.ALL_TABLES`、`dialects.upsert/simple_insert` 链（约 45 行）、`catalog` 的 label 函数、`money.fmt_amount/minor_to_float`、`repos.bulk_*/create_or_update/usage_counts(部分)` 等 |
| 规模 | 54 文件 / 10,532 行 → **49 文件 / 9,170 行** |

### 10.2 独立验证结果（不是转述文档）

| 验证 | 方法 | 结果 |
| --- | --- | --- |
| 接口面 | `app.openapi()['paths']` | **53 路径 / 76 操作**，与文档一致 ✅（记录时值；**现 56 / 81** —— 先后新增了 `/api/positions` 与 `/api/instrument-kinds`） |
| 行为未退化 | 临时库（`/tmp/…`）+ 独立端口 8923 起实例，跑 `tests/smoke_test.py` | **通过 388 项 / 失败 0 项** ✅ |
| 手写 SQL | 全仓检索 | 只剩 `repositories/repos.py` **3 处**（`Account` / `Tag` / `Party` 的 `usage_counts`），**每处都补了 `deleted_at IS NULL`**；**路由层已清零**（原来漏过滤的 `_transaction_count` 已删）✅ |

> 复评用的实例跑在 8923，未触碰用户运行中的 8877 实例。

### 10.3 对本文档的修正：三条要下修

| 原结论（§六 / §七） | 重构前 | 重构后 |
| --- | --- | --- |
| 余额口径 | **8 处**必须一起改，且统一后会变「数量 / 估值」两口径 × 8 处 | **1 处**（`services/balances.py`）。改一处即全局生效 |
| 手写 SQL 软删除风险 | 6 处，且路由层有 1 处真实漏过滤 | **3 处，全在 repositories 且都已补条件**；路由层 0 |
| 日期解析（新增持仓接口要用） | 3 份实现，其中 1 份静默返回 `None` | **1 处** `core.deps.parse_date`，非法即 400 |

**新建表 / 加列的成本也顺带下降了：**

- **新建一张表**（如 `instruments`）= 只需定义模型类，走 `Base.metadata`，**不需要登记**（`ALL_TABLES` 已删）；
- **给老表加列**仍需登记 `engine.py` 的 `LIGHT_COLUMNS`（这条**没变**，`sync_schema()` 机制照旧）；
- 新 ID 列直接写 `StrId("ins_")`。

### 10.4 🆕 新增一条必须遵守的纪律：余额口径其实有两处

这是本文档上一版**没写到**的点。重构后「余额」有两个**不同职责**的实现，统一标的时**两个都要动**：

| 模块 | 口径 | 面向 | 是否可回溯 |
| --- | --- | --- | --- |
| `services/balances.py::account_balances` | 交易法 + 分录法**合并**（系统科目由分录反推） | 账户列表 / 净资产 / 对账 | 支持 `up_to` |
| `services/journal.py::account_balances_minor` | **纯分录法** | 试算平衡 / 凭证 / 系统科目余额 | 支持 `as_of` |

> 所以不是「只改一处」，而是**这两处必须同时改**，且要保持两者对真实账户同号同值
> （冒烟里有断言守着）。加「数量」维度时漏掉 `journal.py` 那份，表现是
> 「账户页对了、试算平衡表错了」，不报错。

### 10.5 复评中发现的两处「重构尾巴」

| # | 位置 | 问题 |
| --- | --- | --- |
| 1 | `domain/balances.py:91` `compute_balances` | 整改文档（§A1）声称已删除，**实际仍在**（9 行，全项目零引用）。文档与代码又产生了新的不一致 —— 正是该文档 D 类要消灭的那种 |
| 2 | `services/closing.py:28` | `from ..domain.balances import compute_balances_minor, compute_net_worth` 已是**死 import**（该文件 `_net_worth_at` 已改走 `balances_service.net_worth`） |

> ✅ 这两条尾巴在随后的「分类 = 账户」重构（`efc6e5a`）里**已顺手清掉**：
> `compute_balances` 死函数已删（`domain/balances.py` 现无此符号），
> `closing.py` 的死 import 也已改（现 `closing.py:28` 是 `from ..domain.money import from_minor`）。
> 本节 10.1 / 10.5 作为「冗余整改」那一轮的历史截面保留，最新状态见 §十一。

### 10.6 复评结论

1. **要不要做：结论不变。** schema 与算法口径一行未改，P1（精度）、P3（成本）、P4（不可求和）、P5（统计口径）四个缺口**依然全部成立**。
2. **做起来多贵：比原报告便宜一档。** 本文档上一版标为「最大成本项」的余额收口（8 处 × 2 口径）**已被提前解决**，Phase 1 的实际改动面因此缩小。
3. **不要误以为被简化的部分：**
   - `taxonomy.py` 的分类资源 CRUD 仍是**手写 16 个函数**（整改确认「手写优于工厂」）。把 `currencies` 改成 `instruments`，就是改这 4 个函数（或加第 5 组），**不是零成本**；
   - `analytics.summarize` 对 `transfer` / `exchange` 的处理未变 → **买卖不进收支**的结论仍成立；
   - `double_entry.build_journal` 的 `exchange` 分支未变 → 它仍是「两腿异单位」的唯一模板，**仍是买 / 卖的最佳落点**。

> 一句话：这次重构没有动摇「该不该统一标的」，它把**成本最高的那一项提前还掉了**，
> 同时把纪律从「8 处一起改」换成了「**2 处余额口径一起改**」。

## 十一、二次复评：分类 = 账户统一模型重构（efc6e5a，2026-09-14）

> 触发：用户在「冗余整改」之后，又做了一轮**「分类 = 账户」统一模型重构**并已提交
> （`efc6e5a feat(backend): 分类=账户统一模型重构`）。本节复评它对「统一标的」模型的正反面影响。

### 11.1 这次重构实际改了什么（已核实）

| 项 | 变化 |
| --- | --- |
| 账户模型 | `Account` 从「扁平资金账户」升级为**科目树邻接表**：新增 `nature`（asset/liability/equity/income/expense/fx）、`parent_id`（自引用）、`sort`、`meta_data`（JSON）；`is_system` 保留 |
| 数据库 schema | `accounts` 表新增 3 列 + 1 索引（`parent_id` / `sort` / `meta_data` + `ix_accounts_parent_id`），走 `LIGHT_COLUMNS` 轻量迁移；`currencies` / `fx_rates` / 金额汇率字段未动 |
| 系统科目 | `gl_income` / `gl_expense` 两个汇总科目**退役**，系统科目剩 3 个（`gl_fx` / `gl_equity` / `gl_closing`）；新增**根科目 5 个**（`root_asset` / `root_liability` / `root_equity` / `root_income` / `root_expense`）承担「本期合计」 |
| 分录对手科目 | income / expense 凭证的对手科目从 `gl_income` / `gl_expense` 改成**树上具体分类科目**（`pnl_account_id`，`double_entry.py:183-199`） |
| 余额口径 | `services/balances.py` 成唯一出口；`state._balances`(56) / `ledger._balance_of`(1524) / `closing._net_worth_at`(74) / `accounts.*` 全都退化为转发薄封装 |
| 净资产 | `compute_net_worth` 增加三重过滤（系统科目 + `WORTH_NATURES` + `leaf_ids`），应对科目树的中间层重复计数 |
| 统计 | `analytics.summarize` 新增 `fx_gain` / `fx_loss` 参数，单列 `fxGain` / `fxLoss` / `incomeExFx` / `expenseExFx` |
| 尾巴 | 前次遗留的 `compute_balances` 死函数、`closing.py` 死 import 均已清除 |

### 11.2 对「统一标的」结论的影响

**要不要做：结论不变，甚至更有底气。** 四个核心缺口全部仍成立：

| 缺口 | 状态 |
| --- | --- |
| P1 精度（`MONEY_SCALE=100`） | `money.py` 未动，缺口依旧 |
| P3 成本（`double_entry.py:29` 预警） | 预警注释字字未动，仍是「另建持仓账」 |
| P4 不可跨标的求和 | 依旧成立，且**更危险**——账户里现在混入 income / expense / equity 科目 |
| P5 统计口径（exchange 不进收支） | `summarize` 对 exchange 处理未变，结论成立 |

**做起来多贵：比 §十 再便宜一点，且多了三处「白送」。**

1. **科目树直接变成「持仓视图」的骨架。** 统一标的后，账户已是「资产树上的叶子」，
   持仓页等于「`nature=asset`、`kind=invest` 的叶子 + 其 `instrument_code` + `qty`」；
   树的渲染（`depth` / `hasChildren` / `parentId`）与叶子上卷（`hierarchy.rollup_balances`）都已就绪。
2. **`meta_data` JSON 是「每标的精度」的天然落点。** P1 要求的 `price_scale` 不必给全表开列，
   塞进投资账户的 `meta_data`（像 `root` 标记那样）即可，`kind` 同理。
3. **对手科目不再是汇总科目，P5 落地更简单。** 手续费 / 税费 / 收益已有现成叶子
   （`exp_fee` / `exp_tax` / `inc_invest`），买入手续费与卖出收益直接记到这些叶子，
   不再需要「把 `gl_fx` 改名 / 新增投资收益科目」的绕路（`gl_fx` 仍专项承接汇兑损益）。

### 11.3 新增的一条纪律（比 §十 10.4 更硬）

科目树引入后，「**只有 asset / liability 的叶子才算钱**」这条不变式被写进了
`domain/balances.compute_net_worth` 的三重过滤。统一标的时，任何新的持仓 / 估值求和
都必须复制这套过滤——**先 `leaf_ids` + `WORTH_NATURES` + 去系统科目，再按标的估值**，
否则把收入科目的「余额」当持仓、把父科目当叶子，都会静默算错（且不报错）。

### 11.4 仍需自己动手的部分（未因重构自动解决）

| 项 | 说明 |
| --- | --- |
| `currencies` → `instruments` | 单位注册表仍是 `currencies`，加 `kind` / `price_scale` 的改造没做 |
| 数量维度 | `Transaction` 仍无 `qty_minor` / `price_micro` / `cost_base_minor` |
| 两处余额口径 | §十 10.4 的 `services/balances.py` + `services/journal.py` 仍是必须同时改的两处 |
| 行情分源 | `fx.py` 尚未抽象 `PriceSeries`，`rate_for` 也仍是「(币种, 日期) → 汇率」的单一语义 |

> 一句话：这轮重构**没有动摇「该不该统一标的」，反而把「持仓视图」的骨架（科目树 + 叶子口径）
> 提前搭好了**；代价是新增了一条必须全项目复制的「叶子 + 资产 / 负债」过滤纪律。

---

## 十二、Phase 1 落地记录（a428db9，2026-09-14）

> 本节回答「§十一 11.4 那四条还需要自己动手的，现在动了多少」。
> 核对方式：读提交 diff + 逐条回到代码核实，不采信提交信息的自我宣称。

### 12.1 实际落地了什么（已核实）

| 项 | 落地情况 |
| --- | --- |
| 标的类别 | `Currency` 加 `kind`（currency / stock / fund / wealth），`LIGHT_COLUMNS` 登记 + `seed` 回填老库为 `currency`；`/api/meta` 下发 `instrumentKinds`。**表名仍叫 `currencies`，未改名为 `instruments`** |
| 数量维度 | `Transaction` 加 `qty_minor` / `price_micro`；`money.py` 新增 `QTY_SCALE = 1e8` 与 `to_qty_minor` / `from_qty_minor` |
| 交易类型 | 新增 `buy` / `sell`（4 → 6 种）：双账户结构，资金腿走 `amount_minor`、证券腿走 `qty_minor` |
| 余额与估值 | `compute_balances_minor` 加 buy/sell 分支（证券账户存**数量**）；`compute_net_worth` 加 `security_codes`，命中走「数量 × 单价」，否则走「金额 × 汇率」 |
| 分录 | `double_entry` 加 buy / sell 分支，**差额一律进 `gl_fx`** |
| 前端 | 买入 / 卖出表单（qty / price / amount 三项联动）、资金/证券账户下拉分离、设置页可创建证券标的 |
| 测试 | smoke §7f（证券标的、证券账户、买卖、余额、净资产估值、筛选、校验），断言 374 → 415 |

### 12.2 与本文档原计划的两处偏差（都是刻意简化）

| 原计划 | 实际做法 | 为什么 |
| --- | --- | --- |
| `currencies` 升级为 `instruments`（新建表 / 改名） | 保留 `currencies` 表名，加 `kind` 列 | 零数据迁移；`code` 仍是主键，证券代码与币种代码同命名空间 |
| 按标的配置 `price_scale`（P1） | 数量统一 `QTY_SCALE = 1e8`（固定 8 位小数） | 一份精度覆盖基金份额与加密币，省掉「每个标的配一个 scale」的维护面 |

### 12.3 仍未解决（Phase 2 待办，按优先级）

| # | 缺口 | 具体表现 |
| --- | --- | --- |
| 1 | **P3 成本基础未建** | 无 `cost_base_minor`、无持仓账。卖出分录按**卖出价**结转证券（`sec_base = qty × 卖出价`），买价与卖价之差——真正的已实现投资收益——**没有科目承接**，滞留在证券账户的分录法余额里。现在**算不出「这只标的赚了多少」** |
| 2 | **两处余额口径只改了一处** | `services/balances.py`（交易法，数量口径）已改；`services/journal.py::account_balances_minor`（纯分录法）未动 → 证券账户在试算平衡表仍是金额口径。正是 §10.4 警告的「账户页对了、试算平衡表错了，不报错」 |
| 3 | **`gl_fx` 语义被污染** | 买卖差额也进 `gl_fx`，而 `fx_pnl` 读 `gl_fx` 只排除结转凭证 → 手续费 / 投资损益被计入「汇兑损益」，进而并入收支统计的 `fxGain` / `fxLoss` |

> Phase 3（行情源 `PriceSeries` 抽象、分红 / 拆分 / 送股、手续费独立科目）尚未开始；
> 前端也还没有持仓视图（仍是 7 个一级菜单）。〔**现已落地**，见下方附注〕
>
> **本节是当时（Phase 1 之后）的现状记录，勿直接当「现在还没做」。**
> 上面三条 P3 已全部整改；持仓视图也已落地（前端现 8 个一级菜单，第 8 个是「持仓」`#/positions`），
> 并附带完成「去除证券账户」（用户侧只有资金账户 + 标的）。逐条状态看
> [instrument-model-status-and-remediation.md](instrument-model-status-and-remediation.md)。

### 12.4 下一步的施工图

本节只记录「落地了什么」，不展开「还差什么、按什么顺序修」。
后续复评又查出四条缺口（估值换算散落 5 处、卖出不校验持仓、手续费记不进买卖、舍入漂移进 `gl_fx`），
连同 §12.3 的三条共 **9 条问题**已整理成体检报告与三阶段整改方案，见
[instrument-model-status-and-remediation.md](instrument-model-status-and-remediation.md)。

其中一条值得在本文档留痕：**冒烟 §7f 用的是「买卖同价 + 当前价 = 成交价」的退化数据，
G1 / G2 / G3 三个 P0 缺口在这组数据下差额恰好都是 0，因此一个都没被挡住。**

---

## 附：一句话版本

> 你的直觉对：**货币只是「价格为 1 的标的」**。但要真正落地，还得承认另外三件事——
> **标的有精度**（不是总两位小数）、**数量不能跨标的相加**（必须先估值）、**持仓有成本**（不是当天点差）。
> 这三件补齐了，「统一库存」就是一个能长期用的模型；补不齐，它只是个更好看的流水表。
