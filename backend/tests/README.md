# 测试 · tests

> 接口级冒烟测试：**对着真实运行的服务发 HTTP 请求**，覆盖读、写、校验、聚合、导入导出。

本目录 31 个脚本（`ls tests/*.py`，2026-11-06 实测），职责不同：

| 脚本 | 跑法 | 作用 |
| --- | --- | --- |
| `smoke_test.py` | **默认可直接跑**（自起临时实例，见下） | **1305** 项接口断言（2026-10-20 实测） |
| `attachment_cache_test.py` | **默认可直接跑**（TestClient + 临时库，**不起服务**） | 附件缓存回归（**P0 + P1**）。§1–§4（P0 · 2026-10-12）：webdav 流式代理与 local 302 两条预览路径的 `Cache-Control` / `ETag` / `If-None-Match → 304`，无 sha256 的存量行不误 304，404 / 鉴权 / 路径穿越不回归。§5（P1 · 2026-10-13）：磁盘读缓存 —— 首访回源落盘、二访命中不再回源、`.part` 半成品原子换名与清理、去重共享 `file_key` 的删除传播（**无存活引用才扫副本**）、上传预热、`local` 引擎不参与。共 **70 项**。**2026-10-20 实测：70 通过 / 0 失败** —— 此前那条 §5.4「上传后缓存已有副本（零成本预热）」的机器相关红已按当时的建议修掉：测试自己把 `settings.storage_engine` **钉成 `webdav`**（原本只替身了 `WebDAVProvider.store`、引擎却沿用 `config.yaml` 的 `local`，而 `local` 下上传路径**按设计不写缓存**，于是必红） |
| `multi_ledger_test.py` | **默认可直接跑**（TestClient + 临时库，**不起服务**） | 多账本骨架回归（2026-10-14）：`POST /api/ledgers` 建出来的**第二本**账本必须**立刻**自带五个根科目 + 系统科目 + 分类树（不是等重启后由骨架回填补上）；两本账本科目 id 不相交、作用域后缀互不出现；新增收支分类可见且父指针落在**本账本**的根；不传 `parentId` 也不落到别的账本；拿别的账本的科目当 `parentId` ⇒ 400；骨架回填补丁幂等。临时库经 `LEDGER_CONFIG_PATH` 注入。共 **34 项** |
| `plans_schedule_test.py` | **pytest 风格**，也可 `python tests/plans_schedule_test.py` 直接跑（自带 `__main__`） | 排期算法回归：等额本息「月供取整偏差」与四种还款方式的不变量。纯 `domain/` 计算，**不碰库、不起服务** |
| `audit_test.py` | **默认可直接跑**（TestClient + 临时库，**不起服务**） | 操作日志（审计）回归（2026-10-15）：**三道闸 + 跳过清单**（读请求 / `/api/auth/login` / `/api/audit` 自己 / 用 POST 表达的只读操作 / `/api/mcp` RPC 入口都不记）、**动作判据优先看路径**（`batch-purge` 记 `purge` 而非 `create`、`reset-demo` 记 `clear`）、**只记 `status < 400`**（回滚掉的写请求不落库 —— 记它等于假证据）、`action`/`target_type`/`target_id`/`method`/`path`/`status` 逐字正确且中文名由后端给、**三种范围互不串味**（非管理员的 `all` 静默降级成 `ledger`，不是 403）、两个「刻意不」（不建外键 / 不吃 `TimestampMixin`）；另钉住「记账人」链路两节：**§4**（`transaction_out()` 下发 `userId`，且 `/api/state.members` 能把它翻成名字）、**§4b 姓名必须由后端给**（共享账本 A/B 两人各记一笔 ⇒ 各带本人 `actor.displayName`；**把 B 移出账本后那笔流水仍显示真名** —— 只给 `userId` 时界面会渲染成裸 id `u_xxx`，实测复现过；`/api/state` / 详情 / 回收站 / JSON 导出四条读路径同口径；**写接口恒不下发名字**：写的人就是请求者本人，成员表里翻得到）；**§4c 按记账人筛选 + 导出列**（下拉取值域由后端下发且**含已被移出账本的人** —— 拿成员表当取值域就会「看得见他的账、却筛不出他」；按 A / 按 B 各筛只剩各自那笔；`__system__` 哨兵是**真筛选**而非「不筛选」；取值域用**去掉记账人条件**的那份 filters 统计 —— 否则一选人就少一半选项；CSV 表头新增 `userId` / `actorName` 且导出跟着筛选走；出参 `recurringId` 与 `installmentId` / `incomeShareId` 对齐）。临时库经 `LEDGER_CONFIG_PATH` 注入。共 **160 项** |
| `scheduler_test.py` | **默认可直接跑**（TestClient + 临时库，**不起服务**） | 后台调度 job 回归（2026-10-15）：**真调 job 函数本体**（`_execute_due_plans` / `_execute_due_shares` / `_check_due` / `_scan_rules`）—— 修复前六个真测试里**零覆盖**。钉死「定时生成的数据必须落在实体自己所属的账本里」：流水 / 摊销 / 站内信 / 派生任务的 `ledger_id` 非空且可在列表里看见、`user_id` 为空（前端显示「系统」）；凭证重建后科目 `id` 全部真实存在（不再有裸 `gl_equity`）；**单点失败不拖垮整批、也不留残账**（保存点）；两本账本一起跑互不串味；无作用域调 `rebuild_journal` **必须抛错**（原先那条分支会删**整张** journal 表）；系统路径取设置回退到**账本 owner**；**§2 另钉住「按记账人筛选」**（列表行带 `recurringId == plan_id`、取值域里有「系统」那一桶、按「没有记账人」筛正好筛出 job 那笔、而按**请求人自己**筛**筛不出**它 —— job 记的是系统身份）。临时库经 `LEDGER_CONFIG_PATH` 注入。共 **60 项** |
| `bark_test.py` | **默认可直接跑**（TestClient + 临时库，**不起服务**；所有 `requests.post` 都被替身接住，**不发任何真实推送**） | Bark 推送回归（2026-10-16）：多设备 Key / 图标 / 级别 / **端到端加密**。钉四件事：①**取值归一** —— 多 Key 三种分隔符 + 整条地址只取尾段、去重保序；级别**大小写敏感**（`timesensitive` 必须落 `None`，因为 Bark 会静默忽略它并退回默认级）。②**加密口径与 Bark 逐字一致** —— 用 Bark 官方 `docs/encryption.md` 给出的**两条已知答案向量直接比对密文**（自转自解的自洽测试证明不了口径对不对：密钥当 base64 解、漏了 PKCS7 都照样自洽）；九种「AES128/192/256 × CBC/ECB/GCM」组合再用独立实现解回原文；IV 长度 CBC16/ECB无/GCM12 且每次随机。③**请求体形状** —— 单设备走 `device_key`（`device_keys` 要求 bark-server ≥2.1.9）、多设备走数组、**加密时请求体只有 `ciphertext`/`iv`，正文 / 标题 / 分组 / 铃声 / 图标 / 级别一个字都不外泄**，且手机解出来的内容与明文路径同一份。④**设置接口往返** + **密钥长度与算法不匹配在保存那一刻就 400**（否则手机上只显示 `Decryption Failed`，Bark 不会说哪里错，事后查不出来）。另钉住一处**实测踩到的假成功**：多设备走 `device_keys` 时服务端回执是「顶层 `code` 恒 200 + 逐台结果在 `data[]` 里」，只看顶层 code 会把「三台全部 400」报成「已发送」—— 现按逐台数一遍，全失败 / 部分失败一律算失败并说清几台到了。临时库经 `LEDGER_CONFIG_PATH` 注入。共 **67 项** |
| `enterprise_test.py` | **默认可直接跑**（`python tests/enterprise_test.py`，自带 `__main__`，自起临时实例） | 企业账本端到端（2026-10-19）：建企业账本 → 科目表按会计准则播种（`e1_*` 骨架 + 五个根 + 系统科目）、记 N 借 M 贷借贷凭证（流水 / `voucher_lines` / 分录三层自洽）、借贷不平被拒（422 / 400 挡在落库之前）、试算平衡、科目余额从分录反推、结账分派损益科目。共 **51 项** |
| `migration_0028_test.py` | **默认可直接跑**（`python tests/migration_0028_test.py`，自带 `__main__`；**造一个只升到 0027 的老库**，不起服务） | 0028 迁移的**老库升级路径**：老 `settings.module_overrides` JSON → 两本账本各一行 `ledger_settings` 且内容逐字一致；旧列被 DROP。smoke / multi_ledger / enterprise 全是全新库（迁移链从头跑到 head），0028 的回填分支天然空转，只有本测试走得到 |
| `migration_0029_test.py` | **默认可直接跑**（`python tests/migration_0029_test.py`，自带 `__main__`；**造一个只升到 0028 的老库**，不起服务） | 0029 迁移的**老库升级路径**：老 transfer 流水升级后 `transfer_type` 落在 `internal`（NOT NULL DEFAULT，非 NULL 非空串）；downgrade 真删列（batch 模式建新表拷数据那条路）；再 upgrade 幂等 |
| `migration_0038_test.py` | **默认可直接跑**（`python tests/migration_0038_test.py`，自带 `__main__`；**造一个只升到 0037 的老库**，不起服务） | 0038 迁移的**老库升级路径**：老 `settings` 上的外观 8 列（theme / accent / 壁纸×4 / 涨跌色 / 收支色）→ 每本账的 `module_settings.appearance` 段；**只搬显式设过的键**（值 == 列默认不搬、`wallpaper_custom` NULL 不搬 —— 三态语义保持）；旧列被 DROP；downgrade 用第一本账的值还原；再 upgrade 幂等。smoke / e2e 全是全新库（回填分支空转），只有本测试走得到。共 **6 项** |
| `check_doc_counts.py` | **不需要起服务**，`python tests/check_doc_counts.py` | 断言文档里写死的计数与代码一致 |
| `tx_types_test.py` | **默认可直接跑**（纯静态 + AST，**不起服务、不碰数据库**；也可被 pytest 收集） | **交易类型单一真相源的护栏**（2026-10-20，随 `domain/tx_types.py` 落地）：①`schemas.TxType` 契约 ↔ `USER_TX_TYPES` ↔ 个人 / 企业两侧 `TRANSACTION_TYPES` 逐字互校；②`TX_SEMANTICS` 逐型事实齐备、谓词与语义集合自洽、`domain.balances` / `cost_basis` / `double_entry` 的常量是**同一对象**（不是各自又抄一份字面量）；③**AST 扫描全后端，禁止 `tx.type == "expense"` 这类字面量比较**（注释与文档字符串不算）；④前端 `forms/tx-form.js` 与 `views/tx.js` 必须覆盖全部用户可建类型；⑤**不许「加载了 tx_types 的符号却从没绑定」** —— 这条是被真实事故逼出来的：漏 `import EXPENSE` 时 **import 不报错**（名字只在函数体内用），要到 `POST /api/transactions` 才 500。共 **21 项** |
| `module_settings_test.py` | **默认可直接跑**（读 ORM 元数据 + 扫全仓文本，**不起服务、不碰数据库**） | **模块设置 / `settings` 的边界护栏**（2026-10-20 建，2026-10-21 随搬迁升级）：40 个模块键住在**账本级** `ledger_settings.module_settings`（0031 迁移搬来 20 + nav 3 键（0034）+ AI 助手 17 键直加），断言 `settings` 上**不许**再有模块键（多账本共享配置的 bug 不许复活）、其列**恰好等于**核心 16 列、核心与模块键不相交、登记表与 0031 迁移的 `MOVED_COLUMNS` 逐字一致、键数逐模块冻结（investment 3 / wardrobe 3 / reports 2 / todo 12 / nav 3 / ai_assistant 17）。<br>🚨 **第 5 节是本仓库第一个「文档侧语义护栏」**：全库 `.md`/`.py` 里凡把模块键说成住在用户级 `settings` ⇒ 报错（原有护栏只管计数与清单完整性，**管不到「这一列住在哪张表」这类叙述性事实** —— 2026-10-21 那次手工反查在护栏全绿的前提下抓出 14 处过时文档）。豁免仅两种且**必须本行可见**：迁移目录（历史快照）、或本行含历史/强信号词（账本级 / 迁移搬走…）。**豁免刻意不放宽到相邻行**（±1 行实测会让注入的违规漏掉 ⇒ 护栏没牙齿）。共 **14 项** |
| `ai_acp_runner_test.py` | **pytest 风格 + 自带 `main()`**（内存里回放 ACP 帧，**不起服务、不碰数据库、不碰网络**；`cd backend && python3 tests/ai_acp_runner_test.py` 亦可） | **ACP over WebSocket 协议翻译层回归**（对应 `app/modules/ai_assistant/services/acp.py`）：把唯一碰网络的 `acp._connect` 换成假的 async context manager，用**真实形状**的 ACP 帧（`_REAL_*` 常量是 2026-10-21 对着 `ws://127.0.0.1:3079/acp` 原样抄回的线上帧）驱动、按方法名反应式回放。守的全是**静默**错法：`sessionUpdate` 名映射错 ⇒ 那一类内容整段消失；`toolCallId` 与 `tool_call_update` 对不上 ⇒ 工具结果显示成「工具」；`session/request_permission` 没应答 ⇒ 静默挂死；`session/resume` 失败没兜回 `session/new` ⇒ Agent 空白。⚠️ conftest 按依赖自动打标 → **static**（只 import 被检的 `app.modules.ai_assistant` 子模块，不 boot `app.main`） |
| `ai_framework_test.py` | **pytest 风格 + 自带 `main()`**（纯静态护栏 + 临时库归零，**不起服务**） | **AI 框架可扩展性护栏**（对应 `.../ai_assistant/services/frameworks.py`）：加一个 Agent 框架时，同一个设置键要在 `SettingsPatch` / 归一表 / 序列化下发 / `MODULE_SETTINGS_OWNERS` 各处登记一遍，**漏一处的表现全是静默**（422 / 落进用户级设置 / 空串没归一 / 输入框回填空白）。本测试把「注册表声明了哪些字段，其余几处就必须都有」互相钉住，并指名说漏了哪个键。⚠️ 它的导入链会带出 `app.core.config` → `app.db.engine`，所以**必须在 import `app.*` 之前**走 `_tmpdb.ensure_temp_db_env()` —— 本文件按字母序排在前面，漏了会把夹具写进真实库（实测一次塞进了一批账号而断言全绿）。conftest 自动打标 → **static**（不 boot `app.main`） |
| `api_token_test.py` | **默认可直接跑**（`TestClient` + 临时库，**不起真实端口、不起服务**；也可被 pytest 收集） | 个人 API Token 回归：生成 → 返回 `lat_` 前缀明文 → 明文可调 `GET /api/auth/me`；`GET /api/auth/api-token` 返回 prefix / hasToken 并**再给出明文**（`readable=true`，与生成时逐字一致）；重置 ⇒ 旧 token 立即 401、新 token 可用且明文可读；撤销 ⇒ 旧 token 401；`X-Ledger-Id` 指定另一本有权限账本 ⇒ 读那本数据，指向无权限账本 ⇒ 403。2026-10-27 已迁 `_harness`（`bootstrap_temp_db` + `check`/`summary`，输出形状 `plain` 保持原样）。conftest 自动打标 → **inproc**（`from fastapi.testclient` + `from app.main import app`） |
| `mcp_test.py` | **默认可直接跑**（`TestClient` + 临时库，**不起真实端口**；`cd backend && python3 tests/mcp_test.py`；也可被 pytest 收集） | `/api/mcp`（Streamable HTTP）服务端回归（对应 `app/mcp.py`）：①**装配约束** —— 不新增 OpenAPI 路径 / 不是 `APIRoute`；②**鉴权与 web 登录完全同源** —— 无令牌 / 坏令牌 401、JWT 与个人 `lat_` 可用、**撤销后立刻** 401、缺权限账本 403；③**协议** —— 旧线 `initialize` 回的 `protocolVersion` 必须落在 DSH 客户端支持列表里、不 initialize 也能 `tools/list`、现代线（2026-07-28）`server/discover` 与带信封的 `tools/list` 回 JSON；④**工具集** —— **23 个工具**逐个真调通（读工具断言关键字段）、写工具只有 `create_transaction` 且真写入后能在流水列表查到；⑤**账本隔离** —— 头部 `X-Ledger-Id` 与工具参数 `ledgerId` 都必须有权限；⑥**反代不缓冲** —— `/api/mcp` 每条响应（旧线 SSE / 现代线 JSON / 长连 GET / 失败 401）都带 `X-Accel-Buffering: no`，而普通接口与静态资源**不带**（对照断言，防「顺手做成全局中间件」）。2026-10-27 已迁 `_harness`（`bootstrap_temp_db(minimal=True)` 最小配置口径 —— 测协议面与工具集，不复制真实 config 以免模块开关把 `module_states` 带偏）。conftest 自动打标 → **inproc** |
| `report_blank_widget_test.py` | **自起临时实例的独立脚本**（走 `_harness`：`start_temp_backend` + `Checker`/`summary`；2026-10-27 加 `test_main` 薄包装 —— `pytest -m instance` 可选、默认 deselect，需串行） | 报表中心专项：桌面端添加柱状图后，移动端预览**不应出现空白组件**。共 **21 项** |
| `report_dual_layout_test.py` | **自起临时实例的独立脚本**（走 `_harness`；2026-10-27 加 `test_main` 薄包装（同上）；输出保留「测试汇总：」前缀） | 报表中心双布局回归：模拟前端 `addWidget` / `removeWidget` / `clearGrid` 的 API 调用序列，验证桌面端与移动端组件的增删同步 —— **排版坐标（x/y/w/h）两端独立、互不影响，但增 / 删是全局语义：两端都要动**。共 **34 项** |
| `report_heatmap_dup_test.py` | **自起临时实例的独立脚本**（走 `_harness`；2026-10-27 加 `test_main` 薄包装（同上）） | 报表中心专项三场景：①加 `calendar_heatmap` 后各端到端操作不 500；②桌面加柱状图 → 手机保存 → 桌面再保存 ⇒ 三处 id 无重复；③库里已有重复 id 脏数据时，一次保存把去重修复。共 **12 项** |
| `recompute_diff_test.py` | **pytest 风格**（纯引擎 + 临时库，**不起服务**） | **T15 · AC-7 验收底线**：同一份数据分别跑 `LOCAL`（增量）与 `GLOBAL`（全量）重算，逐项 diff `journal_entries` / `journal_lines`（含 `account_id` / `direction` / `amount_minor` / `base_amount_minor` / `rate_micro` / `currency` / `category`）、逐科目余额、净资产序列、试算平衡、报表出口（`build_state`）—— **必须全部为空**。覆盖多币种 / 买卖 / 换汇 / 结账反结账 / 分期整组 / 批量跨月删除 / 基准币种变更；另含**反向验证**（故意跳过一次重算 ⇒ 差分必须当场变红）。**CI 必跑** |
| `recompute_api_test.py` | **pytest 风格 + 自带 `main()`**（TestClient + 临时库，**不起服务**） | **T9–T13 · 写路径接入验证**：真实写接口是否把正确范围喂给引擎并回给前端 —— 流水增删改 / 日期移动 / 批量删除恢复 ⇒ `local` 且**起点之前的派生行一个字节未改**（digest 断言）；期初 / 科目结构 / 基准币种 / 成本方法 / 汇率 ⇒ `global` + 原因码；纯展示偏好（侧栏折叠 / 主题）⇒ **不触发重算**且不返回信封；关联组整组范围；结账反结账 ⇒ 起点 = 目标期间、已结账月份改流水 400；失败出参 `failedAt.period` + 原因码且诊断默认关闭；§10.3 的 `POST/GET /api/ledgers/{id}/recompute[/preview]` |
| `recompute_guard_test.py` | **pytest 风格 + 自带 `main()`**（纯静态 AST，**不起服务、不碰数据库**） | **T7 护栏**：全仓「清空 + 重建」只有 `JournalRepository.clear_lines()` 一个实现，且只允许出现在 `services/recompute.py` 与 `services/ledger_maintenance.py`；所有 `rebuild_journal(...)` 调用点必须显式传 `scope`（白名单为空）；`resolve_scope` 只在 `domain/recompute.py` 定义；另含**反向验证**（喂一份假的「第二处重算实现」必须被识别） |

> ⚠️ **文件命名决定它能不能入库**：`.gitignore` 把 `test_*.py` 归在「临时测试」，
> 所以叫 `test_xxx.py` 的测试**永远不会被 git 跟踪** —— 本机跑得好好的，clone 出来就没有。
> 真测试必须叫 `*_test.py`（本目录 **26** 个真测试都遵循这条：`ls tests/*_test.py`）。写完任何测试先 `git check-ignore -v <file>`，**有输出 = 没入库**。
>
> 🚨 **别并行跑两个「自起临时后端」的测试** —— `smoke_test.py` / `enterprise_test.py` /
> `audit_test.py` / `multi_ledger_test.py` / `scheduler_test.py` / `frontend/tests/e2e_test.py` 各自会拉起
> 一个临时实例，撞在一起会偶发「90 秒内没起来」的**假红**。串行跑即可。
>
> 📌 **2026-10-08 删除了 `upload_chunked_test.py`**（62 条断言）—— 它整份都在钉
> Cloudreve 分片上传的判据（分片边界 / 413 文案 / 重名重试 / S3 收尾三件套），
> 适配器一删就整体失去被测对象。**云盘侧现在零离线单测**：
> `WebDAVProvider` 的 PROPFIND XML 解析（`_parse_propfind`）与 MOVE 重命名
> 都只有 e2e 间接覆盖，是已知的覆盖缺口。
>
> 🚨 **自起临时后端的测试跑不起来时，先查 `PYTHONPATH`**（2026-10-15 实测）：
> 这类测试都是 `subprocess.Popen([sys.executable, "run.py"], env=os.environ.copy())`，
> 于是**父进程的 `PYTHONPATH` 会被原样带进后端**。若那里面挂着某个
> `sitecustomize.py` 形式的钩子（IDE / 沙箱 / 运行器注入的文件 I/O 代理就是这种），
> 后端进程读包元数据（`importlib.metadata.entry_points()` —— alembic 自动迁移
> 会走到）时会**去等一个只服务于「发起调用的那一刻」的代理连接**，表现为启动
> 卡死在 lifespan 里，最终只报一句「临时后端 90 秒内没起来」，看起来像代码坏了。
> 绕法：`env -u PYTHONPATH python tests/smoke_test.py`（父进程去掉，子进程自然继承干净）。
> **`PYTHONPATH` 本来就不该进被测进程** —— 这既是一个环境坑，也是一个隔离缺陷。

---

## 测试分层 · `_harness.py`

本目录的测试按**依赖**分成四层，职责单一、逐层可单独复用。四个层的实现只有一份 ——
`tests/_harness.py`（`tests/_tmpdb.py` 是环境层的轻量变体）。此前脚本各自复制
`_make_config` / `_cleanup` / `_free_port` / `check()`，改一条临时库判据要人肉同步多个文件；
现在全部收口到这里。

| 层 | 实现 | 职责 |
| --- | --- | --- |
| **环境层** | `bootstrap_temp_db()`（轻量变体 `_tmpdb.ensure_temp_db_env()`） | 把本进程的库指到临时处。必须在 `import app.*` **之前**调用；已有 `LEDGER_CONFIG_PATH` 就原样沿用（与既有 `setdefault` 纪律一致）。 |
| **实例层** | `start_temp_backend()` / `wait_health()`（`TempBackend`） | 真起 `run.py` 的临时实例（真实端口 + 真实配置落盘），轮询 `/api/health`。只有「必须走真实 HTTP / 真实落盘配置」的脚本才用。 |
| **断言层** | `Checker` / `check()` / `section()` / `summary()` | 通过 / 失败计数、分节打印、退出码。用例只说「断言什么」，怎么记 / 怎么报 / 退几由这里决定。 |
| **用例层** | 各 `*_test.py` 自己 | 业务场景与断言内容。 |

`_harness.py` 里的函数各司其职：

| 函数 / 类 | 层 | 职责 |
| --- | --- | --- |
| `BACKEND_DIR` / `REPO_ROOT` / `CONFIG_SRC` | — | 后端目录、仓库根、真实 `config.yaml` 的位置（脚本不再写死绝对路径）。 |
| `make_temp_config()` | 环境 | 复制真实 `config.yaml`，只改 `sqlite.path`（与可选 `port`），并**回读校验** —— 缩进一改就静默失配，宁可启动前炸。 |
| `TempDb` / `bootstrap_temp_db()` | 环境 | 建临时目录与配置、设 `LEDGER_CONFIG_PATH`、让开 `LEDGER_DB_URL` / `LEDGER_DB_DRIVER` 两个接管变量；返回 `TempDb`（`owns=False` 表示沿用别人配好的）。 |
| `instance_env()` | 环境 | 给被测进程的环境：临时配置 + 让开接管变量 + 剥掉 `PYTHONPATH`（见上文那条实测坑）。 |
| `free_port()` | 环境 | 取一个空闲本地端口。 |
| `ensure_backend_on_path()` | 环境 | 幂等地把 `backend/` 放进 `sys.path`（替换各脚本的 `sys.path.insert`）。 |
| `TempBackend` | 实例 | 一个真起着的后端进程：`url()` / `tail()` / `terminate()`（幂等）。 |
| `wait_health()` | 实例 | 轮询 `/api/health` 到 200；进程提前退出 / 超时都抛 `HarnessError`（带日志尾巴）。 |
| `start_temp_backend()` | 实例 | 起临时实例并等健康；用 `sys.executable`（不是写死 `python3`）。 |
| `Checker.check / section / summary` | 断言 | `summary` 的四种输出口径：`slash`「通过 N 项 / 失败 M 项」、`cn`「通过 N 项，失败 M 项」、`sum`「汇总：N 通过 / M 失败」、`plain`「通过 N / 失败 M」（api_token 等老脚本的原始形状，2026-10-27 补）。 |
| 模块级 `check / section / summary` 与 `PASS` / `FAIL` | 断言 | 兼容仓库既有的「模块级 PASS/FAIL 列表」写法，底层是同一个 `Checker`。 |

`_harness.py` 的三条硬约束（改它之前先读模块说明）：①**只用标准库** —— 脚本必须能在没装
pytest 的环境直接 `python tests/xxx.py` 跑；②**import 时零副作用** —— `settings` / `engine` 是
import 时载入的模块级单例，环境改动只能发生在显式调用里；③**不改变既有脚本的行为** ——
迁移过来的脚本保持「同断言数、同退出码、同输出形状」。

### 跑法：`pytest.ini` 是唯一入口

```bash
cd backend && pytest        # 唯一入口；pythonpath=. 由 pytest.ini 提供
```

`backend/pytest.ini` 把入口、搜索路径、分层标记写在一处：`testpaths = tests`、
`pythonpath = .`、`addopts = -ra -m "not instance"`（2026-10-27 起默认 deselect instance
族 —— 每条用例 = 整份脚本真起临时实例，几十秒到几分钟，且**彼此不得并行**；命令行
`-m instance` 覆盖之即可选出五份串行跑：smoke / enterprise / report_* ×3 —— 五份各有
一个 `test_main` 薄包装，`SystemExit(0)` 转通过、smoke 的 wrapper 先把 `sys.argv`
收窄成程序名），以及 `static` / `inproc` / `instance` 三个 marker。
`pytest tests` 因此恒为 **215 条**（static + inproc），instance 五份默认被 deselect。
`backend/tests/conftest.py` 在收集期做两件事：①`ensure_temp_db_env()` 兜底把库指到临时处；
②`pytest_collection_modifyitems` 按**源码依赖**给每个用例自动打标，规则只有一份实现 ——
`_harness.classify_for_pytest`（每个文件只读一次）：

| 标记 | 判据 | 含义 |
| --- | --- | --- |
| `instance` | 源码里有 `subprocess.Popen(` 或 `start_temp_backend(` | 真起进程（自起临时实例）—— **彼此不得并行** |
| `inproc` | 源码里 `from` / `import app.main` 或 `from` / `import fastapi.testclient` | boot 了 `app.main` / 用 `TestClient`（临时库，不起真实端口） |
| `static` | 其余（只 import 被检子模块、不 boot `app.main`） | 纯源码 / AST 护栏 / 进程内不 boot 应用的单测，不起进程、不碰数据库 |

因为规则按依赖现算，**不维护名单**（名单一定会漏）。「谁必须串行」因此从散文变成机器可读：
`cd backend && pytest -m instance` 就是那一组，**这一组不得并行**。

---

## 文档计数断言 · check_doc_counts.py

各层 README 里有一批「写死的数字」（接口 **177/258**、冒烟 **1305**、前端 e2e **530**、
js 模块 **140**、动作表 **159**、业务表 **38**（+7 张关联表 = 45）、仓储 **34**、
`get_singleton()` **26** 处、`parse_date` **24** 处……）。
这些数字全靠人肉数，而数的人很容易「按旧值加上这次新增」而不是重新数 ——
本仓库的计数类事实**全都因此栽过跟头**（288 / 276 / 470 / 501 / 110 / 38 / 64 / 16 都是错值）。

这个脚本把两端钉死：**从代码算出真实值** + **用正则从文档抠出它写的值**，
两者都必须等于脚本里的期望值，任意一端漂移就非零退出。

```bash
cd backend
python tests/check_doc_counts.py            # 全部检查（含 OpenAPI 172/250，需 fastapi 依赖）
python tests/check_doc_counts.py --no-api   # 只查静态计数，不导入应用
```

**加一个计数类事实时，请同时把它写进这个脚本的 `CHECKS`** —— 只写进文档等于没写。

### 🚨 接口面除总数外，还必须**按前缀**钉一层

`PREFIX_EXPECT` 把 **15 个前缀**（10 个可关停模块含 `ai_assistant` + `financial_statements` + `vouchers` + `ledgers` / `attachments` / `audit` 等核心前缀）的「N 条路径 / M 个操作」逐个钉住，
**而且对着两个方向钉**：代码实测值（`app.openapi()`）与文档声明值（正则抠 `routers/README.md`）。

为什么不能只看总数：2026-10-13 审计时本脚本 **341 项全绿**，而 `routers/README.md` 的
assets 节挂着「5 条路径 / 10 个操作」（实测 **15 / 26**）—— 附件分组、换组、流水关联、
关联规则、回收站**整整五族端点一个字没写**；同一份文档的 wardrobe 节写 7/15（实测 9/18），
而开头路由表却写着 9/18 —— **文档自己跟自己矛盾**。
**而 157 / 229 两个总数两次都照样通过**，因为别的模块同期在涨，总数被抵消了。

> 教训：**总数对 ≠ 每个模块都对**。「别的模块在涨」会把单个模块的漂移吃掉，
> 所以计数类事实必须有一个「总数之外的分解维度」。
> ⚠️ 只钉代码实测值是**没用的**（文档写错也绿）—— 第一次补断言时就这么栽过，
> 必须同时抠文档里的声明值，否则反向验证不成立。

`taxonomy` 故意不在表里：它在文档里是「五套 CRUD 形状一致」的**分组口径**（20 个端点），
按前缀拆出来是 10 路径 / 20 操作，两种口径都对，不适合用同一把尺子量。

### 旧值禁令复查（手工回放）

`CHECKS` 的断言是「文档写 = 代码实测」，错了两边一起报。但 `FORBIDDEN`（旧值零命中）
不一样：**一条写错的正则和一条正确的正则，在当前工作区都是零命中，都是绿的** ——
2026-09-19 的复查就吃过这个（`唯一的豁免` 漏了原文的 `**` 加粗，看不出异常）。

> 🚨 脚本**曾经**带一个 `--replay` 开关专做这件事（逐版本扫历史），但 2026-10-04 重写
> `check_doc_counts.py` 时，它连同 `replay_forbidden()` / `_staged_rename_source()` 一起被删掉了
> （commit `7a7aa91`，该文件单次 **-894 行**）。**现在脚本只有 `--no-api` 一个开关**，
> 本节的复查没有自动工具了，按下面手工做。

手工复查：把该文件的历史版本逐个取出、拿禁令正则去跑，看这条禁令到底有没有「守过」它该守的东西。

```bash
cd backend
# 之一：一次看这条正则在整段历史里命中过哪些行（-p 带 patch，--follow 跟改名）
git log -p --follow -- <被禁令的文件> | grep -nE '<那条禁令正则>'

# 之二：想逐版本判定，就遍历该文件的每个提交
for sha in $(git log --format=%H -- <被禁令的文件>); do
  git show "$sha:<被禁令的文件>" | grep -qE '<那条禁令正则>' && echo "$sha 命中"
done
```

判据：

| 观察 | 含义 | 要不要处理 |
|---|---|---|
| 有版本命中 | 该正则确实守过该守的旧值 | 不用 |
| 从没命中 | 可能是「防从未出现过的错值」，也可能是**正则写错了** | 人工确认 |
| 历史和工作区都找不到该路径 | 通常是被搬走的文件没同步 `FORBIDDEN` | **必须修** —— `check_forbidden()` 会报「文档被搬走了？同步 FORBIDDEN」 |

⚠️ 文件被 `git mv` 后、改名还停在暂存区时，`git log --follow` 看不见新路径 ——
**先 commit 再复查**（旧脚本的 `_staged_rename_source()` 就是兜这个的，现已被删）。

---

## 冒烟测试 · smoke_test.py

## 怎么跑

脚本**默认自起一个临时实例**（临时库 + 随机端口），跑完自动删掉，**碰不到 `data/ledger.db`**：

```bash
cd backend
python tests/smoke_test.py
```

### 想附加到一个已经在跑的服务

```bash
python tests/smoke_test.py --base http://127.0.0.1:8877
```

### 跑完想留着现场排查

```bash
python tests/smoke_test.py --keep    # 保留临时目录（默认跑完删掉），结束时打印路径
```

> 🚨 **别再用「先 `cp config.yaml` 到临时目录、再起服务」那套老流程 —— 它会毁数据。**
> 坑是静默的：`LEDGER_CONFIG_PATH` **只换配置文件的位置**，而 `sqlite.path` 是**相对
> `BACKEND_DIR` 解析**的（`build_db_url()` 拼出来的永远是仓库根的 `data/ledger.db`）。
> 不手工改那一行的话，你以为在测临时库，实际连的是**真实账本**；而本脚本末尾会真的
> 执行 `/api/state/clear` + `/api/db/purge`（**不可逆**）。
> 现在这些都由脚本自己做：`_make_config()` 会改写临时配置里的 `sqlite.path` 与 `port`，
> 并**回读校验**两处都真的写进去了。不需要任何手工准备。

> 🚨 **附加模式（`--base`）有安全闸。** 脚本会先读 `/api/db/info` 确认目标库可丢弃，
> 否则**直接退出、一个断言都不跑**。判据是「**库文件不在仓库 `data/` 下**」
> —— 也就是「不是那本真实账本」。
> ⚠️ 这道闸曾经写成 `backend/data/`，而真实账本在**仓库根的 `data/`**（两者差一级目录），
> 于是闸门恒不命中、连上真实账本也会放行。现已同时圈住两处。
> 旧判据是 `"tmp" in configPath`，已废弃：Windows 的系统临时目录是 `...\Temp\...`，
> `temp` 里**没有** `tmp`，真临时库也会被误拒；而它打印的建议命令用 `C:/Temp/smoke.db`，
> 按它自己的判据同样被拒 —— 自相矛盾。

预期输出结尾：`通过 1305 项 / 失败 0 项` → `全部通过 ✅`

### 两个数字，别混

| 启动方式 | 断言数 | 为什么 |
| --- | --- | --- |
| 默认：自起临时实例（临时**配置文件**） | **1305**（2026-10-20 实测） | §16「切换驱动真写盘」整段 + §17 的两条「配置文件真被改写」都会真跑 |
| 附加到一个用 `LEDGER_DB_URL` 起的服务 | **本轮未复核** | 环境变量接管（`envLock`）时配置文件改不动，那一段**必须**跳过 —— 否则会去改真实 `config.yaml`，下次启动直接起不来 |

跳的是同一段，所以附加模式的总数**恒比自起少一截**（历史对照：自起 1237 时附加是 1221，差 16）。
⚠️ **别拿旧差值去推算今天的数** —— 附加模式本轮没复核，就以自己实际跑出来的那个数字为准。

> 🚨 **断言总数只能实测，不要从别处推算。** 本仓库长期挂着过一组错值
> （`288` / `276` / `470` / `501` —— 全是「按旧值加个增量」推出来的，没有一个真的跑过）。
> 测法：跑一遍，读末尾那行打印。

> ⚠️ **计数类断言失败时，先怀疑「这本临时库被复用脏了」，再怀疑代码。**
> 自起模式每次都是全新目录（`tempfile.mkdtemp`），不会踩到；但若你手工复用同一个库，
> §16「清库后资金账户归零」会读出上一次运行残留的账目（曾实测读出 **9**），
> 看起来像清库功能坏了。**规律：换个全新库再复现一次。**
> （脚本末尾会 `clear` / `purge` / `reset-demo`，会把库留在一个既非初始也非 demo 的状态，
> 上次的账目数据并不总能被 `reset-demo` 抹平。）

> ⚠️ **回环地址不能走代理。** 环境里若有 `HTTP_PROXY` / `http_proxy`，Python `urllib` 默认会
> 连 `127.0.0.1` 也塞进代理，表现为整场测试全失败、且错误长成
> `'str' object has no attribute 'get'`（`call()` 连不上时返回的是异常字符串）。
> 脚本内部已装空 `ProxyHandler` 强制直连，与 `curl --noproxy '*'` 同义 —— 但如果你另写脚本
> 直接打接口，记得自己绕开（`no_proxy='*'`）。

> ⚠️ **多用户版之后必须带令牌，脚本已自动处理。** 它自己注册 / 登录固定测试账号
> （`smoke` / `smoke12345`，用户 id 形如 `u_xxxxxxxxx`），之后所有请求带
> `Authorization: Bearer`。不带令牌会静默跑在一本「NULL 用户」的**空账**上
> （`repositories/base.py` 的 `scope()` 只在 `user_id` 非空时才加过滤条件），
> 症状是 §2 直接 `StopIteration` —— 看着像接口坏了，其实是请求打在了空库里。
> 全程无需手工干预。

---

## ⚠️ 会清空数据库

脚本末尾会调用 **`POST /api/state/clear`**、**`POST /api/db/purge`** 与
**`POST /api/state/reset-demo`**（**不可逆**）。所以：

- **默认什么都不用做** —— 它自起一个临时库（`tempfile.mkdtemp` + 改写后的临时 `config.yaml`），
  绝不会碰到 `data/ledger.db`；
- 只有在你显式 `--base` 附加时才需要留意，而那种情况下脚本会**先验库**再跑（见上）。
- 真实账本在**仓库根的 `data/ledger.db`**（注意：不是 `backend/data/`—— 那里根本不存在）。**不要**直接对着它执行本脚本。

---

## 覆盖范围

下表与脚本里的 `section()` 标题**一一对应**（`section()` 的编号就是失败时屏幕上打印的编号，
照着查最快）。⚠️ 这句话此前是**假的** —— 脚本里早有 §20 / §21 / §22 三节，而表停在 §19c；
本轮把三节补进来了。**此后新增一个 `section()`，记得回头补这张表**：

| # | 分组 | 验证点 |
| --- | --- | --- |
| 1 | 基础信息 | `/api/health`、`/api/meta`、`/api/db/info` 可用且结构正确 |
| 2 | 全量快照与余额计算 | 账户/流水/币种/分组/标签/对象数量与结构、`counts`（真实账户 vs 系统科目）、余额、`closedPeriods` |
| 3 | 账单周期 | 周期起止推算、跨月边界 |
| 4 | 总览与统计聚合 | `/api/dashboard`、`/api/stats`、`/api/net-worth` |
| 5 | 流水列表筛选与分页 | 分页、筛选（type/currency/tagIds/accountId）、中文关键字搜索 |
| 6 | 账户 CRUD | 新增 → 改 → 归档 → 余额联动 |
| 7 | 换汇交易与汇兑损益 | 兑币两条腿、结算汇率解析、余额双向变化 |
| 7b | 每日汇率中间价接口 | 写入 / 更新 / 批量 / 列表增长 |
| 7c | 兑币折算预览接口 | `/api/meta/fx-preview` 取中间价、交叉汇率、本位币恒为 1 |
| 7d | 已实现汇兑损益（点差口径 + 并入收支） | 点差口径、并入收支、`Δ净资产 = 汇兑损益`、改汇率后历史损益不变 |
| **7e** | **分录口径（试算平衡 + 系统科目余额）** | **试算平衡借贷相等、系统科目余额非 0、账户页与平衡表同口径、本位币账户逐户一致、净资产不含系统科目、凭证全部配平** |
| **7f** | **标的类型与买入 / 卖出（没有证券账户）** | **标的 `kind` 分类、买入只用「资金账户 + 标的」、卖出数量减少、持仓科目余额是数量而非金额、持仓科目不进账户列表 / 不可删 / 可被 id 取、编辑卖出能还原资金腿；`securityKinds` 按 sort 序且不含现金；目录 list 带 `usageCount`；**标的代码手输**（新代码 + 类型 + 名称 ⇒ 当场建档；缺类型 / 类型不在目录里被拒；已注册的标的不被记账顺手改名改类型）；**流水 `kind` 快照**（买卖记标的类型、现金类变动恒为 `currency`；`/api/state` 与 `/api/transactions` 都下发）** |
| **7g** | **成本口径 / 手续费资本化 / 投资损益（专治退化数据）** | **移动加权平均成本结转、手续费资本化（买入含费入账）、已实现损益入 `inc_invest`、试算平衡在成本口径下借贷相等、超卖校验、回放顺序 `date → created_at → id`** |
| **7h** | **长标的代码（`SH.600519`）与「无行情按成本价估值」** | **带点号 / 带交易所后缀的长代码可建档（小写自动归一化为大写）；带点号的代码能走 URL 路径参数（`PATCH /api/currencies/SH.600519` 落到同一条标的上）；`/`、超长仍是 422；手输长代码可买入；**没配行情时单价回落为持仓成本价 ⇒ 市值 = 持仓成本、未实现损益为 0、`priced=false`**；补一条 `fx_rates` 日价后立刻改按行情估值（市值 100×12=1200、浮盈 200、`priced=true`）；部分卖出后成本价跟着剩余成本走（剩 60 股 / 成本 600 / 市值 600）；净资产明细与 `/api/state` 的 `rates` 同口径；**货币不受成本价兜底影响（CNY 恒为 1）**** |
| **7i** | **改标的代码不留幽灵持仓（孤儿过滤）** | **买入后把 `instrument` 改成另一个代码：原标的整行消失（不留 `qty=0` 的「已清仓」幽灵），新标的承接持仓；再改回来则轮到中间代码消失；**真·清仓（`qty=0` 但有已实现损益）必须保留**——孤儿过滤的判据是「这个代码下面还有没有流水」，不是「数量是不是 0」** |
| **7j** | **孤儿持仓科目不再挡住删除标的** | **有流水在用 ⇒ 删除标的 400；把流水的代码改成另一只之后，旧标的可以删（孤儿持仓科目不算引用）——这正是「我查过流水了，一条都没有却删不掉」的场景；**反向牌照：现在扛着流水的标的照样删不掉**（剔除科目不能把防护一起剔掉）；流水进回收站仍算引用（可能被恢复），清空回收站后才可删；删除后重新买入同一代码 ⇒ 持仓科目自动重建、数量正确** |
| 8 | 业务校验（应被拒绝） | 金额非正、同账户转账、同币种换汇、重复标签、重复结清等 |
| 9 | 分组 / 标签 / 对象 / 币种 / **标的类型** | 四套基础目录的增改删 + 引用解除；**`/api/instrument-kinds` 增改删（`code` 是主键、patch 不收 `code` ⇒ 422；保留类型 `currency` 不能新增；未知类型不能用于建标的；仍有标的在用 ⇒ 删除 400，撤掉引用后可删；删不存在的 404）；新类型立刻出现在 `META.securityKinds` / `instrumentKinds`** |
| 10 | 分期计划 | 计划推算 → 还某期 → 结清 → 切换状态 |
| **10b** | **折旧计划** | **建折旧计划（`accountId` 是非资金资产、`contraAccountId` 是备抵科目）→ 按期计提 `POST /api/depreciations/{id}/accrue` → 净值 = 原值 − 累计折旧 → 切换状态；备抵科目正确落账、摊销流水复用 `expense`** |
| 11 | 对账 | 新建（自动算差异）→ 按差异生成调整流水 |
| **11b** | **账户对账面板（账单周期汇总 + 逐笔核对）** | **`/api/accounts/{id}/recon-board` 字段齐全 / 期末 = 期初 + 收入 − 支出 + 转账净额 / 清单笔数与汇总一致 / `prevOn`、`nextOn` 锚点落在本期之外（翻期真的翻得动）/ `hasNext` 为布尔 / 系统科目 400 / `/api/reconciliations?accountId=` 按账户过滤生效；`POST /api/reconciliations/complete` 落逐笔核对标记 + 建本期记录 / 同周期重复提交不新增行（幂等）/ 周期外流水 400 / 倒日 422** |
| **11c** | **账户详情页（余额构成 / 本期账单 / 最近流水 / 对账）** | **`/api/accounts/{id}/overview` 字段齐全 / 折本位合计 = 现金 + 持仓 / 资产构成 = 现金行 + 持仓行 / 现金行逐币种给出原币与折本位；**经由本账户买入的标的出现在持仓腿，且折本位 = 数量 × 单价（没有再乘一次单价 —— 拿标的代码去 `rates` 查到的是单价不是汇率，重复乘会让净资产凭空翻倍）** / 持仓数量与市值与 `/api/positions` 是同一个数（同一出口）/ 本期账单逐币种成行 / **逐币种「期末 = 期初 + 收入 − 支出 + 转账净额」** / 合计行期末折本位 = 各行之和；**钱包传母账户 id 得到整户合计（母账户自己不装钱，只取它那条壳会让页面白得像新账户）** / 系统科目 `canReconcile` 为假 / 不存在的账户 404 / 最近流水按日期倒序** |
| 12 | 设置 | 主题 / 强调色 / 基准币种往返切换 |
| **12b** | **月末结账（封存期间 + 结转损益）** | **结账计划 / 预览不落库 / 结账 / 重复结账被拒 / 期间锁定（增改删批量删全被拒）/ 损益科目期末归零 / 结转凭证配平 / 汇兑损益不被结转吃掉 / 跨月结账顺带结转中间月 / 反结账留回头路** |
| **12c** | **投资模块（范围 / 持仓派生归属 / 收益率恒等式）** | **按设置里的分组圈定投资范围（范围外标的进排除清单）；持仓科目无分组 ⇒ 归属从流水派生；收益率恒等式（净值曲线与 KPI 同口径）。测试标的代码必须全局唯一，否则旧持仓会让断言假通过** |
| 13 | 导出 / 导入 | 导出（**含持仓科目**，故账户数 ≥ 账户页可见数）→ 原样导入后账户 / 流水数量一致（脚本打印实际计数，不硬编码） |
| 14 | 清空与重置 | 清空后归零（保留币种分组，**已结账期间一并解除封存**）→ 重置为示例数据 |
| 15 | 静态前端托管 | `GET /` 能取到前端页面 |
| **16** | **数据库设定（系统设置）** | **`/api/db/info` 新旧字段并存（老字段不能被砍掉，系统设置标签在用）/ `running` vs `configured` / `options[]` 恰一个 active / 探测当前库 `inUse` / 探测另一个库失败也回 200 / 非法驱动 422 / 清库缺 `confirm` 被拒 400 / 切换往返真的改写配置文件且保留注释 / 切换不写盘（幂等）/ 清库后只剩系统科目 + 默认目录** |
| **17** | **模块管理（热切换）** | **`GET /api/modules` 列出可关停模块且带 `enabled` / `PUT` 关掉 `investment` 后 `/api/investment` 立刻 **404**（不是等重启）/ `config.yaml` 的 `modules.investment` 真被改写且注释保留 / `pending` 为假（落盘与运行期一致，不提示重启）/ 再打开立刻恢复 200；未知模块名 400** |
| **19** | **报表中心数据源（`/api/reports/widget_data`）** | **7 个 `metric` 全部返回数值（不是 `—` 占位符）/ 12 个 `data_source` 逐个 200 且**非空**（空 = resolver 静默吞异常或漏分支）/ **口径恒等式 A**：净资产趋势末格 == KPI 净资产（**存量**，曾经拿 `income − expense` 的月净收支流量冒充）/ **口径恒等式 B**：资产构成各项之和 == KPI 总资产（**负债没被混进来**，曾经把负债折成正数顶进「现金」）/ 资产构成与账户余额不再是同一份数据 / 非法 `data_source`、未知 `widgetType` ⇒ 200 + `ok=false` + `errors[]`（不是 500）。**报表中心有覆盖的路径**：`GET /api/reports`、`PUT` / `DELETE /panels/{id}/layout`（含 `mobile=true` 只碰手机布局）与 `POST /widget_data`；`/chat` 已随去 AI 化删除，**面板 CRUD（`POST /panels`、`PUT` / `DELETE /panels/{id}`）与 `PUT /panels/{id}/time_range` 仍是零覆盖**** |
| **19b** | **电子衣柜（相册模型：槽位 / 类型 / 季节 / 搭配，与账本完全脱钩）** | **快照枚举字典（槽位五分含外套 / 季节 / 状态）、类型目录 CRUD（同槽位重名 400、在用删 400）、衣物 CRUD（类型 / 材质 / 季节多选 / 存储位置回显；类型与槽位不一致 400）、五路筛选、搭配四位置（上装/下装/鞋子/外套）+ 可选配饰 0~N（槽位一致性 400、半套可建、配饰挂/清空/未提交保持三语义、删衣物把配饰关联行一并摘掉）、软删除后 404、概览统计；以及「与账本完全脱钩」的断言——写一轮衣柜后 `/api/transactions` 与 `/api/accounts` 的计数一字不变** |
| **19c** | **资产管理（资产 / 自定义分类，与账本完全脱钩）** | **分类 CRUD（可自定义目录）、资产 CRUD、金额口径、筛选、契约 422、分类重名 400、**删仍被引用的分类 400**（资产必须属于且仅属于一个分类）、软删除后 404、概览统计；以及两条「与账本完全脱钩」断言——写一轮资产/分类后 `/api/transactions` 与 `/api/accounts` 的计数一字不变** |
| **20** | **用户管理：删除用户时的级联清理** | **`DELETE /api/users/{id}` 此前零覆盖，而它曾有一份手写的 12 张表级联清单** —— 后加的 `todos` / `todo_rules` / `notifications` / `recurring_plans` / `attachments`（5 张带 `user_id`，外键都**没有** `ondelete="CASCADE"`）没被补进清单 ⇒ 建过待办的用户删号直接 **500**，且**只对建过那些数据的用户发作**。本节刻意**先造出那些数据再删**（只测「空用户能删」等于没测），并钉住「不能删自己」（400）、不存在 404、以及删完子用户的 per-user 数据真的清干净** |
| **21** | **往来转账（借款 / 还款 / 垫付 / 报销 / 收款 / 预付）** | **「记一笔 → 转账」的 `transferType` 维度**：`meta` 下发七个值 + 中文标签；内转之外的类型要求填交易对象（缺 ⇒ 400）；类型与交易对象落库、CSV 导出、备份往返一致。**只钉数据口径** —— 余额的聚合展示归 §22。全部自建自测，不依赖前面章节的残留状态** |
| **22** | **负债管理页（往来欠款聚合）** | **`GET /api/liabilities` 读模型**：经过负债科目的往来转账按交易对象归组，`借入合计 − 已还合计 = 当前欠款`，**方向由账户摆位决定**（转出腿=负债 ⇒ 借入）而不是由用户选的类型词决定；**内转（`transferType=internal`，即使带了对象）必须排除**。企业账本 404 在 `enterprise_test.py` 里钉** |


> 脚本会调用 `POST /api/state/reset-demo` 与 `/api/state/clear`，**必须对着临时库跑**。
> 计数不再硬编码：导出那一节打印实际账户 / 流水数并断言往返一致，改 `seed.py` 示例数据不必同步上表。
> 但 §2 的 `counts`（真实账户 vs 系统科目）与清库那一节的「系统科目保留数」是**结构断言**，
> 若改动账户 / 科目骨架仍需同步审核。

> **§7e 的断言边界值得记住**：分录的本位币金额按**交易日**汇率冻结，净资产按**当前**中间价重估，
> 所以只有**本位币账户**必须分毫不差；外币账户的差额是**未实现**汇兑重估（设计如此）。
> 脚本会把它单独打印出来，不要把它当成失败。

> **试算平衡表按「有分录的科目」成表**（`set(debit) | set(credit)`），所以 §7e 只能有
> **2 行**系统科目（`gl_fx` + `gl_equity`）：「结转损益」(`gl_closing`) 是月末结账时才被写进分录的对方科目，
> 没结过账就还不在表上。它有没有出现由 §12b 负责断言，别为了「凑成 3 个」去改 §7e。
> 另外 `counts.systemAccounts` 是**按账户表**数的，恒为 3 —— 两个数字口径不同，不是矛盾。

> ⚠️ 写「月末 / 期末」的 URL 参数时**不要硬编码 `-31`**：4/6/9/11 月只有 30 天，
> 2 月更短，后端按 `YYYY-MM-DD` 解析并会对 `2026-09-31` 直接回 400，
> 表现为莫名其妙的 `KeyError: 'totals'`。用
> `calendar.monthrange(*map(int, target.split('-')))[1]` 求真实月末（脚本里已封装成 `target_end`）。

> ✅ **删除路径已覆盖**：流水的**软删除 / 回收站 / 批量删除**全部收进
> `section("18. 批量删除与回收站")` —— 软删 → 回收站列表（`items` / `total` / `byType`，
> 含中文 `q=` 过滤）→ 恢复 → 按 `filter` 整批删 → 按 `id` 彻底删 → `all=true` 清空 → 幂等。
> 断言**以开跑时的回收站基线为准**（不假设它为空），并顺带验证「软删 / 恢复会重建分录、
> 资金账户余额跟着动」。
>
> §14 另有一条配套断言：`/api/state/clear` 之后**回收站也必须是空的**。
> 这条曾经抓到过**真 bug** —— `_wipe_ledger` 里的 `transactions.clear()` 走的是
> `TransactionRepository.scope()`，而 `scope()` 会追加 `deleted_at IS NULL`，
> 于是回收站里的行**一条都删不掉**；已改为在 `clear()` 之前显式 `purge_trash()`。
>
> ⚠️ 这些接口**不可逆**（`batch-purge` / 清空回收站 / `state/clear`），手工走查时
> 务必让库指向临时实例（默认自起模式即可），别打到真实账本。

> 📌 **§19 是分析报表的「取数口径回归锁」**（2026-09-30 补，此前该模块零覆盖）。
> 它不只断言「拿到东西了」，而是用**与 KPI 对齐的恒等式**钉死两个**不报错**的口径 bug：
> 「净资产趋势」曾取 `dashboard.monthlyTrend[].net`（每月 `income − expense`，**流量**）
> 冒充净资产（**存量**）；「资产构成」曾与「账户余额」取同一份 `groupStructure`
> （**用户分组名**），既不等于资产类型、还把负债折成正数混进资产合计。
> ⚠️ 动 `routers/reports.py` 的 `_PersonalDataResolver`（2026-10-20 起在 `routers/reports.py:151`，原 `routers/ai_panel.py`）时这两条最容易被悄悄改回去，
> 而其余测试**照样全绿** —— 所以它们必须留在冒烟里。

---

## 独立脚本 vs pytest 风格

本目录两种写法并存，**跑法不同、混用会出事**：

| 脚本 | 风格 | 跑法 |
| --- | --- | --- |
| `smoke_test.py` / `check_doc_counts.py` | 独立脚本（自带通过/失败计数） | `python tests/xxx.py` 直接跑，不需要测试框架。⚠️ 两者**都有** `if __name__ == "__main__"` 闸门 —— `smoke_test.py` 的闸门是 **2026-10-20 补的**（此前执行体是模块级顺序执行：pytest 收集到它就绪时 `_bootstrap()` 会拿 pytest 的 argv 去 `argparse`，直接 `SystemExit(2)`，整个 `pytest tests` 报 INTERNALERROR）；`check_doc_counts.py` 一直有闸门且显式定义了 `main()` |
| `attachment_cache_test.py` / `multi_ledger_test.py` / `audit_test.py` / `bark_test.py` | 独立脚本（通过/失败计数，**不起服务**） | `python tests/xxx.py` 直接跑。⚠️ 四者都有 `main()` + `__main__` 闸门（`attachment_cache_test.py` 是 **2026-10-20 补的** —— 此前与 `smoke_test.py` 同款「模块级顺序执行」，pytest 收集到它会**真把整套用例跑一遍**：建临时库、注册用户、逐条断言）。临时库经 `LEDGER_CONFIG_PATH` 注入（import `app.main` **之前**设置）。⚠️ `multi_ledger_test.py` / `audit_test.py` / `bark_test.py` 都用 `setdefault` 注入：同进程里已经有别的测试模块配过临时库就沿用它 —— `settings` 是 import 时载入的快照，第二个模块**改不动**已经建好的引擎，两边会各自以为在用「自己的」临时库。`attachment_cache_test.py` 的 P1 段还会临时改写 `settings.raw` 的 `storage.cache_dir` 指到临时目录。另有三份同属这一类、但**不是** pytest 风格：`enterprise_test.py`（自起临时实例）与 `migration_0028_test.py` / `migration_0029_test.py`（自己建一个只升到 0027 / 0028 的老库），都是 `main()` + `__main__` 闸门 |
| `multi_ledger_test.py` / `plans_schedule_test.py` / `audit_test.py` / `bark_test.py` / `scheduler_test.py` | 也是 pytest 风格（`def test_*` + `assert`），但**另有 `main()`** | 两种跑法都行：`cd backend && python tests/xxx.py`，或 `cd backend && PYTHONPATH=. python -m pytest tests/xxx.py -q`。⚠️ `bark_test.py` 的替身只拦 `requests.post`：**用 pytest 跑也不会发出真实推送**。⚠️ `bark_test.py` / `scheduler_test.py` 各有一个 `def test_*(c: TestClient)`，因此各自带一个 `c` fixture（`try: import pytest` 包住 —— **没装 pytest 时直接跑脚本照常可用**） |
| `auth_guard_test.py` | pytest 风格（`def test_*` + `assert`，**没有 `main()`**） | 必须 `cd backend && PYTHONPATH=. python -m pytest tests/auth_guard_test.py -q` |
| `financial_statements_test.py` | **pytest 风格 + 另带 `main()`**（TestClient + 临时库，**不起服务**） | 财务报表模块回归（2026-10-20 补，此前是**全仓唯一零覆盖模块**：所有测试脚本里 0 处 `/api/financial_statements`）：**①资产负债表恒等式** —— 企业账本下 `资产 = 负债 + 所有者权益`，`balanced` 为真、`diff` 为 0、两边合计逐分相等、每个小节合计 = 行之和，且 `asOf` 真的把区间外的凭证截掉（只到 10-02 时资产 = 111300）；**②利润表口径** —— `收入 − 费用 = 本期净利润`，并与 `/api/journal/trial-balance` 的**叶子科目**合计同口径（收入 10000 / 叶子费用 6000 / 利润 4000，TB 借贷各 119300）；**③准则 → 标签分派** —— `general` 出「权益合计 / 收入 / 支出」，`small_business` 出「所有者权益合计 / 营业收入 / 营业成本及费用」，换准则只改措辞不改数字；**④非企业账本的真实行为** —— 个人账本调这两个接口一律 **404** + `{"detail":"财务报表仅适用于企业 / 团队账本"}`（**不是**空表、**不是** 400），切回企业账本立刻恢复 200。⚠️ 顺带钉住一条**实测口径**：利润表只按**叶子科目**成表，记在**父科目**（如「管理费用」，下面挂着工资 / 房租 / 办公费）上的费用**不进利润表**、却照样出现在试算平衡表里（本文件把 2000 元这处口径差写成了断言）。临时库经 `LEDGER_CONFIG_PATH` 注入。共 **46 项** |
| `recompute_diff_test.py` / `recompute_api_test.py` / `recompute_guard_test.py` | **pytest 风格 + 另带 `main()`**（`recompute_guard_test.py` 是纯静态 AST） | 两种跑法都行：`cd backend && PYTHONPATH=. python -m pytest tests/recompute_diff_test.py -q`，或 `cd backend && python tests/recompute_diff_test.py`。临时库经 `_harness.bootstrap_temp_db()` 注入；**三者都不起真实端口**。⚠️ `recompute_diff_test.py` 是 AC-7 的验收底线，**CI 必跑** |

> ✅ **`pytest tests -q` 现在是绿的了**（2026-10-20 实测：**49 passed**，exit 0；
> `--collect-only` 也 exit 0）。两步才做到 —— 两步都是「**让它不该被收集的部分别被收集**」：
>
> 1. **`smoke_test.py` / `attachment_cache_test.py` 补 `main()` + `__main__` 闸门**：
>    此前 `smoke_test.py` 在**导入时**就调 `_bootstrap()` 解析命令行，pytest 的 argv 被它当成
>    自己的参数 ⇒ `argparse` 直接 `SystemExit(2)` ⇒ `INTERNALERROR`（光标停在
>    `args = parser.parse_args()`，看着像 smoke 坏了，其实是**它不该被 pytest 收集**）。
>    同样地，`attachment_cache_test.py` 此前被收集时会**真把整套 70 条断言跑一遍**。
> 2. **`scheduler_test.py` / `bark_test.py` 补 `c` fixture**：这两份里有 9 个
>    `def test_*(c: TestClient)` 用例，原先只由 `main()` 传一个 client 逐个直调，
>    被 pytest 收集时 `c` 会被当成 fixture 名 ⇒ `fixture 'c' not found`（整目录 9 个 ERROR）。
>    fixture 用 `try: import pytest` 包住 —— **没装 pytest 时直接 `python tests/xxx.py` 照常可用**。
>
> ⚠️ 收集到的用例数**现场看那条命令的尾巴**，别照抄文档里的历史值（各模块的 `def test_*` 都在长）。
> ⚠️ **「能整目录跑」不等于「该整目录跑一切」**：`pytest tests` 跑的是**进程内**
> （TestClient）的那些用例，不碰任何真实端口；而 `smoke_test.py` / `enterprise_test.py` /
> `frontend/tests/e2e_test.py` 是**自起临时实例**的独立脚本（前两者已被闸门挡在 pytest 之外），
> 它们之间**不得并行** —— 撞在一起就是「90 秒内没起来」的假红。
> 一次跑完整回归用：`python tests/check_doc_counts.py --suites`
> （它串行实跑 smoke 与 e2e，并核对文档里的断言数 1305 / 530）。

🚨 **对 `auth_guard_test.py` 用 `python tests/auth_guard_test.py` 会「静默通过、一条断言都不跑」**
（模块导入成功、没人调函数）。2026-10-08 实测 `2 passed`。

> 📌 **pytest 已登记为可选依赖**（2026-10-26 更正）：它就在 `requirements.txt` 的
> 「开发与测试（可选）」一节 —— `pip install -r requirements.txt` 会连它一起装上。
> 本文档此前写「`requirements.txt` 里**没有** pytest、要另外 `pip install pytest`」，
> 那与文件内容不符（本仓库的测试本来就要用它，漏登记属于笔误）。
> 「可选」的含义是**只跑服务**不需要它；只想跑后端的话可以把那一行删掉。
> 📌 **本机实测（2026-10-20 复核）**：系统 `python3` 有 pytest **9.1.1**，
> `which pytest` → `/usr/local/bin/pytest`（上一版文档写的「系统 python3 没有 pytest、
> `which pytest` 是空的」**已被实测推翻** —— 那是另一台机器的观测，别照抄过来）。
> **别把「跑不起来」和「静默空跑」混为一谈**：报 `No module named pytest` 是**环境缺依赖**，
> 跑出 `2 passed in 0.95s` 才是真的跑过了；而**直接 `python tests/auth_guard_test.py`**
> 会导入成功、一条都不跑（它没有 `main()`），那种「静默空跑」最容易把守卫当已挂。
> 其余两个测试（`smoke_test` / `e2e_test`）都不需要 pytest。

> 🚨 **想给云盘侧补离线单测时，抄下面这条已被验证的做法**（原
> `upload_chunked_test.py` 用的就是它，2026-10-08 随 Cloudreve 移除一并删除）：
> 不跑真实网盘（要自己账号传几十 MB、要造 413 还得先改 nginx），而是把
> `sp.requests` 换成替身 + 假的 `Response`，逐字段断言**客户端发出去的东西**。
> ⚠️ 其中有个坑：替身一旦生效，`sp.requests.exceptions.SSLError` 就取不到了
> （`AttributeError`）—— 要在 patch **之前**先把异常类存进局部变量。

---

## 为什么是接口级而不是单元测试

后端把**业务逻辑全量放在服务端**，前端只渲染结果，所以"接口返回对不对"就是最终验收标准。
纯算法部分（`app/domain/`）因为没有任何 IO 依赖，将来可以低成本补一套 pytest 单测，
放在本目录下即可。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加了新接口 | 按现有分组追加断言，保持"分组标题 + `check()`"的写法 |
| 断言失败定位 | 脚本会打印期望/实际值；先用 `curl` 复现该请求 |
| 改默认端口 | 传参 `python tests/smoke_test.py http://127.0.0.1:8888` |
| 改 WebDAV 适配器（PROPFIND 解析 / MOVE / MKCOL） | 🚨 **当前无离线单测**，只有 e2e 间接覆盖 —— 值得补一个（做法见上节），别指望回归能挡住 |
