# AI生成
"""交易类型的**唯一真相源**。

为什么需要这个文件
------------------
「交易类型」（``Transaction.type``）的语义原先散落在多处各自写一遍 ——
``domain/balances`` / ``domain/double_entry`` / ``domain/closing`` /
``domain/cost_basis`` / ``modules/personal/domain/analytics`` /
``modules/personal/domain/reconciliation`` / ``services/ledger`` /
``services/backup`` …… 2026-10-20 实测：全后端有 **47 处**把类型名当字符串
字面量比较（形如 ``tx.type == "expense"``）。新增或调整一个类型时漏改一处
**不报任何错**，只是账静默算错 —— 历史上踩过的两次是「结账后试算平衡表挂
消不掉的残额」与「导出再导入静默丢字段」。

本文件把「有哪些类型」与「每一型是什么」集中到一处，配套两条机器护栏
（``backend/tests/tx_types_test.py``）：

1. **词汇表互校**：:data:`USER_TX_TYPES` 必须与 ``schemas.contracts.TxType``
   的 ``Literal`` 逐字相同，且必须覆盖前端下拉的数据源
   （``modules/personal/domain/catalog.TRANSACTION_TYPES`` 与
   ``modules/enterprise/domain/catalog.TRANSACTION_TYPES`` 的 ``v`` 值）。
2. **不许再有字面量比较**：``backend/app`` 下除本文件与契约 ``Literal`` 的定义
   处外，不得出现 ``.type == "类型名"`` 这类比较 —— 一律引用本文件的常量或谓词。

语义是「事实」，消费方各取所需
------------------------------
同一个类型在不同口径下可以有不同的处理，**这不是分叉，是事实差异**。最典型的
一对是 ``share_release``：它在**损益口径**里是收入（:func:`is_income_pnl` 为真，
``analytics.summarize`` 与 ``closing`` 都要计入），但在**现金口径**里不是现金
流入（钱在 ``share_receipt`` 那天就到账了，见 :data:`CASH_INCOME_TYPES`）。
所以本文件只声明事实，由 ``analytics`` / ``closing`` / ``reconciliation`` /
``investment`` 各自挑用 —— **不要把一个口径的集合当成所有口径的答案**。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

# ------------------------------------------------------------------
# 一、类型名常量（全仓唯一的一份字面量）
# ------------------------------------------------------------------
#: 用户在流水表单里能手工建的类型（= ``schemas.contracts.TxType``）。
EXPENSE = "expense"
INCOME = "income"
TRANSFER = "transfer"
EXCHANGE = "exchange"
BUY = "buy"
SELL = "sell"

#: 收入分摊模块（``modules/income_share``）的**引擎生成**类型。
#:
#: 🚨 它们**刻意不进** :data:`USER_TX_TYPES`，也**刻意不进** ``schemas.TxType``：
#: 那一组是「用户在流水表单里能选的」，而这三型必须由分摊引擎按固定方向成对
#: 生成（借方腿恒为 ``account_id``）。留着它们不进白名单，用户在流水页就只能看、
#: 不能改 —— 要改就改分摊计划，账与计划才不会分叉。
SHARE_RECEIPT = "share_receipt"
SHARE_RELEASE = "share_release"
SHARE_REFUND = "share_refund"

#: 企业账本专属：借贷记账凭证（记账人直接指定 N 借 M 贷，损益从凭证行取）。
VOUCHER = "voucher"

#: **用户可建类型**（顺序即契约 ``Literal`` 与前端下拉的顺序）。
USER_TX_TYPES: tuple[str, ...] = (EXPENSE, INCOME, TRANSFER, EXCHANGE, BUY, SELL)

#: 引擎生成类型（不由用户手工创建）。
ENGINE_TX_TYPES: tuple[str, ...] = (SHARE_RECEIPT, SHARE_RELEASE, SHARE_REFUND)

#: 企业语境专属类型。
ENTERPRISE_TX_TYPES: tuple[str, ...] = (VOUCHER,)

#: 全部已知类型（``is_known`` 的判据、护栏的遍历对象）。
TX_TYPES: tuple[str, ...] = USER_TX_TYPES + ENGINE_TX_TYPES + ENTERPRISE_TX_TYPES

# ------------------------------------------------------------------
# 二、语义集合（每个口径一个集合，互不顶替）
# ------------------------------------------------------------------
#: 收入分摊三型。凡是要「这批 share_* 怎么处理」的分支都问它。
SHARE_TYPES: frozenset[str] = frozenset(ENGINE_TX_TYPES)

#: 只能由引擎生成的类型。
ENGINE_ONLY_TYPES: frozenset[str] = SHARE_TYPES

#: 证券买卖（有数量腿 qty_minor，成本结转走 ``domain/cost_basis``）。
SECURITY_TYPES: frozenset[str] = frozenset({BUY, SELL})

#: **损益口径**的收入类型。``share_release`` 是摊销确认的那条腿，它就是本期收入。
PNL_INCOME_TYPES: frozenset[str] = frozenset({INCOME, SHARE_RELEASE})

#: **损益口径**的支出类型。
PNL_EXPENSE_TYPES: frozenset[str] = frozenset({EXPENSE})

#: 改变本期损益的类型。
PNL_TYPES: frozenset[str] = PNL_INCOME_TYPES | PNL_EXPENSE_TYPES

#: **纯现金口径**的收入（钱当天到账）。``share_release`` 刻意不在其中 ——
#: 钱在 ``share_receipt`` 那天就进来了，摊销那天只是负债转收入。
CASH_INCOME_TYPES: frozenset[str] = frozenset({INCOME})

#: **纯现金口径**的支出。非现金费用（折旧计提）仍是 ``expense``、仍计入损益，
#: 但要按**流水 id**（而不是类型）排除，见 ``analytics.summarize`` 的 ``non_cash_ids``。
CASH_EXPENSE_TYPES: frozenset[str] = frozenset({EXPENSE})

#: 账户间资金移动的类型（转账 / 换汇 / 证券买卖对**资金账户**的影响同一族）。
FUND_MOVING_TYPES: frozenset[str] = frozenset({TRANSFER, EXCHANGE, BUY, SELL})


# ------------------------------------------------------------------
# 三、逐类型语义表（文档 + 护栏用；谓词从它派生）
# ------------------------------------------------------------------
@dataclass(frozen=True)
class TxSemantics:
    """一个交易类型的语义事实。

    字段是**事实**不是策略：``pnl_*`` 说明它是否进本期损益，
    ``cash_*`` 说明它是不是当天现金流。消费方按自己的口径挑字段。
    """

    name: str
    label: str
    user_facing: bool
    engine_only: bool
    security: bool
    pnl: str | None          # "income" / "expense" / None
    cash: str | None         # "in" / "out" / None
    note: str = ""


#: 逐类型事实表。**加一个类型必须在这里补一行**，否则 ``tx_types_test`` 报红。
TX_SEMANTICS: Mapping[str, TxSemantics] = {
    EXPENSE: TxSemantics(EXPENSE, "支出", True, False, False, "expense", "out",
                         "非现金费用（折旧）仍计入损益，只从纯现金口径按流水 id 排除"),
    INCOME: TxSemantics(INCOME, "收入", True, False, False, "income", "in"),
    TRANSFER: TxSemantics(TRANSFER, "转账", True, False, False, None, None,
                          "账户间资金移动，不进损益；区间汇总默认排除"),
    EXCHANGE: TxSemantics(EXCHANGE, "换汇", True, False, False, None, None,
                          "兑币损益记在 gl_fx 上，由 closing 单独取 exchange_gain_minor"),
    BUY: TxSemantics(BUY, "买入", True, False, True, None, None,
                     "转入证券账户的是**数量**（qty_minor）"),
    SELL: TxSemantics(SELL, "卖出", True, False, True, None, None,
                      "已实现损益 = 实收 − 结转成本，由 closing 按符号分进收入/支出桶"),
    SHARE_RECEIPT: TxSemantics(SHARE_RECEIPT, "分摊收款", False, True, False, None, None,
                               "资产与负债同增，不确认损益"),
    SHARE_RELEASE: TxSemantics(SHARE_RELEASE, "摊销确认收入", False, True, False, "income", None,
                               "是收入但不是现金流入（钱在 share_receipt 那天到账）"),
    SHARE_REFUND: TxSemantics(SHARE_REFUND, "分摊退款", False, True, False, None, None,
                              "冲销的是负债余额，不改变本期利润"),
    VOUCHER: TxSemantics(VOUCHER, "记账凭证", False, True, False, None, None,
                         "企业专属；损益从凭证行（voucher_lines）按科目 nature 取"),
}


# ------------------------------------------------------------------
# 四、谓词（消费方一律问这些，不再自己比较字面量）
# ------------------------------------------------------------------
def is_known(tx_type: str | None) -> bool:
    """是否是本文件登记过的类型（含引擎生成与企业专属）。"""
    return (tx_type or "") in TX_SEMANTICS


def is_user_facing(tx_type: str | None) -> bool:
    """是否用户可在表单里手工创建（= 契约 ``TxType`` 的取值域）。"""
    return (tx_type or "") in USER_TX_TYPES


def is_engine_only(tx_type: str | None) -> bool:
    """是否只能由引擎生成（用户手建会造出方向错乱的账）。"""
    return (tx_type or "") in ENGINE_ONLY_TYPES


def is_share(tx_type: str | None) -> bool:
    """是否是收入分摊的引擎生成类型。"""
    return (tx_type or "") in SHARE_TYPES


def is_security_trade(tx_type: str | None) -> bool:
    """是否是证券买卖（带数量腿）。"""
    return (tx_type or "") in SECURITY_TYPES


def is_income_pnl(tx_type: str | None) -> bool:
    """**损益口径**：这一笔是否计入收入（``share_release`` 算）。"""
    return (tx_type or "") in PNL_INCOME_TYPES


def is_expense_pnl(tx_type: str | None) -> bool:
    """**损益口径**：这一笔是否计入支出。"""
    return (tx_type or "") in PNL_EXPENSE_TYPES


def is_cash_income(tx_type: str | None) -> bool:
    """**纯现金口径**：这一笔是否是当天到账的收入（``share_release`` 不算）。"""
    return (tx_type or "") in CASH_INCOME_TYPES


def is_fund_moving(tx_type: str | None) -> bool:
    """是否账户间资金移动（转账 / 换汇 / 买卖）。"""
    return (tx_type or "") in FUND_MOVING_TYPES


__all__ = [
    "EXPENSE", "INCOME", "TRANSFER", "EXCHANGE", "BUY", "SELL",
    "SHARE_RECEIPT", "SHARE_RELEASE", "SHARE_REFUND", "VOUCHER",
    "USER_TX_TYPES", "ENGINE_TX_TYPES", "ENTERPRISE_TX_TYPES", "TX_TYPES",
    "SHARE_TYPES", "ENGINE_ONLY_TYPES", "SECURITY_TYPES",
    "PNL_INCOME_TYPES", "PNL_EXPENSE_TYPES", "PNL_TYPES",
    "CASH_INCOME_TYPES", "CASH_EXPENSE_TYPES", "FUND_MOVING_TYPES",
    "TX_SEMANTICS", "TxSemantics",
    "is_known", "is_user_facing", "is_engine_only", "is_share",
    "is_security_trade", "is_income_pnl", "is_expense_pnl",
    "is_cash_income", "is_fund_moving",
]