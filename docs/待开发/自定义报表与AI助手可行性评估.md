# 自定义报表（BI 式卡片）与 AI 现场定制 · 可行性评估

> **状态：可行性评估 · 未实施**（本目录下的文档都不承诺与代码一致，动手前先跑一遍下面的判据）
>
> 评估对象两件事：
> ① 统计页 / 总览页的卡片，能否由用户**自定义添加**、**自定义布局**、**自定义图表类型**（"像 BI 一样"）；
> ② 能否再进一步，加一个 **AI 聊天窗口**，让 AI 对这个页面**现场定制**。
>
> **结论：两件都能做到，但不是同一个量级的事。**
> ① 属于「补一个**通用聚合层** + 一个**布局层**」—— 与现有架构同构，风险可控；
> ② 是在①之上加一层「**受约束的提案器**」—— 技术上不难，真正的门槛是**安全与隐私**，
> 且它有一个尚未实施的前置依赖（鉴权）。
>
> 一句话的判断：**"像 BI 一样"的 80% 是通用查询层，不是拖拽。拖拽是最容易的那部分。**

---

## 判据：怎么确认它还没落地

```bash
cd E:/python/LedgerArk
grep -rn "DashLayout\|dash_layouts" backend/app/db/models.py          # 无命中 = 布局还没落库
grep -rn "def pivot" backend/app/modules/personal/domain/analytics.py # 无命中 = 还没有通用交叉表
grep -rn "api/ai/" backend/app/routers/                               # 无命中 = 还没有 AI 接口
ls frontend/js/forms/widget.js                                        # 不存在 = 还没有卡片参数表单
grep -rn "draggable\|pointerdown" frontend/js frontend/css            # 无命中 = 还没做拖拽
```

---

## 一、结论速览

| 能力 | 现状 | 难度 | 关键代价 | 建议期次 |
| --- | :---: | :---: | --- | :---: |
| 卡片排序 / 显隐 / 宽度（布局自定义） | ❌ 写死 | 低 | 栅格改造 + 一个布局存储 | **P0** |
| 从卡片库挑卡片、填参数 | ❌ 写死 | 中 | 需要通用聚合接口（受控白名单） | P1 |
| 任选图表类型（折线 / 堆叠柱 / 表格…） | ❌ 只有 6 个固定画法 | 中 | 手写 3~4 个新 SVG 渲染器 | P1 |
| 任意「维度 × 度量 × 粒度」自由组合 | ❌ 一图一函数 | 中高 | 新增 `pivot()` 纯函数 + 口径一致性硬约束 | P1 |
| 自定义公式 / 自定义 SQL | ❌ | —— | **不做**：会立刻长出第二套口径 + 不可控注入面 | ✗ |
| 多套布局模板 / 分享链接 | ❌ | 低 | P0 的布局模型天然支持 | P2 |
| AI 问答（只读，"这个月哪花得多"） | ❌ | 低中 | LLM 接入 + 上下文包 | P3 |
| AI 提案一张卡片（点「应用」才落库） | ❌ | 中 | 结构化输出 + spec 校验 + 预览确认 | P3 |
| AI 直接改布局（自动落库） | ❌ | 中 | **不建议**：必须先有鉴权 | P4 / ✗ |

---

## 二、现状盘点：为什么现在做不到

### 2.1 卡片是硬编码的 HTML 字面量

- `frontend/js/views/stats.js::renderStats()` 里 4 张 KPI + 7 张卡片**全是字面量**：每张卡片的标题、`id`、
  以及"哪段数据画成哪张图"都写在函数体里（`$('#stat-trend').innerHTML = trendChartSVG(s.trend)`）。
- `frontend/js/views/dashboard.js::renderDashboard()` 同款（KPI 组 + 近 6 月收支 + 支出构成 + 账户结构 + 最近流水）。
- 布局靠 `class="grid grid-2"` 这种**固定栅格**：`css/style.css:251-256` 里
  `.grid-2/3/4 = repeat(N,1fr)` 加三档媒体查询（1100px / 680px 塌成 1 列）。
  **没有「第几列、跨几列」的概念**，全仓也没有任何 drag / resize 代码
  （grep `draggable|pointerdown|resize` 只命中 `core/modal.js` 的遮罩判定与 `.textarea{resize:vertical}`）。

> 所以「自定义布局」的第一步不是拖拽，而是**把卡片从字面量变成数据**。

### 2.2 图表：6 个手写 SVG 函数，一个函数一种形状

`frontend/js/ui/charts.js` 是唯一的画图出口，但它是**函数集合**，每个函数只认一种入参形状：

| 函数 | 画什么 | 入参形状 | 写死在哪 |
| --- | --- | --- | --- |
| `monthlyBarsSVG(months)` | 分组柱（收 / 支两色） | `[{label,income,expense}]` | 固定 520×180、固定两系列、固定读 `m.income/m.expense` |
| `trendChartSVG(rows)` | 同上（统计页版） | `[{ym,income,expense}]` | 固定 200 高、x 轴取 `ym.slice(5)` + "月" |
| `donutHTML(breakdown, kind, emptyText)` | 环形 + 图例 | `{total,segments[{key,amount,percent,color}]}` | 环心文案写死「支出合计」；图例名取自 `META.categories[kind]` |
| `groupStructureHTML(rows, netWorth)` | 横条 + 净资产合计行 | `[{name,amount,percent,color,accountCount}]` | 末尾强制追加「净资产」行 |
| `rankedBarsHTML(rows, emptyText)` | 排行横条 | `[{name,amount,percent,color}]` | 只显示金额，不显示笔数 |
| `currencyBarsHTML(rows)` | 币种横条 | `[{currency,amount,percent}]` | 固定读 `r.currency` |

全是 SVG **字符串拼接**，颜色走 CSS 变量（`var(--inc)` / `var(--exp)` / `var(--muted)`），
深浅主题自动跟随 —— 这是现有实现的优点，改造时应保留。

> 「自定义图表类型」= 需要**渲染器注册表** + 「数据形状 → 渲染器」的适配层；今天两者是硬绑的。

### 2.3 后端：聚合是「一图一函数」，没有通用交叉表

`backend/app/modules/personal/domain/analytics.py` 是唯一聚合出口，但它是**函数集合**而不是查询引擎：

| 函数 | 输出 | 支持的维度 / 度量 | 缺什么 |
| --- | --- | --- | --- |
| `summarize` | 区间收支汇总 + 汇兑 / 投资损益块 + 日均 | **无维度** | —— |
| `monthly_trend` | 月份 × {income, expense, net} | **只有月粒度**，只有收支两个度量 | 周 / 日 / 季；笔数 |
| `category_breakdown` | 分类 × {amount, percent} | `kind` 参数**支持 income / expense**（但调用处只传 expense） | 笔数；多维度交叉 |
| `ranked_breakdown` | 标签 / 对象 × amount | `resolve` 回调决定维度，调用处 `kind=expense, limit=10` | **不算笔数**；不支持账户维度 |
| `group_structure` | 分组 × 本位币余额 | `percent` 是**相对峰值**（不是相对合计，注意） | 流水口径（只有余额口径） |
| `currency_distribution` | 币种 × \|余额\| | 同上 | 流入 / 流出 |
| `account_structure` | 账户 × 余额（含 `balanceBase`） | 未归档的资产 / 负债叶子 | 流入 / 流出；按账户的时间序列 |
| `positions`（在 `services/positions.py`） | 标的 × 数量 / 成本 / 市值 / 未实现 / 已实现 | —— | —— |

- **改个调用处就能做**的：收入方向的环形、收入方向的排行、Top N 换值。
- **必须新增代码**的：按 **周 / 日 / 季**的时间趋势；**标签 × 月**、**账户 × 月**、**对象 × 月** 这类交叉表；
  把**笔数**当度量；按账户的**流入 / 流出**（而不是余额）；任意筛选组合
  （今天只有 `/api/stats?period=`，filters 只存在于 `/api/transactions`）。

> 结论：**「自由组合」的缺口在数据层，不在画图层。** 这也是为什么"加个图表库"解决不了这个问题。

### 2.4 没有布局存储

- 唯一存"界面偏好"的地方是 `settings` **单行表**（`theme` / `accent` / `wallpaper_*`），
  走 `GET/PATCH /api/settings`。**没有任何**与页面结构相关的表或列（14 张表的清单见 `backend/app/db/README.md`）。
- 加**新表**不用登记 `LIGHT_COLUMNS`（`create_all()` 会建）；给**已有表加列**必须登记
  `backend/app/db/engine.py::LIGHT_COLUMNS`，否则老库直接 `no such column`。
  这一条决定了 §3.4 两个方案的成本差。

### 2.5 没有 AI 接入，也没有鉴权

- 全仓无任何 LLM 相关代码或配置：`requirements.txt` 只有 fastapi / uvicorn / sqlalchemy / pydantic /
  pyyaml / psycopg / import-linter；`config.yaml` 里没有 `ai:` 段。
- **单用户、无鉴权**（`docs/待开发/用户管理与多账本架构设计.md` 尚未实施），且 `server.cors_origins: ["*"]`。
- 后端默认 `server.host: 127.0.0.1`（本机可接受），但一旦改成 `0.0.0.0` 就没有任何门。

> 所以 AI 功能**不是难在调模型**，而是「**一个能改页面的接口，在没有鉴权的系统里意味着什么**」。

---

## 三、目标设计：怎么做到

### 3.1 核心原则：卡片 = 一份 JSON（Widget Spec）

**把「哪段数据、画成什么、多大、放哪」变成数据，前端只负责照着画。**

```json
{
  "id": "w_8f3a1c",
  "type": "donut",
  "title": "本月支出构成",
  "size": { "span": 6, "height": 240 },
  "query": {
    "measure": "expense",
    "dimension": "category",
    "period": "month",
    "limit": 6,
    "sort": "desc"
  },
  "options": { "showLegend": true, "showTotal": true }
}
```

这一份 spec 同时是：**前端渲染的输入**、**后端聚合的入参**、**表单编辑的对象**、
**AI 的输出格式**、**导入导出的内容**。一处定义、五处使用 —— 与项目「契约层唯一」的风格一致，
也让 §四 的 AI 章节变得简单（AI 只是这个 spec 的另一个生产者）。

### 3.2 要落在哪几层（文件级）

```
后端
app/schemas/contracts.py                    WidgetSpec / WidgetQuery / DashLayoutIn（唯一定义）
app/modules/personal/domain/analytics.py    + pivot()（纯函数，不碰数据库）
app/services/dashboards.py      （新）      布局读写 + spec 校验 + 默认布局
app/routers/analytics.py        （新）      /api/analytics/pivot、/api/analytics/query
app/routers/dashboards.py       （新）      /api/dashboards（CRUD）
frontend
js/core/catalog.js              + WIDGET_TYPES（卡片类型目录，纯数据，与 VIEWS 同级）
js/ui/charts.js                 + 3~4 个渲染器 + renderWidget(spec, data) 分发器
js/views/stats.js / dashboard.js  从「画卡片」改成「渲染容器 + 遍历 layout」
js/forms/widget.js              （新）      卡片参数表单（与 forms/account.js 同款）
js/core/store.js                + 布局状态与 setter（会动 check_doc_counts，见 §6）
js/actions.js                   + 卡片动作（添加 / 编辑 / 隐藏 / 删除 / 上移 / 下移 / 宽度）
css/style.css                   + 12 栅格 + 卡片壳样式
```

依赖方向不破：`views → forms → ui → core` 不变，新文件都在既有层里。

### 3.3 布局模型与栅格

- **12 列栅格**：`grid-template-columns: repeat(12, 1fr)`，卡片 `grid-column: span N`。
  现有 `.grid-2`(span 6) / `.grid-3`(span 4) / `.grid-4`(span 3) 都能被它表达
  → **改造是加法，不是重写**。
- **媒体查询保留**（1100px / 680px 统一塌成 1 列）。规则定死：
  **宽度是建议值，塌陷由 CSS 决定** —— 自定义布局在窄屏必须能塌，否则手机上必然错位。
- 交互分两级：
  - **P0 必做（零风险）**：卡片头部「⋯」菜单 → 上移 / 下移 / 宽度（⅓ ½ ⅔ 全宽）/ 隐藏 / 删除，
    外加「+ 添加卡片」从卡片库挑选。
  - **P1 增强**：pointer events 拖拽排序 + 拖右下角改高度。**不引入任何库** ——
    HTML5 drag&drop 在触摸屏不可靠，手写 pointer events + `setPointerCapture` 约 120 行即可。
- **e2e 点不动拖拽**（`frontend/tests/e2e_test.py` 只能点按钮）→
  **所有能力都必须有按钮路径，拖拽只能是加速器**。这条直接决定 P0 先不做拖拽。

### 3.4 布局存哪：两个方案

| | 方案 A：`settings` 加一列 JSON | **方案 B：新表 `dash_layouts`（推荐）** |
| --- | --- | --- |
| 改动量 | 极小（模型 1 行 + `LIGHT_COLUMNS` 1 行 + schemas / serializers 各一处） | 中（新模型 + 新仓储 + 新 router） |
| 老库兼容 | **必须**登记 `LIGHT_COLUMNS`，漏了就是 `no such column` | 不用登记，`create_all()` 建新表 |
| 多套布局 / 模板 | 靠 JSON 里自己分层，越写越像"在表里存表" | 天然一行一套，`is_default` 指定默认 |
| 未来多账本 / 多用户 | **必然迁移** | 加一列 `ledger_id` 即可 |
| 计数联动 | 表数不变 | **14 → 15**（要改断言，见 §6） |

**推荐 B。** 理由：这个项目的既定方向是多账本 / 多用户（已有一篇未实施的规划稿），
A 省下的那点改动会被一次**数据搬迁**吃掉，而搬迁比一次建表贵得多。

表设计（草案）：

```
dash_layouts
  id          StrId("dl_")     主键
  view        String(16)       'stats' | 'dashboard'
  name        String(32)       '默认' / '极简月报'
  is_default  Boolean          同一 view 下最多一个
  sort        Integer
  config      JSON             { "cards": [ WidgetSpec, ... ] }
```

> `config` 用 JSON 列**不违反**「多值关系用关联表」那条约定：那条约束针对的是「一笔流水有多个标签」
> 这类**关系**；这里是「一个布局有一串**有序**卡片」，本就是一个文档。先例：`accounts.meta_data`。

### 3.5 通用聚合接口（这一节决定整个功能的成败）

```
GET  /api/analytics/pivot?measure=&dimension=&bucket=&period=&from=&to=&limit=&sort=
POST /api/analytics/query                      # 批量：一次画完整页
     { "widgets": [ {"id":"w_1","query":{...}}, ... ] }
  →  { "data": { "w_1": {series…} }, "errors": { "w_2": "不支持的组合" } }
```

**只允许枚举，绝不允许表达式** —— 维度 × 度量矩阵：

| dimension | 可用 measure | 备注 |
| --- | --- | --- |
| `category` | expense / income / net / count | 分类即账户（income / expense 科目），`category_breakdown` 已支持 kind 切换 |
| `tag` | expense / income / amount / count | 多值：一笔多标签会在每个标签下各计一次（与现状一致，卡片上要标注） |
| `party` | 同上 | —— |
| `account` | expense / income / count / balance / flow | `balance` 必须走 `services/balances` 的估值出口 |
| `group` | balance / count | —— |
| `currency` | balance / flow | —— |
| `instrument` | marketValue / cost / qty / pnl | **数量不能与金额同列**（见下面硬约束 3） |
| `time` | 任意 measure | 用 `bucket=day\|week\|month\|quarter\|year` 展开 |
| `type` | count / amount | 转账 / 买卖不是收支，默认排除，需显式 `includeTransfer` |

出参**只有一种形状**（前端一个适配器就能喂所有渲染器）：

```json
{ "spec": { … },
  "range": { "from": "2026-09-01", "to": "2026-09-16" },
  "series": [ { "key": "food", "label": "🍜 餐饮", "amount": 1234.5, "count": 18, "percent": 31.2 } ],
  "meta": { "total": 3957.1, "unit": "CNY", "bucket": null, "estimated": false } }
```

**五条硬约束**（写在这里是为了不让后来人踩）：

1. **口径只有一个出口。** `pivot` 必须**调用**既有的 `summarize` / `category_breakdown` /
   `ranked_breakdown` / `group_structure`，或至少共用同一批底层（`base_amount` + `rate_micro`），
   **不许**再写一套 `sum(amount for tx in …)`。
   这个项目已经为「两个出口」付过两次代价（汇率、取价），后端架构文档里那条写得很直白：
   「与第 6 条是同一类红线」。
2. **估值只走 `services/balances`。** 卡片上的"账户余额 / 市值"必须来自
   `valuation_price_map()` / `account_values()`，前端一个乘法都不写。
3. **数量与金额不同维。** 持仓类卡片必须先估值再求和 —— 直接求和会把「1000 股」和「1000 元」加在一起，
   **不报错、但结果全错**。
4. **转账 / 买卖不进收支**（`analytics.summarize` 的既有口径）。卡片若允许把 transfer 算进来，
   必须是一个显式开关并在标题上体现，不能默认混入。
5. **金额一律折本位币**，`unit` 随出参下发，前端只做 `fmtBase`，不自己折。

**批量接口是必要条件，不是优化项。** 今天的 `/api/stats` 一次调用会
`repos.transactions.list()`（全表）+ `_rate_map()` + `_balances()`；
若 12 张卡片各发一次请求，就是 12 次全表读 + 12 次估值。
个人账本（几千到几万行）尚可忍受，但这是**纯粹可避免的浪费**，且会随账本增长放大。
批量接口在一次请求内复用同一份 `transactions` / `rates` / `balances` 即可
（把 `build_stats` 里的取数提出来做一次）。

> ⚠️ **这次改造最容易引入的退化**：卡片化之后把「一页一次请求」变成「一卡一次请求」。

### 3.6 图表类型：手写扩展 vs 引入图表库

| | 手写 SVG（推荐） | 引入 ECharts 等 |
| --- | --- | --- |
| 体积 | 0 | ~1MB（未压缩） |
| 主题 | 直接用现有 CSS 变量，深浅自动跟随 | canvas 需 `getComputedStyle` 解析，切主题要手动重绘 |
| 与现有代码 | 同一个文件、同一种写法 | 并存两套画图方式 |
| 能力 | 折线 / 堆叠柱 / 表格 / 进度都能手写，tooltip 用 CSS + `title` 做最简版 | 开箱全有（缩放、联动、tooltip） |
| 与项目纪律 | 一致（零依赖、零构建） | 断一条 |

> ⚠️ 若将来真要引库：**必须放在 `frontend/vendor/`，不能放 `frontend/js/` 下** ——
> `check_doc_counts.py` 的「前端 js 模块数」是数 `frontend/js/**/*.js` 的文件个数，
> 丢一个 1MB 的 `echarts.min.js` 进去会直接把「42 个模块」这条断言顶掉。

**建议**：先手写补 4 个（`lineChartSVG` / `stackedBarsSVG` / `tableHTML` / `progressHTML`），
覆盖 90% 的记账场景。现有 6 个渲染器不废弃 —— 它们本来就只差一层"参数化"。

---

## 四、AI 助手：能做，但要换个问法

### 4.1 不是"AI 能不能改页面"，而是"AI 改了之后谁负责"

技术上没有障碍：一个 LLM + 一个能落库的 spec = 能改页面。真正要定的是**权限与责任**。
推荐这条**不可动摇的原则**：

> **AI 是另一个客户端，不是另一个后端。**
> 它只能产出 §3.1 那份 JSON（或一段文字建议），写入永远由用户点击后经**与手工编辑完全相同**的接口完成。

由此派生四条：

1. **AI 不拥有独立的写接口** —— 不需要 `/api/ai/apply`，前端拿到建议后调 `/api/dashboards` 的普通接口。
2. **AI 的输出必须过同一套校验** —— 同一个 `WidgetSpec` Pydantic 模型 + 同一份白名单（§3.5 的表）。
   校验失败 → 重试一次 → 仍失败则降级为"只给文字建议"。
3. **AI 永不生成可执行的 HTML / JS / SQL**。所有 AI 产出的文本（标题、说明、回复）过
   `escapeHtml` 再插 DOM（现有代码惯例如此，照做即可）。
4. **预览 → 确认 → 应用**三步不可省；应用后保留"撤销上一次"（前端一个栈就够，落库走普通接口）。

### 4.2 三种形态，按顺序上

| 形态 | 能力 | 风险 | 建议 |
| --- | --- | :---: | --- |
| ① 只读问答 | "这个月哪花得多" —— 后端取数，AI 只组织语言 | 低 | **P3 第一个做** |
| ② 提案卡片 | "加一张按标签的支出排行" → 返回 spec → 预览 → 用户点应用 | 中 | P3 |
| ③ 直接改布局（自动落库） | "把这张图换到左边" | 高 | **不做**，或有了鉴权之后再作为可选开关 |

注意 ① 也要给 AI 一点"目录知识"（有哪些分类 / 标签 / 账户），否则它只会说空话。
**给目录，不给金额**是 ① 的默认档。

### 4.3 上下文包（给模型的输入 = 隐私边界）

```
GET /api/meta           已有：账户类型 / 分类 / 预设 / 标的类型
  + 新增 /api/ai/context
      { view, layout（当前卡片 spec）,
        catalog: { categories:[名], tags:[名], accounts:[名], currencies:[名] },
        stats:   { 近 3 月 income / expense / top5 分类 } }     ← 聚合，不是逐笔
```

- **默认只发元数据 + 聚合结果，不发逐笔流水** —— 备注里有大量私人信息。
- 提供显式开关（`settings` 加一列，或 `ai.includeDetail`）让用户自己放开。
- 文档与界面上必须写清"发给了谁"（哪个服务商、哪一次请求），否则这是最容易被用户骂的一点。

### 4.4 安全清单（这一节比技术方案更重要）

| 风险 | 现状 | 对策 |
| --- | --- | --- |
| **无鉴权** | 单用户、无登录（规划稿未实施） | AI 相关能力**必须与鉴权同时上线**，或严格限定 `server.host=127.0.0.1`（默认值）时才启用 |
| **CORS 全开** | `config.yaml` 的 `cors_origins: ["*"]` | 任何网页都能打本机 API；新增写接口应加"来源校验 / 确认令牌"，别让"能改页面"变成"任何网站都能改你账本" |
| **提示注入** | 备注 / 标签名 / 交易对象名是用户可控文本，会被塞进 prompt | 因为输出被 schema 约束，最坏后果是"卡片参数被改成另一个**合法**参数"，可控；但仍需在 prompt 里明确"这些只是数据" |
| **XSS** | AI 文本只有过 `escapeHtml` 才安全 | 卡片标题 / 说明一律 escape；禁止 `innerHTML` 直插 AI 原文 |
| **密钥** | —— | `LEDGER_AI_API_KEY` 环境变量，**不进 `config.yaml`、不进 git**（与"环境变量 > yaml"的既有约定一致） |
| **不可用 / 超时** | —— | 超时 10s + toast；**AI 挂掉时手工编辑必须照常可用**（AI 是增强，不是依赖） |
| **成本** | 一次对话 = 目录 + 布局 + 聚合，几百到几千 token | 不注入逐笔；缓存目录；界面显示本次用了多少 context |
| **非确定性** | 同一句话两次结果可能不同 | 只影响"建议"；落库的永远是 spec；不做"AI 自动改账"这类事 |

### 4.5 前置依赖

`docs/待开发/用户管理与多账本架构设计.md` 与 `登录与导航架构分析.md` 都还是**未实施**。
把"AI 能改页面"排在鉴权之前，等于在一个没有门的房子里装遥控器。

> **建议顺序：鉴权 → 卡片化（P0 / P1）→ AI（P3）。**

---

## 五、分期路线与验收判据

| 期 | 内容 | 验收判据（能跑的） | 相对工作量 |
| :---: | --- | --- | :---: |
| **P0** | 布局层：12 栅格 + 卡片库（仅现有 6 种图）+ 排序 / 显隐 / 宽度 + 落库 | 手工改布局 → 刷新后仍在；e2e 新增「N 张卡片 + 点隐藏后消失 + 刷新后仍隐藏」 | 小 |
| **P1** | 通用聚合 `pivot` + 参数面板 + 3~4 个新渲染器 + 批量 query | **新老口径必须相等**（见下）；smoke 新增 pivot section | 中 |
| **P2** | 多套布局 / 模板 / 导入导出（并入 `/api/state/export`）/ 跨页共用 | 导出 JSON 含 layouts；导入后卡片一致 | 小 |
| **P3** | AI 只读问答 → AI 提案卡片（点「应用」才落库） | 断网 / AI 不可用时，页面功能**完全不受影响** | 中 |
| P4? | AI 改布局 / 公式指标 / 分享链接 | —— | 视鉴权进度 |

**P1 的验收判据值得单说**：「新老口径必须相等」是这个项目最该被断言的东西：

```python
# smoke_test.py 建议新增
pivot = api("GET", f"/api/analytics/pivot?measure=expense&dimension=none&period=month")
stats = api("GET", "/api/stats?period=month")
assert_ok(abs(pivot["meta"]["total"] - stats["summary"]["expense"]) < 0.01,
          "pivot 与 /api/stats 的支出合计必须一分不差")
```

这条断言能挡住未来 90% 的口径漂移 —— 这个项目已经因为"两个出口"吃过两次亏
（汇率的回退是静默的；取价散在 5 处时"标的没配价按 1 估值"也是静默的）。

---

## 六、计数联动清单（本项目特有，漏一项就红）

`backend/tests/check_doc_counts.py` 把「文档里写死的数字」与「代码事实」**两端都钉死**了。
这次改造会动其中 **9 项**：

| 断言项 | 现值 | 改造后 | 必须同步的文件 |
| --- | :---: | --- | --- |
| 数据表数 | 14 | **15**（新增 `dash_layouts`） | `backend/app/db/README.md` + 脚本 `expected` |
| 仓储数 | 13 | **14**（新增 `DashboardRepository`） | `backend/app/repositories/README.md` + 脚本 |
| 接口路径 / 操作数 | 56 / 81 | +3~5 / +5~8（pivot、query、dashboards CRUD、ai） | `backend/app/routers/README.md` + 脚本（**只能实测，不要推算**） |
| 后端冒烟断言数 | 651 | 增加新 section | `backend/tests/README.md` + 脚本 |
| 前端 e2e 断言数 | 165 | 增加卡片相关断言 | `frontend/README.md` + 脚本 |
| 前端 js 模块数 | 42 | 42 + 新增文件 | **三处**：`frontend/README.md`、`docs/README.md`、`docs/说明文档/前端架构.md` + 脚本 |
| 动作表条目数 | 65 | +卡片动作 7 条左右 | 根 `README.md`、`frontend/README.md` + 脚本 |
| store 可变全局 / 容器 / setter | 22 / 8 / 20 | 布局状态 +1 全局、+1 容器、+1 setter | `frontend/README.md` + 脚本 |
| `docs/说明文档/前端架构.md` 的模块树 | —— | 新增 `forms/widget.js` 等 | 那份文档的树 + `frontend/README.md`（它以后者为准） |

另外三条照旧：

> ⚠️ **写这份评估时的实测提醒**：`check_doc_counts.py` 当前是 **通过 27 / 失败 11** ——
> 失败全在「代码事实」那一端（文档与脚本仍写着旧值），说明工作区里有一批**未提交的改动**
> 动了计数却没同步：前端 js 模块实测 43（文档 42）、动作表实测 69（文档 65）、
> store 全局实测 24（文档 22）、容器实测 7（文档 8）、setter 实测 22（文档 20）、
> OpenAPI 实测 **57 / 82**（文档 56 / 81）。
> 也就是说上表的「现值」是**文档侧的基线**，不是工作区的真实值。动手前请先按项目规矩
> 「先改脚本 `expected`，再同步文档」把基线拉齐，否则你这轮改造会混进**别人的漂移**里，分不清是哪一笔。
> 复核命令：`cd backend && python tests/check_doc_counts.py`。

1. 新增 router 文件**必须**去 `app/main.py` 的 `include_router` 登记（漏了接口静默消失）；
   `taxonomy.py` / `settings_stats.py` 是**多 router 模块**（5 个 / 3 个），最容易漏。
2. 若走方案 A（`settings` 加列）：**必须**登记 `db/engine.py::LIGHT_COLUMNS`，否则老库 `no such column`。
3. 新增 `data-act` 必须在 `actions.js` 的动作表里有对应项 ——
   `frontend/tests/e2e_test.py` §0 的静态校验会直接报错（这是好事）。

---

## 七、风险与「明确不做」

### 7.1 风险（按严重度）

| # | 风险 | 为什么危险 | 对策 |
| :---: | --- | --- | --- |
| 1 | **口径漂移** | 新聚合与 `/api/stats` 分叉 → 同一笔钱两个数，**且不报错** | 只复用现有出口 + §5 的"新老相等"断言 |
| 2 | **N 次请求退化** | 卡片化后一卡一请求，全表读 × N | 批量 `POST /api/analytics/query` |
| 3 | **移动端塌陷** | 自定义宽度在窄屏错位 | 媒体查询统一塌成 1 列；宽度只作建议 |
| 4 | **AI 的权限面** | 无鉴权 + CORS 全开，"能改页面"可能变成"任何网站能改" | AI 不开写权限；鉴权先行 |
| 5 | **文档 / 计数腐烂** | §6 那 9 项漏一个，`check_doc_counts` 立刻红 | 这其实是好事 —— 它是自动化的守卫 |
| 6 | **拖拽的测试盲区** | e2e 点不动拖拽 | 所有能力都要有按钮路径 |

### 7.2 明确不做（与 `docs/说明文档/前端架构.md`「明确不做的事」同一风格）

| 不做 | 理由 |
| --- | --- |
| 引入 Vue / React | 前端是纯渲染层，卡片化用现有 ESM + 模板字符串足够；引入框架 = 重写 |
| 引入构建工具（Vite / webpack） | 零构建是本项目真实优势，改完刷新即生效 |
| 自定义公式 / 自定义 SQL / 表达式 | 会立刻长出第二套口径，且是不可控的注入面。要新指标就加一个白名单度量 |
| 前端算余额 / 算聚合 / 折汇率 | 违反「业务逻辑只在后端」与「唯一出口」 |
| AI 生成 HTML / JS / SQL | 同上；AI 只产出受约束的 spec |
| AI 自动落库改布局（无鉴权时） | 权限面不可接受 |
| 引入 ECharts（暂） | ~1MB 体积 + 主题机制冲突；手写 4 个渲染器已覆盖 90% |

---

## 八、需要拍板的四个点

| # | 问题 | 建议 |
| :---: | --- | --- |
| 1 | 布局存 **A（settings 加列）** 还是 **B（新表）**？ | **B** —— 未来的多账本 / 多用户迁移成本更高 |
| 2 | 卡片化范围：只做**统计页**，还是**总览页一起**？ | **一起做，共用一套容器** —— 否则同一套代码要写两遍 |
| 3 | 图表：坚持**手写 SVG**，还是**引入图表库**？ | **手写**，先补折线 / 堆叠 / 表格 / 进度 4 个 |
| 4 | AI 的排期：与**鉴权**一起做，还是先做**本地只读问答 + 手工卡片**？ | **后者先跑通**，AI 提案放到最后 |
