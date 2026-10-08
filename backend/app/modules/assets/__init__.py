"""资产管理模块（``modules/assets``）—— 汽车 / 房子 / 数码这类「家当」的登记与归档。

与 ``modules/personal`` / ``modules/investment`` / ``modules/wardrobe`` **平级**。
可关停（清单在 ``core/config.py::MODULES``）。

依赖方向：
    ``modules/assets/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/assets/`` → ✗ 其它任何 ``modules/*``（``modules-no-cross`` 契约）

🚨 **它与账本数据完全脱钩**（与 ``modules/wardrobe`` 同一条纪律）：
不读、不写 ``accounts`` / ``transactions`` / ``journal_*``，也不引用它们的任何一行。
``price_minor`` 只是「购入价」这个资产属性 —— **不生成流水、不进余额 / 净资产 /
试算平衡**，本模块**也不做估值 / 折旧**（只记当初花了多少钱）。关掉这个模块，
账本的余额 / 净资产 / 试算平衡一分钱都不会变。

本包**不自带 routers** —— 接口写在核心 ``app/routers/assets.py``，
由 ``main.py`` 统一挂载（与其它模块同一条约定）。

模块说明：``docs/模块/资产管理模块.md``；层内细节见同目录 ``README.md``。
"""
