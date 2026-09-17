# LedgerArk · 后端

FastAPI + SQLAlchemy 2.0 的记账后端。同一套代码支持 **SQLite** 与 **PostgreSQL**，切换只改配置。

> 想看"为什么这么分层、一次请求怎么走"，请读 [../docs/说明文档/后端架构.md](../docs/说明文档/后端架构.md)。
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
> **设置 → 存储与数据** 标签（它写的就是 `config.yaml` 的 `driver:` 那一行，注释全保留）。
>
> 设置页另有 **模块管理** 标签（原「数据库」+「数据管理」两页已合并进「存储与数据」）：
> 模块开关是**热切换**，点了立刻生效、不必重启 —— 与「切换数据库」需重启正好相反，
> 两个标签的说明文字不要写混。

---

## 目录结构

```
backend/
├── run.py                 # 启动入口：解析参数 → 打印横幅 → 拉起 uvicorn
├── config.yaml            # 运行配置
├── requirements.txt       # 依赖清单
├── app/                   # 应用包（见 app/README.md）
│   ├── main.py            # 组装根：中间件 / 错误处理 / 路由装配 / 静态托管
│   ├── core/              # ① 内核层：配置 + 依赖注入
│   ├── db/                # ② 数据层：方言 + 引擎 + ORM 模型
│   ├── repositories/      # ③ 仓储层：统一数据访问
│   ├── domain/            # ④ 领域层：纯业务算法（无 IO）
│   ├── services/          # ⑤ 服务层：编排仓储与领域
│   ├── schemas/           # ⑥ 契约层：请求体校验
│   ├── routers/           # ⑦ 接口层：HTTP 路由
│   └── modules/personal/  # ⑧ 功能模块层：个人记账场景专属（分期 / 对账 / 统计）
├── setup.cfg              # import-linter 依赖方向契约（核心层不得 import modules）
└── tests/
    └── smoke_test.py      # 接口冒烟测试（853 项断言）
```

每个目录都有独立 README，说明该层职责与改动指引（含 `app/modules/personal/README.md` ——
功能模块层虽然不在核心分层序列里，同样是「加东西改哪里」的入口）。

---

## 测试

`tests/smoke_test.py` 会调用 `/api/state/clear` 与 `/api/state/reset-demo`，**会清空数据库**。
不要直接对着真实账本跑，请用独立的临时库：

```bash
# 终端 1：用临时库 + 临时配置启动（目录名要带小写 tmp，理由见下）
cd backend
mkdir -p /tmp/ledger_smoke && cp config.yaml /tmp/ledger_smoke/config.yaml
LEDGER_CONFIG_PATH=/tmp/ledger_smoke/config.yaml python run.py --port 8878

# 终端 2：跑测试
python tests/smoke_test.py http://127.0.0.1:8878
```

> ⚠️ **Windows 下 `////tmp/...` 会直接报 `sqlite3.OperationalError: unable to open database file`**
> —— `/tmp` 在这个平台上不存在。换成本机临时目录即可（注意是**三个**斜杠 + 绝对路径）：
>
> ```powershell
> $env:LEDGER_DB_URL="sqlite+pysqlite:///C:/Users/<you>/AppData/Local/Temp/ledger_smoke.db"
> python run.py --port 8878
> ```
>
> 本文其它命令同理：凡是出现 `/tmp/...` 的地方，Windows 都换成 `C:/Users/<you>/AppData/Local/Temp/...`。

> ⚠️ 上面用**临时配置文件**起，是为了让 §16「切换数据库驱动」与 §17「模块管理」里
> 那些「**真的改写配置文件**」的断言跑起来。测试只在 `configPath` 含 **小写 `tmp`** 时
> 才会真的改写这个文件，**真实 `config.yaml` 不会被动到** —— 所以临时目录名里要带 `tmp`
> （Windows 的 `AppData\Local\Temp\` 是**大写 T**，不匹配，得另起一层）。
>
> 若改用 `LEDGER_DB_URL=...` 起（属于「环境变量接管」），那两段会被自动跳过，
> 总数从 **853** 掉到 **837** —— 两种都全绿，别把数字不同当成失败。

预期输出：`通过 853 项 / 失败 0 项`。

详情见 [tests/README.md](tests/README.md)。

---

## 数据安全

`data/*.db*` **永不入库**（`.gitignore` 已排除）。里面是真实账目，且首次启动会由
`app/services/seed.py` 自动建表并补齐基础目录数据，删掉也能重建。
