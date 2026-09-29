# AI 动态分析面板 — 功能架构方案

> 模块 ID: `ai_panel`  
> 定位: 可独立热插拔的功能模块，与「投资」「分期」「折旧」同级

---

## 1. 需求拆解

| 需求 | 描述 | 复杂度 |
|------|------|--------|
| 模块基础配置 | 独立模块，设置中心有「设置」按钮，可自定义模块名称 | 低 |
| AI 核心交互 | 界面内有 AI 悬浮头像，点击唤起对话框，自然语言沟通 | 中 |
| Generative UI | AI 根据对话内容动态生成数据分析组件（Widget） | 高 |
| 高度自定义排版 | 用户可手动拖拽/缩放组件；也可让 AI 一键生成完整版面 | 高 |

---

## 2. 技术可行性评估

### 2.1 模块热插拔 — ✅ 完全可行

现有架构已具备完整的热插拔机制：
- 后端：`ModuleRuntime` 支持路由运行期挂载/卸载，`config.py` 的 `MODULES` 清单只需新增一条
- 前端：四道闸机制（菜单不渲染、路由 guard 退回、设置标签消失、API 404）已验证成熟
- 新增模块只需按既有模式在 `MODULES` 注册、`main.py` bind 路由、`catalog.js` 加 VIEWS 条目

### 2.2 AI 对话交互 — ✅ 可行，需引入 LLM 服务

- 后端新增 `/api/ai_panel/chat` 接口，接收用户消息，调用 LLM（如 OpenAI / 本地模型）
- LLM 返回结构化 JSON（组件描述 + 数据查询指令），而非纯文本
- 前端用浮动头像 + 对话气泡实现交互层，与现有 `modal.js` 弹窗机制兼容
- **关键决策**：LLM 不直接查数据库，而是输出「数据查询意图」，由后端解析后查库返回数据。这样 LLM 只需理解账务概念，不需要掌握 SQL

### 2.3 Generative UI — ✅ 可行，需定义组件协议

核心思路：**AI 输出组件描述 JSON，前端按协议渲染**。

定义一套 Widget Schema 协议：
```json
{
  "widgetType": "kpi_card",
  "title": "本月支出",
  "dataQuery": { "metric": "month_expense" },
  "layout": { "x": 0, "y": 0, "w": 1, "h": 1 }
}
```

前端维护一个 `WIDGET_RENDERERS` 注册表（类似现有 `VIEW_RENDERERS`），每种 widgetType 对应一个渲染函数。AI 只需选择类型和填参数，不需要生成代码。

**已有的图表能力可直接复用**：`charts.js` 中的 `monthlyBarsSVG`、`trendChartSVG`、`donutHTML` 等都是数据驱动的纯函数，天然适合作为 Widget 渲染器。

### 2.4 拖拽缩放排版 — ⚠️ 可行但工作量较大

当前项目只有菜单拖拽排序（原生 HTML5 DnD），没有网格布局系统。需要引入：

- **网格布局引擎**：推荐轻量级方案，不引入 React/Vue 等重框架
  - 方案 A：自研 CSS Grid + 原生 DnD（与现有技术栈一致，但工作量大）
  - 方案 B：引入 Gridstack.js（~20KB，原生 JS，无框架依赖）— **推荐**
  - 方案 C：引入 react-grid-layout（需要引入 React，与现有架构冲突）— 不推荐

- **布局持久化**：用户手动调整的布局存入后端，AI 生成的布局也存入后端，两者统一管理

---

## 3. 功能架构设计

### 3.1 整体架构图

```
┌─────────────────────────────────────────────────────┐
│                    前端 (frontend/js)                │
│                                                      │
│  ┌──────────────┐  ┌──────────────────────────────┐ │
│  │  AI 悬浮头像  │  │     动态面板区域 (Grid)       │ │
│  │  + 对话框     │  │  ┌─────┐ ┌─────┐ ┌─────┐   │ │
│  │              │  │  │Widget│ │Widget│ │Widget│   │ │
│  │  用户输入 →  │  │  │  A   │ │  B   │ │  C   │   │ │
│  │  AI 返回 →   │  │  └─────┘ └─────┘ └─────┘   │ │
│  │  Widget JSON │  │  ┌─────┐ ┌────────────┐    │ │
│  │              │  │  │Widget│ │  Widget E  │    │ │
│  └──────────────┘  │  │  D   │ │            │    │ │
│                    │  └─────┘ └────────────┘    │ │
│                    └──────────────────────────────┘ │
└─────────────────────────────────────────────────────┘
                         ↕ API
┌─────────────────────────────────────────────────────┐
│                    后端 (backend/app)                │
│                                                      │
│  ┌─────────────┐  ┌──────────────┐  ┌────────────┐ │
│  │ ai_panel    │  │ ai_panel     │  │ ai_panel   │ │
│  │ routers     │  │ services     │  │ domain     │ │
│  │             │  │              │  │            │ │
│  │ /chat       │  │ LLM 调用     │  │ Widget     │ │
│  │ /widgets    │  │ 意图解析     │  │ Schema     │ │
│  │ /layout     │  │ 数据查询代理 │  │ 协议定义   │ │
│  └─────────────┘  └──────────────┘  └────────────┘ │
└─────────────────────────────────────────────────────┘
                         ↕
┌─────────────────────────────────────────────────────┐
│              LLM 服务 (OpenAI / 本地模型)             │
│                                                      │
│  输入: 用户自然语言 + 账务上下文摘要                  │
│  输出: Widget 描述 JSON + 数据查询意图                │
└─────────────────────────────────────────────────────┘
```

### 3.2 后端模块结构

```
backend/app/modules/ai_panel/
├── __init__.py
├── domain/
│   ├── __init__.py
│   ├── widget_schema.py    # Widget 类型定义、校验
│   └── prompts.py          # LLM prompt 模板
├── services/
│   ├── __init__.py
│   ├── llm.py              # LLM 调用封装（支持多 provider）
│   ├── intent.py           # 意图解析：LLM 输出 → 数据查询
│   └── layout.py           # 布局管理：保存/加载用户面板配置
```

```
backend/app/routers/ai_panel.py    # 路由（prefix /api/ai_panel）
```

### 3.3 前端模块结构

```
frontend/js/views/ai_panel/
├── index.js                # 主视图渲染（面板 + AI 头像）
├── chat.js                 # AI 对话框组件
├── grid.js                 # 网格布局引擎封装（Gridstack.js）
├── widgets/
│   ├── index.js            # WIDGET_RENDERERS 注册表
│   ├── kpi_card.js         # KPI 卡片 Widget
│   ├── bar_chart.js        # 柱状图 Widget
│   ├── trend_chart.js      # 趋势图 Widget
│   ├── donut_chart.js      # 环形图 Widget
│   ├── table.js            # 数据表格 Widget
│   ├── summary.js          # 文字摘要 Widget
│   └── account_list.js     # 账户列表 Widget
├── settings.js             # 模块设置页（自定义名称等）
```

### 3.4 Widget Schema 协议

这是 AI 与前端之间的「合同」。AI 输出必须符合此协议，前端按协议渲染。

```python
# backend/app/modules/ai_panel/domain/widget_schema.py

WIDGET_TYPES = {
    "kpi_card": {
        "description": "单个关键指标卡片",
        "required": ["title", "metric"],
        "optional": ["subtitle", "trend", "color"],
        "metrics": ["net_worth", "month_income", "month_expense",
                     "account_count", "savings_rate", "total_assets",
                     "total_liabilities"],
    },
    "bar_chart": {
        "description": "柱状图（收支对比等）",
        "required": ["title", "data_source"],
        "optional": ["period", "group_by"],
        "data_sources": ["monthly_income_expense", "category_breakdown",
                          "account_balance"],
    },
    "trend_chart": {
        "description": "趋势折线图",
        "required": ["title", "data_source", "period"],
        "data_sources": ["net_worth_trend", "expense_trend",
                          "income_trend"],
    },
    "donut_chart": {
        "description": "环形占比图",
        "required": ["title", "data_source"],
        "data_sources": ["expense_by_category", "asset_structure",
                          "income_by_category"],
    },
    "data_table": {
        "description": "数据表格",
        "required": ["title", "data_source"],
        "optional": ["columns", "limit", "sort_by"],
        "data_sources": ["recent_transactions", "account_list",
                          "installment_schedule"],
    },
    "text_summary": {
        "description": "AI 生成的文字分析摘要",
        "required": ["title", "content"],
    },
}
```

### 3.5 AI 交互流程

```
用户: "帮我看看这个月花了多少"
  ↓
前端: POST /api/ai_panel/chat
      { message: "帮我看看这个月花了多少",
        context: { current_widgets: [...], panel_name: "我的核心数据" } }
  ↓
后端 llm.py:
  1. 构建 prompt = system_prompt + 账务上下文摘要 + 用户消息
  2. 调用 LLM，要求输出 JSON：
     {
       "reply": "本月您共支出 ¥12,345，比上月减少 8%。",
       "widgets": [
         {
           "widgetType": "kpi_card",
           "title": "本月支出",
           "metric": "month_expense",
           "subtitle": "比上月减少 8%",
           "layout": { "x": 0, "y": 0, "w": 1, "h": 1 }
         },
         {
           "widgetType": "bar_chart",
           "title": "近6月收支对比",
           "data_source": "monthly_income_expense",
           "period": "6m",
           "layout": { "x": 1, "y": 0, "w": 2, "h": 1 }
         }
       ]
     }
  ↓
后端 intent.py:
  1. 解析 widgets 中的 data_source / metric
  2. 调用核心层 / 个人模块层的数据查询函数
  3. 将真实数据填充到 widget 描述中
  ↓
后端返回:
  {
    "reply": "本月您共支出 ¥12,345，比上月减少 8%。",
    "widgets": [
      { "widgetType": "kpi_card", "title": "本月支出",
        "value": 12345, "subtitle": "比上月减少 8%",
        "layout": { "x": 0, "y": 0, "w": 1, "h": 1 } },
      { "widgetType": "bar_chart", "title": "近6月收支对比",
        "data": [ { "label": "4月", "income": 15000, "expense": 11000 }, ... ],
        "layout": { "x": 1, "y": 0, "w": 2, "h": 1 } }
    ]
  }
  ↓
前端:
  1. 在对话框中显示 reply 文字
  2. 将 widgets 按 layout 位置渲染到面板网格中
  3. 用户可拖拽调整位置、缩放大小
```

### 3.6 模块设置

在 `Setting` 模型新增字段：

```python
# 新增到 Setting 模型
ai_panel_name: Mapped[str] = mapped_column(String(32), nullable=False, default="AI 分析")
ai_panel_layout: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)
ai_panel_widgets: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)
ai_panel_llm_provider: Mapped[str] = mapped_column(String(16), nullable=False, default="openai")
```

LLM 凭据（设置页可写、`modules/ai_panel/services/llm.py` 读）**按服务商分列**，均可空：

```python
ai_panel_openai_api_key / _model / _base_url
ai_panel_local_api_key  / _model / _base_url
```

- 空串在 `ledger.update_settings` 里归一成 `NULL`，语义是「删掉这条设置、回落环境变量」
  （三级回落：设置页 → `OPENAI_*` / `LOCAL_LLM_*` 环境变量 → 内置默认）。
- 分列而不是共用一组：两家要的地址 / 模型 / 要不要 key 都不一样，共用会让
  「切到本地模型后仍带着 OpenAI 的 base_url」这种错配静默发生。
- `export_state` 导出备份时会把这几列从 `settings` 段里剔掉 —— 备份文件会离开本机。

设置页内容：
- **模块名称**：文本输入，默认 "AI 分析"，用户可改为 "我的核心数据" / "销售大屏" 等
- **LLM 服务商**：下拉选择（OpenAI / 本地模型 / 其他）
- **API Key / 模型名称 / API 地址**：按当前服务商回填，「保存配置」写回该服务商那一份
- **清空面板**：清除所有 Widget，回到空白面板
- **重置布局**：恢复 AI 上次生成的布局

### 3.7 网格布局方案

推荐引入 **Gridstack.js**：
- 原生 JS，无框架依赖，与项目技术栈一致
- 支持拖拽、缩放、碰撞检测、自动排列
- ~20KB gzipped，轻量
- API 简洁：`GridStack.init({ column: 12 })` → `grid.addWidget({...})`

布局数据结构（与 Gridstack 兼容）：
```json
[
  { "id": "w_1", "x": 0, "y": 0, "w": 4, "h": 2,
    "widgetType": "kpi_card", "title": "本月支出", "data": {...} },
  { "id": "w_2", "x": 4, "y": 0, "w": 8, "h": 2,
    "widgetType": "bar_chart", "title": "收支对比", "data": {...} }
]
```

用户手动拖拽后，前端将布局变更即时存入 `DB.settings.ai_panel_layout`，与现有的 `navOrder` 持久化模式一致。

---

## 4. 关键设计决策

### 4.1 LLM 不直接查数据库

**决策**：LLM 只输出「数据查询意图」（如 `metric: "month_expense"`），由后端 `intent.py` 解析后调用现有数据查询函数获取真实数据。

**原因**：
- 安全：LLM 无法注入 SQL 或访问不该访问的数据
- 稳定：LLM 输出格式不稳定，但 `metric` 和 `data_source` 是有限枚举，校验容易
- 成本：LLM 只做「理解意图 + 选择组件 + 规划布局」，不做数据搬运，token 消耗少

### 4.2 Widget 类型是有限枚举，不是无限生成

**决策**：前端维护固定的 `WIDGET_RENDERERS` 注册表，AI 只能从中选择，不能凭空创造新组件类型。

**原因**：
- 可控：所有可能的 UI 都是预定义的，不会出现渲染失败
- 一致：视觉风格统一，不会出现 AI 生成的奇怪布局
- 可扩展：新增 Widget 类型只需在注册表加一条 + 在 schema 加定义

### 4.3 AI 一键生成 vs 逐个添加 — 统一为同一套机制

**决策**：无论是用户说「帮我生成一个完整的财务分析页面」还是「加一个本月支出卡片」，AI 都返回相同结构的 Widget JSON 数组，区别只是数量和布局覆盖范围。

- 逐个添加：AI 返回 1 个 Widget，追加到现有面板
- 一键生成：AI 返回多个 Widget + 完整 layout，替换现有面板

前端通过对话上下文中的 `current_widgets` 让 AI 知道当前面板状态，从而决定是追加还是替换。

### 4.4 模块名称自定义的实现

**决策**：在 `VIEWS` 声明中，`ai_panel` 的 `lbl` 字段不再硬编码，改为运行期从 `DB.settings.ai_panel_name` 读取。

实现方式：`renderShell()` 渲染菜单时，对 `ai_panel` 视图特殊处理：
```javascript
const label = v.v === 'ai_panel'
  ? (DB.settings.aiPanelName || v.lbl)
  : v.lbl;
```

设置页修改名称后 `reload()` 刷新快照，菜单自动更新。

---

## 5. 实施阶段规划

### Phase 0：基础设施（1~2 天）

- 后端：新增 `modules/ai_panel/` 目录结构，`MODULES` 注册，路由骨架
- 前端：新增 `views/ai_panel/` 目录，`catalog.js` 注册视图，`registry.js` 注册渲染器
- 设置：`Setting` 模型加字段，设置页加 `ai_panel` 标签
- 验证：模块可开关，空白面板可显示，设置可改名称

### Phase 1：网格布局 + 基础 Widget（2~3 天）

- 引入 Gridstack.js
- 实现 3~4 个基础 Widget 渲染器（kpi_card、bar_chart、donut_chart、data_table）
- 复用 `charts.js` 中已有的图表函数
- 手动添加 Widget 的 UI（不用 AI，直接从组件库选）
- 拖拽缩放 + 布局持久化
- 验证：用户可手动添加、拖拽、缩放、删除 Widget，刷新后布局保留

### Phase 2：AI 对话 + 意图解析（3~4 天）

- 后端 `llm.py`：LLM 调用封装（支持 OpenAI API 格式）
- 后端 `intent.py`：数据查询意图解析，对接现有数据查询函数
- 后端 `prompts.py`：System prompt 模板（包含账务上下文、Widget schema 说明）
- 前端 `chat.js`：浮动头像 + 对话框 UI
- 验证：用户可通过对话让 AI 生成单个 Widget

### Phase 3：一键生成完整版面（2~3 天）

- 增强 prompt：支持「生成完整分析页面」的指令
- 布局规划：AI 输出多 Widget + 完整 layout 坐标
- 替换 vs 追加逻辑：对话上下文传递当前面板状态
- 验证：用户说「帮我生成一个完整的财务分析页面」，AI 一键生成 5~8 个 Widget 的完整版面

### Phase 4：打磨与优化（2~3 天）

- Widget 数据自动刷新（切换币种、新增流水后面板更新）
- 对话历史持久化（刷新后对话记录保留）
- 错误处理：LLM 超时、格式错误、数据查询失败的降级方案
- 深色模式适配
- 移动端响应式

---

## 6. 风险与缓解

| 风险 | 影响 | 缓解 |
|------|------|------|
| LLM 输出格式不稳定 | Widget 渲染失败 | 后端用 Pydantic 严格校验，格式错误时返回纯文本回复 |
| LLM 响应延迟 | 用户体验差 | 前端显示「AI 正在分析...」加载态；后端设置超时降级 |
| LLM 服务不可用 | 模块无法使用 | 保留手动添加 Widget 的能力，AI 只是增强而非必需 |
| Gridstack.js 引入风险 | 前端依赖增加 | Gridstack 是成熟库（8k+ stars），原生 JS 无框架依赖 |
| Widget 数据与现有页面重复 | 数据不一致 | 所有数据查询走同一套后端服务函数，不另建数据通路 |

---

## 7. 与现有架构的契合度

| 架构约定 | 本模块的遵守方式 |
|----------|-----------------|
| 三层模块化（核心层 / 个人模块层 / 扩展层） | ai_panel 属于扩展层，通过模块层的数据查询函数获取数据，不直接访问核心层 |
| 模块热插拔四道闸 | 完全遵循：后端摘路由、前端不渲染菜单、路由 guard 退回、设置标签消失 |
| 模块不自带 routers/ | 路由写在 `app/routers/ai_panel.py`，模块只含 domain/ 和 services/ |
| import-linter 禁止核心层依赖模块层 | ai_panel 作为模块层，可调用核心层原语，反向不允许 |
| Setting 三态语义 | `ai_panel_layout` 和 `ai_panel_widgets` 采用 None/[]/[...] 三态 |
| 前端视图注册表模式 | 在 `VIEW_RENDERERS` 和 `VIEWS` 中按既有模式注册 |
| 前端设置标签模式 | 在 `SETTINGS_TABS` 中按既有模式注册 |