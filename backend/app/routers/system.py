# AI生成
"""系统更新接口：检测新版本、安装新版本、回滚。

三个端点：
    GET  /api/system/check-update   检测 GitHub 上有没有新版本（任何登录用户可调）
    POST /api/system/update         安装新版本（仅管理员）
    POST /api/system/rollback       回滚到旧版本（仅管理员）

更新口径
--------
**只有 GitHub Release 才算一个版本。** 旧实现按 ``git log HEAD..origin/main``
判更新 —— 那是把 main 分支上每一个开发中的提交都当成「新版本」推给用户，
而其中大部分从未经过发布。改判据后，main 上的日常提交不再触发更新提示，
只有真正发布出去的版本才会。

本模块只做 HTTP 边界：参数解析 → 调 :mod:`app.services.system_update` → 返回。
机制本体在 :mod:`app.core.selfupdate`（下载 / 校验 / 解压 / 切指针 / 回滚），
编排在 :mod:`app.services.system_update`（确认 / 备份 / 重启 / 错误语义）。

为什么放在独立路由而不是塞进 database.py
--------------------------------------
database.py 讲的是「数据存在哪里」，本模块讲的是「代码本身怎么换新版本」——
两件事的触发条件、权限要求、失败后果都不同（切库只改配置文件、
更新会替换代码并重启进程），混在一起只会让两个端点各自的约束互相污染。

⚠️ 安装与回滚会**重启进程**（``os.execv`` 原地替换，PID 不变）。
   返回响应后约 0.8 秒才真正重启，所以客户端会先收到 JSON 再遇到连接中断 ——
   这是**预期行为**，前端据此提示「服务正在重启」。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_current_user, require_admin
from ..db.models import User
from ..schemas.contracts import RollbackIn, UpdateIn
from ..services import system_update

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/check-update", summary="检测是否有新版本")
def check_update(current_user: User = Depends(get_current_user)) -> dict:
    """查询 GitHub 最新 Release，返回更新面板要的完整状态。

    不需要管理员权限：任何登录用户都能看「有没有新版本」，
    但**执行**更新需要管理员（见 :func:`perform_update`）。
    """
    return system_update.check_status()


@router.post("/update", summary="执行一键更新（仅管理员）")
def perform_update(
    payload: UpdateIn,
    current_user: User = Depends(require_admin),
) -> dict:
    """安装 GitHub 最新 Release（需 ``confirm=true``；完成后原地重启，PID 不变）。"""
    return system_update.install(payload.confirm, current_user.username)


@router.post("/rollback", summary="回滚到旧版本（仅管理员）")
def perform_rollback(
    payload: RollbackIn,
    current_user: User = Depends(require_admin),
) -> dict:
    """回滚到旧版本（**本地优先，缺失则网络**；需 ``confirm=true``）。"""
    return system_update.rollback(payload.confirm, payload.version, current_user.username)
