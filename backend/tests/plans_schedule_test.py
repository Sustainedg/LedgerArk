"""排期算法回归：等额本息的「月供取整偏差」与四种方式的不变量。

背景（2026-10-10 两次线上缺陷）：
1. 单位事故：表单按百分数填、后端按小数存，填 1（1%）被当成 100% 年利率。
2. **本文件要防的那个**：等额本息先把月供 ``round2`` 到分再拆期，于是每期
   固定多/少收 5 厘 —— 1000 元 12 期年利率 1%，计算器 1005.42、本程序
   1005.48，差额恰好是 ``n × 0.005``，与利率无关的系统性偏差。

运行：``cd backend && PYTHONPATH=. python3 ../backend/tests/plans_schedule_test.py``
（也兼容 pytest 收集）
"""
from __future__ import annotations

import datetime as dt
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domain.plans import (  # noqa: E402
    BASIS_360,
    BASIS_365,
    EQUAL_PAYMENT,
    EQUAL_PRINCIPAL,
    FLAT,
    INTEREST_FIRST,
    REPAY_METHODS,
    fit_schedule,
    round2,
    schedule,
    summary,
)

TWO = Decimal("0.01")


class _Plan:
    """``schedule`` 认识的最小计划对象（鸭子类型，不落 ORM）。"""

    def __init__(self, method: str, annual, periods: int, total: Decimal,
                 interval: str = "monthly", day_count_basis: str = "monthly"):
        self.repay_method = method
        self.periods = periods
        self.total_amount_minor = int(total * 100)
        self.fee_rate_micro = int(Decimal(str(annual)) * 1_000_000)
        self.paid_periods = 0
        self.start_date = dt.date(2026, 1, 1)
        self.interval = interval
        self.day_count_basis = day_count_basis


def annuity_payment(total: Decimal, rate: Decimal, periods: int) -> Decimal:
    """独立实现的等额本息月供公式（不 import 被测对象，避免同源错误）。"""
    if rate == 0:
        return total / periods
    growth = (1 + rate) ** periods
    return total * rate * growth / (growth - 1)


def test_equal_payment_matches_analytic_within_rounding():
    """总额必须落在解析解 ± n×1 分内，且**没有恒定方向的偏差**。

    容差取 n×1 分而不是 n×0.5 分：每期有「利息取整」与「本金取整」两处
    取整，各 ≤ 0.5 分。等额本息计算器给的是 ``n × 精确月供``（未取整连乘），
    与本口径天然差半分以内，属于分期逐期取整的固有差异，不是缺陷。
    """
    worst = Decimal(0)
    for periods in (1, 2, 12, 24, 60, 120, 360):
        for annual in ("0", "0.001", "0.003", "0.01", "0.031", "0.045", "0.08"):
            plan = _Plan(EQUAL_PAYMENT, annual, periods, Decimal(100000))
            rows = schedule(plan)
            rate = Decimal(annual) / 12
            exact = annuity_payment(Decimal(100000), rate, periods) * periods
            drift = abs(summary(plan)["grandTotal"] - exact)
            assert drift <= TWO * periods, (
                f"{periods} 期 / 年利率 {annual}：{summary(plan)['grandTotal']} "
                f"偏离解析解 {exact.quantize(TWO)} 达 {drift}"
            )
            worst = max(worst, drift)
    print(f"  等额本息 vs 解析解：最大偏差 {worst} 元 ✅")


def test_no_systematic_upward_bias():
    """修复前每期固定多收 5 厘，总额偏差**恒为正**；现在漂移应无方向性。"""
    drift_total = Decimal(0)
    count = 0
    for k in range(1, 13):
        plan = _Plan(EQUAL_PAYMENT, Decimal(k) / 1000, 12 * k, Decimal(100000))
        rate = Decimal(k) / 1000 / 12
        exact = annuity_payment(Decimal(100000), rate, 12 * k) * (12 * k)
        drift_total += summary(plan)["grandTotal"] - exact
        count += 1
    avg = drift_total / count
    assert abs(avg) < TWO, f"平均漂移 {avg} 元/单，仍存在系统性偏差"
    print(f"  平均漂移 {avg:+.4f} 元/单（无恒定方向）✅")


def test_schedule_invariants_all_methods():
    """四种方式 × 各期数 × 现实利率区间：本金严格平、总额自洽、无负值无负零。"""
    checked = 0
    for method in REPAY_METHODS:
        for periods in (1, 2, 12, 24, 60, 120, 360):
            for annual in ("0", "0.0005", "0.003", "0.005", "0.031", "0.045", "0.08"):
                total = Decimal(100000)
                plan = _Plan(method, annual, periods, total)
                rows = schedule(plan)
                info = summary(plan)
                principal_sum = sum((r["principal"] for r in rows), Decimal(0))
                fee_sum = sum((r["fee"] for r in rows), Decimal(0))
                label = f"{method} / {periods} 期 / 年利率 {annual}"
                assert principal_sum == total, f"{label}：本金合计 {principal_sum} ≠ {total}"
                assert info["grandTotal"] == total + fee_sum, f"{label}：总额与分期之和不符"
                for row in rows:
                    assert row["fee"] >= 0, f"{label}：第 {row['index']} 期负利息 {row['fee']}"
                    assert row["principal"] >= 0, f"{label}：第 {row['index']} 期负本金"
                    assert str(row["fee"]) != "-0.00", f"{label}：负零利息"
                    assert str(row["principal"]) != "-0.00", f"{label}：负零本金"
                checked += 1
    print(f"  不变量：{checked} 组组合全部通过 ✅")


def test_extreme_rate_does_not_stall_amortization():
    """年利率高到「每期利息 ≥ 月供」时也不能卡死（负本金 / 余额永不下降）。"""
    for annual in ("0.25", "0.5", "1"):
        plan = _Plan(EQUAL_PAYMENT, annual, 360, Decimal(1000))
        rows = schedule(plan)
        principal_sum = sum((r["principal"] for r in rows), Decimal(0))
        assert principal_sum == Decimal(1000), f"年利率 {annual}：本金未摊销完 {principal_sum}"
        assert all(r["fee"] >= 0 and r["principal"] >= 0 for r in rows)
        assert rows[-1]["principal"] > 0, f"年利率 {annual}：末期未还本"
    print("  极端年利率（25%/50%/100%）不卡死 ✅")


def equal_principal_reference(total: Decimal, annual: Decimal, periods: int) -> list[tuple]:
    """等额本金参考实现（教科书口径，余额**精确**递推，每期利息取整到分）。"""
    rate = annual / 12
    per_exact = total / periods
    remain, done, rows = total, Decimal(0), []
    for i in range(1, periods + 1):
        fee = round2(remain * rate)
        if i == periods:
            principal = round2(total - done)
        else:
            principal = round2(per_exact)
            done = done + principal
            remain = remain * (1 + rate) - per_exact
        rows.append((principal, fee))
    return rows


def test_equal_principal_interest_uses_exact_balance():
    """等额本金：利息必须按**精确余额**计，不能按「取整后的每期本金」推的余额。

    锁住 2026-10-10 的缺陷：1000 元 / 12 期 / 年利率 2% 少算 13 分利息，
    且每期都少 1~2 分（余额偏高）。这里与独立参考实现逐期比对。
    """
    for periods in (12, 24, 60, 360):
        for annual in ("0.01", "0.02", "0.031", "0.05"):
            total = Decimal(100000)
            plan = _Plan(EQUAL_PRINCIPAL, annual, periods, total)
            rows = schedule(plan)
            ref = equal_principal_reference(total, Decimal(annual), periods)
            for got, (p_ref, f_ref) in zip(rows, ref):
                assert got["fee"] == f_ref, (
                    f"{periods} 期 / 年利率 {annual}：第 {got['index']} 期利息 "
                    f"{got['fee']} ≠ 参考 {f_ref}"
                )
                assert got["principal"] == p_ref
    print("  等额本金逐期利息 = 精确余额口径 ✅")


def test_equal_principal_user_scenario():
    """用户报的第二个 case：1000 元 / 12 期 / 年利率 2% / 等额本金。

    修复前 1010.84（利息少算 0.13）；修复后应为 1010.97。
    """
    plan = _Plan(EQUAL_PRINCIPAL, "0.02", 12, Decimal(1000))
    info = summary(plan)
    assert info["interestTotal"] == Decimal("10.97"), info["interestTotal"]
    assert info["grandTotal"] == Decimal("1010.97"), info["grandTotal"]
    rows = schedule(plan)
    assert rows[0]["principal"] == Decimal("83.33") and rows[0]["fee"] == Decimal("1.67")
    assert rows[-1]["principal"] == Decimal("83.37"), rows[-1]
    assert sum((r["principal"] for r in rows), Decimal(0)) == Decimal(1000)
    print("  用户场景：等额本金 12 期年利率 2% → 总额 1010.97（每期本金 83.33、末期 83.37）✅")


def test_day_count_basis_changes_interest():
    """360 天与 365 天基准必须算出不同利息，且逐期利率随该期天数变化。

    背景：银行报价口径不一（360/365/折月）。这是**计划级属性** —— 基准日改的
    是利率本身、影响每一期，与「改某一期实际还款额」（只改剩余本金）不同。
    """
    for method in (EQUAL_PRINCIPAL, INTEREST_FIRST):
        basis_360 = _Plan(method, "0.031", 12, Decimal(100000),
                          day_count_basis=BASIS_360)
        basis_365 = _Plan(method, "0.031", 12, Decimal(100000),
                          day_count_basis=BASIS_365)
        rows_360, rows_365 = schedule(basis_360), schedule(basis_365)
        assert [r["fee"] for r in rows_360] != [r["fee"] for r in rows_365], method
        # 首期按「起始日 → 首个还款日」的实际天数（31 天）计息：3.1% × 31/360 ≠ 3.1% × 31/365
        r0 = rows_360[0]
        assert r0["fee"] == round2(Decimal(100000) * Decimal("0.031") * 31 / 360), r0
        # 逐期利率随天数变化（2 月只有 28 天）
        assert rows_360[1]["rate"] != rows_360[0]["rate"], rows_360[:2]
    print("  360 / 365 基准产出不同利息，且逐期利率随天数变化 ✅")


def test_equal_payment_ignores_day_count_basis():
    """等额本息的月供是合同固定额，换基准日**不得**改变结果。

    强行按基准日计息会让「合同额」与「按基准日算出来的息」互相矛盾，所以
    ``schedule`` 对等额本息强制回落按月，服务层也拒绝这种组合。
    """
    monthly = _Plan(EQUAL_PAYMENT, "0.031", 12, Decimal(100000))
    forced = _Plan(EQUAL_PAYMENT, "0.031", 12, Decimal(100000),
                   day_count_basis=BASIS_360)
    assert schedule(monthly) == schedule(forced), "等额本息不应受计息基准影响"
    print("  等额本息不受计息基准影响（月供合同固定）✅")


def test_user_reported_scenario():
    """用户报的原始 case：1000 元 / 12 期 / 年利率 1% / 等额本息。

    精确月供 83.785412，12 期连乘 1005.42（= 计算器口径）。
    本程序 1005.44：每期 83.79 + 末期 83.75 吸收分位残差，
    差 2 分来自「每期利息取整到分」——账本每笔必须是整分。
    """
    plan = _Plan(EQUAL_PAYMENT, "0.01", 12, Decimal(1000))
    rows = schedule(plan)
    info = summary(plan)
    assert [r["total"] for r in rows[:11]] == [Decimal("83.79")] * 11, rows[:2]
    assert sum((r["principal"] for r in rows), Decimal(0)) == Decimal(1000)
    assert info["grandTotal"] == Decimal("1005.44"), info["grandTotal"]
    exact = annuity_payment(Decimal(1000), Decimal(1) / 1200, 12) * 12
    assert abs(info["grandTotal"] - exact) <= TWO * 12, (info["grandTotal"], exact)
    print(f"  用户场景：每期 83.79、末期 83.75、总额 {info['grandTotal']}"
          f"（解析连乘 {exact.quantize(TWO)}，差 {info['grandTotal'] - exact.quantize(TWO)}）✅")


def test_legacy_flat_behaviour_unchanged():
    """老数据（flat + 总费率）行为不变：12000 元 12 期总费率 1.5% → 每期 15.00。"""
    plan = _Plan(FLAT, "0.015", 12, Decimal(12000))
    rows = schedule(plan)
    assert rows[0]["fee"] == Decimal("15.00"), rows[0]
    assert rows[0]["principal"] == Decimal("1000.00")
    assert summary(plan)["grandTotal"] == Decimal(12180)
    print("  flat 总费率 1.5% → 每期 15.00、总额 12180 ✅")


def test_zero_rate_equal_methods():
    """零利率时等额本息/等额本金退化为本金均摊，且无任何利息。"""
    for method in (EQUAL_PAYMENT, EQUAL_PRINCIPAL, FLAT):
        plan = _Plan(method, "0", 12, Decimal(1200))
        rows = schedule(plan)
        assert all(r["fee"] == 0 for r in rows), method
        assert sum((r["principal"] for r in rows), Decimal(0)) == Decimal(1200)
    print("  零利率退化正确 ✅")


def _obs(index, balance, principal, fee):
    return {"index": index, "balance": balance, "principal": principal, "fee": fee}


def test_fit_recovers_effective_rate_from_one_period():
    """**一期就能解出银行的真实年利率** —— 这是「改前面、后面自动对齐」的全部前提。

    银行按 6% 计息、合同写 5%：第 1 期余额 120000 实收利息 600 ⇒ 6%/12。
    拟合出来的必须是 6%，残差 0；否则后面每一期都会按合同利率偏差下去。
    """
    fit = fit_schedule([_obs(1, Decimal(120000), Decimal(10000), Decimal(600))],
                       method=EQUAL_PRINCIPAL, periods_per_year=12)
    assert abs(fit["annualRate"] - Decimal("0.06")) < Decimal("0.000001"), fit
    assert fit["residualTotal"] == 0 and fit["exact"] is True, fit
    # 均摊不产有效年利率（它的费用与余额无关）
    flat = fit_schedule([_obs(1, Decimal(120000), Decimal(10000), Decimal(600))],
                        method=FLAT, periods_per_year=12)
    assert flat["annualRate"] is None, flat
    print("  一期反解有效年利率 6%（合同 5%），残差 0 ✅")


def test_fit_is_robust_to_a_mistyped_period():
    """用户手抄数字偶有错：6 期里错 1 期，中位数拟合必须**不受影响**。

    这是选「中位数 + 最小二乘」而不是「直接用第一期」的理由 ——
    错一期的观测会把参数带偏，而用户不会知道自己抄错了。
    """
    good = [_obs(i, Decimal(120000 - (i - 1) * 10000), Decimal(10000),
                 round2((Decimal(120000 - (i - 1) * 10000) * Decimal("0.06") / 12)))
            for i in range(1, 7)]
    polluted = list(good)
    polluted[3] = _obs(4, Decimal(90000), Decimal(10000), Decimal(9999))   # 抄错
    a = fit_schedule(good, method=EQUAL_PRINCIPAL, periods_per_year=12)
    b = fit_schedule(polluted, method=EQUAL_PRINCIPAL, periods_per_year=12)
    assert abs(a["annualRate"] - b["annualRate"]) < Decimal("0.0001"), (a, b)
    assert b["residualTotal"] > 0, "有错值时残差必须非零（不能装作完全对齐）"
    print(f"  6 期错 1 期：拟合利率漂移 < 万分之一，残差如实转正 ✅")


def test_fit_detects_fixed_fee_above_one_cent():
    """每期固定费用：残差**量级**达到 1 分才认，否则宁可留 0。

    锁住一条曾经的假判据：原先写的是「残差必须同号才认」，实测**永远成立**
    （Theil–Sen 对单调数据的残差几乎总是同侧）—— 等于没有判据却让人以为有。
    真正的风险是把亚分级噪声拟合成每期都加的常数，所以只按量级拒。
    """
    obs = [_obs(i, Decimal(100000 - (i - 1) * 5000), Decimal(5000),
                 round2((Decimal(100000 - (i - 1) * 5000) * Decimal("0.04") / 12)
                        + Decimal("5")))
            for i in range(1, 7)]
    fit = fit_schedule(obs, method=EQUAL_PRINCIPAL, periods_per_year=12)
    assert fit["fixedFee"] == Decimal("5.00"), fit
    assert fit["residualMax"] < Decimal("0.005"), fit

    #: 亚分级噪声（±0.004）不得被拟合成每期固定费用
    noise = [_obs(i, Decimal(100000 - (i - 1) * 5000), Decimal(5000),
                  round2((Decimal(100000 - (i - 1) * 5000) * Decimal("0.04") / 12)
                         + (Decimal("0.004") if i % 2 else Decimal("-0.004"))))
             for i in range(1, 7)]
    fit2 = fit_schedule(noise, method=EQUAL_PRINCIPAL, periods_per_year=12)
    assert fit2["fixedFee"] == 0, fit2
    print("  固定费用：5.00 被识别；亚分级噪声不被误认为费用 ✅")


def test_fit_residual_is_uninformative_with_two_observations():
    """**只有 2 期时残差必然为 0** —— 2 个观测喂 2 个自由参数，模型是饱和的。

    这条不是缺陷而是必须说清的事实：此时 ``exact=True`` 不代表「对齐了」，
    只代表「拟合没误差」。所以接口与界面都必须把「观测期数」一起显示，
    免得用户拿 2 期当成「验证过」。
    """
    fit = fit_schedule([_obs(1, Decimal(100000), Decimal(5000), Decimal("333.33")),
                        _obs(2, Decimal(95000), Decimal(5000), Decimal("318.00"))],
                       method=EQUAL_PRINCIPAL, periods_per_year=12)
    assert fit["residualTotal"] == 0, fit
    assert fit["samples"] == 2, fit
    print("  2 期观测：残差恒为 0（模型饱和）⇒ 界面必须同时显示观测期数 ✅")


def test_fit_flat_needs_no_parameters():
    """均摊：每期手续费与余额无关 ⇒ **读一期即全表确定**，不拟合有效年利率。"""
    fit = fit_schedule([_obs(1, Decimal(12000), Decimal(1000), Decimal("20.00"))],
                       method=FLAT, periods_per_year=12)
    assert fit["perFee"] == Decimal("20.00"), fit
    assert fit["annualRate"] is None and fit["payment"] is None, fit
    assert fit["exact"] is True, fit
    print("  均摊：读一期即得每期手续费 20.00，无需拟合利率 ✅")


def test_fit_equal_payment_recovers_payment_too():
    """等额本息要拟合**两个**未知量：月供 + 利率。

    只解利率的话本金腿会整体错位而总额看着「差不多」——
    所以 ``payment`` 必须单独拟合出来。
    """
    payment = Decimal("8430.00")
    annual = Decimal("0.048")
    remain, obs = Decimal(100000), []
    for i in range(1, 5):
        fee = round2(remain * annual / 12)
        obs.append(_obs(i, remain, payment - fee, fee))
        remain = remain - (payment - fee)
    fit = fit_schedule(obs, method=EQUAL_PAYMENT, periods_per_year=12)
    assert fit["payment"] == payment, fit
    assert abs(fit["annualRate"] - annual) < Decimal("0.0001"), fit
    assert fit["exact"] is True, fit
    print("  等额本息：月供与利率同时拟合出来 ✅")


def test_fit_empty_is_safe():
    """没有观测时不得抛异常 —— 前端可能在还没选期时就调它。"""
    fit = fit_schedule([], method=EQUAL_PAYMENT, periods_per_year=12)
    assert fit["samples"] == 0 and fit["annualRate"] is None and fit["exact"] is False
    assert fit_schedule(None, method=FLAT, periods_per_year=12)["samples"] == 0
    print("  空观测安全返回 ✅")


if __name__ == "__main__":
    print("排期算法回归：")
    test_equal_payment_matches_analytic_within_rounding()
    test_no_systematic_upward_bias()
    test_equal_principal_interest_uses_exact_balance()
    test_equal_principal_user_scenario()
    test_day_count_basis_changes_interest()
    test_equal_payment_ignores_day_count_basis()
    test_schedule_invariants_all_methods()
    test_extreme_rate_does_not_stall_amortization()
    test_user_reported_scenario()
    test_legacy_flat_behaviour_unchanged()
    test_zero_rate_equal_methods()
    print("口径校准回归：")
    test_fit_recovers_effective_rate_from_one_period()
    test_fit_is_robust_to_a_mistyped_period()
    test_fit_detects_fixed_fee_above_one_cent()
    test_fit_residual_is_uninformative_with_two_observations()
    test_fit_flat_needs_no_parameters()
    test_fit_equal_payment_recovers_payment_too()
    test_fit_empty_is_safe()
    print("\n全部通过 ✅")
