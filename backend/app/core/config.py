# AI生成
"""应用配置加载。

读取顺序（后者覆盖前者）：
    代码默认值  ->  config/config.yaml  ->  环境变量

本模块同时是**配置文件唯一的读写入口**：

* ``write_driver()`` —— 运行期把 ``database.driver`` 写回 ``config.yaml``
  （设置页「存储与数据」标签用它；**重启后**才换库）。
* ``write_module()`` —— 运行期把 ``modules.<name>`` 写回 ``config.yaml``
  （设置页「模块管理」标签用它；**本进程立即生效**，见 ``core/modules_runtime.py``）。

两处写回都是**外科式改写**：只动目标那一行，注释与排版原样保留。

本模块还是**可关停模块的唯一清单**（``MODULES``）—— 默认值、设置页展示、
关停时的文案都从它长出来，避免「加个模块要改四处、漏一处就静默不一致」。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

#: 本文件位于 backend/app/core/config.py，逐级回溯定位各层目录。
#: 注意：目录层级一旦调整，这里必须同步修改，否则会静默找错 config.yaml。
CORE_DIR = Path(__file__).resolve().parent
APP_DIR = CORE_DIR.parent
BACKEND_DIR = APP_DIR.parent
PROJECT_DIR = BACKEND_DIR.parent
#: 仓库根下的配置目录（2026-10-05 从 backend/ 独立出来）。
#: 把「跑的东西」和「配的东西」分开：backend/ 只剩代码与测试，
#: 根目录一眼能分出后端 / 前端 / 数据 / 配置 / 文档。
CONFIG_DIR = PROJECT_DIR / "config"


def relative_base() -> Path:
    """配置里**相对路径**的解析基准。

    默认是 ``BACKEND_DIR``（``<仓库>/backend``）—— ``../data/ledger.db`` 由此
    解析成 ``<仓库>/data/ledger.db``。

    托管模式（版本目录布局 ``/app/releases/<Vx.y>/backend``）下必须由
    ``LEDGER_APP_ROOT=/app`` 接管，否则同一个相对路径会被解析到**版本目录里面**
    （``/app/releases/V0.06/data/ledger.db``）—— 那是另一个空库：
    现有部署升级后账本数据会「凭空消失」，且不报任何错。
    入口脚本 ``deploy/entrypoint.sh`` 负责导出这个环境变量；
    源码模式（没有它）行为与历史完全一致。
    """
    root = os.getenv("LEDGER_APP_ROOT")
    if root and root.strip():
        return Path(root.strip()).expanduser().resolve() / "backend"
    return BACKEND_DIR


def resolve_config_path() -> Path:
    """定位配置文件。

    默认 ``config/config.yaml``；``LEDGER_CONFIG_PATH`` 可指向别处。
    这个开关有两个用途：多套部署各用各的配置；以及让「切换数据库驱动」
    这类**会写文件**的操作能在临时配置上被隔离验证，不污染真实配置。

    ⚠️ 本函数只决定「**读哪个文件**」。而配置文件里的相对路径
    （``database.sqlite.path`` / ``avatar.storage_dir``）一律仍按
    ``relative_base()`` 解析 —— 见 ``build_url_for``。两件事刻意不联动：
    临时配置被换位置时，只有显式改写 ``sqlite.path`` 才会真的换库，
    不会因为「配置文件搬了个家」就静默连到别处去。
    """
    raw = os.getenv("LEDGER_CONFIG_PATH")
    if raw and raw.strip():
        return Path(raw.strip()).expanduser().resolve()
    return CONFIG_DIR / "config.yaml"


# ------------------------------------------------------------------
# 可关停的功能模块：**唯一清单**
# ------------------------------------------------------------------
#: 每一项 = 一个可以整体关停的功能模块。这份表同时喂三处，所以只能有一份：
#:   ① ``_DEFAULTS["modules"]`` —— 缺省全开，键从这里长出来；
#:   ② 设置页「模块管理」标签的卡片（name / 说明 / 关停后果）；
#:   ③ ``main.py`` 装配路由时的白名单（模块 id → router 由组装根显式给出）。
#:
#: ``impact`` 必须写**用户看得见的变化**，而不是「不注册路由」这类实现细节 ——
#: 用户在点开关之前要知道自己会失去什么。四道闸的完整清单见
#: ``docs/架构/模块化架构.md``。
MODULES: tuple[dict[str, str], ...] = (
    {
        "id": "investment",
        "label": "证券投资",
        "summary": "持仓数据 / 现金 / 投资分析 / 收益率统计 / 年度分析 / 已实现与待实现损益。",
        "entry": "#/investment",
        "impact": "侧栏「证券投资」入口与设置页「模块管理」里它的设置齿轮一并消失，"
                  "老链接 #/investment/** 会回退到总览；"
                  "账本数据与已选的投资分组全部保留，重新启用后原样恢复。",
        # 仅个人账本可用：证券投资是个人理财功能，企业账本不需要。
        "personal_only": True,
    },
    {
        "id": "installment",
        "label": "分期交易",
        "summary": "分期付款计划：每期还款、手续费、下期提醒、提前结清。",
        "entry": "#/installments",
        "impact": "侧栏「分期交易」入口与设置页「分期」标签一并消失，"
                  "老链接 #/installments/** 会回退到总览；"
                  "计划数据与已记账流水全部保留，重新启用后原样恢复。",
        # 仅个人账本可用：分期付款是个人消费金融功能，企业账本不需要。
        "personal_only": True,
    },
    {
        "id": "depreciation",
        "label": "资产折旧",
        "summary": "资产成本分摊：按期计提、累计折旧、净值。",
        "entry": "#/depreciations",
        "impact": "侧栏「资产折旧」入口消失（设置页「模块管理」里的卡片仍在，随时可重新启用），"
                  "老链接 #/depreciations/** 会回退到总览；"
                  "已计提的流水仍是普通支出，会继续出现在流水页与支出统计里——"
                  "它们是已经发生的账，不会因为关掉模块而消失；"
                  "计划与科目设置全部保留，重新启用后原样恢复。",
        # 仅个人账本可用：个人资产折旧管理，企业账本的折旧走凭证录入。
        "personal_only": True,
    },
    {
        "id": "recurring",
        "label": "定期交易",
        "summary": "定期收支计划：按周期自动记账（房租、工资、订阅费、储蓄转账等）。",
        "entry": "#/recurring",
        "impact": "侧栏「定期交易」入口与设置页「定期交易」标签一并消失，"
                  "老链接 #/recurring/** 会回退到总览；"
                  "已记账流水全部保留，重新启用后原样恢复；"
                  "后台调度器停止自动执行，需重新启用后恢复。",
        # 仅个人账本可用：个人定期收支管理，企业账本不需要。
        "personal_only": True,
    },
    {
        "id": "income_share",
        "label": "收入分摊",
        "summary": "一次性收取年费、按月分摊确认为收入：自动生成收款挂账凭证，"
                   "到期按期摊销（借合同负债/贷收入），支持提前终止与退款。",
        "entry": "#/income_share",
        "impact": "侧栏「收入分摊」入口消失（设置页「模块管理」里的卡片仍在，"
                  "随时可重新启用），老链接 #/income_share/** 会回退到总览；"
                  "**已记账的流水与凭证全部保留** —— 它们是已经发生的账，"
                  "不会因为关掉模块而消失，合同负债与收入的金额依旧参与"
                  "试算平衡；分摊计划数据保留，重新启用后原样恢复；"
                  "后台调度器停止自动摊销，需重新启用后恢复。",
        # 仅企业账本可用：收入分摊是企业收入确认功能，个人账本不需要。
        "enterprise_only": True,
    },
    {
        "id": "reports",
        "label": "报表中心",
        "summary": "报表中心：多面板 BI 报表，手动创建图表 / 指标 / 表格组件，拖拽缩放自定义排版。",
        "entry": "#/reports",
        "impact": "侧栏「报表中心」入口与设置页「报表中心」标签一并消失",
    },
    {
        "id": "todo",
        "label": "待办提醒",
        "summary": "待办任务管理：手动创建任务、规则自动派生（阈值/频次/时间三类）、"
                   "站内信 + Bark 推送通知。",
        "entry": "#/todo",
        "impact": "侧栏「待办提醒」入口与设置页「待办」标签一并消失，"
                  "老链接 #/todo/** 会回退到总览；"
                  "任务与规则数据全部保留，重新启用后原样恢复；"
                  "后台调度器停止规则扫描，需重新启用后恢复。",
        # 仅个人账本可用：个人待办提醒，企业账本不需要。
        "personal_only": True,
    },
    {
        "id": "wardrobe",
        "label": "电子衣柜",
        "summary": "衣物管理：衣服 / 裤子 / 鞋子的分类归档，季节标签（秋装 / 冬装 / 夏装），"
                   "照片存到云存储的「电子衣柜」目录。",
        "entry": "#/wardrobe",
        "impact": "侧栏「电子衣柜」入口消失（设置页「模块管理」里的卡片仍在，随时可重新启用），"
                  "老链接 #/wardrobe/** 会回退到总览；"
                  "衣物与标签数据全部保留，重新启用后原样恢复；"
                  "**账本数据完全不受影响** —— 衣柜与账户 / 流水是两套独立数据，"
                  "关掉它，余额与报表一分钱都不会变；已上传的照片仍留在云存储的「电子衣柜」目录里。",
        # 仅个人账本可用：电子衣柜是个人生活管理功能，企业账本不需要。
        "personal_only": True,
    },
    {
        "id": "financial_statements",
        "label": "财务报表",
        "summary": "资产负债表与利润表：按科目余额自动生成，资产按市值、备抵科目作减项、"
                   "未实现损益单列。",
        "entry": "#/financial_statements",
        "impact": "本模块只读不写，账本数据不受影响。系统级模块，始终启用。",
        # 系统级模块：不可禁用 / 不可删除。财务报表是会计的基本职能，
        # 与试算平衡表同属账务基础设施，不应作为可选项关停。
        # **仅企业 / 团队账本可见**：个人账本不需要资产负债表与利润表，
        # enterprise_only 让设置页「模块管理」在个人账本里整张卡片不渲染
        # （与 income_share 同一套过滤，见 routers/modules.py::list_modules）。
        "system": True,
        "enterprise_only": True,
    },
    {
        "id": "assets",
        "label": "资产管理",
        "summary": "家当登记：汽车 / 房子 / 数码等资产的分类归档、购入价与备注，"
                   "附件存到云存储的「资产管理」目录。",
        "entry": "#/assets",
        "impact": "侧栏「资产管理」入口消失（设置页「模块管理」里的卡片仍在，随时可重新启用），"
                  "老链接 #/assets/** 会回退到总览；"
                  "资产与分类数据全部保留，重新启用后原样恢复；"
                  "**账本数据完全不受影响** —— 资产与账户 / 流水是两套独立数据，"
                  "关掉它，余额与报表一分钱都不会变；已上传的附件仍留在云存储的「资产管理」目录里。",
        # 仅个人账本可用：个人家当管理，企业账本的固定资产走凭证录入。
        "personal_only": True,
    },
    {
        "id": "ai_assistant",
        "label": "AI 助手",
        "summary": "AI 智能助手：可拖动悬浮图标 + 对话面板，支持自然语言查账、记账、"
                   "修改设置、操作报表中心（新建面板 / 添加控件 / 调整布局）。"
                   "通过 Function Calling 调用预定义工具，复用现有业务规则，不绕过校验。",
        "entry": "#/dashboard",
        "impact": "悬浮 AI 图标与聊天面板消失，老链接不受影响；"
                  "AI 会话历史与凭据配置全部保留，重新启用后原样恢复；"
                  "**账本数据完全不受影响** —— AI 的所有写操作都走既有 service 层，"
                  "关掉它只是不再有 AI 入口，已记账的账照旧。",
        # 仅个人账本可用：AI 助手是个人理财辅助功能，企业账本不需要。
        "personal_only": True,
    },
)


def module_ids() -> tuple[str, ...]:
    """全部可关停模块的 id（顺序即 ``MODULES`` 的声明顺序）。"""
    return tuple(item["id"] for item in MODULES)


# ------------------------------------------------------------------
# 默认值
# ------------------------------------------------------------------
#: 附件本地读缓存的默认容积上限（512MB，见 ``storage.cache_max_bytes``）。
#: 单独抽出来是因为 DEFAULTS、``storage_cache_max_bytes`` 的兜底分支与
#: 测试三处都要用同一个数 —— 抄三份必然分叉。
_DEFAULT_CACHE_MAX_BYTES = 512 * 1024 * 1024

_DEFAULTS: dict[str, Any] = {
    "database": {
        "driver": "sqlite",
        "echo": False,
        "pool_size": 5,
        "max_overflow": 10,
        "pool_recycle": 1800,
        "sqlite": {"path": "../data/ledger.db", "wal": True},
        "postgresql": {
            "host": "127.0.0.1",
            "port": 5432,
            "user": "postgres",
            "password": "postgres",
            "database": "ledger",
            "schema": "public",
        },
    },
    "server": {
        "host": "127.0.0.1",
        "port": 8000,
        "cors_origins": ["*"],
        "serve_static": True,
    },
    #: 功能模块开关，键由上面的 ``MODULES`` 长出来。关掉某个模块 ⇒ 它的路由
    #: **从运行期路由表里摘掉**（不是运行时返回 404），前端也不渲染入口、不注册视图。
    #:
    #: 与 ``database.driver`` 的区别：驱动只能改配置 + 重启（一个进程里挂两套
    #: Engine 的代价太高），而模块开关**本进程立即生效** —— 见
    #: ``core/modules_runtime.py``。写回配置文件是为了让重启后仍然记得。
    #:
    #: **缺省全开**：老配置文件里没有 ``modules`` 这一段时，模块照常启用。
    #: 缺省写成 False 是最危险的一种写法 —— 老用户升级后模块凭空消失，
    #: 而账本数据还在，只会以为程序坏了。
    "modules": {name: True for name in module_ids()},
    "auth": {
        "secret": "change-me-in-production",
        "algorithm": "HS256",
        "token_expire_hours": 24 * 7,
    },
    "avatar": {
        "storage_dir": "../data/avatars",
    },
    #: 增量重算（见 ``docs/架构/system-architecture.md``）。``diagnostic`` 默认 False：
    #: 打开只影响日志详细度，**不改变任何业务结果**；关着时写路径无额外开销。
    "recompute": {
        "diagnostic": False,
    },
    #: 对象存储配置（附件机制，见 services/storage_providers.py）。
    #: ``engine`` 决定新上传走哪个 Provider；各 Provider 的专属配置放子段。
    #: 加新存储商时：① 新增 Provider 实现 ② 在此加子段 ③ 在 _PROVIDERS 注册。
    "storage": {
        # 存储引擎：local（开发 fallback） | webdav | s3 | minio …
        "engine": "local",
        # 本地存储配置（engine=local 时使用）
        # 相对路径以 backend/ 为基准；文件落到此目录下，预览走后端静态托管。
        "local": {
            "storage_dir": "../data/attachments",
        },
        # WebDAV 网盘配置（engine=webdav 时使用）
        # 标准 HTTP Basic Auth（username + password）
        "webdav": {
            "base_url": "",
            "username": "",
            "password": "",
            # 默认存储路径（相对路径，如 "附件" 或 "附件/账本"）。
            # 空串 = 根目录；上传时拼成 {base_url}/{base_path}/{att_id}_{name}
            "base_path": "",
        },
        # 附件本地读缓存（2026-10-12 P1，见 services/attachment_cache.py）：
        # /view 流式代理路径（webdav）的读穿透磁盘缓存 —— 第一次预览回源
        # 网盘后把字节落到这里，第二次起直接吐本地盘（慢挂载 11.4s → 18ms）。
        # 纯派生数据：删掉不丢任何账，只是下次预览重新回源拉一遍。
        # 相对路径以 backend/ 为基准（与 local.storage_dir 同一规矩）。
        "cache_dir": "../data/attachments-cache",
        # 缓存容积上限（字节）。超限按 mtime 从旧到新淘汰（LRU 近似）；
        # 0 或负值 = 不限量。个人记账附件量级远低于默认值。
        "cache_max_bytes": _DEFAULT_CACHE_MAX_BYTES,
    },
    #: AI 助手全局默认值。**凭据（API Key）不住这里** —— 它们是账本级配置，
    #: 存在 ``ledger_settings.module_settings`` 的 ``ai_api_key`` 等键里
    #: （与 Bark 推送 / 报表面板同一套，见 services/module_settings.py）。
    #: 这里只放「不随账本变」的缺省值：默认提供方 / 默认模型 / 请求超时。
    "ai_assistant": {
        # 默认 LLM 提供方标识：openai（OpenAI 官方 / 兼容 API）。
        # 用户可在设置页「AI 助手」标签里覆盖成自己的提供方。
        "default_provider": "openai",
        # 默认模型（用户可在设置页改）。
        "default_model": "gpt-4o-mini",
        # 请求超时（秒）。LLM 流式响应可能较慢，给一个宽裕的上限。
        "timeout": 120,
        # 单次会话保留的最大历史消息数（超出截断最早的消息，保留 system prompt）。
        "max_history": 20,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _env_bool(name: str) -> bool | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


@dataclass
class Settings:
    """全局配置对象。"""

    raw: dict[str, Any] = field(default_factory=dict)
    db_url_override: str | None = None
    #: 配置文件里**实际写了什么**（未经默认值合并）。
    #: 「下次启动会用什么驱动」必须看它，而不是看被默认值填满的 ``raw`` ——
    #: 否则用户删掉 driver 行后，界面会以为文件指定了 sqlite。
    file_raw: dict[str, Any] = field(default_factory=dict)
    config_path: Path = field(default_factory=resolve_config_path)

    # ---------- 构造 ----------
    @classmethod
    def load(cls, config_path: Path | None = None) -> "Settings":
        path = config_path or resolve_config_path()
        file_cfg: dict[str, Any] = {}
        if path.exists():
            with path.open("r", encoding="utf-8") as fp:
                file_cfg = yaml.safe_load(fp) or {}

        merged = _deep_merge(_DEFAULTS, file_cfg)

        # 模块键改名别名（2026-10-20）：ai_panel → reports。老配置文件里写的
        # ``modules.ai_panel`` 在这里就地翻译成 ``modules.reports`` —— 老部署
        # 升级后模块开关语义保持不变（原来是关的，升级后还是关的）。
        _modules_cfg = merged.get("modules")
        if isinstance(_modules_cfg, dict) and "ai_panel" in _modules_cfg and "reports" not in _modules_cfg:
            _modules_cfg["reports"] = _modules_cfg.pop("ai_panel")

        # 环境变量覆盖
        driver = os.getenv("LEDGER_DB_DRIVER")
        if driver:
            merged["database"]["driver"] = driver.strip().lower()

        host = os.getenv("LEDGER_HOST")
        if host:
            merged["server"]["host"] = host
        port = _env_int("LEDGER_PORT")
        if port:
            merged["server"]["port"] = port

        # 功能模块开关：``LEDGER_MODULES_INVESTMENT=false``。
        # 存在的意义是「起一个关停态实例」不需要新的机制 —— 临时实例 / e2e 直接用
        # 环境变量就能验证「模块关干净了没有」，不必去改配置文件。
        # （改名别名：LEDGER_MODULES_AI_PANEL 是 ai_panel 时代的名字，
        #  没写 LEDGER_MODULES_REPORTS 时按它取值 —— 老脚本 / 老部署不惊扰。）
        modules_cfg = merged.setdefault("modules", {})
        for name in {*_DEFAULTS["modules"], *modules_cfg}:
            flag = _env_bool(f"LEDGER_MODULES_{name.upper()}")
            if flag is None and name == "reports":
                flag = _env_bool("LEDGER_MODULES_AI_PANEL")
            if flag is not None:
                modules_cfg[name] = flag

        # 增量重算诊断模式：``LEDGER_RECOMPUTE_DIAGNOSTIC=true``。
        # 与模块开关同一套路 —— 起一个诊断实例不需要新的机制。
        diag = _env_bool("LEDGER_RECOMPUTE_DIAGNOSTIC")
        if diag is not None:
            merged.setdefault("recompute", {})["diagnostic"] = diag

        return cls(
            raw=merged,
            db_url_override=os.getenv("LEDGER_DB_URL"),
            file_raw=file_cfg,
            config_path=path,
        )

    # ---------- 数据库 ----------
    @property
    def db(self) -> dict[str, Any]:
        return self.raw["database"]

    @property
    def driver(self) -> str:
        return str(self.db.get("driver", "sqlite")).strip().lower()

    @property
    def file_driver(self) -> str | None:
        """配置文件里写着的 driver；没写返回 None（此时生效的是默认值 sqlite）。"""
        raw = (self.file_raw or {}).get("database")
        if not isinstance(raw, dict):
            return None
        value = raw.get("driver")
        return str(value).strip().lower() if value else None

    @property
    def default_driver(self) -> str:
        return str(_DEFAULTS["database"]["driver"]).strip().lower()

    @property
    def next_driver(self) -> str:
        """**下次启动**会用到的驱动。

        优先级与 `Settings.load` 完全一致：环境变量 > 配置文件 > 默认值。
        这个属性和「当前正在跑的驱动」不一致时，就是「需要重启」。
        """
        env = os.getenv("LEDGER_DB_DRIVER")
        if env and env.strip():
            return env.strip().lower()
        return self.file_driver or self.default_driver

    @property
    def env_lock(self) -> str | None:
        """哪个环境变量接管了数据库选择；没有接管返回 None。

        被接管时改配置文件**不会生效**，所以设置页必须据此禁用切换并说明原因，
        否则用户会「切了、重启了、什么都没变」。
        """
        if os.getenv("LEDGER_DB_URL"):
            return "LEDGER_DB_URL"
        if os.getenv("LEDGER_DB_DRIVER"):
            return "LEDGER_DB_DRIVER"
        return None

    @property
    def echo_sql(self) -> bool:
        env = _env_bool("LEDGER_DB_ECHO")
        return self.db.get("echo", False) if env is None else env

    def build_db_url(self) -> str:
        """产出**当前生效**的 SQLAlchemy 连接串。"""
        if self.db_url_override:
            return self.db_url_override
        url = self.build_url_for(self.driver)
        # 首次运行时把 sqlite 所在目录建出来，否则 SQLAlchemy 连不出这个文件。
        # 只对「当前生效」的连接串做这件事 —— 候选驱动的探测不该有建目录的副作用。
        if url.startswith("sqlite+pysqlite:///"):
            Path(url.split("///", 1)[-1]).parent.mkdir(parents=True, exist_ok=True)
        return url

    def build_url_for(self, driver: str) -> str:
        """按指定驱动产出连接串（**忽略** ``LEDGER_DB_URL`` 覆盖）。

        设置页要展示「切过去之后连的是哪个库」，所以这里必须能算出**另一个**
        驱动的目标，而不能被当前覆盖串带跑。
        """
        key = (driver or "sqlite").strip().lower()

        if key.startswith("postgres"):
            cfg = self.db.get("postgresql", {})
            from urllib.parse import quote_plus

            user = quote_plus(str(cfg.get("user", "postgres")))
            password = quote_plus(str(cfg.get("password", "")))
            host = cfg.get("host", "127.0.0.1")
            port = cfg.get("port", 5432)
            name = quote_plus(str(cfg.get("database", "ledger")))
            auth = f"{user}:{password}" if password else user
            return f"postgresql+psycopg://{auth}@{host}:{port}/{name}"

        cfg = self.db.get("sqlite", {})
        raw_path = str(cfg.get("path") or "../data/ledger.db")
        db_path = Path(raw_path)
        if not db_path.is_absolute():
            # ⚠️ 基准是 relative_base()（默认 BACKEND_DIR，托管模式由 LEDGER_APP_ROOT
            # 接管），**不是**配置文件所在目录。
            # 配置搬到了 config/ 也没改这里 —— 相对路径的基准只有这一个。
            #
            # 为什么不能跟着配置文件走：冒烟/e2e 会把配置复制到临时目录再改这一行
            # 来隔离测试库（`LEDGER_CONFIG_PATH`）。若基准变成「配置文件所在目录」，
            # 临时配置就会把 `../data/ledger.db` 解析到系统 temp 旁边 —— 看似隔离，
            # 实际造出一个谁也认不出的库；更糟的是漏改时它会**碰巧**仍指向真实账本。
            # 固定基准 + 显式改写，是唯一不会静默弄错库的组合。
            db_path = (relative_base() / db_path).resolve()
        return f"sqlite+pysqlite:///{db_path}"

    # ---------- 服务 ----------
    @property
    def server(self) -> dict[str, Any]:
        return self.raw["server"]

    @property
    def cors_origins(self) -> list[str]:
        raw = self.server.get("cors_origins") or ["*"]
        if isinstance(raw, str):
            return [raw]
        return list(raw)

    @property
    def serve_static(self) -> bool:
        return bool(self.server.get("serve_static", True))

    # ---------- 增量重算 ----------
    @property
    def recompute_diagnostic(self) -> bool:
        """增量重算诊断模式开关（**默认关**，见 ``docs/架构/system-architecture.md`` §6.3）。

        关闭时写路径只在「校验失败」这一条异常分支上多打一行日志，成功路径
        零额外开销；打开后额外输出快照比对明细，供排查「为什么这次重算算错了」
        使用。可用 ``LEDGER_RECOMPUTE_DIAGNOSTIC=true`` 对单个临时实例打开。
        """
        raw = self.raw.get("recompute") or _DEFAULTS["recompute"]
        return bool(raw.get("diagnostic", False))

    # ---------- AI 助手 ----------
    @property
    def ai_assistant(self) -> dict[str, Any]:
        """AI 助手全局默认值（不含凭据；凭据在账本级 module_settings）。"""
        return self.raw.get("ai_assistant", _DEFAULTS["ai_assistant"])

    # ---------- 功能模块 ----------
    def module_enabled(self, name: str) -> bool:
        """模块是否启用（**含环境变量覆盖**，也就是「下次启动会用的值」）。

        **缺省 True**：文件里没有 ``modules`` 段、或没有这个模块的键时，模块照常
        启用 —— 见 ``_DEFAULTS`` 里的说明（缺省写成 False 会让老用户升级后
        模块凭空消失，而账本数据还在，只会以为程序坏了）。

        注意与 ``core/modules_runtime.py`` 的分工：**这个属性算的是配置**，
        「此刻进程里到底挂没挂这条路由」由 runtime 说了算。两者不一致
        （手改配置文件未重启 / 点了开关）时，设置页会把差值显示出来。
        """
        flag = _env_bool(f"LEDGER_MODULES_{name.upper()}")
        return self.file_module(name) if flag is None else flag

    def file_module(self, name: str) -> bool:
        """配置文件里写着的模块开关；没写返回缺省值。

        与 ``file_driver`` 同一个用途：「点了开关」要判断**有没有东西可写**，
        判据必须是磁盘上的值而不是运行期状态 —— 否则热切换完（运行期已变、
        配置已写）再点一次会重复写盘。
        """
        raw = (self.file_raw or {}).get("modules")
        if not isinstance(raw, dict) or name not in raw:
            # 改名别名：老文件里的 modules.ai_panel 等价于 modules.reports
            if name == "reports" and isinstance(raw, dict) and "ai_panel" in raw:
                return bool(raw["ai_panel"])
            return bool(_DEFAULTS["modules"].get(name, True))
        return bool(raw[name])

    def module_env_lock(self, name: str) -> str | None:
        """哪个环境变量接管了这个模块的开关；没有接管返回 None。

        被接管时写配置文件**重启后会被环境变量覆盖**，所以设置页要禁用开关
        并说明原因（与数据库驱动的 ``env_lock`` 同一套判据）。
        """
        env = f"LEDGER_MODULES_{name.upper()}"
        if _env_bool(env) is not None:
            return env
        # 改名别名：ai_panel 时代的环境变量也接管（与 Settings.load 同一套规则）
        if name == "reports":
            legacy = "LEDGER_MODULES_AI_PANEL"
            if _env_bool(legacy) is not None:
                return legacy
        return None

    # ---------- 认证 ----------
    @property
    def auth(self) -> dict[str, Any]:
        return self.raw.get("auth", {})

    @property
    def auth_secret(self) -> str:
        return str(self.auth.get("secret", "change-me-in-production"))

    @property
    def auth_algorithm(self) -> str:
        return str(self.auth.get("algorithm", "HS256"))

    @property
    def auth_token_expire_hours(self) -> int:
        return int(self.auth.get("token_expire_hours", 168))

    @property
    def frontend_dir(self) -> Path:
        return PROJECT_DIR / "frontend"

    @property
    def frontend_mobile_dir(self) -> Path:
        """移动端 PWA 静态资源目录（``frontend-mobile/dist/``）。

        Vue 3 + Vite 构建产物在 ``dist/``。后端在 ``/m`` 路径下挂载这个目录，
        nginx 按 User-Agent 把移动设备分发到 ``/m/``。目录不存在时
        ``main.py`` 会跳过挂载（与桌面端同口径的 fail-safe）。
        """
        return PROJECT_DIR / "frontend-mobile" / "dist"

    @property
    def architecture_docs_dir(self) -> Path:
        """「系统架构」只读页的同源目录（``docs/架构/``）。

        只由 ``PROJECT_DIR`` 派生，**不接受请求参数**；service 接收它仅为测试注入。
        """
        return PROJECT_DIR / "docs" / "架构"

    @property
    def avatar_storage_dir(self) -> Path:
        raw = self.raw.get("avatar", {}).get("storage_dir", "../data/avatars")
        p = Path(raw)
        if not p.is_absolute():
            p = (relative_base() / p).resolve()
        return p

    # ---------- 对象存储（附件机制） ----------
    @property
    def storage_local_dir(self) -> Path:
        """本地附件存储目录（``engine=local`` 时文件落到此处）。

        相对路径以 ``backend/`` 为基准。YAML 空值归一化为默认路径，
        避免 ``str(None)`` 陷阱。
        """
        raw = self.storage.get("local", {}).get("storage_dir", "../data/attachments")
        p = Path(raw or "../data/attachments")
        if not p.is_absolute():
            p = (relative_base() / p).resolve()
        return p

    @property
    def storage_cache_dir(self) -> Path:
        """附件本地读缓存目录（``/view`` 流式代理路径的读穿透缓存，P1）。

        相对路径以 ``backend/`` 为基准，与 :attr:`storage_local_dir` 同一规矩。
        缓存是**纯派生数据**（网盘文件的本地副本）：删掉不会丢任何账，
        只是下次预览重新回源拉一遍。
        """
        raw = self.storage.get("cache_dir", "../data/attachments-cache")
        p = Path(raw or "../data/attachments-cache")
        if not p.is_absolute():
            p = (relative_base() / p).resolve()
        return p

    @property
    def storage_cache_max_bytes(self) -> int:
        """缓存目录容积上限（字节）。``<= 0`` = 不限量。

        超限时按 mtime 从旧到新淘汰（LRU 近似）；个人记账的附件量级
        （几十 MB）远低于默认 512MB，正常根本碰不到淘汰逻辑。
        """
        raw = self.storage.get("cache_max_bytes", _DEFAULT_CACHE_MAX_BYTES)
        try:
            return int(raw)
        except (TypeError, ValueError):
            return _DEFAULT_CACHE_MAX_BYTES

    @property
    def storage(self) -> dict[str, Any]:
        return self.raw.get("storage", {})

    @property
    def storage_engine(self) -> str:
        """当前启用的存储引擎（``local`` / ``webdav`` / ``s3`` …）。

        决定**新上传**走哪个 Provider。已落库的附件按 ``Attachment.provider``
        字段回溯到当时的 Provider，与本配置无关 —— 这样切了存储商之后老附件
        仍能正确生成预览链接。
        """
        return str(self.storage.get("engine", "local")).strip().lower()

    @property
    def storage_webdav_base_url(self) -> str:
        return str(self.storage.get("webdav", {}).get("base_url", "")).strip()

    @property
    def storage_webdav_username(self) -> str:
        return str(self.storage.get("webdav", {}).get("username", "")).strip()

    @property
    def storage_webdav_password(self) -> str:
        return str(self.storage.get("webdav", {}).get("password", "")).strip()

    @property
    def storage_webdav_base_path(self) -> str:
        """默认存储路径（相对路径，如 ``附件`` 或 ``附件/账本``）。

        空串 = 根目录。YAML 空值（null）归一化为空串。
        """
        value = self.storage.get("webdav", {}).get("base_path", "")
        return str(value or "").strip()


# ------------------------------------------------------------------
# 配置文件回写（`database.driver`）
# ------------------------------------------------------------------
#: 匹配一行 `driver: xxx`（可带缩进、可带行尾注释）
_DRIVER_LINE = re.compile(r"^(?P<indent>\s*)driver\s*:\s*(?P<value>[^#\r\n]*?)\s*(?P<comment>#.*)?$")
#: 匹配顶层 `database:` 键（行首无缩进）
_TOP_KEY = re.compile(r"^(?P<indent>\s*)(?P<key>[A-Za-z_][\w-]*)\s*:")


def _find_block(lines: list[str], key: str) -> tuple[int, int]:
    """返回顶层 ``<key>:`` 的 (行号, 子项缩进)；找不到返回 (-1, 2)。

    ``database`` 与 ``modules`` 两块共用它 —— 外科式改写的前提是**先能精确定位
    那一段的边界**，否则「在块内找一行」会跑到别的段里去（把 ``modules`` 的键
    写进 ``server`` 段这种错，yaml 解析不报错，只是值不生效）。
    """
    for index, line in enumerate(lines):
        if line[:1].isspace():
            continue
        match = _TOP_KEY.match(line)
        if match and match.group("key") == key:
            # 子项缩进沿用文件里已有的写法（默认 2 空格）
            for follow in lines[index + 1:]:
                if not follow.strip() or follow.lstrip().startswith("#"):
                    continue
                if follow[:1].isspace():
                    return index, len(follow) - len(follow.lstrip())
                break
            return index, 2
    return -1, 2


def _block_end(lines: list[str], start: int) -> int:
    """块 ``start`` 之后**第一个顶层键**的行号（块到此为止）；没有则返回行数。"""
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.strip() and not line[:1].isspace() and not line.lstrip().startswith("#"):
            return index
    return len(lines)


def _rewrite_driver(text: str, driver: str) -> str:
    """把 ``driver`` 写进 ``database.driver``，其余内容逐字节保留。"""
    lines = text.splitlines(keepends=True)
    db_index, child_indent = _find_block(lines, "database")

    if db_index >= 0:
        # 只在 database 块内找 driver（块边界由 _block_end 给出）
        for index in range(db_index + 1, _block_end(lines, db_index)):
            line = lines[index]
            match = _DRIVER_LINE.match(line.rstrip("\n").rstrip("\r"))
            if not match:
                continue
            tail = ""
            if match.group("comment"):
                tail = "  " + match.group("comment")
            newline = "\n" if line.endswith("\n") else ""
            lines[index] = f"{match.group('indent')}driver: {driver}{tail}{newline}"
            return "".join(lines)

        # database 存在但没有 driver 行 → 紧跟着插一行
        newline = "\n"
        if not lines[db_index].endswith("\n"):
            lines[db_index] = lines[db_index] + newline
        insert_at = db_index + 1
        lines.insert(insert_at, f"{' ' * child_indent}driver: {driver}{newline}")
        return "".join(lines)

    # 连 database 块都没有 → 追加一块
    if lines and not lines[-1].endswith("\n"):
        lines[-1] = lines[-1] + "\n"
    if lines and lines[-1].strip():
        lines.append("\n")
    lines.append("database:\n")
    lines.append(f"  driver: {driver}\n")
    return "".join(lines)


def _atomic_rewrite(target: Path, updated: str, verify) -> Path:
    """原子写回配置文件 + 回读校验；**任何一步不对就把原文件还原**。

    ``verify`` 收下重新解析出来的 dict，返回 True 表示落盘内容正确。
    宁可让这次操作失败，也不能留下一个下次启动直接崩掉的配置 ——
    配置文件坏掉的表现是「服务起不来」，而用户刚在页面上点的是一个开关，
    他不会把这两件事联系起来。

    ``write_driver`` 与 ``write_module`` 共用它：原子写 + 回读校验这套流程
    漏在任何一个写入口上，就是一条能静默弄坏配置的路径。
    """
    original = target.read_text(encoding="utf-8") if target.exists() else ""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f"{target.name}.tmp"
    tmp.write_text(updated, encoding="utf-8")
    os.replace(tmp, target)

    try:
        with target.open("r", encoding="utf-8") as fp:
            reloaded = yaml.safe_load(fp) or {}
        if not verify(reloaded):
            raise ValueError("回读校验失败：目标值没落成")
    except Exception:
        # 还原现场，绝不把坏配置留在磁盘上
        tmp.write_text(original, encoding="utf-8")
        os.replace(tmp, target)
        raise

    return target


def write_driver(driver: str, path: Path | None = None) -> Path:
    """把 ``database.driver`` 写回配置文件，**保留全部注释与排版**。

    为什么不用 ``yaml.safe_dump`` 整份重写：``config.yaml`` 里每一段都带着
    说明性注释（优先级、各字段含义），dump 一次就全没了，之后没人知道
    ``pool_recycle`` 该填什么。所以这里走「逐行外科式改写」。
    """
    target = path or settings.config_path
    updated = _rewrite_driver(target.read_text(encoding="utf-8")
                              if target.exists() else "", driver)
    return _atomic_rewrite(
        target, updated,
        lambda data: ((data.get("database") or {}).get("driver")) == driver,
    )


# ------------------------------------------------------------------
# 配置文件回写（`modules.<name>`）
# ------------------------------------------------------------------
def _module_line(name: str) -> re.Pattern[str]:
    """匹配一行 ``<name>: true``（可带缩进、可带行尾注释）。"""
    return re.compile(
        rf"^(?P<indent>\s*){re.escape(name)}\s*:\s*(?P<value>[^#\r\n]*?)\s*(?P<comment>#.*)?$"
    )


def _yaml_bool(flag: bool) -> str:
    return "true" if flag else "false"


def _rename_module_key(text: str, old: str, new: str) -> str:
    """把 modules 段里的 ``old:`` 键行改名为 ``new:``（值与注释原样保留）。

    只在 ``new`` 键**不存在**时动手 —— 新键已在就说明文件升级过了，
    再改老键反而会造出重复行。段外同名的键不受影响（只扫 modules 块内）。
    """
    lines = text.splitlines(keepends=True)
    mod_index, _ = _find_block(lines, "modules")
    if mod_index < 0:
        return text
    end = _block_end(lines, mod_index)
    if any(_module_line(new).match(l.rstrip("\r\n")) for l in lines[mod_index + 1:end]):
        return text
    pattern = _module_line(old)
    for index in range(mod_index + 1, end):
        match = pattern.match(lines[index].rstrip("\n").rstrip("\r"))
        if match:
            tail = ("  " + match.group("comment")) if match.group("comment") else ""
            newline = "\n" if lines[index].endswith("\n") else ""
            lines[index] = f"{match.group('indent')}{new}: {match.group('value')}{tail}{newline}"
            break
    return "".join(lines)


def _rewrite_module(text: str, name: str, enabled: bool) -> str:
    """把 ``modules.<name>`` 写成指定值，其余内容逐字节保留。

    改名别名：写 ``reports`` 时若文件里还是老键 ``ai_panel``，就地改名那一行
    （而不是再插一个新键 —— 两个键并存会让「文件里的值」与别名翻译规则打架）。
    """
    # ai_panel → reports（2026-10-20）：老键先改名成新键，再走正常改写
    if name == "reports":
        text = _rename_module_key(text, "ai_panel", "reports")
    lines = text.splitlines(keepends=True)
    mod_index, child_indent = _find_block(lines, "modules")
    value = _yaml_bool(enabled)
    pattern = _module_line(name)

    if mod_index >= 0:
        end = _block_end(lines, mod_index)
        for index in range(mod_index + 1, end):
            line = lines[index]
            match = pattern.match(line.rstrip("\n").rstrip("\r"))
            if not match:
                continue
            tail = ("  " + match.group("comment")) if match.group("comment") else ""
            newline = "\n" if line.endswith("\n") else ""
            lines[index] = f"{match.group('indent')}{name}: {value}{tail}{newline}"
            return "".join(lines)

        # 段在、但这个模块的键不在（配置文件是加模块之前的版本）→ 插到该段
        # **最后一个键行之后**。
        #
        # ⚠️ 不能插到「最后一个非空行之后」：段尾常常紧跟着**下一段的注释块**
        #    （如 `# 认证配置 …` / `# ====`）。那样新键会落在别人家的注释下面 ——
        #    YAML 缩进上仍属于本段（解析没问题），但读者会以为它属于下一段。
        insert_at = mod_index + 1
        key_line = re.compile(rf"^[ ]{{{child_indent}}}[A-Za-z_][\w-]*\s*:")
        for index in range(mod_index + 1, end):
            if key_line.match(lines[index]):
                insert_at = index + 1
        if insert_at == mod_index + 1:
            # 段内一个键都没有（只有注释）→ 退回「最后一个非空行之后」
            for index in range(end - 1, mod_index, -1):
                if lines[index].strip():
                    insert_at = index + 1
                    break
        if lines[insert_at - 1].strip() and not lines[insert_at - 1].endswith("\n"):
            lines[insert_at - 1] = lines[insert_at - 1] + "\n"
        lines.insert(insert_at, f"{' ' * child_indent}{name}: {value}\n")
        return "".join(lines)

    # 连 modules 段都没有 → 追加一段
    if lines and not lines[-1].endswith("\n"):
        lines[-1] = lines[-1] + "\n"
    if lines and lines[-1].strip():
        lines.append("\n")
    lines.append("modules:\n")
    lines.append(f"  {name}: {value}\n")
    return "".join(lines)


def write_module(name: str, enabled: bool, path: Path | None = None) -> Path:
    """把 ``modules.<name>`` 写回配置文件，**保留全部注释与排版**。

    它只负责「让重启后仍然记得这个选择」；**本进程立即生效**那一步在
    ``services/modules.py``。两者顺序不能反：先落盘、后动运行期路由 ——
    反过来的话，写盘一失败就变成「页面说关了、重启后又回来了」。
    """
    if name not in module_ids():
        raise ValueError(f"未知模块：{name!r}（可选：{'、'.join(module_ids())}）")
    target = path or settings.config_path
    updated = _rewrite_module(target.read_text(encoding="utf-8")
                              if target.exists() else "", name, enabled)
    return _atomic_rewrite(
        target, updated,
        lambda data: (isinstance(data.get("modules"), dict)
                      and name in (data["modules"] or {})
                      and bool((data["modules"] or {})[name]) == enabled),
    )


# ------------------------------------------------------------------
# 配置文件回写（`storage` 段）
# ------------------------------------------------------------------
#: 匹配 storage 段内的标量键行 ``key: value``（与 _module_line 同一模式）
_STORAGE_KEY_LINE = re.compile(
    r"^(?P<indent>\s*)(?P<key>[A-Za-z_][\w-]*)\s*:\s*(?P<value>[^#\r\n]*?)\s*(?P<comment>#.*)?$"
)


def _set_scalar_in_range(lines: list[str], start: int, end: int,
                         indent: int, key: str, value: str) -> bool:
    """在 ``lines[start:end]`` 范围内，改写缩进为 ``indent`` 的 ``key`` 行。

    找到 → 原地改写并返回 True；找不到 → 返回 False（由调用方决定是否插入）。
    """
    pattern = _STORAGE_KEY_LINE
    for i in range(start, end):
        line = lines[i].rstrip("\n").rstrip("\r")
        match = pattern.match(line)
        if not match or match.group("key") != key:
            continue
        if len(match.group("indent")) != indent:
            continue
        tail = ("  " + match.group("comment")) if match.group("comment") else ""
        newline = "\n" if lines[i].endswith("\n") else ""
        lines[i] = f"{' ' * indent}{key}: {value}{tail}{newline}"
        return True
    return False


def _insert_scalar(lines: list[str], start: int, end: int,
                   indent: int, key: str, value: str) -> None:
    """在段内最后一个键行之后插入 ``key: value``。"""
    insert_at = start
    key_line = re.compile(rf"^[ ]{{{indent}}}[A-Za-z_][\w-]*\s*:")
    for i in range(start, end):
        if key_line.match(lines[i]):
            insert_at = i + 1
    if insert_at > start and lines[insert_at - 1].strip() and not lines[insert_at - 1].endswith("\n"):
        lines[insert_at - 1] = lines[insert_at - 1] + "\n"
    lines.insert(insert_at, f"{' ' * indent}{key}: {value}\n")


def _rewrite_subsection(
    lines: list[str], storage_index: int, storage_end: int,
    child_indent: int, name: str, fields: dict[str, str | None],
) -> int:
    """在 ``storage`` 段内改写 ``name`` 子段的 ``fields``，子段不存在则追加。

    返回可能更新后的 ``storage_end``（追加子段会使其 +1，供后续子段处理沿用
    正确边界）。当前只有 ``webdav`` 一个子段调用它，但写成通用的：将来加
    ``s3`` / ``minio`` 时直接复用，不必再抄一遍定位逻辑。
    """
    if all(v is None for v in fields.values()):
        return storage_end  # 此子段无需改

    # 定位子段
    sub_index = -1
    sub_indent = child_indent + 2
    for i in range(storage_index + 1, storage_end):
        line = lines[i].rstrip("\n").rstrip("\r")
        match = _STORAGE_KEY_LINE.match(line)
        if match and match.group("key") == name:
            sub_index = i
            # 推断子项缩进
            for j in range(i + 1, storage_end):
                if not lines[j].strip() or lines[j].lstrip().startswith("#"):
                    continue
                if lines[j][:1].isspace():
                    sub_indent = len(lines[j]) - len(lines[j].lstrip())
                break
            break

    if sub_index < 0:
        # 子段不存在 → 在 storage 段内追加
        sub_index = storage_end
        if lines[storage_end - 1].strip() and not lines[storage_end - 1].endswith("\n"):
            lines[storage_end - 1] = lines[storage_end - 1] + "\n"
        lines.insert(sub_index, f"{' ' * child_indent}{name}:\n")
        storage_end += 1

    sub_end = _block_end(lines, sub_index)

    for key, value in fields.items():
        if value is None:
            continue
        if not _set_scalar_in_range(lines, sub_index + 1, sub_end, sub_indent, key, value):
            _insert_scalar(lines, sub_index + 1, sub_end, sub_indent, key, value)

    return storage_end


def _rewrite_storage(text: str, *, engine: str | None,
                     webdav_base_url: str | None, webdav_username: str | None,
                     webdav_password: str | None,
                     webdav_base_path: str | None) -> str:
    """外科式改写 ``storage`` 段，保留全部注释与排版。"""
    lines = text.splitlines(keepends=True)
    storage_index, child_indent = _find_block(lines, "storage")

    if storage_index < 0:
        # storage 段不存在 → 追加（极少见，配置文件被手删）
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = lines[-1] + "\n"
        if lines and lines[-1].strip():
            lines.append("\n")
        lines.append("storage:\n")
        lines.append(f"  engine: {engine or 'local'}\n")
        lines.append("  webdav:\n")
        lines.append(f"    base_url: {webdav_base_url or ''}\n")
        lines.append(f"    username: {webdav_username or ''}\n")
        lines.append(f"    password: {webdav_password or ''}\n")
        lines.append(f"    base_path: {webdav_base_path or ''}\n")
        return "".join(lines)

    end = _block_end(lines, storage_index)

    # 1. 改 storage.engine
    if engine is not None:
        if not _set_scalar_in_range(lines, storage_index + 1, end, child_indent, "engine", engine):
            _insert_scalar(lines, storage_index + 1, end, child_indent, "engine", engine)

    # 2. 改 webdav 子段
    _rewrite_subsection(lines, storage_index, end, child_indent, "webdav", {
        "base_url": webdav_base_url, "username": webdav_username,
        "password": webdav_password, "base_path": webdav_base_path,
    })

    return "".join(lines)


def write_storage(
    *,
    engine: str | None = None,
    webdav_base_url: str | None = None,
    webdav_username: str | None = None,
    webdav_password: str | None = None,
    webdav_base_path: str | None = None,
    path: Path | None = None,
) -> Path:
    """把 ``storage`` 段写回配置文件，**保留全部注释与排版**。

    与 ``write_driver`` 同一模式：只改写磁盘配置，**当前进程不跟着换**
    （重启后生效）。``None`` 参数表示「不改这个键」—— 前端可以只改
    engine 而不动 WebDAV 配置。

    ``webdav_password`` 是敏感值：前端传空串表示「清空」，传 ``None``（省略）
    表示「不动」。调用方需区分这两种语义。``base_path`` 非敏感，但沿用
    同一语义以保持一致。
    """
    target = path or settings.config_path
    updated = _rewrite_storage(
        target.read_text(encoding="utf-8") if target.exists() else "",
        engine=engine,
        webdav_base_url=webdav_base_url,
        webdav_username=webdav_username,
        webdav_password=webdav_password,
        webdav_base_path=webdav_base_path,
    )

    def _verify(data: dict) -> bool:
        storage = data.get("storage")
        if not isinstance(storage, dict):
            return False
        if engine is not None and storage.get("engine") != engine:
            return False
        wd = storage.get("webdav") or {}
        # YAML 空值解析为 None，与空串语义相同（都表示「未设置」），
        # 故用 ``(wd.get(...) or "")`` 归一化后再比较，避免清空字段时
        # ``None != ""`` 误判为「没落成」。
        if webdav_base_url is not None and (wd.get("base_url") or "") != webdav_base_url:
            return False
        if webdav_username is not None and (wd.get("username") or "") != webdav_username:
            return False
        if webdav_password is not None and (wd.get("password") or "") != webdav_password:
            return False
        if webdav_base_path is not None and (wd.get("base_path") or "") != webdav_base_path:
            return False
        return True

    return _atomic_rewrite(target, updated, _verify)


settings = Settings.load()


def modules_enabled(name: str) -> bool:
    """``settings.module_enabled`` 的模块级快捷方式 —— **启动期**装配路由时读它。

    ⚠️ 它读的是配置文件快照，回答的是「按配置该不该装」。
    服务跑起来之后，「此刻到底挂没挂」的真相在 ``core/modules_runtime.py``，
    那里才是热切换的唯一出口；``main.py`` 只在启动时用本函数定初始状态。

    关停一个模块要**四道闸同时落**（后端摘掉路由 / 菜单不渲染 /
    路由 ``guard`` 回退 / 设置标签不出现），这里只是其中的第一道。
    """
    return settings.module_enabled(name)
