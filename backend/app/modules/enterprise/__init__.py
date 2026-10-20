# AI生成
"""企业记账模块（``modules/enterprise``）—— 企业账本的科目表与借贷记账凭证。

与 ``modules/personal`` / ``modules/investment`` **平级**，且是**常驻**模块
（不在 ``core/config.py::MODULES`` 的可关停清单里 —— 企业语境恒开）。

依赖方向：
    ``modules/enterprise/`` → ``app.{core,db,domain,repositories,schemas,services}``
    ``modules/enterprise/`` → ✗ 其它任何 ``modules/*``（``modules-no-cross`` 契约）

🚨 **本包根不承载任何常量。** 科目表种子（``CHART_TEMPLATE`` /
``CATEGORY_TREES`` / ``chart_for``）与类型目录（``TRANSACTION_TYPES`` /
``ACCOUNT_TYPES``）一律住在 :mod:`app.modules.enterprise.domain.catalog`。

2026-10-20 之前本文件曾是那份内容的**逐字副本**（同为 131 行、去注释后零差异），
而全仓**没有任何调用方** import 本包根（消费方全部走
``modules.enterprise.domain.catalog`` / ``modules.enterprise.services.*``）——
于是它是一份「改一处另一处不动、且不报任何错」的死副本。那份内容已删除；
要加企业科目、改企业类型目录，**只改 ``domain/catalog.py``**，
不要在本文件重新抄一份（这正是删掉它的原因）。

本包不自带 ``routers`` —— 企业侧接口写在核心 ``app/routers/vouchers.py``
（借贷凭证）与 ``app/routers/financial_statements.py``（财务报表），
由 ``main.py`` 统一挂载（与其它模块同一条约定）。

模块说明：``docs/模块/企业记账模块.md``；层内细节见同目录 ``README.md``。
"""