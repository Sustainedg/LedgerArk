"""分期模块（``modules/installment``）—— 分期付款计划的专属写操作。

与 ``modules/personal`` / ``modules/investment`` **平级**。可关停（清单在
``core/config.py::MODULES``）。

依赖方向：
    ``modules/installment/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/installment/`` → ✗ ``modules/personal/`` / ✗ ``modules/depreciation/``

与折旧的**共用**部分（计划的创建 / 修改 / 删除 / 排期整形）住在核心层
``services/plans.py`` —— 两个模块是对称的，谁 import 谁都会让 ``modules-no-cross``
契约当场红，所以只能下沉。本包只留「记一期 / 提前结清 / 切换状态」这三个
**只有分期才有**的动作。

本包**不自带 routers** —— 接口写在核心 ``app/routers/installment.py``，
由 ``main.py`` 统一挂载（与其它模块同一条约定）。
"""
