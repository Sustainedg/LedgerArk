# AI生成
"""负债管理页的往来聚合（纯函数，零 IO）。

口径（与用户确认过的两条决定）
--------------------------------
1. **只管我欠的**：一笔往来转账只有当**转出腿或转入腿落在负债类科目**
   （``nature == "liability"``，如「应付借款」）上时才进本页。借出 / 收款
   （应收方向，钱进了资产类科目）**不统计** —— 应收科目没有统一标记，
   识别方向要靠额外约定，留给后续双向往来模块。
2. **按交易对象归组**：还款在数据模型里不关联到具体某笔借款，按对象归组
   （借入合计 − 已还合计 = 当前欠款）口径最准，也最贴近「我欠谁多少钱」
   这个问题本身。

方向判据
--------
「方向」由账户摆位表达（与记一笔表单里那块「方向解读」同一套逻辑，
见 ``frontend/js/forms/tx-form.js::paintTTypeHint``）：

======================  ==================  =====================
账户摆位                 语义                对「我欠的」的影响
======================  ==================  =====================
转出腿 = 负债科目        借入 / 对方垫付      欠款 **+**（借入合计）
（钱从应付科目进银行）
转入腿 = 负债科目        还款 / 报销抵欠      欠款 **−**（已还合计）
（钱从银行流回应付科目）
======================  ==================  =====================

两条腿都是负债 / 都不是负债的摆位记不出方向明确的往来：前者出现在
「两个应付科目互转」这种记账错误里，后者是借出方向（本页不管）。
**宁可跳过也不猜**——猜错的欠款数字比少一行更糟。

金额口径
--------
外币流水按 ``base_amount_minor``（落库时按交易日结算汇率冻结）折算，
历史欠款不随汇率漂移；显示货币恒为本位币。软删除（回收站）的流水
由调用方（服务层）过滤，本模块只认传进来的序列。

``transfer_type`` 的角色
------------------------
本页统计**所有经过负债科目的往来转账**（借款 / 还款 / 垫付 / 报销 /
收款 / 预付六种类型都可能经过负债科目，例如「报销」把转出腿放在应付
科目上 = 报销款抵掉欠款）。``transfer_type`` 只作为**明细行的标签**
原样下发，不参与方向判断 —— 方向由账户性质决定，不由用户选的词汇
决定（选错类型不影响欠款数字，这正是「方向由摆位表达」的纪律）。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal

from ....domain.balances import is_liability_nature
from ....domain.money import from_minor

#: 「借入方向」的判据：转出腿（account_id）挂在负债科目上。
#: 服务层注入 ``liability_ids``（负债科目 id 集合），本模块保持零 IO。


def _signed_minor(tx, liability_ids: frozenset[str]) -> int | None:
    """这一笔往来转账对「我欠的」的**有符号**贡献（最小单位，本位币）。

    * 转出腿是负债科目 ⇒ +base_amount（借入，欠款增加）；
    * 转入腿是负债科目 ⇒ −base_amount（还款，欠款减少）；
    * 两条腿都是 / 都不是负债 ⇒ ``None``（方向不明，调用方跳过）。

    币种不同的摆位（如「美元应付科目 → 人民币银行」）按落库时冻结的
    ``base_amount_minor`` 折算，两腿本位币必然相等（同币种转账的约定 +
    跨币种走兑币），不需要再动汇率。
    """
    from_liab = tx.account_id in liability_ids
    to_liab = tx.to_account_id in liability_ids
    base = int(tx.base_amount_minor or 0)
    if from_liab and not to_liab:
        return base
    if to_liab and not from_liab:
        return -base
    return None


def group_by_party(
    transactions: Sequence,
    liability_ids: frozenset[str],
    *,
    party_name_of: Callable[[str | None], str] = lambda pid: pid or "",
    party_kind_of: Callable[[str | None], str] = lambda pid: "",
) -> list[dict]:
    """把往来转账聚成「每个交易对象一行」的负债读模型。

    :param transactions: **已经过滤好**的流水候选（本函数只再按方向判据筛，
        不查库、不看软删除 —— 那些是服务层的事）。
    :param liability_ids: 负债类叶子科目的 id 集合（服务层算好注入）。
    :param party_name_of / party_kind_of: 交易对象 id → 名称 / 类别的查表回调。
        用回调而不是传整张表，是为了让本模块对「对象存在哪、怎么查」零假设。

    :returns: 按**当前欠款降序**排列的行，每行::

            {
              "partyId": "p_x", "partyName": "张三", "partyKind": "个人",
              "borrowed": Decimal, "repaid": Decimal,   # 本位币
              "outstanding": Decimal,                   # borrowed - repaid
              "txCount": int, "lastDate": date | None,
            }

    顺序即展示顺序：欠得最多的排最前 —— 这页要回答的第一个问题就是
    「我现在最欠谁」。欠款为零（已还清）的对象排在最后但仍列出：
    「还清了」本身是有效信息，藏着只会让人怀疑数字少了。
    """
    rows: dict[str, dict] = {}

    def _row(pid: str) -> dict:
        if pid not in rows:
            rows[pid] = {
                "partyId": pid,
                "partyName": party_name_of(pid),
                "partyKind": party_kind_of(pid),
                "borrowed": Decimal("0"),
                "repaid": Decimal("0"),
                "txCount": 0,
                "lastDate": None,
            }
        return rows[pid]

    for tx in transactions:
        signed = _signed_minor(tx, liability_ids)
        if signed is None or not tx.party_id:
            continue
        row = _row(tx.party_id)
        amount = Decimal(from_minor(abs(signed)))
        if signed > 0:
            row["borrowed"] += amount
        else:
            row["repaid"] += amount
        row["txCount"] += 1
        if row["lastDate"] is None or tx.date > row["lastDate"]:
            row["lastDate"] = tx.date

    result = list(rows.values())
    for row in result:
        row["outstanding"] = row["borrowed"] - row["repaid"]
    # 欠款降序，其次按最近往来日期降序（同为 0 时「最近还有来往的」更值得看）
    result.sort(key=lambda r: (r["outstanding"], r["lastDate"] or dt_date_min()), reverse=True)
    return result


def dt_date_min():
    """排序兜底用的最小日期（避免 import 期建 date 对象的零头开销）。"""
    import datetime as dt

    return dt.date.min


def transactions_of_party(
    transactions: Sequence,
    party_id: str,
    liability_ids: frozenset[str],
) -> list[dict]:
    """某个交易对象的往来明细行（按日期降序）。

    与 :func:`group_by_party` 同一套方向判据；返回原始行 + 方向标签，
    供「点开一张卡看逐笔」的懒加载明细用。不在聚合里一并返回是为了
    让列表页的载荷与对象数成正比、而不是与流水数成正比。
    """
    items: list[dict] = []
    for tx in transactions:
        signed = _signed_minor(tx, liability_ids)
        if signed is None or tx.party_id != party_id:
            continue
        items.append({
            "id": tx.id,
            "date": tx.date,
            "transferType": getattr(tx, "transfer_type", None) or "internal",
            # 方向是**算出来的**（按账户摆位），不是照抄用户选的类型词
            "direction": "borrow" if signed > 0 else "repay",
            "amount": Decimal(from_minor(abs(signed))),
            "accountId": tx.account_id,
            "toAccountId": tx.to_account_id,
            "note": tx.note or "",
        })
    items.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return items


def totals(rows: Sequence[Mapping]) -> dict:
    """列表页顶部的三个汇总数：总欠款 / 累计借入 / 累计已还。

    独立成函数（而不是在 group_by_party 里顺手算）是因为它是**行的函数**：
    前端翻页 / 筛选后想重算汇总时，同一套口径拿行就能重算。
    """
    borrowed = sum((r["borrowed"] for r in rows), Decimal("0"))
    repaid = sum((r["repaid"] for r in rows), Decimal("0"))
    return {
        "outstanding": borrowed - repaid,
        "borrowed": borrowed,
        "repaid": repaid,
        "partyCount": len(rows),
    }
