"""金额与汇率的精确换算。

储存约定
--------
* 金额：整数「最小单位」，缩放 ``MONEY_SCALE = 100``（即 1 元 = 100）。
* 汇率：整数「微单位」，缩放 ``RATE_SCALE = 1_000_000``。
* 证券数量：整数「微数量」，缩放 ``QTY_SCALE = 100_000_000``（8 位小数，覆盖到加密币精度）。

对外（API / 前端）一律以十进制小数的形式出现，内部计算全部走 ``Decimal``，
仅在落库/取库时转换为整数，从而彻底避免浮点误差。
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

#: 金额缩放倍数
MONEY_SCALE = 100
#: 汇率缩放倍数
RATE_SCALE = 1_000_000
#: 证券数量缩放倍数（份 / 股，固定 8 位小数，不再像金额那样只有两位）
QTY_SCALE = 100_000_000

MONEY_Q = Decimal(1) / Decimal(MONEY_SCALE)      # 0.01
RATE_Q = Decimal(1) / Decimal(RATE_SCALE)        # 0.000001
QTY_Q = Decimal(1) / Decimal(QTY_SCALE)          # 0.00000001


# ------------------------------------------------------------------
# 基础转换
# ------------------------------------------------------------------
def to_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    """把任意输入安全转成 Decimal。"""
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return default
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default


def to_minor(value: Any) -> int:
    """十进制金额 -> 最小单位整数（四舍五入）。"""
    return int((to_decimal(value) * MONEY_SCALE).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def from_minor(value: int | None) -> Decimal:
    """最小单位整数 -> 十进制金额。"""
    return (Decimal(int(value or 0)) / MONEY_SCALE).quantize(MONEY_Q)


def to_micro(value: Any) -> int:
    """十进制汇率 -> 微单位整数（四舍五入）。"""
    return int((to_decimal(value) * RATE_SCALE).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def from_micro(value: int | None) -> Decimal:
    """微单位整数 -> 十进制汇率。"""
    return (Decimal(int(value or 0)) / RATE_SCALE).quantize(RATE_Q)


def to_qty_minor(value: Any) -> int:
    """十进制数量（份 / 股）-> 微数量整数（×1e8，四舍五入）。"""
    return int((to_decimal(value) * QTY_SCALE).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def from_qty_minor(value: int | None) -> Decimal:
    """微数量整数 -> 十进制数量（份 / 股）。"""
    return (Decimal(int(value or 0)) / QTY_SCALE).quantize(QTY_Q)


def round2(value: Any) -> Decimal:
    """保留两位小数（与原前端 ``round2`` 行为一致）。"""
    return to_decimal(value).quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def convert(amount: Any, rate_micro: int) -> Decimal:
    """按汇率折算，结果保留两位小数。"""
    return round2(to_decimal(amount) * from_micro(rate_micro))
