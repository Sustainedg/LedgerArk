# AI生成
"""交易流水服务：复式记账的写入口（create / update / delete / 回收站）。

2026-10-27 自 ``services/ledger.py`` 拆出（可维护性整改）：流水族是 ledger.py 里最大的一段
（含 200 行的 ``_prepare_transaction`` 换算内核），与账户 / 钱包段只共享 ``_require`` 等
纯校验助手。标的注册三件（``resolve_instrument`` / ``register_instrument`` /
``_resolve_instrument_account``）与流水换算强耦合（买卖要现取/建持仓科目），一并搬来。

🚨 调用方零改写：``ledger.py`` 末尾把公共名 re-export 回去了（与 ledger_maintenance /
    taxonomy 的拆分同一模式）。新代码请直接 ``from . import transactions``。
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import or_

from ..db.models import Account, Transaction
from ..domain.balances import compute_balances_minor, is_holding_account
from ..domain.catalog import CURRENCY_KIND, HOLDING_FLAG
from ..domain.closing import period_of as period_of_date
from ..domain.double_entry import base_minor
from ..domain.money import (
    from_micro,
    from_minor,
    from_qty_minor,
    to_minor,
    to_micro,
    to_qty_minor,
)
from ..domain.tx_types import BUY, EXCHANGE, EXPENSE, INCOME, SELL, TRANSFER, USER_TX_TYPES
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from . import serializers as S
from . import closing as closing_service
from . import recompute as recompute_service
from . import fx as fx_service
from .ledger import (
    _existing_root,
    _ensure_currency,
    _rebuild_journal,
    _require,
    _to_date,
)
from .taxonomy import _assert_known_kind, _security_kinds, _sync_holding_name

# ==================================================================
# 交易流水
# ==================================================================
def create_transaction(repos: Repositories, payload: dict) -> dict:
    data = _prepare_transaction(repos, payload)
    closing_service.assert_period_open(repos, data["date"])
    tx = repos.transactions.create(data)
    # 显式传范围：新增一笔只影响「该笔所在月 → 最新期间」（PRD P0 / AC-1）
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="tx.create",
        kind=recompute_service.resolve_domain.CREATE,
    )
    report = _rebuild_journal(repos, scope)
    return {**S.transaction_out(tx), **recompute_service.envelope(report)}


def import_transactions(repos: Repositories, payload: dict,
                        format: str = "json") -> dict:
    """批量导入流水：先整批预检，全部通过后才开始写入。

    这是 ``/api/transactions/import`` 的唯一业务入口。历史实现把循环放在
    router 里并吞掉单行异常，命中已结账期间时会返回「导入一半」。现在任何
    一行校验失败（包括封存命中）都会抛错，由请求事务整体回滚。
    """
    raw_items = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(raw_items, list):
        raise RepositoryError("导入数据应为数组格式", 400)

    items: list[dict] = []
    dates: list[dt.date] = []
    for index, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, dict):
            raise RepositoryError(f"第 {index} 行：应为对象", 400)
        item = dict(raw)
        if format == "csv":
            tag_ids = item.get("tagIds", "")
            item["tagIds"] = [t for t in tag_ids.split(";") if t] if tag_ids else []
        try:
            parsed = _to_date(item.get("date"))
        except (TypeError, ValueError) as exc:
            raise RepositoryError(f"第 {index} 行：日期格式不正确", 400) from exc
        if parsed is None:
            raise RepositoryError(f"第 {index} 行：缺少日期", 400)
        items.append(item)
        dates.append(parsed)

    closing_service.assert_period_open(repos, *dates)

    for index, item in enumerate(items, start=1):
        try:
            create_transaction(repos, item)
        except RepositoryError as exc:
            raise RepositoryError(f"第 {index} 行：{exc}") from exc
    return {"created": len(items), "errors": []}


def update_transaction(repos: Repositories, tx_id: str, payload: dict) -> dict:
    tx = repos.transactions.get_or_404(tx_id, "交易")
    # 买卖在库里是「资金腿 ↔ 持仓科目」两条腿，而 ``_prepare_transaction`` 只认
    # **资金账户**。卖出那笔的 ``account_id`` 存的是持仓科目，直接回传会被
    # 「请选择资金账户」挡下来 —— 所以这里先把资金腿还原出来再交出去。
    is_trade = tx.type in {BUY, SELL}
    merged: dict = {
        "date": tx.date,
        "time": getattr(tx, "time", None),
        "type": tx.type,
        "account_id": (S.fund_account_id(tx) or tx.account_id) if is_trade else tx.account_id,
        "to_account_id": None if is_trade else tx.to_account_id,
        "amount": from_minor(tx.amount_minor),
        "to_amount": from_minor(tx.to_amount_minor) if tx.to_amount_minor else None,
        "currency": tx.currency,
        "rate": from_micro(tx.rate_micro),
        "qty": from_qty_minor(tx.qty_minor) if tx.qty_minor else None,
        "price": from_micro(tx.price_micro) if tx.price_micro else None,
        "instrument": tx.instrument or "",
        "category": tx.category,
        "party_id": tx.party_id,
        # 往来类型要跟着旧值参与合并：PATCH 没提交它时（比如只改金额），
        # 合并结果仍是原值；页签切去非转账类型时由 _prepare_transaction 归一回 internal。
        "transfer_type": getattr(tx, "transfer_type", None) or "internal",
        "note": tx.note,
        "installment_id": tx.installment_id,
        "period_index": tx.period_index,
        "tag_ids": [t.id for t in tx.tags],
    }
    merged.update(payload)
    # 编辑时这一笔已经落库，持仓校验必须把它排除，否则会拿自己当历史持仓
    data = _prepare_transaction(repos, merged, exclude_tx_id=tx_id)
    # 原日期与新日期都要查：把流水「挪进」已结账的月份和「修改」已结账月份同样危险
    closing_service.assert_period_open(repos, tx.date, data["date"])
    old_date = tx.date
    tx = repos.transactions.update(tx, data)
    # 原日期与新日期**都算影响**，取更早的月份（PRD AC-2）：7 月改到 6 月要修 6、7 两月；
    # 5 月改到 6 月要从 5 月开始。删除 / 恢复类没有另一侧，取存在的那一个。
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="tx.update",
        before_periods=(period_of_date(old_date),),
        after_periods=(period_of_date(data["date"]),),
    )
    report = _rebuild_journal(repos, scope)
    return {**S.transaction_out(tx), **recompute_service.envelope(report)}


def delete_transaction(repos: Repositories, tx_id: str) -> dict:
    """删除单笔流水 —— 与批量删除同一口径：软删除进回收站，可恢复。

    两个入口（行内垃圾桶 / 批量删除）必须是同一种删除语义，
    否则「回收站」只覆盖一半路径，用户换个入口删就再也找不回来。
    """
    tx = repos.transactions.get_or_404(tx_id, "交易")
    closing_service.assert_period_open(repos, tx.date)
    if repos.transactions.soft_delete([tx_id]) == 0:
        raise RepositoryError("该流水已不在正常流水中（可能已在回收站里）")
    scope = recompute_service.scope_for_transactions(
        repos, [tx], trigger="tx.delete",
        before_periods=(period_of_date(tx.date),),
        kind=recompute_service.resolve_domain.DELETE,
    )
    report = _rebuild_journal(repos, scope)
    return {
        "id": tx_id,
        "deleted": True,
        "trashed": repos.transactions.trashed_count(),
        **recompute_service.envelope(report),
    }


# ------------------------------------------------------------------
# 批量删除 / 回收站
# ------------------------------------------------------------------
#: 单次批量操作的上限，避免一次请求把整库拖死
MAX_BATCH = 5000



def _resolve_batch_ids(repos: Repositories, ids: Sequence[str] | None,
                       filter_payload: dict | None) -> list[str]:
    """把「勾选的 id」与「筛选条件」两种入参统一解析成一份去重后的 id 列表。"""
    if filter_payload:
        filters = repos.transactions.build_filters(
            type=filter_payload.get("type"),
            account_id=filter_payload.get("account_id"),
            party_id=filter_payload.get("party_id"),
            currency=filter_payload.get("currency"),
            category=filter_payload.get("category"),
            keyword=filter_payload.get("keyword"),
            date_from=filter_payload.get("date_from"),
            date_to=filter_payload.get("date_to"),
            tag_ids=filter_payload.get("tag_ids"),
        )
        resolved = [t.id for t in repos.transactions.list(filters=filters)]
    else:
        resolved = list(dict.fromkeys(i for i in (ids or []) if i))

    if not resolved:
        raise RepositoryError("没有匹配的流水，未执行删除")
    if len(resolved) > MAX_BATCH:
        raise RepositoryError(
            f"单批最多删除 {MAX_BATCH} 笔，当前匹配 {len(resolved)} 笔，请先缩小筛选范围"
        )
    return resolved



def batch_delete_transactions(repos: Repositories, payload: dict) -> dict:
    """批量删除流水 —— 软删除，进回收站，可恢复。

    分录只在全部删除完成后重建一次；逐笔调用会做 N 次全量重建。
    """
    ids = _resolve_batch_ids(repos, payload.get("ids"), payload.get("filter"))
    txs = repos.transactions.by_ids(ids)
    # 结账封存的期间必须先挡住：命中就整体拒绝，不做「删一半」的部分成功
    closing_service.assert_period_open(repos, *(t.date for t in txs))
    deleted = repos.transactions.soft_delete(ids)
    if deleted == 0:
        # 传入的 id 全都已经不在「未删除」集合里。静默返回 0 会让用户以为删掉了，
        # 明确报错才能让前端把真实情况说清楚。
        raise RepositoryError("这些流水已不在正常流水中（可能已在回收站里）")
    # 批量操作的影响起点 = **整批取最小月份**（PRD AC-3），因此用整批期间参与判定
    scope = recompute_service.scope_for_transactions(
        repos, txs, trigger="tx.batch_delete",
        reason=recompute_service.resolve_domain.BATCH_CHANGED,
        kind=recompute_service.resolve_domain.DELETE,
        before_periods=tuple(period_of_date(t.date) for t in txs),
    )
    report = _rebuild_journal(repos, scope)
    return {
        "deleted": deleted,
        "ids": ids,
        "trashed": repos.transactions.trashed_count(),
        **recompute_service.envelope(report),
    }


def restore_transactions(repos: Repositories, ids: Sequence[str]) -> dict:
    """从回收站恢复流水。"""
    clean = list(dict.fromkeys(i for i in (ids or []) if i))
    if not clean:
        raise RepositoryError("请选择要恢复的流水")
    # 恢复也是「把流水放回某个期间」，已结账的期间同样要挡
    closing_service.assert_period_open(
        repos, *(t.date for t in repos.transactions.by_ids(clean, include_deleted=True))
    )
    restored = repos.transactions.restore(clean)
    if restored == 0:
        raise RepositoryError("这些流水已不在回收站中（可能已被恢复或彻底删除）")
    txs = repos.transactions.by_ids(clean)
    scope = recompute_service.scope_for_transactions(
        repos, txs, trigger="tx.restore",
        reason=recompute_service.resolve_domain.BATCH_CHANGED,
        kind=recompute_service.resolve_domain.RESTORE,
        after_periods=tuple(period_of_date(t.date) for t in txs),
    )
    report = _rebuild_journal(repos, scope)
    return {
        "restored": restored,
        "ids": clean,
        "trashed": repos.transactions.trashed_count(),
        **recompute_service.envelope(report),
    }


def purge_transactions(repos: Repositories, payload: dict) -> dict:
    """彻底删除回收站里的流水（不可恢复）。

    ``all=true`` 时清空整个回收站（此时空回收站返回 0 是正常结果，不报错）。
    """
    if payload.get("all"):
        dropped = repos.transactions.purge_trash()
    else:
        clean = list(dict.fromkeys(i for i in (payload.get("ids") or []) if i))
        if not clean:
            raise RepositoryError("请选择要彻底删除的流水")
        dropped = repos.transactions.purge(clean)
        if dropped == 0:
            raise RepositoryError("这些流水已不在回收站中")
    return {"purged": dropped, "trashed": repos.transactions.trashed_count()}



def _ensure_funding_leg(repos: Repositories, account, role: str) -> None:
    """资金腿必须满足两条：
    ``nature`` 是资产或负债，且必须是**叶子**。

    * 挡掉系统科目 —— 历史上这里没拦，于是可以直接用 API
      往 ``gl_equity`` 上记一笔（前端倒是挡住了），试算平衡也照样平；
    * 挡掉收支科目 —— 「分类 = 账户」之后它们和资金账户在同一张表里，
      不拦就会出现「钱从餐饮账户转到 zfb」这种荒谬但合法的操作；
    * 挡掉父科目 —— 它只是聚合文件夹，挂流水会破坏「父 = 子树之和」，
      净资产与统计从此对不上（而且不报错）。
    """
    from ..domain.balances import is_worth_account
    from ..domain.hierarchy import children_map, is_leaf

    if not is_worth_account(account.nature):
        raise RepositoryError(f"{role}必须是资产 / 负债类科目：{account.name}", 400)
    if getattr(account, "is_system", False):
        raise RepositoryError(f"{role}不能是系统科目：{account.name}", 400)
    if not is_leaf(account.id, children_map(repos.accounts.list())):
        raise RepositoryError(
            f"{role}「{account.name}」是父科目，请把流水记到它的子科目上", 400
        )



def default_category(repos: Repositories, tx_type: str) -> str:
    """缺省分类：收入 / 支出各自那棵树里的「其他」叶子。

    历史实现写死短码 ``"other"``，改造后它已经不是任何科目的 id，
    会让所有没选分类的流水悄悄落到兜底根科目上（不报错，只是不合账）。

    🚨 **绝对不要退回 ``acc.id.endswith("_other")`` 那种判据。** 多用户化之后
    科目 id 是 ``exp_other__<scope>`` —— ``_other`` 在，但**不在最后**，
    那句判据在新库里**恒为假**，函数会一路退到「根的第一个子科目」。
    实测（2026-09-30，新建用户）：支出树里返回的是 ``exp_trans``（**交通**），
    于是所有没选分类的流水、对账调整、分期/折旧记账全部静默记到「交通」上。
    不报错、试算也平，只是账不对 —— 这类 bug 只能靠断住口径来防。

    正确判据是「在根的子树里找**叶子**、名字叫『其他 / 其它』」。
    兜底也必须是**叶子**：返回根（父科目）会让流水挂到聚合节点上，
    破坏「父 = 子树之和」，净资产与统计从此对不上，而且不报错。
    """
    from ..domain.hierarchy import children_map, leaf_ids

    wanted = INCOME if tx_type == INCOME else EXPENSE
    # 根科目必须是**库里真实存在**的那一个：老账本（账本化之前播种）的骨架后缀
    # 是历史 ``__u_<uid>``，纯推导的 ``root_expense__l_<账本>`` 在库里查不到 ⇒
    # 下面这段「从根往下摊平找『其他』叶子」会一棵树都认不出来（静默记错科目）。
    root = _existing_root(repos, wanted)

    accounts = repos.accounts.list()
    children = children_map(accounts)
    leaves = leaf_ids(accounts)

    # 从根往下把整棵子树摊平，只在叶子层里挑。
    # ⚠️ 不能写 ``leaf_ids(children, root)`` —— leaf_ids 只收一个「账户列表」参数，
    #    多传一个位置参数会当场 TypeError（曾经因此整条对账链路 500）。
    picked: list = []
    stack, seen = [root], set()
    while stack:
        node_id = stack.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        for kid in children.get(node_id) or []:
            stack.append(kid.id)
            if kid.id in leaves:
                picked.append(kid)

    ordered = sorted(picked, key=lambda a: a.sort or 0)
    for acc in ordered:
        if acc.name in ("其他", "其它"):
            return acc.id
    if ordered:
        return ordered[0].id
    # 连一个叶子都没有（空库 / 树还没播）—— 退回根。挂流水仍会破坏父子恒等式，
    # 但不抛异常：这里挡住的会是整条记账链路，代价比账暂时不对更大。
    return root



def _ensure_category_leg(repos: Repositories, category: str, tx_type: str) -> str:
    """分类腿的合法性：**该类别下的叶子科目**。

    transfer / exchange 不产生损益，分类只作备注用途，放行即可；
    income / expense 则严格要求类别与方向一致 ——
    一笔支出选了收入科目会让对方腿记到另一棵树上，金额翻错且照样平衡。
    """
    if tx_type not in {INCOME, EXPENSE}:
        return category or default_category(repos, tx_type)

    from ..domain.hierarchy import children_map, is_leaf

    children = children_map(repos.accounts.list())
    acc = repos.accounts.get(category)
    if acc is None:
        raise RepositoryError(f"分类不存在：{category}", 400)
    expected = INCOME if tx_type == INCOME else EXPENSE
    if acc.nature != expected:
        raise RepositoryError(f"分类「{acc.name}」不属于{tx_type}类", 400)
    if not is_leaf(acc.id, children):
        raise RepositoryError(
            f"分类「{acc.name}」是父分类，请选到它的子分类", 400
        )
    return acc.id



def _assert_position_enough(
    repos: Repositories,
    account: Account,
    qty_minor: int,
    exclude_tx_id: str | None = None,
) -> None:
    """卖出前校验持仓充足性 —— 超卖直接 400，不让余额卖成负数。

    余额取**交易法**（``compute_balances_minor``）：那才是「这个账户现在有多少股」；
    分录法此刻算的是**成本**（金额），拿它比数量就是量纲错误。

    必须排除**正在编辑的那一笔**：更新时它已经落库，会把自己算进历史持仓里，
    于是「卖 5 股 → 改成卖 8 股」永远通不过校验（5 已经含在余额里）。
    """
    accounts = repos.accounts.list()
    txs = [
        t for t in repos.transactions.list()
        if exclude_tx_id is None or t.id != exclude_tx_id
    ]
    held = int(compute_balances_minor(accounts, txs).get(account.id, 0))
    if qty_minor > held:
        raise RepositoryError(
            f"卖出数量超过持仓：当前持有 {from_qty_minor(held)}，"
            f"本次卖出 {from_qty_minor(qty_minor)}"
        )



def resolve_instrument(repos: Repositories, code: str):
    """按标的代码取标的（**只读**，不存在返回 ``None``）。"""
    return repos.currencies.get((code or "").strip().upper())


def register_instrument(
    repos: Repositories,
    code: str,
    *,
    kind: str,
    name: str,
    price_micro: int = 0,
):
    """**按需注册一个新标的** —— 用户在买卖表单里直接手输代码 + 名称时走这里。

    为什么允许在这条路径上建标的：标的代码是**手输**的（用户可能拿着一只从没录过
    的票直接记账），先逼他去设置页建一遍再回来重记，等于把一笔交易拆成两个动作，
    中间失败就留下一只没有持仓的孤儿标的。这里一次事务内建完，失败了整笔回滚。

    ``rate_micro`` 取本次成交单价：那只标的的「最新价」至少是个真实值，
    而不是兜底的 1（兜底 1 会让持仓页把它标成「未配价」）。
    已注册过的标的**一律不动** —— 改名 / 改类型都在设置页里显式做，
    记账顺手改掉别人的名字是另一种静默。
    """
    normalized = (code or "").strip().upper()
    _require(normalized, "请填写标的代码")
    if kind not in _security_kinds(repos):
        raise RepositoryError(
            f"未知的标的类型：{kind}（可在设置 · 币种与汇率里新增）", 400
        )
    return repos.currencies.create({
        "code": normalized,
        "name": (name or "").strip() or normalized,
        "symbol": normalized,
        "rate_micro": int(price_micro or 1_000_000),
        "kind": kind,
    })



def _resolve_instrument_account(repos: Repositories, code: str) -> Account:
    """取（必要时建）某个标的的**持仓科目** —— 买卖另一条腿的归宿。

    用户侧只谈「资金账户 + 标的类型 + 标的」，从不创建也不选择「证券账户」；
    但复式记账的借方腿必须落到一个真实科目上（买入的是资产，不是费用），
    所以这只科目由后端按标的代码自动维护，并用 ``meta_data.holding`` 打戳
    —— 账户页 / 账户下拉 / 侧栏计数 / 统计结构图据此把它挡在外面
    （``services.balances.exclude_holdings``），而净资产、试算平衡、
    持仓读模型照常算上它。

    三条约定，都是为了「同一只票不能裂成两处持仓」：

    * **先找后建**：已存在同标的代码的账户就直接用 —— 老库里用户手建的
      证券账户、以及导入备份带回来的行，都会在这里被就地认领并补上标记；
    * **一码一科目**：因此持仓读模型按标的聚合时，同一只票永远只有一条；
    * **名称跟随标的**：标的改名后顺手对齐，试算平衡表 / 凭证明细读的是它。
      这里是**交易时**的触发点；改名本身的触发点在 `_sync_holding_name`
      （由 `update_currency` 调用）—— 两个都要有，缺前者会漏掉存量科目的认领，
      缺后者会让「只改名不再交易」的标的永远挂着旧名。
    """
    instrument = resolve_instrument(repos, code)
    if instrument is None or instrument.kind not in _security_kinds(repos):
        raise RepositoryError(
            f"标的不存在或不是可交易标的：{code}（请先添加该标的，并选对类型）", 400
        )

    for acc in repos.accounts.list():
        if acc.is_system or acc.currency != instrument.code:
            continue
        # 认领：补标记 + 对齐名称。**不重建分录** —— 这里只动展现属性，
        # 金额一条都没变，重建纯属浪费（调用方随后会统一重建一次）。
        meta = dict(acc.meta_data or {})
        dirty = not meta.get(HOLDING_FLAG) or acc.name != instrument.name
        if not meta.get(HOLDING_FLAG):
            meta[HOLDING_FLAG] = True
        acc.meta_data = meta
        if acc.name != instrument.name:
            acc.name = instrument.name
        if dirty:
            repos.session.flush()
        return acc

    account = repos.accounts.create({
        # 名称与图标都跟随标的，试算平衡表里一眼能认出「这是哪只票的持仓」
        "name": instrument.name,
        "type": "invest",
        "nature": "asset",
        "currency": instrument.code,
        "parent_id": _existing_root(repos, "asset"),
        "sort": 0,
        "meta_data": {HOLDING_FLAG: True},
        "initial_balance_minor": 0,
        "icon": "📈",
        "note": "",
        "archived": False,
    })
    repos.session.flush()
    return account



def _prepare_transaction(
    repos: Repositories,
    payload: dict,
    *,
    exclude_tx_id: str | None = None,
) -> dict:
    """校验并转换交易入参（含结算汇率 / 本位币金额 / 换汇折算 / 证券买卖）。

    :param exclude_tx_id: 编辑已有流水时传它的 id —— 校验持仓要把这一笔自己排除掉。
    """
    tx_type = payload.get("type") or "expense"
    if tx_type not in USER_TX_TYPES:
        raise RepositoryError(f"未知交易类型：{tx_type}")
    is_trade = tx_type in {BUY, SELL}

    account_id = payload.get("account_id")
    _require(account_id, "请选择账户")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)
    if is_trade and is_holding_account(account):
        raise RepositoryError(
            f"请选择资金账户：{account.name} 是系统按标的自动维护的持仓科目，不能手工记账", 400
        )
    _ensure_funding_leg(repos, account, "资金账户" if is_trade else "账户")

    amount_minor = to_minor(payload.get("amount") or 0)
    if amount_minor <= 0:
        raise RepositoryError("金额必须大于 0")

    # 转入账户（仅转账 / 换汇）。**买卖没有「转入账户」**：
    # 它的另一条腿是持仓科目，由标的代码解析（见下），因此这里不再收 to_account_id。
    to_account = None
    to_account_id = None
    if tx_type in {TRANSFER, EXCHANGE}:
        to_account_id = payload.get("to_account_id")
        _require(to_account_id, "请选择转入账户")
        if to_account_id == account_id:
            raise RepositoryError("转入账户不能与转出账户相同")
        to_account = repos.accounts.get(to_account_id)
        if to_account is None:
            raise RepositoryError(f"转入账户不存在：{to_account_id}", 404)
        _ensure_funding_leg(repos, to_account, "转入账户")

    party_id = payload.get("party_id")
    if party_id and repos.parties.get(party_id) is None:
        party_id = None

    # 转账的往来类型。契约层（TransactionIn 的 Literal）已经挡了一道，
    # 这里再挡一道是因为 /api/transactions/import 直接把**原始 dict** 送进来
    # —— 那条路不过 Pydantic，野值只能在这里拦（与上面 tx_type 的处理同款）。
    # 🚨 值合法但类型不是 transfer 时**归一成 internal 而不是报错**：编辑一笔
    # 往来转账、把页签切到「支出」时，合并载荷会带着旧的 transfer_type 进来，
    # 报错会把用户锁死在这笔流水上；归一则等价于「切了类型，往来标记自然卸下」。
    # （TRANSFER_TYPES 的单一真相源在个人模块目录，核心层按调用期延迟导入引用，
    #  与 _wallet_nature 引 nature_for_type 同款，见 setup.cfg 的豁免说明。）
    from ..modules.personal.domain.catalog import TRANSFER_TYPES as _TRANSFER_TYPES
    _transfer_type_values = frozenset(item["v"] for item in _TRANSFER_TYPES)
    transfer_type = payload.get("transfer_type") or "internal"
    if transfer_type not in _transfer_type_values:
        raise RepositoryError(f"未知转账类型：{transfer_type}")
    if tx_type != TRANSFER:
        transfer_type = "internal"
    # 往来类型的转账必须有交易对象：后续的往来模块靠「对象 + 类型 + 账户」
    # 归集应收 / 应付，没有对象的「借款」进去就是一笔无处安放的负债。
    if tx_type == TRANSFER and transfer_type != "internal" and not party_id:
        raise RepositoryError(
            "往来类型的转账（借款 / 还款 / 垫付 / 报销 / 收款 / 预付）需填写交易对象", 400
        )

    installment_id = payload.get("installment_id")
    if installment_id and repos.installments.get(installment_id) is None:
        installment_id = None

    date_value = payload.get("date") or dt.date.today()
    if isinstance(date_value, str):
        date_value = dt.date.fromisoformat(date_value)

    # 可选时刻：前端 <input type="time"> 给 "HH:MM" 或空串；空串 / None = 不记时刻
    time_value = payload.get("time")
    if isinstance(time_value, str):
        time_value = dt.time.fromisoformat(time_value) if time_value.strip() else None

    base_currency = repos.settings.get_singleton().base_currency

    # 分类腿现在就是**一个科目**，而且必须是那个类别的叶子。
    # 默认不再是硬编码的 "other" 短码 —— 那个短码已经不存在了，会落到兜底根科目上。
    category = payload.get("category") or default_category(repos, tx_type)
    category = _ensure_category_leg(repos, category, tx_type)

    # 买卖：数量 / 单价校验，并按「标的」摆正两条腿
    qty_minor = 0
    price_micro = 0
    instrument = ""
    instrument_kind = CURRENCY_KIND
    if is_trade:
        qty_minor = to_qty_minor(payload.get("qty") or 0)
        if qty_minor <= 0:
            raise RepositoryError("数量必须大于 0")
        price_micro = to_micro(payload.get("price") or 0)
        if price_micro <= 0:
            raise RepositoryError("成交单价必须大于 0")

        # 标的代码是**手输**的：还没注册过就按用户填的类型 / 名称当场建一只
        # （一次事务内建完，失败了整笔回滚，不会留下没有持仓的孤儿标的）。
        row = resolve_instrument(repos, payload.get("instrument") or "")
        if row is None:
            row = register_instrument(
                repos,
                payload.get("instrument") or "",
                kind=(payload.get("instrument_kind") or "").strip(),
                name=payload.get("instrument_name") or "",
                price_micro=price_micro,
            )
        # ``account_id`` 对买卖恒为**资金账户**（买入的付款方 / 卖出的收款方），
        # 这也是前端表单上唯一那个账户选择框。
        fund_account = account
        holding = _resolve_instrument_account(repos, row.code)
        instrument = holding.currency
        instrument_kind = row.kind or CURRENCY_KIND
        if tx_type == BUY:
            # 买入：转出（src）= 资金账户，转入（dst）= 持仓科目
            account, to_account = fund_account, holding
        else:
            # 卖出：转出（src）= 持仓科目，转入（dst）= 资金账户
            account, to_account = holding, fund_account
        account_id, to_account_id = account.id, to_account.id
        if tx_type == SELL:
            _assert_position_enough(repos, holding, qty_minor, exclude_tx_id)

    # 主币种：换汇以「转出币种」、买卖以「资金账户币种」为主币种，其余以账户币种为准
    if tx_type in {BUY, SELL}:
        fund_account = account if tx_type == BUY else to_account
        currency = fund_account.currency if fund_account else base_currency
        _ensure_currency(repos, currency)
    elif tx_type == EXCHANGE:
        currency = account.currency or base_currency
        _ensure_currency(repos, currency)
        if to_account is not None and to_account.currency == currency:
            raise RepositoryError("换汇的转入币种需与转出币种不同")
    else:
        currency = payload.get("currency") or account.currency or base_currency
        _ensure_currency(repos, currency)
        if tx_type == TRANSFER and to_account is not None and to_account.currency != currency:
            raise RepositoryError("跨币种转账请使用换汇（exchange）类型")

    # 结算汇率 -> 本位币金额
    rate_micro = fx_service.resolve_settlement_rate(
        repos, currency, date_value, explicit=payload.get("rate")
    )
    base_amount_minor = base_minor(amount_minor, rate_micro)

    # 换汇的转入金额（目标币种）
    to_amount_minor = 0
    if tx_type == EXCHANGE:
        if payload.get("to_amount") is not None:
            to_amount_minor = to_minor(payload.get("to_amount"))
        else:
            to_currency = to_account.currency if to_account is not None else base_currency
            to_rate = fx_service.mid_rate_micro(repos, to_currency, date_value)
            to_amount_minor = to_minor(from_minor(base_amount_minor) / from_micro(to_rate))

    tag_ids = payload.get("tag_ids")

    data: dict = {
        "date": date_value,
        "time": time_value,
        "type": tx_type,
        "account_id": account_id,
        "to_account_id": to_account_id,
        "amount_minor": amount_minor,
        "to_amount_minor": to_amount_minor,
        "currency": currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_amount_minor,
        "qty_minor": qty_minor,
        "price_micro": price_micro,
        # 买卖的**标的代码**。它必须落库：编辑 / 导出导入 / 成本回放都靠它把
        # 「这一笔是哪只票」重新解析出来，丢了就只能回头猜那条持仓腿的币种。
        "instrument": instrument,
        # 这一笔动的**标的类型**。现金类变动（收支 / 转账 / 兑换）恒为 currency。
        # 冗余在流水上而不是回查 currencies.kind：标的是**可以改类型**的，
        # 流水该记住「当时那一笔是什么类型」，否则改一次标的类型就把历史归类一起改写。
        "kind": instrument_kind,
        "category": category,
        "party_id": party_id,
        # 往来类型（internal 内转 / loan 借款 / …）。见上面归一逻辑的注释。
        "transfer_type": transfer_type,
        "note": payload.get("note") or "",
    }
    if tag_ids is not None:
        data["tag_ids"] = tag_ids
    if installment_id:
        data["installment_id"] = installment_id
    period_index = payload.get("period_index")
    if period_index is not None:
        data["period_index"] = int(period_index)
    return data


