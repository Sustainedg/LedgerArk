# 文档中心

LedgerArk 的文档索引。**架构总览看 `docs/`，功能层细节看该层目录下的 `README.md`。**

---

## 目录怎么分的

`docs/` 下的文档**按「写了有没有用」分三类放**，别混着读：

| 目录 | 放什么 | 判据 |
| --- | --- | --- |
| **[`说明文档/`](说明文档/)** | **已实施**的架构 / 模型说明 | 文档里的每一条机制，代码里都找得到 |
| **[`待开发/`](待开发/)** | **未实施**的设计稿 / 规划稿 / 可行性评估 | **照着文档去找代码会扑空**，落地前请先回读 |
| **[`归档/`](归档/)** | 一次性的过程记录（审查报告等） | 快照，不是长期约定，别当规范引用 |

> 分开放的理由很直接：`待开发/` 里的东西写得很像设计说明，但代码里没有对应实现。
> 混在一起时，最贵的错误是「照着规划稿去找不存在的代码」。

---

## 说明文档（已实施）

### 架构总览

| 文档 | 内容 |
| --- | --- |
| [说明文档/后端架构.md](说明文档/后端架构.md) | **后端架构总览**：分层模型、依赖方向、一次请求的调用链、八条强约束、多数据库机制、新功能落地指引 |
| [../backend/README.md](../backend/README.md) | 后端运行手册：启动、配置、测试、数据安全 |

### 专题文档

| 文档 | 内容 |
| --- | --- |
| [说明文档/模块化架构.md](说明文档/模块化架构.md) | 三层模块化拆分（核心层 / 个人模块层 / 未来扩展层）：核心层边界、个人模块边界、类型系统设计、依赖方向防护 |
| [说明文档/标的与持仓模型.md](说明文档/标的与持仓模型.md) | 统一标的 / 持仓模型：货币 = 价格为 1 的标的，股票 / 基金 / 债券 / 期货统一管理，成本结转（FIFO/WAvg），持仓视图 |
| [说明文档/分类与账户统一模型.md](说明文档/分类与账户统一模型.md) | 分类 = 账户（5 类科目：收入/支出/资产/负债/权益）：科目树、余额口径、复式记账、月末结账 |
| [说明文档/前端架构.md](说明文档/前端架构.md) | 前端分层架构：core / ui / views / forms，视图注册表、动作注册表、状态收口 |
| [说明文档/PWA 与离线策略.md](说明文档/PWA 与离线策略.md) | **PWA 与离线策略**：应用清单与图标生成、Service Worker 的缓存纪律（静态资源网络优先、`/api` 永不进缓存）、离线边界与更新流程 |
| [说明文档/多用户.md](说明文档/多用户.md) | **多用户功能**（已实施）：JWT 认证 + `user_id` 行级隔离 + per-user 播种 + **用户管理 / 用户资料 / 头像**；全局共享表（`fx_rates` / `instrument_kinds`）与 per-user 表的边界。⚠️ **存量数据迁移尚未实施**（老库的 `NULL` 行对任何用户都不可见），设计稿见 [待开发/存量数据迁移到多用户.md](待开发/存量数据迁移到多用户.md) |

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
| ⑧ 功能模块层 `modules/personal/` | [backend/app/modules/personal/README.md](../backend/app/modules/personal/README.md) |
| 测试 `tests/` | [backend/tests/README.md](../backend/tests/README.md) |

> ⑧ 是**唯一不在核心分层序列里**的一层：它只承载「个人消费记账」才有语义的东西
> （分期 / 对账 / 统计 / 个人目录），依赖方向严格单向 `modules/personal/ → core`，
> 由 `backend/setup.cfg` 的 import-linter 契约锁死。

---

## 待开发（**尚未实施**，落地前请先回读）

下面几篇是设计稿 / 规划稿 / 可行性评估，**当前代码里没有对应实现**。
每篇都标了「拿什么判据确认它还没落地」——想动手前先跑一遍那个判据。

| 文档 | 状态 | 内容 |
| --- | --- | --- |
| [待开发/分期与折旧重构设计.md](待开发/分期与折旧重构设计.md) | 设计稿 · **未实施** | 分期与折旧拆成两个可关停模块（`installment` / `depreciation`），共用核心层的计划调度内核；摊销流水复用 `expense`，不新增交易类型。**v4.1（2026-09-21）**：新增 **§2.5「与本次重构有交集的项目设定速查」**（A 架构与依赖 / B 接口与热切换 / C 数据与迁移 / D 前端 / E 计数与流程，逐条带 `file:line`）；并据其补上 §9.1 漏掉的 `routers/meta.py` 一行、修正 4 处行号与文件归属漂移（`models.py:412-415`、`NATURES` 实为 `app/domain/catalog.py`、`ACCOUNT_TYPES` 现 7 项、§3.5.1 是失效引用）。判据：`Installment` 模型**没有** `kind` 列 |
| [待开发/beancount-import-feasibility.md](待开发/beancount-import-feasibility.md) | 可行性评估 · **未实施** | 导入 beancount 账本的可行性。参考样本是同目录的 [ledger.bean](待开发/ledger.bean) |
| [待开发/存量数据迁移到多用户.md](待开发/存量数据迁移到多用户.md) | 设计稿 · **未实施** | 老库（per-user 表的 `user_id` 全为 `NULL`）如何归属到一个 default user。判据：`grep -rn "default_user\|migrate_to_multi_user" app/` **零命中**，且 `main.py::_bootstrap` 不做任何 `user_id` 回填 |


> 这几篇只要落地了，就**连文档一起搬到 `说明文档/`**，并删掉状态列——目录位置本身就是状态。

---

## 归档（过程记录，不是规范）

| 文档 | 内容 |
| --- | --- |
| [归档/文档审查报告.md](归档/文档审查报告.md) | 2026-09-16 的文档与代码一致性审查（实测基线、问题清单、可复现命令）。**一次性快照**：里面的路径与计数反映的是当时的目录结构 |
| [归档/投资模块设计.md](归档/投资模块设计.md) | 2026-09-16「持仓 → 投资」改造的**设计稿**（范围判定 / 归属规则 `any` / 资金流分类表 / 恒等式 / 四道闸关停 / Q1–Q10 决策）。**已实施** ⇒ 它是一份**快照**，里面的计数（接口 57/82、js 44 等）是设计当时的值，别照抄；现行约定看 [`backend/app/modules/investment/README.md`](../backend/app/modules/investment/README.md) |
| [归档/功能层文档审查报告.md](归档/功能层文档审查报告.md) | 2026-09-16 的**逐层**复查：9 个功能层 README 的职责边界 / 文件清单 / 符号归属 / 计数逐条实测对撞。**一次性快照**；**附录 D 是同日落地的修正记录**（改了哪些文件、`check_doc_counts` 怎么从 38 项扩到 76 项） |
| [归档/文档漂移复查-2026-09-19.md](归档/文档漂移复查-2026-09-19.md) | 2026-09-19 的复查：定位「设置页改版 / 多用户 / 用户管理」三批功能造成的计数漂移（js 54→56、设置标签 9→11、接口 64/91→68/96），抓到 `说明文档/多用户.md` 名不副实（含 5 类代码里不存在的符号）与 `asset_mix.py` / `users.py` 漏登记。**一次性快照** |
| [归档/文档漂移复查-2026-09-16.md](归档/文档漂移复查-2026-09-16.md) | 2026-09-16 **晚**的复查：在 `check_doc_counts` 已 79/79 全绿的前提下，用五路反向校验又抓到 8 处失效符号、20 处未被断言覆盖的计数过期（183 / 69 / 24 / 44 / 11 / 8 个标签 / 57-82）、以及一条**偶发**的前端 e2e 失败。**第六节是同日落地记录**：改了哪些文件、`check_doc_counts` 怎么从 79 项扩到 **134** 项、哪三条**刻意没改**。**一次性快照** |

---

## 接口文档

启动后端后访问 Swagger：`http://127.0.0.1:8877/docs`

---

## 前端

前端是**纯渲染层**，无构建步骤（浏览器原生 ES Module），由后端按 `server.serve_static` 同源托管。

原来是一个 2598 行的 `js/app.js`，**已按层拆分**为 `js/{core,ui,views,forms}/` + `registry.js` /
`actions.js` / `app.js`（58 个模块，依赖方向 `app → registry/actions → views → forms → ui → core`）。
细节与「加视图 / 加动作改哪里」见 [frontend/README.md](../frontend/README.md)。

| 文档 | 内容 |
| --- | --- |
| [../frontend/README.md](../frontend/README.md) | 前端分层结构、依赖方向、状态收口、加视图/加动作的位置、怎么跑测试 |
| [说明文档/前端架构.md](说明文档/前端架构.md) | 前端分层架构说明 |

前端渲染冒烟：`python frontend/tests/e2e_test.py`（无头 Chrome + CDP，**241 项断言**；自起临时后端 + 临时库 + 独立端口）。
最后一段会**真的把后端进程杀掉**再刷新，验「离线外壳」是否还能自举 —— 用 CDP 模拟断网骗不过
Service Worker 自己发的请求，那样写出来的是假测试。

### 页面路由（hash 子链接）

每个视图都有自己的地址，刷新 / 收藏 / 粘贴链接都会停在同一页（含视图内状态）：

| 子链接 | 页面 |
| --- | --- |
| `#/dashboard` | 总览 |
| `#/accounts` | 账户（**只列资金账户**；持仓科目不在其中） |
| `#/investment/<子标签>` | 投资（**取代原「持仓」页**）：按设置里选中的分组圈定范围，七个子标签 = 持仓数据 / 现金 / 投资分析 / 收益率统计 / 年度分析 / 已实现损益 / 待实现损益。`#/positions` 是它的旧地址，由 `VIEW_ALIASES` 归一过来；**模块可关停**，关停时退总览 |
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
- **侧栏顺序是数据不是代码**：主菜单可拖动排序，顺序存 `settings.navOrder`；渲染时「拖过的在前 +
  没拖过的按 `VIEWS` 声明顺序补在后」（新增视图不必回来重排）。「设置」标 `bottom: true`，
  渲染进侧栏底部的独立一组，不参与排序。

---

## 工程结构

```
LedgerArk/
├── backend/     后端（FastAPI + SQLAlchemy，见上表）
├── frontend/    前端（纯静态渲染层，无业务计算）
├── legacy/      改造前的静态版 index.html / app.js，仅作对照，不参与运行
├── data/        SQLite 数据库文件（永不入库）
└── docs/        本目录
    ├── README.md      ← 你在这里（总索引）
    ├── 说明文档/      已实施的架构 / 模型说明
    ├── 待开发/        未实施的设计稿 / 规划稿 / 评估
    └── 归档/          一次性过程记录
```

### 文档改动的两条硬规矩

1. **搬文件要顺手改三处**：本索引、根 `README.md` 的文档表、以及所有指向它的相对链接
   （`backend/**/README.md`、代码注释里的 `docs/xxx.md`）。
2. **文档里写死的数字不是自述，是被断言的对象** —— 改完跑
   `python backend/tests/check_doc_counts.py`，它把「文档声明」和「代码事实」两端对上，
   并且**禁止旧值回流**（脚本里的 `FORBIDDEN`：已经改对过的数再出现就报错）。
   `待开发/` 与 `归档/` 里的文档**不参与**该断言（它们是快照 / 规划，不承诺与代码一致）。
   参与断言的是**下面这 15 份**（本句一定对齐脚本的 docstring，改一处要改两处）：

   | # | 文档 | 为什么也要钉 |
   | --- | --- | --- |
   | 1 | 根 [`README.md`](../README.md) | 门面文档，曾同时写着 42 与 44 个模块 |
   | 2 | [`前后端架构图.html`](../前后端架构图.html) | **它是同一批数字的第三处抄写点**，此前因不在 `.md` 扫描范围内而烂得最久 |
   | 3 | 本索引 | 模块数、e2e 断言数 |
   | 4–8 | `说明文档/{后端架构, 前端架构, 分类与账户统一模型, 模块化架构, PWA 与离线策略}.md` | 计数 + 契约包数 + 分类预设数 + 视图数 + CSS 行数 |
   | 9–11 | [`frontend/README.md`](../frontend/README.md)、[`backend/tests/README.md`](../backend/tests/README.md)、[`backend/app/README.md`](../backend/app/README.md) | 模块/动作表/store 计数、冒烟断言数、目录数 |
   | 12–15 | `backend/app/{core, db, repositories, routers}/README.md` | `parse_date` / 表数 / 仓储数 / 接口路径与操作数 |

### `legacy/` 什么时候可以删

它是**拆分前的单体前端快照**（一个 `index.html` + 一个 2598 行 `app.js`），
唯一用途是「加功能时回头看一眼老实现是怎么写的」。**没有任何代码 import 它，
删掉不影响运行。**

满足下面**全部**条件时即可整目录删除：

1. 拆分后的 `frontend/js/views/*` 与 `registry.js` 已覆盖 `legacy/app.js` 里的**每一个**
   视图与动作表项（判据：`frontend/tests/e2e_test.py` 的静态校验能通过的 `data-act`
   项数 ≥ legacy 里 `[data-act]` 的去重项数）；
2. 连续两次功能性改动中，都没有再打开 `legacy/app.js` 做对照；
3. `docs/**/*.md` 里不再有任何指向 `legacy/` 的说明需要保留。

> 反过来说：**只要还有「这块当初是怎么做的？」这类问题要靠它回答，就先留着。**
> 它占的空间可以忽略，误删之后的重建成本却不低。
