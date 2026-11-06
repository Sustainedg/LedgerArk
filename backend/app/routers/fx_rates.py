"""每日汇率中间价接口（预留）。

提供查询、单日写入与批量写入中间价的能力。
当前作为结算汇率默认数据源（``settlement_rate_source = "mid"``）的输入通道，
后续可对接外部汇率服务自动灌入每日中间价。
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_repos
from ..db.models import FxRate
from ..domain.money import to_micro
from ..repositories.repos import Repositories
from ..schemas import FxRateIn, FxRatePatch
from ..services import recompute as recompute_service
from ..services.journaling import rebuild_journal
from ..services.serializers import fx_rate_out

router = APIRouter(prefix="/api/fx-rates", tags=["fx-rates"])


@router.get("", summary="查询汇率中间价（可按币种 / 日期范围筛选）")
def list_fx_rates(
    currency: str | None = Query(default=None),
    # 与 transactions / journal 同一套约定：前端一律发 camelCase（见 core/api.js
    # 的 `qs()`，它不做大小写转换），所以带下划线的参数必须显式 alias，
    # 否则 `?from=` / `?to=` 会被静默丢弃，接口照常 200 却不过滤。
    date_from: dt.date | None = Query(default=None, alias="from"),
    date_to: dt.date | None = Query(default=None, alias="to"),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    filters = []
    if currency:
        filters.append(FxRate.currency == currency.strip().upper())
    if date_from:
        filters.append(FxRate.date >= date_from)
    if date_to:
        filters.append(FxRate.date <= date_to)
    rows = repos.fx_rates.list(filters=filters or None)
    return [fx_rate_out(r) for r in rows]


@router.put("/{currency}/{date}", summary="写入 / 更新单日中间价")
def upsert_fx_rate(
    currency: str,
    date: dt.date,
    payload: FxRatePatch,
    repos: Repositories = Depends(get_repos),
) -> dict:
    code = currency.strip().upper()
    rate_micro = to_micro(payload.rate)
    row = repos.fx_rates.upsert_rate(code, date, rate_micro)
    # 历史中间价是**派生分录的输入**（跨币种折算 / 期初按当前中间价 / 汇兑损益），
    # 改写它 ⇒ 全部历史折算结果改变 ⇒ 必然全量（架构 §3.2/4.5，原因码 fx_rate_changed）。
    # 汇率是**全局表**：本账本当场重算，其它账本的边界快照因指纹（rates_digest）变化
    # 失效，在它们下一次写操作时退化为 GLOBAL，仍然正确。
    scope = recompute_service.scope_global(
        repos, recompute_service.resolve_domain.FX_RATE_CHANGED, "fx_rate.upsert")
    report = rebuild_journal(repos, scope)
    return {**fx_rate_out(row), **recompute_service.envelope(report)}


@router.post("", status_code=201, summary="批量写入中间价")
def batch_upsert_fx_rates(
    items: list[FxRateIn],
    repos: Repositories = Depends(get_repos),
) -> dict:
    count = 0
    for item in items:
        code = item.currency.strip().upper()
        rate_micro = to_micro(item.rate)
        repos.fx_rates.upsert_rate(code, item.date, rate_micro)
        count += 1
    scope = recompute_service.scope_global(
        repos, recompute_service.resolve_domain.FX_RATE_CHANGED, "fx_rate.batch")
    report = rebuild_journal(repos, scope)
    return {"upserted": count, **recompute_service.envelope(report)}