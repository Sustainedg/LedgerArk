# 系统架构：历史流水变动后的增量重算

| 项 | 内容 |
| --- | --- |
| 文档状态 | 已定稿（技术设计基线） |
| 依据 | PRD《历史数据变动后的增量重算》v1.0（已确认，`prd.md`） |
| 跟踪事项 | NIH-109（父）/ NIH-110（本设计） |
| 负责 | 首席架构师（CTO） |
| 更新日期 | 2026-11-06 |
| 适用范围 | 后端账务内核（`backend/app/{core,db,domain,repositories,services,schemas,routers}`）与前端展示口径 |

> **本文只做技术设计，不含业务代码。** 业务规则以已定稿 PRD 为准；本文任何一处与 PRD
> 冲突，以 PRD 为准并回退本文。需要改动业务规则的，先反馈 CEO（coco-CEO）由老板拍板。
>
> **验收底线（不可协商）：** 同一份业务数据下，增量重算结果与全量重算结果**逐项一致**
> —— 余额、损益、净资产、结账结果、试算平衡与各类报表。

---

## 一、现状基线：为什么今天只能全量重算

### 1.1 唯一的重算入口

后端所有改变账务事实的写操作，都以**同一个函数**收尾：

- `backend/app/services/journaling.py:14` `rebuild_journal(repos)`
  —— 先 `repos.journal.clear_lines()` 清空本作用域的全部分录，再用纯函数
  `domain.double_entry.build_journal`（`backend/app/domain/double_entry.py:425`）
  基于**全部** `transactions` + `accounts` + 设置 + 已结账期间重建。

全仓 `rebuild_journal` / `_rebuild_journal` **提及 80 处（含导入与注释）、实际调用点 40+ 处**，散布在
`services/`（transactions / plans / closing / backup / ledger_maintenance）与
`modules/`（installment / depreciation / income_share / recurring / enterprise vouchers /
personal）。这就是 PRD 里「改一笔很多年前的账 → 整本账从头重算」的机制根源。

### 1.2 四条**顺序依赖**链（为什么不能「从中间开始算」）

增量重算的技术难点不在「删掉多余的分录」，而在于：**中间期间的结果依赖它之前全部期间
的累计状态**。现状有四条链具备这个性质，全部实测过：

| # | 依赖链 | 实现位置 | 累计状态 |
| --- | --- | --- | --- |
| ① | 持仓成本结转 | `domain/cost_basis.py:208 sell_costs` / `:156 _replay` | 每个标的的**在库批号与剩余成本**，按 `日期 → 创建时间 → id`（`:140 _order_key`）回放整段买卖历史 |
| ② | 月末结转损益 | `domain/closing.py:113 schedule` / `:421 closing_entries` | **跨期累计未结转损益桶**（`pending`：逐损益科目 + 汇兑损益），每遇一个已结账期间结转并清零 |
| ③ | 账户余额 | `domain/balances.py compute_balances_minor` + `services/journal.py:49 account_balances_minor` | 真实账户按流水累加；收入 / 支出 / 权益 / 汇兑等科目**由分录反推** |
| ④ | 报表与净资产 | `services/state.py build_state` / `services/balances.py` / `modules/*/domain` | 全部由 ①②③ 派生，无独立状态 |

**结论：** 若要在 6 月恢复重算，必须先知道「5 月末」的 ①②③ 状态。没有这个边界状态，
任何「从 6 月开始」的实现都只能靠把 1–5 月**再算一遍**来获得它 —— 那正是现状的耗时。
因此增量重算在架构上等价于引入一个新概念：**边界快照（Checkpoint）**（见第五章）。

### 1.3 现状里已经具备的两块地基

- **派生逻辑已是纯函数、零 IO**：`build_journal` / `schedule` / `sell_costs` 只依赖入参，
  可单测、可重放。这是本方案能在不重写算法的前提下做增量化的前提。
- **唯一的封存守卫**：`services/closing.py:42 assert_period_open`，是全项目「改动某一天账务」
  的统一闸门（实测 17 处调用）。已结账月份保护因此有现成的单一入口，不需要新建。

---

## 二、总体设计

### 2.1 一条不可让步的原则：**增量是全量的特例，不是第二条路径**

> **绝不新建第二套重算算法。**

任何「增量一套代码 + 全量另一套代码」的方案，都必然在某个未覆盖的分支上与全量分叉，
而分叉的表现是**静默算错**（不报错、不崩溃，余额悄悄对不上）—— 这直接违反验收底线，
也违反 DRY。本设计的做法是：

```
全量重算  ==  增量重算(fromPeriod = 账本首期, checkpoint = 空)
```

即：把重算实现成**一个**函数 `recompute(repos, scope)`，全量只是它的一种入参。
这样「逐项一致」不是靠人工比对维持的约定，而是**结构上无法不同**。

### 2.2 三段式流水线

```
                ┌──────────────────────────────────────────────┐
写操作 ──▶ ① 判定 Resolve ──▶ ② 执行 Apply ──▶ ③ 校验 Verify ──▶ 出参（含重算范围）
（临时写入）   纯函数、零 IO      分段重放 + 边界快照    缝不变量 + 自平
                    │                  │                    │
                    ▼                  ▼                    ▼
              RecomputeScope      重放 [from..to]       失败 ⇒ 整体回退
```

| 段 | 职责 | 分层落点 | 是否纯函数 |
| --- | --- | --- | --- |
| ① 判定 | 触发分类 + 影响起点/终点 + 关联展开 + 全量识别 | `domain/recompute.py`（新增） | ✅ 零 IO |
| ② 执行 | 取边界快照 → 区间删除 → 逐期间前推 → 写回 → 推进水位 | `services/recompute.py`（新增） | ❌ 经仓储落库 |
| ③ 校验 | 缝连续 / 借贷自平 / 封存期间结转不变 / 净资产恒等 | `domain/recompute.py`（纯校验）+ `services/`（取材） | 校验判定 ✅ 纯 |
| 边界快照 | 期间末累计状态的**派生缓存** | `domain/checkpoint.py`（新增，纯）+ `repositories/` + `db/models.py` | 算术 ✅ 纯 |

### 2.3 分层落点（严格遵守既有单向依赖）

| 层 | 新增 / 改动 | 说明 |
| --- | --- | --- |
| `db/` | 新表 `recompute_checkpoints` + alembic 迁移 | 只加表，**不改任何既有列语义** |
| `repositories/` | 新仓储 `RecomputeCheckpointRepository`，挂到 `Repositories` 门面 | 声明 `user_scoped` / `ledger_scoped`；全项目唯一读写入口 |
| `domain/` | `recompute.py`（判定 + 段规划 + 缝校验）、`checkpoint.py`（快照算术 + 口径指纹） | **零 IO、零框架**；只 import 标准库与 `domain` 内部 |
| `services/` | `recompute.py`（编排）；`journaling.rebuild_journal` 收口为兼容壳 | 对外端口保持 `rebuild_journal(repos)` 不变，避免 40+ 处调用点同时改 |
| `schemas/` | `RecomputeScope` / `RecomputeReport` 契约 + `__init__.py` 登记 | 未登记 = 等于没写（既有纪律） |
| `routers/` | 既有写接口出参加 `recompute` 信封；**不新建路由文件**，诊断接口挂 `routers/ledgers.py` | router 保持薄：解析 → 调 service → 返回 |
| `modules/` | 各模块写路径改为显式传 scope | 模块只依赖核心六层，不横穿 |

> `domain/recompute.py` 必须能只用「一份变更描述 + 一份期间表」算出结果 —— 这样
> PRD 的 AC-1…AC-5 全部可以写成**秒级纯函数单测**，不碰库、不起服务。

### 2.4 数据流（一次改账的完整链路）

```
PATCH /api/transactions/{id}
  └─ services/transactions.update_transaction
       ├─ 合并原值 → _prepare_transaction（换算）
       ├─ closing.assert_period_open(repos, 原.date, 新.date)   ← 封存守卫（先于一切）
       ├─ repos.transactions.update(...)                        ← 临时写入（同事务）
       └─ journaling.rebuild_journal(repos, scope=...)          ← 收口为 recompute
            └─ services/recompute.recompute(repos, scope)
                 ├─ 判定：date 对(原,新) → fromPeriod=更早月；to=最新账务期间
                 ├─ 若 fromPeriod 落在已结账区间之前且无有效快照 → 升级为 GLOBAL
                 ├─ 读 fromPeriod-1 的边界快照（或从更早的有效快照前推）
                 ├─ 删除 [fromPeriod, toPeriod] 内的派生行
                 ├─ 逐期间重放（复用 build_journal / schedule / sell_costs）
                 ├─ 写回凭证 + 结转，写回新边界快照
                 └─ 校验缝不变量；失败 ⇒ 抛错 ⇒ 整个请求事务回滚
  └─ 返回 { ...原出参, "recompute": RecomputeReport }
```

---

## 三、触发条件（Trigger）

### 3.1 触发分类三问

任何写操作在落库后、重算前，必须回答：

1. **它改的是「业务事实」还是「纯展示偏好」？** 纯偏好（导航顺序、主题、壁纸）**不触发**
   重算 —— 现状已如此，不得回退。
2. **它改变了派生物的入参吗？** 入参 = `transactions` / `accounts`（含期初与科目结构）/
   `settings`（base_currency、cost_method）/ `closings` / `fx_rates`（历史中间价）/
   `instrument_kinds` / `voucher_lines`。命中任一 ⇒ 触发。
3. **影响有无可靠边界？** 有 ⇒ `LOCAL`；无 ⇒ `GLOBAL`（见 3.4）。

### 3.2 触发源清单（按影响级别）

| 触发源 | 代表写操作 | 期望级别 |
| --- | --- | --- |
| 单笔流水新增 / 修改 / 删除 / 恢复 | `transactions.create/update/delete/restore` | `LOCAL` |
| 批量流水删除 / 恢复 / 批量改 | `transactions.batch_*` | `LOCAL`（整批取最小） |
| 关联业务 | 分期 / 折旧 / 收入分摊 / 定期交易的生成与撤销 | `LOCAL`（整组取最小） |
| 借贷记账凭证 | `modules/enterprise/services/vouchers.py` | `LOCAL`（按凭证行科目判定） |
| 账户期初余额 / 科目结构 | `ledger.update_account` 等 | `GLOBAL`（改变全部历史口径） |
| 基准币种 | `ledger.update_settings` | `GLOBAL` |
| 成本结转方法 | `update_settings.cost_method` | `GLOBAL` |
| 历史汇率 / 中间价改写 | `fx_rates` 写入口 | `GLOBAL` |
| 月末结账 / 反结账 | `closing.close` / `closing.reopen` | `LOCAL`（from = 该期间） |
| 整本导入 / 重置 / 清空 | `ledger_maintenance` / `backup` | `GLOBAL` |
| 人工诊断 | 新增的全量重算接口 | `GLOBAL`（原因码 `maintenance_forced`） |

### 3.3 影响级别枚举

```
RecomputeKind = LOCAL | GLOBAL
```

- `LOCAL`：`[fromPeriod, toPeriod]` 一段连续期间。
- `GLOBAL`：`fromPeriod = 账本首期`，必须携带**原因码**（见 4.5）并明确提示。

### 3.4 失败安全（fail-closed）

> **无法可靠界定影响边界时，一律 `GLOBAL`，不得猜一个更短的区间。**

这条是 PRD P1 的硬要求，也是本设计的防御性默认值。判定函数遇到以下任一情况直接升级：

- 变更描述缺失（调用点没传 scope，且不在允许的 `GLOBAL` 常量清单内）；
- 关联关系无法完整展开（外键悬空、`SET NULL` 孤儿流水）；
- 边界快照缺失 / 失效且无法前推到更早的有效快照；
- 触发类型不在已知登记表内（新增业务类型尚未登记影响规则）。

**反面示例（必须避免）：** 因为「拿不准」就默认按最小的那一笔流水重算 —— 表现是范围提示
看着合理、结果却少了几个月的修正，且不报错。宁可多算，不可少算。

---

## 四、影响范围判定（Resolve）

### 4.1 纯函数契约

```
domain/recompute.py

def resolve_scope(changes: ChangeSet, periods: PeriodTable) -> RecomputeScope
```

- `ChangeSet`：本次操作产生的变更描述集合，每项至少含
  `kind`（create/update/delete/restore/close/reopen/global）、
  `before_period`、`after_period`、`linkage`（关联组键）、`global_reason`（可选）。
- `PeriodTable`：账本的期间事实（首期、各期间是否有流水、已结账期间集合、最新期间）。
- 返回 `RecomputeScope`（4.7）。**不读库、不看当前时间、不看调用者**。

### 4.2 影响起点 `fromPeriod`

按 PRD 逐条落地：

| 场景 | `fromPeriod` | PRD 出处 |
| --- | --- | --- |
| 改金额 / 类别 / 账户 / 币种，日期不变 | 该流水所在月 | AC-2 末条 |
| 日期从 7 月改到 6 月 | **6 月**（原 7 月与新 6 月取更早） | AC-2 |
| 日期从 5 月改到 6 月 | **5 月**（原 5 月已受影响） | AC-2 |
| 日期从 6 月改到 8 月 | **6 月**（新 8 月由 `toPeriod` 兜住） | AC-2 |
| 删除 6 月流水 | 6 月 | AC-3 |
| 批量跨 4 / 6 / 9 月 | **4 月**（整批取最小） | AC-3 |
| 关联业务多笔流水 | **组内所有受影响流水月份的最小值** | AC-4 |

> **判定式：** `fromPeriod = min(⋃ 每项变更 {before_period, after_period} ⋃ 关联组成员期间)`。
> 「原日期与新日期都算影响」在实现上就是**同时收集 before / after**，不区分方向。
> 删除类变更没有 `after_period`，恢复类没有 `before_period`，取存在的那个。

### 4.3 影响终点 `toPeriod`

```
toPeriod = max( max(全部流水所在月), max(已结账期间) )
```

PRD 要求「至少覆盖最新流水月份和最新已结账月份；若其后仍有报表需要呈现或依赖累计结果，
则一并覆盖到该期间」。现状下报表与净资产均由流水派生的累计余额呈现，**不存在「无流水却
需要独立重算的期间」**；因此上式即完备。若将来出现依赖空期间的派生物（例如按期间快照
落库的报表缓存），必须通过 `PeriodTable.latest_derived_period` 登记后并入 `max(...)`——
**不允许在业务代码里悄悄改长或改短终点**。

> 注意：`toPeriod` 取的是「全局最新」，不是「受影响流水的最新月」。改 6 月的数据必须
> 把 6 月之后所有月的余额承接算下去，否则出现「新月份结果已增加、后续月份未承接」。

### 4.4 关联业务展开

判定函数按**关联组键**把变更集合扩成闭包，组内任何一笔变动都提升整组：

| 关联类型 | 组键 | 依据 |
| --- | --- | --- |
| 分期 / 折旧 | `installment_id` + `period_index` / `installment_leg` | `db/models.py:666` `Transaction` 列 |
| 收入分摊 | `income_share_id` | 同上（收款 / 摊销 / 退款三型同组） |
| 定期交易 | `recurring_id` | 同上 |
| 转账 / 换汇 / 买卖 | `account_id ↔ to_account_id` 双腿属**同一笔**流水 | 一笔流水一张凭证，天然同组 |
| 企业借贷凭证 | 同一 `transaction` 的 `voucher_lines` 全部腿 | `db/models.py` `journal_*` 说明 |

展开规则：对变更集合中每一笔流水，取其组键 → 拉出该组全部流水 → 并入 `ChangeSet`
（`before/after` 均取其 `date` 所属月）。递归一次即可（组键本身不产生新组键）。

### 4.5 全局口径变更白名单与原因码

| 原因码 | 触发 | 为什么必然全量 |
| --- | --- | --- |
| `base_currency_changed` | 基准币种变更 | 所有历史行情的折算基准变了 |
| `cost_method_changed` | 成本结转方法变更（wavg ⇄ fifo） | `cost_basis` 回放结果全体改变 |
| `opening_balance_changed` | 账户期初余额 / 期初建账变动 | 期初凭证影响其后全部余额 |
| `account_structure_changed` | 科目树 / 父科目 / 科目性质变动 | 历史归集口径改变 |
| `fx_rate_changed` | 历史中间价被改写 | 历史折算与汇兑损益全体改变 |
| `boundary_unresolvable` | 无法可靠界定边界（3.4） | 失败安全 |
| `checkpoint_invalid` | 快照失效且无法前推 | 无可用恢复点 |
| `maintenance_forced` | 人工全量重算 | 兜底修复（PRD P2） |

**闭集约束：** 新增全量原因必须同时改这张表 + `schemas/contracts.py` 的枚举 + 前端文案，
三处缺一即拒绝合并（由测试断言）。

### 4.6 与已结账月份的关系

- 判定**在封存守卫之后**运行。`assert_period_open` 先挡住「改动已结账月份」的写操作
  （PRD：已结账月份必须先反结账）。
- **不因为跨过已结账期间就升级为 `GLOBAL`**：重算区间落在已结账期间内是允许的，前提是
  该期间的结转结果**被逐分复现**（由第六章缝不变量 ③ 保证）。
- 反结账（`closing.reopen`）是 `LOCAL`，`fromPeriod = 被反结账的期间`：该期结转凭证被撤销，
  其后期间随之承接（PRD AC-6）。

### 4.7 判定结果结构 `RecomputeScope`

契约（`schemas/contracts.py`）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `kind` | `"local" \| "global"` | 影响级别 |
| `fromPeriod` | `YYYY-MM` | 起点（含） |
| `toPeriod` | `YYYY-MM` | 终点（含）；`kind=global` 时为最新期间 |
| `reason` | 字符串枚举 | 面向用户的原因码（4.5）；`local` 时为 `tx_changed` 等业务码 |
| `triggers` | 字符串数组 | 命中的触发源（3.2），用于日志与诊断 |
| `affectedPeriods` | 字符串数组（可选） | 判定中直接命中的期间，供前端说明 |
| `checkpoint` | `{period, status}` | 实际使用的边界快照与状态（`valid`/`rebuilt`/`absent`） |

### 4.8 PRD 验收标准 → 判定用例（判定正确性由纯函数单测锁死）

| PRD | 判定输入 | 期望输出 |
| --- | --- | --- |
| AC-1 | 6 月改金额，未改日期 | `local 6月..最新` |
| AC-2 | 7→6 / 5→6 / 6→8 / 只改字段 | `6月..` / `5月..` / `6月..` / 原月.. |
| AC-3 | 删除 6 月 / 批量 4,6,9 月 | `6月..` / `4月..` |
| AC-4 | 分期组跨 3,4,5 月，改其中 5 月一笔 | `3月..` |
| AC-5 | `base_currency` / `cost_method` / 期初 | `global` + 对应原因码 |
| 失败安全 | 触发源未登记 / 快照缺失 | `global` + `boundary_unresolvable` / `checkpoint_invalid` |

---

## 五、重算执行（Apply）

### 5.1 边界快照（Checkpoint）—— 本方案的核心新增概念

**定义：** 某期间 `P` 期末，重算在第 `P+1` 期恢复时所需的全部累计状态。

**为什么必须有：** 见 1.2。没有它，「从 6 月开始」在数学上无法成立。

**取用规则（按优先级）：**

1. 取 `fromPeriod - 1` 期期末的有效快照 → 直接前推；
2. 否则取**更早的**最近一个有效快照，前推到 `fromPeriod - 1`（多算一段，仍然只算到需要为止）；
3. 都没有 → 从账本首期开始（退化为全量）。

### 5.2 快照内容

| 段 | 内容 | 对应依赖链 |
| --- | --- | --- |
| `lots` | 每个标的的在库批号与剩余成本（`cost_basis._replay` 的终态） | ① |
| `pendingPnl` | 跨期累计未结转损益桶：逐损益科目发生额 + 汇兑损益（`closing.schedule` 的 `pending`） | ② |
| `balances` | 各账户期末余额（交易法 + 分录法两种口径分别留） | ③ |
| `watermark` | 截至该期末的已结账期间集合 | ②③ |
| `fingerprint` | 口径指纹：`base_currency` / `cost_method` / 科目集合摘要 / 汇率数据版本 | 全球失效判据 |
| `algVersion` | 重算算法版本号 | 纯函数逻辑变更即失效 |

> **`balances` 段是可选项**：即便不存，也能由 ①② 前推得到；存它是为了**缝不变量 ②**
> 的独立比对（两边都算，对得上才认）。

### 5.3 段重放流程

```
recompute(repos, scope):
  if scope.kind == GLOBAL:
      fromPeriod = 首期；checkpoint = 空；清空本作用域全部派生行
  else:
      checkpoint = load_valid_checkpoint(fromPeriod - 1)   # 或前推自更早的有效快照
      if checkpoint is None: 升级为 GLOBAL（失败安全）
      删除 [fromPeriod, toPeriod] 内本作用域的派生行（凭证 + 结转）
  state = checkpoint
  for period in [fromPeriod .. toPeriod]:          # 逐期间、连续、不跳期
      txs     = 该期间作用域内的流水（含软删除过滤后的有效集合）
      state   = advance(state, txs, period, closed?)   # 纯函数推进
      entries = build_journal_segment(state, txs, period)  # 复用既有纯函数
      写入凭证 + 该期结转 → 推进 watermark
      save_checkpoint(period, state)                # 覆盖写入该期快照
  校验缝不变量（第六章）
```

**四条硬约束：**

1. **连续不跳期**：`[fromPeriod, toPeriod]` 逐期间推进，不允许只重算「有流水的月份」。
   漏一个空月份，结转与余额承接就断链（PRD AC-9 明令不许为省时间跳期）。
2. **复用既有纯函数**：段重放调用的是 `double_entry.build_journal`、
   `closing.schedule`、`cost_basis.sell_costs` 的**同一实现**（按期间切片传入），
   不允许在 `services/recompute.py` 里重写任何金额算式。
3. **作用域严格**：所有读写带 `user_id` / `ledger_id`（沿用 `repos.scope_token` 口径），
   与 `journal.clear_lines` 的既有作用域口径一致。
4. **单请求单事务**：见 5.5。

### 5.4 全量 = 增量（结构等价，非人工约定）

| | 全量 | 增量 |
| --- | --- | --- |
| 入口 | `recompute(repos, GLOBAL)` | `recompute(repos, LOCAL)` |
| 起点 | 账本首期 | `scope.fromPeriod` |
| 起始状态 | 空快照 | 边界快照 |
| 清空范围 | 全部派生行 | `[from,to]` 派生行 |
| 期间推进 | 首期 → 最新 | `from` → `to` |
| **纯函数** | **同一套** | **同一套** |

PRD P2「保留全量重算作为修复手段」因此是**免费**的：`GLOBAL` 就是它。

### 5.5 事务边界与提交时机

- 重算与业务写入**必须在同一个数据库事务内**完成。现状的提交时机由 `core` 层的
  提交时机中间件统一控制，本设计**不新增第二套提交语义**。
- 任意一步抛错 ⇒ 整个请求回滚 ⇒ 业务数据与派生结果**同时**回到操作前状态。
- 若实现中为控制内存而分批写派生行，**必须使用保存点（savepoint）并在失败时回滚到
  请求起点**；不允许出现「业务已提交、派生只写了一半」或「派生写了一半就返回成功」。
- 幂等：同一个 `scope` 重复执行结果一致（重放前先删区间内的派生行）。

### 5.6 快照的有效性与失效

一个快照**只有同时满足**下列条件才可用（`status=valid`）：

1. `algVersion` == 当前算法版本；
2. `fingerprint` == 当前口径指纹（5.2）；
3. 快照的 `watermark` 与库中 `period_closings` 一致；
4. 快照期间 ≤ `toPeriod`，且其之后（至 `fromPeriod-1`）的期间可被前推（期间事实已加载）。

任一不满足 ⇒ 该快照作废，按 5.1 回退到更早的有效快照；若无 ⇒ `GLOBAL`
（原因码 `checkpoint_invalid`）。全局口径变更（4.5）一律**重建全部快照**。

---

## 六、一致性校验（Verify）

### 6.1 运行时四条「缝不变量」

重算结束、提交之前，必须逐条校验；任一条失败 ⇒ 抛错 ⇒ 整体回退。

| # | 不变量 | 判定 |
| --- | --- | --- |
| ① | **借贷自平** | `[fromPeriod,toPeriod]` 内每张凭证 `Σ base_amount_minor == 0` |
| ② | **缝连续** | `fromPeriod-1` 期期末余额在重算前后**逐分相等**；重算重放得到的期初与边界快照一致 |
| ③ | **封存不变量** | 落在重算区间内、且**状态未变**的已结账期间，其结转凭证与结转额逐分复现；区间外的已结账期间**一个字节都没动** |
| ④ | **净资产恒等** | `Δ净资产 = 收入 − 支出 + 汇兑损益`（与 `domain/double_entry.py` 模块说明的恒定式同源） |

> 缝不变量 ② 是「增量正确」的核心证据：它证明**历史没有被这次重算意外改写**。

### 6.2 验收期差分测试（AC-7 的机器化）

一致性不能靠运行时自证，必须有一套**差分验收**：

```
对同一份数据快照：
  A = 副本1 上执行增量重算（LOCAL）
  B = 副本2 上执行全量重算（GLOBAL）
  diff(A, B) 必须为空 —— 逐项比对：
    · journal_entries / journal_lines（逐行、含 account_id/direction/amount/base_amount/rate）
    · 各已结账期间结转额
    · account_balances_minor（每个账户）
    · 按期间的净资产序列
    · 试算平衡（services/journal.py:125 trial_balance）
    · 报表出口（services/state.py build_state + 各模块报表读模型）
```

数据生成策略：随机构造多年账本（含多币种、买卖、分期、收入分摊、结账），随机注入变更，
覆盖 AC-1…AC-6 的每种日期关系与批量 / 关联 / 全量场景。此测试为 **CI 必跑**，
是本次交付的**验收底线证据**。

### 6.3 校验失败的处理

- **绝不吞掉**：校验失败与业务校验失败同等对待，向调用方返回明确错误（含缝编号与期间），
  PRD AC-8 要求「用户可以从操作结果或日志中确认实际重算起止月份及失败原因」。
- 提供**诊断模式**（配置开关）额外输出快照比对明细，供排查使用；默认关闭以免拖慢写路径。

---

## 七、失败回退（Rollback）

| 要求（PRD） | 设计对策 |
| --- | --- |
| 失败时不呈现「部分月份已更新」 | 单请求单事务；失败即整体回滚（5.5） |
| 失败后原账务结果仍完整可用 | 派生行为派生数据，回滚后仍为操作前快照；业务行一并回滚 |
| 可确认实际起止月份与失败原因 | 失败出参加 `RecomputeReport.failedAt.period` + 原因码；同时进操作日志 |
| 不因重算失败而留下半更新的报表 | 报表全部由 ①②③ 派生，无独立落库状态，故随事务一致回滚 |

**幂等重放：** 重放前先删区间内派生行，故同一操作重试不会产生重复凭证（PRD AC-7
「不存在重复凭证、遗漏凭证」）。

---

## 八、已结账月份保护

1. **唯一守卫不变**：`services/closing.py:42 assert_period_open` 继续是全项目唯一闸门。
   任何会改动某天账务的写操作**必须先调它**，漏一处即视为严重缺陷（会导致结账单与流水
   悄悄分叉且不报错）。
2. **不得绕过封存做局部重算**：`LOCAL` 重算不构成「绕过封存」的理由 —— 判定函数只在
   守卫通过后运行（4.6）。
3. **反结账 → 修改 → 重算**：反结账后 `fromPeriod = 被反结账期间`，其后期间全部承接，
   重新结账后结转金额与修改后的流水一致（PRD AC-6）。
4. **空月份封存**：`closing.schedule` 支持「已结账但无流水」的期间；段重放必须为这类期间
   也生成其结转（`transactions=0` 时结转额可能非 0，取决于更早未结转的余额）。

---

## 九、范围提示（Report）

### 9.1 出参契约 `RecomputeReport`

所有触发重算的写接口，出参统一追加（不改变原有字段，前端老代码不受影响）：

```
"recompute": {
  "kind":        "local" | "global",
  "fromPeriod":  "2026-06",
  "toPeriod":    "2026-11",
  "reason":      "tx_changed" | "base_currency_changed" | ...,
  "triggers":    ["tx.update"],
  "recomputedPeriods": 6,
  "checkpoint":  {"period": "2026-05", "status": "valid"}
}
```

### 9.2 前端展示口径

- `kind=local` → **「本次重算范围：2026-06 至 2026-11」**
- `kind=global` → **「本次为全账重算（原因：基准币种变更），将重算全部历史」**
  —— 执行前若能预览（见 10.3），应**在执行前**提示；不得把全量影响静默降级为局部提示（AC-5）。
- 失败 → 展示失败原因；并保证用户看到的是重算前的完整可用结果（AC-8）。

### 9.3 范围提示的纪律

- 提示值**必须来自后端 `recompute` 信封**，前端**不得自行推算**范围。
- 文案里的原因码必须有中文映射；映射表与 4.5 的原因码闭集一一对应。

---

## 十、API 契约（技术防腐）

### 10.1 统一信封

`RecomputeReport` 作为**唯一**的重算范围表达，出现在：① 所有写接口出参；
② 全量重算诊断接口返回；③ 折线/日志。

### 10.2 受影响接口（必须回填信封）

| 模块 | 接口 |
| --- | --- |
| `transactions` | 新增 / 修改 / 删除 / 批量删除 / 恢复 / 彻底删除 |
| `installment` `depreciation` | 计划创建 / 修改 / 删除 / 提前结清 等 |
| `income_share` | 收款 / 摊销 / 退款 三类写操作 |
| `recurring` | 计划写操作与调度执行 |
| `vouchers`（enterprise） | 凭证增删改 |
| `accounts` | 账户增删改（含期初余额） |
| `settings` | 基准币种 / 成本结转方法等口径设置 |
| `ledgers` | 结账 / 反结账 / 整本导入 / 重置 / 清空 |

### 10.3 新增诊断接口（挂 `routers/ledgers.py`，不新建文件）

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `POST` | `/api/ledgers/{ledger_id}/recompute` | 人工触发**全量重算**（`maintenance_forced`），返回报告 |
| `GET` | `/api/ledgers/{ledger_id}/recompute/preview` | 返回**本次变更将会**重算的范围与原因（不含 `local` 的具体流水时会退化为 `global` 预览） |

> 契约类必须登记进 `schemas/__init__.py` 导出清单，否则等于没写。

### 10.4 契约变更纪律

- **破坏性变更**（改字段名 / 改语义 / 删字段）必须走「先加后弃」两轮：先同时下发新旧字段，
  前端迁移完成后再移除旧字段。
- 列表接口的裸查询参数必须 `Query(alias="xxxYyy")`（写成 `snake_case` 会被 FastAPI 静默忽略）。
- 新增契约即触发文档计数护栏：同步 `schemas/README.md` 清单 + `check_doc_counts.py`。

---

## 十一、数据库 Schema 契约

### 11.1 新增表 `recompute_checkpoints`

| 列 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | `String(32)` | PK，`StrId("ck_")` | 与全库主键风格一致 |
| `user_id` | `String(32)` | FK users，索引，**PK 组成** | 行级隔离，沿用既有 mixin 口径 |
| `ledger_id` | `String(32)` | FK ledgers `ON DELETE CASCADE`，**PK 组成** | 账本级隔离 |
| `period` | `String(7)` | **PK 组成** | 边界期间（该期期末） |
| `alg_version` | `Integer` | NOT NULL | 算法版本，逻辑变更即全部失效 |
| `fingerprint` | `String(64)` | NOT NULL | 口径指纹（sha256 hex） |
| `watermark` | `Text`(JSON) | NOT NULL | 截至该期期末的已结账期间集合 |
| `payload` | `Text`(JSON) | NOT NULL | 5.2 的 `lots` / `pendingPnl` / `balances` |
| `created_at` / `updated_at` | `DateTime` | 既有 mixin | 审计 |

- **主键：** `(user_id, ledger_id, period)` —— 天然去重，且读快照即主键点查。
- **索引：** 主键已覆盖唯一查询路径；如需「按期间范围取最近有效快照」，由主键前缀
  `(user_id, ledger_id)` + `period` 升序扫描即可（期间数量为「账本月份数」量级）。
- **金额一律用最小单位整数**存储于 JSON（`_minor` 口径），**不得用浮点**。

### 11.2 既有表

**不改任何既有列语义。** 增量重算不改 `transactions` / `journal_*` / `period_closings`
的形状，只改变「写入派生行的范围」。这是把改动半径压在 `db/` 一层新增表范围内的关键。

### 11.3 为什么快照不构成「第二个真相源」

`PeriodClosing` 的 docstring 明确反对在结转表里存金额快照（会与流水分叉）。本设计遵守同一
哲学，并把快照定义为**可再生的派生缓存**，靠四条约束保证它永远不会成为真相源：

1. **可丢弃**：删掉全部快照，系统仍能用 `GLOBAL` 算出完全正确的结果 —— 只是慢。
2. **可验证**：`fingerprint` + `algVersion` + `watermark` 三者不匹配即作废；另设
   离线「快照 vs 重放」比对任务。
3. **只加速，不权威**：任何读取路径的**最终**金额都来自重放结果，不来自快照。
4. **不改业务读模型**：报表 / 余额仍读 `journal_*` 与 `transactions`，快照只在重算内部使用。

### 11.4 迁移纪律

- schema 变更走**新的** alembic 迁移，**绝不改写既有迁移**（历史快照不可伪造）。
- 迁移需可在旧库上升级、可回滚；回滚即丢弃快照表，不丢业务数据。

---

## 十二、架构风险自评（CTO 否决权使用记录）

### 12.1 被**否决**的实现路线

| 路线 | 否决理由 |
| --- | --- |
| A. 另写一套「增量算法」与全量并存 | 违反 DRY 与验收底线：两条路径必然在某个分支分叉，且分叉是**静默算错**。**否决。** |
| B. 把账本按期间物理分表 / 分库 | 改动所有读模型与作用域口径，`journal_*` 的读出口（`lines_by_account` 等）全部要重写；爆炸半径远超收益，且与多账本 / 多用户隔离口径冲突。**否决。** |
| C. 只以「最近已结账期间」为边界 | 未结账账本退化为全量，达不到 PRD AC-9 的性能目标（多数个人账本并不逐月结账）。**否决**（改为独立快照，且快照可利用结账做锚点）。 |
| D. 在判定拿不准时取「最小合理区间」 | 违反 PRD 失败安全要求，且表现为**少了几个月的修正**而不报错。**否决**（一律 `GLOBAL`）。 |
| E. 前端自行推算重算范围 | 前端不做业务计算是仓库既有红线；双口径必然漂移。**否决**（范围只来自后端信封）。 |

### 12.2 本设计如何守住分层与单向依赖

- 判定与快照算术是**纯函数**（`domain/`），可秒级单测，保证 AC-1…AC-5 的样例可穷举验证。
- 执行只在 `services/`，经 `repositories/` 落库，未越层写 SQL。
- `modules/` 只调用核心端口（`rebuild_journal` / 新的 `recompute`），**模块之间不横穿**
  （`lint-imports` 两条契约不变）。
- 对外端口 `rebuild_journal(repos)` **签名保持兼容**，把 40+ 处调用点的迁移风险从「一次性
  大爆炸」降为「按写入路径分批接入」。

### 12.3 遗留风险与缓解

| 风险 | 缓解 | 验收手段 |
| --- | --- | --- |
| 有写路径绕过 `rebuild_journal`，改了入参却不重算 | 增加「唯一写入路径」机器断言：所有影响派生物的写入必须经 `recompute` | 新增静态检查 + 差分测试会暴露 |
| 新增业务类型未登记影响规则，被误判为 `LOCAL` 更小区间 | 3.4 失败安全：未登记 ⇒ `GLOBAL` | 判定单测覆盖「未登记触发源」 |
| 快照与重放结果漂移 | 指纹 + 算法版本 + 离线比对 | 6.2 差分测试 |
| 批处理内存峰值 | 逐期间推进、增量写；必要时保存点分批 | 大体量账本的性能用例（AC-9） |
| 并发写同一账本 | 沿用既有账本切换 / 事务口径；快照按主键覆盖写 | 并发用例（可选，非本期硬性） |

---

## 十三、变更记录

| 日期 | 版本 | 变更 | 依据 |
| --- | --- | --- | --- |
| 2026-11-06 | v1.0 | 首版：增量重算的触发、影响范围判定、执行与一致性校验、失败回退、已结账保护、范围提示、API / Schema 契约与风险自评 | PRD v1.0（NIH-109 / NIH-110） |

> 维护纪律：PM 每新增一条需求，**先改本文**再进入开发；改完必须回读 `prd.md` 确认业务规则
> 未被改写。本文的数字类断言（函数行号、调用点数）以 `check_doc_counts.py` 与实测为准，
> 漂移时以护栏和实跑为准，然后回来改本文。
