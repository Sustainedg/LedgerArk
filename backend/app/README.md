# 应用包 · app

后端全部代码的根包。这里只放**组装根** `main.py`，其余按功能层分成 8 个目录。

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
├── routers/           # ⑦ 接口层：HTTP 路由
└── modules/           # ⑧ 功能模块层（场景专属，依赖单向指向核心层）
    ├── personal/      # 个人记账模块（对账、统计、分类树）
    │   ├── README.md  # 本层职责边界 / 文件清单 / 常见改动
    │   ├── domain/    # 个人专属纯函数（analytics、reconciliation、catalog）
    │   └── services/  # 个人专属服务（ledger、state、seed）
    ├── investment/    # 投资模块（**可关停**：`config.yaml` 的 `modules.investment`）
    │   ├── README.md  # 范围判定 / 恒等式 / 四道闸关停演练
    │   ├── domain/    # scope（范围派生）、returns（资金流分类 + 收益率）
    │   └── services/  # state（投资读模型汇总）
    ├── installment/   # 分期付款模块（**可关停**：`modules.installment`）
    │   ├── README.md  # 职责边界 / 「共用那批函数为什么住在核心层」
    │   └── services/  # plans（记一期 / 提前结清 / 切换状态）
    ├── depreciation/  # 折旧摊销模块（**可关停**：`modules.depreciation`）
    │   ├── README.md  # 职责边界 / 与分期的 kind 对照表
    │   └── services/  # plans（计提一期 / 切换状态）
    ├── recurring/     # 定期交易模块（**可关停**：`modules.recurring`）
    │   ├── README.md  # 职责边界 / 排期引擎 / 调度器
    │   └── services/  # plans（CRUD / 暂停 / 恢复 / 跳过）、scheduler（后台调度）
    ├── income_share/  # 收入分摊模块（**可关停**：`modules.income_share`）
    │   ├── README.md  # 一次性收款按期摊销 / 三个科目的性质校验
    │   ├── domain/    # amortization（按期摊销的纯推算）
    │   └── services/  # plans（记一期 / 提前终止）、scheduler、shared、state
    ├── todo/          # 待办与提醒模块（**可关停**：`modules.todo`）
    │   ├── README.md  # 三类规则 / dedup_key 去重 / 状态机 / 三个定时 job
    │   ├── domain/    # task（状态机纯函数）、rules（三类条件的评估纯函数）
    │   └── services/  # tasks（任务 CRUD）、rules（规则 CRUD + 扫描落库）、
    │                  # notify（站内信）、scheduler（三个后台 job）
    ├── ai_panel/      # 分析报表（**可关停**：`modules.ai_panel`）
    │   ├── README.md  # Widget 协议 / 一次对话的链路 / 注入式取数 / 已知缺口
    │   ├── domain/    # prompts（提示词模板）、widget_schema（协议 + JSON 容错）
    │   └── services/  # intent（意图解析，靠注入取数）、llm（openai / local 两种 provider）
    ├── wardrobe/      # 电子衣柜模块（**可关停**：`modules.wardrobe`，与账本脱钩）
    │   ├── README.md  # 相册模型 / 五槽位 / 类型目录 / 照片统一规格
    │   ├── domain/    # catalog（槽位 / 状态 / 季节枚举）
    │   └── services/  # items / types / outfits / photos / settings / images
    └── assets/        # 资产管理模块（**可关停**：`modules.assets`，与账本脱钩）
        ├── README.md  # 家当登记 / 自定义分类 / 附件分组 / 流水关联与规则
        ├── domain/    # catalog（状态与枚举字典）
        └── services/  # items / categories / albums / links / rules
```

> **对账 / 统计的路由在核心 `app/routers/`**（`reconciliations.py` / `settings_stats.py`）。
> **九个**可关停功能模块的路由文件分别是
> `routers/{investment,installment,depreciation,recurring,income_share,ai_panel,todo,wardrobe,assets}.py`，
> 但它们都是**模块路由**、经 `module_runtime` 注册（见下方装配片段），**不在核心路由元组里**。
> `modules/installment/` 与 `modules/depreciation/` 2026-09-30 已拆完：**专属**写操作
> 各自住自己的 `services/plans.py`，两家**共用**的计划 CRUD（`prepare_plan` /
> `create_installment` / `installment_with_summary` / `build_installment_detail`）
> 下沉到核心 `services/plans.py` —— 顺序必须是「先下沉共用、再各搬专属」，否则
> 必有一家要 import 另一家（详见
> [模块化架构.md](../../docs/架构/模块化架构.md) §7.4 / §7.5）。
>
> 这一层的详细说明见 [modules/personal/README.md](modules/personal/README.md)、
> [modules/investment/README.md](modules/investment/README.md)、
> [modules/installment/README.md](modules/installment/README.md)、
> [modules/depreciation/README.md](modules/depreciation/README.md)、
> [modules/recurring/README.md](modules/recurring/README.md)、
> [modules/income_share/README.md](modules/income_share/README.md)、
> [modules/todo/README.md](modules/todo/README.md)、
> [modules/ai_panel/README.md](modules/ai_panel/README.md)、
> [modules/wardrobe/README.md](modules/wardrobe/README.md) 与
> [modules/assets/README.md](modules/assets/README.md)。
>
> ⚠️ 功能模块之间**两两不许互相 import**（`setup.cfg` 的 `modules-no-cross` 契约，
> 见 [模块化架构.md](../../docs/架构/模块化架构.md) §6.2）。
> 它们是**兄弟**：个人模块换了、甚至关掉了，投资模块与分析报表照常工作，反之亦然。
> 分析报表「要读个人模块的统计数据」这个需求就是**靠注入解决**的，不是靠加一条 import 边。

分层模型与依赖方向见 [../../docs/架构/后端架构.md](../../docs/架构/后端架构.md)。

---

## main.py · 组装根

它是**唯一**知道"有哪些层"的文件，其余层彼此不感知对方的装配方式。只做四件事：

| 段落 | 内容 |
| --- | --- |
| 生命周期 | `lifespan()`：启动时 `upgrade_to_head(db)`（Alembic 自动迁移到最新，老库自动 stamp 基线）+ `_bootstrap(session)` + `collapse_duplicate_settings()`，关闭时释放连接池。迁移**必须最先跑** —— 全新库此时连 `users` 表都还没有。⚠️ **`_bootstrap` 启动期只播全局数据**（`seed_instrument_kinds` + 把老库的 `users.is_active` 回填为 `True`）—— **per-user 数据不在启动期播种**。真正的「先核心层 `seed_reference_data`、再个人模块 `seed_personal_reference_data`」那个编排点在**注册路径**：`services/seed.py::seed_user_data(session, user_id)`（放在那里是为了避开 `routers.auth → main` 的循环导入）。逐字代码见 `docs/核心/多用户.md` §七 |
| 中间件 | **`SessionCommitMiddleware`（内层）+ CORS（外层）**。前者把请求级会话的提交从「响应发出之后」提前到「响应体发出之前」，否则「返回 201」与「真正落库」之间有窗口，下一个请求会读不到刚写的数据（详见 `core/README.md`） |
| 错误处理 | `RepositoryError` → JSON（用异常自带的 `status_code`，仓储/服务层的 400/404 直接透出） |
| 路由装配 | 逐个 `include_router`，最后挂载 `frontend/` 静态资源 |

### 新增路由模块时必须改这里

`main.py` 显式列出所有要挂载的 router，新增文件不会自动生效：

```python
for router_module in (meta, state, accounts, transactions,
                      reconciliations, fx_rates, journal, database, modules,
                      positions, auth, users, attachments, ledgers, audit):
    app.include_router(router_module.router)

# 功能模块（**可关停**）：经 module_runtime 注册，开关在 config.yaml 的 modules 段
# ⚠️ 九个可关停模块都要在这里登记 —— 漏一个，那个模块的开关就点了没反应
#    （`core/config.py::MODULES` 有它、前端有菜单，但路由从没被 bind 进去）。
module_runtime.bind(app, {
    "investment": investment.router,
    "installment": installment.router,
    "depreciation": depreciation.router,
    "recurring": recurring.router,
    "income_share": income_share.router,
    "ai_panel": ai_panel.router,
    "todo": todo.router,
    "wardrobe": wardrobe.router,
    "assets": assets.router,
})
for _module_id in module_ids():
    if modules_enabled(_module_id):
        module_runtime.enable(_module_id)

# taxonomy.py 导出 5 个独立 router，没有 router 变量，需逐个挂
for sub_router in (taxonomy.groups, taxonomy.tags, taxonomy.parties,
                   taxonomy.currencies, taxonomy.instrument_kinds):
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
