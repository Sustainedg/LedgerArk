# LedgerArk · 后端

FastAPI + SQLAlchemy 2.0 的记账后端。同一套代码支持 **SQLite** 与 **PostgreSQL**，切换只改配置。

> 想看"为什么这么分层、一次请求怎么走"，请读 [../docs/架构/后端架构.md](../docs/架构/后端架构.md)。
> 本文件只讲**怎么跑起来**。

---

## 快速开始

```bash
cd backend
pip install -r requirements.txt

python run.py                  # 按 config.yaml 启动（默认 8000）
python run.py --port 8877      # 开发统一用 8877
python run.py --reload         # 开发热重载
```

启动后（下表以 8877 为例）：

| 地址 | 说明 |
| --- | --- |
| `http://127.0.0.1:8877/` | 前端页面（`server.serve_static: true` 时由后端托管） |
| `http://127.0.0.1:8877/docs` | 交互式接口文档（Swagger） |
| `http://127.0.0.1:8877/api` | 运行时信息（版本 / 数据库 / 连接串） |

> 开发端口固定用 **8877**（8899 属于 pypanel 项目，勿占用）。

---

## 配置

优先级：**代码默认值 → `config.yaml` → 环境变量**（后者覆盖前者）

```yaml
database:
  driver: sqlite          # sqlite | postgresql
  echo: false             # 打印 SQL
  pool_size: 5            # 连接池（SQLite 走文件锁，会忽略这几项）
  max_overflow: 10
  pool_recycle: 1800
  sqlite:
    path: ../data/ledger.db
    wal: true
  postgresql:
    host: 127.0.0.1
    port: 5432
    user: postgres
    password: postgres
    database: ledger
    schema: public
server:
  host: 127.0.0.1
  port: 8000
  serve_static: true      # 是否顺带托管 frontend/
  cors_origins: ["*"]     # 前后端分离部署时放开跨域
```

常用环境变量：`LEDGER_DB_DRIVER`、`LEDGER_DB_URL`、`LEDGER_HOST`、`LEDGER_PORT`、
`LEDGER_DB_ECHO`、`LEDGER_CONFIG_PATH`。完整说明见 [app/core/README.md](app/core/README.md)。

切到 PostgreSQL 只需：

```bash
LEDGER_DB_DRIVER=postgresql python run.py
```

> ⚠️ 用环境变量指定驱动会让**设置页的「切换数据库」失效**（判为「环境变量接管中」）——
> 环境变量优先级高于配置文件，改文件不会生效，接口会直接拒绝而不是假装成功。
> 想用界面切换，就别设 `LEDGER_DB_DRIVER` / `LEDGER_DB_URL`，改 `config.yaml` 或用
> **设置 → 系统设置** 标签（它写的就是 `config.yaml` 的 `driver:` 那一行，注释全保留）。
>
> 设置页另有 **模块管理** 标签（原「数据库」+「数据管理」两页已合并进「系统设置」）：
> 模块开关是**热切换**，点了立刻生效、不必重启 —— 与「切换数据库」需重启正好相反，
> 两个标签的说明文字不要写混。

---

## 目录结构

```
backend/
├── run.py                 # 启动入口：解析参数 → 打印横幅 → 拉起 uvicorn
├── requirements.txt       # 依赖清单
├── alembic.ini            # Alembic 配置（script_location 指向 alembic/）
├── alembic_baseline.py    # 基线快照：老库盖章用（见 alembic/README.md）
├── alembic/               # 数据库版本控制：env.py · versions/ · README.md
├── app/                   # 应用包（见 app/README.md）
│   ├── main.py            # 组装根：中间件 / 错误处理 / 路由装配 / 静态托管
│   ├── core/              # ① 内核层：配置 + 依赖注入
│   ├── db/                # ② 数据层：方言 + 引擎 + ORM 模型（建表与迁移在 migrations.py）
│   ├── repositories/      # ③ 仓储层：统一数据访问
│   ├── domain/            # ④ 领域层：纯业务算法（无 IO）
│   ├── services/          # ⑤ 服务层：编排仓储与领域
│   ├── schemas/           # ⑥ 契约层：请求体校验
│   ├── routers/           # ⑦ 接口层：HTTP 路由
│   └── modules/           # ⑧ 功能模块层：场景专属，依赖单向指向核心六层
│       ├── personal/      #   个人记账（**常驻**）：对账 / 统计 / 分类树 / 负债
│       ├── enterprise/    #   企业记账（**常驻**）：企业科目表 + 借贷记账凭证
│       ├── investment/    #   投资（**可关停**）
│       ├── installment/   #   分期（**可关停**）：专属写操作（记一期 / 结清 / 切换）
│       ├── depreciation/  #   折旧（**可关停**）：专属写操作（计提一期 / 切换）
│       ├── recurring/     #   定期交易（**可关停**）：专属写操作 + 后台调度器
│       ├── income_share/  #   收入分摊（**可关停**）：一次性收款按期摊销确认收入
│       ├── reports/       #   报表中心（**可关停**）
│       ├── todo/          #   待办与提醒（**可关停**）：任务 / 规则 / 站内信 + 后台调度
│       ├── wardrobe/      #   电子衣柜（**可关停**）：衣物 / 类型目录 / 搭配 + 照片统一规格，**与账本脱钩**
│       ├── assets/        #   资产管理（**可关停**）：家当登记 + 可自定义分类目录，**与账本脱钩**
│       ├── ai_assistant/  #   AI 助手（**可关停**）：会话管理 + SSE 流式聊天 + 多框架接入
│       └── financial_statements/  # 财务报表（**系统级**：`MODULES` 里 `system: true`，不可禁用）
├── setup.cfg              # import-linter 依赖方向契约（两条：核心层不得 import modules；
│                          #   功能模块之间不得互相 import）
└── tests/
    ├── smoke_test.py      # 接口冒烟测试（1305 项断言；默认自起临时实例）
    ├── auth_guard_test.py # 鉴权守卫（pytest 风格，2 项）
    ├── check_doc_counts.py # 文档计数守卫（把写死的数字变成可执行断言）
    ├── audit_test.py / bark_test.py / scheduler_test.py    # 操作日志 / Bark 推送 / 后台调度 job
    ├── attachment_cache_test.py / multi_ledger_test.py     # 附件缓存 / 多账本骨架
    ├── plans_schedule_test.py                              # 排期算法（纯 domain，不碰库）
    └── enterprise_test.py / migration_0028_test.py / migration_0029_test.py
        # 企业账本（科目表 / 借贷凭证 / 结账）/ 迁移 0028（per-ledger 模块开关）/
        # 迁移 0029（transactions.transfer_type）—— 三份都可直接 `python <文件>` 跑
```

> 📌 `alembic/` 与 `alembic.ini` **必须跟着代码一起发布** ——
> 少了它们，新部署根本起不来（启动第一步就是 `upgrade_to_head()`）。
> 迁移怎么写见 [`alembic/README.md`](alembic/README.md)。

每个目录都有独立 README，说明该层职责与改动指引。功能模块层虽然不在核心分层序列里，
同样是「加东西改哪里」的入口 —— 13 个模块目录**各自一份**：
`app/modules/{personal,enterprise,investment,installment,depreciation,recurring,income_share,reports,todo,wardrobe,assets,ai_assistant,financial_statements}/README.md`。

> 📁 **配置不在 `backend/`**：运行配置在**仓库根的 `config/`**
> （`config.yaml` = 本机真实值且不入库，`config.example.yaml` = 模板）。
> 这样 `backend/` 只剩代码与测试，根目录一眼能分出后端 / 前端 / 数据 / 配置 / 文档。
> 后端照常在 `backend/` 下跑（`python run.py`），配置文件位置由
> `app/core/config.py::resolve_config_path()` 定位，也可用 `LEDGER_CONFIG_PATH` 覆盖。

---

## 测试

`tests/smoke_test.py` 末尾会调用 `/api/state/clear`、`/api/db/purge` 与
`/api/state/reset-demo`（**不可逆**）。所以它**默认自起一个临时实例**（临时库 + 随机端口），
跑完自动删掉，**碰不到 `data/ledger.db`**，不需要任何手工准备：

```bash
cd backend
python tests/smoke_test.py                # 预期：通过 1305 项 / 失败 0 项
python tests/smoke_test.py --keep         # 想留着临时目录排查时加它
python tests/smoke_test.py --base http://127.0.0.1:8877   # 附加到一个已在跑的服务
```

> 🚨 **别再用「`cp config.yaml` 到临时目录、再起服务」那套流程 —— 它会毁数据。**
> 坑是静默的：`LEDGER_CONFIG_PATH` **只换配置文件的位置**，而 `sqlite.path` 是**相对
> `BACKEND_DIR` 解析**的 ⇒ `build_db_url()` 拼出来的永远是仓库根的 `data/ledger.db`。
> 不手工改那一行，你以为在测临时库，实际连的是真实账本，而脚本末尾会真的清库。
> 现在脚本自己会改写临时配置里的 `sqlite.path` 与 `port` 并**回读校验**。

> ⚠️ 附加模式（`--base`）下脚本会先读 `/api/db/info` **验库**：判据是「库文件不在仓库
> `backend/data/` 下」。不是就**直接退出、一个断言都不跑**。
> 早先那条「判据是 `"tmp" in configPath`、所以目录名要带小写 `tmp`」的说法已废弃 ——
> 系统临时目录是 `...\Temp\...`，`temp` 里并没有 `tmp`，真临时库也会被误拒。

> **总数随「起服务的方式」变**：默认自起 = **1305**（2026-10-20 实测）；附加到一个用
> `LEDGER_DB_URL` 起的服务时会少 §16「切换驱动真写盘」整段与 §17 的两条
> （`envLock` 接管时配置文件改不动，必须跳过），**本轮未复核附加模式**，
> 因而不给出它的总数。两种都全绿，
> 数字不同是**跑法**不同，不是回归。

详情见 [tests/README.md](tests/README.md)。

---

## 数据安全

`data/*.db*` **永不入库**（`.gitignore` 已排除）。里面是真实账目；表结构由 **Alembic**
版本控制管理（删库后重启会自动重建到最新版本），基础目录数据由
`app/services/seed.py` 播种，删掉也能重建。
