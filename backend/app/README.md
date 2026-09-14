# 应用包 · app

后端全部代码的根包。这里只放**组装根** `main.py`，其余按功能层分成 7 个目录。

---

## 目录布局

```
app/
├── main.py            # 组装根（唯一不归属任何层的文件）
├── core/              # ① 内核层：配置 + 依赖注入
├── db/                # ② 数据层：方言 + 引擎 + ORM 模型
├── repositories/      # ③ 仓储层：统一数据访问
├── domain/            # ④ 领域层：纯业务算法（无 IO）
├── services/          # ⑤ 服务层：编排仓储与领域
├── schemas/           # ⑥ 契约层：请求体校验
└── routers/           # ⑦ 接口层：HTTP 路由
```

分层模型与依赖方向见 [../../docs/backend-architecture.md](../../docs/backend-architecture.md)。

---

## main.py · 组装根

它是**唯一**知道"有哪些层"的文件，其余层彼此不感知对方的装配方式。只做四件事：

| 段落 | 内容 |
| --- | --- |
| 生命周期 | `lifespan()`：启动时 `db.create_all()` + `db.sync_schema()`（对老库补新列）+ `ensure_bootstrapped()`，关闭时释放连接池 |
| 中间件 | CORS（`settings.cors_origins`） |
| 错误处理 | `RepositoryError` → JSON（用异常自带的 `status_code`，仓储/服务层的 400/404 直接透出） |
| 路由装配 | 逐个 `include_router`，最后挂载 `frontend/` 静态资源 |

### 新增路由模块时必须改这里

`main.py` 显式列出所有要挂载的 router，新增文件不会自动生效：

```python
for module in (meta, state, accounts, transactions,
               installments, reconciliations, fx_rates, journal,
               database):
    app.include_router(module.router)

# taxonomy.py 导出 4 个独立 router，没有 router 变量，需逐个挂
for sub_router in (taxonomy.groups, taxonomy.tags,
                   taxonomy.parties, taxonomy.currencies):
    app.include_router(sub_router)

# settings_stats.py 同理，导出 3 个（结账独立挂一个 router）
app.include_router(settings_stats.settings_router)
app.include_router(settings_stats.analytics_router)
app.include_router(settings_stats.closing_router)
```

### 静态资源挂载顺序

`StaticFiles(html=True)` 挂在 `/`，**必须放在所有 `/api` 路由之后**，否则会抢占接口路径。

---

## 两条容易踩的坑

1. **`app.routes` 不可靠**：新版 FastAPI 把嵌套路由包成 `_IncludedRouter`，
   查接口清单要用 `app.openapi()["paths"]`。
2. **`app/db/engine.py` 在导入期就建 Engine**（模块级单例 `db = Database()`），
   所以任何 import `app.main` 的动作都会立刻解析数据库连接串并连库。
