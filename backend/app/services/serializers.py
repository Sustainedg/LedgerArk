"""序列化层：ORM 对象 -> 前端既有数据结构（camelCase）。

之所以不直接用 Pydantic 的 ``model_dump``，是因为需要精确控制 JSON 形状：
字段名、金额的十进制表示、日期的 ``YYYY-MM-DD`` 格式，都要与迁移前
``app.js`` 里的对象字面量完全一致，这样前端渲染代码可以原样保留。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Mapping, Sequence

from ..db.models import (
    Account,
    AccountGroup,
    Currency,
    Installment,
    Party,
    PeriodClosing,
    Reconciliation,
    Setting,
    Tag,
    Transaction,
)
from ..domain.cost_basis import DEFAULT_METHOD as DEFAULT_COST_METHOD
from ..modules.personal.domain.installments import summary
from ..domain.money import from_micro, from_minor, from_qty_minor


def _num(value: Decimal | int | float | None) -> float:
    """统一转成 JSON 数字。金额保留两位、汇率保留六位，避免浮点长尾。"""
    if value is None:
        return 0.0
    return float(value)


def _day(value: dt.date | None) -> str | None:
    return value.strftime("%Y-%m-%d") if value else None


def _ts(value: dt.datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


# ------------------------------------------------------------------
# 币种 / 设置
# ------------------------------------------------------------------
def currency_out(row: Currency) -> dict:
    return {
        "code": row.code,
        "name": row.name,
        "symbol": row.symbol,
        "rate": _num(from_micro(row.rate_micro)),
        "kind": row.kind,
    }


def instrument_kind_out(row) -> dict:
    """「标的类型」目录的一行（``code`` / ``name`` / ``sort``）。

    只回这三个字段：``code`` 是给 ``Currency.kind`` 与 ``Transaction.kind`` 用的值，
    ``name`` 是界面上显示的中文名，``sort`` 决定下拉顺序。**不下发 usageCount** ——
    那是设置页列表要的展示数据，由路由层按需拼（与标签 / 交易对象同一写法）。
    """
    return {"code": row.code, "name": row.name, "sort": int(row.sort or 0)}


def settings_out(row: Setting) -> dict:
    return {
        "baseCurrency": row.base_currency,
        "theme": row.theme,
        "accent": row.accent,
        "settlementRateSource": row.settlement_rate_source,
        # 老库升级后这一列可能是 NULL（ALTER TABLE ADD COLUMN 不回填），
        # 兜底成默认值，免得前端下拉框显示空白
        "costMethod": row.cost_method or DEFAULT_COST_METHOD,
        "wallpaper": {
            "id": row.wallpaper_id,
            "custom": row.wallpaper_custom,
            "opacity": row.wallpaper_opacity,
            "blur": row.wallpaper_blur,
        },
    }


# ------------------------------------------------------------------
# 分组 / 账户 / 标签 / 对象
# ------------------------------------------------------------------
def group_out(row: AccountGroup) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "color": row.color,
        "sort": row.sort,
    }


def tree_of(accounts: Sequence) -> dict[str, tuple[int, bool]]:
    """一次性算出全表的 ``{id: (depth, hasChildren)}``。

    前端渲染折叠树 / 缩进下拉需要这两个值，但它们是**跨行推导**出来的，
    逐行算会退化成 O(n²)。这里先整体算好，再由调用方传给 :func:`account_out`。
    """
    from ..domain.hierarchy import children_map, depth_map

    children = children_map(accounts)
    depths = depth_map(accounts)
    return {
        a.id: (depths.get(a.id, 0), bool(children.get(a.id)))
        for a in accounts
    }


def account_out(row: Account, *, balance: Decimal | None = None,
                tree: Mapping[str, tuple[int, bool]] | None = None) -> dict:
    """科目 / 账户出口。

    ``parentId`` / ``sort`` / ``metaData`` 是科目树新带的三个键。
    ``depth`` / ``hasChildren`` 需要全表信息，由 :func:`tree_of` 算好后传入；
    不传就省略这两个键（前端据此退化成不缩进的平铺列表，不会崩）。
    """
    data = {
        "id": row.id,
        "name": row.name,
        "type": row.type,
        "nature": row.nature,
        "currency": row.currency,
        "groupId": row.group_id,
        "initialBalance": _num(from_minor(row.initial_balance_minor)),
        "icon": row.icon,
        "note": row.note,
        "archived": bool(row.archived),
        #: 系统自动科目（汇兑损益 / 期初权益 / 结转损益）：
        #: 只参与分录演算，不面向用户选择，前端据此把它挡在账户下拉之外
        "isSystem": bool(row.is_system),
        #: 科目树：父指针 + 同级排序 + 扩展元数据
        "parentId": row.parent_id,
        "sort": int(row.sort or 0),
        "metaData": row.meta_data if row.meta_data is not None else {},
        "cycleStartDay": row.cycle_start_day,
        "cycleEndDay": row.cycle_end_day,
    }
    if tree and row.id in tree:
        data["depth"], data["hasChildren"] = tree[row.id]
    if balance is not None:
        data["balance"] = _num(balance)
    return data


def tag_out(row: Tag) -> dict:
    return {"id": row.id, "name": row.name, "color": row.color}


def party_out(row: Party) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "tagIds": [t.id for t in row.tags],
    }


# ------------------------------------------------------------------
# 交易流水
# ------------------------------------------------------------------
def fund_account_id(row: Transaction) -> str | None:
    """买卖流水的**资金腿**账户 id（买入 = 转出方，卖出 = 转入方），其余类型为 ``None``。

    为什么要单独给这一个字段：买卖在库里是「资金腿 ↔ 持仓科目」两条腿，
    哪一条是 ``account_id`` 属于复式记账的实现细节（数量腿在 src 还是 dst），
    渲染层不该去猜 —— 猜错的表现是「卖出流水显示成从某个看不见的科目收钱」。
    """
    if row.type == "buy":
        return row.account_id
    if row.type == "sell":
        return row.to_account_id
    return None


def transaction_out(row: Transaction) -> dict:
    return {
        "id": row.id,
        "date": _day(row.date),
        "type": row.type,
        "accountId": row.account_id,
        "toAccountId": row.to_account_id,
        #: 买卖流水的资金腿；其余类型为 None
        "fundAccountId": fund_account_id(row),
        "amount": _num(from_minor(row.amount_minor)),
        "toAmount": _num(from_minor(row.to_amount_minor)),
        "currency": row.currency,
        "rate": _num(from_micro(row.rate_micro)),
        "baseAmount": _num(from_minor(row.base_amount_minor)),
        "qty": _num(from_qty_minor(row.qty_minor)),
        "price": _num(from_micro(row.price_micro)),
        #: 买卖流水的**标的代码**：用户在前端看到与选择的都是它。
        #: 承载数量与成本的那个持仓科目是后端自动维护的，不出现在前端任何列表里。
        "instrument": row.instrument or "",
        #: 这一笔动的**标的类型**（现金类变动恒为 currency）。
        #: 老库刚补列时可能是 NULL（``ALTER TABLE ADD COLUMN`` 不回填），
        #: 兜底成现金 —— 与 ``backfill_trade_instruments`` 的回填判据一致。
        "kind": row.kind or "currency",
        "category": row.category,
        "partyId": row.party_id,
        "tagIds": [t.id for t in row.tags],
        "note": row.note,
        "installmentId": row.installment_id,
        "periodIndex": row.period_index,
        # 逐笔核对标记：NULL = 未核对。对账页据此回显勾选状态，
        # 流水页也据此打「已核对」徽标 —— 所以放在通用出参里而不是单开一个函数。
        "reconciledAt": _ts(row.reconciled_at),
    }


def trash_transaction_out(row: Transaction) -> dict:
    """回收站里的流水：在常规字段之外多带一个删除时间。

    单独一个函数而不是给 ``transaction_out`` 加参数，是为了让「回收站」这个
    概念不渗进正常流水的出参 —— 正常流水永远不该带 ``deletedAt``，
    否则前端很难判断一个字段到底是「有值」还是「已删除」。
    """
    return {**transaction_out(row), "deletedAt": _ts(row.deleted_at)}


# ------------------------------------------------------------------
# 对账 / 分期
# ------------------------------------------------------------------
def reconciliation_out(row: Reconciliation) -> dict:
    return {
        "id": row.id,
        "accountId": row.account_id,
        "date": _day(row.date),
        "statementBalance": _num(from_minor(row.statement_balance_minor)),
        "systemBalance": _num(from_minor(row.system_balance_minor)),
        "diff": _num(from_minor(row.diff_minor)),
        "status": row.status,
        "note": row.note,
        "createdAt": _ts(row.created_at),
    }


def installment_out(row: Installment) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "partyId": row.party_id,
        "accountId": row.account_id,
        "totalAmount": _num(from_minor(row.total_amount_minor)),
        "currency": row.currency,
        "periods": row.periods,
        "paidPeriods": row.paid_periods,
        "startDate": _day(row.start_date),
        "interval": row.interval,
        "feeRate": _num(from_micro(row.fee_rate_micro)),
        "category": row.category,
        "tagIds": [t.id for t in row.tags],
        "note": row.note,
        "status": row.status,
    }


def installment_detail_out(row: Installment) -> dict:
    """分期计划 + 完整还款计划表 + 汇总。

    列表（``GET /api/installments``）与详情（``GET /api/installments/{id}``）
    共用这一个整形，避免「同一份数据在两个接口里长成两种形状」。
    """
    data = installment_out(row)
    info = summary(row)
    data["schedule"] = [
        {**srow, "dueDate": srow["dueDate"].isoformat()} for srow in info["rows"]
    ]
    data["summary"] = {
        key: (_num(value) if isinstance(value, Decimal) else value)
        for key, value in info.items() if key != "rows"
    }
    return data


def period_closing_out(row: PeriodClosing) -> dict:
    """已结账期间的原始记录。金额不在这里 —— 结转额由分录派生的计划算出
    （见 ``services/closing``），本函数只负责字段名与时间格式。"""
    return {
        "period": row.period,
        "note": row.note,
        "closedAt": _ts(row.created_at),
    }


# ------------------------------------------------------------------
# 聚合辅助
# ------------------------------------------------------------------
def decimal_payload(value):
    """递归把结构里的 Decimal 转成 float，便于直接进 JSON 响应。"""
    if isinstance(value, Decimal):
        return _num(value)
    if isinstance(value, dict):
        return {k: decimal_payload(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [decimal_payload(v) for v in value]
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


__all__ = [
    "account_out",
    "currency_out",
    "decimal_payload",
    "group_out",
    "installment_detail_out",
    "installment_out",
    "instrument_kind_out",
    "party_out",
    "period_closing_out",
    "reconciliation_out",
    "settings_out",
    "tag_out",
    "transaction_out",
    "trash_transaction_out",
]
