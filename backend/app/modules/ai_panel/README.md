# AI 动态分析面板 · modules/ai_panel

自然语言对话 ⇒ LLM 输出 **Widget 描述（JSON）** ⇒ 前端按有限枚举渲染 ⇒ 用户拖拽缩放排版。
**AI 不生成代码，只在有限枚举里做选择** —— 这是整个模块能安全存在的前提。

它是 `modules/personal` / `modules/investment` 的**兄弟**，不是谁的子包 —— 功能模块之间
**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，见
[模块化架构.md](../../../../docs/说明文档/模块化架构.md) §6.2）。这一条对本模块**尤其关键**，
理由见下面「为什么取数要靠注入」。

---

## 职责边界

**做**
- 把 Widget Schema 渲染成提示词，并向 LLM 索取结构化 JSON（`domain/prompts.py`）
- 定义 Widget 协议 + 容错解析 LLM 输出（`domain/widget_schema.py`）
- 声明「这个组件需要什么数据」（`services/intent.py`）
- 封装 LLM 调用（`services/llm.py`，`openai` / `local` 两种 provider）

**不做**
- ❌ **不查库、不 import 其他功能模块** —— 取数由**注入**进来的 `DataResolver` 完成
  （实现放在 `routers/ai_panel.py`，router 层可以自由 import 任何模块）
- ❌ **不生成代码、不执行 AI 给的任何东西** —— Widget 类型 / 指标名 / 数据源名**都是有限枚举**，
  LLM 只能从中选；渲染函数是前端写死的一份注册表
- ❌ **不自带 `routers/`** —— 接口写在核心 `app/routers/ai_panel.py`，由 `main.py` 挂载
  （与 investment / installment / depreciation 同一条约定）

---

## 文件清单

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `domain/widget_schema.py` | **`WIDGET_TYPES`**（6 种组件的协议表：`required` / `optional` / `metrics` / `data_sources`）、`valid_widget_types()`、**`validate_widget(widget)`**（返回错误列表，空 = 合法）、`strip_json_fences(raw)`、**`parse_llm_json(raw)`** | AI 与前端之间的**合同**。JSON 容错：LLM 常把 JSON 包在 ```` ```json ```` 围栏里或前后带解释文字，先剥离再解析 |
| `domain/prompts.py` | `build_chat_prompt(message, current_widgets, panel_name)`、`_widget_schema_desc()` | 把协议表翻译成提示词。**必须带上 `current_widgets`**：让 LLM 知道面板上已有什么，遇到同类同源的需求**先提示用户而不是重复生成** |
| `services/intent.py` | **`DataResolver`**（`Protocol`：`resolve_metric` / `resolve_data_source`）、**`resolve_widget_data(resolver, widget)`** | 按 `widgetType` 分派：`kpi_card` ⇒ 填 `metric` 的值；四种图表 / 表格 ⇒ 填 `data_source` 的数据；`text_summary` 自带 `content`，不用取数 |
| `services/llm.py` | `LLMError`、**`call_llm(messages, provider, model, *, api_key, base_url)`**、`DEFAULT_BASE_URL` / `DEFAULT_MODEL` | OpenAI 兼容的 `POST {base_url}/chat/completions`。`local` 走同一套协议（Ollama / vLLM 等都兼容） |

### Widget 协议（6 种，全部有限枚举）

| `widgetType` | 必填 | 可选 | 可选 `metric` / `data_source` |
| --- | --- | --- | --- |
| `kpi_card` | `title` `metric` | `subtitle` `trend` `color` | 7 个 `metric`：`net_worth` / `month_income` / `month_expense` / `account_count` / `savings_rate` / `total_assets` / `total_liabilities` |
| `bar_chart` | `title` `data_source` | `period` `group_by` | `monthly_income_expense` / `category_breakdown` / `account_balance` |
| `trend_chart` | `title` `data_source` `period` | —— | `net_worth_trend` / `expense_trend` / `income_trend` |
| `donut_chart` | `title` `data_source` | —— | `expense_by_category` / `asset_structure` / `income_by_category` |
| `data_table` | `title` `data_source` | `columns` `limit` `sort_by` | `recent_transactions` / `account_list` / `installment_schedule` |
| `text_summary` | `title` `content` | —— | ——（AI 直接写正文，不取数） |

> 🚨 **免责声明：`data_sources` 枚举里有一半还没有实现**（见本文末「已知缺口」），
> 上面这张表描述的是**协议**，不是**当前能力**。

---

## 一次对话的完整链路

```
前端「发送」 ──POST /api/ai_panel/chat──▶ routers/ai_panel.py::chat
                                          │
                    ① build_chat_prompt(message, current_widgets, panel_name)
                       └─ domain/prompts.py 把协议表 + 已有组件清单渲染进提示词
                                          │
                    ② call_llm(messages, provider=…, **llm_options(s, provider))
                       └─ 凭据三项各回落各的（见下）
                                          │
                    ③ parse_llm_json(raw)      ← 剥 ```json 围栏
                       validate_widget(w)       ← 不合法就 log + 丢弃这一个（其余照常返回）
                       resolve_widget_data(resolver, w)
                       └─ resolver 由 router 层实现：_PersonalDataResolver
                                          │
        前端 renderWidgets() ◀── { reply, widgets } ──┘
             └─ views/ai_panel/widgets/index.js 的 WIDGET_RENDERERS[widgetType]
```

**LLM 出的错不会 500**：调用失败 ⇒ `{reply: "AI 服务暂时不可用：…", widgets: []}`；
JSON 解析失败 ⇒ `{reply: "AI 返回格式异常，请重试。", widgets: []}`；
单个 widget 校验失败 ⇒ 只丢那一个。用户永远拿到一个**能渲染的响应**。

### 凭据三级回落（三项**各回落各的**）

| 优先级 | 来源 |
| --- | --- |
| 1 | 设置页「AI 分析」标签存进 `settings` 表的 6 列（`ai_panel_<provider>_{api_key,model,base_url}`） |
| 2 | 环境变量：openai 走 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL`；local 走 `LOCAL_LLM_*` |
| 3 | `llm.py` 里的内置默认（`gpt-4o-mini` / `qwen2.5`） |

不要求整组一起配：可以只在设置页改 `base_url`（走代理），`api_key` 仍从环境变量来。
`routers/ai_panel.py::LLM_FIELDS` 把 provider → 三个列名写成**显式字面量**
（而不是 `f"ai_panel_{provider}_api_key"` 拼串）—— 拼串会让 `grep` 查不到关联，
改名 / 删列时没人看得见。前端 `views/settings/ai_panel.js` 里有一份**对应的**映射，
**改一边必须改另一边**（那份文件自己写着这句话）。

---

## 为什么取数要靠**注入**（本模块最重要的一个设计）

`intent.py` 需要个人模块的统计数据。最直接的写法是 `from ...modules.personal.services import state`
—— 而这条 import 会被 `modules-no-cross` 契约**当场拦下**，因为 ai_panel 与 personal 是平级的
功能模块，谁依赖谁都会让「个人模块改个函数名，AI 面板就崩」。

所以拆成两半：

| 谁 | 知道什么 | 允许 import 谁 |
| --- | --- | --- |
| `services/intent.py` | 只声明「我要 `month_expense` 这个指标」「我要 `expense_by_category` 这份数据」 | **谁也不 import**（只有标准库 + `Protocol`） |
| `routers/ai_panel.py::_PersonalDataResolver` | 真的去调 `personal_state.build_dashboard()` / `build_stats()` / `repos.transactions.list()` | **任意模块**（router 层不在 `core-no-modules` 的 `source_modules` 里） |

代价是**加一个指标要改两处**（协议表 + resolver），收益是**依赖方向永远是单向的**。
这条不是洁癖：`modules-no-cross` 是 `independence` 契约，**双向、且连间接路径一起拦**。

---

## 前端

| 文件 | 职责 |
| --- | --- |
| `views/ai_panel/index.js` | 视图装配：网格容器 + 悬浮头像 + 对话面板；`send-chat` / `close-chat` / `clear-panel` 三个按钮在这里**单独 `querySelector` 绑定**（没进 `actions.js` 的动作表 —— e2e 的静态校验把 `[data-act="…"]` 选择器识别为「已豁免」） |
| `views/ai_panel/chat.js` | 对话状态、气泡渲染、`toggleChat()` / `sendChat()` |
| `views/ai_panel/grid.js` | Gridstack 网格：`initGrid` / `renderWidgets` / `addWidget` / `clearGrid`，布局变更后 `PUT /api/ai_panel/layout` |
| `views/ai_panel/widgets/*.js` | 6 个渲染器 + `index.js` 注册表 `WIDGET_RENDERERS`；未知类型渲染成「未知组件类型」而不是白屏 |
| `views/settings/ai_panel.js` | 设置页「AI 分析」标签：面板改名、provider 切换、六项凭据、清空面板 |

布局与组件**存在 `settings` 单行表的 `ai_panel_layout` / `ai_panel_widgets` / `ai_panel_panels` 三个 JSON 列**里
（不是独立表）—— 一个用户可以拥有**多个面板**（`ai_panel_panels` 存面板列表，每个面板各有独立的布局与组件池）。

---

## 关停（四道闸）

开关：`config.yaml` 的 `modules.ai_panel`，或环境变量 `LEDGER_MODULES_AI_PANEL=false`
（优先级：环境变量 > 文件 > 代码默认；缺省 **`True`**）。

| # | 闸 | 位置 |
| --- | --- | --- |
| 1 | 后端**不注册**路由（404，不是 500） | `main.py` 的 `module_runtime.bind(...)` 白名单 + `modules_enabled("ai_panel")` |
| 2 | 侧栏菜单**不渲染** | `frontend/js/core/catalog.js` 的 `VIEWS` 项带 `module: 'ai_panel'` |
| 3 | 路由 `guard` + 回退（老收藏不白屏） | `frontend/js/registry.js` 的 `guard: () => moduleEnabled('ai_panel')` |
| 4 | 设置页**不出现**「AI 分析」标签 | `catalog.js` 的 `SETTINGS_TABS` 项带 `module: 'ai_panel'` |

**关停不删数据、不清配置** —— 面板布局、Widget 配置、六项凭据全部原样保留。
完整说明与另外三个模块见 [模块化架构.md](../../../../docs/说明文档/模块化架构.md) §九。

> 侧栏「AI 分析」的**显示名是可以改的**（设置页第一项，存 `settings.ai_panel_name`）：
> 前端 `registry.js` 在渲染前把 `VIEWS` 里那一项的 `lbl` 就地换成 `DB.settings.aiPanelName`。
> 所以「侧栏显示什么」不等于 `catalog.js` 里写的字面量 —— 别照着源码去数菜单文案。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一种 Widget 类型 | ① `widget_schema.py::WIDGET_TYPES`；② 前端 `views/ai_panel/widgets/` 加渲染器 + 注册进 `WIDGET_RENDERERS`；③ 若它要取数，`routers/ai_panel.py::_PersonalDataResolver` 加分支。**三处缺一就会出现「协议允许、前端不认」或「协议允许、数据是空的」** |
| 只加一个数据源（不改类型） | `widget_schema.py` 的对应 `data_sources` 列表 + `_PersonalDataResolver.resolve_data_source` 加分支 |
| 加一个 LLM provider | `llm.py` 加 `_call_xxx` + `DEFAULT_*`；`routers/ai_panel.py::LLM_FIELDS` 加列名；`models.py` 的 `Setting` 加三列 + `_DEFAULT_SETTINGS`；前端 `views/settings/ai_panel.js::LLM_FIELDS` 同步。**五处**，且有 mtime 意义上的关联 —— 这是本模块最容易被改漏的一条 |
| 改提示词的输出格式 | `domain/prompts.py` + `widget_schema.py::validate_widget` 要**同时**改：提示词放宽了但校验没跟上 ⇒ AI 生成的东西被静默丢弃，表现为「AI 说了但面板没变」 |

---

## 已知缺口（**不是「还没做」，是会静默失败的**）

1. 🚨 **`data_sources` 枚举里有 7 个没有 resolver 分支**。
   协议表声明了 12 个数据源，`_PersonalDataResolver.resolve_data_source` 只认 5 个：
   ✅ `monthly_income_expense` / `expense_by_category` / `asset_structure` /
   `recent_transactions` / `account_list`；
   ❌ `category_breakdown` / `account_balance` / `net_worth_trend` / `expense_trend` /
   `income_trend` / `income_by_category` / `installment_schedule`。
   未命中的分支**返回 `[]`**（不抛错、不日志），表现是**组件渲染出来是空的**。
   提示词把这些名字告诉了 LLM，所以它**真的会选**。
   修法二选一：把 7 个分支补齐，或把它们从 `WIDGET_TYPES` 里删掉（**别留在协议里当摆设**）。
2. **`/api/ai_panel/chat` 是 `async def`，但 `_PersonalDataResolver` 调的是同步的
   `personal_state.build_*`** —— 取数会阻塞事件循环。当前账本规模下无感，
   规模上来后这里是最先变慢的地方。
3. ~~**本模块进过 `modules-no-cross` 契约但是零 README**~~ —— 本文已补齐；
   `docs/待开发/AI动态分析面板设计.md` 是它的设计快照，**功能已实现**，
   现行约定以本文为准。
4. **没有冒烟断言**：`backend/tests/smoke_test.py` 与 `frontend/tests/e2e_test.py`
   目前只覆盖到「侧栏有这一项 / 关了会回退总览」，`/chat` 与 `/layout` 两条路径
   **完全没被测试覆盖**（`/chat` 要真调 LLM，得先想清楚是打桩还是跳过）。
