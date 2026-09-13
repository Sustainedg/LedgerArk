# 个人记账工作台 · 后端

FastAPI + SQLAlchemy 2.0 的记账后端。同一套代码支持 **SQLite** 与 **PostgreSQL**，切换只改配置。

> 想看"为什么这么分层、一次请求怎么走"，请读 [../docs/backend-architecture.md](../docs/backend-architecture.md)。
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

常用环境变量：`LEDGER_DB_DRIVER`、`LEDGER_DB_URL`、`LEDGER_HOST`、`LEDGER_PORT`、`LEDGER_DB_ECHO`。
完整说明见 [app/core/README.md](app/core/README.md)。

切到 PostgreSQL 只需：

```bash
LEDGER_DB_DRIVER=postgresql python run.py
```

---

## 目录结构

```
backend/
├── run.py                 # 启动入口：解析参数 → 打印横幅 → 拉起 uvicorn
├── config.yaml            # 运行配置
├── requirements.txt       # 依赖清单
├── app/                   # 应用包（见 app/README.md）
│   ├── main.py            # 组装根：中间件 / 错误处理 / 路由装配 / 静态托管
│   ├── core/              # 内核层：配置 + 依赖注入
│   ├── db/                # 数据层：方言 + 引擎 + ORM 模型
│   ├── repositories/      # 仓储层：统一数据访问
│   ├── domain/            # 领域层：纯业务算法（无 IO）
│   ├── services/          # 服务层：编排仓储与领域
│   ├── schemas/           # 契约层：请求体校验
│   └── routers/           # 接口层：HTTP 路由
└── tests/
    └── smoke_test.py      # 接口冒烟测试（176 项断言）
```

每个目录都有独立 README，说明该层职责与改动指引。

---

## 测试

`tests/smoke_test.py` 会调用 `/api/state/clear` 与 `/api/state/reset-demo`，**会清空数据库**。
不要直接对着真实账本跑，请用独立的临时库：

```bash
# 终端 1：用临时库启动
cd backend
LEDGER_DB_URL="sqlite+pysqlite:////tmp/ledger_smoke.db" python run.py --port 8878

# 终端 2：跑测试
python tests/smoke_test.py http://127.0.0.1:8878
```

预期输出：`通过 176 项 / 失败 0 项`。

详情见 [tests/README.md](tests/README.md)。

---

## 数据安全

`data/*.db*` **永不入库**（`.gitignore` 已排除）。里面是真实账目，且首次启动会由
`app/services/seed.py` 自动建表并补齐基础目录数据，删掉也能重建。
