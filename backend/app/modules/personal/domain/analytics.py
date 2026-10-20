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
    SHARE_RELEASE,
    TRANSFER,
    is_liability_nature,
    worth_leaves,
)
from ....domain.cycles import month_key, month_label, shift_month
from ....domain.money import convert, from_minor, round2
from ....domain.tx_types import is_income_pnl

ZERO = Decimal("0")


def _is_income(tx) -> bool:
    """这一笔是否计入**收入**。

    口径与 :func:`summarize` 一致：收入分摊的「摊销确认收入」腿（``share_release``）
    是收入，普通 ``income`` 也是。三处（区间汇总 / 月度柱状 / 分类构成）都问这个函数，
    免得某一处漏了 —— 漏掉的表现是「月柱有收入、分类环形图里却没有这笔」。

    判据本身已收敛到 :func:`app.domain.tx_types.is_income_pnl`（2026-10-20），
    这里只把「本模块的收入口径 = 损益口径的收入」这件事记下来。
    """
    return is_income_pnl(tx.type)

#: 分类环形图的配色
CHART_PALETTE = ["#4f6ef7", "#22a06b", "#e04a4a", "#d98520", "#a259e6", "#1b9ddb"]


def base_amount(minor: int | None, rate_micro: int) -> Decimal:
    """最小单位金额 -> 基准币种金额。"""
    return convert(from_minor(minor), rate_micro)


#: ``month_key`` / ``month_label`` / ``shift_month`` 已下沉到
#: ``domain/cycles.py``（2026-09-30）—— 净资产月度序列（``services/balances``）也要用，
#: 而核心层不许 import 本模块。这里只做 re-export，调用点一处都不用改。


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
        if tx.type == INCOME or tx.type == SHARE_RELEASE:
            # 收入分摊的「摊销确认收入」腿**就是收入**（损益口径），必须计入 ——
            # 不计的话「收入合计」与净资产变化永远对不上。
            day_income += amount
            income_count += 1
            # 但它**不是现金流入**：钱在收款那天就进账户了，那是 share_receipt。
            # 所以只加 day_income，不加 cash_income（纯现金口径 `incomeExFx`）。
            # 这一条正是本项目那条恒等式
            #「Δ净资产 =（收入 − 支出）+ 汇兑损益 + 已实现投资损益」成立的原因：
            # 收款时净资产没变（资产与负债同增），摊销时净资产 +100（负债减少）。
            #
            # 🚨 普通 income 那一支**必须仍然加 cash_income** —— 它是「钱当天到账」
            # 的收入，正是纯现金口径要的东西。漏加会让 incomeExFx 恒为 0，
            # 而界面上「收入合计」与「纯现金收入」两个数就此永久对不上
            # （smoke_test 的「汇兑收益已并入收入合计」就是钉这一条的）。
            if tx.type == INCOME:
                cash_income += amount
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
        if tx.type == INCOME or tx.type == SHARE_RELEASE:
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
        if not (_is_income(tx) if target == INCOME else tx.type == EXPENSE):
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
        if not (_is_income(tx) if target == INCOME else tx.type == EXPENSE):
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
#: ``_worth_leaves`` 已下沉为 ``domain/balances.worth_leaves``（2026-09-30）——
#: 分析报表的资产构成也要用它（那里 ``include_holdings=True``，
#: 「资产构成」必须算上股票/基金，而「账户结构」必须剔），
#: 但核心层不许 import 本模块。下面的调用点已改为直接调核心出口。


def group_structure(
    accounts: Sequence,
    groups: Sequence,
    balances_minor: Mapping[str, int],
    rate_micro: Mapping[str, int],
) -> list[dict]:
    """按分组汇总账户余额（只计未归档账户）。"""
    rows: list[dict] = []
    for group in sorted(groups, key=lambda g: g.sort):
        members = [a for a in worth_leaves(accounts) if a.group_id == group.id]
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

    ungrouped = [a for a in worth_leaves(accounts) if not a.group_id]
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
    for acc in worth_leaves(accounts):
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
    for acc in worth_leaves(accounts):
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