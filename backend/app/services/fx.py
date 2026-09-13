"""汇率中间价与结算汇率解析。

职责
----
* 每日汇率中间价（``fx_rates`` 表）的读取与结算汇率默认值解析。
* 结算汇率来源目前仅 ``mid``（中间价），但通过 ``settlement_rate_source``
  这一设置项在架构上预留下一步扩展（银行牌价 / 手动指定等）。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from ..domain.money import to_micro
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
    """币种 -> 本位币汇率（优先当日中间价），用于净资产与统计折算。"""
    return {
        c.code: mid_rate_micro(repos, c.code, on_date)
        for c in repos.currencies.list()
    }