"""分期付款计划推算 —— 已下沉核心层。

本文件保留为兼容入口，所有符号从 ``app.domain.plans`` / ``app.services.plans``
re-export。Phase 2 拆分模块时将删除此文件，引用者届时改指核心层。
"""
from __future__ import annotations

from ....domain.plans import (
    BIWEEKLY,
    INTERVAL_LABELS,
    MONTHLY,
    QUARTERLY,
    _add_periods,
    fee_rate_from_percent,
    schedule,
    summary,
)
from ....services.plans import due_soon

__all__ = [
    "BIWEEKLY",
    "INTERVAL_LABELS",
    "MONTHLY",
    "QUARTERLY",
    "_add_periods",
    "due_soon",
    "fee_rate_from_percent",
    "schedule",
    "summary",
]
