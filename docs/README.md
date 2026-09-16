# 文档中心

个人记账工作台的文档索引。**架构总览看 `docs/`，功能层细节看该层目录下的 `README.md`。**

---

## 后端

| 文档 | 内容 |
| --- | --- |
| [后端架构.md](后端架构.md) | **后端架构总览**：分层模型、依赖方向、一次请求的调用链、七条强约束、多数据库机制、新功能落地指引 |
| [../backend/README.md](../backend/README.md) | 后端运行手册：启动、配置、测试、数据安全 |

### 专题文档

| 文档 | 内容 |
| --- | --- |
| [模块化架构.md](模块化架构.md) | 三层模块化拆分（核心层 / 个人模块层 / 未来扩展层）：核心层边界、个人模块边界、类型系统设计、依赖方向防护 |
| [标的与持仓模型.md](标的与持仓模型.md) | 统一标的 / 持仓模型：货币 = 价格为 1 的标的，股票 / 基金 / 债券 / 期货统一管理，成本结转（FIFO/WAvg），持仓视图 |
| [分类与账户统一模型.md](分类与账户统一模型.md) | 分类 = 账户（5 类科目：收入/支出/资产/负债/权益）：科目树、余额口径、复式记账、月末结账 |
| [前端架构.md](前端架构.md) | 前端分层架构：core / ui / views / forms，视图注册表、动作注册表、状态收口 |

### 功能层文档（每层一个 README）

| 层 | 文档 |
| --- | --- |
| 组装根 `main.py` | [backend/app/README.md](../backend/app/README.md) |
| ① 内核层 `core/` | [backend/app/core/README.md](../backend/app/core/README.md) |
| ② 数据层 `db/` | [backend/app/db/README.md](../backend/app/db/README.md) |
| ③ C仓储层 `repositories/` | [backend/app/repositories/README.md](../backend/app/repositories/README.md) |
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
| [前端架构.md](前端架构.md) | 前端分层架构说明 |

前端渲染冒烟：`python frontend/tests/e2e_test.py`（无头 Chrome + CDP，**126 项断言**；自起临时后端 + 临时库 + 独立端口）。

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
