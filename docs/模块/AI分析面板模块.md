# AI 分析面板模块 · `modules/ai_panel`

> 自然语言对话 ⇒ LLM 输出 **Widget 描述（JSON）** ⇒ 前端按**有限枚举**渲染 ⇒ 用户拖拽缩放排版。
>
> **AI 不生成代码，只在有限枚举里做选择** —— 这是整个模块能安全存在的前提。
>
> 可关停模块。关掉后：侧栏「AI 分析」入口与设置页「模块管理」里它的设置齿轮、
> 以及任何页面右下角的全局悬浮聊天入口一并消失，
> 老链接 `#/ai_panel/**` 回退到总览；**已保存的面板布局与 Widget 配置全部保留**，
> 重新启用后原样恢复。

---

## 目录

- [一、定位与边界](#一定位与边界)
- [二、目录结构](#二目录结构)
- [三、数据流：五步](#三数据流五步)
- [四、四个实现要点](#四四个实现要点)
  - [4.1 取数靠「协议 + 注入」—— 本模块存在的原因](#41-取数靠协议--注入本模块存在的原因)
  - [4.2 Widget 协议：有限枚举 + JSON 容错](#42-widget-协议有限枚举--json-容错)
  - [4.3 Prompt 模板](#43-prompt-模板)
  - [4.4 出网代理策略（踩坑记录）](#44-出网代理策略踩坑记录)
- [五、组件 id 自愈：一个「点了没反应」的经典形态](#五组件-id-自愈一个点了没反应的经典形态)
- [六、接口](#六接口)
- [七、前端实现](#七前端实现)
- [八、实测基线](#八实测基线)

---

<a name="一定位与边界"></a>
## 一、定位与边界

### 定位

它是 `personal` / `investment` / `installment` / `depreciation` / `recurring` / `todo` / `wardrobe` / `assets` 的**兄弟**，不是谁的子包 ——
功能模块之间**不许互相 `import`**（`setup.cfg` 的 `modules-no-cross` 契约，
见 [../架构/模块化架构.md](../架构/模块化架构.md) §6.2）。

**这一条对本模块尤其关键**，理由见 [§4.1](#41-取数靠协议--注入本模块存在的原因)。

### 职责边界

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
- ❌ **不读库取凭据** —— `llm.py` 三个凭据都是**显式入参**，由路由层从 `settings` 表取出来传进去
- ❌ **不自带 `routers/`** —— 接口写在核心 `app/routers/ai_panel.py`

> 「不生成代码」这条是**安全边界**，不是能力限制。LLM 的输出被
> `validate_widget()` 逐项校验，非法 widget 直接被丢弃；渲染端是前端写死的 6 个函数。
> 也就是说，**AI 输出的自由度等于那 6 个枚举值的自由度**。

---

<a name="二目录结构"></a>
## 二、目录结构

```text
modules/ai_panel/                    # 7 个 py / 586 行
├── __init__.py                      #   0 行
├── README.md                        # 288 行 · 层 README（模块层最长）
│
├── domain/                          # 纯函数，零 IO
│   ├── __init__.py                  #   0 行
│   ├── prompts.py                   # 126 行 · Prompt 模板
│   └── widget_schema.py             # 172 行 · Widget 协议 + JSON 容错解析
│
└── services/
    ├── __init__.py                  #   0 行
    ├── intent.py                    #  51 行 · 意图解析（协议 + 注入）
    └── llm.py                       # 237 行 · LLM 调用封装 + 出网代理策略
```

| 文件 | 关键符号 | 职责 |
| --- | --- | --- |
| `domain/prompts.py` | `build_chat_prompt(...)` / `SYSTEM_PROMPT` / `_widget_schema_desc()` | 把 Widget Schema 渲染成提示词 |
| `domain/widget_schema.py` | **`WIDGET_TYPES`**（6 类注册表）/ `validate_widget()` / `strip_json_fences()` / `parse_llm_json()` | 协议定义 + 校验 + 容错解析 |
| `services/intent.py` | **`DataResolver`（Protocol）** / `resolve_widget_data(resolver, widget)` | 声明数据需求，取数靠注入 |
| `services/llm.py` | `call_llm()` / `LLMError` / `trust_env_for()` / `_is_local_endpoint()` / `_connect_error()` / `DEFAULT_BASE_URL` / `DEFAULT_MODEL` / `TRUST_ENV_FORCE`… | LLM 调用 + 出网策略 |

---

<a name="三数据流五步"></a>
## 三、数据流：五步

```text
① 用户输入自然语言
        ↓
② routers/ai_panel.py::chat  ── 读 settings 取凭据 → services/llm.py::call_llm
        ↓
③ domain/prompts.py::build_chat_prompt  （带上 current_widgets 做去重）
        ↓
④ LLM 返回 { reply, widgets }  ── domain/widget_schema.py::parse_llm_json（容错解析）
        ↓                      └─ validate_widget（逐项校验，非法则丢弃）
⑤ services/intent.py::resolve_widget_data(resolver, widget)
        ↓
⑥ router 层的 _PersonalDataResolver 真正取数（import 个人模块）
        ↓
⑦ 返回前端 → widgets/*.js 按 widgetType 渲染
```

**注意 ⑤⑥ 的分界**：模块层只说「我要什么数据」，router 层才去拿。
加新指标时改的是 **router 那侧的实现**，不是 `intent.py`。

---

<a name="四四个实现要点"></a>
## 四、四个实现要点

<a name="41-取数靠协议--注入本模块存在的原因"></a>
### 4.1 取数靠「协议 + 注入」—— 本模块存在的原因

它是 `modules-no-cross` 那条契约**最典型的受益者**。

`intent.py` 需要个人模块的统计数据（仪表盘、分类占比、流水列表…）。
如果直接 `from ...modules.personal...`，`modules-no-cross` 立刻报错。

所以设计成**协议 + 注入**：

```python
class DataResolver(Protocol):
    def resolve_metric(self, metric: str) -> dict[str, Any]: ...
    def resolve_data_source(self, data_source: str, widget: dict[str, Any]) -> Any: ...

def resolve_widget_data(resolver: DataResolver, widget: dict[str, Any]) -> dict[str, Any]:
    """解析 widget 中的数据查询意图，填充真实数据。"""
    wtype = widget.get("widgetType")
    result = dict(widget)
    if wtype == "kpi_card":
        metric = widget.get("metric")
        if metric:
            result["data"] = resolver.resolve_metric(metric)
    elif wtype in ("bar_chart", "donut_chart", "trend_chart", "data_table"):
        data_source = widget.get("data_source")
        if data_source:
            result["data"] = resolver.resolve_data_source(data_source, widget)
    return result
```

真正的取数由 `routers/ai_panel.py::_PersonalDataResolver` 实现 —— router 层**可以自由
import 任何模块**（它不在 `modules-no-cross` 的管辖范围内）。

这个模式的好处：

| | 说明 |
| --- | --- |
| 模块层保持零依赖 | `ai_panel` 不 import 任何功能模块，契约绿灯 |
| 加指标只改一处 | 改 `_PersonalDataResolver`，不动 `intent.py`（协议不变） |
| 可测试 | 传一个假 resolver 就能单测 `resolve_widget_data`，不必建库 |

> **这不是为了「解耦」而解耦** —— 是那条契约逼出来的。约束先落地，形态后长出来。
> 本项目里凡是「模块需要另一个模块的数据」的地方，最后都长成了协议 + 注入。

<a name="42-widget-协议有限枚举--json-容错"></a>
### 4.2 Widget 协议：有限枚举 + JSON 容错

`WIDGET_TYPES` 是整个 AI 输出的**唯一合法空间**，六类：

| `widgetType` | 必填 | 可选 | 枚举值 |
| --- | --- | --- | --- |
| `kpi_card` | `title` / `metric` | `subtitle` / `trend` / `color` | metrics：`net_worth` / `month_income` / `month_expense` / `account_count` / `savings_rate` / `total_assets` / `total_liabilities` |
| `bar_chart` | `title` / `data_source` | `time_range` / `group_by` | data_sources：`monthly_income_expense` / `category_breakdown` / `account_balance` |
| `trend_chart` | `title` / `data_source` | `time_range` | data_sources：`net_worth_trend` / `expense_trend` / `income_trend` |
| `donut_chart` | `title` / `data_source` | `time_range` | data_sources：`expense_by_category` / `asset_structure` / `income_by_category` |
| `data_table` | `title` / `data_source` | `columns` / `limit` / `sort_by` / `time_range` | data_sources：`recent_transactions` / `account_list` / `installment_schedule` |
| `text_summary` | `title` / `content` | — | — |

`time_range` 的可选值统一是 `30d` / `90d` / `6m` / `1y` / `all`（默认 `6m`）。

`validate_widget(widget)` 返回**错误列表**（空 = 合法）：缺 `widgetType`、未知类型、
缺必填字段、`metric` / `data_source` 不在枚举内 —— 四类都报出来，由调用方决定丢弃还是报错。

#### JSON 容错：LLM 的输出一定会脏

`strip_json_fences(raw)` 处理两种真实发生过的污染：

1. **Markdown 围栏** —— LLM 经常返回：
   ```` ```json\n{ "reply": "...", "widgets": [...] }\n``` ````
2. **JSON 前后的解释性文字** —— 「这是分析结果：」…「希望对你有帮助。」

处理顺序：先正则提取 ` ```json ``` ` 围栏内容；没有围栏时取**首个 `{` 到最后一个 `}`** 之间的内容。

`parse_llm_json(raw)` 在此基础上**二次尝试**：`json.loads` 失败时用
`ast.literal_eval` 再试一次（兜单引号、尾随逗号这类 Python 也能吃的语法）。
两次都失败才返回 `None`。

> **为什么值得写这三层容错**：LLM 输出 JSON 的失败模式**不是随机的**，而是固定的几类
> （围栏、前后废话、引号风格）。所以针对这几类做确定性预处理，
> 比让前端去 try-catch 可靠得多 —— 脏数据在**服务端**就被洗干净了。

<a name="43-prompt-模板"></a>
### 4.3 Prompt 模板

`domain/prompts.py` 的三个设计要点（写在文件 docstring 里）：

| 要点 | 做法 |
| --- | --- |
| **上下文状态同步** | 提示词明确要求 LLM 检查 `current_widgets`：若已存在**相同类型 + 相同数据源**的组件，**优先提示用户而非重复生成** |
| **结构化 JSON 输出** | 要求返回 `{ reply, widgets }`，每个组件含 `widgetType` / `title` / `data_source` 或 `metric` / `layout` |
| **有限枚举约束** | `widgetType` / `metric` / `data_source` 全是枚举值，LLM 只需从中选，**不能凭空创造新类型** |

`_widget_schema_desc()` 从 `WIDGET_TYPES` **自动生成** schema 文字描述塞进 prompt ——
**枚举是唯一事实源，prompt 里的描述是从它派生的**。加一个 widget 类型只需改
`WIDGET_TYPES` 一处，prompt 自动跟着变。

> 这一点与折旧的「两份判断必然分叉」是同一个教训的反面：
> **单一事实源 + 自动派生** 能让两份本该一致的东西永远一致。

<a name="44-出网代理策略踩坑记录"></a>
### 4.4 出网代理策略（踩坑记录）

> 🚨 **这一节是踩出来的，别顺手删。**

`httpx` 默认 `trust_env=True`，会把环境里的 `HTTP_PROXY` / `HTTPS_PROXY` 应用到
**所有**请求上，**包括本机回环和局域网地址**（httpx **不做** RFC1918 豁免）。

桌面端 / 沙箱常把 `HTTP_PROXY` 设成**回环端口上的一个短命代理**。后端进程一旦继承它，
连「就在同一个网段、`nc` 一下明明通」的模型网关时也会被绕进那个代理 ⇒
代理不在 / 转发不了 ⇒ `httpx.ConnectError` ⇒ 用户看到「AI 服务连接失败：ConnectError」。

**症状最坑的地方**：设置页里的地址、端口、Key 全是对的，怎么查配置都没问题 ——
错的根本不在配置里，而在**进程继承到的环境变量**上。

所以判定**不看凭据，看目标地址**：

```python
def trust_env_for(base_url: str) -> bool:
    forced = (os.getenv("LEDGER_LLM_TRUST_ENV") or "").strip().lower()
    if forced in ("1", "true", "yes", "on"):
        return True
    return not _is_local_endpoint(base_url)
```

`_is_local_endpoint()` 的判定：

| host 形态 | 判定 |
| --- | --- |
| `localhost` / `*.localhost` / `*.local` | 本机 ⇒ **直连** |
| IPv4 / IPv6 字面量 | `is_loopback` / `is_private` / `is_link_local` ⇒ **直连** |
| **其它域名一律算公网** | 采信环境代理 |

> 📌 「域名一律算公网」是有意的：自建网关挂域名很常见。宁可多走一次代理
> （公网地址走代理通常是对的），也不要对着一台 clearly-internal 的域名硬连。

公网端点（`api.openai.com` 这类）照旧采信环境代理 —— 国内访问境外 API 常常正需要它。
要让内网端点也走代理（反向代理 / 隧道场景），置 `LEDGER_LLM_TRUST_ENV=1`。

#### 错误文案要「指得出方向」

`_connect_error(base_url, exc)` 把 httpx 的传输层异常翻译成 `LLMError`：

- 只回 `scheme://host:port`，**不带 path / query** —— 这个字符串会原样贴进对话回复，
  而 `base_url` 有把 key 写在 query 里的用法（`?api-key=…`）；
- 按「走代理 / 直连」给**不同的排查提示**：

| 情形 | 提示 |
| --- | --- |
| 走代理 | 「环境里配了 HTTP(S)_PROXY，可能被它拦下，或该代理已经失效」 |
| 直连 | 「这是直连，请确认该地址在本机可访问（同网段的模型服务要已启动、端口未被防火墙拦）」 |

> 这类异常原先会落到 `routers/ai_panel.py` 的 `except Exception` 兜底，用户只看到
> 「AI 服务连接失败：ConnectError」—— **没有地址、没有原因**，连「配置错了」还是
> 「网络不通」都分不出来。带上地址和方向提示，才够用户自己往下走一步。

#### 凭据三级回落，各回落各的

`_resolve()` 把「设置页 → 环境变量 → 内置默认」拍平成 `(api_key, base_url, model)`：

| 优先级 | 来源 | openai | local |
| --- | --- | --- | --- |
| 1 | 设置页「AI 分析」标签（本模块**不读库**，由路由层取出传入） | — | — |
| 2 | 环境变量 | `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | `LOCAL_LLM_API_KEY` / `LOCAL_LLM_BASE_URL` / `LOCAL_LLM_MODEL` |
| 3 | 内置默认 | `https://api.openai.com/v1` / `gpt-4o-mini` | `http://127.0.0.1:11434/v1` / `qwen2.5` |

**三项各回落各的，不要求整组一起配**：用户可以只在设置页改 `base_url`（走代理），
而 `api_key` 仍从环境变量来。

三个实现细节：

| 细节 | 为什么 |
| --- | --- |
| 空串一律当「没配」 | 设置页清空输入框时服务层已归一成 NULL，但环境变量侧仍可能是空串（`OPENAI_API_KEY=""`）。只在 `os.getenv` 后判 falsy **一处**收口，比让调用方各自小心可靠 |
| `base_url` 去掉尾斜杠 | 拼的是 `f"{base_url}/chat/completions"`，用户从地址栏复制常带尾斜杠 → `//chat/completions`：多数网关忍了，**少数 404** |
| `local` 的 key **可选** | Ollama 不校验 `Authorization`，但 vLLM / one-api 默认要。**「有就带上、没有就不带」** —— 恒发一个空 Bearer 会被某些网关判成鉴权失败，而用户明明是匿名可用的 |

`openai` provider 缺 key 时报的是**指路的**文案：「请在「设置 → AI 分析」里填写并保存，
或设置 OPENAI_API_KEY 环境变量」—— 用户看到「未设置」得知道**去哪儿设**。

---

<a name="五组件-id-自愈一个点了没反应的经典形态"></a>
## 五、组件 id 自愈：一个「点了没反应」的经典形态

`routers/ai_panel.py::_ensure_widget_ids(panels)` 给组件池里缺 `id` 的组件补一个，
返回「是否改动过」。

> 🚨 组件池是**唯一**「靠 id 寻址、却没人保证 id 存在」的地方。

**根因**：`/chat` 早先把 `resolve_widget_data()` 的返回值**原样**存进池，
而那个函数**不生成 id**（它只填数据）⇒ 池里所有组件的 `id` 全是 `None`。

两类症状同源：

1. 前端 `widget-picker.js` 用 `widgetPool.find(w => w.id === wid)` 取组件，
   而 DOM 上的 `data-wid` 是空串 ⇒ `undefined === ''` **永假** ⇒ 点「添加」
   **静默无反应**：不报错、不白屏、控制台一个字都不说；
2. `DELETE /panels/{panel_id}/widget_pool/{widget_id}` **根本调用不了** ——
   前端手里没有 id 可传，「从池里移除」这条接口等于死的。

这个函数**一次性补齐且幂等**：老数据下次读面板就自愈，不用写数据迁移。

> ⚠️ **只补 `widgetPool`，不碰 `layout` / `widgets`** —— 那两组是**按 id 配对**的
> 平行数组（前端 `layoutData.find(l => l.id === wid)`），分别补 id 会把配对拆散。
> 它们的 id 由前端 `addWidget()` 生成，一直有。

### 由此得到一条通用判据

> **凡点击处理器里出现 `if (!x) return;`，先问一句「x 为空时用户看到什么」。**
> 答案是「什么都没有」就该弹错，而不是 `return`。

空键 + 静默 `return` 是「点了没反应、控制台还不报错」的经典形态。
e2e 测试里有**静态断言钉住**这条（防止有人把 `_ensure_widget_ids` 删掉）。

---

<a name="六接口"></a>
## 六、接口

写在核心 `app/routers/ai_panel.py`，前缀 `/api/ai_panel`：**9 路径 / 11 操作**。

| 端点 | 说明 |
| --- | --- |
| `GET /api/ai_panel` | 读取所有面板状态（顺带 `_ensure_widget_ids` 自愈） |
| `POST /api/ai_panel/panels` | 创建新面板 |
| `PUT /api/ai_panel/panels/{panel_id}` | 更新面板配置（名称 / 图标） |
| `DELETE /api/ai_panel/panels/{panel_id}` | 删除面板 |
| `PUT /api/ai_panel/panels/{panel_id}/layout` | 保存面板布局 |
| `DELETE /api/ai_panel/panels/{panel_id}/layout` | 清空面板 |
| `PUT /api/ai_panel/panels/{panel_id}/time_range` | 更新面板全局时间范围 |
| `DELETE /api/ai_panel/panels/{panel_id}/widget_pool` | 清空面板组件池 |
| `DELETE /api/ai_panel/panels/{panel_id}/widget_pool/{widget_id}` | 移除单个组件 |
| `POST /api/ai_panel/chat` | **AI 对话**（异步端点，`async def`） |
| `POST /api/ai_panel/widget_data` | 刷新单个 Widget 数据 |

**多面板**：面板配置存在 `settings.ai_panel_panels`（**每用户一行**）。
路由层的 `_get_panels` / `_save_panels` / `_find_panel` 三个私有函数负责读写与定位。

> ⚠️ 查任何「设置项」类的配置**必须先看 `user_id`，不能 `SELECT ... LIMIT 1`** ——
> `settings` 表的行数会变（曾 2 行 admin / nihilo，后只剩 1 行）。
> 曾因直接 `LIMIT 1` 拿到 admin 行、而用户实际登录 nihilo，导致 AI 面板报错诊断整个判错方向。

---

<a name="七前端实现"></a>
## 七、前端实现

```text
frontend/js/views/ai_panel/            # 11 文件 / 1876 行
├── index.js          294 行 · 面板容器与状态
├── grid.js           477 行 · 拖拽 + 缩放 + 布局持久化（本模块最长文件）
├── global-chat.js    227 行 · 对话输入区
├── widget-picker.js  330 行 · 组件池「添加」交互
└── widgets/                    # 6 个渲染器 + 1 个注册表
    ├── index.js      107 行 · widgetType → 渲染函数 注册表
    ├── kpi_card.js    79 行
    ├── bar_chart.js  133 行
    ├── trend_chart.js 120 行
    ├── donut_chart.js  74 行
    ├── table.js        25 行
    └── summary.js      10 行 · text_summary
```

另有 `frontend/js/views/settings/ai_panel.js`（362 行）—— 设置页的「AI 分析」标签。

### 渲染端是一份写死的注册表

`widgets/index.js` 把 `widgetType` 映射到渲染函数。**LLM 选类型 ⇒ 前端按类型渲染**，
两端靠 `WIDGET_TYPES` 枚举对齐 —— 这就是「AI 不生成代码」的具体落地形态。

### 组件卡片与总览页共用一套卡片观感

**卡片底**：`.grid-stack-item-content` 上就是总览页 `.kpi` / `.card` 那套玻璃卡片
（`--glass-bg` + `--glass-blur` + `--radius` + `--shadow-sm` + 右上角光晕 + hover 抬起）。

**KPI 组件（`kpi_card`）另按总览页 `.kpi` 的排版对齐**（不是 `.card`）：
标题降级成小字柔和标签（= `.kpi .label`）→ 大号等宽数字 → 说明 + 趋势 pill 同行。
语义色口径照抄总览页：**只有收支染色**（`month_income` ⇒ `tone-inc`、
`month_expense` ⇒ `tone-exp`），净资产 / 账户数 / 储蓄率一律走主文本色。

两处新的样式挂点：

| 挂点 | 谁给的 | 为什么必须在这里 |
| --- | --- | --- |
| `.ai-widget-kpi_card` | `grid.js::addWidgetToGrid` 把 `widgetType` 拼进 `el.className` | 卡片样式**按类型分化**：图表 / 表格的标题是小节标题，KPI 的标题是指标名 —— 在总览页这两者本来就是两套排版（`.card-h h3` vs `.kpi .label`） |
| `.widget-icon` | 同上，取 `kpi_card.js::metricIcon(metric)` | 图标插在 `.widget-title` **之前**（同级兄弟）：标题在编辑模式下是 `contenteditable`，图标放进标题里会在改写文本时被一起抹掉 |

**小尺寸必须退化**：协议给 LLM 的建议就是「KPI 卡片占 1-2 列宽、1 行高」，
实测 1 列 × 1 行的卡体只有 **76×62px**，30px 的数字会被裁掉下半截。
做法是 `.ai-widget` 上挂 `container-type: size`，数字按 `min(30px, 17cqi, 26cqh)`
随容器宽高双向退让，再由三条 `@container` 规则逐级减内边距 → 丢说明行与趋势 pill →
藏图标与单位。⚠️ 阈值只能按**实测的卡体像素**定：网格行高由 `cellHeight: 80` 决定，
再减 `margin: 8` 与 1px 玻璃边框，1 行高的卡体是 62px 而不是 80px。
⚠️ 窄 ≠ 矮 —— 1 列宽 2 行高（76×142）放得下说明行，只有矮卡才该丢。

### 侧栏菜单是动态生成的

`VIEWS` 里 `ai_panel` 标了 `hidden: true` —— **实际菜单项由 `registry.js` 根据
`settings.aiPanelPanels` 动态生成**（每个面板一个入口），所以菜单项数量不固定。

| 项 | 值 |
| --- | --- |
| 视图 id | `ai_panel`（`VIEWS` 里带 `module: 'ai_panel'` + `hidden: true`） |
| 子链接 | `#/ai_panel/<panelId>` |
| 守卫 | `guard: () => moduleEnabled('ai_panel')`，失败回退总览 |
| 侧栏 | 「模块管理」页显示第 **5** 张卡 |

### 组件池按 `data-pool-idx` 定位，不许按 id 找

这条是 [§五](#五组件-id-自愈一个点了没反应的经典形态) 的前端侧结论：

- 池组件 id 由后端 `new_id("wg_")` 发，读面板接口时自愈并落库；
- 前端交互用 **`data-pool-idx`（下标）** 定位 DOM 元素，**不按 id 找组件**；
- 空键 + `if (!widget) return;` 就是「点了没反应、控制台还不报错」的经典形态。

---

<a name="八实测基线"></a>
## 八、实测基线

| 事实 | 当前值 | 怎么算出来的 |
| --- | --- | --- |
| py 文件数 | **7**（含 4 个 `__init__.py`） | `find backend/app/modules/ai_panel -name '*.py'` |
| 代码行数 | **586** | `wc -l` 合计 |
| `domain/prompts.py` | 126 行 | — |
| `domain/widget_schema.py` | 172 行 | — |
| `services/intent.py` | 51 行 | — |
| `services/llm.py` | 237 行 | — |
| `README.md` | 288 行（模块层 README 里最长） | — |
| Widget 类型 | **6** | `WIDGET_TYPES` |
| provider | **2**（`openai` / `local`） | `call_llm` 的分派 |
| 接口 | **9 路径 / 11 操作** | `app.openapi()['paths']` 按 `/api/ai_panel` 前缀统计 |
| 前端 | **11 文件 / 1876 行**（含 6 个渲染器 + 1 个注册表） | `find frontend/js/views/ai_panel -name '*.js'` |
| 组件 id 前缀 | `wg_` | `new_id("wg_")` |
| 强制走代理的环境变量 | `LEDGER_LLM_TRUST_ENV` | `llm.py::TRUST_ENV_FORCE` |

> ⚠️ 关停本模块会让接口计数少 9 路径 / 11 操作 ⇒ 文档与 `check_doc_counts` 断言
> **一律按「八个可关停模块全开」的默认态**跑。（顺带说明：CHECKS 里记着
> 「72 / 103」就是**关掉本模块**的真值，可作交叉验证。）

---

## 相关文档

| 文档 | 讲什么 |
| --- | --- |
| [../架构/模块化架构.md](../架构/模块化架构.md) | `modules-no-cross` 契约的完整说明（§7.6 专门讲本模块） |
| [../架构/后端架构.md](../架构/后端架构.md) | 核心六层职责、唯一出口清单 |
| [../../backend/app/modules/ai_panel/README.md](../../backend/app/modules/ai_panel/README.md) | 本模块的层 README（288 行） |

> ⚠️ 原先这里还链过 `待开发/AI动态分析面板设计.md`（设计稿），
> 但该文件已在 `d55691a`（2026-10-02）随模块一起删除 —— 现在以本模块文档与层 README 为准。
