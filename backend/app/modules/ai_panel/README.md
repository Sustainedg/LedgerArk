# 分析报表 · modules/ai_panel

自然语言对话 ⇒ LLM 输出 **Widget 描述（JSON）** ⇒ 前端按有限枚举渲染 ⇒ 用户拖拽缩放排版。
**AI 不生成代码，只在有限枚举里做选择** —— 这是整个模块能安全存在的前提。

它是 `modules/personal` / `modules/investment` 的**兄弟**，不是谁的子包 —— 功能模块之间
**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，见
[模块化架构.md](../../../../docs/架构/模块化架构.md) §6.2）。这一条对本模块**尤其关键**，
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
| `domain/widget_schema.py` | **`WIDGET_TYPES`**（6 种组件的协议表：`required` / `optional` / `metrics` / `data_sources`）、**`validate_widget(widget)`**（返回错误列表，空 = 合法）、`strip_json_fences(raw)`、**`parse_llm_json(raw)`** | AI 与前端之间的**合同**。JSON 容错：LLM 常把 JSON 包在 ```` ```json ```` 围栏里或前后带解释文字，先剥离再解析 |
| `domain/prompts.py` | `build_chat_prompt(message, current_widgets, panel_name)`、`_widget_schema_desc()` | 把协议表翻译成提示词。**必须带上 `current_widgets`**：让 LLM 知道面板上已有什么，遇到同类同源的需求**先提示用户而不是重复生成** |
| `services/intent.py` | **`DataResolver`**（`Protocol`：`resolve_metric` / `resolve_data_source`）、**`resolve_widget_data(resolver, widget)`** | 按 `widgetType` 分派：`kpi_card` ⇒ 填 `metric` 的值；四种图表 / 表格 ⇒ 填 `data_source` 的数据；`text_summary` 自带 `content`，不用取数 |
| `services/llm.py` | `LLMError`、**`call_llm(messages, provider, model, *, api_key, base_url)`**、`DEFAULT_BASE_URL` / `DEFAULT_MODEL`、**`trust_env_for(base_url)`**（出网要不要走环境代理） | OpenAI 兼容的 `POST {base_url}/chat/completions`。`local` 走同一套协议（Ollama / vLLM 等都兼容） |

### Widget 协议（6 种，全部有限枚举）

| `widgetType` | 必填 | 可选 | 可选 `metric` / `data_source` |
| --- | --- | --- | --- |
| `kpi_card` | `title` `metric` | `subtitle` `trend` `color` | 7 个 `metric`：`net_worth` / `month_income` / `month_expense` / `account_count` / `savings_rate` / `total_assets` / `total_liabilities` |
| `bar_chart` | `title` `data_source` | `time_range` `group_by` | `monthly_income_expense` / `category_breakdown` / `account_balance` |
| `trend_chart` | `title` `data_source` | `time_range` | `net_worth_trend` / `expense_trend` / `income_trend` |
| `donut_chart` | `title` `data_source` | `time_range` | `expense_by_category` / `asset_structure` / `income_by_category` |
| `data_table` | `title` `data_source` | `columns` `limit` `sort_by` `time_range` | `recent_transactions` / `account_list` / `installment_schedule` |
| `text_summary` | `title` `content` | —— | ——（AI 直接写正文，不取数） |

> ✅ **协议 = 当前能力（2026-09-30 逐条核对）**：上表 6 种 `widgetType`、7 个 `metric`、
> 12 个 `data_source`，在 `routers/ai_panel.py::_PersonalDataResolver` 里**都有对应分支**，
> 不存在「协议声明了、实际取不到」的项。要动这一层，先把 `resolve_data_source` 的
> handler 字典和 `WIDGET_TYPES` 对一遍再改。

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
| 1 | 「分析报表设置」弹窗（模块管理 → 分析报表卡片齿轮）存进 `settings` 表的 6 列（`ai_panel_<provider>_{api_key,model,base_url}`） |
| 2 | 环境变量：openai 走 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL`；local 走 `LOCAL_LLM_*` |
| 3 | `llm.py` 里的内置默认（`gpt-4o-mini` / `qwen2.5`） |

不要求整组一起配：可以只在设置页改 `base_url`（走代理），`api_key` 仍从环境变量来。
`routers/ai_panel.py::LLM_FIELDS` 把 provider → 三个列名写成**显式字面量**
（而不是 `f"ai_panel_{provider}_api_key"` 拼串）—— 拼串会让 `grep` 查不到关联，
改名 / 删列时没人看得见。前端 `views/settings/ai_panel.js` 里有一份**对应的**映射，
**改一边必须改另一边**（那份文件自己写着这句话）。

### 🚨 出网**不看凭据、看地址**：本机 / 内网端点一律直连

`httpx` 默认 `trust_env=True`，会把环境里的 `HTTP_PROXY` / `HTTPS_PROXY` 应用到
**所有** 请求上，**包括回环和 RFC1918 地址**（httpx 没有内网豁免）。桌面端 / 沙箱常把
`HTTP_PROXY` 设成「回环端口上的一个短命代理」；后端继承它之后，连同一个网段、
`nc` 一下明明通的模型网关也会被绕进那个代理 ⇒ `httpx.ConnectError`。

**症状最坑的地方**：设置页里的地址、端口、Key 全是对的，怎么查配置都没问题 ——
错的根本不在配置里，而在**进程继承到的环境变量**上。所以出现过
「用户确定服务器连接没问题，却一直报 `AI 服务连接失败：ConnectError`」。

| 目标 host | 采信环境代理？ |
| --- | --- |
| `127.0.0.1` / `localhost` / `::1` / `.local` 后缀 | ❌ 直连 |
| RFC1918（`10./172.16-31./192.168.`）、链路本地 `169.254.`、IPv6 ULA | ❌ 直连 |
| 其余（`api.openai.com` 这类公网，含自建网关的域名） | ✅ 采信 —— 访问境外 API 常常正需要 |

判定收口在 `services/llm.py::trust_env_for()`，**两处 `AsyncClient` 都走它**。
要让内网端点也走代理（反代 / 隧道），置 `LEDGER_LLM_TRUST_ENV=1`。
启动脚本 `run_server.sh` 另有一层：默认 `unset` 掉代理变量，需要保留时置
`LEDGER_KEEP_PROXY=1`。两层是**互补**的，别把代码那层删掉只留脚本那层 ——
脚本管得住本机启动，管不住别人怎么起进程。

传输层异常（`httpx.TransportError`）在 `llm.py` 内就地翻成 `LLMError`，文案带上
**目标 `scheme://host:port`**（不带 path / query：这段会贴进对话回复，而 base_url 有把
key 写进 query 的用法）。早期这类异常落到 router 的 `except Exception` 兜底，
用户只看到「`ConnectError`」四个字 —— 没地址、没原因，分不出「配置错」还是「网不通」。

---

## 为什么取数要靠**注入**（本模块最重要的一个设计）

`intent.py` 需要个人模块的统计数据。最直接的写法是 `from ...modules.personal.services import state`
—— 而这条 import 会被 `modules-no-cross` 契约**当场拦下**，因为 ai_panel 与 personal 是平级的
功能模块，谁依赖谁都会让「个人模块改个函数名，分析报表就崩」。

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
| `views/ai_panel/global-chat.js` | **全局**悬浮聊天入口：FAB 头像 + 对话面板 + 气泡渲染 + 聊天记录 localStorage 持久化。🚨 它由 `app.js::initGlobalChat()` 在**任何页面**挂载，**不是** `ai_panel` 视图的一部分 —— 关停模块时它必须一并消失（见下「关停」第 5 条） |
| `views/ai_panel/index.js` | 面板视图装配：网格容器 + 工具条。`add-widget` / `toggle-edit` / `clear-panel` 三个按钮在这里**单独 `querySelector` 绑定**（没进 `actions.js` 的动作表 —— e2e 的静态校验把这类选择器识别为「已豁免」） |
| `views/ai_panel/grid.js` | Gridstack 网格：`initGrid` / `renderWidgets` / `addWidget` / `clearGrid`，布局变更后 `API.aiPanelSaveLayout` ⇒ **`PUT /api/ai_panel/panels/{panel_id}/layout`** |
| `views/ai_panel/widget-picker.js` | 「添加组件」弹窗：上半区手动创建（按分类列 `WIDGET_TEMPLATES`），下半区展示 AI 已生成、还没拖进面板的池组件。池组件**按 `data-pool-idx` 下标定位**，`id` 只用来调接口（理由见下「组件池的 `id`」） |
| `views/ai_panel/widgets/*.js` | 6 个渲染器 + `index.js` 注册表 `WIDGET_RENDERERS`。⚠️ 文件名与 `widgetType` **不同名**：`text_summary` → `summary.js`、`data_table` → `table.js`；未知类型渲染成「未知组件类型」而不是白屏 |
| `views/settings/ai_panel.js` | 「分析报表设置」弹窗的内容：面板增删改名、provider 切换、六项凭据、清空面板。**挂载点是「模块管理」里分析报表卡片的齿轮按钮**（`views/settings/modules.js::MODULE_SETTINGS`），不是独立设置标签 |
| Chart.js（`vendor/` 内置） | 图表渲染引擎：`frontend/index.html` 以 `<script defer>` 引入 `frontend/vendor/chart.umd.min.js`，`widgets/` 里的柱状 / 环形 / 趋势图渲染器都依赖它（两阶段「render + init」架构）。它是**同源静态资源**，随首屏每次请求 ⇒ 首次在线访问后就进了 Service Worker 的静态缓存，**离线可用**（曾经是 CDN 上的跨域资源，那时确实缓存不到） |

> ⚠️ 这份设置**渲染在弹窗里**（`views/settings/modules.js::openModal`，DOM 挂在 `#modal-root`，
> 在 `#view` 之外）：写操作的统一收口 `reload()` 只重绘 `#view` 与侧栏，**碰不到弹窗**。
> 所以创建 / 删除 / 改名面板、切换 provider 之后，必须**自己重画弹窗内受影响的区域**
> （`refreshPanelList`，或整个重新 `mountSetAiPanel`）。少了这一步的表现是：
> 接口明明成功、侧栏入口也已经出现，但弹窗里的列表还停在「打开那一刻」的快照上，
> 用户会以为没生效，只能刷新页面才看得到。

布局与组件**存在 `settings` 单行表的 `ai_panel_layout` / `ai_panel_widgets` / `ai_panel_panels` 三个 JSON 列**里
（不是独立表）—— 一个用户可以拥有**多个面板**（`ai_panel_panels` 存面板列表，每个面板各有独立的布局与组件池）。

### 🚨 组件池的 `id` 由**后端**发，前端不许靠它定位

池里的组件**必须带 `id`**，因为两条路径都靠它寻址：「添加」要拿它调
`DELETE /panels/{panel_id}/widget_pool/{widget_id}`，池列表也按它渲染 DOM。

这个 `id` 曾经**谁都不发** —— `/chat` 把 `resolve_widget_data()` 的返回值原样存进池，
而那个函数只填数据、不生成 id。后果是**两个症状同源**：

1. 前端用 `widgetPool.find(w => w.id === wid)` 取组件，而 DOM 上的 `data-wid` 是空串，
   `undefined === ''` 恒假 ⇒ 点「添加」**静默无反应**（网格不动、弹窗不关、
   控制台一个字都不报）。用户能描述的只有「点了没反应」，排查方向极易被带偏。
2. `DELETE .../widget_pool/{widget_id}` **根本调用不了** —— 手里没有 id 可传，
   这条接口等于死的。

现在收口成三条，**缺任何一条都会退回上面某个症状**：

| 位置 | 责任 |
| --- | --- |
| `routers/ai_panel.py::chat` | 组件入池时**由后端发 id**（`new_id("wg_")`）。不采信 LLM 给的值 —— 它可能重复给、也可能不给 |
| `routers/ai_panel.py::_ensure_widget_ids` | 读面板时给缺 id 的老组件补上并**落库**，幂等自愈，不用写数据迁移 |
| `frontend/.../widget-picker.js` | 按 **`data-pool-idx`（下标）**定位组件，`id` 只用来调接口；取不到组件时**必须出声**（toast），不许再 `return` 吞掉 |

`frontend/tests/e2e_test.py` 的静态校验会拦这三条的退化（与下面「筛选点了没反应」同类）。

> ⚠️ 只补 `widgetPool`，**别去补 `layout` / `widgets`** —— 那两组是**按 id 配对的平行数组**
> （前端 `layoutData.find(l => l.id === wid)`），分别补 id 会把配对拆散。它们的 id 由前端
> `grid.js::addWidget()` 生成，一直都有。

---

## 关停（四道闸 + 本模块特有的一道）

开关：`config.yaml` 的 `modules.ai_panel`，或环境变量 `LEDGER_MODULES_AI_PANEL=false`
（优先级：环境变量 > 文件 > 代码默认；缺省 **`True`**）。

| # | 闸 | 位置 |
| --- | --- | --- |
| 1 | 后端**不注册**路由（404，不是 500） | `main.py` 的 `module_runtime.bind(...)` 白名单 + `modules_enabled("ai_panel")` |
| 2 | 侧栏菜单**不渲染** | `frontend/js/core/catalog.js` 的 `VIEWS` 项带 `module: 'ai_panel'` |
| 3 | 路由 `guard` + 回退（老收藏不白屏） | `frontend/js/registry.js` 的 `guard: () => moduleEnabled('ai_panel')` |
| 4 | 设置入口**不出现** | `views/settings/modules.js::moduleHTML` —— 齿轮按钮的渲染条件是 `m.running && MODULE_SETTINGS[m.id]`，模块停用后卡片上只剩「启用」 |
| 5 | **全局悬浮头像一并隐藏**（本模块特有） | `views/ai_panel/global-chat.js::initGlobalChat()` 开头的 `if (!moduleEnabled('ai_panel')) return;` |

> 🚨 第 5 道是**本模块独有**的 —— 其余模块的**通用**闸只有四道
> （`recurring` / `todo` 另有各自的第 5 道「调度器跳过」，与本模块的全局入口不是一回事）。
> AI 聊天入口是**全局 FAB**
> （`app.js::initGlobalChat()`，任何页面都可见），漏了这一步就是**半关停**：
> 侧栏入口没了、设置也没了，但右下角头像还在、点开还能聊。
> 将来再加全局入口（通知、快捷记账…）都要回这里补一道。

> 📌 第 4 道的落点**变过一次**：早期是 `catalog.js::SETTINGS_TABS` 的项带 `module` 字段、
> 由 `views/settings/index.js::visibleTabs` 过滤。后来 AI / 投资的设置都收进了「模块管理」弹窗，
> `SETTINGS_TABS` 里**已没有任何带 `module` 的项** ⇒ `visibleTabs` 里那句
> `if (x.module && !moduleEnabled(x.module))` 现在是**无数据可命中的保留分支**
> （留给将来的模块标签，别照它去数「有几道闸」）。

**关停不删数据、不清配置** —— 面板布局、Widget 配置、六项凭据全部原样保留。
完整说明与其余模块见 [模块化架构.md](../../../../docs/架构/模块化架构.md) §九。

> 侧栏「分析报表」的**显示名是可以改的**（在「分析报表设置」弹窗第一项，存 `settings.ai_panel_name`）：
> 前端 `registry.js` 在渲染前把 `VIEWS` 里那一项的 `lbl` 就地换成 `DB.settings.aiPanelName`。
> 所以「侧栏显示什么」不等于 `catalog.js` 里写的字面量 —— 别照着源码去数菜单文案。

---

## 常见改动

| 需求 | 改哪里 |
| --- | --- |
| 加一种 Widget 类型 | ① `widget_schema.py::WIDGET_TYPES`；② 前端 `views/ai_panel/widgets/` 加渲染器 + 注册进 `WIDGET_RENDERERS`；③ 若它要取数，`routers/ai_panel.py::_PersonalDataResolver` 加分支。**三处缺一就会出现「协议允许、前端不认」或「协议允许、数据是空的」** |
| 只加一个数据源（不改类型） | `widget_schema.py` 的对应 `data_sources` 列表 + `_PersonalDataResolver.resolve_data_source` 加分支 |
| 加一个 LLM provider | `services/llm.py` 加 `_call_xxx` + `DEFAULT_BASE_URL` / `DEFAULT_MODEL` 各加一项；`routers/ai_panel.py::LLM_FIELDS` 加列名；**核心层** `app/db/models.py` 的 `Setting` 加三列（`ai_panel_<provider>_{api_key,model,base_url}`）**且** `Setting.defaults()` 加同样三项（本模块**没有**自己的 `models.py`）；前端 `views/settings/ai_panel.js::LLM_FIELDS` 同步。**五处**，且有 mtime 意义上的关联 —— 这是本模块最容易被改漏的一条 |
| 改提示词的输出格式 | `domain/prompts.py` + `widget_schema.py::validate_widget` 要**同时**改：提示词放宽了但校验没跟上 ⇒ AI 生成的东西被静默丢弃，表现为「AI 说了但面板没变」 |

---

## 已知缺口与边界

> 编号已按 **2026-09-30** 复核重排。原先的第 1 条「12 个数据源只有 5 个有 resolver 分支，
> 另外 7 个静默返回 `[]`」**已经修复** —— 现在 12 个分支全在（见本文协议表下的 ✅ 说明）。
> 下面第 1 条是新补的**边界**（不是 bug），第 2–4 条沿用旧编号。

1. 🚨 **取数分三档（7 走 `personal` / 2 走核心 / 3 直接查仓）—— 但投资 / 分期 / 折旧仍无通路**。
   2026-09-30 逐条复核后的实测分布：

   | 档 | 数量 | 数据源 | 通道 |
   | --- | --- | --- | --- |
   | 核心层 | 2 | `net_worth_trend` · `asset_structure` | `services/balances.net_worth_series`、`services/asset_mix` + `domain/balances` |
   | 直接查仓 | 3 | `recent_transactions` · `account_list` · `installment_schedule` | `repos.*.list()` —— 不经模块，**但也没走核心读模型** |
   | `personal` | 7 | `monthly_income_expense` · `category_breakdown` · `expense_trend` · `income_trend` · `expense_by_category` · `income_by_category` · `account_balance` | `personal_state.build_stats` / `build_dashboard` |

   前两档是**本轮修口径时顺带解耦的**：这两个数据源原先都取 `dashboard.groupStructure`，
   于是「净资产趋势」画的其实是**每月净收支**（`income − expense`，流量）——
   13 万的账户画出 1.8 万的曲线，且不报错；「资产结构」画的是**用户分组名**而不是资产类型，
   和 `account_balance` 完全重复。现在前者走 `net_worth_series`（末格与仪表盘当前净值**精确相等**），
   后者走 `asset_mix`（与账户详情页、投资分析**同一个归组函数**）。

   剩下 7 个是**真依赖** —— 消费统计口径就是 `personal` 的职能，搬走不成立。
   `account_balance` 尤其不能动：它是仪表盘「账户结构」卡片的同一份数据，
   重算一份必然让两处各说各话。想再进一步只有两条路：把 `group_structure`
   这类**归组逻辑下沉到核心层**（对齐 `services/asset_mix.py` 的做法），
   或把 `DataResolver` 改成**多模块注册表**。

   而「分析报表看不到投资持仓 / 收益率 / 分期计划」这一条**仍然成立** ——
   那需要新增数据源枚举与实现，不是补分支。
2. **`/api/ai_panel/chat` 是 `async def`，但 `_PersonalDataResolver` 调的是同步的
   `personal_state.build_*`** —— 取数会阻塞事件循环。当前账本规模下无感，
   规模上来后这里是最先变慢的地方。
3. ~~**本模块进过 `modules-no-cross` 契约但是零 README**~~ —— 本文已补齐。
   ⚠️ 原先还链过设计稿 `docs/待开发/AI动态分析面板设计.md`，
   但该文件已在 `d55691a`（2026-10-02）随本模块一起删除（**功能已实现**）——
   现行约定以本文与 `docs/模块/分析报表模块.md` 为准。
4. **测试覆盖：`/widget_data` 有冒烟了，`/chat` 与面板 CRUD 仍然没有**（2026-10-01 更新）。
   `backend/tests/smoke_test.py` **§19** 现在钉住四件事：① 7 个 `metric` 全部返回数值；
   ② 12 个 `data_source` 逐个 200 且非空；③ **两条口径恒等式**（净资产趋势末格 == KPI 净资产、
   资产构成之和 == KPI 总资产）；④ 非法 `data_source` / 未知 `widgetType` 走 200 + `ok=false`（不 500）。
   加上 `frontend/tests/e2e_test.py` 的「侧栏有这一项 / 关了会回退总览」，覆盖到此为止。
   🆕 e2e 的 **§0 静态校验**新增一条「AI 组件池：后端发 id + 前端按下标定位」——
   它挡的是**静默无反应**那类退化（见上「组件池的 `id`」），
   与「模板 `data-act` 都有处理函数」「查询参数不许裸下划线名」同一组，都不需要起浏览器。
   ⚠️ **`/chat` 与 `/layout` 仍是零覆盖**（`/chat` 要真调 LLM，得先想清楚是打桩还是跳过）；
   面板 CRUD（create / rename / delete）也一条断言都没有 —— `widget_pool` 现在只有上面
   那条**静态**断言，走不到接口层。
