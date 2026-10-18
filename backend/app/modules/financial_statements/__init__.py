"""财务报表模块（``modules/financial_statements``）—— 资产负债表与利润表。

与 ``modules/investment`` **平级**，判据同出「模块化架构.md」那条：
「这个模块离开个人记账还有没有意义？」—— 企业账同样要出资产负债表与利润表。

依赖方向：
    ``modules/financial_statements/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/financial_statements/`` → ✗ ``modules/*``（禁止横穿，见 setup.cfg modules-no-cross）

本包**不自带 routers** —— 接口写在核心 ``app/routers/financial_statements.py``，
由 ``main.py`` 统一挂载（与投资模块同一条约定）。

核心原则：**只读不写、只调不算**。
余额与估值一律回 ``services/balances.py``（唯一出口）取，本模块不重新实现
任何余额计算、汇率折算或成本结转 —— 抄一份必然和仪表盘 / 试算平衡表对不上。
"""
