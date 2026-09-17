"""功能模块管理接口（设置页的「模块管理」标签）。

两件事：看有哪些可关停模块、各自开着还是关着；以及**热切换**某一个。

⚠️ 与「存储与数据」标签里的数据库切换不同：那边只能「写配置 + 重启生效」，
   这里切完**本进程立刻生效** —— 路由会真的从运行期路由表里摘掉 / 装回
   （``core/modules_runtime.py``）。写回 ``config.yaml`` 只是让重启后仍然
   记得这个选择。
⚠️ 关停**不删数据、不清配置**：持仓科目、流水、已选的投资分组原样保留。
"""
from __future__ import annotations

from fastapi import APIRouter

from ..core.config import settings
from ..core.modules_runtime import module_runtime
from ..schemas import ModuleSwitchIn
from ..services import modules as modules_service

router = APIRouter(prefix="/api/modules", tags=["modules"])


@router.get("", summary="可关停模块清单（运行态 / 配置态 / 是否被环境变量接管）")
def list_modules() -> dict:
    return modules_service.snapshot(settings, module_runtime)


@router.put("", summary="启用 / 停用一个模块（写配置文件并**立即生效**）")
def switch_module(payload: ModuleSwitchIn) -> dict:
    return modules_service.set_enabled(
        settings, module_runtime, payload.name, payload.enabled,
    )
