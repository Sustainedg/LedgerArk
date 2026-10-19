# AI生成
"""per-ledger 模块开关的计算逻辑。

全局开关（``config.yaml`` 的 ``modules`` 段）是**进程级默认**；
账本覆盖（``ledger_settings.module_overrides``，每账本一行）是**账本级偏好**。

模块按账本类型分三类：
  * **通用模块**（默认）            ⇒ 个人 / 企业账本都可开可关；
  * **个人专属**（``personal_only``）⇒ 仅个人账本可用，企业账本里始终关；
  * **企业专属**（``enterprise_only``）⇒ 仅企业账本可用，个人账本里始终关；
  * **系统级**（``system``）        ⇒ 任何账本都始终开，不可覆盖。

合并规则（优先级从高到低）：
  1. 系统级模块 ⇒ **始终 True**；
  2. 个人专属模块在非个人账本 ⇒ **始终 False**；
  3. 企业专属模块在非企业账本 ⇒ **始终 False**；
  4. 账本覆盖里有该模块 ⇒ 用覆盖值；
  5. 否则 ⇒ 用全局配置。

🚨 **存储曾经放错位置（2026-10-19 修复）**：覆盖曾存在 ``settings.module_overrides``
（**用户级单行表**）上，一个用户的全部账本共享同一份开关 —— 企业账本里关模块、
个人账本跟着消失；新建账本写「默认全关」还会把别的账本刚开的模块关掉。
0028 迁移起搬到 ``ledger_settings``（每账本恰好一行）。
"""
from __future__ import annotations

from ..core.config import MODULES, Settings
from ..db.models import Ledger
from ..repositories.repos import Repositories

#: 模块 id → 是否系统级
_SYSTEM_MODULES: dict[str, bool] = {m["id"]: bool(m.get("system")) for m in MODULES}

#: 模块 id → 是否个人专属
_PERSONAL_ONLY_MODULES: dict[str, bool] = {m["id"]: bool(m.get("personal_only")) for m in MODULES}

#: 模块 id → 是否企业专属
_ENTERPRISE_ONLY_MODULES: dict[str, bool] = {m["id"]: bool(m.get("enterprise_only")) for m in MODULES}

#: 全局配置单例（启动时载入，模块开关的进程级默认值）。
_settings = Settings.load()


def _global_enabled(name: str) -> bool:
    """全局配置文件里的默认值（``config.yaml`` 的 ``modules`` 段）。"""
    return _settings.module_enabled(name)


def _ledger_kind(repos: Repositories) -> str | None:
    """当前账本的 kind（personal / enterprise / team）。"""
    if not repos.ledger_id:
        return None
    ledger = repos.session.get(Ledger, repos.ledger_id)
    return ledger.kind if ledger else None


def _is_personal(kind: str | None) -> bool:
    return kind not in ("enterprise", "team")


def _is_enterprise(kind: str | None) -> bool:
    return kind in ("enterprise", "team")


def compute_module_states(repos: Repositories) -> dict[str, bool]:
    """计算**当前账本**的模块开关状态。

    覆盖读 ``ledger_settings``（每账本一行，``peek_current`` 只读不建行）；
    没有账本上下文 / 该账本从未配置过 ⇒ 无覆盖，全部回退全局配置。

    :return: ``{module_id: bool}``，键覆盖全部 ``MODULES``。
    """
    row = repos.ledger_settings.peek_current()
    overrides = (getattr(row, "module_overrides", None) or {}) if row else {}

    kind = _ledger_kind(repos)
    personal = _is_personal(kind)
    enterprise = _is_enterprise(kind)

    states: dict[str, bool] = {}
    for m in MODULES:
        mid = m["id"]
        if _SYSTEM_MODULES.get(mid):
            states[mid] = True
        elif _PERSONAL_ONLY_MODULES.get(mid) and not personal:
            states[mid] = False
        elif _ENTERPRISE_ONLY_MODULES.get(mid) and not enterprise:
            states[mid] = False
        elif mid in overrides:
            states[mid] = bool(overrides[mid])
        else:
            states[mid] = _global_enabled(mid)
    return states


def default_overrides_for_new_ledger() -> dict[str, bool]:
    """新账本的默认模块覆盖：所有通用模块 OFF。

    系统级 / 个人专属 / 企业专属模块不进覆盖（由账本类型决定）。
    """
    return {
        m["id"]: False
        for m in MODULES
        if not m.get("system")
        and not m.get("personal_only")
        and not m.get("enterprise_only")
    }


def _validate_toggle(repos: Repositories, name: str, enabled: bool) -> None:
    """校验模块开关是否允许，不读/写数据。

    未知模块名 ⇒ 400；系统级模块不可禁；个人专属模块在非个人账本不可改；企业专属同理。
    """
    from ..repositories.base import RepositoryError

    meta = next((m for m in MODULES if m["id"] == name), None)
    if meta is None:
        raise RepositoryError(
            f"未知的功能模块：{name!r}。可选：{'、'.join(m['id'] for m in MODULES) or '（无）'}"
        )
    label = meta["label"]

    if _SYSTEM_MODULES.get(name):
        if not enabled:
            raise RepositoryError(f"「{label}」是系统级模块，不可禁用。")
        return
    kind = _ledger_kind(repos)
    if _PERSONAL_ONLY_MODULES.get(name) and not _is_personal(kind):
        raise RepositoryError(f"「{label}」是个人账本专属模块，不适用于企业 / 团队账本。")
    if _ENTERPRISE_ONLY_MODULES.get(name) and not _is_enterprise(kind):
        raise RepositoryError(f"「{label}」是企业账本专属模块，不适用于个人账本。")


def set_module_override(repos: Repositories, name: str, enabled: bool) -> dict[str, bool]:
    """设置**当前账本**某个模块的开关（只影响这一本账本）。

    系统级模块拒绝（不可禁用）。
    个人专属模块在非个人账本里拒绝（不适用）。
    企业专属模块在非企业账本里拒绝（不适用）。
    :return: 更新后的完整模块状态。
    """
    _validate_toggle(repos, name, enabled)
    if _SYSTEM_MODULES.get(name):
        # 系统级模块始终 True，不写覆盖（写了也没意义，compute 仍会强制 True）。
        return compute_module_states(repos)

    row = repos.ledger_settings.for_current()
    if row is None:
        # for_current 只在「没有账本上下文」时返回 None —— 而 _validate_toggle
        # 已经按账本类型校验过，走到这里说明 repos 连 ledger_id 都没有，
        # 属于「无法定位要配置哪本账」的调用方错误。
        from ..repositories.base import RepositoryError
        raise RepositoryError("未指定账本，无法保存模块开关", 400)

    overrides = dict(getattr(row, "module_overrides", None) or {})
    if overrides.get(name) == enabled:
        # 已是该值：校验已过，不重复写盘（让「重复关停 changed=False」真的不落盘）。
        return compute_module_states(repos)
    overrides[name] = enabled
    repos.ledger_settings.update(row, {
        "module_overrides": overrides,
        "user_id": repos.user_id,
    })
    repos.session.flush()
    return compute_module_states(repos)


def write_ledger_overrides(repos: Repositories, overrides: dict[str, bool]) -> None:
    """给当前账本写一份**完整的**初始覆盖（建账 / 演示播种用）。

    与 :func:`set_module_override`（改一个键）相对，这里是整份覆写 ——
    调用方都是「这本账刚建出来、覆盖理应为空」的场景；对已有覆盖的账本
    调它会**替换**整份配置，慎用于存量账本。
    """
    row = repos.ledger_settings.for_current()
    if row is None:
        return
    repos.ledger_settings.update(row, {
        "module_overrides": dict(overrides or {}),
        "user_id": repos.user_id,
    })
    repos.session.flush()


# ------------------------------------------------------------------
# per-user 模块权限（企业级精细化授权）
# ------------------------------------------------------------------
def effective_module_states(repos: Repositories) -> dict[str, bool]:
    """当前用户在当前账本里**实际可见**的模块状态。

    合并两层：

    1. **账本级**（``compute_module_states``）：per-ledger 覆盖 + 账本类型约束；
    2. **用户级**（``User.module_permissions``）：管理员对每个用户的功能模块授权。

    最终可见性 = 账本级 AND 用户级。用户级 ``None`` / ``{}`` = 不限制（全放行），
    个人模式用户通常如此；企业模式用户由管理员按模块精细化授权。

    本函数供 ``GET /api/meta`` 下发前端菜单，是**前端模块可见性的唯一真相源**。
    ``GET /api/modules``（设置页「模块管理」）仍用 ``compute_module_states``，
    因为那一页管的是账本级配置，不该被当前用户自己的权限过滤掉。
    """
    states = compute_module_states(repos)
    if not repos.user_id:
        return states
    from ..db.models import User
    user = repos.session.get(User, repos.user_id)
    if user is None:
        return states
    perms = getattr(user, "module_permissions", None)
    if not perms:
        return states
    for mid, allowed in perms.items():
        if mid in states and not allowed:
            states[mid] = False
    return states