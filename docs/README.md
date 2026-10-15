# 文档中心

LedgerArk 的文档索引。**架构总览看 `docs/`，功能层细节看该层目录下的 `README.md`。**

---

## 目录怎么分的

`docs/` 下的文档**按「读者想解决什么问题」分四层放**，别混着读：

| 目录 | 放什么 | 判据 |
| --- | --- | --- |
| **[`架构/`](架构/)** | **已实施**的架构说明（横向：讲**为什么**这样分层） | 文档里的每一条机制，代码里都找得到 |
| **[`核心/`](核心/)** | **已实施**的领域模型说明（横向：讲**账务内核与业务模型**） | 同上 |
| **[`模块/`](模块/)** | **已实施**的功能模块说明（纵向：**一个模块一份**） | 同上，但按模块切分：目录树 / 逐文件职责 / 代码实现 / 接口 / 实测基线 |
| **（暂无）** | **未实施**的设计稿 / 规划稿（`docs/待开发/`，**当前 0 篇、目录尚不存在**） | **照着文档去找代码会扑空**，落地前请先回读 |

> **前两层是横切面**：`架构/` 讲「为什么这样分层」（拆分判据、import 契约、调用链），
> `核心/` 讲「账务内核怎么算」（金额精度、复式记账、余额口径、结账、分类与账户模型）。
> `模块/` 是**纵切**：一个模块一份，从目录树一路讲到接口和实测基线。
>
> 📌 **2026-10-05 目录重组**：原 `说明文档/` 的「架构 / 业务模型」两支分别独立为
> [`架构/`](架构/) 与 [`核心/`](核心/)；原「专项设计」与「归档」两层**已移除**
> （设计稿随功能落地后由模块文档承接；归档是过程快照，git 历史里可取回）。
> 同日 `前后端架构图.html` 从仓库根搬进 `架构/`。

---

## 架构（`架构/`）

| 文档 | 内容 |
| --- | --- |
| [**前后端架构图.html**](架构/前后端架构图.html) | **可视化架构图（新手友好版）**：名词速查、一次点击的完整旅程、「我该改哪里」速查表。浏览器直接打开 |
| [架构/后端架构.md](架构/后端架构.md) | **后端架构总览**：分层模型、依赖方向、一次请求的调用链、八条强约束、多数据库机制、新功能落地指引 |
| [架构/模块化架构.md](架构/模块化架构.md) | **为什么**这样分层：模块拆分判据、两条 import-linter 契约、模块停用四道闸、路由归属 |
| [架构/前端架构.md](架构/前端架构.md) | 前端分层架构：视图注册表、动作注册表、状态收口、路由与软状态 |
| [../backend/README.md](../backend/README.md) | 后端运行手册：启动、配置、测试、数据安全 |

## 核心（`核心/`）

| 文档 | 内容 |
| --- | --- |
| [核心/README.md](核心/README.md) | 核心层总览：与模块层的边界、判据唯一出口清单、按角色的阅读路径 |
| [核心/核心账务系统.md](核心/核心账务系统.md) | **账务内核**：六层与规模、**金额/汇率/数量三套缩放**、**账户判据**、**余额与价值的两个口径**、**复式记账引擎**、**成本结转四条口径**、**月末结账两条不可动摇的口径**、事务提交时机 |
| [核心/分类与账户统一模型.md](核心/分类与账户统一模型.md) | **分类 = 账户**（5 类科目）、备抵科目、复式记账、月末结账 |
| [核心/多用户.md](核心/多用户.md) | **多用户**：JWT 认证 + `user_id` 行级隔离 + per-user 播种 + 表级联清单 |
| [核心/多账本与企业级用户体系设计.md](核心/多账本与企业级用户体系设计.md) | **多账本**：账本 / 组织 / 成员三层模型、`ledger_id` 隔离边界、17 表加列与五种作用域判定 |
| [核心/操作日志.md](核心/操作日志.md) | **操作日志（审计）**：谁动了哪一条数据 —— 中间件自动留痕（三道闸）、动作 12 种 × 资源 35 种的词汇表、日志表两个「刻意不」、**日志页只看当前账本**（接口仍保留 `mine`/`ledger`/`all` 三档）、**已知边界** |
| [核心/标的与持仓模型.md](核心/标的与持仓模型.md) | 统一标的 / 持仓模型 |
| [核心/PWA 与离线策略.md](核心/PWA 与离线策略.md) | 应用清单 / Service Worker 缓存纪律 / 图标生成 / 离线边界 |
| [核心/记一笔附件功能设计.md](核心/记一笔附件功能设计.md) | 附件机制设计（方案 A：统一后端中转）与上传链路；含 2026-10-08 随 Cloudreve 移除的历史设计段落 |
| [核心/WebDAV协议集成与附件内容去重.md](核心/WebDAV协议集成与附件内容去重.md) | **WebDAV 协议适配**（RFC 4918 全套方法、Basic Auth、file_key 相对路径、预览流式代理、云盘管理页）+ **附件内容去重**（SHA-256 内容寻址：同内容只物理存一份、多记录引用、存量回填脚本） |
| [核心/Cloudreve网盘API集成.md](核心/Cloudreve网盘API集成.md) | Cloudreve v4 接口契约、鉴权、出网代理踩坑 —— **历史存档**：适配器已于 2026-10-08 移除，代码里已无对应实现 |

## 集成（`集成/`）

**外部系统的 API / 协议归档** —— 与前三层性质不同：这里放的是**别人家的接口 / 协议**，
我们只是消费方。（📌 2026-10-10：WebDAV 是本项目自己的标准协议对接实现，
其文档已并入 [`核心/WebDAV协议集成与附件内容去重.md`](核心/WebDAV协议集成与附件内容去重.md)，
不再留在本目录。）

| 文档 | 内容 |
| --- | --- |
| [集成/CloudDrive2_gRPC_API_Guide_zh-CN.md](集成/CloudDrive2_gRPC_API_Guide_zh-CN.md) | CloudDrive2 gRPC API 开发者指南（第三方协议参考，**未接入**） |
| [集成/Cloudreve_v4_API_聚合文档.md](集成/Cloudreve_v4_API_聚合文档.md) | Cloudreve v4 API 聚合文档（**外部协议档案**：记的是 Cloudreve 官方的 API 形状。适配器已于 2026-10-08 移除，本份**纯留档**） |

> ⚠️ CloudDrive2 那份是**第三方整理的二手文档**，不是厂商官方发布，冲突时以官方源码为准；
> 且本项目**没有**接入它，留档仅作将来扩展的协议参考。
> 📌 **2026-10-08：Cloudreve 适配器已整体移除**（只保留 WebDAV + 本地），
> 但**两份 Cloudreve 文档都留着**：[`集成/Cloudreve_v4_API_聚合文档.md`](集成/Cloudreve_v4_API_聚合文档.md)
> 是外部协议档案，[`核心/Cloudreve网盘API集成.md`](核心/Cloudreve网盘API集成.md) 转为历史存档。
> ⚠️ **留档 ≠ 实现还在** —— 这两份描述的适配器代码已被删除，代码以 `services/storage_providers.py`
> 当前实际内容为准。

## 功能模块（`模块/`，一个模块一份）

| 文档 | 模块 | 内容 |
| --- | --- | --- |
| [模块/README.md](模块/README.md) | — | 模块层总览：九个模块清单（1 常驻 + 8 可关停）、关系图、三条硬约束、关停四道闸、接口口径对照 |
| [模块/个人记账模块.md](模块/个人记账模块.md) | `personal`（常驻） | 分类树与目录常量、统计聚合（含**两个口径与那条恒等式**）、账单周期对账（**三条口径**）、读模型、播种防覆盖判据的演进 |
| [模块/投资模块.md](模块/投资模块.md) | `investment` | **范围解析**、**资金流分类表**、**恒等式自校验**、三种收益率（XIRR 两个防御分支）、聚合接口与明细表子路径 |
| [模块/分期模块.md](模块/分期模块.md) | `installment` | 三个专属写操作逐步实现、**「先下沉共用再各搬专属」的顺序**、排期算法与尾期兜底、加域标签坑 |
| [模块/折旧模块.md](模块/折旧模块.md) | `depreciation` | 与分期的**唯一差别在记账腿**（备抵科目）、计提一期七步、备抵科目骨架 |
| [模块/定期交易模块.md](模块/定期交易模块.md) | `recurring` | 排期引擎抽象（`ScheduleContext` 协议）、APScheduler 调度、三类计划、状态机与执行语义 |
| [模块/待办提醒模块.md](模块/待办提醒模块.md) | `todo` | 任务状态机、**三类规则评估**、`dedup_key` 去重口径、站内信、调度器三 job、**10 条实测出的已知问题** |
| [模块/分析报表模块.md](模块/分析报表模块.md) | `ai_panel` | 五步数据流、**协议+注入**、Widget 有限枚举与 JSON 容错、**出网代理策略踩坑记录** |
| [模块/电子衣柜模块.md](模块/电子衣柜模块.md) | `wardrobe` | 衣物三类 + 季节标签、云存储「电子衣柜」目录（附件 `refType='wardrobe'`）、**与账本数据三重脱钩**、金额口径 |
| [模块/资产管理模块.md](模块/资产管理模块.md) | `assets` | 家当登记 + **可自定义分类目录**（`asset_categories` / `asset_items`）、云存储「资产管理」目录（附件 `refType='asset'`）、**与账本完全脱钩**（只记购入价、不做估值折旧） |
| [模块/收入分摊模块.md](模块/收入分摊模块.md) | `income_share` | 一次性收款按期摊销（**合同负债过渡**）：收款即挂账不确认收入、每期自动生成摊销凭证（借合同负债 / 贷收入）、**提前终止 + 可选退款**、期数明细含**每期凭证编号** |

## 功能层文档（每层一个 README）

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
| ⑧–⑯ 功能模块层 `modules/*/` | [personal](../backend/app/modules/personal/README.md) / [investment](../backend/app/modules/investment/README.md) / [installment](../backend/app/modules/installment/README.md) / [depreciation](../backend/app/modules/depreciation/README.md) / [recurring](../backend/app/modules/recurring/README.md) / [todo](../backend/app/modules/todo/README.md) / [ai_panel](../backend/app/modules/ai_panel/README.md) / [wardrobe](../backend/app/modules/wardrobe/README.md) / [assets](../backend/app/modules/assets/README.md) |
| 数据库版本控制 `alembic/` | [backend/alembic/README.md](../backend/alembic/README.md) |
| 测试 `tests/` | [backend/tests/README.md](../backend/tests/README.md) |
| 前端 | [frontend/README.md](../frontend/README.md) |

> ⑧–⑯ 是**唯一不在核心分层序列里**的一层：功能模块层。它只承载「某个业务场景」才有语义的
> 东西，依赖方向严格单向 `modules/** → 核心六层`，且**模块之间两两不许横穿** ——
> 两条约束都由 `backend/setup.cfg` 的 import-linter 契约锁死，
> 细节见 [`架构/模块化架构.md`](架构/模块化架构.md) §六。

---

## 待开发（**尚未实施**，落地前请先回读）

**当前 0 篇** —— 目录**已空**，2026-10-05 随目录重组撤掉了它的占位 README。
最后一份规划稿（`todo模块设计.md`）也于同日随功能落地**移除**，
其内容由 [`模块/待办提醒模块.md`](模块/待办提醒模块.md) 以「已实施说明」的写法承接。

> **空目录 git 存不住**（git 不跟踪空目录），所以本层在版本库里不存在。
> 将来有新规划稿时，直接建 `docs/待开发/` 放进去，并在本节补一行索引即可 ——
> 这一层的位置约定不变：**未实施的东西单独放，别混进 `架构/` `核心/` `模块/`**。

> 📌 **本层曾列过、现已删除或被承接的文档**，别照着旧版本索引去找它们：
> - `todo模块设计.md` —— 2026-10-05 判据被违反（后端目录 / 路由 / 三张表 / `MODULES` 条目
>   **全部到位**），随落地移除；现行约定看 [`模块/待办提醒模块.md`](模块/待办提醒模块.md)；
> - `AI动态分析面板设计.md` —— 设计稿随功能一起落地，现行约定看
>   [`模块/分析报表模块.md`](模块/分析报表模块.md)；
> - `定期交易模块设计.md` —— 2026-10-02 随 Phase 1–6 全部落地，现行约定看
>   [`模块/定期交易模块.md`](模块/定期交易模块.md)；
> - `分期与折旧重构设计.md` / `备份恢复压缩包重构设计.md` —— 2026-10-05 随目录重组移除，
>   拆分边界见 [`模块/分期模块.md`](模块/分期模块.md) §一；压缩包格式见
>   [backend/app/services/README.md](../backend/app/services/README.md) 的 `backup.py` 行；
> - `存量数据迁移到多用户.md` —— 设计稿已删，但**「存量迁移尚未实施」这件事仍然成立**
>   （老库 `NULL` 行对已登录用户不可见），结论见 [核心/多用户.md](核心/多用户.md)；
> - `beancount-import-feasibility.md` + `ledger.bean` —— Beancount 导入的可行性评估，
>   全后端 `beancount` 引用数为 0，**未实施**；评估本身随文档删除。

---

## 归档（**已移除**）

原 `docs/归档/` 整层（6 篇：文档漂移复查 ×3、功能层文档审查报告、文档审查报告、投资模块设计）
已于 2026-10-05 随目录重组**移除** —— 它们是一次性过程快照，不是长期约定。
需要时从 git 历史取回：

```bash
git log --diff-filter=D --name-only -- "docs/归档/**"        # 找出删除的 commit
git show <commit>^:docs/归档/文档漂移复查-2026-09-29.md        # 取回某一篇
```

> 📌 归档层删除后，那些文档里记录的**旧计数**（接口 57/82、js 44 个等）就彻底只存在于
> git 历史里了。这不影响 `check_doc_counts.py` —— 它本来就不扫归档层。

## 接口文档

启动后端后访问 Swagger：`http://127.0.0.1:8877/docs`

---

## 前端

前端是**纯渲染层**，无构建步骤（浏览器原生 ES Module），由后端按 `server.serve_static` 同源托管。

原来是一个 2598 行的 `js/app.js`，**已按层拆分**为 `js/{core,ui,views,forms}/` + `registry.js` /
`actions.js` / `app.js`（112 个模块，依赖方向 `app → registry/actions → views → forms → ui → core`）。
细节与「加视图 / 加动作改哪里」见 [../frontend/README.md](../frontend/README.md)。

| 文档 | 内容 |
| --- | --- |
| [../frontend/README.md](../frontend/README.md) | 前端分层结构、依赖方向、状态收口、加视图/加动作的位置、怎么跑测试 |
| [架构/前端架构.md](架构/前端架构.md) | 前端分层架构说明 |

前端渲染冒烟：`python frontend/tests/e2e_test.py`（无头 Chrome + CDP，**341 项断言**；自起临时后端 + 临时库 + 独立端口）。
最后一段会**真的把后端进程杀掉**再刷新，验「离线外壳」是否还能自举 —— 用 CDP 模拟断网骗不过
Service Worker 自己发的请求，那样写出来的是假测试。

### 页面路由（hash 子链接）

每个视图都有自己的地址，刷新 / 收藏 / 粘贴链接都会停在同一页（含视图内状态）：
下表按 `frontend/js/core/catalog.js` 的 `VIEWS` 声明顺序列出**全部 18 项**
（13 项进侧栏 + 1 项 `bottom`（设置）+ 4 项 `hidden`；分析报表另由 `registry.js` 动态生成）。

| 子链接 | 页面 |
| --- | --- |
| `#/dashboard` | 总览 |
| `#/accounts` | 账户（**只列资金账户**；持仓科目不在其中） |
| `#/investment/<子标签>` | 投资（**取代原「持仓」页**）：按设置里选中的分组圈定范围，七个子标签 = 持仓数据 / 现金 / 投资分析 / 收益率统计 / 年度分析 / 已实现损益 / 待实现损益。`#/positions` 是它的旧地址，由 `VIEW_ALIASES` 归一过来；**模块可关停**，关停时退总览 |
| `#/tx?type=&accountId=&tagIds=&partyId=&currency=&category=&q=&from=&to=&page=` | 流水（筛选与翻页随链接走） |
| `#/fx?period=month\|3m\|year\|all` | 汇兑 |
| `#/installments` | 分期（**模块可关停**，关停时退总览） |
| `#/depreciations` | 折旧（资产成本分摊；**模块可关停**，关停时退总览） |
| `#/recurring` | 定期交易（**模块可关停**，关停时退总览） |
| `#/todo` | 待办提醒（**模块可关停**，关停时退总览） |
| `#/clouddrive` | 存储（文件浏览器，**原名「云存储」**；菜单 `lbl` 已改，路由 id 不变） |
| `#/wardrobe` | 电子衣柜（衣物 / 裤子 / 鞋子 + 季节标签；**模块可关停**，关停时退总览。⚠️ 标签页与筛选是内存态，暂不随链接走） |
| `#/assets` | 资产管理（家当登记 + 自定义分类目录；**模块可关停**，关停时退总览。⚠️ 标签页与筛选是内存态，暂不随链接走） |
| `#/account/<账号id>` | 账户详情（`hidden`，不进侧栏，入口是账户卡片本身） |
| `#/changelog` | 版本历史（`hidden`，不进侧栏；入口是设置 → 系统设置 → 「系统信息」卡片上的按钮。逐版本列出改了什么，数据源 = 后端 `core/changelog.py`） |
| `#/recon/<账号id>?on=<日期>` | 对账（`hidden`；对账属于某个账户，故账号 id 走子路径；`on` 为空=本期） |
| `#/ai_panel_<panelId>` | 分析报表（`hidden`；**多面板**：面板 id 由动态导航项给出；**模块可关停**，关停时退总览） |
| `#/settings/<标签>` | 设置（`bottom`，渲染进侧栏底部独立一组），标签见 `SETTINGS_TABS`（`journal` 另带 `?period=`） |

约定（改前端导航时务必遵守）：

- 导航统一走 `navTo(视图, {tab, recon})`；视图内的软状态（筛选 / 翻页 / 周期）变化后调 `syncRoute(true)`。
  **换页用 pushState、软状态用 replaceState**，不要直接写 `location.hash =`（会自己触发 `hashchange` 导致重复渲染）。
- 地址栏是真相源：`applyRoute()` 把 hash 解析回状态，非法值退回默认；`onRouteEvent` 同时挂 `popstate` 与 `hashchange`，靠 `ROUTE_HASH` 去重。
- 侧栏导航与设置标签渲染成 `<a href="#/...">`（可中键新标签、右键复制），左键在事件委托里 `preventDefault` 后交给路由。
- **侧栏顺序是数据不是代码**：主菜单可拖动排序，顺序存 `settings.navOrder`；渲染时「拖过的在前 +
  没拖过的按 `VIEWS` 声明顺序补在后」（新增视图不必回来重排）。「设置」标 `bottom: true`，
  渲染进侧栏底部的独立一组，不参与排序。
- **侧栏可折叠**：品牌区右侧有折叠按钮，点击后侧栏缩为 60px 只显示图标，折叠状态存 `settings.sidebarCollapsed`。
- **退役 / 合并掉的老地址必须留别名**：`VIEW_ALIASES` 把 `#/positions` 落到投资、`#/stats` 落到总览
  （统计页 2026-10-14 整页下线，后端 `/api/stats` 仍保留），`TAB_ALIASES` 把 `#/settings/users`
  落到「用户」（用户管理已并入用户资料）。少了这层映射，症状是「收藏突然跳到别的页面」且**不报错**。

---

## 工程结构

```
LedgerArk/
├── backend/     后端（FastAPI + SQLAlchemy，见上表）
├── frontend/    前端（纯静态渲染层，无业务计算）
├── data/        SQLite 数据库文件（永不入库）
└── docs/        本目录
    ├── README.md      ← 你在这里（总索引）
    ├── 架构/          已实施：为什么这样分层（+ 可视化架构图）
    ├── 核心/          已实施：账务内核与业务模型
    ├── 模块/          已实施：功能模块，一个模块一份
    └── 集成/          外部协议档案（WebDAV 实战 + 两份未接入的第三方 API）
```

> 📌 曾有第四层 `docs/待开发/`（未实施的设计稿）：**当前 0 篇、目录不存在**，
> 空目录 git 不跟踪。将来要放规划稿时按上面第四行的位置建目录，并在「待开发」一节补索引。

### 文档改动的两条硬规矩

1. **搬文件要顺手改三处**：本索引、根 `README.md` 的文档表、以及所有指向它的相对链接
   （`backend/**/README.md`、代码注释里的 `docs/xxx.md`）。
2. **文档里写死的数字不是自述，是被断言的对象** —— 改完跑
   `python backend/tests/check_doc_counts.py`，它把「文档声明」和「代码事实」两端对上，
   并且**禁止旧值回流**（脚本里的 `FORBIDDEN`：已经改对过的数再出现就报错）。
   `docs/待开发/`（未实施的设计稿）里的文档**不参与**该断言（不承诺与代码一致）。
   原 `docs/归档/` 整层已于 2026-10-05 移除。
   参与断言的是**下面这 17 个文件**（16 份 `.md` + 1 份 `.html`；
   本句一定对齐脚本的 docstring，改一处要改两处）：

   | # | 文档 | 为什么也要钉 |
   | --- | --- | --- |
   | 1–2 | 根 [`README.md`](../README.md)、[本索引](README.md) | 门面文档曾同时写着 42 与 44 个模块；本索引钉模块数与 e2e 断言数 |
   | 3 | [`架构/前后端架构图.html`](架构/前后端架构图.html) | **同一批数字的第三处抄写点**，此前因不在 `.md` 扫描范围内而烂得最久 |
   | 4–6 | `架构/{后端架构, 前端架构, 模块化架构}.md` | 功能层数 / store 计数 / 动作表 / 契约包数 / 设置标签数 |
   | 7–9 | `核心/{分类与账户统一模型, PWA 与离线策略, 核心账务系统}.md` | 分类预设数 / 视图数 / 核心六层行数与断言数 |
   | 10–11 | [`../frontend/README.md`](../frontend/README.md)、[`../backend/tests/README.md`](../backend/tests/README.md) | js 模块数 / 动作表 / store 计数；冒烟与 e2e 断言数 |
   | 12–17 | [`../backend/app/README.md`](../backend/app/README.md) + `../backend/app/{core, db, repositories, routers, services}/README.md` | app/ 目录数；`parse_date` / 表数 / 仓储数 / 接口路径与操作数 / 根科目数 |

   > ⚠️ **「17 个文件」不等于「全部 48 份文档都有人管」**。按「改代码后会不会有人替你报错」分三档：
   >
   > - **17 个进 `CHECKS`**（上表）—— 数字写错当场变红。
   > - **12 个只受 `FORBIDDEN` 保护、不进 `CHECKS`** —— 意思是「旧值回流会被拦，
   >   但没有任何人校对它的新数字」：`backend/README.md`、
   >   `backend/app/modules/recurring/README.md`、`docs/核心/README.md`、
   >   `docs/模块/{README, 投资模块, 个人记账模块, 分期模块, 折旧模块, 定期交易模块, 待办提醒模块, 分析报表模块, 电子衣柜模块}.md`。
   >   ⚠️ 后几份正是**同一批数字的第二、第三处抄写点**，最容易落单。
   > - **20 份零覆盖**（既不在 `CHECKS` 也不在 `FORBIDDEN`）—— 里的数字**只能靠人肉数**：
   >   `backend/alembic/README.md`、
   >   `backend/app/{domain, schemas}/README.md`、
   >   `backend/app/modules/{personal, investment, installment, depreciation, todo, ai_panel, wardrobe, assets}/README.md`、
   >   `docs/核心/{多用户, 标的与持仓模型, 记一笔附件功能设计, Cloudreve网盘API集成, WebDAV协议集成与附件内容去重, 多账本与企业级用户体系设计}.md`、
   >   `docs/模块/资产管理模块.md`、
   >   `docs/集成/{CloudDrive2_gRPC_API_Guide_zh-CN, Cloudreve_v4_API_聚合文档}.md`。
   >   **改完代码请顺手回读**；给某一份加断言（照 `CHECKS` 的写法三行）比事后满库找错更省。
   > - **按设计豁免的**：`docs/待开发/**`（未实施的设计稿，**目录当前不存在**）与已移除的 `docs/归档/**`。

   >🚨 **2026-10-08 新增第三类检查：`check_completeness()`（5 项）——「清单完整性」。**
   >
   > 上面两档都是围绕「**一个数字**对不对」设计的，于是它们**天然漏掉「清单少了一行」**：
   > 2026-10-08 审计时脚本 **255 项全绿**，而实际上
   > `repositories/README.md` 少登记 4 个仓储、`db/README.md` 少 6 张表、
   > `routers/README.md` 的文件清单少 3 个路由文件、`schemas/README.md` 少 24 个契约类。
   > **其中「仓储数 24」「28 张业务表」那两条计数断言当时照样通过** ——
   > 数字确实没错，**只是清单没列**。这是「计数对 ≠ 文档对」最干净的一个例子，
   > 也是本项目栽过的新跟头。
   >
   > 现在补了 5 项**不看数字、只看「有没有被提到」**的检查：仓储类 / 数据表名 /
   > 契约类 / 路由文件 / 功能模块目录，逐个拿到对应 README 里整词搜一遍。
   > 判据：**假装把某个文档删掉一行，脚本必须立刻变红** —— 已反向验证过。
   > ⚠️ 但它**只保证「每个东西都被提到」**，不保证「这段说明与实现一致」，后者仍要靠人读。
   >
   > 🚨 **同日再加两类检查（合计 7 项）**，都是被同一批漏项逼出来的：
   >
   > | 检查 | 项数 | 补的是什么 | 当天抓到的漏项 |
   > | --- | --- | --- | --- |
   > | `check_tree_line_counts()` | 3 | `核心账务系统.md` §二 目录树里**每个文件**的行数逐个与磁盘对；外加「树里不许有失效文件名」+「六层每个 `.py` 都必须列出」 | `config.py` 1014→945、`engine.py` 516→278、`dialects.py` 235→240、`attachments.py` 405→388、`database.py` 294→306，以及 **`version.py` 根本没列进树** |
   > | `check_action_shards()` | 4 | `frontend/README.md` 的动作分片清单：无重复行 / 无漏登记 / **清单之和 = 动作表总数** / 逐个条数与源码一致 | `assets.js 资产管理 12` **被连写两遍**（清单和 144，总数断言照样绿） |
   >
   > 两类都做过**反向验证**（改坏一个数 / 复制一行 ⇒ 脚本立刻变红）。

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
| 2. 连续两次功能性改动都没再打开它做对照 | ✅ 09-16 之后 13 天里 **6+ 次**前端改动（凭证 / 分期折旧 / 分析报表），文件 mtime 始终停在 09-16 |
| 3. `docs/**/*.md` 里不再有指向 `legacy/` 的说明 | ✅ **本节即那条判据的收尾** |

> ⚠️ **判据 1 的 137 是 2026-09-29 那天的快照，不是当前值**，且它的口径与文档别处的
> 「动作表 N 条」**不是一回事** —— 那是「模板里出现过的 `data-act` **去重值个数**」，
> 而动作表数（当前 **132**）是「`js/actions/*.js` 里注册的**处理函数键数**」。
> 两个数不相等是正常的：有些动作由模块自己处理（不进全局动作表），
> 也有同一动作在多个视图复用（去重后只算一次）。
> **要引用当前动作表条数请用 `frontend/README.md` 的那个数，别用这里的 137。**

> 判据 3 有个自指的尾巴，值得记下来：**只要文档还在解释它，它就"不能删"；而删掉它，
> 又必然要连这些解释一起删掉。** 所以这步只能一次做完 —— 删实体 + 删说明，
> 只留本节一个锚点（当年在文档漂移复查里「暂留」过一次，正是卡在这一条上；
> 那篇复查记录属 `docs/归档/`，整层已于 2026-10-05 移除，需要时从 git 历史取回）。
>
> 顺带修掉的旧错：原判据 1 写「≥ legacy 里 `[data-act]` 的去重项数」，但 `legacy/index.html`
> 里 `data-act` 出现 **0 次**（它只有 `data-accent` / `data-theme` / `data-wallpaper`），
> 按字面去那个文件里数会数到 0 —— `data-act` 实际全在 `app.js` 里。
