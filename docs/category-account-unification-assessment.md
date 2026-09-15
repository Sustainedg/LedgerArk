# 「分类 = 账户」统一模型评估报告

> 评估对象：把「分类」与「账户」合并为同一张表 —— 账户分五种类型（收入 / 支出 / 资产 / 负债 / 权益），
> 前端不动：处于「收入」场景时，读的就是类型为收入的账户。
>
> **结论先行：方向正确，而且比你想象的更近 —— 项目里那个字段已经存在（`Account.nature`），
> 本改造不需要新增任何表、任何列、任何数据迁移。但「前端一点不改」和「改造的收益」不可兼得，
> 而且有 5 处会静默算错的地方必须先修 —— 其中 3 处现在就已经是错的。**

---

## 零、第 2 版修订摘要

本版按**当前后端代码**（工作区有未提交改动：`-559 / +216`，新增 `app/services/balances.py`）逐条重校。
第 1 版写于重构之前，§7 的**大半已经过时**。

### 0.1 第 1 版建议的事，已经做完了

| 第 1 版建议 | 现状 | 证据 |
| --- | --- | --- |
| 把 8 处余额口径收成一个出口 | ✅ **已完成** | 新增 `services/balances.py`（`account_balances` / `balance_of` / `net_worth` / `net_worth_detail`），8 处全部改为调用它 |
| 顺手补 `_transaction_count` 漏掉的软删除条件 | ✅ **已完成** | 该函数已删除，改用 `repos.accounts.usage_counts()`（内含 `deleted_at IS NULL`） |
| 清理已无调用点的死符号 | ✅ **已完成** | `catalog` 的 6 个、`analytics.top_categories_by_month`、`models.ALL_TABLES`、`repositories/base` 的 4 个、`repos` 的 6 个、`serializers._iso`/`money_map` 全部删除 |

> **最重要的修订：§7.2 从「8 处余额口径」变成「1 个出口」。** 第 1 版说「改余额口径 = 8 次独立出错机会」，
> 这个前提已经消失。改造涉及余额判据时，**只需要动 `services/balances.py` 一处**。

### 0.2 顺带发现并已修复的真 bug（与本次改造无关）

`services/journal.py:183`：凭证行的汇率由 `from_minor(rate_micro)` 改成 `from_micro(rate_micro)`。
原写法把汇率放大了 100 倍（`7.18` 显示成 `71800`）。**凭证页的汇率列此前是错的。**

### 0.3 本次复核**新发现**：3 个「你现在就已经错了」的缺陷

实测环境：临时库（`/tmp` 下 SQLite）+ 独立端口 8898，9 个真实账户 + 5 个系统科目。
这 3 条**与「分类 = 账户」改造无关，是今天线上代码就有的问题**，建议先行修复（详见 §7.4）：

| # | 现象（实测） | 影响面 |
| --- | --- | --- |
| **N1** | 总览页 15 条待办里，**5 条是系统科目**（`gl_income` / `gl_expense` / `gl_fx` / `gl_equity` / `gl_closing`）；点进去 `GET /api/accounts/gl_income/recon-board` 直接 **400** | **5 条死链**，待办列表被撑大 |
| **N2** | 总览页 `kpis.accountCount = 14`，同屏侧栏「账户」= **9** | 同一个界面上两个账户数打架 |
| **N3** | 「账户结构 / 分组结构」多出一个 **¥179,043.31** 的「未分组」幽灵桶（= 系统科目余额之和），**总览页与统计页两处都出现** | 结构图金额虚高，且看不出来源 |

### 0.4 本次复核**新发现**：前端有第二套「类型 → 负债」推导

`app.js:126-127` 的 `isLiability(a)` **完全不看后端的 `nature`**，而是拿 `a.type` 去 `META.accountTypes` 里查。
这是本报告第 1 版漏掉的一条 —— 它让「前端不变」的可达比例从 85% 再降一点（详见 §6.3）。

### 0.5 结论没有变

方向、收益、零迁移、必须退役 `gl_income`/`gl_expense`、净资产判据换 nature、先修断言再改代码 —— 这五条全部不变。
变的只是**工作量的分布**：后端少了一块（余额收口），前端和现存缺陷多了一块。

---

## 一、先给结论

| 问题 | 结论 |
| --- | --- |
| 方向对不对？ | **对，而且更接近复式记账正统。** 你现在做的是「分类」和「账户」两套维度并行，其中分类**根本没有表**；合并后变成一张「科目表（chart of accounts）」。 |
| 需要新建表 / 加列吗？ | **不需要。** `Account.nature`（`db/models.py:161`）已存在并已建索引，取值已包含 `asset / liability / equity / income / expense / fx`；`icon / name / archived / group_id / currency` 全都现成。 |
| 需要数据迁移吗？ | **不需要。** 把 23 个分类预设做成「id 就等于现有 category 代码」的账户，`transactions.category` 里那 130 多处历史值**一个都不用改**。 |
| 「前端不变」能做到吗？ | **能，但只有八成。** 记账表单 / 流水 / 统计 / 总览的「分类」链路可以零改动；**账户选择器、账户页、侧栏计数、总览待办必须过滤**，否则「餐饮」会出现在「转出账户」下拉里。另外前端那套 `isLiability` 也得跟着换判据。 |
| 风险有多大？ | **中等。** 骨架（分录、汇兑损益、月末结账、对账）可直接复用，但有 5 个漏了不报错的地方（净资产判据、结转对手科目、结构图过滤、待办、冒烟断言）。**其中 3 处今天就已经在错（§7.4）。** |

---

## 二、现状：分类和账户是「同一个东西的两个半成品」

### 2.1 两条并行的维度

| 维度 | 载体 | 形态 | 可增删改？ | 有图标？ | 有余额？ | 参与复式记账？ |
| --- | --- | --- | --- | --- | --- | --- |
| **账户** | `accounts` 表 | 完整实体 + 完整 CRUD | ✅ 增 / 改 / 删 / 归档 | ✅ | ✅ | ✅ 作为**资金腿** |
| **分类** | `transactions.category` 字符串 | **一个冻结的字符串枚举** | ❌ 完全不能 | 只有硬编码 emoji | ❌ | ✅ 作为**对手腿**，但被折叠进汇总科目 |

关键事实（均在当前代码中核实）：

| 事实 | 位置 |
| --- | --- |
| 分类是一列裸字符串，长度 24 | `app/db/models.py:229`（`Transaction.category`） |
| 分类取值被硬编码在一份常量里，**没有任何 CRUD 接口** | `app/domain/catalog.py:28-56`（`CATEGORY_PRESETS`：支出 16 个 + 收入 7 个 = 23 个） |
| 分类只通过 `GET /api/meta` 与 `GET /api/state` 下发 | `app/routers/meta.py:30`、`app/services/state.py:113` |
| 前端「设置 · 分类与标签」里**没有分类管理**，只有标签 / 交易对象 / 账户分组 | `frontend/js/app.js:2162`（`mountSetTaxonomy`） |
| 分期也在写分类（同一套值） | `app/db/models.py:297`（`Installment.category`） |
| 分录行原样透传分类，仅作展示字段 | `app/db/models.py:350`（`JournalLine.category`） |
| 账户**已经有**五类科目性质，且已建索引 | `app/db/models.py:161`（`Account.nature`，`asset/liability/equity/income/expense/fx`） |
| 但 nature 只是从 UI 类型**推导**出来的副产品，从不校验、几乎无人读 | `app/domain/catalog.py:214-218`（`nature_for_type`），唯一写入点 `services/ledger.py:53` / `:78`、`services/seed.py:158` |
| 系统科目**今天就已经混在 `DB.accounts` 里下发**（实测 14 条 = 9 真实 + 5 系统） | `services/state.py:108-110`；前端靠 `isSystemAcc` 过滤 |

### 2.2 三个不对称（这就是你想改造的真正理由）

1. **分类不可自定义。** 想加一个「宠物医疗」子类？只能改代码。想改名？改 `catalog.py` 会让历史流水显示成新名字（因为存的是 code，查的也是 code）—— 实际上改名是安全的，但**没有任何入口**让你改。
2. **分类没有数量维度。** 账户有余额、有期初、有对账、有使用次数统计；分类只有「被用了多少次」（还是前端现算的）。分类的余额永远是 0 —— 因为它没有归宿。
3. **分类在账务上是「寄生」的。** 每一笔支出都对应一张凭证：
   ```
   借  gl_expense（费用汇总）  ¥89.50   ← category=food 只是这一行上的一个标签
   贷  a_cmbcc（招行信用卡）  ¥89.50
   ```
   也就是说：**你其实已经在用账户记账了，只是对手科目被折叠成了一个叫「费用汇总」的账户**，然后靠行上的 `category` 字段把明细再拆回来展示。

> **一句话：你的提案不是「引入一个新模型」，而是「把被折叠掉的那个对手科目重新展开成 23 个科目」。**

---

## 三、你的提案在会计上叫什么

这就是**科目表（chart of accounts）**，5 类科目是会计恒等式的直接产物：

```
资产 = 负债 + 权益 + (收入 − 支出)
  ↑           ↑                    ↑
真实持有    来源/归属          本期经营结果
```

改造后的分录会变成：

| 业务 | 现在的分录 | 改造后的分录 |
| --- | --- | --- |
| 信用卡买咖啡 89.50 | 借 `gl_expense`（费用汇总）<br>贷 `a_cmbcc` | 借 **`food`（餐饮）**<br>贷 `a_cmbcc` |
| 工资 18,500 | 借 `a_cmb`<br>贷 `gl_income`（收入汇总） | 借 `a_cmb`<br>贷 **`salary`（工资）** |
| 还信用卡 2,000 | 贷 `a_cmb` / 借 `a_cmbcc`（不变） | 贷 `a_cmb` / 借 `a_cmbcc`（不变） |
| 美元换人民币 | 贷 `a_usd` / 借 `a_cmb` / 差额进 `gl_fx` | 同左（汇兑损益仍走 `gl_fx`） |
| 期初建账 | 借 `a_cmb` / 贷 `gl_equity` | 同左（**但收支科目禁止有期初**） |

三处旁证说明这条路是对的：

| 旁证 | 说明 |
| --- | --- |
| 项目已经 80% 建好 | `Account.nature` 的取值**已经是**这五类加一个 `fx`；`SYSTEM_ACCOUNTS`（`catalog.py:202-211`）已经按 nature 分组登记了收入 / 费用 / 汇兑 / 权益 / 结转。 |
| 系统科目会从 5 个缩到 3 个 | `gl_income` / `gl_expense` 退役后，只剩 `gl_fx` / `gl_equity` / `gl_closing` 是「分录专属科目」。**模型更干净，不是更复杂。** |
| 净资产的判据反而会变清晰 | 现在靠 `is_system` 这个补丁跳过系统科目（`domain/balances.py:120`）；改造后直接是会计定义 ——**只计 `asset` 与 `liability`**。 |

---

## 四、方向对在哪（五条实打实的收益）

| # | 收益 | 为什么成立 |
| --- | --- | --- |
| 1 | **分类终于可自定义** | 拿到 `accounts` 表已有的 CRUD / 归档 / 图标 / 名称校验（`ledger.create_account` 已有 `name` 必填、`_ensure_currency`、`_ensure_group` 全套校验）。 |
| 2 | **消灭「分类没有数量维度」这个死结** | 分类有余额后，`分类构成环形图` = 对 `nature=expense` 科目本期发生额排序，不再需要把 `tx.category` 二次聚合（`analytics.category_breakdown` 的入参可保持不动，只换映射）。 |
| 3 | **科目表带上图标与归档** | `Account.icon`（`String(8)`）正好承接现在 `CATEGORY_PRESETS` 里的 `ic` emoji；`Account.archived` 承接「这个分类我不用了，但历史要留」。 |
| 4 | **分类可以进分组** | `AccountGroup` 现成，可以建「生活支出 / 居住 / 学习」这种科目分组，且分组页（`mountSetTaxonomy` 第 3 张卡）不用改就能用。 |
| 5 | **试算平衡表变得有意义** | 现在试算平衡表里所有支出挤在 `gl_expense` 一行（实测 12 行里有 3 行是汇总科目）；改造后每个分类都是独立科目，表本身就是一份分类明细账。 |

---

## 五、最大的好消息：**零表结构变更、零数据迁移**

### 5.1 需要的字段全都有

| 需求 | 现有字段 | 是否够用 |
| --- | --- | --- |
| 五类科目区分 | `Account.nature` `String(16)`，已建索引 | ✅ 取值已含这五类 |
| 分类显示名 | `Account.name` `String(64)` | ✅ 「餐饮」「工资」远不到 64 |
| 分类图标（emoji） | `Account.icon` `String(8)` | ✅ 现有 23 个 emoji 都塞得下 |
| 「这个分类不用了」 | `Account.archived` | ✅ |
| 科目分组 | `Account.group_id` → `account_groups` | ✅ |
| 科目归属币种 | `Account.currency` | ✅ 但**必须强制本位币**，见风险 R9 |
| **分类下拉的稳定顺序** | ❌ **没有 `sort` 字段**（`AccountGroup` 有，`Account` 没有） | ⚠️ **唯一可能要加的列** |

> 若要让分类下拉的顺序可控（而不是按 id 或名称排），需要给 `accounts` 加一列 `sort`。
> 这必须登记进 `app/db/engine.py` 的 `LIGHT_COLUMNS`（当前 `:31-35`，只有 `transactions.deleted_at` 与
> `reconciled_at` 两项），否则老库启动直接 `no such column`
> （`create_all()` 只建缺失的表，不给老表补列）。**这是本改造唯一涉及表结构的动作。**

### 5.2 `category` 的值直接复用为账户 id —— 零迁移

现在的 `transactions.category` 存的是 `"food"` / `"salary"` 这类短码。只要**让收支科目的账户 id 就等于这些短码**（项目已有先例：`DEFAULT_ACCOUNTS` 里的 `a_cmb`、`SYSTEM_ACCOUNTS` 里的 `gl_income` 都是显式指定 id 的，`seed.py:137` 走的是 `repos.accounts.create({"id": ...})`）：

```
catalog.CATEGORY_PRESETS["expense"][0] = {"v": "food", "lbl": "餐饮", "ic": "🍽"}
                    ↓ 变成
CATEGORY_ACCOUNTS = [{"id": "food", "name": "餐饮", "icon": "🍽", "nature": "expense"}, ...]
```

于是：

- `transactions.category = "food"` **语义自动变成「对方科目 = food」**，一行数据都不用改；
- `installment.category` 同理；
- `journal_lines.category` 同字段同理；
- 前端所有 `META.categories[...]` 查表（`app.js:563`、`app.js:646`、`app.js:698`、`app.js:1171-1172`）**继续有效**。

### 5.3 与另外一条可选路线（加外键）的取舍

| 方案 | 代价 | 收益 |
| --- | --- | --- |
| **A. 复用值为 id（推荐）** | 无 FK 约束；删除分类会留下悬空引用 | 零迁移、零新列、可以直接上线 |
| B. 新增 `category_id` + 回填 | 需要新列 + `LIGHT_COLUMNS` + 一次性回填脚本 + 老库升级路径 | 数据库层强一致 |

> 选 A 的前提是补一条规则：**删除降级为归档**。只要有流水引用该分类，就禁止硬删（或先由用户指定「并入哪个分类」）。
> 改名则是安全的 —— 因为流水存的是 id，前端查的是科目表的 `name`，改完历史流水会统一显示新名字，
> 这恰好就是「科目改名」应有的行为（比现在「改名 = 历史全变错」好得多）。
> 顺带：`TransactionRepository.build_filters` 的 `category` 等值筛选（`repos.py:262-263`）
> 与关键字 `LIKE`（`repos.py:276`）**都不用改**。

---

## 六、「前端不变」到底能做到几成

前端对这套东西有**三个消费面**，它们的命运不同。

### 6.1 可以真正零改动的一半：分类链路

前端读「分类」只经过 `META.categories`（或 `/api/state.categories`）：

| 前端位置 | 用途 | 改法 |
| --- | --- | --- |
| `app.js:563` `optCategories` | 记账表单「分类」下拉 | **不动**：后端把 `nature` 为收入/支出的科目合成 `{v: id, lbl: name, ic: icon}` 下发即可 |
| `app.js:626` / `:646` `donutHTML` | 环形图图例查 emoji + 名称 | **不动**（同上） |
| `app.js:695-698` `txTitle` | 流水行主标题取分类名 | **不动**；分类被归档 / 删除时回退显示原始 code，与现状一致 |
| `app.js:1171-1172` | 流水页「分类」筛选下拉 | **不动**（按 expense / income 两组拼装） |
| `app.js:2787` / `:2972` | 记账 / 分期表单读 `#tx-cat` | **不动** |

**结论：只要后端把 `META.categories` 的形状（`{expense: [...], income: [...]}`，元素 `{v, lbl, ic}`）保持住，
记账、流水、统计、总览这四条主链路的前端代码可以一个字都不改。** 这是本提案最大的可行性依据。

### 6.2 必须改的一半：`DB.accounts` 会「漏出」收支科目

前端的 `DB.accounts` 是**一个扁平数组**，被当成「我可以操作的资金账户」用。今天它已经包含 5 个系统科目（实测 14 条），
靠 `isSystemAcc`（`app.js:130`）在 8 处过滤。收支科目一旦进来，**同一个过滤函数必须换成「只留资金科目」**：

| # | 位置 | 后果 | 严重度 |
| --- | --- | --- | --- |
| 1 | `optAccounts`（`app.js:536`，过滤在 `:541` / `:551`） | 记账表单的「账户 / 转出账户 / 转入账户」下拉里出现「餐饮」「工资」→ **用户可以把餐饮当银行卡选** | 🔴 高 |
| 2 | `pickFxPair`（`app.js:2686`） | 兑币默认账户对可能选中分类科目 | 🔴 高 |
| 3 | `app.js:2931`（兑币自动改选同币种账户） | 同上 | 🟠 中 |
| 4 | `renderAccountList`（`app.js:959`，求和处 `:965` / `:979`） | 分组标题合计把「工资」加进余额 → **数字全错**。注意 **`:965` 只过滤了 `archived`，没过滤 `isSystemAcc`** —— 它今天能正确工作，纯粹因为系统科目都没有分组 | 🔴 高 |
| 5 | `app.js:994` 系统科目分组 | `isSystemAcc` 判据失效（收支科目 `is_system=False`）→ 它们混进普通账户分组 | 🟠 中 |
| 6 | `services/state.py:127` / `:131` `counts.accounts` / `systemAccounts` | 侧栏「账户 N」从 9 跳到 32 | 🟠 中 |
| 7 | `openAccountForm` 的「类型」下拉（`app.js:3010`，`optAccountTypes` 在 `:562`） | `META.accountTypes` 里没有「收支分类」这种类型 → 选中时显示空白 | 🟡 低 |
| 8 | `app.js:2698` / `app.js:3278` —— **`DB.accounts[0]?.id` 被当成默认账户** | 若收支科目被排在数组前面，记账表单与分期表单的**默认账户会变成「餐饮」** | 🟠 中 |
| 9 | `app.js:2195` 设置页分组「账户数」 | 把收支科目计入分组数量 | 🟡 低 |

### 6.3 新发现：前端还有第二套「类型 → 负债」推导

```js
// frontend/js/app.js:126-127
const accountType = a => META.accountTypes.find(x => x.v === (a && a.type));
const isLiability = a => !!(a && accountType(a) && accountType(a).liab);
```

`isLiability(a)` **完全不读后端下发的 `nature`**，而是拿 `type` 去 `META.accountTypes` 里查 `liab` 标记。
系统科目 `type="system"` 查不到 → 判为「非负债」；改造后 `type="category"` 同样查不到。

它影响 4 处显示：

| 位置 | 影响 |
| --- | --- |
| `app.js:3025` 账户表单 | 「初始欠款 / 初始余额」标签——分类科目会显示成「初始余额」 |
| `app.js:1047` 账户卡片 | 负债配色 class 失效（纯样式） |
| `app.js:968` 账户分组标题 | 是否显示「含负债」 |
| `app.js:545` `optAccounts({skipLiab})` | 跳过负债账户的逻辑 |

> **这条把「前端 10 行」往上抬了一点**：除了把 `isSystemAcc` 换成 `isFundingAcc`，
> 还得把 `isLiability` 的来源从 `a.type` 换成 `a.nature`（后端已经在 `account_out` 里下发了 `nature`，
> `services/serializers.py:96` 一带就有）。否则后端一套类型轴、前端另一套，改造后退化成第二个「两套体系」。
>
> 顺带：`DB.accounts[0]` 当默认账户这件事，本身就依赖「后端下发顺序」，属于隐性契约。
> 改造时要么在后端固定排序（把资金账户排前），要么前端显式挑第一个资金账户。

### 6.4 三条路线，选一条

| 方案 | 后端出参 | 前端改动 | 代价 |
| --- | --- | --- | --- |
| **A. 后端分层（真·零前端改动）** | `DB.accounts` 只回 `asset/liability`；收支科目走 `META.categories` + 一个新接口 | **0 行** | **收支科目失去管理入口** —— 改造最大的收益（分类可自定义）拿不到，除非另建页面 |
| **B. 全量返回 + 前端加 nature 过滤** | `DB.accounts` 回全部 | 约 10~15 行（`isSystemAcc` → `isFundingAcc`，另加 `isLiability` 换源） | 账户页变成完整科目表，语义更准；但「账户 N」与「账户页」的定位要重新想清楚 |
| **C. 混合（推荐）** | `DB.accounts` 回全部 + 新增 `DB.accountsByNature` 派生映射 | 约 12 行 + 设置页加 1 张「收支科目」卡 | 兼顾「前端几乎不变」与「分类可管理」 |

> **推荐 C。** 具体做法：把前端的 `isSystemAcc`（`app.js:130`）扩成三个语义明确的判定：
> ```js
> const isFundingAcc  = a => !!(a && (a.nature === 'asset' || a.nature === 'liability'));
> const isCategoryAcc = a => !!(a && (a.nature === 'income' || a.nature === 'expense'));
> const isSystemAcc   = a => !!(a && a.isSystem);          // 保留：gl_fx / gl_equity / gl_closing
> ```
> 然后把 §6.2 表里的 6 处 `!isSystemAcc(a)` 换成 `isFundingAcc(a)`；`isLiability` 改成读 `a.nature`；
> `app.js:994` 的「系统科目」分组改成「系统科目 + 收支科目」两组（或直接交给设置页）。
>
> **必须讲清楚的一句话：如果坚持「前端一个字都不改」，那么分类在界面上依然不可新增、不可改名 ——
> 它只是从「硬编码字符串」变成了「数据库里但没入口的账户」。收益只剩后端模型的整洁。**

---

## 七、后端必改清单（实测位置，已按当前代码重校）

### 7.1 分层 × 位置

| 层 | 位置 | 改什么 |
| --- | --- | --- |
| 领域层 | `catalog.py:28-56` | `CATEGORY_PRESETS` → `CATEGORY_ACCOUNTS`（补 `id/name/icon/nature`）；`CATEGORY_PRESETS` 保留为**由账户反向合成的视图函数**，别直接删（`state.py:113`、`meta.py:30` 在读） |
| 领域层 | `catalog.py:214-218` `nature_for_type` | 反转语义：`nature` 成为**输入**，`type` 退化为资产 / 负债的 UI 子类型；收支科目固定 `type="category"` |
| 领域层 | `catalog.py:202-211` `SYSTEM_ACCOUNTS` | 删掉 `gl_income` / `gl_expense` 两项（**注意**：`catalog` 里的 `SYSTEM_ACCOUNT_IDS` 已在本次重构中删除，不再需要同步） |
| 领域层 | `domain/balances.py:46-88` `compute_balances_minor` | 新增两条规则：`income` 累加到 `tx.category` 科目、`expense` 累加到 `tx.category` 科目（**本位币**） |
| 领域层 | `domain/balances.py:105-133` `compute_net_worth` | 判据 `is_system`（`:120`）→ `nature in ("asset","liability")` |
| 领域层 | `domain/double_entry.py:261-273` | income / expense 分支的对手腿由 `GL_INCOME` / `GL_EXPENSE` 换成 `tx.category` |
| 领域层 | `domain/double_entry.py:177-215` `_opening_entries` | 跳过条件从 `is_system`（`:190`）扩为「非 `asset/liability`」→ **收支科目与权益科目禁止期初余额** |
| 领域层 | `domain/closing.py:103-199` `schedule` | 金额桶从 `tx.type` 汇总改为「按 `tx.category` 科目」汇总 |
| 领域层 | `domain/closing.py:221-281` `entries_from_schedule` | 硬编码的 `GL_INCOME`（`:255`）/ `GL_EXPENSE`（`:258`）两行 → **每个非零收支科目一行**；`gl_closing` 收差额 |
| 领域层 | `domain/analytics.py:301-324` `currency_distribution` / `:327-353` `account_structure` | `is_system` 过滤（`:310` / `:336`）→ nature 过滤 |
| 领域层 | `domain/analytics.py:255-298` `group_structure` | **补过滤**。它今天连 `is_system` 都没过滤（只判 `archived`），是 N3 的根因 |
| 服务层 | `services/journal.py:61-76` `system_balances_minor` | 收窄到 `gl_fx` / `gl_equity` / `gl_closing`；**建议改名**为 `journal_only_balances_minor` |
| 服务层 | **`services/balances.py:35-55` `account_balances`** | **唯一需要改的余额出口**（第 1 版的「8 处」已收口到这里）：系统科目的判定集合要跟着收窄 |
| 服务层 | `services/state.py:125-144` `counts` | 增 `categoryAccounts`（并考虑 `accounts` 是否只数资金科目） |
| 服务层 | `services/state.py:298-345` `_build_todos` | **必须过滤** —— 见 §7.4/N1，它今天就在错 |
| 服务层 | `services/state.py:225-296` `build_dashboard` | `kpis.accountCount`（`:272`）与 `groupStructure`（`:252`）都要过滤 —— 见 N2 / N3 |
| 服务层 | `services/state.py:371-430` `build_stats` | `accountStructure`（`:425`）/ `groupStructure`（`:426`）同步 |
| 服务层 | `services/ledger.py:406-499` `_prepare_transaction` | 新增两条校验：① `account_id` 必须 `asset/liability`（`:412-416` 现在只判存在）；② `category` 必须是对应 nature 的科目（`:488` 现在只兜底成 `"other"`） |
| 服务层 | `services/ledger.py:44-64` `create_account` | 接受显式 `nature`（`:53` 现在永远走 `nature_for_type`）；收支科目强制本位币、清空 cycle、拒绝期初 |
| 服务层 | `services/ledger.py:93-108` `delete_account` | **收支科目分支：有引用则拒绝删除，引导归档** |
| 服务层 | `services/ledger.py:488 / 588 / 753 / 802 / 881 / 1199 / 1241`、`seed.py:195` | 分期草稿与导入路径里的 `category` 兜底值要指向真实科目 |
| 契约层 | `schemas/contracts.py:60-72` `AccountIn` / `:75-86` `AccountPatch` | 加 `nature: Literal[...]`（默认 `asset`，向后兼容） |
| 契约层 | `schemas/contracts.py:155 / 179 / 206 / 293 / 317` | `category` 加 `max_length` 校验或改成科目 id 白名单校验（`max_length=24` 已有，缺的是取值校验） |
| 接口层 | `routers/reconciliations.py:33` | `account.type in {"credit","loan"}` **硬编码了负债类型集合**（重复实现 `LIABILITY_TYPES`）→ 改用 `is_liability()` 或 `nature == "liability"` |
| 数据层 | `db/engine.py:31-35` `LIGHT_COLUMNS` | **只有当你要加 `sort` 列时才需要**；否则本改造不碰表结构 |

### 7.2 余额口径：**已收口成一个出口**（第 2 版重写）

> 第 1 版这里列了 8 处 `compute_balances_minor(...)` + `system_balances_minor(...)` 的复制粘贴点，
> 并建议「先做一次收口再动本改造」。**这件事已经做完了。**

现在 `app/services/balances.py` 是唯一出口，提供四个函数：

| 函数 | 签名 | 职责 |
| --- | --- | --- |
| `account_balances` | `(repos, *, up_to, accounts, transactions) -> (accounts, balances)` | 真实账户走交易法 + 系统科目由分录反推覆盖 |
| `balance_of` | `(repos, account_id, *, up_to, transactions) -> int` | 单账户 |
| `net_worth` | `(repos, *, up_to) -> dict` | 净资产三件套 |
| `net_worth_detail` | `(repos, *, up_to) -> (accounts, balances, totals)` | 既要总额又要明细 |

原 8 处调用点现状（`grep -n "balances_service\."` 实测，正好 8 行）：

| 原位置 | 现状 |
| --- | --- |
| `services/state.py:51` `_balances()` | → `:57` `balances_service.account_balances(repos)` |
| `services/state.py:176` `balance_at()` | → `:177` `balances_service.balance_of(repos, account.id, up_to=day)` |
| `services/ledger.py:1358` `_balance_of()` | → `:1364` `balances_service.balance_of(...)`（`up_to` 有值时仍只取该账户流水省一次全表扫） |
| `services/closing.py:74` `_net_worth_at()` | → `:79` `balances_service.net_worth(repos, up_to=day)` |
| `routers/accounts.py:24` `_with_balances()` | → `:25` `balances_service.account_balances(repos)` |
| `routers/accounts.py:38` `get_account()` | → `:47` `balances_service.balance_of(...)`（原来的 `if account.is_system:` 分支已删掉） |
| `routers/accounts.py:78` `_balance_as_of()` | → `:81` `balances_service.balance_of(...)` |
| `routers/settings_stats.py:85` `net_worth()` | → `:90` `balances_service.net_worth_detail(repos)` |

> **改造含义**：「哪些科目需要从分录补余额」这条判据，现在只写在 `services/balances.py:53-54` 一处
> （`balances.update(journal_service.system_balances_minor(repos, as_of=up_to))`）。
> 收支科目入表后，只需让 `system_balances_minor` 的返回集合跟着收窄，**不用再逐个改 8 个地方**。

**遗留小尾巴（清理项，非阻塞）**：4 个文件仍 import 了已不再直接调用的 `compute_balances_minor` ——
`routers/accounts.py:11`、`services/state.py:17`、`services/closing.py:28`、`services/ledger.py:22`。
建议随本次改造一并删掉，否则下一个人会以为这里还在算余额。

### 7.3 必须同步修的冒烟断言（不然测试会「静默算错」）

`tests/smoke_test.py` 现在用 `nature != "liability"` 来当「资产」用。
（基线实测：临时 SQLite 库 + 独立端口跑出 **374 项通过 / 0 失败**；该文件静态 `check(` 调用点仅 234 处，
差额来自循环内展开的断言。）

> **两种跑法两个数字，不是笔误**：用 `LEDGER_DB_URL` 指临时库起服务 = **374 项**；
> 对着真实 `data/ledger.db` 跑 = **388 项**（多出 §16 那 14 条真写盘的断言）。
> 本文档后续一律以 **374（临时库基线）** 为准。

| 位置 | 现状 | 改造后 |
| --- | --- | --- |
| `:451-452` `_real()` | `not r["isSystem"]` | 收支科目 `is_system=False` → **它们会被算进「真实账户」** |
| `:456` / `:458` | `nature != "liability"` 当资产 | 收入 / 费用科目余额会被加进资产 → **断言静默算错** |
| `:476-477` | 同上，算 `tb_real_net` | 同上 |
| `:483-484` | 「净资产明细不含系统科目」用 `startswith("gl_")` | 收支科目 id 不是 `gl_` 开头 → 漏检 |
| `:490` | `counts.systemAccounts == 5` | 应改成 `== 3` |
| `docs/backend-architecture.md:189` | 文档写「`counts.systemAccounts` 恒为 5」 | 同步改 3 |
| `backend/app/domain/README.md:191` | 同一句话重复了一遍 | **一并同步**（第 1 版漏了这条） |
| `backend/tests/README.md:86` | 同样重复 | **一并同步** |

> **顺序要求：先把这些断言改成 `nature in ("asset","liability")` 的显式判据，再改业务代码。**
> 否则改造过程中测试会给出「通过」的假信号。

### 7.4 第 2 版新发现：3 个与改造无关的现存缺陷（建议先修）

这 3 条是**当前代码就有的问题**，实测于临时库（9 真实账户 + 5 系统科目）。

**根因都是同一个**：系统科目 `archived=False`（`services/seed.py:144`），
而多处「活跃账户」判据只写了 `not a.archived`，忘了 `not a.is_system`。

| # | 位置 | 现象 | 建议改法 |
| --- | --- | --- | --- |
| **N1** | `services/state.py:230` → `:298-345` `_build_todos` | 总览页 15 条待办里 5 条是系统科目，点进去 `GET /api/accounts/{gl_*}/recon-board` 返回 **400**（`:165-166` 明确拒绝系统科目）→ **死链** | `:230` 的 `active_accounts` 加 `and not a.is_system`；或在 `:314` 的循环头过滤 |
| **N2** | `services/state.py:272` `kpis.accountCount` | 用同一个 `active_accounts`（含系统科目）→ 14；同屏侧栏 `counts.accounts` = 9 | 同 N1 一处修好，两处都对 |
| **N3** | `domain/analytics.py:255-298` `group_structure` | 系统科目无 `group_id` → 全落进「未分组」，实测 **¥179,043.31**（= 64,352.50 + 91,567.30 + 23,123.51，逐分吻合）。**总览页与统计页两处都出现** | `:264` / `:280` 的成员过滤加 `and not getattr(a, "is_system", False)`。注意 `currency_distribution`（`:310`）与 `account_structure`（`:336`）**已经过滤了**，三兄弟里就漏了这一个 |

> **为什么必须现在修**：N1/N2/N3 修完，`_build_todos` / `accountCount` / `group_structure` 的过滤判据
> 就从 `is_system` 变成现成的「真实账户 = 非系统」—— 这正好是改造时要换的那批判据。
> 先修它们，等于把 §7.1 里的三行提前做掉，而且**当下就有用户可见的收益**（少 5 条死链、少一个幽灵桶）。

---

## 八、风险清单（每条写明「漏了会怎样」）

| # | 风险 | 漏掉的后果 |
| --- | --- | --- |
| R1 | `gl_income` / `gl_expense` 没退役，仍作对手腿 | 收入被记两遍（分类科目 + 汇总科目）。试算平衡**仍然平**，所以不报错，只是所有收入科目金额翻倍 |
| R2 | `compute_net_worth`（`domain/balances.py:120`）的判据没从 `is_system` 改到 nature | 收支科目余额被当成资产 / 负债计进净资产 → **净资产虚高 / 虚低，完全不报错** |
| R3 | `analytics` 三个结构函数漏改 nature 过滤 | 统计页「账户结构」「币种分布」、总览页「账户结构」里冒出「餐饮」「工资」。**其中 `group_structure` 现在还漏着 `is_system` 过滤（N3），它当下就在错** |
| R4 | `_build_todos` 漏过滤 | **今天已经发生**（N1）：5 个系统科目被当成待对账账户，链接点进去 400。改造后 23 个分类会再添 23 条 → 待办列表被彻底撑爆 |
| R5 | `entries_from_schedule`（`domain/closing.py:255` / `:258`）仍硬编码 `GL_INCOME` / `GL_EXPENSE` | 结账后各分类科目余额**不归零** → 试算平衡表永远挂着余额，且结转凭证借贷不平 |
| R6 | 冒烟断言没先修（§7.3） | 改造过程中测试给出假通过；`systemAccounts == 5` 必然失败但会被当成「改个数字」糊过去 |
| R7 | `_prepare_transaction` 只校验了「分类是不是分类科目」，没校验「账户是不是资金科目」 | API 层可把 `餐饮` 当账户记账 → 余额体系彻底乱 |
| R8 | 前端 `optAccounts` / `pickFxPair` 漏过滤 | 记账表单「账户」下拉里出现「餐饮」，用户选得进去，选完余额乱且**不报错** |
| R9 | 收支科目允许非本位币 | 分类构成里「餐饮」跨币种，与净资产 / 结账口径分叉 |
| R10 | 收支科目允许期初余额 | `_opening_entries` 会凭空生成一张「借 餐饮 / 贷 期初权益」的凭证 → 费用虚增 + 权益虚增 |
| R11 | `category_breakdown`（`domain/analytics.py:172-188`）被顺手改成「读科目余额」 | 科目余额是**交易日冻结汇率**口径，统计页是**当前中间价重估**口径 → 环形图与「支出合计」对不上（这条口径差异是设计如此，见 `backend-architecture.md` 第六节） |
| R12 | 删除分类用了硬删 | 历史流水的 `category` 指向不存在的账户 → 前端回退显示英文 code（不崩但很难看）；分类构成图会出现无主条目 |
| R13 | 只改了 `transactions.category`，漏了 `installment.category` 与导入路径 | 分期与导入的流水写成悬空分类 |
| R14 | `routers/reconciliations.py:33` 的硬编码 `{"credit","loan"}` 没改 | 对账列表的 `isLiability` 判据与项目其余部分不一致（既有重复实现，改造后错得更明显） |
| R15 | 加 `sort` 列没登记 `LIGHT_COLUMNS`（`db/engine.py:31-35`） | 老库启动直接 `no such column` |
| R16 | 未受保护的既有缺口：`_prepare_transaction` 不拦 `is_system` 账户 | 现在就能用 `POST /api/transactions` 直接往 `gl_expense` 记账（前端挡住了，接口没挡）。改造后有了白名单校验会顺带修掉，但**上线前值得实测确认一次** |
| R17 | 验证时用只读连接直读运行中的 WAL 库 | 读到陈旧帧 → 假失败（本项目已踩过） |
| **R18** | **前端 `isLiability`（`app.js:126-127`）没换源** | 后端一套 nature 类型轴、前端另一套 type 查表 → **改造后重新长出「两套体系」**，只是换了个地方 |
| **R19** | **`DB.accounts[0]` 当默认账户（`app.js:2698` / `:3278`）没管** | 收支科目若被排在数组前面，记账 / 分期表单的默认账户会静默变成「餐饮」 |

---

## 九、分期落地建议

### Phase 0 —— 先冻结语义（不写代码）

必须先把这六条写成契约，否则后面每一步都会回头返工：

1. **nature 是唯一类型轴**；`type` 降级为资产 / 负债的 UI 子类型（收支科目固定 `type="category"`）。
2. **收支科目一律本位币**；禁止期初余额；禁止作为 `account_id` / `to_account_id`；禁止对账。
3. **`category` 的值 = 收支科目的账户 id**（复用现有短码，零迁移）；**id 是真相，名称可改，删除降级为归档**。
4. **`gl_income` / `gl_expense` 退役**；`gl_fx` / `gl_equity` / `gl_closing` 保留为系统科目。
5. **净资产只计 `asset` 与 `liability`**（替换 `is_system` 判据）—— **前端也一样，`isLiability` 改读 `nature`**。
6. **「活跃账户」的判据统一写全**：`not archived and not is_system`。

### Phase 1 —— 修断言 + 修现存缺陷（**不改模型**，建议作为独立一次提交）

- 把冒烟断言里的 `nature != "liability"`、`isSystem`、`counts.systemAccounts == 5` 换成显式判据（§7.3）；
- 修 N1 / N2 / N3（§7.4）—— 三处都只是补一个 `not is_system` 条件；
- 顺手删掉 §7.2 末尾那 4 个死 import。
- **这一步单独跑一次全量冒烟，确认全绿再往下走。** 此时业务行为**不应该有任何变化**（除了待办少 5 条、结构图少一个幽灵桶）—— 这是最安全的基线。

> 第 1 版的 Phase 1 是「修断言 + 收口 8 处余额」，前者待做、后者已完成，故本版换成「修断言 + 修现存缺陷」。

### Phase 2 —— 建科目 + 切分录（核心）

- `CATEGORY_ACCOUNTS` + `_ensure_category_accounts()`（幂等，照 `seed._ensure_system_accounts` 的模式写）；
- `double_entry` 的 income / expense 对手腿换成 `tx.category`；
- `compute_balances_minor` 增加收支两条规则；`compute_net_worth` 换成 nature 判据；
- `SYSTEM_ACCOUNTS` 删两项；**`services/balances.py:53-54` 处收窄系统科目集合**（唯一入口，不用改 8 处）；
- `_prepare_transaction` 双向白名单校验；
- `analytics` 结构函数的 nature 过滤；
- **此时 `META.categories` 改为由账户合成** —— 前端应该完全无感。

### Phase 3 —— 结账与统计口径

- `closing.schedule` 按科目分桶、`entries_from_schedule` 按科目出行；
- 重点断言：**结账后每个收支科目余额逐分归零**，且结转凭证借贷平衡（这是 R5 的唯一防线）。

### Phase 4 —— 前端（约 12 行 + 1 张卡）

- `isFundingAcc` / `isCategoryAcc` 替换 §6.2 表里的 6 处 `!isSystemAcc`；
- `isLiability` 从 `a.type` 换到 `a.nature`（§6.3）；
- `DB.accounts[0]` 默认账户显式改成「第一个资金账户」；
- 设置页「分类与标签」加第 4 张卡「收支科目管理」，复用账户表单的简化版（名称 / 图标 / nature / 归档）；
- 账户页决定：是变成完整科目表（按 nature 分区），还是只留资金账户。

---

## 十、总体结论

| 问题 | 结论 |
| --- | --- |
| 这个设计怎么样？ | **方向正确，而且与本项目已有的 `Account.nature` 完全同源。** 你不是在引入新模式，而是在把「被折叠成一个汇总科目的对手腿」展开。 |
| 落地成本？ | **低。** 零新表、零新列（除非要 `sort`）、零数据迁移。改的是语义、出参和 6 个过滤判据 + 1 处余额出口。 |
| 「前端不变」呢？ | **能变到八成。** 分类链路（记账 / 流水 / 统计 / 总览）可以真·零改动；账户选择器、账户页、侧栏计数、总览待办这 4 类**必须过滤**，另外 `isLiability` 的判据来源也得换。完全不改前端的代价是**分类仍然不可编辑**。 |
| 最大的三个坑 | ① **退役 `gl_income` / `gl_expense`**（不退役 = 收入翻倍且不报错）；② **净资产判据从 `is_system` 换到 nature**（漏了 = 净资产悄悄算错）；③ **先修冒烟断言与 N1/N2/N3 再改代码**（否则测试给假信号，且当下就带着 3 个可见缺陷往下走）。 |
| 建议做法 | Phase 1（只修断言 + 修 3 个现存缺陷，零模型变化）→ Phase 2（建科目 + 切分录）→ Phase 3（结账）→ Phase 4（前端 12 行 + 1 张卡），**每一步都跑全量冒烟**。 |
| 工作量定性 | **中型改造**：跨领域层 / 服务层 / 契约层 / 接口层 + 前端约 12 行 + 冒烟断言。骨架（复式分录、汇兑损益、月末结账、对账、**余额收口**）**全部可直接复用**，不是重写。 |

---

## 附一、第 1 版 → 第 2 版的对照表

| 项 | 第 1 版 | 第 2 版 |
| --- | --- | --- |
| 余额口径 | 8 处复制粘贴，建议先收口 | **已收口**到 `services/balances.py` 一个出口 |
| `_transaction_count` 缺软删除条件 | 列为「顺手补的既有缺口」 | **已修复**（函数已删，改用 `usage_counts()`） |
| 死符号 | 多处存在 | **已清理**（约 20 个） |
| 前端要改 | 7 处过滤 | **9 处**（+`isLiability` 换源、+`DB.accounts[0]` 默认账户、+`:965` 分组求和） |
| 「前端不变」可达比例 | 85% | **八成**（多了 `isLiability` 这一条） |
| 现存缺陷 | 未评估 | **新增 §7.4（N1/N2/N3）**，含 5 处死链 |
| 冒烟断言计数 | 374 | 实测 **374 项通过 / 0 失败**（临时库基线）；静态 `check(` 仅 234 处，差额来自循环内展开。真库跑法另有 388 口径 |
| 行号 | 重构前 | **全部重校**（`state.py` / `accounts.py` / `analytics.py` / `reconciliations.py` / `contracts.py` 均有漂移） |
| 接口面 | 53 路径 / 76 操作 | **未变**（实测一致；记录时值。后续标的模型整改陆续新增 `GET /api/positions` 与 `/api/instrument-kinds`，**现为 56 / 81**） |
| `settings_stats._parse_date` | 本地私有函数 | 已成为 `core.deps.parse_date`（路由层唯一日期解析出口） |

## 附二、一句话版本

> 你的直觉对：**分类本来就是账户，只是它的对手科目被折叠成了「费用汇总」一个账户。**
> 但真正落地还得承认三件事 —— **`nature` 才是类型轴**（`type` 只是资产 / 负债的子类型，前端也不例外）、
> **收支科目不能有余额方向之外的任何账户属性**（不能有期初、不能跨币种、不能被选择为资金腿）、
> **退役 `gl_income` / `gl_expense`**（否则分类科目和汇总科目会一起记两遍，且试算平衡照样平）。
> 这三件补齐了，「分类 = 账户」就是一个能长期用的科目表；补不齐，它只是「换了个地方存那 23 个字符串」。
>
> 外加一句本版新增的：**动手之前先修掉那 3 个现存缺陷** ——
> 5 条点进去 400 的「待对账」待办、14 vs 9 的账户数、以及那个 ¥179,043.31 的幽灵「未分组」，
> 都不需要等这次改造，它们今天就在你的总览页上。
