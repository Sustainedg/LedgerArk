"""资产构成的**共享判定** —— 个人模块与投资模块共用一份。

为什么单独开一个文件
--------------------
:func:`asset_type_of` 与 :func:`build_asset_groups` 回答的是「**这笔钱是什么**」，
而不是「个人记账想怎么看它」：

* :func:`asset_type_of` —— 这一行资产属于哪一类（现金 / 股票 / 基金 / 债券）；
* :func:`build_asset_groups` —— 把明细行按资产类型归组、给出小计与占比。

它们原先长在 ``modules/personal/services/state.py`` 里。投资模块
（``modules/investment``）的「投资分析」要回答同样的问题，但它**不允许** import
``modules/personal``（两个功能模块互不依赖，见 ``setup.cfg``）—— 留在 personal 里
就等于逼投资模块抄一份，而**抄完两边必然分叉**。

分叉的表现是「**两个页面各说各话，且两边都不报错**」：
账户详情说股票占 60% 而投资分析说 55%。这类退化没有异常、没有日志，
只有用户对着两个页面发愣。

所以判定只留一份、放在核心层（两个模块都允许依赖的方向），
``modules/personal`` 侧保留**同名转发**，调用点一处都不用改 ——
做法对齐既有的 ``positions.cost_method`` → ``balances.cost_method``。

> 「这个科目算不算资金账户」那条判据（``is_funding_account``）**不在这里**：
> 它是纯业务判定，位置在 ``domain.balances.is_funding_account``，
> 与 ``is_holding_account`` / ``is_wallet_account`` 排在一起 ——
> 这样模块的**领域层**（``modules/investment/domain/scope.py``）也能直接用它，
> 不必从 services 层反向 import 进领域层。
"""
from __future__ import annotations

from decimal import Decimal

from ..domain.catalog import CURRENCY_KIND, CURRENCY_KIND_LABEL


def asset_type_of(row: dict, kind_label: dict[str, str]) -> tuple[str, str]:
    """一行资产明细属于哪一类 —— ``(typeKey, 中文名)``。

    **现金优先于一切**：货币就是「价格为 1 的标的」，它的类型就是「现金」。
    「基准币」**不是一种资产类型**，而是币种在折本位时的**角色**，所以本位币那一行
    （本位币是 CNY 时的 CNY 科目）依然归在「现金」里，不能另立一类 ——
    否则同一个币种会因为「换了本位币设置」而在构成表里凭空换一个类型，
    而用户手里那笔钱的性质一点没变。

    ``typeKey`` 取值与 ``META.instrumentKinds`` 同源（``currency`` / ``stock`` /
    ``fund`` / ``bond`` / …），所以前端不必再维护一张「类型 → 中文名」的平行映射。
    """
    if row["kind"] == "cash":
        return CURRENCY_KIND, CURRENCY_KIND_LABEL
    code = (row.get("instrumentKind") or "").strip()
    if code:
        return code, kind_label.get(code) or code
    return "other", "其他"


def build_asset_groups(cash_rows: list[dict], holding_rows: list[dict],
                       denom: Decimal, kind_label: dict[str, str]) -> list[dict]:
    """把资产构成的明细行按**资产类型**归组，并顺手给行盖上 ``typeKey`` / ``typeLabel``。

    为什么要归组：一张卡里同时有现金和好几种标的时，平铺一列读不出
    「股票占多少、现金占多少」，用户只能自己心算 —— 归组之后每一类都有自己的
    小计与占比，而且**与合计同源**（组小计 = 组内各行之和、占比以同一个分母算），
    所以「各组小计相加 = 资产合计」这条恒等式在页面上成立。

    组序与组内行序都按**折本位金额从大到小**：这张表回答的是「什么占比多少」，
    最大的那一块应当在第一行。

    ``denom`` 传的是合计的绝对值（沿用调用方算 ``share`` 的那个分母），
    不在这里重算一遍 —— 两处各算一次，迟早一边改一边忘。
    """
    for row in (*cash_rows, *holding_rows):
        row["typeKey"], row["typeLabel"] = asset_type_of(row, kind_label)

    grouped: dict[str, dict] = {}
    for row in (*cash_rows, *holding_rows):
        group = grouped.get(row["typeKey"])
        if group is None:
            group = {
                "key": row["typeKey"],
                "label": row["typeLabel"],
                "items": [],
                "base": Decimal("0"),
                "share": Decimal("0"),
                "count": 0,
            }
            grouped[row["typeKey"]] = group
        group["items"].append(row)

    out: list[dict] = []
    for group in grouped.values():
        group["items"].sort(key=lambda r: -abs(r["base"]))
        group["base"] = sum((r["base"] for r in group["items"]), Decimal("0"))
        group["share"] = (abs(group["base"]) / denom) if denom > 0 else Decimal("0")
        group["count"] = len(group["items"])
        out.append(group)
    out.sort(key=lambda g: (-abs(g["base"]), g["key"]))
    return out
