"""待办与提醒模块（``modules/todo``）—— 任务状态机 + 规则引擎 + 站内信通知。

与 ``modules/investment`` / ``modules/recurring`` / ``modules/personal`` 平级。
可关停（清单在 ``core/config.py::MODULES``）。

依赖方向：
    ``modules/todo/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/todo/`` → ✗ ``modules/personal/`` / ✗ ``modules/recurring/``
    ``modules/todo/`` → ✗ ``modules/installment/`` / ✗ ``modules/ai_panel/``

跨模块数据聚合走核心层 repos（accounts / transactions / installments /
recurring_plans / closings），不 import 其他模块，不违反 ``modules-no-cross`` 契约。

本包**不自带 routers** —— 接口写在核心 ``app/routers/todo.py``，
由 ``main.py`` 统一挂载（与其它模块同一条约定）。

模块说明：``docs/模块/待办提醒模块.md``（目录结构 / 三类规则 / 去重口径 /
调度器 / 关停五道闸 / 已知问题）；层内细节见同目录 ``README.md``。
"""