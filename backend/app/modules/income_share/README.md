# 收入分摊模块（`income_share`）

> 「一次性收取年费，按月分摊确认为收入」—— 收款那天先挂成合同负债，
> 之后每期把等额部分从合同负债转入收入科目。
>
> 设计文档：[docs/模块/收入分摊模块.md](../../../../docs/模块/收入分摊模块.md)

## 一句话职责

把一笔总额变成 **1 张收款凭证 + N 张摊销凭证（+ 可选 1 张退款凭证）**，
并且让「合同负债科目的余额」在任何时刻都能回答「这份合同还欠多少履约」。

## 它做什么 / 不做什么

| 做 | 不做 |
| --- | --- |
| 建立分摊计划，**立即**生成收款凭证 | ❌ 不自己开科目：合同负债 / 收入都用**用户既有账户** |
| 按期（定时任务）生成摊销凭证 | ❌ 不直接写 `journal_*`：凭证只由 `transactions` 派生 |
| 手动立即执行本期 / 任意一期 | ❌ 不改已执行的历史：金额、期数、科目、起始日一律锁定 |
| 提前终止：作废剩余期次 + 可选退款凭证 | ❌ 不做「暂停」：暂停会让「暂停期间该不该计收入」无解 |
| 列出每期的金额 / 到期日 / 状态 / **凭证编号** | ❌ 不跨模块：与投资 / 定期交易零引用（`modules-no-cross` 拦住） |

## 三笔分录（方向是本模块唯一需要背下来的东西）

| 类型 | 借方腿（`account_id`） | 贷方腿（`to_account_id`） | 确认损益？ |
| --- | --- | --- | --- |
| `share_receipt` 收款挂账 | 资金账户 | 合同负债 | ❌ 资产与负债同增，净资产不变 |
| `share_release` 按期摊销 | 合同负债 | 收入科目 | ✅ **只有这一步确认收入** |
| `share_refund` 提前退款 | 合同负债 | 资金账户 | ❌ 冲销负债余额 |

> 🚨 **借方腿恒为 `account_id`** —— 与 `transfer`（贷 `account_id`）**恰好相反**。
> 这是全模块最容易写错的一处，所以方向只写在 `services/shared.py::write_tx`
> 一处，三个调用点都从它走。而写反的后果**不是凭证不平**（两腿照样一借一贷），
> 只是合同负债余额反号 —— 属于最难查的一类错。

## 文件清单

| 文件 | 行数 | 职责 |
| --- | --- | --- |
| `__init__.py` | 24 | 依赖方向声明（不自带 `routers/`） |
| `domain/amortization.py` | 148 | **纯算法**：排期、尾期吃残差、进度汇总（零 IO） |
| `domain/__init__.py` | 20 | 再导出 |
| `services/shared.py` | 350 | **真相源 = 流水**：已执行期号反查、写流水、科目校验、凭证编号 |
| `services/state.py` | 182 | 只读：概览 / 列表 / 详情 / 期数列表 |
| `services/plans.py` | 309 | 只写：建计划 / 改计划 / 执行一期 / 提前终止 / 删除 |
| `services/scheduler.py` | 44 | 每天 02:00 执行到期期次 |
| `services/__init__.py` | 35 | 再导出 |

> 📌 行数口径 = `wc -l`（数换行符），与本模块在 [`docs/模块/README.md`](../../../../docs/模块/README.md)
> 的「8 py / 1112 行」同一把尺子（24+148+20+350+182+309+44+35 = **1112**）。
> ⚠️ 这张表曾**整表手写且从未复核**：2026-10-15 审计时 6 行全错（200/18/431/179/290/56），
> 差值最大的一行（`shared.py` 431）比真值多 81 行 —— 写的时候是估算的。

路由在**核心层** `app/routers/income_share.py`（4 路径 / 7 操作）——
模块不自带 `routers/`，这是全项目硬约定。

计划本体存在核心层 `income_shares` 表（`IncomeShare`，列级说明见
[`app/db/README.md`](../../db/README.md)）：三个科目各一列（`account_id` 收款 /
`liability_account_id` 合同负债 / `income_account_id` 收入，**都用用户既有账户，不另开科目**）、
`total_amount_minor` + `currency`、`interval` + `start_date`（**第 1 期**分摊日）+ `periods`、
`received_at`（收款日，与首期分摊日**刻意分开**）、`receipt_tx_id`（收款流水，供凭证号反查）、
`status`（`active` 分摊中 / `done` 已摊完 / `terminated` 提前终止，**没有 `paused`**）、
`terminated_at`、`note`。⚠️ **不存「已执行期数」** —— 与下面恒等式 ⑤ 同一条纪律：真相源只能是流水。

## 口径与恒等式

写完这个模块，这几条必须恒成立（`tests/` 之外可用服务层直接验）：

```
① Σ 各期分摊金额  ≡  合同总额                （末期吃残差，不是「约等于」）
② 合同负债余额    ≡  总额 − 已摊销 − 已退款   （= 试算平衡表里那个科目的数）
③ 收款不改变净资产；每摊销一期，净资产 +该期金额
④ 每张凭证借贷自平；全账借 = 贷
⑤ 已执行期数      ≡  count(transactions where income_share_id = 计划 且 type = share_release)
```

**① 为什么必须是「≡」**：Σ 各期 ≠ 总额 ⇒ 合同负债永远摊不平，
试算平衡表里挂一条消不掉的残额，**且不报错**。

**② 为什么退款要单独减**：退款之后账上那个科目已经归零了，
若界面还按「总额 − 已摊销」显示 1100，就出现「界面挂着负债、科目却是 0」
两个数对不上的局面。见 `shared.progress_of` 的 `outstandingMinor`。

**⑤ 为什么状态不落库**：落一个 `executed_count` 当真相源，等于给
「计划说摊了 5 期、流水只有 4 条」留了一个发生的地方。
`plan.status` 是例外 —— 它每次执行后**由反查结果写回**，所以永远与实际一致。

## 关停四道闸（缺一即半关停）

| 闸 | 位置 |
| --- | --- |
| ① 后端不注册路由（404 而非 500） | `main.py::module_runtime.bind` + `config.yaml` |
| ② 侧栏菜单不渲染 | `catalog.js::VIEWS` → `registry.js::visibleViews` |
| ③ 路由 guard + fallback | `registry.js::VIEW_RENDERERS` |
| ④ 调度 job 自判开关并跳过 | `scheduler.py::_execute_due_shares` |

⚠️ **关停不动账**：已记账的收款 / 摊销 / 退款流水与凭证全部保留，
合同负债与收入的金额照旧参与试算平衡。关掉的只是「还能不能新建 / 自动摊销」。

### 🚨 调度 job 必须逐个计划投回账本作用域

`_execute_due_shares` 传进去的 `Repositories` **不带作用域**（它要扫所有账本里到期的
计划），所以 `services/plans.py::execute_due` 里每一步都要 `repos.for_ledger(plan.ledger_id)`：
读 `plan_txs` 要按账本读（否则会拿别的账本的流水算「已执行期号」），
写摊销流水更要按账本写 —— 否则 `ledger_id = NULL`，被 `scope()` 挡在列表外，
**用户看不见这笔已确认的收入**，而 `rebuild_journal` 还会退化成「全库重算」。

每个计划还套了一个保存点（`session.begin_nested()`）：`execute_due` 对单个计划是
**吞掉异常继续跑**的，整批又共用一个事务 —— 不套保存点的话，失败前已 `flush` 的
流水会被后面那次 `commit` 一起提交，留下**流水落了库、凭证没重建**的不平账。
（写出来的流水 `user_id` 为空 = 系统确认的收入 ⇒ 前端显示「系统」。）

业务理由见 [recurring/README.md 同名小节](../recurring/README.md)；
回归钉在 `backend/tests/scheduler_test.py` §3。

## 对核心层的改动（为什么必须改）

本模块是本项目**第一批「写复合分录」的业务**（其余六种流水都是收支 / 转账 /
买卖那种固定两腿形态），所以核心层多了三处**纯增量**的扩展：

| 文件 | 改动 | 为什么非改不可 |
| --- | --- | --- |
| `domain/balances.py` | 新增 3 个类型常量 + 一支余额计算 | 不改则账户余额算不出合同负债的增减 |
| `domain/double_entry.py` | 新增一支分录 + 摘要措辞 | 不改则**根本没有凭证**（`else: continue` 会把这三型跳过） |
| `domain/closing.py` | `share_release` 进损益桶 | 不改则结账后收入科目永远冲不平 |
| `modules/personal/domain/analytics.py` | `share_release` 计入收入 | 不改则「收入合计」与净资产变化对不上 |

**没有**把 `share_*` 加进 `services/ledger` 的用户可建类型白名单，
也**没有**加进 `schemas.TxType`：这三型必须由分摊引擎按固定方向成对生成，
让用户手工拼一笔只会造出方向错乱的账。

## 常见改动

| 想要 | 改哪里 | 注意 |
| --- | --- | --- |
| 加一种摊销周期 | `shared.INTERVAL_LABELS` + `contracts.Interval` | 日期推进已由 `domain/plans.calculate_next_date` 处理，别重写 |
| 改每期金额算法（等额递减等） | `domain/amortization.split_amounts` | **必须保持 Σ ≡ 总额**（恒等式 ①） |
| 加一个统计维度 | `services/state.py` | 数字一律后端算；前端只渲染 |
| 改凭证措辞 | `domain/double_entry.SHARE_SUMMARY_VERBS` | 别在 `note` 里另写一份 |
| 想让它更通用（如递延资产） | **别** —— 那属于另一个模块 | 本模块的「合同负债 + 收入」两腿是它的定义 |
