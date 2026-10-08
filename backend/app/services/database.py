"""数据库设定服务：当前后端 / 待生效后端 / 切换 / 连通性探测。

设置页「数据库」标签背后的全部逻辑都在这里。它**不碰业务数据** ——
清空账本数据属于账本变更，放在 ``services/ledger.py``（``purge_ledger``）。

三个必须讲清楚的概念
--------------------
``running``      进程此刻**正在用**的驱动（``Database.backend.name``），运行期不可变
``configured``   磁盘配置**下次启动会用**的驱动（``Settings.next_driver``）
``restartRequired``  两者不一致 —— 也就是「设置页改了，但还没重启」

驱动切换只写 ``config.yaml``，**当前进程不会跟着换库**，所以界面必须显式提示重启。
这不是偷懒：一个进程里同时挂着两套 Engine、两套会话与连接池，还要在事务中途换
绑定，正确性成本远高于「改配置 + 重启」。
"""
from __future__ import annotations

import importlib.util

from ..core.config import Settings, write_driver
from ..core.version import version_info
from ..db.migrations import current_revision as db_current_revision
from ..db.engine import probe_target, safe_url, sqlite_file_of
from ..repositories.base import RepositoryError
from .storage_providers import available_engines

#: 可切换的驱动及其展示信息。加新库时先扩这里，再补 db/dialects 的后端实现。
#: ``module`` 是该驱动所需的 Python 包（None = 标准库自带，永远可用）。
DRIVERS: tuple[dict, ...] = (
    {
        "id": "sqlite",
        "label": "SQLite",
        "kind": "本地文件",
        "summary": "单文件、零配置，随项目走。适合个人单机使用。",
        # 探测模块名（None = 标准库自带，永远可用）
        "module": None,
    },
    {
        "id": "postgresql",
        "label": "PostgreSQL",
        "kind": "服务端数据库",
        "summary": "需要先跑起一个 PostgreSQL 服务，并在 config.yaml 里填好连接信息。",
        "module": "psycopg",
    },
)


def _module_available(name: str | None) -> bool:
    """驱动包是否已安装。缺了它切过去会在下次启动直接崩，必须提前说。"""
    if name is None:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _mask_secret(value: str) -> str:
    """脱敏敏感值（密码等）：只回前端「有没有设」与「前几位」，不回完整值。

    设置页要显示「已设置 / 未设置」并让用户判断要不要改，但完整密码
    不该出现在 HTTP 响应里 —— 哪怕是本机-only 部署，浏览器扩展 /
    网络面板都能截到。返回前 4 位 + ``****`` 仅供用户辨认。
    """
    if not value:
        return ""
    if len(value) <= 4:
        return "****"
    return value[:4] + "****"


def _fresh(settings: Settings) -> Settings:
    """重新读一遍磁盘上的配置文件。

    ``settings`` 是启动时载入的内存快照，切完驱动它**不会自己更新**；
    而且用户完全可能在服务运行期间手改 ``config.yaml``。
    每次请求都回读一次（文件很小，本接口调用频率极低），
    换来的是「界面显示的永远是磁盘真相」—— 否则会出现「明明改过却仍显未改」。
    """
    try:
        return Settings.load(settings.config_path)
    except Exception:                              # noqa: BLE001 —— 配置坏了也不能让只读接口崩
        return settings


def _next_driver(live: Settings, running: str) -> str:
    """重启后会生效的驱动（把 ``LEDGER_DB_URL`` 这个最高优先级也算进去）。"""
    if live.env_lock == "LEDGER_DB_URL":
        # 完整连接串接管时，驱动由 URL 的 scheme 决定 —— 重启也还是它，
        # 配置文件里的 driver 完全不起作用。
        return running
    return live.next_driver


def _driver_option(settings: Settings, entry: dict, *, running: str,
                   next_driver: str, live_url: str) -> dict:
    """单个驱动的展示信息（含它指向的存储目标）。

    ⚠️ 「当前正在跑的那个」必须展示**真实连接串** ``live_url``，不能拿配置算：
    当 ``LEDGER_DB_URL`` 接管时，配置里的 sqlite 路径和实际连的库根本不是一回事，
    照配置显示等于骗用户。
    """
    is_running = entry["id"] == running
    url = live_url if is_running else settings.build_url_for(entry["id"])
    installed = _module_available(entry.get("module"))
    option = {
        "id": entry["id"],
        "label": entry["label"],
        "kind": entry["kind"],
        "summary": entry["summary"],
        "url": safe_url(url),
        "target": "",
        "exists": None,
        "sizeBytes": None,
        "active": is_running,
        "pending": entry["id"] == next_driver,
        "installed": installed,
    }

    if url.startswith("sqlite"):
        path = sqlite_file_of(url)
        if path is not None:
            option["target"] = str(path)
            option["exists"] = path.exists()
            option["sizeBytes"] = path.stat().st_size if path.exists() else 0
    else:
        cfg = settings.db.get("postgresql", {})
        option["target"] = (f"{cfg.get('host', '127.0.0.1')}:{cfg.get('port', 5432)}"
                            f"/{cfg.get('database', 'ledger')}")
        option["schema"] = cfg.get("schema") or ""

    if not installed:
        option["note"] = f"缺少 Python 驱动包 {entry['module']}，切换后无法启动"
    elif is_running and settings.env_lock:
        option["note"] = f"实际连接由 {settings.env_lock} 指定，与配置文件无关"
    return option


def _resolve_driver(driver: str) -> dict:
    """校验驱动名并取回它的定义表项；不在白名单里抛 400。

    ``switch_driver`` 与 ``probe`` 都需要这一步，抽出来是为了让校验规则和
    报错文案都只有一份。
    """
    key = (driver or "").strip().lower()
    known = {entry["id"] for entry in DRIVERS}
    if key not in known:
        raise RepositoryError(
            f"不支持的数据库驱动：{driver!r}。可选：{'、'.join(sorted(known))}"
        )
    return next(entry for entry in DRIVERS if entry["id"] == key)


def _schema_version(database) -> str:
    """当前库的 Alembic 结构版本（``alembic_version`` 表里那一行）。

    读不到时返回 ``""`` 而不是抛异常或编一个值：
    设置页要展示的是信息，缺了不该让整个接口500 —— 那会让用户以为数据库坏了。
    真正的迁移在 lifespan 里已经跑过了（读不到只说明这个库没有版本记录）。
    """
    try:
        return db_current_revision(database.engine) or ""
    except Exception:                                   # noqa: BLE001 —— 只读展示
        return ""


def snapshot(settings: Settings, database) -> dict:
    """数据库设定总览。

    出参前四个键与旧的 `GET /api/db/info`（``db.describe()``）**保持同形**，
    所以「数据管理」标签里读 ``info.driver`` 的老代码不用改。
    """
    live = _fresh(settings)
    running = database.backend.name
    next_driver = _next_driver(live, running)
    lock = live.env_lock

    return {
        # ---- 系统信息（设置页「系统信息」卡片）----
        # 刻意挂在 /api/db/info 上而不是新开一个接口：这个请求设置页**本来就会发**，
        # 多加一个接口就多一次取数往返，而版本号是纯内存常量、零查询成本。
        # 键名用 ``system`` 嵌套，避免把 version 这类顶层键混进数据库字段区。
        "system": {**version_info(), "schemaVersion": _schema_version(database)},

        # ---- 与原 /api/db/info 同形（勿改）----
        "url": safe_url(database.url),
        "driver": running,
        "backend": running,
        "capabilities": database.backend.describe().get("capabilities", {}),

        # ---- 数据库设定 ----
        "running": running,
        "configured": next_driver,
        "restartRequired": next_driver != running,
        "configPath": str(live.config_path),
        "configWritable": lock is None,
        "envLock": lock,
        "envLockHint": (
            f"环境变量 {lock} 已接管数据库选择，改配置文件不会生效。"
            f"去掉该环境变量后本页才能切换。"
        ) if lock else "",
        "pool": {
            key: live.db.get(key)
            for key in ("pool_size", "max_overflow", "pool_recycle")
        },
        "options": [
            _driver_option(live, entry, running=running,
                           next_driver=next_driver, live_url=database.url)
            for entry in DRIVERS
        ],

        # ---- 对象存储（附件机制）----
        # 与驱动同一模式：``engine`` 是磁盘配置（下次启动会用），
        # ``runningEngine`` 是当前进程在用的，两者不一致 → restartRequired。
        # ``password`` 脱敏返回（见 ``_mask_secret``），前端据此判断「已设 / 未设」。
        # ``email`` 非敏感，直接回显（用户需要知道哪个账号已配置）。
        "storage": {
            "engine": live.storage_engine,
            "runningEngine": settings.storage_engine,
            "restartRequired": live.storage_engine != settings.storage_engine,
            "cloudreve": {
                "baseUrl": live.storage_cloudreve_base_url,
                "email": live.storage_cloudreve_email,
                "hasEmail": bool(live.storage_cloudreve_email),
                "password": _mask_secret(live.storage_cloudreve_password),
                "hasPassword": bool(live.storage_cloudreve_password),
                "basePath": live.storage_cloudreve_base_path,
                "baseUri": live.storage_cloudreve_base_uri,
            },
            "webdav": {
                "baseUrl": live.storage_webdav_base_url,
                "username": live.storage_webdav_username,
                "hasUsername": bool(live.storage_webdav_username),
                "password": _mask_secret(live.storage_webdav_password),
                "hasPassword": bool(live.storage_webdav_password),
                "basePath": live.storage_webdav_base_path,
            },
            "availableEngines": list(available_engines()),
        },
    }


def switch_driver(settings: Settings, database, driver: str) -> dict:
    """把驱动写进 ``config.yaml``，返回切换后的设定快照。**不重启、不换库。**

    拒绝的两种情况，都是「写了也没用 / 写了更糟」：
    * 环境变量接管（``LEDGER_DB_URL`` / ``LEDGER_DB_DRIVER``）—— 下次启动仍按环境变量走，
      用户会以为切换失败；
    * 配置里已经写着同一个驱动 —— 不写盘，直接返回现状（``changed=false``，幂等）。
    """
    _resolve_driver(driver)          # 不在白名单里直接 400

    live = _fresh(settings)

    lock = live.env_lock
    if lock:
        raise RepositoryError(
            f"环境变量 {lock} 已接管数据库选择，此时改写配置文件不会生效。"
            f"请先去掉该环境变量，再在本页切换。"
        )

    if (live.file_driver or live.default_driver) == driver:
        # 配置里已经写着它了 —— 包括「已切过、只等重启」的情况。
        # 此刻再写一遍是同一份内容，只会白白改 mtime，所以直接返回现状。
        # 注意判据是「配置文件里写的什么」而不是 running：刚切完还没重启时
        # running 仍是旧驱动，但那并不代表这次点击有东西可改。
        data = snapshot(settings, database)
        data["changed"] = False
        return data

    try:
        write_driver(driver, live.config_path)
    except Exception as exc:                       # noqa: BLE001
        raise RepositoryError(f"写入配置文件失败：{type(exc).__name__}: {exc}") from exc

    data = snapshot(settings, database)
    data["changed"] = True
    return data


def probe(settings: Settings, database, driver: str) -> dict:
    """探测「切到该驱动后」的目标库能否连上（只读，不改任何数据）。"""
    entry = _resolve_driver(driver)  # 不在白名单里直接 400
    driver = entry["id"]

    live = _fresh(settings)
    if not _module_available(entry.get("module")):
        return {
            "driver": driver,
            "ok": False,
            "installed": False,
            "error": f"缺少 Python 驱动包 {entry['module']}。"
                     f"请先安装（如 pip install \"{entry['module']}[binary]\"）再切换。",
        }

    url = live.build_url_for(driver)
    # 探测的就是「当前正在跑的这个库」时，直接复用现成引擎：省一次连接，
    # 也避免 sqlite 上多出一个连接池。这条判断只看 running，不看环境变量 ——
    # 无论驱动是怎么定下来的，``database`` 连的就是它。
    if driver == database.backend.name:
        info = database.health()
        return {
            "driver": driver,
            "ok": bool(info.get("ok")),
            "url": safe_url(database.url),
            "backend": database.backend.name,
            "inUse": True,
            "installed": True,
            "message": "这是当前正在使用的数据库，连接正常",
        }

    result = probe_target(url, driver=driver, db_config=live.db)
    result["installed"] = True
    result["inUse"] = False
    return result
