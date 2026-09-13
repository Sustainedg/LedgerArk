# 文档中心

个人记账工作台的文档索引。**架构总览看 `docs/`，功能层细节看该层目录下的 `README.md`。**

---

## 后端

| 文档 | 内容 |
| --- | --- |
| [backend-architecture.md](backend-architecture.md) | **后端架构总览**：分层模型、依赖方向、一次请求的调用链、五条强约束、多数据库机制、新功能落地指引 |
| [../backend/README.md](../backend/README.md) | 后端运行手册：启动、配置、测试、数据安全 |

### 功能层文档（每层一个 README）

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
| 测试 `tests/` | [backend/tests/README.md](../backend/tests/README.md) |

### 接口文档

启动后端后访问 Swagger：`http://127.0.0.1:8877/docs`

---

## 工程结构

```
个人记账工作台/
├── backend/     后端（FastAPI + SQLAlchemy，见上表）
├── frontend/    前端（纯静态渲染层，无业务计算）
├── legacy/      改造前的静态版 index.html / app.js，仅作对照，不参与运行
├── data/        SQLite 数据库文件（永不入库）
└── docs/        本目录
```
