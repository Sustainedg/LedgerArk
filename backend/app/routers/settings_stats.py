"""设置与统计聚合接口。"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_repos, parse_date, patch_payload
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from ..schemas import PeriodClosingIn, SettingsPatch
from ..services import closing as closing_service
from ..services import balances as balances_service
from ..services import ledger, state

settings_router = APIRouter(prefix="/api/settings", tags=["settings"])
analytics_router = APIRouter(prefix="/api", tags=["analytics"])
#: 月末结账（设置页的一个标签）。放本模块是因为它属于「设置」这一族操作，
#: 且与 /api/settings 同属单例配置类写操作，另开文件只会多一处 include_router。
closing_router = APIRouter(prefix="/api/closings", tags=["closings"])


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
        date_from=parse_date(date_from),
        date_to=parse_date(date_to),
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

    start, end = state.resolve_period(period, parse_date(date_from), parse_date(date_to))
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
    from ..domain.catalog import SECURITY_KINDS
    from ..domain.money import from_micro, from_minor, from_qty_minor

    accounts, balances, totals = balances_service.net_worth_detail(repos)
    rates = balances_service.fx_service.mid_rate_map(repos)
    sec_codes = frozenset(c.code for c in repos.currencies.list() if c.kind in SECURITY_KINDS)

    return {
        "totals": {k: float(v) for k, v in totals.items()},
        "accounts": [
            {
                "accountId": a.id,
                "name": a.name,
                "currency": a.currency,
                "archived": bool(a.archived),
                "balance": float(
                    from_qty_minor(balances.get(a.id, 0)) * from_micro(rates.get(a.currency, 1_000_000))
                    if a.currency in sec_codes
                    else from_minor(balances.get(a.id, 0))
                ),
            }
            for a in accounts
            if not a.is_system
        ],
    }


# ------------------------------------------------------------------
# 月末结账
# ------------------------------------------------------------------
@closing_router.get("", summary="结账计划（每期损益 + 封存状态）")
def list_closings(repos: Repositories = Depends(get_repos)) -> dict:
    return closing_service.list_closings(repos)


# ⚠️ /preview 必须声明在 /{period} 之前，否则 "preview" 会被当成期间去解析
#    （与 transactions 里 /trash 的坑一模一样）。
@closing_router.get("/preview", summary="结账预览（不落库）")
def preview_closing(
    period: str = Query(..., description="会计期间 YYYY-MM"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return closing_service.preview(repos, period)


@closing_router.post("", status_code=201, summary="执行月末结账（封存期间 + 结转损益）")
def close_period(payload: PeriodClosingIn,
                 repos: Repositories = Depends(get_repos)) -> dict:
    return closing_service.close(repos, payload.period, payload.note)


@closing_router.delete("/{period}", summary="反结账（撤销结转并解除封存）")
def reopen_period(period: str,
                  repos: Repositories = Depends(get_repos)) -> dict:
    return closing_service.reopen(repos, period)


