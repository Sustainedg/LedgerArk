"""收入分摊的**共享**服务件：「真相源 = 流水」那几个函数。

为什么单独一个文件
------------------
读模型（:mod:`.state`）与写操作（:mod:`.plans`）都必须用**同一套**判据回答
「哪几期已执行」「这个计划的流水有哪些」。判据一旦有两份，症状是列表页说
「已执行 3 期」、详情页说「已执行 2 期」—— 而且两边都不报错。

所以这些函数被刻意放在两者都 import 的地方，而不是谁需要谁自己写一遍。

核心不变式
----------
**「哪几期已执行」只从** ``transactions`` **反查，表里不存这个状态。**

存一个 ``executed_count`` 当真相源，等于给「计划说摊了 5 期、流水只有 4 条」
这种不一致留了一个发生的地方；而它唯一的用途（汇总已确认收入）本来就能
从流水算出来。``plan.status`` 是个例外 —— 它在每次执行之后**由反查结果写回**，
所以它永远与实际一致（见 ``plans.execute_period``）。

三笔分录与它们的类型
--------------------
本模块**从不直接写** ``journal_entries``。凭证是 ``transactions`` 的全量派生物
（``services/journaling.rebuild_journal``），所以写操作一律是
「写一条流水 → 全量重建分录」：

====================  =========================  =========================
类型                    借方腿（account_id）          贷方腿（to_account_id）
====================  =========================  =========================
``share_receipt``     资金账户（收款）              合同负债
``share_release``     合同负债（履约义务减少）      收入科目
``share_refund``      合同负债（义务清零）          资金账户（退款）
====================  =========================  =========================

**借方腿恒为** ``account_id`` —— 与 ``transfer`` 相反，这是本模块唯一需要
背下来的约定，因此只写在 :func:`write_tx` 一处。

绕开凭证直接写 journal 是不行的：``rebuild_journal`` 每次写操作都先
``clear_lines()`` 把分录删干净再重建，任何不经 ``transactions`` 直接插的凭证
都会被下一次任意写操作悄悄抹掉，且**不报错**。
"""
from __future__ import annotations

import datetime as dt

from ....domain.balances import SHARE_RECEIPT, SHARE_REFUND, SHARE_RELEASE
from ....domain.catalog import NATURES
from ....domain.double_entry import base_minor
from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import closing as closing_service
from ....services import journal as journal_service
from ..domain import amortization as A

#: 分摊计划的三个状态（与 ``models.IncomeShare.status`` 的取值对齐）。
ACTIVE = "active"
DONE = "done"
TERMINATED = "terminated"

#: 本模块支持的周期 → 中文名。刻意只列三种：合同按「月 / 双周 / 季」摊销是
#: 真实存在的业务形态，而 ``domain/plans`` 里还有 weekly / yearly ——
#: 那是给还款 / 折旧用的。列在这里而不是前端，是为了让前端**不必**判断哪些
#: interval 可选（那份判断迟早会在两处漂移）。
INTERVAL_LABELS = {
    "monthly": "按月",
    "biweekly": "按双周",
    "quarterly": "按季",
}


def nature_label(nature: str) -> str:
    """性质 → 中文名（只用于错误提示，取值表来自 ``domain.catalog.NATURES``）。"""
    for item in NATURES:
        if item["v"] == nature:
            return str(item["lbl"])
    return nature or "未知"


def rebuild_journal(repos: Repositories, scope=None) -> dict | None:
    """重算分录。

    转发核心层 ``services.plans.rebuild_journal`` 而不是直接 import
    ``services.journaling``：分录重建全项目**只有一份**，且是所有计划类模块
    （recurring / installment）共用的那一份。让本模块也走同一个转发点，
    「凭证永远等于流水」这条不变式才不会因为多了一条旁路而破。
    """
    from ....services.plans import rebuild_journal as _rebuild

    return _rebuild(repos, scope)


# ------------------------------------------------------------------
# 真相源：流水
# ------------------------------------------------------------------
def plan_txs(repos: Repositories, plan_id: str) -> list:
    """本计划的全部流水（收款 / 摊销 / 退款），未软删除。"""
    from sqlalchemy import select

    model = repos.transactions.model
    rows = repos.session.execute(
        select(model).where(
            model.income_share_id == plan_id,
            model.deleted_at.is_(None),
        )
    ).scalars().all()
    return list(rows)


def executed_indexes(txs) -> set[int]:
    """已执行期号集合。

    **只认** ``share_release``：收款不是「执行了一期」，退款也不是 ——
    把它们算进期号会让「已执行 1/12 期」在刚建计划时就成立。
    """
    return {
        int(tx.period_index)
        for tx in txs
        if tx.type == SHARE_RELEASE and tx.period_index is not None
    }


def refunded_minor(txs) -> int:
    """已退金额（按**本位币**累计，与退款流水落库的币种一致）。"""
    return sum(
        int(tx.base_amount_minor or 0) for tx in txs if tx.type == SHARE_REFUND
    )


def schedule_of(plan) -> list[dict]:
    """计划的排期表（全模块唯一的排期出口）。"""
    return A.build_schedule(
        plan.total_amount_minor, plan.periods, plan.start_date, plan.interval
    )


def progress_of(plan, txs) -> dict:
    """计划的进度汇总（已确认 / 未确认 / 剩余负债 / 下期）。

    读模型与写操作都用它算「还剩多少」—— 终止时的退款金额也取自这里，
    所以「界面上显示的剩余负债」与「实际退出去的金额」不可能不一致。

    🚨 这里额外给出 ``outstandingMinor`` = **真实剩余合同负债**
    = 总额 − 已摊销 − 已退款。

    为什么要减掉退款：``A.summary`` 给的 ``liabilityMinor`` 只减了摊销，
    那是「还有多少期没摊」。终止退款之后账上的合同负债已经归零了，
    若仍把 ``liabilityMinor`` 当「合同负债余额」显示，界面上会挂着
    1100 元负债、试算平衡表里那个科目却是 0 —— 两个数对不上，且都不报错。

    所以「合同负债余额」一律取 ``outstanding``；「还有多少期没摊」另有
    ``pendingMinor`` 表达（它不受退款影响，终止后该值已无意义但不影响取数）。
    """
    stat = A.summary(
        plan.total_amount_minor, schedule_of(plan), executed_indexes(txs)
    )
    stat["outstandingMinor"] = (
        int(stat["liabilityMinor"]) - refunded_minor(txs)
    )
    return stat


def require_plan(repos: Repositories, plan_id: str):
    return repos.income_shares.get_or_404(plan_id, "收入分摊计划")


# ------------------------------------------------------------------
# 写流水（两笔分录的唯一出口）
# ------------------------------------------------------------------
def write_tx(
    repos: Repositories,
    *,
    tx_type: str,
    date: dt.date,
    amount_minor: int,
    currency: str,
    rate_micro: int,
    debit_account_id: str,
    credit_account_id: str,
    category: str,
    plan,
    note: str,
    period_index: int | None = None,
) -> str:
    """按「借 ``debit_account_id`` / 贷 ``credit_account_id``」写一条流水。

    本模块所有写操作都收敛到这一个函数 —— 方向约定只在这里出现一次。三个
    调用点各写一遍，迟早有一个把借贷写反；而写反的后果不是凭证不平
    （两腿照样一借一贷），只是合同负债余额反号。

    封存守卫也收在这里：它是本模块唯一写流水的出口，新增的收款 / 摊销 /
    退款路径只要走 ``write_tx`` 就不可能绕过已结账期间。
    """
    closing_service.assert_period_open(repos, date)
    tx = repos.transactions.create({
        "date": date,
        "type": tx_type,
        # 🚨 方向约定：借方腿恒为 account_id（与 transfer 相反）
        "account_id": debit_account_id,
        "to_account_id": credit_account_id,
        "amount_minor": int(amount_minor),
        "currency": currency,
        "rate_micro": int(rate_micro),
        "base_amount_minor": base_minor(int(amount_minor), int(rate_micro)),
        "category": category,
        "party_id": plan.party_id,
        "note": note,
        "income_share_id": plan.id,
        "period_index": period_index,
    })
    return tx.id


def write_receipt(repos: Repositories, plan) -> str:
    """收款：借 资金账户 / 贷 合同负债（**不确认任何损益**）。

    ``category`` 记**合同负债**科目 —— 收款不确认损益，它的分类就是那笔负债；
    摊销那条流水才记收入科目。
    """
    from ....services import fx as fx_service

    return write_tx(
        repos,
        tx_type=SHARE_RECEIPT,
        date=plan.received_at,
        amount_minor=plan.total_amount_minor,
        currency=plan.currency,
        rate_micro=fx_service.resolve_settlement_rate(
            repos, plan.currency, plan.received_at
        ),
        debit_account_id=plan.account_id,
        credit_account_id=plan.liability_account_id,
        category=plan.liability_account_id,
        plan=plan,
        note=f"{plan.name} · 收款挂账",
    )


def write_release(
    repos: Repositories, plan, period: int, amount_minor: int, book_date: dt.date
) -> str:
    """按期摊销：借 合同负债 / 贷 收入科目（**这一步才确认收入**）。"""
    from ....services import fx as fx_service

    return write_tx(
        repos,
        tx_type=SHARE_RELEASE,
        date=book_date,
        amount_minor=amount_minor,
        currency=plan.currency,
        rate_micro=fx_service.resolve_settlement_rate(
            repos, plan.currency, book_date
        ),
        debit_account_id=plan.liability_account_id,
        credit_account_id=plan.income_account_id,
        #: 摊销的贷方腿是收入科目，它同时也是这笔流水的损益分类 ——
        #: 统计页与损益结转都按它归集。
        category=plan.income_account_id,
        plan=plan,
        note=f"{plan.name} 第 {period}/{plan.periods} 期摊销",
        period_index=period,
    )


def write_refund(
    repos: Repositories, plan, remain_minor: int, book_date: dt.date, note: str
) -> str:
    """提前终止退款：借 合同负债 / 贷 资金账户（把剩余义务一笔清掉）。"""
    base_currency = repos.settings.get_singleton().base_currency
    return write_tx(
        repos,
        tx_type=SHARE_REFUND,
        date=book_date,
        #: 退款按**本位币**退：合同负债与收入科目都是本位币科目，
        #: 它的账面余额本身就是本位币；写原币会在多币种下退多 / 退少。
        amount_minor=remain_minor,
        currency=base_currency,
        rate_micro=1_000_000,
        debit_account_id=plan.liability_account_id,
        credit_account_id=plan.account_id,
        category=plan.liability_account_id,
        plan=plan,
        note=note,
    )


# ------------------------------------------------------------------
# 科目校验
# ------------------------------------------------------------------
def require_account(
    repos: Repositories, account_id: str | None, nature: str, label: str
) -> str:
    """取一个**指定性质**的叶子科目，不合格就报出人能读懂的错。

    为什么放服务层而不是契约层：``nature`` 要查了账户表才知道，而这一步是
    本模块全部会计正确性的地基 —— 合同负债挂到收入科目上，凭证照样配平、
    试算平衡照样是平的，只有「合同负债余额」永远对不上，属于最难查的一类错。

    「必须是叶子」同理：父科目是纯聚合文件夹，流水挂上去会破坏
    「父 = 子树之和」，净资产与统计从此对不上（见 ``domain/hierarchy``）。
    """
    from ....domain.hierarchy import children_map, is_leaf

    if not account_id:
        raise RepositoryError(f"请选择{label}", 400)
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"{label}不存在：{account_id}", 404)

    actual = (getattr(account, "nature", "") or "")
    if actual != nature:
        raise RepositoryError(
            f"{label}「{account.name}」的性质是{nature_label(actual)}，"
            f"必须是{nature_label(nature)}",
            400,
        )
    if not is_leaf(account.id, children_map(repos.accounts.list())):
        raise RepositoryError(
            f"{label}「{account.name}」是父科目，请选到它的子科目", 400
        )
    return account.id


# ------------------------------------------------------------------
# 凭证编号
# ------------------------------------------------------------------
def voucher_index(repos: Repositories, tx_ids) -> dict[str, str]:
    """一批流水 → ``{流水 id: 凭证编号}``（一次查询 + 一次编号计算）。

    🚨 刻意**批量**而不是「每个流水查一次」：凭证编号是按「前缀 + 期间」顺序
    现算的（``services/journal.voucher_numbers`` 要遍历所有凭证头），逐个调
    就是「期数 N 次 × 全部凭证 N 次」—— 一个 12 期计划打开详情页要算 12 遍。
    这里算一遍、再按 ``source_id`` 建索引。

    查不到就**不出现**在这张表里（前端当空串渲染），绝不抛错：凭证号是展示
    字段，为它让整个详情页 500 是本末倒置。
    """
    ids = [t for t in dict.fromkeys(tx_ids or []) if t]
    if not ids:
        return {}

    from sqlalchemy import select

    head = repos.journal.model
    entries = repos.session.execute(
        select(head.id, head.source_id).where(
            head.source_type == "transaction",
            head.source_id.in_(ids),
        )
    ).all()
    if not entries:
        return {}

    numbers = journal_service.voucher_numbers(repos)
    return {
        str(source_id): str((numbers.get(entry_id) or {}).get("no", ""))
        for entry_id, source_id in entries
    }