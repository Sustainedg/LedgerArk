# 编码规范（工程级法则）

| 项 | 内容 |
| --- | --- |
| 文档状态 | 生效（全团队必须遵守） |
| 适用范围 | 前端、后端、测试、文档的所有代码与契约改动 |
| 负责 | 首席架构师（CTO） |
| 更新日期 | 2026-11-07 |
| 配套文档 | `ai编码规范.md`（本仓 AI 编码代理的机器护栏与事故清单）、`system-architecture.md`（架构蓝图，§13 为月末结账专项、§14 为系统架构查看页专项）、`月末结账任务拆解.md` / `系统架构查看页任务拆解.md`（SDE 交付拆解）、`docs/架构/后端架构.md`（分层总览） |

---

## 〇、效力与边界

### 0.1 与其他文档的关系

| 文档 | 定位 | 冲突时 |
| --- | --- | --- |
| **本文** | **工程级法则**：分层、扩展点、契约与 Schema 防腐、禁止清单 | 以本文为准 |
| `ai编码规范.md` | 本仓**机器护栏**与已发生事故的实操清单（`check_doc_counts` / `lint-imports` / 测试分层 / 文档纪律） | 两者不冲突：本文说「必须怎样」，它说「怎么被机器检查、踩过哪些坑」 |
| `docs/架构/*.md` | 已实施的架构说明（讲**为什么**） | 与代码实测冲突时，以护栏与实跑为准，然后回来改文档 |

> **不要重复造第二份标准。** 本文只写「工程级、跨模块、长期有效」的法则；仓库特有的
> 命令、计数、事故细节一律引用 `ai编码规范.md`，不在此复制（DRY 同样适用于文档）。

### 0.2 三条不容协商的底线

1. **账目差一分钱也是错。** 金额全程整数最小单位 + `Decimal`，禁止浮点参与金额运算。
2. **静默错误优先被消灭。** 「不报错但算错」比「报错」严重得多。宁可启动前炸，不可静默失配。
3. **契约先于实现。** 接口、字段、金额口径、错误语义先定死，实现不得自由发挥。

---

## 一、功能分层法则（Controller / Service / Repository / Domain）

### 1.1 四层职责与在本仓的落点

| 通用分层 | 本仓目录 | 职责（一句话） | 硬规则 |
| --- | --- | --- | --- |
| **Controller 层** | `app/routers/` | HTTP 边界：参数解析 → 调 service → 返回 | **薄到一眼看完**；出现校验/换算/业务判断即为放错层 |
| **Contract 层** | `app/schemas/` | 入参校验模型（DTO） | 新契约必须登记 `__init__.py` 导出清单，否则等于没写 |
| **Service 层**（业务逻辑层） | `app/services/`（+ `app/modules/*/services/`） | 业务编排：**校验 → 换算 → 落库 → 副作用 → 整形出参** | 不直接发 SQL；跨模块编排用函数体内延迟导入 |
| **Repository 层**（数据访问层） | `app/repositories/` | **全项目唯一的数据库读写入口** | 新表必须加 Repository 并挂到 `Repositories` 门面；隔离条件靠类上声明 `user_scoped` / `ledger_scoped`，**禁止在查询里手拼隔离条件** |
| **Domain 层**（纯业务算法） | `app/domain/` | 纯函数算法：金额 / 余额 / 周期 / 复式记账 / 成本结转 | **零 IO、零框架**：只 import 标准库与 `domain` 内部；不得出现 DB / HTTP / FastAPI / SQLAlchemy 符号 |
| 数据层 | `app/db/` | 方言差异收敛 + Engine / 会话 / 事务 + ORM 模型 | 业务读写不得绕过 Repository 直接写 SQL |
| 内核层 | `app/core/` | 配置加载 + 请求级依赖装配 + 提交时机 | 不碰业务语义 |
| 组装根 | `app/main.py` | 唯一知道「有哪些层」的地方 | 不写业务 |
| 功能模块层 | `app/modules/<模块>/` | 「某业务场景」才有语义的东西 | **只依赖核心六层；模块之间两两不许横穿** |

### 1.2 依赖方向（只许自上而下，机器强制）

```
routers → services → repositories → db
                ↘ domain（纯函数，被 services 调用）
modules → 核心六层（core/db/domain/repositories/services/schemas）
modules ✗ modules（禁止横穿）
核心六层 ✗ modules（禁止反向依赖）
```

- 由 `backend/setup.cfg` 的 `core-no-modules` / `modules-no-cross` 两条 import-linter
  契约锁死，`cd backend && lint-imports` 校验（须 2 contracts kept）。
- 跨模块确需调用：显式登记 `ignore_imports` 并写明理由，**不得**把模块从列表里拿掉。

### 1.3 落层自查三问（写代码前必答）

1. 这段逻辑不需要 IO、给输入就能算输出？→ **`domain/`**
2. 它要读写数据库？→ → **只能经 `repository/`**
3. 它只是「把 HTTP 参数变成 service 调用」？→ **`router/` 薄层**，写完再读一遍，业务味重了就下沉

> 放错层的代码**不会立刻报错**，它只会让下一次扩展变贵。层内放错（业务写进 router、
> 算法写进 service）机器拦不住，只能靠这三问。

### 1.4 单一职责与文件体量

- **一个文件一个职责。** 例：`services/ledger.py` 曾是 2144 行、混装 8 类职责，已拆为
  `ledger.py`（账户/流水/标的）+ `ledger_maintenance.py`（整本账维护）+ `transactions.py`
  （流水写入口）。新代码沿此判据：**处理「整本账」与处理「一笔账」不进同一文件。**
- **拆分判据**：当一个文件出现两个互不共享状态的函数族，或出现第 10 个「公共名 re-export」
  时，就该拆。拆分后**调用方零改写**（在旧文件末尾 re-export 公共名）。
- **禁止**：把「校验 + 换算 + 落库 + 副作用 + 出参」之外的东西塞进 service；把金额算式
  写在 service 或 router 里（必须下沉到 `domain/`）。

---

## 二、扩展性：接口与抽象（SOLID 的落地写法）

### 2.1 何时必须抽接口 / 抽象类

出现下列任一信号，**必须**定义扩展点（Python `Protocol` 或 `abc.ABC`），而不是继续加 `if/elif`：

| 信号 | 正确做法 | 反例（禁止） |
| --- | --- | --- |
| 同一件事已有 ≥3 个分支，且会继续增长 | 定义 Protocol + 注册表，新增分支只加一个实现 | `if method == "wavg": ... elif method == "fifo": ...` 分支链蔓延 |
| 同一族业务需要「判定 / 执行 / 校验」的成套规则 | 定义策略接口（`resolve` / `apply` / `verify`），按类型注册 | 在一张 `dict` 里堆满 `lambda` 与魔法字符串 |
| 已有实现可能被替换（存储 / 抽取 / 通知） | 定义端口接口 + 默认实现，调用方只依赖接口 | 直接 `import` 具体实现的函数并在业务里写死 |
| 新增一种业务类型要「改中心文件」 | 让新增者**只实现接口 + 注册**（开闭原则） | 每加一种类型就要在 5 处手工同步 |

> **现成的正面样板**：`domain/cost_basis.py` 的 `METHODS` 注册表 —— 新增结转方法只需写一个
> 分支并登记，分录 / 接口 / 前端下拉**全都不用改**。新代码照这个形状写。

### 2.2 抽象的三个纪律

1. **接口小**（接口隔离）：一个扩展点只表达一件事；宁可两个小接口，不要一个万能接口。
2. **依赖倒置**：高层模块（service）依赖抽象（Protocol），低层实现（具体存储 / 算法）注入
   进来。**纯函数优先**：能用「注入回调 + 纯函数」解决的，不要用继承。
3. **反抽象警戒**：只有**一个**实现、且短期不会有第二个的，**不要**抽接口 —— 那是过度设计。
   判据是「是否已经在扩展」，不是「是否可能扩展」。

### 2.3 判据必须收口为唯一出口

> **「某件事怎么判定」在整仓只能有一处实现。**

历史教训（真实事故）：「哪些类型算可交易标的」曾在多处各写一份 `frozenset`，加一种类型要同步
好几处，漏一处**不报错**，只是新类型被当成现金（余额按金额算而不是数量×单价）。现已收口到
`services/balances.security_kinds()`。

规则：任何判定（是否证券 / 是否资金账户 / 是否损益科目 / 是否系统科目）都必须有**唯一出口**，
其余地方只调用，不得复制判据。

---

## 三、DRY 与单一真相源

### 3.1 单一真相源（SSOT）清单（部分）

| 事实 | 唯一真相源 | 禁止 |
| --- | --- | --- |
| 交易类型字面量 | `domain/tx_types.py` | 在别处再写一份 `"expense"` 常量集合 |
| 金额缩放（`_minor` ×100 / `_micro` ×1e6） | `domain/money.py` | 手工 `* 100` |
| 科目余额出口 | `services/balances.py` | 各处自己写三元判断 |
| 期间工具（解析 / 边界 / 上期） | `domain/closing.py` | 自己 `strftime` 拼期间串 |
| 资产类型目录 | `instrument_kinds` 表 | 代码里写死类型映射 |
| 重算影响范围 | `domain/recompute.py resolve_scope`（详见 `system-architecture.md`） | 前端或各 service 自行推算 |

### 3.2 「复制即缺陷」判据

- 同一算法出现第二份实现 ⇒ 视为缺陷，**必须**提取到 `domain/` 并让两处共同调用。
- 增量重算**不得**新增第二套重算路径：**全量是增量在 `fromPeriod=首期`、空快照下的特例**。
- 注释里出现「与某处保持一致」这类字样，是本该收口而没收口的**气味**，应改为共享实现。

---

## 四、API 契约防腐

### 4.1 契约定义纪律

- 所有入参模型集中在 `schemas/contracts.py`，并在 `schemas/__init__.py` 登记导出。
  **未登记 = 等于没写**（`check_doc_counts` 的契约完整性检查会报红）。
- 前端不做任何业务计算（金额 / 余额 / 统计聚合一律后端出）。契约字段名用 `camelCase`，
  与既有出参风格一致。
- 列表接口的裸查询参数**必须** `Query(alias="xxxYyy")` —— 写成 `snake_case` 会被 FastAPI
  静默忽略，返回全量且不报错。
- 错误语义：业务校验失败抛 `RepositoryError`（带 400 语义）与 `NotFound`；**不得**用
  返回 `{"ok": false}` 之类的软错误表达失败。

### 4.2 响应信封

- 会改变账务事实的写接口，出参统一追加重算报告信封 `recompute`（结构见
  `system-architecture.md` §9.1），**只增不改**，保证前端老代码不受影响。
- 新字段一律「先加后弃」：破坏性变更必须两轮发布，不得一次性改名或改语义。

### 4.3 契约变更流程

1. 改 `schemas/contracts.py` + `__init__.py`；
2. 同步 `schemas/README.md` 的模型清单；
3. 跑 `cd backend && python3 tests/check_doc_counts.py`（全绿）；
4. 跑 `cd backend && python3 tests/smoke_test.py`（补断言）；
5. 前端联调；6. 文档同步（本规范 §九）。

---

## 五、数据 Schema 防腐

### 5.1 建模硬规则

- 主键：`StrId("<前缀>_")`（如 `t_` / `j_` / `ck_`），与全库风格一致。
- 金额：整数**最小单位**（`*_minor`）；汇率 / 单价：`*_micro`（×1e6）；数量：`qty_minor`（×1e8）。
  **禁止浮点列**。
- 多租户隔离：所有业务表带 `user_id` / `ledger_id`，并在 Repository 类上声明作用域类型，
  由门面自动加隔离条件；**禁止**在查询里手拼 `where user_id = ...`。
- 派生数据与事实分开：**事实表**（`transactions` / `accounts` / `closings`）不得存放可从事实
  推出的金额快照；**派生缓存**（如新增的 `recompute_checkpoints`）必须可丢弃、可验证、只加速
  （见 `system-architecture.md` §11.3）。
- 新增表 / 列 → 同步 `db/models.py` → 挂 `repositories/repos.py` 门面 →
  `alembic revision --autogenerate` → 同步 `db/README.md` 表清单与 `check_doc_counts`。

### 5.2 迁移纪律

- **绝不改写既有 alembic 迁移**（那是历史快照，改写 = 伪造历史）。
- 新迁移必须可在旧库上升级、可回滚。
- 语义护栏对迁移目录整体豁免，但这不意味着迁移可以随便写。

---

## 六、事务与一致性

- **单请求单事务**：一次写操作的业务行与派生行必须在同一事务内提交；提交时机统一由
  `core/` 层中间件控制，**不得**新增第二套提交语义。
- **禁止半更新**：不允许出现「业务已提交、派生物只写一半」或「一部分月份已更新」，
  失败必须整体回滚。
- **幂等**：可重放的写操作必须幂等（重放前先清理目标区间的派生行）。
- 跨表批量写入若需控制内存，使用保存点分批，失败回滚到请求起点。

---

## 七、命名、结构与注释

- 命名：文件与函数用 `snake_case`；类用 `PascalCase`；常量用 `UPPER_SNAKE`。
- **禁止单字母变量名**（`i` / `j` 作为循环下标的极短作用域除外，且应尽量避免）。
  业务变量必须能自解释：`from_period` 而非 `fp`。
- 注释只写**为什么**（口径、约束、踩过的坑），不写「这行做了什么」。
- 每个 `domain/` 文件顶部用模块 docstring 写清：口径是什么、为什么这样、容易错在哪。
- 文件标记：由 AI 生成的文件保留 `# AI生成` 头标记（仓库既有约定）。

---

## 八、测试与验收

- 分层：`static`（秒级，只 import 被检模块）/ `inproc`（TestClient + 临时库）/
  `instance`（真起临时实例，**彼此不得并行**）。写测试前先判断属于哪层。
- 临时库一律走 `backend/tests/_harness.py`；**绝不碰** `data/ledger.db`。
- 文件命名决定能否入库：真测试必须叫 `*_test.py`（`test_*.py` 被 `.gitignore` 当临时文件）。
- **纯函数优先单测**：`domain/` 的逻辑必须能在不碰库、不起服务的情况下穷举验证
  （如增量重算的判定用例，覆盖 PRD 的每条日期关系与全量兜底）。
- **差分验收**：凡有「两种算法应等价」的承诺，必须写成机器比对（逐项 diff 为空），
  不得停留在人工抽查。本次增量重算的验收底线由差分测试承载。
- 新加的护栏要做**注入反向验证**：把正确值改回错误值 ⇒ 当场必须红 ⇒ 还原即绿。
  没有牙齿的护栏比没有护栏更危险（会给人「已被保护」的错觉）。

---

## 九、文档纪律

- 文档里写死的数字（接口数 / 断言数 / 模块数 / 行数 / 表数 / 仓储数 / 契约数）由
  `backend/tests/check_doc_counts.py` 与代码事实两端对撞。**改代码不改文档 = 红。**
- 同一批数字常有多处抄写点（本次实测：同一事实最多 20+ 处），护栏会指出哪几处红了，
  **逐一同步，不要只改报错的第一处**。
- 改接口面 / 键数 / 模块数 / 断言数之后必跑：
  `cd backend && python3 tests/check_doc_counts.py`（全绿）。
- 搬运 / 重命名文档时，同步 `check_doc_counts.py` 的 `CHECKS` / `FORBIDDEN` 路径与
  `docs/README.md` 索引。
- 新增架构 / 规范类文档，回读 `docs/README.md` 的「文档纪律」一节，按其分档登记。

---

## 十、提交与评审

- 提交信息带上**本次实测**的计数（不是抄上一次），例如：
  `增量重算：判定纯函数 + 段重放引擎; "pytest 216 passed、check_doc_counts 583/0、lint-imports 2 kept"`。
- 评审 checklist（任一不满足即打回）：
  1. 逻辑是否落在正确层（`domain` / `service` / `repository` / `router`）？
  2. 是否引入了第二份判据 / 第二条算法路径（违反 SSOT / DRY）？
  3. 扩展点是否允许「只实现接口 + 注册」而不改中心文件？
  4. API 契约是否登记、是否只增不改？
  5. 金额是否全程整数 / `Decimal`，是否有浮点参与？
  6. 失败是否整体回滚、是否幂等、是否留下半更新？
  7. 护栏与文档是否同步、是否做了注入反向验证？

---

## 十一、禁止清单（反模式 → 后果 → 判据）

| 反模式 | 后果（多为静默） | 判据 |
| --- | --- | --- |
| 把业务逻辑写进 `router/` | 复用不可能、测试必须起服务 | router 内出现 `if` 业务分支 / 换算 |
| 在 `service/` 里重写 `domain/` 已有的金额算式 | 两套口径漂移，余额悄悄对不上 | 同算式出现第二处 |
| 新增第二套重算路径 | 增量与全量分叉，账务静默错误 | 存在两条「清空 + 重建」实现 |
| 判定拿不准时取更小区间 | 少了几个月的修正，不报错 | 影响范围无原因码 / 无兜底 |
| 前端自算金额 / 余额 / 重算范围 | 双口径漂移 | 前端出现业务算式 |
| 在查询里手拼 `user_id` / `ledger_id` 条件 | 越权读 / 漏隔离 | Repository 内出现手拼隔离条件 |
| 派生表存业务金额快照 | 第二个真相源，改账后分叉 | 事实表出现可推导的金额列 |
| 改写既有 alembic 迁移 | 伪造历史，升级路径不可复现 | 旧迁移文件被修改 |
| 浮点参与金额运算 | 分位误差累积 | 金额链路出现 `float` |
| 静默吞异常 / 软错误码 | 失败被当成成功 | 失败路径不抛错、不告警 |

---

## 十二、月末结账专项法则（NIH-115）

> 本节只写「企业账本月末结账 / 反结账」新增的、容易被写错且一错就静默的工程法则。
> 通用分层、DRY、契约与事务纪律仍以第〇～十一节为准；本节与 `system-architecture.md` §13
> 配套阅读，冲突时以架构文档为准。

### 12.1 五个唯一出口（禁止第二份判据）

| 事实 | 唯一出口 | 禁止 |
| --- | --- | --- |
| 账本角色比较 / 能否结账 | `domain/ledger_roles.py::role_at_least / can_manage_closing` | 在 router、service、前端各写 `role in ("owner","admin")` |
| 当前用户在账本中的角色 | `LedgerMemberRepository.role_of(ledger_id, user_id)`（owner 短路） | 重新查 `LedgerMember` 再自己判 owner；系统管理员 `is_admin` 冒充账本角色 |
| 结账 / 反结账顺序判定 | `domain/closing.py::evaluate_close_order / evaluate_reopen_order` | 在 `close` / `reopen`、router、前端各写一套日期比较 |
| 结账预览金额与结转额 | `services/closing.py::_schedule` + `_snapshot` | 在 `close` 里另写一份「实际结账金额」算式；前端传金额或自行汇总 |
| 期间封存判定 | `services/closing.py::assert_period_open` | 新增写路径自己 `select(period_closings)` 后写 `if`；只在 router 层挡 |

**判据收口的原因：** 这些都是「多写一份不报错，只在边界条件下静默算错 / 越权」的判据。
与第 2.3 节「某件事怎么判定只能有一处实现」是同一条纪律。

### 12.2 分层落点（月末结账）

| 层 | 允许 | 禁止 |
| --- | --- | --- |
| `routers/` | 解析 `period` / `note` / `previewToken`，调 service，返回 | 判断顺序、判断角色、拼结账金额、捕获业务异常后继续 |
| `services/closing.py` | 账本类型 → 角色 → 锁 → 顺序 → 预览令牌 → 落库 → 重算 → 出参 | 自己写结转金额算式；直接 `select(PeriodClosing)`；在 router 里编排多步写 |
| `domain/closing.py` | 期间工具、`schedule`、顺序判定、令牌摘要等纯函数 | DB / HTTP / FastAPI / SQLAlchemy 符号；读当前时间（`today` 必须注入） |
| `repositories/` | 期间行读写、角色读取、账本锁的方言适配 | 手拼 `user_id` / `ledger_id` 隔离条件；把顺序规则写进 SQL |
| `frontend/` | 渲染后端金额、消费 `permissions` / `nextClosablePeriod` / `closeBlock` | 自己算顺序、算金额、按日期推断建议月份、靠中文 `detail` 判错误类型 |

**企业账本判定不能跨层 import 模块：** 核心 `services/` 不得 import
`modules.enterprise.services.vouchers.require_enterprise_ledger`。企业 / 团队账本判定必须由
核心服务读账本类型，或由纯 domain 判据完成；否则会反向依赖 `modules/`，直接违反 import-linter。

### 12.3 权限与可见性法则

- **权限是服务端事实，按钮只是表现。** 前端可以隐藏按钮，但每个结账 / 反结账请求都必须在
  service 层判角色；只在前端隐藏等于没有权限。
- **`users.is_admin` 不是账本角色。** 系统管理员只有在同时是本账本 `owner` / `admin` 时才可
  结账；不得用 `is_admin` 代替 `LedgerMember.role`。
- **看与写分开。** `read` / `write` 成员可以看列表与预览（只读），但不能结账 / 反结账；
  不要因为无写权限就把整个入口藏起来，除非产品明确要求。
- **账本类型校验先于业务校验。** `kind=personal` 直接 `404 closing_not_supported`，不得先算
  预览或读结账行再报错。
- **入口不是模块开关。** `closings` 不得写进 `config.yaml` 的 `modules`；不得在菜单、路由、
  设置里出现「可关停」语义。
- **可见性判据只有一处。** 菜单与「设置 · 外观」的菜单管理器都必须经
  `catalog.js::viewAllowedForLedgerKind`；不得在 `registry.js` 再写一份账本类型判断。

### 12.4 顺序与账期法则

- 结账顺序：**未结账、非未来、无更早未结账可见期间、无更晚已结账可见期间**，四条同时满足
  才允许。只挡「更早未结账」会让用户补结早月形成倒序；只挡「更晚已结账」会让用户跳月。
- 反结账顺序：目标已结账，且**不存在更晚已结账可见期间**；只允许撤销最后一个已结账期间。
- 顺序判定必须基于 `P_visible`（有流水月份 ∪ 已结账空月份，去掉未来月份），不得自己另算
  「全部自然月」或只按流水月份；`P_visible` 的定义在 `system-architecture.md` §13.5.1。
- 顺序判定必须**注入 `today`**，不得在 domain 里调用 `date.today()`；否则纯函数不可穷举测试。
- 未来期间以「期间起点晚于 `today` 所在自然月」为准；当前月允许结账（PRD 只禁未开始月份）。
- 建议期间与可执行期间分开：`suggestedPeriod` 是提示，`nextClosablePeriod` 才是主按钮目标；
  不得让前端把建议值直接当可结值。

### 12.5 预览 / 结账一致性法则

- **预览与结账共用同一条代码路径。** `close` 必须复用 `_schedule` / `_snapshot`；不允许出现
  第二份「结账时才用」的金额计算。
- **客户端零金额。** 结账入参只有 `period` / `note` / 可选 `previewToken`；出现任何金额字段
  即视为契约违规。
- **服务端重新算，不信任何前端数字。** 响应里的金额是服务端落库后重新算出的权威值。
- **预览令牌只防陈旧确认。** 令牌不参与金额；没传可兼容，新前端必须传；不一致返回
  `409 preview_stale`，不得静默按旧值结账。
- **空月份预览必须可用。** 空期间返回全 0 结账单并允许封存；不得因为 `item is None` 报错或
  让前端自行造零金额。

### 12.6 封存保护法则（AC-4）

- **唯一守卫：** 所有会新增 / 修改 / 删除 / 恢复流水的 service 入口，必须在落库前调用
  `closing_service.assert_period_open(repos, *dates)`。
- **修改类要传两个日期：** 原日期与新日期；只查新日期会让「把流水挪进已结账月份」漏网。
- **批量先整体预检：** 批量删除 / 恢复 / 导入必须先对所有日期调一次守卫，命中即整批拒绝；
  不允许「删一半」「导入一半」。
- **批量导入必须在 service 层：** 不得在 router 里循环写库并吞单行异常；先解析整批、
  预检封存、再统一写。
- **整本账替换不是旁路：** `state/import`、`import_json`、`reset-demo`、`clear` 以及
  backup import 在存在已结账期间时必须拒绝，提示先按逆序反结账；不得用「整体覆盖」绕过。
- **新增写路径不得自造判据：** 不允许自己查 `period_closings` 再写一份 `if closed`；
  必须调用唯一守卫。守卫在 service 层，不在 router 层。
- **提示文案硬要求：** 同时包含「该期间已结账」与「请先反结账」，并指向「月末结账」
  （`#/closings`）；不得再指向旧设置页。
- **MCP / AI / 调度器：** 只允许调用 service 端口，禁止直接 `repos.transactions.create/update`；
  调用方自动继承守卫。

### 12.7 事务、并发与失败安全

- 结账 / 反结账必须**单请求单事务**：结账行、重算派生行、反结账删除行一起提交或一起回滚。
- 结账 / 反结账必须取**账本级写锁**（PostgreSQL `SELECT … FOR UPDATE`；SQLite 数据库写锁），
  并在锁内读取已结账集合后做顺序判定；否则两个并发请求可能都通过顺序检查。
- 复合主键 `(period, user_id, ledger_id)` 是最后一道唯一性防线；捕获唯一约束冲突后归一为
  `409 period_already_closed`，**不得**让它变成 500。
- 禁止「先返回成功、后台异步重算」；禁止吞掉重算异常；禁止只删结转凭证不重算后续期间。
- 重算必须走 `journaling.rebuild_journal(repos, scope)`（唯一入口
  `services.recompute.recompute`）；`scope` 由 `scope_from_periods` 生成，不得手拼区间。

### 12.8 前端法则

- 所有金额、净利润、结转额、净资产**直接渲染后端字段**；前端不得相加、相减、汇总或推断盈亏。
- 菜单可见性、路由守卫、按钮显隐分别消费：`viewAllowedForLedgerKind`、账本 `kind`、
  `permissions.canClose/canReopen`；不得自行造判据。
- 错误按后端 `code` 分支，禁止匹配中文 `detail`；`preview_stale` 必须重新拉预览。
- 反结账二次确认必须说明「撤销该月结转凭证 + 重算该月及以后」；结账确认必须展示后端预览金额。
- 不把结账状态 / 选中月份写进 URL 以外的重复状态；如写 URL，encode / decode 必须同一对象。
- 移动端不得加入口（PRD 范围外）；不得在 `frontend-mobile/` 复制桌面实现。

### 12.9 测试与验收法则（本专项）

- **纯函数优先：** `evaluate_close_order` / `evaluate_reopen_order` / 令牌摘要必须不碰库、
  秒级穷举；用例覆盖「仅更早未结账」「仅更晚已结账」「双向乱序」「未来月」「当前月」「空月份」。
- **一致性差分：** 同一份数据下，`preview` 与 `close` 返回的结账金额、结转额、净资产逐项相等；
  用机器断言，不做人工抽查。
- **封存旁路矩阵：** 对每个写入口（单笔 / 批量 / 恢复 / 凭证 / 分期 / 折旧 / 定期 / 收入分摊 /
  导入 / 整本账导入 / 重置 / 清空）至少一条「命中已结账月份必须拒绝」用例。
- **失败注入：** 在重算阶段注入异常，断言结账行与派生行同时回滚；反结账同理。
- **并发用例：** 同一期间并发结账只成功一次；相邻期间并发结账不会出现后月先结。
- **审计断言：** 成功结账 / 反结账后日志含 user、time、period、note；不得只断言「有日志」。
- **反向验证：** 新加的每条护栏都要把正确值改错 ⇒ 测试必须红 ⇒ 还原即绿。

### 12.10 本专项反模式清单

| 反模式 | 后果（多为静默） | 判据 |
| --- | --- | --- |
| 前端自己算顺序 / 预览金额 | 双口径漂移，用户确认的数与落库数不一致 | 前端出现期间比较或金额加减 |
| 只在前端隐藏结账按钮 | 直接调 API 即可越权 | service 层没有角色校验 |
| 用 `users.is_admin` 判结账权限 | 系统管理员越权操作他人账本 | 角色判据不是 `LedgerMember.role` |
| 在 `close` 里另写金额算式 | 预览一个数、结账另一个数 | 存在第二份结转金额计算 |
| 顺序只挡更早未结账 / 只挡更晚已结账 | 跳月或补结倒序 | 判定函数缺任一方向 |
| 新增写路径自己查 `period_closings` | 漏掉两级日期、批量等分支，封存被绕过 | 存在 `if period in closed` 的第二处实现 |
| 批量导入逐行吞异常 | 「导入一半」且返回成功 | router 内循环 + `except` 继续 |
| 整本账导入 / 清空不检查已结账期间 | 整体覆盖绕过封存 | 存在已结账期间仍允许 import / reset / clear |
| 先返回成功、后异步重算 | 失败后留下半结账 | 存在异步任务或提交后重算 |
| 反结账只删结转凭证不重算后续 | 后续月份余额 / 报表残留旧值 | 未调用 `rebuild_journal(scope)` |
| `period_closings` 存结转金额 | 第二个真相源，改账后分叉 | 表里出现可推导金额列 |
| 审计靠中文 detail 匹配 | 文案一改，日志筛选静默失灵 | 代码里匹配 `detail` 文本 |


---

## 十三、系统架构只读查看页专项法则（NIH-225）

> 本节只写「设置 → 系统信息 → 系统架构」本次新增的、容易写错且一错就越权 / 泄密 / 双源头的
> 工程法则。通用分层、DRY、契约与事务纪律仍以第〇～十二节为准；本节与
> `system-architecture.md` §14 配套阅读，冲突时以架构文档为准。

### 13.1 适用边界与三条底线

**适用：** `backend/app/routers/meta.py` 的两个只读端点、`services/architecture_docs.py` /
`services/architecture_render.py`、桌面 `frontend/js/views/architecture.js` 及注册点、
移动 `frontend-mobile/src/views/ArchitectureView.vue` 及路由、`deploy/Dockerfile` 与
`.dockerignore` 的相关改动。

**不适用：** 架构内容本身的改写（`docs/架构/` 是文档 owner 的真相源）、账务内核、可关停模块清单。

三条底线：

1. **文档内容只有一个真相源**：`docs/架构/` 当前文件。页面、API、测试不得保存第二份正文。
2. **只读且不可越权**：只新增 `GET`；只读清单内五份文件；不接受路径参数；不得匿名读取。
3. **安全渲染**：Markdown 服务端消毒；架构图沙箱隔离；禁止把未消毒 HTML 交给主页面。

### 13.2 分层与扩展点（SOLID / DRY 落点）

| 层 | 唯一职责 | 必须 | 禁止 |
| --- | --- | --- | --- |
| `routers/meta.py` | HTTP 边界 | 参数校验、`Depends(get_current_user)`、`Cache-Control`、调 service | 拼路径、读文件、解析 Markdown、`if` 文件状态分支 |
| `schemas/contracts.py` | 出参契约 | `CamelModel`、`kind` / `status` 闭集、字段注释 | 暴露 `Path`、异常对象、绝对目录 |
| `services/architecture_docs.py` | 清单 + 读取 + 状态 | 唯一清单、根目录注入、路径 / 大小 / UTF-8 校验、逐份状态 | 发 HTTP、返回 `FileResponse`、依赖 `Request` |
| `services/architecture_render.py` | 渲染 + 消毒 | 注册表 `DocumentRenderer` 协议；`markdown` / `html` 两个实现 | 在 router / 前端写第二套 `if kind` |
| desktop view | 展示 | 消费 API、目录跳转、安全 iframe、返回设置 | 直接 `fetch('/docs/...')`、前端解析 Markdown、复制正文 |
| mobile view | 展示 | 同 API 契约、可读布局、横向滚动 | 复制桌面实现、导入桌面 CSS、白屏 |

**扩展点必须用抽象而不是散落分支：**

- `DocumentRenderer` 是**协议 / 抽象类**，方法固定 `render(source: str, doc_id: str) -> RenderedDocument`
  （含 `html` / `outline`）；新增格式 = 新增实现并注册，**不允许**在 `meta.py` 或前端加
  `if doc.kind == "pdf"` 之类分支。
- 清单 `ARCHITECTURE_DOCUMENTS` 是 tuple / 不可变序列，顺序即页面顺序；`docId → 条目` 的查表在
  service 内只建一次，**不允许**每个请求重新写一遍映射。
- 前端标签从 `documents[]` 渲染，**禁止**在前端维护文件名 / 标题数组；否则加一份文档要改三处，
  正是本仓反复出现的「多落点静默漂移」。

**文件职责：** 不允许把清单、读取、消毒、API 都塞进 `meta.py`；也不允许为五份文档各建一个
service / view 文件。一个扩展点、一个实现注册表、一套页面。

### 13.3 同源读取与路径安全

- **只接受 id，不接受路径。** 路由参数 `docId` 必须是清单内 id；未知 id 直接 `404`，绝不能
  把它拼进 `root / doc_id` 再尝试读。
- **根目录是受控事实。** `settings.architecture_docs_dir` 只由 `PROJECT_DIR` 派生；service 接收
  `root: Path` 仅为测试注入，不得来自请求体 / 查询参数 / 请求头。
- **每次请求现读。** 禁止模块级缓存文件正文、禁止进程级 `lru_cache` 缓存内容、禁止前端
  localStorage / IndexedDB 持久化正文。AC-4 要求「改 docs 后刷新即新」。
- **路径收敛。** 拼接后 `resolve()`，断言仍在 `root.resolve()` 下；符号链接逃逸、目录、设备文件、
  非普通文件一律 `unavailable`。
- **大小与编码。** 单文件先 `stat()` 看大小再读；超限 `too_large`；只接受 UTF-8，解码失败
  `unavailable`。不得先读入内存再判断上限。
- **错误不回显内部信息。** 响应 / 日志里不得出现源文件绝对路径、异常堆栈、真实配置值；
  `message` 是面向用户的中文短句。日志只记录 `docId` + `status`（可选耗时），不记录正文。
- **失败按份隔离。** 某份缺失 / 超限 / 渲染失败不能抛到整页；清单接口仍 `200` 并逐项表达状态。
  只有「未知 id」是客户端错误 `404`。

### 13.4 渲染与 XSS 防线

- **服务端渲染是唯一出口。** 前端不得使用 `renderMarkdown` / 第三方 Markdown 解析器直接处理
  源文件；只消费服务端 `html`。桌面 / 移动必须得到同一份消毒结果，避免两套解析器漂移。
- **链接按目标改写。** 页内 `#anchor` 保留；`http(s)` 外链保留并 `rel="noopener noreferrer"`；
  相对路径（源码 / 其他文档 / 图片）一律降级为不可点文本或 alt 说明，**不得**为了可点开而
  新增 `/docs` 目录托管、任意文件代理或前端路径重写。
- **先消毒、后输出。** 推荐 `markdown-it-py`（解析） + `nh3`（HTML 消毒）；禁止 `markdown` +
  自行正则清洗。消毒配置必须显式白名单，不得依赖库默认值后「以后再补」。
- **Markdown 白名单：** 允许结构标签与 `h1-h6` / `p` / `br` / `hr` / `strong` / `em` / `del` /
  `code` / `pre` / `blockquote` / `table` 系列 / `ul` / `ol` / `li` / `a` / `img`（仅 http(s)
  或站内相对路径，图片可选）；**禁止** `script` / `style` / `iframe` / `object` / `embed` /
  `form` / `input` / `button` / `svg` / `math` / 所有 `on*` 事件属性 / `javascript:` / `data:`。
- **架构图白名单：** 允许其自带 `style` / `class` / 页内 `#anchor`；删除脚本、外链资源、表单、
  顶层导航；CSS 中禁止 `@import`、非 `data:` 的 `url(...)`、`expression(...)`（消毒层先删，
  CSP 只是第二道防线）；在 `<head>` 注入 CSP meta（`default-src 'none'; style-src 'unsafe-inline'; img-src data:
  …; script-src 'none'`）。图 HTML 只在 `sandbox=""` 的 iframe 中渲染，不开 `allow-scripts` /
  `allow-same-origin`。
- **不得用正则修复正文。** 发现源文档含真实凭据时，阻断交付并要求文档 owner 改源文件；
  渲染层「打码」会造成页面与 docs 不同源，违反 AC-4。
- **恶意样例必须进测试：** 至少覆盖 `<script>`、`<img onerror>`、`javascript:` 链接、
  `<iframe>`、`style` / `srcdoc` 注入、HTML 实体绕过；断言输出中不出现可执行属性 / 协议。

### 13.5 API 契约纪律（技术防腐）

- 端点固定为 `GET /api/meta/architecture` 与 `GET /api/meta/architecture/{docId}`；**不得**新增
  `POST` / `PATCH` / `PUT` / `DELETE`，也不得为图单独开一个需要 iframe 携带令牌的 URL。
- 两个端点都必须显式 `Depends(get_current_user)`。不得只靠 `get_repos` 的软隔离通过测试。
  ⚠️ `backend/tests/auth_guard_test.py` 当前把整个 `/api/meta` 前缀列为免检，**不会**自动拦住
  新端点漏鉴权；专用测试必须直接断言匿名 `401`，并做「去掉依赖 ⇒ 红」的反向验证。
- 出参字段 camelCase、`schemaVersion` / `documents` / `status` / `kind` / `html` / `outline` /
  `message` 的语义固定；新增字段可加，旧字段语义不得静默改写。`documents` 固定 5 项、顺序固定。
- `status` 是闭集：`available` / `missing` / `unavailable` / `too_large`。前端按闭集分支，
  **禁止**匹配中文 `message`。
- 错误码用稳定英文 `detail`（如 `architecture_doc_not_found`），不得把内部异常类名、路径、
  堆栈回给前端。
- 缓存头由 router 显式设置 `Cache-Control: no-store`；不要指望全局中间件或浏览器默认行为。
- 不得把「缺失」表现成 `500`；不得把「未知 id」表现成 `200 + available:false` 掩盖请求错误。

### 13.6 入口、路由与权限法则

- **入口可见性 = 登录态**，不是管理员。PRD 决策 1 已拍板所有能打开设置页的用户可见；桌面不得
  加 `adminOnly`，移动不得加 `isAdmin`。
- **入口必须真链接**（桌面 `<a href="#/architecture">`），与「版本历史」并排；不得做成纯 JS 按钮，
  否则中键 / 复制链接失效（AC-2）。
- 架构页是**隐藏二级视图**（`VIEWS` 里 `hidden: true`），不是可关停模块、不是侧栏一级菜单；
  不得设置 `module` 闸，也不得为了让菜单高亮而把它塞进设置标签。
- 返回落 `#/settings/storage`；移动端回 `settings` 路由。不得回首页 / 总览。
- 页面不提供下载、编辑、上传、删除入口；不得调用任何写接口。
- 移动端必须覆盖，不得隐藏入口或只显示「请用桌面端」；iframe 允许横向滚动，不能固定宽度破版。

### 13.7 部署与缓存法则

- 镜像必须**按清单精确打包**五份 `docs/架构/` 文件；不得把整个 `docs/` 打进镜像，也不得只靠
  本地 `PROJECT_DIR` 命中。当前 `.dockerignore` 整目录排除 `docs/`，必须加精确例外。
- 部署测试必须从**构建后的镜像 / 临时实例**请求清单接口，断言五份 `available`；只在宿主机跑单测
  不算通过。
- `Cache-Control: no-store` 覆盖清单 / 正文；不得在 SW 里加 `/api/meta/architecture` 的缓存。
- 不得把架构图改成独立公开静态目录来绕开鉴权；iframe 使用 `srcdoc`，不产生额外可枚举 URL。

### 13.8 测试与验收法则

| 测试类型 | 必测内容 | 判定 |
| --- | --- | --- |
| 单元（service） | 清单固定 5 项 / 顺序；未知 id；路径穿越；符号链接逃逸；非普通文件；超限；非 UTF-8；缺失状态 | 每个分支一条用例；不得只测 happy path |
| 单元（render） | 恶意 HTML / Markdown；白名单标签；CSP 注入；outline 锚点唯一；`javascript:` / `on*` 清除 | 断言输出不含危险片段；恶意样例不得通过 |
| API | 匿名 401 / 普通用户 200 / 管理员 200 / 禁用 401；仅 GET；`no-store`；逐份缺失仍 200；未知 id 404 | 起临时实例或 TestClient；禁止只做静态 grep |
| 同源 | 临时 docs 改内容 → 再请求 → 新内容出现；刷新页面出现新字符串 | 必须能反向验证：不改文件则旧内容，改后必须变 |
| 桌面 e2e | 入口位置 / 真链接 / 返回设置 / 标题 / 五标签 / 图渲染 / 无写请求 / 暗色可读 | 至少一个浏览器真跑；静态断言不能替代点击与渲染 |
| 移动 e2e | 390×844 打开 / 入口 / 五标签 / 图横向滚动 / 无 JS 异常 / 返回设置 | 复用现有 CDP 测试；不得只测 API |
| 部署 | 构建镜像后请求清单，五份 available；`.dockerignore` 未误排除 | 构建验证命令写进任务验收点 |

- **AC 映射：** 每个任务必须标明覆盖 AC-1…AC-9 中哪几条；测试名称或注释写明 AC 编号，便于评审
  逐条核对。
- **反向验证：** 新加的路径 / XSS / 鉴权护栏必须做一次「改错 ⇒ 测试红 ⇒ 还原 ⇒ 绿」，不得只写
  正向断言。
- 不在本专项引入数据库迁移、账务测试或模块开关测试；这些不是本页面的职责。

### 13.9 本专项反模式清单

| 反模式 | 后果（多为静默） | 判据 |
| --- | --- | --- |
| 直接 `StaticFiles` 托管 `/docs` | 任意文档可枚举、HTML 同源执行 | 存在 `mount("/docs"` 或等价目录托管 |
| 请求携带 `path` / `file` 参数 | 路径穿越 / 任意文件读取 | 路由签名出现路径参数或 `Path` 入参 |
| 模块级缓存正文 | 文档更新后仍返回旧内容，违反 AC-4 | 存在全局 `CACHE` / `lru_cache` 存正文 |
| 前端 `localStorage` 存正文 | 刷新不新、跨用户泄漏 | 前端出现 `localStorage.*architecture` |
| 前端自己解析 Markdown | 桌面 / 移动渲染漂移 + XSS 面扩大 | 前端 import Markdown 解析器处理 docs |
| 架构图未消毒 / 开 `allow-scripts` | XSS / 越权 / 破坏路由 | iframe 无 `sandbox=""` 或含 `allow-scripts` |
| 缺失文件时静默空白 | 用户以为文档就是空的 | `status` 没进页面 / 没提示 |
| 缺失当 500 | 整页打不开，违反 AC-5 | 文件不存在分支抛未捕获异常 |
| 把架构页做成可关停模块 | 模块四道闸与契约清单连锁改动 | `MODULES` / `catalog.js` 出现 `architecture` 模块项 |
| 入口加管理员限制 | 违反 PRD 决策 1 | 出现 `adminOnly` / `isAdmin` 判断 |
| 只在本地测试、镜像不带 docs | 生产全缺失 | `.dockerignore` 仍排除且 Dockerfile 未 COPY |
| 只做静态 grep 当验收 | 渲染 / 路由 / iframe 实际坏掉也不知道 | 无浏览器 e2e、无镜像验证 |

## 十四、变更记录
| 日期 | 版本 | 变更 |
| --- | --- | --- |
| 2026-11-06 | v1.0 | 首版：分层法则、扩展点与抽象纪律、DRY / SSOT、API 与 Schema 防腐、事务与一致性、测试与文档纪律、禁止清单 |
| 2026-11-07 | v1.1 | 新增 §十二：月末结账专项法则 —— 五个唯一出口、分层、权限与可见性、顺序、预览 / 结账一致性、封存保护、事务并发、前端、测试与反模式 |
| 2026-11-07 | v1.2 | 新增 §十三：系统架构只读查看页专项法则 —— 分层与扩展点、同源读取与路径安全、渲染 / XSS 防线、API 契约、入口路由权限、部署缓存、测试与反模式 |
