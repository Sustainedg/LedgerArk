"""投资模块（``modules/investment``）—— 投资组合、范围、收益率。

与 ``modules/personal`` **平级**，判据是 ``模块化架构.md`` 自己那条：
「这个模块离开个人记账还有没有意义？」—— 企业账同样有价证券投资、
同样要算收益率，所以它不该塞进个人模块。

依赖方向：
    ``modules/investment/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/investment/`` → ✗ ``modules/personal/``（禁止横穿）

本包**不自带 routers** —— 接口写在核心 ``app/routers/investment.py``，
由 ``main.py`` 统一挂载（与个人模块同一条约定）。
"""
