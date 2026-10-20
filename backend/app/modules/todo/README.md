# 待办与提醒模块 · modules/todo

> 📌 **模块总文档在 [`docs/模块/待办提醒模块.md`](../../../../docs/模块/待办提醒模块.md)** ——
> 目录结构 / 三张表 / 三类规则 / 去重口径 / 调度器 / 关停五道闸 / **11 条实测出的已知问题**（② ③ ⑥ 已修复）。
> 本文件是**层内视角**（只讲这个目录里的代码），比总文档短。

把「待办任务 + 站内信通知 + 规则自动派生」从个人记账里拆出来的**可关停模块**：
任务 CRUD、通知收件箱、三类规则的评估引擎，以及把它们串起来的后台调度器。

它是 `modules/personal` / `modules/investment` / `modules/installment` /
`modules/depreciation` / `modules/recurring` / `modules/reports` 的**兄弟**，不是谁的子包 ——
功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。

> 📌 **接口面**：`routers/todo.py`，前缀 `/api/todo`：**14 条路径 / 19 个操作**
> （任务 8 条 + 通知 4 条 + 规则 7 条）。关停本模块会让接口计数少 14 路径 / 19 操作。

---

## 职责边界

**做**
- 任务 CRUD 与状态流转（完成 / 取消 / 重新激活）
- 站内信通知：列表、未读数、标记已读、全部已读
- 规则 CRUD + 启用 / 禁用 + **试运行**（返回会派生的任务但不落库）
- 三类规则的评估与任务派生（`dedup_key` 去重），派生成功即发通知
- 后台调度：规则扫描 / 手动任务到期检查 / 已读通知清理

**不做**
- ❌ **不生成流水** —— 规则只派生「待办任务」，记账动作由用户决定
- ❌ **不 import 别的功能模块** —— 分期 / 定期 / 结账的到期数据是**经核心层仓储**
  查出来再注入 domain 层的（`services/rules.py` 的 import 只有核心层的
  `....repositories.repos` / `....services.serializers` / `....domain.*` / `....schemas.*`
  与自己的 `domain` / `services`，一行别的功能模块都没有），
  所以 `installment` / `recurring` 关掉时本模块照常工作
- ❌ **不在 domain 层碰 IO** —— `domain/rules.py` 的评估函数全部是纯函数，
  数据由 services 查成 frozen dataclass 注入

---

## 文件

| 文件 | 内容 |
| --- | --- |
| `domain/task.py` | 任务**状态机**纯函数：`transition(status, action, source)`、`can_complete` / `can_cancel` / `can_reopen`、`should_skip_dedup(status)`。常量 `OPEN` / `DONE` / `CANCELLED` / `MANUAL` / `RULE` |
| `domain/rules.py` | 三类条件的**评估纯函数**：`evaluate_threshold` / `evaluate_frequency` / `evaluate_schedule` + 参数与快照的 frozen dataclass（`ThresholdParams` / `FrequencyParams` / `ScheduleParams` / `TaskTemplate` / `DerivedTask` / `AccountBalance` / `FrequencyStat` / `DueItem`） |
| `services/tasks.py` | 任务 CRUD：八个函数与路由层一一对应（`list_tasks` / `get_task` / `create_task` / `update_task` / `complete_task` / `cancel_task` / `reopen_task` / `delete_task`）。状态流转一律走 `domain.task.transition`，非法流转抛 `ValueError` → 400 |
| `services/rules.py` | 规则 CRUD + 评估编排 + 去重落库：`list_rules` / `create_rule` / `update_rule` / `enable_rule` / `disable_rule` / `delete_rule` / `test_rule`（试运行不落库）/ `scan_rules`（真实扫描，返回新建数）；外加三个快照构造函数 `_build_threshold_snapshot` / `_build_frequency_snapshot` / `_build_schedule_snapshot` |
| `services/notify.py` | 通知：`list_notifications` / `unread_count` / `mark_read` / `mark_all_read` / `create_notification` |
| `services/scheduler.py` | 后台调度：`register_jobs()` 往 `core.scheduler` 全局调度器注册三个 job |

---

## 三类规则

规则本体存在 `todo_rules` 表（`condition_type` + `params` JSON + `template` JSON + `priority`），
条件参数用 `schemas/contracts.py` 的三个 Pydantic schema 校验后以 snake_case 存库
（`ThresholdParamsSchema` / `FrequencyParamsSchema` / `ScheduleParamsSchema`）。
`template` 里是 `TaskTemplate(title, priority)` 的字段 —— **模板文本落在 `template` 这个 JSON 列**，
不是独立的一列。

| 类型 | `condition_type` | 判据 | 派生数量 |
| --- | --- | --- | --- |
| 阈值 | `threshold` | 某账户余额越过阈值（`lt`/`gt`/`lte`/`gte`） | 1 个 |
| 频次 | `frequency` | 某窗口（week/month/quarter/year）内流水笔数或金额越线 | 1 个 |
| 时间 | `schedule` | 分期 / 定期 / 结账的某来源实体即将到期或已逾期 | **每个命中实体 1 个**（一对多） |

> **只有 `schedule` 是一对多**：另外两类命中与否是二值的。`evaluate_schedule` 遍历
> `due_items` 逐个判断，所以一条规则能同时盯住 N 笔分期。

### 模板占位符做 KeyError 容错

`template.title` 里的 `{account_name}` / `{threshold}` / `{balance}` / `{category}` /
`{count}` / `{amount}` / `{window}` / `{entity_title}` / `{due_date}` / `{days}` / `{overdue}`
由 `domain/rules.py` 的 `_SafeFormatter` 填充 —— **缺失的占位符保留原 `{xxx}` 文本，不抛异常**。
用户写错变量名不会让整轮扫描失败，只会让那一条任务的标题里带一个花括号。

---

## 去重：`dedup_key` 与状态机的耦合

派生的任务带一个 `dedup_key`，由规则侧算出来（`domain/rules.py` 每个 `evaluate_*` 各一种），
落进 `todos.dedup_key`。下次扫描时 `repos.todos.existing_dedup_keys()` 取出
**状态为 `open` / `cancelled`** 的既有 key 集合，命中就跳过新建。

| 既有任务状态 | 是否跳过 | 为什么 |
| --- | --- | --- |
| `open` | ✅ 跳过 | 任务还在，不重复创建 |
| `cancelled` | ✅ 跳过 | 用户主动忽略过，再刷就是骚扰 |
| `done` | ❌ **不跳过** | 条件再次满足说明又出问题了，应该重新提醒 |

**这个口径写在 `domain/task.py::should_skip_dedup()` 一处**，
`TodoRepository.existing_dedup_keys(skip_predicate)` 接收谓词参数，
由 services 层传入 `should_skip_dedup` —— 别在仓储或服务层再写第二份
（写第二份的症状是「取消过的规则每天又冒出来」）。

---

## 状态机

```
open ──complete──> done
open ──cancel───> cancelled
done/cancelled ──reopen──> open     ← 仅 source=manual 允许
```

**派生任务（`source="rule"`）不允许 `reopen`** —— 条件是否满足由规则引擎判定，
不由用户决定。判据在 `domain/task.py::can_reopen(status, source)`。

---

## 调度器

`scheduler.py::register_jobs()` 往 `core.scheduler` 的全局调度器注册三个 job
（与 `modules/recurring` 共用同一个调度器实例，不是各起一个线程）：

| job | 时间 | 做什么 |
| --- | --- | --- |
| `todo_scan_rules` | 每天 **01:30** | 扫所有 enabled 规则 → 派生任务 + 发通知 |
| `todo_check_due` | **每 5 分钟**（`IntervalTrigger`） | 手动任务到期 → 发站内信（幂等靠 `Todo.reminded_at`，不是「通知表里有没有同标题」） |
| `todo_cleanup_notifications` | 每天 **03:00** | **物理删除** 90 天前已读的通知（`NOTIFICATION_RETENTION_DAYS`） |

> `todo_check_due` 曾经是 `CronTrigger(hour=8)`。对**常驻服务**没问题，但这是个本地应用：
> 后端不开机的日子 job 根本不跑，等第二天开机补扫时任务早就过期 —— 实测 2026-10-07
> 「到期了但一条提醒都没有」。所以改成分钟级轮询（每 5 分钟一次极轻的 SELECT，
> 漏提醒的代价是提醒功能形同虚设），另外接口侧还有一道**读时兜底**
> （`notify.sweep_due()`，用户看铃铛时补扫）。

- **模块关停**：三个 job 的函数体**第一件事**就是 `settings.module_enabled("todo")`，
  为假直接 return（不报错、不派生任务），但**线程不停** —— 重新启用后立即恢复
  （与 `modules/recurring` 同一套模式）
- **独立事务**：调度器不共享请求级会话，每个 job 自己开 `db.transaction()` 上下文
- 🚨 **每条任务 / 每条规则都要投回账本作用域**：job 里的 `Repositories` 不带作用域
  （规则与任务要**跨账本**扫），但派生出来的任务与站内信必须落在**它自己所属的账本 +
  收件人名下** —— 否则 `ledger_id = NULL`，而 `GET /api/todo/notifications` 是按账本
  过滤的，用户**永远收不到这条提醒，且不报错**。所以两处都写
  `repos.for_ledger(rule.ledger_id, user_id=rule.user_id)`（`check_due_tasks` /
  `scan_rules`）。同一条纪律的完整说明见
  [recurring/README.md 的同名小节](../recurring/README.md)，回归钉在
  `backend/tests/scheduler_test.py` §4/§5。

> ⚠️ **别把幂等判据改回「通知表里有没有同标题记录」**（2026-10-07 修复前的实现）：
> 那种判据在用户改标题后会重复提醒，两个同名任务又会被误判成已提醒而漏发。
> 唯一判据是 `Todo.reminded_at`（写死在 `services/notify.py::check_due_tasks`）。
> 两条通道都关着时**也要打标记** —— 否则「关提醒期间到期的任务」会在重新打开开关时
> 被补发一堆过期提醒（时间点已过，语义失真）。

---

## 四条容易踩的坑

**① 规则参数一律经 `_normalize_params()` 走 Pydantic schema 校验**，不要直接
`json.loads` 后塞进 `params` —— 那样 `operator` 拼错、`window` 写错要到评估时才发现，
而评估是**每天一次**的定时任务，错了要等一天才暴露。

**② `evaluate_threshold` 遇到已删除的账户是静默返回空列表**（`balances.get(...)` 为 `None`）。
这是刻意的：用户删了账户之后，那条规则不该每天刷一条「账户已删除」的任务。
**所以删账户不会自动禁用挂在它上面的规则** —— 想停掉得手动禁用规则。

**③ 频率类的窗口桶由 `domain/rules.py::_window_bucket()` 算**（`2026-10` / `2026-W41` /
`2026-Q4` / `2026`），services 层只是**注入原始统计**。别在 services 里自己拼桶号 ——
两处拼法不一致的症状是「规则明明命中了却一条都不派生」，而且只在跨月/跨季时才发作。

> ✅ **2026-10-05 复核时确实踩上了，现已收口。** 当时 `_window_bucket()` 在
> `domain/rules.py:109` 与 `services/rules.py:137` **各有一份**，代码逐字相同
> （只差一行 docstring）—— 正是上面警告的「两处拼法」。现在 `services/rules.py:22`
> 已改成 `from ..domain.rules import _window_bucket`（同模块内 import 零成本），
> 全仓只有 `domain/rules.py:109` 一处定义，`services/rules.py:115` 只是调用。
> 别再把定义复制回来。见 [docs/模块/待办提醒模块.md §十二③](../../../../docs/模块/待办提醒模块.md)。

**④ 时间类规则会把折旧计划也当成到期项**（2026-10-05 新增）。
`_build_schedule_snapshot()` 的 `installment` 分支只判 `status == "active"`，
**没判 `kind == "payment"`**，而 `installments` 表是分期与折旧**共用**的 ——
实测传入一条 depreciation 计划，它会被收进 `DueItem` 列表。
同表分派在别处是显式的（`services/plans.py::kind_of()`），这里漏了。
见 [docs/模块/待办提醒模块.md §十二①](../../../../docs/模块/待办提醒模块.md)。

---

## 关停演练（四道闸 + 本模块特有的一道，缺一就是半关停）

关掉 `modules.todo` 之后，下列五处必须同时成立：

| # | 闸 | 位置 |
| --- | --- | --- |
| 1 | 侧栏「待办提醒」入口消失 | `core/catalog.js` 的 `VIEWS` 认 `meta.modules.todo` |
| 2 | 老链接 `#/todo/**` 回退到总览 | `core/router.js` 的 `guard` |
| 3 | 设置页「模块管理」里的开关还在（模块自己不可被关停到找不回来） | `core/config.py::MODULES` |
| 4 | 接口从运行期路由表**整段消失**（不是运行时 404） | `main.py` 的 `module_runtime.bind` |
| 5 | 调度器跳过执行 | `services/scheduler.py` 三个 job 的 `module_enabled` 判断 |

> 接口计数因此**依赖开关态**：全开态是 14 路径 / 19 操作，文档与 `check_doc_counts.py`
> 一律按**全开**钉。关着模块跑断言必然红 —— 那是环境问题，不是代码问题。
