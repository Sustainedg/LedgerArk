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


@analytics_router.get("/net-worth", summary="净资产明细")
def net_worth(repos: Repositories = Depends(get_repos)) -> dict:
    from ..domain.balances import compute_balances_minor, compute_net_worth
    from ..domain.money import from_minor

    accounts = repos.accounts.list()
    balances = compute_balances_minor(accounts, repos.transactions.list())
    rates = {c.code: c.rate_micro for c in repos.currencies.list()}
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
        ],
    }


def _parse_date(value: str | None) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise RepositoryError(f"日期格式应为 YYYY-MM-DD，收到：{value}") from exc
