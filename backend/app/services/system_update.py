# AI生成
"""系统更新的服务编排：检测状态、安装、回滚。

为什么单独一个文件
------------------
``core/selfupdate*.py`` 是**机制**（怎么查 Release、怎么校验、怎么解压、怎么切指针）；
本模块是**编排**（什么情况下允许更新、先备份什么、失败怎么报错、重启怎么排）。
按 ``docs/规范/coding-standards.md`` §1.1，这些校验与判断不该写在 router 里 ——
router 只做「参数解析 → 调这里 → 返回」。

对照先例：``services/database.py``（数据库设定的编排）—— 同一个位置、同样的分工。
"""
from __future__ import annotations

import datetime as dt
import logging
import shutil

from ..core import selfupdate
from ..core.config import relative_base
from ..core.selfupdate import SelfUpdateError
from ..db.engine import db, sqlite_file_of
from ..repositories.base import RepositoryError

log = logging.getLogger("ledger.system")


def check_status() -> dict:
    """检测更新并返回更新面板要的完整状态。

    开发模式（没有 ``releases/current`` 指针）下**直接返回状态、不查 GitHub**：
    那种形态下什么都装不了（界面只提示「请用 git 更新」），
    去查一个不可执行的结果既没用，还会让本地开发与自动化测试依赖外网。

    GitHub 不可达 / 没有 Release / 发布未完成 ⇒ ``RepositoryError``（400 语义），
    而不是返回「没有更新」把故障伪装成好消息。
    """
    if selfupdate.managed_root() is None:
        return selfupdate.status()
    try:
        release = selfupdate.check_latest()
    except SelfUpdateError as exc:
        raise RepositoryError(str(exc)) from None
    result = selfupdate.status(release)
    # 本地没有旧版本目录时，回滚目标是 GitHub 上的上一发布版本（网络回滚）。
    # 只在本地没有候选时才多问一次 GitHub —— 本地有货时绝不联网。
    if not result.get("rollbackAvailable"):
        target = selfupdate.rollback_target_any()
        if target:
            result["rollbackAvailable"] = True
            result["rollbackTarget"] = target
    return result


def install(confirm: bool, username: str) -> dict:
    """安装 GitHub 最新 Release：确认 → 备份数据库 → 下载/校验/解压/切指针 → 排重启。

    失败处理：任何一步失败都**不切指针** —— 旧版本目录原封不动，
    服务继续跑在旧代码上。回滚因此始终可用。
    """
    if not confirm:
        raise RepositoryError("更新需要显式确认，请在请求体里带上 confirm=true")

    if selfupdate.managed_root() is None:
        raise RepositoryError(
            "当前是开发模式（没有 releases/current 结构），请用 git 更新；"
            "托管模式（Docker / 安装包）才支持一键更新"
        )

    try:
        release = selfupdate.check_latest()
    except SelfUpdateError as exc:
        raise RepositoryError(str(exc)) from None
    if release is None:
        raise RepositoryError("最新 Release 不是版本发布（缺 tag 或产物包），无法安装")

    current = selfupdate.current_version()
    if selfupdate.version_eq(release.version, current):
        raise RepositoryError(f"{release.version} 就是当前版本，无需更新")
    if not selfupdate.version_gt(release.version, current):
        raise RepositoryError(f"最新版本 {release.version} 不高于当前 {current}，如需换装请用回滚")

    _backup_database()

    try:
        result = selfupdate.install_release(release)
    except SelfUpdateError as exc:
        raise RepositoryError(str(exc)) from None

    log.info("系统更新 | 用户 %s 触发更新 %s → %s，进程即将原地重启",
             username, current, release.version)
    _schedule_restart()
    result["message"] = "更新完成，服务正在重启，请稍后刷新页面"
    return result


def rollback(confirm: bool, version: str | None, username: str) -> dict:
    """回滚到旧版本（**本地优先，缺失则网络**）。

    * 目标版本在本地有目录 → 切软链。不联网，瞬时完成。
    * 本地没有 → 从 GitHub 下载那个 tag 的产物，走**与安装完全相同**的管线。
    """
    if not confirm:
        raise RepositoryError("回滚需要显式确认，请在请求体里带上 confirm=true")

    if selfupdate.managed_root() is None:
        raise RepositoryError("当前是开发模式（没有 releases/current 结构），没有可回滚的版本")

    try:
        result = selfupdate.rollback(version)
    except SelfUpdateError as exc:
        raise RepositoryError(str(exc)) from None

    log.info("系统回滚 | 用户 %s 回滚到 %s（来源 %s），进程即将原地重启",
             username, result.get("version"), result.get("source"))
    _schedule_restart()
    result["message"] = "回滚完成，服务正在重启，请稍后刷新页面"
    return result


def _schedule_restart() -> None:
    """响应发出后再重启（execv 会掐断还在飞的响应）。"""
    selfupdate.schedule_restart(delay_seconds=0.8)


def _backup_database() -> None:
    """备份 SQLite 数据库（仅 SQLite）。

    备份失败**不阻止更新** —— 备份是保护措施，不是前置条件。
    PostgreSQL 用户需自行备份（提示已在界面上给出）。
    """
    try:
        db_url = db.url
        if not db_url.startswith("sqlite"):
            log.warning("系统更新 | 当前驱动 %s，请自行备份数据库", db.backend.name)
            return
        db_path = sqlite_file_of(db_url)
        if not db_path or not db_path.exists():
            log.warning("系统更新 | SQLite 文件不存在，跳过备份")
            return
        # 相对路径基准与配置同源（`relative_base()`）：托管模式下 PROJECT_DIR 是
        # releases/<版本>，直接用它会把备份写进版本目录而不是数据卷。
        backup_dir = (relative_base() / "../data/backups").resolve()
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_name = f"ledger-before-update-{ts}.db"
        shutil.copy2(str(db_path), str(backup_dir / backup_name))
        log.info("系统更新 | 已备份数据库到 data/backups/%s", backup_name)
    except Exception as exc:  # noqa: BLE001 - 备份失败不阻止更新
        log.warning("系统更新 | 备份失败（不阻止更新）：%s", exc)
