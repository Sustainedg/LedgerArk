# 系统架构：增量重算 + 企业账本月末结账 / 反结账 + 设置「系统架构」查看页

| 项 | 内容 |
| --- | --- |
| 文档状态 | 已定稿（技术设计基线） |
| 依据 | PRD《历史数据变动后的增量重算》v1.0（`docs/需求/prd-增量重算-v1.0.md`）+ PRD《企业账本按月结账 / 反结账》v1.0（`docs/需求/prd-企业账本按月结账-v1.0.md`）+ PRD《设置 ·「系统信息」→「系统架构」查看页》v1.0（`docs/需求/prd.md`，2026-11-07 定稿，commit `f54b6c0`） |
| 跟踪事项 | NIH-109 / NIH-110（增量重算）；NIH-114 / NIH-115（月末结账 / 反结账）；NIH-219 / NIH-225（系统架构查看页） |
| 负责 | 首席架构师（CTO） |
| 更新日期 | 2026-11-07 |
| 适用范围 | 后端账务内核（`backend/app/{core,db,domain,repositories,services,schemas,routers}`）、企业账本前端入口与展示口径；设置「系统架构」只读页（桌面 / 移动 / 部署） |

> **本文只做技术设计，不含业务代码。** 业务规则以已定稿 PRD 为准；本文任何一处与 PRD
> 冲突，以 PRD 为准并回退本文。需要改动业务规则的，先反馈 CEO（coco-CEO）由老板拍板。
>
> **验收底线（不可协商）：**
>
> 1. 同一份业务数据下，增量重算结果与全量重算结果**逐项一致** —— 余额、损益、净资产、
>    结账结果、试算平衡与各类报表；
> 2. 同一份业务数据下，结账预览金额与实际结账金额**逐项一致**；
> 3. 已结账月份没有任何绕过路径的流水写操作；反结账后自动重算该月及以后各月。
>
> **第 1–12 章是增量重算基线与既有账务内核；第 13 章是企业账本月末结账 / 反结账；
> 第 14 章是设置「系统架构」只读查看页。三者共用既有分层与契约纪律，不新建第二套架构。**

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
- **唯一的封存守卫**：`services/closing.py::assert_period_open`，是全项目「改动某一天账务」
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

1. **唯一守卫不变**：`services/closing.py::assert_period_open` 继续是全项目唯一闸门。
   任何会改动某天账务的写操作**必须先调它**，漏一处即视为严重缺陷（会导致结账单与流水
   悄悄分叉且不报错）。
2. **不得绕过封存做局部重算**：`LOCAL` 重算不构成「绕过封存」的理由 —— 判定函数只在
   守卫通过后运行（4.6）。
3. **反结账 → 修改 → 重算**：反结账后 `fromPeriod = 被反结账期间`，其后期间全部承接，
   重新结账后结转金额与修改后的流水一致（PRD AC-6）。
4. **空月份封存**：`closing.schedule` 支持「已结账但无流水」的期间；段重放必须为这类期间
   也生成其结转（`transactions=0` 时结转额可能非 0，取决于更早未结转的余额）。
5. **整本账替换 / 批量导入不是旁路**：账本级导入、重置、清空会整体替换流水与结账记录，
   在存在已结账期间时必须拒绝；流水批量导入必须先对整批日期做封存预检，任一命中即整批
   拒绝（不得「导入一半」）。覆盖矩阵见 §13.7。
6. **全局口径变更另列风险**：基准币种、成本结转方法、账户期初、科目结构、历史汇率等
   `GLOBAL` 变更会改变已结账期间的结果，但它们是账户 / 设置写操作，不是本 PRD 定义的
   「记账入口」。本期不改变其行为，风险与建议见 §13.14；SDE 不得借本期之名为它们开旁路。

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

## 十三、企业账本月末结账 / 反结账（NIH-115）

> 本章只做技术设计，不含业务代码。业务规则以 `docs/需求/prd.md` v1.0 为准；本章与 PRD 冲突时以 PRD
> 为准并回退本章。需要改动业务规则（入口、顺序、权限、空月份、未来月份）的，先反馈 CEO
> （coco-CEO）由老板拍板，SDE 不得自行放宽。

### 13.1 结论、范围与不可让步的底线

本次**不新增任何账务算法**。企业账本已经具备的能力继续复用：

- `domain/closing.py`：期间工具、结转计划 `schedule`、结转凭证 `entries_from_schedule`；
- `services/closing.py`：列表 `list_closings`、预览 `preview`、结账 `close`、反结账 `reopen`；
- `services/recompute.py`：结账 / 反结账已经通过 `scope_from_periods` 接入唯一重算入口；
- `services/closing.py::assert_period_open`：期间封存的唯一守卫；
- `period_closings` 表：只记录「哪个期间被结过账」，不存金额快照。

本轮只补齐「入口 + 权限 + 顺序 + 一致性 + 封存覆盖面 + 留痕 + 前端闭环」。

**三条不可让步的底线：**

1. **预览金额 = 实际结账金额。** 服务端只认自己算出的结账单；预览与结账必须走同一段
   计划 / 快照代码，前端不得传金额、不得自行推算。
2. **已结账月份没有旁路。** 所有会新增 / 修改 / 删除 / 恢复流水的入口都必须在 service
   层经过同一封存守卫；整本账替换、批量导入也必须先过封存预检。
3. **反结账自动重算该月及以后。** 用户不手动触发；重算范围由既有 `recompute` 信封给出，
   其他月份的结账状态不得被顺带改变。

**适用范围：** 企业账本 `kind=enterprise` 与团队账本 `kind=team`；个人账本 `kind=personal`
不渲染入口、后端直接拒绝。移动端、年度 / 季度 / 自定义期间、审批流、导出均不在本期。

### 13.2 现状复用与缺口

| 能力 | 现有落点 | 复用方式 | 本轮缺口 |
| --- | --- | --- | --- |
| 期间与结转算法 | `domain/closing.py` | **原样复用**，不新增第二套 | 无 |
| 结账计划 / 快照 | `services/closing.py::_schedule` / `_snapshot` | 列表与预览继续共用 | 需补顺序、权限、预览令牌等**展示与判定字段** |
| 结账 / 反结账 | `services/closing.py::close` / `reopen` | 保留签名主干，补前置判定与并发保护 | **未校验顺序、未校验账本角色** |
| 重算联动 | `services/recompute.py::scope_from_periods` | 继续作为唯一重算入口 | 无；不得绕开它单独删凭证 |
| 封存守卫 | `services/closing.py::assert_period_open` | 继续作为唯一守卫 | 批量导入整批预检、整本账替换拦截未覆盖 |
| 结账持久化 | `period_closings` 表 | **不新增列、不新增表** | 无 schema 变更 |
| 操作日志 | `services/audit.py::AuditMiddleware` | 沿用中间件自动留痕 | 结账的期间 / 备注未结构化提取 |
| 前端入口 | 无 | 新增 `#/closings` 视图 | 菜单、路由、权限展示、确认闭环全部缺失 |

**差异结论：**

- 现有 `close` 只挡「重复结账」与「未来期间」，**没有挡更早未结账月份，也没有挡更晚已结账月份**；
- 现有 `/api/closings` 只靠登录 + 账本作用域，**没有 owner / admin 校验**；
- 现有前端没有任何结账入口，且 `ENTERPRISE_ALLOWED_VIEWS` 白名单里没有 `closings`；
- 现有 `assert_period_open` 的提示仍指向「设置 · 月末结账」，与定稿后的侧栏一级入口不一致；
- 现有 `transactions/import` 在 router 内逐行调用 `create_transaction` 并吞掉单行异常，
  可能在命中已结账月份时返回「导入一半」；必须改成 service 层整批预检；
- 现有账本级导入 / 重置 / 清空会整体替换 `transactions` 与 `period_closings`，构成封存旁路。

### 13.3 分层落点与依赖方向

| 层 | 落点 | 职责 | 硬规则 |
| --- | --- | --- | --- |
| Controller | `backend/app/routers/settings_stats.py::closing_router` | 4 个 HTTP 端点：列表 / 预览 / 结账 / 反结账 | **保持薄**；不写顺序、权限、金额判断；不新建第二组 closings 路由 |
| Contract | `backend/app/schemas/contracts.py` | `PeriodClosingIn`（`period` + `note` + 可选 `previewToken`） | 备注最长 200 字；字段名 camelCase；新增字段只增不改 |
| Service | `backend/app/services/closing.py` | 编排：账本类型 → 角色 → 锁 → 顺序 → 预览令牌 → 落库 → 重算 → 出参 | 单请求单事务；结账 / 反结账不得拆成两次提交 |
| Domain | `backend/app/domain/closing.py` | 期间工具、计划、顺序判定、预览令牌的纯计算 | **零 IO、零框架**；顺序规则只允许在这里实现一次 |
| 权限判据 | `backend/app/domain/ledger_roles.py`（新增） | `ROLE_RANK`、`role_at_least`、`can_manage_closing` | 全仓角色比较的唯一出口；禁止在 router / service 各写一份 `in ("owner","admin")` |
| Repository | `backend/app/repositories/repos.py` | `PeriodClosingRepository` 现有读写；`LedgerMemberRepository.role_of`；`LedgerRepository.lock_for_closing` | 不手拼 `user_id` / `ledger_id` 隔离条件；锁只在这一层适配方言 |
| 前端 | `frontend/js/core/{catalog,router,api}.js` + `frontend/js/registry.js` + `frontend/js/views/closings.js` | 菜单可见性、路由守卫、取数、渲染、确认弹层 | **不做金额 / 顺序计算**；按钮显隐只消费后端权限信封 |
| 审计 | `backend/app/domain/audit.py` + `backend/app/services/audit.py` | 识别 `closing` 资源，提取期间与备注 | 沿用中间件唯一写入路径，不新增第二套审计写入口 |

**依赖方向不变：** `router → service → repository → db`，`service → domain`；核心六层不得反向
依赖 `modules/`。因此**不能**从 `services/closing.py` 直接 import
`modules.enterprise.services.vouchers.require_enterprise_ledger`；企业账本判定必须落在核心层
（服务 / 仓储）或纯 domain 判据。

### 13.4 入口可见性与权限契约

#### 13.4.1 前端可见性（唯一判据）

1. 在 `frontend/js/core/catalog.js::VIEWS` 增加 `{ v: 'closings', lbl: '月末结账', svg: '<…>' }`；
   它**不声明 `module` 字段**：月末结账是账务基础能力，不是可关停模块（PRD §6-7）。
2. 同时把 `closings` 加入 `ENTERPRISE_ONLY_VIEWS`（个人账本不可见）与
   `ENTERPRISE_ALLOWED_VIEWS`（企业账本白名单放行）。
3. `registry.js::visibleViews()` 继续只调用 `viewAllowedForLedgerKind(v, kind)`，
   **不得**在 registry 里再写一份 `kind === 'enterprise'` 判断。
4. 路由守卫 `VIEW_RENDERERS.closings.guard`：仅 `enterprise` / `team` 放行；
   否则 `fallback: 'dashboard'`，与 `chart` / `invoices` / `financial_statements` 同一套做法。
5. 个人账本直接粘 `#/closings` 不得发起任何 closings 请求；由 guard 在取数前退回总览。

#### 13.4.2 后端权限（权威）

| 动作 | 允许角色 | 说明 |
| --- | --- | --- |
| 看列表 / 看预览 | 本账本任意成员（`read` 及以上） | 只读；仍受账本作用域与账本类型约束 |
| 结账 / 反结账 | 仅 `owner` / `admin` | `write` / `read` 一律拒绝；按钮不显示 |
| 系统管理员 `users.is_admin` | **不自动获得** | 系统管理员与账本角色正交；不因 `is_admin` 放行 |

- 角色判据唯一出口：`domain/ledger_roles.py::role_at_least(role, "admin")`。
- 角色读取唯一出口：`LedgerMemberRepository.role_of(ledger_id, user_id)`（owner 短路；
  成员表兜底）。`routers/ledgers.py` 现有的 `_resolve_role` / `_ROLE_RANK` 应迁移到这两处，
  不得留下第二份口径。
- 服务端返回 `permissions`：`{role, canClose, canReopen}`；前端只据此**显示**按钮，
  但最终以服务端 403 为准。禁止仅靠前端隐藏按钮实现权限。

#### 13.4.3 账本类型校验

- 后端每个 closings 端点先校验当前账本类型；`kind=personal` 返回
  `404 closing_not_supported`（与「企业专属接口在个人账本 404」的既有口径一致），
  不返回可被利用的能力信息。
- 账本不存在 / 无权访问沿用 `get_repos` 的 403 / 404；closings 不另造隔离逻辑。
- 入口不受模块开关影响：**不得**在 `config.yaml` 的 `modules` 段新增 `closings` 开关。

### 13.5 账期状态与顺序规则

#### 13.5.1 结账列表的期间集合（唯一定义）

令 `P_visible` 为结账列表可见期间集合：

```
P_visible = {存在至少一笔未删除流水的自然月}
          ∪ {period_closings 中已结账的月份（含无流水的空月份）}
          \ {晚于当前自然月的未来月份}
```

- 不列出「既无流水又未结账」的空月份（PRD AC-2）。
- 不列出未来月份；未来日期流水不构成可结账期间。
- 前端月份选择器范围由后端 `selectableRange` 给出：`fromPeriod = 最早可见期间`，
  `toPeriod = 当前自然月`。用户可通过选择器对**范围内、当前无流水的空月份**发起预览与结账，
  以满足「空月份封存」；该月份结账后才进入列表（PRD AC-8）。
- 结账目标本身允许是 `selectableRange` 内的空月份：它不在 `P_visible`，但顺序判定仍以
  `P_visible` 中的更早未结账 / 更晚已结账期间为准；空月份不得成为跳过顺序的例外。

> **顺序规则里的「更早未结账月份」只指 `P_visible` 中的期间。** 一个既无流水又未结账的空月份
> 不会把损益带到后面，也不在列表出现；若强行拿「全部自然月」阻塞，会让用户面对一个列表里
> 不存在、也无从结账的月份而卡死。将来若产品要求逐自然月强制，只需替换
> `domain/closing.py` 的同一纯函数，接口与数据不变；本期按 PRD AC-2 / AC-8 的口径实现。

#### 13.5.2 结账判定（纯函数）

`domain/closing.py::evaluate_close_order(period, closed_periods, visible_periods, today)`
返回以下判定之一：

| 判定 | 条件 | 结果 |
| --- | --- | --- |
| `allowed` | 未结账、非未来、无更早未结账可见期间、无更晚已结账可见期间 | 允许 |
| `already_closed` | `period ∈ closed_periods` | 拒绝 `period_already_closed` |
| `future_period` | 期间起点晚于 `today` 所在自然月 | 拒绝 `period_not_started` |
| `earlier_period_open` | 存在 `p < period` 且 `p ∈ visible_periods` 且 `p ∉ closed_periods` | 拒绝，`periods` 给出全部更早未结账期间 |
| `later_period_closed` | 存在 `p > period` 且 `p ∈ closed_periods` | 拒绝，要求先按逆序反结账 |

**为什么既要看「更早未结账」又要看「更晚已结账」：** 只挡前者，用户仍可在 9 月已结账后回头
补结 8 月，形成「8 月后结、9 月先结」的倒序；只挡后者，用户可跳过 8 月直接结 9 月。
两个方向都挡，才等价于「严格按月份顺序结账」。

#### 13.5.3 反结账判定（纯函数）

`domain/closing.py::evaluate_reopen_order(period, closed_periods, visible_periods)`
返回：

| 判定 | 条件 | 结果 |
| --- | --- | --- |
| `allowed` | 目标已结账，且不存在更晚已结账可见期间 | 允许 |
| `not_closed` | `period ∉ closed_periods` | 拒绝 `period_not_closed` |
| `later_period_closed` | 存在 `p > period` 且 `p ∈ closed_periods` | 拒绝，要求先反结账更晚期间 |

反结账只允许撤销**最后一个已结账期间**，从而保证「先撤后面的封存，再动前面的账」。

#### 13.5.4 建议结账与下一步可结期间

列表返回两个不同语义的字段，前端不得混用：

- `suggestedPeriod`：PRD P1 的「最近一个已结束但尚未结账的月份」，用于提示；
- `nextClosablePeriod`：按 §13.5.2 判定后**真正可执行的第一个期间**（`P_visible` 中最早未结账、
  且不受顺序阻塞）；没有则为 `null`。

前端主按钮必须指向 `nextClosablePeriod`；若 `suggestedPeriod` 被更早期间阻塞，显示
「请先结清 2026-09」而不是把按钮做成可点击后报错。

#### 13.5.5 账期状态读取（唯一口径）

- **已结账集合**只有一个读出口：`PeriodClosingRepository.periods()` / `list()`；不得在 service、
  router 或前端另查一份 `period_closings`。
- **可见期间与发生额**只有一个读出口：`services/closing.py::_schedule`（内部复用
  `domain.closing.schedule`）；列表、预览、结账后的实际值都必须来自它。
- 状态只有 `closed` / `open` 两态：`closed` 由 `period_closings` 行存在与否决定；
  `closedAt` / `note` 来自同一行；「建议」「可结」「阻塞」是派生展示字段，**不是新状态**。
- **不缓存跨请求状态**：页面每次加载、每次预览、每次结账都在服务端重新读取；
  前端内存里的上一次列表不能作为结账依据；并发 / 陈旧确认由账本锁与 `previewToken` 兜底。

### 13.6 预览与结账的一致性保证

#### 13.6.1 一条代码路径

- 预览：`preview(repos, period)` 临时把目标期间并入已结账集合，再走 `_schedule` + `_snapshot`；
- 结账：`close(repos, period, note)` 校验通过后落一行 `period_closings`，**再调用同一段
  `preview` 逻辑**生成实际结账单，并附上 `recompute` 信封；
- 两者共用 `_schedule` / `_snapshot` / `domain/closing.py`，**不允许**在 `close` 里另写一份
  「结账时金额」计算。
- 落行后的重算会由 `domain/closing.py::closing_entries` 生成 `source_type="closing"` 的
  「结转损益」凭证；它与普通凭证一样进入 `journal_*`，可在凭证明细中看到（PRD AC-3）。

#### 13.6.2 服务端权威与客户端零金额

- `PeriodClosingIn` 只有 `period`、`note`、可选 `previewToken`；
  **不接受任何金额字段**。客户端提交的金额即使被伪造也不参与运算。
- 内部金额全程最小单位整数 + `Decimal`；出参沿用现有「元」展示字段（float），
  前端只格式化、不换算、不聚合。

#### 13.6.3 预览令牌（阻止「确认了旧数据」）

预览响应新增 `previewToken`：由**同一份预览快照**的 canonical JSON 计算 SHA-256，包含
`period`、`periodStart`、`periodEnd`、`transactionCount`、`income`、`expense`、`net`、
`fxGain`、`fxLoss`、`fxNet`、`carryIncome`、`carryExpense`、`carryNet`、
`openingNetWorth`、`closingNetWorth`、`sweptPeriods`、`closedPeriods`。

结账时：

1. 前端把预览拿到的 `previewToken` 原样回传；
2. 服务端在账本锁内**重新计算预览**并比较令牌；
3. 不一致 ⇒ `409 preview_stale`，提示「账务数据已变化，请重新预览」，**不落库**；
4. 未传 `previewToken` 的旧客户端允许继续（兼容），但新前端必须传。

> 令牌只用于拒绝陈旧确认，不参与金额计算。它是「同一份数据」的护栏，不是第二个结账算法。

### 13.7 封存保护覆盖矩阵（PRD AC-4）

`assert_period_open(repos, *dates)` 仍是**唯一守卫**。新增写路径不得自己查
`period_closings` 再写一份 `if`；必须调用它，并在 service 层、任何落库之前调用。

| # | 写入口 | 现有落点 | 本轮要求 |
| --- | --- | --- | --- |
| 1 | 新增 / 修改 / 删除单笔流水 | `services/transactions.py` | 已调用；修改时同时传原日期与新日期 |
| 2 | 批量删除 / 批量恢复 | `services/transactions.py` | 已调用；批量必须先整体预检，命中即整批拒绝 |
| 3 | 借贷凭证新增 / 修改 / 删除 | `modules/enterprise/services/vouchers.py` | 已调用；修改时同时传原日期与新日期 |
| 4 | 分期 / 折旧 / 定期 / 收入分摊的生成与撤销 | `modules/*/services/plans.py`、`shared.py` | 保持守卫；新增计划写操作不得绕过 |
| 5 | 对账调整生成的流水 | 生成流水路径 | 必须走 `services/transactions.create_transaction`（或同一守卫），不得直接 `repos.transactions.create` |
| 6 | 流水批量导入 `/api/transactions/import` | 当前在 router 内逐行调用 `create_transaction` 并吞单行异常 | **下沉到 service**；先解析整批日期 → `assert_period_open` 预检 → 全通过才写；任一行命中已结账即整批拒绝，不返回「部分成功」 |
| 7 | 整本账导入 / 重置 / 清空 `/api/state/{import,import_json,reset-demo,clear}` | `services/ledger_maintenance.py` / `services/backup.py` | 存在任何已结账期间时拒绝 `409 ledger_has_closed_periods`，提示先按逆序反结账；不得用「整体覆盖」绕过封存 |
| 8 | 回收站彻底删除 | `services/transactions.py::purge_transactions` | 软删除行不参与余额，无需封存守卫；但**恢复**仍必须守卫 |
| 9 | 结账 / 反结账 | `services/closing.py` | 这是封存状态本身的写操作，受 §13.5 顺序与角色约束，不调用 `assert_period_open` |
| 10 | MCP / AI 工具调用 | `backend/app/mcp.py` 等 | 只允许调用上述 service 端口，禁止直接 `repos.transactions.create/update`；调用方自动继承守卫 |
| 11 | 账户期初 / 科目结构 / 基准币种 / 成本方法 / 历史汇率 | 账户与设置写入口 | **不属于 PRD AC-4 的流水入口**，本期不改变行为；见 §13.14 遗留风险 |

**拒绝文案硬要求：**

- 必须同时包含「该期间已结账」与「请先反结账」；
- 必须指向新入口「月末结账」（`#/closings`），不得再写「设置 · 月末结账」；
- 批量操作必须列出命中的期间，不得只说「操作失败」。

---

### 13.8 API 契约（技术防腐）

#### 13.8.1 通用约定

- 全部端点使用既有 `get_repos` 作用域：当前账本由 `X-Ledger-Id` 或用户默认账本决定；
- 当前账本 `kind=personal` ⇒ `404 closing_not_supported`；
- 业务错误统一走 `RepositoryError(message, status_code, extra={"code": …})`，由
  `main.py::repository_error_handler` 输出 `{detail, kind, code, …}`；不得返回 `ok:false`；
- 所有成功响应只增字段、不改既有字段名与语义；
- 金额展示沿用现有结账单字段（元，float）；内部计算仍是最小单位整数。

#### 13.8.2 端点

| 方法 | 路径 | 用途 | 成功 | PRD |
| --- | --- | --- | --- | --- |
| `GET` | `/api/closings` | 结账列表 + 汇总 + 权限 + 下一步可结期间 | 200 | AC-1 / AC-2 / AC-6 / AC-8 |
| `GET` | `/api/closings/preview?period=YYYY-MM` | 结账预览（不落库） | 200 | AC-3 |
| `POST` | `/api/closings` | 执行结账 | 201 | AC-3 / AC-6 / AC-7 |
| `DELETE` | `/api/closings/{period}` | 反结账 | 200 | AC-5 / AC-6 / AC-7 |

> `/preview` 必须继续声明在 `/{period}` 之前；否则 `"preview"` 会被当成期间解析。

#### 13.8.3 `GET /api/closings` 响应

保留现有 `items[] / closedPeriods[] / suggestedPeriod / today / summary` 字段，新增
`nextClosablePeriod / selectableRange / permissions`，以及每个 item 的
`closeBlock / reopenBlock / canClose / canReopen`：

```json
{
  "items": [
    {
      "period": "2026-11",
      "transactionCount": 42,
      "income": 1200.0,
      "expense": 800.0,
      "net": 400.0,
      "fxGain": 0.0,
      "fxLoss": 0.0,
      "fxNet": 0.0,
      "carryIncome": 1200.0,
      "carryExpense": 800.0,
      "carryNet": 400.0,
      "openingNetWorth": 10000.0,
      "closingNetWorth": 10400.0,
      "closed": false,
      "closedAt": null,
      "note": "",
      "closeBlock": {
        "code": "earlier_period_open",
        "message": "请先结账 2026-09",
        "periods": ["2026-09"]
      },
      "reopenBlock": null,
      "canClose": false,
      "canReopen": false
    }
  ],
  "closedPeriods": ["2026-08"],
  "suggestedPeriod": "2026-10",
  "nextClosablePeriod": "2026-09",
  "selectableRange": {"fromPeriod": "2026-01", "toPeriod": "2026-11"},
  "today": "2026-11-07",
  "summary": {
    "closedCount": 1,
    "openCount": 2,
    "lastClosedPeriod": "2026-08",
    "carriedNet": 0.0,
    "firstPeriod": "2026-01",
    "lastPeriod": "2026-11"
  },
  "permissions": {"role": "admin", "canClose": true, "canReopen": true}
}
```

字段语义：

- `closeBlock` / `reopenBlock`：`null` 表示顺序 / 状态层面无阻塞；非空时 `code` 为
  §13.8.5 的稳定错误码，`periods` 为阻塞期间。
- `canClose` = `permissions.canClose && !closed && closeBlock === null`；
  `canReopen` = `permissions.canReopen && closed && reopenBlock === null`。
- `permissions` 是**权限真相**；`items[].canClose` 是**可执行性**，两者都要满足。
- `suggestedPeriod` 与 `nextClosablePeriod` 按 §13.5.4 分开。
- 未来月份不进入 `items`；`selectableRange.toPeriod` 不超过当前自然月。

#### 13.8.4 `GET /api/closings/preview` 响应

保留现有快照字段，新增：

```json
{
  "period": "2026-11",
  "alreadyClosed": false,
  "closable": false,
  "closeBlock": {"code": "earlier_period_open", "message": "请先结账 2026-09", "periods": ["2026-09"]},
  "earlierOpenPeriods": ["2026-09"],
  "permissions": {"role": "owner", "canClose": true, "canReopen": true},
  "previewToken": "sha256:…"
}
```

- `alreadyClosed=true` 时 `closable=false`、`closeBlock.code=period_already_closed`；
- 未来期间 `closeBlock.code=period_not_started`；
- `previewToken` 只对**当前可结期间**有意义；不可结时仍返回，但结账请求不得使用。

#### 13.8.5 结账 / 反结账响应与错误码

`POST /api/closings` 入参：

```json
{"period": "2026-11", "note": "11 月关账，凭证已复核", "previewToken": "sha256:…"}
```

- `note` 去首尾空白后最长 200 字；超长由 DTO 返回 422，service 再兜底一次；
- `previewToken` 可选（兼容旧客户端），新前端必须传；
- 成功响应 = 结账单快照 + `recompute` 信封（结构见 §9.1）+ `alreadyClosed:false`；
- 必须返回**实际**结转额，客户端展示的这个值就是落库后的值。

`DELETE /api/closings/{period}` 成功响应：

```json
{"period": "2026-11", "closed": false, "closedPeriods": ["2026-08"], "recompute": {"…": "…"}}
```

**稳定错误码闭集：**

| HTTP | `code` | 触发 | 必含文案 |
| --- | --- | --- | --- |
| 400 | `invalid_period` | 期间格式不合法 | 期间格式 YYYY-MM |
| 404 | `closing_not_supported` | 个人账本 | 仅企业账本可用 |
| 403 | `closing_role_required` | 角色低于 `admin` | 仅账本 owner / admin 可结账 / 反结账 |
| 404 | `period_not_closed` | 反结账目标未结账 | 该期间尚未结账 |
| 409 | `period_already_closed` | 重复结账 | 已结账 |
| 409 | `period_not_started` | 未来期间 | 尚未开始 |
| 409 | `earlier_period_open` | 存在更早未结账可见期间 | 请先结账 + 期间列表 |
| 409 | `later_period_closed` | 存在更晚已结账期间（结账补结 / 反结账越序） | 请先反结账 + 期间列表 |
| 409 | `preview_stale` | 预览令牌与当前数据不一致 | 账务数据已变化，请重新预览 |
| 409 | `ledger_has_closed_periods` | 整本账导入 / 重置 / 清空时存在已结账期间 | 请先按逆序反结账 |

> 上述错误码是**闭集**：新增错误码必须同时改本文、`schemas/contracts.py` 的枚举（或集中常量）
> 与前端文案映射，三处缺一即拒绝合并。前端不得靠匹配中文 `detail` 判断错误类型。

### 13.9 数据库 Schema 契约

**本轮不新增表、不新增列、不改既有列语义、不新增迁移。**

`period_closings` 继续使用现有定义：

| 列 | 类型 | 约束 | 语义 |
| --- | --- | --- | --- |
| `period` | `String(7)` | **复合主键之一** | 自然月 `YYYY-MM`，天然去重 |
| `user_id` | `String(32)` | FK users，复合主键之一 | 行级隔离 |
| `ledger_id` | `String(32)` | FK ledgers `ON DELETE CASCADE`，复合主键之一 | 账本隔离 |
| `note` | `Text` | NOT NULL，默认空串 | 结账备注；长度 200 由 DTO / service 约束 |
| `created_at` / `updated_at` | `DateTime` | 既有 mixin | `created_at` 即结账时间 |

硬规则：

- **禁止**在 `period_closings` 增加结转金额、收入、费用、净资产等可推导列 —— 那是第二个
  真相源，反结账 / 改账后必然分叉（与现有表 docstring 同一哲学）。
- **禁止**用新增 `closed_by` 列存操作人；谁、何时、备注由 `operation_logs` 留痕，避免两份真相。
- `period` 的校验唯一出口：`PeriodCode`（`^\d{4}-(0[1-9]|1[0-2])$`）+ `domain.closing.parse_period`；
  业务代码不得自己 `split("-")`。
- 读路径唯一出口：`PeriodClosingRepository.periods / is_closed / by_period`；业务代码不得直接
  `select(PeriodClosing)`。
- 结账 / 反结账的并发串行化：在 `LedgerRepository.lock_for_closing(ledger_id)` 内实现
  PostgreSQL `SELECT ... FOR UPDATE`、SQLite 数据库写锁；顺序判定必须在锁内读取已结账集合。
  复合主键是最后一道唯一性防线；捕获 `IntegrityError` 归一为 `period_already_closed`，不得 500。

### 13.10 反结账与后续期间重算

1. **只删目标行**：`reopen` 删除目标期间的 `period_closings` 行，**不触碰其他期间**；
   其他月份的结账状态保持不变（PRD AC-5）。
2. **重算范围**：沿用 `scope_from_periods(repos, (period,), trigger="closing.reopen",
   reason=CLOSING_CHANGED, kind=REOPEN)`；`recompute` 的 `fromPeriod = 目标期间`，
   `toPeriod = 最新期间`。该期间结转凭证被撤销、损益余额恢复、后续各月余额承接更新。
3. **唯一重算入口**：必须调用 `journaling.rebuild_journal(repos, scope)`（内部收口到
   `services.recompute.recompute`）；**不得**只删除结转凭证或只改局部余额。
4. **响应范围**：反结账响应必须带 `recompute` 信封；前端提示「本次重算范围：YYYY-MM 至
   YYYY-MM」，文案来自后端，前端不得自行推算。
5. **重新结账**：反结账 → 修改流水 → 重新结账后，结转额必须由同一 `_schedule` 重新计算；
   不允许复用反结账前的金额。

### 13.11 失败回退、幂等与并发

| 风险 | 设计对策 | 验收证据 |
| --- | --- | --- |
| 结账落库后重算失败，出现「半结账」 | 结账行 + 重算在同一请求事务内；任一步异常整体回滚 | 注入重算异常，`period_closings` 与 `journal_*` 均回到操作前 |
| 反结账删行后重算失败，出现「已解除封存但结转还在」 | 删除 + 重算同事务；异常整体回滚 | 注入异常后目标期间仍为已结账、结转凭证仍在 |
| 两个请求同时结账同一期间 | 账本锁串行化 + 复合主键唯一约束；后到者归一为 `409 period_already_closed` | 并发用例只成功一次，另一次 409，无 500 |
| 8 月与 9 月同时结账 | 锁内重新读取 `closed_periods` 后判定顺序；后到者 `409 earlier_period_open` | 并发用例不会出现「9 月先结」 |
| 预览后数据被改，用户仍点确认 | `previewToken` 在锁内重算比对，不一致拒绝且不落库 | 改一笔预览期间流水后提交旧令牌 ⇒ 409，无状态变化 |
| 客户端重复提交 | 已结账判定 + 唯一约束；重复请求不产生第二张凭证 | 同一请求重放两次，第二次 409，凭证数不变 |

**绝对禁止：** 先返回成功、再异步重算；吞掉重算异常；在 service 里 `try/except` 后继续提交。

### 13.12 操作日志留痕（PRD AC-7）

沿用 `services/audit.py::AuditMiddleware` 作为**唯一**日志写入路径（不在 service 里再写一份）。
为结账补结构化提取：

| 字段 | 结账 / 反结账取值 |
| --- | --- |
| `action` | `create`（结账）/ `delete`（反结账） |
| `target_type` | `closing`（沿用现有资源表） |
| `target_id` | `YYYY-MM`（期间；从请求体或路径提取） |
| `summary` / `detail` | `结账 · 2026-11 · 备注：11 月关账…` / 反结账同理，备注可空 |
| `user_id` | 请求者（JWT / API Token 解析） |
| `created_at` | 服务端时间；即「何时」 |
| `status` | 成功响应码（现有中间件只记成功写请求） |

规则：

- 结账 POST 的路径没有期间段，必须从**请求体**提取 `period` 与 `note`；
  反结账 DELETE 从路径提取期间；
- `note` 即使为空也要在 detail 中明确「备注：（空）」，避免与「没提取到」混淆；
- **不得**为审计另建业务表或第二套写入口；日志表已有的 `user_id` / `ledger_id` 快照语义不变；
- 审计写入失败按既有中间件策略记应用日志、不阻断业务；这是全仓既有取舍，本期不改。

---

### 13.13 前端架构与交互闭环

#### 13.13.1 文件与职责

| 文件 | 改动 |
| --- | --- |
| `frontend/js/core/catalog.js` | `VIEWS` 增加 `closings`；加入 `ENTERPRISE_ONLY_VIEWS` 与 `ENTERPRISE_ALLOWED_VIEWS`；**不加 `module`** |
| `frontend/js/core/router.js` | 无需新增带参路由（结账页筛选状态不进 URL；如后续要记选中月份，走查询参数并同步 encode/decode 同一对象） |
| `frontend/js/core/api.js` | 新增 `closings()` / `closingPreview(period)` / `closePeriod(payload)` / `reopenPeriod(period)`，仅转发，不算金额 |
| `frontend/js/registry.js` | 懒加载 `views/closings.js`；`VIEW_RENDERERS.closings.guard` 判 `enterprise|team`，`fallback:'dashboard'` |
| `frontend/js/views/closings.js` | 列表、汇总、月份选择器、预览弹层、二次确认、结账 / 反结账、错误码映射、刷新 |
| `frontend/js/core/recompute.js` | 复用现有范围提示；结账 / 反结账响应带 `recompute` 时按既有口径提示 |

#### 13.13.2 页面行为（三次点击闭环）

1. 侧栏「月末结账」→ 页面加载 `GET /api/closings`；
2. 点「结账」→ 预览 `GET /api/closings/preview?period=…` → 弹出确认（金额、备注、影响期间）；
3. 确认 → `POST /api/closings`（带 `previewToken`）→ 成功刷新列表并提示范围。

反结账：列表行「反结账」→ 二次确认弹层（固定说明：撤销该月结转凭证 + 重算该月及以后）→
`DELETE /api/closings/{period}` → 刷新并展示 `recompute` 范围。

#### 13.13.3 硬规则

- 金额、净利润、结转额、净资产一律**直接渲染后端字段**；前端不得相加、相减或自行判断盈亏。
- 顺序建议、`nextClosablePeriod`、阻塞期间、权限全部消费后端字段；前端不得自己按日期算。
- 无 `permissions.canClose` 时**不显示**结账按钮；无 `permissions.canReopen` 时不显示反结账按钮。
- 错误按 `code` 映射文案：`preview_stale` 后自动重新拉预览；`earlier_period_open` /
  `later_period_closed` 展示后端给出的期间列表；`closing_role_required` 提示联系 owner / admin。
- 空月份：月份选择器允许选范围内空月份，预览显示 0，确认后可封存；成功后才出现在列表。
- 个人账本：菜单不出现；`#/closings` guard 退回总览，且不得发出 closings 请求。
- 移动端不提供入口（PRD 范围外）；不得在 `frontend-mobile/` 添加该视图。

### 13.14 架构风险自评与 CTO 否决记录

#### 13.14.1 被否决的实现路线

| 路线 | 否决理由 |
| --- | --- |
| A. 前端计算顺序 / 预览金额 | 双口径必然漂移；违反「前端不做业务计算」与 AC-3 / AC-6。**否决。** |
| B. 新增 `closing_snapshots` 或在 `period_closings` 存结转金额 | 第二个真相源；反结账 / 改账后静默分叉。**否决。** |
| C. 允许任意月份结账并自动把更早月份标记为已结账 | PRD §3 / §6 明令禁止，会造成「显示未结账但损益已被结走」。**否决。** |
| D. 只在 router 或只在前端做权限判断 | MCP / 调度器 / 直接 API 可绕过。**否决**（权限必须在 service 层）。 |
| E. 反结账只删结转凭证、不重算后续期间 | 后续余额 / 报表残留旧值，违反 AC-5 / AC-6。**否决。** |
| F. 批量导入「逐行成功多少算多少」 | 命中封存月份时出现「导入一半」，违反 AC-4 的不可绕过与失败安全。**否决。** |
| G. 用系统管理员 `is_admin` 代替账本 owner / admin | 越权；`is_admin` 与账本角色正交。**否决。** |

#### 13.14.2 遗留风险与边界（需单独决策，不得由 SDE 自行实现）

| 风险 | 影响 | 本期处理 | 建议 |
| --- | --- | --- | --- |
| 全局口径变更（基准币种 / 成本方法 / 期初余额 / 科目结构 / 历史汇率）会改变已结账期间结果 | 已结账报表可能变化，但流水未动 | 不在 AC-4 的「记账入口」范围；保持现有 `GLOBAL` 重算行为 | 另开需求：存在已结账期间时，这类变更是否要求先全部反结账；由 CEO / 老板拍板后再加门槛 |
| 账本级导入 / 重置 / 清空 | 会整体替换流水与结账记录 | 本期**直接拦截**（§13.7-7） | 若未来要允许「保留结账状态的导入」，必须先设计导入合并规则与冲突策略，不得直接解禁 |
| 未来日期流水 | 可能出现在普通流水页，但不进入结账列表 | 本期按 AC-2 不列出、不可结账 | 后续如需「未来流水提醒」另开需求 |
| 空月份顺序语义 | 空月份不在列表，顺序判定只针对 `P_visible` | 本期按 §13.5.1 明确 | 若产品要求逐自然月强制，替换纯函数即可，需 PM 确认 |

### 13.15 PRD 验收标准 → 设计与机器验证映射

| PRD | 设计落点 | 机器验证（最低要求） |
| --- | --- | --- |
| AC-1 入口只对企业账本可见 | `catalog.js` 白名单 / `registry.js` guard / 后端 `closing_not_supported` | 个人账本：菜单不渲染、`#/closings` 退总览、API 404；企业 / 团队：菜单可见、可进入 |
| AC-2 结账列表准确 | `_schedule` + `P_visible` + 汇总 / 建议 | 列表只含有流水月份 + 已结账空月份；未来月份不出现；状态与 `period_closings` 一致 |
| AC-3 结账操作正确 | 单一 `_schedule` / `_snapshot` + `previewToken` | 同数据下 preview 与 close 金额逐项相等；重复结账 409；未来期间 409；结转凭证生成、损益科目归零 |
| AC-4 封存保护不可绕过 | `assert_period_open` + 覆盖矩阵 + 整批预检 + 整本账拦截 | 逐入口用例：单笔 / 批量 / 恢复 / 凭证 / 分期 / 折旧 / 定期 / 收入分摊 / 导入全部被拒；整本账导入 / 重置 / 清空 409；文案含两句关键词 |
| AC-5 反结账正确 | `reopen` + `scope_from_periods` + 单事务 | 二次确认在前端；反结账后状态未结账、结转凭证消失、损益余额恢复、该月可记账、其他月状态不变 |
| AC-6 顺序与一致性 | `evaluate_close_order` / `evaluate_reopen_order` + recompute | 乱序两种方向均 409；反结账 → 改流水 → 重新结账后金额一致、后续月份余额同步；结账页与试算平衡 / 报表一致 |
| AC-7 留痕与失败安全 | `AuditMiddleware` 结构化 + 单事务回滚 | 日志含 user / time / period / note；注入重算异常后无「半结账」；并发只成功一次 |
| AC-8 空月份与未来月份 | 月份选择器 + `P_visible` + `period_not_started` | 空月份可结账且金额为 0；结账后出现在列表；未来月份不可结账且提示明确 |


---

## 十四、设置 ·「系统架构」只读查看页（NIH-219 / NIH-225）

| 项 | 内容 |
| --- | --- |
| 文档状态 | 已定稿（技术设计基线） |
| 依据 | `docs/需求/prd.md` v1.0（2026-11-07 定稿，commit `f54b6c0`）§3 用户故事 / §4 AC-1…AC-9 / §6 五项已拍板决策 |
| 跟踪事项 | NIH-219（父）/ NIH-225（本设计）/ 后续 SDE 任务见 `docs/拆解/系统架构查看页任务拆解.md` |
| 负责 | 首席架构师（CTO） |
| 更新日期 | 2026-11-07 |
| 适用范围 | 设置卡片入口（桌面 / 移动）、架构只读页、`docs/架构/` 读取与渲染、部署打包、测试与文档同步 |

> **本章只做技术设计，不含业务代码。** 内容范围、入口可见性、独立二级页、同源读取、
> 移动端覆盖五项业务口径均以 PRD §6 / §7 为准，本章不改变任何一条。
>
> **不可让步的底线：**
>
> 1. **单一真相源**：页面展示的内容必须来自 `docs/架构/` 的当前文件，不存副本、不在前端硬编码；
> 2. **只读**：只新增 `GET` 端点，页面无任何写接口调用；
> 3. **不可越权**：只允许读取清单内的五个文件，任何路径参数、目录穿越、清单外文件一律拒绝；
> 4. **不破坏原架构**：不新增可关停模块、不新增数据表、不改变账务内核与分层依赖方向；
> 5. **失败可见**：单份文件缺失 / 超限 / 渲染失败只降级该份，不白屏；不能拿旧副本冒充新内容。

### 14.1 设计结论（先看这一张表）

| 问题 | 结论 | 理由 |
| --- | --- | --- |
| `docs/` 如何被页面取到 | **新增只读元数据 + 正文接口，读服务端磁盘上的 `docs/架构/` 原文件**；不做 `/docs` 静态目录托管，不做构建期复制 | 单一真相源成立且不产生第二份内容；目录托管会把整个 `docs/` 暴露成可枚举 URL |
| 哪些文件可读 | 服务端**固定清单**（5 项，`id` 稳定、路径写死）；请求只接受 `id`，不接受路径 | 关闭路径穿越 / 任意文件读取；将来改名只改清单并显式报「暂缺」，不靠猜 |
| 正文返回格式 | Markdown 返回**已消毒的 HTML 片段 + 目录**；架构图返回**已消毒的完整 HTML 文档**（同为 JSON 字段） | 桌面 / 移动共用一套服务端渲染结果，避免两份解析器漂移；前端不直接渲染源文件 |
| 架构图如何展示 | 前端把 `overview.html` 赋给 `<iframe sandbox="" srcdoc=...>`；服务端预先消毒并在文档头注入 CSP | iframe 隔离原图自带 CSS / 页内锚点，不污染产品页面；不需要让 iframe 携带 Bearer 令牌 |
| 权限 | 登录用户可读（与「能打开设置页」一致）；`get_current_user` 必须显式注入 | PRD 决策 1 已拍板所有设置页用户可见；只读内容仍不能匿名暴露 |
| 缓存 | 两个接口均 `Cache-Control: no-store`；前端不持久缓存，每次进入 / 切换重新取 | 落实 AC-4「改 docs 后刷新即新」；现有 `/api` 默认不进 SW 缓存 |
| 缺文件 / 失败 | 200 + 清单逐项状态；某份 `missing` / `unavailable` 显示「该文档暂不可用」，其余照常 | 落实 AC-5，杜绝整页 500 / 静默留白 |
| 部署 | 镜像必须按清单精确打包 `docs/架构/` 五份文件（当前镜像完全未带 `docs/`） | 否则本地通过、生产 100% 缺失；这是本期交付的一部分 |
| 新增模块 / 表 | **不新增**。挂在现有 `routers/meta.py` 的 `/api/meta` 前缀下（新文件 `services/architecture_docs.py` + `services/architecture_render.py`） | 它是只读静态元数据，与 `version-history` 同族；不构成可关停业务模块，不需要迁移 |

### 14.2 方案取舍：为什么不选另外两条路

| 方案 | 单一真相源 | 安全边界 | 失败可见 | 结论 |
| --- | --- | --- | --- | --- |
| A. `app.mount("/docs", StaticFiles(...))` 静态托管整目录 | 是 | **差**：目录可枚举、任意 `.md` 可读；HTML 与应用同源可执行；无法按文件返回结构化缺失状态 | 中（404 无上下文） | **否决** |
| B. 构建期把内容嵌入前端 bundle / 复制进 `frontend/` | 否（生成副本） | 中 | 差（发版才更新，必然漂移） | **否决**（直接违反 PRD 决策 4） |
| C. 只读 API + 服务端白名单读取、渲染与消毒 | **是**（每请求现读） | **好**（只能按 id 取五份，正文消毒、图隔离） | **好**（逐份状态） | **采纳** |

> **CTO 否决记录：** 方案 A / B 均不得由 SDE 以「实现更简单」为由改回。若将来要改成静态托管，
> 必须重新设计白名单、鉴权、CSP / frame 隔离与缺失语义，另开评审，不能夹带。

### 14.3 分层落点与依赖方向

```
frontend/js/views/architecture.js ─┐
frontend-mobile/src/views/ArchitectureView.vue ─┤
                                                ▼
                     GET /api/meta/architecture        （清单）
                     GET /api/meta/architecture/{docId} （单份正文）
                                                ▼
                     routers/meta.py（薄：参数 + 鉴权 + 响应头）
                                                ▼
                     services/architecture_docs.py
                     services/architecture_render.py
                       ├─ 固定清单 / 路径校验 / 大小上限
                       ├─ 读取 docs/架构/ 当前文件
                       ├─ kind → renderer 注册表
                       │    ├─ markdown：解析 → 消毒 → outline
                       │    └─ html：消毒 → CSP 注入
                       └─ 逐份状态（available / missing / unavailable / too_large）
```

| 层 | 落点 | 允许 | 禁止 |
| --- | --- | --- | --- |
| Controller | `backend/app/routers/meta.py`（新增两个 `GET`） | 接 `docId`、注入 `get_current_user`、设置 `Cache-Control`、选择 DTO | 拼文件路径、读文件、解析 Markdown、判断缺文件 |
| Contract | `backend/app/schemas/contracts.py` + `schemas/__init__.py` | 清单项 / 文档出参 / 状态枚举；字段用 camelCase | 把 `Path` / 文件系统细节暴露成 API 字段 |
| Service（文档） | `backend/app/services/architecture_docs.py`（**新文件**） | 固定清单、根目录注入、读取、路径 / 大小 / UTF-8 校验、逐份状态 | 发 HTTP、返回 `FileResponse`、依赖 `Request`；把 5 份文档拆成 5 个 service |
| Service（渲染） | `backend/app/services/architecture_render.py`（**新文件**） | `DocumentRenderer` 协议 + 注册表；`markdown` / `html` 各一个实现；消毒、outline、CSP 注入 | 在 router 或前端写 `if kind == ...` 的第二套分支；把渲染逻辑塞回 docs service |
| Frontend desktop | `frontend/js/views/architecture.js`（新视图）+ `core/api.js` | 取清单 / 取正文 / 目录跳转 / 安全 iframe / 返回系统设置 | 直接 `fetch('/docs/...')`、前端解析 Markdown、复制正文、写任何接口 |
| Frontend mobile | `frontend-mobile/src/views/ArchitectureView.vue` + `src/api/index.js` + 路由 | 复用同一 API 契约，只做可读布局与横向滚动 | 复制桌面渲染实现、把完整 HTML 图塞进主页面、白屏 |
| Deploy | `deploy/Dockerfile` + `.dockerignore` | 按清单精确复制 5 份文件 | 把整个 `docs/` 或真实 `data/` 打进镜像 |
| Tests | `backend/tests/architecture_docs_test.py` / `frontend/tests/e2e_test.py` / `frontend-mobile/tests/mobile_e2e_test.py` | 清单完整性、鉴权、缺失、穿越、同源刷新、只读、移动端不破版 | 用真实 `config.yaml` / 真实账本做写入测试 |

**依赖方向不变：** 新 service 只依赖标准库、渲染库与 `core/config.py` 的目录常量；不 import `routers`、
不 import `modules`、不 import `db`。`routers/meta.py` 已经属于核心路由，**不新增可关停模块**，
因此 `setup.cfg` 的 `core-no-modules` / `modules-no-cross` 契约无需放宽。

### 14.4 同源读取方案与安全边界

#### 14.4.1 唯一清单（服务端常量，不允许前端传路径）

| 顺序 | `id` | 源文件（相对仓库根） | 标题 | `kind` | 页面呈现 |
| --- | --- | --- | --- | --- | --- |
| 1 | `overview` | `docs/架构/前后端架构图.html` | 可视化架构图 | `html` | 沙箱 iframe |
| 2 | `frontend` | `docs/架构/前端架构.md` | 前端架构 | `markdown` | 正文标签 |
| 3 | `backend` | `docs/架构/后端架构.md` | 后端架构 | `markdown` | 正文标签 |
| 4 | `modules` | `docs/架构/模块化架构.md` | 模块化架构 | `markdown` | 正文标签 |
| 5 | `checklist` | `docs/架构/新增模块清单.md` | 新增模块清单 | `markdown` | 正文标签 |

> 清单是**唯一真相源**：页面标签、缺失提示、测试断言都从这一份派生。SDE 不得在前端再写一份
> 文件名列表；前端只消费接口返回的 `documents[]`（含 `id` / `title` / `kind` / `status`）。
>
> 文件改名 / 删除时：清单保留该 `id`，该份返回 `status: "missing"` + 明确提示；**不得**改为
> 「自动扫描目录发现新文件」。自动扫描会引入未审阅内容，违反 AC-8 的敏感性边界。

#### 14.4.2 根目录定位与路径校验

- 根目录由 `core/config.py` 的 `PROJECT_DIR / "docs" / "架构"` 派生。新增
  `Settings.architecture_docs_dir` 只读 property（与 `frontend_dir` / `frontend_mobile_dir` 同款）；
  **不允许**通过请求参数改目录。
- service 函数接受 `root: Path` 参数（router 传 `settings.architecture_docs_dir`），便于测试用临时目录，
  但 `root` 不得来自 HTTP 入参。
- 每个文件用 `root / 固定文件名` 拼接后 `resolve()`，再断言
  `resolved.is_relative_to(root.resolve())`；符号链接指向目录外、非普通文件、读取异常一律
  `unavailable`。
- 只接受清单内 `id` 的枚举校验；未知 id 返回 `404`，**不**把它拼进任何路径再尝试读。
- 大小上限按单文件设置（`MAX_DOC_BYTES`，以现有最大文件 `119787` 字节为基线留合理余量，
  具体值由测试钉住）；超限返回 `too_large`，不得把整个文件读进内存后再报错。
- 只允许 UTF-8；`UnicodeDecodeError` 归一为 `unavailable`，响应里不回显文件系统路径、异常堆栈或
  绝对目录（防止部署路径泄露）。

#### 14.4.3 敏感信息防线（AC-8）

- **源头**：本期不改 `docs/架构/` 内容；SDE 上线前必须对这五份文件跑凭据模式扫描
  （`password` / `secret` / `token` / `连接串` / `postgresql://` 等），命中项逐个确认是「讲概念」
  还是「真实凭据」。真实凭据必须先由文档 owner 改为占位符，**不得**在渲染层用正则偷偷替换正文
  （那会造成「页面与 docs 不再同源」，违反 AC-4）。
- **出口**：Markdown 渲染只输出白名单标签 / 属性；禁止 `<script>`、`<style>`、`<iframe>`、
  `<object>`、`<embed>`、`<form>`、`<input>`、事件属性（`on*`）、`javascript:` / `data:` 链接。
  架构图可保留自身 `<style>` / `style=`（它是自包含可视化文档），但只在沙箱 iframe 中生效。
- **禁止**接口返回源文件绝对路径、环境变量值或 `.env` 内容；`updatedAt` 只返回规范化 ISO 时间，
  且不作为缓存依据。

### 14.5 架构图的处理方式（同源、隔离、无脚本）

`前后端架构图.html` 是一份完整独立 HTML 文档（含自带 `<style>`、页内锚点、无脚本）。若直接
`innerHTML` 塞进应用页面，会与产品主题 CSS 互相污染，页内 `#anchor` 还会被 hash 路由当成换页
（同 `views/changelog.js` 已记录的坑）。因此采用：

1. **同一内容接口**返回 `overview` 的 `html` 字段：服务端读取源文件 → 消毒 → 在 `<head>` 顶部
   注入 CSP meta → 作为 JSON 字符串返回。
2. **前端用 `iframe.srcdoc`**，属性固定为
   `sandbox=""`、`referrerpolicy="no-referrer"`、`loading="lazy"`，并设置 `title="可视化架构图"`。
   沙箱为空 = 禁止脚本 / 表单 / 弹窗 / 顶层导航，但保留样式与同文档锚点。
3. **注入的 CSP meta**：
   `default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src 'none'; script-src 'none'; connect-src 'none'; form-action 'none'; base-uri 'none'`。
   `frame-ancestors` 在 meta 中不生效，由服务端响应头 / 部署层的同源策略承担；当前 nginx
   `X-Frame-Options: SAMEORIGIN` 不阻碍本页自身 iframe。
4. **消毒规则（`overview`）**：允许 `html/head/title/body/style/div/span/section/nav/main/header/footer/
   h1-h6/p/br/hr/strong/em/b/i/u/s/code/pre/blockquote/table/thead/tbody/tr/th/td/ul/ol/li/a`；
   允许 `id`（安全字符集）、`class`、`style`、`href`（**仅 `#...` 页内锚点**）；删除其余属性与标签。
   内联 `<style>` / `style=` 必须先移除 `@import`、`url(...)`（除 `data:` 图片外）与 `expression(...)`；
   即使 CSP 已兜底，消毒层也不得依赖「浏览器会拦住」。
5. **不允许**把未消毒的图 HTML 直接交给前端，也不使用 `allow-scripts` / `allow-same-origin`。
   前端只允许把服务端返回的 `html` 赋给 `iframe.srcdoc`，不得改写或拼接。
6. 若 `iframe.srcdoc` 中的同文档锚点在目标浏览器不可用，**不得**为此开启脚本；SDE 必须在
   Chromium / Safari / Firefox 实测后，选择「保留页内滚动」或由前端在 iframe 外提供图目录，
   并在任务验收中记录结论。
7. 移动端同一接口 + 同款 iframe；容器允许横向滚动 / 缩放，不设固定像素宽度导致破版。

#### 14.5.1 Markdown 内的相对链接与图片

四份 Markdown 里有大量 `../../backend/...` / `../核心/...` 相对链接（指向仓库文件和别的文档），
本期**不托管** `/docs` 与仓库源码，因此这些链接不能原样点开。处理规则固定如下，
**不得**因为「看起来能点」而放开目录托管：

| 链接类型 | 处理 | 理由 |
| --- | --- | --- |
| `#页内锚点` | 保留；点击 `scrollIntoView` | 同文档导航，不离开页面 |
| `http(s)://` 外链 | 保留，`rel="noopener noreferrer"`，新标签打开 | 不是仓库内部路径，不涉及目录暴露 |
| 相对路径（`.md` / 源码 / 目录） | **降级为不可点文本 + `title="该链接指向仓库内文件，请在仓库中查看"`** | 页面不托管仓库文件；强行改写 URL 会 404 或误入前端路由 |
| 图片 `![](...)` 相对路径 | 不渲染图片，显示 alt 文本 + 「图片见仓库」 | 不暴露本机路径，不让页面发额外文件请求 |

服务端渲染器据此改写链接与图片属性；前端**不得**再用 `href` 正则二次加工（否则桌面 / 移动
各一套规则）。AC-3 要求的是「五份内容齐全」，不是「所有跨文档链接都可点」；SDE 不得为了
让链接可点而新增 `/docs` 静态托管或任意文件代理接口。

> **为什么不是把图转成 SVG / PNG**：那会产生派生副本，文档一改就要重新生成，违反单一真相源；
> 且会丢掉图里的文字说明与页内导航，违反 AC-3 / AC-7。

### 14.6 API 契约（技术防腐）

两个接口都挂在 `routers/meta.py` 的 `/api/meta` 前缀下，显式 `Depends(get_current_user)`，只读 `GET`。
响应使用 `schemas/contracts.py` 的 DTO（`CamelModel`），错误沿用项目现有 `detail` + HTTP 状态码；
**不新造第二套信封**。

#### 14.6.1 清单接口

```http
GET /api/meta/architecture
Authorization: Bearer <token>
Cache-Control: no-store
```

```json
{
  "schemaVersion": 1,
  "documents": [
    {
      "id": "overview",
      "title": "可视化架构图",
      "kind": "html",
      "status": "available",
      "updatedAt": "2026-11-07T08:12:34Z",
      "size": 119787,
      "message": null
    },
    {
      "id": "frontend",
      "title": "前端架构",
      "kind": "markdown",
      "status": "available",
      "updatedAt": "2026-11-07T08:12:34Z",
      "size": 26468,
      "message": null
    },
    {
      "id": "backend",
      "title": "后端架构",
      "kind": "markdown",
      "status": "missing",
      "updatedAt": null,
      "size": null,
      "message": "该文档暂不可用"
    },
    {
      "id": "modules",
      "title": "模块化架构",
      "kind": "markdown",
      "status": "available",
      "updatedAt": "2026-11-07T08:12:34Z",
      "size": 55929,
      "message": null
    },
    {
      "id": "checklist",
      "title": "新增模块清单",
      "kind": "markdown",
      "status": "available",
      "updatedAt": "2026-11-07T08:12:34Z",
      "size": 16211,
      "message": null
    }
  ]
}
```

- `schemaVersion`：契约版本；结构变更必须升版并保留旧前端兼容，**不得**静默改字段语义。
- `documents`：**必须恰好 5 项、顺序固定**；缺文件不删项，而以 `status` 表达。
- `status` 闭集：`available` / `missing` / `unavailable` / `too_large`。
- `kind` 闭集：`markdown` / `html`。
- `message`：面向用户的中文短句；不得含绝对路径、异常类名、堆栈或真实凭据。
- `updatedAt`：可为 `null`；前端只用于辅助说明，**不作为缓存依据**。

#### 14.6.2 正文接口

```http
GET /api/meta/architecture/{docId}
Authorization: Bearer <token>
Cache-Control: no-store
```

`docId` 只允许上表五个 id。成功响应：

```json
{
  "id": "backend",
  "title": "后端架构",
  "kind": "markdown",
  "status": "available",
  "html": "<h1 id=\"arch-backend-1\">后端架构</h1>...",
  "outline": [
    { "level": 2, "text": "一、后端全景", "anchor": "arch-backend-2" },
    { "level": 3, "text": "三条不变式", "anchor": "arch-backend-3" }
  ],
  "message": null
}
```

- `html`：**只来自服务端对当前源文件的渲染与消毒结果**。Markdown 文档为片段；`overview` 为完整
  文档（含注入的 CSP meta）。前端使用 `innerHTML` 时只渲染该字段，禁止再拼接用户输入。
- `outline`：由渲染器生成，锚点稳定、页内可用 `scrollIntoView`；不得用裸 `#anchor` 链接
  （会触发外层 hash 路由换页，沿用 `views/changelog.js` 的做法）。`overview` 的 `outline` 可为空数组。
- 缺失 / 超限 / 读取失败仍返回 `200` 且 `status != available`、`html: null`、`outline: []`，
  便于页面只降级这一份；未知 `docId` 返回 `404`（`detail` 用稳定英文码
  `architecture_doc_not_found`）。
- **不得**在 `html` 里回显源文件的绝对路径链接或本机目录结构。

#### 14.6.3 契约纪律

- 前端只消费 `documents[]` 与上述字段，**不得**自行推导文件名或标题顺序；新增第 6 份文档必须
  同时改服务端清单、测试与本文，不能只在前端加标签。
- API 字段一律 camelCase（沿用全站契约）；Python 内部可用 snake_case，但出参必须转换。
- 前端按 `kind` / `status` / HTTP 状态分支，禁止匹配中文 `message`。
- 新增端点必须同步 `backend/app/routers/README.md` 的接口计数与 `check_doc_counts.py` 期望值；
  不新增数据库表，故无 Alembic 迁移。

### 14.7 入口与路由归属（桌面 / 移动）

#### 14.7.1 桌面端

- 「系统信息」卡片头部右侧新增**真链接** `<a class="btn sm" href="#/architecture">系统架构</a>`，
  与「版本历史」并排；不改成 `data-act` 按钮，保证中键新标签 / 右键复制（AC-2）。
- 新视图 `architecture` 加入 `frontend/js/core/catalog.js::VIEWS`，标 `hidden: true`（不进主菜单，
  只为页面标题 / 面包屑查表）；不设置 `module` 闸，因为「所有能打开设置页的用户可见」。
- `frontend/js/registry.js` 新增 `lazy()` + `VIEW_RENDERERS.architecture`：
  - 无账本类型 `guard`（个人 / 企业 / 团队均可看）；
  - `load` 只取清单；正文按标签按需取，避免一次下载五份大文档；
  - `render` 交给 `views/architecture.js`。
- 页面默认标签为 `overview`；标签状态只放模块内，**不写 URL 查询参数**（避免 `VIEW_ROUTES` 单边
  漂移；PRD 未要求分享某个标签）。刷新后回默认标签是可接受的。
- 返回按钮落回 `#/settings/storage`（系统设置标签），文案「← 返回系统设置」；页面标题 / 面包屑
  由 `VIEWS` 的 `lbl: '系统架构'` 自动生成，不另写一套。

#### 14.7.2 移动端（Vue + Vant）

- `frontend-mobile/src/views/SettingsView.vue` 的「关于」分组新增
  `van-cell title="系统架构" is-link @click="router.push({ name: 'architecture' })"`；
  不隐藏入口，不依赖管理员标记（决策 1）。
- `frontend-mobile/src/router/index.js` 新增 `/architecture` 路由（懒加载 `ArchitectureView.vue`），
  在未登录守卫下与设置页同权；返回按钮优先 `router.back()`，无历史时回 `settings`。
- 移动端布局：顶部标题 + 返回；横向可滚动标签条（5 份）；正文区域允许横向滚动；架构图 iframe
  `width:100%`、高度基于视口，内部允许横向滚动。**不得**隐藏架构图或只显示「请用桌面端」
  （违反 AC-9）。
- Tabbar：架构页不属于 `accounts` / `reports` / `settings`，`App.vue` 的 `showTabbar` 自然不显示；
  返回设置后恢复。不要为了保留 tabbar 把架构页硬算进设置 tab。

#### 14.7.3 路由归属与不变量

| 视图 | 归属 | URL | 是否进菜单 | 守卫 |
| --- | --- | --- | --- | --- |
| 系统架构（桌面） | 设置二级页 | `#/architecture` | 否（`hidden`） | 登录态 + 无账本类型限制 |
| 系统架构（移动） | 设置二级页 | `/m/#/architecture` | 否 | 登录态 + 无账本类型限制 |
| 系统设置 | 现有设置标签 | `#/settings/storage` | 设置页标签 | 现有 |
| 架构内容 | 只读 API | `/api/meta/architecture` | 无 | `get_current_user` |

> **不允许**把架构页注册成可关停模块、业务路由或新的侧栏一级菜单；它没有「关停」语义，
> 也不是账本业务。把它注册成模块会触发 `MODULES` / 模块卡片 / 契约清单的连锁改动，
> 属于架构劣化。

### 14.8 只读渲染与页面结构

页面结构（桌面 / 移动同构）：

```
返回系统设置
系统架构（标题 + 说明：内容直接来自 docs/架构，文档更新后刷新即最新）

[可视化架构图] [前端架构] [后端架构] [模块化架构] [新增模块清单]   ← 标签条
┌────────────────────────────────────────────────────────────┐
│ 当前文档标题 + 状态徽标（可用 / 暂缺 / 不可用 / 过大）      │
│ 目录（仅 Markdown）：分节列表，点击 scrollIntoView          │
│ 正文（服务端返回的消毒 HTML；表格 / 代码块可横向滚动）      │
│   或 架构图 sandbox="" iframe（srcdoc，CSP meta）            │
└────────────────────────────────────────────────────────────┘
```

- **标签**：从 `documents[]` 渲染，不硬编码；桌面用按钮 + 切换状态，移动用横向滚动按钮；默认
  `overview`。
- **目录**：只取 `outline` 中 `level <= 3` 的条目；点击用 `scrollIntoView({block:'start'})`，
  不写裸 `#anchor`，避免 SPA hash 路由误判。
- **视觉**：沿用 `card` / `muted` / `btn` / `md-body` 等既有类；暗色主题跟随 `data-theme`；
  不引入新的全局 CSS 框架。Markdown 正文使用现有 `.md-body` 排版规则（可扩展 `md-h1..h6`
  字号，但不重写一套）；移动端用 scoped CSS 复刻同等排版，不 import 桌面 CSS。
- **只读**：不渲染任何保存、上传、删除、编辑按钮；不调用 `PATCH` / `POST` / `PUT` / `DELETE`。
- **错误**：清单接口失败 → 页面级错误卡片 + 重试按钮（仍是只读 GET）；单份正文失败 → 该标签
  显示状态与提示，其他标签可继续切换。

### 14.9 失败 / 缺失文件的降级表现（AC-5）

| 情形 | 服务端 | 页面 | 不允许 |
| --- | --- | --- | --- |
| 文件存在且可读 | `200`，`status: available` | 正常渲染 | — |
| 文件被删 / 改名 | `200`，`status: missing`，`message: 该文档暂不可用` | 该标签显示明确提示；标签保留位置，可切走 | 静默空白、把标签删掉、拿上一次内容顶上 |
| 文件不可读 / 非普通文件 / 符号链接越界 | `200`，`status: unavailable` | 同「暂缺」；不显示内部异常 | 500、堆栈、绝对路径 |
| 文件超限 | `200`，`status: too_large`，提示「文档过大，暂不可展示」 | 该份降级，其余正常 | 把超限文件截断后冒充全文 |
| 渲染 / 消毒失败 | `200`，`status: unavailable`，提示「该文档暂不可用」 | 该份降级，不输出半成品 HTML | 回退到原文 / 关闭消毒 |
| 清单接口本身失败（网络 / 500） | — | 页面级错误 + 重试；不白屏 | 只画一个空壳 |
| 图消毒后 HTML 为空 | `status: unavailable` | iframe 不创建，显示该标签的文本提示 | 空白 iframe |
| 5 份全缺 | 清单仍返回 5 项，均 `missing` | 页面显示逐项提示，不整页报错 | 404 页面 |

- 前端**不做**「服务端没返回就自己读 `/docs/...`」的兜底；那会绕过鉴权与消毒。
- 前端**不做**本地持久缓存（localStorage / IndexedDB）；每次切标签重新取，刷新必新。SW 已明确
  不缓存 `/api/**`，不需要改其规则。
- 失败提示文案统一由服务端 `message` 或前端固定短句提供，不拼接技术细节。

### 14.10 权限与可见性判定

- **入口可见性**：所有登录用户可见（PRD §6 决策 1）。桌面端不设 `adminOnly`，移动端不设 `isAdmin` 判断；
  不得因为「架构」听起来像管理员功能而自行加门槛。
- **读取权限**：两个端点都显式 `Depends(get_current_user)`；匿名请求 `401`，禁用用户 `401`，
  与现有鉴权守卫一致。不要仅依赖 `get_repos` 的软隔离。
  ⚠️ 现有 `auth_guard_test.py` 把整个 `/api/meta` 前缀列为免检，**不会**替本页拦住漏鉴权；
  因此专用测试必须直接断言匿名 `401`，并做「去掉 `Depends(get_current_user)` ⇒ 红」的反向验证。
- **数据范围**：架构文档不含账本数据，不按 `ledger_id` 过滤；但仍要求登录，不能做成公开静态。
- **敏感信息**：AC-8 是硬约束；服务端只返回白名单内容，前端不展示源码绝对路径。若扫描发现
  源文档含真实凭据，**阻断交付**并回 PM / 文档 owner 修订源文件，不在页面里做「打码副本」。
- **权限测试**：匿名 `401`、普通用户 `200`、管理员 `200`、禁用用户 `401`；入口在个人 / 企业 / 团队
  三种账本下均可见；移动端同样。鉴权证据以专用测试为准，不得只引用 `/api/meta` 的既有豁免。

### 14.11 数据库 Schema 契约

**本期无数据库结构变更。**

- 不新增表、不新增列、不新增索引、不改枚举；不需要 Alembic 迁移。
- 架构文档清单是**代码内不可变常量**（`ARCHITECTURE_DOCUMENTS`），不落库、不可由用户配置；
  这样不会出现「数据库里说有一份、磁盘上没有」的第二真相源。
- `updatedAt` / `size` 是读取时的文件事实，不持久化；页面不把它们当缓存键。
- 若将来要求「后台维护架构文档清单」，必须另开需求，先设计权限、审计与数据库 Schema
  （至少需要 `id` / `file_name` / `title` / `kind` / `sort_order` / `enabled` / `updated_at`），
  不得在本期偷偷把常量改成表。

### 14.12 部署、打包与缓存

- **Dockerfile**：当前只 `COPY backend/` 与 `frontend/`，`.dockerignore` 还整目录排除 `docs/`；
  本期必须新增精确 `COPY docs/架构/前后端架构图.html ... /app/docs/架构/`（路径与 `PROJECT_DIR`
  推导一致），并在 `.dockerignore` 中为这五份文件加例外。不得为了省事把整个 `docs/` 打进镜像。
  ⚠️ Docker 不能在被排除的父目录下直接 `!` 反选文件（`docs/` 被排除时，
  `!docs/架构/前端架构.md` **不会生效**）；因此 `.dockerignore` 必须写成
  `docs/**` + `!docs/` + `!docs/架构/` + 逐份 `!docs/架构/<文件名>`，
  再由 Dockerfile 显式 COPY 五个文件。构建测试必须验证镜像内确实只有这五份。
- **本地开发**：`PROJECT_DIR` 已指向仓库根，`docs/架构/` 可直接读取；不需要配置项。
- **nginx / 反代**：架构接口都是 `/api/**`，沿用现有鉴权与 gzip；iframe 使用 `srcdoc`，不产生
  额外 URL，也不需要放宽 nginx 的 `X-Frame-Options: SAMEORIGIN`。若未来改成真实 iframe URL，
  必须重新评估跨域 `frame-ancestors`，不得改为 `*`。
- **缓存**：清单 / 正文均 `Cache-Control: no-store`；前端不使用 SW 缓存；
  `StaticCacheControlMiddleware` 只覆盖静态路径，不受影响。图随正文返回，不单独缓存。
- **自更新**：应用内「一键更新」走 **GitHub Release**（`releases/<版本>/` + `current` 软链，
  见 `docs/核心/系统更新机制.md`）。默认 Compose 形态把 `releases/` 放在命名卷里，
  因此**代码烤进镜像**也能一键更新；更新包包含 `docs/架构/` 五份，随新版本一起刷新。
  旧版本目录原地保留 —— 更新失败或新版本起不来时可一键回滚（切软链）。
  页面本身不需要额外迁移或单独构建。

### 14.13 扩展性：以后新增一份架构文档

扩展点固定为**服务端清单 + kind 渲染注册表 + 前端消费清单**，不散落在硬编码里：

1. 服务端 `ARCHITECTURE_DOCUMENTS` 加一项（`id` / 文件名 / 标题 / `kind`）；
2. 若 `kind` 已存在，只加数据；若新增格式，实现并注册新的 `DocumentRenderer`；
3. `routers/meta.py` 的 `docId` 闭集与 DTO 同步；
4. 部署 COPY 清单加该文件；
5. 前端**不用改**：标签从 `documents[]` 渲染，正文按 `id` 取；
6. 测试增加「清单数 / 每个 id 可读 / 缺失语义」；文档计数与 API 计数同步。

> 若新增文档是 PDF / 图片等格式，先评审是否允许嵌入、如何消毒与降级；不要把它塞进 Markdown
> 渲染器，也不要新增第二套页面。当前 `kind` 闭集为 `markdown` / `html`，扩展前必须升
> `schemaVersion` 并保留旧前端兼容。

### 14.14 PRD 验收标准 → 设计与机器验证映射

| PRD | 设计落点 | 机器验证（最低要求） |
| --- | --- | --- |
| AC-1 入口存在且位置正确 | `views/settings/storage.js` 系统信息卡片头部 `<a href="#/architecture">`；移动端 `SettingsView.vue` 关于分组 | 桌面 / 移动断言入口文本与相邻「版本历史」；点击后 URL 与标题为系统架构；无 404 / 空白 |
| AC-2 打开方式与返回语义 | `catalog.js` `VIEWS` + `registry.js`；真链接；返回 `#/settings/storage` | `href` 可复制 / 中键；直接打开 `#/architecture` 可用；返回落系统设置；前进后退可用；`document.title` 含「系统架构」 |
| AC-3 内容齐全 | 服务端清单 5 项；标签渲染 `documents[]`；图 + 四份 Markdown | 清单固定 5 项、顺序固定；每份 `available` 且标题对应；五个标签均可打开 |
| AC-4 内容与 docs 同源 | 每请求现读；`no-store`；无前端副本 / 无 localStorage | 修改临时 docs 源文件后重取，正文包含新字符串；镜像构建后端点仍能读到；前端源码无硬编码正文 |
| AC-5 缺失与失败可见 | 逐份 `status` + `message`；渲染失败降级 | 删除 / 改名 / 置不可读 / 超限分别断言状态；其余四份仍可读；页面不白屏；响应无堆栈 / 绝对路径 |
| AC-6 只读、无写操作 | 仅两个 `GET`；页面无写按钮 | 路由测试枚举 `/api/meta/architecture**` 仅 GET；浏览器点击 / 切换标签不产生非 GET 请求；页面无 save / edit / delete 控件 |
| AC-7 视觉与可读性 | 复用 `card` / `md-body` / `.btn`；目录 `outline`；图 iframe | 暗色 / 浅色主题下正文对比可读；目录可跳转；图非空白、非代码文本；桌面截图检查（可选） |
| AC-8 权限与敏感信息 | `get_current_user`；白名单 / 消毒；源文档凭据扫描 | 匿名 401、普通 / 管理员 200、禁用 401；正文无 `script` / `on*` / `javascript:`；源文档扫描无真实凭据；接口响应无绝对路径 |
| AC-9 移动端 | 移动路由 + `ArchitectureView.vue` + 同 API | 390×844 视口可打开五份；iframe 可横向滚动；无 JS 异常；无横向溢出破版；返回设置 |

### 14.15 架构风险自评与 CTO 否决记录

#### 14.15.1 被否决的实现路线

| 路线 | 违反 | 结论 |
| --- | --- | --- |
| 直接挂 `/docs` 静态目录 | 目录可枚举、可执行 HTML、无法逐份降级，安全边界不可控 | **否决** |
| 构建期复制正文进 `frontend/` | 产生第二真相源，违反 PRD 决策 4 / AC-4 | **否决** |
| 前端用 `fetch('/docs/...')` 自行解析 Markdown | 绕过鉴权 / 白名单 / 消毒；桌面与移动两份解析器漂移 | **否决** |
| 把未消毒的图 HTML 直接塞进主页面 | 样式污染、事件属性 / 未来脚本执行、页内锚点干扰路由 | **否决** |
| 给 iframe 加 `allow-scripts` 或 `allow-same-origin` | 放大 XSS 与越权面，且没有必要 | **否决** |
| 把架构页做成可关停模块或新一级菜单 | 触发模块四道闸与契约清单连锁改动，语义也不对 | **否决** |
| 为「避免重复请求」把正文复制进前端常量 / localStorage | 文档更新后旧内容冒充新内容，违反 AC-4 / AC-5 | **否决** |
| 发现源文档含真实凭据时用正则替换后展示 | 页面与 docs 不再同源，且掩盖了源头问题 | **否决**（改为阻断并修订源文件） |

#### 14.15.2 遗留风险与边界

| 风险 | 影响 | 本期处理 | 建议 |
| --- | --- | --- | --- |
| 新增 Markdown 渲染 / 消毒依赖 | 供应链面与 XSS 风险 | 只允许维护活跃、可锁版本的库；必须配置标签 / 属性白名单；测试含恶意样例 | 推荐 `markdown-it-py` + `nh3`；替换必须 CTO 评审并记录理由 |
| Mermaid 代码块 | 页面显示为代码块而非图 | 本期**只做代码块展示**，不引入 Mermaid 运行库；已有 HTML 图承载可视化 | 若 PM 要求 Mermaid 渲染，另开需求评估安全与性能 |
| 架构图 HTML 未来引用外部资源 | CSP 会阻断，图显示不全 | 当前图自包含；文档 owner 保持自包含 | 文档评审：新增外链先评估，不得放宽 CSP |
| `srcdoc` 内页内锚点兼容性 | 个别浏览器可能不滚动 | 任务中实测 Chromium / Firefox / Safari；失败时保留滚动，不开脚本 | 不接受「开 allow-scripts 换锚点」 |
| 文档体积增长 | 正文 / 图加载变慢 | 单文件上限 + 逐份按需加载 | 超过上限时拆分文档，而不是截断 |
| 并发更新与读取 | 读到的文件可能正在被写 | 只读场景可接受；读取失败按 `unavailable` 降级 | 编辑器应原子替换文件；不做文件锁 |
| 部署遗漏 `docs/架构/` | 生产全缺失 | Dockerfile + 构建后镜像内请求清单验证 | 上线检查清单固定包含「生产镜像请求清单接口」 |

---

## 十五、前端 UI 架构与设计系统基线（NIH-258）

### 15.1 范围与结论

- 适用范围：桌面 `frontend/**` 与移动 `frontend-mobile/src/**` 的展示层；不改变后端分层、API 契约、Schema 与业务口径。
- 现状：桌面已有完整主题/强调色/壁纸/玻璃拟态与 `--font-num`；移动端是独立的 Vue 3 + Vant 实现，token 更精简，且语义色（收入/支出/警告）、圆角档位、数字字体与桌面不一致。
- 结论：不重写视觉，先建立**共享语义 token 名**与**统一验收口径**；桌面与移动不共享运行时代码，但共享同一套 token 语义与状态/可访问性清单。
- 项目级落地细节（差异表、token 映射、组件清单、首批任务与写集）见 `docs/架构/前端UI设计系统.md`；全团队基线见 NIH-258 文档 `ui-design-system` / `ui-collaboration`。

### 15.2 展示层依赖方向（不得反向）

```
views → js/ui 或 src/components → core/store 或移动状态适配 → core/api.js 或 src/api/index.js → 后端 API
```

- `views/` 不直接 `fetch`、不直接读写业务持久化、不做金额/余额/权限计算。
- `core/api.js` / `src/api/index.js` 是唯一数据出入口；错误信封统一解析。
- 展示组件不依赖具体页面状态；同一交互不得存在第二份复制实现。

### 15.3 UI 硬规则（与 `docs/规范/coding-standards.md` 同等效力）

1. 颜色、间距、圆角、阴影、字号、动效只允许在 token 层定义；业务样式只消费 token。第一阶段采用“新增规范别名、不一次性重命名旧变量”的方式，避免视觉回归。
2. 每个数据视图必须覆盖 loading / empty / error / disabled（或无权限）/ partial 状态；只做正常态不算完成。
3. 360 / 768 / 1280 三档响应式无溢出；键盘全流程可用、focus-visible、弹窗 ESC 与焦点回归通过。
4. 金额、余额、汇总、权限、可结账期间直接渲染后端字段；前端只格式化，不做第二套口径。
5. 需要新增接口字段、错误码、数据模型或依赖时，先由 Atlas 更新本文/契约，再派 SDE；设计师不得改后端、契约或 mock 绕过。
6. UI 代码仍走既有流程：Atlas 边界复核 → QA 独立复核 → 通过才 done；不得自审自过或跳过 QA。

### 15.4 首批任务与门

| 任务 | 优先级 | 依赖 | 验收 |
| --- | --- | --- | --- |
| LA-UI-01 UI 现状审计与基线映射 | P0 | 无 | 审计文档 + 全视图/Token/组件/状态问题清单；不改代码 |
| LA-UI-02 设计令牌统一（第一阶段） | P0 | LA-UI-01 | 桌面/移动共享语义 token；品牌色保留；无新增硬编码；浅/深色截图；构建通过 |
| LA-UI-03 关键页面状态与键盘可访问性收口 | P1 | LA-UI-02 | 登录/工作台/流水三处；三视口 + 键盘路径；QA 通过 |
| LA-QA-01 令牌统一独立复核 | P0 | LA-UI-02 | 按 `UI-DESIGN-SYSTEM.md` 第八节逐项证据 |
| LA-QA-02 关键页面状态与可访问性独立复核 | P0 | LA-UI-03 | 按 `UI-DESIGN-SYSTEM.md` 第五/六/八节逐项证据；三视口 + 键盘路径 |

### 15.5 风险与边界

- 令牌别名可能改变样式覆盖顺序：只新增别名、不删除旧变量；按页面小步迁移并做浅/深色截图。
- 移动端语义色/圆角对齐会产生观感变化：先出映射表与截图，QA 复核；若产品要求保留差异，必须在项目 UI 文档登记覆盖理由。
- `frontend/css/style.css` 体量大：第一阶段只改 `:root` 别名层与组件消费，不在同一提交做大重构。
- 生成目录 `dist/**` 与 `backend/static/**` 不在写集内；不得手改构建产物。

---

## 十六、变更记录

| 日期 | 版本 | 变更 | 依据 |
| --- | --- | --- | --- |
| 2026-11-06 | v1.0 | 首版：增量重算的触发、影响范围判定、执行与一致性校验、失败回退、已结账保护、范围提示、API / Schema 契约与风险自评 | PRD v1.0（NIH-109 / NIH-110） |
| 2026-11-07 | v1.1 | 新增 §13：企业账本月末结账 / 反结账 —— 可见性与权限、账期顺序、预览 / 结账一致性、封存覆盖矩阵、反结账重算、失败回退、审计留痕、API / Schema 契约与前端闭环 | PRD v1.0（NIH-113 / NIH-114 / NIH-115） |
| 2026-11-07 | v1.2 | 维护补充（QA 打回 B1 修复）：`views/closings.js` 的 `preview_stale` 分支由「只刷新列表」改为「刷新列表 → 自动重新拉预览（新令牌）→ 重新弹确认」，落实 §13.13.3「`preview_stale` 后自动重新拉预览」；同分支加 `retryOnStale` 防环（一次自动重试）。测试侧把 `assert \"preview_stale\" in view` 的弱断言升级为 node 真跑的行为断言（注入 409 ⇒ 断言重新 `GET /api/closings/preview` 且重弹确认） | QA 打回（NIH-139，B1） |
| 2026-11-07 | v1.3 | 新增 §14：设置「系统架构」只读页 —— 同源读取与安全边界、入口 / 路由、只读渲染、图隔离、失败降级、权限、部署、扩展点、AC 映射与风险自评 | PRD v1.0（NIH-219 / NIH-225） |

> 维护纪律：PM 每新增一条需求，**先改本文**再进入开发；改完必须回读 `docs/需求/prd.md` 确认业务规则
> 未被改写。本文的数字类断言（函数行号、调用点数）以 `check_doc_counts.py` 与实测为准，
> 漂移时以护栏和实跑为准，然后回来改本文。
