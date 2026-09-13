"""元数据接口：静态目录常量与运行时能力描述。

前端据此渲染下拉框、主题选择器、壁纸选择器等，不再硬编码这些枚举。
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query

from ..db.engine import db
from ..core.deps import get_repos
from ..domain import catalog
from ..domain.cycles import cycle_of
from ..domain.installments import INTERVAL_LABELS
from ..repositories.repos import Repositories
from ..services.state import STATE_VERSION

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/meta", summary="静态目录与预设")
def read_meta(repos: Repositories = Depends(get_repos)) -> dict:
    return {
        "version": STATE_VERSION,
        "accountTypes": catalog.ACCOUNT_TYPES,
        "transactionTypes": catalog.TRANSACTION_TYPES,
        "categories": catalog.CATEGORY_PRESETS,
        "tagColors": catalog.TAG_COLORS,
        "accentPresets": catalog.ACCENT_PRESETS,
        "wallpaperPresets": catalog.WALLPAPER_PRESETS,
        "installmentIntervals": catalog.INSTALLMENT_INTERVALS,
        "intervalLabels": INTERVAL_LABELS,
        "reconciliationStatuses": catalog.RECON_STATUSES,
        "currencies": [
            {"code": c.code, "name": c.name, "symbol": c.symbol} for c in repos.currencies.list()
        ],
    }


@router.get("/health", summary="健康检查（含数据库方言信息）")
def health() -> dict:
    info = db.health()
    return {
        "status": "ok" if info.get("ok") else "degraded",
        **info,
    }


@router.get("/meta/cycle-preview", summary="账单周期预览（用于账户表单即时反馈）")
def cycle_preview(
    start_day: int = Query(1, alias="startDay", ge=1, le=28),
    end_day: int = Query(31, alias="endDay", ge=1, le=31),
    on: str | None = Query(None, description="参考日期 YYYY-MM-DD，默认今天"),
) -> dict:
    """不落库的周期推算，供表单边改边看。"""

    class _Probe:
        cycle_start_day = start_day
        cycle_end_day = end_day

    ref = dt.date.fromisoformat(on) if on else dt.date.today()
    cycle = cycle_of(_Probe(), ref)
    return {
        "on": ref.isoformat(),
        "cycle": cycle.to_dict(),
        "label": cycle.label,
    }


@router.get("/db/info", summary="当前数据库后端与能力")
def db_info() -> dict:
    return db.describe()
