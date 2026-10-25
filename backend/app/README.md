# 应用包 · app

后端全部代码的根包。这里只放**组装根** `main.py` 与 **MCP 服务端** `mcp.py` 两个文件，
其余按功能层分成 8 个目录。

---

## 目录布局

```
app/
├── main.py            # 组装根（启动序列 / 中间件 / 路由装配）
├── mcp.py             # MCP 服务端（`/api/mcp` · Streamable HTTP；见 docs/核心/MCP 接入.md）
├── core/              # ① 内核层：配置 + 依赖注入
├── db/                # ② 数据层：方言 + 引擎 + ORM 模型
├── repositories/      # ③ 仓储层：统一数据访问
├── domain/            # ④ 领域层：纯业务算法（无 IO）
├── services/          # ⑤ 服务层：编排仓储与领域
├── schemas/           # ⑥ 契约层：请求体校验
├── routers/           # ⑦ 接口层：HTTP 路由
└── modules/           # ⑧ 功能模块层（场景专属，依赖单向指向核心层）
    ├── personal/      # 个人记账模块（对账、统计、分类树、负债）
    │   ├── README.md  # 本层职责边界 / 文件清单 / 常见改动
    │   ├── domain/    # 个人专属纯函数（analytics、reconciliation、catalog、liabilities）
    │   └── services/  # 个人专属服务（ledger、state、seed）
    ├── enterprise/    # 企业记账模块（**常驻**：企业账本专属的科目表与借贷凭证）
    │   ├── README.md  # 职责边界 / 三套会计准则 / 凭证的校验层次
    │   ├── domain/    # 企业科目表骨架（catalog）
    │   └── services/  # seed（按会计准则播种科目表）、vouchers（借贷记账凭证）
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
    ├── reports/      # 报表中心（**可关停**：`modules.reports`）
    │   ├── README.md  # Widget 协议 / 一次对话的链路 / 注入式取数 / 已知缺口
    │   ├── domain/    # widget_schema（协议 + JSON 容错）
    │   └── services/  # intent（意图解析，靠注入取数）
    ├── wardrobe/      # 电子衣柜模块（**可关停**：`modules.wardrobe`，与账本脱钩）
    │   ├── README.md  # 相册模型 / 五槽位 / 类型目录 / 照片统一规格
    │   ├── domain/    # catalog（槽位 / 状态 / 季节枚举）
    │   └── services/  # items / types / outfits / photos / settings / images
    ├── assets/        # 资产管理模块（**可关停**：`modules.assets`，与账本脱钩）
    │   ├── README.md  # 家当登记 / 自定义分类 / 附件分组 / 流水关联与规则
    │   ├── domain/    # catalog（状态与枚举字典）
    │   └── services/  # items / categories / albums / links / rules
    ├── ai_assistant/  # AI 助手模块（**可关停**：`modules.ai_assistant`）
    │   ├── README.md  # 会话管理 / SSE 流式聊天 / 多框架接入 / 模块设置弹窗
    │   ├── domain/    # 会话与消息的领域模型
    │   └── services/  # chat（SSE 流式）、sessions、frameworks（框架注册表）
    └── financial_statements/  # 财务报表模块（**系统级**：`MODULES` 里 `system: true`，不可禁用）
        ├── README.md  # 只读不写 / 与试算平衡表的唯一差别 / 企业账本限定
        ├── domain/    # statements（余额 → 报表行的纯函数）
        └── services/  # reports（资产负债表 / 利润表编排）
```

> **对账 / 统计的路由在核心 `app/routers/`**（`reconciliations.py` / `settings_stats.py`）。
> 经 `module_runtime` 注册的模块路由文件共 **11 个**：
> `routers/{investment,installment,depreciation,recurring,income_share,reports,todo,wardrobe,assets,ai_assistant,financial_statements}.py`
> —— 其中 `financial_statements` 是 `MODULES` 里 `system: true` 的**系统级**模块（不可禁用），
> 另外 10 个才是可关停模块。它们都是**模块路由**、经 `module_runtime` 注册（见下方装配片段），
> **不在核心路由元组里**。
> `modules/installment/` 与 `modules/depreciation/` 2026-09-30 已拆完：**专属**写操作
> 各自住自己的 `services/plans.py`，两家**共用**的计划 CRUD（`prepare_plan` /
> `create_installment` / `installment_with_summary` / `build_installment_detail`）
> 下沉到核心 `services/plans.py` —— 顺序必须是「先下沉共用、再各搬专属」，否则
> 必有一家要 import 另一家（详见
> [模块化架构.md](../../docs/架构/模块化架构.md) §7.4 / §7.5）。
>
> 这一层的详细说明见 [modules/personal/README.md](modules/personal/README.md)、
> [modules/enterprise/README.md](modules/enterprise/README.md)、
> [modules/investment/README.md](modules/investment/README.md)、
> [modules/installment/README.md](modules/installment/README.md)、
> [modules/depreciation/README.md](modules/depreciation/README.md)、
> [modules/recurring/README.md](modules/recurring/README.md)、
> [modules/income_share/README.md](modules/income_share/README.md)、
> [modules/todo/README.md](modules/todo/README.md)、
> [modules/reports/README.md](modules/reports/README.md)、
> [modules/wardrobe/README.md](modules/wardrobe/README.md)、
> [modules/assets/README.md](modules/assets/README.md)、
> [modules/ai_assistant/README.md](modules/ai_assistant/README.md) 与
> [modules/financial_statements/README.md](modules/financial_statements/README.md)。
>
> ⚠️ 功能模块之间**两两不许互相 import**（`setup.cfg` 的 `modules-no-cross` 契约，
> 见 [模块化架构.md](../../docs/架构/模块化架构.md) §6.2）。
> 它们是**兄弟**：个人模块换了、甚至关掉了，投资模块与报表中心照常工作，反之亦然。
> 报表中心「要读个人模块的统计数据」这个需求就是**靠注入解决**的，不是靠加一条 import 边。

分层模型与依赖方向见 [../../docs/架构/后端架构.md](../../docs/架构/后端架构.md)。

---

## main.py · 组装根

它是**唯一**负责把各层装配起来的文件，其余层彼此不感知对方的装配方式。只做四件事：

| 段落 | 内容 |
| --- | --- |
| 生命周期 | `lifespan()`：启动时 `upgrade_to_head(db)`（Alembic 自动迁移到最新，老库自动 stamp 基线）+ `_bootstrap(session)` + `collapse_duplicate_settings()`，关闭时释放连接池。迁移**必须最先跑** —— 全新库此时连 `users` 表都还没有。⚠️ **`_bootstrap` 启动期只播全局数据、并把老库收编进多账本体系**：`seed_instrument_kinds` + 把老库的 `users.is_active` 回填为 `True`，再依次跑 `migrate_to_ledgers`（给 `default_ledger_id IS NULL` 的老用户建个人账本 / 回填 `ledger_id`）、`ensure_ledger_skeletons`（补齐缺骨架账本的根科目与分类树）、`repair_cross_ledger_parents`（把父指针指到别的账本的科目收回本账本，**顺序是硬约束**）、`ensure_enterprise_demo_for_existing_users`（为存量用户补建企业演示账本）—— **per-user 目录数据不在启动期播种**。真正的「先核心层 `seed_reference_data`、再个人模块 `seed_personal_reference_data`」那个编排点在**注册路径**：`services/seed.py::seed_user_data(session, user_id)`（放在那里是为了避开 `routers.auth → main` 的循环导入）。逐字代码见 `docs/核心/多用户.md` §七 |
| 中间件 | **五层（外→内）：`StaticCache → GZip → CORS → Audit → SessionCommit`**（`add_middleware` 是「后加的更靠外」，注册顺序为 SessionCommit → Audit → CORS → GZip → StaticCache）。`StaticCacheControlMiddleware` 给 `/vendor/` 长缓存、`/js/`、`/css/` 发 `must-revalidate`；`GZipMiddleware` 压缩纯文本；`CORSMiddleware` 管跨域；`AuditMiddleware`（操作日志）**必须夹在 SessionCommit 之外、CORS/GZip 之内**，这样它的 send_wrapper 才跑在业务会话提交/回滚之后（拿得到最终 status，回滚掉的写请求不会被记成已改数据）；`SessionCommitMiddleware`（最内层）把请求级会话的提交从「响应发出之后」提前到「响应体发出之前」，否则「返回 201」与「真正落库」之间有窗口，下一个请求会读不到刚写的数据。详见 `core/README.md` 与 `services/README.md` |
| 错误处理 | `RepositoryError` → JSON（用异常自带的 `status_code`，仓储/服务层的 400/404 直接透出） |
| 路由装配 | 逐个 `include_router`，再 `mcp.mount(app)` 挂 `/api/mcp`（裸 Starlette `Route`，**不进 OpenAPI**），**最后**挂载 `frontend/` 静态资源 —— 顺序是硬约束，静态托管会把后注册的路径整段吞掉 |

### 新增路由模块时必须改这里

`main.py` 显式列出所有要挂载的 router，新增文件不会自动生效：

```python
for router_module in (meta, state, accounts, transactions, vouchers,
                      reconciliations, fx_rates, journal, database, modules,
                      positions, auth, users, attachments, ledgers, audit):
    app.include_router(router_module.router)

# 功能模块：经 module_runtime 注册，开关在 config.yaml 的 modules 段
# ⚠️ 经 module_runtime 注册的 **11 个**模块都要在这里登记 —— 漏一个，那个模块的开关
#    就点了没反应（`core/config.py::MODULES` 有它、前端有菜单，但路由从没被 bind 进去）。
#    `financial_statements` 是 `system: true` 的**系统级**模块（不可禁用），同样登记。
_MODULE_ROUTERS = {
    "investment": investment.router,
    "installment": installment.router,
    "depreciation": depreciation.router,
    "recurring": recurring.router,
    "income_share": income_share.router,
    "reports": reports.router,
    "todo": todo.router,
    "wardrobe": wardrobe.router,
    "assets": assets.router,
    "ai_assistant": ai_assistant.router,
    "financial_statements": financial_statements.router,
}
module_runtime.bind(
    app,
    _MODULE_ROUTERS,
    # per-ledger 启用守卫：路由仍按全局配置挂载，守卫在请求期按当前账本的 override 拦 404
    guards={mid: _module_enabled_guard(mid) for mid in _MODULE_ROUTERS},
)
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
