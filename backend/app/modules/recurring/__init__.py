"""定期交易模块（``modules/recurring``）—— 定期收支计划的专属写操作。

与 ``modules/installment`` / ``modules/depreciation`` / ``modules/personal`` 平级。
可关停（清单在 ``core/config.py::MODULES``）。

依赖方向：
    ``modules/recurring/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/recurring/`` → ✗ ``modules/installment/`` / ✗ ``modules/depreciation/``
    ``modules/recurring/`` → ✗ ``modules/personal/`` / ✗ ``modules/ai_panel/``

与分期/折旧的**共用**部分（排期算法、计划 CRUD）住在核心层 ``services/plans.py``
和 ``domain/plans.py``。本包只留「执行一期 / 启停 / 跳过本期」这三个**只有定期交易
才有**的动作，以及后台调度器（APScheduler）。

本包**不自带 routers** —— 接口写在核心 ``app/routers/recurring.py``，
由 ``main.py`` 统一挂载（与其它模块同一条约定）。
"""