# 后端架构

> **本文只讲"大架构"和"该去哪看"，不重复各层的实现细节。**
> 每一层的完整说明（文件清单、对外接口、约束、改动指引）都在该层目录下的 `README.md` 里，
> 本文通过下面的**分层指引表**直接引用，查证时点进去即可。

---

## 一、后端全景

```
个人记账工作台/
├── frontend/          纯渲染层：无业务计算，只消费 /api/state 等接口的结果
├── backend/           后端工程（本文主角）
└── docs/              文档中心（本文件所在处）
```

后端是**单体 FastAPI 应用 + 分层架构**：所有业务逻辑在服务端，前端不做任何金额计算、
余额推导或统计聚合。同一套后端代码支持 SQLite 与 PostgreSQL，切换只改配置。

---

## 二、分层模型

八个单元，七个是功能层（各自一个目录 + 一个 README），外加一个组装根。

| # | 层 | 目录 | 一句话职责 | 详细文档 |
| --- | --- | --- | --- | --- |
| — | 组装根 | `app/main.py` | 唯一知道"有哪些层"的地方：中间件、错误处理、路由装配、静态托管 | [app/README.md](../backend/app/README.md) |
| ① | 内核层 | `app/core/` | 配置加载（`Settings`）+ 请求级依赖装配（`get_repos`） | [core/README.md](../backend/app/core/README.md) |
| ② | 数据层 | `app/db/` | 方言差异收敛 + Engine/会话/事务 + ORM 模型 | [db/README.md](../backend/app/db/README.md) |
| ③ | 仓储层 | `app/repositories/` | 全项目唯一的数据库读写入口，一套接口屏蔽两种库 | [repositories/README.md](../backend/app/repositories/README.md) |
| ④ | 领域层 | `app/domain/` | **纯函数**业务算法：金额、余额、周期、分期、统计（无 IO，可单测） | [domain/README.md](../backend/app/domain/README.md) |
| ⑤ | 服务层 | `app/services/` | 业务编排：校验 → 换算 → 落库 → 副作用 → 整形出参 | [services/README.md](../backend/app/services/README.md) |
| ⑥ | 契约层 | `app/schemas/` | 请求体（入参）校验模型 | [schemas/README.md](../backend/app/schemas/README.md) |
| ⑦ | 接口层 | `app/routers/` | HTTP 边界：45 条路径 / 67 个操作，薄到一眼看完 | [routers/README.md](../backend/app/routers/README.md) |
| — | 测试 | `tests/` | 接口冒烟测试（237 项断言） | [tests/README.md](../backend/tests/README.md) |
| — | 工程根 | `backend/` | 启动脚本、配置、依赖 | [backend/README.md](../backend/README.md) |

---

## 三、依赖方向：严格单向，无环

```mermaid
flowchart TD
    FE["前端 frontend/<br/>纯渲染"] -->|"HTTP /api/**"| RT

    subgraph APP["app/ 应用包"]
        RT["⑦ 接口层 routers/"]
        SV["⑤ 服务层 services/"]
        DM["④ 领域层 domain/"]
        RP["③ 仓储层 repositories/"]
        DB["② 数据层 db/"]
        SC["⑥ 契约层 schemas/"]
        CO["① 内核层 core/"]

        RT --> SV
        RT --> RP
        RT --> SC
        SV --> RP
        SV --> DM
        RP --> DB
        DB --> CO
    end

    DB --> DS[("SQLite / PostgreSQL")]
```

文字版依赖树（`←` 读作"被依赖"）：

```
core     ← db, routers, main            【无内部依赖】
schemas  ← routers, main                【无内部依赖】
domain   ← services, routers(少量)      【无内部依赖，只有同层互引】
db       ← repositories, routers(少量), main
repositories ← services, routers
services ← routers, main
routers  ← main
```

### 三条不变式

| 不变式 | 为什么 |
| --- | --- |
| 依赖只能**自上而下**（接口 → 服务 → 仓储 → 数据），反向引用一律禁止 | 保证换数据库、换传输方式时改动范围可控 |
| `domain/` **不得** import `db/` 或 `repositories/` | 它必须保持零 IO，才能被单独拿去做单元测试 |
| `repositories/` **不得** import `services/` | 一旦反向，仓储层就会开始夹带业务规则 |

`main.py` 是唯一例外：它处于最顶端，需要感知全部层才能完成装配。

---

## 四、一次请求怎么走

### 写操作（以"新增流水"为例）

```
POST /api/transactions
  │
  ├─ routers/transactions.py   声明路由，TransactionIn 校验入参，Depends(get_repos) 拿仓储
  │                            ⚠️ 不 try/except：异常由 main.py 统一翻译
  ├─ services/ledger.py        _prepare_transaction() 校验业务规则 + 金额转最小单位整数
  │                            repos.transactions.create() 落库
  ├─ repositories/repos.py     统一 CRUD（不写 SQL）
  ├─ db/engine.py              请求级会话；出栈时 commit，异常时 rollback
  ├─ db/dialects.py            方言执行（upsert / 分片等跨库差异在这里被吃掉）
  └─ services/serializers.py   ORM 对象 → 精确控制形状的 camelCase 字典
```

### 读操作（以"首屏快照"为例）

```
GET /api/state
  ├─ routers/state.py          → services/state.py::build_state()
  ├─ services/state.py         组织：调仓储取数 → 调 domain 计算 → serializers 整形
  ├─ domain/balances.py        余额与净资产（后端唯一权威实现）
  └─ domain/analytics.py       统计聚合（原先前端算，现已全量下沉）
```

**关键点**：`/api/state` 是前端唯一的"数据真相"来源——首屏拉一次，每次变更后再拉一次。

---

## 五、贯穿全栈的七条强约束

改任何代码前请先确认没有违反这几条：

| # | 约束 | 原因 |
| --- | --- | --- |
| 1 | **金额一律存最小单位整数**（`_minor`，×100）；汇率存 `_micro`（×1e6） | SQLite 没有原生 DECIMAL，浮点会引入误差；整数在两种库上都精确 |
| 2 | **主键一律 `new_id(prefix)` 字符串**，不用数据库自增序列 | 两种库行为一致，导入导出能保留原始 ID |
| 3 | **多值关系用关联表**，不存 JSON 数组 | 保证两种库下都能高效筛选 |
| 4 | **业务逻辑只在后端**：余额、账单周期、分期计划、统计聚合 | 前端只做渲染 + 表单必填校验 + 展示格式化 |
| 5 | **接口字段一律 camelCase**，前端不做字段映射 | 与迁移前 `app.js` 的数据结构保持一致 |
| 6 | **汇率只有一个真相源：`fx_service` 的 `fx_rates` 日表中间价** | 净资产、复式分录、汇兑损益、统计、前端都必须走 `mid_rate_micro`/`rate_map`/`rate_for`。任何一处退回 `Currency.rate`，就会「净资产算一个数、汇兑损益算另一个数」，且**静默不报错** |
| 7 | **删除一律软删除**：置 `deleted_at` 时间戳进回收站，**不 `DELETE` 行**；唯一例外是回收站的「彻底删除」（`batch-purge`） | 过滤靠 `BaseRepository.scope()` 钩子（`TransactionRepository` 默认只返回 `deleted_at IS NULL`），新增读取路径自动生效；但**在 `repositories` 里手写 SQL 时钩子不生效，必须自己补 `deleted_at IS NULL`**。漏了不报错，只是已删除的流水重新参与余额与统计 |

### 复式记账与汇兑损益（一个易踩的横切点）

- `journal_entries` / `journal_lines` 两张表由 `domain/double_entry.build_journal()`（纯函数）
  生成，`services/journaling.rebuild_journal()` 全量清空重建，挂在 ledger 层**所有写操作**之后。
- **期初余额也要入账**：`build_journal` 会为每个期初余额非 0 的真实账户生成一张
  `source_type="initial"` 的「期初建账」凭证，对方科目是 `gl_equity`。
  没有这一步，`gl_equity` 永远没有分录行，试算平衡就只是「每张凭证自平」的空壳，
  而「由分录反推的账户余额」会缺掉期初部分。
- 汇兑损益走 `gl_fx` 系统科目，**点差口径**：两条腿同取交易日中间价，差额即「实际成交 vs 当日中间价」，
  与净资产同源，满足 `Δ净资产 = 收入 − 支出 + 汇兑损益`。改交易类型时务必同步
  `domain/balances.compute_balances_minor`（见下）并确认该恒等式仍成立。
- **系统科目是分录对手方，不是用户账户**：收入汇总 / 费用汇总 / 汇兑损益 / 期初权益
  在任何交易里都不是账户方，所以**交易法算出来恒为 0** —— 它们只有「分录法」这一条口径。
  由此派生出两条硬约束：

  1. `state._balances()` / `routers.accounts._with_balances()` 必须
     `balances.update(journal.system_balances_minor(repos))` 把系统科目补上；
  2. `compute_net_worth` 与统计聚合**必须跳过系统科目**，否则重复计算。

- **分录只写不读是历史陷阱**：`compute_balances_minor` 直接按 `transactions` 加减，
  若没人去读 `journal_lines`，`gl_fx` 余额就恒为 0，汇兑损益永远不会进统计。
  读取方现在有两个：`services/fx_pnl.py`（只取 `gl_fx`，算汇兑损益）与
  `services/journal.py`（读全账：试算平衡 + 系统科目余额 + 凭证明细）。
- **两条余额口径必然的差异**：分录的本位币金额按**交易日**汇率冻结，净资产按**当前**中间价重估。
  本位币账户分毫不差（smoke §7e 有逐户断言），外币账户的差额就是**未实现**汇兑重估 ——
  只影响净资产，不进收支。看到两边不等时先想这条，不要急着改代码。

> ⚠️ 加/改交易类型时，除了 `double_entry`，还必须同步 `domain/balances.py::compute_balances_minor`。
> `exchange` 是唯一两条腿币种不同的类型：转出账户按 `amount_minor` 减，转入账户必须按
> `to_amount_minor` 加。漏改的表现是「记账成功但余额不动」，且不报错。

---

## 六、多数据库是怎么做到的

切换数据库**只改 `backend/config.yaml` 的 `database.driver`**（`sqlite` | `postgresql`），
或用环境变量 `LEDGER_DB_DRIVER` / `LEDGER_DB_URL` 覆盖。业务层代码一行都不用动。

实现方式是把「与具体数据库相关的差异」全部收敛到 `app/db/dialects.py` 的 Backend 实现里，
只处理**四类差异**：引擎参数、连接期设置（PRAGMA / search_path）、upsert 构造、批量分片大小。

新增一款数据库（如 MySQL）= 继承 `DatabaseBackend` + 注册进 `BACKENDS`，
**不需要碰 repositories / services / routers / domain**。

详见 [db/README.md](../backend/app/db/README.md)。

---

## 七、前端如何对接

| 部署方式 | 做法 |
| --- | --- |
| 同源（默认） | `config.yaml` 里 `server.serve_static: true`，后端顺带托管 `frontend/`，单进程部署 |
| 分离 | `cors_origins` 填实际前端地址，前端设 `window.LEDGER_API_BASE` 指向后端 |

前端的接口出口**只有一个文件**：`frontend/js/api.js`（`API` 对象），页面代码不直接 `fetch`。
其中 `GET /api/state`（数据真相，含权威汇率表 `rates`）与 `GET /api/meta`（枚举与预设）是首屏引导，
其余接口按视图懒加载：`/api/dashboard`、`/api/stats`、`/api/net-worth`、`/api/fx-pnl`、
`/api/journal/trial-balance`、`/api/journal/entries`、`/api/transactions` 等。
完整接口清单见 [routers/README.md](../backend/app/routers/README.md)。

---

## 八、新增功能该动哪几处

### 场景 A：新增一个"写"接口

1. `app/schemas/contracts.py` — 加入参模型，**并登记到 `app/schemas/__init__.py` 的导出清单**
2. `app/services/ledger.py` — 加业务函数（校验 + 换算 + 落库 + 副作用）
3. `app/services/serializers.py` — 如需新出参结构，加 `xxx_out()`
4. `app/routers/xxx.py` — 加路由（找已有模块，不要新建文件）
5. 若新建了 router 文件 → **必须去 `app/main.py` 的 `include_router` 登记**
6. `tests/smoke_test.py` — 补断言

### 场景 B：新增一张表 / 一个字段

`app/db/models.py`（模型，金额字段记得 `_minor`、主键记得 `StrId`）
→ `app/repositories/repos.py`（加 Repository 并挂到 `Repositories` 门面）
→ 后续按场景 A 走。

> **给已有表加字段**必须同时登记到 `app/db/engine.py` 的 `LIGHT_COLUMNS`（索引则登记 `LIGHT_INDEXES`）：
> `create_all()` 只建缺失的表、**不会给老表补列**，靠启动时 `sync_schema()` 幂等执行
> `ALTER TABLE ADD COLUMN` / `CREATE INDEX` 补上。漏登记的后果是老库直接报 `no such column`。
> **不要再靠删 `data/*.db` 重建来加字段** —— 那会连真实账目一起清掉。
> 加一张新表不受影响（`create_all()` 会建）；删列 / 改类型 `sync_schema()` 不管，仍需手工迁移。

### 场景 C：新增一个统计维度

`app/domain/analytics.py`（纯函数算）→ `app/services/state.py`（组织成接口返回）
→ `app/routers/settings_stats.py`（暴露）。
注意：`domain/` 里不能出现任何数据库调用。

### 场景 D：新增 / 修改交易类型，或调整会计口径

四处必须一起动，漏一处就「静默算错」：

1. `app/db/models.py` 枚举 / 校验（`schemas/contracts.py` 的入参校验）
2. `app/domain/balances.py::compute_balances_minor` —— **余额加减规则**（`exchange` 走双币种特例）
3. `app/domain/double_entry.py::build_journal` —— **分录生成**
4. `app/domain/analytics.py` —— **统计口径**（是否并入收入/支出）

改完跑 `tests/smoke_test.py`（含恒等式断言），并确认 `Δ净资产 = 收入 − 支出 + 汇兑损益` 仍成立。

---

## 九、文档索引

| 想了解 | 去看 |
| --- | --- |
| 后端怎么启动、怎么配、怎么测 | [backend/README.md](../backend/README.md) |
| 组装根 `main.py` 做了什么 | [app/README.md](../backend/app/README.md) |
| 配置项与环境变量、依赖注入 | [core/README.md](../backend/app/core/README.md) |
| 数据表结构、金额存储约定、方言适配 | [db/README.md](../backend/app/db/README.md) |
| 怎么查/增/改数据、仓储基类有哪些方法 | [repositories/README.md](../backend/app/repositories/README.md) |
| 余额规则、账单周期、分期算法、统计口径、复式记账与汇兑损益演算 | [domain/README.md](../backend/app/domain/README.md) |
| 写操作走哪条链、出参为什么不用 Pydantic、汇兑损益怎么被读出来 | [services/README.md](../backend/app/services/README.md) |
| 入参模型、camelCase 映射、PATCH 语义 | [schemas/README.md](../backend/app/schemas/README.md) |
| 有哪些接口、路径和状态码 | [routers/README.md](../backend/app/routers/README.md) |
| 冒烟测试覆盖了什么、怎么跑 | [tests/README.md](../backend/tests/README.md) |
| 交互式接口文档 | 启动后访问 `http://127.0.0.1:8877/docs` |
