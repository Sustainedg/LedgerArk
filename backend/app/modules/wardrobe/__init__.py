"""电子衣柜模块（``modules/wardrobe``）—— 相册式衣物归档 + 搭配。

与 ``modules/personal`` / ``modules/investment`` / ``modules/todo`` **平级**。
可关停（清单在 ``core/config.py::MODULES``）。

模型（2026-10-10 相册化重构）：
    一张照片 = 一张衣物卡片。槽位五分：``top`` 上装 / ``bottom`` 下装 /
    ``coat`` 外套 /
    ``shoes`` 鞋子 / ``accessory`` 配饰（服装 = 上装 + 下装 两个槽位）。
    槽位下的**类型**（T恤 / 衬衫 / 运动鞋 …）是用户自建目录；
    季节是固定四值多选枚举；搭配 = 上装 + 下装 + 鞋子 + 外套 固定四位置。

依赖方向：
    ``modules/wardrobe/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/wardrobe/`` → ✗ 其它任何 ``modules/*``（``modules-no-cross`` 契约）

🚨 **它与账本数据完全脱钩**：不读、不写 ``accounts`` / ``transactions`` /
``journal_*``，也不引用它们的任何一行。衣物不是资产 ——
关掉这个模块，账本的余额 / 净资产 / 试算平衡一分钱都不会变。

本包**不自带 routers** —— 接口写在核心 ``app/routers/wardrobe.py``，
由 ``main.py`` 统一挂载（与其它模块同一条约定）。

模块说明：``docs/模块/电子衣柜模块.md``；层内细节见同目录 ``README.md``。
"""
