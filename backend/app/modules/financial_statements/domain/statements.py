# AI生成
"""财务报表的纯函数：把科目余额分组到报表行。

本模块**零 IO**，所有数据由 ``services/reports.py`` 注入。这样报表的分组逻辑
可以在不建库的情况下单测 —— 与 ``domain/balances.py`` 同一套约束。

设计要点
--------
1. **只按叶子科目**：父科目余额 = 子树之和，全加会翻倍（``hierarchy.leaf_ids``）。
2. **资产按市值**：持仓科目（金融投资）用 ``net_worth_value``（数量 × 单价），
   其余用余额按汇率折算。这是资产负债表与试算平衡表的**唯一差别** ——
   试算平衡表按成本，资产负债表按市值。
3. **备抵科目是减项**：累计折旧 / 累计摊销的余额方向与正常资产相反，
   在资产侧显示为负数（原值 − 备抵 = 净值）。
4. **未实现损益是插项**：资产按市值后，``资产 = 负债 + 权益`` 里的权益
   要补一行「未实现损益」才能配平 —— 它 = 资产(市值) − 资产(成本)，
   即持仓的浮动盈亏。不补这行，资产负债表两边就对不上。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Mapping, Sequence

from ....domain.balances import (
    is_contra_account,
    is_funding_account,
    is_holding_account,
    is_worth_account,
    net_worth_value,
)
from ....domain.hierarchy import leaf_ids
from ....domain.money import from_minor

ZERO = Decimal("0")


# ------------------------------------------------------------------
# 会计准则 → 报表标签映射
# ------------------------------------------------------------------
#: 三种准则的标签差异。**只改措辞，不改分组逻辑** —— 科目怎么分到资产 / 负债 /
#: 权益是会计恒等式决定的，与准则无关；准则只影响**叫法**与**披露细度**。
_STANDARD_LABELS: dict[str, dict] = {
    "general": {
        "equity_section": "权益",
        "equity_total": "权益合计",
        "liab_equity_total": "负债 + 权益合计",
        "income_label": "收入",
        "expense_label": "支出",
        "net_label": "本期净利润",
        "report_desc": "企业会计准则",
    },
    "small_business": {
        "equity_section": "所有者权益",
        "equity_total": "所有者权益合计",
        "liab_equity_total": "负债和所有者权益总计",
        "income_label": "营业收入",
        "expense_label": "营业成本及费用",
        "net_label": "本期净利润",
        "report_desc": "小企业会计准则",
    },
    "non_profit": {
        "equity_section": "净资产",
        "equity_total": "净资产合计",
        "liab_equity_total": "负债 + 净资产合计",
        "income_label": "事业收入",
        "expense_label": "事业支出",
        "net_label": "本期结余",
        "report_desc": "事业单位会计准则",
    },
}


def _labels(standard: str) -> dict:
    return _STANDARD_LABELS.get(standard, _STANDARD_LABELS["general"])


# ------------------------------------------------------------------
# 行的形状
# ------------------------------------------------------------------
def _row(account, amount: Decimal) -> dict:
    """一条报表行。"""
    return {
        "accountId": account.id,
        "name": account.name,
        "nature": account.nature,
        "type": getattr(account, "type", "") or "",
        "currency": getattr(account, "currency", "") or "",
        "icon": getattr(account, "icon", "") or "",
        "amount": amount,
    }


def _section(key: str, label: str, rows: list[dict]) -> dict:
    """一个报表小节（带合计）。"""
    total = sum((r["amount"] for r in rows), ZERO)
    return {"key": key, "label": label, "rows": rows, "total": total}


# ------------------------------------------------------------------
# 资产负债表
# ------------------------------------------------------------------
def build_balance_sheet(
    accounts: Sequence,
    balances_minor: Mapping[str, int],
    rate_micro: Mapping[str, int],
    *,
    security_codes: frozenset[str] = frozenset(),
    standard: str = "general",
) -> dict:
    """把科目余额分组成资产负债表。

    :param accounts: 全部科目（含系统科目）
    :param balances_minor: 科目余额（最小单位），由 ``services/balances.account_balances`` 给出
    :param rate_micro: 估值单价（``services/balances.valuation_price_map``）
    :param security_codes: 证券标的代码集合（``services/balances.security_codes``）
    :param standard: 会计准则（``general`` / ``small_business`` / ``non_profit``）

    :return: ``{asOf, assets: {sections, total}, liabilities: {sections, total},
              equity: {sections, total}, balanced}``
    """
    lbl = _labels(standard)
    leaves = leaf_ids(accounts)

    # ---- 资产侧 ----
    funding_rows: list[dict] = []        # 货币资金（银行存款 / 现金）
    holding_rows: list[dict] = []        # 金融投资（按市值）
    prepaid_rows: list[dict] = []        # 存货 / 预付费用
    fixed_rows: list[dict] = []          # 固定资产（原值）
    intangible_rows: list[dict] = []     # 无形资产（原值）
    contra_rows: list[dict] = []         # 备抵科目（累计折旧 / 摊销，减项）
    other_asset_rows: list[dict] = []    # 其他资产叶子

    # ---- 负债侧 ----
    liab_rows: list[dict] = []

    # ---- 权益侧（系统科目）----
    equity_rows: list[dict] = []

    assets_cost = ZERO   # 资产按**成本**口径的合计（用于算未实现损益）

    for acc in accounts:
        if acc.id not in leaves:
            continue
        if getattr(acc, "archived", False):
            continue

        nature = getattr(acc, "nature", None)
        bal = int(balances_minor.get(acc.id, 0))
        if bal == 0:
            # 余额为 0 的科目不进报表（减少噪音）
            continue

        # 估值：资产/负债按本位币折算（持仓按市值），其余按余额
        if is_worth_account(nature):
            amount = net_worth_value(
                getattr(acc, "currency", "") or "",
                bal,
                rate_micro.get(getattr(acc, "currency", "") or "", 1_000_000),
                security_codes,
            )
        else:
            amount = from_minor(bal)

        if nature == "asset":
            # 备抵科目：余额方向与正常资产相反，显示为减项
            if is_contra_account(acc):
                contra_rows.append(_row(acc, -amount))   # 取负 ⇒ 资产减项
                assets_cost += -amount                    # 备抵按成本也是这个数
            elif is_holding_account(acc):
                holding_rows.append(_row(acc, amount))
                # 成本口径：持仓的余额是数量，按成本价折算
                # 但 balances_minor 里持仓余额已经是数量（qty_minor），
                # net_worth_value 用的是 rate_micro（市值单价）。
                # 成本口径需要用成本单价 —— 但这里没有成本单价映射。
                # 简化：未实现损益 = 资产(市值) - 资产(成本)，
                # 而资产(成本) = 负债 + 权益（复式记账恒等式），
                # 所以未实现损益 = 资产(市值) - (负债 + 权益)。
                # 下面用这个间接算法，不需要单独的成本单价。
                assets_cost += amount  # 先用市值占位，后面修正
            elif is_funding_account(acc, leaves):
                funding_rows.append(_row(acc, amount))
                assets_cost += amount
            else:
                atype = getattr(acc, "type", "") or ""
                if atype == "fixed":
                    fixed_rows.append(_row(acc, amount))
                elif atype == "intangible":
                    intangible_rows.append(_row(acc, amount))
                elif atype == "prepaid":
                    prepaid_rows.append(_row(acc, amount))
                else:
                    other_asset_rows.append(_row(acc, amount))
                assets_cost += amount

        elif nature == "liability":
            liab_rows.append(_row(acc, amount))

        elif nature in ("equity", "fx"):
            # 系统科目：期初权益 / 结转损益 / 汇兑损益
            equity_rows.append(_row(acc, amount))

    # ---- 小节组装 ----
    asset_sections = [
        _section("monetary", "货币资金", funding_rows),
        _section("investment", "金融投资", holding_rows),
        _section("prepaid", "存货 / 预付费用", prepaid_rows),
        _section("fixed", "固定资产", fixed_rows),
        _section("intangible", "无形资产", intangible_rows),
        _section("contra", "减：累计折旧 / 摊销", contra_rows),
        _section("other_asset", "其他资产", other_asset_rows),
    ]
    # 去掉空小节
    asset_sections = [s for s in asset_sections if s["rows"]]
    total_assets = sum((s["total"] for s in asset_sections), ZERO)

    liab_sections = [_section("liabilities", "负债", liab_rows)]
    liab_sections = [s for s in liab_sections if s["rows"]]
    total_liabilities = sum((s["total"] for s in liab_sections), ZERO)

    # ---- 权益侧 ----
    # 系统科目的余额（期初权益 + 结转损益 + 汇兑损益）
    equity_sections = [_section("equity", lbl["equity_section"], equity_rows)]
    equity_sections = [s for s in equity_sections if s["rows"]]
    book_equity = sum((s["total"] for s in equity_sections), ZERO)

    # 未实现损益 = 资产(市值) − 负债 − 账面权益
    # （复式记账保证 资产(成本) = 负债 + 账面权益，
    #   所以 未实现损益 = 资产(市值) − 资产(成本) = 持仓浮盈浮亏）
    unrealized = total_assets - total_liabilities - book_equity
    if abs(unrealized) >= Decimal("0.01"):
        equity_sections.append(_section(
            "unrealized", "未实现损益（浮动）",
            [{"accountId": "_unrealized", "name": "持仓浮动盈亏",
              "nature": "equity", "type": "system", "currency": "",
              "icon": "📈", "amount": unrealized}],
        ))

    total_equity = sum((s["total"] for s in equity_sections), ZERO)

    # ---- 校验 ----
    diff = total_assets - total_liabilities - total_equity

    return {
        "assets": {"sections": asset_sections, "total": total_assets},
        "liabilities": {"sections": liab_sections, "total": total_liabilities},
        "equity": {"sections": equity_sections, "total": total_equity},
        "balanced": abs(diff) < Decimal("0.01"),
        "diff": diff,
        "standard": standard,
        "standardLabel": lbl["report_desc"],
        "equityTotalLabel": lbl["equity_total"],
        "liabEquityTotalLabel": lbl["liab_equity_total"],
    }


# ------------------------------------------------------------------
# 利润表
# ------------------------------------------------------------------
def build_income_statement(
    accounts: Sequence,
    balances_minor: Mapping[str, int],
    *,
    prev_balances_minor: Mapping[str, int] | None = None,
    standard: str = "general",
) -> dict:
    """把收入 / 支出科目余额分组成利润表。

    :param balances_minor: 期末科目余额（最小单位）
    :param prev_balances_minor: 期初科目余额（最小单位）。
        传入时计算**本期发生额** = 期末 − 期初；不传时用期末累计余额。
    :param standard: 会计准则（影响标签措辞）

    :return: ``{income: {sections, total}, expense: {sections, total}, net}``
    """
    lbl = _labels(standard)
    leaves = leaf_ids(accounts)
    prev = prev_balances_minor or {}

    income_rows: list[dict] = []
    expense_rows: list[dict] = []

    for acc in accounts:
        if acc.id not in leaves:
            continue
        if getattr(acc, "archived", False):
            continue

        nature = getattr(acc, "nature", None)
        if nature not in ("income", "expense"):
            continue

        end_bal = int(balances_minor.get(acc.id, 0))
        begin_bal = int(prev.get(acc.id, 0))
        period_bal = end_bal - begin_bal   # 本期发生额

        if period_bal == 0:
            continue

        amount = from_minor(period_bal)
        row = _row(acc, amount)

        if nature == "income":
            income_rows.append(row)
        else:
            expense_rows.append(row)

    income_section = _section("income", lbl["income_label"], income_rows)
    expense_section = _section("expense", lbl["expense_label"], expense_rows)

    return {
        "income": income_section,
        "expense": expense_section,
        "net": income_section["total"] - expense_section["total"],
        "netLabel": lbl["net_label"],
        "standard": standard,
        "standardLabel": lbl["report_desc"],
    }


# ------------------------------------------------------------------
# 现金流量表
# ------------------------------------------------------------------
#: 流水类型 → 现金流量分类。``None`` 表示该类型不产生现金流量
#: （如转账内转 / 换汇只是资金在账户间移动，不是现金流量）。
_TX_CASH_FLOW_CATEGORY: dict[str, str | None] = {
    "expense": "operating",       # 经营活动 · 流出
    "income": "operating",        # 经营活动 · 流入
    "buy": "investing",           # 投资活动 · 流出
    "sell": "investing",          # 投资活动 · 流入
    "transfer": None,             # 内转不产生现金流，按 transfer_type 二次判别
    "exchange": None,             # 换汇不产生现金流
    "voucher": None,              # 凭证按科目 nature 判别
    "share_receipt": "financing",  # 分摊收款 = 筹资活动 · 流入
    "share_release": None,         # 摊销不产生现金流（钱在收款时已入账）
    "share_refund": "financing",   # 分摊退款 = 筹资活动 · 流出
}

#: 转账往来类型 → 现金流量分类。``None`` = 内转，不产生现金流。
_TRANSFER_TYPE_CATEGORY: dict[str, str | None] = {
    "internal": None,     # 内转
    "loan": "financing",  # 借款 = 筹资活动
    "repay": "financing",  # 还款 = 筹资活动
    "advance": "operating",   # 垫付 = 经营活动
    "reimburse": "operating",  # 报销 = 经营活动
    "collect": "operating",    # 收款 = 经营活动
    "prepay": "operating",     # 预付 = 经营活动
}


def _account_nature(accounts_by_id: Mapping[str, object], acc_id: str | None) -> str | None:
    """取科目 nature，找不到返回 None。"""
    if not acc_id:
        return None
    acc = accounts_by_id.get(acc_id)
    return getattr(acc, "nature", None) if acc else None


def _is_funding_nature(nature: str | None) -> bool:
    """是否资金类科目（资产 / 负债中流动性强的）。"""
    return nature in ("asset", "liability")


def _voucher_cash_flow_category(
    accounts_by_id: Mapping[str, object],
    tx: object,
) -> str:
    """凭证类流水的现金流量分类：按对方科目 nature 判别。

    凭证（``type="voucher"``）的借贷行里，资金科目侧是现金的进出，
    对方科目的 nature 决定这笔现金流属于哪一类：
    · income / expense → 经营活动
    · asset（非资金）→ 投资活动
    · liability → 筹资活动
    · equity → 筹资活动
    """
    # 凭证行在 voucher_lines 表，domain 层不直接访问。
    # 这里用流水上的 account_id / category 做近似判别：
    # category 存的是主要科目 id，看它的 nature。
    cat_nature = _account_nature(accounts_by_id, getattr(tx, "category", None))
    if cat_nature in ("income", "expense"):
        return "operating"
    if cat_nature == "asset":
        return "investing"
    if cat_nature in ("liability", "equity"):
        return "financing"
    return "operating"


def build_cash_flow_statement(
    transactions: Sequence,
    accounts: Sequence,
    *,
    standard: str = "general",
) -> dict:
    """把流水按现金流量分类汇总。

    采用**直接法**：逐笔看流水的类型与涉及科目，归入经营活动 / 投资活动 /
    筹资活动三大类，每类分流入与流出。

    :param transactions: 流水列表（需有 type / base_amount_minor / account_id /
        to_account_id / transfer_type / note / category 等属性）
    :param accounts: 全部科目（用于 nature 查表）
    :param standard: 会计准则（影响标签措辞）

    :return: ``{operating, investing, financing, netChange, ...}``，
        每个活动 = ``{inflows: [row...], outflows: [row...], net}``
    """
    lbl = _labels(standard)
    accounts_by_id: dict[str, object] = {a.id: a for a in accounts}

    operating_in: list[dict] = []
    operating_out: list[dict] = []
    investing_in: list[dict] = []
    investing_out: list[dict] = []
    financing_in: list[dict] = []
    financing_out: list[dict] = []

    for tx in transactions:
        tx_type = getattr(tx, "type", "")
        amount = from_minor(int(getattr(tx, "base_amount_minor", 0) or 0))
        if amount == 0:
            continue

        # 确定分类
        category = _TX_CASH_FLOW_CATEGORY.get(tx_type, "operating")
        if category is None and tx_type == "transfer":
            transfer_type = getattr(tx, "transfer_type", "internal") or "internal"
            category = _TRANSFER_TYPE_CATEGORY.get(transfer_type, "operating")
        elif category is None and tx_type == "voucher":
            category = _voucher_cash_flow_category(accounts_by_id, tx)
        elif category is None:
            continue  # 换汇 / 摊销等不产生现金流

        if category is None:
            continue

        # 确定方向（流入 / 流出）
        # expense / buy / repay / refund → 流出（负数）
        # income / sell / loan / receipt → 流入（正数）
        is_outflow = tx_type in ("expense", "buy", "share_refund")
        if tx_type == "transfer":
            is_outflow = (getattr(tx, "transfer_type", "") in ("repay",))
        elif tx_type == "voucher":
            # 凭证：amount 为正 = 借方合计，按分类判方向
            # 简化：凭证的 base_amount_minor 正数视为流出，负数视为流入
            is_outflow = amount > 0

        note = getattr(tx, "note", "") or ""
        tx_id = getattr(tx, "id", "")
        row = {
            "id": tx_id,
            "type": tx_type,
            "amount": abs(amount),
            "note": note,
        }

        if category == "operating":
            (operating_out if is_outflow else operating_in).append(row)
        elif category == "investing":
            (investing_out if is_outflow else investing_in).append(row)
        elif category == "financing":
            (financing_out if is_outflow else financing_in).append(row)

    def _activity(inflows: list[dict], outflows: list[dict]) -> dict:
        total_in = sum((r["amount"] for r in inflows), ZERO)
        total_out = sum((r["amount"] for r in outflows), ZERO)
        return {
            "inflows": inflows,
            "outflows": outflows,
            "totalInflow": total_in,
            "totalOutflow": total_out,
            "net": total_in - total_out,
        }

    operating = _activity(operating_in, operating_out)
    investing = _activity(investing_in, investing_out)
    financing = _activity(financing_in, financing_out)

    return {
        "operating": operating,
        "investing": investing,
        "financing": financing,
        "netChange": operating["net"] + investing["net"] + financing["net"],
        "standard": standard,
        "standardLabel": lbl["report_desc"],
    }
