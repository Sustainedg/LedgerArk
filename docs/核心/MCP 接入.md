# MCP 接入

> 一句话目标：让 **DeepSeek Harness（或任何 MCP 客户端）用同一个用户的凭证**读到这本账 ——
> 不另发一套 token、不另建一套权限，因此 MCP 的可见范围与作用域**与网页端同一套**
> （能读到哪些账本、以谁的身份留痕，都由这一个人决定），而不是另立一套规则。
>
> 状态：**已实施**（`backend/app/mcp.py`，2026-10-21）。端点 `{origin}/api/mcp` 是
> **Streamable HTTP MCP 服务，由 LedgerArk 后端自身提供**（不是外挂的转换进程）——
> 工具实现**进程内直接调既有 router 端点函数与 `Repositories`**，绕开的只是 HTTP 那一跳，
> 所以 REST 与 MCP 的业务口径不会分叉。
>
> 相关文件：
> `backend/app/mcp.py`（**Streamable HTTP MCP 端点，单文件**；`main.py` 在静态托管之前
> 调 `mcp.mount(app)` 挂上，随 FastAPI 应用同一进程启动）·
> `backend/app/core/deps.py`（`_resolve_user_id`：`lat_` 与 JWT 两条 Bearer 路径 ·
> `_ledger_id_from_request`：`X-Ledger-Id` 与 403 判据）·
> `backend/app/routers/api_tokens.py`（`lat_` 令牌的生成 / 查询 / 撤销）·
> `frontend/js/views/mcp.js`（「MCP 配置」页：配置片段 + 运行时 `tools/list` + 账本 ID 速查）·
> `frontend/js/core/api.js`（`MCP_PATH` / `mcpToolsList()`：页面自己去端点取一次工具清单）·
> `frontend/js/views/settings/profile.js`（「设置 · 用户」里的 API Token 卡片）·
> `backend/tests/mcp_test.py`（服务端回归：装配约束 / 鉴权同源 / 协议面 / 工具集 / 写往返 / 账本维度）
>
> 📌 **端点单文件放在 `app/` 根下，刻意不新开目录**：`app/` 的目录数被
> `backend/app/README.md` 的「分成 8 个目录」与 `docs/架构/后端架构.md` 的
> 「九个单元：8 个功能层」钉住（`check_doc_counts.py::truth_app_dirs`）——
> 新开一层会连带动好几份文档与那条守卫，这是落点选择，不是随手放的。
>
> 📌 **它是一条裸 Starlette `Route`，不是 `APIRoute`** ⇒ 不进 `app.openapi()`：Swagger
> `/docs` 里看不到它，全站「N 路径 / M 操作」的计数也**不含它**（测试直接证过：把这条路由
> 摘掉再生成一次 OpenAPI，路径 / 操作数逐字相同）。鉴权也因此不走 `Depends`，而是做在
> **协议层之前**的 ASGI 包装里 —— 未认证的客户端连 `server/discover` 都探测不到。
>
> 📌 **本页不抄工具清单（连数量也不写）。** 工具会增删改名，抄下来就一定会漂；唯一真相源
> 是 `/api/mcp` 的 `tools/list` —— §五写了怎么取。
>
> 📌 **两份速查**：不确定「我这个客户端能不能直连」→ §三「协议兼容面」；
> 客户端装在**另一台机器**上（要经 nginx / 域名访问）→ §七「经反向代理部署」。
> 配置片段按客户端分节放在 §二。

---

## 一、这是什么（以及为什么不做「MCP 专用 token」）

MCP（Model Context Protocol）是模型调用外部工具的协议。接入之后，DeepSeek Harness 里会多出
一组**账本工具**，模型可以直接读这本账，而不是靠人把数字复制进对话。

一句话：**MCP 不是一个新的接口面，它是同一批账本能力换一个协议出口。**
⚠️ 但**能力面不等价**：MCP 侧是一组**精选工具**（读为主，写只有「记一笔流水」一个），
不是 REST 全部端点的镜像 —— 别拿「网页端能做所以 MCP 也能做」当结论（§五是口径）。

于是凭证也只有一个来源 —— 用户自己的 Bearer token。反面做法是「给 MCP 单独发一套 token」，
本项目**刻意不做**，理由三条：

| 理由 | 另开一套会怎样 |
| --- | --- |
| ① **不引入第二套凭证** | 双轨：撤销、过期、审计、权限各要维护两遍；两套之间还会出现「网页端撤了、MCP 还活着」的窗口 |
| ② **不重造作用域模型** | MCP 天然继承「用户 → 账本」边界（`X-Ledger-Id` / 默认账本 / 越权 403），不必另立一套规则再去和 `scope()` 对齐 |
| ③ **撤销即断开** | 在「设置 · 用户」撤销 / 重置 API Token，所有持旧 token 的 MCP 客户端立刻 401 —— 不需要再去每一台客户端的配置里删一遍 |

> ⚠️ **代价要写清楚：API Token 是账号级的**，不是「只能读 MCP 的那种」。谁拿到它，
> 谁就拿到这个账号的 API 能力（它本来就是「脚本 / 外部集成调用接口」用的）。
> 所以别把它贴到不可信的机器上；丢了就撤销重发。

---

## 二、接入步骤（按客户端）

所有客户端共用同一套凭证与同一个端点，差别只在「配置写在哪、字段叫什么」。先备好三样东西，
再照自己用的客户端那一节贴配置。

### 1. 先备好：Token、端点地址、账本 id

* **Token** —— 设置 → **用户** → 「API Token」卡片 → **生成 Token**。
  * 明文**只显示这一次**（库里只存 SHA-256）；关掉弹窗就只能重新生成。
  * 每个用户**至多一个**：再点「生成 / 重置」会**立刻让旧的失效** —— 这一步同时也是
    「断开所有旧 MCP 客户端」的操作。
  * 「撤销」在同一张卡上，撤销后状态回到未设置。
* **端点地址** —— 左侧菜单**底部** → **「MCP 配置」**（路径 `#/mcp`）。页面按**当前站点的
  origin** 生成，所以换域名 / 换端口之后要回这一页**重新复制一次**，不要手改旧的那份。
* **账本 id**（可选）—— 同一页的「多账本」表列出你可见的账本 id。不指定就用你的默认账本
  （两种指定方式的区别见 §四）。

> 📌 下面各客户端的片段里统一出现三个占位符，**逐字照抄、只换这三个值**：
> `http://127.0.0.1:8000/api/mcp` = 你的站点地址 ·
> `lat_你的token` = 刚生成的明文 ·
> `your-ledger` = 你的账本 id（不想固定账本就把那一行/那个头整个删掉）。
> 生产环境请用 `https://`（理由见 §六「走 HTTPS」）。

### 2. 各客户端配置

#### 2.1 DeepSeek Harness（`dsh-mcp-client` 插件）

「MCP 配置」页给出的就是这一段（附说明）；dsh 配置顶层是插件项列表时，把它作为**一项**贴进去：

```yaml
id: mcp-ledgerark
name: '@deepseek-ai/dsh-mcp-client'
config:
  serverName: ledgerark            # 决定工具前缀：mcp__ledgerark__<tool>
  transport: streamable-http
  url: https://<你的站点>/api/mcp
  headers:
    Authorization: 'Bearer lat_xxxxxxxx'
```

* `serverName` 决定模型看到的工具名 `mcp__<serverName>__<tool>`。本项目用 `ledgerark`
  ⇒ **`mcp__ledgerark__<tool>`**。改名不会报错，只会让文档、会话历史和权限规则里引用的
  工具名全部对不上。
* `transport` 只能是 **`streamable-http`** —— 服务在本项目的后端里，**不是本地可执行文件**，
  `stdio` / `command` / `args` 那套在这里没有意义。
* 生效时机：harness 启动后工具就出现在模型的工具列表里。**连不上时 harness 照常启动**
  （插件默认 `failOnStartupError: false`），只是那台服务器的工具不出现，错误记在日志里 ——
  排查「MCP 工具没出现」先看这一条。
* 工具列表变了会**自动刷新**，不必重启 harness；连接断了插件按退避自动重连（默认 500 ms 起、
  上限 30 s、连续 10 次失败后放弃）。这几点是插件自身行为，细节见其 README。

#### 2.2 Claude Code

* 配置文件：项目级 `<项目根>/.mcp.json`；`local` 与 `user` 级存于 `~/.claude.json`
  （scope：`local` = 当前项目、`project` = `.mcp.json`、`user` = 全部项目）。
* 支持自定义请求头：**是**。

CLI：

```bash
claude mcp add --transport http ledgerark http://127.0.0.1:8000/api/mcp \
  --header "Authorization: Bearer lat_你的token"
```

JSON：

```json
{
  "mcpServers": {
    "ledgerark": {
      "type": "http",
      "url": "http://127.0.0.1:8000/api/mcp",
      "headers": { "Authorization": "Bearer lat_你的token", "X-Ledger-Id": "your-ledger" }
    }
  }
}
```

* ⚠️ `type` 可写 `http` 或别名 `streamable-http`；**只有 `url` 没有 `type` 是配置错误**。
* ⚠️ 是否能在一条 `mcp add` 里重复多个 `--header`：官方示例只出现一个 ⇒ **未确认**
  （见 §三 的未确认清单）。

source: <https://code.claude.com/docs/en/mcp>

#### 2.3 Cursor

* 配置文件：`~/.cursor/mcp.json`（全局）、`<项目>/.cursor/mcp.json`（项目级）。
* 支持自定义请求头：**是**（`headers` 支持 `${env:NAME}` 插值）。

```json
{
  "mcpServers": {
    "ledgerark": {
      "url": "http://127.0.0.1:8000/api/mcp",
      "headers": { "Authorization": "Bearer lat_你的token", "X-Ledger-Id": "your-ledger" }
    }
  }
}
```

* **无 `type` 字段** —— 官方远程示例就是这个形状。
* ⚠️ 同页的传输表把远程认证标为 OAuth，但「Remote Server」示例与插值文档明确承认静态
  `headers`（两者并存，**官方未说明优先级**）⇒ 见 §三 的未确认清单。

source: <https://cursor.com/docs/mcp>

#### 2.4 VS Code / GitHub Copilot

* 配置文件：工作区 `.vscode/mcp.json`、用户 profile 的 `mcp.json`（顶层键 **`servers`**）；
  另一套「便携」格式为 `.mcp.json` 或 `$COPILOT_HOME/mcp-config.json`
  （缺省 `~/.copilot/mcp-config.json`，顶层键 **`mcpServers`**）。
* 支持自定义请求头：**是**（官方示例用 `${input:api-token}` 输入变量取值）。

```json
{
  "servers": {
    "ledgerark": {
      "type": "http",
      "url": "http://127.0.0.1:8000/api/mcp",
      "headers": { "Authorization": "Bearer lat_你的token", "X-Ledger-Id": "your-ledger" }
    }
  }
}
```

* ⚠️ **顶层键随格式变**：VS Code 的 `mcp.json` 用 `servers`，便携格式用 `mcpServers` ——
  抄错顶层键的表现是「配置静默不生效」。

source: <https://code.visualstudio.com/docs/agents/reference/mcp-configuration>

#### 2.5 OpenAI Codex CLI

* 配置文件：`~/.codex/config.toml`，表名 `mcp_servers`。
* 支持自定义请求头：**是** —— 当前字段是 `url` + `http_headers` + `bearer_token_env_var`。

```toml
[mcp_servers.ledgerark]
url = "http://127.0.0.1:8000/api/mcp"
http_headers = { "X-Ledger-Id" = "your-ledger" }
bearer_token_env_var = "LEDGERARK_TOKEN"   # 该环境变量的值 = lat_你的token
```

* ⚠️ **`bearer_token` 已被官方明确拒绝**（源码报错原文：
  `mcp_servers.{server_name} uses unsupported 'bearer_token'; set 'bearer_token_env_var'.`）。
* ⚠️ 注意 `bearer_token_env_var` 的值是**环境变量的名字**，token 本身放进那个环境变量。
* ⚠️ **来源说明（必须如实标注）**：官方文档站 `developers.openai.com` 抓取时**全部 403**，
  上述字段取自**官方仓库源码** `codex-rs/config/src/mcp_types.rs` 与
  `codex-rs/core/src/config/mod.rs` ⇒ 见 §三 的未确认清单。

source: <https://raw.githubusercontent.com/openai/codex/main/codex-rs/config/src/mcp_types.rs>

#### 2.6 Gemini CLI

* 配置文件：`~/.gemini/settings.json`（user）、`.gemini/settings.json`（project）。
* 支持自定义请求头：**是**。

```json
{
  "mcpServers": {
    "ledgerark": {
      "httpUrl": "http://127.0.0.1:8000/api/mcp",
      "headers": { "Authorization": "Bearer lat_你的token", "X-Ledger-Id": "your-ledger" }
    }
  }
}
```

* 🚨 **字段名是判据**：Streamable HTTP 用 **`httpUrl`**；**`url` 是 SSE**。写错的表现是
  「连上了，但走的是 SSE 那条线」，而不是报错。
* CLI：`gemini mcp add --transport http --header "Authorization: Bearer lat_你的token" ledgerark http://127.0.0.1:8000/api/mcp`

source: <https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md>

#### 2.7 Claude Desktop（**必须走 stdio 桥接**）

* 配置文件：macOS `~/Library/Application Support/Claude/claude_desktop_config.json`；
  Windows `%APPDATA%\Claude\claude_desktop_config.json`。
* 该配置文件机制**只支持 stdio**。官方「远程连接器」在 claude.ai 的 `Customize > Connectors`
  里配（支持 Request headers），但连接**从 Anthropic 云端发起** ⇒ `127.0.0.1` 这类自托管地址
  它够不着。⇒ 自托管场景**必须**用 `mcp-remote` 做 stdio ↔ Streamable HTTP 桥接。

```json
{
  "mcpServers": {
    "ledgerark": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://127.0.0.1:8000/api/mcp",
               "--header", "Authorization:${AUTH_HEADER}", "--header", "X-Ledger-Id: your-ledger"],
      "env": { "AUTH_HEADER": "Bearer lat_你的token" }
    }
  }
}
```

* ⚠️ `Authorization:${AUTH_HEADER}` 是**无空格**写法 —— 这是官方给出的规避：某些客户端调用
  `npx` 时 `args` 里的空格会被破坏。别「顺手」改成 `Authorization: ${AUTH_HEADER}`。

source: <https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp>

#### 2.8 通用桥接：`mcp-remote`（任何只支持 stdio 的客户端都能用）

```bash
npx -y mcp-remote http://127.0.0.1:8000/api/mcp --header "Authorization: Bearer lat_你的token"
```

客户端配置形态：`{"command":"npx","args":["mcp-remote","<url>","--header","Authorization: Bearer <token>"]}`

* 限制（官方 README 原文要点）：默认 `--transport http-first`（HTTP 404 时回落 SSE）；
  纯本地 HTTP 需要 `--allow-http`（官方限定「可信私网」）；可用 `--header-file`
  （每行 `Name: value`）；需要 **Node ≥ 18**；令牌会缓存到 `~/.mcp-auth`。

source: <https://github.com/geelen/mcp-remote>

#### 2.9 更多客户端（次级）

| 客户端 | 配置文件 | 自定义头 | 传输 |
| --- | --- | --- | --- |
| **Cline** | `~/.cline/data/settings/cline_mcp_settings.json`（IDE 扩展通常走面板 Configure MCP Servers） | 是 | `streamableHttp` / sse / stdio |
| **Zed** | `settings.json` 顶层 `context_servers`（⚠️ 绝对路径见下） | 是 | Streamable HTTP / stdio |
| **JetBrains** | `Settings \| Tools \| AI Assistant \| Model Context Protocol (MCP)` | **未确认** | HTTP / SSE / stdio |
| **Devin CLI**（Windsurf 后继） | `~/.config/devin/mcp_config.json`（Win `%APPDATA%\devin\mcp_config.json`）、`<项目>/.devin/mcp_config.json` | 是 | `http`（默认）/ sse / stdio |

Cline（`"type":"streamableHttp"`；CLI：`cline mcp add ledgerark http://127.0.0.1:8000/api/mcp --transport http --header "Authorization: Bearer lat_你的token" --yes`）：

```json
{"mcpServers":{"ledgerark":{"type":"streamableHttp","url":"http://127.0.0.1:8000/api/mcp","headers":{"Authorization":"Bearer lat_你的token"},"disabled":false,"autoApprove":[]}}}
```

Zed：

```json
{"context_servers":{"ledgerark":{"url":"http://127.0.0.1:8000/api/mcp","headers":{"Authorization":"Bearer lat_你的token"}}}}
```

* ⚠️ 官方页面只给「`zed: open settings file`」，**绝对路径未在官方文档中确认**
  （通常 `~/.config/zed/settings.json`）。

JetBrains（官方只文档化 `command/args` 与 `url`）：

```json
{"mcpServers":{"ledgerark":{"url":"http://127.0.0.1:8000/api/mcp"}}}
```

* ⚠️ **`headers` 未在官方文档中确认** ⇒ 若不支持自定义头，需走 §2.8 的 `mcp-remote` 桥接。

Devin CLI（`"transport":"http"`）：

```json
{"mcpServers":{"ledgerark":{"url":"http://127.0.0.1:8000/api/mcp","transport":"http","headers":{"Authorization":"Bearer lat_你的token"}}}}
```

* **已确认只能走 stdio 桥接的客户端**：Claude Desktop。
* **因「原生 headers 未确认」而可能需要桥接兜底的**：JetBrains、Windsurf 旧版。
  （Windsurf 旧版的官方 MCP 页重定向到 docs.devin.ai 且原路径 404，路径与 schema 仅间接来源。）

sources: <https://docs.cline.bot/mcp/mcp-overview> ·
<https://zed.dev/docs/ai/mcp> ·
<https://www.jetbrains.com/help/ai-assistant/mcp.html> ·
<https://docs.devin.ai/cli/extensibility/mcp/configuration.md>

### 3. 所有客户端共通的注意事项

* `url` **不带尾斜杠**（冻结契约就是 `/api/mcp`）。带尾斜杠只能靠 Starlette 的
  `redirect_slashes` 兜一个 307，客户端不跟重定向时会失败。
* **不需要配协议版本 / 会话**：服务端是**无状态**的（`stateless_http=True`，不发
  `Mcp-Session-Id`），客户端直接发 `tools/list` 就成。哪些协议版本能直接接、哪些要桥接，
  见 §三。
* `Authorization` 的值是 **`Bearer <token>` 一整个字符串**（`Bearer` 后面那个空格别丢、
  整串大小写都别改）。有的客户端的字段会替你去掉 `Bearer ` 前缀（例如 Codex 的
  `bearer_token_env_var`），那种字段只放 token 本身 —— 按上面对应那节的片段写就不会错。
* 账本：请求头 `X-Ledger-Id` 定一本，或工具参数 `ledgerId` 按次覆盖（§四）。
* 工具名：多数客户端把它拼成 `mcp__<serverName>__<tool>`（Claude Code / Codex 就是这个
  形态，dsh 插件文档也照此命名）；`<tool>` 是**服务端的原始工具名**，前缀由客户端配置的
  `serverName`（Cursor 等则以配置里的服务器名）加。

---

## 三、协议兼容面（哪些客户端能直接接）

本服务端**同时**支持现代线（`2026-07-28`）与旧线，所以不需要按客户端挑版本策略 ——
下面都是**实测**结论。

### 3.1 版本协商：四个旧版本原样回显 + 现代线

| 线 | 实测 |
| --- | --- |
| **现代线** `2026-07-28` | DSH 自带客户端 `versionNegotiation: auto` 协商到这条线，`tools/list` 正常返回（JSON 响应） |
| **旧线** `2025-11-25` / `2025-06-18` / `2025-03-26` / `2024-11-05` | `initialize` 对**四个版本都原样回显**且都可用；`notifications/initialized` → 202；`tools/list` 经 `text/event-stream` 返回；`GET /api/mcp` → 200 且流保持打开（curl 3s 超时未结束） |
| 真实 MCP 客户端（强制 `legacy`）连真实服务 | `LEGACY CONNECTED protocolVersion=2025-11-25`，随后 `list_ledgers` 调用成功 |

> 📌 **推论（这一节要回答的问题）**：凡支持 **Streamable HTTP（协议 ≥ 2025-03-26）** 的客户端
> **都能直接接**本端点；只支持 **2024-11-05 那种旧 SSE 双端点传输**的客户端不行，需要
> §2.8 的 `mcp-remote` 桥接。

> 🚨 **先分清两个「旧」**，别把协议版本当成传输形态：
> * 本页的「旧线」= **同一端点 `/api/mcp` 上回 SSE**（Streamable HTTP 的向后兼容）；
> * **不是** 2024-11-05 那套 **两个端点**（`GET /sse` + `POST /messages`）的旧传输 ——
>   本服务端**没有**那两个端点，所以「双端点老客户端」只能桥接，不能直连。

### 3.2 `Accept` 头是硬门槛（406 的确切文案）

MCP Streamable HTTP 规范要求客户端**同时**声明 `application/json` 与 `text/event-stream`；
本服务端按这条执行：**只声明一种就 406**。实测矩阵：

| 请求的 `Accept` | 结果 |
| --- | --- |
| `application/json, text/event-stream` | **200** · `text/event-stream` · 正常返回工具清单 |
| **只要 `application/json`** | **406** · body：`Not Acceptable: Client must accept both application/json and text/event-stream` |
| **只要 `text/event-stream`** | **406**（同一句文案） |
| `*/*`（curl 默认）或不带 `Accept` | **200** · `text/event-stream` · 正常返回 |

* **根因**：SDK 的 `mcp/server/streamable_http.py` 在非 JSON 模式下由
  `_validate_accept_header()` 校验（`streamable_http.py:551`）—— 这是**规范对客户端的硬要求**
  （客户端 MUST 同时声明两者），不是本服务端额外加的限制。
* 那句 406 文案本身就是**最好的诊断信息**：看到它，就说明这个客户端少声明了一种类型。
* 所以 §五 ② 那条 curl 里 `Accept` **两个类型都要写**（写 `*/*` 也能通，但显式写更清楚）。

> 📌 **主流客户端会不会撞 406？据官方 SDK 行为推断：不会。** 官方 TypeScript SDK
> （`@modelcontextprotocol/client`）的 StreamableHTTP 传输会把
> `application/json, text/event-stream` 合并进请求头（SDK 源码 `_send` 里去重后写入）；
> Claude Code / Cursor / VS Code / Codex / Gemini CLI 都属于这一类基于官方 SDK 的实现。
> ⚠️ **但「各客户端究竟发了什么 `Accept`」官方文档没有逐字写明** —— 这是**据 SDK 行为推断**，
> **不是逐客户端实测**（见下面未确认清单第 2 条）。

### 3.3 真撞上 406 时的替代路径（已核实）

走 §2.8 的桥接：

```bash
npx -y mcp-remote http://127.0.0.1:8000/api/mcp --header "Authorization: Bearer lat_你的token"
```

依据（已核实）：`mcp-remote` 构建时依赖 `@modelcontextprotocol/client|core|server` v2，且
tsup 配置 `external: []`（SDK 被打进 dist）⇒ **桥接进程自身用的就是官方 SDK**，会正确声明
两种类型。所以「客户端不合规 ⇒ 走桥接」是有依据的补救，不是空话。

### 3.4 明确未确认的点（保留不确定措辞）

1. **Codex 的字段取自官方仓库源码**，而非文档页（`developers.openai.com` 抓取时全部 403）。
2. **「主流客户端都满足 `Accept` 要求」是据官方 SDK 行为推断** —— 官方文档未逐字写明各客户端
   实际发的头，**未逐一验证**。
3. **Claude Code 是否支持在一次 `mcp add` 里重复多个 `--header`**：原文示例只出现一个，未确认。
4. **Cursor 的 OAuth 传输表与静态 `headers` 示例并存**，优先级官方未说明。
5. **JetBrains 未文档化 `headers`**（见 §2.9）。
6. **Zed 的 `settings.json` 绝对路径**未在官方页面出现。
7. **Windsurf 旧版**：官方 MCP 页重定向到 docs.devin.ai 且原路径 404，路径与 schema 仅间接来源。
8. **Continue、ChatGPT 桌面端未抓取** —— 本页不含它们的配置。

---

## 四、端点与鉴权契约

| 项 | 契约 |
| --- | --- |
| 端点 | `{origin}/api/mcp`（**Streamable HTTP**；由 LedgerArk 后端自身提供） |
| 鉴权头 | `Authorization: Bearer <token>`，**与用户凭证完全一致** |
| 接受的 token | ① `lat_` 开头的**个人 API Token**（「设置 · 用户」生成）；② **登录 JWT**。同一入口，不分路 |
| 缺失 / 无效 | **401** |
| 401 的形状 | JSON `{"detail": …}` + `WWW-Authenticate: Bearer` —— **不是** HTTP 200 + JSON-RPC error |
| 少了 `Bearer ` 前缀 / 伪造 JWT / 伪造 `lat_` | 一律 **401**（同一个出口，不逐个给不同措辞） |
| 账本选择 | `X-Ledger-Id: <账本 id>`；缺省用 `User.default_ledger_id` |
| 越权 / 账本不存在 | **403**（**不静默回退**到默认账本） |
| 不引入 | MCP 专用 token、MCP 专用鉴权头、MCP 专用权限表 |

三条口径的来源与理由：

* **两条 token 走同一个解析入口**（`core/deps.py::_resolve_user_id`）。`lat_` 前缀只说明
  「这是 API Token」，**身份靠查库**（`users.api_token_hash == sha256(token)`），命中且用户
  启用才认；其余一律交给 JWT 解码。所以「MCP 该用哪种 token」这个问题不存在 —— 它就是 Bearer。
  > 📌 浏览器里复制出来的登录 JWT 也能用，但它**会过期**（默认 168 小时，见
  > [多用户.md](多用户.md) §5.3）。长期挂着的客户端请用个人 API Token。
* **401 是硬契约，不是风格。** 这个项目里业务路由**没带令牌时 `scope()` 不加任何过滤**
  （`repositories/base.py`）—— 也就是说「无令牌」在那里等于**看到全库**（⚠️ 完整机制见
  [多用户.md](多用户.md) §4.4 与 §九⑤）。所以凡是要对外暴露的入口，必须显式叠上登录闸；
  MCP 端点按那条「自检两问」做的加固：缺失 / 无效令牌一律 **401**，不留匿名窗口。
  它把这道闸放在**传输层之前的 ASGI 包装**里（`app/mcp.py::McpRequestMiddleware`），
  于是未认证的请求连 MCP 的协商 / `server/discover` 都到不了 —— 否则客户端会把
  「没带 token」误读成「服务端不支持现代协议」。
* **`X-Ledger-Id` 指向不存在 / 无成员关系的账本一律 403**（`core/deps.py::_ledger_id_from_request`）：
  owner 或 `LedgerMember` 才放行。**刻意不静默回退** —— 回退会让调用方以为在操作 A 账本，
  实际写进了默认账本，数据串了却不报错。

📌 **缺省账本 = 用户当前激活的账本**（`User.default_ledger_id`）—— 网页端顶栏切账本改的就是它。
所以「不传 `X-Ledger-Id`」不是一个固定的账本，而是「跟着这个人当前选的那本」。

📌 **有些工具自带可选的 `ledgerId` 参数，可逐次覆盖 `X-Ledger-Id`**（整段配置的请求头只认
一本账，想按调用切换就得靠它；`list_ledgers` 这类「跟账本无关」的工具没有这个参数）。
**哪些工具有这个参数不靠背**：以 `tools/list` 里该工具的入参 schema 为准 ——
「MCP 配置」页对上号的工具会打一枚「账本参数」标记。

> 🚨 **同一条越权判据，两种表现，别搞混**：
> * 走**请求头** `X-Ledger-Id` 指向别人的账本 ⇒ HTTP **403**（连工具都进不去）；
> * 走**工具参数** `ledgerId` 指向别人的账本 ⇒ HTTP **仍是 200**，工具结果是
>   `isError`，正文写「无权访问该账本」（模型看得见原因，能自我纠正）。
>
> 两条走的是**同一份** `_ledger_id_from_request` 校验（工具参数是复制一份请求、把
> `X-Ledger-Id` 换成参数值再走一遍），所以不会「头部拦得住、参数拦不住」。

---

## 五、工具面：以 `tools/list` 为唯一真相源

**规则：本页与任何文档都不抄工具清单（名字与数量都不抄）。** 要引用「有哪些工具」，
一律现场取。三条取证路径：

**① 「MCP 配置」页的「可用工具」表** —— 它就是对本服务的 `/api/mcp` **真发一次
`tools/list`**（用你当前的登录凭证），所以表里显示什么，就是端点此刻返回什么；清单**不是前端
写死的**。逐行给出工具名 / 说明 / 参数，并标出带 `ledgerId` 的工具。

**② 直接问服务** —— MCP 是 JSON-RPC 2.0；**响应形态取决于走哪条协议线**（实测）：

```bash
curl -sS -N -X POST "https://<你的站点>/api/mcp" \
  -H "Authorization: Bearer lat_xxxxxxxx" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

* 上面这条是**裸 JSON-RPC（不带协议信封）** ⇒ 服务端按**旧协议线**处理，响应是
  **`text/event-stream`**（SSE）：工具清单在 `data: ` 那一帧里，内容是 JSON；`-N` 只是别让
  curl 缓冲。
* 带**现代线信封**（`params._meta` 里的 `io.modelcontextprotocol/*` 三个键，外加请求头
  `MCP-Protocol-Version: 2026-07-28` 与 `Mcp-Method`）则回**纯 JSON**（`application/json`）。
  DSH 的 auto 协商会**直接走到这条现代线**，不需要你配任何协议版本。
* `Accept` 里两个类型都写上（上面这条就是这么写的）：只声明一种会 **406**，body 是
  `Not Acceptable: Client must accept both application/json and text/event-stream`
  —— 根因、完整矩阵与替代路径见 §三。
* **不需要先 `initialize`**：服务端是**无状态**的（`stateless_http=True`，不发
  `Mcp-Session-Id`），一条 `tools/list` 就成。旧线的 `initialize` 也能用（四个旧版本原样
  回显，见 §三），但那不是前置条件。
* 要看另一个账本，追加 `-H "X-Ledger-Id: <账本 id>"`；不追加就是当前激活账本。

**③ 客户端里看** —— 接入成功后，模型工具列表里的名字通常是 `mcp__ledgerark__<tool>`
（前缀取决于客户端里配置的服务器名）；`<tool>` 是**服务端的原始工具名**，服务端并不知道
这个前缀。

**分类口径**：按**读 / 写**两族理解 —— 写族当前**只有一个**：「记一笔流水」
（`create_transaction`）；读族按业务域粗分是「账本与身份 / 账户科目 / 流水 / 聚合读模型 /
账务口径 / 基础目录 / 模块状态」。**族边界与成员都不在本页写死**：每个工具的用途以它自己的
`description` 为准（客户端展示的就是它），数量与名字一律回 `tools/list` 现取 —— 上面的
分类只是**怎么读**，不是清单（为什么不抄：见下面那条 🚨）。

> 🚨 **不要把 `tools/list` 的结果抄进文档再当规矩用。** 工具面随后端版本变，抄一份就多一处
> 静默漂移点；这个仓库已经在「同一批数字抄三处」上栽过多次（见 [文档中心索引](../README.md)
> 的「文档改动的两条硬规矩」）。

---

## 六、安全与限制

| 项 | 说明 |
| --- | --- |
| **没有独立凭证** | MCP 不引入第二套 token；「能连上 MCP」的凭证 = 「能调这个账号全部 API」的凭证 |
| **撤销即断开** | 「设置 · 用户」里撤销或**重置** API Token ⇒ 所有持旧 token 的 MCP 客户端下一次请求即 401。**这是唯一的断连开关**，没有一个「MCP 连接列表」需要你清理 |
| **明文只出现一次** | 生成 / 重置时显示一次；库里只存 SHA-256。忘了只能重置（旧 token 立即失效） |
| **账本边界** | 与网页端同一套 `scope()`：默认账本 / `X-Ledger-Id` / 越权 403；看不到别人的账本 |
| **写工具只有一个，但它真的落账** | 写族当前只有「记一笔流水」（`create_transaction`，以 `tools/list` 为准）。它复用 REST 侧**同一份**契约模型（`TransactionIn`）与同一个 `transactions.create_transaction` ⇒ 校验 / 精度 / 记账腿与网页端一字不差；但这也意味着**接上 MCP ≠ 只读挂载**，模型可以真的记一笔账 |
| **工具失败是「结果」，不是「崩溃」** | 可预期的失败（不存在的流水 / 缺账户 / 非法日期 / 越权账本）走 `isError`，**HTTP 仍是 200**，正文写明原因（模型看得见才能自我纠正）；只有真 bug 才是 5xx / 崩溃语义。⇒ 排查**别只看状态码**（见 §九） |
| **走 HTTPS** | token 在 `Authorization` 头里明文传输：自托管请按 [../../deploy/README.md](../../deploy/README.md) 上 nginx + TLS，不要把 `/api/mcp` 裸露在公网明文端口上（远程客户端经反代时还要看一眼 §七）。⚠️ 传输层自带的 DNS rebinding 防护**被刻意关掉**（部署域名事先不可知，开着会让生产收到 421 而症状隐蔽）⇒ **唯一的门禁就是 Authorization**，这条不是可选项 |
| **审计：MCP 调用完全不记** | `/api/mcp` 在 `domain/audit.py` 的 `_SKIP_PATHS` 里 ⇒ **一条日志都不产生**（理由与代价见下面那条 🚨） |
| **不做** | MCP 专用 token / 按工具粒度的权限 / 「MCP 会话管理」端点 |

> 🚨 **审计为什么排除 `/api/mcp`，以及代价。** 审计中间件的判据**只有 `method + path`**
> （见 [操作日志.md](操作日志.md) §二），而 `/api/mcp` 是**一条路径承载全部工具调用**的
> RPC 入口：纯读的 `tools/list` / 查询工具与唯一的写工具 `create_transaction` 全走
> `POST /api/mcp` —— 不排除的话，DSH 每同步一次工具清单就长一条「新增数据 · other」的
> **假记录**（实测连发 3 条纯读 `tools/list` 就落 3 行），而且 `user_id` 还是 `NULL`
> （审计侧只解 JWT，而 MCP 默认用 `lat_` 令牌）。所以按「这句话在日志里说不说得通」的
> 既有判据，它被**整条排除**。
>
> **代价如实登记**：MCP 那条唯一的写工具也因此不再单独留痕。接受它，依据是两条 ——
> ① 流水行自己带 `user_id`，「谁记的这笔账」在**数据层**仍留痕（丢的只是「这次调用」本身）；
> ② `lat_` 令牌下的 REST 写操作本来就没有操作人（既有缺口，见
> [操作日志.md](操作日志.md) §九），MCP 侧并不会更差。

---

## 七、经反向代理部署（远程客户端）

客户端与后端**不在同一台机器**上时（Cursor / Claude Code 装在笔记本、账本跑在服务器），
`127.0.0.1` 够不着，必须走一个对外的地址（通常 nginx + TLS，见
[../../deploy/README.md](../../deploy/README.md)）。这一节说清「哪一半代码已经替你做了、
哪一半必须你自己配」。

### 7.1 症状：直连一切正常，经反代就卡住

`GET /api/mcp` 是**长连 SSE 流**（客户端用它收服务端通知），`POST /api/mcp` 在旧协议线上
也回 SSE。而 nginx 默认 `proxy_buffering on`，会把流**攒在代理的缓冲区里** ⇒ 表现是
「握手 / 工具调用一直卡到超时」，而**服务端日志一切正常、直连也一切正常** —— 本地根本
复现不出来（这正是它难查的原因）。

### 7.2 代码已经做了的那一半：`X-Accel-Buffering: no`

`/api/mcp` 的**每一条响应**都带 `X-Accel-Buffering: no`：

* `nginx` 认这个头 ⇒ 对**这一条响应**关闭 `proxy_buffering`（等价于给这个 location 写
  `proxy_buffering off`）。**所以多数情况下你不改 nginx 也能拿到流式响应。**
* 它由 `backend/app/mcp.py::_NoProxyBuffering` 在 `http.response.start` 阶段追加（响应头
  发出后就改不动了，所以是 ASGI `send_wrapper`，不是 `@app.middleware("http")`）。
* 作用域**只挂在这条路由上**：普通接口与静态资源**不带**这个头 ——
  `backend/tests/mcp_test.py` §7 有一条对照断言钉住「没有顺手做成全局中间件」。
* 其它反代（Caddy / Apache / Traefik）不认识这个头，会原样透传或忽略 —— 无害，但也不生效。

### 7.3 代码管不了的那一半（要自己配）

`X-Accel-Buffering` 只管「缓冲」；另外两件事在 nginx 的配置里，代码替不了：

| 项 | 不配会怎样 |
| --- | --- |
| `proxy_read_timeout` | 本项目 `deploy/nginx.conf` 是 **180s**、nginx 默认 **60s**：长连 GET 会被**反代先掐断**（服务端日志里什么都看不到） |
| `proxy_http_version` | nginx 默认是 **1.0**；流式响应与 upstream keep-alive 都需要 **1.1** |

可自行添加的片段（放在 `server {}` 里，**与** `location /api/` **并列**单独一条）：

```nginx
location = /api/mcp {
    proxy_pass http://ledger_backend;            # 换成你自己的 upstream 名 / 地址
    proxy_http_version 1.1;                      # 默认 1.0：流式 + upstream keepalive 都要 1.1
    proxy_buffering off;                         # 应用侧已发 X-Accel-Buffering: no，这条是显式版
    proxy_read_timeout 3600s;                    # 长连 GET 别被 60s / 180s 掐断
    proxy_cache off;                             # 与 `location /api/` 同一条纪律
    add_header Cache-Control "no-store" always;  # 精确匹配会绕过 `location /api/`，这条要自己带上
}
```

> 🚨 **如实标注：本机没有 nginx，上面这段片段没有做过 `nginx -t` 语法校验**，也没有在真实
> 反代后面跑过 MCP 客户端。它只是把 `backend/app/mcp.py` 注释里点名的两半（超时 / HTTP 版本）
> 按 nginx 的常见写法写全 —— **请在你的环境里 `nginx -t` 通过后再 reload**。
> 同理，`deploy/nginx.conf` **有意保持原样**：不盲改一份无法在本机校验的部署配置。

两条容易忽略的规则（与 `deploy/nginx.conf` 里已有注释同源）：

* `location = /api/mcp` 是**精确匹配**，优先级高于 `location /api/`（前缀）与正则 —— 所以
  它能单独拿到上面这些指令，而不影响其它接口。
* ⚠️ **你在 location 里写了 `add_header` 之后，`server` 级那几条安全头（HSTS / nosniff …）
  在这条 location 里不再继承**（nginx 的 `add_header` 只在当前层级**没有** `add_header`
  时才继承上一层）。要不要在这一条里重复声明，按你的部署决定 —— 这与 `deploy/nginx.conf`
  里既有那句注释是同一条规则。

> 📌 **Cloudflare / 其它 CDN 也可能缓冲**：`X-Accel-Buffering` 只对 nginx 生效。遇到
> 「加了头还是卡」的情况，先绕过 CDN 直连一次，把问题定位到哪一层。

---

## 八、已知边界（如实登记，不是待办清单的遗漏）

| 边界 | 现状与理由 |
| --- | --- |
| **只有 streamable-http** | 服务在自家后端里，没有 stdio 可执行文件；本地调试请用 curl 或 MCP 客户端，不要照 stdio 去配 |
| **权限粒度 = 用户级** | 组织 / 企业级权限未落地（`/api/orgs` 未实施，见 [多账本与企业级用户体系设计.md](多账本与企业级用户体系设计.md)）⇒ MCP 的可见范围 = 个人账本 + 已加入的共享账本，没有「按工具授权」这一层 |
| **工具清单不进文档** | 有意为之，见 §五。读到任何「N 个工具」的说法（**本页连数量都不写**），请回 `tools/list` 复核 |
| **「MCP 配置」页不产生凭证** | token 的生成 / 撤销**只做一个入口**（设置 · 用户）；页面只展示状态（前缀 / 更新时间），读不到也不需要明文 —— 两处都能改 token 必然会「两边状态不一致」 |
| **lifespan 没跑 ⇒ 503** | 端点的会话管理器夹在宿主 `lifespan()` 里起停（Starlette 不会跑挂载子应用的 lifespan）。所以「应用对象建好但没进过 lifespan」的形态（例如直接 `import` 后拿客户端打）会得到 **503「MCP 服务端尚未启动」**，而不是 SDK 的「Task group is not initialized」；启动日志里有 `MCP 会话管理器已启动` 一行可对照 |
| **反代配置不随仓库发布** | `deploy/nginx.conf` **有意不含** `location = /api/mcp` —— 那段无法在本机校验（本机无 nginx）。应用侧只保证 `X-Accel-Buffering: no`；超时 / HTTP 版本要用户自己加，片段与「未做 `nginx -t`」的标注见 §七 |
| **客户端支持面是文档快照** | §二的配置文件路径 / 字段名取自各客户端官方文档（取值日期 2026-10-21），客户端版本迭代会让它们变旧；**没有逐客户端做过端到端实测**（唯一端到端验过的是 DSH），未确认项见 §3.4 |
| **与 API Token 同一信任级别** | 它本来就是给脚本 / 外部集成用的；MCP 只是其中一个调用方，没有更高的权限，也没有更低的 |
| **401 覆盖的是 MCP，不是全站** | 「缺失令牌 ⇒ 401」是**本端点**的契约。项目里其余业务路由仍依赖「带上令牌才有隔离」那条口径（见 [多用户.md](多用户.md) §九⑤），两者不要混读 |

---

## 九、验证

改鉴权 / 账本边界时，这四条是**契约级**的，逐条重跑：

```bash
# ① 工具面（唯一真相源）：应返回工具清单
curl -sS -N -X POST "https://<站点>/api/mcp" \
  -H "Authorization: Bearer lat_xxxx" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

# ② 缺令牌 ⇒ 401（不能是 200，更不能匿名返回账本数据）
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "https://<站点>/api/mcp" \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

# ③ 乱写 token ⇒ 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "https://<站点>/api/mcp" \
  -H "Authorization: Bearer lat_not-a-real-token" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

# ④ X-Ledger-Id 指向自己无权 / 不存在的账本 ⇒ 403（不是静默换成本账）
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "https://<站点>/api/mcp" \
  -H "Authorization: Bearer lat_xxxx" -H "X-Ledger-Id: l_does_not_exist" \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

> 📌 重置过 API Token 之后，第 ① / ④ 条要用**新的** token 重跑；拿旧 token 去跑会得到
> **401**（而不是 200）—— 那正是「撤销即断开」在起作用，不是回归。
> （`backend/tests/mcp_test.py` §2 把这条钉住了：撤销后**立刻** 401，而同一账号的登录 JWT
> 不受影响 —— 两条凭证互相独立。）

> 📌 **④ 有个近亲容易误判**：请求头 `X-Ledger-Id` 越权回 **403**，但**工具参数** `ledgerId`
> 越权是 **HTTP 200 + `isError`**「无权访问该账本」。同理，工具的可预期失败（不存在的流水 /
> 缺账户 / 非法日期）HTTP 也都是 200 —— **判「有没有拦住」要看工具结果的 `isError`，
> 不能只看状态码。**

服务端自己的回归（自起临时实例，不碰 `data/ledger.db`）：

```bash
cd backend && python3 tests/mcp_test.py
# 六节：装配约束 / 鉴权同源 / 协议面（旧线 + 现代线） / 工具集全量可调 / 写往返 / 账本维度
```