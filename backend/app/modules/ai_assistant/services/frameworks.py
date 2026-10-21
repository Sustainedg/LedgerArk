"""AI 助手**框架注册表** —— 「用哪个 Agent 框架跑对话」的唯一真相源。

它是什么
--------
一个框架 = 一条**声明**（本文件的一张表）+ 一个**事件生成器**（它自己的模块）。
表里声明的不只是「界面上显示什么」，还包括**怎么算配好了、怎么跑、怎么测**：

    runner       (module, func) —— async 事件生成器，签名 (repos, req, cfg, conv_id)
    tester       (module, func) —— async 连接测试，签名按框架自便
    configured   (cfg) -> bool  —— 「这个框架现在能不能跑」
    fields       界面表单字段  —— 前端据此**动态渲染**，不用改前端

⇒ 路由层**不认识任何框架名**：它只做 ``runner_for(cfg["framework"])`` 取函数、
执行、转发事件。所以「加一个框架」在**执行层**是零路由改动的。

⚠️ **别把这句话读过头**（本文件早先就是这么过度宣称的，被自己抓出来过）：
「加框架零改动」只对**执行层 + 表现层**成立。这个仓库把每个设置键都
**显式类型化**（``SettingsPatch`` 逐字段声明 + ``MODULE_SETTINGS_OWNERS``
逐键登记 + ``module_settings_test`` 冻结键数），这是刻意的纪律 ——
代价是**新增配置键**仍要按老规矩走一遍：

    frameworks.py 加条目（含 fields）
    → schemas/contracts.py 加字段（带 max_length）
    → services/ledger.py 加归一（空串 → None）
    → services/serializers.py 加下发
    → services/module_settings.py 登记归属
    → tests/module_settings_test.py 更新冻结的键数

**框架若不需要新配置键**（复用 ``ai_framework`` 之外的既有键，或干脆不配置），
那连上面那串都不用走 —— 真的只加一张表 + 一个生成器。
"""
from __future__ import annotations

import importlib
import importlib.util
import os
from typing import Any, Callable

#: 默认框架（老配置里没有 ``ai_framework`` 时用它 —— 与既有行为完全一致）
DEFAULT_FRAMEWORK = "openai"


def _acp_url(cfg: dict[str, Any] | None) -> str:
    """生效的 ACP WebSocket 端点：配置优先，其次环境变量，最后空（= 没配）。

    环境变量兜底的意义与旧实现里的 ``LEDGER_AI_DSH_COMMAND`` 相同：容器化部署
    可以直接把端点写进 compose，不必先登进界面点一遍。
    """
    if cfg and (cfg.get("acp_url") or "").strip():
        return str(cfg["acp_url"]).strip()
    return (os.getenv("LEDGER_AI_ACP_URL") or "").strip()


def _acp_available(cfg: dict[str, Any] | None) -> bool:
    """DeepSeek Harness 框架是否**配好了**。

    判据两条，都不做网络探测：
      · 填了 WebSocket 端点（``configured`` 会被「框架清单」接口逐框架调用，
        在里面做网络探测等于让设置页变慢，而且「暂时连不上」也不该让框架从
        界面上消失 —— 那是「测试连接」按钮的活）；
      · 本进程真的有 ``websockets`` 依赖。「本地 import 存在不存在」不是网络
        探测，而缺了它这个框架**一定**跑不起来：现在不说，用户就得靠一次
        「测试连接」失败才发现。
    """
    if not _acp_url(cfg):
        return False
    return importlib.util.find_spec("websockets") is not None


#: 框架清单。``fields[].key`` 一律是 ``module_settings`` 里的**原键名**。
FRAMEWORKS: tuple[dict[str, Any], ...] = (
    {
        "id": "openai",
        "label": "OpenAI 兼容接口",
        "kind": "http_chat",
        "tools": True,
        "summary": "直接调用 OpenAI / DeepSeek / 通义 / 本地 Ollama 等任何 "
                   "OpenAI 兼容的 /chat/completions。由 LedgerArk 注入查账、记账、"
                   "修改设置、操作报表中心等工具（Function Calling）。",
        "fields": [
            {"key": "ai_base_url", "label": "API Base URL", "type": "text",
             "placeholder": "https://api.openai.com/v1",
             "hint": "留空 = OpenAI 官方地址。DeepSeek 填 https://api.deepseek.com/v1，"
                     "本地 Ollama 填 http://localhost:11434/v1"},
            {"key": "ai_api_key", "label": "API Key", "type": "password",
             "placeholder": "sk-...", "required": True,
             "hint": "空串 = 清除已保存的 Key"},
            {"key": "ai_model", "label": "模型", "type": "text",
             "placeholder": "gpt-4o-mini",
             "hint": "如 gpt-4o-mini / deepseek-chat"},
        ],
        "runner": ("openai_runner", "stream"),
        "tester": ("openai_runner", "test"),
        # 助手侧落库由谁负责，见下方 assistant_persistence() 的说明
        "assistant_persistence": "runner",
        "configured": lambda cfg: bool(cfg.get("api_key")),
        "reason": "尚未配置 API Key，请在设置 → AI 助手里填写。",
    },
    {
        "id": "deepseek_harness",
        "label": "DeepSeek Harness（ACP）",
        "kind": "acp_ws",
        "tools": False,
        "summary": "把远端的 DeepSeek Harness 当**完整 Agent** 跑：通过 ACP（Agent Client "
                   "Protocol）over WebSocket 接入 `dsh --profile acp`，它自带模型、工具与"
                   "安全策略。账本上下文会注入任务开头；会话按 ACP 的 sessionId 续接；"
                   "凭据走 Authorization 头，模型路由按 provider/model 参数逐轮钉住。",
        "fields": [
            {"key": "ai_acp_url", "label": "ACP WebSocket 端点", "type": "text",
             "placeholder": "ws://dsh-host:3079/acp?token=YOUR_TOKEN", "required": True,
             "hint": "DSH 的 ACP 桥地址（形如 ws://主机:端口/acp?token=…）。"
                     "也认 http(s):// 写法，会自动换成 ws(s)://"},
            {"key": "ai_acp_token", "label": "访问令牌", "type": "password",
             "placeholder": "YOUR_TOKEN",
             "hint": "桥插件配了 authToken 时必填。本模块走 **Authorization: Bearer "
                     "请求头**（凭证不进 URL / 代理日志）；若你在端点里也粘了 "
                     "`?token=`，则以端点里的为准（那种传法只给老桥用）。"
                     "留空 = 不改动已保存的令牌"},
            {"key": "ai_acp_cwd", "label": "工作目录", "type": "text",
             "placeholder": "（留空 = LedgerArk 仓库根，仅同机部署时可用）",
             "hint": "必须是**绝对路径**，而且它是 **dsh-host 那一端** 的目录"
                     "（不是 LedgerArk 本机的路径）。DSH 会把它当作工作目录、"
                     "可能读写其中的文件，请只指向你愿意交给它的目录"},
            {"key": "ai_acp_provider", "label": "模型提供方（可选）", "type": "text",
             "placeholder": "agent2api",
             "hint": "留空 = 用 dsh-host 上 DSH 当前的模型路由。这里填的值会**覆盖**"
                     "端点里粘的同名参数（桥对重复参数取首个值，混着用会得到谁也"
                     "不想要的混合路由）。对端桥配了 allowedModels 白名单时，名单外的"
                     "路由会被拒（HTTP 403）—— 注意**留空**时用的部署默认路由同样"
                     "要过白名单"},
            {"key": "ai_acp_model", "label": "模型（可选）", "type": "text",
             "placeholder": "deepseek-v4.1-flash",
             "hint": "与「模型提供方」成对使用。ACP 的模型路由**不随会话持久化** —— "
                     "本模块每一轮连接都会重发，并在恢复出的会话上校对生效模型；"
                     "留空 = 对端默认模型"},
            {"key": "ai_acp_timeout", "label": "单次超时（秒）", "type": "number",
             "placeholder": "600", "hint": "Agent 任务比单次 LLM 调用慢，给宽裕一点"},
            {"key": "ai_acp_approval", "label": "工具授权应答", "type": "text",
             "placeholder": "allow",
             "hint": "DSH 在执行需要授权的操作时会发起权限申请。allow = 自动允许，"
                     "reject = 自动拒绝（Agent 会拿不到结果）。留空 = allow"},
        ],
        "runner": ("acp", "stream"),
        "tester": ("acp", "test"),
        "assistant_persistence": "runner",
        "configured": _acp_available,
        "reason": "还没填 ACP WebSocket 端点（设置 → AI 助手 → ACP WebSocket 端点），"
                  "例如 ws://dsh-host:3079/acp?token=YOUR_TOKEN。",
    },
    {
        "id": "echo",
        "label": "自检回声（无需模型）",
        "kind": "builtin",
        "tools": False,
        "summary": "内置诊断框架：不调用任何外部服务，把消息原样回显。用于在没配模型时"
                   "验证对话链路、流式渲染与界面本身是否正常。它需要的配置键是**零个** —— "
                   "也是「加框架不用改路由」的活例。",
        "fields": [],
        "runner": ("echo_runner", "stream"),
        "tester": ("echo_runner", "test"),
        "assistant_persistence": "orchestrator",
        "configured": lambda cfg: True,
        "reason": "自检框架无需配置。",
    },
)


def framework_ids() -> tuple[str, ...]:
    return tuple(f["id"] for f in FRAMEWORKS)


def framework_by_id(fid: str | None) -> dict[str, Any] | None:
    if not fid:
        return None
    return next((f for f in FRAMEWORKS if f["id"] == fid), None)


def normalize_framework(fid: str | None) -> str:
    """把可能是空 / 未知的框架 id 归一成合法值（未知 ⇒ 默认）。"""
    return fid if framework_by_id(fid) else DEFAULT_FRAMEWORK


def _late(ref: tuple[str, str]) -> Callable:
    """``(模块名, 函数名)`` → 真正的可调用对象（**延迟导入**）。

    延迟的意义：注册表因此不背任何框架实现的导入依赖 —— 加框架时
    不必担心 import 顺序 / 循环，也不会因为某个框架的可选依赖缺失
    （如没装 httpx）导致整张表都 import 不起来。
    """
    mod_name, func_name = ref
    mod = importlib.import_module("." + mod_name, __package__)
    return getattr(mod, func_name)


def runner_for(fid: str | None) -> Callable:
    """取该框架的事件生成器。**这是路由与框架实现之间的唯一接口。**

    签名：``async (repos, req, cfg, conv_id) -> AsyncIterator[dict]``
    产出内容类事件（content_delta / thinking / status / tool_start /
    tool_result / error）；会话生命周期与 done 由 ``orchestrator`` 负责。
    """
    f = framework_by_id(normalize_framework(fid))
    # 🚨 启动期护栏：没声明「助手侧回复由谁落库」就**直接报错**。
    #    这个字段一旦漏掉，表现是「回复在界面上看得见、刷新就没了」——
    #    不报错、不崩，最难查。宁可加框架时当场炸，也不要静默丢消息。
    if f.get("assistant_persistence") not in ("runner", "orchestrator"):
        raise ValueError(
            f"框架 {f['id']!r} 未声明 assistant_persistence（取值为 'runner' 或 'orchestrator'）。"
            f"见 frameworks.py 的 assistant_persistence() 说明。")
    return _late(f["runner"])


def assistant_persistence(fid: str | None) -> str:
    """助手侧回复由谁写进会话 —— 框架必须显式声明，二选一：

    ``"runner"``       生成器自己落库。适合**需要额外历史行**的框架：
                       OpenAI 要把 ``assistant(tool_calls)`` 与 ``tool`` 行也存下来，
                       下一轮模型才看得到工具上下文 —— 这件事只有它自己清楚。
    ``"orchestrator"`` 生成器只产 ``content_delta``，由编排层把**累积正文**
                       落成一条 assistant 消息。框架作者什么都不用做。

    默认（缺省 / 非法）= ``"orchestrator"``：**丢消息比多一条更糟**，
    所以兜底偏向「编排层一定帮你存」。
    """
    f = framework_by_id(normalize_framework(fid))
    return f.get("assistant_persistence") if f.get("assistant_persistence") == "runner" else "orchestrator"


def tester_for(fid: str | None) -> Callable:
    """取该框架的连接测试函数。"""
    f = framework_by_id(normalize_framework(fid))
    return _late(f["tester"])


def is_configured(fid: str | None, cfg: dict[str, Any] | None = None) -> bool:
    """当前所选框架能不能跑（判据由框架自己声明，路由不做 if/else）。"""
    f = framework_by_id(normalize_framework(fid))
    cfg = cfg or {}
    try:
        return bool(f["configured"](cfg))
    except Exception:  # noqa: BLE001 —— 判据本身出错不该炸掉整个对话入口
        return False


def reason_for(fid: str | None, cfg: dict[str, Any] | None = None) -> str:
    """没配好时给用户看的原因。

    默认用框架自己声明的 ``reason``。ACP 例外 —— 它的原因要**带上生效端点**
    （用户可能填了个连不上的地址，只说「没配置」会误导；而「没填」时这里
    显示的是环境变量兜底的值，能一眼看出「是不是 compose 里配错了」）。
    """
    f = framework_by_id(normalize_framework(fid))
    if f["id"] == "deepseek_harness":
        if importlib.util.find_spec("websockets") is None:
            return ("缺少 Python 依赖 websockets（pip install -r backend/requirements.txt）："
                    "DeepSeek Harness 框架走 ACP over WebSocket，没有它跑不起来。")
        url = _acp_url(cfg)
        return (f"还没配置 ACP WebSocket 端点（当前值：{url or '（空）'}）："
                f"请在设置 → AI 助手里填写，例如 ws://dsh-host:3079/acp?token=YOUR_TOKEN。")
    return f.get("reason") or "该框架当前不可用。"


def availability(fid: str, cfg: dict[str, Any] | None = None) -> tuple[bool, str]:
    """该框架在这台机器上跑不跑得起来。返回 ``(可用, 不可用原因)``。"""
    if is_configured(fid, cfg):
        return True, ""
    return False, reason_for(fid, cfg)


def describe(fid: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """给前端的框架描述（含可用性与原因）。**不含任何凭据值**。"""
    f = framework_by_id(normalize_framework(fid))
    available, reason = availability(f["id"], cfg)
    return {
        "id": f["id"],
        "label": f["label"],
        "kind": f["kind"],
        "tools": bool(f.get("tools")),
        "summary": f["summary"],
        "fields": f["fields"],
        "available": available,
        "unavailableReason": reason,
    }


def all_described(cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return [describe(f["id"], cfg) for f in FRAMEWORKS]


__all__ = [
    "DEFAULT_FRAMEWORK",
    "FRAMEWORKS",
    "framework_ids",
    "framework_by_id",
    "normalize_framework",
    "runner_for",
    "tester_for",
    "assistant_persistence",
    "is_configured",
    "reason_for",
    "availability",
    "describe",
    "all_described",
]
