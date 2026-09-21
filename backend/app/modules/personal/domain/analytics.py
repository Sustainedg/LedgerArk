"""统计聚合。

原先这些计算全部在前端完成（``renderMonthlyBars`` / ``renderCategoryDonut`` /
``renderHBars`` / ``renderAccountStructure`` / ``renderCurrencyDistribution``）。
按「业务逻辑全量下沉」的要求，统一收拢到后端，前端只负责把返回的数组画成图。
"""
from __future__ import annotations

import datetime as dt
from collections import OrderedDict
from decimal import Decimal
from typing import Mapping, Sequence

from ....domain.balances import (
    EXPENSE,
    INCOME,
    TRANSFER,
    WORTH_NATURES,
    is_holding_account,
    is_liability_nature,
)
from ....domain.cycles import make_date
from ....domain.money import convert, from_minor, round2

ZERO = Decimal("0")

#: 分类环形图的配色
CHART_PALETTE = ["#4f6ef7", "#22a06b", "#e04a4a", "#d98520", "#a259e6", "#1b9ddb"]


def base_amount(minor: int | None, rate_micro: int) -> Decimal:
    """最小单位金额 -> 基准币种金额。"""
    return convert(from_minor(minor), rate_micro)


def month_key(value: dt.date) -> str:
    return f"{value.year:04d}-{value.month:02d}"


def month_label(value: dt.date) -> str:
    return f"{value.month}月"


def shift_month(value: dt.date, months: int) -> dt.date:
    """按整月推进，日号归一到 1（月度序列用）。"""
    return make_date(value.year, value.month - 1 + months, 1)


# ------------------------------------------------------------------
# 基础收支汇总
# ------------------------------------------------------------------
def summarize(
    transactions: Sequence,
    rate_micro: Mapping[str, int],
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    exclude_transfer: bool = True,
    fx_gain: Decimal = ZERO,
    fx_loss: Decimal = ZERO,
    invest_gain: Decimal = ZERO,
    invest_loss: Decimal = ZERO,
    non_cash_ids: set[str] | None = None,
) -> dict:
    """区间收支汇总。

    :param fx_gain: 区间内的已实现汇兑收益（正数），计入 ``income``
    :param fx_loss: 区间内的已实现汇兑损失（正数），计入 ``expense``
    :param invest_gain: 区间内的**已实现投资损益**（正数 = 赚），计入 ``income``
    :param invest_loss: 区间内的已实现投资损失（正数），计入 ``expense``
    :param non_cash_ids: 非现金费用流水的 id 集合（折旧计提）。
        这些流水仍是 ``expense``，计入 ``expense`` 以维持恒等式，
        但从 ``expenseExFx``（纯现金口径）中排除。

    汇兑损益与投资损益都是损益类科目而不是现金流，但``净资产``会把外币余额按中间价、
    证券余额按当前单价重估，不把它们计入收支的话，「支出合计」与「净资产变化」永远
    对不上。因此这里的 ``income`` / ``expense`` **含**这三项，
    同时单列 ``fxGain`` / ``fxLoss`` / ``fxNet`` 与 ``investGain`` / ``investLoss`` /
    ``investNet``，以及只含纯收支的 ``incomeExFx`` / ``expenseExFx``，
    供界面同时展示两个口径。恒等式：
    ``Δ净资产 = (收入 − 支出) + 汇兑损益 + 已实现投资损益``。
    """
    rows = [
        t for t in transactions
        if (not exclude_transfer or t.type != TRANSFER)
        and (date_from is None or t.date >= date_from)
        and (date_to is None or t.date <= date_to)
    ]

    non_cash_set = non_cash_ids or set()

    day_income = ZERO
    day_expense = ZERO
    cash_income = ZERO
    cash_expense = ZERO
    income_count = 0
    expense_count = 0

    for tx in rows:
        amount = base_amount(tx.amount_minor, rate_micro.get(tx.currency, 1_000_000))
        if tx.type == INCOME:
            day_income += amount
            cash_income += amount
            income_count += 1
        elif tx.type == EXPENSE:
            day_expense += amount
            expense_count += 1
            if tx.id not in non_cash_set:
                cash_expense += amount

    income = day_income + fx_gain + invest_gain
    expense = day_expense + fx_loss + invest_loss

    days = _range_days(date_from, date_to, rows)
    return {
        "income": round2(income),
        "expense": round2(expense),
        "net": round2(income - expense),
        "incomeCount": income_count,
        "expenseCount": expense_count,
        "txCount": len(rows),
        "fxGain": round2(fx_gain),
        "fxLoss": round2(fx_loss),
        "fxNet": round2(fx_gain - fx_loss),
        "investGain": round2(invest_gain),
        "investLoss": round2(invest_loss),
        "investNet": round2(invest_gain - invest_loss),
        "incomeExFx": round2(cash_income),
        "expenseExFx": round2(cash_expense),
        "days": days,
        "dailyAvgExpense": round2(expense / max(1, days)),
        "dateFrom": date_from.isoformat() if date_from else None,
        "dateTo": date_to.isoformat() if date_to else None,
    }


def _range_days(date_from: dt.date | None, date_to: dt.date | None,
                rows: Sequence) -> int:
    start = date_from
    if start is None and rows:
        start = min(t.date for t in rows)
    end = date_to or dt.date.today()
    if start is None or end < start:
        return 1
    return max(1, (end - start).days + 1)


# ------------------------------------------------------------------
# 趋势 / 构成
# ------------------------------------------------------------------
def monthly_trend(
    transactions: Sequence,
    rate_micro: Mapping[str, int],
    *,
    months: int | None = None,
    ref_date: dt.date | None = None,
) -> list[dict]:
    """按月聚合收入 / 支出。

    :param months: 指定则固定输出最近 N 个自然月（含当月），否则按数据实际月份输出
    """
    buckets: OrderedDict[str, dict] = OrderedDict()

    if months:
        ref = ref_date or dt.date.today()
        for offset in range(months - 1, -1, -1):
            anchor = shift_month(ref, -offset)
            key = month_key(anchor)
            buckets[key] = {"ym": key, "label": month_label(anchor), "inc": ZERO, "exp": ZERO}

    for tx in transactions:
        if tx.type == TRANSFER:
            continue
        key = month_key(tx.date)
        if months and key not in buckets:
            continue
        bucket = buckets.setdefault(
            key, {"ym": key, "label": month_label(tx.date), "inc": ZERO, "exp": ZERO}
        )
        amount = base_amount(tx.amount_minor, rate_micro.get(tx.currency, 1_000_000))
        if tx.type == INCOME:
            bucket["inc"] += amount
        elif tx.type == EXPENSE:
            bucket["exp"] += amount

    ordered = buckets if months else OrderedDict(sorted(buckets.items()))
    result = []
    for bucket in ordered.values():
        result.append({
            "ym": bucket["ym"],
            "label": bucket["label"],
            "income": round2(bucket["inc"]),
            "expense": round2(bucket["exp"]),
            "net": round2(bucket["inc"] - bucket["exp"]),
        })
    return result


def category_breakdown(
    transactions: Sequence,
    rate_micro: Mapping[str, int],
    *,
    kind: str = "expense",
    top: int | None = 6,
) -> dict:
    """分类构成（含「其他」兜底）。"""
    target = INCOME if kind == "income" else EXPENSE
    totals: dict[str, Decimal] = {}
    total = ZERO

    for tx in transactions:
        if tx.type != target:
            continue
        amount = base_amount(tx.amount_minor, rate_micro.get(tx.currency, 1_000_000))
        totals[tx.category or "other"] = totals.get(tx.category or "other", ZERO) + amount
        total += amount

    entries = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    segments = [
        {"key": key, "amount": round2(value),
         "percent": round2(value / total * 100) if total else ZERO,
         "colorIndex": idx}
        for idx, (key, value) in enumerate(entries)
    ]

    if top and len(segments) > top:
        head = segments[:top]
        rest = sum((s["amount"] for s in segments[top:]), ZERO)
        segments = head + [{
            "key": "__other__",
            "amount": round2(rest),
            "percent": round2(rest / total * 100) if total else ZERO,
            "colorIndex": top,
        }]

    for seg in segments:
        seg["color"] = CHART_PALETTE[seg["colorIndex"] % len(CHART_PALETTE)]

    return {"total": round2(total), "segments": segments}


def ranked_breakdown(
    transactions: Sequence,
    rate_micro: Mapping[str, int],
    resolve,
    *,
    kind: str = "expense",
    limit: int = 10,
) -> list[dict]:
    """按标签 / 交易对象等维度做排行（``resolve`` 把交易映射为若干条目）。"""
    target = INCOME if kind == "income" else EXPENSE
    totals: dict[str, dict] = {}

    for tx in transactions:
        if tx.type != target:
            continue
        amount = base_amount(tx.amount_minor, rate_micro.get(tx.currency, 1_000_000))
        for item in resolve(tx):
            key = item["id"]
            entry = totals.setdefault(key, {
                "id": key,
                "name": item.get("name", key),
                "color": item.get("color") or "#4f6ef7",
                "amount": ZERO,
            })
            entry["amount"] += amount

    rows = [r for r in totals.values() if r["amount"] > 0]
    rows.sort(key=lambda r: r["amount"], reverse=True)
    rows = rows[:limit]

    top_amount = rows[0]["amount"] if rows else ZERO
    for row in rows:
        row["amount"] = round2(row["amount"])
        row["percent"] = round2(row["amount"] / top_amount * 100) if top_amount else ZERO
    return rows


# ------------------------------------------------------------------
# 账户结构 / 币种分布
# ------------------------------------------------------------------
def _worth_leaves(accounts: Sequence) -> list:
    """统计页的取数集合：**未归档、非系统、资产 / 负债类、且必须是叶子**。

    五条一起过滤，少任何一条都会让结构图悄悄错（而且不报错）：

    * 剔 system —— 它们是分录对手方，不是用户持有的资产；
    * 剔 income / expense / equity —— 「分类 = 账户」之后，分类科目也有余额了，
      不剔会把结构图和结余 Cockpit 图撑爆，并且和净资产口径打架；
    * 剔非叶子 —— 树模型特有：``资产 → 流动资产 → 招行`` 这条链上的每一层
      都带着同一笔钱，全算进来就是重复计数；
    * 剔**标的持仓科目** —— 它们是后端按标的自动维护的（``meta_data.holding``），
      用户在账户页看不到也管不着。留着会让结构图/币种分布凭空多出
      「600519 / 未分组」这种条目，而账户页里根本没有这个账户。
      注意这与净资产不同：净资产**必须**算上持仓科目，那才是用户的资产。
    """
    from ....domain.hierarchy import leaf_ids

    leaves = leaf_ids(accounts)
    return [
        a for a in accounts
        if not a.archived
        and not getattr(a, "is_system", False)
        and (a.nature or "") in WORTH_NATURES
        and a.id in leaves
        and not is_holding_account(a)
    ]


def group_structure(
    accounts: Sequence,
    groups: Sequence,
    balances_minor: Mapping[str, int],
    rate_micro: Mapping[str, int],
) -> list[dict]:
    """按分组汇总账户余额（只计未归档账户）。"""
    rows: list[dict] = []
    for group in sorted(groups, key=lambda g: g.sort):
        members = [a for a in _worth_leaves(accounts) if a.group_id == group.id]
        if not members:
            continue
        total = sum(
            (base_amount(balances_minor.get(a.id, 0), rate_micro.get(a.currency, 1_000_000))
             for a in members),
            ZERO,
        )
        rows.append({
            "groupId": group.id,
            "name": group.name,
            "color": group.color,
            "accountCount": len(members),
            "amount": round2(total),
        })

    ungrouped = [a for a in _worth_leaves(accounts) if not a.group_id]
    if ungrouped:
        total = sum(
            (base_amount(balances_minor.get(a.id, 0), rate_micro.get(a.currency, 1_000_000))
             for a in ungrouped),
            ZERO,
        )
        rows.append({
            "groupId": "",
            "name": "未分组",
            "color": "#737b95",
            "accountCount": len(ungrouped),
            "amount": round2(total),
        })

    peak = max((abs(r["amount"]) for r in rows), default=ZERO) or Decimal("1")
    for row in rows:
        row["percent"] = round2(abs(row["amount"]) / peak * 100)
    return rows


def currency_distribution(
    accounts: Sequence,
    balances_minor: Mapping[str, int],
    rate_micro: Mapping[str, int],
) -> list[dict]:
    """按币种汇总（取绝对值，体现暴露规模）。"""
    totals: dict[str, Decimal] = {}
    for acc in _worth_leaves(accounts):
        amount = base_amount(balances_minor.get(acc.id, 0), rate_micro.get(acc.currency, 1_000_000))
        totals[acc.currency] = totals.get(acc.currency, ZERO) + abs(amount)

    entries = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    peak = entries[0][1] if entries else Decimal("1")
    return [
        {
            "currency": code,
            "amount": round2(value),
            "percent": round2(value / peak * 100) if peak else ZERO,
        }
        for code, value in entries
    ]


def account_structure(
    accounts: Sequence,
    balances_minor: Mapping[str, int],
    rate_micro: Mapping[str, int],
) -> list[dict]:
    """账户级别余额（只计未归档的资产 / 负债叶子账户），用于统计页。"""
    rows = []
    for acc in _worth_leaves(accounts):
        amount = -from_minor(balances_minor.get(acc.id, 0)) if is_liability_nature(acc.nature) \
            else from_minor(balances_minor.get(acc.id, 0))
        rows.append({
            "accountId": acc.id,
            "name": acc.name,
            "type": acc.type,
            "nature": acc.nature,
            "currency": acc.currency,
            "groupId": acc.group_id,
            "isLiability": is_liability_nature(acc.nature),
            "balance": from_minor(balances_minor.get(acc.id, 0)),
            "balanceBase": round2(
                base_amount(balances_minor.get(acc.id, 0), rate_micro.get(acc.currency, 1_000_000))
            ),
        })
    rows.sort(key=lambda r: abs(r["balanceBase"]), reverse=True)
    return rows