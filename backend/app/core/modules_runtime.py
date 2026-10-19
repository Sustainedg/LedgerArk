"""可关停模块的**运行期**开关：热挂载 / 卸载路由。

设置页「模块管理」标签点一下，要同时做到两件事：

    ① 写进 ``config.yaml``（重启后仍然记得这个选择）—— ``core/config.write_module``
    ② 本进程**立刻**生效 —— 就是这个文件

为什么不走「handler 里判断开关、关了就返回 404」这条捷径
--------------------------------------------------------
本项目对「关停」的定义是**路由根本不在表里**：``main.py`` 的装配段、
``backend/app/modules/investment/README.md`` 的四道闸、以及
``tests/check_doc_counts.py`` 的接口计数断言，全都建立在这条定义上。
挂一条永远返回 404 的路由，OpenAPI 里照样会出现它 ——「说关了、其实还在」
是最难查的一类半关停，所以宁可真的改路由表。

于是热切换就是三个动作：``app.include_router`` / 从 ``app.router.routes`` 里摘掉
/ 把 ``app.openapi_schema`` 置空。

位置为什么必须插回原处（而不是简单追加）
----------------------------------------
``main.py`` 末尾有 ``app.mount("/", StaticFiles(...))`` —— 挂在根上的静态托管会
吞掉**所有**后注册的路径。所以「关掉模块再打开」如果只是把路由 append 回末尾，
新路由就跑到那个 mount 后面去了，表现是**开回来之后 404**，而且只在
「关一次再开」这个操作序列下复现。这里用「核心路由之后、按声明顺序依次排」
算出插入位置，天然避开这个坑。
"""
from __future__ import annotations

import threading
from typing import Any

from fastapi import Depends

#: 模块的运行期状态：每个模块的路由此刻在不在 ``app.router.routes`` 里。
class ModuleRuntime:
    """模块路由的热挂载 / 卸载。

    只认 ``name``，不 import 任何 router —— router 对象由组装根（``main.py``）
    通过 :meth:`bind` 交进来。这样 ``core`` 依旧不依赖任何功能模块
    （``setup.cfg`` 的 ``core-no-modules`` 契约）。
    """

    def __init__(self) -> None:
        self._app: Any = None
        self._routers: dict[str, Any] = {}
        self._order: tuple[str, ...] = ()
        self._routes: dict[str, list[Any]] = {}
        self._enabled: dict[str, bool] = {}
        #: 每个模块的 per-ledger 启用守卫（依赖 callable），由组装根在 bind 时注入。
        #: 路由仍按全局配置 app 级挂载；守卫在请求期按当前账本的 override 拦 404。
        self._guards: dict[str, Any] = {}
        #: 核心路由的条数 —— 模块路由一律插在它之后、静态托管之前。
        self._core_len: int = 0
        #: 切换要改的是「整个进程共享的那张路由表」，读请求随时可能在匹配它。
        self._lock = threading.RLock()

    # ---------- 装配 ----------
    def bind(self, app: Any, routers: dict[str, Any], guards: dict[str, Any] | None = None) -> None:
        """登记「模块 id → router」，并记下核心路由的条数。

        **必须在核心路由注册完之后、静态托管之前调用** —— 见模块文档里
        「位置为什么必须插回原处」。

        ``guards``：可选的「模块 id → 依赖 callable」，随 ``include_router`` 一并挂上，
        在请求期按当前账本的 per-ledger override 拦截禁用模块（404）。由组装根
        （``main.py``）提供，避免 core 层反向依赖 services。
        """
        with self._lock:
            self._app = app
            self._routers = dict(routers)
            self._order = tuple(routers)
            self._routes = {name: [] for name in routers}
            self._enabled = {name: False for name in routers}
            self._guards = dict(guards or {})
            self._core_len = len(app.router.routes)

    @property
    def bound(self) -> bool:
        return self._app is not None

    # ---------- 读 ----------
    def is_enabled(self, name: str) -> bool:
        with self._lock:
            return bool(self._enabled.get(name))

    def snapshot(self) -> dict[str, bool]:
        with self._lock:
            return dict(self._enabled)

    # ---------- 写 ----------
    def set_enabled(self, name: str, enabled: bool) -> bool:
        """把模块调成目标状态；返回**是否真的改动了路由表**（幂等）。"""
        return self.enable(name) if enabled else self.disable(name)

    def enable(self, name: str) -> bool:
        with self._lock:
            self._require(name)
            if self._enabled[name]:
                return False
            routes = self._app.router.routes
            before = len(routes)
            deps = [Depends(self._guards[name])] if name in self._guards else []
            self._app.include_router(self._routers[name], dependencies=deps)
            added = list(routes[before:])
            # 先挂到末尾再整体搬到目标位置：include_router 只能追加，
            # 而这里追加的位置（静态托管之后）会让路由永远匹配不到。
            del routes[before:]
            at = self._insert_at(name)
            routes[at:at] = added
            self._routes[name] = added
            self._enabled[name] = True
            self._invalidate_openapi()
            return True

    def disable(self, name: str) -> bool:
        with self._lock:
            self._require(name)
            if not self._enabled[name]:
                return False
            gone = {id(route) for route in self._routes[name]}
            routes = self._app.router.routes
            # 就地过滤：``app.routes`` 与 ``app.router.routes`` 是同一个列表对象，
            # 换成新列表会让持有旧引用的地方看不见这次改动。
            routes[:] = [route for route in routes if id(route) not in gone]
            self._routes[name] = []
            self._enabled[name] = False
            self._invalidate_openapi()
            return True

    # ---------- 内部 ----------
    def _require(self, name: str) -> None:
        if not self.bound:
            raise RuntimeError("模块运行期未初始化：main.py 忘了调 module_runtime.bind()？")
        if name not in self._routers:
            raise KeyError(f"未知模块：{name!r}（已知：{'、'.join(self._order)}）")

    def _insert_at(self, name: str) -> int:
        """该模块路由应插进的索引：核心路由之后，按声明顺序依次排。

        前序模块关着时它的路由数是 0，位置自动前移填补空隙 —— 所以
        「关掉 A 再打开 B」和「A、B 一起打开」得到的是同一张表。
        """
        at = self._core_len
        for other in self._order:
            if other == name:
                break
            at += len(self._routes[other])
        return at

    def _invalidate_openapi(self) -> None:
        """路由表变了，缓存的 OpenAPI 必须作废。

        FastAPI 把 ``app.openapi()`` 的结果缓存在 ``openapi_schema`` 上，
        不清它的话 ``/openapi.json`` 与 ``/docs`` 会一直展示**关停之前**的接口列表。
        """
        self._app.openapi_schema = None


#: 全进程唯一实例。``main.py`` 装配期 :meth:`ModuleRuntime.bind`，
#: ``services/modules.py`` 在设置页点开关时调 :meth:`ModuleRuntime.set_enabled`。
module_runtime = ModuleRuntime()
