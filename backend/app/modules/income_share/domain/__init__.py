"""收入分摊模块的领域层（零IO 的纯算法）。

对外只暴露 :mod:`.amortization`，它是全模块唯一算金额 / 排期的地方。
"""
from __future__ import annotations

from .amortization import (
    build_schedule,
    due_dates,
    per_period_amount,
    split_amounts,
    summary,
)

__all__ = [
    "build_schedule",
    "due_dates",
    "per_period_amount",
    "split_amounts",
    "summary",
]