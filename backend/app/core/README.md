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
| `config.py` | `Settings`、`settings`、`BACKEND_DIR`、`PROJECT_DIR` | 三层合并式配置加载 + 连接串构造 + 路径推导 |
| `deps.py` | `get_session`、`get_repos`、`patch_payload` | FastAPI `Depends` 依赖工厂 |
| `__init__.py` | — | 层说明 |

### config.py

`Settings` 是 dataclass，只在导入期实例化一次（模块级单例 `settings`）。
关键属性：

| 成员 | 说明 |
| --- | --- |
| `raw` | 合并后的完整配置字典 |
| `db` / `driver` / `echo_sql` | 数据库段配置 |
| `build_db_url()` | 产出 SQLAlchemy 连接串（PostgreSQL 会做 URL 转义） |
| `sqlite_wal` / `sqlite_path` | SQLite 专属参数 |
| `server` / `cors_origins` / `serve_static` / `frontend_dir` | 服务段配置 |

### deps.py

| 依赖 | 作用域 | 行为 |
| --- | --- | --- |
| `get_session` | 每请求 | 生成器依赖，出栈时 `commit()`，异常时 `rollback()`，最终 `close()` |
| `get_repos` | 每请求 | 基于会话构造 `Repositories` 聚合门面 |
| `patch_payload` | — | 工具函数：`model_dump(exclude_unset=True)`，实现 PATCH「只改显式提交的字段」语义 |

```python
# 路由里的标准写法
def update_account(account_id: str,
                   payload: AccountPatch,
                   repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_account(repos, account_id, patch_payload(payload))
```

---

## 配置优先级

```
代码默认值（_DEFAULTS）
    ↓ 被覆盖
backend/config.yaml
    ↓ 被覆盖
环境变量
```

| 环境变量 | 覆盖项 |
| --- | --- |
| `LEDGER_DB_DRIVER` | `database.driver` |
| `LEDGER_DB_URL` | 整体连接串（优先级最高，直接跳过拼接） |
| `LEDGER_DB_ECHO` | `database.echo` |
| `LEDGER_HOST` / `LEDGER_PORT` | `server.host` / `server.port` |

---

## 依赖关系

- **依赖**：无内部依赖（仅标准库 + `pyyaml` + `fastapi` + `sqlalchemy`）
- **被依赖**：`db`（取配置）、`routers`（取依赖）、`main.py`（取 `settings`）、`run.py`（取 `settings`）

---

## 约束与注意事项

1. **目录层级敏感**
   `config.py` 顶部的 `CORE_DIR / APP_DIR / BACKEND_DIR / PROJECT_DIR` 是从
   `__file__` 逐级回溯得到的。`config.yaml` 与 `frontend/` 都靠它定位，
   **一旦移动 `core/` 的位置必须同步改这 4 行**，否则会静默找错文件（不报错，只是找不到配置/前端）。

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
