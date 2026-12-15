# AI生成
"""系统自更新：从 GitHub Release 检测、安装新版本、回滚，并原地重启进程。

部署形态
--------
两种形态共用一套代码，靠 ``releases/current`` 软链是否存在来区分：

* **托管模式**（Docker / 安装包）：``releases/`` 下按版本各占一个子目录，
  ``current`` 软链指向正在运行的版本。更新 = 下载 Release 产物包 → 解压成新子目录
  → 改指针 → ``os.execv`` 原地重启。
* **开发模式**（直接在仓库里跑，没有 ``current`` 指针）：**只检测不安装** ——
  升级要动正在运行的代码本身，开发机上由 git 管，一键更新没有意义。
  这不是功能缺失，是**如实告知**：界面会说明「当前是开发模式，请用 git 更新」。

版本级更新的口径
----------------
**只有 GitHub Release 才算一个版本**（tag 去掉 ``v`` 前缀后等于版本号），
main 上的日常 commit **不构成更新**。这条口径是本模块存在的全部理由：
旧实现按 ``git log HEAD..origin/main`` 判更新，等于把每一个开发中的提交
都当成「新版本」推给用户。

回滚：本地优先，缺失则网络
--------------------------
回滚目标 = ``releases/`` 里除当前版本外的最高版本。

* **本地有该版本目录** → 直接切软链。瞬时、原子、**离线可用**（不联网）。
* **本地没有**（被清理过、或从没装过那个版本）→ 从 GitHub 下载那个 tag 的产物包，
  走**与安装完全相同**的管线（下载 → SHA256 校验 → 安全解压 → 原子改名 → 切指针）。

「本地优先」是刻意的：回滚是**故障时的救命操作**，那时网络往往正是出问题的东西。
本地有货还去下载，等于把可用的回滚变成不可用。

为什么用 ``os.execv`` 而不是 ``os._exit``
----------------------------------------
``os._exit`` 会让进程真的退出，容器里 uvicorn 是 PID 1 ⇒ 容器随之退出 ⇒
Docker 重新拉起 ⇒ **新装的依赖全丢**（pip 装在容器可写层，recreate 就没了）。
``os.execv`` 替换的是**当前进程映像**：PID、文件描述符、环境变量全部保留，
容器不退出，依赖还在。

两个必须处理的陷阱：

1. 进程可能由 ``python run.py`` 起（``sys.argv[0]`` 是 run.py 路径），
   也可能由 ``python -m uvicorn`` 起（``sys.argv[0]`` 是 uvicorn 的 ``__main__.py``
   脚本路径，直接 execv 会 Exec format error）—— 统一由 :func:`restart_command`
   重建 argv：解释器用 ``sys.executable``（永远正确），入口按本项目的实际启动方式拼。
2. **cwd 不随 exec 变化**：进程的工作目录还停在旧版本的 ``backend/``，
   重启后会从旧目录导入代码 ⇒ exec 前必须先把 cwd 切到新版本的 ``backend/``。

它不碰数据库、不碰业务语义，所以放在 core 层（与 ``version.py`` / ``changelog.py`` 同族）。
"""
from __future__ import annotations

import io
import json
import logging
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from ..domain.release_version import (
    normalize_version,
    sort_versions,
    version_eq,
    version_gt,
)
from .config import BACKEND_DIR, relative_base
from .selfupdate_github import (
    MAX_ARCHIVE_BYTES,
    check_latest,
    previous_release_version,
    _download_asset,
    _fetch_release_by_version,
    _resolve_sha256,
)
from .selfupdate_release import Release, SelfUpdateError
from .version import version_label

log = logging.getLogger("ledger.selfupdate")

#: 解压出的文件数上限。
MAX_ARCHIVE_FILES = 20_000

#: 产物包体积上限见 ``selfupdate_github.MAX_ARCHIVE_BYTES``（下载侧定义，
#: 解压侧共用）—— 只防下载侧的话，一个高压缩比的小包能解压出几十 GB 把磁盘写满。

#: 产物包里应当出现的标志文件（解压后用于校验「这真的是一个能启动的应用版本」）。
#: ``backend/app/main.py`` 必须在：缺了它新版本起不来（execv 后直接起不来 ASGI app）。
PAYLOAD_MARKERS = (
    "backend/app/main.py",
    "backend/app/core/version.py",
    "frontend/index.html",
)

#: ``releases/`` 里最多保留的版本数（**含正在运行的**）。旧版本留着是为了回滚，
#: 但不能无限堆积 —— 每个版本都是一份完整代码副本。
KEEP_VERSIONS = 3

#: 重启动作记录文件名（放在数据目录，跨重启存活）。
_RESTART_MARKER = "restart-marker.json"

#: 当前动作的锁：install / rollback 是「改磁盘 + 重启进程」的长动作，
#: 同一时刻只允许一个。第二个请求必须被挡住，而不是把磁盘改到半途。
_lock = threading.Lock()
_busy: str | None = None


# ---------------------------------------------------------------------------
# 路径与形态
# ---------------------------------------------------------------------------


def _app_root() -> Path:
    """应用根目录。

    源码模式 = 仓库根；托管模式 = 正在运行的版本目录。

    ⚠️ **回溯层数必须与本文件的位置对齐**：本文件在 ``backend/app/core/`` 下，
    比 ``core/config.py`` **多一层**（它在 core/ 里，而 config.py 在 core/ 里但
    ``APP_DIR`` 是 ``core`` 的父）。逐级回溯：

    * 源码模式 ``<repo>/backend/app/core/selfupdate.py`` → 四级回溯 = ``<repo>``
    * 托管模式 ``<releases>/V0.06/backend/app/core/selfupdate.py`` → 四级回溯 = ``<releases>/V0.06``

    少回溯一级会静默找错目录（``releases/`` 被算成 ``backend/releases``），
    那时更新会装到没人读的地方 —— 不报错，只是永远不生效。
    """
    return Path(__file__).resolve().parent.parent.parent.parent


def releases_root() -> Path:
    """``releases/`` 目录（版本目录与 ``current`` 指针的存放处）。

    两种形态里相对位置不同，各算各的、谁存在用谁：

    * 托管模式：版本目录（:func:`_app_root`）的**父**目录就是 ``releases/``；
    * 源码模式：仓库根下的 ``releases/`` 子目录（开发者一般没有）。

    都不存在时返回源码形态的路径（首次安装的创建目标）。
    """
    app_root = _app_root()
    managed_candidate = app_root.parent
    source_candidate = app_root / "releases"
    if managed_candidate.name == "releases" and managed_candidate.is_dir():
        return managed_candidate
    return source_candidate


def current_link() -> Path:
    """``current`` 软链路径。"""
    return releases_root() / "current"


def managed_root() -> Path | None:
    """托管模式下**正在运行的版本目录**；开发模式返回 ``None``。

    判据是 ``releases/current`` 软链存在且指向一个真目录。
    """
    link = current_link()
    if not link.is_symlink():
        return None
    target = link.resolve()
    return target if target.is_dir() else None


def deployment_mode() -> str:
    """当前部署形态：``managed``（托管，可一键更新）/ ``source``（开发，只检测）。"""
    return "managed" if managed_root() is not None else "source"


def installed_versions() -> list[str]:
    """``releases/`` 下已装好的版本号（新→旧）。"""
    root = releases_root()
    if not root.is_dir():
        return []
    versions = [
        item.name
        for item in root.iterdir()
        if item.is_dir() and not item.is_symlink() and normalize_version(item.name)
    ]
    return sort_versions(versions, descending=True)


def current_version() -> str:
    """当前运行版本号（带 ``V`` 前缀）。

    取自**运行中的代码**（``core/version.py``），而不是 ``current`` 软链 ——
    后者在切指针与 execv 之间存在时间差，且开发模式下压根没有指针。
    """
    return version_label()


# ---------------------------------------------------------------------------
# 解压与安装
# ---------------------------------------------------------------------------


def _safe_extract(archive: bytes, dest: Path) -> None:
    """把产物包安全解压到 ``dest``（dest 必须是空目录）。

    安全约束：

    * 拒绝绝对路径、父级穿越（``..``）、以及拼接逃逸（resolve 后仍在 dest 之下）；
    * **跳过符号链接与设备文件** —— 产物包里不该有它们，一个指向 ``/etc/passwd``
      的软链能变成任意文件读取；
    * 限制文件数与解压后总字节数。

    这些不是「加固」，是**必要的**：产物包来自网络，写坏自己的磁盘比更新失败严重得多。
    """
    try:
        tf = tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz")
    except tarfile.TarError:
        raise SelfUpdateError("下载到的不是有效的 tar.gz 更新包") from None
    with tf:
        members = tf.getmembers()
        files = [member for member in members if member.isfile()]
        if not files:
            raise SelfUpdateError("更新包里没有文件")
        if len(files) > MAX_ARCHIVE_FILES:
            raise SelfUpdateError("更新包内文件过多，已拒绝安装")
        if sum(member.size for member in files) > MAX_ARCHIVE_BYTES:
            raise SelfUpdateError("更新包解压后体积过大，已拒绝安装")
        root = dest.resolve()
        for member in members:
            parts = [part for part in Path(member.name).parts if part not in ("", ".")]
            if not parts or ".." in parts or Path(member.name).is_absolute():
                raise SelfUpdateError(f"更新包内路径不安全：{member.name}")
            target = root.joinpath(*parts)
            # resolve 后必须仍在 dest 之下（双保险，防拼接逃逸）
            if str(target) != str(root) and not str(target).startswith(f"{root}{os.sep}"):
                raise SelfUpdateError(f"更新包内路径不安全：{member.name}")
            if member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with tf.extractfile(member) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)
            elif member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            # 符号链接 / 设备文件一律跳过：产物包里不该有它们


def _verify_payload(dest: Path) -> None:
    """确认解压结果真的是一个应用版本（标志文件齐全）。"""
    for marker in PAYLOAD_MARKERS:
        if not (dest / marker).is_file():
            raise SelfUpdateError(f"更新包内容不完整：缺少 {marker}")


def _prune_versions(*, keep: int, pinned: set[str]) -> None:
    """把 ``releases/`` 收敛到 ``keep`` 个版本以内（当前运行与正在装的永远保留）。"""
    root = releases_root()
    versions = installed_versions()
    excess = [version for version in versions if version not in pinned][
        max(0, keep - len(pinned)) :
    ]
    for version in excess:
        shutil.rmtree(root / version, ignore_errors=True)
        log.info("自更新：清理旧版本 %s", version)


def _switch_current(target_dir: Path) -> None:
    """把 ``current`` 指到 ``target_dir``（临时软链 + 原子改名，不存在中间态）。"""
    link = current_link()
    link.parent.mkdir(parents=True, exist_ok=True)
    tmp_link = link.with_name(".current.tmp")
    if tmp_link.exists() or tmp_link.is_symlink():
        tmp_link.unlink()
    tmp_link.symlink_to(target_dir, target_is_directory=True)
    tmp_link.replace(link)  # rename 覆盖旧链，原子生效


def _write_restart_marker(action: str, version: str) -> None:
    """重启前写一条记录：进程回来后界面能解释「刚才发生了什么」。"""
    payload = {
        "action": action,
        "version": version,
        "from_version": current_version(),
        "at": time.time(),
    }
    path = _data_dir() / _RESTART_MARKER
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def read_restart_marker() -> dict[str, Any] | None:
    """读取并清除重启记录；没有记录返回 ``None``。"""
    path = _data_dir() / _RESTART_MARKER
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        data = None
    path.unlink(missing_ok=True)
    return data if isinstance(data, dict) else None


def _data_dir() -> Path:
    """数据目录（重启记录、备份都落这儿）。

    跟着 SQLite 的位置走 —— 那是本项目**唯一被配置覆盖过的路径**，
    数据卷挂哪儿，重启记录就该在哪儿（否则容器重建后记录丢了）。
    """
    from ..db.engine import db, sqlite_file_of

    try:
        url = db.url
        if url.startswith("sqlite"):
            db_path = sqlite_file_of(url)
            if db_path:
                return db_path.parent
    except Exception:  # noqa: BLE001 - 数据库不可用时退回数据目录
        pass
    # 与配置的相对路径同源基准：托管模式下 PROJECT_DIR 是 releases/<版本>，
    # 直接用它会写进版本目录而不是数据卷。
    return (relative_base() / "../data").resolve()


# ---------------------------------------------------------------------------
# 安装 / 回滚
# ---------------------------------------------------------------------------


def _install_release(release: Release, *, keep: int = KEEP_VERSIONS) -> dict[str, Any]:
    """安装一个 Release：下载 → 校验 → 解压 → 原子改名 → 切指针。

    返回的 dict 是重启前写下的「重启动作记录」，重启后由
    :func:`read_restart_marker` 读给界面（用户看到的最后一条信息不会凭空消失）。
    """
    root = releases_root()
    root.mkdir(parents=True, exist_ok=True)
    target_dir = root / release.version
    if target_dir.exists() and version_eq(release.version, current_version()):
        raise SelfUpdateError(f"{release.version} 就是当前正在运行的版本")

    log.info("自更新：开始安装 %s（%s 字节）", release.version, release.asset_size)
    sha = _resolve_sha256(release)
    archive = _download_asset(release.asset_url, sha)

    # 先落到临时目录、验证通过后原子改名成正式目录：中途失败不留半成品
    tmp_dir = Path(tempfile.mkdtemp(prefix=".update-", dir=root))
    try:
        _safe_extract(archive, tmp_dir)
        _verify_payload(tmp_dir)
        if target_dir.exists():
            shutil.rmtree(target_dir)
        tmp_dir.rename(target_dir)
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    _prune_versions(keep=keep, pinned={current_version(), release.version})

    _write_restart_marker("update", release.version)
    _switch_current(target_dir)
    return {"action": "update", "version": release.version, "restarting": True}


def install_release(release: Release, *, keep: int = KEEP_VERSIONS) -> dict[str, Any]:
    """安装一个 Release（带并发保护）。"""
    global _busy
    with _lock:
        if _busy:
            raise SelfUpdateError(f"已有更新动作在进行（{_busy}），请等它结束")
        _busy = f"安装 {release.version}"
        try:
            return _install_release(release, keep=keep)
        finally:
            _busy = None


def rollback_target() -> str | None:
    """可回滚的目标版本号（``releases/`` 里除当前版本外的最高版本）；没有则 ``None``。"""
    current = current_version()
    candidates = [version for version in installed_versions() if not version_eq(version, current)]
    return candidates[0] if candidates else None


def _rollback_local(version: str) -> dict[str, Any]:
    """本地回滚：切软链（瞬时、原子、离线可用）。"""
    target_dir = releases_root() / version
    if not target_dir.is_dir():
        raise SelfUpdateError(f"本地没有版本 {version} 的目录")
    _write_restart_marker("rollback", version)
    _switch_current(target_dir)
    return {"action": "rollback", "version": version, "restarting": True, "source": "local"}


def rollback_target_any() -> str | None:
    """可回滚的目标版本：先看本地 ``releases/``，本地没有再去 GitHub 找上一发布版本。

    「本地优先」：本地有旧版本目录时**不联网** —— 回滚是故障时的救命操作，
    那时网络往往正是出问题的东西。只有本地一个候选都没有，才去问 GitHub
    「比当前版本旧的那个已发布版本是哪个」，然后走网络下载。
    """
    local = rollback_target()
    if local is not None:
        return local
    try:
        return previous_release_version(current_version())
    except SelfUpdateError:
        return None


def rollback(version: str | None = None) -> dict[str, Any]:
    """回滚到指定版本；未指定时回滚到上一个版本。

    **本地优先，缺失则网络**：

    * 目标版本在本地有目录 → 切软链。不联网，瞬时完成。
    * 本地没有 → 从 GitHub 下载那个 tag 的产物，走**与安装完全相同**的管线。

    未指定 ``version`` 时目标由 :func:`rollback_target_any` 决定
    （本地旧版本 → 否则 GitHub 上的上一发布版本）。
    两条路都切到同一个目标，区别只在「代码从哪来」。
    """
    global _busy
    with _lock:
        if _busy:
            raise SelfUpdateError(f"已有更新动作在进行（{_busy}），请等它结束")

        target = version or rollback_target()
        if not target:
            # 本地没有旧版本目录 ⇒ 问 GitHub 要上一发布版本。
            # 这里的网络错误要**如实报出**，不能吞成「没有可回滚的版本」
            # （那会把网络故障伪装成「确实没得回滚」）。
            try:
                target = previous_release_version(current_version())
            except SelfUpdateError as exc:
                raise SelfUpdateError(f"无法确定可回滚的版本：{exc}") from None
        if not target:
            raise SelfUpdateError("没有可回滚的版本")

        normalized = normalize_version(target)
        if normalized is None:
            raise SelfUpdateError(f"不是合法的版本号：{target}")

        local_dir = releases_root() / normalized
        if local_dir.is_dir():
            _busy = f"回滚 {normalized}"
            try:
                return _rollback_local(normalized)
            finally:
                _busy = None

        # 本地没有 ⇒ 走网络：下载那个 tag 的产物，装进 releases/ 再切指针。
        _busy = f"回滚 {normalized}（需要下载）"
        try:
            release = _fetch_release_by_version(normalized)
            result = _install_release(release)
            result["action"] = "rollback"
            result["source"] = "network"
            return result
        except SelfUpdateError as exc:
            raise SelfUpdateError(f"回滚到 {normalized} 失败：{exc}") from None
        finally:
            _busy = None


# ---------------------------------------------------------------------------
# 重启
# ---------------------------------------------------------------------------


def restart_command() -> list[str]:
    """``os.execv`` 要用的完整 argv。

    本项目的正常启动方式是 ``python run.py``（``backend/run.py`` 内起 uvicorn），
    但也可能被 ``python -m uvicorn`` 直接拉起 —— 后者的 ``sys.argv[0]`` 是
    uvicorn 的 ``__main__.py`` **脚本路径**，拿它当 execv 目标会 Exec format error。

    统一重建为 ``<解释器> <run.py> <原参数>``：解释器由 ``sys.executable`` 给出
    （永远正确），入口固定为项目的 ``run.py``，其余参数照抄 ``sys.argv[1:]``
    （host/port 怎么起的就怎么重启）。``--reload`` 剥掉：它是开发模式的进程树，
    exec 语义对它不成立。

    重启后必须还是**同一个进程位**（同 PID、同 stdin/stdout、同环境变量），
    Docker 的 restart 策略与外部进程管理器才能继续托管它。
    """
    args = [part for part in sys.argv[1:] if part != "--reload"]
    run_py = BACKEND_DIR / "run.py"
    if run_py.is_file():
        return [sys.executable, str(run_py), *args]
    return [sys.executable, "-m", "uvicorn", *args]


def schedule_restart(delay_seconds: float = 0.8) -> None:
    """延时后 ``os.execv`` 原地重启进程。

    必须延时：本函数从请求处理里调，立刻 exec 会掐断还没发出去的 HTTP 响应。
    0.8s 足够响应落地，又不会让用户等。
    """
    argv = restart_command()

    def _exec() -> None:
        log.info("自更新：%.1f 秒后原地重启 → %s", delay_seconds, argv[:3])
        time.sleep(delay_seconds)
        try:
            # cwd 切到新版本的 backend：托管模式下载入的是新代码，
            # 不切 cwd 的话重启后 python run.py 会从旧目录导入代码。
            new_backend = current_link().resolve() / "backend"
            if new_backend.is_dir():
                os.chdir(new_backend)
            os.execv(argv[0], argv)
        except OSError:
            # exec 失败不能让进程死掉（服务还活着，只是没换成新版本）
            log.exception("自更新：原地重启失败（execv 抛错），服务继续运行旧版本")

    threading.Thread(target=_exec, daemon=True).start()


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------


def status(current_release: Release | None = None) -> dict[str, Any]:
    """更新面板的完整状态（检测由调用方先做，结果传进来避免重复请求 GitHub）。"""
    managed = managed_root() is not None
    installed = installed_versions()
    current = current_version()
    try:
        pending = read_restart_marker()
    except OSError:
        pending = None
    return {
        "mode": "managed" if managed else "source",
        "currentVersion": current,
        "currentLabel": current,
        "latest": current_release.to_dict() if current_release else None,
        "updateAvailable": bool(
            current_release and version_gt(current_release.version, current)
        ),
        "canInstall": managed and bool(
            current_release and version_gt(current_release.version, current)
        ),
        "installedVersions": installed,
        "rollbackAvailable": managed and len(installed) > 1,
        "rollbackTarget": rollback_target() if managed else None,
        "pendingRestart": pending,
    }


__all__ = [
    "DEFAULT_REPO",
    "KEEP_VERSIONS",
    "SelfUpdateError",
    "check_latest",
    "current_version",
    "deployment_mode",
    "installed_versions",
    "install_release",
    "managed_root",
    "read_restart_marker",
    "releases_root",
    "rollback",
    "rollback_target",
    "rollback_target_any",
    "schedule_restart",
    "status",
    "previous_release_version",
    # 版本比较从 domain 层**转出**：调用方（router）需要它们，
    # 但真正的实现只有 domain/release_version.py 一处（判据唯一出口）。
    "version_eq",
    "version_gt",
]
