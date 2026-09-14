"""设置与统计聚合接口。"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_repos, patch_payload
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from ..schemas import SettingsPatch
from ..services import ledger, state

settings_router = APIRouter(prefix="/api/settings", tags=["settings"])
analytics_router = APIRouter(prefix="/api", tags=["analytics"])


# ------------------------------------------------------------------
# 设置
# ------------------------------------------------------------------
@settings_router.get("", summary="读取全局设置")
def read_settings(repos: Repositories = Depends(get_repos)) -> dict:
    from ..services.serializers import settings_out

    return settings_out(repos.settings.get_singleton())


@settings_router.patch("", summary="更新设置（部分字段）")
def update_settings(payload: SettingsPatch,
                    repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_settings(repos, patch_payload(payload))


# ------------------------------------------------------------------
# 聚合
# ------------------------------------------------------------------
@analytics_router.get("/dashboard", summary="总览页聚合")
def dashboard(repos: Repositories = Depends(get_repos)) -> dict:
    return state.build_dashboard(repos)


@analytics_router.get("/stats", summary="统计页聚合")
def stats(
    period: str = Query("month", description="month / 3m / year / custom / all"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return state.build_stats(
        repos,
        period=period,
        date_from=_parse_date(date_from),
        date_to=_parse_date(date_to),
    )


@analytics_router.get("/fx-pnl", summary="已实现汇兑损益（汇总 + 逐笔明细）")
def fx_pnl_list(
    period: str = Query("all", description="month / 3m / year / custom / all"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    from ..services import fx_pnl as fx_pnl_service
    from ..services.serializers import decimal_payload

    start, end = state.resolve_period(period, _parse_date(date_from), _parse_date(date_to))
    return decimal_payload({
        "range": {
            "period": period,
            "from": start.isoformat() if start else None,
            "to": end.isoformat() if end else None,
        },
        "totals": fx_pnl_service.totals(repos, date_from=start, date_to=end),
        "items": fx_pnl_service.detail(repos, date_from=start, date_to=end),
    })


@analytics_router.get("/net-worth", summary="净资产明细")
def net_worth(repos: Repositories = Depends(get_repos)) -> dict:
    from ..domain.balances import compute_balances_minor, compute_net_worth
    from ..domain.money import from_minor

    accounts = repos.accounts.list()
    balances = compute_balances_minor(accounts, repos.transactions.list())
    # 与分录 / 统计用同一个汇率来源（优先当日中间价），否则两张汇率表一分叉
    # 「Δ净资产 = 收入 − 支出 + 汇兑损益」这条恒等式就会被破坏
    rates = state.rate_map(repos)
    # compute_net_worth 内部跳过系统科目：它们是分录对手方，余额已隐含在真实账户里
    totals = compute_net_worth(accounts, balances, rates)

    return {
        "totals": {k: float(v) for k, v in totals.items()},
        "accounts": [
            {
                "accountId": a.id,
                "name": a.name,
                "currency": a.currency,
                "archived": bool(a.archived),
                "balance": float(from_minor(balances.get(a.id, 0))),
            }
            for a in accounts
            # 净资产明细只列真实账户；系统科目看 /api/journal/trial-balance
            if not a.is_system
        ],
    }


def _parse_date(value: str | None) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise RepositoryError(f"日期格式应为 YYYY-MM-DD，收到：{value}") from exc
