"""金额与汇率的精确换算。

存储约定
--------
* 金额：整数「最小单位」，缩放 ``MONEY_SCALE = 100``（即 1 元 = 100）。
* 汇率：整数「微单位」，缩放 ``RATE_SCALE = 1_000_000``。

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

MONEY_Q = Decimal(1) / Decimal(MONEY_SCALE)      # 0.01
RATE_Q = Decimal(1) / Decimal(RATE_SCALE)        # 0.000001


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


def round2(value: Any) -> Decimal:
    """保留两位小数（与原前端 ``round2`` 行为一致）。"""
    return to_decimal(value).quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def minor_to_float(value: int | None) -> float:
    """给 JSON 响应用的浮点表示。"""
    return float(from_minor(value))


# ------------------------------------------------------------------
# 展示格式化（与原前端 fmtMoney / fmtSigned 保持一致）
# ------------------------------------------------------------------
def fmt_amount(value: Any, *, symbol: str = "", show_sign: bool = False) -> str:
    """例：``-¥89.50`` / ``+¥1,200.00``。"""
    dec = to_decimal(value)
    sign = "-" if dec < 0 else ("+" if (show_sign and dec > 0) else "")
    body = f"{abs(dec):,.2f}"
    return f"{sign}{symbol}{body}"


def convert(amount: Any, rate_micro: int) -> Decimal:
    """按汇率折算，结果保留两位小数。"""
    return round2(to_decimal(amount) * from_micro(rate_micro))
