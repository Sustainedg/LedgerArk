"""契约层：请求体（入参）校验模型。

对外公开面与改造前的单文件 ``app.schemas`` 完全一致，因此
``from ..schemas import TransactionIn`` 这类既有写法无需改动。

⚠️ 新增契约模型时，除在 ``contracts.py`` 中定义外，
还需登记到下方的导入与 ``__all__`` 清单中。
"""
from __future__ import annotations

from .contracts import (
    # 公共基类与类型别名
    CamelModel,
    CurrencyCode,
    HexColor,
    InstStatus,
    Interval,
    OptionalId,
    PatchModel,
    ReconStatus,
    Theme,
    TxType,
    # 各资源契约
    AccountIn,
    AccountPatch,
    CurrencyIn,
    CurrencyPatch,
    GroupIn,
    GroupPatch,
    InstallmentIn,
    InstallmentPatch,
    PartyIn,
    PartyPatch,
    ReconciliationIn,
    ReconciliationPatch,
    SettingsPatch,
    StateImportIn,
    TagIn,
    TagPatch,
    TransactionIn,
    TransactionPatch,
    TransactionBatchIn,
    TransactionFilterIn,
    TransactionIdsIn,
    TransactionPurgeIn,
    WallpaperIn,
    FxRateIn,
    FxRatePatch,
)

__all__ = [
    "CamelModel",
    "PatchModel",
    "CurrencyCode",
    "HexColor",
    "OptionalId",
    "TxType",
    "Interval",
    "ReconStatus",
    "InstStatus",
    "Theme",
    "AccountIn",
    "AccountPatch",
    "GroupIn",
    "GroupPatch",
    "TagIn",
    "TagPatch",
    "PartyIn",
    "PartyPatch",
    "CurrencyIn",
    "CurrencyPatch",
    "TransactionIn",
    "TransactionPatch",
    "TransactionBatchIn",
    "TransactionFilterIn",
    "TransactionIdsIn",
    "TransactionPurgeIn",
    "ReconciliationIn",
    "ReconciliationPatch",
    "InstallmentIn",
    "InstallmentPatch",
    "WallpaperIn",
    "SettingsPatch",
    "StateImportIn",
    "FxRateIn",
    "FxRatePatch",
]
