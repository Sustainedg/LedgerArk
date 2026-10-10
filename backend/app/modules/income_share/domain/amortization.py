"""收入分摊的纯算法：把一笔总额摊成 N 期（零 IO，可单测）。

业务是什么
----------
「一次性收取年费，按月分摊确认为收入」：客户付了 1200 元的一年期服务费，
收款那天先挂成合同负债，之后每期把等额部分从合同负债转入收入。

::

    收款日（系统立即生成）      借 银行存款 1200 / 贷 合同负债 1200
    第 i 期（到期自动生成）借 合同负债 100  / 贷 主营业务收入 100

为什么单独一个模块、而不是复用 ``domain/plans.py``
---------------------------------------------------
``domain/plans`` 的 ``schedule(plan)`` 服务的是**还款 / 折旧**：它的每期金额由
「总额 + 费率 + 还款方式」三方算出，本金腿与费用腿还要分开。而收入分摊是
**总额一次性确定、之后每期只做等额结转**，既没有费率也没有两条腿。
硬塞进去的结果是给 ``schedule`` 加一个 ``kind="share"`` 分支，然后那一支里
一半的算式（费率、计息基准、尾期手续费）都用不上 —— 复用变成负担。

真正值得复用的是**日期推进**，那部分已经在 ``domain/plans.calculate_next_date`` /
``_add_periods`` 里（月末对齐、跨年归一都处理过了），本模块直接调它，
不重写一份 —— 那是全项目日期推算的唯一出口，重写必然漂。

尾期必须吃残差（唯一不能妥协的一条）
------------------------------------
``总额 / 期数`` 几乎不可能整除：1000 元摊 12 期 = 83.33…元，
前 11 期取整到分是 83.33 × 11 = 916.63，**还差 83.37 没人认领**。

所以算法是「前 n−1 期取整、**末期一次性吃掉余额**」，让::

    Σ 各期金额 ≡ 总额      （严格相等，不是「约等于」）

这不是精度洁癖，是**账务硬约束**：Σ 各期 ≠ 总额意味着合同负债永远摊不平 ——
试算平衡表里挂一条消不掉的残额，而且不报错，只是「结账后余额不对」。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Sequence

from ....domain.money import from_minor, round2, to_decimal
from ....domain.plans import ScheduleContext, calculate_next_date


# ------------------------------------------------------------------
# 排期
# ------------------------------------------------------------------
def due_dates(start_date: dt.date, periods: int, interval: str) -> list[dt.date]:
    """第 1…N 期的执行日。

    **第 1 期就是 ``start_date`` 本身**（它已经是「开始分摊日期」），
    之后每一期由 :func:`domain.plans.calculate_next_date` 推进 ——
    月末对齐（1/31 → 2/28）与跨年（12 月 → 次年 1 月）都由那一层归一，
    这里不重写。
    """
    n = max(1, int(periods or 1))
    out: list[dt.date] = [start_date]
    ctx = ScheduleContext(cycle=interval, next_date=start_date, start_date=start_date)
    for _ in range(n - 1):
        ctx = ScheduleContext(
            cycle=interval, next_date=calculate_next_date(ctx), start_date=start_date
        )
        out.append(ctx.next_date)
    return out


def split_amounts(total_minor: int, periods: int) -> list[int]:
    """把总额（最小单位）摊成 N 个**整数**分值，Σ 严格等于总额。

    前 ``n−1`` 期取整到分，末期吃残差。见模块 docstring「尾期必须吃残差」。
    返回的就是可直接入账的金额，因此这里全程用整数、不碰 ``Decimal`` ——
    少一层换算就少一处能出偏差的地方。
    """
    n = max(1, int(periods or 1))
    total = int(total_minor or 0)
    if n == 1:
        return [total]

    #: 先按分取整（前 n−1 期的固定值），余数留给末期。
    per = int((Decimal(total) / n).quantize(Decimal(1)))
    amounts = [per] * (n - 1)
    amounts.append(total - per * (n - 1))
    return amounts


def build_schedule(
    total_minor: int,
    periods: int,
    start_date: dt.date,
    interval: str,
) -> list[dict]:
    """完整排期表：每期的期号 / 金额 / 执行日。

    :returns: ``[{"index": 1, "amountMinor": 10000, "dueDate": date}, ...]``

    只描述**计划**（还没执行）。哪几期已经执行、对应哪张凭证，由服务层按已
    记账的流水还原后合并 —— 排期表本身不记状态，否则就成了第二个真相源。
    """
    n = max(1, int(periods or 1))
    amounts = split_amounts(total_minor, n)
    dates = due_dates(start_date, n, interval)
    return [
        {"index": i, "amountMinor": amounts[i - 1], "dueDate": dates[i - 1]}
        for i in range(1, n + 1)
    ]


# ------------------------------------------------------------------
# 汇总（服务层的视图与「终止退款」都要用，故也放domain）
# ------------------------------------------------------------------
def summary(total_minor: int, rows: Sequence[dict], executed_indexes) -> dict:
    """计划汇总：已确认 / 未确认 / 下期。

    :param rows: :func:`build_schedule` 的产出
    :param executed_indexes: 已执行期号的集合（来自已记账流水）
    """
    done = {int(x) for x in (executed_indexes or ())}
    total = int(total_minor or 0)

    released = sum(int(r["amountMinor"]) for r in rows if int(r["index"]) in done)
    pending = [r for r in rows if int(r["index"]) not in done]
    nxt = pending[0] if pending else None

    return {
        "releasedMinor": released,
        #: 合同负债的应有余额 = 已收 − 已摊销。不含退款：退款会另生成
        #: ``share_refund`` 流水并冲减它，两者由服务层相加才是真实余额。
        "liabilityMinor": total - released,
        "pendingMinor": sum(int(r["amountMinor"]) for r in pending),
        "pendingCount": len(pending),
        "executedCount": len(rows) - len(pending),
        "periods": len(rows),
        "nextIndex": int(nxt["index"]) if nxt else None,
        "nextDueDate": nxt["dueDate"] if nxt else None,
        "nextAmountMinor": int(nxt["amountMinor"]) if nxt else None,
    }


def per_period_amount(total_minor: int, periods: int) -> Decimal:
    """展示用的「每期约多少」。

    刻意用 :func:`domain.money.round2` 而不是「末期那个数」：
    末期吃掉残差是**入账**的需要，给人看的「每期」应当是均摊值，
    否则表格里会莫名出现一期比别的多 4 分钱，看着像算错了。
    """
    n = max(1, int(periods or 1))
    return round2(to_decimal(from_minor(total_minor)) / n)