"""投资模块接口（只读）。

与 ``routers.positions`` 的分工：

* ``/api/positions`` —— **持仓读模型**：一只票的数量 / 成本 / 市值 / 盈亏，
  **全账本**口径，与「投资」这个概念无关（它属于核心层，模块关停后照常可用）；
* ``/api/investment`` —— **投资视角**：在「设置里选中的那批账户」这个**范围**之内，
  把持仓、现金、分析、收益率、已实现与未实现损益**一次给全**。

路由**不放在** ``modules/investment/`` 里：功能模块不自带 ``routers/`` 子包，
接口统一写在核心 ``app/routers/``、由 ``main.py`` 挂载 —— 与 ``modules/personal``
同一条约定（那条约定还有专门一段 README 说明，因为曾经真的长过一个空 ``routers/``）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_repos
from ..modules.investment.services.state import (
    TABLE_GRAINS,
    TABLE_MAX_PAGE_SIZE,
    TABLE_PAGE_SIZE,
    build_investment,
    build_returns_table,
)
from ..repositories.repos import Repositories

router = APIRouter(prefix="/api/investment", tags=["investment"])


@router.get("", summary="投资模块聚合（持仓 / 现金 / 分析 / 收益率 / 损益）")
def read_investment(repos: Repositories = Depends(get_repos)) -> dict:
    """一次给全投资模块的 6 块，避免「六个接口 = 六次全量回放 = 六份不同版本的数据」。

    **未配置分组时返回 ``configured: false`` 与空数据**（不是 404、也不是 500）：
    前端据此渲染引导卡片（「去设置里选分组」），而不是一个让人以为坏了的空页面。

    ``scope.excludedHoldings`` 列出「有账、但不在范围内」的标的及原因码 ——
    用户问「我的股票怎么不见了」时，答案在这里，而不是靠猜。
    """
    return build_investment(repos)


@router.get("/returns/series", summary="收益率明细表（逐日 / 逐月 / 逐年，分页）")
def read_investment_returns_series(
    grain: str = Query(
        TABLE_GRAINS[0],
        pattern="^(" + "|".join(TABLE_GRAINS) + ")$",
        description="统计粒度：day 逐日 / month 逐月 / year 逐年",
    ),
    page: int = Query(0, ge=0, description="从 0 开始的页码"),
    size: int = Query(
        TABLE_PAGE_SIZE, ge=1, le=TABLE_MAX_PAGE_SIZE, description="每页条数"
    ),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """收益率明细表 —— **按页取数的子路径**。

    它与上面那个聚合接口的分工，正是 ``services/state.py`` 里那条
    「反悔条件」被触发的结果：明细表逐日展开时有上千行，而**每一行都要
    独立回放一次组合估值**，全量算完再切片等于让分页只省前端渲染、
    不省数据库。所以这张表单独走一个按页取数的口子，
    每页只回放 ``size + 1`` 个日期。

    与聚合接口共用同一套口径（``_scope_returns_inputs`` /
    ``_portfolio_value_at``），所以明细表最后一行的「期末资产 / 累计收益」
    与页面顶部的 KPI 卡片对得上 —— 这是这张表能不能被信任的前提。

    ``grain`` / ``page`` 越界都被**夹取**而不是报错：从「逐日第 30 页」
    切到「逐年」只剩 2 页时，用户要的是回落，不是一个 400 白屏。
    ``size`` 封了上限（``TABLE_MAX_PAGE_SIZE``），否则这个接口就成了
    「一次要回全部明细」的后门 —— 那正是分页要防的事。
    """
    return build_returns_table(repos, grain=grain, page=page, size=size)
