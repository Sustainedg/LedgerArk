# AI生成
"""增量重算的编排层：取快照 → 删区间派生行 → 逐期间前推 → 写回 → 校验 → 报告。

核心口径（与 ``docs/架构/system-architecture.md`` §2.1 逐字一致）
------------------------------------------------------
**增量是全量的特例，不是第二条路径。**

    全量重算  ==  增量重算(fromPeriod = 账本首期, checkpoint = 空)

因此这里只有**一个**重算实现 ``recompute(repos, scope)``，全量只是它的一种入参。
这样「增量与全量逐项一致」不是靠人工比对维持的约定，而是结构上无法不同：
两条路径调用的是同一套纯函数（``double_entry.build_journal`` /
``closing.schedule`` / ``cost_basis.replay``），唯一差别是**起始状态**。

一次重算的完整流程（§5.3）
--------------------------
1. 判定已有范围（调用方给出，或缺失时失败安全 → ``GLOBAL``）；
2. 区间内派生行删除（幂等：同一次操作重试不会产生重复凭证）；
3. 逐期间、**连续不跳期**地前推；每期写凭证 + 结转，并保存该期边界快照；
4. 四条缝不变量校验；任一失败 ⇒ 抛错 ⇒ 整个请求事务回滚。

事务边界
--------
不新增第二套提交语义：重算与业务写入在同一个请求事务内，由 ``core`` 的提交时机
中间件统一提交。任意一步抛错 ⇒ 业务数据与派生结果同时回到操作前状态。
"""
from __future__ import annotations

import datetime as dt
import json
import logging

from ..core.config import settings as global_settings
from ..domain import checkpoint as checkpoint_domain
from ..domain import closing as closing_domain
from ..domain import cost_basis as cost_basis_domain
from ..domain import recompute as resolve_domain
from ..domain.double_entry import build_journal
from ..repositories.repos import Repositories
from ..schemas import RecomputeReport
from . import fx as fx_service

#: 全量重算时，落库的失败报告挂在仓储上的属性名（供诊断接口 / 同进程调用方读取）
REPORT_ATTR = "last_recompute_report"

log = logging.getLogger("ledger.recompute")


# ------------------------------------------------------------------
# 期间工具
# ------------------------------------------------------------------
def prev_period(period: str) -> str:
    year, month = int(period[:4]), int(period[5:7])
    return f"{year - 1:04d}-12" if month == 1 else f"{year:04d}-{month - 1:02d}"


def next_period(period: str) -> str:
    year, month = int(period[:4]), int(period[5:7])
    return f"{year + 1:04d}-01" if month == 12 else f"{year:04d}-{month + 1:02d}"


def day_start(period: str) -> dt.date:
    return closing_domain.period_bounds(period)[0]


def day_end(period: str) -> dt.date:
    return closing_domain.period_bounds(period)[1]


# ------------------------------------------------------------------
# 期间事实与口径指纹
# ------------------------------------------------------------------
def period_table(repos: Repositories) -> resolve_domain.PeriodTable:
    """读出账本的期间事实（首期 / 最新期 / 已结账集合）。"""
    tx_periods = sorted({closing_domain.period_of(tx.date) for tx in repos.transactions.list()})
    closed = sorted(set(repos.closings.periods()))
    known = sorted(set(tx_periods) | set(closed))
    return resolve_domain.PeriodTable(
        first_period=known[0] if known else None,
        latest_period=known[-1] if known else None,
        closed_periods=frozenset(closed),
    )


def current_fingerprint(repos: Repositories) -> str:
    """当前口径指纹：基准币种 / 成本结转方法 / 科目集合 / 历史汇率。"""
    settings = repos.settings.get_singleton()
    accounts = repos.accounts.list()
    rates = [(row.currency, row.date.isoformat(), row.rate_micro)
             for row in repos.fx_rates.list()]
    return checkpoint_domain.fingerprint(
        base_currency=getattr(settings, "base_currency", "") or "",
        cost_method=cost_basis_domain.normalize_method(getattr(settings, "cost_method", None)),
        accounts_hash=checkpoint_domain.accounts_digest(accounts),
        rates_hash=checkpoint_domain.rates_digest(rates),
    )


# ------------------------------------------------------------------
# 变更集构造（写入路径用）
# ------------------------------------------------------------------
def change_set(
    *,
    trigger: str,
    reason: str = resolve_domain.TX_CHANGED,
    before_periods: tuple[str, ...] = (),
    after_periods: tuple[str, ...] = (),
    kind: str = resolve_domain.UPDATE,
    linkage_keys: tuple[str, ...] = (),
    linkage_periods: dict[str, tuple[str, ...]] | None = None,
    registered: bool = True,
    global_reason: str | None = None,
    dangling_linkage: bool = False,
) -> resolve_domain.ChangeSet:
    # 🚨 一条变更描述只能承载**一对**（原月, 新月）。把一批期间折叠成
    # 「min(before) + max(after)」会丢掉中间那些月：批量恢复 4/6/9 月时
    # 起点会被算成 9 月，4 月那笔恢复的分录就**静默不重建** —— 范围提示看着合理、
    # 结果却少了一段。所以按「逐条/逐月」展开，让判定层对全部期间取最小值。
    pairs = list(zip(before_periods, after_periods))
    changes = tuple(
        [resolve_domain.Change(kind=kind, before_period=old, after_period=new,
                               linkages=tuple(linkage_keys))
         for old, new in pairs]
        + [resolve_domain.Change(kind=kind, before_period=period,
                                 linkages=tuple(linkage_keys))
           for period in before_periods[len(pairs):]]
        + [resolve_domain.Change(kind=kind, after_period=period,
                                 linkages=tuple(linkage_keys))
           for period in after_periods[len(pairs):]]
    )
    return resolve_domain.ChangeSet(
        trigger=trigger,
        reason=reason,
        changes=changes,
        linkage_periods=linkage_periods or {},
        registered=registered,
        global_reason=global_reason,
        dangling_linkage=dangling_linkage,
    )


def global_change_set(reason: str, trigger: str) -> resolve_domain.ChangeSet:
    """一次必然全量的写操作（基准币种 / 成本方法 / 期初 / 科目结构 / 汇率…）。"""
    return resolve_domain.ChangeSet.global_change(reason, trigger)


def scope_for_changes(repos: Repositories, changes: resolve_domain.ChangeSet):
    """把变更集与「当前期间事实」判成一段重算范围（写入路径的统一判定口）。"""
    return resolve_domain.resolve_scope(changes, period_table(repos))


def scope_global(repos: Repositories, reason: str, trigger: str):
    """构造一个必然全量的范围（原因码显式，供 AC-5 的前端展示）。"""
    return scope_for_changes(repos, global_change_set(reason, trigger))


def maintenance_scope(repos: Repositories, trigger: str):
    """整本导入 / 重置 / 清空 / 彻底删除 —— 人工兜底型全量（``maintenance_forced``）。

    这些操作先把业务行整批换掉再重建派生行，**没有**可界定的局部边界，
    因此显式声称全量 + 原因码，而不是留一个 ``scope=None`` 让判定层去猜。
    """
    return scope_global(repos, resolve_domain.MAINTENANCE_FORCED, trigger)


def seed_scope(repos: Repositories, trigger: str = "seed"):
    """建账 / 播种演示数据 —— 科目树与期初一并生成，历史口径整体改变。"""
    return scope_global(repos, resolve_domain.ACCOUNT_STRUCTURE_CHANGED, trigger)


def scope_from_periods(
    repos: Repositories,
    periods,
    *,
    trigger: str,
    reason: str = resolve_domain.TX_CHANGED,
    kind: str = resolve_domain.UPDATE,
    before_periods: tuple[str, ...] = (),
):
    """由「受影响的期间集合」算出范围（结账 / 反结账这类没有具体流水的写操作）。

    期间以 ``after_period`` 记入变更集，判定层对全部期间取最小值（PRD AC-2/AC-3）。
    """
    return scope_for_changes(
        repos,
        change_set(
            trigger=trigger, reason=reason, kind=kind,
            before_periods=before_periods,
            after_periods=tuple(periods),
        ),
    )


#: 关联组键的字段 -> 展示前缀。组键是「一个业务动作连带产生的多笔流水」的标识：
#: ``installment_id``（分期 / 折旧）、``income_share_id``（收入分摊三型）、
#: ``recurring_id``（定期交易）。同组流水必须**整组**重算（PRD AC-4）——
#: 只改一笔却只重算那一笔所在的月份，组内后续期间就会残留旧值。
_LINKAGE_FIELDS = (
    ("installment_id", "installment"),
    ("income_share_id", "income_share"),
    ("recurring_id", "recurring"),
)


def expand_linkage(repos: Repositories, rows):
    """把一组流水按关联组键展开成「组键 -> 组内全部流水所在期间」。

    :return: ``(组键到期间的映射, 是否有悬空组键)``

    🚨 **必须回查库取整组**，而不是只看传进来的这几笔：判定入口拿到的通常只是
    「本次动到的流水」，整组的其余流水在库里。少了这一步，AC-4 的整组语义就退化成
    「只重算动到的那一笔」——范围提示看着合理、组内旧值却留着，且不报错。

    组键在库里查不到对应流水（外键悬空 / ``SET NULL`` 孤儿）⇒ ``dangling=True``，
    由判定层升级为 ``GLOBAL``（失败安全）。
    """
    keys: set[tuple[str, str]] = set()
    for tx in rows:
        for field, label in _LINKAGE_FIELDS:
            value = getattr(tx, field, None)
            if value:
                keys.add((label, str(value)))

    groups: dict[str, tuple[str, ...]] = {}
    dangling = False
    for label, value in sorted(keys):
        members = _group_members(repos, label, value)
        if not members:
            dangling = True
            continue
        groups[f"{label}:{value}"] = tuple(sorted({
            closing_domain.period_of(tx.date) for tx in members
        }))
    return groups, dangling


def _group_members(repos: Repositories, label: str, value: str):
    """按组键取回**整组**流水（含回收站里的，删一笔也要把整组算进去）。"""
    if label == "installment":
        return repos.transactions.by_installment(value, include_deleted=True)
    if label == "income_share":
        return [tx for tx in repos.transactions.list(include_deleted=True)
                if getattr(tx, "income_share_id", None) == value]
    return [tx for tx in repos.transactions.list(include_deleted=True)
            if getattr(tx, "recurring_id", None) == value]


def scope_for_transactions(
    repos: Repositories,
    txs,
    *,
    trigger: str,
    reason: str = resolve_domain.TX_CHANGED,
    kind: str = resolve_domain.UPDATE,
    before_periods: tuple[str, ...] = (),
    after_periods: tuple[str, ...] = (),
) -> resolve_domain.RecomputeScope:
    """由一组受影响流水算出重算范围（写入路径的通用入口）。

    **组内全部流水**（不只本次动到的那几笔）都要参与判定 —— 这是 AC-4 的整组语义；
    组键在库里查不到对应流水时判为悬空，失败安全 → ``GLOBAL``。
    """
    groups, dangling = expand_linkage(repos, txs)
    changes = change_set(
        trigger=trigger, reason=reason, kind=kind,
        before_periods=before_periods,
        after_periods=after_periods or tuple(
            closing_domain.period_of(tx.date) for tx in txs),
        linkage_keys=tuple(groups.keys()),
        linkage_periods=groups,
        dangling_linkage=dangling,
    )
    return resolve_domain.resolve_scope(changes, period_table(repos))


# ------------------------------------------------------------------
# 执行引擎
# ------------------------------------------------------------------
def recompute(repos: Repositories, scope=None) -> dict:
    """执行一次重算并返回 ``RecomputeReport``（dict，camelCase）。

    ``scope`` 可以是 :class:`domain.recompute.RecomputeScope`，也可以是 ``None``
    （调用点没有变更描述 ⇒ 失败安全，按 ``GLOBAL`` 处理）。
    """
    accounts = repos.accounts.list()
    settings = repos.settings.get_singleton()
    base_currency = getattr(settings, "base_currency", "") or ""
    method = cost_basis_domain.normalize_method(getattr(settings, "cost_method", None))
    rate_for = fx_service.rate_for(repos, base_currency)
    kind_units = {k.code: (k.unit or "") for k in repos.instrument_kinds.list()}
    natures = {a.id: (a.nature or "") for a in accounts}
    known_ids = {a.id for a in accounts}
    closed = set(repos.closings.periods())
    table = period_table(repos)
    fingerprint = current_fingerprint(repos)

    if scope is None:
        scope = resolve_domain.resolve_scope(
            resolve_domain.ChangeSet(trigger="unscoped", registered=False), table)
    scope = _coerce_scope(scope)

    checkpoint_ref = {"period": None, "status": "absent"}
    from_scratch = scope.is_global
    start = scope.from_period
    to_period = scope.to_period
    state = checkpoint_domain.empty_state()

    used = None
    if not from_scratch:
        used = _valid_checkpoint(repos, start, fingerprint, closed)
        if used is None:
            scope = _force_global(scope, resolve_domain.CHECKPOINT_INVALID, table)
            from_scratch = True
        else:
            state = checkpoint_domain.normalize_state(json.loads(used.payload or "{}"))
            checkpoint_ref = {
                "period": used.period,
                "status": "valid" if used.period == prev_period(start) else "rebuilt",
            }
            start = next_period(used.period)

    if from_scratch:
        start = table.first_period or scope.from_period
        to_period = scope.to_period
        scope = resolve_domain.RecomputeScope(
            kind=resolve_domain.GLOBAL, from_period=start, to_period=to_period,
            reason=scope.reason, triggers=scope.triggers,
            affected_periods=scope.affected_periods,
        )
        state = checkpoint_domain.empty_state()

    # 缝 ②/③ 的比对基线：必须在**删除之前**取，否则「不变的证据」是拿删除后的
    # 状态跟自己比，等于没检查。
    outside_before = repos.journal.range_digest(day_start(start), day_end(to_period), inside=False)
    balances_before = None if from_scratch else _seam_balances(repos, start)

    if from_scratch:
        repos.journal.clear_lines()
        repos.recompute.delete_all()
    else:
        repos.journal.delete_period_range(day_start(start), day_end(to_period))
        repos.recompute.delete_from(start)

    written = _run_segments(
        repos, scope,
        start=start, to_period=to_period, state=state, accounts=accounts,
        base_currency=base_currency, method=method, rate_for=rate_for,
        kind_units=kind_units, closed=closed, fingerprint=fingerprint,
        include_opening=from_scratch,
    )

    # ---- 缝不变量（第六章）：任一失败 ⇒ 抛错 ⇒ 整体回滚 ----
    try:
        resolve_domain.assert_balanced(written, from_period=start, to_period=to_period)
        resolve_domain.assert_net_identity(written, natures, period=to_period)
        if repos.journal.range_digest(day_start(start), day_end(to_period), inside=False) != outside_before:
            raise resolve_domain.RecomputeInvariantError(
                "seam_continuity", start, "区间外的派生行在重算后被改动了")
        if balances_before is not None and _seam_balances(repos, start) != balances_before:
            raise resolve_domain.RecomputeInvariantError(
                "seam_continuity", prev_period(start),
                f"{prev_period(start)} 期末余额在重算前后不相等")
    except resolve_domain.RecomputeInvariantError as exc:
        failed = _failed_report(scope, exc)
        repos.__dict__[REPORT_ATTR] = failed
        # 失败必须「当场可见」：一行 error 日志 + 出参里的结构化 ``recompute``
        # 信封（含 ``failedAt.period`` 与原因码）。失败时整笔事务回滚，账务结果
        # 仍是操作前的完整快照（AC-7 / AC-8）。
        log.error(
            "增量重算校验失败 | seam=%s period=%s scope=%s..%s reason=%s | %s",
            exc.seam, exc.period, scope.from_period, scope.to_period,
            scope.reason, exc.detail,
        )
        if global_settings.recompute_diagnostic:
            log.error("重算诊断明细 | %s", json.dumps(failed, ensure_ascii=False))
        raise _as_repository_error(exc, failed) from exc

    report = _report(scope, checkpoint_ref=checkpoint_ref)
    repos.__dict__[REPORT_ATTR] = report
    return report


def _run_segments(
    repos: Repositories,
    scope,
    *,
    start: str,
    to_period: str,
    state: dict,
    accounts,
    base_currency: str,
    method: str,
    rate_for,
    kind_units,
    closed: set[str],
    fingerprint: str,
    include_opening: bool,
) -> list[dict]:
    """``[start, to_period]`` 逐期间推进并落库（连续不跳期）。"""
    from .journaling import write_entries

    by_period: dict[str, list] = {}
    for tx in repos.transactions.list():
        by_period.setdefault(closing_domain.period_of(tx.date), []).append(tx)

    written: list[dict] = []
    if include_opening:
        # 期初建账凭证：只在「从首期重建」时生成一次（增量区间删不到它，重复生成就是重复凭证）
        opening = build_journal(
            accounts, [], base_currency=base_currency, rate_for=rate_for,
            kind_units=kind_units, scope=repos.scope_token, include_opening=True,
        )
        write_entries(repos, opening)
        written.extend(opening)

    for period in resolve_domain.period_range(start, to_period):
        txs = by_period.get(period, [])
        advanced = checkpoint_domain.advance(
            state, period=period, transactions=txs, method=method, accounts=accounts,
            base_currency=base_currency, rate_for=rate_for, scope=repos.scope_token,
            voucher_lines_of=lambda tx_id: repos.voucher_lines.lines_for(tx_id),
            closed=period in closed, closed_periods=closed,
        )
        state = advanced.state
        closing_entries = []
        if advanced.carry:
            closing_entries = closing_domain.entries_from_schedule(
                [advanced.item], base_currency=base_currency,
                scope=repos.scope_token, known_ids={a.id for a in accounts},
            )
        entries = build_journal(
            accounts, txs, base_currency=base_currency, rate_for=rate_for,
            closing_entries=closing_entries, sell_costs=advanced.sell_costs,
            kind_units=kind_units, scope=repos.scope_token,
            voucher_lines_of=lambda tx_id: repos.voucher_lines.lines_for(tx_id),
            include_opening=False,
        )
        write_entries(repos, entries)
        written.extend(entries)
        _save_checkpoint(repos, period, state, fingerprint)
    return written


def _save_checkpoint(repos: Repositories, period: str, state: dict, fingerprint: str) -> None:
    # 快照的隔离列是主键的一部分：没有账本作用域时（跨账本调度器的裸 Repositories，
    # 或 user_id / ledger_id 只设了一半）写下去就是一行永远读不回来的垃圾，
    # 严重时还会撞主键。宁可不存 —— 快照只是加速，缺了它下次退化为 GLOBAL 仍然正确。
    if not (repos.ledger_id and repos.user_id):
        return
    repos.recompute.upsert(
        period,
        alg_version=checkpoint_domain.ALG_VERSION,
        fingerprint=fingerprint,
        watermark=json.dumps(state.get(checkpoint_domain.WATERMARK) or [], ensure_ascii=False),
        payload=json.dumps(checkpoint_domain.state_payload(state), ensure_ascii=False),
    )


def _valid_checkpoint(repos: Repositories, start: str, fingerprint: str, closed: set[str]):
    """取 ``fromPeriod-1`` 期末（或更早）的**有效**快照；没有则返回 ``None``。"""
    row = repos.recompute.latest_at_or_before(prev_period(start))
    if row is None:
        return None
    if int(row.alg_version or 0) != checkpoint_domain.ALG_VERSION:
        return None
    if (row.fingerprint or "") != fingerprint:
        return None
    watermark = json.loads(row.watermark or "[]")
    if not checkpoint_domain.watermark_matches(watermark, closed, row.period):
        return None
    return row


def _seam_balances(repos: Repositories, start: str) -> dict:
    """缝 ②：``start-1`` 期期末的科目余额快照（重算前后必须逐分相等）。"""
    day = day_start(start) - dt.timedelta(days=1)
    from .journal import account_balances_minor

    return account_balances_minor(repos, as_of=day)


# ------------------------------------------------------------------
# 报告
# ------------------------------------------------------------------
def _report(scope, *, checkpoint_ref: dict) -> dict:
    periods = scope.periods() if scope.is_global or scope.from_period <= scope.to_period else []
    report = RecomputeReport(
        kind=scope.kind,
        from_period=scope.from_period,
        to_period=scope.to_period,
        reason=scope.reason,
        triggers=list(scope.triggers),
        affected_periods=list(scope.affected_periods),
        recomputed_periods=len(periods),
        checkpoint=checkpoint_ref,
    )
    return report.model_dump(by_alias=True, mode="json")


def _failed_report(scope, exc: resolve_domain.RecomputeInvariantError) -> dict:
    report = RecomputeReport(
        kind=scope.kind, from_period=scope.from_period, to_period=scope.to_period,
        reason=scope.reason, triggers=list(scope.triggers),
        checkpoint={"period": None, "status": "absent"},
        failed_at={"period": exc.period, "reason": resolve_domain.CHECKPOINT_INVALID,
                   "seam": exc.seam},
    )
    return report.model_dump(by_alias=True, mode="json")


def _as_repository_error(exc: resolve_domain.RecomputeInvariantError, failed: dict):
    from ..repositories.base import RepositoryError

    return RepositoryError(
        f"{exc.detail}；本次重算未提交，账务结果仍为操作前状态"
        f"（缝 {exc.seam}，期间 {exc.period}）。",
        500,
        extra={"recompute": failed},
    )


def _coerce_scope(scope) -> resolve_domain.RecomputeScope:
    if isinstance(scope, resolve_domain.RecomputeScope):
        return scope
    raise TypeError(f"scope 必须是 domain.recompute.RecomputeScope，收到 {type(scope)!r}")


def _force_global(scope, reason: str, table: resolve_domain.PeriodTable) -> resolve_domain.RecomputeScope:
    return resolve_domain.resolve_scope(
        resolve_domain.ChangeSet(trigger=(scope.triggers or ("unscoped",))[0], global_reason=reason),
        table,
    )


def envelope(report: dict | None) -> dict:
    """把报告包成写接口要追加的 ``recompute`` 信封（``None`` 时不追加任何字段）。"""
    return {"recompute": report} if report else {}


def scope_out(scope) -> dict:
    """把判定结果整形为与 ``RecomputeReport`` 同构的**预览**（供 §10.3 的 preview）。

    与执行报告的唯一差别：``checkpoint`` 必为 ``absent``（还没取快照），
    ``recomputedPeriods`` 是「**将会**重算」的期间数。两者同构，前端只需一套解析。
    """
    report = RecomputeReport(
        kind=scope.kind,
        from_period=scope.from_period,
        to_period=scope.to_period,
        reason=scope.reason,
        triggers=list(scope.triggers),
        affected_periods=list(scope.affected_periods),
        recomputed_periods=len(scope.periods()),
        checkpoint={"period": None, "status": "absent"},
    )
    return report.model_dump(by_alias=True, mode="json")


def last_report(repos: Repositories) -> dict | None:
    return repos.__dict__.get(REPORT_ATTR)
