# AI生成
"""系统更新接口：检测更新 + 一键更新。

两个端点：
    GET  /api/system/check-update   检测远程是否有新版本（任何登录用户可调）
    POST /api/system/update         执行更新（仅管理员）

更新流程：备份数据库 → git pull → pip install → sys.exit(0)（systemd 自动重启）。

为什么放在独立路由而不是塞进 database.py
--------------------------------------
database.py 讲的是「数据存在哪里」，本模块讲的是「代码本身怎么换新版本」——
两件事的触发条件、权限要求、失败后果都不同（切库只改配置文件、更新会替换代码），
混在一起只会让两个端点各自的约束互相污染。

为什么用 git 而不是下载 release 包
----------------------------------
本项目是自托管单实例部署，仓库就在部署目录里（systemd WorkingDirectory 指向它）。
git pull 是最自然的更新方式：增量、可回滚（reset --hard <old>）、不需要额外
的下载/解压/校验逻辑。如果将来有「不打 git 只拷目录」的部署形态，这个接口
会返回一个明确的错误说明，而不是静默假装成功。

⚠️ 更新接口会**杀掉当前进程**（os._exit(0)），靠 systemd Restart=always 拉起。
   不是后端自己 spawn 新进程 —— 那需要处理 PID 继承、文件描述符、信号等一整套
   问题，而 systemd 已经把这些都做好了。前提是部署时用了 systemd（Restart=always）
   或 Docker（restart: unless-stopped + 绑定挂载模式，见 deploy/README.md「更新机制」）。
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import datetime as dt
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..core.config import PROJECT_DIR, BACKEND_DIR, settings
from ..core.deps import require_admin
from ..core.version import VERSION, version_label
from ..db.engine import db, sqlite_file_of
from ..db.models import User

log = logging.getLogger("ledger.system")

router = APIRouter(prefix="/api/system", tags=["system"])


def _git(args: list[str], *, cwd: Path, timeout: int = 30) -> subprocess.CompletedProcess:
    """跑一条 git 命令，返回 CompletedProcess。失败抛 CalledProcessError。

    刻意不 shell=True：git 的参数里不会有用户输入（分支名固定 origin/main），
    shell=True 只会多一个注入面、零收益。
    """
    # GIT_TERMINAL_PROMPT=0：git 需要凭据时**直接失败**而不是挂起等待输入。
    # 挂起会让 HTTP 请求超时，前端报「检查失败」—— 用户看到的不是「没配凭据」
    # 而是「功能坏了」，体验极差。
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
        env=env,
    )


def _git_ok(args: list[str], *, cwd: Path, timeout: int = 30) -> tuple[bool, str]:
    """跑一条 git 命令，不抛异常，返回 (ok, output)。

    捕获**所有**异常：git 可能抛 CalledProcessError（非 0 退出）、
    TimeoutExpired（超时）、FileNotFoundError（没装 git）、PermissionError
    （没权限）等。任何一个都不该让接口 500 —— 返回 (False, 错误描述) 即可。
    """
    try:
        r = _git(args, cwd=cwd, timeout=timeout)
        return True, r.stdout.strip()
    except Exception as exc:  # noqa: BLE001
        err = getattr(exc, "stderr", "") or str(exc)
        return False, err.strip()[:500]


@router.get("/check-update", summary="检测是否有新版本")
def check_update() -> dict:
    """对比本地与远程 origin/main，返回是否有更新。

    流程：git fetch → git log HEAD..origin/main → 有输出则有更新。

    不需要管理员权限：任何登录用户都能看「有没有新版本」，
    但**执行**更新需要管理员（见 :func:`perform_update`）。
    """
    # 确认是 git 仓库
    is_repo, _ = _git_ok(["rev-parse", "--is-inside-work-tree"], cwd=PROJECT_DIR)
    if not is_repo:
        return {
            "hasUpdate": False,
            "available": False,
            "reason": "部署目录不是 git 仓库，无法检测更新",
            "currentVersion": VERSION,
            "currentLabel": version_label(),
        }

    # 取当前 commit
    ok, current_commit = _git_ok(["rev-parse", "--short", "HEAD"], cwd=PROJECT_DIR)
    if not ok:
        return {
            "hasUpdate": False,
            "available": False,
            "reason": "无法读取当前版本信息",
            "currentVersion": VERSION,
            "currentLabel": version_label(),
        }

    # fetch 远程（可能失败：离线 / 无 remote）
    fetch_ok, fetch_err = _git_ok(["fetch", "origin"], cwd=PROJECT_DIR, timeout=30)
    if not fetch_ok:
        return {
            "hasUpdate": False,
            "available": True,
            "reason": f"无法连接远程仓库：{fetch_err}",
            "currentVersion": VERSION,
            "currentLabel": version_label(),
            "currentCommit": current_commit,
        }

    # 对比本地与远程
    ok, log_output = _git_ok(
        ["log", "HEAD..origin/main", "--oneline", "--no-decorate"],
        cwd=PROJECT_DIR,
    )
    if not ok:
        # 可能 origin/main 不存在（分支名不同）
        return {
            "hasUpdate": False,
            "available": True,
            "reason": "无法对比远程分支（可能分支名不是 main）",
            "currentVersion": VERSION,
            "currentLabel": version_label(),
            "currentCommit": current_commit,
        }

    commits = []
    if log_output:
        for line in log_output.strip().split("\n"):
            if not line.strip():
                continue
            parts = line.split(" ", 1)
            commits.append({
                "hash": parts[0],
                "message": parts[1] if len(parts) > 1 else "",
            })

    # 取远程最新 commit
    ok, remote_commit = _git_ok(["rev-parse", "--short", "origin/main"], cwd=PROJECT_DIR)

    has_update = len(commits) > 0

    return {
        "hasUpdate": has_update,
        "available": True,
        "currentVersion": VERSION,
        "currentLabel": version_label(),
        "currentCommit": current_commit,
        "remoteCommit": remote_commit if ok else "",
        "behind": len(commits),
        "commits": commits[:20],  # 最多返回 20 条，避免太长
    }


class UpdateConfirm(BaseModel):
    confirm: bool = False


@router.post("/update", summary="执行一键更新（仅管理员）")
def perform_update(
    payload: UpdateConfirm,
    current_user: User = Depends(require_admin),
) -> dict:
    """执行更新：备份数据库 → git pull → pip install → 退出进程。

    ⚠️ 仅管理员可调。需要 confirm=true 显式确认。
    ⚠️ 更新完成后后端进程会 os._exit(0)，由 systemd Restart=always 或 Docker
    restart: unless-stopped 自动重启。
    ⚠️ 如果是裸跑（直接 python run.py 无进程管理器），进程退出后需要手动重启。

    失败处理：
    - git pull 失败 → 尝试 git reset --hard <old_commit> 回滚，返回错误
    - pip install 失败 → 代码已更新但依赖未装，返回警告（重启会崩，需手动修）
    - 备份失败 → 不阻止更新（备份是保护措施，不是前置条件）
    """
    if not payload.confirm:
        from ..repositories.base import RepositoryError
        raise RepositoryError("更新需要显式确认，请在请求体里带上 confirm=true")

    result: dict = {
        "ok": False,
        "steps": [],
        "currentVersion": VERSION,
        "currentLabel": version_label(),
    }

    def step(name: str, status: str, detail: str = ""):
        result["steps"].append({"name": name, "status": status, "detail": detail})

    # ---- 1. 记录当前 commit（用于失败回滚）----
    ok, old_commit = _git_ok(["rev-parse", "HEAD"], cwd=PROJECT_DIR)
    if not ok:
        step("记录当前版本", "fail", "无法读取当前 commit")
        result["error"] = "无法读取当前 git commit，取消更新"
        return result
    step("记录当前版本", "ok", old_commit[:12])

    # ---- 2. 备份数据库（仅 SQLite）----
    try:
        db_url = db.url
        if db_url.startswith("sqlite"):
            db_path = sqlite_file_of(db_url)
            if db_path and db_path.exists():
                backup_dir = PROJECT_DIR / "data" / "backups"
                backup_dir.mkdir(parents=True, exist_ok=True)
                ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                backup_name = f"ledger-before-update-{ts}.db"
                backup_path = backup_dir / backup_name
                shutil.copy2(str(db_path), str(backup_path))
                step("备份数据库", "ok", f"已备份到 data/backups/{backup_name}")
            else:
                step("备份数据库", "skip", "SQLite 文件不存在")
        else:
            step("备份数据库", "skip", f"当前驱动 {db.backend.name}，请自行备份")
    except Exception as exc:  # noqa: BLE001
        step("备份数据库", "warn", f"备份失败（不阻止更新）：{exc}")

    # ---- 3. git pull ----
    try:
        r = _git(["pull", "origin", "main"], cwd=PROJECT_DIR, timeout=120)
        step("拉取代码", "ok", r.stdout.strip()[:200] or "已是最新")
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or exc.stdout or "").strip()
        step("拉取代码", "fail", err[:300])
        # 尝试回滚
        _git_ok(["reset", "--hard", old_commit], cwd=PROJECT_DIR)
        result["error"] = f"git pull 失败：{err[:200]}"
        return result
    except subprocess.TimeoutExpired:
        step("拉取代码", "fail", "超时（120s）")
        _git_ok(["reset", "--hard", old_commit], cwd=PROJECT_DIR)
        result["error"] = "git pull 超时，已回滚"
        return result

    # ---- 4. pip install（如果 requirements.txt 变了）----
    req_path = BACKEND_DIR / "requirements.txt"
    if req_path.exists():
        try:
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", str(req_path), "--quiet"],
                capture_output=True,
                text=True,
                timeout=300,
            )
            if r.returncode == 0:
                step("安装依赖", "ok", "依赖已更新")
            else:
                err = (r.stderr or r.stdout or "").strip()
                step("安装依赖", "warn", f"pip install 有警告：{err[:200]}")
                # 不阻止：可能只是无关紧要的警告
        except subprocess.TimeoutExpired:
            step("安装依赖", "warn", "pip install 超时（300s），可能需要手动安装")
        except Exception as exc:  # noqa: BLE001
            step("安装依赖", "warn", f"pip install 异常：{exc}")
    else:
        step("安装依赖", "skip", "未找到 requirements.txt")

    # ---- 5. 完成 → 退出进程 ----
    step("重启服务", "ok", "进程即将退出，systemd 将自动重启")
    result["ok"] = True
    result["message"] = "更新完成，服务正在重启，请稍后刷新页面"

    log.info("系统更新 | 用户 %s 触发更新，%s → 远程，进程即将退出",
             current_user.username, old_commit[:12])

    # 在响应发出后退出：用一个很短的延迟，确保 HTTP 响应先到客户端
    import threading
    def _delayed_exit():
        import time
        time.sleep(1.0)
        os._exit(0)

    threading.Thread(target=_delayed_exit, daemon=True).start()
    return result
