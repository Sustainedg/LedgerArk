# 内核层 · core

> 全后端最底层：把「配置」和「请求级依赖装配」这两件全局基础设施收在一处。

---

## 职责边界

**做**
- 读取 `config.yaml` 与环境变量，产出 `Settings` 对象
- 提供 FastAPI 依赖：数据库会话、仓储集合、PATCH 载荷解析
- 定义并暴露目录定位常量（`BACKEND_DIR` / `PROJECT_DIR`）

**不做**
- 任何业务判断
- 任何 SQL 语句、ORM 模型定义
- 任何 HTTP 路由

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `config.py` | `Settings`、`settings`、`MODULES`、`module_ids()`、`BACKEND_DIR`、`PROJECT_DIR`、`resolve_config_path()`、**`relative_base()`**（配置里相对路径的解析基准：源码模式 `BACKEND_DIR`，托管模式由 `LEDGER_APP_ROOT` 接管）、`write_driver()`、`write_module()` | 三层合并式配置加载 + 连接串构造 + 路径推导 + **回写 `database.driver` 与 `modules.<name>`** + 可关停模块的**唯一清单** |
| `modules_runtime.py` | `ModuleRuntime`、`module_runtime` | **可关停模块的运行期开关**：把模块路由从运行期路由表里热摘掉 / 装回（设置页「模块管理」标签的执行者，见下） |
| `deps.py` | `get_session`、`get_repos`、`get_current_user`、`require_admin`、`patch_payload`、`parse_date` | FastAPI `Depends` 依赖工厂 + **日期解析唯一出口** + **认证 / 管理员两道闸** |
| `session_commit.py` | `SessionCommitMiddleware`、`finish_session`、`SESSION_KEY` | **把请求级会话的提交提前到响应体发出之前**（见下） |
| `security.py` | `hash_password`、`verify_password`、`create_access_token`、`decode_token`、`encrypt_api_token`、`decrypt_api_token` | 认证安全：**pbkdf2_sha256** 口令哈希（bcrypt 仅用于校验历史哈希）+ JWT 签发 / 校验（注册 / 登录 / `/api/auth/me` 用）+ **个人 API Token 的对称加解密**（可回看：密文落 `users.api_token_encrypted`，密钥由 `auth_secret` 派生；认证仍走 SHA-256 哈希）。`decrypt_api_token()` 解不开（旧 token 无密文 / 密钥变更）时抛 `InvalidToken`，由路由兜成「不可读」而非 500 |
| `scheduler.py` | `start_scheduler()`、`shutdown_scheduler()`、`add_job(job_id, func, trigger)`、`remove_job(job_id)`、`run_module_job(module_id, func)` | **全局调度器单例**（APScheduler `BackgroundScheduler`）：`recurring` / `todo` / `income_share` 等模块通过 `add_job` 注册自己的定时任务，**不再各自持有独立实例**。`run_module_job` 是模块 job 的统一执行壳：先查 `settings.module_enabled` 开关、再在事务里跑 func，单点失败不拖垮整批 |
| `version.py` | `VERSION`、`VERSION_PREFIX`、`version_label()`、`version_info()` | **系统版本号的唯一真相源**（当前 `V0.03`）。`main.py` 的 `FastAPI(version=)` 与设置页「系统信息」卡片都从这里读 —— 版本号过去硬编码在 `main.py` 两处，改一处漏一处**不报错**，只是界面与接口各说各话 |
| `changelog.py` | `CHANGE_TYPES`、`RELEASES`、`release_list()`、`changelog()` | **版本历史的唯一真相源**（设置页「系统信息 → 版本历史」那一页）。刻意与 `version.py` 同目录：版本号与「逐条挂在版本号下的记录」分开两处必然各自漂移。`changelog()` 顺手核对「最新一条 == 当前版本」并以 `currentReleased` 回报 —— 发版时忘了补记录，页面会**显式提示**，不是静默地少一版 |
| `selfupdate_release.py` | `ASSET_NAME`、`Release`、`ReleaseAsset`、`parse_release(data)`、`find_asset(data)`、`extract_sha256_from_notes(notes)`、`is_version_tag(tag)` | **GitHub Release 协议适配**：把 Release JSON 翻成本项目能用的结构（纯函数，不发请求）。与 `selfupdate.py` 分开是因为「解析」无 IO 而「安装」全是 IO —— 混在一起就说不清哪一段会被网络拖垮。⚠️ **产物缺失 ≠ 没有新版本**：tag 是版本号但没带产物包 = 一次没发完的发布，必须报错，不能静默返回「已是最新」（把发布事故伪装成好消息） |
| `selfupdate_github.py` | `DEFAULT_REPO`、`DEFAULT_API_BASE`、`MAX_ARCHIVE_BYTES`、`repo_slug()`、`api_base()`、`check_latest()`、`previous_release_version(current)`、`_fetch_release_by_tag(tag)`、`_resolve_sha256(release)`、`_download_asset(url, sha)` | **GitHub 交互**（网络那一侧）：查最新 Release、按 tag 取某个 Release、解析 SHA256、下载产物包。与 `selfupdate.py` 分开是因为两者是两种外部依赖：网络会超时 / 被限流 / 返回 404，文件系统会写坏 / 被填满。公开仓库**匿名可读**，默认不带 token；设 `LEDGER_UPDATE_TOKEN` 才带（提额 + 支持私有库） |
| `selfupdate.py` | `SelfUpdateError`、`KEEP_VERSIONS`、`deployment_mode()`、`managed_root()`、`releases_root()`、`current_link()`、`installed_versions()`、`current_version()`、`install_release(release)`、`rollback(version)`、`rollback_target()`、`rollback_target_any()`、`schedule_restart(delay)`、`restart_command()`、`read_restart_marker()`、`status(release)` | **自更新机制**（文件系统那一侧）：下载 → SHA256 双源校验 → 安全解压 → 原子改名 → 切 `current` 指针 → `os.execv` 原地重启。两种部署形态共用一套代码：有 `releases/current` 指针 = **托管模式**（可一键更新），没有 = **开发模式**（只检测不安装，提示用 git）。**回滚本地优先、缺失则网络**：本地有版本目录就直接切指针（瞬时、原子、离线可用），本地没有才从 GitHub 下载。重启用 `os.execv` 而非 `os._exit` —— 保持**同 PID**，容器不退出、新装的依赖不丢 |
| `__init__.py` | — | 层说明 |

### scheduler.py · 全局调度器

**一个** `BackgroundScheduler` 单例，模块级私有（`_scheduler`），由 `main.py` 的 `lifespan`
调 `start_scheduler()` / `shutdown_scheduler()` 起停 —— 两者都是**幂等**的
（已起 / 已停时直接 return，重复调用不报错）。

> 🚨 **调度器始终运行，模块关停时线程不停。** 这是刻意设计：真正的「关停」由
> **每个 job 内部第一件事**检查 `settings.module_enabled(<模块>)` 决定跳过执行 ——
> `modules/recurring/services/scheduler.py` 与 `modules/todo/services/scheduler.py` 都是
> 这个写法。重新启用模块后 job 立刻恢复扫描，不用重启后端。
> **别在 `start_scheduler()` 里按模块开关挑 job** —— 那会让「关停 → 启用」必须重启后端，
> 破坏设置页「模块管理」热切换的承诺。

`add_job(job_id, func, trigger)` 是模块注册 job 的唯一入口（`job_id` 全局唯一，重复注册会顶掉前一个）；
`remove_job(job_id)` 目前**没有调用点**（`xref 0`），保留是因为注册与注销成对才不容易漏。

模块自己不在 `main.py` 里注册 —— 它们在 `lifespan` 阶段调 `add_job`，
这样「加一个带定时任务的功能模块」不需要改组装根。

### config.py

`Settings` 是 dataclass，只在导入期实例化一次（模块级单例 `settings`）。
关键属性：

| 成员 | 说明 |
| --- | --- |
| `raw` | 合并后的完整配置字典 |
| `db` / `driver` / `echo_sql` | 数据库段配置（`driver` = **当前生效**的驱动） |
| `build_db_url()` | 产出 SQLAlchemy 连接串（PostgreSQL 会做 URL 转义） |
| `build_url_for(driver)` | 产出**指定**驱动的连接串，用于设置页展示「切过去会连哪个库」 |
| `server` / `cors_origins` / `serve_static` / `frontend_dir` | 服务段配置 |
| `auth` / `auth_secret` / `auth_algorithm` / `auth_token_expire_hours` | 认证段配置：JWT 密钥 / 算法（HS256）/ 令牌有效期（小时） |
| `config_path` / `file_raw` | 配置文件绝对路径 / 文件原文解析结果（**不含环境变量覆盖**） |
| `file_driver` / `default_driver` / `next_driver` | 文件里的驱动 / 代码默认驱动 / **下次启动**会用的驱动 |
| `env_lock` | 环境变量是否**接管**了驱动选择（`LEDGER_DB_URL` / `LEDGER_DB_DRIVER` 非空即接管） |
| `module_enabled(name)` / `file_module(name)` / `modules_enabled(name)` | 模块开关：考虑环境变量覆盖后的值（= 下次启动会用的值）/ 配置文件里写的值。`modules_enabled()` 是 `module_enabled` 的**模块级快捷方式**，只给**启动期**装配路由用 |
| `module_env_lock(name)` | 哪个环境变量接管了这个模块（`LEDGER_MODULES_<NAME>`），没接管返回 `None` |
| `MODULES` / `module_ids()` | 可关停模块的**唯一清单**（模块级常量，不是 `Settings` 成员）：`_DEFAULTS["modules"]` 的键、设置页「模块管理」的卡片、`main.py` 的装配白名单都从它长出来 |

#### 运行期回写配置（系统设置 / 模块管理）

设置页有两个标签会在运行期改写 `config.yaml`，这件事落在 `config.py` 而不是服务层，
因为「怎么在不破坏注释的前提下改一行 YAML」是配置格式问题，不是业务问题。

| 函数 | 行为 |
| --- | --- |
| `resolve_config_path()` | 定位配置文件：`LEDGER_CONFIG_PATH` > `config/config.yaml`（目录常量由 `__file__` 回溯） |
| `write_driver(driver)` | **外科手术式**改写：正则只替换 `database:` 块里的 `driver:` 那一行，其余注释 / 顺序 / 缩进原样保留；原子写（临时文件 + `replace`）+ 回读校验，校验不过自动还原 |
| `write_storage(...)` | 写 `storage:` 段：引擎（`local` / `webdav`）+ WebDAV 一组配置（base_url / 凭据 / base_path）。**与驱动同语义**：写盘 + 重启才生效，当前进程的 Provider 不跟着换；`None` = 不改该键，空串 = 清空（`_rewrite_storage` 定位 `storage` 段，`_rewrite_subsection` 定位 `webdav` 子段） |
| `write_module(name, enabled)` | 同一个套路，写的是 `modules:` 块里的 `<name>:` 那一行。**时间语义与驱动不同**：驱动是「写盘 + 重启才生效」，模块开关是「写盘 + **本进程立刻生效**」 |

两者共用 `_atomic_rewrite()`（原子写 + 回读校验 + 失败还原）与 `_find_block()` /
`_block_end()`（定位顶层块）。**新加写入口时必须复用它们** —— 漏在任何一个写入口上，
就是一条能静默把配置改坏、下次启动直接起不来的路径。

> ⚠️ 三个必须记住的点：
> 1. **改驱动文件 ≠ 生效**。当前进程的引擎、连接池、方言后端在启动时就定死了，
>    `write_driver()` 只改盘上的值，「需要重启」是设计而不是偷懒（详见
>    `services/README.md` 第 7 条）。
> 2. **模块开关反过来**：`write_module()` 写盘只是为了「重启后仍然记得」，
>    让开关**立刻**起作用的是 `module_runtime.set_enabled()`（见 `modules_runtime.py`）。
> 🚨 **`modules_enabled()` 与 `module_runtime` 不是一回事**：前者读的是**配置文件快照**，
>    回答「按配置该不该装」，只在 `main.py` 启动时装配路由时用一次；
>    服务跑起来之后「此刻到底挂没挂」的真相在 `modules_runtime.py`，**那才是热切换的唯一出口**。
>    问「这个模块现在能用吗」却去读 `modules_enabled()`，会拿到过期的配置值。
>    调用顺序**先写盘、后动路由** —— 反过来的话，写盘一失败就变成
>    「页面说关了、重启后又自己开回来」，而用户只会认为开关是坏的。
> 3. **`LEDGER_CONFIG_PATH` 不算「接管」**。它只是换个文件位置，改的还是被指定的那个文件；
>    真正会冻结切换能力的是 `LEDGER_DB_URL` / `LEDGER_DB_DRIVER`，
>    以及模块侧的 `LEDGER_MODULES_<NAME>`（见 `module_env_lock`）。

### modules_runtime.py

可关停模块的**运行期**开关。设置页「模块管理」标签点一下，这里负责让路由
**从运行期路由表里真的消失 / 回来**（写回配置文件那一步在 `config.write_module`）。

| 成员 | 说明 |
| --- | --- |
| `ModuleRuntime.bind(app, routers, guards=None)` | 装配期登记「模块 id → router」，并记下核心路由条数。`guards` 是可选的「模块 id → 依赖 callable」，随 `include_router` 挂上，在请求期按当前账本的 override 拦 404。**必须在核心路由注册完之后、静态托管之前调** —— 早一步会数错「核心路由条数」，晚一步模块路由就排到 `app.mount("/")` 后面去了 |
| `enable(name)` / `disable(name)` | `include_router` / 从 `app.router.routes` 里摘掉；都会顺带清 `openapi_schema`（不清的话 `/docs` 一直展示关停前的接口列表） |
| `snapshot()` | `{模块 id: 挂没挂}` —— **`GET /api/meta` 的 `modules` 段取的就是它** |
| `module_runtime` | 全进程唯一实例。`main.py` 装配期 `bind`，`services/modules.py` 在设置页点开关时调它 |

> ⚠️ 路由**插回原位置**不是洁癖：`main.py` 末尾挂着 `app.mount("/", StaticFiles(...))`，
> 挂在根上的静态托管会吞掉**后注册**的路径。把路由简单 append 回去的实现，
> 表现是「关掉再打开之后 404」，而启动态一切正常 —— 只在「关一次再开」这个
> 操作序列下复现，用 `_insert_at()` 按「核心路由之后、声明顺序依次排」算位置。
>
> ⚠️ 本模块**不 import 任何功能模块**：router 对象由组装根通过 `bind()` 交进来，
> 所以 `core-no-modules` 契约不受影响。

### deps.py

| 依赖 | 作用域 | 行为 |
| --- | --- | --- |
| `get_session` | 每请求 | 生成器依赖，把会话挂到 `scope[SESSION_KEY]`，出栈时 `commit()`、异常时 `rollback()`、最终 `close()`（**真正的提交时机不在这里**，见下） |
| `get_repos` | 每请求 | 基于会话构造 `Repositories` 聚合门面，并**按 JWT 里的 `user_id` 隔离数据**（`Repositories(session, user_id=...)`） |
| `_user_id_from_request` | — | 从 `Authorization: Bearer <token>` 提取 `user_id`，无令牌 / 无效返回 `None` |
| `get_current_user` | 每请求（按需） | 拿 `_user_id_from_request` 的结果查 `User`：无令牌 **401**、用户不存在 **401**、`is_active=false` **401**（禁用即踢出，不必等令牌过期）。**要「当前用户是谁」而不只是「按谁隔离数据」时用它** —— `get_repos` 只把 `user_id` 塞进仓储，不保证这个用户还存在、还启用 |
| `require_admin` | 每请求（按需） | 在 `get_current_user` 之上加一道 `is_admin` 判定，非管理员 **403**。`routers/users.py` 的 4 个接口全部靠它把关 |
| `patch_payload` | — | 工具函数：`model_dump(exclude_unset=True)`，实现 PATCH「只改显式提交的字段」语义 |
| `parse_date` | — | **查询参数日期解析的唯一出口**：空值 → `None`，`YYYY-MM-DD` → `date`，非法一律抛 400 |

> ⚠️ `parse_date` 之前在 `routers/transactions.py`、`routers/journal.py`、
> `routers/settings_stats.py` 各被抄了一份，现已收口到这里（**24 处调用**：
> `transactions` 4 / `journal` 3 / `settings_stats` 4 / **`financial_statements` 5**
> （资产负债表 `as_of` + 利润表的 `date_from` / `date_to` + 现金流量表的 `date_from` / `date_to`）/ **`audit` 2**（`dateFrom` / `dateTo`
> 两个筛选参数的解析））。
> 复核走 `tests/check_doc_counts.py`（它显式排除 `def` 与 import 行，且按
> `line.count("parse_date(")` 数同一行里的多次调用）；
> **裸 `grep -rn "parse_date(" app/ --include="*.py"` 合计会数到 20 行** —— 它数的是**行**而非调用点：
> 这 20 行里有 1 行是 `deps.py` 的**定义行**（`def parse_date(value…` 自己带括号），
> 而 `journal.py` / `settings_stats.py` / `financial_statements.py` 又各有 1 行写了两次调用
> ⇒ 20 行 ≠ **22 个调用点**（20 − 1 行定义 + 3 处同行的第二次调用 = 22），别被它带走。
> **例外**：`services/ledger.py::_to_date(value, strict=False)` 只服务
> `import_state` 的脏日期（宽松解析），不要拿它做接口入参校验。

```python
# 路由里的标准写法
def update_account(account_id: str,
                   payload: AccountPatch,
                   repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_account(repos, account_id, patch_payload(payload))
```

### session_commit.py —— 提交时机

🚨 **FastAPI 的 `yield` 依赖是在响应发出「之后」才收尾的**（`fastapi/routing.py` 里
`await response(scope, receive, send)` 写在 `async with AsyncExitStack()` **之外**）。
如果只靠 `get_session` 里的 `commit()`，那么「接口返回 201」和「事务真正落库」之间
存在一个窗口：客户端拿到成功响应后立刻发下一个请求（uvicorn 并发处理新连接，同步
端点又跑在线程池里），后一个请求会**读不到刚写的数据**。

实测表现：冒烟的「重复月末结账应被拒」偶发返回 **500**（`UNIQUE constraint failed:
period_closings.period`）而不是 400 —— 第二次结账没读到第一次刚写的那行，于是又插一次。

修法是一层**纯 ASGI 中间件** `SessionCommitMiddleware`（`main.py` 里注册，包在 CORS 之内）：
包住 `send`，在**最后一个响应体分片发出之前**按状态码收尾会话（<400 提交，否则回滚）。
不用 `BaseHTTPMiddleware` —— 它拿不到这个精确时刻。同步端点跑在线程池里，
ContextVar 传不回事件循环线程，所以会话借 **`scope`** 传递（同一个 dict 对象）。

验证手法：临时把提交延迟 50ms（放大窗口），重复结账异常 **10/20**；加上中间件后同样
延迟下 **0/20**。

---

## 配置优先级

```
代码默认值（_DEFAULTS）
    ↓ 被覆盖
config/config.yaml
    ↓ 被覆盖
环境变量
```

| 环境变量 | 覆盖项 |
| --- | --- |
| `LEDGER_DB_DRIVER` | `database.driver`（并**冻结**设置页的切换能力） |
| `LEDGER_DB_URL` | 整体连接串（优先级最高，直接跳过拼接，同样冻结切换） |
| `LEDGER_DB_ECHO` | `database.echo` |
| `LEDGER_HOST` / `LEDGER_PORT` | `server.host` / `server.port` |
| `LEDGER_MODULES_<NAME>` | `modules.<name>`（如 `LEDGER_MODULES_INVESTMENT=false` 起一个关停态实例；`<NAME>` 取 `MODULES` 里的 id 大写，作用等价于设置页「模块管理」；设了它就**冻结**该模块的界面切换 —— 见 `module_env_lock`） |
| `LEDGER_CONFIG_PATH` | 配置文件位置本身（默认 `config/config.yaml`），**不冻结切换** |

---

## 依赖关系

- **依赖**：无内部依赖（仅标准库 + `pyyaml` + `fastapi` + `sqlalchemy` + `jose` + `passlib`（认证））
- **被依赖**：`db`（取配置）、`routers`（取依赖）、`main.py`（取 `settings`）、`run.py`（取 `settings`）

---

## 约束与注意事项

1. **目录层级敏感**
   `config.py` 顶部的 `CORE_DIR / APP_DIR / BACKEND_DIR / PROJECT_DIR` 是从
   `__file__` 逐级回溯得到的，`CONFIG_DIR = PROJECT_DIR / "config"` 由此拼出。
   `config/config.yaml` 与 `frontend/` 都靠它定位，
   **一旦移动 `core/` 的位置必须同步改这些行**，否则会静默找错文件（不报错，只是找不到配置/前端）。

   ⚠️ **配置文件位置 ≠ 相对路径基准**（2026-10-05 拆出 `config/` 时确立）：
   `CONFIG_DIR` 只决定「读哪个 yaml」；而 yaml 里的 `database.sqlite.path` 与
   `avatar.storage_dir` 仍按 **`BACKEND_DIR`** 解析。两者刻意不联动 ——
   理由与「冒烟测试为何必须显式改写 `sqlite.path`」见 `build_url_for()` 的注释。

2. **`settings` 是导入期单例**
   进程内只加载一次。改了 `config.yaml` 必须重启服务。

3. **连接池参数会被透传给 Engine**
   `database` 段里除 `echo` 外的键都会作为 kwargs 传给 `create_engine()`。
   而 `echo` 单独在 `engine.py` 里显式传，所以那里剔除了它——否则报
   `got multiple values for keyword argument 'echo'`。

4. **PATCH 一律走 `patch_payload()`**
   不要用 `payload.model_dump()`，那会把未提交字段的默认值一起写库。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 新增一个配置项 | `_DEFAULTS` 加默认值 → `config.yaml` 加实际值 → `Settings` 加 property |
| 新增一个请求级对象（如当前用户） | `deps.py` 加 generator 依赖 → 路由 `Depends()` 取用 |
| 换数据库连接串 | 用 `LEDGER_DB_URL` 环境变量，或改 `database` 段 |
