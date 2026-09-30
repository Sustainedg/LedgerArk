"""折旧模块（``modules/depreciation``）—— 折旧摊销计划的专属写操作。

与 ``modules/personal`` / ``modules/investment`` **平级**。可关停（清单在
``core/config.py::MODULES``）。

依赖方向：
    ``modules/depreciation/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/depreciation/`` → ✗ ``modules/personal/`` / ✗ ``modules/installment/``

与分期的**共用**部分（计划的创建 / 修改 / 删除 / 排期整形）住在核心层
``services/plans.py`` —— 计划只有一张 ``installments`` 表，``kind`` 列区分
``payment`` / ``depreciation``。本包只留「计提一期 / 切换状态」这两个
**只有折旧才有**的动作。

本包**不自带 routers** —— 接口写在核心 ``app/routers/depreciation.py``，
由 ``main.py`` 统一挂载（与其它模块同一条约定）。
"""
