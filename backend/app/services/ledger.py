"""变更服务层：所有写操作的唯一入口。

职责
----
* 校验业务规则（金额为正、转账账户不能相同、基准币种不可删……）
* 金额 / 汇率从十进制转成整数最小单位后落库
* 跨资源的副作用（删账户时解除流水关联、删分组时清空组内账户……）
* 把 ORM 对象交给 ``serializers`` 转成前端既有结构

路由层只负责收参数、调这里、包响应。
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import or_

from ..db.base import new_id
from ..db.models import Account, Reconciliation, Transaction
from ..domain.balances import compute_balances_minor, is_liability_nature
from ..domain.catalog import (
    DEFAULT_CURRENCIES,
    DEFAULT_GROUPS,
    DEFAULT_TAGS,
    nature_for_type,
)
from ..domain.double_entry import base_minor
from ..domain.installments import summary
from ..domain.money import (
    from_micro,
    from_minor,
    from_qty_minor,
    to_minor,
    to_micro,
    to_qty_minor,
)
from ..domain import reconciliation as recon_domain
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from . import serializers as S
from . import balances as balances_service
from . import closing as closing_service
from . import fx as fx_service
from .seed import _ensure_system_accounts, seed_demo_ledger, seed_reference_data


# ==================================================================
# 账户
# ==================================================================
def _ensure_parent(repos: Repositories, parent_id: str | None) -> str | None:
    """校验父科目存在且可以承载子节点，返回清洗后的 id（空一律归一成 ``None``）。"""
    if not parent_id:
        return None
    parent = repos.accounts.get(parent_id)
    if parent is None:
        raise RepositoryError(f"父科目不存在：{parent_id}", 400)
    if parent.is_system:
        raise RepositoryError("不能把科目挂到系统科目下", 400)
    _guard_no_postings(repos, parent)
    return parent.id


def _guard_no_postings(repos: Repositories, parent) -> None:
    """给一个科目添加子科目之前，它自己必须**一笔流水都没有**。

    这是整套叶子口径的地基。「只有叶子能装钱」与「汇总只加叶子」是同一枚硬币
    的两面：一旦某个有流水的科目下面长出了子节点，它就从叶子变成了父节点，
    而净资产 / 统计的取数集合是**按叶子算的** —— 于是它名下的历史流水会
    凭空消失 —— 不报错，只是净资产悄悄少了一块。

    与其在每一处汇总里为「父节点自身的 Water 分子」打补丁，不如在写入前
    把这个状态拦掉：挂子节点前先把已有流水挪走。
    """
    used = repos.accounts.usage_counts().get(parent.id, 0)
    # 收支科目不是任何一笔流水的 account_id，只能通过 category 字段使用
    as_category = repos.transactions.count(filters=[Transaction.category == parent.id])
    if used or as_category:
        raise RepositoryError(
            f"「{parent.name}」已有 {used + as_category} 笔流水，不能再添加子科目"
            f"（先把这些流水迁到它的子科目下）", 400
        )


def _guard_move(repos: Repositories, account, target: str | None) -> None:
    """移动子树的合法性：不能成环，也不能把整棵子树挪到异类树上。"""
    from ..domain.hierarchy import children_map, cycle_error, same_class_error

    accounts = repos.accounts.list()
    children = children_map(accounts)
    reason = cycle_error(account.id, target, children)
    if reason:
        raise RepositoryError(reason, 400)

    index = {a.id: a for a in accounts}
    target_nature = index[target].nature if target else None
    reason = same_class_error(account.nature, target_nature)
    if reason:
        raise RepositoryError(f"{reason}（移动会带走整棵子树）", 400)


def _nature_for(repos: Repositories, parent_id: str | None,
                fallback: str) -> str:
    """子科目的财务元类别 = **父科目的类别**（同一棵树内必须一致）。"""
    if not parent_id:
        return fallback
    parent = repos.accounts.get(parent_id)
    return (parent.nature if parent else None) or fallback


def create_account(repos: Repositories, payload: dict) -> dict:
    _require(payload.get("name"), "账户名不能为空")
    _ensure_currency(repos, payload.get("currency"))
    _ensure_group(repos, payload.get("group_id"))

    account_type = payload.get("type") or "debit"
    parent_id = _ensure_parent(repos, payload.get("parent_id"))
    # 子树同类别：子类目沿用父科目所属的那棵树。记账挂错树的后果不是报错，
    # 而是净资产口径直接错（判据就是 nature），所以这里必须强行对齐。
    nature = _nature_for(repos, parent_id, nature_for_type(account_type))
    account = repos.accounts.create({
        "name": payload["name"],
        "type": account_type,
        "nature": nature,
        "currency": payload.get("currency") or "CNY",
        "group_id": payload.get("group_id"),
        "parent_id": parent_id,
        "sort": int(payload.get("sort") or 0),
        "meta_data": payload.get("meta_data") or {},
        "initial_balance_minor": to_minor(payload.get("initial_balance") or 0),
        "icon": payload.get("icon") or "",
        "note": payload.get("note") or "",
        "archived": bool(payload.get("archived")),
        "cycle_start_day": _clamp(payload.get("cycle_start_day"), 1, 28, 1),
        "cycle_end_day": _clamp(payload.get("cycle_end_day"), 1, 31, 31),
    })
    _rebuild_journal(repos)
    return S.account_out(account, tree=S.tree_of(repos.accounts.list()))


def update_account(repos: Repositories, account_id: str, payload: dict) -> dict:
    account = repos.accounts.get_or_404(account_id, "账户")
    data = dict(payload)

    if "currency" in data:
        _ensure_currency(repos, data["currency"])
    if "group_id" in data:
        _ensure_group(repos, data["group_id"])
    if "name" in data:
        _require(data["name"], "账户名不能为空")
    if "parent_id" in data:
        # 移动子树：环检测必须在写之前做，成环后整棵树再也走不到根，
        # 而报错会晚到「某次余额上卷死循环」时才出现。
        target = _ensure_parent(repos, data["parent_id"])
        _guard_move(repos, account, target)
        data["parent_id"] = target
        data["nature"] = _nature_for(repos, target, data.get("nature") or account.nature)
    if "type" in data:
        data["nature"] = data.get("nature") or nature_for_type(data["type"])
    if "initial_balance" in data:
        data["initial_balance_minor"] = to_minor(data.pop("initial_balance"))
    if "sort" in data:
        data["sort"] = int(data["sort"] or 0)
    if "cycle_start_day" in data:
        data["cycle_start_day"] = _clamp(data["cycle_start_day"], 1, 28, 1)
    if "cycle_end_day" in data:
        data["cycle_end_day"] = _clamp(data["cycle_end_day"], 1, 31, 31)
    if "archived" in data:
        data["archived"] = bool(data["archived"])

    account = repos.accounts.update(account, data)
    _rebuild_journal(repos)
    return S.account_out(account, balance=_balance_of(repos, account.id),
                         tree=S.tree_of(repos.accounts.list()))


def delete_account(repos: Repositories, account_id: str) -> dict:
    account = repos.accounts.get_or_404(account_id, "账户")
    # 有子科目的不许删。账户删除会走 ON DELETE SET NULL 把子科目的父指针清掉，
    # 于是整棵子树会「散落成一批孤儿根科目」—— 它们各自独立、各自参与净资产
    # 汇总，账立刻就不平了，而用户只点了「删一个分类」。
    from ..domain.hierarchy import can_delete, children_map

    children = children_map(repos.accounts.list())
    ok, count = can_delete(account_id, children)
    if not ok:
        raise RepositoryError(
            f"「{account.name}」下还有 {count} 个子科目，请先移走或删除它们", 400
        )
    # 显式解除关联，不依赖数据库级联，行为在两种数据库下完全一致。
    # 必须带上回收站里的流水：否则它们会留着指向已删账户的悬空 account_id，
    # 恢复回收站时就会得到一笔「账户不存在」的流水。
    for tx in repos.transactions.list(
        filters=[_or_account_refs(account_id)], include_deleted=True
    ):
        if tx.account_id == account_id:
            tx.account_id = None
        if tx.to_account_id == account_id:
            tx.to_account_id = None
    repos.reconciliations.delete_where(Reconciliation.account_id == account_id)
    repos.accounts.delete(account)
    _rebuild_journal(repos)
    return {"id": account_id, "deleted": True}


def toggle_account_archive(repos: Repositories, account_id: str) -> dict:
    account = repos.accounts.get_or_404(account_id, "账户")
    account.archived = not account.archived
    repos.session.flush()
    return S.account_out(account, balance=_balance_of(repos, account.id),
                         tree=S.tree_of(repos.accounts.list()))


# ==================================================================
# 分组
# ==================================================================
def create_group(repos: Repositories, payload: dict) -> dict:
    _require(payload.get("name"), "分组名称不能为空")
    group = repos.groups.create({
        "name": payload["name"],
        "color": payload.get("color") or "#4f6ef7",
        "sort": int(payload.get("sort") or (repos.groups.count() + 1)),
    })
    return S.group_out(group)


def update_group(repos: Repositories, group_id: str, payload: dict) -> dict:
    group = repos.groups.get_or_404(group_id, "账户分组")
    data = dict(payload)
    if "name" in data:
        _require(data["name"], "分组名称不能为空")
    if "sort" in data:
        data["sort"] = int(data["sort"] or 1)
    group = repos.groups.update(group, data)
    return S.group_out(group)


def delete_group(repos: Repositories, group_id: str) -> dict:
    group = repos.groups.get_or_404(group_id, "账户分组")
    affected = repos.accounts.unassign_group(group_id)
    repos.groups.delete(group)
    return {"id": group_id, "deleted": True, "unassignedAccounts": affected}


# ==================================================================
# 标签
# ==================================================================
def create_tag(repos: Repositories, payload: dict) -> dict:
    name = payload.get("name")
    _require(name, "标签名不能为空")
    if repos.tags.name_exists(name):
        raise RepositoryError("同名标签已存在")
    tag = repos.tags.create({"name": name, "color": payload.get("color") or "#737b95"})
    return S.tag_out(tag)


def update_tag(repos: Repositories, tag_id: str, payload: dict) -> dict:
    tag = repos.tags.get_or_404(tag_id, "标签")
    data = dict(payload)
    if "name" in data:
        _require(data["name"], "标签名不能为空")
        if repos.tags.name_exists(data["name"], exclude_id=tag_id):
            raise RepositoryError("同名标签已存在")
    tag = repos.tags.update(tag, data)
    return S.tag_out(tag)


def delete_tag(repos: Repositories, tag_id: str) -> dict:
    tag = repos.tags.get_or_404(tag_id, "标签")
    repos.tags.delete(tag)
    return {"id": tag_id, "deleted": True}


# ==================================================================
# 交易对象
# ==================================================================
def create_party(repos: Repositories, payload: dict) -> dict:
    _require(payload.get("name"), "交易对象名称不能为空")
    party = repos.parties.create({
        "name": payload["name"],
        "kind": payload.get("kind") or "商户",
        "tag_ids": payload.get("tag_ids") or [],
    })
    return S.party_out(party)


def update_party(repos: Repositories, party_id: str, payload: dict) -> dict:
    party = repos.parties.get_or_404(party_id, "交易对象")
    data = dict(payload)
    if "name" in data:
        _require(data["name"], "交易对象名称不能为空")
    party = repos.parties.update(party, data)
    return S.party_out(party)


def delete_party(repos: Repositories, party_id: str) -> dict:
    party = repos.parties.get_or_404(party_id, "交易对象")
    # 解除引用后再删，避免依赖级联行为差异；回收站里的流水一并解绑
    for tx in repos.transactions.list(
        filters=[Transaction.party_id == party_id], include_deleted=True
    ):
        tx.party_id = None
    repos.session.flush()
    repos.parties.delete(party)
    return {"id": party_id, "deleted": True}


# ==================================================================
# 币种
# ==================================================================
def create_currency(repos: Repositories, payload: dict) -> dict:
    code = (payload.get("code") or "").strip().upper()
    _require(code, "标的代码不能为空")
    if repos.currencies.exists(code):
        raise RepositoryError(f"标的 {code} 已存在")
    row = repos.currencies.create({
        "code": code,
        "name": payload.get("name") or code,
        "symbol": payload.get("symbol") or code,
        "rate_micro": to_micro(payload.get("rate") or 1),
        "kind": payload.get("kind") or "currency",
    })
    _rebuild_journal(repos)
    return S.currency_out(row)


def update_currency(repos: Repositories, code: str, payload: dict) -> dict:
    row = repos.currencies.get_or_404(code.upper(), "币种")
    data = dict(payload)
    if "rate" in data:
        rate = Decimal(str(data.pop("rate") or 1))
        if rate <= 0:
            raise RepositoryError("汇率必须大于 0")
        data["rate_micro"] = to_micro(rate)
    row = repos.currencies.update(row, data)
    _rebuild_journal(repos)
    return S.currency_out(row)


def delete_currency(repos: Repositories, code: str) -> dict:
    code = code.upper()
    row = repos.currencies.get_or_404(code, "币种")
    settings = repos.settings.get_singleton()
    if code == settings.base_currency:
        raise RepositoryError("不能删除基准币种")
    if code in repos.currencies.codes_in_use():
        raise RepositoryError("仍有账户或流水使用该币种，无法删除")
    repos.currencies.delete(row)
    return {"code": code, "deleted": True}


# ==================================================================
# 交易流水
# ==================================================================
def create_transaction(repos: Repositories, payload: dict) -> dict:
    data = _prepare_transaction(repos, payload)
    closing_service.assert_period_open(repos, data["date"])
    tx = repos.transactions.create(data)
    _rebuild_journal(repos)
    return S.transaction_out(tx)


def update_transaction(repos: Repositories, tx_id: str, payload: dict) -> dict:
    tx = repos.transactions.get_or_404(tx_id, "交易")
    merged: dict = {
        "date": tx.date,
        "type": tx.type,
        "account_id": tx.account_id,
        "to_account_id": tx.to_account_id,
        "amount": from_minor(tx.amount_minor),
        "to_amount": from_minor(tx.to_amount_minor) if tx.to_amount_minor else None,
        "currency": tx.currency,
        "rate": from_micro(tx.rate_micro),
        "qty": from_qty_minor(tx.qty_minor) if tx.qty_minor else None,
        "price": from_micro(tx.price_micro) if tx.price_micro else None,
        "category": tx.category,
        "party_id": tx.party_id,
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
    tx = repos.transactions.update(tx, data)
    _rebuild_journal(repos)
    return S.transaction_out(tx)


def delete_transaction(repos: Repositories, tx_id: str) -> dict:
    """删除单笔流水 —— 与批量删除同一口径：软删除进回收站，可恢复。

    两个入口（行内垃圾桶 / 批量删除）必须是同一种删除语义，
    否则「回收站」只覆盖一半路径，用户换个入口删就再也找不回来。
    """
    tx = repos.transactions.get_or_404(tx_id, "交易")
    closing_service.assert_period_open(repos, tx.date)
    if repos.transactions.soft_delete([tx_id]) == 0:
        raise RepositoryError("该流水已不在正常流水中（可能已在回收站里）")
    _rebuild_journal(repos)
    return {
        "id": tx_id,
        "deleted": True,
        "trashed": repos.transactions.trashed_count(),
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
    # 结账封存的期间必须先挡住：命中就整体拒绝，不做「删一半」的部分成功
    closing_service.assert_period_open(
        repos, *(t.date for t in repos.transactions.by_ids(ids))
    )
    deleted = repos.transactions.soft_delete(ids)
    if deleted == 0:
        # 传入的 id 全都已经不在「未删除」集合里。静默返回 0 会让用户以为删掉了，
        # 明确报错才能让前端把真实情况说清楚。
        raise RepositoryError("这些流水已不在正常流水中（可能已在回收站里）")
    _rebuild_journal(repos)
    return {
        "deleted": deleted,
        "ids": ids,
        "trashed": repos.transactions.trashed_count(),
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
    _rebuild_journal(repos)
    return {
        "restored": restored,
        "ids": clean,
        "trashed": repos.transactions.trashed_count(),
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


def _default_category(repos: Repositories, tx_type: str) -> str:
    """缺省分类：收入 / 支出各自那棵树的「其他」叶子。

    历史实现写死短码 ``"other"``，改造后它已经不是任何科目的 id，
    会让所有没选分类的流水悄悄落到兜底根科目上（不报错，只是不合账）。
    """
    from ..domain.catalog import ROOT_EXPENSE, ROOT_INCOME

    wanted = "income" if tx_type == "income" else "expense"
    root_id = ROOT_INCOME if wanted == "income" else ROOT_EXPENSE
    fallback = ""
    for acc in repos.accounts.list():
        if acc.id.endswith("_other") and acc.nature == wanted:
            return acc.id
        if acc.parent_id == root_id and not fallback:
            fallback = acc.id
    return fallback or f"root_{wanted}"


def _ensure_category_leg(repos: Repositories, category: str, tx_type: str) -> str:
    """分类腿的合法性：**该类别下的叶子科目**。

    transfer / exchange 不产生损益，分类只作备注用途，放行即可；
    income / expense 则严格要求类别与方向一致 ——
    一笔支出选了收入科目会让对方腿记到另一棵树上，金额翻错且照样平衡。
    """
    if tx_type not in {"income", "expense"}:
        return category or _default_category(repos, tx_type)

    from ..domain.hierarchy import children_map, is_leaf

    children = children_map(repos.accounts.list())
    acc = repos.accounts.get(category)
    if acc is None:
        raise RepositoryError(f"分类不存在：{category}", 400)
    expected = "income" if tx_type == "income" else "expense"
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
    if tx_type not in {"expense", "income", "transfer", "exchange", "buy", "sell"}:
        raise RepositoryError(f"未知交易类型：{tx_type}")
    is_trade = tx_type in {"buy", "sell"}

    account_id = payload.get("account_id")
    _require(account_id, "请选择账户")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)
    _ensure_funding_leg(repos, account, "账户")

    amount_minor = to_minor(payload.get("amount") or 0)
    if amount_minor <= 0:
        raise RepositoryError("金额必须大于 0")

    # 转入账户（转账 / 换汇 / 证券买卖）
    to_account = None
    to_account_id = None
    if tx_type in {"transfer", "exchange", "buy", "sell"}:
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

    installment_id = payload.get("installment_id")
    if installment_id and repos.installments.get(installment_id) is None:
        installment_id = None

    date_value = payload.get("date") or dt.date.today()
    if isinstance(date_value, str):
        date_value = dt.date.fromisoformat(date_value)

    base_currency = repos.settings.get_singleton().base_currency

    # 分类腿现在就是**一个科目**，而且必须是那个类别的叶子。
    # 默认不再是硬编码的 "other" 短码 —— 那个短码已经不存在了，会落到兜底根科目上。
    category = payload.get("category") or _default_category(repos, tx_type)
    category = _ensure_category_leg(repos, category, tx_type)

    # 证券腿：买入 / 卖出的数量与单价，以及「资金腿 ↔ 证券腿」的方向校验。
    qty_minor = 0
    price_micro = 0
    if is_trade:
        qty_minor = to_qty_minor(payload.get("qty") or 0)
        if qty_minor <= 0:
            raise RepositoryError("数量必须大于 0")
        price_micro = to_micro(payload.get("price") or 0)
        if price_micro <= 0:
            raise RepositoryError("成交单价必须大于 0")
        security_codes = balances_service.security_codes(repos)
        if tx_type == "buy":
            # 买入：转出 = 资金账户，转入 = 证券账户
            if to_account is None or to_account.currency not in security_codes:
                raise RepositoryError("买入的转入账户必须是证券标的账户")
            if account.currency in security_codes:
                raise RepositoryError("买入的转出账户必须是资金账户")
        else:
            # 卖出：转出 = 证券账户，转入 = 资金账户
            if account.currency not in security_codes:
                raise RepositoryError("卖出的转出账户必须是证券标的账户")
            if to_account is not None and to_account.currency in security_codes:
                raise RepositoryError("卖出的转入账户必须是资金账户")
            _assert_position_enough(repos, account, qty_minor, exclude_tx_id)

    # 主币种：换汇以「转出币种」、买卖以「资金账户币种」为主币种，其余以账户币种为准
    if tx_type in {"buy", "sell"}:
        fund_account = account if tx_type == "buy" else to_account
        currency = fund_account.currency if fund_account else base_currency
        _ensure_currency(repos, currency)
    elif tx_type == "exchange":
        currency = account.currency or base_currency
        _ensure_currency(repos, currency)
        if to_account is not None and to_account.currency == currency:
            raise RepositoryError("换汇的转入币种需与转出币种不同")
    else:
        currency = payload.get("currency") or account.currency or base_currency
        _ensure_currency(repos, currency)
        if tx_type == "transfer" and to_account is not None and to_account.currency != currency:
            raise RepositoryError("跨币种转账请使用换汇（exchange）类型")

    # 结算汇率 -> 本位币金额
    rate_micro = fx_service.resolve_settlement_rate(
        repos, currency, date_value, explicit=payload.get("rate")
    )
    base_amount_minor = base_minor(amount_minor, rate_micro)

    # 换汇的转入金额（目标币种）
    to_amount_minor = 0
    if tx_type == "exchange":
        if payload.get("to_amount") is not None:
            to_amount_minor = to_minor(payload.get("to_amount"))
        else:
            to_currency = to_account.currency if to_account is not None else base_currency
            to_rate = fx_service.mid_rate_micro(repos, to_currency, date_value)
            to_amount_minor = to_minor(from_minor(base_amount_minor) / from_micro(to_rate))

    tag_ids = payload.get("tag_ids")

    data: dict = {
        "date": date_value,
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
        "category": category,
        "party_id": party_id,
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


# ==================================================================
# 对账
# ==================================================================
def create_reconciliation(repos: Repositories, payload: dict) -> dict:
    account_id = payload.get("account_id")
    _require(account_id, "请选择账户")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)

    date_value = payload.get("date") or dt.date.today()
    if isinstance(date_value, str):
        date_value = dt.date.fromisoformat(date_value)

    statement_minor = to_minor(payload.get("statement_balance") or 0)
    system_minor = _balance_of(repos, account_id, up_to=date_value)
    diff_minor = statement_minor - system_minor

    row = repos.reconciliations.create({
        "account_id": account_id,
        "date": date_value,
        "statement_balance_minor": statement_minor,
        "system_balance_minor": system_minor,
        "diff_minor": diff_minor,
        "status": "balanced" if diff_minor == 0 else "diff",
        "note": payload.get("note") or "",
    })
    return S.reconciliation_out(row)


def update_reconciliation(repos: Repositories, recon_id: str, payload: dict) -> dict:
    row = repos.reconciliations.get_or_404(recon_id, "对账记录")
    data = dict(payload)
    if "date" in data and isinstance(data["date"], str):
        data["date"] = dt.date.fromisoformat(data["date"])
    if "statement_balance" in data:
        statement_minor = to_minor(data.pop("statement_balance"))
        data["statement_balance_minor"] = statement_minor
        data["diff_minor"] = statement_minor - int(row.system_balance_minor or 0)
        data.setdefault("status", "balanced" if data["diff_minor"] == 0 else "diff")
    row = repos.reconciliations.update(row, data)
    return S.reconciliation_out(row)


def delete_reconciliation(repos: Repositories, recon_id: str) -> dict:
    row = repos.reconciliations.get_or_404(recon_id, "对账记录")
    repos.reconciliations.delete(row)
    return {"id": recon_id, "deleted": True}


def adjust_reconciliation(repos: Repositories, recon_id: str) -> dict:
    """按差异生成一笔对账调整流水，并把状态置为 adjusted。"""
    recon = repos.reconciliations.get_or_404(recon_id, "对账记录")
    account = repos.accounts.get(recon.account_id)
    if account is None:
        raise RepositoryError("对账记录关联的账户已不存在", 404)

    diff = int(recon.diff_minor or 0)
    if diff == 0:
        raise RepositoryError("无差异，无需调整")
    # 调整会按对账日期补一笔流水，落的期间必须是开放的
    closing_service.assert_period_open(repos, recon.date)

    liab = is_liability_nature(account.nature)
    if diff > 0:
        tx_type = "expense" if liab else "income"
    else:
        tx_type = "income" if liab else "expense"

    symbol = _symbol(repos, account.currency)
    note = (
        f"对账调整（依据 {recon.date:%Y-%m-%d} 对账，"
        f"差异 {symbol}{abs(from_minor(diff)):,.2f}）"
    )

    rate_micro = fx_service.resolve_settlement_rate(repos, account.currency, recon.date)
    tx = repos.transactions.create({
        "date": recon.date,
        "type": tx_type,
        "account_id": account.id,
        "to_account_id": None,
        "amount_minor": abs(diff),
        "to_amount_minor": 0,
        "currency": account.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(abs(diff), rate_micro),
        # 对账调整专用分类，不存在时退回默认。写死 "other" 会落到兜底根科目上
        "category": _default_category(repos, tx_type),
        "party_id": None,
        "tag_ids": ["t_adj"] if repos.tags.exists("t_adj") else [],
        "note": note,
    })
    recon.status = "adjusted"
    repos.session.flush()
    _rebuild_journal(repos)

    return {"reconciliation": S.reconciliation_out(recon), "transaction": S.transaction_out(tx)}


def complete_reconciliation(repos: Repositories, payload: dict) -> dict:
    """完成一次「账单周期对账」：落逐笔核对标记 + 建 / 更新本期对账记录。

    两件事必须一起做 —— 在账户对账页上，用户勾完流水、点一次「完成对账」，
    期望被记下来的是**这一期的对账结论**，而不是两个各自孤立的动作。

    * ``transaction_ids`` 是本期**已勾选的全量**（不是增量）：勾选状态就是核对
      结果的唯一真相，本期内不在集合里的流水会被标回未核对。因此重复提交幂等。
    * 同一账户同一周期只维护**一条**对账记录，重复提交就地更新，
      不会让 ``alerts.diffReconciliations`` 越数越多。
    * ``statement_balance`` 不传就按系统账面记（视为平账），
      这样「只逐笔核对、不抄账单余额」的用法也能留痕。

    刻意**不**调 ``closing.assert_period_open()``：核对标记是纯元数据、
    对账记录也不是账务凭证，两者都不参与金额演算，事后补核对已封存月份是正常需求。
    """
    account_id = payload.get("account_id")
    _require(account_id, "请选择账户")
    account = repos.accounts.get(account_id)
    if account is None:
        raise RepositoryError(f"账户不存在：{account_id}", 404)
    if account.is_system:
        raise RepositoryError("系统科目是分录对手方，没有银行 / 平台账单可对", 400)

    start = _to_date(payload.get("cycle_start"))
    end = _to_date(payload.get("cycle_end"))
    if start is None or end is None:
        raise RepositoryError("请提供账单周期的起止日期")
    if end < start:
        raise RepositoryError("账单周期结束日不能早于起始日")

    rows = recon_domain.cycle_rows(account, repos.transactions.list(), start, end)
    allowed = {row.id for row in rows}
    picked = set(payload.get("transaction_ids") or [])
    stray = picked - allowed
    if stray:
        raise RepositoryError(
            f"有 {len(stray)} 笔流水不属于该账户的这个账单周期，请刷新页面后重试", 400
        )

    # ---- 1. 逐笔核对标记：勾选 = 已核对，未勾选 = 未核对
    stamp = dt.datetime.now()
    marked = cleared = 0
    for row in rows:
        if row.id in picked:
            if row.reconciled_at is None:
                row.reconciled_at = stamp
                marked += 1
        elif row.reconciled_at is not None:
            row.reconciled_at = None
            cleared += 1

    # ---- 2. 对账记录：同周期只留一条，就地更新
    system_minor = _balance_of(repos, account_id, up_to=end)
    raw_statement = payload.get("statement_balance")
    statement_minor = system_minor if raw_statement is None else to_minor(raw_statement)
    diff_minor = statement_minor - system_minor

    existing = [
        r for r in repos.reconciliations.list()
        if r.account_id == account_id and r.date and start <= r.date <= end
    ]
    record = max(existing, key=lambda r: r.date) if existing else None
    data = {
        "date": end,
        "statement_balance_minor": statement_minor,
        "system_balance_minor": system_minor,
        "diff_minor": diff_minor,
        # 重新对账时旧的 adjusted 会被覆盖：差异重新说话了，
        # 留着一个「已调整」而账又对不上，比让它回到 diff 更误导。
        "status": "balanced" if diff_minor == 0 else "diff",
        "note": payload.get("note") or "",
    }
    if record is None:
        record = repos.reconciliations.create({"account_id": account_id, **data})
    else:
        record = repos.reconciliations.update(record, data)

    repos.session.flush()
    return {
        "reconciliation": S.reconciliation_out(record),
        "accountId": account_id,
        "cycleStart": start.isoformat(),
        "cycleEnd": end.isoformat(),
        "marked": marked,
        "cleared": cleared,
        "reconciledCount": len(picked),
        "unreconciledCount": len(allowed) - len(picked),
    }


# ==================================================================
# 分期计划
# ==================================================================
def create_installment(repos: Repositories, payload: dict) -> dict:
    data = _prepare_installment(repos, payload)
    inst = repos.installments.create(data)
    return installment_with_summary(repos, inst)


def update_installment(repos: Repositories, inst_id: str, payload: dict) -> dict:
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    current = S.installment_out(inst)
    merged = {**current, **payload}
    data = _prepare_installment(repos, merged, partial=True)
    inst = repos.installments.update(inst, data)
    return installment_with_summary(repos, inst)


def delete_installment(repos: Repositories, inst_id: str) -> dict:
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    # 已记账的流水保留，仅解除关联（与原前端行为一致）；回收站里的也一并解绑
    for tx in repos.transactions.by_installment(inst_id, include_deleted=True):
        tx.installment_id = None
    repos.session.flush()
    repos.installments.delete(inst)
    return {"id": inst_id, "deleted": True, "transactionsKept": True}


def pay_installment_period(repos: Repositories, inst_id: str, period: int) -> dict:
    """为指定期数记一笔支出流水。"""
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    account = repos.accounts.get(inst.account_id)
    if account is None:
        raise RepositoryError("分期计划关联的账户已不存在", 404)
    # 记账日期是「今天」，落在已结账的月份时同样要挡
    closing_service.assert_period_open(repos, dt.date.today())

    info = summary(inst)
    row = next((r for r in info["rows"] if r["index"] == period), None)
    if row is None:
        raise RepositoryError(f"第 {period} 期不存在")

    tag_ids = [t.id for t in inst.tags]
    if repos.tags.exists("t_inst") and "t_inst" not in tag_ids:
        tag_ids.append("t_inst")

    symbol = _symbol(repos, inst.currency)
    note = f"{inst.name} 第 {row['index']}/{inst.periods} 期"
    if row["fee"]:
        note += f"（含手续费 {symbol}{row['fee']:,.2f}）"

    rate_micro = fx_service.resolve_settlement_rate(repos, inst.currency, dt.date.today())
    tx = repos.transactions.create({
        "date": dt.date.today(),
        "type": "expense",
        "account_id": inst.account_id,
        "to_account_id": None,
        "amount_minor": to_minor(row["total"]),
        "to_amount_minor": 0,
        "currency": inst.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(to_minor(row["total"]), rate_micro),
        "category": inst.category or _default_category(repos, "expense"),
        "party_id": inst.party_id,
        "tag_ids": tag_ids,
        "note": note,
        "installment_id": inst.id,
        "period_index": row["index"],
    })

    if inst.paid_periods < row["index"]:
        inst.paid_periods = row["index"]
    if inst.paid_periods >= inst.periods:
        inst.status = "done"
    repos.session.flush()
    _rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
    }


def settle_installment(repos: Repositories, inst_id: str) -> dict:
    """提前结清：把剩余各期一次性记为一笔支出。"""
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    account = repos.accounts.get(inst.account_id)
    if account is None:
        raise RepositoryError("分期计划关联的账户已不存在", 404)
    # 结清会按「今天」补一笔支出流水，落的期间必须是开放的
    closing_service.assert_period_open(repos, dt.date.today())

    info = summary(inst)
    unpaid = [r for r in info["rows"] if not r["paid"]]
    if not unpaid:
        raise RepositoryError("该分期已全部结清")

    total = sum((r["total"] for r in unpaid), Decimal("0"))
    symbol = _symbol(repos, inst.currency)

    rate_micro = fx_service.resolve_settlement_rate(repos, inst.currency, dt.date.today())
    tx = repos.transactions.create({
        "date": dt.date.today(),
        "type": "expense",
        "account_id": inst.account_id,
        "to_account_id": None,
        "amount_minor": to_minor(total),
        "to_amount_minor": 0,
        "currency": inst.currency,
        "rate_micro": rate_micro,
        "base_amount_minor": base_minor(to_minor(total), rate_micro),
        "category": inst.category or _default_category(repos, "expense"),
        "party_id": inst.party_id,
        "tag_ids": [t.id for t in inst.tags],
        "note": f"{inst.name} 提前结清（共 {len(unpaid)} 期，{symbol}{total:,.2f}）",
        "installment_id": inst.id,
    })

    inst.paid_periods = inst.periods
    inst.status = "done"
    repos.session.flush()
    _rebuild_journal(repos)

    return {
        "transaction": S.transaction_out(tx),
        "installment": installment_with_summary(repos, inst),
        "settledPeriods": len(unpaid),
        "settledAmount": float(total),
    }


def toggle_installment_status(repos: Repositories, inst_id: str) -> dict:
    inst = repos.installments.get_or_404(inst_id, "分期计划")
    inst.status = "done" if inst.status == "active" else "active"
    repos.session.flush()
    return installment_with_summary(repos, inst)


def _prepare_installment(repos: Repositories, payload: dict,
                         *, partial: bool = False) -> dict:
    name = payload.get("name")
    _require(name, "请填写计划名称")

    account_id = payload.get("account_id")
    _require(account_id, "请选择扣款账户")
    if repos.accounts.get(account_id) is None:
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
    _ensure_currency(repos, currency)

    start_date = payload.get("start_date") or dt.date.today()
    if isinstance(start_date, str):
        start_date = dt.date.fromisoformat(start_date)

    party_id = payload.get("party_id")
    if party_id and repos.parties.get(party_id) is None:
        party_id = None

    interval = payload.get("interval") or "monthly"
    if interval not in {"monthly", "biweekly", "quarterly"}:
        raise RepositoryError(f"未知分期间隔：{interval}")

    fee_rate = Decimal(str(payload.get("fee_rate") or 0))

    data: dict = {
        "name": name,
        "party_id": party_id,
        "account_id": account_id,
        "total_amount_minor": total_minor,
        "currency": currency,
        "periods": periods,
        "paid_periods": paid_periods,
        "start_date": start_date,
        "interval": interval,
        "fee_rate_micro": to_micro(fee_rate),
        "category": payload.get("category") or "other",
        "note": payload.get("note") or "",
        "status": payload.get("status") or "active",
    }
    tag_ids = payload.get("tag_ids")
    if tag_ids is not None:
        data["tag_ids"] = tag_ids
    return data


def installment_with_summary(repos: Repositories, inst) -> dict:
    """分期计划 + 还款计划表 + 汇总。

    整形只在 ``serializers.installment_detail_out`` 一处，列表与详情接口
    因此必然是同一个形状。
    """
    return S.decimal_payload(S.installment_detail_out(inst))


# ==================================================================
# 设置
# ==================================================================
def update_settings(repos: Repositories, payload: dict) -> dict:
    row = repos.settings.get_singleton()
    data = dict(payload)

    if "base_currency" in data:
        code = (data["base_currency"] or "").strip().upper()
        _require(code, "基准币种不能为空")
        # 基准币种必须存在于币种表，且汇率固定为 1
        currency = repos.currencies.ensure(code)
        if int(currency.rate_micro) != 1_000_000:
            currency.rate_micro = 1_000_000
        data["base_currency"] = code

    if "wallpaper" in data and data["wallpaper"] is not None:
        wp = dict(data.pop("wallpaper"))
        if "id" in wp:
            data["wallpaper_id"] = wp["id"] or "none"
        if "custom" in wp:
            data["wallpaper_custom"] = wp["custom"]
        if "opacity" in wp and wp["opacity"] is not None:
            data["wallpaper_opacity"] = float(wp["opacity"])
        if "blur" in wp and wp["blur"] is not None:
            data["wallpaper_blur"] = int(wp["blur"])

    row = repos.settings.update(row, data)
    _rebuild_journal(repos)
    return S.settings_out(row)


# ==================================================================
# 状态级操作
# ==================================================================
def reset_to_demo(repos: Repositories) -> dict:
    """清空账本并恢复示例数据（保留设置）。"""
    setting = repos.settings.get_singleton()
    preserved = {
        "base_currency": setting.base_currency,
        "theme": setting.theme,
        "accent": setting.accent,
        "wallpaper_id": setting.wallpaper_id,
        "wallpaper_custom": setting.wallpaper_custom,
        "wallpaper_opacity": setting.wallpaper_opacity,
        "wallpaper_blur": setting.wallpaper_blur,
    }
    _wipe_ledger(repos)
    repos.settings.update(repos.settings.get_singleton(), preserved)
    seed_reference_data(repos)
    seed_demo_ledger(repos)
    repos.session.flush()
    _rebuild_journal(repos)
    return {"reset": True}


def clear_all(repos: Repositories) -> dict:
    """清空全部业务数据，仅保留币种表与分组（与原前端一致）。"""
    kept_currencies = [(c.code, c.name, c.symbol, c.rate_micro) for c in repos.currencies.list()]
    kept_groups = [(g.id, g.name, g.color, g.sort) for g in repos.groups.list()]

    _wipe_ledger(repos, keep_reference=True)
    repos.session.flush()

    # 恢复分组（账户已清空，重建同名分组）
    for code, name, symbol, rate_micro in kept_currencies:
        if not repos.currencies.exists(code):
            repos.currencies.create({"code": code, "name": name,
                                     "symbol": symbol, "rate_micro": rate_micro})
    for group_id, name, color, sort in kept_groups:
        if not repos.groups.exists(group_id):
            repos.groups.create({"id": group_id, "name": name, "color": color, "sort": sort})
    for tag in DEFAULT_TAGS:
        if not repos.tags.exists(tag["id"]):
            repos.tags.create(tag)

    _ensure_system_accounts(repos)
    repos.session.flush()
    _rebuild_journal(repos)
    return {"cleared": True, "kept": {
        "currencies": len(kept_currencies),
        "groups": len(kept_groups),
    }}


def purge_ledger(repos: Repositories) -> dict:
    """清除账本数据：把当前库恢复成「刚装好、一行记录都没有」的样子。

    与 :func:`clear_all` 的区别（两者都不可撤销，别混淆）：

    ==================  ==================  ==================
    \\                   清空所有数据         清除账本数据
    ==================  ==================  ==================
    账户 / 流水 / 分期  清                  清
    对账 / 结账记录     清                  清
    交易对象            清                  清
    币种 / 分组 / 标签  **保留**（含自定义）  **清**，只留默认目录
    汇率中间价 `fx_rates` 保留                清
    主题 / 壁纸设置      保留                保留
    ==================  ==================  ==================

    也就是说 ``clear_all`` 保的是「用户攒下来的分类体系」，``purge`` 连这个也不留，
    真正回到出厂状态。清完立刻重建基础目录与系统科目 —— 分录必须有对手方科目，
    否则下一次写流水就会因为找不到 ``gl_income`` 而炸。

    汇率中间价一并清掉是有意的：它是本币记账下「净资产重估」的唯一真相源，
    留着旧汇率表却没有任何流水，只会让统计页显示一段无主的历史汇兑损益。
    外观设置（主题 / 壁纸 / 基准币种）不动 —— 那不属于账本数据。
    """
    before = {
        # 只数真实账户：系统科目是清库后**要保留**的，算进「已清掉」会让前端
        # 提示多报 5 个，和 kept.systemAccounts 也重复计数。
        "accounts": len([a for a in repos.accounts.list() if not a.is_system]),
        "systemAccounts": len([a for a in repos.accounts.list() if a.is_system]),
        "transactions": len(repos.transactions.list(include_deleted=True)),
        "installments": len(repos.installments.list()),
        "reconciliations": len(repos.reconciliations.list()),
        "currencies": len(repos.currencies.list()),
        "groups": len(repos.groups.list()),
        "tags": len(repos.tags.list()),
        "parties": len(repos.parties.list()),
        "fxRates": len(repos.fx_rates.list()),
        "closings": len(repos.closings.list()),
    }
    base = repos.settings.get_singleton().base_currency

    _wipe_ledger(repos)                 # 全清，含币种 / 分组 / 标签 / 对象
    repos.fx_rates.clear()
    # 基准币种可能是用户自己加的（不在默认目录里），必须先建回来：
    # 紧接着的 seed_reference_data 会给系统科目挂上这个币种。
    base_currency = repos.currencies.ensure(base) if base else None
    repos.session.flush()

    seed_reference_data(repos)          # 默认币种 / 分组 / 标签 / 系统科目
    if base_currency is not None:
        base_currency.rate_micro = 1_000_000    # 基准币种汇率恒为 1
    repos.session.flush()
    _rebuild_journal(repos)

    return {
        "purged": True,
        "removed": before,
        "kept": {
            "baseCurrency": base,
            "systemAccounts": len([a for a in repos.accounts.list() if a.is_system]),
            "currencies": len(repos.currencies.list()),
        },
    }

def _wipe_ledger(repos: Repositories, *, keep_reference: bool = False) -> None:
    """清空账本表。``keep_reference`` 为真时保留币种与分组。

    已结账期间必须一并清掉：流水没了，期间记录却留着的话，
    用户会莫名其妙地被「该期间已结账」挡住 —— 而那些月份可能已经没有任何数据。
    """
    repos.closings.clear()
    repos.journal.clear_lines()
    repos.reconciliations.clear()
    repos.transactions.clear()
    repos.installments.clear()
    repos.session.flush()
    repos.accounts.clear()
    repos.session.flush()
    if not keep_reference:
        repos.parties.clear()
        repos.tags.clear()
        repos.currencies.clear()
        repos.groups.clear()
    else:
        repos.parties.clear()
        repos.tags.clear()
    repos.session.flush()


def export_state(repos: Repositories) -> dict:
    """导出整份账本（与旧版 JSON 备份结构兼容）。"""
    from .state import build_state

    state = build_state(repos)
    state["exportedAt"] = dt.datetime.now().isoformat(timespec="seconds")
    state["format"] = "ledger-json"
    return state


def import_state(repos: Repositories, payload: dict) -> dict:
    """导入旧版/新版 JSON 备份，整体覆盖当前账本。"""
    accounts = payload.get("accounts") or []
    if not isinstance(accounts, list):
        raise RepositoryError("导入失败：accounts 字段格式不正确")

    _wipe_ledger(repos)

    # ---- 币种 ----
    for cur in payload.get("currencies") or DEFAULT_CURRENCIES:
        code = str(cur.get("code") or "").strip().upper()
        if not code:
            continue
        repos.currencies.create({
            "code": code,
            "name": cur.get("name") or code,
            "symbol": cur.get("symbol") or code,
            "rate_micro": to_micro(cur.get("rate") or 1),
        })
    for cur in DEFAULT_CURRENCIES:
        if not repos.currencies.exists(cur["code"]):
            repos.currencies.create({
                "code": cur["code"], "name": cur["name"],
                "symbol": cur["symbol"], "rate_micro": to_micro(cur["rate"]),
            })

    # ---- 分组 / 标签 / 对象 ----
    for group in payload.get("groups") or DEFAULT_GROUPS:
        gid = group.get("id")
        if not gid or repos.groups.exists(gid):
            continue
        repos.groups.create({
            "id": gid, "name": group.get("name") or gid,
            "color": group.get("color") or "#4f6ef7",
            "sort": int(group.get("sort") or 1),
        })

    valid_tag_ids = set()
    for tag in payload.get("tags") or DEFAULT_TAGS:
        tid = tag.get("id")
        if not tid or repos.tags.exists(tid):
            continue
        repos.tags.create({
            "id": tid, "name": tag.get("name") or tid,
            "color": tag.get("color") or "#737b95",
        })
        valid_tag_ids.add(tid)
    for tag in DEFAULT_TAGS:
        if repos.tags.exists(tag["id"]):
            valid_tag_ids.add(tag["id"])

    for party in payload.get("parties") or []:
        pid = party.get("id")
        if not pid or repos.parties.exists(pid):
            continue
        repos.parties.create({
            "id": pid,
            "name": party.get("name") or pid,
            "kind": party.get("kind") or "商户",
            "tag_ids": [t for t in (party.get("tagIds") or []) if t in valid_tag_ids],
        })

    repos.session.flush()

    # ---- 账户 ----
    for acc in accounts:
        aid = acc.get("id")
        if not aid or repos.accounts.exists(aid):
            continue
        group_id = acc.get("groupId")
        if group_id and not repos.groups.exists(group_id):
            group_id = None
        acc_type = acc.get("type") or "debit"
        repos.accounts.create({
            "id": aid,
            "name": acc.get("name") or aid,
            "type": acc_type,
            "nature": nature_for_type(acc_type),
            "currency": (acc.get("currency") or "CNY").upper(),
            "group_id": group_id,
            "initial_balance_minor": to_minor(acc.get("initialBalance") or 0),
            "icon": acc.get("icon") or "",
            "note": acc.get("note") or "",
            "archived": bool(acc.get("archived")),
            "cycle_start_day": _clamp(acc.get("cycleStartDay"), 1, 28, 1),
            "cycle_end_day": _clamp(acc.get("cycleEndDay"), 1, 31, 31),
        })

    _ensure_system_accounts(repos)
    repos.session.flush()

    # ---- 分期（先于流水，流水要引用它）----
    valid_inst_ids: set[str] = set()
    for inst in payload.get("installments") or []:
        iid = inst.get("id")
        if not iid or repos.installments.exists(iid):
            continue
        account_id = inst.get("accountId")
        if account_id and not repos.accounts.exists(account_id):
            account_id = None
        party_id = inst.get("partyId")
        if party_id and not repos.parties.exists(party_id):
            party_id = None
        repos.installments.create({
            "id": iid,
            "name": inst.get("name") or iid,
            "party_id": party_id,
            "account_id": account_id,
            "total_amount_minor": to_minor(inst.get("totalAmount") or 0),
            "currency": (inst.get("currency") or "CNY").upper(),
            "periods": max(1, int(inst.get("periods") or 1)),
            "paid_periods": max(0, int(inst.get("paidPeriods") or 0)),
            "start_date": _to_date(inst.get("startDate"), strict=False) or dt.date.today(),
            "interval": inst.get("interval") or "monthly",
            "fee_rate_micro": to_micro(inst.get("feeRate") or 0),
            "category": inst.get("category") or _default_category(repos, "expense"),
            "tag_ids": [t for t in (inst.get("tagIds") or []) if t in valid_tag_ids],
            "note": inst.get("note") or "",
            "status": inst.get("status") or "active",
        })
        valid_inst_ids.add(iid)

    repos.session.flush()

    # ---- 流水 ----
    tx_rows: list[dict] = []
    for tx in payload.get("transactions") or []:
        account_id = tx.get("accountId")
        if account_id and not repos.accounts.exists(account_id):
            account_id = None
        to_account_id = tx.get("toAccountId")
        if to_account_id and not repos.accounts.exists(to_account_id):
            to_account_id = None
        party_id = tx.get("partyId")
        if party_id and not repos.parties.exists(party_id):
            party_id = None
        installment_id = tx.get("installmentId")
        if installment_id and installment_id not in valid_inst_ids:
            installment_id = None

        currency = (tx.get("currency") or "CNY").upper()
        cur = repos.currencies.get(currency)
        rate_micro = int(cur.rate_micro) if cur else 1_000_000
        amount_minor = to_minor(tx.get("amount") or 0)
        base_amount_minor = base_minor(amount_minor, rate_micro)

        tx_rows.append({
            "id": tx.get("id") or new_id("t_"),
            "date": _to_date(tx.get("date"), strict=False) or dt.date.today(),
            "type": tx.get("type") or "expense",
            "account_id": account_id,
            "to_account_id": to_account_id,
            "amount_minor": amount_minor,
            "to_amount_minor": 0,
            "currency": currency,
            "rate_micro": rate_micro,
            "base_amount_minor": base_amount_minor,
            "category": tx.get("category") or _default_category(repos, tx.get("type") or "expense"),
            "party_id": party_id,
            "note": tx.get("note") or "",
            "installment_id": installment_id,
            "period_index": tx.get("periodIndex"),
            "tags": [t for t in (tx.get("tagIds") or []) if t in valid_tag_ids],
        })

    for row in tx_rows:
        tag_ids = row.pop("tags")
        obj = repos.transactions.create(row)
        if tag_ids:
            repos.transactions.update(obj, {"tag_ids": tag_ids})

    # ---- 对账 ----
    for recon in payload.get("reconciliations") or []:
        account_id = recon.get("accountId")
        if account_id and not repos.accounts.exists(account_id):
            account_id = None
        repos.reconciliations.create({
            "id": recon.get("id") or new_id("r_"),
            "account_id": account_id,
            "date": _to_date(recon.get("date"), strict=False) or dt.date.today(),
            "statement_balance_minor": to_minor(recon.get("statementBalance") or 0),
            "system_balance_minor": to_minor(recon.get("systemBalance") or 0),
            "diff_minor": to_minor(recon.get("diff") or 0),
            "status": recon.get("status") or "balanced",
            "note": recon.get("note") or "",
        })

    # ---- 设置 ----
    raw_settings = payload.get("settings") or {}
    if raw_settings:
        patch: dict = {}
        if raw_settings.get("baseCurrency"):
            patch["base_currency"] = str(raw_settings["baseCurrency"]).upper()
        if raw_settings.get("theme"):
            patch["theme"] = raw_settings["theme"]
        if raw_settings.get("accent"):
            patch["accent"] = raw_settings["accent"]
        wp = raw_settings.get("wallpaper")
        if isinstance(wp, dict):
            patch["wallpaper"] = {
                "id": wp.get("id") or "none",
                "custom": wp.get("custom"),
                "opacity": wp.get("opacity") or 0.78,
                "blur": wp.get("blur") or 16,
            }
        if patch:
            update_settings(repos, patch)

    repos.session.flush()
    _rebuild_journal(repos)
    return {
        "imported": True,
        "recovered": {
            "accounts": len(accounts),
            "transactions": len(tx_rows),
        },
    }


# ==================================================================
# 内部工具
# ==================================================================
def _require(value, message: str) -> None:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise RepositoryError(message)


def _to_date(value, *, strict: bool = True) -> dt.date | None:
    """把入参里的日期统一成 ``dt.date``（Pydantic 给的是 ``date``，
    直接调服务层（如 smoke / 脚本）时可能是 ISO 字符串）。

    ``strict=True``（默认）：格式非法直接抛 ``ValueError``。
    ``strict=False``：格式非法返回 ``None`` —— 只用于导入外部数据
    （``import_state``），那里一条脏日期不该让整份导入失败。
    """
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    raw = str(value)
    try:
        return dt.date.fromisoformat(raw if strict else raw[:10])
    except ValueError:
        if strict:
            raise
        return None


def _clamp(value, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _ensure_currency(repos: Repositories, code: str | None) -> None:
    if not code:
        return
    repos.currencies.ensure(str(code).strip().upper())


def _ensure_group(repos: Repositories, group_id: str | None) -> None:
    if group_id and not repos.groups.exists(group_id):
        raise RepositoryError(f"账户分组不存在：{group_id}", 404)


def _symbol(repos: Repositories, code: str) -> str:
    currency = repos.currencies.get(code)
    return currency.symbol if currency else code


def _balance_of(repos: Repositories, account_id: str, up_to: dt.date | None = None) -> int:
    """账户余额（最小单位）。统一走 :mod:`services.balances` 的唯一实现。"""
    from . import balances as balances_service

    # up_to 有值时可以只取该账户的流水，省一次全表扫描
    transactions = repos.transactions.by_account(account_id, up_to) if up_to else None
    return balances_service.balance_of(
        repos, account_id, up_to=up_to, transactions=transactions
    )


def _or_account_refs(account_id: str):
    return or_(Transaction.account_id == account_id,
               Transaction.to_account_id == account_id)


def _rebuild_journal(repos: Repositories) -> None:
    """清空并全量重建会计分录（含汇兑损益）。"""
    from . import journaling

    journaling.rebuild_journal(repos)
