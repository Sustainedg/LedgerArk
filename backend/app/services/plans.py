"""按期间循环记账的服务层内核。

``due_soon`` 从个人模块下沉到核心层，因为 personal 的待办要调它，
而 personal 不能 import 分期模块（``modules-no-cross`` 契约）。

2026-09-30 二次下沉：**分期**与**折旧**两家共用的那一整套「计划」写操作也搬进来。
两个模块是对称的（``modules/installment`` / ``modules/depreciation``），
谁也不能 import 谁 —— 而它们共用 ``create_installment`` / ``update_installment`` /
``delete_installment`` / ``prepare_plan`` / ``installment_with_summary`` /
``build_installment_detail``。按本项目既定判据「**两家共用 ⇒ 下沉核心层 + 同名转发**」
（先例 ``services/asset_mix.py`` / ``domain/plans.py``），共用部分住这里：

* **本模块** —— 计划的 CRUD 与整形，**不分 kind**
* ``modules/installment/services/plans.py`` —— 分期专属：记一期 / 提前结清 / 切换状态
* ``modules/depreciation/services/plans.py`` —— 折旧专属：计提一期 / 切换状态

⚠️ 排期与汇总的**算式**在 ``domain/plans.py``；本模块只做「读仓储 + 校验 + 落流水」，
不重复实现任何算法。

⚠️ 顺序不能反：**必须先下沉共用、再各搬专属**。反过来的话，两家之中必有一家要
import 另一家，``modules-no-cross`` 当场红 —— 这也是这两个模块此前一直没拆的原因。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ..domain.balances import is_contra_account, is_funding_account
from ..domain.catalog import NON_FUNDING_ASSET_TYPES, scoped_id
from ..domain.money import from_minor, round2, to_minor, to_micro
from ..domain.plans import (
    ScheduleContext,
    calculate_next_date,
    schedule,
    summary,
    INTERVAL_LABELS,
    DAY_COUNT_BASES,
    REPAY_METHODS,
    BASIS_MONTHLY,
    FLAT,
    EQUAL_PAYMENT,
    EQUAL_PRINCIPAL,
    INTEREST_FIRST,
    WEEKLY,
    YEARLY,
)
from ..domain.plans import kind_of as _kind_of
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from . import serializers as S
from .ledger import _rebuild_journal, _require, _symbol, default_category
from .state import json_safe


# ------------------------------------------------------------------
# 给模块层用的公开转发
# ------------------------------------------------------------------
# ``_rebuild_journal`` / ``_symbol`` 的唯一实现在 ``services/ledger.py``，
# 但它们带下划线（核心包内私有）。分期 / 折旧两个模块要调它们，而模块层
# **不该 import 别包的私有名** —— 所以在核心层给一对公开入口，内部原样转发。
# 这与 personal ``services/state.py`` 里 ``_attach_fx`` / ``_json_safe`` 的
# 做法一致：转发，不是第二份实现。
def rebuild_journal(repos: Repositories) -> None:
    """落流水之后重建会计分录（含汇兑损益）。"""
    _rebuild_journal(repos)


def symbol_of(repos: Repositories, code: str) -> str:
    """币种符号；币种不存在时退回代码本身（空串会让摘要读不出单位）。"""
    return _symbol(repos, code)


def system_tag_ids(repos: Repositories, plan, base_tag: str) -> list[str]:
    """计划自身的标签 + 该计划种类对应的系统标签（``t_inst`` / ``t_dep``）。

    🚨 **系统标签的 id 也必须加域。** 库里存的是 ``t_inst__u_<uid>``，拿裸
    ``"t_inst"`` 去 ``tags.exists()`` 是**恒假**的 —— 于是「记一期自动补分期标签」
    这段代码永远不会执行，而且不会报错，只是记出来的流水在列表里认不出属于哪个计划。
    同一个坑在对账那边修过（``ADJ_TAG``），这里是漏网的第二处。

    判重同样必须用加域 id：``plan.tags`` 里躺着的就是 ``t_inst__u_<uid>``，
    拿裸 ``"t_inst"`` 去比**恒不相等**，会把标签重复追加。
    """
    tag_ids = [t.id for t in plan.tags]
    scoped = scoped_id(base_tag, repos.user_id)
    if scoped not in tag_ids and repos.tags.exists(scoped):
        tag_ids.append(scoped)
    return tag_ids


def kind_of(plan) -> str:
    """返回计划的种类（payment / depreciation），老库默认 payment。

    📌 **实现已下沉到 `domain/plans.py`**，这里保留同名转发 ——
    `services/plans.py` 反过来要 import `services/state.py` 的 `json_safe`，
    所以 `state.py` **不能** import 本模块（会成环）。而侧栏角标要的正是
    「按 kind 数一数有几笔进行中」，那条判据必须与这里的 `kind_of` 同一份，
    不能在 `state.py` 里再写一遍 `getattr(plan, "kind", None) or "payment"`
    —— 那正是本项目反复吃亏的「同一判据散落两处」。
    """
    return _kind_of(plan)


#: 计划种类 →（``get_or_404`` 用的中文名，错误消息里用的类型名）。
#: 两个名字故意分开：404 的文案要与拆分前逐字一致（``分期计划`` / ``折旧计划``），
#: 而消息里说「不是**分期付款**类型」比「不是分期计划类型」更像人话。
_PLAN_KIND_LABELS: dict[str, tuple[str, str]] = {
    "payment": ("分期计划", "分期付款"),
    "depreciation": ("折旧计划", "折旧"),
}


def require_plan_kind(repos: Repositories, plan_id: str, expected: str, action: str):
    """按 id 取计划，并断言它的 ``kind`` 与当前接口匹配。

    两种计划**共用 ``installments`` 一张表**、靠 ``kind`` 分派语义，所以每个「只服务
    其中一种」的写接口都必须自己守住那一半 —— 否则「拿**折旧**计划的 id 调**还款**
    接口」会**成功**，并按分期付款的记账腿记出一笔语义完全错的流水：不报错、试算也平。

    🚨 这条判断原先在分期 / 折旧两边**各写了一遍**，结果是折旧侧两处都有、分期侧三处
    全漏 —— 正是「同一份判断写两遍必然分叉」的活标本。所以收口到这里，两边都调它
    （与 ``system_tag_ids`` 同一个理由），任何一侧再加接口都不必重抄一遍。

    ``action`` 是本次操作的动词，只用于错误消息（如「记一期」）。
    """
    label, kind_label = _PLAN_KIND_LABELS.get(expected, (expected, expected))
    plan = repos.installments.get_or_404(plan_id, label)
    actual = kind_of(plan)
    if actual != expected:
        actual_label = _PLAN_KIND_LABELS.get(actual, (actual, actual))[1]
        raise RepositoryError(
            f"该计划不是{kind_label}类型（实际是{actual_label}），不能{action}", 400
        )
    return plan


def due_soon(repos: Repositories, plan, ref_date: dt.date | None = None,
             within_days: int = 7) -> dict | None:
    """若下一期在 ``within_days`` 天内（或已逾期）到期，返回提醒项。

    折旧计划（``kind="depreciation"``）不进待办 —— 它没有到期 / 逾期的概念。

    ⚠️ 金额取 ``plan_rows``（按实际已还金额重算过的排期）而不是纯合同值：
    用户按银行账单改过某一期后，下一期的应还金额已经变了，提醒里必须显示
    真实金额，否则 todo 提示的数会与用户实际要还的钱不一致。
    """
    if kind_of(plan) != "payment":
        return None
    ref = ref_date or dt.date.today()
    next_row = next((r for r in plan_rows(repos, plan) if not r["paid"]), None)
    if next_row is None:
        return None
    days = (next_row["dueDate"] - ref).days
    if days > within_days:
        return None
    return {
        "installmentId": plan.id,
        "name": plan.name,
        "dueDate": next_row["dueDate"].isoformat(),
        "days": days,
        "overdue": days < 0,
        "period": next_row["index"],
        "periods": int(plan.periods or 0),
        "amount": next_row["total"],
        "currency": plan.currency,
    }


# ------------------------------------------------------------------
# 计划明细整形（分期 / 折旧共用）
# ------------------------------------------------------------------
# ------------------------------------------------------------------
# 排期重算：合同排期 + 按「实际已还金额」调整未还期
# ------------------------------------------------------------------
def _recorded_legs(repos: Repositories, plan) -> dict[int, dict]:
    """从已记账流水还原每期的实际本金 / 实际利息。

    数据来源是 ``transactions.installment_leg``（principal / fee）—— 分期记账
    会把一期拆成两条流水，光看金额或分类都认不出哪条是利息（分类可被用户改、
    金额会因银行口径差几分钱），所以在记账源头打标，这里只做聚合不做推断。

    存量数据（该列全 NULL）退化为「整笔归本金腿」，与改造前行为一致。
    """
    out: dict[int, dict] = {}
    for tx in repos.transactions.by_installment(plan.id):   # 默认已过滤软删除
        if tx.period_index is None:
            continue
        leg = getattr(tx, "installment_leg", None) or "principal"
        slot = out.setdefault(int(tx.period_index),
                              {"principal": Decimal(0), "fee": Decimal(0)})
        slot[leg] = slot.get(leg, Decimal(0)) + from_minor(tx.amount_minor)
    return out


def plan_rows(repos: Repositories, plan) -> list[dict]:
    """还款 / 计提排期：合同算法 + 用**实际已还金额**重算未还期。

    为什么要这一层：银行账单与本程序口径必然有零头差（计息基准、月供取整
    方式各家不同）。用户的做法是「按账单填实际金额」，于是**流水里已经存着
    真实已还本金**；把它作为剩余本金继续推算，后面每一期就自动跟着调整 ——
    这正是「改了第一期，后面自动对齐」。

    两条纪律：

    1. **不改计划本身。** 计划表永远按合同口径算；实际值只作为「已发生事实」
       参与余额推算，所以同一笔差额不会因为重算而反复放大。
    2. **利率不动。** 调整只经由「剩余本金」传导 —— 利率是合同条款，动它等于
       换了一份合同，账实会一起漂。
    """
    rows = schedule(plan)
    if getattr(plan, "kind", None) not in (None, "payment"):
        return rows                      # 折旧按月计提，无「实际还款」概念
    actual = _recorded_legs(repos, plan)
    if not actual:
        return rows

    total = from_minor(plan.total_amount_minor)
    method = getattr(plan, "repay_method", None) or FLAT
    per_period_principal = round2(total / max(1, int(plan.periods or 1)))
    #: 等额本息的月供是合同额，重算只改拆分、不改月供
    payment = rows[0]["total"] if rows else Decimal("0")

    plan_left = total                    # 合同口径的剩余本金
    real_left = total                    # 实际口径的剩余本金
    out: list[dict] = []
    for row in rows:
        i = row["index"]
        act = actual.get(i)
        if act is not None:
            plan_left = round2(plan_left - row["principal"])
            real_left = round2(real_left - act["principal"])
            out.append({
                **row,
                "principal": act["principal"],
                "fee": act["fee"],
                "total": round2(act["principal"] + act["fee"]),
                "plannedPrincipal": row["principal"],
                "plannedFee": row["fee"],
                "plannedTotal": row["total"],
                "diff": round2(act["principal"] + act["fee"] - row["total"]),
            })
            continue
        if method == FLAT or plan_left <= 0 or real_left <= 0:
            #: flat 的手续费按总额比例，与余额无关；余额已还清则照抄合同值
            plan_left = round2(plan_left - row["principal"])
            real_left = round2(real_left - row["principal"])
            out.append(row)
            continue
        #: 未还期：按**实际余额**重算这一期的利息与本金
        rate_i = row.get("rate") or Decimal(0)
        if method == EQUAL_PAYMENT:
            fee = round2(real_left * rate_i)
            principal = round2(payment - fee)
            if principal <= 0:
                principal, fee = Decimal("0.00"), payment
        elif method == EQUAL_PRINCIPAL:
            principal = per_period_principal
            fee = round2(real_left * rate_i)
        else:                                   # INTEREST_FIRST
            principal = Decimal("0.00")
            fee = round2(real_left * rate_i)
        principal = min(principal, real_left)
        plan_left = round2(plan_left - row["principal"])
        real_left = round2(real_left - principal)
        out.append({
            **row,
            "principal": principal,
            "fee": fee,
            "total": round2(principal + fee),
            "plannedPrincipal": row["principal"],
            "plannedFee": row["fee"],
            "plannedTotal": row["total"],
        })
    return out


def installment_detail_out(repos: Repositories, row) -> dict:
    """计划 + 完整排期表 + 汇总。

    列表（``GET /api/installments``）与详情（``GET /api/installments/{id}``）
    共用这一个整形，避免「同一份数据在两个接口里长成两种形状」；
    折旧的列表 / 详情走的是同一个函数，两处口径因此不可能漂。
    """
    data = S.installment_out(row)
    rows = plan_rows(repos, row)
    info = summary(row, rows)
    data["schedule"] = [
        {**srow, "dueDate": srow["dueDate"].isoformat()} for srow in rows
    ]
    data["summary"] = {
        key: (float(value) if isinstance(value, Decimal) else value)
        for key, value in info.items() if key != "rows"
    }
    return data


def installment_with_summary(repos: Repositories, inst) -> dict:
    """计划 + 还款 / 计提计划表 + 汇总（JSON 安全）。"""
    return S.decimal_payload(installment_detail_out(repos, inst))


@json_safe
def build_installment_detail(repos: Repositories, installment_id: str) -> dict:
    inst = repos.installments.get_or_404(installment_id, "分期计划")
    return installment_detail_out(repos, inst)


# ------------------------------------------------------------------
# 计划 CRUD（分期 / 折旧共用）
# ------------------------------------------------------------------
def create_installment(repos: Repositories, payload: dict) -> dict:
    data = prepare_plan(repos, payload)
    inst = repos.installments.create(data)
    return installment_with_summary(repos, inst)


def update_installment(repos: Repositories, inst_id: str, payload: dict) -> dict:
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    current = S.installment_out(inst)
    merged = {**current, **payload}
    data = prepare_plan(repos, merged, partial=True)
    inst = repos.installments.update(inst, data)
    return installment_with_summary(repos, inst)


def delete_installment(repos: Repositories, inst_id: str) -> dict:
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    for tx in repos.transactions.by_installment(inst_id, include_deleted=True):
        tx.installment_id = None
    repos.session.flush()
    repos.installments.delete(inst)
    return {"id": inst_id, "deleted": True, "transactionsKept": True}


def prepare_plan(repos: Repositories, payload: dict,
                 *, partial: bool = False) -> dict:
    """把请求载荷规整成 ``Installment`` 的行数据。

    ``kind`` 决定**一半的校验规则**（计划只有一张表，两种语义靠 ``kind`` 分派）：

    ================  ==========================  ==========================
    字段              ``payment``（分期付款）      ``depreciation``（折旧摊销）
    ================  ==========================  ==========================
    ``account_id``    必须是**资金账户**          必须是**非资金资产科目**
    ``contra_account_id``  不允许指定              必须指定且是备抵科目
    ``fee_rate``      任意                        必须为 0
    ``party_id``      任意                        必须为空
    ================  ==========================  ==========================

    ``partial`` 只用于让调用方把「这是 PATCH」写在脸上；合并已在
    ``update_installment`` 里做完，这里不做二次兜底。
    """
    name = payload.get("name")
    _require(name, "请填写计划名称")

    kind = payload.get("kind") or "payment"

    account_id = payload.get("account_id")
    _require(account_id, "请选择扣款账户" if kind == "payment" else "请选择原值科目")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)

    periods = int(payload.get("periods") or 0)
    if periods <= 0:
        raise RepositoryError("期数必须大于 0")

    paid_periods = int(payload.get("paid_periods") or 0)
    if paid_periods > periods:
        raise RepositoryError("已还期数不能大于总期数")
    if paid_periods < 0:
        raise RepositoryError("已还期数不能为负数")

    total_minor = to_minor(payload.get("total_amount") or 0)
    if total_minor <= 0:
        raise RepositoryError("总金额必须大于 0")

    currency = payload.get("currency") or "CNY"
    _assert_currency_exists(repos, currency)

    start_date = payload.get("start_date") or dt.date.today()
    if isinstance(start_date, str):
        start_date = dt.date.fromisoformat(start_date)

    interval = payload.get("interval") or "monthly"
    if interval not in {"monthly", "biweekly", "quarterly"}:
        raise RepositoryError(f"未知分期间隔：{interval}")

    fee_rate = Decimal(str(payload.get("fee_rate") or 0))

    #: 同时认 snake / camel 两种键：PATCH 的合并基线来自 ``S.installment_out``，
    #: 那份 dict 里是 camel 键 —— 只认 snake 会让「改备注」这类局部更新把
    #: 还款方式悄悄重置回 flat。
    repay_method = (payload.get("repay_method") or payload.get("repayMethod") or FLAT)
    if repay_method not in REPAY_METHODS:
        raise RepositoryError(f"未知还款方式：{repay_method}", 400)
    #: 与 category 同一个坑：宽 32、默认空串（非空但无效的科目 id 会让
    #: 「or default_category」兜底永远不触发）。
    interest_category = payload.get("interest_category") or payload.get("interestCategory") or ""
    #: 同上双键：PATCH 的合并基线是 camelCase 的序列化输出。
    day_count_basis = (payload.get("day_count_basis") or payload.get("dayCountBasis")
                       or BASIS_MONTHLY)
    if day_count_basis not in DAY_COUNT_BASES:
        raise RepositoryError(f"未知计息基准：{day_count_basis}", 400)

    contra_account_id = payload.get("contra_account_id")
    party_id = payload.get("party_id")

    if kind == "depreciation":
        if (account.type or "") not in NON_FUNDING_ASSET_TYPES:
            raise RepositoryError("折旧计划的原值科目必须是预付费用/固定资产/无形资产类型", 400)
        if not contra_account_id:
            raise RepositoryError("折旧计划必须指定备抵科目", 400)
        contra = repos.accounts.get(contra_account_id)
        if contra is None:
            raise RepositoryError(f"备抵科目不存在：{contra_account_id}", 404)
        if not is_contra_account(contra):
            raise RepositoryError("contra_account_id 必须指向备抵科目（meta_data.contra=True）", 400)
        if fee_rate != 0:
            raise RepositoryError("折旧计划无手续费", 400)
        if party_id:
            raise RepositoryError("折旧计划无交易对手", 400)
        if repay_method != FLAT:
            raise RepositoryError("折旧计划无还款方式", 400)
        day_count_basis = BASIS_MONTHLY
    else:
        if not is_funding_account(account):
            raise RepositoryError("分期付款的扣款账户必须是资金账户", 400)
        if contra_account_id:
            raise RepositoryError("分期付款计划不应指定备抵科目", 400)
        #: 等额本息的月供是**合同约定固定额**，换计息基准不会让月供变多变少，
        #: 只会让「合同额」与「按基准日算出来的息」互相矛盾。直接拒绝，
        #: 而不是给一个形同虚设的开关。
        if day_count_basis != BASIS_MONTHLY and repay_method == EQUAL_PAYMENT:
            raise RepositoryError("等额本息的月供按合同固定，不支持按日计息基准", 400)

    if party_id and repos.parties.get(party_id) is None:
        party_id = None

    data: dict = {
        "name": name,
        "kind": kind,
        "party_id": party_id,
        "account_id": account_id,
        "contra_account_id": contra_account_id if kind == "depreciation" else None,
        "total_amount_minor": total_minor,
        "currency": currency,
        "periods": periods,
        "paid_periods": paid_periods,
        "start_date": start_date,
        "interval": interval,
        "fee_rate_micro": to_micro(fee_rate),
        "repay_method": repay_method,
        "interest_category": interest_category if kind == "payment" else "",
        "day_count_basis": day_count_basis if kind == "payment" else BASIS_MONTHLY,
        # 🚨 这里是**第三个**「裸短码」残留：写死 ``"other"`` 的后果与
        # ``services.ledger.default_category`` docstring 里那段一模一样 ——
        # 多用户化之后 ``"other"`` 不是任何科目的 id，它还是个**非空字符串**，
        # 于是记账那一步 ``inst.category or default_category(...)`` 会认为
        # 「分类已给」，永远不会走兜底 ⇒ 每一笔分期 / 折旧流水都挂着一个
        # 指向虚空的 category。不报错、试算也平，只是统计里那些科目凭空少钱。
        "category": payload.get("category") or default_category(repos, "expense"),
        "note": payload.get("note") or "",
        "status": payload.get("status") or "active",
    }
    tag_ids = payload.get("tag_ids")
    if tag_ids is not None:
        data["tag_ids"] = tag_ids
    return data


def _assert_currency_exists(repos: Repositories, currency: str) -> None:
    """计划引用的币种必须**已经存在**。

    与 ``services.ledger._ensure_currency`` 的语义**不同**（那个走
    ``currencies.ensure()``，不存在就自动建）：计划是一份合同，币种写错应当在
    创建时就挡住，而不是替用户悄悄新建一个只有这份计划在用的币种。
    两者不能互相顶替，所以这里保留一个独立判据，而不是复用一个语义不同的函数。
    """
    if not repos.currencies.exists(currency):
        raise RepositoryError(f"币种不存在：{currency}", 400)

# ------------------------------------------------------------------
# 定期交易（recurring）—— 共用 CRUD + 排期适配
# ------------------------------------------------------------------
_VALID_INTERVALS = {"monthly", "biweekly", "quarterly", "weekly", "yearly"}
_VALID_TX_TYPES = {"expense", "income", "transfer"}


def schedule_context_of(plan) -> ScheduleContext:
    """从任意计划对象提取排期上下文。

    分期/折旧和定期交易都用同一个排期引擎，但它们的 ORM 模型不同。
    本函数把"排期所需的最小信息集"抽出来，让 ``calculate_next_date`` 不碰任何 ORM。
    """
    if hasattr(plan, "next_date") and hasattr(plan, "tx_type"):
        return ScheduleContext(
            cycle=plan.interval,
            next_date=plan.next_date,
            start_date=plan.start_date,
        )
    return ScheduleContext(
        cycle=plan.interval,
        next_date=_add_periods(plan.start_date, plan.paid_periods + 1, plan.interval),
        start_date=plan.start_date,
    )


def recurring_schedule(plan, max_preview: int = 12) -> list[dict]:
    """预览未来 max_preview 期的执行日期。

    无限期的计划（periods=0）只预览前 max_preview 期，避免无限循环。
    """
    ctx = ScheduleContext(
        cycle=plan.interval,
        next_date=plan.next_date,
        start_date=plan.start_date,
    )
    rows: list[dict] = []
    total = plan.periods if plan.periods > 0 else max_preview
    for i in range(1, min(total, max_preview) + 1):
        rows.append({
            "index": plan.executed_count + i,
            "date": ctx.next_date.isoformat(),
            "amount": from_minor(plan.amount_minor),
            "executed": False,
        })
        ctx = ScheduleContext(
            cycle=ctx.cycle,
            next_date=calculate_next_date(ctx),
            start_date=ctx.start_date,
        )
    return rows


def recurring_detail_out(row) -> dict:
    """定期交易计划 + 排期预览。"""
    data = S.recurring_out(row)
    data["schedule"] = recurring_schedule(row)
    data["intervalLabel"] = INTERVAL_LABELS.get(row.interval, row.interval)
    return data


def recurring_with_summary(repos: Repositories, plan) -> dict:
    """定期交易计划 + 排期预览（JSON 安全）。"""
    return S.decimal_payload(recurring_detail_out(plan))


@json_safe
def build_recurring_detail(repos: Repositories, plan_id: str) -> dict:
    plan = repos.recurring.get_or_404(plan_id, "定期交易计划")
    return recurring_detail_out(plan)


def create_recurring(repos: Repositories, payload: dict) -> dict:
    data = prepare_recurring_plan(repos, payload)
    plan = repos.recurring.create(data)
    return recurring_with_summary(repos, plan)


def update_recurring(repos: Repositories, plan_id: str, payload: dict) -> dict:
    plan = repos.recurring.get_or_404(plan_id, "定期交易计划")
    current = S.recurring_out(plan)
    merged = {**current, **payload}
    data = prepare_recurring_plan(repos, merged, partial=True)
    plan = repos.recurring.update(plan, data)
    return recurring_with_summary(repos, plan)


def delete_recurring(repos: Repositories, plan_id: str) -> dict:
    plan = repos.recurring.get_or_404(plan_id, "定期交易计划")
    for tx in repos.transactions.list():
        if getattr(tx, "recurring_id", None) == plan_id:
            tx.recurring_id = None
    repos.session.flush()
    repos.recurring.delete(plan)
    return {"id": plan_id, "deleted": True, "transactionsKept": True}


def prepare_recurring_plan(repos: Repositories, payload: dict,
                           *, partial: bool = False) -> dict:
    """把请求载荷规整成 ``RecurringPlan`` 的行数据。"""
    name = payload.get("name")
    _require(name, "请填写计划名称")

    tx_type = payload.get("tx_type") or "expense"
    if tx_type not in _VALID_TX_TYPES:
        raise RepositoryError(f"未知交易类型：{tx_type}")

    account_id = payload.get("account_id")
    _require(account_id, "请选择扣款账户" if tx_type == "expense" else "请选择账户")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)

    to_account_id = payload.get("to_account_id")
    if tx_type == "transfer":
        _require(to_account_id, "转账必须指定转入账户")
        to_account = repos.accounts.get(to_account_id)
        if to_account is None:
            raise RepositoryError(f"转入账户不存在：{to_account_id}", 404)
    else:
        to_account_id = None

    amount_minor = to_minor(payload.get("amount") or 0)
    if amount_minor <= 0:
        raise RepositoryError("每期金额必须大于 0")

    currency = payload.get("currency") or "CNY"
    _assert_currency_exists(repos, currency)

    start_date = payload.get("start_date") or dt.date.today()
    if isinstance(start_date, str):
        start_date = dt.date.fromisoformat(start_date)

    interval = payload.get("interval") or "monthly"
    if interval not in _VALID_INTERVALS:
        raise RepositoryError(f"未知周期：{interval}")

    periods = int(payload.get("periods") or 0)
    if periods < 0:
        raise RepositoryError("总期数不能为负数")

    executed_count = int(payload.get("executed_count") or 0)
    if executed_count < 0:
        raise RepositoryError("已执行期数不能为负数")
    if periods > 0 and executed_count > periods:
        raise RepositoryError("已执行期数不能大于总期数")

    next_date = payload.get("next_date")
    if next_date:
        if isinstance(next_date, str):
            next_date = dt.date.fromisoformat(next_date)
    else:
        next_date = start_date

    party_id = payload.get("party_id")
    if party_id and repos.parties.get(party_id) is None:
        party_id = None

    data: dict = {
        "name": name,
        "tx_type": tx_type,
        "account_id": account_id,
        "to_account_id": to_account_id,
        "amount_minor": amount_minor,
        "currency": currency,
        "interval": interval,
        "start_date": start_date,
        "next_date": next_date,
        "periods": periods,
        "executed_count": executed_count,
        "last_executed_at": payload.get("last_executed_at"),
        "category": payload.get("category") or default_category(repos, tx_type),
        "party_id": party_id,
        "note": payload.get("note") or "",
        "status": payload.get("status") or "active",
    }
    tag_ids = payload.get("tag_ids")
    if tag_ids is not None:
        data["tag_ids"] = tag_ids
    return data

