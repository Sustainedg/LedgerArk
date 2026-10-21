# ai_assistant —— AI 助手（可关停模块）

让用户用自然语言**查账 / 记账 / 改设置 / 操作报表中心**。由一个可选的
**Agent 框架**驱动，框架在「设置 → AI 助手」里切换。

```
设置页（数据驱动）
   └─ GET /api/ai-assistant/frameworks ── 注册表下发的字段 → 动态渲染表单
对话
   └─ POST /api/ai-assistant/chat
        └─ frameworks.runner_for(ai_framework)      ← 路由**只认注册表**
             └─ services/orchestrator.py             ← 会话生命周期（各框架共用）
                  └─ runner(repos, message, cfg, conv_id) → 事件流
                       ├─ openai_runner   HTTP /chat/completions + Function Calling
                       ├─ acp            ACP over WebSocket（远端 dsh --profile acp）
                       └─ echo           内置自检（零外部依赖）
```

## 目录

| 文件 | 作用 |
| --- | --- |
| `services/frameworks.py` | **注册表**：每个框架声明驱动方式、配置字段、可用性判据。路由的唯一入口 |
| `services/orchestrator.py` | 会话编排：建/取会话、记用户消息、**异常转 error 事件**、落库（**边流边写 + `finally` 收尾**，见下节）、发 `done` |
| `services/openai_runner.py` | OpenAI 兼容框架的事件生成器 + 连接测试 |
| `services/acp.py` | DeepSeek Harness 框架（**ACP over WebSocket**：initialize → session/new（或 resume）→ session/prompt，session/update → 本模块事件；凭据走 `Authorization: Bearer` 头，模型路由按 `provider/model` 逐轮钉住） |
| `services/echo_runner.py` | 自检框架（不调外部服务，用于验证链路与界面） |
| `services/llm.py` | OpenAI 兼容框架的 HTTP/SSE 客户端 + 配置读取 |
| `services/executor.py` | LedgerArk 工具派发（查账 / 记账 / 改设置 / 报表） |
| `services/conversation.py` | 会话与历史（存账本级 `module_settings.ai_conversations`） |
| `domain/tools.py` | 14 个工具的 JSON Schema（Function Calling） |
| `domain/context.py` | 给模型的账本上下文摘要 |

## 事件协议（**所有框架产出同一套**，前端不必区分）

| 事件 | 含义 |
| --- | --- |
| `conversation_id` | 会话 id（**编排层**发，框架不发） |
| `status` | 进度（驱动「正在思考…」提示） |
| `thinking` | 推理文本（UI 折叠展示） |
| `content_delta` | 正文增量 |
| `tool_start` / `tool_result` | 工具调用开始 / 结果 |
| `error` / `done` | 出错 / 结束（`done` 由编排层发） |

## 落库时机（2026-10-21 修「刷新时正在进行的对话就没了」）

整条 SSE 是**一次请求**，所有写都挂在请求级会话上，正常由 `SessionCommitMiddleware`
在响应体发完之前统一提交。问题出在客户端**中途刷新**：

* 浏览器丢掉这条 fetch ⇒ Starlette 取消流任务、生成器被丢弃；
* 中间件永远等不到「正常收尾」那一刻 ⇒ 这一轮的写**全部回滚**；
* 表现就是「回复明明在屏幕上滚过，刷新后库里一个字都没有」，而且不报任何错。

所以落库不再全押在请求末尾（`orchestrator.orchestrate`）：

| 时机 | 做了什么 | 为什么 |
| --- | --- | --- |
| 用户消息写入后 | **立刻提交** | 用户自己刚打出去的那句最不该丢；它是「我说过」的唯一凭据 |
| 流式正文（`content_delta`） | 按 `_STREAM_FLUSH_INTERVAL`（0.25s）节流，**原地更新同一条** assistant 消息 + 提交 | 增量事件是高频的（一条长回答几百帧），每帧提交会把 SQLite 的写放大成灾；而丢数据的窗口只要小于「人眼能察觉的一次刷新」就够了。**不是每帧一条** —— 那会把会话刷成碎片 |
| 收尾（`finally`） | 补齐正文再交一笔 | 正常跑完 / 异常 / **生成器被丢弃**（`GeneratorExit`）都会走到 `finally`，循环之后的代码则不会。这一节刻意写成**无 `await` 的同步段**：取消投递不进来，这笔提交一定做得完 |
| `persist_mode="runner"` | 按「本轮新增消息里已存的 assistant 正文」算**差额**补写，并**无条件提交** | 框架侧同样是「跑完才写」，流被切断时连写都没跑到；而**正常路径**判据命中 ⇒ 什么都不做（不重复落库） |

提交失败**不静默**：`_checkpoint()` 返回 `False` 时编排层发一条 `error` 事件
（否则用户看到的是「屏幕一切正常、刷新后什么都没了」）。

前端的另一半（同一个需求的前端侧）：刷新后要把用户**送回**那个会话 ——
当前会话 id 按账本记在 `localStorage`（`ai_active_conv:<ledgerId>`，切账本不串），
启动时恢复并自动打开弹窗；**恢复失败不静默**（面板里常驻错误条 + 一次性 toast，
且锁住「自动载入最近一个会话」，否则错误提示会被它抹掉、用户看到的是**另一个**
会话却以为是历史丢了）。这两件事都收在 `frontend/js/core/ai-assistant.js`。

## 全屏聊天页（前端，`#/ai_chat`）

弹窗只有 400×600，塞不下「历史会话列表」。所以另有一个**全屏独立页**
`frontend/js/views/ai-chat.js`（`VIEWS` 里 `hidden: true` ⇒ 不进侧栏，
入口是弹窗头部的 `#ai-fullscreen` 放大按钮）：

* 左栏历史会话列表（切换 / 删除 / 清空）+ 右栏消息与输入；
* **不复制一份聊天实现** —— 它只挂到 `core/ai-assistant.js` 抽出的**模块级单例
  控制器**上（`getChatController().attach({messagesEl, inputEl, sendBtnEl, ...})`），
  弹窗与全屏页是两个挂载点、同一份状态。两份实现必然漂移（弹窗显示得出、全屏页
  显示不出，或反过来）；
* id 与弹窗**另起**（`#ai-chat-messages` vs `#ai-messages`）：两者会同时存在于
  DOM 里，沿用同一套 id 就是重复 id（非法 HTML），且 `$('#ai-input')` 会抓到弹窗
  那一个 ⇒ 「在全屏页打字，字进了弹窗」。class 沿用弹窗的，样式直接复用；
* 模块关停时 `VIEW_RENDERERS.ai_chat` 的 `guard` 退回总览（后端不注册路由时是
  **404 而非 500**，硬渲染会变成「加载失败：404」—— 把「按设计关停」渲染成
  「服务出故障」）。

## 怎么新增一个 Agent 框架

### 1. 写它的生成器（唯一必须新写的代码）

新建 `services/<框架>.py`，实现两个函数：

```python
async def stream(repos, message, cfg, conv_id) -> AsyncIterator[dict]:
    """产出上面的内容类事件；会话生命周期不用管（orchestrator 负责）。"""

async def test(repos, cfg) -> dict:
    """连接测试，返回 {"ok": bool, ...}。别在这里跑真实任务（会花钱 / 动文件）。"""
```

**助手侧的回复由谁落库**，看下面的 `assistant_persistence` 怎么声明：

* `"orchestrator"` —— 你什么都不用做，编排层把累积的 `content_delta` 落成一条消息。
* `"runner"` —— 你自己 `conversation.append_message(...)`。选它的理由是**需要额外历史行**
  （OpenAI 要存 `assistant(tool_calls)` 与 `tool` 行，下一轮模型才看得到工具上下文）。

### 2. 在 `services/frameworks.py` 加一个条目

```python
{
    "id": "hermes", "label": "Hermes", "kind": "subprocess", "tools": False,
    "summary": "一句话说明它是什么、怎么跑。",
    "fields": [ {"key": "ai_hermes_endpoint", "label": "端点", "type": "text",
                 "placeholder": "...", "hint": "..."} ],
    "runner": ("hermes", "stream"),      # (模块名, 函数名)，**延迟解析**
    "tester": ("hermes", "test"),
    "configured": lambda cfg: bool(cfg.get("hermes_endpoint")),
    "reason": "还没填端点。",
    "assistant_persistence": "orchestrator",
}
```

`fields[].type` 只支持 `text` / `password` / `number`（前端 `renderField` 对应三种控件）。

### 3. 若框架**需要新的配置键**，按仓库纪律登记

这个仓库把每个设置键都**显式类型化**（不是自由 dict），所以新键要走一遍机械登记。
**漏了会静默失败**（输入框回填空白 / 值写不进去 / 没做归一），所以有护栏兜着：

```bash
cd backend && python3 tests/ai_framework_test.py    # 漏哪一步它会直接告诉你
```

| 步骤 | 文件 |
| --- | --- |
| 认领键 | `services/module_settings.py` 的 `MODULE_SETTINGS_OWNERS["ai_assistant"]` |
| 加类型化字段（带 `max_length`） | `schemas/contracts.py` 的 `SettingsPatch` |
| 归一（空串 → None、长度夹取） | `services/ledger.py` 的 `_AI_LIMITS`（**不在表里则默认 256**） |
| 下发到前端 | **不用改**：`serializers._emit_ai_keys()` 按登记表通用下发 |
| 冻结键数 | `tests/module_settings_test.py` 的「模块键 = N」 |

**框架若不需要新配置键，第 3 步整段可以跳过** —— 只加一张表 + 一个生成器，
路由、前端、序列化都不用碰（`echo` 就是活例：`fields: []`）。

## 边界（写在这里避免误读）

* **不是多 Agent 协作。** 一次对话由**一个**框架驱动，可以换驱动方；
  没有子 agent、没有 agent 间委派、没有编排器调度多个 agent。
* **DSH 框架下 AI 没有 LedgerArk 的账本工具** —— 它自带工具集。账本上下文会注入
  任务开头供参考；要让 DSH 真正调账本工具，得把 `domain/tools.py` 做成 MCP server
  供 dsh 挂载（**未实现**；ACP 侧已经预留 `mcpServers` 参数，只是本模块传空数组）。
* **DSH 框架是带文件 / 终端工具的编码 Agent**，其「工作目录」指向哪里它就可能读写哪里。
  设置页字段提示里写明了这一点。
* **DSH 框架需要对方跑着 ACP 桥**：DSH 侧的 `@local/acp-bridge` 插件把
  `dsh --profile acp` 的 stdio 桥成 `ws://<dsh-host>:<port>/acp`，
  每一连接拉起一个独立子进程、连接关闭即终止。端点 / 令牌填在设置 → AI 助手。
  两条**照抄示例会踩**的协议事实记在 `services/acp.py` 的模块注释里
  （protocolVersion 必须是整数 1；agent 反向发来的 `session/request_permission`
  不回答就会整轮挂死）。
* **桥插件 2026-10-21 升级后，客户端契约多了三件事**（本模块已同步，均实测过）：

  | 新能力 | 本模块怎么用 | 不这么做的后果 |
  | --- | --- | --- |
  | 凭证可走 `Authorization: Bearer` 头（头优先于 `?token=`） | 令牌**只进请求头**，绝不拼进 URL | 凭据留在代理 / 访问日志里 |
  | `?provider=&model=` 钉住**该连接**的模型路由 | 每轮连接都带上；留空即用对端默认 | 路由**不随会话持久化** —— 只在第一轮带 ⇒ 第二轮起**静默**跑在默认模型上 |
  | 拒绝升级时按原因分状态码（401 / 403 / 503） | `_handshake_error` 按码分诊，并带上对端响应体说明 | 403（模型不在 `allowedModels` 白名单）会被误报成「token 不对」 |

  另外 `session/set_config_option`（`configId: "model"`，`value` 是
  `'["provider","model"]'` 这样的 **JSON 字符串**）是**会话级**开关：本模块用它
  在恢复出的会话上校对生效模型（`sync_model_route`），对端忽略 URL 参数时也能纠偏。
  既有的老桥（只认 `?token=`、忽略路由参数）仍能用 —— 令牌可以自己粘进端点字段。
* **「工作目录」是 dsh-host 那一端的目录**，不是 LedgerArk 本机的 —— 所以本模块
  只校验「绝对路径」，**不**在本地查目录存不存在（跨主机部署时本地根本没有那个
  目录；实测对端自己也不校验存在性）。同机部署才会退化成「LedgerArk 里那个目录」。
* **连接测试建的会话用完即关**（`session/close`），不在 dsh-host 上留孤儿；
  真正对话用的会话**不关** —— 下一轮要靠 `session/resume` 接回去。
* 框架的**凭据存在账本级** `ledger_settings.module_settings`（每本账一份），
  API Key / ACP 令牌对前端**掩码下发**（`serializers._emit_ai_keys` + `_mask_secret`）。

## 加一个框架要动什么（一览）

| 层 | 需要改动 |
| --- | --- |
| 注册表 | ✅ 加一条声明 |
| 框架实现 | ✅ 新建一个模块（`stream` + `test`） |
| **路由** `routers/ai_assistant.py` | ❌ **零改动**（只认注册表） |
| **前端**（设置页 + 对话面板） | ❌ **零改动**（字段由后端下发，事件协议统一） |
| 序列化下发 | ❌ 零改动（按登记表通用） |
| 仅当需要新配置键 | ⚠️ 上表第 3 步那几处机械登记（护栏会盯着） |

护栏：`tests/ai_framework_test.py`（13 项）—— 驱动契约完整性、字段三处对齐、
例外表不许漂移；`tests/ai_acp_runner_test.py`（离网单测，回放真实 ACP 帧）——
协议映射、权限应答、会话续接、路由纠偏与令牌不外泄。
**漏登记会在测试里指名道姓报出来，而不是等用户「填了却不生效」。**
