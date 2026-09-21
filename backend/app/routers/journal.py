"""会计分录的只读接口：试算平衡表与凭证明细。

与 ``routers/settings_stats.py`` 的分工：那边是**业务口径**（收支统计、汇兑损益），
这里是**账务口径**（借贷是否配平、科目余额）。两者数据同源（都读分录），
但回答的问题不同 —— 这里回答的是「账有没有记错」。
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_repos, parse_date
from ..domain.cycles import resolve_period
from ..repositories.repos import Repositories
from ..services import journal as journal_service
from ..services.serializers import decimal_payload

router = APIRouter(prefix="/api/journal", tags=["journal"])


@router.get("/trial-balance", summary="试算平衡表（科目借贷合计与余额）")
def trial_balance(
    as_of: str | None = Query(None, alias="asOf", description="截至日期 YYYY-MM-DD，默认全部"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """试算平衡：全账借方合计必须等于贷方合计。

    期初余额也入了账（``source_type=initial`` 的凭证），因此这张表才真正成立；
    ``balanced`` 为 ``False`` 就说明有凭证没配平，可直接当账务健康检查。
    """
    return decimal_payload(
        journal_service.trial_balance(repos, as_of=parse_date(as_of))
    )


@router.get("/entries", summary="凭证明细（每张凭证的分录行）")
def entries(
    period: str = Query("all", description="month / 3m / year / custom / all"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    q: str = Query("", description="摘要关键词搜索（模糊匹配）"),
    # ⚠️ 这三个必须写 alias。前端的 JR_FILTER 是 camelCase（见 `core/store.js`），
    # FastAPI 对**未声明的**查询参数是**静默丢弃**——不报错、不 422，
    # 只在结果里表现为「筛选点了没反应」。裸下划线名会让来源 / 科目 / 每页条数
    # 三处筛选全部失效，而页面顶部的计数照旧显示「47 张 · 全部配平」，
    # 看不出一丝异常。本文件其余参数与本项目其他 router 一律带 alias（camelCase）。
    source_type: str = Query(
        "", alias="sourceType", description="来源类型筛选: transaction/initial/closing"
    ),
    account_id: str = Query(
        "", alias="accountId", description="科目筛选（凭证含该科目即命中）"
    ),
    page: int = Query(0, ge=0, description="页码，从0开始"),
    page_size: int = Query(20, ge=1, le=100, alias="pageSize", description="每页条数"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    start, end = resolve_period(period, parse_date(date_from), parse_date(date_to))
    payload = journal_service.entries(
        repos,
        date_from=start,
        date_to=end,
        q=q or None,
        source_type=source_type or None,
        account_id=account_id or None,
        page=page,
        page_size=page_size,
    )
    payload["range"] = {
        "period": period,
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
    }
    return decimal_payload(payload)
