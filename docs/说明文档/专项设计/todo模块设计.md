# 待办与提醒模块设计（`todo`）

> **状态**：**已实施** —— Phase 1–3 全量落地；Phase 4（邮件 / Web Push）明确后置
> **版本**：v1.0 —— 2026-10-05 由 v0.1「设计中」设计稿改写为实施说明（同日随功能落地从 `待开发/` 搬来）
> **日期**：2026-10-04（初版）· 2026-10-05（改为实施说明 + 按实测校正）
> **关联**：
> - [`../../../backend/app/modules/todo/README.md`](../../../backend/app/modules/todo/README.md) —— 层内 README：逐文件职责、踩坑清单、关停演练（**改这个模块先读它**）
> - [`../架构/模块化架构.md`](../架构/模块化架构.md) —— 三层架构总览 + 两条 import-linter 契约
> - [`定期交易模块设计.md`](定期交易模块设计.md) —— `recurring` 模块，与本文**共用同一个调度器实例**（§7）
> - [`../../模块/README.md`](../../模块/README.md) —— 模块清单；`todo` 是七个模块里**唯一没有独立模块文档**的一个（其说明暂借上面那份层内 README）
>
> ✅ **落地清单**：`modules/todo/`（9 个 .py / 1003 行）、`routers/todo.py`（**14 路径 / 19 操作**）、
> `db/models.py` 三张表（`todos` / `todo_rules` / `notifications`）、`core/scheduler.py`（调度器下沉核心层，
> `recurring` 一并改造）、`config.py::MODULES` 第 6 张卡片、`config.yaml → modules.todo`、
> 前端 `views/todo.js` + `forms/todo.js` + `forms/todo_rule.js` + `app.js` 通知铃铛。
>
> ⚪ **未落地**（对应章节已就地标注）：邮件 / Web Push 通道、总览页与 todo 任务的合并展示、
> 通知设置的 UI 开关、「立即处理」跳转按钮、`schedule` 规则的 `closing` 来源。

---

## 0. 为什么从 `待开发/` 搬到 `说明文档/`

本文长期挂在 `docs/待开发/`，登记判据是「后端 `modules/todo/`、`routers/todo.py`、
`Todo`/`TodoRule`/`Notification` 三张表、`config.py::MODULES` 的 todo 条目、前端 `views/todo/`
**均不存在**」。2026-10-05 逐条复测，该判据**已被违反**：

| 验收项（原判据「尚不存在」） | 实测 |
| --- | --- |
| `backend/app/modules/todo/` | ✅ 9 个 .py / 1003 行：`domain/{task,rules}.py` + `services/{tasks,rules,notify,scheduler}.py` + 3 个 `__init__.py` |
| `backend/app/routers/todo.py` | ✅ 存在，前缀 `/api/todo`，经 `module_runtime.bind` 挂载（14 路径 / 19 操作） |
| models 中 Todo / TodoRule / Notification | ✅ `db/models.py`，表名 `todos` / `todo_rules` / `notifications`（三张表计入后 `__tablename__` 共 **20** 张） |
| `config.py::MODULES` 的 todo 条目 | ✅ 第 6 张卡片（`investment` / `installment` / `depreciation` / `recurring` / `ai_panel` / `todo`） |
| 前端 `views/todo/` 目录 | ⚠️ **没按设计做成目录** —— 实况是单文件 `views/todo.js`（取舍见 §10.1） |

按本项目的目录约定（`待开发/` = 未实施，`说明文档/` = 已实施），文件随功能落地搬到本层，
文件名沿用兄弟篇的写法（同 [`定期交易模块设计.md`](定期交易模块设计.md)、
[`分期与折旧重构设计.md`](分期与折旧重构设计.md)）。

---

## 1. 背景与定位

### 1.1 落地前的形态（**落地后依然如此**）

「待办与提醒」原本以**派生计算字段**形式嵌在总览页，零独立实体：

- `modules/personal/services/state.py::_build_todos` 实时算两条待办（未对账账户 + 即将到期分期），
  作为 `build_dashboard` 的返回字段；`alerts` 只是 4 个计数徽标
- 核心 `services/plans.py::due_soon` 是纯函数，被 personal 调用
- 没有 Todo / Reminder / Notification 表、路由、服务、前端视图
- 没有任何通知通道（邮件 / 推送 / 站内信）

> ⚠️ **上面第一条现在仍然成立**：本期**没有**把 personal 的固有待办迁进 todo 模块，
> 也没有把两者合并展示（详见 §8.1、§12 未落地项）。

### 1.2 目标与结果

做成与 `investment` / `recurring` 平级的**可关停独立模块**，提供三件事（均已完成）：

1. **手动任务** —— 用户自建待办（标题 / 优先级 / 截止日 / 备注），可完成、取消、重新激活
2. **规则派生任务** —— 用户配置规则（阈值 / 频次 / 时间三类条件），每天定时扫描，条件满足即自动生成任务
3. **站内信通知** —— 任务派生 / 到期时产生通知，顶部铃铛查看

### 1.3 独立模块判据

> **「离开个人记账还有没有意义？」**

成立。企业账同样有待办与提醒（审批到期、报表催收）。本模块有自洽的领域内核
（任务状态机 + 规则引擎），不是薄薄的聚合层。

### 1.4 通知通道范围

| 通道 | 本期 | 后置 | 理由 |
| --- | --- | --- | --- |
| 站内信（in-app） | ✅ **已实现** | | 零外部设施依赖，复用现有数据库 |
| 邮件（SMTP） | | ⚪ 未实现 | 需配置 SMTP 服务器，引入外部依赖 |
| Web Push | | ⚪ 未实现 | 需 Service Worker + VAPID + 推送服务，成本高 |

**底线守住了**：本期没有引入任何外部服务依赖，精力全在任务状态机与规则引擎内核。

---

## 2. 模块结构（实况）

### 2.1 后端

```
backend/app/modules/todo/                    # 与 personal / investment 平级，9 个 .py / 1003 行
├── __init__.py          # 模块说明 + 依赖方向声明
├── domain/
│   ├── __init__.py
│   ├── task.py          # 85 行  任务状态机纯函数
│   └── rules.py         # 273 行 规则引擎（三类条件 params dataclass + evaluate 纯函数 + 桶号 + 安全格式化）
└── services/
    ├── __init__.py
    ├── tasks.py         # 114 行 任务 CRUD + 状态流转（非法流转 → 400）
    ├── rules.py         # 325 行 规则 CRUD + 三类数据快照查询 + 评估编排 + 去重落库
    ├── notify.py        # 75 行  站内信：列表 / 未读数 / 标记已读 / 创建
    └── scheduler.py     # 111 行 往 core.scheduler 注册三个 job
```

**路由不在本包内** —— 统一写在核心层 `app/routers/todo.py`，由 `main.py` 经 `module_runtime` 挂载
（与 investment / recurring 同一条约定）。

**依赖方向**（单向，受 `setup.cfg` 的 `modules-no-cross` 契约守护，实测 `lint-imports` 2 kept / 0 broken）：

```
modules/todo/ → app.{core, db, domain, repositories, schemas, services}
modules/todo/ → ✗ modules/personal/
modules/todo/ → ✗ modules/recurring/
modules/todo/ → ✗ modules/installment/
modules/todo/ → ✗ modules/ai_panel/
```

跨模块数据（分期 / 定期 / 结账的到期日）**一律经核心层 repos 查**，不 import 别的模块 ——
所以 `installment` / `recurring` 关掉时本模块照常工作。

### 2.2 前端（**与设计稿差异最大的一处**）

```
frontend/js/views/todo.js        144 行  外壳：任务 / 规则两个标签分派
frontend/js/forms/todo.js         58 行  模态表单：手动任务（标题 / 优先级 / 截止日 / 备注）
frontend/js/forms/todo_rule.js   190 行  模态表单：规则（按条件类型切换三套参数表单 + 标题模板 + 派生优先级）
```

外加不在 `todo` 命名空间、但属于本模块的改动：`core/api.js`（19 个方法）、`core/store.js`
（`TODO_TASKS` / `TODO_RULES` 两个全局 + 两个 setter）、`actions.js`（**14 条动作**）、
`core/catalog.js`（`VIEWS` 一条）、`registry.js`（渲染器 + `guard`）、`app.js`（通知铃铛）。

> ⚠️ **前端的「通知中心」不在 `core/notify.js` 里** —— 那个文件是 `toast()` / `handleError()` 工具，
> 名字容易误认。铃铛的取数与面板渲染在 `app.js`（§6.3）。
>
> 设计稿曾设想 `views/todo/{index,tasks,rules,settings}.js` 四文件 + 独立设置标签；
> 实际收敛成**单文件两标签**，且**没有设置标签**（§10.1、§10.4）。

### 2.3 模块注册：关停要同时落下五处

| # | 闸 | 位置 | 实况 |
| --- | --- | --- | --- |
| 1 | 模块清单（设置页开关卡片） | `core/config.py::MODULES` | 第 6 项 `todo`（`id` / `label` / `summary` / `entry="#/todo"` / `impact`） |
| 2 | 后端路由 | `main.py::module_runtime.bind` | `"todo": todo.router` |
| 3 | 前端菜单 | `core/catalog.js::VIEWS` | `{ v: 'todo', lbl: '待办提醒', module: 'todo' }` |
| 4 | 前端守卫 | `registry.js::VIEW_RENDERERS` | `todo: { guard: () => moduleEnabled('todo'), … }`，`load` 时取 `todoTasks()` + `todoRules()` |
| 5 | 后台调度 | `modules/todo/services/scheduler.py` | 三个 job 的函数体**第一件事**就是 `settings.module_enabled("todo")` |

**配置开关**：`config.yaml → modules.todo: true`（缺省 True）。环境变量 `LEDGER_MODULES_TODO=false` 可覆盖。

**关停后的实际表现**（五处同时成立才算「真关掉」）：

- 侧栏「待办提醒」入口消失；老链接 `#/todo/**` 回退到总览；铃铛角标不再打接口
- 接口从**运行期路由表整段消失**（不是运行时 404）⇒ **接口计数依赖开关态**：
  全开态 14 路径 / 19 操作，`check_doc_counts.py` 与所有文档一律按**全开**钉
- 设置页「模块管理」里的开关仍在（模块自己不可被关停到找不回来）
- 后台 job 不再执行（线程不停，重新启用即恢复）
- ✅ 任务 / 规则 / 通知数据全部保留，重新启用后原样恢复

---

## 3. 数据模型

三张表都在核心层 `db/models.py`（模块不自带模型，模型属核心层）。

### 3.1 `todos`（任务）

手动任务与规则派生任务**统一存储**，`source` 字段区分。

```python
class Todo(TimestampMixin, Base):
    __tablename__ = "todos"

    id: Mapped[str] = StrId("todo_")
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True, index=True)

    # ── 内容 ──
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=2)   # 1/2/3 —— ⚠️ 口径冲突见 §12.1
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    due_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)       # 派生任务里只「时间类」有值

    # ── 来源 ──
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")   # manual | rule
    source_rule_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    dedup_key: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)  # 仅派生任务

    # ── 关联实体（跳转目标，多态，不建外键）──
    ref_type: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    ref_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # ── 状态 ──
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")   # open | done | cancelled
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
```

`ref_type` 在契约层收窄为 `TodoRefType`（`account` / `category` / `installment` / `recurring` / `closing` / `none`）。

### 3.2 `todo_rules`（规则）

```python
class TodoRule(TimestampMixin, Base):
    __tablename__ = "todo_rules"

    id: Mapped[str] = StrId("tr_")
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)

    condition_type: Mapped[str] = mapped_column(String(12), nullable=False)   # threshold | frequency | schedule
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # 各类型专属参数（§4.2）
    template: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # {title, priority}

    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_evaluated_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
```

**设计取舍（保留）**：`params` 用 JSON 而非拍平到列 —— 参照 `Setting.ai_panel_widgets` /
`Transaction.meta_data` 的先例：三类参数异构，拍平会有一堆 NULL 且无法统一加约束。
代价是 `params.account_id`（threshold 类）没有外键；**这条代价已经在代码里兑现**：
账户被删后规则只是「悬空」，评估时查不到余额就静默跳过（§4.5、§12.6）。

### 3.3 `notifications`（站内信）

```python
class Notification(TimestampMixin, Base):
    __tablename__ = "notifications"

    id: Mapped[str] = StrId("ntf_")
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True, index=True)

    todo_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("todos.id", ondelete="CASCADE"), nullable=True
    )                                                                     # 任务删了通知跟着走
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
```

- `todo_id` 列**可空**，但现有两处调用点（规则派生、到期检查）**都传值**；列可空只为
  「将来可能有与任务无关的系统通知」留口子。
- **本期刻意不加 `channel` 列**：只有站内信一种通道。后置邮件 / Web Push 时再加列区分。

### 3.4 `Setting.todo_notify_in_app`

| 项 | 实况 |
| --- | --- |
| 字段 | `Setting.todo_notify_in_app: bool = True`（用户级偏好，存 `settings` 表；该表每用户一行） |
| 老库迁移 | `db/engine.py` 的 `LIGHT_COLUMNS` 里登记 `("settings", "todo_notify_in_app", Boolean())`，幂等补列 |
| 序列化 | `services/serializers.py` 出 `todoNotifyInApp`（`row.todo_notify_in_app is not False`） |
| 生效点 | `modules/todo/services/notify.py::create_notification` **唯一一处**：为 `False` 时直接不产生通知 |
| 前端 UI | ⚪ **没有** —— 前端全仓 `todoNotifyInApp` 零命中，设置页也没有「待办提醒」标签（§10.4） |

**模块总开关不在 Setting**：由 `config.yaml → modules.todo` + `MODULES` 机制管理；
Setting 只存用户级偏好 —— 这条分工落地后**没有变**。

---

## 4. 规则引擎

### 4.1 三类条件

| 类型 | `condition_type` | 判据 | 派生数量 | 典型场景 |
| --- | --- | --- | --- | --- |
| 阈值 | `threshold` | 某账户余额越过阈值（`lt`/`gt`/`lte`/`gte`） | 1 | 储蓄卡余额低于 500 元 |
| 频次 | `frequency` | 时间窗口内流水笔数 / 金额越线 | 1 | 餐饮类支出本月超过 10 笔 |
| 时间 | `schedule` | 某来源实体即将到期或已逾期 | **N（每个命中实体 1 条）** | 分期到期前 7 天提醒 |

**只有 `schedule` 是一对多**：`evaluate_schedule` 遍历 `due_items` 逐个判断，
所以一条规则能同时盯住 N 笔分期。

### 4.2 `params` JSON 结构

#### ① `threshold`

```json
{ "account_id": "acc_xxx", "operator": "lt", "threshold_minor": 50000, "currency": "CNY" }
```

`operator` ∈ `lt` / `gt` / `lte` / `gte`；`threshold_minor` 与 `amount_minor` 同口径（×100）。
**匹配**：`compare(账户余额, operator, threshold)` → 命中派生 1 条。
**`dedup_key`**：`rule_id + ":" + account_id`。

#### ② `frequency`

```json
{ "category": "cat_food", "tx_type": "expense", "window": "month",
  "metric": "count", "operator": "gt", "threshold": 10 }
```

`category` **单选**（`null` = 不限分类；盯多个分类就建多条规则）；`tx_type` ∈ `expense` / `income` / `null`；
`metric` ∈ `count` / `amount`（`amount` 时 `threshold` 是 minor）。
**窗口是「自然窗口」而不是滚动窗口**：`week` = 本周一（`today.weekday()`）、`month` = 本月 1 号、
`quarter` = 季首月 1 号、`year` = 1 月 1 日（`services/rules.py::_build_frequency_snapshot`）。
**`dedup_key`**：`rule_id + ":" + (category or "*") + ":" + window_bucket` —— 同一窗口内最多一条。

#### ③ `schedule`

```json
{ "source_type": "installment", "lead_days": 7, "overdue_only": false }
```

`source_type`：契约允许 `installment` / `recurring` / `closing` 三种，**实况只实现前两种**（§12.2）；
`lead_days`：非负整数 = 提前几天（含到期当天），`null` = 只提醒逾期；
`overdue_only=true` = 仅逾期。
**匹配**：`days = (due_date - today).days`，按 `overdue_only` / `lead_days` 分支筛选 → 每个命中实体派生 1 条。
**`dedup_key`**：`rule_id + ":" + source_type + ":" + entity_id + ":" + due_date.isoformat()`
—— 含 `due_date`，所以同一笔分期的**下一期**到期时会生成新任务，不会因为上期提醒过就漏掉。

### 4.3 `template` 与占位符

```json
{ "title": "账户 {account_name} 余额低于 {threshold}", "priority": 2 }
```

| `condition_type` | 可用占位符 | 自动推导的 `ref_type` |
| --- | --- | --- |
| `threshold` | `{account_name}` `{threshold}` `{balance}` | `account` |
| `frequency` | `{category}` `{count}` `{amount}` `{window}` | `category` |
| `schedule` | `{entity_title}` `{due_date}` `{days}` `{overdue}` | 同 `source_type` |

- **`action` 跳转目标不让用户配**，由 `condition_type` 推导 —— 减少配置项，也避免「不同来源混在一起路由推导会乱」
- ⚠️ `refType` / `refId` **已落库并出参**，但**前端还没有「立即处理」按钮**去消费它（§10.5）
- 金额占位符按**元**两位小数格式化（`threshold_minor / 100`）；`{days}` 取绝对值，`{overdue}` 输出「是/否」
- **KeyError 容错**：`domain/rules.py::_SafeFormatter` 让缺失占位符保留原 `{xxx}` 文本、**不抛异常** ——
  用户写错变量名不会让整轮扫描失败，只会让那一条任务的标题里带个花括号

### 4.4 去重机制

派生任务每次扫描都可能重新命中，不能反复创建：

1. 每条候选任务带 `dedup_key`（构成规则见 §4.2）
2. 扫描开始时一次性取既有集合：`repos.todos.existing_dedup_keys()`
3. 候选的 `dedup_key` 已在集合里 → **跳过**；不在 → 新建（并即时加入集合，防同一轮内重复）
4. 集合**只收 `status ∈ (open, cancelled)`** 的任务

**状态语义**（口径**只写在 `domain/task.py::should_skip_dedup()` 一处**，仓储读它）：

| 既有任务状态 | 是否跳过去重 | 为什么 |
| --- | --- | --- |
| `open` | ✅ 跳过 | 任务还在，不重复创建 |
| `cancelled` | ✅ 跳过 | 用户主动忽略过，再刷就是骚扰 |
| `done` | ❌ **不跳过** | 条件再次满足说明又出问题了（如去充值了又花超），应该重新提醒 |

> 🚨 别在仓储或服务层再写第二份判据 —— 写第二份的症状是「取消过的规则每天又冒出来」。

### 4.5 domain 层纯函数接口

`domain/rules.py` **零 IO**，数据由 services 查成 frozen dataclass 注入
（参照 `ScheduleContext` 的 `@dataclass(frozen=True)` 风格）：

```python
# 条件参数
ThresholdParams(account_id, operator, threshold_minor, currency)
FrequencyParams(category, tx_type, window, metric, operator, threshold)
ScheduleParams(source_type, lead_days, overdue_only)

# 数据快照
AccountBalance(account_id, name, balance_minor, currency)
FrequencyStat(category, tx_type, window_bucket, count, amount_minor)
DueItem(entity_id, entity_type, due_date, title)

# 派生结果与模板
DerivedTask(dedup_key, title, priority, due_date, source_rule_id, ref_type, ref_id)
TaskTemplate(title, priority=2)

# 评估纯函数（签名与原设计稿一致）
evaluate_threshold(params, rule_id, template, balances: dict[str, AccountBalance], today) -> list[DerivedTask]
evaluate_frequency(params, rule_id, template, stats: list[FrequencyStat], today)     -> list[DerivedTask]
evaluate_schedule (params, rule_id, template, due_items: list[DueItem], today)       -> list[DerivedTask]
```

**数据注入由 services 层做**：按 `condition_type` 只查该类需要的数据，构建最小快照传入
（`_build_threshold_snapshot` / `_build_frequency_snapshot` / `_build_schedule_snapshot`）。

**两条已兑现的行为**：

- **删掉的账户 → 静默返回空列表**（`evaluate_threshold` 里 `balances.get(...)` 为 `None`）。
  这是刻意的：用户删了账户后，那条规则不该每天刷一条「账户已删除」。**代价**：删账户
  **不会**自动禁用挂在它上面的规则，想停掉得手动禁用。
- **窗口桶号在 domain 算**（`_window_bucket`：`2026-10` / `2026-W41` / `2026-Q4` / `2026`）。
  ⚠️ 但实况是 services 层**也有一份同名实现**，见 §11.3-B。

### 4.6 Pydantic 入参校验（防线前移）

`params` / `template` 用 JSON 存储 ⇒ 失去数据库层的外键与强类型约束。**必须在路由层用 Pydantic 拦住脏 JSON**：
否则 `operator` 拼错、`window` 写错要到**每天一次**的定时评估时才暴露（错了要等一天）。

`schemas/contracts.py` 已落地：

```python
TodoPriority = Literal[1, 2, 3]
TodoRefType  = Literal["account", "category", "installment", "recurring", "closing", "none"]

class ThresholdParamsSchema(CamelModel):
    account_id: str
    operator: Literal["lt", "gt", "lte", "gte"]
    threshold_minor: int
    currency: str

class FrequencyParamsSchema(CamelModel):
    category: str | None = None
    tx_type: Literal["expense", "income"] | None = None
    window: Literal["week", "month", "quarter", "year"]
    metric: Literal["count", "amount"]
    operator: Literal["gt", "gte"]
    threshold: int

class ScheduleParamsSchema(CamelModel):
    source_type: Literal["installment", "recurring", "closing"]
    lead_days: int | None = None
    overdue_only: bool = False

class TodoRuleCreate(CamelModel):
    name: str = Field(min_length=1, max_length=64)
    condition_type: Literal["threshold", "frequency", "schedule"]
    params: dict[str, Any]          # 入参是裸 dict，由下面的 validator 强校验
    template: TaskTemplateSchema

    @model_validator(mode="after")
    def _validate_params_by_type(self):
        _RULE_PARAMS_SCHEMAS[self.condition_type](**self.params)   # 失败 → 422
        return self
```

- `condition_type` 是**独立列**（不在 `params` JSON 内），所以用 `model_validator` 做**外部判别符**，
  按类型分派到对应 schema（`_RULE_PARAMS_SCHEMAS`）
- **`TodoRulePatch` 多一条约束**（原设计稿没写、实现时补的）：更新 `params` 时必须**同时**给出
  `condition_type`，否则 422 —— 否则无法判别该用哪个 schema
- **落库前还会再走一次**：`services/rules.py::_normalize_params()` 用同一批 schema 校验并转 snake_case 存库
- **校验链路**：`HTTP → TodoRuleCreate / TodoRulePatch（422 拦截）→ service → ORM`，
  脏 JSON 永远到不了 service 与数据库

---

## 5. 任务状态流转

```
                    ┌──────────────────────────────┐
                    │         创建（create）        │
                    └──────────────┬───────────────┘
                                   ▼
                              ┌────────┐
                    ┌────────>│  open  │<────────┐
                    │         └───┬────┘         │
              重新激活          完成/取消      重新激活
          （仅手动任务）                     （仅手动任务）
                    │         ╱     ╲           │
                    │        ▼       ▼          │
                    │  ┌──────┐  ┌──────────┐   │
                    └──│ done │  │cancelled │───┘
                       └──────┘  └──────────┘
```

| 操作 | 前置 | 目标 | 触发方 | 实现 |
| --- | --- | --- | --- | --- |
| 完成 | `open` | `done` | 用户 | `POST /tasks/{id}/complete`，同时写 `completed_at` |
| 取消 | `open` | `cancelled` | 用户 | `POST /tasks/{id}/cancel` |
| 重新激活 | `done` / `cancelled` | `open` | 用户（**仅 `source="manual"`**） | `POST /tasks/{id}/reopen`，清空 `completed_at` |
| 删除 | 任意 | （物理删除） | 用户 | `DELETE /tasks/{id}`，通知随 FK `CASCADE` 一起走 |

- **派生任务（`source="rule"`）不允许重新激活** —— 条件是否满足由规则引擎判定，不由用户决定。
  判据在 `domain/task.py::can_reopen(status, source)`
- 派生任务**可以**完成与取消；完成后条件再次满足时会重新生成（`done` 不阻去重）
- 非法流转 → `RepositoryError(..., 400)`（服务层先 `can_*` 判定，`transition()` 自身也抛 `ValueError`）

---

## 6. 站内信通知（本期唯一通道）

### 6.1 触发时机

| 事件 | 产生通知 | 内容 |
| --- | --- | --- |
| 规则派生新任务 | ✅ | 标题 = 任务标题，正文 = `规则「{rule_name}」触发` |
| 任务到期（`open` 且 `due_date <= today`） | ✅ | 标题 = 任务标题，正文 = `任务已到期` |
| 手动任务创建 | ❌ | 自己创建的不需要通知 |
| 任务完成 / 取消 / 重新激活 | ❌ | 状态变更不产生通知 |

**去重**：`_check_due()` 先扫全量通知，若已有 `todo_id + title` 相同的记录就跳过
（⚠️ 全量扫后在内存里比，量小没问题，放量要改成仓储层按两列过滤 —— §12.5）。

**总开关**：以上两处都走 `create_notification()`，受 `Setting.todo_notify_in_app` 控制（§3.4）。

### 6.2 通知生命周期

```
创建（unread） ──标记已读──> read
```

站内信没有 `pending` / `sent` / `failed` —— 没有「发送」环节（不像邮件会发送失败），
**创建即送达**，`is_read` 布尔 + `read_at` 就够。

### 6.3 前端展示（实况）

顶部导航栏的**铃铛 + 未读角标**（`index.html` 的 `#notif-panel` / `#bell-badge`，逻辑在 `app.js`）：

- 未读数 > 0 显示角标，> 99 显示 `99+`
- 点击展开最近 **20 条**（`API.todoNotifications({ limit: 20 })`）
- 单条点击 → 标记已读 + 刷新角标；底部「全部已读」「查看全部」（后者跳 `#/todo`）
- 角标刷新走 `refreshBellBadge()`，**模块关停时（`!MODULES?.todo`）直接返回**，不打接口
- 面板取数失败是**静默**的（`catch { /* 静默失败 */ }`）—— 有意的降级，但排障时要记得它不报错

### 6.4 通知清理（Retention）

站内信只增不删，半年后表会变得很大。**已落地**：`services/scheduler.py::_cleanup_notifications`
（每天 03:00，**物理删除**）：

| 项 | 值 |
| --- | --- |
| job_id | `todo_cleanup_notifications` |
| 清理规则 | `is_read=True` 且 `read_at < now - 90 天` |
| 保留 | 未读通知**始终保留**（用户不读也不删，避免丢失提醒） |
| 常量 | `NOTIFICATION_RETENTION_DAYS = 90` |

---

## 7. 调度机制（APScheduler 共享改造，已落地）

### 7.1 改造前后

| | 改造前 | 改造后 |
| --- | --- | --- |
| 调度器实例 | `modules/recurring/services/scheduler.py` 持有模块级 `_scheduler` | **`app/core/scheduler.py`** 持有全局单例（`start_scheduler` / `shutdown_scheduler` / `add_job` / `remove_job`） |
| 生命周期 | `main.py` lifespan 直接管 recurring 的调度器 | `main.py` lifespan 调 `core.scheduler.start_scheduler()` / `shutdown_scheduler()` |
| 注册方式 | recurring 自己 `add_job` | recurring 与 todo **各调 `core.scheduler.add_job(...)`**，共用同一实例（不是各起一个线程） |
| 关停语义 | job 内部判 `module_enabled` | **不变**（同一套模式） |

`main.py` lifespan 的顺序：`start_scheduler()` → `register_recurring_jobs()` → `register_todo_jobs()`；
退出时 `shutdown_scheduler()`。

### 7.2 todo 的三个 job

| job_id | 触发 | 执行内容 |
| --- | --- | --- |
| `todo_scan_rules` | 每天 **01:30**（错开 recurring 的 01:00） | 遍历 enabled 规则 → 查数据快照 → domain evaluate → 去重 → 落库 + 通知；末尾刷新 `last_evaluated_at` |
| `todo_check_due` | 每天 **08:00** | 扫 `open` 且 `due_date <= today` 的任务 → 发「任务已到期」通知（按 `todo_id + title` 去重） |
| `todo_cleanup_notifications` | 每天 **03:00** | 物理删除 90 天前的已读通知（§6.4） |

- **模块关停时**：每个 job 函数体**第一件事**就是 `settings.module_enabled("todo")`，为假直接 return
  （不报错、不派生任务），**线程不停** —— 重新启用后立即恢复
- **独立事务**：调度器不共享请求级会话，每个 job 自己开 `db.transaction()` 上下文、独立提交
- `todo_scan_rules` 是唯一会**自动**写 `todos` 的路径，返回新建任务数（便于日志核对）

---

## 8. 协同边界

### 8.1 与 `personal` 的边界（**设计的一半没做**）

| 项 | 设计稿 | 实况 |
| --- | --- | --- |
| `personal._build_todos` 保留不动，继续作为 dashboard 返回字段 | ✅ 计划如此 | ✅ 确实没动 |
| todo 模块提供 `get_open_todos()` 供 dashboard 追加合并展示 | ✅ 计划实现 | ❌ **没实现**：总览页仍只展示 personal 固有的两条派生待办，`todos` 表里的任务不会出现在总览页 |
| 仓储层 `TodoRepository.open_todos()`（`status=open`，按 `priority` 升序） | —— | ⚠️ **已实现但零调用者**（全仓只有定义处与仓储 README），即「为合并展示准备的接口」悬空了 |

> 判据（本项目自己的死代码标准）：**无装饰器 + 跨文件 0 引用 = 真死**。
> `open_todos()` 目前正落在这条线上 —— 要么接上合并展示，要么删掉。

```
总览页待办（实况）= personal 固有待办（实时计算，不持久化）
                  ≠ todo 模块的 open 任务（要进 #/todo 页看）
```

- **todo 关停时**：总览页完全不受影响（它本来就没读 todo），`#/todo` 回退总览
- **未来可选**：把固有待办也迁入 todo 模块统一管理 —— 本期不做（减少改动面）

### 8.2 与 `recurring` / `installment` / `closing` 的边界

`schedule` 类规则要读这些模块的实体到期日，**走核心层 repos 聚合，不 import 模块**：

| 数据需求 | 来源 | 聚合方式（实况） |
| --- | --- | --- |
| 分期到期日 | `installments` 表 | `repos.installments.list()` 取 `status="active"`，用 `_installment_next_due()` 自算下一期（覆盖 `monthly` / `biweekly` / `quarterly`），已结清或非 active 返回 `None` |
| recurring 到期日 | `recurring_plans` 表 | `repos.recurring.list()` 取 `status="active"` 且有 `next_date` 的 |
| 账期到期日 | `closings` 表 | ⚪ **未实现**：`_build_schedule_snapshot()` 只处理 `installment` / `recurring`，`source_type="closing"` 返回空列表（§12.2） |

**软删除联动**：查询走 `BaseRepository.scope()`（默认排除 `deleted_at IS NOT NULL`），
确保 domain 层**永远不会评估已删除的实体**。当前各实体的删除机制：

| 实体 | 删除方式 | 规则悬空时的处理 |
| --- | --- | --- |
| `Transaction` | 软删除（`deleted_at`） | `frequency` 类统计时 `scope()` 自动过滤回收站流水 |
| `Account` | 物理删除（关联 `ondelete="SET NULL"`） | `threshold` 类查不到余额 → 静默跳过 |
| `Installment` / `RecurringPlan` | 物理删除 | `schedule` 类查不到到期项 → 不生成任务 |

**原则（已贯彻）**：domain 的 `evaluate_*` 只接收**已过滤的数据快照**，自身不做存在性校验；
「排除已删除实体」的责任全部落在 service 层的查询阶段。

### 8.3 与核心层的关系

```
modules/todo/
  ├── domain/rules.py    → 只依赖 stdlib + domain 层类型（零 IO）
  ├── domain/task.py     → 只依赖 stdlib（状态流转纯函数）
  └── services/
      ├── tasks.py       → repos.todos + domain.task
      ├── rules.py       → repos.{accounts, transactions, installments, recurring} + domain.rules
      │                    + domain.balances.compute_balances_minor + schemas.contracts（三个 params schema）
      ├── notify.py      → repos.notifications + repos.settings
      └── scheduler.py   → core.scheduler + services.rules
```

---

## 9. API 路由（实况 14 路径 / 19 操作）

前缀 `/api/todo`，写在 `app/routers/todo.py`，**每条都带 `Depends(get_current_user)`**
（`backend/tests/test_auth_guard.py` 已把 `/api/todo` 钉进「必须有鉴权」的名单）。

### 9.1 任务（5 路径 / 8 操作）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/todo/tasks` | 任务列表，支持 `status` / `source` 筛选 |
| GET | `/api/todo/tasks/{id}` | 任务详情（**原设计稿未列，实现时补的**） |
| POST | `/api/todo/tasks` | 创建手动任务（201） |
| PATCH | `/api/todo/tasks/{id}` | 更新（标题 / 优先级 / 截止日 / 备注 / refType / refId） |
| POST | `/api/todo/tasks/{id}/complete` | 标记完成 |
| POST | `/api/todo/tasks/{id}/cancel` | 取消 |
| POST | `/api/todo/tasks/{id}/reopen` | 重新激活（仅手动任务，否则 400） |
| DELETE | `/api/todo/tasks/{id}` | 删除 |

### 9.2 规则（5 路径 / 7 操作）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/todo/rules` | 规则列表 |
| POST | `/api/todo/rules` | 创建规则（201） |
| PATCH | `/api/todo/rules/{id}` | 更新（name / params / template） |
| POST | `/api/todo/rules/{id}/enable` | 启用 |
| POST | `/api/todo/rules/{id}/disable` | 禁用 |
| DELETE | `/api/todo/rules/{id}` | 删除 |
| POST | `/api/todo/rules/{id}/test` | **试运行**：返回当前会派生哪些任务（含 `dedupKey`），**不落库** |

### 9.3 通知（4 路径 / 4 操作）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/todo/notifications` | 通知列表（`unread_only` + `limit`，默认 50、上限 200） |
| GET | `/api/todo/notifications/unread_count` | 未读计数（**原设计稿未列，实现时补的**） |
| PATCH | `/api/todo/notifications/{id}/read` | 标记已读 |
| POST | `/api/todo/notifications/read_all` | 全部已读 |

> **出参**：任务 `todo_out()`、通知 `notification_out()`、规则 `todo_rule_out()`
> （`params` 的 key 用 `to_camel` 转回 camelCase）。全部 camelCase。

---

## 10. 前端视图（实况）

### 10.1 结构

```
frontend/js/views/todo.js       144 行  外壳 + 两个标签（任务 / 规则）
frontend/js/forms/todo.js        58 行  手动任务表单
frontend/js/forms/todo_rule.js  190 行  规则表单（三套条件参数表单按 condition_type 切换）
```

**为什么没做成 `views/todo/` 目录**：本模块前端只有两个标签、一个列表页 + 两个弹窗，
按 `frontend/README.md` 的「一个视图一个文件」粒度，单文件 144 行比四个碎文件更好维护
（`recurring.js` / `installments.js` 也是单文件）。**代价**：没有独立设置标签（§10.4）。

### 10.2 任务标签

- 按状态分三组渲染：待办 / 已完成 / 已取消（各组带计数，空组不渲染）
- 卡片：标题 + 优先级徽标 + 来源徽标（派生任务标「规则」）+ 到期日（逾期标红并写「已逾期 ·」）+ 备注
- 操作：`完成` / `取消`（仅 `open`）、`重新激活`（仅手动且非 `open`）、编辑（仅手动且 `open`）、删除
- 空态引导「立即新增」

### 10.3 规则标签

- 卡片：规则名 + 启用/禁用徽标 + 条件类型徽标 + 派生优先级徽标 + 标题模板（回显）+ 参数（`JSON.stringify` 直出）
- 操作：试运行（弹窗列出会派生的任务 + `dedupKey`，**不落库**）、编辑、删除、启用/禁用
- 表单：规则名称 + 条件类型（阈值 / 频次 / 时间，切换即重建参数区）+ 派生优先级 + 标题模板 + 按类型展开的参数控件
  - `threshold`：监控账户（`optAccounts`）+ 比较操作 + 阈值金额（**元**，前端 ×100 转 minor）+ 币种（只读，取所选账户币种）
  - `frequency`：分类（`optNatureTree`，含「不限分类」）+ 交易类型 + 时间窗口 + 统计指标 + 比较操作 + 阈值
  - `schedule`：来源类型（**下拉只有「分期」「定期交易」两项**，与 §12.2 一致）+ 提前天数 + 仅提醒已逾期
- 前端只做必填校验（名称 / 标题模板 / 阈值金额 / 监控账户），结构校验仍由后端 Pydantic 兜底

### 10.4 通知设置（⚪ 未做）

设计稿规划了一个「通知设置」标签（站内信开关 + 显示扫描时间）。**实况没有这个标签**，
`SETTINGS_TABS` 仍为 9 项且不含 todo —— 原因见 §3.4：`todo_notify_in_app` 只在后端与接口层存在，
前端既没有开关也不读它。**当前只能通过改库 / 调接口改这个偏好。**

### 10.5 「立即处理」跳转按钮（⚪ 未做）

设计稿的卡片上有一个跳到 `refType` / `refId` 对应实体的按钮。实况没有：
`refType` / `refId` 由规则引擎写入并随接口返回，但**没有消费方**。

### 10.6 通知铃铛

见 §6.3 —— 在 `app.js`，**不在** `core/notify.js`。

### 10.7 路由与入口

- `VIEWS` 里声明 `{ v: 'todo', lbl: '待办提醒', module: 'todo' }`，侧栏 12 项之一
  （默认声明顺序 `… recurring, todo, stats, clouddrive, ai_panel_default`）
- `#/todo` 由 `registry.js` 的 `guard: () => moduleEnabled('todo')` 把关，关停时回退总览
- 视图内**两个标签不进 URL**（标签状态在 `views/todo.js` 的模块级 `_tab` 里，刷新回「任务」）——
  与投资页「子标签走子路径」不同，这是简化取舍

---

## 11. 落地过程与差异

### 11.1 分阶段（三期已落地）

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| **Phase 1** 基础设施 + 手动任务 | `todos` / `notifications` 表 + Setting 字段；`domain/task.py`；`services/{tasks,notify}.py`；`routers/todo.py` 任务与通知路由；前端任务列表；模块注册 | ✅ |
| **Phase 2** 规则引擎 | `todo_rules` 表；`domain/rules.py`（三类 params + evaluate）；`services/rules.py`（CRUD + 快照查询 + 去重落库 + 试运行）；契约层三个 params schema；前端规则标签与表单 | ✅ |
| **Phase 3** 调度 + 通知联动 | `core/scheduler.py` 新增 + recurring 改造；`todo/services/scheduler.py` 三个 job；派生 / 到期即发通知；前端通知铃铛 | ✅ |
| **Phase 4** 邮件 / Web Push | `notifications` 加 `channel` 列；Notifier 抽象；SMTP / VAPID 配置；派发 job（含重试） | ⚪ **未做** |

### 11.2 与原设计稿的差异清单

| # | 设计稿 | 实况 | 性质 |
| --- | --- | --- | --- |
| 1 | 前端 `views/todo/` 四文件 + 设置标签 | 单文件 `views/todo.js` 两标签，无设置标签 | 简化（§10.1） |
| 2 | 顶部导航铃铛实现于通知模块 | 实际在 `app.js`；`core/notify.js` 只是 toast 工具 | 落点变化（§2.2） |
| 3 | `GET /tasks/{id}` 未列 | 已实现 | 补的 |
| 4 | `GET /notifications/unread_count` 未列 | 已实现（铃铛角标要用） | 补的 |
| 5 | `TodoRulePatch` 未提校验约束 | 更新 `params` 必须同时给 `condition_type` | 补的 |
| 6 | dashboard 合并展示 todo open 任务 | **未做**，`open_todos()` 悬空 | 未落地（§8.1） |
| 7 | `schedule` 支持三种来源 | 只实现 `installment` / `recurring` | 未落地（§12.2） |
| 8 | 通知设置标签（站内信开关） | 后端字段有、前端 UI 无 | 未落地（§10.4） |
| 9 | 卡片「立即处理」跳转按钮 | 未做，`refType` / `refId` 无消费方 | 未落地（§10.5） |
| 10 | 「迁移 personal 固有待办」列为将来可选 | 仍是将来可选 | 一致 |

### 11.3 收尾复查抓到的问题（**改代码前先看这节**）

| # | 问题 | 判据 | 影响 |
| --- | --- | --- | --- |
| A | **`priority` 语义前后端相反** | 后端 `db/models.py` 注释与 `repositories/README.md` 写「`1` = 紧急 / 2 普通 / 3 低」，`open_todos()` 注释写「升序 = 紧急在前」；前端 `forms/todo.js::PRIORITIES` 与 `views/todo.js::PRIORITY_BADGES` 却是 **1 = 低 / 2 = 中 / 3 = 高**，而 `forms/todo_rule.js` 又是 **1 = 高** | 手动任务里选「高」存 `3`、选「低」存 `1`；排序与徽标只对了一半。**三处口径必须统一**（§12.1） |
| B | **`_window_bucket` 有两份** | `domain/rules.py` 与 `services/rules.py` 各一份同名实现 | 目前两份逻辑一致所以无症状；改一处就会「规则明明命中却一条都不派生」，且只在跨月 / 跨季时发作 |
| C | `TodoRepository.open_todos()` 零调用者 | 全仓只有定义与仓储 README | 真死代码（§8.1）：接上合并展示或删掉 |
| D | 通知偏好无 UI | 前端全仓 `todoNotifyInApp` 零命中 | 用户改不了（§10.4） |
| E | 后端冒烟对 `/api/todo` **零覆盖** | `smoke_test.py` 里 `/api/todo` 零命中；唯一相关断言是总览页的 `todos` 字段 | 接口面回归不会被冒烟拦住（e2e 只覆盖菜单项与守卫） |

> A–E 都是**文档化而非静默处理** —— 本文只记录事实；修法涉及行为改动，不在文档层动手。

---

## 12. 已知限制

### 12.1 ⚠️ `priority` 口径冲突（待统一）

| 位置 | 声明的口径 |
| --- | --- |
| `db/models.py` 字段注释 | `1=紧急 2=普通 3=低` |
| `backend/app/repositories/README.md` | `1 紧急 / 2 普通 / 3 低` |
| `repositories/repos.py::open_todos()` 注释 | 「按优先级升序（**紧急在前**）」⇒ 隐含 1 = 最高 |
| `frontend/js/forms/todo.js::PRIORITIES`（手动任务表单） | **1=低 / 2=中 / 3=高** |
| `frontend/js/views/todo.js::PRIORITY_BADGES`（徽标） | **1=低 / 2=中 / 3=高** |
| `frontend/js/forms/todo_rule.js`（规则表单） | **1=高 / 2=中 / 3=低** |

**三套互斥口径同时存在于代码里**：「1 = 高/紧急」被全部后端位置 + 规则表单支持；
「1 = 低」只有手动任务那条链（表单 + 徽标）。**建议统一为「1 = 高（紧急）」，改手动任务表单与徽标两处**。
**在此之前，任何文档都不应声称某个单一口径** —— 本表即当前唯一准确的记录。

### 12.2 `schedule` 的 `closing` 来源是「接受但不生效」

`ScheduleParamsSchema` 允许 `source_type="closing"`（422 拦不住），但
`services/rules.py::_build_schedule_snapshot()` 不处理该分支 ⇒ 永远返回空列表 ⇒
**这类规则建得出来、扫得动、却一条任务都不会派生，且不报错**。
前端配合得很好（下拉只有「分期」「定期交易」），所以从界面进不去 —— **只能从接口进**。

### 12.3 通知偏好只能改库

§3.4 / §10.4：`todo_notify_in_app` 无 UI，想关掉站内信目前只能直接改库或调接口。

### 12.4 派生任务的跳转信息无消费方

`refType` / `refId` 写入了、出参了，但前端没有「立即处理」按钮（§10.5）。

### 12.5 扫描是全量内存过滤，未做规模优化

- `_build_frequency_snapshot` 一次拉全量流水后在内存过滤（按窗口起点 + 分类 / 类型）
- `_check_due()` 全量扫通知后内存比 `todo_id + title`
- `_cleanup_notifications()` 全量扫通知后逐条删

规则数量预期 < 50、单用户通知量小 ⇒ 单次扫描可接受；**放量时要改成仓储层过滤**。

### 12.6 其余已知风险

| 风险 | 现状与对策 |
| --- | --- |
| 派生任务堆积（规则持续命中但用户不处理） | `cancelled` 状态跳过去重，取消后不再刷屏；未做自动归档 |
| 账户删除后规则悬空 | 评估时查不到就跳过（静默降级），**不会自动禁用规则**；想停得手动禁用 |
| `template` 占位符写错 | `_SafeFormatter` 容错，标题里留一个花括号，不崩 |
| 扫描时间不可配 | 固定 01:30 / 03:00 / 08:00，本期不做配置项 |

---

## 13. 范围边界（明确不做的事）

| 事项 | 理由 |
| --- | --- |
| 邮件 / Web Push 通知 | 需 SMTP / VAPID / 推送服务，引入外部依赖；后置 Phase 4（未做） |
| 迁移 personal 固有待办 | 减少改动面，保留 `_build_todos` 原位不动 |
| `frequency.category` 多选 | 保持极简，盯多个分类建多条规则 |
| `schedule.source_type` 多选 | 不同来源的跳转目标不同，混在一起路由推导会乱 |
| `template.action` 用户自定义 | 由 `condition_type` 自动推导，减少配置负担 |
| 规则的复合条件（AND / OR） | 一条规则一个条件，复合需求用多条规则组合 |
| 任务的子任务 / 依赖关系 | 任务扁平，不做树形结构 |
| 通知的定时推送（如每天 9 点提醒未读） | 站内信实时产生即可 |
| 扫描时间用户可配 | 固定时间，减少配置项 |
| `notifications.channel` 列 | 只有一种通道，后置时再加 |

---

## 14. 验证方式

| 层面 | 命令 / 判据 | 现状 |
| --- | --- | --- |
| 接口面 | `python -c "from app.main import app; p=app.openapi()['paths']; …"` | 全开态 **115 路径 / 157 操作**（`todo` 贡献 **14 / 19**）；关停即整段消失 |
| 文档计数 | `python backend/tests/check_doc_counts.py` | 111 通过 / 0 失败（2026-10-04） |
| 分层契约 | `lint-imports`（**必须**用 `python -c "…lint_imports()"` 跑，直接跑命令行无输出且 exit=0） | 2 kept / 0 broken |
| 鉴权 | `python backend/tests/test_auth_guard.py` | `/api/todo` 在「必须有鉴权」名单内 |
| 前端渲染 | `python frontend/tests/e2e_test.py`（254 项断言） | 覆盖：侧栏 12 项含 `todo`、默认声明顺序含 `todo`、`#/todo` 守卫回退 |
| 后端冒烟 | `python backend/tests/smoke_test.py`（980 项断言） | ⚠️ **`/api/todo` 零覆盖**（§11.3-E） |

> 想手动看本模块，最快的两条路：① 在 `#/todo` 建一条手动任务 + 一条阈值规则，
> 用规则卡片的「试运行」看会派生什么；② 直接调 `POST /api/todo/rules/{id}/test`，
> 或把某条规则的 `due_date` 设成今天后等 08:00 的 `todo_check_due`。
