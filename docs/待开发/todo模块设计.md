# Todo 模块设计文档

> **状态**：**设计中** —— 待实施
> **版本**：v0.1（初版草案）
> **日期**：2026-10-04
> **关联**：
> - [`../说明文档/架构/模块化架构.md`](../说明文档/架构/模块化架构.md)（三层架构总览）
> - [`../说明文档/专项设计/定期交易模块设计.md`](../说明文档/专项设计/定期交易模块设计.md)（recurring 模块，APScheduler 共享改造对象）
>
> **范围**：任务状态机 + 规则引擎 + 站内信通知。邮件 / Web Push **明确后置**。

---

## 1. 背景与定位

### 1.1 现状

当前「待办与提醒」以**派生计算字段**形式嵌在总览页，零独立实体：

- `personal/services/state.py:500` 的 `_build_todos` 实时计算两条待办（未对账账户 + 即将到期分期），作为 `build_dashboard` 的返回字段
- `state.py:491` 的 `alerts` 只是 4 个计数徽标
- `services/plans.py:121` 的 `due_soon` 是核心层纯函数，被 personal 调用
- **没有** Todo / Reminder / Notification 表、路由、服务、前端视图
- **没有** 任何通知通道（邮件 / 推送 / 站内信）

### 1.2 目标

做成与 `investment` / `recurring` 平级的**可关停独立模块**，提供：

1. **手动任务**：用户自主创建待办（标题 / 优先级 / 截止日 / 关联实体），可勾选完成
2. **规则派生任务**：用户配置规则（阈值 / 频次 / 时间三类条件），条件满足时自动生成任务
3. **站内信通知**：任务创建 / 到期时产生站内信，用户在通知列表查看

### 1.3 独立模块判据

> **「离开个人记账还有没有意义？」**

成立。企业账同样有待办与提醒（审批到期、报表催收）。本模块有自洽的领域内核（任务状态机 + 规则引擎），不是薄薄的聚合层。

### 1.4 通知通道范围（第一期收敛）

| 通道 | 第一期 | 后置 | 理由 |
|---|---|---|---|
| 站内信（in-app） | ✅ | | 零外部设施依赖，复用现有数据库 |
| 邮件（SMTP） | | ✅ | 需配置 SMTP 服务器，引入外部依赖 |
| Web Push | | ✅ | 需 Service Worker + VAPID + 推送服务，成本高 |

**坚守底线**：第一期不引入任何外部服务依赖，全部精力集中在任务状态机和规则引擎内核。

---

## 2. 模块结构

### 2.1 后端

```
backend/app/modules/todo/                    # 与 personal / investment 平级
├── __init__.py          # 模块说明 + 依赖方向声明
├── domain/
│   ├── __init__.py
│   ├── task.py          # 任务状态机（纯函数：状态流转校验）
│   └── rules.py         # 规则引擎（三类条件的 params dataclass + evaluate 纯函数）
└── services/
    ├── __init__.py
    ├── tasks.py         # 任务 CRUD + 派生任务落库 + 去重判定
    ├── rules.py         # 规则 CRUD + 评估调度（查数据 → 喂 domain → 落库）
    ├── notify.py        # 站内信：任务创建/到期时生成通知记录
    └── scheduler.py     # 注册定时 job（规则扫描 + 到期检查），调 core.scheduler
```

**路由**统一写在核心层 `app/routers/todo.py`，由 `main.py` 挂载（与 investment / recurring 同一条约定）。

**依赖方向**（单向，受 `modules-no-cross` 契约守护）：

```
modules/todo/ → app.{core, db, domain, repositories, schemas, services}
modules/todo/ → ✗ modules/personal/（禁止横穿）
modules/todo/ → ✗ modules/recurring/（禁止横穿）
modules/todo/ → ✗ modules/installment/（禁止横穿）
```

### 2.2 前端

```
frontend/js/views/todo/                     # 独立视图目录
├── index.js             # 外壳：任务 / 规则 / 设置 三标签分派
├── tasks.js             # 任务列表（手动 + 派生统一展示，可勾选完成 / 取消）
├── rules.js             # 规则配置（CRUD + 启停 + 条件参数表单）
└── settings.js          # 通知设置（站内信开关）
```

### 2.3 模块注册（四道闸）

参照 investment / recurring 的注册机制，新增 todo 模块需同时落下四道闸：

| 闸 | 位置 | 改动 |
|---|---|---|
| ① 模块清单 | `core/config.py::MODULES` | 元组新增 `todo` 条目（id / label / summary / entry / impact） |
| ② 后端路由 | `main.py::module_runtime.bind` | 新增 `"todo": todo.router` 映射 |
| ③ 前端菜单 | `frontend/js/core/catalog.js::VIEWS` | 新增 todo 视图条目，标注 `module: 'todo'` |
| ④ 前端守卫 | `frontend/js/registry.js::VIEW_RENDERERS` | 新增 todo 渲染器，标注 `guard` / `fallback` |

**配置开关**：`config.yaml` 的 `modules` 段新增 `todo: true`（缺省 True）。环境变量 `LEDGER_MODULES_TODO=false` 可覆盖。

---

## 3. 数据模型

### 3.1 todos 表（任务）

手动任务与规则派生任务**统一存储**，用 `source` 字段区分。

```python
class Todo(TimestampMixin, Base):
    """待办任务。手动创建与规则派生统一存储，source 字段区分来源。"""

    __tablename__ = "todos"

    id: Mapped[str] = StrId("todo_")
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True, index=True)

    # ── 内容 ──
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    #: 1=紧急 2=普通 3=低
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: 截止日（手动任务可设；派生任务由规则决定，时间类有值，阈值/频次类为 NULL）
    due_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)

    # ── 来源 ──
    #: manual=手动创建 | rule=规则派生
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    #: 派生任务的来源规则 ID（source="manual" 时为 NULL）
    source_rule_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    #: 派生任务的去重键（source="manual" 时为 NULL）。构成规则见 §4.4
    dedup_key: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)

    # ── 关联实体（「立即处理」按钮跳转目标）──
    #: account | category | installment | recurring | closing | none
    ref_type: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    ref_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # ── 状态 ──
    #: open=待处理 | done=已完成 | cancelled=已取消
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
```

### 3.2 todo_rules 表（规则）

```python
class TodoRule(TimestampMixin, Base):
    """用户自定义的派生规则——条件满足时自动生成 todo 任务。"""

    __tablename__ = "todo_rules"

    id: Mapped[str] = StrId("tr_")
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)

    # ── 条件 ──
    #: threshold | frequency | schedule（判别符，决定 params 的结构）
    condition_type: Mapped[str] = mapped_column(String(12), nullable=False)
    #: 各类型的专属参数（JSON，结构见 §4.2）。放 JSON 是因为三类参数异构，
    #: 拍平到列会有大量 NULL 且无法统一加外键约束
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    # ── 派生任务模板 ──
    #: title 模板（含占位符）+ 优先级。action 跳转目标由 condition_type 自动推导，不让用户配
    template: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    # ── 状态 ──
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: 上次评估时间（调度器每次扫描后刷新，用于「跳过刚评估过的规则」节流）
    last_evaluated_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
```

**设计取舍**：`params` 用 JSON 而非拍平到列。参照 `Setting.ai_panel_widgets` / `Transaction.meta_data` 的先例。代价是 `params.account_id`（threshold 类）失去外键约束，但账户删除时规则只是「悬空」，评估时查不到余额就跳过，可接受。

### 3.3 notifications 表（站内信）

```python
class Notification(TimestampMixin, Base):
    """站内信通知。任务创建 / 到期时产生，用户在通知列表查看。"""

    __tablename__ = "notifications"

    id: Mapped[str] = StrId("ntf_")
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True, index=True)

    #: 关联任务（可选 —— 站内信始终关联一个 todo）
    todo_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("todos.id", ondelete="CASCADE"), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")

    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
```

**第一期不引入 `channel` 字段**：只有站内信一种通道。后置邮件 / Web Push 时再加 `channel` 列做区分。

### 3.4 Setting 新增字段

```python
# Setting 模型新增（用户级通知偏好）
todo_notify_in_app: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
```

模块总开关由 `config.yaml` 的 `modules.todo` + `MODULES` 机制管理，不在 Setting。Setting 只存用户级偏好。

---

## 4. 规则引擎

### 4.1 三类条件总览

| 类型 | condition_type | 语义 | 派生数量 | 典型场景 |
|---|---|---|---|---|
| 阈值 | `threshold` | 账户余额越过某条线 | 1（一个账户一条） | 储蓄卡余额低于 500 元 |
| 频次 | `frequency` | 时间窗口内流水笔数/金额越线 | 1（一个窗口一条） | 餐饮类支出本月超过 10 笔 |
| 时间 | `schedule` | 某来源实体即将/已经到期 | **N**（每个命中实体一条） | 分期到期前 7 天提醒 |

### 4.2 params JSON 结构

#### ① threshold（阈值类）

```json
{
  "account_id": "acc_xxx",
  "operator": "lt",
  "threshold_minor": 50000,
  "currency": "CNY"
}
```

| 字段 | 取值 | 说明 |
|---|---|---|
| `account_id` | 账户主键 | 监控哪个账户 |
| `operator` | `lt` / `gt` / `lte` / `gte` | 低于 / 高于 / 不低于 / 不高于 |
| `threshold_minor` | 整数 | 阈值金额（最小单位，与 `amount_minor` 同口径） |
| `currency` | 币种 | 与账户币种比对 |

**匹配语义**：`compare(account.balance_minor, operator, threshold_minor)` → 命中则派生 1 个任务
**dedup_key**：`rule_id + ":" + account_id`

#### ② frequency（频次类）

```json
{
  "category": "cat_food",
  "tx_type": "expense",
  "window": "month",
  "metric": "count",
  "operator": "gt",
  "threshold": 10
}
```

| 字段 | 取值 | 说明 |
|---|---|---|
| `category` | 分类账户 ID 或 `null` | `null` = 不限分类。**单选**（盯多个分类建多条规则） |
| `tx_type` | `expense` / `income` / `null` | `null` = 不限类型 |
| `window` | `week` / `month` / `quarter` / `year` | 统计时间窗口 |
| `metric` | `count` / `amount` | 按笔数或按金额 |
| `operator` | `gt` / `gte` | 超过 / 达到 |
| `threshold` | 整数 | `count` 时是笔数，`amount` 时是 minor |

**匹配语义**：统计当前窗口内符合条件的流水，`compare(stat, operator, threshold)` → 命中则派生 1 个任务
**dedup_key**：`rule_id + ":" + category + ":" + window_bucket`（window_bucket 如 `2026-10`，同一窗口内最多一条）

#### ③ schedule（时间类）

```json
{
  "source_type": "installment",
  "lead_days": 7,
  "overdue_only": false
}
```

| 字段 | 取值 | 说明 |
|---|---|---|
| `source_type` | `installment` / `recurring` / `closing` | 到期实体来源。**单选**（不同来源的 action 跳转目标不同） |
| `lead_days` | 整数或 `null` | 提前几天提醒；`0` = 到期当天；`null` = 只提醒逾期 |
| `overdue_only` | bool | `true` = 仅逾期，忽略未到期 |

**匹配语义**：遍历该来源所有实体的 `due_date`，命中 `due_date - today <= lead_days`（或逾期）→ **每个命中实体派生 1 个任务**（一对多）
**dedup_key**：`rule_id + ":" + source_type + ":" + entity_id + ":" + due_date`

### 4.3 template JSON 结构

```json
{
  "title": "账户 {account_name} 余额低于 {threshold}",
  "priority": 2
}
```

- `title`：含占位符的模板。派生时由 services 层用 `template.format(**kwargs)` 填充。占位符按条件类型可用不同变量（见下表）。**KeyError 容错**：占位符缺失时保留原 `{xxx}` 文本而非崩溃
- `priority`：`1`（紧急）/ `2`（普通）/ `3`（低）
- **action 跳转目标不让用户配**，由 `condition_type` 自动推导：

| condition_type | action 跳转 | ref_type |
|---|---|---|
| threshold | 账户详情 | `account` |
| frequency | 流水筛选页（按 category + tx_type） | `category` |
| schedule | 对应实体详情（分期 / 计划 / 账期） | `installment` / `recurring` / `closing` |

**各条件类型可用的占位符**：

| condition_type | 可用占位符 |
|---|---|
| threshold | `{account_name}` `{threshold}` `{balance}` |
| frequency | `{category}` `{count}` `{amount}` `{window}` |
| schedule | `{entity_title}` `{due_date}` `{days}` `{overdue}` |

### 4.4 去重机制

派生任务每次扫描都可能重新命中，不能反复创建。机制：

1. 每条候选任务带一个 `dedup_key`（构成规则见 §4.2 三类）
2. 扫描时先查已存在的任务及其 `dedup_key` + `status`
3. 候选任务 `dedup_key` 已存在且 `status in (open, cancelled)` → **跳过**
4. 候选任务 `dedup_key` 不存在，或已存在但 `status = done` → **新建**

**状态语义**：
- `open` → 跳过：任务还在，不重复创建
- `cancelled` → 跳过：用户主动忽略，不想被刷屏
- `done` → 允许重新创建：用户处理完了（如去充值了），条件若再次满足说明又出问题了，应重新提醒

时间类的 `dedup_key` 含 `due_date`，所以同一分期下一期到期时会生成新任务（不同 due_date），不会因为上一期提醒过就漏掉下一期。

### 4.5 domain 层纯函数接口

参照 `ScheduleContext` 的 `@dataclass(frozen=True)` 风格，domain 层零 IO，数据由 services 层查好注入。

```python
# domain/rules.py

# ── 条件参数（frozen dataclass，与 ORM 解耦）──

@dataclass(frozen=True)
class ThresholdParams:
    account_id: str
    operator: str           # lt | gt | lte | gte
    threshold_minor: int
    currency: str

@dataclass(frozen=True)
class FrequencyParams:
    category: str | None
    tx_type: str | None
    window: str             # week | month | quarter | year
    metric: str             # count | amount
    operator: str           # gt | gte
    threshold: int

@dataclass(frozen=True)
class ScheduleParams:
    source_type: str        # installment | recurring | closing
    lead_days: int | None
    overdue_only: bool

# ── 派生结果 ──

@dataclass(frozen=True)
class DerivedTask:
    dedup_key: str
    title: str              # 已填充占位符
    priority: int
    due_date: dt.date | None
    source_rule_id: str
    ref_type: str
    ref_id: str | None

# ── 数据快照（services 层查好注入，每类只接收自己需要的数据）──

@dataclass(frozen=True)
class AccountBalance:
    account_id: str
    name: str
    balance_minor: int
    currency: str

@dataclass(frozen=True)
class FrequencyStat:
    category: str | None
    tx_type: str | None
    window_bucket: str      # "2026-10"
    count: int
    amount_minor: int

@dataclass(frozen=True)
class DueItem:
    entity_id: str
    entity_type: str        # installment | recurring | closing
    due_date: dt.date
    title: str              # 实体标题（如"花呗分期第3期"）

# ── 评估纯函数 ──

def evaluate_threshold(
    params: ThresholdParams,
    rule_id: str,
    template: TaskTemplate,
    balances: dict[str, AccountBalance],
    today: dt.date,
) -> list[DerivedTask]: ...

def evaluate_frequency(
    params: FrequencyParams,
    rule_id: str,
    template: TaskTemplate,
    stats: list[FrequencyStat],
    today: dt.date,
) -> list[DerivedTask]: ...

def evaluate_schedule(
    params: ScheduleParams,
    rule_id: str,
    template: TaskTemplate,
    due_items: list[DueItem],
    today: dt.date,
) -> list[DerivedTask]: ...
```

**数据注入由 services 层做**（参照 recurring 模块 `scheduler.py` 查 `due_plans` 后喂给 domain 函数的模式）：services 层根据规则的 `condition_type` 只查该类需要的数据，构建最小 snapshot 传入。

### 4.6 Pydantic 入参校验（防线前移）

`params` 和 `template` 选用 JSON 存储，失去了数据库层的外键和强类型约束。**必须在 `routers/todo.py` 这一层用 Pydantic 做严格入参校验，绝不让脏 JSON 落库**。

在 `schemas/contracts.py` 中新增三个 params Schema（参照现有 `CamelModel` + `Literal` 风格）：

```python
# schemas/contracts.py 新增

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

class TaskTemplateSchema(CamelModel):
    title: str = Field(max_length=200)
    priority: Literal[1, 2, 3] = 2
```

**按 `condition_type` 分派校验**——由于 `condition_type` 是独立列（不在 `params` JSON 内），用 `model_validator` 在 `TodoRuleCreate` 上做外部 discriminator：

```python
class TodoRuleCreate(CamelModel):
    name: str = Field(max_length=64)
    condition_type: Literal["threshold", "frequency", "schedule"]
    params: dict[str, Any]      # 入参时是裸 dict，由下方 validator 强校验
    template: TaskTemplateSchema

    @model_validator(mode="after")
    def _validate_params_by_type(self) -> "TodoRuleCreate":
        """根据 condition_type 强校验 params 结构，脏 JSON 直接 422。"""
        schema = {
            "threshold":  ThresholdParamsSchema,
            "frequency":  FrequencyParamsSchema,
            "schedule":   ScheduleParamsSchema,
        }[self.condition_type]
        schema(**self.params)    # 校验失败抛 ValidationError → 422
        return self
```

**校验链路**：`HTTP 请求 → TodoRuleCreate（Pydantic 422 拦截）→ service 层 → ORM 落库`。脏 JSON（缺字段 / 类型错 / 枚举野值）在 router 层就被拦住，永远不会到达 service 层和数据库。

---

## 5. 任务状态流转

```
                    ┌──────────────────────────────┐
                    │         创建（create）         │
                    └──────────────┬───────────────┘
                                   │
                                   ▼
                              ┌────────┐
                    ┌────────>│  open  │<────────┐
                    │         └───┬────┘         │
                    │             │              │
              重新激活          完成/取消        重新激活
           （手动操作）        （用户操作）    （手动操作）
                    │         ╱     ╲           │
                    │        ╱       ╲          │
                    │       ▼         ▼         │
                    │  ┌──────┐  ┌──────────┐  │
                    └──│ done  │  │cancelled │──┘
                       └──────┘  └──────────┘
```

**状态定义**：

| 状态 | 含义 | 去重判定 |
|---|---|---|
| `open` | 待处理 | 跳过（不重复创建） |
| `done` | 已完成 | 允许重新创建（条件再次满足时） |
| `cancelled` | 已取消 | 跳过（用户主动忽略） |

**流转规则**：

| 操作 | 前置状态 | 目标状态 | 触发方 |
|---|---|---|---|
| 完成 | open | done | 用户手动 |
| 取消 | open | cancelled | 用户手动 |
| 重新激活 | done / cancelled | open | 用户手动（仅手动任务） |
| 删除 | 任意 | （删除） | 用户手动 |

**派生任务的特殊规则**：
- 派生任务（`source="rule"`）不允许用户「重新激活」——条件是否满足由规则引擎判定，不由用户决定
- 派生任务可以「完成」和「取消」，完成后条件再次满足时会重新生成（`done` 不阻去重）
- 手动任务（`source="manual"`）可以「重新激活」，从 `done` / `cancelled` 回到 `open`

---

## 6. 通知通道（第一期：站内信）

### 6.1 触发时机

| 事件 | 产生通知 | 通知内容 |
|---|---|---|
| 规则派生新任务 | ✅ | 标题 = 任务标题，正文 = "规则「{rule_name}」触发" |
| 手动任务到期（due_date 到了） | ✅ | 标题 = 任务标题，正文 = "任务已到期" |
| 手动任务创建 | ❌ | 自己创建的不需要通知 |
| 任务完成 / 取消 | ❌ | 状态变更不产生通知 |

### 6.2 通知生命周期

```
创建（unread） ──标记已读──> read
```

站内信没有 `pending` / `sent` / `failed` 状态——没有「发送」环节（不像邮件可能发送失败），创建即送达。`is_read` 布尔字段足够。

### 6.3 前端展示

- 顶部导航栏铃铛图标，显示未读计数徽标
- 点击展开通知列表（最近 50 条），每条可点击跳转关联任务
- 「全部已读」操作

### 6.4 通知清理（Retention）

站内信只增不删，半年后表会变得极大。**Phase 3 调度器中加一个 `cleanup_old_notifications` job**：

| 项 | 值 |
|---|---|
| job_id | `todo_cleanup_notifications` |
| 触发 | 每天 03:00（错开扫描 job） |
| 清理规则 | 物理删除 `is_read=True` 且 `read_at < now - 90天` 的通知 |
| 保留 | 未读通知始终保留（即使用户不读也不删，避免丢失提醒） |

```python
# services/scheduler.py 中的 cleanup job 伪码
def _cleanup_old_notifications():
    if not settings.module_enabled("todo"):
        return
    cutoff = dt.datetime.now() - dt.timedelta(days=90)
    repos.notifications.delete_where(
        Notification.is_read.is_(True),
        Notification.read_at < cutoff,
    )
```

**第一期可以不实现**（数据量小），但 job 注册位置在 Phase 3 预留。

---

## 7. 调度机制（APScheduler 共享改造）

### 7.1 现状

`modules/recurring/services/scheduler.py:19` 持有模块级 `_scheduler: BackgroundScheduler` 单例，`main.py:95` lifespan 启动。目前只有 recurring 使用，没有多模块复用机制。

### 7.2 改造方案：调度器下沉核心层

新增 `app/core/scheduler.py`，持有全局调度器实例，提供注册接口：

```python
# app/core/scheduler.py（新增）

_scheduler: BackgroundScheduler | None = None

def start_scheduler() -> None: ...
def shutdown_scheduler() -> None: ...
def add_job(job_id: str, func: Callable, trigger: CronTrigger) -> None: ...
def remove_job(job_id: str) -> None: ...
```

**配套改造**：

| 文件 | 改动 |
|---|---|
| `app/core/scheduler.py` | **新增**，全局调度器实例 + 注册接口 |
| `main.py` lifespan | 改为调 `core.scheduler.start_scheduler()` / `shutdown_scheduler()` |
| `modules/recurring/services/scheduler.py` | 改为调 `core.scheduler.add_job("recurring_execute", ...)` 注册自己的 job |
| `modules/todo/services/scheduler.py` | 调 `core.scheduler.add_job("todo_scan", ...)` 注册规则扫描 job |

### 7.3 todo 模块的定时 job

| job_id | 触发 | 执行内容 |
|---|---|---|
| `todo_scan_rules` | 每天 01:30（错开 recurring 的 01:00） | 遍历 enabled 规则 → 查数据 → evaluate → 去重 → 落库 → 产生通知 |
| `todo_check_due` | 每天 08:00 | 扫描手动任务的 `due_date` 到期 → 产生通知 |
| `todo_cleanup_notifications` | 每天 03:00 | 物理删除 90 天前的已读通知（§6.4） |

**模块关停时**：调度器始终运行，job 内部检查 `settings.module_enabled("todo")`，关停时跳过执行（与 recurring 同模式）。

---

## 8. 各模块协同边界

### 8.1 与 personal 的边界

**第一期不动 personal 的 `_build_todos`**，保留固有待办（未对账 + 分期到期）作为总览页基本功能。

```
总览页待办展示 = personal 固有待办（实时计算，不持久化）
               + todo 模块 open 任务（从 todos 表查）
```

- personal 的 `_build_todos` 保留不动，继续作为 `build_dashboard` 的返回字段
- todo 模块提供 `get_open_todos(user_id)` 服务，dashboard 追加合并展示
- **todo 关停时**：dashboard 只显示 personal 固有待办，todo 部分消失
- **未来可选**：把固有待办也迁入 todo 模块统一管理，但第一期不做（减少改动面）

### 8.2 与 recurring / installment / closing 的边界

todo 模块的 schedule 类规则需要读取这些模块的实体到期日。**走核心层 repos 聚合，不 import 模块**：

| 数据需求 | 来源 | 聚合方式 |
|---|---|---|
| 分期到期日 | `installments` 表 | `repos.installments` 查 `status="active"` 的 `next_due_date` |
| recurring 到期日 | `recurring_plans` 表 | `repos.recurring.due_plans(today)` |
| 账期到期日 | `closings` 表 | `repos.closings` 查未结账账期 |

todo 模块直接查核心层 repos，不 import `modules/installment/` / `modules/recurring/`，不违反 `modules-no-cross` 契约。

**软删除联动**：Service 层在查数据注入时，必须走 `BaseRepository.scope()`（默认排除 `deleted_at IS NOT NULL`），确保 Domain 层永远不会评估已删除的实体。

当前各实体的删除机制：

| 实体 | 删除方式 | 规则悬空时的处理 |
|---|---|---|
| `Transaction` | 软删除（`deleted_at`） | frequency 类查 stats 时 `scope()` 自动过滤回收站流水 |
| `Account` | 物理删除（`ondelete="SET NULL"`） | threshold 类查余额时查不到 → 静默跳过（§13 风险对策） |
| `Installment` / `RecurringPlan` / `PeriodClosing` | 物理删除 | schedule 类查 due_items 时查不到 → 不生成任务 |

**原则**：Domain 层的 evaluate 函数只接收已过滤的数据快照，自身不做存在性校验。所有"排除已删除实体"的责任在 Service 层的查询阶段，通过 `scope()` 或 `status` 过滤完成。

### 8.3 与核心层的关系

```
modules/todo/
  ├── domain/rules.py    → 只依赖 stdlib + domain 层类型（零 IO）
  ├── domain/task.py     → 只依赖 stdlib（状态流转纯函数）
  └── services/
      ├── tasks.py       → repos.todos + domain.task
      ├── rules.py       → repos.{accounts, transactions, installments, recurring, closings} + domain.rules
      ├── notify.py      → repos.notifications
      └── scheduler.py   → core.scheduler + services.rules
```

---

## 9. API 路由

路由前缀 `/api/todo`（遵循 [snake_case 路由约定](../说明文档/架构/模块化架构.md)）。

### 9.1 任务

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/todo/tasks` | 任务列表（支持 status / source 筛选） |
| POST | `/api/todo/tasks` | 创建手动任务 |
| PATCH | `/api/todo/tasks/{id}` | 更新任务（标题 / 优先级 / 截止日 / 备注） |
| POST | `/api/todo/tasks/{id}/complete` | 标记完成 |
| POST | `/api/todo/tasks/{id}/cancel` | 取消 |
| POST | `/api/todo/tasks/{id}/reopen` | 重新激活（仅手动任务） |
| DELETE | `/api/todo/tasks/{id}` | 删除 |

### 9.2 规则

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/todo/rules` | 规则列表 |
| POST | `/api/todo/rules` | 创建规则 |
| PATCH | `/api/todo/rules/{id}` | 更新规则（name / params / template） |
| POST | `/api/todo/rules/{id}/enable` | 启用 |
| POST | `/api/todo/rules/{id}/disable` | 禁用 |
| DELETE | `/api/todo/rules/{id}` | 删除 |
| POST | `/api/todo/rules/{id}/test` | 试运行（返回当前会派生哪些任务，不落库） |

### 9.3 通知

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/todo/notifications` | 通知列表（支持 unread_only 筛选） |
| GET | `/api/todo/notifications/unread_count` | 未读计数 |
| PATCH | `/api/todo/notifications/{id}/read` | 标记已读 |
| POST | `/api/todo/notifications/read_all` | 全部已读 |

---

## 10. 前端视图

### 10.1 视图结构

```
frontend/js/views/todo/
├── index.js       # 外壳：三标签（任务 / 规则 / 设置）分派
├── tasks.js       # 任务列表
├── rules.js       # 规则配置
└── settings.js    # 通知设置
```

### 10.2 任务列表（tasks.js）

- 顶部筛选：全部 / 待处理 / 已完成 / 已取消 + 来源（全部 / 手动 / 派生）
- 列表项：复选框（完成）+ 标题 + 优先级标签 + 截止日 + 来源标签 + 「立即处理」按钮（跳转 ref）
- 派生任务带规则名标注，手动任务可编辑 / 重新激活

### 10.3 规则配置（rules.js）

- 规则列表：名称 + 条件类型 + 启停开关 + 「试运行」按钮
- 新建 / 编辑表单：
  - 基本信息：名称 + 优先级 + 标题模板
  - 条件参数：按 `condition_type` 切换表单（threshold / frequency / schedule 三套表单）
  - 条件类型选择器：阈值 / 频次 / 时间

### 10.4 通知设置（settings.js）

- 站内信开关（`todo_notify_in_app`）
- 扫描时间显示（固定 01:30，第一期不让用户改）

### 10.5 顶部导航铃铛

- 在现有导航栏新增铃铛图标，显示未读计数
- 点击展开通知下拉列表（最近 20 条），底部「查看全部」跳转 todo 模块

---

## 11. 分阶段实施计划

### Phase 1：基础设施 + 手动任务

| 工作项 | 说明 |
|---|---|
| 表结构 | `todos` + `notifications` 表 + Setting 新增字段 |
| domain/task.py | 任务状态机纯函数 |
| services/tasks.py | 任务 CRUD |
| services/notify.py | 站内信基础 |
| routers/todo.py | 任务 + 通知路由 |
| 前端 tasks.js + settings.js | 任务列表 + 通知设置 |
| 模块注册 | 四道闸 + MODULES + config.yaml |

### Phase 2：规则引擎

| 工作项 | 说明 |
|---|---|
| todo_rules 表 | 规则表结构 |
| domain/rules.py | 三类条件 params dataclass + evaluate 纯函数 |
| services/rules.py | 规则 CRUD + 评估调度 + 去重判定 |
| routers/todo.py 规则路由 | 规则 CRUD + 试运行 |
| 前端 rules.js | 规则配置表单（三套条件参数表单） |

### Phase 3：调度 + 通知联动

| 工作项 | 说明 |
|---|---|
| core/scheduler.py | **新增**，调度器下沉核心层 |
| recurring scheduler 改造 | 改为往 core.scheduler 注册 job |
| todo/services/scheduler.py | 注册 `todo_scan_rules` + `todo_check_due` + `todo_cleanup_notifications` 三个 job |
| 通知联动 | 规则派生 / 任务到期时产生站内信 |
| 前端导航铃铛 | 未读计数 + 通知下拉 |

### Phase 4（后置）：邮件 / Web Push

| 工作项 | 说明 |
|---|---|
| notifications 表加 channel 列 | 区分 in_app / email / web_push |
| Notifier 抽象 | 通道协议 + 各实现 |
| Setting 新增通道配置 | SMTP / VAPID 等 |
| 调度 | 通知派发 job（含重试） |

---

## 12. 明确不做的事（第一期）

| 事项 | 理由 |
|---|---|
| 邮件通知 | 需 SMTP 服务器，引入外部依赖，后置 Phase 4 |
| Web Push 通知 | 需 Service Worker + VAPID + 推送服务，成本高，后置 Phase 4 |
| 迁移 personal 固有待办 | 减少改动面，第一期保留 `_build_todos` 原位不动 |
| frequency category 多选 | 保持极简，盯多个分类建多条规则 |
| schedule source_type 多选 | 不同来源的 action 跳转目标不同，混在一起路由推导会乱 |
| template.action 用户自定义 | action 由 condition_type 自动推导，减少配置负担 |
| 规则的复合条件（AND / OR） | 第一期一条规则一个条件，复合需求通过多条规则组合 |
| 任务的子任务 / 依赖关系 | 第一期任务扁平，不做树形结构 |
| 通知的定时推送（如每天 9 点推送未读） | 站内信实时产生即可，不需要定时推送 |
| 扫描时间用户可配 | 固定 01:30，减少配置项 |

---

## 13. 风险与对策

| 风险 | 对策 |
|---|---|
| 规则扫描查全量流水，频次类统计慢 | services 层按 `window` 只查当前窗口数据；规则数量预期 < 50，单次扫描可接受 |
| 派生任务堆积（规则持续命中但用户不处理） | `cancelled` 状态跳过去重，用户取消后不再刷屏；未来可加自动归档（open 超 30 天转 archived） |
| APScheduler 共享改造影响 recurring | 改造范围小（recurring 只改注册方式，不改业务逻辑）；改造前 recurring 的单测验证 |
| `params` JSON 无外键约束，账户删除后规则悬空 | 评估时查不到数据就跳过（静默降级），不崩溃；前端规则列表可标注「关联账户已删除」 |
| template 占位符 KeyError | services 层填充时做容错：缺失占位符保留原 `{xxx}` 文本，不崩溃 |