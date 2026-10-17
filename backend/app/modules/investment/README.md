# 投资模块 · modules/investment

把原来「持仓」那一页升格成**按分组圈定范围**的投资视角：**持仓数据 / 现金 / 投资分析 /
收益率统计 / 年度分析 / 已实现损益 / 待实现损益**七个子标签。

它是 `modules/personal` 的**兄弟**，不是它的子包 —— 两个功能模块之间
**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，见
[模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。

---

## 职责边界

**做**
- 解析「投资范围」（设置里选的分组 ⇒ 命中的资金账户 ⇒ 派生的持仓）
- 把**既有出口**编排成 7 块读模型（`services/state.py` 的 `build_investment`）
- 资金流分类（投入 / 撤出 / 内部划转）与收益率，并用一条**恒等式**自证

**不做**
- ❌ **不新增任何数量或成本算法** —— 持仓数量 / 市值 / 已实现损益一律回
  `services/positions.py` 与 `domain/balances.py` 取，与账户详情页、试算平衡表同一出口
- ❌ **不写账本** —— 范围只是**视图**：改分组不得改动 `accounts` / `transactions`，
  净资产总额必须一分钱不变（冒烟有断言）
- ❌ **不自带 `routers/`** —— 接口 `GET /api/investment` 与
  `GET /api/investment/returns/series` 都写在核心 `app/routers/investment.py`，
  由 `main.py` 挂载（与个人模块同一条约定）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `domain/scope.py` | **`Scope`**（范围解析结果，`@dataclass`：`configured` / `group_ids` / `account_ids`（= 集合 **S**）/ `holding_codes`（= 集合 **H**）/ `accounts` / `excluded_holdings` / `stale_group_ids` / `out_of_scope_buys`）、**`resolve_scope(*, accounts, groups, setting, transactions, leaves=None)`** | **范围解析**（整个模块唯一的技术难点）。分组 ⇒ 资金账户叶子集 `S`；再由**买入流水的资金腿**派生持仓集合 `H`；输出被排除的持仓**及其原因** |
| `domain/returns.py` | **`classify_flows(transactions, account_ids, holding_ids, *, openings=())`** —— ⚠️ `S` 与 `H` **必须分开传**，合并成一个 `In` 就分不出「范围内的钱买范围内的票」（内部转换）与「范围外的钱买范围内的票」（外部流入），收益率会凭空变高；⚠️ **`openings`（账户期初余额）必须传** —— 它不是流水但**是钱**，漏掉它 `profit` 会把**本金读成收益**；**`summarize_returns(contributed, withdrawn, v_end, realized, unrealized, income, expense, gl_fx, opening_contributed=0)`**（累计收益率 + 恒等式自校验）、`reconcile` | 资金流分类表（投入 / 撤出 / 内部划转 / 收益 / 费用 / 汇兑 / **期初建账**）+ 收益率 + `reconcile` 恒等式 |
| `services/state.py` | **`build_investment(repos)`** —— 把上述两块与核心出口拼成 7 块 JSON；**`_scope_returns_inputs(*, accounts, accounts_by_id, txs, scope, to_base)`** —— 收益率**两条路径共用的输入**（`H` / `S ∪ H` / 期初 / 现金流序列），存在的唯一理由是「顶部的 KPI」与「下面的明细表」是**两个接口**、不能各算一套口径；**`_window_rows(*, ..., timeline, lo, hi)`** —— **逐期回放的唯一出口**（收益率明细表与年度分析共用，`periodProfit` / `periodRate` 的定义只写一份）；**`build_returns_table(repos, *, grain, page, size, end_date=None)`** —— **收益率明细表**的分页读模型；**`build_annual_summary(*, ..., end_date)`** —— **年度分析**（逐年一行，本年截至今天）；`_portfolio_value_at` / `build_value_series`（逐期回放估值） | 7 块读模型 + 收益率明细表（分页）+ 年度分析 |

### 为什么持仓归属要「由流水派生」

持仓科目**没有 `group_id`**：`ledger._resolve_instrument_account()` 建它时只写
`parent_id=ROOT_ASSET` + `meta_data.holding`，用户也没有创建 / 编辑 / 删除入口。
而且持仓是「一码一科目」—— 同一只票从招行买一半、从支付宝买一半，账上是**同一条腿**。

所以「只有分组中的账户才纳入」对持仓科目**无法直接执行**。这里的做法是复用既有唯一出口
`domain.balances.fund_account_id`（买入取 `account_id`、卖出取 `to_account_id`），
把「经由本账户买卖过的标的」从单账户泛化成账户集合 `S`。

归属规则固化为 `HOLDING_RULE = "any"`（任一买入腿在 `S` 内 ⇒ 整仓纳入），**不做成设置项**：
`all` 会让「从日常卡顺手补一手」导致整只票从投资页消失（用户会当 bug），
`first` 会让编辑首笔买入改变归属。**绝不按金额切分持仓** —— 成本账本按持仓科目建键、
按全量流水回放，子集回放会把卖出成本算成 0 且不报错。

`any` 的代价是范围外的钱会「搭便车」进来，所以每个持仓同时算
`outOfScopeBuyCount` / `outOfScopeBuyBase` 供界面披露 —— **披露，而不是静默**。

### 为什么账户期初余额要算作「投入」

账户的初始余额（`accounts.initial_balance_minor`）**不是一笔流水** —— `transactions`
表里没有对应记录，它只在 `domain.double_entry._opening_entries` 里生成一张
`source_type="initial"` 的期初建账凭证。但 `compute_balances_minor` 把它当**余额起点**，
所以它**在 `v_end` 里**。

于是「遍历流水」的算法看得见钱的去向、看不见钱的来路：`contributed` 里没有它、
`v_end` 里有它，`profit = V_end + withdrawn − contributed` 就**把最初本金读成了累计收益**。
用户看到的现象是：建户时设 1 万初始余额、什么都不做，界面上凭空赚 1 万；
再转 5000 进来，分母只有 5000、分子 10000，**收益率算出 200%**（真实是 0%）。

所以它是**投入**（外部注入），由 `state._opening_flows()` 折算后喂给分类器：

* 折算走 `state.to_base`（= `domain.balances.net_worth_value`），与 `v_end` 里的现金
  **同一出口、同一中间价** ⇒ 两者增量恒等、在 `profit` 里精确抵消。
  因此这里**不需要**判断 `nature` —— 多一套符号规则就多一处会漂的口径；
* 归属日 = `min(账户创建日, 该账户最早一笔流水日)`。它只影响 `xirr` / `twr`；
  只取创建日会让「导入早于建户的历史流水」把期初挤到流水**之后**，
  只取流水日则对「刚建户、还没记过流水」的账户取不到日期 —— 而那正是用户
  刚设完初始余额就去看收益率的那一刻；
* `openingContributed` 会随 `returns` 一起返回，前端在「累计投入」下面写一行
  构成（期初 X + 转入 Y）—— 这笔钱不在任何转账里，**必须让用户看得见来路**。

> 顺带堵掉一个退化：`xirr` 在**全部现金流落在同一天**时返回 `None`。原先它会
> 「收敛」到区间中点 `49.5`（= 4950%），因为所有 `days` 都是 0 时 NPV 恒等于 0、
> 第一次迭代就命中容差。触发条件一点都不罕见：今天建户、今天设期初、今天看收益率。

### 恒等式（正确性的总闸）

```
profit == realized + unrealized + income − expense − gl_fx
```

`returns.reconcile` 每次都算，容差 `0.01`。冒烟断言它 `balanced is True`。
**它真的抓到过 bug**：

1. 早期实现把「范围外账户买入范围内的票」当成「不在范围内 ⇒ 直接忽略」，
   于是那笔钱进得了组合却进不了账，恒等式 gap 立刻变成 1000；
2. 账户**期初余额**没算进投入时，gap 恰好等于那笔期初（且 `balanced=False`）——
   两次都是靠这条不变式定位的，不是靠读代码。

### 收益率明细表：为什么它是**唯一**拆出来的子路径

`services/state.py` 的 docstring 里写着一条**反悔条件**：
「实测首屏（1000 笔流水 + 200 只标的）超过 300ms，再把 `positions` / `cash` /
`analysis` / `returns` 拆成子路径」。触发它的就是这张表 —— 但它**不是**「7 块之一」，
而是**同一块的分页明细**：

| | 聚合接口 `GET /api/investment` | 明细表 `GET /api/investment/returns/series` |
| --- | --- | --- |
| 粒度 | 7 块一次给全（切换子标签不打网络） | `grain=day\|month\|year` × `page` × `size`（默认 50，上限 200） |
| 重的部分 | 净值曲线最多 120 个采样点（**有上限**） | **每页只回放 `size + 1` 个日期** |
| 为什么不能合并 | —— | 逐日展开上千行，**每行都要独立回放一次估值**；全量算完再切片，分页就只省了前端渲染 |

所以聚合接口本身**语义没变**（仍然一次给全 7 块），只是 KPI 旁边那张表另走一个口子。
「每页只回放 `size + 1` 个日期」是关键：翻到第 30 页的耗时与第 1 页相同，
不随账本变长而变慢。

口径层面有一条硬约束：**明细表最新一行（今天）的「期末资产 / 累计投入 / 累计收益」
必须与页面顶部 KPI 卡片逐字相同**。这靠 `_scope_returns_inputs` + `_portfolio_value_at`
两个共用出口保证，冒烟与 e2e 各钉了一条断言 —— 一旦有人给明细表写第二套算法，
这两条会立刻红。

几个刻意的取舍：

* **`periodProfit` 不是「两个累计值相减」**：`profit(t) − profit(t−1) = ΔV + ΔW − ΔC`，
  展开后正好是「剔掉期间内出入金之后剩下的本期投资损益」—— 逐日粒度下它就是当日盈亏。
* **`periodRate` 的分母取上期末的组合价值**（期初资产），**没有**剔除期间内出入金的
  时点影响（那需要 Modified Dietz 或每个现金流时点的市值快照）。逐日下可忽略，
  月 / 年下会偏大或偏小 —— 界面上有一句专门的说明，不藏。
* **`items` 倒序**（最新在前）：翻到第一页就看到最近的表现。代价是「累计」那几列
  在表里从大到小排列 —— 那是视图问题，数据没倒。
* **`page` 越界夹取；`grain` 非法与 `size` 超限都是 422**：从「逐日第 30 页」切到「逐年」
  只剩 1 页时，用户要的是回落而不是白屏（`build_returns_table` 开头那两行夹取）；
  但 `grain` 是**有限枚举**，路由层的 `Query(pattern=…)` 先一步挡掉（`grain=week` ⇒ 422，
  冒烟有断言），服务层那句兜底因此只在直接调服务层时才有意义；`size` 不封顶就等于留了
  一个「一次要回全部明细」的后门（`size=9999` ⇒ 422），那正是分页要防的事。
* **空范围 ⇒ 空表**（`total=0` / `pages=0`），既不报错、也**绝不**把全账本倒出来。

### 年度分析：为什么它不是「第二套口径」

`GET /api/investment` 的第 7 块 `annual` —— **逐年一行**；本年没走完就**截至今天**
（行里 `partial=true`，界面标「未走完」）。它要回答的是「今年到现在赚了多少」，
而不是等 12-31 之后才有数。

它与「收益率统计 · 逐年」是**同一份计算、两种呈现**：两者共用 `_window_rows`
（`periodProfit` / `periodRate` 的定义只写在那里一份），所以「年末资产 / 累计投入 /
累计收益」在两张表里**必然逐字相同**。年度分析在此之上补的是：

* **当年增量** —— 当年投入 / 当年撤出 / 当年收益 / 当年收益率（相邻两年的累计值之差）；
* **跨年对比** —— 正负年份计数、最佳 / 最差年份、年均收益（累计收益 ÷ 年数，算术平均）。

「相邻期之差」这类算法在**首期**没有基准点。`_window_rows` 在 `lo == 0` 时给 `None`
（组合开始之前既没有资产也没有收益，硬取一个 0 会让首期凭空赚一笔或亏一笔，
而那取决于期初余额的日期怎么算 —— 一个连用户都说不清的边界），
年度分析则对首年**另有明确定义**：

| | 首年 | 其余年份 |
| --- | --- | --- |
| 当年收益 | = 年末累计收益（组合开始前累计按定义是 0） | = 年末累计收益 − 上年末累计收益 |
| 当年收益率的分母（`rateBasis`） | **累计投入**（含账户期初余额 —— 那是首年的全部本金） | **上期末资产**（`prevValue`） |

两种分母**不能横向比较**，所以「最佳 / 最差年份」按**收益金额**排；界面在首年那一行
单独写一句「以累计投入为分母」—— 披露，而不是抹平。

**不分页**：逐年只有几十行（账本再长也是人一生的年数），一次算完传完比引入分页参数
更简单，也不违背「按页取数」的初衷 —— 那条规矩针对的是**逐日**展开的上千行，
这里每年只回放一次估值。

口径一致性由两条断言锁住（都在冒烟）：`annual.totals.totalProfit` 必须等于
`returns.profit`；`annual` 最新一行必须等于 `returns/series?grain=year` 的最新一行。

---

## 关停（这是需求，不是彩蛋）

「哪些模块开着」有**两个同时被尊重**的入口：

| 入口 | 谁用 | 生效时机 |
| --- | --- | --- |
| 设置页 → **模块管理**（`GET` / `PUT /api/modules`） | 最终用户 | **立即**（运行期挂载 / 卸载路由） |
| `config/config.yaml` 的 `modules.investment` | 部署者 | **进程启动时**（手改文件后必须重启） |

环境变量 `LEDGER_MODULES_INVESTMENT=false` 优先级最高（环境变量 > 文件 > 代码默认）；
被它接管时设置页的开关会禁用并说明原因（写了重启后也会被覆盖）。
缺省 **`True`** —— 老配置文件没有 `modules:` 段时模块照常启用，绝不能让升级把模块弄消失。

四道闸**必须同时落**，缺一道就是「看起来关了、其实还在」的半关停：

| # | 闸 | 位置 |
| --- | --- | --- |
| 1 | 后端**不注册**路由（404，不是 500） | `main.py` 的 `module_runtime.bind(...)` 白名单 + `if modules_enabled("investment")`；运行期由 `core/modules_runtime.py` 摘除 / 插回 |
| 2 | 侧栏菜单**不渲染** | 前端 `catalog.js` 的 `VIEWS`（`meta.modules.investment` 为假时过滤） |
| 3 | 路由 `guard` + `fallback`（老收藏不白屏） | `registry.js` 的 `VIEW_RENDERERS` |
| 4 | 设置页**不出现**「投资」标签 | `SETTINGS_TABS` |

**关停不删数据、不清配置** —— 重新开启后已选分组原样还在，否则关停就变成惩罚。

### 关停演练（改完这一块请照跑一遍）

```bash
# 同一份临时库，分三次起服务
D="C:/Users/admin/AppData/Local/Temp/inv_switch/ledger.db"   # 换成新目录

# ① 开启态：建分组 → 选进投资范围 → 接口 200
LEDGER_DB_URL="sqlite+pysqlite:///$D" python -u run.py --port 8879
curl -X PATCH localhost:8879/api/settings -H 'Content-Type: application/json' \
     -d '{"investmentGroupIds":["<gid>"]}'
curl -o /dev/null -w '%{http_code}\n' localhost:8879/api/investment     # 200

# ② 关停态：同一份库，只加一个环境变量
LEDGER_DB_URL="sqlite+pysqlite:///$D" LEDGER_MODULES_INVESTMENT=false \
  python -u run.py --port 8880
curl -o /dev/null -w '%{http_code}\n' localhost:8880/api/investment     # 404（不是 500）
curl -s localhost:8880/api/meta | ... modules.investment == false
curl -s localhost:8880/api/settings | ... investmentGroupIds 原样还在

# ③ 再开回来：不传环境变量，接口恢复、配置还在
LEDGER_DB_URL="sqlite+pysqlite:///$D" python -u run.py --port 8881
curl -o /dev/null -w '%{http_code}\n' localhost:8881/api/investment     # 200
```

> ⚠️ 关停态下 `/openapi.json` 少**两条**路径（160 → 158），所以 `check_doc_counts` 的
> 接口计数**固定按开启态断言**。别为了让它好过而把路由改成恒定注册 ——
> 那是牺牲需求语义换脚本方便。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一个子标签 | 后端 `services/state.py` 加一块（能复用 `_window_rows` 就别自己回放估值）；前端 `views/investment/*.js` 加一个文件 + `INVESTMENT_TABS`（**会让「前端 js 模块数」漂移**，见 `check_doc_counts`） |
| 改归属规则 | `domain/scope.py` 的 `HOLDING_RULE` —— ⚠️ 见上面「为什么不做成设置项」 |
| 改「什么算投入」 | `domain/returns.py` 的资金流分类表 —— 改完**恒等式断言会立刻告诉你对不对** |
| 加一个可关停模块 | `core/config.py::MODULES` 加一张卡（**唯一清单**，`_DEFAULTS["modules"]` / 设置页 / 关停文案都从它长出来）+ `setup.cfg` 的 `modules-no-cross` 列表 + `config.yaml` + `main.py` 的 `module_runtime.bind` + 前端四道闸 |
