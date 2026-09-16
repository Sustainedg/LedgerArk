"""投资范围（scope）解析 —— **整个投资模块唯一的技术难点全在这里**。

问题：需求假设了一个不存在的属性
--------------------------------
需求原话是「设置里选分组，**只有分组中的账户**才纳入投资」。但分组只挂在
**资金账户**上，而**持仓科目根本没有分组**：

``ledger._resolve_instrument_account()`` 创建持仓科目时只写
``parent_id=ROOT_ASSET`` + ``meta_data={holding: True}``，**从不写 ``group_id``**；
用户侧也没有创建 / 编辑 / 删除它的入口（``delete_account`` 对它直接 400）。

更要命的是**持仓科目是「一码一科目」**：一只票在全账本只有一条持仓科目 ——
同一只茅台从招行卡买一半、从支付宝买一半，账上是**同一条**腿。

所以「只有分组中的账户才纳入投资」这句话，**对持仓科目无法直接执行**。

解法：由流水派生归属
--------------------
复用一个已经存在的唯一出口 —— :func:`domain.balances.fund_account_id`
（买入取 ``account_id``、卖出取 ``to_account_id``）。买入的付款方就是
「这只标的与本账户之间那根真实的线」。``modules/personal`` 的
``_traded_holdings()`` 已经在用同一招（「经由本账户买卖的标的」），
这里只是把它从「单个账户」**泛化成「一个账户集合 S」**。

**不要另发明第二套判据** —— 两处不一致的表现是：账户详情页说「你有茅台」
而投资页说没有，且两边都不报错。

归属规则：``any``（买入腿落在 S 内 ⇒ 整仓纳入）
----------------------------------------------
:data:`HOLDING_RULE` 固化为常量，**不做成设置项** —— 三种备选里另外两个都更差：

* ``all``   —— 从支付宝（日常分组）顺手补一手，整只票就**从投资页消失**，
  用户会当成 bug；
* ``first`` —— 编辑首笔买入的账户会改变归属，且「首笔」在回放顺序错乱时不稳定。

而**绝不做**「按买入金额把持仓切分、按比例归属」：成本账本按**持仓科目**建键、
按**全量流水**回放（``domain.cost_basis``），拿子集回放会把卖出成本算成 0，
而且不报错。**切开持仓 = 切坏成本结转。**

缺口用「披露」补，不用「静默」
------------------------------
``any`` 的代价是范围外的钱会「搭便车」进来。所以每个纳入的持仓同时算一个
``outOfScopeBuyCount`` / ``outOfScopeBuyBase``（有多少笔买入来自范围外、
涉及多少金额），由界面明示。这把「静默错误」变成「可操作的提示」——
思路与 ``unpricedInstruments``（「这些标的没配行情，按成本价估算」）一致。

**范围是只读的**
----------------
本模块只看、不写。范围变化绝不允许回写 ``accounts`` / ``transactions`` ——
用户取消一个分组，**净资产总额必须一分钱都不变**。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

from ....domain.balances import (
    BUY,
    fund_account_id,
    is_funding_account,
    is_holding_account,
    is_wallet_account,
)
from ....domain.hierarchy import leaf_ids

#: 持仓归属规则（见模块 docstring）。Phase 1 固化为常量，不做成设置项。
HOLDING_RULE = "any"

#: 排除原因码 —— ``excludedHoldings[].reason``。界面按它给不同文案，
#: 否则用户只会看到「这只票不见了」而没有任何解释。
REASON_NOT_CONFIGURED = "not_configured"   # 一个分组都没选（引导态）
REASON_OUT_OF_SCOPE = "out_of_scope"       # 有买入，但资金腿都不在范围内
REASON_NO_BUY_FLOW = "no_buy_flow"         # 只有持仓科目，没有任何买入流水（期初导入）


@dataclass(frozen=True)
class Scope:
    """「投资范围」的解析结果。

    :attr:`account_ids` 就是设计里说的集合 **S**；:attr:`holding_codes` 是它派生出的
    持仓集合 **H** 的代码形态（直接喂给 ``positions.positions(instrument_codes=...)``）。
    """

    #: 是否配置过分组。``False`` ⇒ 前端走**引导态**（而不是显示一个空投资页）
    configured: bool
    group_ids: tuple[str, ...]
    include_ungrouped: bool
    #: 范围内的资金账户**叶子科目** id 集合（= S）
    account_ids: frozenset[str]
    #: 范围内的资金账户，按钱包母账户**归并**成展示行
    accounts: tuple[dict, ...]
    #: 范围内持仓科目承载的标的代码（= H）
    holding_codes: frozenset[str]
    #: 有持仓 / 有过买卖、但**不在**范围内 —— 供「我的票怎么不见了」排查
    excluded_holdings: tuple[dict, ...]
    #: 设置里留着、但分组已经删掉了的 id（幽灵 id）
    stale_group_ids: tuple[str, ...]
    #: 标的代码 → ``{"count": 范围外买入笔数, "amountMinor": 涉及金额}``。
    #: 归属用 ``any``，所以范围外的钱会「搭便车」进来 —— 这张表就是那份披露。
    out_of_scope_buys: Mapping[str, dict] = field(default_factory=dict)


def resolve_scope(
    *,
    accounts: Sequence,
    groups: Sequence,
    setting,
    transactions: Sequence,
    leaves: set[str] | None = None,
) -> Scope:
    """把「设置里选的分组」解析成投资范围。

    :param accounts: 全量账户（科目树）
    :param groups: 全量分组
    :param setting: ``Setting`` 单例行（读 ``investment_group_ids`` /
        ``investment_include_ungrouped`` 两列）
    :param transactions: 全量流水 —— **只用来回答「哪些标的经由范围账户买卖过」**，
        不在这里算数量或成本（那是 ``domain.cost_basis`` 与 ``services.positions`` 的事）
    :param leaves: 叶子科目 id 集合，缺省由 ``accounts`` 现算
    """
    leaves = leaf_ids(accounts) if leaves is None else leaves

    group_ids = getattr(setting, "investment_group_ids", None)
    configured = group_ids is not None
    picked = tuple(group_ids or ())
    #: 老库 ADD COLUMN 后是 NULL ⇒ 兜底 False（与 ``Setting`` 的缺省值一致）
    include_ungrouped = bool(getattr(setting, "investment_include_ungrouped", False))
    stale = tuple(gid for gid in picked if gid not in {g.id for g in groups})

    # ---- 1. 范围内的资金账户叶子（集合 S）----
    # 「未配置」（None）与「明确不纳入」（[]）**都**得到空集合，区别只在
    # ``configured`` —— 前者是引导态、后者是「真的没有」。前端据此给两种界面。
    picked_set = set(picked)
    selected: list = []
    if configured:
        for account in accounts:
            if not is_funding_account(account, leaves):
                continue
            # 钱包的 ``group_id`` 会顺延给币种子科目（``ledger.update_account``
            # 把它放进 ``shared`` 批量下发给 kids），所以**按叶子判分组即可**，
            # 不需要先做「整户」包装。
            gid = account.group_id
            if (gid in picked_set) if gid else include_ungrouped:
                selected.append(account)
    account_ids = frozenset(a.id for a in selected)

    # ---- 2. 展示行：按钱包母账户归并 ----
    # 钱包在库里是 N 条科目、在界面上是**一张卡**。不归并的话用户会看到
    # 「招行储蓄卡」出现两次（CNY 一行、USD 一行），与账户页的口径对不上。
    by_id = {a.id: a for a in accounts}
    merged: dict[str, dict] = {}
    for leaf in selected:
        parent = by_id.get(leaf.parent_id) if leaf.parent_id else None
        head = parent if (parent is not None and is_wallet_account(parent)) else leaf
        row = merged.get(head.id)
        if row is None:
            row = {
                "id": head.id,
                "name": head.name,
                "icon": head.icon,
                "kind": "wallet" if is_wallet_account(head) else "account",
                "groupIds": [],
                "memberIds": [],
                "currencyCodes": [],
            }
            merged[head.id] = row
        row["memberIds"].append(leaf.id)
        if leaf.currency and leaf.currency not in row["currencyCodes"]:
            row["currencyCodes"].append(leaf.currency)
        if leaf.group_id and leaf.group_id not in row["groupIds"]:
            row["groupIds"].append(leaf.group_id)

    # ---- 3. 持仓归属：由买入流水的资金腿派生 ----
    scope_codes: set[str] = set()
    out_of_scope: dict[str, dict] = {}
    for tx in transactions:
        # 判据只用**买入**（``HOLDING_RULE = "any"``）。加上卖出会引入
        # 「在范围内卖掉了范围外买的票 ⇒ 这只票就算范围内的」这种反向归属 ——
        # 那种票本来就不该进投资范围，让它留在 ``excludedHoldings`` 里
        # 并给出原因，比强行纳入更可解释。
        if tx.type != BUY:
            continue
        code = (tx.instrument or "").strip().upper()
        if not code:
            continue
        if fund_account_id(tx) in account_ids:
            scope_codes.add(code)
        else:
            # 范围外的买入 —— 既可能是「某只票完全在范围外」，也可能是
            # 「范围内那只票被顺手补了一手」。后者会让它搭便车进投资页，
            # 所以照样记账，供界面披露。
            row = out_of_scope.setdefault(code, {"count": 0, "amountMinor": 0})
            row["count"] += 1
            row["amountMinor"] += int(tx.base_amount_minor or 0)

    # ---- 4. 有账、但不在范围内的标的（排查清单）----
    holding_codes_of_accounts = {
        (a.currency or "").strip().upper()
        for a in accounts if is_holding_account(a)
    }
    excluded = [
        {
            "code": code,
            "reason": (
                REASON_NOT_CONFIGURED if not configured
                else REASON_OUT_OF_SCOPE if code in out_of_scope
                else REASON_NO_BUY_FLOW
            ),
            "outOfScopeBuyCount": out_of_scope.get(code, {}).get("count", 0),
        }
        for code in sorted((holding_codes_of_accounts | set(out_of_scope)) - scope_codes)
    ]

    return Scope(
        configured=configured,
        group_ids=picked,
        include_ungrouped=include_ungrouped,
        account_ids=account_ids,
        accounts=tuple(sorted(merged.values(), key=lambda r: r["name"])),
        holding_codes=frozenset(scope_codes),
        excluded_holdings=tuple(excluded),
        stale_group_ids=stale,
        out_of_scope_buys=out_of_scope,
    )
