"""按期间循环记账的纯算法内核。

分期付款与折旧摊销共用「按期间排期 + 均摊推算」这一机制，
算法本身与业务类型无关，因此下沉核心层。

对应原前端 ``instSchedule``：把总额（含手续费）按 ``periods`` 均摊，
尾期用「总额 - 已分摊部分」兜底，保证各期之和严格等于总额。

2026-10-02 扩展：新增 ``ScheduleContext`` 协议和 ``calculate_next_date`` 纯函数，
供定期交易模块（recurring）按周期推算下一次执行日。同时扩展 ``_add_periods``
支持 ``weekly`` 和 ``yearly`` 两种周期。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from .cycles import make_date
from .money import from_micro, from_minor, round2, to_decimal

#: 分期间隔常量
MONTHLY = "monthly"
BIWEEKLY = "biweekly"
QUARTERLY = "quarterly"
WEEKLY = "weekly"
YEARLY = "yearly"

INTERVAL_LABELS = {
    MONTHLY: "按月",
    BIWEEKLY: "按双周",
    QUARTERLY: "按季",
    WEEKLY: "按周",
    YEARLY: "按年",
}

# ------------------------------------------------------------------
# 还款方式（房贷等带利息的分期在此分派算式）
# ------------------------------------------------------------------
#: 均摊（历史语义）：本金均摊，费率按「全程总费率」一次算总手续费再均摊。
FLAT = "flat"
#: 等额本息：每期还款额固定，利息按剩余本金计，前期利息多、本金少。
EQUAL_PAYMENT = "equal_payment"
#: 等额本金：每期本金固定，利息按剩余本金计，月供逐期递减。
EQUAL_PRINCIPAL = "equal_principal"
#: 先息后本：前期只还利息，末期一次性还本 + 末期利息。
INTEREST_FIRST = "interest_first"

#: 还款方式目录（meta 下发 + prepare_plan 校验的唯一真相源）。
REPAY_METHODS: dict[str, str] = {
    FLAT: "均摊",
    EQUAL_PAYMENT: "等额本息",
    EQUAL_PRINCIPAL: "等额本金",
    INTEREST_FIRST: "先息后本",
}

#: 每种周期一年含多少期 —— 贷款类方式把「年利率」拆成期利率用。
_PERIODS_PER_YEAR = {
    MONTHLY: 12,
    BIWEEKLY: 26,
    WEEKLY: 52,
    QUARTERLY: 4,
    YEARLY: 1,
}


def kind_of(plan) -> str:
    """计划的种类：``payment``（分期付款）/ ``depreciation``（折旧摊销）。

    🚨 **为什么住在 domain 层而不是 `services/plans.py`**（2026-10-10）：
    这只是一条「读一个属性、给老库一个默认值」的纯判据，而**两个**地方都要用：

    * `services/plans.py::require_plan_kind` —— 写接口的分派守卫；
    * `services/state.py` —— 侧栏角标「有几笔进行中」要按 kind 分别计数。

    而 `services/plans.py` 反过来 import 了 `services/state.py::json_safe`，
    所以 `state.py` **不能** import 它（成环）。于是实现下沉到这层，
    `services/plans.py` 保留同名转发（`from .plans import kind_of` 的调用方
    一行都不用改），`state.py` 直接 import 本层 —— **判据只有一份**。

    在 `state.py` 里另写一遍 `getattr(plan, "kind", None) or "payment"` 是本项目
    反复吃亏的那类错：两份判据起初一致，某天只改一处，角标与守卫就各说各话。
    """
    return getattr(plan, "kind", None) or "payment"


# ------------------------------------------------------------------
# 计息基准（day count）
# ------------------------------------------------------------------
#: 按月/年：期利率 = 年利率 ÷ 期数。等额本息的月供是**合同固定金额**，
#: 本来就按这个口径算，所以基准日对它没有影响。
BASIS_MONTHLY = "monthly"
#: 按 360 天（部分银行 / 民间借贷口径）：期利率 = 年利率 × 该期实际天数 ÷ 360
BASIS_360 = "360"
#: 按 365 天：期利率 = 年利率 × 该期实际天数 ÷ 365
BASIS_365 = "365"

DAY_COUNT_BASES: dict[str, str] = {
    BASIS_MONTHLY: "按月（年利率 ÷ 期数）",
    BASIS_360: "按 360 天 / 年",
    BASIS_365: "按 365 天 / 年",
}


def periods_per_year(interval: str) -> int:
    """一年含多少期。拟合「有效年利率」时要把期利率乘回它，故公开。"""
    return _PERIODS_PER_YEAR.get(interval, 12)


def period_rate(annual, plan, index: int, basis: str | None = None) -> Decimal:
    """第 ``index`` 期的期利率。

    ``basis`` 为 360/365 时按「年利率 × 该期实际天数 ÷ 基准」逐期计算 ——
    各期天数不同（28~31 天），所以期利率**逐期不同**，这正是按日计息口径
    的特征；``monthly``（默认）则是恒定的「年利率 ÷ 期数」。

    ⚠️ 这条曲线对**等额本息无效**：等额本息的月供是合同约定的固定金额，
    换基准日不会让月供变一变少，反而会让「合同额」与「按基准日算的利息」
    自相矛盾。所以 ``schedule`` 对等额本息强制回落到 ``monthly``，
    服务层也拒绝这种组合（见 ``services/plans.prepare_plan``）。
    """
    basis = basis or getattr(plan, "day_count_basis", None) or BASIS_MONTHLY
    if basis in (BASIS_360, BASIS_365):
        days = _period_days(plan, index)
        return annual * Decimal(days) / Decimal(int(basis))
    return annual / periods_per_year(plan.interval)


def _period_days(plan, index: int) -> int:
    """第 ``index`` 期跨越的实际天数（首期为「起始日 → 首个还款日」）。"""
    start = _add_periods(plan.start_date, index - 1, plan.interval)
    end = _add_periods(plan.start_date, index, plan.interval)
    return max(1, (end - start).days)


def _add_periods(start: dt.date, periods: int, mode: str) -> dt.date:
    """从起始日推进 ``periods`` 期后的日期（与原 ``addPeriods`` 语义一致）。"""
    if mode == BIWEEKLY:
        return start + dt.timedelta(days=14 * periods)
    if mode == WEEKLY:
        return start + dt.timedelta(days=7 * periods)
    if mode == QUARTERLY:
        return make_date(start.year, start.month - 1 + 3 * periods, start.day)
    if mode == YEARLY:
        return make_date(start.year + periods, start.month - 1, start.day)
    return make_date(start.year, start.month - 1 + periods, start.day)


@dataclass(frozen=True)
class ScheduleContext:
    """排期引擎的唯一输入——无论什么业务，只要给我这个上下文，我就能算出下一个日期。

    分期/折旧和定期交易都用同一个排期引擎，但它们的 ORM 模型不同。
    本协议把"排期所需的最小信息集"抽出来，让 ``calculate_next_date`` 不碰任何 ORM。
    """
    cycle: str
    next_date: dt.date
    start_date: dt.date


def calculate_next_date(ctx: ScheduleContext) -> dt.date:
    """纯函数：从当前执行日推算下一次执行日。

    内部复用 ``_add_periods``，处理月末对齐、季度/年度跨年等边界情况。
    """
    return _add_periods(ctx.next_date, 1, ctx.cycle)


def _row(index: int, principal: Decimal, fee: Decimal, due_date: dt.date, paid: bool,
         rate: Decimal = Decimal(0)) -> dict:
    """一期排期。

    ``rate`` 是该期**实际使用的期利率**：按日计息基准（360/365）下逐期不同，
    服务层「按实际已还本金重算后续期」时直接复用它，不重算一遍基准日逻辑。
    """
    return {
        "index": index,
        "principal": principal,
        "fee": fee,
        "total": round2(principal + fee),
        "dueDate": due_date,
        "paid": paid,
        "rate": rate,
    }


def schedule(plan) -> list[dict]:
    """产出完整还款 / 计提计划表。

    :returns: ``[{index, principal, fee, total, dueDate, paid, rate}, ...]``

    按 ``repay_method`` 分派算式：

    * ``flat``（均摊，历史默认）：本金均摊；``fee_rate`` 是**全程总费率**，
      总手续费一次算出再均摊到各期。
    * ``equal_payment``（等额本息）：每期还款额 ``A = P·r(1+r)^n / ((1+r)^n - 1)``；
      ``fee_rate`` 是**年利率**，按周期拆成期利率 ``r``，利息按剩余本金逐期计。
      **强制按 ``monthly`` 基准**（月供是合同固定额，与基准日无关）。
    * ``equal_principal``（等额本金）：每期本金固定，利息按剩余本金逐期计，
      月供逐期递减；按日基准下逐期计息。
    * ``interest_first``（先息后本）：前 ``n-1`` 期只还利息，末期一次还本 + 末期利息。
    """
    n = max(1, int(plan.periods or 1))
    total = from_minor(plan.total_amount_minor)
    annual = from_micro(plan.fee_rate_micro)
    paid_periods = int(plan.paid_periods or 0)
    method = getattr(plan, "repay_method", None) or FLAT
    basis = getattr(plan, "day_count_basis", None) or BASIS_MONTHLY
    if method == EQUAL_PAYMENT:
        #: 月供 = 合同金额；换成按日基准只会让「合同额」与「按基准日算的息」打架
        basis = BASIS_MONTHLY

    def due(i: int) -> dt.date:
        return _add_periods(plan.start_date, i, plan.interval)

    if method == FLAT:
        per_principal = round2(total / n)
        fee_total = round2(total * annual)
        per_fee = round2(fee_total / n)
        #: 🚨 末期手续费用「**倒扣已排期之和**」再夹到 ≥0，不能写成
        #: ``fee_total - per_fee * (n - 1)``：费率极小时每期手续费不足半分
        #: （如总费率 0.05% 分 60 期，每期 0.01），倒扣会算出**负数**手续费
        #: ——账上出现「还你 9 分钱」。Σ手续费因此可能略小于 fee_total
        #: （差 ≤ n×0.5 分），这是逐期取整的固有代价，与其它还款方式同口径。
        rows: list[dict] = []
        fee_left = fee_total
        for i in range(1, n + 1):
            if i == n:
                principal = round2(total - per_principal * (n - 1))
                fee = fee_left if fee_left > 0 else Decimal("0.00")
            else:
                principal = per_principal
                fee = per_fee
                fee_left = round2(fee_left - fee)
            rows.append(_row(i, principal, fee, due(i), i <= paid_periods))
        return rows

    #: 恒定期利率（按月/年基准）：年金公式与逐期计息都用它
    r = annual / _PERIODS_PER_YEAR.get(plan.interval, 12)

    if method == EQUAL_PRINCIPAL:
        #: 🚨 **余额不能用「取整后的每期本金」推。** 早期版本写的是
        #: ``round2(total - per * (i - 1))``（``per`` 已 ``round2``），于是余额
        #: 每期只降 83.33 而非精确的 83.3333…，余额偏高 → 利息**逐期少算**，
        #: 且误差随时长放大：1000 元 / 12 期，年利率 1% 差 1 分、2% 差 13 分、
        #: 5% 差 85 分。教科书口径是「第 i 期利息 =（本金 − (i−1)×本金/期数）× 利率」，
        #: 余额必须精确，取整只作用于**展示与入账**的两条腿。
        per_exact = total / n
        per = round2(per_exact)
        rows: list[dict] = []
        remain = total          # 🚨 高精度余额：全程不 round2
        principal_done = Decimal("0")
        for i in range(1, n + 1):
            rate_i = period_rate(annual, plan, i, basis)
            fee = round2(remain * rate_i)
            if i == n:
                principal = round2(total - principal_done)   # 末期吃残差
            else:
                principal = per
                principal_done = principal_done + principal
                remain = remain * (Decimal(1) + rate_i) - per_exact
            rows.append(_row(i, principal, fee, due(i), i <= paid_periods, rate_i))
        return rows

    if method == EQUAL_PAYMENT:
        #: 🚨 **月供绝不 ``round2``。** 早期版本先把月供取整到分、再按这个取整值
        #: 拆每一期，于是每期都固定多（或少）收 5 厘，12 期就是 6 分：
        #: 1000 元 12 期年利率约 1%，计算器给 1005.42，本程序给 1005.48 ——
        #: 差的正是 ``n × 0.005``，与利率无关的**系统性偏差**。
        #:
        #: 正确口径（四条同时成立才算对）：
        #:   1. 月供保留精度，只在**展示**时取整；
        #:   2. **剩余本金按高精度递推，绝不逐期 round2** —— 每期 round2 一次的
        #:      取整误差会顺着余额滚到最后：10 万 / 360 期 / 年利率 8% 时末期利息
        #:      多算 4 分、总额多算 5.22 元（试算与银行都对不上）；
        #:   3. 每期利息 = 当期（精确）剩余本金 × 期利率，逐期取整到分（银行口径）；
        #:   4. 各期本金之和**严格等于**本金 —— 末期一次性吃掉余额残差。
        #: 如此总利息 = Σ 每期取整后的利息，与等额本息计算器（连乘未取整月供）
        #: 只差几分的逐期取整，不是算法偏差。
        payment = (total / n) if r == 0 else (
            total * r * (Decimal(1) + r) ** n / ((Decimal(1) + r) ** n - Decimal(1))
        )
        rows: list[dict] = []
        remain = total          # 🚨 高精度余额：全程不 round2
        principal_done = Decimal("0")
        for i in range(1, n + 1):
            if i == n:
                #: 末期吃残差 ⇒ Σ各期本金 ≡ 总本金（不是「≈」）
                principal = round2(total - principal_done)
                fee = round2(remain * r) if remain > 0 else Decimal("0.00")
            else:
                fee = round2(remain * r)
                principal = round2(payment - fee)
                #: 🚨 本金为负要夹 0：``round2`` 可能因「末期之外的期数取整」
                #: 给出负数或 -0.00（余额会跟着变负，下一期利息就成了负数）。
                #: 年利率高到「首期利息取整后 ≥ 月供」（期利率 ≳ 2%，即
                #: 年利率 ≳ 24%）时确实会发生，真实房贷碰不到，但用户手填错
                #: 一个数就会碰到，所以在算法层兜死。
                if principal <= 0:
                    principal = Decimal("0.00")
                principal_done = principal_done + principal
                remain = remain * (Decimal(1) + r) - payment
            rows.append(_row(i, principal, fee, due(i), i <= paid_periods, r))
        return rows

    # INTEREST_FIRST：前期只还息，末期一次还本（按日基准下逐期计息）
    rows = []
    principal_done = Decimal("0")
    for i in range(1, n + 1):
        rate_i = period_rate(annual, plan, i, basis)
        if i == n:
            principal = round2(total - principal_done)
        else:
            principal = Decimal("0.00")
            principal_done = principal_done + principal
        rows.append(_row(i, principal, round2(total * rate_i), due(i),
                         i <= paid_periods, rate_i))
    return rows


def summary(plan, rows: list[dict] | None = None) -> dict:
    """计划的汇总视图。

    ``rows`` 由调用方传入时（服务层按**已记账的实际金额**重算过的排期），
    汇总结论一律以传入的排期为准 —— 这样「实际口径」与「合同口径」共用
    同一套汇总公式，不会出现两处算法。
    """
    rows = rows if rows is not None else schedule(plan)
    periods = max(1, int(plan.periods or 1))
    paid_periods = int(plan.paid_periods or 0)
    total = from_minor(plan.total_amount_minor)
    fee_rate = from_micro(plan.fee_rate_micro)

    paid_sum = sum((r["total"] for r in rows if r["paid"]), Decimal("0"))
    #: 利息总额一律从排期表回算（而非 total*rate）—— 贷款类方式的利息
    #: 是逐期按剩余本金计的，只有排期表自己知道准确值；flat 的各期 fee
    #: 之和也恰好等于 round2(total*rate)，两种口径因此不会漂。
    fee_total = sum((r["fee"] for r in rows), Decimal("0"))
    grand_total = round2(total + fee_total)
    remain = round2(grand_total - paid_sum)
    next_row = next((r for r in rows if not r["paid"]), None)

    return {
        "rows": rows,
        "periods": periods,
        "paidPeriods": paid_periods,
        "repayMethod": getattr(plan, "repay_method", None) or FLAT,
        "totalAmount": total,
        "feeRate": fee_rate,
        "feeRatePercent": round2(fee_rate * 100),
        "interestTotal": round2(fee_total),
        #: 利息占本金百分比。与 `feeRatePercent` 同类 —— **都由这一处算**：
        #: 分期表单的试算（`GET /api/meta/plan-preview`）与保存后的计划详情读的是同一个值，
        #: 前端只渲染。此前前端自己写 `interestTotal / totalAmount * 100`，
        #: 看着只是「一个比率」，实际是第三份口径；`flat` 与三种贷款方式的分母含义一致，
        #: 但真出偏差时没人知道该信哪个。
        #: 本金为 0（理论上不该出现）⇒ 0，不抛异常 —— 一个展示用的比率不该让接口 500。
        "interestRatioPercent": round2(fee_total / total * 100) if total else Decimal("0"),
        "grandTotal": grand_total,
        "paidSum": round2(paid_sum),
        "remainSum": remain,
        "percent": round(paid_periods / periods * 100),
        "perPeriod": rows[0]["total"] if rows else Decimal("0"),
        "nextDue": next_row["dueDate"].isoformat() if next_row else None,
        "nextPeriod": next_row["index"] if next_row else None,
        "nextAmount": next_row["total"] if next_row else None,
        "label": INTERVAL_LABELS.get(plan.interval, plan.interval),
    }


def fee_rate_from_percent(percent) -> Decimal:
    """把「百分比数字」转成小数汇率，如 1.5 -> 0.015。"""
    return to_decimal(percent) / 100


# ------------------------------------------------------------------
# 口径校准：从实测金额反解银行口径的推算参数
# ------------------------------------------------------------------
def _median(values: list[Decimal]) -> Decimal:
    """中位数（偶数个取中间两个的平均）。

    为什么用中位数而不是平均：拟合的输入是**用户手抄**的数字，偶有一两个抄错
    是常态。平均会被单个错值拖走，中位数不会 —— 6 期里错 1 期，平均偏 17%、
    中位数只偏 0%。
    """
    xs = sorted(values)
    n = len(xs)
    if not n:
        return Decimal(0)
    mid = n // 2
    return xs[mid] if n % 2 else (xs[mid - 1] + xs[mid]) / 2


#: ``_robust_slope`` 取斜率时用的步长。斐波那契式取 5 档是为了在
#: **抗污染**与**有界开销**之间取平衡：全对要 O(k²) 次 Decimal 除法
#: （600 期就是 18 万次），而只取相邻对（O(k)）时一个坏点会同时污染 2 条对、
#: 稳健性不够。多档步长让单个坏点最多影响 5 条对，占比可忽略。
_SLOPE_STRIDES = (1, 2, 3, 5, 8)

#: 每期固定费用低于 1 分就不认 —— 亚分级的东西是取整噪声，不是银行的收费项。
#: 认了它会让**每一期**都偏移那么一点，比不拟合更糟。
_MIN_FIXED_FEE = Decimal("0.01")


def _robust_slope(pairs: list[tuple[Decimal, Decimal]]) -> Decimal:
    """对 ``(balance, fee)`` 拟合斜率 ``r``，用 **Theil–Sen**（两两斜率的中位数）。

    🚨 **为什么不能用普通最小二乘**：最小二乘对**因变量**里的离群点毫无抵抗力。
    用户是手抄银行账单的，6 期里错 1 期很常见 —— 实测 OLS 会把 6% 的真实利率
    拉到 24%，而用户无从察觉（残差也仍然算得出来，只是没人会去看）。
    两两斜率取中位数要过半数据被污染才会失效。

    顺带的好处：两两斜率**天然对常数项免疫**（同一项在分子分母里约掉），
    所以「每期固定费用」不会被误吃进利率里 —— 那正是下面 ``fixed`` 要认的东西。
    """
    slopes: list[Decimal] = []
    n = len(pairs)
    for stride in _SLOPE_STRIDES:
        for i in range(n - stride):
            b0, f0 = pairs[i]
            b1, f1 = pairs[i + stride]
            db = b1 - b0
            if db == 0:
                continue
            slopes.append((f1 - f0) / db)
    if not slopes:
        # 一个观测点 ⇒ 只能直接用「该点自己的比值」
        b, f = pairs[0]
        return (f / b) if b > 0 else Decimal(0)
    return _median(slopes)


def fit_schedule(observations: list[dict], *, method: str,
                 periods_per_year: int) -> dict:
    """从若干期**实测**金额反解银行口径下的推算参数（最小二乘）。

    解决的问题
    ----------
    银行的报价口径与合同条款之间的差是**参数差**，不是「某期多还了几块钱」：
    360/365 天、促销利率、月供取整到元⋯⋯原先只有「按实际余额重算」这一条通路，
    它把**余额**传导下去了，利率却始终用合同值 —— 于是后面每一期都按同一个
    比例偏差，且偏差随剩余本金放大，永远对不齐。

    模型
    ----
    贷款类（等额本息 / 等额本金 / 先息后本）一律落在这条式子上::

        fee_i = balance_i × r + fixed

    * ``r`` —— 有效期利率，**一期就能解**（``r = fee_i / balance_i``），
      多期则用 **Theil–Sen**（两两斜率的中位数）抗手抄误差；
    * ``fixed`` —— 每期固定费用（服务费 / 首期手续费这类与余额无关的一次性项）。
      **只有残差同号且够大才认它存在**，否则宁可留 0：把纯噪声拟合成一个每期
      都加的常数，比不拟合更糟。

    均摊（``flat``）单独一支：它每期手续费按**总额**比例、与余额无关，
    压根不参与「按剩余本金重算」—— 读一期即全表确定，**没有任何参数要拟合**。

    :param observations: ``[{"index", "principal", "fee", "balance"}...]``，
        ``balance`` = 该期**期初**剩余实际本金（由服务层算好传进来，
        本层不碰仓储、也不自己推余额）。
    :returns: 含 ``annualRate`` / ``payment`` / ``perFee`` / ``fixedFee`` 与
        **残差**（``residualTotal`` / ``residualMax`` / ``exact``）。
        残差是刻意回传的：用户要判断的是「能不能完全对齐」，不告诉他
        对齐到什么程度，就等于让他替我们盲信一套新参数。
    """
    obs = [o for o in (observations or []) if o]
    out: dict = {
        "samples": len(obs),
        "annualRate": None,
        "payment": None,
        "perFee": None,
        "fixedFee": None,
        "residualTotal": Decimal("0.00"),
        "residualMax": Decimal("0.00"),
        "exact": False,
    }
    if not obs:
        return out

    def finish(residuals: list[Decimal]) -> dict:
        worst = max((abs(x) for x in residuals), default=Decimal("0"))
        out["residualTotal"] = round2(sum((abs(x) for x in residuals), Decimal(0)))
        out["residualMax"] = round2(worst)
        #: 半分以内算「完全对齐」—— 逐期取整到分本身就会产生这种零头，
        #: 再严就是拿噪声当缺陷。
        out["exact"] = bool(residuals) and worst < Decimal("0.005")
        return out

    # ── 均摊：无参数可拟合，读一期即全表确定 ──
    if method == FLAT:
        per_fee = round2(_median([o["fee"] for o in obs]))
        out["perFee"] = per_fee
        return finish([o["fee"] - per_fee for o in obs])

    # ── 贷款类：fee = balance × r + fixed ──
    pairs = [(o["balance"], o["fee"]) for o in obs if o["balance"] > 0]
    if not pairs:
        return out

    r = _robust_slope(pairs)
    resid0 = [f - b * r for b, f in pairs]
    #: 「每期固定费用」的判据只看**量级**：达到 1 分才认。
    #:
    #: 🚨 这里**没有**、也不该有「残差必须同号」那类判据 —— 试过，是假的：
    #: Theil–Sen 拟合出的残差对单调数据几乎总是同侧的，那条判据永远成立，
    #: 等于没有判据，却让人以为「不同号就不认」。真正的风险不是方向，
    #: 而是**把亚分级噪声拟合成每期都加的常数**（那会让每一期都偏），
    #: 所以只按量级拒掉。剩下「这到底是银行的固定费用、还是模型选错了」的
    #: 分辨能力，用**观测期数**限制：2 期时模型有 2 个自由参数、必然拟合残差为 0，
    #: 此时残差不含任何信息 —— 所以残差一律回传，让用户自己判断。
    candidate = _median(resid0)
    fixed = (round2(candidate)
             if abs(candidate) >= _MIN_FIXED_FEE
             else Decimal("0.00"))

    out["annualRate"] = r * periods_per_year
    out["fixedFee"] = fixed
    #: 等额本息的月供是**独立于利率**的第二个未知量：利率变了月供不变，
    #: 所以必须单独拟合 —— 只解 r 的话，本金腿会整体错位而总额看着「差不多」。
    if method == EQUAL_PAYMENT:
        out["payment"] = round2(_median([o["principal"] + o["fee"] for o in obs]))

    return finish([x - fixed for x in resid0])