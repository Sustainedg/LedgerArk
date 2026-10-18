"""功能模块开关服务：快照 / 热切换。

设置页「模块管理」标签背后的全部逻辑都在这里。它**不碰业务数据** ——
关停一个模块不删任何东西（持仓科目、流水、已选的投资分组全部原样保留），
这是「关停不删数据、不清配置」那条约定在服务层的落点。

三个概念与「存储与数据」标签同构（那里的 running / configured / restartRequired）：

``running``          此刻**路由表里挂没挂**（``ModuleRuntime``）
``configured``       下次启动会用的值（``Settings.module_enabled``，含环境变量覆盖）
``pending``          两者不一致 —— 手改了配置文件还没重启

⚠️ 与数据库驱动最大的区别：驱动只能「写配置 + 重启生效」，因为一个进程里挂两套
   Engine 的正确性成本太高；模块开关**点了立刻生效**，所以这里写盘成功后还要
   动运行期路由表。**顺序不能反**：先 ``write_module`` 落盘、再 ``set_enabled``
   生效。反过来的话，写盘一失败就变成「页面说关了、重启后又回来了」。
"""
from __future__ import annotations

from ..core.config import MODULES, Settings, write_module
from ..core.modules_runtime import ModuleRuntime
from ..repositories.base import RepositoryError

#: 模块 id → 元信息（渲染设置页卡片用），由 ``core/config.py`` 的 MODULES 长出来。
META_BY_ID: dict[str, dict[str, str]] = {item["id"]: item for item in MODULES}


def _fresh(settings: Settings) -> Settings:
    """重新读一遍磁盘上的配置文件。

    ``settings`` 是启动时载入的内存快照，写完模块开关它**不会自己更新**；
    而且用户完全可能在服务运行期间手改 ``config.yaml``。
    与 ``services/database.py`` 的同名辅助函数是一回事（各自留一份，
    免得两个服务为了一个三行函数互相 import）。

    读坏了就退回内存快照 —— 这个接口是**只读路径**，不能因为配置坏了而崩；
    真要写盘时 ``write_module`` 自己会做回读校验。
    """
    try:
        return Settings.load(settings.config_path)
    except Exception:                              # noqa: BLE001
        return settings


def _resolve(name: str) -> dict[str, str]:
    """校验模块名并取回元信息；不在白名单里抛 400。"""
    key = (name or "").strip()
    meta = META_BY_ID.get(key)
    if meta is None:
        raise RepositoryError(
            f"未知的功能模块：{name!r}。可选：{'、'.join(META_BY_ID) or '（无）'}"
        )
    return meta


def _option(live: Settings, runtime: ModuleRuntime, meta: dict[str, str]) -> dict:
    """单个模块的展示信息（运行期 / 配置 / 锁定三态）。"""
    name = meta["id"]
    running = runtime.is_enabled(name) if runtime.bound else live.module_enabled(name)
    configured = live.module_enabled(name)
    env_lock = live.module_env_lock(name)
    system = bool(meta.get("system"))
    return {
        "id": name,
        "label": meta["label"],
        "summary": meta["summary"],
        "entry": meta.get("entry", ""),
        "impact": meta["impact"],
        "running": running,
        "configured": configured,
        # 手改配置文件没重启 / 环境变量与文件不一致时才会出现
        "pending": configured != running,
        "envLock": env_lock or "",
        "envLocked": bool(env_lock),
        "locked": bool(env_lock) or system,
        "system": system,
        "lockHint": (
            f"环境变量 {env_lock} 接管了这个模块，改配置文件重启后会被它覆盖。"
            f"去掉该环境变量后本页才能切换。"
        ) if env_lock else (
            "系统级模块，不可禁用。"
        ) if system else "",
    }


def snapshot(settings: Settings, runtime: ModuleRuntime) -> dict:
    """全部可关停模块的当前状态。"""
    live = _fresh(settings)
    options = [_option(live, runtime, meta) for meta in MODULES]
    locked = [o for o in options if o["locked"]]
    return {
        "configPath": str(live.config_path),
        "configWritable": not locked,
        "envLockHint": locked[0]["lockHint"] if locked else "",
        "count": len(options),
        "enabledCount": len([o for o in options if o["running"]]),
        "modules": options,
    }


def set_enabled(settings: Settings, runtime: ModuleRuntime,
                name: str, enabled: bool) -> dict:
    """启用 / 停用一个模块：**写配置 + 立刻生效**。

    拒绝的两种情况，都是「做了会更糟」：

    * **环境变量接管**（``LEDGER_MODULES_<NAME>``）—— 写进文件的值重启后会被
      覆盖。虽然热切换当下有效，但用户会遇到「关了、重启、它自己回来了」，
      那比直接告诉他「这里切不了」更难理解，所以与前缀同源的
      「存储与数据」标签保持同一套判据。
    * **已经是目标状态** —— 配置与运行期都对了，就不写盘（``changed=false``，
      幂等）。判据要**同时**看两边：只比配置的话，「配置对、运行期不对」
      （手改文件后点了开关）会被误判成无事可做。
    """
    meta = _resolve(name)
    key = meta["id"]
    live = _fresh(settings)

    # 系统级模块不可禁用
    if meta.get("system") and not enabled:
        raise RepositoryError(
            f"「{meta['label']}」是系统级模块，不可禁用。"
        )

    lock = live.module_env_lock(key)
    if lock:
        raise RepositoryError(
            f"环境变量 {lock} 接管了「{meta['label']}」模块，此时改写配置文件不会生效。"
            f"请先去掉该环境变量，再在本页切换。"
        )

    unchanged = (live.file_module(key) == enabled
                 and (not runtime.bound or runtime.is_enabled(key) == enabled))
    if unchanged:
        data = snapshot(settings, runtime)
        data["changed"] = False
        return data

    try:
        write_module(key, enabled, live.config_path)
    except Exception as exc:                       # noqa: BLE001
        raise RepositoryError(f"写入配置文件失败：{type(exc).__name__}: {exc}") from exc

    # 落盘之后才动运行期 —— 见模块文档里「顺序不能反」那一段
    if runtime.bound:
        runtime.set_enabled(key, enabled)

    data = snapshot(settings, runtime)
    data["changed"] = True
    return data
