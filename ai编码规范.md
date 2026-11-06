# AI 编码规范（LedgerArk）

> 本规范面向在本仓库工作的 AI 编码代理（也适用于和 AI 结对的人）。它**不是**通用编码守则，
> 而是把 LedgerArk 特有的机器护栏、文档纪律与已发生的真实事故，整理成「动手前必读、
> 动手后必查」的清单。每条规则背后都标注了出处（文件 / 事故），**不要凭通用直觉覆盖它们**。
>
> 项目速览：多币种 · 复式记账 · 自托管个人财务系统。FastAPI + SQLAlchemy 2.0 后端 +
> 原生 ESM 零构建前端（139 个 js 模块）+ SQLite ⇄ PostgreSQL。`app/modules/` 下
> 14 个功能模块（personal / enterprise 常驻 + 12 个可关停）。

---

## 〇、总原则：这个项目的三个反直觉特征

1. **文档是被断言的对象，不是说明文。** 文档里写死的数字（断言数 / 模块数 / 键数 / 行数）
   由 `backend/tests/check_doc_counts.py` 与代码事实两端对撞——**改代码不改文档 = 红**，
   改了一处漏掉另一处抄写点 = 也红。通用习惯「文档最后再补」在这里行不通。
2. **护栏的牙齿是设计出来的。** 冻结值（如模块键数 40 = 3+3+2+12+3+17）不是记录，
   是闸门：任何增长必须是**一次显式决定**，且要把同一个数字的**全部抄写点**一起搬
   （一次解冻实测要同步 8 处）。
3. **测试按依赖分层，且 instance 族彼此不得并行。** 写测试前先想清楚它属于哪层
   （见 §五），跑测试前先想清楚会不会和别人抢临时实例。

## 一、动手前：先核实，不要假设

**判据以实测为准，推演不算数。** 已被实测推翻过的假设：

| 想验证的事 | ❌ 错误做法 | ✅ 正确做法 | 为什么 |
| --- | --- | --- | --- |
| 「模块关停生效了吗」 | 改 `config.yaml` 的 `modules.<x>=false` 再起实例 | 运行时 `PUT /api/modules {name, enabled}` | 注册新账本 / 演示种子会往账本级 `ledger_settings.module_overrides` 写一份全 True 覆盖，盖过 config 的 false；关停后对应接口是 **404**（路由被摘掉）而非 500 |
| 「这个数改对了」 | 按增量推算文档里的数字 | 跑 `python3 tests/check_doc_counts.py`，看末尾「通过 N 项 / 失败 0 项」 | 2026-10-27 实测：e2e 的 477 在 5 处文档里漂了很久而护栏全绿 |
| 「迁移逻辑没问题」 | 读代码推演升级路径 | 造一个只升到前一版本的老库真跑（参考 `migration_0028_test.py`） | 全新库跑不到迁移的回填分支，天然空转 |
| 「前端行为改好了」 | 看代码 / 只跑后端测试 | 跑 `frontend/tests/e2e_test.py`（无头 Chromium 真点界面） | 视图挂载 / SW 接管 / 渲染回归只有真浏览器暴露得出来 |

**读代码时先看文件头部的 ``# AI生成`` 标记与模块 docstring**——本仓库大量文件由 AI 生成
（后端 46 + 测试 8 + 前端 5 处），docstring 里通常写着「为什么有这个文件」和踩过的坑，
那是最密集的项目知识。

## 二、功能性分层：新代码落在哪一层

本项目的分层不是「建议」，是**依赖方向严格单向、无环**的结构（`lint-imports` 拦截 +
架构文档钉死）。写任何代码前先回答「这行逻辑属于哪一层」——放错层的代码不会立刻报错，
但它会让下一次扩展变贵。

### 后端八层模型（依赖只许自上而下）

| 层 | 位置 | 职责（一句话） | 分层硬规则 |
| --- | --- | --- | --- |
| 组装根 | `app/main.py` | 唯一知道所有层的地方：中间件 / 路由装配 / 静态托管 | 不写业务；可关停模块的路由在这里按 `_MODULE_ROUTERS` 装配 |
| ① 内核 | `core/` | 配置加载 + 请求级依赖装配（`get_repos`） | 不碰业务语义 |
| ② 数据 | `db/` | 方言差异收敛 + Engine/会话/事务 + ORM 模型 | 业务读写不走这层直接写 SQL |
| ③ 仓储 | `repositories/` | **全项目唯一的数据库读写入口** | 新表必加 Repository 并挂 `Repositories` 门面；作用域隔离靠类上声明 `user_scoped` / `ledger_scoped`，**不要在查询里手拼隔离条件** |
| ④ 领域 | `domain/` | **纯函数**业务算法：金额 / 余额 / 周期 / 复式记账 / 成本结转 | **零 IO、零框架**（实证：只 import 标准库与 domain 内部）——不得出现数据库调用、HTTP、FastAPI/SQLAlchemy 符号 |
| ⑤ 服务 | `services/` | 业务编排，固定公式：**校验 → 换算 → 落库 → 副作用 → 整形出参** | 不直接发 SQL；跨模块编排用函数体内延迟导入（契约豁免已登记） |
| ⑥ 契约 | `schemas/` | 入参校验模型 | 新契约必须登记 `__init__.py` 导出清单，否则等于没写 |
| ⑦ 接口 | `routers/` | HTTP 边界，**薄到一眼看完** | 只做：参数解析 → 调 service → 返回。业务逻辑出现在 router = 放错层 |
| ⑧ 模块 | `modules/` | 「某个业务场景」才有语义的东西（14 个，12 个可关停） | 模块内部自成 **`domain/`（纯算法）+ `services/`（编排）** 二分，与全局同构 |

**判层三问**（拿不准时按顺序问）：
这段逻辑不需要 IO、给它输入就能算输出？→ `domain`。
它要读写数据库？→ 只能经 `repository`（唯一入口）。
它只是「把 HTTP 参数变成 service 调用」？→ `router` 薄层，写完再读一遍，业务味重了就下沉。

### 新功能落点速查（完整版见 `docs/架构/后端架构.md` §八）

| 场景 | 落点顺序（漏一步 = 静默缺陷） |
| --- | --- |
| 新增「写」接口 | `schemas/contracts.py`（登记导出）→ `services/` 业务函数 → `serializers.py` 出参 → `routers/` **找已有文件加**（不要新建）→ 新建了 router 才去 `main.py` 登记 → smoke 补断言 |
| 新增表 / 字段 | `db/models.py`（金额 `_minor`、主键 `StrId`）→ `repositories/repos.py` 挂门面 → `alembic revision --autogenerate` → 按上一行走 |
| 新增统计维度 | `domain/` 纯函数 → `services/state.py` 组织 → `routers/settings_stats.py` 暴露（**domain 里不得有数据库调用**） |
| 动交易类型 / 会计口径 | 只动 `domain/tx_types.py` 单一真相源（契约 / 常量 / 语义表 / 谓词），`tx_types_test.py` 会拦住两侧目录与前端下拉的漏登记 |

> 「找已有 router 文件加，不要新建」不是风格偏好：路由文件数、模块清单、接口前缀都被
> check_doc_counts / 模块索引钉着，新建文件的抄写成本是成对的。

### 前端分层（零构建 ESM，139 个模块）

| 目录 | 职责 |
| --- | --- |
| `core/`（22） | 基建：`store`（唯一可变状态）、`catalog`（视图/账本类型判据）、`registry`（注册表）、`api`、`router` |
| `views/`（29） | 视图模块：挂载 / 渲染 / 事件 |
| `forms/`（20） | 表单模块 |
| `actions/`（13） | `data-act` 动作分片（注册表冻结每分片键数） |
| `ui/`（6） | 通用组件 |

新视图的注册链路（缺一环 = 侧栏不出现或关停不回退）：
`catalog.js` 的 `VIEWS` 登记（`module` 标记 / `hidden` 不进侧栏但参与标题查表）→
`registry.js` 注册渲染器（`guard` + `fallback`：模块关停时回退 `dashboard`）→
账本类型过滤用 `catalog.viewAllowedForLedgerKind`（**侧栏与设置页共用同一份**，
不要在视图层再写一份过滤——曾因此出现过「侧栏没有、设置里还在列」的双口径 bug）。

### 为什么这样分（扩展与维护的直接收益）

- **换数据库只动 `db` 层**（方言收敛在那一处），业务算法一行不改；
- **`domain` 纯函数可直接单测**（`plans_schedule_test.py` 不碰库不起服务，秒级跑完
  排期算法的全部不变量）；
- **新可关停模块 = 复制模块骨架 + 三处成对登记**（config / 契约 / 文档索引），
  既有模块零改动；
- **改动的爆炸半径按层圈定**：改「怎么算」在 `domain`，改「怎么存」在 `repository`，
  改「怎么传」在 `router` —— review 与测试都只需盯一层。

跨层违规（核心层 import 模块 / 模块互依）由 §四的两条 import 契约机器拦截；
**层内放错（业务逻辑写进 router、算法写进 service）机器拦不住**，靠本节的三问自查。

---

## 三、数字与文档纪律（最容易翻车的一节）

### 改任何「接口面 / 键数 / 模块数 / 断言数」之后，必须跑：

```bash
cd backend && python3 tests/check_doc_counts.py        # 全量（含 OpenAPI）
cd backend && python3 tests/check_doc_counts.py --no-api   # 静态部分，秒级
```

它有六类检查（CHECKS / FORBIDDEN / PREFIX_EXPECT / 完整性 / 目录树行数 / 模块索引），
同一批数字往往在 **20+ 处**抄写：根 README、docs 索引、架构图 html 7 个区段、各层
README、模块索引表、核心账务系统目录树……**护栏会指出哪几处红了，逐一同步，不要只改
报错的第一处。**

### 两个静默陷阱（都实测踩过）：

1. **FORBIDDEN 旧值禁令会反过来挡住新合法值。** 旧值成为当前真值后必须从禁令里
   摘除 / 改写，否则 `check_forbidden` 报红（「75」「8 个设置标签」都出过这事）。
2. **PREFIX_EXPECT 的键必须与 check_openapi() 里的字符串字面量键清单逐字一致**——
   漏一个键 ⇒ `.get(pfx,[0,0])` 静默得 (0,0)，报出来像「接口没注册」。

### 冻结值 = 显式决定，不是顺手改

`module_settings_test.py` 冻结着模块键数（40 = investment 3 + wardrobe 3 + reports 2 +
todo 12 + nav 3 + ai_assistant 17）。要加一个键：

- 先拍板「这是认增长还是回退」——**不要替用户拍板**（历史上这类决定要留档）；
- 认增长 ⇒ 同步改护栏冻结值 + `MODULE_SETTINGS_OWNERS` 登记注释 + **全部文档抄写点**
  （实测一次要动 8 处）+ check_doc_counts 的 truth/CHECKS/FORBIDDEN；
- 新键还要走机械登记：`SettingsPatch` 契约 → 归一表（`_AI_LIMITS` / `_AI_NON_STRING`）
  → 前端设置页，漏一处的表现全是**静默**（422 / 空串没归一 / 输入框回填空白）。

### 加新钉子后要做「注入反向验证」

把新值改回旧值 ⇒ 当场必须红 ⇒ 还原即绿。没有牙齿的护栏比没有护栏更危险
（它会给人「已被保护」的错觉）。

## 四、模块边界（import 契约）

`backend/setup.cfg` 两条契约，`cd backend && lint-imports` 校验：

1. **core-no-modules**：核心六层（core/db/domain/repositories/services/schemas）
   不得 import `app.modules`。六个包必须**逐个列全**——漏掉一层 = 该层将来可以悄悄
   违反而不报错。既有豁免全部显式登记在 `ignore_imports` 并写明理由。
2. **modules-no-cross**：14 个功能模块**互不依赖**（independence，连间接路径一起拦）。

**新增功能模块要成对动三处**：`core/config.py::MODULES`、setup.cfg 的
modules-no-cross 列表、check_doc_counts 的 PREFIX_EXPECT + 模块索引行。
⚠️ **漏进 modules-no-cross = 该模块将来能偷偷 import 别的模块而不报错**（契约只对
列进去的包名生效——ai_assistant 就这么漏过一次）。确需跨模块调用（如 AI 工具派发器）
就显式登记 `ignore_imports` 并写明理由，**不要**把模块从列表里拿掉。

组装根 `app.main` 天然不受约束（它本来就该知道所有层）。

## 五、测试：写之前先分层，跑之前先看标记

四层基建唯一实现在 `backend/tests/_harness.py`（环境层 bootstrap_temp_db / 实例层
start_temp_backend / 断言层 Checker / 用例层），`cd backend && pytest` 是唯一入口。

| 层 | 判据（conftest 按源码依赖自动打标，不维护名单） | 特点 |
| --- | --- | --- |
| static | 只 import 被检子模块、不 boot app | 秒级，随便跑 |
| inproc | TestClient / import app.main（临时库，不起端口） | pytest tests 默认包含 |
| instance | `subprocess.Popen(` / `start_temp_backend(`（真起临时实例） | **彼此不得并行**；默认被 deselect（addopts = `-m "not instance"`），`pytest -m instance` 选出 5 条串行 |

写新测试的规则：

- **临时库一律走 ``_harness``**：`bootstrap_temp_db()`（复制真实 config 改写
  sqlite.path + 回读校验 + atexit 清理）。**绝不碰 ``data/ledger.db``** —— 历史上
  测试把 22 个账号塞进过真实库且断言全绿。
- ⚠️ `settings` / `engine` 是 **import 时载入的单例**：环境变量必须在
  `import app.*` **之前**设好；已经配过就沿用（setdefault 纪律），第二个模块改不动。
- **文件命名决定它能不能入库**：`.gitignore` 把 `test_*.py` 当临时测试，真测试必须叫
  ``*_test.py``。写完 `git check-ignore -v <file>` 验一下。
- 新脚本可被 pytest 收集的前提：import **零副作用**（执行体收进 `main()` + 闸门；
  有 argparse 的先把 `sys.argv` 收窄成程序名）。
- instance 族加 ``test_main`` 薄包装时：`SystemExit(0)` 要转成正常返回
  （pytest 会把它判 FAILED）。
- 迁移 / 重构既有测试前**先跑基线快照**，迁后逐份对比**断言数 / 退出码 / 输出形状**
  三者全保持。smoke 的 `check()` 刻意没迁进 Checker（FAIL 存合并串、返回值被当条件，
  语义不同）——别「顺手统一」它。

## 六、后端硬约束

- **金额用最小单位整数**（`_minor` ×100、汇率 `_micro` ×1e6），计算全程 `Decimal`，
  只在出参转浮点。账目差一分钱也是错。
- **alembic 迁移是历史快照**：描述的是「当时往哪张表加了列」，改写它 = 伪造历史。
  语义护栏对迁移目录整体豁免。
- **列表接口的裸查询参数必须写 `Query(alias="xxxYyy")`**——写成 `account_id` 会被
  FastAPI 静默忽略，返回全量且不报错。
- **同一列不许被两个模块认领**（`MODULE_SETTINGS_OWNERS` 互斥）；模块键住在账本级
  `ledger_settings.module_settings`，**不许**往用户级 `settings` 单行表塞模块列
  （多账本共享配置的串台 bug 不许复活）。
- 错误路径**宁可启动前炸，不要静默失配**：临时配置回读校验、找不到锚点直接抛错，
  都是同一哲学的实例。

## 七、前端硬约束

- **可变状态收在 `core/store.js`，赋值必须走 `setXxx()`**（ESM import 绑定只读，
  语言强制）。
- **路由编码 / 解码写在同一个对象里（`VIEW_ROUTES`）**——分开放会导致「刷新后筛选
  静默丢失」，不报错、不白屏，极难排查。
- 视图注册表 `registry.js` 支持 guard / fallback（模块关停时回退）；账本类型过滤的
  判据下沉在 `core/catalog.js`（`viewAllowedForLedgerKind`），**侧栏与设置页共用同一份**，
  不要在视图层自己再写一份过滤。
- 零构建、无打包器：新增 js 模块 = 直接 ESM import；「前端 N 模块」这个数被
  check_doc_counts 钉着，加文件记得看 §三。

## 八、E2E 与测试方法学的已知陷阱

- 本项目有 `sw.js`（Service Worker）：用 Playwright / CDP `route` 拦截请求做「假依赖」时
  必须 `new_context(service_workers='block')`——**route 拦不到由 SW 响应的请求**，
  否则拦截静默失效、拿到真实模块。
- CDP `Page.reload(ignoreCache=True)` 会连 SW 控制权一起旁路：凡断言「SW 已接管」，
  必须在该断言前补一次**普通** reload。
- 同 hash 的 `Page.navigate` 是**同文档导航**（视图不重挂）：断言列表 / 视图重建前先
  `hard_reload()`，否则「看不到新条目」和「渲染失败」无法区分。
- e2e 断言数（当前 513）在文档 **11 处** + check_doc_counts 6 个 expected 同步——
  加断言后复算并全部更新，`check_doc_counts.py --no-api` 会核对。
- 测 AI 链路可切 echo 自检框架（`PATCH /api/settings {aiFramework:'echo'}`），
  零外部依赖跑通发送 / SSE / 落库。
- 用例之间**不能靠「上一条没留状态」的默契**：会改「当前会话」或故意制造
  console.error 的分节放最后，进后续分节前清哨兵（如 `window.__feErrs`）。

## 九、改动后的验证清单

按改动类型跑对应项（命令都在仓库根）：

| 改动 | 必跑 | 预期（2026-10-27 基线） |
| --- | --- | --- |
| 任何后端代码 | `cd backend && env -u PYTHONPATH python3 -m pytest tests -q` | **216 passed**（5 deselected 是 instance） |
| 接口面 / 计数 / 文档 | `cd backend && python3 tests/check_doc_counts.py` | 全绿（`--no-api` 当前 583 项） |
| 模块关停 / 路由 | `cd backend && python3 tests/smoke_test.py` | 通过 1305 项 / 失败 0 项 |
| 前端行为 | `env -u PYTHONPATH python3 frontend/tests/e2e_test.py` | 通过 511 项 / 失败 0 项 |
| import 结构 | `cd backend && lint-imports` | 2 contracts kept |
| instance 族 | `cd backend && python3 -m pytest tests -m instance -q` | 5 passed（串行，约 1.5 分钟） |

⚠️ **别并行跑两个「自起临时实例」的测试**——撞在一起是「90 秒内没起来」的假红，
不是代码坏了。`PYTHONPATH` 不该进被测进程（`env -u PYTHONPATH`）。

## 十、提交纪律

提交信息里**带上实测计数**，这是本仓库的既有风格，也是事后追责的依据：

```
AI 助手：站内提醒并入 + 输入框滚轮禁用 + 会话超时自动新开;
"e2e 477→496、check_doc_counts 546/0、lint-imports 2 kept"
```

数字必须是**这次实测**的，不是抄上一次的。

## 十一、必须停下来问人的时刻

以下决定**不要**替用户拍板：

1. **冻结值解冻**（模块键数 / 断言数 / 契约豁免）：认增长还是回退，是产品决定；
2. **新增可关停模块**（牵 config / setup.cfg / 文档索引三处成对改动）；
3. **删除测试或断言**：「断言对象没了就该删断言」成立，但删的原因要写进提交说明；
4. **改写迁移文件**：默认禁止（历史快照）；
5. **数据库 schema 变更**：走 alembic 新迁移，不动旧迁移。

---

> 这份规范本身也受文档纪律约束：其中的实测数字（216 / 583 / 1305 / 511 / 5）会随代码
> 演进漂移，引用时以 `check_doc_counts.py` 与各测试的实际输出为准。发现规范与现实
> 冲突时，**以护栏和实跑为准，然后回来改这份文档**。
