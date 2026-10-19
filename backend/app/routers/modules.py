# AI生成
"""功能模块管理接口（设置页的「模块管理」标签）。

**per-ledger 模块开关**：每个账本独立控制非系统模块的显隐。
系统级模块（如财务报表）始终启用，不可禁用。

模块开关写在 ``ledger_settings.module_overrides``（每账本一行），不再写全局配置文件。
全局配置（``config.yaml`` 的 ``modules`` 段）仍作为**默认值**（老账本回退用），
但运行期判据以 per-ledger 覆盖为准。

⚠️ 关停**不删数据、不清配置**：持仓科目、流水、已选的投资分组原样保留。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.config import MODULES, settings
from ..core.modules_runtime import module_runtime
from ..repositories.repos import Repositories
from ..core.deps import get_repos
from ..schemas import ModuleSwitchIn
from ..services import modules as modules_service
from ..services.module_states import compute_module_states, set_module_override

router = APIRouter(prefix="/api/modules", tags=["modules"])


@router.get("", summary="可关停模块清单（per-ledger 状态）")
def list_modules(repos: Repositories = Depends(get_repos)) -> dict:
    """返回当前账本的模块开关状态。

    合并全局配置 + 账本覆盖，系统级模块始终 True。
    个人专属模块在非个人账本里**不返回**（整张卡片不可见，而非禁用）；
    企业专属模块在非企业账本里同理。
    """
    states = compute_module_states(repos)
    from ..services.module_states import _ledger_kind, _is_personal, _is_enterprise
    kind = _ledger_kind(repos)
    personal = _is_personal(kind)
    enterprise = _is_enterprise(kind)
    # 组装展示信息（label / summary / impact / system 等）
    options = []
    for meta in MODULES:
        mid = meta["id"]
        running = states.get(mid, True)
        system = bool(meta.get("system"))
        personal_only = bool(meta.get("personal_only"))
        enterprise_only = bool(meta.get("enterprise_only"))
        # 类型不匹配的"锁定为关
        locked_by_kind = (personal_only and not personal) or (enterprise_only and not enterprise)
        # 类型不匹配的模块**不展示**给当前账本：个人专属模块对企业 / 团队账本
        # 完全不可见，企业专属模块对个人账本完全不可见。留着一张禁用卡片等于
        # 「看得到却用不了」，用户要求「企业账本看不到电子衣柜」—— 直接从清单摘掉。
        if locked_by_kind:
            continue
        options.append({
            "id": mid,
            "label": meta["label"],
            "summary": meta["summary"],
            "entry": meta.get("entry", ""),
            "impact": meta["impact"],
            "running": running,
            "configured": running,
            "pending": False,
            "envLock": "",
            "envLocked": False,
            "locked": system or locked_by_kind,
            "system": system,
            "personalOnly": personal_only,
            "enterpriseOnly": enterprise_only,
            "lockHint": (
                "系统级模块，不可禁用。" if system else
                "个人账本专属模块，不适用于企业 / 团队账本。" if personal_only and not personal else
                "企业账本专属模块，不适用于个人账本。" if enterprise_only and not enterprise else ""
            ),
        })
    return {
        "count": len(options),
        "enabledCount": len([o for o in options if o["running"]]),
        "modules": options,
    }


@router.put("", summary="启用 / 停用一个模块（per-ledger）")
def switch_module(
    payload: ModuleSwitchIn,
    repos: Repositories = Depends(get_repos),
) -> dict:
    """切换当前账本某个模块的开关。

    系统级模块拒绝禁用。非系统模块写入**当前账本**的 ``ledger_settings.module_overrides``
    （只影响这一本账 —— 0028 之前误存用户级 ``settings`` 单行，会跨账本串台）。
    ``changed`` 反映**运行态是否真的变了**（重复关停 ⇒ False 且不写盘）。
    """
    before = compute_module_states(repos).get(payload.name, True)
    after = set_module_override(repos, payload.name, payload.enabled)
    return {
        "changed": before != payload.enabled,
        "modules": after,
    }