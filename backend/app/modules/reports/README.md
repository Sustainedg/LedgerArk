# 报表中心 · modules/reports

> 2026-10-20 由「分析报表」（`ai_panel`）更名而来，并整体**去 AI 化**：
> 自然语言对话生成组件的链路（LLM 提示词 / `/chat` 端点 / 凭据配置 / 全局悬浮
> 头像 / AI 组件池）已全部移除。现在的形态是**纯粹的 BI 报表**——
> 用户在「添加组件」弹窗里**手动**选模板、配数据源 / 指标，前端按有限枚举渲染，
> GridStack 拖拽缩放排版。

它是 `modules/personal` / `modules/investment` 的**兄弟**，不是谁的子包 —— 功能模块之间
**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，见
[模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。这一条对本模块**尤其关键**，
理由见下面「为什么取数要靠注入」。

---

## 职责边界

**做**
- 定义 Widget 协议（`domain/widget_schema.py`：7 种组件的有限枚举 + 校验）
- 声明「这个组件需要什么数据」（`services/intent.py`）

**不做**
- ❌ **不查库、不 import 其他功能模块** —— 取数由**注入**进来的 `DataResolver` 完成
  （实现放在 `routers/reports.py`，router 层可以自由 import 任何模块）
- ❌ **不自带 `routers/`** —— 接口写在核心 `app/routers/reports.py`，由 `main.py` 挂载
  （与 investment / installment / depreciation 同一条约定）
- ❌ **不再有任何 AI 能力** —— LLM 提示词、对话端点、凭据列已随更名删除
  （历史链路的记录见 `docs/模块/报表中心模块.md`）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `domain/widget_schema.py` | **`WIDGET_TYPES`**（7 种组件的协议表：`required` / `optional` / `metrics` / `data_sources`）、**`validate_widget(widget)`**（返回错误列表，空 = 合法） | 组件描述与前端之间的**合同**。（LLM 时代的 `strip_json_fences` / `parse_llm_json` 容错解析已删除 —— 唯一调用方是已下线的 /chat） |
| `services/intent.py` | **`DataResolver`**（`Protocol`：`resolve_metric` / `resolve_data_source`）、**`resolve_widget_data(resolver, widget)`** | 按 `widgetType` 分派：`kpi_card` ⇒ 填 `metric` 的值；五种图表 / 表格 ⇒ 填 `data_source` 的数据；`text_summary` 自带 `content`，不用取数 |

### Widget 协议（7 种，全部有限枚举）

| `widgetType` | 必填 | 可选 | 可选 `metric` / `data_source` |
| --- | --- | --- | --- |
| `kpi_card` | `title` `metric` | `subtitle` `trend` `color` | 7 个 `metric`：`net_worth` / `month_income` / `month_expense` / `account_count` / `savings_rate` / `total_assets` / `total_liabilities` |
| `bar_chart` | `title` `data_source` | `time_range` `group_by` | `monthly_income_expense` / `category_breakdown` / `account_balance` |
| `trend_chart` | `title` `data_source` | `time_range` | `net_worth_trend` / `expense_trend` / `income_trend` |
| `donut_chart` | `title` `data_source` | `time_range` | `expense_by_category` / `asset_structure` / `income_by_category` |
| `calendar_heatmap` | `title` `data_source` | `time_range` `settings.displayMode` | `daily_income_expense`；displayMode：`heatmap`（默认）/ `calendar` |
| `data_table` | `title` `data_source` | `columns` `limit` `sort_by` `time_range` | `recent_transactions` / `account_list` / `installment_schedule` |
| `text_summary` | `title` `content` | —— | ——（正文由用户在创建时手写，不取数） |

> ✅ **协议 = 当前能力（2026-09-30 逐条核对，更名后复核）**：上表 7 种 `widgetType`、
> 7 个 `metric`、13 个 `data_source`，在 `routers/reports.py::_PersonalDataResolver` 里
> **都有对应分支**，不存在「协议声明了、实际取不到」的项。要动这一层，先把
> `resolve_data_source` 的 handler 字典和 `WIDGET_TYPES` 对一遍再改。

---

## 一次取数的完整链路（手动创建）

```
前端「添加组件」弹窗 ──POST /api/reports/widget_data──▶ routers/reports.py::refresh_widget_data
                                                          │
                                    ① validate_widget(widget)   ← 不合法 ⇒ {ok:false, errors[]}（不 500）
                                    ② resolve_widget_data(resolver, widget)
                                       └─ resolver 由 router 层实现：_PersonalDataResolver
                                    ③ 填好 data 的 widget 返回前端 ⇒ addWidget() 进网格
                                                          │
     布局变更 ──PUT /api/reports/panels/{panel_id}/layout──▶ save_panel_layout（mobile 分盘）
```

**校验失败不会 500**：`validate_widget` 不过 ⇒ `{ok: False, errors: []}`，
前端弹窗留在原地，用户能看到原因。

---

## 为什么取数要靠**注入**（本模块最重要的一个设计）

`intent.py` 需要个人模块的统计数据。最直接的写法是 `from ...modules.personal.services import state`
—— 而这条 import 会被 `modules-no-cross` 契约**当场拦下**，因为 reports 与 personal 是平级的
功能模块，谁依赖谁都会让「个人模块改个函数名，报表中心就崩」。

所以拆成两半：

| 谁 | 知道什么 | 允许 import 谁 |
| --- | --- | --- |
| `services/intent.py` | 只声明「我要 `month_expense` 这个指标」「我要 `expense_by_category` 这份数据」 | **谁也不 import**（只有标准库 + `Protocol`） |
| `routers/reports.py::_PersonalDataResolver` | 真的去调 `personal_state.build_dashboard()` / `build_stats()` / `repos.transactions.list()` | **任意模块**（router 层不在 `core-no-modules` 的 `source_modules` 里） |

代价是**加一个指标要改两处**（协议表 + resolver），收益是**依赖方向永远是单向的**。
这条不是洁癖：`modules-no-cross` 是 `independence` 契约，**双向、且连间接路径一起拦**。

---

## 前端

| 文件 | 职责 |
| --- | --- |
| `views/reports/index.js` | 面板视图装配：网格容器 + 工具条。`add-widget` / `toggle-edit` / `clear-panel` 三个按钮在这里**单独 `querySelector` 绑定**（没进 `actions.js` 的动作表 —— e2e 的静态校验把这类选择器识别为「已豁免」） |
| `views/reports/grid.js` | Gridstack 网格：`initGrid` / `renderWidgets` / `addWidget` / `clearGrid`，桌面 / 手机双布局分盘存储，布局变更后 `API.reportsSaveLayout` ⇒ **`PUT /api/reports/panels/{panel_id}/layout`** |
| `views/reports/widget-picker.js` | 「添加组件」弹窗：按分类列 `WIDGET_TEMPLATES`，选模板 → 配数据源 / 指标 → `POST /widget_data` 填数 → 进面板。（AI 生成区块与组件池已移除） |
| `views/reports/widgets/*.js` | 7 个渲染器 + `index.js` 注册表 `WIDGET_RENDERERS` + `chart-helpers.js`（Chart.js 封装）。⚠️ 文件名与 `widgetType` **不同名**：`text_summary` → `summary.js`、`data_table` → `table.js`；未知类型渲染成「未知组件类型」而不是白屏 |
| `views/settings/reports.js` | 「报表中心设置」弹窗的内容：面板增删改名 + 图标选择。**挂载点是「模块管理」里报表中心卡片的齿轮按钮**（`views/settings/modules.js::MODULE_SETTINGS`），不是独立设置标签 |
| Chart.js（`vendor/` 内置） | 图表渲染引擎：`frontend/index.html` 以 `<script defer>` 引入 `frontend/vendor/chart.umd.min.js`，`widgets/` 里的柱状 / 环形 / 趋势图渲染器都依赖它（两阶段「render + init」架构）。它是**同源静态资源**，随首屏每次请求 ⇒ 首次在线访问后就进了 Service Worker 的静态缓存，**离线可用** |

> ⚠️ 这份设置**渲染在弹窗里**（`views/settings/modules.js::openModal`，DOM 挂在 `#modal-root`，
> 在 `#view` 之外）：写操作的统一收口 `reload()` 只重绘 `#view` 与侧栏，**碰不到弹窗**。
> 所以创建 / 删除 / 改名面板之后，必须**自己重画弹窗内受影响的区域**
> （`refreshPanelList`）。少了这一步的表现是：
> 接口明明成功、侧栏入口也已经出现，但弹窗里的列表还停在「打开那一刻」的快照上，
> 用户会以为没生效，只能刷新页面才看得到。

布局与组件**存在账本级 `ledger_settings.module_settings` 的 `reports_panels` 一个 JSON 键**里（2026-10-21 的 0031 迁移从用户级 `settings` 搬来）
（不是独立表）—— 一个用户可以拥有**多个面板**（每个面板各有独立的布局与组件清单）。
更名前的 `ai_panel_*` 13 列已在 0030 迁移里收敛为 `reports_name` / `reports_panels` 2 列。

### 存量组件 `id` 的自愈

AI 时代 `/chat` 曾把**无 id** 的组件灌进面板 —— `layout` / `widgets` /
`mobileLayout` 里可能还躺着缺 id 的老组件。`routers/reports.py::_ensure_widget_ids`
在读面板时给它们补 id 并落库（幂等自愈，不用写数据迁移）。
`frontend/tests/e2e_test.py` §0 的静态校验会拦这条的退化。

---

## 关停（四道闸）

开关：`config.yaml` 的 `modules.reports`，或环境变量 `LEDGER_MODULES_REPORTS=false`
（老名字 `LEDGER_MODULES_AI_PANEL` 仍被识别）。优先级：环境变量 > 文件 > 代码默认；缺省 **`True`**。
配置文件里写的老键 `modules.ai_panel` 由 `Settings.load` 就地翻译成 `reports`。

| # | 闸 | 位置 |
| --- | --- | --- |
| 1 | 后端**不注册**路由（404，不是 500） | `main.py` 的 `module_runtime.bind(...)` 白名单 + `modules_enabled("reports")` |
| 2 | 侧栏菜单**不渲染** | `frontend/js/core/catalog.js` 的 `VIEWS` 项带 `module: 'reports'` |
| 3 | 路由 `guard` + 回退（老收藏不白屏） | `frontend/js/registry.js` 的 `guard: () => moduleEnabled('reports')` |
| 4 | 设置入口**不出现** | `views/settings/modules.js::moduleHTML` —— 齿轮按钮的渲染条件是 `m.running && MODULE_SETTINGS[m.id]`，模块停用后卡片上只剩「启用」 |

> 📌 ai_panel 时代曾有第 5 道闸（全局悬浮头像自己的 `moduleEnabled` 早退）——
> 去 AI 化删掉 `global-chat.js` 后，本模块与其它模块一样只有四道闸。

**关停不删数据、不清配置** —— 面板布局、Widget 配置全部原样保留。
完整说明与其余模块见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §九。

> 侧栏显示的是**各面板自己的名字**（`panel.name`，空则兜底「分析报表」）。
> 账本级 `ledger_settings.module_settings` 的 `reports_name`（默认「分析报表」）是**默认面板**的种子名 ——
> 模块叫「报表中心」，里面的默认面板叫「分析报表」；面板改名在
> 「报表中心设置」弹窗里做。所以「侧栏显示什么」不等于 `catalog.js` 里
> `VIEWS` 那条静态项的字面量（那条是模块名「报表中心」，且 `hidden`）——
> 别照着源码去数菜单文案。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一种 Widget 类型 | ① `widget_schema.py::WIDGET_TYPES`；② 前端 `views/reports/widgets/` 加渲染器 + 注册进 `WIDGET_RENDERERS`；③ 若它要取数，`routers/reports.py::_PersonalDataResolver` 加分支。**三处缺一就会出现「协议允许、前端不认」或「协议允许、数据是空的」** |
| 只加一个数据源（不改类型） | `widget_schema.py` 的对应 `data_sources` 列表 + `_PersonalDataResolver.resolve_data_source` 加分支 |

---

## 已知缺口与边界

1. 🚨 **取数分三档（7 走 `personal` / 2 走核心 / 3 直接查仓）—— 但投资 / 分期 / 折旧仍无通路**。
   2026-09-30 逐条复核后的实测分布（更名后仍成立）：

   | 档 | 数量 | 数据源 | 通道 |
   | --- | --- | --- | --- |
   | 核心层 | 2 | `net_worth_trend` · `asset_structure` | `services/balances.net_worth_series`、`services/asset_mix` + `domain/balances` |
   | 直接查仓 | 3 | `recent_transactions` · `account_list` · `installment_schedule` | `repos.*.list()` —— 不经模块，**但也没走核心读模型** |
   | `personal` | 7 | `monthly_income_expense` · `category_breakdown` · `expense_trend` · `income_trend` · `expense_by_category` · `income_by_category` · `account_balance` | `personal_state.build_stats` / `build_dashboard` |

   剩下 7 个是**真依赖** —— 消费统计口径就是 `personal` 的职能，搬走不成立。
   `account_balance` 尤其不能动：它是仪表盘「账户结构」卡片的同一份数据，
   重算一份必然让两处各说各话。想再进一步只有两条路：把 `group_structure`
   这类**归组逻辑下沉到核心层**（对齐 `services/asset_mix.py` 的做法），
   或把 `DataResolver` 改成**多模块注册表**。

   而「报表中心看不到投资持仓 / 收益率」这一条**仍然成立** ——
   那需要新增数据源枚举与实现，不是补分支。
2. ~~**`/chat` 是 `async def` 但取数同步、阻塞事件循环**~~ —— `/chat` 已随去 AI 化删除。
3. **测试覆盖：`/widget_data` 有冒烟，面板 CRUD 仍然没有**。
   `backend/tests/smoke_test.py` **§19** 钉住四件事：① 7 个 `metric` 全部返回数值；
   ② 12 个 `data_source` 逐个 200 且非空；③ **两条口径恒等式**（净资产趋势末格 == KPI 净资产、
   资产构成之和 == KPI 总资产）；④ 非法 `data_source` / 未知 `widgetType` 走 200 + `ok=false`（不 500）。
   加上 `frontend/tests/e2e_test.py` 的「侧栏有这一项 / 关了会回退总览」与 §0 的
   去形态守卫（无 /chat、无组件池、id 自愈仍在），覆盖到此为止。
   ⚠️ 面板 CRUD（create / rename / delete）一条断言都没有 —— 想补就进 §19。
