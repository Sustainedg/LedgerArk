"""鉴权防护测试：每个路由必须显式注入 ``Depends(get_current_user)``，或在白名单中登记。

背景
----
底层仓储 ``BaseRepository.before_create()`` 会按 ``repos.user_id`` 自动注入
``user_id``。而 ``core.deps.get_repos`` 在令牌缺失 / 解析失败时把 ``user_id``
置空却**照常放行**（不抛 401），于是路由层一旦漏写鉴权：

* 读接口 —— ``scope()`` 只在 ``user_id`` 非空时才加过滤，匿名请求会读到**全库**；
* 写接口 —— ``before_create`` 注入 ``None`` user_id，撞 ``NOT NULL`` 约束 → 500，
  或更糟：在 ``user_id`` 可空的表上静默用错误身份落库。

本测试遍历 ``app.routes``，钉死「无 ``get_current_user`` / ``require_admin`` 鉴权的
路由必须落在白名单里」。新增路由若漏写鉴权 → 不在白名单 → 立刻红，而不是等到
数据写串了才发现。

白名单纪律
----------
* **真公开路由**（``/api/auth/*``、``/api/health``、PWA / 头像静态、FastAPI 文档）
  永远在此。
* **存量未审计路由**（仅依赖 ``get_repos``，尚未补显式鉴权）暂列于此，后续应逐步
  收敛 —— 每补一个模块的鉴权，就把对应前缀从 ``PREFIX_NO_AUTH`` 删掉，让测试替你
  守住「不再退回无鉴权」。
* **新增路由不得加入此白名单**，应在签名注入 ``_user: User = Depends(get_current_user)``。
"""
from __future__ import annotations

from fastapi.routing import APIRoute

from app.core.deps import get_current_user, require_admin
from app.main import app

#: 能证明「调用方已通过身份校验」的依赖函数。``require_admin`` 内部依赖
#: ``get_current_user``，出现任一即视为已鉴权。
GUARDED = {get_current_user, require_admin}

#: 真公开路由的精确路径（不含路径参数）。
EXACT_NO_AUTH = frozenset({
    "/api",                 # API 根聚合
    "/api/health",          # 健康检查（探活）
    "/manifest.webmanifest",  # PWA manifest
    "/sw.js",               # PWA service worker
    "/docs", "/redoc", "/openapi.json",  # FastAPI 内置文档
})

#: 以这些前缀开头的路由允许无显式鉴权。
#:
#: ``/api/auth`` —— 登录 / 注册 / 头像 / me 等在路由内自解析令牌，不走 Depends。
#: 其余是**存量未审计路由**：仅依赖 ``get_repos``，尚未补 ``get_current_user``。
#: 补齐鉴权后应将对应前缀删除，让本测试守住「不再退回」。
PREFIX_NO_AUTH = (
    "/api/auth",
    # —— 真公开静态文件（与 `/avatars/` 同类：无 user_id 概念，靠路径穿越校验兜底）——
    "/attachments-static",
    # —— 存量未审计路由（逐步收敛中）——
    "/api/accounts",
    "/api/transactions",
    "/api/journal",
    "/api/investment",
    "/api/positions",
    "/api/fx-rates",
    "/api/fx-pnl",
    "/api/reconciliations",
    "/api/groups",
    "/api/tags",
    "/api/parties",
    "/api/currencies",
    "/api/instrument-kinds",
    "/api/installments",
    "/api/depreciations",
    "/api/ai_panel",
    "/api/db",
    "/api/settings",
    "/api/modules",
    "/api/closings",
    "/api/state",
    "/api/meta",
    "/api/dashboard",
    "/api/net-worth",
    "/api/stats",
    "/avatars",
)


def _dep_calls(dep) -> list:
    """递归收集一个 Dependant 及其子依赖的全部 ``call``（依赖函数引用）。"""
    out = []
    if dep.call is not None:
        out.append(dep.call)
    for sub in getattr(dep, "dependencies", []) or []:
        out += _dep_calls(sub)
    return out


def _is_guarded(route: APIRoute) -> bool:
    """路由是否显式依赖 ``get_current_user`` / ``require_admin``。

    同时检查端点级（签名里的 ``Depends``）与路由级（``@router.get(dependencies=...)``、
    ``include_router(dependencies=...)``）两处。
    """
    calls = set(_dep_calls(route.dependant))
    for d in getattr(route, "dependencies", []) or []:
        calls |= set(_dep_calls(d))
    return bool(calls & GUARDED)


def _in_whitelist(path: str) -> bool:
    if path in EXACT_NO_AUTH:
        return True
    return any(path == p or path.startswith(p + "/") for p in PREFIX_NO_AUTH)


def test_every_route_is_guarded_or_whitelisted() -> None:
    """每个 APIRoute 必须有 ``get_current_user`` 鉴权，或在白名单中登记理由。"""
    offenders: list[str] = []
    for r in app.routes:
        if not isinstance(r, APIRoute):
            continue
        if _is_guarded(r):
            continue
        if _in_whitelist(r.path):
            continue
        offenders.append(r.path)
    assert not offenders, (
        "以下路由既无 get_current_user 鉴权也不在白名单——"
        "新路由必须在签名注入 _user: User = Depends(get_current_user)：\n  "
        + "\n  ".join(sorted(offenders))
    )


def test_guarded_modules_are_not_in_whitelist() -> None:
    """已补鉴权的模块前缀应从白名单删除，避免白名单膨胀失去防护意义。

    Step 3 已给 ``todo`` / ``attachments`` / ``recurring`` 补鉴权，这三个前缀
    不得出现在 ``PREFIX_NO_AUTH`` 里。
    """
    leaked = [p for p in PREFIX_NO_AUTH if p in {"/api/todo", "/api/attachments", "/api/recurring"}]
    assert not leaked, f"已鉴权模块仍在白名单：{leaked}，应删除以收紧防护"