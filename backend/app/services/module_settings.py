# AI生成
"""**模块设置的唯一入口**（``ledger_settings.module_settings``，per-账本）。

为什么有这个文件
----------------
2026-10-21 之前，20 个模块设置列住在**用户级** ``settings`` 单行表上 —— 与
``Setting.module_overrides`` 当年犯的是同一个错（见 ``db/models.py::LedgerSetting``
与 0028 迁移）：**一个用户的多本账共享同一份模块配置**。而它们本就属于账本：

* ``investment_group_ids`` 引用的是**本账**的账户分组 id（别的账本里根本不存在）；
* ``reports_panels`` 里那些面板看的是**本账**的数据；
* ``wardrobe_photo_*`` / ``wardrobe_outfit_order`` 属于**本账**的衣柜；
* 提醒与 Bark 推送配置是**本账**待办的投递偏好。

住在用户级表上，多账本下必然串台，而且**不报错**（典型表现：「在 A 账本设的
投资范围跑到 B 账本去」）。

它提供什么
----------
* :func:`view` —— 读取用的**只读外观**。``getattr(view, "reports_panels")`` 先取
  账本级值（没有就是 ``None``，与 ``ALTER TABLE ADD COLUMN`` 之后的 NULL 等价），
  非模块字段（主题 / 壁纸 / 基准币 / 菜单顺序…）**透明转给用户级 settings 行**。
  ⇒ **读取点只需把 ``repos.settings.get_singleton()`` 换成
  ``module_settings.view(repos)``，其余代码一个字不用改。**
* :func:`patch` —— 写入：把模块键合并进**当前账本**那一行（没有该行才建）。
* :func:`snapshot` —— 整块取（序列化 / 备份用）。
* :data:`MODULE_SETTINGS_OWNERS` —— 「哪一型设置属于哪个模块」的登记表，
  由 ``backend/tests/module_settings_test.py`` 冻结：**加一个键必须显式登记**。

⚠️ 只读路径**不建行**（走 ``peek_current``）：为一次读设置建一行空记录，正是
``SettingRepository`` 那次「47 行垃圾」事故的同款。写路径才用 ``for_current``。
"""

from __future__ import annotations

from collections.abc import Mapping

from ..repositories.base import RepositoryError

# ------------------------------------------------------------------
# 一、归属登记表（模块 → 它在本表的 ``module_settings`` 里占用的键）
# ------------------------------------------------------------------
#: 键一律用**原列名**（snake_case）—— 这样旧读取点的属性访问一字不改。
MODULE_SETTINGS_OWNERS: Mapping[str, tuple[str, ...]] = {
    "investment": (
        "return_method",
        "investment_group_ids",
        "investment_include_ungrouped",
    ),
    "wardrobe": (
        "wardrobe_photo_size",
        "wardrobe_photo_matting",
        "wardrobe_outfit_order",
    ),
    "reports": (
        "reports_name",
        "reports_panels",
    ),
    "todo": (
        "todo_notify_in_app",
        "notify_bark_enabled",
        "notify_bark_server",
        "notify_bark_key",
        "notify_bark_group",
        "notify_bark_sound",
        "notify_bark_icon",
        "notify_bark_level",
        "notify_bark_crypto",
        "notify_bark_crypto_key",
        "notify_bark_crypto_algo",
        "notify_bark_crypto_mode",
    ),
    # 左侧菜单的顺序 / 隐藏 / 分组都是**账本级**配置 —— 每本账有自己的菜单布局，
    # 切账本时分组与顺序跟着切，不会在 A 账本拖好的菜单跑到 B 账本去。
    "nav": (
        "nav_order",
        "nav_hidden",
        "nav_groups",
    ),
    # 外观（2026-10-27，用户需求「外观设置只作用于当前账本」）：主题 / 强调色 /
    # 壁纸 / 涨跌色 / 收支色都是「这本账的观感」，与左侧菜单布局（nav 三键）
    # 同属账本级 —— 企业账本可以用沉稳的深色 + 蓝色强调，个人账本保持亮色，
    # 切账本时整套外观跟着切。侧栏折叠（sidebar_collapsed）刻意**不**在这里：
    # 它是「这个人的界面偏好」（窄屏 / 宽屏习惯），与账本内容无关。
    # ⚠️ 这 8 个键原先是 settings 表的真实列（0038 迁移把值回填进每本账后
    #    DROP 了列）—— 键名与原列名逐字一致，读取点走 view() 零改写。
    "appearance": (
        "theme",
        "accent",
        "wallpaper_id",
        "wallpaper_custom",
        "wallpaper_opacity",
        "wallpaper_blur",
        "gain_color",
        "income_expense_color",
    ),
    "ai_assistant": (
        # 用哪个 Agent 框架（openai / deepseek_harness …，见
        # modules/ai_assistant/services/frameworks.py 的注册表）。
        "ai_framework",
        # LLM 提供方 / 模型 / 凭据 —— 账本级：每本账可用不同的 AI 配置。
        "ai_provider",
        "ai_model",
        "ai_api_key",
        "ai_base_url",
        "ai_temperature",
        "ai_system_prompt",
        # DeepSeek Harness 框架的驱动参数。2026-10-21 起驱动方式由
        # 「子进程 dsh --profile headless --json」改为 **ACP over WebSocket**：
        # 命令与 profile 这两个「起进程」才有的旋钮随之退役（没有子进程可起，
        # 也就没有可执行文件与 profile 可配），换成**连端点**需要的
        # 端点 / 凭据，外加工作目录 / 超时 / 审批策略。
        # ⇒ 键面不是「顺手多加了几个」，而是**驱动方式变了，配置面跟着变**。
        "ai_acp_url",
        "ai_acp_token",
        # 连接级模型路由（桥 2026-10-21 起支持 ?provider=&model=；留空 = 对端默认）。
        "ai_acp_provider",
        "ai_acp_model",
        "ai_acp_cwd",
        "ai_acp_timeout",
        "ai_acp_approval",
        # 会话历史 —— 账本级：每本账的 AI 对话独立，切账本不串。
        "ai_conversations",
        # 会话超时自动新开（2026-10-26）：点击 AI 图标时，若当前会话的最后活动
        # 距今超过阈值 ⇒ 自动开一条新会话，而不是接着旧会话聊。开关 + 分钟阈值，
        # 账本级。默认开、60 分钟（前端按 None 兜底，不在这里写死）。
        "ai_auto_new_session",
        "ai_auto_new_session_mins",
    ),
}

#: 全部「模块键」（扁平）。
MODULE_SETTINGS_COLUMNS: frozenset[str] = frozenset(
    key for keys in MODULE_SETTINGS_OWNERS.values() for key in keys
)

#: 占了模块设置的模块 id（声明顺序）。
MODULE_SETTINGS_MODULES: tuple[str, ...] = tuple(MODULE_SETTINGS_OWNERS)

#: **核心设置** —— 仍然住在用户级 ``settings`` 单行表上的那些列
#: （「这个人的界面」：基准币 / 会计口径 / 侧栏折叠…）。
#: 2026-10-21 之后 ``settings`` 恰好只有这些列（模块列已全部搬走），
#: ``module_settings_test.py`` 会**逐列**核对。
#: 2026-10-27 外观 8 列（主题 / 强调色 / 壁纸×4 / 涨跌色 / 收支色）随 0038
#: 迁移搬去账本级后，这里只剩「与账本内容无关的个人偏好」。
CORE_SETTINGS_COLUMNS: frozenset[str] = frozenset({
    # 主键与作用域（**只有 user_id**：0032 迁移删掉了残留的 ledger_id，
    # 见 Setting 的类注释 —— 那个列从未被读写，却会让删账本级联删到用户设置）
    "id", "user_id", "created_at", "updated_at",
    # 会计口径
    "base_currency", "settlement_rate_source", "cost_method",
    # 侧栏折叠是「这个人的界面偏好」（切账本不变），留在用户级。
    "sidebar_collapsed",
})

#: 键 → 归属（模块 id / ``"core"``）；未登记 ⇒ ``None``。
_COLUMN_OWNER: dict[str, str] = {c: "core" for c in CORE_SETTINGS_COLUMNS}
for _module, _keys in MODULE_SETTINGS_OWNERS.items():
    for _k in _keys:
        _COLUMN_OWNER[_k] = _module


def owner_of(key: str) -> str | None:
    """这个键归谁（模块 id 或 ``"core"``）；登记表里没有 ⇒ ``None``。"""
    return _COLUMN_OWNER.get(key)


def columns_of(module: str) -> tuple[str, ...]:
    """某个模块占用的键；不是模块返回空元组。"""
    return tuple(MODULE_SETTINGS_OWNERS.get(module, ()))


# ------------------------------------------------------------------
# 二、账本行的定位（读 / 写两个口径）
# ------------------------------------------------------------------
def _row(repos):
    """当前上下文对应的 ``ledger_settings`` 行（**只读，不建行**）。

    🚨 **定位链必须与** :meth:`SettingRepository.get_singleton` **逐级对齐**。
    两处一旦分叉，症状是「核心字段读得到、模块字段读不到」这种**半截状态**
    （用户级 ``settings`` 行有值、账本级 ``module_settings`` 却是空），而且不报错。

    三级（与 ``get_singleton()`` 同源）：

    1. ``repos.ledger_id`` ⇒ **本账本**那一行（正常请求路径；也是唯一会变的维度）；
    2. 否则 ``repos.user_id`` 的**默认账本**那一行（未迁移 / 未设默认账本的用户）；
    3. 否则 ``Setting.id == 1`` 那一行所属用户的默认账本（**匿名只读路径** ——
       只读接口不带 token 时 ``repos`` 两个作用域都是空，见
       ``repositories/README.md`` 与 ``e2e_test.py::http_json`` 的说明；
       旧行为就是回退到「库里的第一行」，本条忠实保留它，否则
       「不带 token 的只读接口」会从「悄悄读第一行」变成「读不到模块设置」）。

    都没有 ⇒ ``None``（模块键各取 ``None``，由读取方缺省语义兜底）。
    """
    if repos.ledger_id:
        return repos.ledger_settings.peek_current()

    ledger_id = _default_ledger_of_user(repos, repos.user_id)
    if not ledger_id:
        # 匿名只读：与 get_singleton() 的 `session.get(Setting, 1)` 同一判据。
        # ⚠️ 它读的是「库里第一行」而不是「请求者的行」—— 这是既有行为（多用户
        # 之前的设计残留），本项目把它记在文档里而没有改掉；本条**保持原样**，
        # 免得一次「搬家」顺手改变了只读接口的可见性。
        from ..db.models import Setting  # 局部导入

        row = repos.session.get(Setting, 1)
        ledger_id = _default_ledger_of_user(repos, getattr(row, "user_id", None))
    if not ledger_id:
        return None
    return repos.ledger_settings.find_one(ledger_id=ledger_id)



def _default_ledger_of_user(repos, user_id: str | None) -> str | None:
    """某用户的默认账本 id（没有该用户 / 未设默认 ⇒ ``None``）。"""
    if not user_id:
        return None
    from ..db.models import User  # 局部导入

    user = repos.session.get(User, user_id)
    return getattr(user, "default_ledger_id", None) or None


def blob(repos) -> dict:
    """当前账本的模块设置原始字典（**只读**；没有就是空字典）。"""
    row = _row(repos)
    data = getattr(row, "module_settings", None) if row is not None else None
    return dict(data) if isinstance(data, dict) else {}


def read(repos, module: str) -> dict:
    """某个模块的全部键（缺失的键取 ``None``，与 NULL 列等价）。"""
    if module not in MODULE_SETTINGS_OWNERS:
        raise RepositoryError(f"未知的模块设置分组：{module}", 400)
    data = blob(repos)
    return {key: data.get(key) for key in MODULE_SETTINGS_OWNERS[module]}


def read_key(repos, key: str):
    """单个键的值（未登记 ⇒ 400；未配置 ⇒ ``None``）。"""
    owner = owner_of(key)
    if owner is None or owner == "core":
        raise RepositoryError(f"{key} 不是模块设置键", 400)
    return blob(repos).get(key)


def patch(repos, values: Mapping) -> dict:
    """把模块键**合并**进当前账本那一行（没有该行才建）。返回合并后的整块。

    合并而不是覆盖：调用方通常只带本次改动的那几个键（PATCH 语义），
    整块覆盖会把没传的键悄悄抹掉。
    """
    unknown = [k for k in values if owner_of(k) not in MODULE_SETTINGS_OWNERS]
    if unknown:
        raise RepositoryError(f"这些不是模块设置键：{'、'.join(sorted(unknown))}", 400)
    row = repos.ledger_settings.for_current()
    if row is None:
        # 没有账本上下文 —— 模块设置无处可存。**明确报错**而不是静默丢：
        # 静默丢的表现正是「设置保存成功、刷新就回去了」（本项目踩过的坑）。
        raise RepositoryError("没有账本上下文，模块设置无法保存", 400)
    data = dict(row.module_settings or {})
    data.update(values)
    repos.ledger_settings.update(row, {"module_settings": data})
    return data


def snapshot(repos) -> dict:
    """整块快照：``{module: {key: 值}}``（每个键都在，未配置为 ``None``）。

    序列化与备份共用它 —— 两边都要**同一个形状**，否则备份回灌会丢键。
    """
    data = blob(repos)
    return {
        module: {key: data.get(key) for key in keys}
        for module, keys in MODULE_SETTINGS_OWNERS.items()
    }


# ------------------------------------------------------------------
# 三、读取外观（让读取点零改写）
# ------------------------------------------------------------------
class ModuleSettingsView:
    """把「账本级模块设置」与「用户级设置」合成**一个只读对象**。

    读取点原先写 ``setting = repos.settings.get_singleton()`` 然后取
    ``setting.reports_panels`` —— 现在写 ``module_settings.view(repos)``，
    **属性名一字不变**：模块键取自账本级 blob，其余透明转给用户级 settings 行。

    ⚠️ 用户级 settings 行**按需**取（只在访问非模块属性时才 ``get_singleton()``）：
    纯模块读取点（投资 / 衣柜 / 报表 / 待办）因此不会为一次读而建出 settings 行。
    """

    __slots__ = ("_blob", "_repos", "_core")

    def __init__(self, blob_data: dict, repos) -> None:
        object.__setattr__(self, "_blob", blob_data)
        object.__setattr__(self, "_repos", repos)
        object.__setattr__(self, "_core", None)

    def __getattr__(self, name: str):
        blob_data = object.__getattribute__(self, "_blob")
        if name in MODULE_SETTINGS_COLUMNS:
            # 未配置 ⇒ None（与 ALTER TABLE ADD COLUMN 之后的 NULL 等价）——
            # 读取方各自的兜底一字未动，所以行为与搬迁前**逐字一致**。
            return blob_data.get(name)
        core = object.__getattribute__(self, "_core")
        if core is None:
            core = object.__getattribute__(self, "_repos").settings.get_singleton()
            object.__setattr__(self, "_core", core)
        return getattr(core, name)


def view(repos) -> ModuleSettingsView:
    """读取用的只读外观（模块键账本级 + 其余用户级）。"""
    return ModuleSettingsView(blob(repos), repos)


__all__ = [
    "MODULE_SETTINGS_OWNERS",
    "MODULE_SETTINGS_COLUMNS",
    "MODULE_SETTINGS_MODULES",
    "CORE_SETTINGS_COLUMNS",
    "owner_of",
    "columns_of",
    "blob",
    "read",
    "read_key",
    "patch",
    "snapshot",
    "ModuleSettingsView",
    "view",
]