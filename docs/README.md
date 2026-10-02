# 文档中心

LedgerArk 的文档索引。**架构总览看 `docs/`，功能层细节看该层目录下的 `README.md`。**

---

## 目录怎么分的

`docs/` 下的文档**按「写了有没有用」分三类放**，别混着读：

| 目录 | 放什么 | 判据 |
| --- | --- | --- |
| **[`核心/`](核心/)** | **已实施**的**核心账务系统**说明 | 账务内核的算法与口径：金额精度、复式记账、余额、结账、成本结转 |
| **[`说明文档/`](说明文档/)** | **已实施**的架构 / 模型说明（横向：讲分层、讲模型） | 文档里的每一条机制，代码里都找得到 |
| **[`模块/`](模块/)** | **已实施**的功能模块说明（纵向：**一个模块一份**） | 同上，但按模块切分：目录树 / 逐文件职责 / 代码实现方式 / 接口 / 实测基线 |
| **[`待开发/`](待开发/)** | **未实施**的设计稿 / 规划稿 / 可行性评估 | **照着文档去找代码会扑空**，落地前请先回读 |
| **[`归档/`](归档/)** | 一次性的过程记录（审查报告等） | 快照，不是长期约定，别当规范引用 |

> 分开放的理由很直接：`待开发/` 里的东西写得很像设计说明，但代码里没有对应实现。
> 混在一起时，最贵的错误是「照着规划稿去找不存在的代码」。
>
> 三个已实施目录是**不同切面**：`核心/` 是**被依赖方**（账务内核）、
> `说明文档/` 讲**为什么这样分层**、`模块/` 是**依赖方**（一个模块一份）。

---

## 说明文档（已实施）

### 核心层文档（`核心/`）

| 文档 | 内容 |
| --- | --- |
| [核心/README.md](核心/README.md) | 核心层总览：与模块层的边界、三条「唯一出口」、验证命令 |
| [核心/核心账务系统.md](核心/核心账务系统.md) | **核心账务系统**：六层与规模、**金额/汇率/数量三套缩放**、**账户判据五重排除**、**余额与价值的两个口径**、**复式记账引擎**（六种业务的记账腿 / 买卖口径 / 期初建账 / 结转凭证）、**成本结转四条口径**、**月末结账两条不可动摇的口径**、一次请求的调用链、多数据库与软删除、**事务提交时机为什么提前了** |

### 架构总览

| 文档 | 内容 |
| --- | --- |
| [说明文档/后端架构.md](说明文档/后端架构.md) | **后端架构总览**：分层模型、依赖方向、一次请求的调用链、八条强约束、多数据库机制、新功能落地指引 |
| [../backend/README.md](../backend/README.md) | 后端运行手册：启动、配置、测试、数据安全 |

### 专题文档

| 文档 | 内容 |
| --- | --- |
| [说明文档/模块化架构.md](说明文档/模块化架构.md) | 三层模块化拆分（核心层 / 个人模块层 / 未来扩展层）：核心层边界、个人模块边界、类型系统设计、依赖方向防护 |
| [说明文档/分期与折旧重构设计.md](说明文档/分期与折旧重构设计.md) | 分期与折旧拆成两个可关停模块（`installment` / `depreciation`），共用核心层排期内核；摊销流水复用 `expense`、不新增交易类型。**已实施**（Phase 0–5）；⚠️ 通篇是设计稿文体 —— 按「已完成清单」而不是「待办清单」读 |
| [说明文档/标的与持仓模型.md](说明文档/标的与持仓模型.md) | 统一标的 / 持仓模型：货币 = 价格为 1 的标的，股票 / 基金 / 债券 / 期货统一管理，成本结转（FIFO/WAvg），持仓视图 |
| [说明文档/分类与账户统一模型.md](说明文档/分类与账户统一模型.md) | 分类 = 账户（5 类科目：收入/支出/资产/负债/权益）：科目树、余额口径、复式记账、月末结账 |
| [说明文档/收益率计算方式设计.md](说明文档/收益率计算方式设计.md) | **投资收益率三法**（累计口径 / XIRR / TWR-Modified Dietz）：现金流分类表、三个求解器、设置页选择器与统计页展示 |
| [说明文档/前端架构.md](说明文档/前端架构.md) | 前端分层架构：core / ui / views / forms，视图注册表、动作注册表、状态收口 |
| [说明文档/PWA 与离线策略.md](说明文档/PWA 与离线策略.md) | **PWA 与离线策略**：应用清单与图标生成、Service Worker 的缓存纪律（静态资源网络优先、`/api` 永不进缓存）、离线边界与更新流程 |
| [说明文档/多用户.md](说明文档/多用户.md) | **多用户功能**（已实施）：JWT 认证 + `user_id` 行级隔离 + per-user 播种 + **用户管理 / 用户资料 / 头像**；全局共享表（`fx_rates` / `instrument_kinds`）与 per-user 表的边界；🚨 §4.4 那条「**不带令牌 ⇒ `scope()` 不加过滤 ⇒ 匿名能读到全库**」的安全口径务必读。⚠️ **存量数据迁移尚未实施**（老库的 `NULL` 行对**已登录**用户不可见；匿名请求则是另一回事，见前面那条），设计稿见 [待开发/存量数据迁移到多用户.md](待开发/存量数据迁移到多用户.md) |

### 功能模块文档（`模块/`，一个模块一份）

| 文档 | 模块 | 内容 |
| --- | --- | --- |
| [模块/README.md](模块/README.md) | — | 模块层总览：五个模块清单、关系图、三条硬约束、四道闸、接口口径对照 |
| [模块/个人记账模块.md](模块/个人记账模块.md) | `personal`（常驻） | 分类树与目录常量、统计聚合（含**两个口径与那条恒等式**）、账单周期对账（**三条口径**）、仪表盘 / 统计 / 流水读模型、对账写操作、播种防覆盖判据的演进 |
| [模块/投资模块.md](模块/投资模块.md) | `investment` | **范围解析**（需求假设了不存在的属性 ⇒ 由买入流水派生归属、`any` 规则与披露）、**资金流分类表**（三条不报错但算错的坑）、**恒等式自校验**、三种收益率（XIRR 两个防御分支）、聚合接口与明细表子路径 |
| [模块/分期模块.md](模块/分期模块.md) | `installment` | 三个专属写操作逐步实现、**「先下沉共用再各搬专属」的顺序**、共用部分归属清单、排期算法与尾期兜底、加域标签坑 |
| [模块/折旧模块.md](模块/折旧模块.md) | `depreciation` | 与分期的**唯一差别在记账腿**（备抵科目）、计提一期七步、备抵科目骨架、摊销流水复用 `expense` 不新增交易类型 |
| [模块/AI分析面板模块.md](模块/AI分析面板模块.md) | `ai_panel` | 五步数据流、**协议+注入**（本模块存在的原因）、Widget 有限枚举与 JSON 容错、Prompt 模板、**出网代理策略踩坑记录**、组件 id 自愈与「点了没反应」判据 |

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
| ⑨ 功能模块层 `modules/investment/` | [backend/app/modules/investment/README.md](../backend/app/modules/investment/README.md) |
| ⑩ 功能模块层 `modules/installment/` | [backend/app/modules/installment/README.md](../backend/app/modules/installment/README.md) |
| ⑪ 功能模块层 `modules/depreciation/` | [backend/app/modules/depreciation/README.md](../backend/app/modules/depreciation/README.md) |
| ⑫ 功能模块层 `modules/ai_panel/` | [backend/app/modules/ai_panel/README.md](../backend/app/modules/ai_panel/README.md) |
| 测试 `tests/` | [backend/tests/README.md](../backend/tests/README.md) |

> ⑧–⑫ 是**唯一不在核心分层序列里**的一层：功能模块层。它只承载「某个业务场景」才有语义的
> 东西（个人消费记账 / 投资 / 分期 / 折旧 / AI 分析），依赖方向严格单向 `modules/** → 核心六层`，
> 且**模块之间两两不许横穿** —— 两条约束都由 `backend/setup.cfg` 的 import-linter 契约锁死，
> 细节见 [`说明文档/模块化架构.md`](说明文档/模块化架构.md) §六。
>
> `modules/installment/` 与 `modules/depreciation/` 2026-09-30 已拆完，并**各自有 README**
> （模块层现共五份）：**专属**写操作各住自己的 `services/plans.py`，两家**共用**的计划 CRUD
> 下沉在核心 `services/plans.py`（顺序必须是「先下沉共用、再各搬专属」）。路由位置与
> 可关停开关见 [`模块化架构.md`](说明文档/模块化架构.md) §7.4 / §7.5。

---

## 待开发（**尚未实施**，落地前请先回读）

下面几篇是设计稿 / 规划稿 / 可行性评估，**当前代码里没有对应实现**。
每篇都标了「拿什么判据确认它还没落地」——想动手前先跑一遍那个判据。

| 文档 | 状态 | 内容 |
| --- | --- | --- |
| [待开发/AI动态分析面板设计.md](待开发/AI动态分析面板设计.md) | 架构方案 · **已实施**（模块已落地） | AI 动态分析面板（`ai_panel`）：自然语言对话生成数据分析组件、拖拽缩放排版，支持**多面板**与 **Chart.js 图表**（6 个渲染器 + 注册表）。**功能已实现** ⇒ 现行的结构与扩展约定看 [`backend/app/modules/ai_panel/README.md`](../backend/app/modules/ai_panel/README.md)（这一篇保留为设计快照，还没回改成说明文体、也还没搬进 `说明文档/`） |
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
| [归档/文档漂移复查-2026-09-29.md](归档/文档漂移复查-2026-09-29.md) | 2026-09-29 的复查：AI 面板多面板重构、Chart.js 图表改造、分期/折旧模块拆分后的计数与内容漂移。**一次性快照** |

---

## 接口文档

启动后端后访问 Swagger：`http://127.0.0.1:8877/docs`

---

## 前端

前端是**纯渲染层**，无构建步骤（浏览器原生 ES Module），由后端按 `server.serve_static` 同源托管。

原来是一个 2598 行的 `js/app.js`，**已按层拆分**为 `js/{core,ui,views,forms}/` + `registry.js` /
`actions.js` / `app.js`（70 个模块，依赖方向 `app → registry/actions → views → forms → ui → core`）。
细节与「加视图 / 加动作改哪里」见 [frontend/README.md](../frontend/README.md)。

| 文档 | 内容 |
| --- | --- |
| [../frontend/README.md](../frontend/README.md) | 前端分层结构、依赖方向、状态收口、加视图/加动作的位置、怎么跑测试 |
| [说明文档/前端架构.md](说明文档/前端架构.md) | 前端分层架构说明 |

前端渲染冒烟：`python frontend/tests/e2e_test.py`（无头 Chrome + CDP，**254 项断言**；自起临时后端 + 临时库 + 独立端口）。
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
| `#/depreciations` | 折旧（资产成本分摊；**模块可关停**，关停时退总览） |
| `#/account/<账号id>` | 账户详情 |
| `#/ai_panel/<panelId>` | AI 分析面板（**多面板**：面板 id 由动态导航项给出；**模块可关停**，关停时退总览） |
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
   参与断言的是**下面这 16 份**（本句一定对齐脚本的 docstring，改一处要改两处）：

   | # | 文档 | 为什么也要钉 |
   | --- | --- | --- |
   | 1 | 根 [`README.md`](../README.md) | 门面文档，曾同时写着 42 与 44 个模块 |
   | 2 | [`前后端架构图.html`](../前后端架构图.html) | **它是同一批数字的第三处抄写点**，此前因不在 `.md` 扫描范围内而烂得最久 |
   | 3 | 本索引 | 模块数、e2e 断言数 |
   | 4–8 | `说明文档/{后端架构, 前端架构, 分类与账户统一模型, 模块化架构, PWA 与离线策略}.md` | 计数 + 契约包数 + 分类预设数 + 视图数 + CSS 行数 |
   | 9–12 | [`frontend/README.md`](../frontend/README.md)、[`backend/tests/README.md`](../backend/tests/README.md)、[`backend/README.md`](../backend/README.md)、[`backend/app/README.md`](../backend/app/README.md) | 模块/动作表/store 计数、冒烟断言数、后端运行手册、目录数 |
   | 13–16 | `backend/app/{core, db, repositories, routers}/README.md` | `parse_date` / 表数 / 仓储数 / 接口路径与操作数 |

   > ⚠️ **覆盖率不是「说明文档 8 份全在表里」**。当前实际情况（逐条实测脚本得出）：
   >
   > - **16 份**进 `CHECKS`（上表），**10 个文件只受 `FORBIDDEN` 保护、不进 `CHECKS`** ——
   >   意思是「旧值回流会被拦，但没有任何人校对它的新数字」。**其中 3 份就在 `说明文档/` 里**：
   >   `多用户.md`、`收益率计算方式设计.md`、`分期与折旧重构设计.md`（后者 2026-09-29 刚从
   >   `待开发/` 搬来）。另外 7 个是代码/前端文件：`backend/app/main.py`、
   >   `backend/app/services/README.md`、`frontend/index.html`、`frontend/js/core/catalog.js`、
   >   `frontend/js/core/store.js`、`frontend/js/registry.js`、`frontend/manifest.webmanifest`。
   >   完整清单与理由写在 `check_doc_counts.py` 的模块 docstring 里（那是唯一会被所有人读到的地方）。
   > - **零覆盖里真正该补的**：`app/domain/README.md`、`app/schemas/README.md`、
   >   `app/modules/personal/README.md`、`app/modules/investment/README.md` 四份层 README，
   >   以及 `收益率计算方式设计.md`、`标的与持仓模型.md`。其余零覆盖的（`归档/` 5 份等）
   >   属按设计豁免。

### 改造前的单体前端在哪（`legacy/` 已删除）

旧的 `legacy/`（`index.html` + 一个 **2598 行** `app.js`）**已于 2026-09-29 删除**。
它是项目**第一个提交 `c9ae2df`（2026-09-13）**那一版前端的完整快照 ——
不是运行的一部分（删除前实测**全仓零引用**：`grep -rn "legacy/"` 在 `*.py` / `*.js` /
`*.html` / `*.yaml` / `*.cfg` 里零命中）。

**要回头看老实现，从 git 历史取回，不用重建**：

```bash
git show c9ae2df:legacy/app.js | less              # 直接翻
git archive c9ae2df legacy/ | tar -x -C /tmp/lark  # 或解到临时目录对照
```

它当年写着三条「可以删」的判据，2026-09-29 重测后全部满足，才决定删：

| 判据 | 实测 |
| --- | --- |
| 1. `frontend/` 已覆盖 `legacy/app.js` 的每个视图与动作 | ✅ frontend 侧 `data-act` **137 处** ≫ legacy 的 **43 项** |
| 2. 连续两次功能性改动都没再打开它做对照 | ✅ 09-16 之后 13 天里 **6+ 次**前端改动（凭证 / 分期折旧 / AI 面板），文件 mtime 始终停在 09-16 |
| 3. `docs/**/*.md` 里不再有指向 `legacy/` 的说明 | ✅ **本节即那条判据的收尾** |

> 判据 3 有个自指的尾巴，值得记下来：**只要文档还在解释它，它就"不能删"；而删掉它，
> 又必然要连这些解释一起删掉。** 所以这步只能一次做完 —— 删实体 + 删说明，
> 只留本节一个锚点（`docs/归档/文档漂移复查-2026-09-19.md` 里那次「暂留」的结论，
> 也是卡在这一条上）。
>
> 顺带修掉的旧错：原判据 1 写「≥ legacy 里 `[data-act]` 的去重项数」，但 `legacy/index.html`
> 里 `data-act` 出现 **0 次**（它只有 `data-accent` / `data-theme` / `data-wallpaper`），
> 按字面去那个文件里数会数到 0 —— `data-act` 实际全在 `app.js` 里。
