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
                       ├─ dsh            子进程 dsh --profile headless --json
                       └─ echo           内置自检（零外部依赖）
```

## 目录

| 文件 | 作用 |
| --- | --- |
| `services/frameworks.py` | **注册表**：每个框架声明驱动方式、配置字段、可用性判据。路由的唯一入口 |
| `services/orchestrator.py` | 会话编排：建/取会话、记用户消息、**异常转 error 事件**、落库、发 `done` |
| `services/openai_runner.py` | OpenAI 兼容框架的事件生成器 + 连接测试 |
| `services/dsh.py` | DeepSeek Harness 框架（子进程驱动，NDJSON → 本模块事件） |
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
  供 dsh 挂载（**未实现**）。
* **DSH 是带文件 / 终端工具的编码 Agent**，其「工作目录」指向哪里它就可能读写哪里。
  设置页字段提示里写明了这一点。
* 框架的**凭据存在账本级** `ledger_settings.module_settings`（每本账一份），
  API Key 对前端**掩码下发**（`serializers._emit_ai_keys` + `_mask_secret`）。

## 加一个框架要动什么（一览）

| 层 | 需要改动 |
| --- | --- |
| 注册表 | ✅ 加一条声明 |
| 框架实现 | ✅ 新建一个模块（`stream` + `test`） |
| **路由** `routers/ai_assistant.py` | ❌ **零改动**（只认注册表） |
| **前端**（设置页 + 对话面板） | ❌ **零改动**（字段由后端下发，事件协议统一） |
| 序列化下发 | ❌ 零改动（按登记表通用） |
| 仅当需要新配置键 | ⚠️ 上表第 3 步那几处机械登记（护栏会盯着） |

护栏：`tests/ai_framework_test.py`（13 项）；驱动契约完整性、字段三处对齐、
例外表不许漂移。**漏登记会在测试里指名道姓报出来，而不是等用户「填了却不生效」。**
