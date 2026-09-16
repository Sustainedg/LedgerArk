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

from fastapi import APIRouter, Depends

from ..core.deps import get_repos
from ..modules.investment.services.state import build_investment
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
