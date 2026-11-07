# AI生成
"""月末结账：期间工具 + 损益结转计划 + 结转凭证（纯函数，零 IO）。

结账是什么
----------
一次月末结账做两件事：

1. **封存期间** —— 该自然月内的流水不能再增删改恢复（守卫在
   ``services/closing.assert_period_open``，本模块只提供期间字符串工具）；
2. **结转损益** —— 把**所有损益科目**（收入 / 支出两棵树上的每个叶子，含
   ``inc_invest``「理财收益」承接下来的已实现投资损益，以及 ``gl_fx`` 汇兑损益）
   的余额结转到 ``gl_closing``（结转损益）权益科目，使这些科目在**该期末**归零。
   这是复式记账里「本期利润进权益」那一步。

两条不可动摇的口径
------------------
**① 结转额必须与分录行逐分相等。**
结转的用途是把 gl_income / gl_expense / gl_fx 的余额对冲成 0，所以金额只能取
``transactions.base_amount_minor``（写库时按**交易日**汇率冻结的那个数）与
``double_entry.exchange_gain_minor``（生成 gl_fx 行的同一个算式）。
换成统计页那套「按当前中间价重估」的口径，结账后科目就会留下残额 ——
不报错，只是试算平衡表里永远挂着余额。

**② 结转额取「累计未结转额」，不是「本期发生额」。**
计划按期间升序推进，每遇到一个已结账期间就把累计额结转掉并清零。连续逐月结账时
两者等价；``schedule`` 保留累计推进是为了让增量重算、空月份与历史数据共用同一段算法。
**对外结账 API 已强制按月顺序**（``evaluate_close_order``），正常路径不会跳结更早的
可见期间，``sweepsEarlier`` 不应被当成「允许跳月」的依据。

金额一律用**最小单位整数**，与库内其它地方一致。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from collections.abc import Collection
from typing import Callable, Iterable, Mapping, Sequence

from .balances import EXCHANGE, EXPENSE, INCOME, SELL, SHARE_RELEASE
from .catalog import INVEST_PNL_ACCOUNT
from .cycles import make_date
from .catalog import resolve_scoped_id
from .double_entry import (
    CLOSING,
    CLOSING_PREFIX,
    CREDIT,
    DEBIT,
    FALLBACK_EXPENSE,
    FALLBACK_INCOME,
    GL_CLOSING,
    GL_FX,
    VOUCHER,
    exchange_gain_minor,
    line,
    pnl_account_id,
)

#: 会计期间格式：自然月 ``YYYY-MM``
PERIOD_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

#: 月末结账 API 的稳定错误码闭集（架构 §13.8.5）。
#: 服务层只从这里取 code，禁止在 router / service 里手写字符串。
CLOSING_ERROR_CODES: dict[str, int] = {
    "invalid_period": 400,
    "closing_not_supported": 404,
    "closing_role_required": 403,
    "period_not_closed": 404,
    "period_already_closed": 409,
    "period_not_started": 409,
    "earlier_period_open": 409,
    "later_period_closed": 409,
    "preview_stale": 409,
    "ledger_has_closed_periods": 409,
}

#: 预览令牌的摘要输入（顺序无关，canonical JSON 会排序）。
PREVIEW_TOKEN_FIELDS: tuple[str, ...] = (
    "period", "periodStart", "periodEnd", "transactionCount",
    "income", "expense", "net", "fxGain", "fxLoss", "fxNet",
    "carryIncome", "carryExpense", "carryNet",
    "openingNetWorth", "closingNetWorth", "sweptPeriods",
)

#: 结账时用的本位币汇率（本位币折本位币恒为 1）
BASE_RATE_MICRO = 1_000_000

#: 结转计划的三个金额桶：(本期发生额 / 本次结转额) 的键
_BUCKETS = ("income", "expense", "fxGain", "fxLoss")


# ------------------------------------------------------------------
# 期间工具
# ------------------------------------------------------------------
def parse_period(value: str) -> tuple[int, int]:
    """``"2026-08"`` -> ``(2026, 8)``；格式不对抛 ``ValueError``。"""
    match = PERIOD_RE.match(str(value or "").strip())
    if match is None:
        raise ValueError(f"期间格式应为 YYYY-MM，收到：{value!r}")
    return int(match.group(1)), int(match.group(2))


def period_of(value: dt.date) -> str:
    """日期 -> 其所属会计期间。"""
    return f"{value.year:04d}-{value.month:02d}"


def period_bounds(period: str) -> tuple[dt.date, dt.date]:
    """期间的起止日（含）。"""
    year, month = parse_period(period)
    # make_date 会把 month=12 的下一个月归一化到次年 1 月，月末不用再分叉
    return make_date(year, month - 1, 1), make_date(year, month, 1) - dt.timedelta(days=1)


def period_label(period: str) -> str:
    year, month = parse_period(period)
    return f"{year} 年 {month} 月"


# ------------------------------------------------------------------
# 结账 / 反结账顺序判定（纯函数，零 IO）
# ------------------------------------------------------------------
def _today_period(today: dt.date | dt.datetime | str) -> str:
    if isinstance(today, (dt.date, dt.datetime)):
        return period_of(today.date() if isinstance(today, dt.datetime) else today)
    return str(today)[:7]


def _decision(*, allowed: bool, reason: str, code: str | None,
              periods: Collection[str] = (), message: str = "") -> dict:
    return {
        "allowed": allowed,
        "reason": reason,
        "code": code,
        "periods": sorted({str(p) for p in periods}),
        "message": message,
    }


def evaluate_close_order(period: str, closed_periods: Collection[str],
                         visible_periods: Collection[str],
                         today: dt.date | dt.datetime | str) -> dict:
    """判定某期间能否结账（架构 §13.5.2）。

    两个方向都必须挡：更早的可见期间未结账（跳月）与更晚的可见期间已结账
    （补结倒序）。判定只依赖注入的集合与 ``today``，不读库、不读当前时间。
    """
    parse_period(period)
    closed = {str(p) for p in (closed_periods or ())}
    visible = {str(p) for p in (visible_periods or ())}
    if period in closed:
        return _decision(allowed=False, reason="already_closed",
                         code="period_already_closed",
                         message="该期间已结账，无需重复操作")
    if period > _today_period(today):
        return _decision(allowed=False, reason="future_period",
                         code="period_not_started",
                         message="该期间尚未开始，不能对未来期间结账")
    earlier = sorted(p for p in visible if p < period and p not in closed)
    if earlier:
        return _decision(
            allowed=False, reason="earlier_period_open",
            code="earlier_period_open", periods=earlier,
            message="请先结账更早期间：" + "、".join(earlier),
        )
    later = sorted(p for p in closed if p > period)
    if later:
        return _decision(
            allowed=False, reason="later_period_closed",
            code="later_period_closed", periods=later,
            message="存在更晚的已结账期间，请先按逆序反结账：" + "、".join(later),
        )
    return _decision(allowed=True, reason="allowed", code=None)


def evaluate_reopen_order(period: str, closed_periods: Collection[str],
                          visible_periods: Collection[str]) -> dict:
    """判定某期间能否反结账（架构 §13.5.3）：只允许撤销最后一个已结账可见期间。"""
    parse_period(period)
    closed = {str(p) for p in (closed_periods or ())}
    visible = {str(p) for p in (visible_periods or ())}
    if period not in closed:
        return _decision(allowed=False, reason="not_closed",
                         code="period_not_closed",
                         message="该期间尚未结账")
    later = sorted(p for p in closed if p > period and p in visible)
    if later:
        return _decision(
            allowed=False, reason="later_period_closed",
            code="later_period_closed", periods=later,
            message="请先反结账更晚期间：" + "、".join(later),
        )
    return _decision(allowed=True, reason="allowed", code=None)


def preview_token(snapshot: Mapping, closed_periods: Collection[str] = ()) -> str:
    """由同一份预览快照生成 canonical JSON + SHA-256 令牌（架构 §13.6.3）。

    令牌只用于拒绝「确认了旧数据」，不参与金额计算。输入字段固定为
    :data:`PREVIEW_TOKEN_FIELDS`，再加排序后的 ``closedPeriods``。
    """
    payload = {field: snapshot.get(field) for field in PREVIEW_TOKEN_FIELDS}
    swept = payload.get("sweptPeriods") or []
    payload["sweptPeriods"] = sorted(str(p) for p in swept)
    payload["closedPeriods"] = sorted(str(p) for p in (closed_periods or ()))
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------
# 结转计划
# ------------------------------------------------------------------
def _empty_bucket() -> dict:
    return {key: 0 for key in _BUCKETS}


def empty_pending() -> dict:
    """空白的「累计未结转损益桶」（含逐科目明细）。

    增量重算的边界快照里就存这一份结构：它是 :func:`schedule` 里 ``pending``
    的同一形状，因此「从快照继续累加」与「从账本首期累加」走的是同一段代码。
    """
    pending = _empty_bucket()
    pending["accounts"] = {}
    return pending


def apply_flows(pending: dict, flows: Mapping[str, int] | None) -> dict:
    """把一个期间的**发生额桶**并入累计未结转桶（原样返回同一个 dict）。

    :param flows: ``schedule`` 项里的 ``flows``（含 ``accounts`` 逐科目明细）。
        ``accounts`` 允许缺失 —— 早期调用方只关心四个金额桶。

    🚨 这是全仓**唯一**的「累计未结转损益」推进实现：:func:`schedule` 的逐期循环
    与增量重算的逐期前推都必须调它。另写一份累加（哪怕逐字抄）就会在
    「漏结账期间顺带结转」这类分支上与这里分叉，而分叉表现为结账后损益科目
    留下残额 —— 不报错。
    """
    flows = flows or {}
    for key in _BUCKETS:
        pending[key] = pending.get(key, 0) + int(flows.get(key, 0) or 0)
    accounts = pending.setdefault("accounts", {})
    for acc_id, signed in (flows.get("accounts") or {}).items():
        accounts[acc_id] = accounts.get(acc_id, 0) + int(signed or 0)
    return pending


def pending_from(seed: Mapping[str, int] | None) -> dict:
    """把快照里的 pending 归一成 :func:`empty_pending` 的形状（深拷贝，不改入参）。"""
    pending = empty_pending()
    if not seed:
        return pending
    for key in _BUCKETS:
        pending[key] = int(seed.get(key, 0) or 0)
    for acc_id, signed in (seed.get("accounts") or {}).items():
        pending["accounts"][acc_id] = int(signed or 0)
    return pending


def _accumulate(bucket: dict, account_id: str, signed_minor: int) -> None:
    """往某个期间桶里累加**单个损益科目**的发生额。

    ``signed_minor`` 用**分录原始符号**（借正贷负）：收入科目的对手腿是贷方记
    ``-amount``，支出科目的对手腿是借方记 ``+amount``。结转时取反即可对冲，
    不需要知道这个科目到底是收入还是支出。
    """
    accounts = bucket.setdefault("accounts", {})
    accounts[account_id] = accounts.get(account_id, 0) + signed_minor


def schedule(
    accounts: Sequence,
    transactions: Iterable,
    *,
    base_currency: str,
    rate_for: Callable[[str, dt.date | None], int],
    closed_periods: Iterable[str] = (),
    sell_costs: Mapping[str, int] | None = None,
    scope: str | None = None,
    voucher_lines_of: Callable[[str], list] | None = None,
    seed_pending: Mapping[str, int] | None = None,
    forced_periods: Iterable[str] = (),
) -> list[dict]:
    """按月生成结转计划：每期的损益发生额 + 本次实际结转额。

    :param closed_periods: 视为**已结账**的期间集合。预览「尚未结账的某月」时
        把它临时并进来，就能得到「如果现在结账，会结转多少」——
        预览与落库因此共用同一段代码，不会出现两套口径。
    :param sell_costs: 交易 id -> 该笔卖出的结转成本（本位币最小单位），
        由 ``domain/cost_basis`` 算出后注入。它的差额就是**已实现投资损益**，
        必须参与结转 —— 少了它，``inc_invest`` 在结账后会永久挂着余额。
    :param seed_pending: **增量重算的起始累计未结转桶**（上期期末快照里的 ``pendingPnl``）。
        缺省 ``None`` = 从零开始（全量口径，行为与历史一致）。传了它就等于「账本在这批
        流水之前已经有这些未结转损益」，:func:`apply_flows` 会从这份状态继续推进。
    :param forced_periods: 必须出现在计划里的期间（即使没有流水、也没结账）。
        增量重算按 ``[from, to]`` 逐期推进时需要它来保证**连续不跳期**。
    :param scope: 系统科目 id 的**作用域 token**（``l_<账本id 短串>``；
        账本化之前的库是 ``u_<uid>``）。**兜底科目必须先按它加域**（见下方说明），
        不传就等于无认证场景（id 不加域）。由调用方从 ``Repositories.scope_token``
        取，本模块不自己推断。
    :return: 按期间升序，每项::

        {
          "period": "2026-08",
          "label": "2026 年 8 月",
          "start": date, "end": date,
          "transactionCount": 12,
          # 本期发生额（分身本位币最小单位，含汇兑损益的两个方向）
          "flows":     {"income","expense","fxGain","fxLoss"},
          "closed":    True,
          # 只有 closed=True 才有：本次结转出去的金额（累计未结转额）
          "carry":     {"income","expense","fxGain","fxLoss"},
          "sweepsEarlier": False,   # 结转额 > 本期发生额 = 顺带结掉了更早的未结账期间
          "sweptPeriods": [],       # 顺带结掉的那些更早期间（界面据此提示用户）
        }

    注意 ``flows`` / ``carry`` 都是**本位币最小单位**（方向由分录行表达的原始正数），
    与分录行一一对应，可直接相减校验。
    """
    account_map = {a.id: a for a in accounts}

    # 🚨 兜底科目**必须先加域再比对**，否则多用户库上必然结账失败（不是数字错，是 500）。
    # 库里账户 id 一律是 ``<base>__<scope>``，拿未加域的裸常量 ``"inc_invest"`` 去
    # ``account_map`` 里找**永远不命中** ⇒ 退回 ``"root_income"``，那也是库里不存在的
    # 裸 id ⇒ 结转凭证挂在空科目上 ⇒ ``journal_lines.account_id`` 外键报错。
    # 这段判据与 ``double_entry.build_journal`` 逐字一致，两边分叉的表现是
    # 「结账后损益科目不归零」或「结账直接 500」，都不会自己报出口径问题。
    fb_income = resolve_scoped_id(FALLBACK_INCOME, account_map, scope)
    fb_expense = resolve_scoped_id(FALLBACK_EXPENSE, account_map, scope)
    invest_pnl = resolve_scoped_id(INVEST_PNL_ACCOUNT, account_map, scope)
    # 已实现投资损益的承接科目（与 double_entry 同一判据：科目被删则退回收入根）
    invest_account = invest_pnl if invest_pnl in account_map else fb_income

    flows: dict[str, dict] = {}

    def slot(period: str) -> dict:
        bucket = flows.setdefault(period, _empty_bucket())
        # 结转凭证必须**逐科目**出。以前「只给 gl_income / gl_expense 各来一行」
        # 那条规则在分类成树之后就不成立了 —— 现在每一笔流水挂在各自的分类科目上，
        # 少转任何一个科目，试算平衡表就会永久挂着残额。
        bucket.setdefault("count", 0)
        bucket.setdefault("accounts", {})
        return bucket

    for tx in transactions:
        bucket = slot(period_of(tx.date))
        bucket["count"] += 1
        amount = int(tx.base_amount_minor or 0)
        if tx.type == INCOME:
            bucket["income"] += amount
            _accumulate(bucket, pnl_account_id(
                tx, account_map, "income", fb_income), -amount)
        elif tx.type == SHARE_RELEASE:
            # 收入分摊的「摊销确认收入」腿：它**就是**收入，必须并入本期损益，
            # 也必须逐科目累积 —— 否则结账后主营业务收入永远冲不平，
            # 试算平衡表挂一条消不掉的残额（且不报错，只是「结账后还有余额」）。
            #
            # 🚨 科目取 ``to_account_id``（贷方腿），**不是** ``category``：
            # 收入分摊的贷方腿才是收入科目，而 ``category`` 记的是收入科目 id
            # —— 两者当前同值，但取错的话一旦将来允许「一个计划摊到多个收入科目」
            # 就会静默挂到错的科目上。取贷方腿是复式记账的直译，不依赖任何约定。
            #
            # ``share_receipt`` / ``share_refund`` 刻意**不**进这里：前者不确认
            # 任何损益（只是资产与负债同增），后者冲销的是负债余额，两者都不该
            # 改变本期利润。漏掉它们的后果正是「不该结的也结了」。
            income_account = tx.to_account_id or pnl_account_id(
                tx, account_map, "income", fb_income)
            bucket["income"] += amount
            _accumulate(bucket, income_account, -amount)
        elif tx.type == EXPENSE:
            bucket["expense"] += amount
            _accumulate(bucket, pnl_account_id(
                tx, account_map, "expense", fb_expense), amount)
        elif tx.type == EXCHANGE:
            # 兑币的损益在 gl_fx 上：正 = 收益（贷）、负 = 损失（借）
            gain = exchange_gain_minor(
                tx,
                account_map.get(tx.to_account_id) if tx.to_account_id else None,
                rate_for,
                base_currency=base_currency,
            )
            if gain > 0:
                bucket["fxGain"] += gain
            elif gain < 0:
                bucket["fxLoss"] += -gain
        elif tx.type == SELL:
            # 已实现投资损益 = 实收 − 结转成本。**正进收入桶、负进支出桶**：
            # 它是损益的一部分，必须并入本期利润，也要逐科目累积到 inc_invest，
            # 否则结账后该科目的余额永远冲不平（试算平衡表挂一条消不掉的残额）。
            cost = None if sell_costs is None else sell_costs.get(tx.id)
            if cost is None:
                continue
            pnl = amount - int(cost)
            if pnl > 0:
                bucket["income"] += pnl
            elif pnl < 0:
                bucket["expense"] += -pnl
            _accumulate(bucket, invest_account, -pnl)

        elif tx.type == VOUCHER:
            # 借贷记账凭证：损益科目（收入 / 支出）的发生额从**凭证行**取 ——
            # 一张凭证可能同时含资产负债腿与损益腿（如「借 应收账款 / 贷 主营
            # 业务收入」），只把损益部分计入本期利润。符号约定与 INCOME /
            # EXPENSE 分支逐字一致：**分录原始符号**（借正贷负）进
            # ``_accumulate``（收入科目贷记 -amount、支出科目借记 +amount，
            # 结转取反即可对冲）；``flows`` 桶记**正数发生额**（贷方收入 +
            # 借方支出，反方向的冲销行允许为负 —— 与「红字冲销」同一语义）。
            # 资产负债腿**不进**任何桶 —— 它们不改变本期利润。
            if voucher_lines_of is None:
                continue
            for row in voucher_lines_of(tx.id) or []:
                if not row.account_id or row.direction not in (DEBIT, CREDIT):
                    continue
                row_account = account_map.get(row.account_id)
                nature = (getattr(row_account, "nature", "") or "") if row_account else ""
                if nature not in ("income", "expense"):
                    continue
                row_base = int(row.base_amount_minor or 0)
                signed = row_base if row.direction == DEBIT else -row_base
                # 发生额 = 与科目正常方向同号的部分；冲销行（收入借记 /
                # 支出贷记）取负，等价于红字
                if nature == "income":
                    bucket["income"] += -signed
                else:
                    bucket["expense"] += signed
                _accumulate(bucket, row.account_id, signed)

    closed = set(closed_periods or ())
    # 已结账但一条流水都没有的期间也要出现在计划里（空凭证会跳过，但期间状态要可见）
    for period in closed:
        slot(period)
    # 增量重算要求「连续不跳期」：区间内每个期间都要有项，否则余额与结转会断链
    for period in forced_periods or ():
        slot(period)

    pending = pending_from(seed_pending)
    pending_periods: list[str] = []
    out: list[dict] = []
    for period in sorted(flows):
        bucket = flows[period]
        apply_flows(pending, bucket)
        if bucket["count"]:
            pending_periods.append(period)
        start, end = period_bounds(period)
        item = {
            "period": period,
            "label": period_label(period),
            "start": start,
            "end": end,
            "transactionCount": bucket["count"],
            "flows": {key: bucket[key] for key in _BUCKETS},
            # 逐科目的原始符号发生额（:func:`apply_flows` 需要的第二半）；
            # 与 ``flows`` 一起构成完整的期间发生额，缺它就无法逐期推进累计桶。
            "flowAccounts": dict(bucket.get("accounts", {})),
            "closed": period in closed,
            "carry": None,
            "sweepsEarlier": False,
            "sweptPeriods": [],
        }
        if item["closed"]:
            item["carry"] = {key: pending[key] for key in _BUCKETS}
            #: 累计未结转的**逐科目**发生额（分录原始符号），供 entries_from_schedule
            #: 生成一张「每个非零损益科目一行」的结转凭证。
            item["carry"]["accounts"] = dict(pending.get("accounts", {}))
            # 结转额 ≠ 本期发生额 => 之前有期间没结账，这次一并结转了
            item["sweepsEarlier"] = any(
                item["carry"][key] != bucket[key] for key in _BUCKETS
            )
            item["sweptPeriods"] = [p for p in pending_periods if p != period]
            pending = empty_pending()
            pending_periods = []
        out.append(item)
    return out


def find(schedule_rows: Sequence[Mapping], period: str) -> dict | None:
    """从计划里取出某个期间的那一项。"""
    for row in schedule_rows:
        if row["period"] == period:
            return dict(row)
    return None


def net_minor(bucket: Mapping[str, int] | None) -> int:
    """损益净额（最小单位，正 = 利润）：收入 + 汇兑收益 − 费用 − 汇兑损失。"""
    if not bucket:
        return 0
    return (bucket.get("income", 0) + bucket.get("fxGain", 0)
            - bucket.get("expense", 0) - bucket.get("fxLoss", 0))


# ------------------------------------------------------------------
# 结转凭证
# ------------------------------------------------------------------
def entries_from_schedule(
    schedule_rows: Sequence[Mapping],
    *,
    base_currency: str,
    scope: str | None = None,
    known_ids: Collection[str] = (),
) -> list[dict]:
    """把结转计划变成凭证（``source_type="closing"``）。

    **每个非零损益科目一行**，把它的累计余额对冲成 0，最后用差额（即本期利润）
    打进 ``gl_closing``：

    ======================  =====  =============================  ===================
    科目                    方向    金额                          作用
    ======================  =====  =============================  ===================
    各收入叶子科目          借      各自的累计贷方发生额            对冲贷方余额
    各支出叶子科目          贷      各自的累计借方发生额            对冲借方余额
    gl_fx                  看符号   ±汇兑损益净额                  对冲汇兑损益
    gl_closing             看符号   差额                           利润进权益
    ======================  =====  =============================  ===================

    为什么必须逐科目、而不能再像从前那样「收支各一行」：
    分类升级成科目树之后，每笔流水都挂在**各自的**分类科目上。只转两个汇总科目，
    那些叶子科目的余额就永远留在账上 —— 不报错，只是试算平衡表挂着一条又一条
    历史残额，结账也就失去了「本期归零」的意义。

    父科目不需要单独结转：它们自身不装钱（见 ``domain/hierarchy``），
    累计发生额恒为 0，自然被 ``if not signed: continue`` 跳过。

    借贷必然自平：所有科目行之和 + fx 行 + 差额行 = 0。
    金额全为 0 的期间不生成凭证（空凭证只会污染凭证明细页）。

    :param known_ids: 该账本**库里真实存在**的科目 id 集合。``schedule_rows`` 里
        逐科目的 id 直接来自流水（一定存在），但 ``gl_fx`` / ``gl_closing`` 是
        **推导**出来的 —— 老账本的后缀是历史 ``__u_<uid>``，推导值在库里不存在，
        挂上去就是 ``journal_lines.account_id`` 外键报错（结账 500）。
        缺省空集合 = 不解析，退回旧的纯推导行为。
    """
    account_ids = set(known_ids)
    gl_fx = resolve_scoped_id(GL_FX, account_ids, scope)
    gl_closing = resolve_scoped_id(GL_CLOSING, account_ids, scope)
    out: list[dict] = []
    for item in schedule_rows:
        carry = item.get("carry")
        if not carry:
            continue
        per_account = {k: int(v) for k, v in (carry.get("accounts") or {}).items()}
        fx = int(carry.get("fxGain", 0)) - int(carry.get("fxLoss", 0))
        if not (per_account or fx):
            continue

        lines: list[dict] = []
        swung = 0
        # 排序保证同一期间的结转凭证行序稳定 —— 凭证本身容忍乱序，但重建分录时
        # 每次行序不同，凭证明细页就会产生一堆没有意义的 diff。
        for account_id in sorted(per_account):
            signed = per_account[account_id]
            if not signed:
                continue
            # 取反对冲：原来借方(+)的改为贷方，原来贷方(-)的改为借方
            direction = DEBIT if signed < 0 else CREDIT
            lines.append(line(account_id, direction, base_currency,
                              abs(signed), -signed, BASE_RATE_MICRO))
            swung += -signed

        if fx:
            # gl_fx 原来的符号是「收益贷记」，结转必须反过来：收益时借记
            direction = DEBIT if fx > 0 else CREDIT
            amount = abs(fx)
            lines.append(line(gl_fx, direction, base_currency, amount,
                              amount if fx > 0 else -amount, BASE_RATE_MICRO))
            swung += fx

        # 本期利润：收入 − 支出 + 汇兑损益，落到权益

        equity_signed = -swung
        if equity_signed:
            direction = DEBIT if equity_signed > 0 else CREDIT
            lines.append(line(gl_closing, direction, base_currency,
                              abs(equity_signed), equity_signed, BASE_RATE_MICRO))

        out.append({
            "source_type": CLOSING,
            "source_id": CLOSING_PREFIX + item["period"],
            "date": item["end"],
            "description": f"月末结账 · {item['label']} 结转损益",
            "lines": lines,
        })
    return out


def closing_entries(
    accounts: Sequence,
    transactions: Iterable,
    *,
    base_currency: str,
    rate_for: Callable[[str, dt.date | None], int],
    closed_periods: Iterable[str] = (),
    sell_costs: Mapping[str, int] | None = None,
    scope: str | None = None,
    voucher_lines_of: Callable[[str], list] | None = None,
) -> list[dict]:
    """:func:`schedule` + :func:`entries_from_schedule` 的便捷组合。"""
    return entries_from_schedule(
        schedule(accounts, transactions,
                 base_currency=base_currency, rate_for=rate_for,
                 closed_periods=closed_periods, sell_costs=sell_costs,
                 scope=scope, voucher_lines_of=voucher_lines_of),
        base_currency=base_currency,
        scope=scope,
        # 结转要挂 gl_fx / gl_closing —— 这两个是**推导** id，必须对着库里真实
        # 存在的科目解析（老账本是历史 __u_<uid> 后缀），否则结账直接外键 500。
        known_ids={a.id for a in accounts},
    )
