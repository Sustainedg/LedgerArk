# AI生成
"""发票管理的纯算法（企业模块 domain 层）。

金额三段式推导与校验 —— 纯函数，零 IO、零框架。
服务层调用本模块，捕获 ``ValueError`` 后转写为 ``RepositoryError``。
"""
from __future__ import annotations

from decimal import Decimal


def resolve_amounts(payload: dict) -> dict:
    """金额三段式推导与校验（纯函数）。

    优先级：
      1. 给了 ``tax_rate`` 且 ``amount`` 有值 → 自动算 ``tax_amount`` 与 ``total_amount``；
      2. 三者全给 → 校验 ``amount + tax_amount ≈ total_amount``（容差 1 分）；
      3. 只给了 ``total_amount`` → ``amount = total_amount``，``tax_amount = 0``。

    返回 ``{amount_minor, tax_amount_minor, total_amount_minor, tax_rate_micro}``，
    其中 ``_minor`` = ×100（最小单位），``_micro`` = ×1e6。

    Raises:
        ValueError: 税率越界或金额不一致。
    """
    amount = Decimal(str(payload.get("amount") or 0))
    tax_amount = Decimal(str(payload.get("tax_amount") or 0))
    total_amount = Decimal(str(payload.get("total_amount") or 0))
    tax_rate = payload.get("tax_rate")

    if tax_rate is not None:
        rate = Decimal(str(tax_rate))
        if rate < 0 or rate > 1:
            raise ValueError("税率必须在 0 ~ 1 之间（如 0.13 表示 13%）")
        tax_amount = (amount * rate).quantize(Decimal("0.01"))
        total_amount = amount + tax_amount
    elif total_amount > 0 and amount > 0 and tax_amount == 0:
        tax_amount = total_amount - amount
    elif total_amount == 0 and amount >= 0:
        total_amount = amount + tax_amount
    elif amount > 0 or tax_amount > 0 or total_amount > 0:
        diff = abs((amount + tax_amount) - total_amount)
        if diff > Decimal("0.01"):
            raise ValueError(
                f"金额不一致：不含税 {amount} + 税额 {tax_amount} ≠ 价税合计 {total_amount}"
            )

    return {
        "amount_minor": int(amount * 100),
        "tax_amount_minor": int(tax_amount * 100),
        "total_amount_minor": int(total_amount * 100),
        "tax_rate_micro": int(Decimal(str(tax_rate)) * 1_000_000) if tax_rate is not None else 0,
    }
