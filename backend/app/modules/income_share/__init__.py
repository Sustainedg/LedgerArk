"""收入分摊模块（``income_share``）。

依赖方向
--------
``modules/income_share/*`` → ``app.{core, db, domain, repositories, schemas, services}``。
**不 import 任何其它 ``modules/*``**（``setup.cfg`` 的 ``modules-no-cross``
契约会拦住，包括间接依赖）。

**本模块不自带** ``routers/``：路由一律写在核心 ``app/routers/income_share.py``，
由 ``app/main.py`` 统一挂载。这是全项目的硬约定（``routers/investment.py`` 的
docstring 里记着「曾经真的长过一个空 ``routers/``」）。

它与投资模块的关键差别
---------------------
投资模块是**纯只读视图**，不写一条流水；本模块要写。写就意味着必须守住
两条纪律：

1. **凭证只由** ``transactions`` **派生** —— 本模块写流水，然后调
   ``rebuild_journal``，绝不直接插 ``journal_*``（理由见 ``services/shared.py``）；
2. **一切状态从流水反查** —— 「哪几期已执行」不落库（理由见 ``services/shared.py``）。

设计文档：``docs/模块/收入分摊模块.md``；本模块的职责边界与恒等式见
``README.md``。
"""
from __future__ import annotations