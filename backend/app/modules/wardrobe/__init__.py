"""电子衣柜模块（``modules/wardrobe``）—— 衣物（衣服 / 裤子 / 鞋子）+ 季节标签。

与 ``modules/personal`` / ``modules/investment`` / ``modules/todo`` **平级**。
可关停（清单在 ``core/config.py::MODULES``）。

依赖方向：
    ``modules/wardrobe/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/wardrobe/`` → ✗ 其它任何 ``modules/*``（``modules-no-cross`` 契约）

🚨 **它与账本数据完全脱钩**：不读、不写 ``accounts`` / ``transactions`` /
``journal_*``，也不引用它们的任何一行。衣物不是资产、入手价不生成流水 ——
关掉这个模块，账本的余额 / 净资产 / 试算平衡一分钱都不会变。

本包**不自带 routers** —— 接口写在核心 ``app/routers/wardrobe.py``，
由 ``main.py`` 统一挂载（与其它模块同一条约定）。

模块说明：``docs/模块/电子衣柜模块.md``；层内细节见同目录 ``README.md``。
"""
