# 文档中心

个人记账工作台的文档索引。**架构总览看 `docs/`，功能层细节看该层目录下的 `README.md`。**

---

## 后端

| 文档 | 内容 |
| --- | --- |
| [backend-architecture.md](backend-architecture.md) | **后端架构总览**：分层模型、依赖方向、一次请求的调用链、七条强约束、多数据库机制、新功能落地指引 |
| [../backend/README.md](../backend/README.md) | 后端运行手册：启动、配置、测试、数据安全 |


### 大改造评估报告（附落地状态，别只看标题就当「没做」）

| 文档 | 内容 | 状态 |
| --- | --- | --- |
| [instrument-model-assessment.md](instrument-model-assessment.md) | 「统一标的 / 持仓」模型（货币 = 价格为 1 的标的）可行性评估 | **Phase 1 已落地**（`a428db9`）：标的 `kind`、数量 `qty_minor`、买入 / 卖出、净资产按「数量 × 单价」估值。**Phase 2 的成本与盈亏部分已落地**：`domain/cost_basis.py` 多方法成本结转、手续费资本化、已实现损益入 `inc_invest`、`GET /api/positions` + **前端持仓页 `#/positions`**。另完成「**标的类型目录化**」（写死的 `SECURITY_KINDS` 退役 → `instrument_kinds` 表，设置页可增删改）。剩余：Phase 3（行情源） |
| [category-account-unification-assessment.md](category-account-unification-assessment.md) | 「分类 = 账户」（5 类：收入/支出/资产/负债/权益）可行性评估 | **已落地**（`efc6e5a`） |
| [instrument-model-status-and-remediation.md](instrument-model-status-and-remediation.md) | **标的模型体检报告**：现状盘点、9 条问题（G1~G9，含 3 条 P0 静默算错）、三阶段整改方向、动手前必须先定的 3 个语义决策、防回归断言清单 | **阶段 A+B 已落地**：G1/G2/G3/G4/G5/G6/G7/G9 已整改（成本口径 + 手续费资本化 + 损益入 `inc_invest` + 超卖校验 + 估值收口 + **持仓视图前端**），含非退化数据的冒烟 §7g；另完成「**去除证券账户**」（持仓科目后端自动维护，用户侧只有资金账户 + 标的）与「**标的类型目录化**」（类型改为可配置目录表 + CRUD 接口，G4 的证券判定再收一步到单一出口）。剩余 G8（行情源） |
| [modular-architecture-feasibility.md](modular-architecture-feasibility.md) | 后端三层模块化拆分（core / modules / shared）可行性评估 | **后端 Phase 1 已落地**（`50a514f` + `7089738`）：`analytics`/`installments`/`reconciliation`/`catalog`(个人部分)/`seed`(个人部分) 已物理迁至 `modules/personal/`，10 处 import 已改指、无 shim 残留。Phase 2（服务层拆分）、Phase 3（扩展点简化 + import-linter）未开始 |
| [frontend-modularization-assessment.md](frontend-modularization-assessment.md) | **前端模块化可行性评估**：4575 行 `app.js` 的拆分方案 | **F0+F1+F2 已落地**：前端冒烟 **80 项 / 0 失败**（`frontend/tests/e2e_test.py`）；拆成 **38 个文件**，分层违规 0、依赖环 0，`app.js` → 126 行；动作表 64 项 + 视图注册表。**明确不做**：照搬后端建 `modules/personal/`（动机错配——前端无可复用内核、无第二业务场景）、引构建工具、CSS 拆分（收益仅定位） |

### 功能层文档（每层一个 README）

| 层 | 文档 |
| --- | --- |
| 组装根 `main.py` | [backend/app/README.md](../backend/app/README.md) |
| ① 内核层 `core/` | [backend/app/core/README.md](../backend/app/core/README.md) |
| ② 数据层 `db/` | [backend/app/db/README.md](../backend/app/db/README.md) |
| ③ 仓储层 `repositories/` | [backend/app/repositories/README.md](../backend/app/repositories/README.md) |
| ④ 领域层 `domain/` | [backend/app/domain/README.md](../backend/app/domain/README.md) |
| ⑤ 服务层 `services/` | [backend/app/services/README.md](../backend/app/services/README.md) |
| ⑥ 契约层 `schemas/` | [backend/app/schemas/README.md](../backend/app/schemas/README.md) |
| ⑦ 接口层 `routers/` | [backend/app/routers/README.md](../backend/app/routers/README.md) |
| 测试 `tests/` | [backend/tests/README.md](../backend/tests/README.md) |

### 接口文档

启动后端后访问 Swagger：`http://127.0.0.1:8877/docs`

---

## 前端

前端是**纯渲染层**，无构建步骤（浏览器原生 ES Module），由后端按 `server.serve_static` 同源托管。

原来是一个 4575 行的 `js/app.js`，**已按层拆分**为 `js/{core,ui,views,forms}/` + `registry.js` /
`actions.js` / `app.js`（38 个文件，依赖方向 `app → registry/actions → views → forms → ui → core`）。
细节与「加视图 / 加动作改哪里」见 [frontend/README.md](../frontend/README.md)。

| 文档 | 内容 |
| --- | --- |
| [../frontend/README.md](../frontend/README.md) | 前端分层结构、依赖方向、状态收口、加视图/加动作的位置、怎么跑测试 |
| [frontend-modularization-assessment.md](frontend-modularization-assessment.md) | 这次拆分的可行性评估 + 落地状态 |

前端渲染冒烟：`python frontend/tests/e2e_test.py`（无头 Chrome + CDP，**87 项断言**；
自起临时后端 + 临时库 + 独立端口）。

### 页面路由（hash 子链接）

每个视图都有自己的地址，刷新 / 收藏 / 粘贴链接都会停在同一页（含视图内状态）：

| 子链接 | 页面 |
| --- | --- |
| `#/dashboard` | 总览 |
| `#/accounts` | 账户（**只列资金账户**；持仓科目不在其中） |
| `#/positions` | 持仓（**按标的聚合的独立页**：数量 / 均价 / 现价 / 成本 / 市值 / 未实现 / 已实现；类型筛选是视图内软状态，不入链接） |
| `#/tx?type=&accountId=&tagIds=&partyId=&currency=&category=&q=&from=&to=&page=` | 流水（筛选与翻页随链接走） |
| `#/fx?period=month\|3m\|year\|all` | 汇兑 |
| `#/installments` | 分期 |
| `#/stats?period=…` | 统计 |
| `#/recon/<账号id>?on=<日期>` | 对账（对账属于某个账户，故账号 id 走子路径；`on` 为空=本期） |
| `#/settings/<标签>` | 设置，标签见 `SETTINGS_TABS`（`journal` 另带 `?period=`） |

约定（改前端导航时务必遵守）：

- 导航统一走 `navTo(视图, {tab, recon})`；视图内的软状态（筛选 / 翻页 / 周期）变化后调 `syncRoute(true)`。
  **换页用 pushState、软状态用 replaceState**，不要直接写 `location.hash =`（会自己触发 `hashchange` 导致重复渲染）。
- 地址栏是真相源：`applyRoute()` 把 hash 解析回状态，非法值退回默认；`onRouteEvent` 同时挂 `popstate` 与 `hashchange`，靠 `ROUTE_HASH` 去重。
- 侧栏导航与设置标签渲染成 `<a href="#/...">`（可中键新标签、右键复制），左键在事件委托里 `preventDefault` 后交给路由。

---

## 工程结构

```
个人记账工作台/
├── backend/     后端（FastAPI + SQLAlchemy，见上表）
├── frontend/    前端（纯静态渲染层，无业务计算）
├── legacy/      改造前的静态版 index.html / app.js，仅作对照，不参与运行
├── data/        SQLite 数据库文件（永不入库）
└── docs/        本目录
```
