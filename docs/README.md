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
| **[`评估/`](评估/)** | **可行性 / 方案评估**（横向，带**写作日期**的决策备忘） | ⚠️ **不是现状说明书**：里面的「现状盘点」是**落笔那天**的快照，代码变了它不会自动跟。读的时候先看日期，再回代码核对 |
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
| [架构/新增模块清单.md](架构/新增模块清单.md) | **新增一个功能模块的落点 checklist**：后端 ≥6 处中心文件 + 数据层 8~11 处 + 前端 5 文件 7~9 处 + 文档/护栏同步点，标明哪些漏改会被机器拦住、哪些只能靠人 |
| [../backend/README.md](../backend/README.md) | 后端运行手册：启动、配置、测试、数据安全 |

## 工程与规范（仓库根）

| 文档 | 内容 |
| --- | --- |
| [../coding-standards.md](../coding-standards.md) | **编码规范（工程级法则）**：功能分层（Controller / Service / Repository / Domain）、扩展点与抽象、DRY / 单一真相源、API 与 Schema 防腐、事务与一致性、禁止清单 |
| [../system-architecture.md](../system-architecture.md) | **系统架构 · 增量重算 + 企业账本月末结账 / 反结账**：增量重算基线（触发、影响范围、快照、段重放、一致性校验、失败回退）+ 月末结账 §13（入口可见性与权限、账期顺序、预览 / 结账一致性、封存覆盖矩阵、反结账重算、审计、API / Schema 契约）。§13 已落地，代码入口见 `backend/app/services/closing.py` 与 `frontend/js/views/closings.js` |
| [../增量重算任务拆解.md](../增量重算任务拆解.md) | **任务拆解（交付 SDE）**：依赖顺序 + 每个任务的**可验证完成标准**。已随 NIH-111 落地 |
| [../月末结账任务拆解.md](../月末结账任务拆解.md) | **月末结账 / 反结账任务拆解（交付 SDE）**：T1–T9 依赖顺序、封存旁路矩阵、AC-1…AC-8 覆盖与 DoD。已随 NIH-118 落地，验收证据见任务交付摘要 |
| [../ai编码规范.md](../ai编码规范.md) | 面向 AI 编码代理的仓库级守则：机器护栏（`check_doc_counts` / `lint-imports` / 测试分层）与已发生事故的清单 |

## 核心（`核心/`）

| 文档 | 内容 |
| --- | --- |
| [核心/README.md](核心/README.md) | 核心层总览：与模块层的边界、判据唯一出口清单、按角色的阅读路径 |
| [核心/核心账务系统.md](核心/核心账务系统.md) | **账务内核**：六层与规模、**金额/汇率/数量三套缩放**、**账户判据**、**余额与价值的两个口径**、**复式记账引擎**、**成本结转四条口径**、**月末结账两条不可动摇的口径**、事务提交时机 |
| [核心/分类与账户统一模型.md](核心/分类与账户统一模型.md) | **分类 = 账户**（5 类科目）、备抵科目、复式记账、月末结账 |
| [核心/多用户.md](核心/多用户.md) | **多用户**：JWT 认证 + `user_id` 行级隔离 + per-user 播种 + 表级联清单 |
| [核心/多账本与企业级用户体系设计.md](核心/多账本与企业级用户体系设计.md) | **多账本**：账本 / 组织 / 成员三层模型、`ledger_id` 隔离边界、17 表加列与五种作用域判定 |
| [核心/操作日志.md](核心/操作日志.md) | **操作日志（审计）**：谁动了哪一条数据 —— 中间件自动留痕（三道闸）、动作 12 种 × 资源 35 种的词汇表、日志表两个「刻意不」、**日志页只看当前账本**（接口仍保留 `mine`/`ledger`/`all` 三档）、**已知边界** |
| [核心/MCP 接入.md](<核心/MCP 接入.md>) | **MCP 接入（多客户端）**：让 DeepSeek Harness / Claude Code / Cursor / VS Code·Copilot / Codex CLI / Gemini CLI 等 MCP 客户端用**同一套用户凭证**读账本 —— `/api/mcp`（Streamable HTTP，后端自身提供）、Bearer 既收 `lat_` 个人 API Token 也收登录 JWT、`X-Ledger-Id` 选账本（缺省默认账本 / 越权 403）、**工具面以 `tools/list` 为唯一真相源**（不抄清单）、撤销 API Token 即断开、写工具只有一个、**MCP 调用不进操作日志**；另含**协议兼容面**（四个旧版本原样回显 / `Accept` 406 门槛）与**经反向代理部署**（长连 SSE 的 `X-Accel-Buffering` + 超时） |
| [核心/标的与持仓模型.md](核心/标的与持仓模型.md) | 统一标的 / 持仓模型 |
| [核心/PWA 与离线策略.md](核心/PWA 与离线策略.md) | 应用清单 / Service Worker 缓存纪律 / 图标生成 / 离线边界 |
| [核心/记一笔附件功能设计.md](核心/记一笔附件功能设计.md) | 附件机制设计（方案 A：统一后端中转）与上传链路；含 2026-10-08 随 Cloudreve 移除的历史设计段落 |
| [核心/WebDAV协议集成与附件内容去重.md](核心/WebDAV协议集成与附件内容去重.md) | **WebDAV 协议适配**（RFC 4918 全套方法、Basic Auth、file_key 相对路径、预览流式代理、云盘管理页）+ **附件内容去重**（SHA-256 内容寻址：同内容只物理存一份、多记录引用、存量回填脚本） |
| [核心/Cloudreve网盘API集成.md](核心/Cloudreve网盘API集成.md) | Cloudreve v4 接口契约、鉴权、出网代理踩坑 —— **历史存档**：适配器已于 2026-10-08 移除，代码里已无对应实现 |
| [核心/系统更新机制.md](核心/系统更新机制.md) | **系统更新**：应用内「检测更新 / 一键更新」两个接口、更新流程（git pull → pip install → 重启）、三种部署形态能不能用、Docker 绑定挂载模式的 4 处改动与两个坑、两条更新路径、安全考量、故障排查 |

## 过程留档（`docs/` 根下）

带日期的**过程记录** —— 与 `评估/` 同一性质：写的是**那一天看到的样子**，不承诺与代码一致。

| 文档 | 内容 |
| --- | --- |
| [测试修复记录.md](测试修复记录.md) | **测试套件预存问题修复记录 · 2026-10-19**：smoke 语法错误 / per-ledger 模块开关缺口 / `check_doc_counts.py` 前缀遗漏 bug / `phase3_verify.py` 删除等。📌 **正文数字是 2026-10-19 的实测快照，不随代码更新**；现值以各 README 与 `backend/tests/check_doc_counts.py` 为准 |

> 它和 `评估/` 一样**不进** `check_doc_counts.py` 的 `CHECKS`：拿今天的尺子去钉一份过程快照，
> 只会逼着人把「当时的盘子」改成「现在的盘子」，反而丢掉过程上下文。

## 评估（`评估/`）

**可行性分析与方案评估** —— 与前三层性质不同：它们回答的是「**要不要做 / 怎么做**」，
不是「现在是什么」。每份都在正文里写明了**写作日期**。

| 文档 | 评估什么 |
| --- | --- |
| [评估/前端引入Vue可行性分析.md](评估/前端引入Vue可行性分析.md) | 要不要从原生 ESM 换成 Vue。⚠️ §一「现状盘点」是**落笔那天**的快照（视图 / 模块 / 行数 / e2e 断言数），**会随代码变旧**，引用前先回代码核对 |
| [评估/后端引入全局缓存机制可行性分析.md](评估/后端引入全局缓存机制可行性分析.md) | 后端要不要引入全局缓存层 |
| [评估/图片缓存与本地同步方案评估.md](评估/图片缓存与本地同步方案评估.md) | 附件图片的三层缓存（HTTP / 后端磁盘 / SW）与本地同步 —— **已分 P0–P2 落地**，落地结果见 [`核心/PWA 与离线策略.md`](核心/PWA 与离线策略.md) 与 [`backend/app/services/README.md`](../backend/app/services/README.md) 的 `attachment_cache.py` 行 |
| [评估/AI能力分层重构方案评估.md](评估/AI能力分层重构方案评估.md) | 把 AI 能力从 `reports` 模块下沉到核心层（**方案评估，未实施**） |
| [评估/AI能力下沉核心层可行性分析.md](评估/AI能力下沉核心层可行性分析.md) | 上一条的前置可行性分析（**未实施**） |

> ⚠️ **这一层不承诺与代码一致**：它是决策过程的留档，写的是「当时看到的样子 + 当时的结论」。
> 所以它**不进** `check_doc_counts.py` 的 `CHECKS`（有两份进了 `FORBIDDEN`，只防旧值回流，
> 不校对新数字）—— 引用其中的数字前请回代码实测。
> 落地后的「现在是什么」由 [`架构/`](架构/) / [`核心/`](核心/) / [`模块/`](模块/) 三层承接。

> 📌 **原 `docs/集成/` 整层已于 2026-10-14 移除**（`0d5b239`，两份第三方 API 原文聚合共 18514 行）。
> 它们是**别人家的接口手册**，不是本项目的设计文档，也不承诺与代码一致。
> WebDAV 那份是本项目自己的实现，早已并入
> [`核心/WebDAV协议集成与附件内容去重.md`](核心/WebDAV协议集成与附件内容去重.md)；
> Cloudreve 适配器本身已于 2026-10-08 移除，其接口契约作为历史存档留在
> [`核心/Cloudreve网盘API集成.md`](核心/Cloudreve网盘API集成.md)。
> 需要那两份第三方手册时从 git 历史取回：`git show 0d5b239^:docs/集成/`。

## 功能模块（`模块/`，一个模块一份）

| 文档 | 模块 | 内容 |
| --- | --- | --- |
| [模块/README.md](模块/README.md) | — | 模块层总览：13 个模块清单（2 常驻 + 10 可关停 + 1 系统级）、关系图、三条硬约束、关停四道闸、接口口径对照 |
| [模块/个人记账模块.md](模块/个人记账模块.md) | `personal`（常驻） | 分类树与目录常量、统计聚合（含**两个口径与那条恒等式**）、账单周期对账（**三条口径**）、读模型、播种防覆盖判据的演进 |
| [模块/投资模块.md](模块/投资模块.md) | `investment` | **范围解析**、**资金流分类表**、**恒等式自校验**、三种收益率（XIRR 两个防御分支）、聚合接口与明细表子路径 |
| [模块/分期模块.md](模块/分期模块.md) | `installment` | 三个专属写操作逐步实现、**「先下沉共用再各搬专属」的顺序**、排期算法与尾期兜底、加域标签坑 |
| [模块/折旧模块.md](模块/折旧模块.md) | `depreciation` | 与分期的**唯一差别在记账腿**（备抵科目）、计提一期七步、备抵科目骨架 |
| [模块/定期交易模块.md](模块/定期交易模块.md) | `recurring` | 排期引擎抽象（`ScheduleContext` 协议）、APScheduler 调度、三类计划、状态机与执行语义 |
| [模块/待办提醒模块.md](模块/待办提醒模块.md) | `todo` | 任务状态机、**三类规则评估**、`dedup_key` 去重口径、站内信 + Bark 推送、调度器三 job、**11 条实测出的已知问题**（② ③ ⑥ 已修复） |
| [模块/报表中心模块.md](模块/报表中心模块.md) | `reports` | 纯 BI 报表（2026-10-20 由 ai_panel 更名并去 AI 化）、**协议+注入**、Widget 有限枚举、双布局分盘 |
| [模块/电子衣柜模块.md](模块/电子衣柜模块.md) | `wardrobe` | 槽位五分（上装 / 下装 / 外套 / 鞋子 / 配饰）+ 自建类型目录 + 四季标签 + 搭配、存储「电子衣柜」目录（附件 `refType='wardrobe'`）、**与账本数据三重脱钩**、金额口径 |
| [模块/资产管理模块.md](模块/资产管理模块.md) | `assets` | 家当登记 + **可自定义分类目录**（`asset_categories` / `asset_items`）+ 附件分组 + **只读**关联流水与关联规则 + 回收站、存储「资产管理」目录（附件 `refType='asset'`）、**从不写账本**（只记购入价、不做估值折旧） |
| [模块/收入分摊模块.md](模块/收入分摊模块.md) | `income_share` | 一次性收款按期摊销（**合同负债过渡**）：收款即挂账不确认收入、每期自动生成摊销凭证（借合同负债 / 贷收入）、**提前终止 + 可选退款**、期数明细含**每期凭证编号** |
| [模块/财务报表模块.md](模块/财务报表模块.md) | `financial_statements` | **企业专属 · 系统级**（不可禁用）：资产负债表（资产 = 负债 + 权益）+ 利润表（收入 − 支出 = 净利润），只读不写、余额回核心层取、资产按市值 / 备抵科目作减项 / 未实现损益单列 |
| [模块/企业记账模块.md](模块/企业记账模块.md) | `enterprise`（常驻） | 企业账本的科目表种子与**借贷记账凭证**（`/api/vouchers`，2 路径 / 3 操作）：凭证头 = 一条 `type="voucher"` 流水、行在 `lines` 子表；个人账本记凭证 400 |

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
| ⑧–⑲ 功能模块层 `modules/*/` | [personal](../backend/app/modules/personal/README.md) / [enterprise](../backend/app/modules/enterprise/README.md) / [investment](../backend/app/modules/investment/README.md) / [installment](../backend/app/modules/installment/README.md) / [depreciation](../backend/app/modules/depreciation/README.md) / [recurring](../backend/app/modules/recurring/README.md) / [income_share](../backend/app/modules/income_share/README.md) / [todo](../backend/app/modules/todo/README.md) / [reports](../backend/app/modules/reports/README.md) / [wardrobe](../backend/app/modules/wardrobe/README.md) / [assets](../backend/app/modules/assets/README.md) / [financial_statements](../backend/app/modules/financial_statements/README.md) |
| 数据库版本控制 `alembic/` | [backend/alembic/README.md](../backend/alembic/README.md) |
| 测试 `tests/` | [backend/tests/README.md](../backend/tests/README.md) |
| 前端 | [frontend/README.md](../frontend/README.md) |
| 部署 `deploy/` | [deploy/README.md](../deploy/README.md) |

> ⑧–⑲ 是**唯一不在核心分层序列里**的一层：功能模块层。它只承载「某个业务场景」才有语义的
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
>   [`模块/报表中心模块.md`](模块/报表中心模块.md)；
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
（端口取 `config/config.yaml` 的 `server.port`，模板默认 **8000**；本项目开发统一用
`python run.py --port 8877`，见 [backend/README.md](../backend/README.md)，所以文档里多以 8877 举例。）

---

## 前端

前端是**纯渲染层**，无构建步骤（浏览器原生 ES Module），由后端按 `server.serve_static` 同源托管。

原来是一个 2598 行的 `js/app.js`，**已按层拆分**为 `js/{core,ui,views,forms}/` + `registry.js` /
`actions.js` / `app.js`（141 个模块，依赖方向 `app → registry/actions → views → forms → ui → core`）。
细节与「加视图 / 加动作改哪里」见 [../frontend/README.md](../frontend/README.md)。

| 文档 | 内容 |
| --- | --- |
| [../frontend/README.md](../frontend/README.md) | 前端分层结构、依赖方向、状态收口、加视图/加动作的位置、怎么跑测试 |
| [架构/前端架构.md](架构/前端架构.md) | 前端分层架构说明 |

前端渲染冒烟：`python frontend/tests/e2e_test.py`（无头 Chrome + CDP，**513 项断言**；自起临时后端 + 临时库 + 独立端口）。
最后一段会**真的把后端进程杀掉**再刷新，验「离线外壳」是否还能自举 —— 用 CDP 模拟断网骗不过
Service Worker 自己发的请求，那样写出来的是假测试。

### 页面路由（hash 子链接）

每个视图都有自己的地址，刷新 / 收藏 / 粘贴链接都会停在同一页（含视图内状态）：
下表按 `frontend/js/core/catalog.js` 的 `VIEWS` 声明顺序列出**全部 27 项**
（18 项进侧栏 + 3 项 `bottom`（API 测试 / MCP 配置 / 设置）+ 6 项 `hidden`（含 AI 全屏聊天页 `ai_chat`）；报表中心虽在 `VIEWS` 里标 `hidden`，
它的侧栏入口由 `registry.js` 按面板**动态生成**。进侧栏的 18 项还会**按账本类型过滤** ——
负债管理 / 电子衣柜仅个人账本，收入分摊 / 财务报表仅企业账本 —— 所以个人账本实际渲染
**16 个固定项 + 报表中心动态项 = 17 项**）。

| 子链接 | 页面 |
| --- | --- |
| `#/dashboard` | 总览 |
| `#/accounts` | 账户管理（菜单名；**只列资金账户**，持仓科目不在其中） |
| `#/investment/<子标签>` | 证券投资（**取代原「持仓」页**）：按设置里选中的分组圈定范围，七个子标签 = 持仓数据 / 现金 / 投资分析 / 收益率统计 / 年度分析 / 已实现损益 / 待实现损益。`#/positions` 是它的旧地址，由 `VIEW_ALIASES` 归一过来；**模块可关停**，关停时退总览 |
| `#/tx?type=&accountId=&tagIds=&partyId=&currency=&category=&q=&from=&to=&userId=&page=` | 流水明细（筛选与翻页随链接走） |
| `#/fx?period=month\|3m\|year\|all` | 汇兑损益 |
| `#/liabilities` | **负债管理**（**仅个人账本渲染**）：「我欠谁多少钱」—— 把经过负债科目的往来转账按交易对象归组成 `借入合计 − 已还合计 = 当前欠款`。**不是可关停模块**（它读核心流水，没有「关掉」的语义） |
| `#/recon/<账号id>?on=<日期>` | 对账（`hidden`；对账属于某个账户，故账号 id 走子路径；`on` 为空=本期） |
| `#/account/<账号id>` | 账户详情（`hidden`，不进侧栏，入口是账户卡片本身） |
| `#/changelog` | 版本历史（`hidden`，不进侧栏；入口是设置 → 系统设置 → 「系统信息」卡片上的按钮。逐版本列出改了什么，数据源 = 后端 `core/changelog.py`） |
| `#/installments` | 分期交易（**模块可关停**，关停时退总览） |
| `#/depreciations` | 资产折旧（资产成本分摊；**模块可关停**，关停时退总览） |
| `#/recurring` | 定期交易（**模块可关停**，关停时退总览） |
| `#/todo` | 待办提醒（**模块可关停**，关停时退总览） |
| `#/reports_<panelId>` | 报表中心（`hidden`；**多面板**：面板 id 由动态导航项给出；**模块可关停**，关停时退总览；ai_panel 时代的老前缀自动归一） |
| `#/income_share` | 收入分摊（**模块可关停**，关停时退总览；**仅企业 / 团队账本渲染**） |
| `#/clouddrive` | 附件存储（文件浏览器，**原名「云存储」**；菜单 `lbl` 已改，路由 id 不变） |
| `#/wardrobe` | 电子衣柜（衣物槽位五分 + 季节标签；**模块可关停**，关停时退总览；**仅个人账本渲染**。⚠️ 标签页与筛选是内存态，暂不随链接走） |
| `#/assets`、`#/assets/<资产id>`、`#/assets/settings?tab=categories\|trash` | 资产管理（家当登记 + 自定义分类目录；**模块可关停**，关停时退总览）。子页与「分类设置 / 资产回收站」标签**随链接走**（`ASSET_CTX` / `ASSET_ADMIN_TAB` 由 `VIEW_ROUTES.assets` 编解码）；⚠️ 列表筛选与折叠态仍是内存态 |
| `#/audit?action=&targetType=&userId=&q=&from=&to=&page=` | 操作日志（**不是**可关停模块；页面锁定当前账本，筛选与翻页随链接走） |
| `#/journal?period=month\|3m\|year\|all` | **凭证明细**（2026-10-17 从设置页标签提升为一级菜单；老地址 `#/settings/journal?period=…` 自动重定向过来） |
| `#/trial_balance` | **试算平衡**（同为 2026-10-17 提升的一级菜单；全账借贷合计与余额） |
| `#/financial_statements?period=month\|3m\|year\|all` | **财务报表**（**仅企业 / 团队账本**：资产负债表 + 利润表；只读不写、**系统级模块不可禁用**，个人账本 404） |
| `#/trash` | 回收站（`hidden`，不进侧栏；入口是凭证明细页内的回收站图标；老地址 `#/settings/trash` 自动重定向过来） |
| `#/ai_chat` | **AI 助手全屏聊天页**（`hidden`，不进侧栏；入口是 AI 弹窗头部的「全屏」按钮，`#ai-fullscreen`）：左栏历史会话列表（切换 / 删除 / 清空）+ 右栏消息与输入，与弹窗共用 `core/ai-assistant.js` 的**模块级单例控制器**。**模块可关停**，关停时退总览 |
| `#/settings/<标签>` | 设置（`bottom`，渲染进侧栏底部独立一组），标签见 `SETTINGS_TABS`（**现 8 个**；`journal` / `trash` 已提升为独立视图，`ai` 已移至模块管理弹窗，由 `VIEW_ROUTES.settings` 的 decode 重定向出去） |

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
  （统计页 2026-10-14 整页下线，后端 `/api/stats` 仍保留）、`#/ai_panel` 落到报表中心（更名），
  面板前缀 `#/ai_panel_<id>` → `#/reports_<id>`；`TAB_ALIASES` 把 `#/settings/users` 落到「用户」
  （用户管理已并入用户资料）、`#/settings/{data,database}` 落到系统设置、
  `#/settings/{investment,ai_panel,reports}` 落到模块管理；`VIEW_ROUTES.settings` 的 decode 另把
  `#/settings/journal` / `#/settings/trash` 重定向到 `#/journal` / `#/trash`（2026-10-17 提升为一级菜单）。
  少了这层映射，症状是「收藏突然跳到别的页面」且**不报错**。

---

## 工程结构

```
LedgerArk/
├── backend/     后端（FastAPI + SQLAlchemy，见上表）
├── frontend/    前端（纯静态渲染层，无业务计算）
├── config/      配置（`config.yaml` 本机真实值 + `config.example.yaml` 模板）
├── data/        SQLite 数据库文件（永不入库）
├── deploy/      部署样例（nginx 反代配置 + 上线手册）
└── docs/        本目录
    ├── README.md      ← 你在这里（总索引）
    ├── 架构/          已实施：为什么这样分层（+ 可视化架构图）
    ├── 核心/          已实施：账务内核与业务模型
    ├── 模块/          已实施：功能模块，一个模块一份
    └── 评估/          可行性 / 方案评估（带写作日期，不承诺与代码一致）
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
   参与断言的是**下面这 18 个文件**（17 份 `.md` + 1 份 `.html`；
   本句一定对齐脚本的 docstring，改一处要改两处）：

   | # | 文档 | 为什么也要钉 |
   | --- | --- | --- |
   | 1–2 | 根 [`README.md`](../README.md)、[本索引](README.md) | 门面文档曾同时写着 42 与 44 个模块；本索引钉模块数与 e2e 断言数 |
   | 3 | [`架构/前后端架构图.html`](架构/前后端架构图.html) | **同一批数字的第三处抄写点**，此前因不在 `.md` 扫描范围内而烂得最久 |
   | 4–6 | `架构/{后端架构, 前端架构, 模块化架构}.md` | 功能层数 / store 计数 / 动作表 / 契约包数 / 设置标签数 |
   | 7–9 | `核心/{分类与账户统一模型, PWA 与离线策略, 核心账务系统}.md` | 分类预设数 / 视图数 / 核心六层行数与断言数 |
   | 10–11 | [`../frontend/README.md`](../frontend/README.md)、[`../backend/tests/README.md`](../backend/tests/README.md) | js 模块数 / 动作表 / store 计数；冒烟与 e2e 断言数 |
   | 12–17 | [`../backend/app/README.md`](../backend/app/README.md) + `../backend/app/{core, db, repositories, routers, services}/README.md` | app/ 目录数；`parse_date` / 表数 / 仓储数 / 接口路径与操作数 / 根科目数 |
   | 18 | [`模块/README.md`](模块/README.md) | **功能模块数 / 可关停模块数 / 接口口径对照表**（2026-10-15 补：`income_share` 落地时这几个数在全库漂了几周，而脚本当时 415 项全绿 —— 尤其是那张接口表，连 `installment` 都停在 5/8、`income_share` 整行缺失，而全站 160/232 一直是对的） |

   > ⚠️ **「18 个文件」不等于「全部 73 份文档都有人管」**。按「改代码后会不会有人替你报错」分三档
   > （三档之和 = 版本库跟踪的 **73** 份 `.md`/`.html`，不含非文档的 `frontend/index.html`；
   > 📌 **2026-11-06 实测重算**（按下方算法逐份重数）：三档为 18 + 22 + 33 = **73**。
   > 相对上一版（18 + 20 + 28 = 66）的差额来自两类：① **本次新增的三件套**
   > `system-architecture.md` / `coding-standards.md` / `增量重算任务拆解.md` 全落零覆盖；
   > ② **此前遗留的漏统计** `ai编码规范.md` 与 `frontend-mobile/{index.html, ai编码规范.md}`
   > （早于上一次重算入库，一直没进任何一档），本次一并纠正。
   > 📌 **2026-10-21 实测重算** —— 含与本轮同一提交入库的 [`核心/MCP 接入.md`](<核心/MCP 接入.md>)；
   > 入库前实测为 **64** = 18 + 20 + 26。与上一版（**62** / 24）相比，多出来的三份是
   > `backend/app/modules/ai_assistant/README.md` 与 [`架构/新增模块清单.md`](架构/新增模块清单.md)
   > （这两份早已入库，只是没进下面那张零覆盖清单），以及本文档自身。
   > 算法：把 `check_doc_counts.py` 里 `CHECKS` 的 `doc_single(...)` 文档参数、
   > `FORBIDDEN` 条目的目标文件各取一个集合，再与 `git ls-files '*.md' '*.html'` 求差。
   > 📌 历史：`backend/app/modules/{enterprise, financial_statements}/README.md` 两份补入时，
   > 总数从 60 推到 62）：
   >
   > - **18 个进 `CHECKS`**（上表）—— 数字写错当场变红。
   > - **22 个只受 `FORBIDDEN` 保护、不进 `CHECKS`** —— 意思是「旧值回流会被拦，
   >   但没有任何人校对它的新数字」：`backend/README.md`、
   >   `backend/app/{domain, schemas}/README.md`、
   >   `backend/app/modules/{reports, income_share, recurring, wardrobe}/README.md`、
   >   `docs/核心/README.md`、
   >   `docs/模块/{投资模块, 个人记账模块, 分期模块, 折旧模块, 定期交易模块, 待办提醒模块, 报表中心模块, 电子衣柜模块, 资产管理模块}.md`、
   >   `docs/评估/{前端引入Vue可行性分析, 后端引入全局缓存机制可行性分析}.md`、
   >   `frontend/vendor/README.md`。
   >   ⚠️ 后几份正是**同一批数字的第二、第三处抄写点**，最容易落单。
   > - **33 份零覆盖**（既不在 `CHECKS` 也不在 `FORBIDDEN`）—— 里的数字**只能靠人肉数**：
   >   `backend/alembic/README.md`、
   >   `backend/app/modules/{ai_assistant, personal, investment, installment, depreciation, todo, assets, enterprise, financial_statements}/README.md`、
   >   `deploy/README.md`、
   >   `docs/架构/新增模块清单.md`、
   >   `docs/核心/{MCP 接入, 多用户, 标的与持仓模型, 记一笔附件功能设计, 多账本与企业级用户体系设计, 操作日志, Cloudreve网盘API集成, WebDAV协议集成与附件内容去重, 系统更新机制}.md`、
   >   `docs/模块/{收入分摊模块, 财务报表模块, 企业记账模块}.md`、`docs/测试修复记录.md`、
   >   `docs/评估/{AI能力下沉核心层可行性分析, AI能力分层重构方案评估, 图片缓存与本地同步方案评估}.md`、
   >   **2026-11-06 新增**：`system-architecture.md`、`coding-standards.md`、`增量重算任务拆解.md`。
   >   **改完代码请顺手回读**；给某一份加断言（照 `CHECKS` 的写法三行）比事后满库找错更省。
   >   📌 **评估层的三份零覆盖是有意为之**：它们是**带写作日期的决策备忘**，不承诺与代码一致，
   >   给它们钉计数只会逼着人把「当时的盘子」改成「现在的盘子」，反而丢掉决策上下文。
   >   📌 `docs/测试修复记录.md` 也是**带日期的过程留档**（2026-10-19），与评估层同一性质：
   >   正文里的断言数 / 接口数都是**那天的快照**，不随代码更新，读时先看日期。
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
> 🚨 **2026-10-20 再加一类（3 项）——「模块树清单」**，被当天自检抓到的一批漂移逼出来的：
>
> | 检查 | 项数 | 补的是什么 | 当天抓到的漏项 |
> | --- | --- | --- | --- |
> | `check_module_tree()` | 3 | `模块化架构.md` §一 目录树与 §7 表格里每个 `modules/**/*.py` 必须与磁盘**正反两向**都对得上（文档有、磁盘无 ⇒ 红；磁盘有、树里没 ⇒ 也红） | ① 文档把 `modules/reports/domain/prompts.py` 与 `modules/reports/services/llm.py` 当**现存文件**（已随当天「去 AI 化」删除）—— 照它找符号的人会扑空；② `modules/personal/domain/liabilities.py` 真实存在却**没进树**。而当天那次「全库文档与代码对齐」提交**没发现**这两类，因为原护栏 `check_tree_line_counts()` **只管核心六层，`modules/` 一个字都不管** |
>
> 这一类也做过**反向验证**：拿 HEAD 里带漂移的那份旧文档跑 ⇒ 3 项当场变红。

> 🚨 **2026-10-21 补一类不同性质的检查：「文档侧语义护栏」**（在 `backend/tests/module_settings_test.py` §5，
> 不在本脚本里 —— 它扫的是**全仓文本**而不是某一个文档的计数）。
> 起因：模块设置从用户级 `settings` 搬到账本级 `ledger_settings` 之后，
> **`check_doc_counts.py` 455 项全绿**，而手工反查仍抓出 **14 处**过时文档 ——
> 全是「这一列住在哪张表」这类**叙述性事实**。原有护栏只管**计数**与**清单完整性**，
> 对语义无能为力（这正是本节开头那句「只保证每个东西都被提到，不保证说明与实现一致」）。
> 现在那条盲区已机器化：凡把模块键说成住在用户级 `settings` ⇒ 报错，
> 豁免只有两种且**必须本行可见**（迁移目录 = 历史快照；或本行写明「账本级 / 迁移搬走」）。
> ⚠️ **豁免刻意不放宽到相邻行** —— 实测放宽到 ±1 行时，注入一条真违规会被误放行
> （护栏**没牙齿**）；收紧到本行后「注入即报错、全库零假阳性」两个方向都验证过。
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
| 2. 连续两次功能性改动都没再打开它做对照 | ✅ 09-16 之后 13 天里 **6+ 次**前端改动（凭证 / 分期折旧 / 报表中心），文件 mtime 始终停在 09-16 |
| 3. `docs/**/*.md` 里不再有指向 `legacy/` 的说明 | ✅ **本节即那条判据的收尾** |

> ⚠️ **判据 1 的 137 是 2026-09-29 那天的快照，不是当前值**，且它的口径与文档别处的
> 「动作表 N 条」**不是一回事** —— 那是「模板里出现过的 `data-act` **去重值个数**」，
> 而动作表数（当前 **158**）是「`js/actions/*.js` 里注册的**处理函数键数**」。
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
