"""汇率中间价与结算汇率解析。

职责
----
* 每日汇率中间价（``fx_rates`` 表）的读取与结算汇率默认值解析。
* 结算汇率来源目前仅 ``mid``（中间价），但通过 ``settlement_rate_source``
  这一设置项在架构上预留下一步扩展（银行牌价 / 手动指定等）。
* ``preview_exchange`` 给「记一笔 · 兑币」表单做即时反馈，**不落库**，
  但复用的折算函数与落库路径完全一致，因此表单里看到的数字就是最终落库的数字。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ..domain.double_entry import base_minor
from ..domain.money import RATE_SCALE, from_micro, from_minor, to_micro, to_minor
from ..repositories.repos import Repositories

MID_SOURCE = "mid"


def mid_rate_micro(repos: Repositories, currency: str, on_date: dt.date | None = None) -> int:
    """某币种在指定日期（含）之前最近一条中间价；无则回退 Currency.rate。"""
    code = (currency or "").strip().upper()
    if not code:
        return 1_000_000
    on_date = on_date or dt.date.today()
    row = repos.fx_rates.latest(code, before=on_date)
    if row is not None:
        return int(row.rate_micro or 0)
    cur = repos.currencies.get(code)
    if cur is not None:
        return int(cur.rate_micro or 1_000_000)
    return 1_000_000


def resolve_settlement_rate(
    repos: Repositories,
    currency: str,
    on_date: dt.date | None = None,
    explicit: Decimal | str | float | None = None,
) -> int:
    """解析一笔交易的结算汇率（微单位）。

    优先使用显式传入的汇率；否则按设置中的结算汇率来源解析，
    当前仅支持 ``mid``（中间价）。
    """
    if explicit is not None:
        rate = Decimal(str(explicit))
        if rate > 0:
            return to_micro(rate)

    source = repos.settings.get_singleton().settlement_rate_source or MID_SOURCE
    if source == MID_SOURCE:
        return mid_rate_micro(repos, currency, on_date)

    # 预留：未来可在此按 source 分派其它汇率来源
    return mid_rate_micro(repos, currency, on_date)


def mid_rate_map(repos: Repositories, on_date: dt.date | None = None) -> dict[str, int]:
    """币种 -> 本位币汇率（优先当日中间价）。

    ⚠️ **不要直接拿它去估值**：它不认识「证券没有行情」这回事，证券会掉到
    兜底 1e6（单价 1）。估值 / 折算一律走
    :func:`services.balances.valuation_price_map` —— 那是唯一的取价出口，
    多一条链就多一次「账户页与净资产对不上」的机会。
    """
    return {
        c.code: mid_rate_micro(repos, c.code, on_date)
        for c in repos.currencies.list()
    }


# ------------------------------------------------------------------
# 兑币（exchange）折算与汇兑损益
# ------------------------------------------------------------------
def base_rate_micro(
    repos: Repositories,
    code: str,
    base_currency: str,
    on_date: dt.date | None = None,
) -> int:
    """某币种折本位币的汇率（微单位）。本位币对自己恒为 1，
    避免中间价表里混入的历史脏数据影响折算。"""
    if not code or code == base_currency:
        return 1_000_000
    return mid_rate_micro(repos, code, on_date)


def rate_for(repos: Repositories, base_currency: str):
    """返回 ``(币种, 日期) -> 折本位币汇率`` 的取值函数。

    注入给 ``domain.double_entry.build_journal``，让分录生成保持零 IO、
    同时保证「本位币恒为 1」这条口径在分录与预览两侧完全一致。
    """

    def resolve(code: str, on_date: dt.date | None = None) -> int:
        return base_rate_micro(repos, code, base_currency, on_date)

    return resolve


def cross_rate_micro(
    repos: Repositories,
    from_currency: str,
    to_currency: str,
    on_date: dt.date | None = None,
) -> int:
    """转出币种 -> 转入币种 的交叉汇率（微单位）。

    两个币种的汇率都以本位币为基准，因此
    1 单位转出币种 = ``from_rate / to_rate`` 单位转入币种。
    例：USD 7.10、GBP 9.10 -> 1 USD = 0.7802 GBP。
    """
    from_code = (from_currency or "").strip().upper()
    to_code = (to_currency or "").strip().upper()
    if from_code == to_code:
        return 1_000_000
    base_currency = repos.settings.get_singleton().base_currency
    from_rate = base_rate_micro(repos, from_code, base_currency, on_date)
    to_rate = base_rate_micro(repos, to_code, base_currency, on_date)
    if not to_rate:
        return 1_000_000
    return int((Decimal(from_rate) * RATE_SCALE / Decimal(to_rate)).quantize(Decimal(1)))


def preview_exchange(
    repos: Repositories,
    from_currency: str,
    to_currency: str,
    *,
    on_date: dt.date | None = None,
    amount: Decimal | str | float | None = None,
    to_amount: Decimal | str | float | None = None,
) -> dict:
    """兑币表单的即时反馈（纯推算，不落库）。

    与落库口径严格一致：汇率取 ``base_rate_micro``、本位币金额取 ``base_minor``、
    建议转入金额与 ``ledger._prepare_transaction`` 的换汇分支用同一公式、
    汇兑损益与 ``double_entry.build_journal`` 的换汇分支用同一公式，
    因此表单上看到的数字就是最终落库的数字。

    :param amount: 转出金额（转出币种），可选；不填则只回汇率参考
    :param to_amount: 转入金额（转入币种），可选；缺省时取中间价推算的建议值
    :return: ``fxGain`` = **已实现汇兑损益**，正为收益、负为损失，与净资产变动同向
    """
    on_date = on_date or dt.date.today()
    from_code = (from_currency or "").strip().upper()
    to_code = (to_currency or "").strip().upper()
    base_currency = repos.settings.get_singleton().base_currency

    from_rate_micro = base_rate_micro(repos, from_code, base_currency, on_date)
    to_rate_micro = base_rate_micro(repos, to_code, base_currency, on_date) or 1_000_000
    cross_micro = cross_rate_micro(repos, from_code, to_code, on_date)

    payload: dict = {
        "fromCurrency": from_code,
        "toCurrency": to_code,
        "baseCurrency": base_currency,
        "date": on_date.isoformat(),
        "fromRate": float(from_micro(from_rate_micro)),
        "toRate": float(from_micro(to_rate_micro)),
        "crossRate": float(from_micro(cross_micro)),
        "amount": None,
        "baseAmount": None,
        "suggestedToAmount": None,
        "toAmount": None,
        "toBaseAmount": None,
        "fxGain": None,
    }

    if amount is None:
        return payload

    amount_minor = to_minor(amount)
    from_base_minor = base_minor(amount_minor, from_rate_micro)
    suggested_minor = to_minor(from_minor(from_base_minor) / from_micro(to_rate_micro))
    to_amount_minor = to_minor(to_amount) if to_amount is not None else suggested_minor
    to_base_minor = base_minor(to_amount_minor, to_rate_micro)

    payload.update({
        "amount": float(from_minor(amount_minor)),
        "baseAmount": float(from_minor(from_base_minor)),
        "suggestedToAmount": float(from_minor(suggested_minor)),
        "toAmount": float(from_minor(to_amount_minor)),
        "toBaseAmount": float(from_minor(to_base_minor)),
        "fxGain": float(from_minor(to_base_minor - from_base_minor)),
    })

    return payload
