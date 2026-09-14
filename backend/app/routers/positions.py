"""持仓接口（只读）。

与 ``routers.accounts`` 的分工：那边是**账户**视角（一个账户一个余额），
这边是**标的**视角（一只票的持仓、成本、市值、盈亏）。模型既然已经是持仓模型，
就需要一个「按标的聚合」的入口 —— 否则用户买卖之后只能去账户页逐个猜。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos
from ..repositories.repos import Repositories
from ..services.positions import positions
from ..services.serializers import decimal_payload

router = APIRouter(prefix="/api/positions", tags=["positions"])


@router.get("", summary="持仓表（数量 / 成本 / 市值 / 未实现与已实现损益）")
def list_positions(repos: Repositories = Depends(get_repos)) -> dict:
    """按标的聚合的持仓表。

    成本口径与市值口径**并列返回**（``cost`` / ``marketValue``），两者之差即
    ``unrealized`` 未实现损益 —— 这正是「试算平衡表按成本、账户页按市值」之间的桥。

    ``unpricedInstruments`` 列出还没配价的标的：它们的市值是按兜底单价 1 算出来的，
    界面应当提示，而不是让用户以为 1000 股真值 1000 元。
    """
    return decimal_payload(positions(repos))
