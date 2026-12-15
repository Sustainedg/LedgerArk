# 接口层 · routers

> **HTTP 边界**：收参数 → 调服务 → 包响应。
> 这一层应当**薄到可以一眼看完**——任何超过几行的逻辑都说明它放错层了。

---

## 职责边界

**做**
- 声明路由路径、方法、状态码、Swagger 摘要
- 用 `Depends(get_repos)` 拿仓储，用 Pydantic 模型接参
- 调用 `services` 的函数
- 少数"纯读取无需编排"的接口直接查仓储并调 serializer

**不做**
- 业务校验（→ `services`）
- 金额换算（→ `domain`）
- try/except 包异常（`RepositoryError` / `NotFound` 由 `main.py` 统一处理）

---

## 文件清单

| 文件 | 导出 | 前缀 / 标签 |
| --- | --- | --- |
| `meta.py` | `router` | `/api` · meta |
| `state.py` | `router` | `/api/state` · state |
| `accounts.py` | `router` | `/api/accounts` · accounts |
| `transactions.py` | `router` | `/api/transactions` · transactions |
| `vouchers.py` | `router` | `/api/vouchers` · vouchers（**借贷记账凭证（企业模块）**,共 **2 条路径 / 3 个操作**。**仅企业 / 团队账本可用**。服务层在 `modules/enterprise/services/vouchers`） |
| `invoices.py` | `router` | `/api/invoices` · invoices（**发票管理（企业模块）**：`GET` 列表 + `POST` 录入 + `GET` 详情 + `PATCH` 编辑 + `DELETE` 删除（软删），共 **2 条路径 / 5 个操作**。销项 / 进项 / 费用小票，金额三段式；**仅企业 / 团队账本可用**（个人 400）。服务层在 `modules/enterprise/services/invoices`） |
| `installment.py` | `router` | `/api/installments` · installments（**分期模块**：计划 CRUD 6 + 校准口径 2 + 单期改金额 2 + 还本付息 / 结清 / 启停 3，共 **7 条路径 / 12 个操作**。**可关停** —— `config.yaml` 的 `modules.installment`，经 `module_runtime` 注册） |
| `depreciation.py` | `router` | `/api/depreciations` · depreciations（**折旧摊销模块**，共 **4 条路径 / 7 个操作**。**可关停** —— `config.yaml` 的 `modules.depreciation`） |
| `recurring.py` | `router` | `/api/recurring` · recurring（**定期交易模块**：CRUD 5 + 切换 / 立即执行 / 跳过 3，共 **5 条路径 / 8 个操作**。**可关停** —— `config.yaml` 的 `modules.recurring`，经 `module_runtime` 注册） |
| `income_share.py` | `router` | `/api/income-share` · income_share（**收入分摊模块**：一次性收款按期摊销确认收入，共 **4 条路径 / 7 个操作**（聚合 / 详情 / 增改删 / 手动执行一期 / 提前终止）。**可关停** —— `config.yaml` 的 `modules.income_share`，经 `module_runtime` 注册） |
| `reconciliations.py` | `router` | `/api/reconciliations` · reconciliations |
| `taxonomy.py` | **`groups` / `tags` / `parties` / `currencies` / `instrument_kinds`**（5 个） | `/api/groups`、`/api/tags`、`/api/parties`、`/api/currencies`、`/api/instrument-kinds` |
| `settings_stats.py` | **`settings_router` / `analytics_router` / `closing_router`**（3 个） | `/api/settings`、`/api`（analytics）、`/api/closings` |
| `fx_rates.py` | `router` | `/api/fx-rates` · fx-rates |
| `journal.py` | `router` | `/api/journal` · journal（**只读**：试算平衡 + 凭证明细） |
| `financial_statements.py` | `router` | `/api/financial_statements` · financial_statements（**财务报表**：`GET /balance-sheet` 资产负债表 + `GET /income-statement` 利润表 + `GET /cash-flow` 现金流量表，共 **3 条路径 / 3 个操作**；**系统级模块**（不可关停），仅企业 / 团队账本可用（个人账本 404）。只读不写，余额与估值一律回 `services/balances.py` 取） |
| `database.py` | `router` | `/api/db` · database（**设置 · 系统设置**：切换驱动 / 试连 / 清除账本数据） |
| `modules.py` | `router` | `/api/modules` · modules（**设置 · 模块管理**：模块清单 + 启用 / 停用。⚠️ 与 `database.py` 相反 —— 它**本进程立刻生效**） |
| `positions.py` | `router` | `/api/positions` · positions（**只读**持仓读模型：数量 / 成本 / 市值 / 已实现与未实现损益） |
| `investment.py` | `router` | `/api/investment` · investment（**投资模块**读模型，共 **2 条路径 / 2 个操作**：`GET /api/investment` 聚合（**8 块**：范围 / 持仓 / 现金 / 分析 / 收益率 / 年度分析 / 已实现 / 待实现）+ `GET /api/investment/returns/series` 收益率明细（**必须按页取数**，明细逐日展开上千行，每行都要独立回放一次组合估值）；**可关停** —— `config.yaml` 的 `modules.investment=false` 时本路由**不注册**） |
| `reports.py` | `router` | `/api/reports` · reports（**报表中心**：读面板状态 / 面板增删改 / `PUT` + `DELETE /panels/{id}/layout` 存布局 / `PUT /panels/{id}/time_range` 设时间范围 / `POST /widget_data` 刷新单组件，共 **6 条路径 / 8 个操作**；**可关停** —— `modules.reports` 为假时不注册。⚠️ 它是**唯一在路由层实现 `DataResolver`** 的地方 —— 模块层不许 import 别的功能模块，取数靠注入，见 [modules/reports/README.md](../modules/reports/README.md)。2026-10-20 由 `ai_panel.py` 更名并去 AI 化（/chat 与组件池端点已删）） |
| `auth.py` | `router` | `/api/auth` · auth（**认证**：`setup-status` / `register` / `login` / `me`（GET + PUT）/ `avatar`。**与 `users.py` 一样直接 `session.execute()` 查 `User`** —— 账号本身不走仓储层的 `user_id` scope） |
| `users.py` | `router` | `/api/users` · users（**用户管理**：列表 / 建用户 / 禁启用 / 删除。**整组 `Depends(require_admin)`**，非管理员 403；删除是**级联硬删**该用户的全部 per-user 数据） |
| `attachments.py` | `router` | `/api/attachments` · attachments（**对象存储**，共 **16 条路径 / 17 个操作**：上传凭证 / 上传 / 元数据登记与改绑 / 预览 / 软删除 + **WebDAV 云盘文件浏览器** 7 条 drive 端点 + 存储配置、连通性测试与占用统计。⚠️ 附件走**后端中转**（方案 A）：浏览器把文件传到本路由，由 Provider 落盘 / PUT 到网盘，网盘凭据只存后端、不下发浏览器；`view` 在 `local` 下走 302、在 `webdav` 下走流式代理，前端始终拿不到文件内容。**核心路由**、**不可关停**） |
| `todo.py` | `router` | `/api/todo` · todo（**待办与提醒模块**：任务 8 + 通知 4 + 规则 7，共 **14 条路径 / 19 个操作**。**可关停** —— `config.yaml` 的 `modules.todo`，经 `module_runtime` 注册。服务层在 `modules/todo/services/`） |
| `wardrobe.py` | `router` | `/api/wardrobe` · wardrobe（**电子衣柜模块**（衣橱模型）：衣物 5 条 + 类型 4 条 + 搭配 5 条 + 设置 2 条 + 照片规格化 1 条，共 **9 条路径 / 18 个操作**。**可关停** —— `config.yaml` 的 `modules.wardrobe`。🚨 **与账本完全脱钩**：不进 `/api/tags`，删账本不删它；**不是资产** —— 不参与余额 / 净资产 / 试算平衡。服务层在 `modules/wardrobe/services/`） |
| `assets.py` | `router` | `/api/assets` · assets（**资产管理模块**：家当 6 + 分类 4 + 附件分组 4 + 换组 1 + 流水关联 3 + 关联规则 5 + 回收站 3，共 **15 条路径 / 26 个操作**。**可关停** —— `config.yaml` 的 `modules.assets`。🚨 **与账本完全脱钩**，与电子衣柜同理不产生流水；分类**可自定义**（真表非枚举）；附件分组归本模块、附件本体走核心接口。服务层在 `modules/assets/services/`） |
| `ai_assistant.py` | `router` | `/api/ai-assistant` · ai-assistant（**AI 助手模块**：会话 CRUD 4（列表 GET/DELETE + 单会话 GET/DELETE）+ 框架清单 1 + 连接测试 1 + `POST /chat`（**SSE 流式**），共 **5 条路径 / 7 个操作**。**可关停** —— `modules.ai_assistant` 为假时不注册（拿到 404 而非 500）。⚠️ 路由**只认框架注册表**（`modules/ai_assistant/services/frameworks.py`），不写死任何框架名；会话历史存账本级 `module_settings.ai_conversations`。见 [modules/ai_assistant/README.md](../modules/ai_assistant/README.md)） |
| `api_tokens.py` | `router` | `/api/auth/api-token` · auth（**个人 API Token**：`GET` 查询状态（含**明文找回**）/ `POST` 生成或重置 / `DELETE` 撤销，共 **1 条路径 / 3 个操作**。⚠️ 走 `require_admin`？不 —— 它按**当前登录用户**签发，`user_id` 取自令牌；除 SHA-256 哈希（鉴权唯一依据）外另存一份 Fernet **可逆密文**，故 `GET` 能再给出明文（`token` / `readable`；解不开时为 null，不 500），密文 `None` 时按未设置处理） |
| `ledgers.py` | `router` | `/api/ledgers` · ledgers（**多账本体系**：账本 CRUD 6 条 + 归档 / 级联删除 / 切换默认 3 条 + 成员管理 2 条（4 个操作）+ 增量重算诊断 2 条（全量重算 / 范围预览），共 **8 条路径 / 13 个操作**。**核心常驻、不可关停** —— 它是所有 per-ledger 表的隔离边界载体）。设计见 [`docs/核心/多账本与企业级用户体系设计.md`](../../../docs/核心/多账本与企业级用户体系设计.md) |
| `audit.py` | `router` | `/api/audit` · audit（**操作日志（审计）**，共 **2 条路径 / 2 个操作**：`GET /api/audit/logs` 列表 + `GET /api/audit/overview` 概览。🚨 **全库唯一一组「只有读、没有写」的路由** —— 日志由 `services/audit.py::AuditMiddleware` 在每次成功的写请求之后自动落库，应用层**不提供**写入端点（那等于允许伪造审计记录）。**没有任何「账本 id」查询参数**：账本一律取自令牌的 `default_ledger_id`，跨账本读取只经 `scope=all` 且由服务层用 `is_admin` 把关（**日志页不发 `scope`**，只走缺省的「当前账本」；另两档留给 `?scope=` 直连排查）。**核心常驻、不可关停** —— 审计是基础设施，关掉投资模块操作照样要被记下来） |
| `system.py` | `router` | `/api/system` · system（**系统更新**：`GET /check-update` 检测 GitHub 上有没有新版本（任何登录用户可调）+ `POST /update` 安装新版本（仅管理员）+ `POST /rollback` 回滚到旧版本（仅管理员），共 **3 条路径 / 3 个操作**。⚠️ **判据是 GitHub Release**：只有**发布出去的版本**才算更新，main 分支上的日常提交不触发（旧的「落后 N 个提交」口径会把每个开发中的提交都当成新版本推给用户）。更新流程：备份数据库 → 下载产物包（校验 SHA256）→ 安全解压到 `releases/<版本>/` → 原子切 `current` 指针 → `os.execv` 原地重启（**同 PID**，容器不退出）。**回滚本地优先、缺失则网络**：本地有旧版本目录就直接切指针（离线可用），本地没有才从 GitHub 下载。机制本体在 `core/selfupdate*.py`。⚠️ 与 `database.py` 分开 —— 后者讲「数据存在哪里」，本模块讲「代码本身怎么换新版本」） |

> ⚠️ `taxonomy.py` 与 `settings_stats.py` **没有 `router` 变量**，`main.py` 里必须逐个
> `include_router`，否则这些接口静默消失（不报错）。`settings_stats.py` 现在导出 **3 个**
> router（`settings_router` / `analytics_router` / `closing_router`），更容易漏其中一两个。

---

## 接口总览（路径 180 条 / 操作 261 个）

> 数字随代码变动：用 `python3 -c "from app.main import app; s=app.openapi()['paths']; print(len(s), sum(len([m for m in v if m in ('get','post','put','patch','delete')]) for v in s.values()))"`
> 复核，`app.routes` 不可靠（嵌套路由是 `_IncludedRouter`）。
> **最近复核：2026-12-15，实测 180 / 261**。这一段的**逐轮账**（每一行是当轮写进文档、
> 登记进 `check_doc_counts.py` 的那个数；其中 163 / 236 那一行是**修正**，见该行说明）：
>
> | 轮次 | 全站接口面 | 变量 |
> | --- | --- | --- |
> | 2026-10-17 基准 | 160 / 232 | —— |
> | 2026-10-18 | 162 / 234 | **财务报表模块**：新增 `routers/financial_statements.py` 的 2 条路径 / 2 个操作（`GET /balance-sheet`、`GET /income-statement`；**系统级模块**，不可关停）。该轮登记的期望值就是 162 / 234 |
> | 2026-10-19 | 163 / 236 | **计数口径修正**：该轮提交（`530f407 fix(tests)`）把期望值从 162 / 234 改成 163 / 236，而 `routers/modules.py` 只改 `changed` 语义、**没有新增端点** —— 即真实接口面一直是 163 / 236，上一行那个 162 / 234 登记小了 1 条路径 / 2 个操作 |
> | 2026-10-19 | 165 / 239 | **企业记账模块**：新增 `routers/vouchers.py` 的 2 条路径 / 3 个操作 —— `POST /api/vouchers`、`PATCH` / `DELETE /api/vouchers/{tx_id}`。凭证头是 `type="voucher"` 的流水，读取复用 `/api/transactions`，所以列表不新增路径 |
> | 2026-10-19 | 167 / 241 | **往来转账 + 负债管理页**：+2 条路径 / +2 个操作 |
> | 2026-10-20 | 164 / 238 | **报表中心化**：`ai_panel.py` → `reports.py` 去 AI 化，删 `/chat` 与两条组件池端点（−3 / −3） |
> | 2026-12-15 | 180 / 261 | **系统更新机制改版**：新增 `POST /api/system/rollback`（+1 路径 / +1 操作）。同轮的 `GET /api/system/check-update` 与 `POST /api/system/update` **路径与操作数不变**，只是判据从「origin/main 落后几个提交」换成「GitHub Release 发布了新版本」 |
> | 2026-11-07 | 179 / 260 | **系统架构只读页**：新增 `GET /api/meta/architecture` 与 `GET /api/meta/architecture/{docId}`（+2 路径 / +2 操作，均显式 `get_current_user` + `no-store`）。绝对值另外包含 2026-10-20 之后其它模块的增量（本表未逐轮登记），不是上一行的直接累加 |
>
> ⚠️ **操作日志那 2 条路径 / 2 个操作不属于上面任何一轮增量** —— `routers/audit.py` 的
> `GET /api/audit/logs` 与 `GET /api/audit/overview` 在 2026-10-15 就已计入 **160 / 232 这个基准**
> （当时它把 158 / 230 推到 160 / 232）。本节此前把审计挂在「财务报表模块」名下，是错的。
> 这一组是全库唯一「只有读没有写」的路由：写路径（每次成功的写请求）由
> `services/audit.py::AuditMiddleware` 自动落库，**不经 HTTP 边界** ——
> 所以日志页的任何筛选都不会在日志里留下自己的痕迹（否则翻一页就多一条记录）。
> 158 / 230 ← 157 / 229 是**版本历史**：
> 新增 `GET /api/meta/version-history` —— 设置页「系统设置 → 系统信息 → 版本历史」
> 那一页的数据源。记录只有后端 `core/changelog.py` 一份（与 `version.py` 同目录，
> 免得「当前版本」与「最新一条记录」各自漂移）；它挂在 `meta` 前缀下而不是新开一组，
> 因为它是**只读的静态元数据**，与 `cycle-preview` / `fx-preview` / `plan-preview` 同族。
> 155 / 226 → 157 / 229 是**衣柜照片统一规格**：
> 新增 `/api/wardrobe/settings`（GET / PUT，落在 settings 表的
> `wardrobe_photo_size` / `wardrobe_photo_matting` 两列，数据层是 alembic 0017）
> 与 `/api/wardrobe/attachments/{id}/normalize`（POST，上传成功后前端紧接着调用：
> Pillow 边缘泛洪抠图 + 统一为正方形白底 JPEG）。
> 155 / 226 ← 153 / 221 是**电子衣柜相册化重构**（2026-10-10）：
> `routers/wardrobe.py` 从 5 条路径 / 10 个操作（衣物 5 + 季节标签 5）长到
> **7 条路径 / 15 个操作**（衣物 5 + 类型 4 + 搭配 5 + 快照 1）——
> 新增 `/api/wardrobe/types`（2 路径 4 操作）与 `/api/wardrobe/outfits`（2 路径 5 操作），
> 删掉 `/api/wardrobe/tags`（2 路径 4 操作）。
> 147 / 210 → 149 / 214 是**分期单期金额与口径校准**：
> `PUT|DELETE /api/installments/{id}/periods/{n}` 与 `PUT|DELETE /api/installments/{id}/calibration`，
> 共 2 条路径 / 4 个操作
> `GET /api/meta/plan-preview`：分期支持利息 / 利率 / 还款方式之后，表单要在**不落库**的
> 前提下预览排期 —— 前端自己复算一份公式就是「口径漂移」的开始（`routers/meta.py`
> 的注释里写着「试算必须调 `domain.plans` 这一个算法实现」）。它挂在 `meta` 而不是
> `installments` 前缀下，因为定期交易 / 折旧也会用到同一套排期内核；
> 145 / 208 → 146 / 209 是**附件占用统计**
> `GET /api/attachments/storage-stats`：设置页「附件占用」卡片的数据源，
> 逻辑占用 / 物理占用 / 去重节省三套数字；144 / 207 → 145 / 208 是**通知设置**新增的
> `POST /api/settings/bark/test`（Bark 测试推送）；124 / 171 → 129 / 181 是**电子衣柜模块**
> `wardrobe.py` 的 5 条路径 / 10 个操作，129 / 181 → 141 / 202 是**资产管理模块**
> `assets.py` 的 5 条路径 / 10 个操作；再往前的 118 / 160 → 124 / 171 是**多账本体系**
> `ledgers.py` 的 11 个端点：账本 CRUD 6 条 + 归档 / 级联删除 / 切换默认 3 条
> + 成员管理 2 条 —— 详见 `docs/核心/多账本与企业级用户体系设计.md`）。
> 旧变更：58 / 83 → 59 / 84 是**收益率明细表**
> `GET /api/investment/returns/series` —— 它单独开一条路径不是为了「拆接口」，
> 而是因为**必须按页取数**：明细表逐日展开有上千行，而每一行都要独立回放一次组合估值，
> 塞进那个「一次给全」的聚合接口就等于让分页只省前端渲染、不省数据库；
> 59 / 84 → 60 / 86 是**模块管理**的 `GET` + `PUT /api/modules`，
> 它同时是设置页「模块管理」标签能把开关做成**热切换**的根据；
> 60 / 86 → 64 / 91 是**认证** `auth.py` 的 5 个端点（`/api/auth/setup-status`、
> `/api/auth/register`、`/api/auth/login`、`/api/auth/me` GET + PUT）——「多用户」落地；
> 64 / 91 → 68 / 96 是**用户管理 + 头像**：`users.py` 的 4 条路径 / 4 个操作
> （`GET` + `POST /api/users`、`PATCH /api/users/{id}/status`、`DELETE /api/users/{id}`）
> ＋ `POST /api/auth/avatar` 1 条路径 / 1 个操作）；
> 68 / 96 → 72 / 103 是**折旧模块**：`depreciation.py` 的 4 条路径 / 7 个操作
> （`GET` + `POST /api/depreciations`、`GET` / `PATCH` / `DELETE /api/depreciations/{id}`、
> `POST /api/depreciations/{id}/accrue`、`POST /api/depreciations/{id}/toggle`）；
> 72 / 103 → 75 / 107 是**分析报表**（后更名 reports）：`ai_panel.py` 的 3 条路径 / 4 个操作
> （`GET /api/ai_panel`、`POST /api/ai_panel/chat`、`PUT /api/ai_panel/layout`、
> `DELETE /api/ai_panel/layout`）。
> 75 / 107 → 81 / 114 是**分析报表多面板重构**：`ai_panel.py` 从 3 条路径 / 4 个操作长到
> 9 条路径 / 11 个操作（净 +6 路径 / +7 操作）—— 旧的 `PUT` / `DELETE /api/ai_panel/layout`
> **让位给面板级路径后被删掉**（不是改名），并新增 7 条：
> `POST /api/ai_panel/panels`、`PUT` / `DELETE /api/ai_panel/panels/{id}`、
> `PUT /api/ai_panel/panels/{id}/layout`、`PUT /api/ai_panel/panels/{id}/time_range`、
> `DELETE /api/ai_panel/panels/{id}/widget_pool`、
> `DELETE /api/ai_panel/panels/{id}/widget_pool/{widget_id}`、
> `POST /api/ai_panel/widget_data`。
> 81 / 114 → 89 / 125 是**定期交易模块**：`recurring.py` 的 5 条路径 / 8 个操作
> （`GET` + `POST /api/recurring`、`GET` / `PATCH` / `DELETE /api/recurring/{id}`、
> `POST /api/recurring/{id}/execute`、`POST /api/recurring/{id}/toggle`、
> `POST /api/recurring/{id}/skip`）—— 排期引擎 + 后台调度器全量落地。
> ⚠️ 这里曾长期写着 pause / resume 两个端点名，**它们不存在** ——
> 真实实现是把「暂停 / 恢复」合成一个 `toggle`（`status` 在 `active` / `paused` 间切），
> 「立刻执行一期」是独立的 `execute`。`api_diff.py` 把它当「文档有、代码无」抓出来了。
> 89 / 125 → 103 / 144 是**待办与提醒模块**：`todo.py` 的 14 条路径 / 19 个操作
> （任务 8 条 + 通知 4 条 + 规则引擎 7 条，含 complete/cancel/reopen/enable/disable/test）。
> 103 / 144 → 115 / 157 是**对象存储（附件）**：`attachments.py` 的 12 条路径 / 13 个操作
> （直传凭证 / 元数据登记 / 预览 302 / 软删除 4 条 + **当时的 Cloudreve 文件浏览器** 5 条
> + 存储配置与连通性测试 2 条 + 按业务实体列附件 1 条）。
> 115 / 157 → 117 / 159 是**附件本体的两条写接口**：`POST /api/attachments/upload`
> （multipart 经后端中转，按 `storage.engine` 分派落盘或转发网盘）与
> `POST /api/attachments/rebind`（新建流水时附件先挂在临时 `tempRefId` 下，
> 保存后再改绑到真实 `tx.id`）—— `attachments.py` 因此长到 14 条路径 / 15 个操作。
> 117 / 159 → 118 / 160 是**WebDAV 云盘管理页**：`attachments.py` 新增
> `GET /api/attachments/drive/stream`（1 条路径 / 1 个操作）—— WebDAV 的文件 URL
> 需 HTTP Basic Auth 凭据，不能 302 到临时签名链接，改由后端用凭据
> 拉取文件流再返回浏览器（`WebDAVProvider.stream_by_uri`），凭据不出后端。
> 同批把云盘管理的 6 条端点从「只走 `CloudreveProvider()`」改为按 `storage.engine`
> 用 `get_storage_provider()` 分派，共用同一套列表 / 上传 / 查看 /
> 删除 / 重命名 / 建目录路由（`attachments.py` 因此长到 15 条路径 / 16 个操作）。
> ⚠️ 同批第一阶段（WebDAV 附件存储后端）把前端引擎切换从 toggle 按钮改为
> `<select>` + 保存，删掉了 `storage-toggle` 动作 ⇒ 前端动作表 **109 → 108**
> （与上一段的 106 → 109 是同一张表、方向相反的一次调整）。
> 📌 到了 `frontend/js/views/settings/storage.js` 现在这一版，引擎切换**又**从 `<select>`
> 改成了**两张可点卡片 + `input[type=radio][name=storage-engine]`**（2026-10-08 `786820d`）——
> 上面那句只描述那一轮的状态，别照它去找 `<select>`。
> ⚠️ 这两次提交同样漏同步本节数字与前端动作表 —— 再次由 `check_doc_counts.py`
> 的 OpenAPI 断言与动作表断言抓出。**改存储引擎的行为，务必连带重跑这两个计数。**
> ⚠️ 上一段记的是「当时的 Cloudreve 文件浏览器」落地、这一段是同一批功能的**后半程**（附件本体），
> 两次提交都漏了同步本节数字 —— 是 `check_doc_counts.py` 的 OpenAPI 断言抓出来的。
> 同两次提交还漏同步了前端的动作表条数（106 → 109：新增 `drive-upload-cancel` /
> `-toggle` / `-close`），同一个教训：**改行为必须连带重跑这两个计数**。
> 📌 **2026-10-08：Cloudreve 适配器整体移除**，`_PROVIDERS` 只剩 `local` / `webdav`，
> 云盘管理 7 条端点**路径与条数一字未动**（本节 118 / 160 仍是当前值）——
> 变的只是它们**只对 `engine=webdav` 有意义**，`local` 下前端根本不渲染本页。
> ⚠️ 这一节的路径名 2026-09-30 逐条对过更名前的 `routers/ai_panel.py`（现 `reports.py`）—— 旧版这里写的
> `PATCH .../panels/{id}`、`PUT/DELETE /api/ai_panel/widgets`、`PUT /api/ai_panel/time-range`
> **都不存在**（实际是 `PUT`、`.../time_range`；另两条 `.../widget_pool` 端点**也已在
> 2026-10-20 去 AI 化时删除**）。
> **错值标着「实测」，比没写复核注更危险**。改标题里的数请连带重跑一次本节命令）。
>
> ⚠️ **这两个数是「全模块开启态」**：**十个**可关停模块（投资 / 分期 / 折旧 / 定期 /
> 收入分摊 / 报表中心 / 待办提醒 / 电子衣柜 / 资产管理 / AI 助手）任一关停都会让对应路径从运行期路由表里整段摘掉。
> 关停姿势用 `LEDGER_MODULES_<ID>=false` 环境变量起实例（见 `core/config.py::Settings.load`），
> 不必也不该改 `config.yaml`：
>
> | 关停 | 推算得到（口径见下） |
> | --- | --- |
> | 投资（2 条路径 / 2 个操作） | 170 / 248 |
> | 分期（7 条 / 12 个） | 165 / 238 |
> | 折旧（4 条 / 7 个） | 168 / 243 |
> | 定期（5 条 / 8 个） | 167 / 242 |
> | 收入分摊（4 条 / 7 个） | 168 / 243 |
> | 报表中心（6 条 / 8 个） | 166 / 242 |
> | 待办提醒（14 条 / 19 个） | 158 / 231 |
> | 电子衣柜（9 条 / 18 个） | 163 / 232 |
> | 资产管理（15 条 / 26 个） | 157 / 224 |
> | AI 助手（5 条 / 7 个） | 167 / 243 |
> | **十个全关** | 101 / 136 |
>
> 📌 **口径**：上表 = 2026-12-15 的全开态 **180 / 261** 减去该模块的自述计数
> （模块计数见文件清单，十个可关停模块合计 71 条路径 / 114 个操作）。
> ⚠️ 它是**推算值，不是逐组合重测值** —— 本轮没有逐组合起实例；上一次逐组合实测
> 是 **2026-10-17**，那一列以 160 / 232 为基准，已随报表中心化整列失效。
> **模块路由条数一变，这一列必须重新逐组合实测。**
> 历史基准：2026-10-08 首测的基准是 134 / 191（当时还没有 `income_share`，`audit` 也还没加）。
>
> 断言与文档一律按**开启态**钉（关停是可选姿态，不是默认姿态）。
> 🚨 `72 / 103` 是**更早年代**的全开态真值（报表中心大重构之前）——
> 今天任何关停组合都到不了它（九个全关也只到 98 / 131）：在**总览位置**看到它就是漂移，
> 别拿这张表把它解释过去。
> 关停既可以是启动期的配置，也可以是设置页上点一下（热切换，见
> `app/core/modules_runtime.py`）—— 两种姿态下**路由表都真的没有它**。
>
> ⚠️ **这个数只能实测**，不要从别处推算 —— 这里曾长期挂着错值（288 / 276 / 470 / 501 都出现过）。
> 临时库起服务跑一遍 + `curl /openapi.json` 是最省事的复核方式。

### auth · 认证

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/auth/setup-status` | 检测是否需要**首次初始化**（`needsSetup`：库里是否还没有任何用户） |
| POST | `/api/auth/register` | 注册新用户；首个用户自动成为管理员；注册即播种该用户的 per-user 账本（`seed_user_data`） |
| POST | `/api/auth/login` | 登录，返回 JWT（前端挂 `Authorization: Bearer <token>`） |
| GET | `/api/auth/me` | 当前用户信息（`_current_user` 解析 Bearer 令牌） |
| PUT | `/api/auth/me` | 更新当前用户 `displayName` / `password` / `username`（`UserPatch`）；改 `username` 时会查重，重名 **409** |
| POST | `/api/auth/avatar` | 上传当前用户头像（multipart，字段名 `file`）：限 `image/png` / `image/jpeg` / `image/webp`、**≤ 2 MB**（否则 422）。落 `settings.avatar_storage_dir`，**只留新文件、顺手删旧文件**，返回 `{avatarUrl: "/avatars/<uid>_<ts>.<ext>"}` |

### users · 用户管理（**仅管理员**）

> 09-19 落地，与「用户资料」（每个人都能改自己的）是两件事。
> **整组的守卫是 `Depends(require_admin)`**（见 `core/README.md` 的 `deps.py` 一节），
> 非管理员一律 **403**；用户本体不走仓储层的 `user_id` scope，所以与 `auth.py` 一样
> 直接 `session.execute()` / `session.get()` 查 `User`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/users` | 用户列表（按 `createdAt` 升序）：`{id, username, displayName, isAdmin, isActive, avatarUrl, createdAt}` |
| POST | `/api/users` | 管理员建用户（`UserCreateIn`）。**重名 409**；新用户 `is_admin=False`（管理员只能由「首个注册者」产生）；建完当场 `seed_user_data()` 播种该用户的账本 |
| PATCH | `/api/users/{id}/status` | 禁用 / 启用（`UserStatusPatch.isActive`）。**不能操作自己**（400）；不存在 404 |
| DELETE | `/api/users/{id}` | ⚠️ **硬删**：连同该用户的**全部 per-user 数据**级联删除（流水 / 分录 / 分期 / 对账 / 结账 / 科目 / 分组 / 标签 / 对象 / 币种 / 设置），并顺带删掉头像文件。**不能删自己**（400）；不存在 404 |

> ⚠️ **删除是「不可撤销的硬删除」，不是软删除** —— 本项目其它地方一律软删（进回收站），
> 这一处是**刻意的**例外：回收站本身也是 per-user 数据，留着一个已删用户的回收站
> 只是给下一个用户制造幽灵行。前端必须在确认弹窗里说清「该用户的账本会一起消失」。
>
> ⚠️ 级联清单**不再手写**：`users.py::_user_scoped_tables()` 从 `Base.metadata` 现推
> 「所有带 `user_id` 外键指向 `users.id` 的表」（当前 **30 张**），按 `sorted_tables`
> 反序删（先子后父）。**加一张带 `user_id` 的新表不必再回来补一行。**
>
> 🚨 它曾经是手写的 12 张表，漏了后加的 5 张（`todos` / `todo_rules` / `notifications` /
> `recurring_plans` / `attachments`）。那些表的 `user_id` 外键没有 `ondelete="CASCADE"`，
> 于是 `DELETE /api/users/{id}` 对外键约束失败返回 **500** —— **用户根本删不掉**，
> 而且只对「建过那些数据」的用户发作，像偶发故障。
> 更值得记住的是：**当时文档照抄了同样的 12 张，所以两边一致也没能发现它** ——
> 能查出来的只有「拿 ORM `metadata` 反推真值」。详见
> [多用户.md §6.2](../../../docs/核心/多用户.md)。

### meta · 元数据

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/meta` | 目录与预设（账户类型/交易类型/分类等，供前端渲染下拉框）。其中 **`instrumentKinds`** = 现金 + 标的类型目录（新增标的的类型下拉）、**`securityKinds`** = 只去掉现金的可交易类型（「记一笔 · 买入」那个「类型」下拉）—— 两者都由 `domain.catalog.kind_options()` / `security_kind_options()` 现读 `instrument_kinds` 表生成。前端不再自己按 `kind !== 'currency'` 过滤。**类型可在设置页增删改，所以每次请求都要现读，不能缓存** |
| GET | `/api/meta/cycle-preview` | 账单周期预览（账户表单即时反馈） |
| GET | `/api/meta/fx-preview` | 兑币折算预览（入参 `amount`/`toAmount`；返回折本位币与 `fxGain`，正=收益负=损失；汇率与落库口径同一批函数） |
| GET | `/api/meta/plan-preview` | 分期还款计划试算（不落库；调的是 `domain.plans` 那**一个**算法实现，前端不另写一份公式） |
| GET | `/api/meta/version-history` | 版本历史（逐版本列出改了什么，由新到旧）。数据源 `core/changelog.py`；额外回一个 `currentReleased`：最新一条记录的版本号是否就是当前版本，对不上时页面**显式提示**而不是静默 |
| GET | `/api/meta/architecture` | 系统架构清单（设置 → 系统信息 →「系统架构」）：固定 5 项 `documents[]`（id / title / kind / status / updatedAt / size / message）；显式 `get_current_user`、`Cache-Control: no-store`；缺文件不删项，以 `missing` 表达 |
| GET | `/api/meta/architecture/{docId}` | 单份正文：服务端读取 `docs/架构/` 当前文件并渲染消毒，返回 `html` + `outline`；未知 id → **404** `architecture_doc_not_found`；缺失 / 超限 / 渲染失败仍 200 + `status` 降级；`no-store` |
| GET | `/api/health` | 健康检查（含数据库方言信息） |

> `GET /api/db/info` **不在**本组：数据库设定相关接口已迁到 `database.py`
> （见下方 `database · 数据库设定`）。`routers/meta.py` 仍 import `db`，但只给
> `health()` 用。
>
> 📌 **根端点 `GET /api` 也不在本清单里**：它定义在 `backend/app/main.py::api_root`
> （`include_in_schema=False`，不进 OpenAPI），返回运行时信息 —— `version` /
> `versionLabel` / `docs` / `database`。**版本号真相源 = `app/core/version.py`**，
> 与 `/api/db/info` 的 `system` 字段同源。

### state · 账本状态

> 🚨 四个写接口（`import` / `import_json` / `reset-demo` / `clear`）都叠了
> `Depends(get_current_user)` —— 它们是「整体覆盖账本」级别，**必须知道是谁的账本**。
> 只靠 `get_repos` 时，令牌缺失 / 解析失败会静默降级成 `user_id=None` 且照常执行：
> 在 `currencies` / `period_closings` 这类把 `user_id` 并入复合主键的表上
> `IntegrityError` → **500**（前端只把 401 当「令牌失效 → 重登」，于是显示成
> 「连不上后端」），在其余表上更糟 —— 静默写出一批不属于任何人的数据。
> 口径见 `docs/核心/多用户.md` §4.4。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/state` | 全量快照（含计算后的余额与净资产）——**前端首屏与每次变更后都拉它** |
| GET | `/api/state/export` | 导出整份账本 —— **zip 压缩包**（`services/backup.py`，`format=ledger-zip`），**不是 JSON** |
| POST | `/api/state/import` | 导入备份，**multipart 上传**（`file` 字段）；按后缀 / 魔数自动区分 zip 与旧版 JSON，整体覆盖 |
| POST | `/api/state/import_json` | 导入旧版 JSON 备份（请求体直接是 JSON），整体覆盖 |
| POST | `/api/state/reset-demo` | 重置为示例数据 |
| POST | `/api/state/clear` | ⚠️ **清空账本** |

### accounts · 账户

> 这一组是**资金账户**的口径：列表与详情里的「余额」都按 `services/balances.exclude_holdings()`
> 过滤后的集合给出 —— 后端按标的自动维护的**持仓科目**不在其中（它们只在 `/api/positions` 出现）。
> 但 `GET /api/accounts/{id}` 仍**可以**按 id 取到持仓科目（持仓页与试算平衡表靠它），
> 而 `DELETE /api/accounts/{id}` 对持仓科目一律 400（用户不该手工删掉一条持仓腿）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/accounts` | 列表（含余额；**不含持仓科目**） |
| GET | `/api/accounts/{id}` | 详情（含周期与使用统计；持仓科目也可按 id 取） |
| GET | `/api/accounts/{id}/statement` | 指定日期的账面余额与账单周期 |
| GET | `/api/accounts/{id}/recon-board` | **账户对账页**数据源（`on` 锚点日期，缺省今天）：周期 + 收支汇总 + 期初 / 期末余额 + 逐笔清单 + 本期对账记录 |
| GET | `/api/accounts/{id}/overview` | **账户详情页**数据源（一次取齐整户画像）：资产构成（按**资产类型**归组的 `assetGroups` —— 现金一类、每种标的类型一类，每类带小计与占比；明细行的 `cash` / `holdings` 同时保留）+ 本期账单（逐币种）+ 最近流水 + 对账记录。钱包按**整户**取数 —— 传母账户 id 会得到它全部币种科目的合计 |
| POST | `/api/accounts` | 新增（201） |
| PATCH | `/api/accounts/{id}` | 修改 |
| DELETE | `/api/accounts/{id}` | 删除（关联流水保留但解除关联）；**持仓科目 400** |
| POST | `/api/accounts/{id}/archive` | 切换归档状态 |

### transactions · 流水

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/transactions` | 列表：筛选 + 分页 + 区间汇总（支持 `type` `currency` `q` `tagIds` `accountId` / `partyId` / `category` / `from` / `to` / **`userId`**（**记账人**，传 `__system__` 选「没有记账人」那一桶 —— 取值见返回体的 **`actors`**）；`type` 可选 `expense`/`income`/`transfer`/`exchange`/`buy`/`sell`）。**返回体的 `actors`** 是「记账人」下拉的取值域（`[{userId, username, displayName, count}]`，**含已被移出账本的人**）—— 前端不必再开一个接口，也就不会出现「两次请求口径不一致」 |
| GET | `/api/transactions/trash` | **回收站**列表（`keyword`/`limit`/`offset`，附按类型笔数 `byType`） |
| POST | `/api/transactions/batch-delete` | 批量删除（`TransactionBatchIn`，**软删除**进回收站，单次上限 5000） |
| POST | `/api/transactions/batch-restore` | 从回收站恢复（`TransactionIdsIn`） |
| POST | `/api/transactions/batch-purge` | ⚠️ 彻底删除回收站流水（`TransactionPurgeIn`，**不可恢复**） |
| GET | `/api/transactions/{id}` | 详情 |
| POST | `/api/transactions` | 新增（201） |
| PATCH | `/api/transactions/{id}` | 修改 |
| DELETE | `/api/transactions/{id}` | 删除（**软删除**：置 `deleted_at` 进回收站） |
| GET | `/api/transactions/export` | **导出筛选结果**（`format=json` 默认 / `csv`）。**筛选参数与列表接口同一套**（`type` / `accountId` / `tagIds` / `partyId` / `currency` / `category` / **`userId`** / `q` / **`from`** / **`to`**）⇒ 导出「当前看到的」而不是「全部」。**CSV 末尾两列是 `userId` / `actorName`**（id + 人看的名字；`actorName` 的降级链见 `serializers.actor_label`）—— **加在末尾**是为了不把已有脚本的列序号错位 |⚠️ 区间两端是 `?from=` / `?to=`，**不是** `dateFrom` / `dateTo`（列表接口用后者，这里是 `Query(alias="from"/"to")`）——两处口径不一致，别照抄 |
| POST | `/api/transactions/import` | **导入流水**（`format=json` / `csv`，请求体 `{items: [...]}` 或直接数组）。业务入口下沉到 `services/transactions.import_transactions`：先整批解析日期并调用 `assert_period_open` 预检，全部通过后才逐条写入；任一行失败（含封存命中）整批回滚，不再返回「部分成功」。成功返回 `{created, errors: []}` |

> ⚠️ `/trash`、`/batch-*`、`/export`、`/import` **必须声明在 `/{tx_id}` 之前**，否则
> `trash` 会被当成流水 id 匹配到详情路由，静默返回 404。

> ⚠️ **两个「导入导出」不是一回事，别搞混**：
> - 这一组是**流水级**的（表格视图的「导出 CSV」「导入流水」按钮），走 JSON / CSV；
> - `/api/state/export` 与 `/api/state/import` 是**整本账**的备份（zip 压缩包，含设置 /
>   科目 / 分期 / 定期计划 / 对账 / 分录），走 `services/backup.py`。
> 前者在 `transactions.py`、后者在 `state.py`，字段完全不重叠。

> 🚨 **买入 / 卖出的入参形状与其他类型不同**：只收 `accountId`（**资金账户** ——
> 买入的付款方 / 卖出的收款方）+ `instrument`（**标的代码，可手输**）+ `qty` / `price` / `amount`。
> **没有 `toAccountId`**：另一条腿是后端按标的代码解析出来的持仓科目
> （`ledger._resolve_instrument_account`），`toAccountId` 传了也会被忽略。
> 手输的代码若还没注册，另需 `instrumentKind`（类型代码）+ `instrumentName`（名称），
> 由 `ledger.register_instrument` 在**同一事务**里当场建档；已注册标的则这两个字段被忽略（以注册表为准）。
> 回参里用 **`fundAccountId`** 表达资金腿（卖出那笔的 `accountId` 存的是持仓科目，
> 渲染层不该去猜哪条腿是钱），用 **`instrument`** 表达标的。
> 编辑一笔卖出时后端会先把资金腿还原再交给 `_prepare_transaction` ——
> 否则会被「请选择资金账户」挡下（400）。

### vouchers · 借贷记账凭证（企业模块）

> 企业账本的「记一笔」是**会计原生形态**：记账人直接指定 N 借 M 贷，
> 不经「消费 / 收入」那种业务化封装。**仅企业 / 团队账本可用**（个人账本 400）。
> 凭证头就是一条 `type="voucher"` 的流水（`account_id` / `to_account_id` 恒空），
> N 借 M 贷的腿在 `voucher_lines` 子表；列表读取复用 `/api/transactions?type=voucher`
> （所以本组不提供列表端点），行由 `services/serializers` 的 `lines` 子表带出。
> 借贷合计按**本位币**相等在服务层校验（跨币种行要逐行折算后比对，
> 本位币只有后端知道）—— 契约层只管「行数 ≥ 2、借贷两侧都有、行金额 > 0」。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/vouchers` | 记一张借贷凭证（`VoucherIn`，201）：`lines` + `date` / `time` + `note` + `partyId` + `tagIds` |
| PATCH | `/api/vouchers/{tx_id}` | 改凭证（日期 / 备注 / **凭证行整批替换**） |
| DELETE | `/api/vouchers/{tx_id}` | 删凭证（**软删除**进回收站，与流水同一条路径） |

> ⚠️ 分录（`journal_*`）仍由 `rebuild_journal` **全量派生**，本组不直接写它 ——
> 直接写 journal 会被下一次重建静默抹掉。

### installments · 分期

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/installments` | 列表（含还款计划与汇总） |
| GET | `/api/installments/{id}` | 详情 |
| POST | `/api/installments` | 新增（201） |
| PATCH / DELETE | `/api/installments/{id}` | 修改 / 删除 |
| POST | `/api/installments/{id}/pay` | 标记某期已还（入参 `{period}`；模型 `PayPeriodIn` 定义在 `schemas/contracts.py:500`，由 `routers/installment.py` 与 `routers/depreciation.py` 共用） |
| POST | `/api/installments/{id}/settle` | 一次性结清 |
| POST | `/api/installments/{id}/toggle` | 切换 active / done |

### depreciations · 折旧摊销

> 与 `installments` 共用同一张 `installments` 表（`kind="depreciation"` 区分），
> 摊销**不影响现金流**，计提（`accrue`）生成「费用 ↔ 累计摊销」凭证、复用 `expense` 类型，
> 不新增交易类型。计划算法在核心层 `domain/plans.py`（`schedule`），服务侧 `services/plans.py`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/depreciations` | 折旧计划列表（`kind="depreciation"`，含计提计划与汇总） |
| GET | `/api/depreciations/{id}` | 详情 |
| POST | `/api/depreciations` | 新增（201，`kind` 强制 `depreciation`） |
| PATCH / DELETE | `/api/depreciations/{id}` | 修改 / 删除（已计提流水保留） |
| POST | `/api/depreciations/{id}/accrue` | 计提一期（入参 `{period}`） |
| POST | `/api/depreciations/{id}/toggle` | 切换进行中 / 已提完 |

### recurring · 定期交易（可关停）

> 排期引擎 + 后台调度器全量落地。计划存 `recurring_plans` 表，每期到点自动生成一笔
> 流水（类型由 `tx_type` 决定），生成后 `next_date` 按 `interval` 前推、`executed_count` +1。
> `periods=0` 表示无限期；`status=done` 表示已跑完所有期数。调度器在 `main.py` 的
> `lifespan` 里启动 / 关闭，模块关停时调度器内部会跳过执行（不报错、不生成流水）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/recurring` | 定期计划列表（含已执行次数 / 下次执行日 / 状态） |
| GET | `/api/recurring/{id}` | 详情 |
| POST | `/api/recurring` | 新增（201）：`tx_type`（expense/income/transfer）、`amount_minor`（每期固定金额）、`interval`（daily/weekly/monthly/yearly）、`next_date`、`periods`（0=无限期） |
| PATCH | `/api/recurring/{id}` | 修改（改金额 / 间隔 / 下次执行日 / 期数） |
| DELETE | `/api/recurring/{id}` | 删除计划（已生成的流水保留） |
| POST | `/api/recurring/{id}/toggle` | **暂停 / 恢复**（`status` 在 `active` ⇄ `paused` 间切换，调度器只跑 `active`）。⚠️ 曾经这里写着 pause 与 resume 两条独立端点，**它们不存在** —— 真实实现是这一个 `toggle` |
| POST | `/api/recurring/{id}/execute` | **立刻执行一期**（不等 `next_date`，手动补跑）。与 `skip` 的区别：`skip` 只前推日期不生成流水，`execute` 真的记一笔 |
| POST | `/api/recurring/{id}/skip` | 跳过本期：`next_date` 前推一期、`executed_count` +1，但不生成流水 |

> ⚠️ **关停时上面每一条路径都 404**（随 `modules.recurring` 一起从运行期路由表里摘掉）。
> 关掉之后：侧栏没有入口、调度器不再执行任何计划，但**已存在的计划与已生成的流水原样保留**，
> 重新启用后一切复原。

### income_share · 收入分摊（可关停）

> **一次性收款按期摊销确认收入**：先收一笔钱（记成负债 / 预收），再按期把它转成收入。
> 与 `recurring` 的区别是它**不生成新的收支流水** —— 每期摊销走的是**凭证**（分录），
> 口径归 `domain/double_entry`。4 条路径 / 7 个操作。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/income-share` | 分摊聚合（**概览 + 计划列表 + 期数明细**一次下发，避免前端 N+1） |
| GET | `/api/income-share/{id}` | 计划详情（含**每期凭证编号**） |
| POST | `/api/income-share` | 新建计划（201，`IncomeShareIn`）—— **并立即生成收款凭证**。三个科目**全部必填**（缺一构不出复合分录）：`accountId` 收款账户（借方腿，须**资产**叶子）、`liabilityAccountId` 合同负债（收款时贷方、每期摊销时借方）、`incomeAccountId` 目标收入（每期摊销的贷方腿）。性质校验在**服务层**做 —— 它要查账户表才知道 `nature`，契约层只管存在性 |
| PATCH | `/api/income-share/{id}` | 修改（`IncomeSharePatch`：**只有名称 / 客户 / 备注**三个字段）。⚠️ `totalAmount` / `periods` / `startDate` / 三个科目**都不可改** —— 改总额会让「已确认收入之和 ≠ 新总额」，合同负债凭空多出一笔且没有任何流水解释（试算平衡表照样配平，只是余额与合同对不上）。要改，正确做法是**终止当前计划再新建** |
| POST | `/api/income-share/{id}/execute` | 执行一期摊销（手动立即执行，`IncomeShareExecuteIn`）。🚨 **不传 `period` 就执行「最早那个未执行的期次」**，而不是「今天对应的那一期」 —— 后者在提前结账场景下取不到，用户就永远补不上这一期。带上 `period` 则**只能执行尚未执行的那一期**：已执行的再执行一次会让合同负债被核销两次，而系统**不报错**、只是收入多确认了一期 |
| POST | `/api/income-share/{id}/terminate` | 提前终止（作废剩余期次，`IncomeShareTerminateIn`）。⚠️ **`refund` 默认 `false`、不碰钱** —— 终止本身不动钱（用户可能只是停止履约、钱不退），退款是另一个独立决定。默认值取「不动钱」是刻意的：宁可让人少拿钱，也不要系统替他把钱付出去 |
| DELETE | `/api/income-share/{id}` | 删除计划（**已记账的流水与凭证保留**） |

> ⚠️ **关停时上面每一条路径都 404**（随 `modules.income_share` 一起摘掉），已生成的
> 凭证原样保留。模块细节见 [modules/income_share/README.md](../modules/income_share/README.md)
> 与 [docs/模块/收入分摊模块.md](../../../docs/模块/收入分摊模块.md)。

### todo · 待办与提醒（可关停）

> 2026-09-30 落地。服务层在 `modules/todo/services/`，本路由只做入参校验 + 调服务 + 序列化。
> **14 条路径 / 19 个操作**，分三组：任务 8 条、通知 4 条、规则 7 条。
> 模块细节（规则引擎、去重口径、状态机、三个定时 job）见
> [modules/todo/README.md](../modules/todo/README.md)。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/todo/tasks` | 任务列表。`status` / `source` 可选筛选（`source` 区分 `manual` 手动 / `rule` 规则派生） |
| GET | `/api/todo/tasks/{id}` | 任务详情 |
| POST | `/api/todo/tasks` | 新建**手动**任务（201，`TodoCreate`） |
| PATCH | `/api/todo/tasks/{id}` | 修改（`TodoPatch`） |
| DELETE | `/api/todo/tasks/{id}` | 删除任务 |
| POST | `/api/todo/tasks/{id}/complete` | 标记完成（`open` → `done`） |
| POST | `/api/todo/tasks/{id}/cancel` | 取消（`open` → `cancelled`） |
| POST | `/api/todo/tasks/{id}/reopen` | 重新激活（→ `open`）。⚠️ **仅手动任务允许** —— 派生任务（`source=rule`）的条件是否满足由规则引擎判定，改成 400 |
| GET | `/api/todo/notifications` | 站内信列表。`limit` 1–200（默认 50）。⚠️ 筛未读要用 `?unread_only=true`（**snake_case**）—— 这个参数**漏了** `Query(alias=...)`，与本文件别处的 camelCase 口径不一致。目前前端只传 `limit`（`app.js` 的 `todoNotifications({limit: 20})`）所以没暴露，改代码时按 `?unreadOnly=` 发会被静默忽略、返回全部 |
| GET | `/api/todo/notifications/unread_count` | 未读数（侧栏 / 顶栏红点用） |
| PATCH | `/api/todo/notifications/{id}/read` | 标记已读 |
| POST | `/api/todo/notifications/read_all` | 全部已读 |
| GET | `/api/todo/rules` | 规则列表（含 `lastEvaluatedAt` —— 上次扫描时间） |
| POST | `/api/todo/rules` | 新建规则（201，`TodoRuleCreate`）。三类条件：`threshold` 阈值 / `frequency` 频次 / `schedule` 时间 |
| PATCH | `/api/todo/rules/{id}` | 修改（`TodoRulePatch`） |
| DELETE | `/api/todo/rules/{id}` | 删除规则（**已派生的任务保留**，它们 `dedup_key` 还在但规则已不存在） |
| POST | `/api/todo/rules/{id}/enable` | 启用 |
| POST | `/api/todo/rules/{id}/disable` | 禁用（比删除轻：仍留在列表里、只是不再参与扫描） |
| POST | `/api/todo/rules/{id}/test` | **试运行**：返回这条规则现在会派生的任务，**不落库**、不发通知。用户改完条件先试一下再保存 |

> ⚠️ **三条动作端点（`complete` / `cancel` / `reopen`）共享同一个 `domain.task.transition`**，
> 非法流转（比如对 `done` 的任务再 `complete`）抛 `ValueError` → 400。别在路由层各写一套 if。
>
> ⚠️ **关停时上面每一条路径都 404**（随 `modules.todo` 一起摘掉）。关掉之后：侧栏没有入口、
> **三个后台 job 停止执行**（规则不再派生、到期任务不再提醒），但**任务 / 规则 / 通知数据全部保留**，
> 重新启用后立即恢复扫描。已读通知的 90 天清理任务也一并停掉。

### attachments · 附件与对象存储

> 🚨 **本组的红线：文件流绝不经过后端路由。** 三个核心接口是
> 「后端签发上传指令 → 前端直传网盘 → 后端登记元数据」：
>
> | 步骤 | 端点 | 后端碰文件吗 |
> | --- | --- | --- |
> | 1 | `GET /upload-token` | ❌ 只签发一份「上传说明书」（URL + method + headers + formFields） |
> | 2 | 前端直传网盘 | — 文件**从浏览器直接去网盘**，不过后端 |
> | 3 | `POST /bind` | ❌ 只收元数据（`fileKey` / 名称 / 大小 / 关联实体） |
> | 4 | `GET /{id}/view` | ❌ **302 重定向**到网盘预览 URL，文件同样不过后端 |
>
> 这么设计的理由：附件（图片、扫描件、账单）体积大，走后端中转要占带宽、要占连接、
> 还要处理超时与断点，重启一次就全断。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/attachments` | 按业务实体列附件。必传 `refType`（`avatar` / `settings` / `transaction`…）与 `refId` |
| GET | `/api/attachments/storage-stats` | **附件占用统计**（设置页「附件占用」卡片）。作用域同列表接口（当前账本/用户）：`count` 未删除附件数 / `totalBytes` 逻辑占用 / `physicalBytes` 按 `file_key` 去重后的物理占用 / `savedBytes` 内容去重省下的 / `dedupHits` 复用记录数 / `trashedCount` 回收站条数（物理文件仍在，不计入占用） |
| GET | `/api/attachments/upload-token` | 签发直传指令。必传 `filename`，`contentType` 可省（由网盘推断） |
| POST | `/api/attachments/bind` | 直传成功后登记元数据（`AttachmentBindIn`），不收文件内容 |
| POST | `/api/attachments/upload` | **后端中转上传**（multipart，`file` 字段）：`local` 落盘到 `data/attachments/`，`webdav` PUT 到网盘。必传 `refType`（默认 `transaction`）与 `refId`。上传并登记一步完成，**拿到返回的元数据就不用再调 `/bind`**（`attachments.py:115`） |
| POST | `/api/attachments/rebind` | **批量改绑**：把 `fromRefId` 下的附件全部改绑到 `toRefId`。新建流水时附件先挂在临时 `temp_xxx` 下，流水保存后调它归位到真实的 `tx.id`（`attachments.py:148`） |
| GET | `/api/attachments/{id}/view` | **302** 跳转到预览地址。按**这条附件当初落库时的** `provider` 实例化 StorageProvider（不是当前配置）⇒ 切了存储商后老附件仍能打开。**缓存（2026-10-12 P0）**：两条路径都发 `Cache-Control: private, max-age=31536000, immutable` + `sha256` 强 ETag；webdav 流式代理路径认 `If-None-Match` → `304`（local 的 302 由落点 `/attachments-static/` 认，见 `main.py`）。⚠️ 部署侧 nginx 必须给本路径单开 location，否则 `location /api/` 的 `no-store` 追加会静默杀掉缓存（`deploy/nginx.conf` 有注释） |
| DELETE | `/api/attachments/{id}` | **软删除**（置 `deleted_at`）。⚠️ **不删网盘上的物理文件** —— 外部文件的清理要走专门任务，第一期不实现 |
| PUT | `/api/attachments/storage-config` | 保存云存储配置到 `config.yaml`，**当前进程不跟着换**（重启后生效，与 `PUT /api/db/driver` 同一模式）。`password` 传空串 = 清空、省略 = 不动 |
| POST | `/api/attachments/storage-test` | 用表单里的 `webdavBaseUrl` / `webdavUsername` / `webdavPassword` 测连通性（PROPFIND 探测）。**不写配置、不传文件**；省略的字段回退到**磁盘配置**的值。`engine=local` 直接回「无需测试」 |

### attachments / drive · WebDAV 云盘文件浏览器

> 前端「存储」页（`#/clouddrive`，原名「云存储」）的 7 条端点。除 upload 外全部是 `dict` 请求体
> （**不共用 Pydantic 模型** —— 路径与字段都随 WebDAV 的实际形态走，
> 共用模型反而会绑住改版）。统一用 `uri` 定位文件，格式 `webdav://<路径>`。
> 📌 **2026-10-08 移除 Cloudreve 后，这 7 条只对 `engine=webdav` 有意义**
> （`local` 没有远端目录可浏览，前端直接渲染引导页、压根不发这些请求）。
>
> 🚨 **与上一节的红线相反：这里的文件流确实经过后端中转。**
> 红线 1 只约束「附件存储」场景（业务实体挂图 / 挂扫描件）；云盘管理页需要后端持有
> WebDAV 的 Basic Auth 凭据才能代前端调，前端拿不到也不该拿到，所以这一组**刻意放宽**。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/attachments/drive/files` | 列目录（PROPFIND Depth:1）。`uri` 省略则从配置的默认存储路径列起。`page` / `pageSize` **只是兼容签名** —— WebDAV 无服务端分页，全量返回后由前端截取。响应体是 `data.objects` |
| POST | `/api/attachments/drive/upload` | 上传（**multipart**，`file` 字段，PUT 到 WebDAV）。`uri` 是**目标目录**，文件名从上传文件名取并自动拼接。⚠️ 刻意是**同步函数**（不是 `async def`）：整条链路无 `await`，写成 `async def` 会把事件循环卡住整个上传时长 —— 传一个 500MB 的文件，期间云盘页所有请求（列目录、切视图）全部排队。文件**不进内存**：只把 `UploadFile.file` 与字节数交给 Provider 流式 PUT |
| POST | `/api/attachments/drive/download-url` | 取下载 / 预览链接：`{"uris": ["webdav://文件.pdf", ...]}`。⚠️ WebDAV **没有临时签名链接**，恒返回 `{"url": null, "stream": true, "uri": ...}`，前端据此改走下面那条 `stream` |
| GET | `/api/attachments/drive/stream` | **流式代理**，必传 `uri`（`webdav://文件.pdf`）。WebDAV 的文件 URL 需要 Basic 凭据，**不能 302 给浏览器** ⇒ 由后端拉流再回传，凭据不外泄。⚠️ **非 WebDAV 引擎不报错、返回 `{ok: false, error}`**（与本组其余端点同一约定，见下方说明）；⚠️ 成功时返回的是 `StreamingResponse` 而非 `{ok, data}` 包装，前端据此走 `<a download>` / `fetch().blob()` 而不是解 JSON |
| POST | `/api/attachments/drive/rename` | 重命名文件 / 目录（MOVE）：`{"uri": "webdav://旧名.pdf", "newName": "新名.pdf"}` |
| POST | `/api/attachments/drive/mkdir` | 新建文件夹（MKCOL）：`{"uri": "webdav://新文件夹/"}` |
| DELETE | `/api/attachments/drive/files` | 删除一个或多个文件 / 目录（DELETE）：`{"uris": [...]}` |

> ⚠️ **这一组全部 `except Exception` 并返回 `{ok: false, error, data: null}`**，不抛 500 ——
> 它们的调用方是云盘管理页，用户要看到的是「密码错了 / 连不上」而不是
> 「连不上后端」。所以这里**不要**照抄 `main.py` 的 `repository_error_handler` 模式。
>
> ⚠️ **这一组是全站唯一走 `requests` 的出网路径**（`storage_providers.py` 调
> `requests.request(...)` / `requests.put(...)`，**模块级函数、没有 Session**）。
> 后果有两个：① 每次调用都新建 TCP 连接，列表页翻页会明显慢；
> ② `requests` 与 `httpx` 一样**默认采信 `HTTP_PROXY` / `HTTPS_PROXY` 环境变量**，
> 而本机（桌面端 / 沙箱）把它设成「回环端口上的短命代理」，后端进程继承后
> 连局域网内的 WebDAV（`192.168.x.x` / `127.0.0.1`）也一起报 `ConnectionError`，
> 而 `nc` 一下是通的。⚠️ **这层「按目标 host 收口代理」的判据（回环 / 私网 /
> 链路本地 ⇒ 直连）当前全站都没有** —— 早先 AI 面板侧那份实现
> （`services/ai_panel/services/llm.py`）已随 2026-10-20 去 AI 化整体删除，
> 存储这条从来没补过，属已知的待收口项。现象与修法见
> `docs/模块/报表中心模块.md` §九。
>
> ⚠️ 本组**不可关停**，也不随存储引擎切换而消失 —— 引擎是 `local` 时只有前 7 条附件端点可用，
> drive 那 7 条仍会注册，但 `LocalProvider` 没有 `list_files`，真被调到会抛
> `AttributeError`（被上面那层 `except Exception` 兜成 `{ok:false}`）。
> 前端因此在 `local` 下**根本不渲染本页**，这些路径实际走不到。

### reconciliations · 对账

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/reconciliations` | 列表（含所属账单周期）。`accountId` 只看某个账户、`status` 只看某种状态 |
| POST | `/api/reconciliations/complete` | **完成一次账单周期对账**（`ReconciliationCompleteIn`）：落逐笔核对标记（全量同步，幂等）+ 建 / 更新本期对账记录。**对账页「完成对账」的提交口** |
| GET | `/api/reconciliations/{id}` | 详情 |
| POST | `/api/reconciliations` | 新建（自动计算系统账面与差异，201） |
| PATCH / DELETE | `/api/reconciliations/{id}` | 修改 / 删除 |
| POST | `/api/reconciliations/{id}/adjust` | 按差异生成对账调整流水 |

> ⚠️ `/complete` **必须声明在 `/{recon_id}` 之前**（与 transactions 的 `/trash`、
> closings 的 `/preview` 是同一个坑）。
>
> ⚠️ 查询参数 `accountId` 是显式 `Query(alias=...)` 出来的。**裸写 `account_id`
> 会让前端发来的 `?accountId=` 被静默忽略**，接口照常 200 但返回全部账户的记录 ——
> 不报错，只是别的账户的对账记录混进来。其余列表接口的筛选走 Pydantic 模型（自带
> `to_camel`）所以没这个问题；只有这种「孤零零一个字符串参数」的地方要手动 alias。

### taxonomy · 基础目录

`groups` / `tags` / `parties` / `currencies` / `instrument_kinds` **五套 CRUD 形状一致**，
每套都是 `GET` 列表 / `POST` 新增 / `PATCH` 修改 / `DELETE` 删除。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/instrument-kinds` | 标的类型目录，按 `sort` 升序，每项附 `usageCount`（有多少只标的正在用它） |
| POST | `/api/instrument-kinds` | 新增（201）。`code` 是**人类可读的主键**（`bond`/`fund`/…，`^[a-z][a-z0-9_]{0,15}$`），重复 400；保留代码 `currency` 不可新增 |
| PATCH | `/api/instrument-kinds/{code}` | 只改 `name` / `unit` / `sort`。**不收 `code`** —— 改代码会让引用它的标的失去类型（与 `CurrencyPatch` 同一约定）。`unit`（数量单位，股 / 份 / 张 / 手）是唯一**会被写进凭证摘要**的字段，改它会让后端重建一次分录 |
| DELETE | `/api/instrument-kinds/{code}` | 删除。**仍有标的在用则 400**（`usageCount > 0`），不存在 404 |

> 这张表是「标的类型」的**唯一真相源**：`/api/meta` 每次现读它，`currencies.kind` 与
> `transactions.kind` 存的就是这里的 `code`。此前类型是写死在 `domain/catalog.py` 的
> frozenset，加一种类型（期货当年就是这样）要在好几处同步，漏一处不报错、只是新类型被当成现金 —— 静默退化。
> 现在加类型只需在设置页点一下，不碰代码。
>
> ⚠️ 保留类型 **`currency`（现金）不在这张表里**，也不允许增删改：资金账户认币种、
> 汇率中间价、收支流水全挂在它上面，它是结构性常量（`catalog.CURRENCY_KIND`）。

实现是**手写的 20 个端点**而不是工厂生成：FastAPI 靠函数签名产出 OpenAPI 与入参校验，
工厂闭包会把签名退化成 `**kwargs`，接口文档与校验都会失真。形状统一靠这几段代码
彼此对齐来维持 —— 改动其中一组时，请顺带看另外几组。
列表接口会附带使用次数，删除时自动解除各处引用（`instrument_kinds` 例外：**有引用就拒绝删**，
因为改类型会静默改写历史流水的归类，宁可让用户先撤引用）。

### settings_stats · 设置与统计

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / PATCH | `/api/settings` | 读取 / 更新全局设置（主题、强调色、壁纸、基准币种、结算汇率来源、**通知设置**：站内信开关 + Bark 推送配置） |
| POST | `/api/settings/bark/test` | 按**已保存**的 Bark 配置发一条测试推送（前端固定「先保存、再测试」） |
| GET | `/api/dashboard` | 总览页聚合 |
| GET | `/api/stats?period=year` | 统计聚合（含 `fx` 块：`gain`/`loss`/`net`/`count`/`items`，损益已并入收入/支出）。**原「统计」页 2026-10-14 整页下线**，接口保留给报表中心取数与冒烟测试 |
| GET | `/api/net-worth?date=` | 净资产明细（外币按 `fx_rates` 中间价折算） |
| GET | `/api/fx-pnl?period=` | 已实现汇兑损益（`{range, totals{gain,loss,net,count}, items[]}`）——汇兑明细页数据源。`totals` 与 `detail` **只统计 `exchange` 来源**的分录，买卖差额不再混进来 |
| GET | `/api/liabilities` | **负债管理页**（个人账本专属，企业 / 团队账本 404）：按交易对象归组的欠款读模型 `{totals{outstanding,borrowed,repaid,partyCount}, items[], liabilityAccounts[]}`。口径：经过**负债科目**的往来转账（`transferType≠internal` 且带对象），方向由账户摆位决定（转出腿=负债 ⇒ 借入，转入腿=负债 ⇒ 还款），金额按落库时冻结的 `base_amount` 折算。借出 / 收回（应收方向）不统计 |
| GET | `/api/liabilities/{party_id}` | 某个交易对象的逐笔往来明细（页面点开一张卡时懒加载）。对象不存在时回空列表而非 404（「点开看看」的动作语义）。行内 `direction`（borrow/repay）是**按账户摆位算出来的**，`transferType` 只是用户当时选的类型词、原样保留不参与计算 |

### positions · 持仓（只读）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/positions` | 按标的聚合的持仓读模型：数量 / 累计成本 / 现价 / 市值 / 未实现与已实现损益 / 超卖 / `priced`（该标的是否手工配过价）。**没配过价的标的市值按持仓成本价兜底**（未实现损益为 0），同时在 `unpricedInstruments` 里列出，供界面提示「按成本价估算」。数字全由 `services/positions.py` 算好，前端只渲染。**没有流水的持仓科目不返回**（改了标的代码后原标的整行消失，不留「已清仓」幽灵） |

### investment · 投资（只读，可关停）

> 与 `positions` 的区别：`positions` 是**全账本**的持仓读模型（账户详情页 / 试算平衡表用）；
> `investment` 是**按设置里选中的分组圈定范围**之后的投资视角，多了现金行、投入产出、
> 收益率与已实现 / 待实现损益。两者共用同一批底层函数（`services/positions.py` 只多收一个
> `instrument_codes` 过滤器），所以**不会出现两套数字**。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/investment` | 一次取齐 **8 块**：**范围**（`scope` —— 命中的账户 / 分组 / **被排除的持仓及原因**）· **持仓**（`positions`）· **现金**（`cash`）· **投资分析**（`analysis`，按资产类型归组）· **收益率**（`returns`）· **年度分析**（`annual`，逐年一行；本年未走完则截至今天）· **已实现**（`realized`）· **待实现**（`unrealized`）。<br>**未配置分组 ⇒ `configured=false` + 空数组**（前端渲染引导态，不是 404 也不是空页面）。<br>**持仓归属靠流水派生**：持仓科目没有 `group_id`（后端按标的自动建、用户无增删改入口），所以「某只票算不算投资」由**买入流水的资金腿**（`fundAccountId`）落在哪个账户决定。同标的在范围外补仓 ⇒ 整仓仍纳入，但在 `outOfScopeBuyCount` / `outOfScopeBuyBase` 里显式披露。<br>**范围只是视图**：改分组不会动账本，净资产一分钱不变（冒烟有断言）。<br>⚠️ **关停时本路径 404（不是 500）** —— 关停是把这条路由从**运行期路由表**里真摘掉（启动期配置与设置页热切换走同一套，见 `core/modules_runtime.py`），所以 OpenAPI 里也不会出现它 |
| GET | `/api/investment/returns/series` | **收益率明细表**：`grain=day\|month\|year` × `page` × `size`（默认 50，上限 200），返回 `{grain, page, size, pages, total, start, end, items[]}`。<br>**为什么单独一条路径**：这张表逐日展开有上千行，而**每一行都要独立回放一次组合估值**（`_portfolio_value_at` 按 `up_to` 重算余额 + 取当日汇率），全量算完再切片等于让分页只省渲染、不省数据库。这里**每页只回放 `size + 1` 个日期**，翻页耗时与账本长度无关。<br>`items` 按日期**倒序**（最新在前，与流水页一致）；每一行是 `{date, value, contributed, withdrawn, profit, rate, periodProfit, periodRate}`。<br>`periodProfit = ΔV + ΔW − ΔC` —— **剔掉期间出入金后剩下的本期投资损益**，逐日粒度下就是当日盈亏（不是「两个累计值相减」的同义反复）。<br>`grain` / `page` 越界**夹取**不报错（从「逐日第 30 页」切到「逐年」只剩 1 页时，用户要的是回落而不是白屏）；`size` 超上限才是 422（不封顶等于留一个「一次要回全部明细」的后门）。<br>口径与聚合接口的 `returns` **同源**（共用 `_scope_returns_inputs` / `_portfolio_value_at`），所以表里最新一行的「期末资产 / 累计收益」与页面顶部 KPI 卡片对得上 —— 冒烟与 e2e 都钉了这条。<br>⚠️ **关停时本路径也 404**（随 `modules.investment` 一起从路由表里摘掉） |

### reports · 报表中心（可关停）

> 📌 2026-10-20 由 `ai_panel`（分析报表）更名并**去 AI 化**：`/chat` 端点、
> 组件池两条端点与 LLM 凭据已整体移除，接口面从 9 路径 / 11 操作收敛到 6 / 8。
> 它仍是**唯一在路由层实现 `DataResolver`** 的地方 —— 模块层（`modules/reports`）
> 不许 import 别的功能模块（`modules-no-cross` 契约），所以「组件要读个人模块的统计」
> 这件事做成**协议 + 注入**：`services/intent.py` 只声明需要什么数据，
> 真正的取数由本文件的 `_PersonalDataResolver` 完成。
> 完整链路与已知缺口见 [modules/reports/README.md](../modules/reports/README.md)。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/reports` | 全部面板：`{panels[]}`。`panels` 里每个面板带自己的 `{id, name, icon, layout, widgets, mobileLayout, globalTimeRange}`，存在**账本级** `ledger_settings.module_settings` 的 `reports_panels` 键里（2026-10-21 的 0031 迁移从用户级 `settings` 搬来；**仍不是独立表**）—— 一个用户可以拥有**多个**面板，每个面板各有独立布局 |
| POST | `/api/reports/panels` | 新建面板（`{name, icon}`，`id` 由后端生成；默认图标 `dashboard`） |
| PUT | `/api/reports/panels/{panel_id}` | 改面板名 / 图标 |
| DELETE | `/api/reports/panels/{panel_id}` | 删除面板。⚠️ `len(panels) <= 1` 时 400「至少保留一个面板」 |
| PUT | `/api/reports/panels/{panel_id}/layout` | 保存布局：`{layout[], widgets[], mobile}`；`mobile: true` 只写手机布局 |
| DELETE | `/api/reports/panels/{panel_id}/layout` | 清空面板（布局与组件一起清，**不影响**任何账本数据；`{mobile: true}` 只清手机布局） |
| PUT | `/api/reports/panels/{panel_id}/time_range` | 面板级全局时间范围：`{time_range}` ∈ `30d` / `90d` / `6m` / `1y` / `all` |
| POST | `/api/reports/widget_data` | 刷新单个组件的数据：`{widget}` ⇒ `{ok, widget}`；`validate_widget` 不过则 `{ok: false, errors[]}`（不 500）。⚠️ 七个 Widget 类型 / 7 个 metric / 13 个 data_source 全是**有限枚举**，13 个 `data_source` 在 `_PersonalDataResolver` 里**都有分支**（2026-09-30 复核）。按取数通道分三档：**2 个走核心层**（`net_worth_trend`、`asset_structure`）· **3 个直接查仓**（`recent_transactions` / `account_list` / `installment_schedule`）· **8 个真必须问 personal**（消费统计口径 + 逐日收支 `daily_income_expense` + 分组余额 `account_balance`，它与仪表盘「账户结构」是同一份数据，留在 personal 是**故意的**）。投资 / 分期 / 折旧**仍没有任何通路**，见模块 README 的「已知缺口与边界」 |

> ⚠️ **关停时上面每一条路径都 404**（随 `modules.reports` 一起从运行期路由表里摘掉）。
> 关掉之后：侧栏没有入口、`#/reports/**`（老地址 `#/ai_panel/**`）回退总览、
> 「模块管理」里报表中心卡片上的设置齿轮消失（该卡片只剩「启用」按钮），
> 但**已保存的面板布局与组件配置原样保留**。

### closings · 月末结账

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/closings` | 结账计划：`{items[], closedPeriods[], suggestedPeriod, nextClosablePeriod, selectableRange, permissions, today, summary}`。`items` 同时含未结账期间与已结账空月份，并逐项给出 `closeBlock` / `reopenBlock` / `canClose` / `canReopen`；仅企业 / 团队账本可用，个人账本 `404 closing_not_supported` |
| GET | `/api/closings/preview?period=YYYY-MM` | 结账预览（**不落库**）：结转额 + 期末净资产 + `closable` / `alreadyClosed` / `closeBlock` / `previewToken`。与真正结账走同一段 `_schedule` / `_snapshot`，不会「预览一个数、结账另一个数」 |
| POST | `/api/closings` | 执行结账（入参 `{period, note?, previewToken?}`，201）：仅 owner / admin；在账本锁内判定强制顺序后封存期间并生成结转损益凭证。传了 `previewToken` 但数据已变化 ⇒ `409 preview_stale`；重复结账 ⇒ `409 period_already_closed` |
| DELETE | `/api/closings/{period}` | 反结账：仅 owner / admin，只允许从最晚已结期间开始逆序撤销；删记录并通过 `scope_from_periods` 重算后续期间（结转凭证随之撤销） |

> ⚠️ `/preview` **必须声明在 `/{period}` 之前**，否则 `preview` 会被当成期间去解析
> （与 transactions 的 `/trash` 是同一个坑）。
>
> 结账的**封存**是拦在写路径上的：`services/closing.assert_period_open()` 是唯一入口，
> 任何会改动某一天账务的写操作都必须先调它；整本账导入 / 重置 / 清空走
> `assert_ledger_open()`。角色判据唯一出口是 `domain/ledger_roles.py`，顺序判据唯一出口是
> `domain/closing.py::evaluate_close_order / evaluate_reopen_order`。路由只解析参数与调 service。

### fx_rates · 每日汇率中间价

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/fx-rates` | 查询中间价（可按币种 / 日期范围筛选） |
| PUT | `/api/fx-rates/{currency}/{date}` | 写入 / 更新单日中间价（upsert） |
| POST | `/api/fx-rates` | 批量写入中间价 |

### journal · 分录只读（账务口径）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/journal/trial-balance?asOf=` | 试算平衡表：逐科目借方 / 贷方合计 + 余额 + 合计行 + `balanced`。**截至某日**（`asOf` 缺省为全部）。可直接当账务健康检查 |
| GET | `/api/journal/entries?period=&q=&sourceType=&accountId=&page=&pageSize=` | 凭证明细（日期倒序）：每张凭证的分录行 + 借贷是否配平 + **`voucherNo` 凭证号** + 全表 `unbalanced` 计数。支持关键词 `q`（模糊匹配摘要）、来源 `sourceType`、科目 `accountId`、`page`/`pageSize`（≤100）筛选与分页。期初建账凭证的 `sourceType` 为 `initial`。分录行里 `label` 是**凭证要显示的科目名**（买卖凭证由后端合成成「资金账户·腿类型」，如 `现金钱包·股票` / `现金钱包·现金`；其余就是科目本名），`isQty` 标出**数量腿**（买卖的持仓那一条）—— 它的 `amount` 是**数量**（`qty_minor` 口径）、`rate` 是成交单价、`unit` 是数量单位 |

> ⚠️ `sourceType` / `accountId` / `pageSize` 必须显式 `Query(alias=...)` ——
> 与对账接口（本文件上方）是同一类坑。裸写 `source_type` / `account_id` /
> `page_size` 会让前端发来的 camelCase 参数被**静默丢弃**：接口照常 200，
> 列表照常渲染，只有「来源 / 科目 / 每页条数」三处筛选点了没反应。
> 这类失效**不会报错**，所以 `frontend/tests/e2e_test.py` 里钉了一条
> 真实点击筛选栏的断言，改动本接口的参数名时它会红。
>

> **凭证号**（`voucherNo` / `voucherSeq` / `voucherPeriod`）由
> `services/journal.voucher_numbers()` **现算、不落库**：按会计期间（月）分组，
> 期内按「日期 → 单据创建时间 → 单据 id」升序编号，形如 `记-202608-0001`
> （**不是凭证 id** —— 分录全量重建时凭证 id 会重生成，拿它排序会让同一天几张凭证
> 每次写操作后互换号）。
> 前缀按来源分「字」——业务流水 `记`、月末结转 `结转`、对账 `对账`；
> 期初建账（日期是 `OPENING_DATE` 哨兵）不属于任何会计期间，单独成组且不带期间段，
> 即 `期初-0001`。编号扫**全表**而非当前筛选页，否则同一张凭证在「本月」与
> 「全部」下会拿到两个号。

> 与 `settings_stats` 的分工：那边是**业务口径**（收支统计、汇兑损益），
> 这里是**账务口径**（借贷是否配平、科目余额）。两者数据同源（都读分录），
> 但回答的问题不同 —— 这里回答的是「账有没有记错」。

### financial_statements · 财务报表（系统级，不可关停）

> **只读不写、只调不算**：余额与估值一律回 `services/balances.py`（唯一出口），
> 本组只把科目余额交给 `modules/financial_statements/domain/statements.py` 分组。
> 仅企业 / 团队账本可用（个人账本 404）。**系统级模块**（`MODULES` 里 `system: true`），
> 与其余模块不同 —— 它不可被设置页关停，但路由仍经 `module_runtime` 注册。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/financial_statements/balance-sheet` | 资产负债表：`asOf` 截至日（含）；资产按市值、备抵科目作减项、未实现损益单列 |
| GET | `/api/financial_statements/income-statement` | 利润表：`period`（`month` / `3m` / `year` / `custom` / `all`，缺省 `all`）+ `from` / `to` |
| GET | `/api/financial_statements/cash-flow` | 现金流量表（直接法）：`period` + `from` / `to`；经营活动 / 投资活动 / 筹资活动 |

> ⚠️ 资产负债表的「资产按市值」与试算平衡表的「按成本」是**唯一差别**；
> 两处口径都从 `services/balances.py` 取，别各算一份。

### database · 数据库设定

对应前端「设置 · 系统设置」标签（合并了原来的「数据库」与「数据管理」两页）。
四个接口，其中两个是**不可逆 / 需重启**的敏感操作，所以都走了单独的确认闸，
别把它们当普通 CRUD 看。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/db/info` | 数据库总览：**老字段**（`url`/`driver`/`backend`/`capabilities`，系统设置标签在用）+ `running`/`configured`/`restartRequired`/`configPath`/`configWritable`/`envLock`/`envLockHint`/`pool`/`options[]`/`storage[]`+ **`system`（系统信息：`version`/`label`/`api`/`orm`/`schemaVersion`）**。
  `system` 挂在同一个接口上而不是新开一个：设置页本来就会发这个请求，多一个接口就多一次往返，而版本号是纯内存常量。**版本号真相源 = `app/core/version.py`**，发版本只改那里 |
| PUT | `/api/db/driver` | 切换驱动（`DatabaseSwitchIn`）。**只写配置文件，当前进程不换库** —— 响应里 `configured` 变、`running` 不变，`restartRequired=true` 就是前端弹「需要重启」的根据 |
| POST | `/api/db/test` | 试连目标库（`DatabaseSwitchIn`），**不改任何数据、不建表**。连不上也返回 200 + `ok:false` + `error`，否则页面只会看到「加载失败」 |
| POST | `/api/db/purge` | ⚠️ **清除账本数据**（`DatabasePurgeIn`，必须 `confirm=true`，否则 400）。比 `/api/state/clear` 更彻底：连币种 / 分组 / 标签 / 对象 / 汇率中间价一起清，只重建默认目录 + 系统科目 |

> ⚠️ 两个语义坑，改这块之前先看：
> 1. **切换驱动不会迁移数据**。新库如果是空文件，首次启动会建表并灌示例数据；
>    原库文件不会被删除，切回去还在。前端必须把这两件事都写进确认弹窗。
> 2. **`purge` ≠ `clear`**。`clear` 保「用户攒下来的分类体系」（币种/分组/标签），
>    `purge` 连这个也不留，回到出厂状态。两者都不可撤销，别互相顶替。
>
> `LEDGER_DB_URL` / `LEDGER_DB_DRIVER` 一旦设置就**接管**驱动选择，此时
> `PUT /api/db/driver` 会被拒（`envLock` 非空），前端据此禁用切换并说明原因 ——
> 否则用户会以为改配置文件没生效。

### modules · 功能模块管理（热切换）

对应前端「设置 · 模块管理」标签。两个接口。与上面那组最大的区别是
**开关点了立刻生效、不需要重启** —— 它真的会把路由从运行期路由表里摘掉 / 装回
（`app/core/modules_runtime.py`），写回 `config.yaml` 只是让重启后仍然记得这个选择。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/modules` | 模块清单：每项带 `label` / `summary` / `impact`（关停后用户会看到什么变化）/ `entry`（入口地址），以及 `running`（此刻路由表里挂没挂）/ `configured`（下次启动会用的值）/ `pending`（两者不一致）/ `envLocked`。外层还有 `configPath` / `configWritable` / `count` / `enabledCount` |
| PUT | `/api/modules` | 启用 / 停用（`ModuleSwitchIn`：`name` + `enabled`）。**先写 `config.yaml`、再动运行期路由表**，返回切换后的整份快照 + `changed`（幂等：配置与运行期都已是目标态就不写盘） |

> ⚠️ 三个坑，改这块之前先看：
> 1. **关停 = 路由真的消失**，不是「挂一条永远返回 404 的路由」。后者会让 OpenAPI
>    继续列出这个接口 ——「说关了、其实还在」是最难查的一类半关停。所以热切换
>    还要顺手清掉 `app.openapi_schema`（缓存不清，`/docs` 会一直展示旧接口列表）。
> 2. **路由必须插回原位置**：`main.py` 末尾挂着 `app.mount("/", StaticFiles(...))`，
>    挂在根上的静态托管会吞掉**后注册**的路径。把路由简单 append 回去的实现，
>    表现是「关掉再打开之后 404」，而启动态一切正常、极难定位。
>    位置算法见 `modules_runtime.py::_insert_at`（核心路由之后、按声明顺序排）。
> 3. **顺序不能反**：先 `write_module` 落盘、后动运行期路由。反过来的话，
>    写盘一旦失败，用户看到的是「页面说关了、重启后又自己开回来」。
>
> 关停**不删数据、不清配置**：持仓科目、流水、已选的投资分组全部原样保留，
> 重新启用后一切复原（冒烟有断言）。被 `LEDGER_MODULES_<NAME>` 接管时 `PUT`
> 会被拒（400）—— 写进文件的值重启后也会被环境变量覆盖，让用户以为开关失灵。
>
> ⚠️ **前端的开关判据是 `GET /api/meta` 的 `modules` 段，它取的是运行期状态**
> （`module_runtime.snapshot()`），不是配置里写的值。这里曾经读配置快照，
> 结果「接口 404 了、菜单还在」——**一次 e2e 才把它抓出来**。判据必须是
> 「此刻到底挂没挂」，配置只回答「下次启动该怎样」。

### wardrobe · 电子衣柜（可关停）

> **9 条路径 / 18 个操作**（**相册模型**：衣物 5 + 类型 4 + 搭配 5 + 设置 2 + 照片规格化 1，
> 外加聚合快照 `GET /api/wardrobe` 1 个操作）。
> ⚠️ 别按「衣物 5 + 类型 4 + 搭配 5 = 15」就收工 —— `GET /api/wardrobe` 是聚合快照，
> `GET/PUT /api/wardrobe/settings` 与 `POST /api/wardrobe/attachments/{id}/normalize`
> 是2026-10-11「照片统一规格」那次加的三条共 4 个操作，容易漏。
> 模块细节见 [modules/wardrobe/README.md](../modules/wardrobe/README.md)
> 与 [docs/模块/电子衣柜模块.md](../../../docs/模块/电子衣柜模块.md)。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/wardrobe` | 衣柜快照（衣物 + 类型 + 搭配 + 概览 + 枚举字典）—— **一次取全**，前端切标签不再重取 |
| GET | `/api/wardrobe/items` | 衣物列表（`slot` / `typeId` / `season` / `status` / `keyword` 筛选） |
| GET | `/api/wardrobe/items/{id}` | 衣物详情 |
| POST | `/api/wardrobe/items` | 新增衣物（201，`WardrobeItemIn`：槽位 / 类型 / 材质 / 季节多选 / 存储位置 / 状态 / 备注）。类型与槽位不一致 ⇒ 400 |
| PATCH | `/api/wardrobe/items/{id}` | 更新（`WardrobeItemPatch`，PATCH 语义）。改槽位时类型自动置空 |
| DELETE | `/api/wardrobe/items/{id}` | 删除衣物（**软删除**，进 `deleted_at`；返回 `outfitsDetached` —— 它在多少处搭配里被摘掉） |
| GET | `/api/wardrobe/settings` | 衣柜专属设置（照片统一规格 `wardrobePhotoSize` / `wardrobePhotoMatting` + 陈列框格子顺序 `wardrobeOutfitOrder`，落在 settings 表，不在全局设置中心） |
| PUT | `/api/wardrobe/settings` | 更新衣柜设置（PATCH 语义，`WardrobeSettingsPatch`：边长 256~2000 / 抠图开关 / `wardrobeOutfitOrder` 五键全排列） |
| POST | `/api/wardrobe/attachments/{id}/normalize` | 衣柜照片规格化：按当前设置做**边缘泛洪抠图 + 统一为正方形白底 JPEG**，把附件 `file_key` 换成处理后文件（原图留在存储里不删）。非 `refType=wardrobe` 的附件 ⇒ 400 |
| GET | `/api/wardrobe/types` | 类型列表（每项带 `usageCount`） |
| POST | `/api/wardrobe/types` | 新增类型（201，`WardrobeTypeIn`：名称 + 槽位 + 排序）。同用户同槽位重名 ⇒ 400 |
| PATCH | `/api/wardrobe/types/{id}` | 更新（`WardrobeTypePatch`）。改槽位时**在用 ⇒ 400** |
| DELETE | `/api/wardrobe/types/{id}` | 删除类型（**硬删**；**仍有衣物在用 ⇒ 400**） |
| GET | `/api/wardrobe/outfits` | 搭配列表（四个位置与配饰位解析成衣物卡片摘要，附 `seasons`） |
| GET | `/api/wardrobe/outfits/{id}` | 搭配详情 |
| POST | `/api/wardrobe/outfits` | 新增搭配（201，`WardrobeOutfitIn`：上装 + 下装 + 鞋子 + 外套 四位置，各位置可空但**槽位必须对** —— 鞋子上上衣位 / 外套位 ⇒ 400；`accessoryItemIds` 可选配饰 0~N；`seasons` 适用季节 0~N 白名单校验） |
| PATCH | `/api/wardrobe/outfits/{id}` | 更新（`WardrobeOutfitPatch`；`accessoryItemIds` / `seasons` 未提交=保持 / 空列表=清空） |
| DELETE | `/api/wardrobe/outfits/{id}` | 删除搭配（**软删除**；四个位置与配饰里的衣物都不受影响） |

> 🚨 **与账本完全脱钩**：衣柜有自己的类型目录（`/api/wardrobe/types`），**不是** `/api/tags` ——
> 它不进账本标签表、删账本也不删它。衣物**不是资产**，不参与余额 / 净资产 / 试算平衡，
> 衣柜里也没有任何金额字段（入手价在相册化重构中移除）。
> 照片走通用附件接口（`refType=wardrobe`），不在本路由开第二套上传端点。

### assets · 资产管理（可关停）

> **15 条路径 / 26 个操作**（家当 6 + 分类 4 + 附件分组 4 + 换组 1 + 流水关联 3
> + 关联规则 5 + 回收站 3；其中家当族的 `GET /api/assets` 是聚合快照，
> 附件分组 4 个操作分在 `/items/{id}/albums` 2 条与 `/albums/{album_id}` 2 条两条路径上）。
> 模块细节见 [modules/assets/README.md](../modules/assets/README.md)
> 与 [docs/模块/资产管理模块.md](../../../docs/模块/资产管理模块.md)。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/assets` | 资产快照（资产 + 分类 + 概览 + 枚举字典） |
| GET | `/api/assets/items` | 资产列表 |
| GET | `/api/assets/items/{id}` | 资产详情 |
| POST | `/api/assets/items` | 新增资产（201，`AssetItemIn`） |
| PATCH | `/api/assets/items/{id}` | 更新（`AssetItemPatch`） |
| DELETE | `/api/assets/items/{id}` | 删除资产（**软删除**） |
| GET | `/api/assets/categories` | 资产分类列表（每项带 `usageCount`） |
| POST | `/api/assets/categories` | 新增分类（201，`AssetCategoryIn`） |
| PATCH | `/api/assets/categories/{id}` | 更新（`AssetCategoryPatch`） |
| DELETE | `/api/assets/categories/{id}` | 删除分类（**仍有资产在用则 400**） |
| GET | `/api/assets/trash` | 回收站列表（已软删除的资产） |
| POST | `/api/assets/trash/restore` | 从回收站恢复资产 |
| POST | `/api/assets/trash/purge` | 彻底删除回收站资产（**不可恢复**） |
| GET | `/api/assets/items/{id}/albums` | 某件资产的附件分组列表 |
| POST | `/api/assets/items/{id}/albums` | 新增附件分组（201） |
| PATCH | `/api/assets/albums/{album_id}` | 更新附件分组（改名 / 改图标 / 改排序） |
| DELETE | `/api/assets/albums/{album_id}` | 删除附件分组（**其下附件回落为未分类**，附件本身不删） |
| PATCH | `/api/assets/items/{id}/attachments/{attachment_id}/album` | 把某个附件换到另一分组（**路径强制带 `itemId`** —— 分组作用域是「某件资产」，不能只按附件定位） |
| GET | `/api/assets/items/{id}/links` | 该资产已关联的流水（含**墓碑行**：`excluded=true` 表示用户手动解除过，规则不会把它加回来） |
| POST | `/api/assets/items/{id}/links` | 关联流水到资产（201，**幂等**） |
| DELETE | `/api/assets/items/{id}/links` | 解除关联（**不删流水**；打 `excluded` 软删标记，不是硬删行） |
| GET | `/api/assets/items/{id}/rules` | 某件资产的关联规则 |
| POST | `/api/assets/items/{id}/rules` | 新增关联规则（201，`AssetLinkRuleIn`） |
| PATCH | `/api/assets/items/{id}/rules/{rule_id}` | 修改关联规则（`AssetLinkRulePatch`） |
| DELETE | `/api/assets/items/{id}/rules/{rule_id}` | 删除关联规则（**已关联的流水不动**） |
| POST | `/api/assets/items/{id}/rules/apply` | 立即应用规则（**幂等，只增不减**） |

> ⚠️ **附件分组（`asset_albums`）不是核心附件表**：附件的上传 / 预览 / 软删除走核心
> `/api/attachments`（`refType="asset"`），本模块只额外管「分组」这一个概念 —— 分组作用域是
> 「当前用户 + 某一件资产」，**同名冲突只在同一资产内判定**（见
> [repositories/README.md](../repositories/README.md) 的 `AssetAlbumRepository`）。
> 🚨 分组是**硬删**：删组要把该组附件整体置空回落「未分类」，而物理文件一律保留。
>
> ⚠️ **流水关联的三种「不」**：① 不删流水（`DELETE /links` 只打 `excluded` 墓碑）；
> ② 规则**只增不减**（`apply` 幂等，绝不因为规则没命中就抹掉用户手动加的关联）；
> ③ 关联是**读账本**（匹配只读 `transactions`）但**不写账本** —— 见
> [docs/模块/资产管理模块.md](../../../docs/模块/资产管理模块.md) §「硬边界」。

> 与 `wardrobe` 刻意**同构**（同样的快照 + 列表 / 详情 / 增改删两族形状），但有两处不同：
> ① **分类是可自定义的真表**（`asset_categories`）而非枚举 —— 与 `instrument_kinds` 同一个思路；
> ② 分类走 `category_id` **单值外键**，一件资产只属于一个分类 ⇒ **不涉及关联表**，
> 而衣柜的季节是多值（`wardrobe_item_seasons` 关联表，2026-10-10 相册化重构后取代旧标签表）。
>
> 🚨 同样**与账本完全脱钩、不产生流水**：家当的增删改不影响余额 / 净资产。
> 「把一件东西记成一笔支出」是流水页的事，两件事刻意不联动（同电子衣柜）。

### audit · 操作日志（只读，核心常驻，不可关停）

> 🚨 **全库唯一一组「只有读、没有写」的路由**：日志由
> `services/audit.py::AuditMiddleware` 在每次**成功的写请求**之后自动落库，
> 应用层**不提供**写入端点（那等于允许伪造审计记录）。
> 它没有「账本 id」查询参数 —— 账本一律取自令牌的 `default_ledger_id`；
> 三种观察范围里**日志页只走缺省的 `ledger`**，`mine` / `all` 留给 `?scope=` 直连排查
> （非管理员传 `all` 会被**静默降级**成 `ledger`，不是 403）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/audit/logs` | 列表（筛选 + 分页）：`scope` / `userId` / `action` / `targetType` / `targetId` / `dateFrom` / `dateTo` / `q` / `page` / `size` |
| GET | `/api/audit/overview` | 概览：操作人清单 + 计数（下拉选项与 `/logs` 同一范围统计） |

> ⚠️ `/api/audit` 整个前缀在 `domain/audit.py::_SKIP_PREFIXES` 里 ——
> 否则翻一页日志就多一条日志。

### ledgers · 多账本（核心常驻，不可关停）

> 11 个操作。设计文档见 [`docs/核心/多账本与企业级用户体系设计.md`](../../../docs/核心/多账本与企业级用户体系设计.md)。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/ledgers` | 列出**我能访问的**账本（**拥有的 ∪ 被分享的**；查询在 `routers/ledgers.py::list_ledgers` 内联，两段 `select` 按 id 去重后并集） |
| POST | `/api/ledgers` | 创建账本（201，`LedgerCreateIn`）。`kind` = `personal` / `team` / `enterprise`；**同时播种该账本的基础数据**（根科目 / 系统科目 / 标的类型目录） |
| GET | `/api/ledgers/{id}` | 账本详情 |
| PATCH | `/api/ledgers/{id}` | 修改（`LedgerPatch`。**不收 `baseCurrency`** —— 账本已有流水后换本位币会让历史分录的汇率失去意义） |
| POST | `/api/ledgers/{id}/archive` | 归档账本 |
| DELETE | `/api/ledgers/{id}` | 删除账本（**级联硬删**该账本全部数据）。⚠️ **不再连带清掉用户级设置** —— 那是 per-user 的，不属于任何账本 |
| PUT | `/api/ledgers/default/{id}` | 切换**当前激活账本**（前端顶栏账本切换器调它） |
| GET | `/api/ledgers/{id}/members` | 成员列表（**显示用户名**，不只给 user_id） |
| POST | `/api/ledgers/{id}/members` | 添加成员（`LedgerMemberAdd`） |
| PATCH | `/api/ledgers/{id}/members/{user_id}` | 修改成员角色（`LedgerMemberPatch`） |
| DELETE | `/api/ledgers/{id}/members/{user_id}` | 移除成员 |
| POST | `/api/ledgers/{id}/recompute` | 人工触发**全量重算**（诊断 / 兜底修复，`maintenance_forced`）。返回 `RecomputeReport` 信封 |
| GET | `/api/ledgers/{id}/recompute/preview` | 预览「本次变更将会重算的范围与原因」（不含具体流水时退化为 `global` 预览） |

> 🚨 **这一组是核心层、不可关停** —— 账本表**就是**所有 per-ledger 表的隔离边界载体
> （`base.py` 的 `before_create` 事件同时注入 `user_id` + `ledger_id`）。
> 也正因如此 `LedgerRepository` / `LedgerMemberRepository` 是本层**唯一两个
> `user_scoped = False` 且 `ledger_scoped = False`** 的仓储：不能按边界字段过滤自己，
> 查询一律由调用方手动传 `filters`。
>
> 路径参数是 `{ledger_id}`（不是 `{id}`）—— 与其余资源的 `{account_id}` / `{tx_id}`
> 同口径，避免一个文件里出现两种 id 命名。

---

## 依赖关系

- **依赖**：`core`（`Depends`）、`schemas`（入参）、`services`（业务）、
  `repositories`（`Repositories` 类型与少量直查）、`domain`（枚举与周期，少量）
- **被依赖**：`main.py`
- **不变式**：路由层**不能** import 别的 router，也不能直接操作 Session

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一个接口 | 本文件加路由 → `services/ledger.py`（写）、`state.py`（读聚合）或 `fx.py`（汇率推算）加函数 → `schemas/contracts.py` 加入参 |
| 加一个**查询参数** | 名字必须是 camelCase：用 Pydantic 模型（自带 `to_camel`）或 `Query(alias="xxxYyy")`。**裸写 snake_case 的后果是前端 `?xxxYyy=` 被静默忽略**（200 但筛选没生效）—— 已经踩过 |
| 加一个「表单边填边看」的预览接口 | 照 `cycle-preview` / `fx-preview` 的样子做成 `GET`，**不落库**，且必须复用落库路径上的同一批函数，保证预览口径 = 落库口径 |
| 加一个会改配置 / 换库的接口 | 照 `database.py`：独立的 `APIRouter(prefix=...)`，探测类接口永远 200 + `ok` 字段，破坏性接口必须带 `confirm` 闸 |
| 加一个新模块文件 | 建文件后**必须**去 `app/main.py` 的 `include_router` 列表登记 |
| 加一种**标的类型** | **不用改代码**：设置页「标的类型」卡片增删改即可（写进 `instrument_kinds` 表）。只有要改**默认种子**才动 `domain/catalog.DEFAULT_INSTRUMENT_KINDS`（只影响新建库） |
| 改返回结构 | 优先改 `services/serializers.py`，不要在路由里手搓字典 |
| 接口 404 | 检查 `main.py` 是否漏挂（尤其 `taxonomy` / `settings_stats` 这类多 router 模块，现在是 5 个 / 3 个） |
