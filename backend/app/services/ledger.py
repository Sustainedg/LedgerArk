# AI生成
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
from collections.abc import Mapping, Sequence
from decimal import Decimal

from sqlalchemy import or_

from ..db.base import new_id
from ..db.models import Account, Reconciliation, Transaction
from ..domain.balances import compute_balances_minor, is_holding_account, is_wallet_account
from ..domain.catalog import (
    CURRENCY_KIND,
    HOLDING_FLAG,
    WALLET_FLAG,
    resolve_root_id_for,
)
from ..domain.double_entry import base_minor
from ..domain.money import (
    from_micro,
    from_minor,
    from_qty_minor,
    to_minor,
    to_micro,
    to_qty_minor,
)


from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from . import serializers as S
from . import closing as closing_service
from . import fx as fx_service
from .seed import (
    _ensure_system_accounts,
    retire_orphan_holdings,
    seed_instrument_kinds,
    seed_reference_data,
    upgrade_accounts_to_wallets,
)



# ==================================================================
# 账户
# ==================================================================
def _existing_root(repos: Repositories, nature: str | None) -> str | None:
    """该性质的根科目，取**库里真实存在**的那个 id。

    🚨 不能直接用 ``root_id_for(nature, repos.scope_token)``：那是纯推导，
    算出来的 ``root_expense__l_<账本>`` 在账本化之前播种的老账本里不存在
    （那边的后缀是历史 ``__u_<uid>``，按《多账本与企业级用户体系设计》§15.5
    **不做改写**）。拿推导值当兜底父指针，``_ensure_parent`` 会 400
    「父科目不存在」⇒ 新建账户 / 收支分类整个不可用。
    """
    ids = {a.id for a in repos.accounts.list()}
    return resolve_root_id_for(nature, ids, repos.scope_token)


def _ensure_parent(repos: Repositories, parent_id: str | None) -> str | None:
    """校验父科目存在、**属于当前账本**、且可以承载子节点；返回清洗后的 id。

    🚨 **「属于当前账本」这一条不能省。** ``repos.accounts.get()`` 走
    ``session.get()``（主键直查），**不叠加** ``scope()`` —— 拿别的账本的科目 id
    当父指针照样能通过「存在」校验。放过去的后果是一个**悬空子节点**：
    列表接口是返回了它，但视图按根科目渲染树，而它的根不在本账本里 ⇒
    永远画不出来。用户看到的现象正是「提示新增成功，列表里没有」。
    早先 ``root_id_for(nature, user_id)`` 又会把兜底父指针算到**另一个账本**的
    根科目上（id 后缀只带用户），于是每一笔新增都精确地掉进这个坑。
    """
    if not parent_id:
        return None
    parent = repos.accounts.get(parent_id)
    if parent is None:
        raise RepositoryError(f"父科目不存在：{parent_id}", 400)
    if repos.ledger_id:
        if parent.ledger_id and parent.ledger_id != repos.ledger_id:
            raise RepositoryError(
                f"父科目「{parent.name}」不属于当前账本，账本之间不能互为父子", 400
            )
    elif repos.user_id and parent.user_id and parent.user_id != repos.user_id:
        raise RepositoryError(f"父科目「{parent.name}」不属于当前用户", 400)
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
    used = repos.accounts.posting_counts().get(parent.id, 0)
    if used:
        raise RepositoryError(
            f"「{parent.name}」已有 {used} 笔流水，不能再添加子科目"
            f"（先把这些流水迁到它的子科目下）", 400
        )


def _guard_move(repos: Repositories, account, target: str | None,
                nature: str | None = None) -> None:
    """移动子树的合法性：不能成环，也不能把整棵子树挪到异类树上。

    :param nature: 本次**打算改成**的性质。改性质与改父指针常常是同一个动作
        （储蓄卡改信用卡 = 资产树换到负债树），此时判「异类树」要拿新性质去比，
        仍拿 ``account.nature`` 这个旧值会把**唯一合法的换树路径**也一起拦掉。
    """
    from ..domain.hierarchy import children_map, cycle_error, same_class_error

    accounts = repos.accounts.list()
    children = children_map(accounts)
    reason = cycle_error(account.id, target, children)
    if reason:
        raise RepositoryError(reason, 400)

    index = {a.id: a for a in accounts}
    target_nature = index[target].nature if target else None
    reason = same_class_error(nature or account.nature, target_nature)
    if reason:
        raise RepositoryError(f"{reason}（移动会带走整棵子树）", 400)


def _guard_nature_change(repos: Repositories, account) -> None:
    """改科目的财务元类别：带子树的科目不许改。

    性质是「这棵树是什么」的判据，子树内必须一致 —— 允许一个还有子科目的
    父节点改性质，等于让子树里混进两种性质，净资产与统计当场失去答案。
    """
    from ..domain.hierarchy import children_map

    children = children_map(repos.accounts.list())
    kids = children.get(account.id) or []
    if kids:
        raise RepositoryError(
            f"「{account.name}」下还有 {len(kids)} 个子科目，不能改它的科目性质"
            f"（同一棵树内性质必须一致；请先移走子科目）", 400
        )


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
    nature = _nature_for(repos, parent_id, payload.get("nature") or "asset")
    if parent_id is None:
        # 没有显式父科目 → 落回该性质的根科目下。**绝不让 parent_id 留空**：
        # 空父指针意味着「新建了一棵游离的新根」，它不在任何汇总之下，
        # 却照样按叶子口径参与净资产 —— 「资产根 = 各资产之和」这条恒等式
        # 因此静默失效（不报错，只是数字对不上）。
        parent_id = _ensure_parent(repos, _existing_root(repos, nature))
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
    accounts = repos.accounts.list()
    return S.account_out(account, tree=S.tree_of(accounts),
                         usage=repos.accounts.posting_counts())


# ==================================================================
# 钱包：一个真实世界账户 = 一个母账户 + 每个币种一个叶子
# ==================================================================
#: ``Account.name`` 的列宽。「母名 · 币种名」拼过头会被 PostgreSQL 拒收，
#: 而 SQLite 不校验 —— 两边行为不一致的坑一律在写入前堵掉。
WALLET_NAME_LIMIT = 64


def _currency_labels(repos: Repositories) -> dict:
    """币种代码 → 中文名（缺省退回代码）。子账户的名字由它拼出来。"""
    return {c.code: (c.name or c.code) for c in repos.currencies.list()}


def _child_name_of(wallet_name: str, code: str, labels: Mapping) -> str:
    return f"{wallet_name} · {labels.get(code, code)}"[:WALLET_NAME_LIMIT]


def _clean_codes(codes) -> list[str]:
    """去重、去空、统一大写。差别只在于写法 Bacteria 币种会多开一个子账户。"""
    out: list[str] = []
    for code in codes or []:
        value = str(code).strip().upper()
        if value and value not in out:
            out.append(value)
    return out


def _initials_of(payload: Mapping, codes: Sequence[str]) -> dict[str, Decimal]:
    """按币种的期初。**没有按币种给时退回收敛的单一期初**（挂在第一个币种上）。

    这是兼容而非妥协：单币种客户端照旧发 ``initialBalance``，多币种客户端发
    ``initialBalances``，两条路都落到同一处最小单位换算上。
    """
    raw = payload.get("initial_balances") or {}
    out: dict[str, Decimal] = {}
    for code, value in raw.items():
        out[str(code).strip().upper()] = Decimal(str(value or 0))
    if not out and payload.get("initial_balance") is not None and codes:
        out[codes[0]] = Decimal(str(payload["initial_balance"] or 0))
    return out


def _ensure_wallet_currency(repos: Repositories, code: str) -> None:
    """这个币种能不能拿来**开账户**。

    🚨 标的（股票 / 基金）和现金住在同一张 ``currencies`` 表里，区别只在
    ``kind``。拿标的代码当币种会得到一个「余额单位不明」的资金科目：它的
    「汇率」其实是行情价，估值的取价链完全不同，净资产会算错且不报错。
    """
    _ensure_currency(repos, code)
    row = repos.currencies.get(code)
    kind = (getattr(row, "kind", None) or CURRENCY_KIND)
    if kind != CURRENCY_KIND:
        raise RepositoryError(
            f"「{code}」是标的而不是币种，不能用来建立账户的子科目"
            f"（要用它记账请走买卖/持仓那条路）", 400
        )


def _wallet_nature(account_type: str) -> str:
    """钱包的财务元类别由业务子类型推导（信用卡 ⇒ 负债），判据与单账户同源。"""
    from ..modules.personal.domain.catalog import nature_for_type

    return nature_for_type(account_type)


def _add_currency_child(repos: Repositories, wallet, code: str,
                        initial: Decimal | None, labels: Mapping, sort: int):
    """给钱包加一个币种 = 加一个叶子科目，其余属性从母账户继承。

    一个账户持有两种货币，在复式记账里就是两个科目 —— 余额没法直接相加，
    中间必须过汇率。
    """
    return repos.accounts.create({
        "name": _child_name_of(wallet.name, code, labels),
        "type": wallet.type,
        # 同一棵树内性质必须一致：子科目的类别由父科目说了算
        "nature": wallet.nature,
        "currency": code,
        "group_id": wallet.group_id,
        "parent_id": wallet.id,
        "sort": int(sort),
        "meta_data": {},
        "initial_balance_minor": to_minor(initial or 0),
        "icon": wallet.icon,
        "note": "",
        "archived": bool(wallet.archived),
        "cycle_start_day": wallet.cycle_start_day,
        "cycle_end_day": wallet.cycle_end_day,
    })


def create_wallet(repos: Repositories, payload: dict) -> dict:
    """**新增一个（可能多币种的）资金账户** = 母账户 + 每个币种一个叶子。

    ``currencies`` 留空时退回「只看 ``currency``」—— 老客户端就是这么发的；
    但母账户照样建。多这一层壳的收益是：**以后给这张卡加币种不需要任何结构
    改造**（少这一层就会被下一条规则卡死）。
    「有流水的科目不能再变成父科目」这条铁律上（见 :func:`_guard_no_postings`）。
    """
    name = (payload.get("name") or "").strip()
    _require(name, "账户名不能为空")
    account_type = payload.get("type") or "debit"
    labels = _currency_labels(repos)

    codes = _clean_codes(payload.get("currencies")) or _clean_codes([payload.get("currency")])
    for code in codes:
        _ensure_wallet_currency(repos, code)
    _ensure_group(repos, payload.get("group_id"))

    nature = payload.get("nature") or _wallet_nature(account_type)
    # 钱包一律挂在它所属性质的根科目下——「挂到哪棵树」由性质决定，
    # 让用户再选一次父科目等于让他回答一个后端已经知道答案的问题。
    parent_id = _ensure_parent(repos, _existing_root(repos, nature))
    meta = dict(payload.get("meta_data") or {})
    meta[WALLET_FLAG] = True
    initials = _initials_of(payload, codes)

    wallet = repos.accounts.create({
        "name": name[:WALLET_NAME_LIMIT],
        "type": account_type,
        "nature": nature,
        "currency": codes[0],
        "group_id": payload.get("group_id"),
        # 母账户不装钱：它的余额永远是子树之和，自身期初恒为 0
        "initial_balance_minor": 0,
        "parent_id": parent_id,
        "sort": int(payload.get("sort") or 0),
        "meta_data": meta,
        "icon": payload.get("icon") or "",
        "note": payload.get("note") or "",
        "archived": bool(payload.get("archived")),
        "cycle_start_day": _clamp(payload.get("cycle_start_day"), 1, 28, 1),
        "cycle_end_day": _clamp(payload.get("cycle_end_day"), 1, 31, 31),
    })
    for index, code in enumerate(codes):
        _add_currency_child(repos, wallet, code, initials.get(code), labels, index)

    _rebuild_journal(repos)
    return wallet_out(repos, wallet)


def wallet_out(repos: Repositories, wallet) -> dict:
    """钱包读模型：母账户 + 它的币种子账户（省得前端自己把树重新拼一遍）。"""
    accounts = repos.accounts.list()
    tree = S.tree_of(accounts)
    usage = repos.accounts.posting_counts()
    kids = sorted((a for a in accounts if a.parent_id == wallet.id),
                  key=lambda a: (int(a.sort or 0), a.name))
    return {
        "wallet": S.account_out(wallet, tree=tree, usage=usage),
        "children": [
            S.account_out(k, balance=from_minor(_balance_of(repos, k.id)),
                          tree=tree, usage=usage)
            for k in kids
        ],
    }


def sync_wallet_currencies(repos: Repositories, wallet, codes,
                           initials: Mapping[str, Decimal] | None = None) -> list[str]:
    """把钱包的币种集合对齐到 ``codes``（**差量**：缺的建、多的删）。

    删一个币种就是删掉那条科目 —— 它名下的流水会一起失去归属，所以凡是有
    流水或期初的子账户一律**明确拒绝**（400），把「数据会丢」这个事实摆到用户
    面前，而不是静默替他决定。
    """
    codes = _clean_codes(codes)
    if not codes:
        raise RepositoryError("一个账户至少要保留一个币种", 400)
    for code in codes:
        _ensure_wallet_currency(repos, code)

    labels = _currency_labels(repos)
    kids = {a.currency: a for a in repos.accounts.list() if a.parent_id == wallet.id}
    usage = repos.accounts.posting_counts()

    for code, kid in kids.items():
        if code in codes:
            continue
        used = usage.get(kid.id, 0)
        why = _wallet_busy_reason(used, int(kid.initial_balance_minor or 0))
        if why:
            raise RepositoryError(
                f"「{kid.name}」{why}，不能移除 {code} 币种"
                f"（请先把流水或期初处理掉）", 400
            )
        repos.accounts.delete(kid)

    top = max([int(a.sort or 0) for a in kids.values()] or [0])
    for index, code in enumerate(codes):
        kid = kids.get(code)
        if kid is None:
            _add_currency_child(repos, wallet, code, (initials or {}).get(code),
                                labels, top + index + 1)
        elif initials and code in initials:
            repos.accounts.update(kid, {
                "initial_balance_minor": to_minor(initials[code])
            })
    return codes


def _wallet_busy_reason(used: int, initial_minor: int) -> str:
    """这个币种科目为什么还不够干净（可以用来拒绝删 / 移除）。空串 = 干净。

    「有流水」和「只有期初」是两回事，提示必须分别说清楚 —— 用户看到
    「已有 0 笔流水，不能删除」只会以为系统坏了。
    """
    if used:
        return f"已有 {used} 笔流水"
    if initial_minor:
        return f"还留着 {from_minor(initial_minor)} 的期初余额"
    return ""


def _rename_wallet_children(repos: Repositories, wallet, labels: Mapping) -> None:
    """母账户改名 = 所有币种科目改名。名字是由「母名 + 币种」拼出来的，
    只要一处拼就必须一处改，否则下拉里会出现「新行 · 人民币 / 招商银行 · 美元」
    这种半新半旧的列表。"""
    for kid in repos.accounts.list():
        if kid.parent_id != wallet.id:
            continue
        repos.accounts.update(kid, {"name": _child_name_of(wallet.name, kid.currency, labels)})


def delete_wallet(repos: Repositories, wallet) -> dict:
    """删钱包 = 母账户连同所有币种科目一起删；任一只剩加减都不许删。"""
    usage = repos.accounts.posting_counts()
    kids = [a for a in repos.accounts.list() if a.parent_id == wallet.id]
    for kid in kids:
        why = _wallet_busy_reason(usage.get(kid.id, 0), int(kid.initial_balance_minor or 0))
        if why:
            raise RepositoryError(
                f"「{wallet.name}」的 {kid.currency} 科目{why}，不能删除"
                f"（先把它挪走或改用「归档」把它移出总览）", 400
            )
    for kid in kids:
        repos.accounts.delete(kid)
    repos.accounts.delete(wallet)
    _rebuild_journal(repos)
    return {"deleted": wallet.id, "children": len(kids)}


def update_account(repos: Repositories, account_id: str, payload: dict) -> dict:
    account = repos.accounts.get_or_404(account_id, "账户")
    data = dict(payload)
    wallet = is_wallet_account(account)
    #: 钱包专属的两项先摘出来：币种集合（差量）与按币种的期初，
    #: 它们都不落在母账户自己的列上。
    codes = data.pop("currencies", None)
    initials = data.pop("initial_balances", None)
    kids = ([a for a in repos.accounts.list() if a.parent_id == account.id]
            if wallet else [])

    if wallet and "initial_balance" in data:
        # 母账户自身期初恒为 0，这里收到的期初必须落到某个币种科目上：
        # 单币种客户端照旧发 ``initialBalance``，默认给它的第一个币种。
        if initials is None and kids:
            initials = {kids[0].currency: data.pop("initial_balance")}
        else:
            data.pop("initial_balance")

    if "currency" in data:
        _ensure_currency(repos, data["currency"])
    if "group_id" in data:
        _ensure_group(repos, data["group_id"])
    if "name" in data:
        _require(data["name"], "账户名不能为空")
    if "nature" in data and data["nature"] != account.nature:
        if wallet:
            # 「储蓄卡改信用卡」对钱包而言是**整户迁徙**：母账户与它所有币种
            # 科目的性质一起变、父指针落到新树的根上。普通科目在这里会被
            # ``_guard_nature_change`` 拦住（子树换不了性质），钱包不怕 ——
            # 它的子树本来就是自己的币种，整棵一起换不存在混性质的问题。
            data["parent_id"] = _existing_root(repos, data["nature"])
        else:
            # 改性质 = 换一棵树：顺带把父指针指向新性质的根科目。
            # 少了这一步，「储蓄卡改信用卡」会停在「性质变成 liability、
            # 却仍挂在 root_asset 下」这个自相矛盾的状态上。
            _guard_nature_change(repos, account)
            data["parent_id"] = _existing_root(repos, data["nature"]) or data.get("parent_id")
    if "parent_id" in data:
        # 移动子树：环检测必须在写之前做，成环后整棵树再也走不到根，
        # 而报错会晚到「某次余额上卷死循环」时才出现。
        target = _ensure_parent(repos, data["parent_id"])
        _guard_move(repos, account, target, nature=data.get("nature"))
        data["parent_id"] = target
        data["nature"] = _nature_for(repos, target, data.get("nature") or account.nature)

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

    if wallet:
        # 母账户只是个壳：这些「整户共享」的属性必须顺着落给每个币种科目，
        # 否则会出现「在列表里归了档、下拉里还选得到」这种半生效状态。
        shared = {k: v for k, v in data.items()
                  if k in ("group_id", "icon", "archived", "nature",
                           "cycle_start_day", "cycle_end_day")}
        if shared:
            for kid in kids:
                repos.accounts.update(kid, shared)
        if "name" in data:
            _rename_wallet_children(repos, account, _currency_labels(repos))
        if codes is not None:
            sync_wallet_currencies(repos, account, codes, initials)
        _rebuild_journal(repos)
        return wallet_out(repos, account)

    _rebuild_journal(repos)
    accounts = repos.accounts.list()
    return S.account_out(account, balance=_balance_of(repos, account.id),
                         tree=S.tree_of(accounts), usage=repos.accounts.posting_counts())


def delete_account(repos: Repositories, account_id: str) -> dict:
    account = repos.accounts.get_or_404(account_id, "账户")
    # 标的持仓科目由「标的 + 买卖流水」派生，删了它流水就会指向一个不存在的科目：
    # 买入的数量腿凭空消失、卖出变成无源之水，而余额只是安静地少一块。
    # 正确的清仓方式永远是删掉那几笔买卖流水（删完科目自然归零）。
    if is_holding_account(account):
        raise RepositoryError(
            f"「{account.name}」是系统按标的自动维护的持仓科目，不能删除；"
            f"如要清仓，请删除对应的买入 / 卖出流水", 400
        )
    # 钱包是「一个账户」在界面上的那一层壳，删它 = 删掉整户（母 + 所有币种科目），
    # 而不是把一堆币种科目散落成孤儿 — 后者会让净资产凭空少一块。
    if is_wallet_account(account):
        return delete_wallet(repos, account)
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
    if is_wallet_account(account):
        # 归档要整户生效：只改母账户的话，账户页按母出卡会把它藏起来，
        # 可那些币种科目仍在下拉里选得到 —— 「看不见的账户还在记流水」。
        for kid in repos.accounts.list():
            if kid.parent_id == account.id:
                kid.archived = account.archived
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
def _assert_known_kind(repos: Repositories, kind: str) -> str:
    """标的类型必须是「现金」或 ``instrument_kinds`` 目录里的一个代码。

    取代了契约层写死的 ``Literal["currency","stock","future","fund","wealth"]``：
    类型现在可以在设置页增删改，写死的枚举会让「用户新建的类型」一选就 422，
    而那种报错看起来像前端传错了参数，很难联想到是枚举该松绑了。
    """
    code = (kind or "").strip()
    if code in _security_kinds(repos) or code == CURRENCY_KIND:
        return code
    raise RepositoryError(f"未知的标的类型：{kind}（可在设置 · 币种与汇率里新增）", 400)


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
        "kind": _assert_known_kind(repos, payload.get("kind") or CURRENCY_KIND),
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
    if "kind" in data:
        # 改类型会让这只标的「是不是证券」翻转：从现金改成股票 ⇒ 余额开始按
        # 数量 × 单价估；反向改则持仓科目会被退回账户页并停止估值。
        # 两种都会改变净资产，但都是用户显式要求的，因此放行 —— 只挡住未知类型。
        data["kind"] = _assert_known_kind(repos, data["kind"])
    row = repos.currencies.update(row, data)
    # 标的改名要**立刻**推给持仓科目：凭证摘要把名称嵌进了字符串
    # （`entry_summary` → 「买入 1000 股 贵州茅台」），科目名也读它。
    # 只靠 `_resolve_instrument_account` 的「交易时顺手对齐」不够 ——
    # 改完名不再交易的话，历史凭证会一直挂着旧名。
    if "name" in data:
        _sync_holding_name(repos, row.code, row.name)
    _rebuild_journal(repos)
    return S.currency_out(row)


def delete_currency(repos: Repositories, code: str) -> dict:
    code = code.upper()
    row = repos.currencies.get_or_404(code, "币种")
    settings = repos.settings.get_singleton()
    if code == settings.base_currency:
        raise RepositoryError("不能删除基准币种")
    # 先兜一次孤儿回收：改了流水的标的代码之后，旧标的按代码自动建的那条持仓科目
    # 会变成空壳，而它没有机会被下一次写操作回收（用户此刻只有「删除」这一个动作）。
    retire_orphan_holdings(repos)
    if code in repos.currencies.codes_in_use():
        raise RepositoryError("仍有账户或流水使用该币种，无法删除")
    repos.currencies.delete(row)
    return {"code": code, "deleted": True}


# ==================================================================
# 标的类型（可自定义目录）
# ==================================================================
def create_instrument_kind(repos: Repositories, payload: dict) -> dict:
    code = (payload.get("code") or "").strip().lower()
    _require(code, "类型代码不能为空")
    if code == CURRENCY_KIND:
        raise RepositoryError(f"「{CURRENCY_KIND}」是保留类型（现金），不能新增")
    if repos.instrument_kinds.exists(code):
        raise RepositoryError(f"类型 {code} 已存在")
    row = repos.instrument_kinds.create({
        "code": code,
        "name": (payload.get("name") or code).strip(),
        "unit": (payload.get("unit") or "").strip(),
        "sort": int(payload.get("sort") or 0),
    })
    return S.instrument_kind_out(row)


def update_instrument_kind(repos: Repositories, code: str, payload: dict) -> dict:
    """改类型（**只允许改名称、单位与排序**）。

    ``code`` 不在可改字段里：它已经落到 ``currencies.kind`` 与 ``transactions.kind``
    上，改掉会让引用它的标的瞬间失去类型（``security_kinds`` 里查不到 ⇒ 静默退化成
    现金口径）。要换代码就删掉重建、再逐只标的改类型 —— 那是一个显式动作。

    ``unit``（数量单位）是唯一一个会被**写进凭证摘要**的字段
    （「买入 1000 **股** 贵州茅台」），所以它变了必须重建分录，
    否则已落库的 ``journal_entries.description`` 会停在旧单位上。
    ``name`` / ``sort`` 只影响展示与下拉，不重建。
    """
    row = repos.instrument_kinds.get_or_404(code.strip().lower(), "标的类型")
    data = {k: v for k, v in payload.items() if k in {"name", "unit", "sort"}}
    if not data:
        return S.instrument_kind_out(row)
    if "name" in data:
        data["name"] = (data["name"] or "").strip() or row.name
    if "unit" in data:
        data["unit"] = (data["unit"] or "").strip()
    if "sort" in data:
        data["sort"] = int(data["sort"] or 0)
    unit_changed = "unit" in data and data["unit"] != (row.unit or "")
    row = repos.instrument_kinds.update(row, data)
    if unit_changed:
        # 摘要里带着单位，必须重算已落库的那一份（与改成本结转方法同一理由）
        _rebuild_journal(repos)
    return S.instrument_kind_out(row)


def delete_instrument_kind(repos: Repositories, code: str) -> dict:
    code = code.strip().lower()
    row = repos.instrument_kinds.get_or_404(code, "标的类型")
    used = repos.instrument_kinds.usage_counts().get(code, 0)
    if used:
        raise RepositoryError(f"仍有 {used} 只标的属于该类型，请先在设置里改掉它们的类型")
    repos.instrument_kinds.delete(row)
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
    # 买卖在库里是「资金腿 ↔ 持仓科目」两条腿，而 ``_prepare_transaction`` 只认
    # **资金账户**。卖出那笔的 ``account_id`` 存的是持仓科目，直接回传会被
    # 「请选择资金账户」挡下来 —— 所以这里先把资金腿还原出来再交出去。
    is_trade = tx.type in {"buy", "sell"}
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

    wanted = "income" if tx_type == "income" else "expense"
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
    if tx_type not in {"income", "expense"}:
        return category or default_category(repos, tx_type)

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


def _security_kinds(repos: Repositories) -> frozenset[str]:
    """可交易标的的类型代码集合（``instrument_kinds`` 表的全部内容）。

    ``services.balances.security_kinds`` 是唯一判定出口；本函数只是延迟导入的
    转发（``balances`` 与本模块存在相互引用，延迟导入最省心）。
    """
    from .balances import security_kinds

    return security_kinds(repos)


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


def _sync_holding_name(repos: Repositories, code: str, name: str) -> None:
    """把标的改名推给它的持仓科目（由 `update_currency` 在改名后调用）。

    与 `_resolve_instrument_account` 的「名称跟随标的」是同一件事的两个触发点：
    那个在**发生交易时**顺手对齐，这个在**改名时**主动对齐。少了这个触发点，
    改名后不在这只标的上再交易的话，历史凭证的摘要与科目名会一直显示旧名。
    只动展现属性，金额一条都没变，调用方随后统一重建一次。
    """
    dirty = False
    for acc in repos.accounts.list():
        if acc.is_system or acc.currency != code or not is_holding_account(acc):
            continue
        if acc.name != name:
            acc.name = name
            dirty = True
    if dirty:
        repos.session.flush()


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
    if tx_type not in {"expense", "income", "transfer", "exchange", "buy", "sell"}:
        raise RepositoryError(f"未知交易类型：{tx_type}")
    is_trade = tx_type in {"buy", "sell"}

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
    if tx_type in {"transfer", "exchange"}:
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
    if tx_type != "transfer":
        transfer_type = "internal"
    # 往来类型的转账必须有交易对象：后续的往来模块靠「对象 + 类型 + 账户」
    # 归集应收 / 应付，没有对象的「借款」进去就是一笔无处安放的负债。
    if tx_type == "transfer" and transfer_type != "internal" and not party_id:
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
        if tx_type == "buy":
            # 买入：转出（src）= 资金账户，转入（dst）= 持仓科目
            account, to_account = fund_account, holding
        else:
            # 卖出：转出（src）= 持仓科目，转入（dst）= 资金账户
            account, to_account = holding, fund_account
        account_id, to_account_id = account.id, to_account.id
        if tx_type == "sell":
            _assert_position_enough(repos, holding, qty_minor, exclude_tx_id)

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

    if data.get("investment_group_ids") is not None:
        # 逐个校验分组确实存在。**不校验的后果不是报错，而是静默变窄**：
        # 设置里留下一条指向已删分组的 id，投资页只是「少了几只票」，
        # 用户既看不出原因，页面上也没有任何提示。
        # （``None`` 不校验：它表示「未配置」，是合法值。）
        known = {g.id for g in repos.groups.list()}
        unknown = [gid for gid in data["investment_group_ids"] if gid not in known]
        if unknown:
            raise RepositoryError(f"这些账户分组不存在：{'、'.join(unknown)}", 400)
        # 去重保序：前端多勾一次不该让库里留下两条重复 id
        seen: set[str] = set()
        data["investment_group_ids"] = [
            gid for gid in data["investment_group_ids"]
            if not (gid in seen or seen.add(gid))
        ]

    if data.get("nav_order") is not None:
        # 左侧菜单顺序：**只去重 + 夹取，不校验视图 id 是否合法**。
        # 视图是前端的概念（`frontend/js/core/catalog.js` 的 `VIEWS`），后端跟着校验
        # 就得在前端每加一个视图时同步改一次；而渲染时本来就要归一
        # （未知项丢弃、缺失项补末尾），非法 id 最坏只是被丢掉，不会画坏界面。
        seen_nav: set[str] = set()
        cleaned: list[str] = []
        for vid in data["nav_order"]:
            vid = str(vid or "").strip()[:24]
            if vid and vid not in seen_nav:
                seen_nav.add(vid)
                cleaned.append(vid)
        data["nav_order"] = cleaned[:32]

    if data.get("nav_hidden") is not None:
        # 左侧菜单隐藏项：同 nav_order，只去重 + 夹取，不校验视图 id 合法性。
        seen_hidden: set[str] = set()
        cleaned_hidden: list[str] = []
        for vid in data["nav_hidden"]:
            vid = str(vid or "").strip()[:24]
            if vid and vid not in seen_hidden:
                seen_hidden.add(vid)
                cleaned_hidden.append(vid)
        data["nav_hidden"] = cleaned_hidden[:32]

    # 分析报表的 LLM 凭据：**空串归一成 None**，并顺手夹取长度。
    # 空串在这里确实有语义 —— 它表示「按环境变量来」。归一成 NULL 而不是存一个空串，
    # 是为了让「没配过」在库里只有一个表示法（NULL），设置页回填 / 回落环境变量
    # 两条路径都只看这一个值；存空串的话，以后想改内置默认模型时，
    # 那些「被清空过」的老记录会跟「从没配过」的走不同分支，多一处会漂的判据。
    # 长度再夹一次（Pydantic 已限过一次）：这是兜住绕过 API 直接调本函数的调用方，
    # SQLite 不强制 VARCHAR 长度，PostgreSQL 会 —— 属于「上线才炸」的那类。
    _llm_credits = {
        "ai_panel_openai_api_key": 200, "ai_panel_openai_model": 64,
        "ai_panel_openai_base_url": 200, "ai_panel_local_api_key": 200,
        "ai_panel_local_model": 64, "ai_panel_local_base_url": 200,
    }
    for _field, _limit in _llm_credits.items():
        if _field in data:
            data[_field] = str(data[_field] or "").strip()[:_limit] or None

    # Bark 推送配置：空串同样归一成 None（「清空 = 用默认 / 不推送」只有一个表示法）。
    # server 是例外 —— 它的 NULL 语义是「用官方地址」，由序列化层兜底成
    # ``DEFAULT_BARK_SERVER``，所以这里照样归一成 None。
    # ⚠️ ``notify_bark_key`` **不在这一组**：它是多设备字段，要按行拆开去重，
    #    见下面单独处理。
    _bark_fields = {
        "notify_bark_server": 200, "notify_bark_icon": 200,
        "notify_bark_group": 64, "notify_bark_sound": 64,
    }
    for _field, _limit in _bark_fields.items():
        if _field in data:
            data[_field] = str(data[_field] or "").strip()[:_limit] or None

    from . import bark as bark_service

    # 设备 Key：**多设备** —— 归一成「一行一个、去重保序」再落库。
    # 为什么要归一而不是原样存：界面用多行文本框编辑，用户会换着用逗号 / 空格 /
    # 换行分隔。原样存下去，同一份配置每次回填 / 再保存都会长得不一样，
    # 而且重复的 Key 会让同一条提醒在**同一台手机**上弹两次。
    if "notify_bark_key" in data:
        data["notify_bark_key"] = "\n".join(bark_service.parse_keys(data["notify_bark_key"])) or None

    # 级别 / 算法 / 模式：契约层已用 ``Literal`` 把非法取值挡在门外（→422），
# 这里再归一一次，兜的是**绕过 API 直接调服务层**的调用方 —— 与上面 LLM 凭据
# 再夹一次长度的理由完全相同（SQLite 不校验、PostgreSQL 会）。
# 这条路径上真正会变的是**空串**：界面用空串表示「用默认」，落库统一成 None，
# 好让「没配过」在库里只有一个表示法（与 server / group / sound 同一口径）。
    for _field, _norm in (
        ("notify_bark_level", bark_service.normalize_level),
        ("notify_bark_crypto_algo", bark_service.normalize_algo),
        ("notify_bark_crypto_mode", bark_service.normalize_mode),
    ):
        if _field in data:
            data[_field] = _norm(data[_field])
    if "notify_bark_crypto" in data:
        data["notify_bark_crypto"] = bool(data["notify_bark_crypto"])
    if "notify_bark_crypto_key" in data:
        data["notify_bark_crypto_key"] = str(data["notify_bark_crypto_key"] or "").strip()[:64] or None

    # 🚨 加密密钥长度必须与**生效后**的算法一致，否则手机上只会显示
    # ``Decryption Failed`` —— Bark 不会告诉你哪里不对，事后极难定位。
    # 所以在这里当场 400，把错误拦在保存那一刻。
    # 「生效后」= 本次补丁里的值优先，没传才看库里已有的那一行（用户可能只改算法、
    # 只改密钥，两种都要能对上）。密钥为空时不算错 —— 那只是「还没配完」。
    _eff_algo = data.get("notify_bark_crypto_algo", getattr(row, "notify_bark_crypto_algo", None))
    _eff_key = data.get("notify_bark_crypto_key", getattr(row, "notify_bark_crypto_key", None))
    if _eff_key:
        _want = bark_service.key_length(_eff_algo)
        if _want and len(_eff_key) != _want:
            raise RepositoryError(
                f"加密密钥长度不对：{bark_service.algo_label(_eff_algo)} 需要 {_want} 个字符，"
                f"当前 {len(_eff_key)} 个。密钥必须与 Bark App 里填的那一份完全一致。",
                400,
            )

    row = repos.settings.update(row, data)
    _rebuild_journal(repos)
    return S.settings_out(row)


# ==================================================================
# 状态级操作
# ==================================================================
def reset_to_demo(repos: Repositories) -> dict:
    """清空账本并恢复示例数据（保留设置）。"""
    from ..modules.personal.services.seed import (
        seed_demo_ledger,
        seed_personal_reference_data,
    )

    setting = repos.settings.get_singleton()
    preserved = {
        "base_currency": setting.base_currency,
        "theme": setting.theme,
        "accent": setting.accent,
        "wallpaper_id": setting.wallpaper_id,
        "wallpaper_custom": setting.wallpaper_custom,
        "wallpaper_opacity": setting.wallpaper_opacity,
        "wallpaper_blur": setting.wallpaper_blur,
        # 两套颜色方案都是**纯外观偏好**，跟着账本数据一起被重置没有任何理由：
        # 用户点了「重置为示例数据」，发现自己的红收绿支 / 红涨绿跌悄悄变回默认，
        # 只会以为是设置没保存上。`gain_color` 此前一直漏在这里（同批修掉）。
        "gain_color": setting.gain_color,
        "income_expense_color": setting.income_expense_color,
        "sidebar_collapsed": setting.sidebar_collapsed,
    }
    _wipe_ledger(repos)
    repos.settings.update(repos.settings.get_singleton(), preserved)
    seed_reference_data(repos)
    seed_personal_reference_data(repos)
    seed_demo_ledger(repos)
    # 与启动序列同口径：demo 播完还要走一遍「账户 → 币种」升层，
    # 否则重置出来的账本比首次启动的那份少一整层母账户（界面上就直接多了 N 张卡）。
    upgrade_accounts_to_wallets(repos)
    repos.session.flush()
    _rebuild_journal(repos)
    return {"reset": True}


def clear_all(repos: Repositories) -> dict:
    """清空全部业务数据，仅保留币种表、分组与标的类型目录（与原前端一致）。

    「清空」清的是**用户数据**（账户 / 流水 / 分期 / 对账 / 标签 / 对象）；
    五个根科目与收支分类树是**骨架**，清完当场重建 —— 它们不属于「可清」的范畴，
    少重建一步，运行中的应用下一次「新增账户」就会撞上「父科目不存在」。
    """
    # ⚠️ `kind` 必须一起带上。漏了它，清空之后每一只股票 / 基金 / 期货都会
    # 悄悄变回「现金」：持仓科目不再按「数量 × 单价」估值、买卖校验与持仓读模型
    # 一起失效 —— 不报错，净资产凭空换了个算法。目录（`instrument_kinds`）也是
    # 同一类参考数据，一起留着，否则用户自定义的类型会被降级回 4 个预设。
    kept_currencies = [(c.code, c.name, c.symbol, c.rate_micro,
                        c.kind or CURRENCY_KIND) for c in repos.currencies.list()]
    kept_groups = [(g.id, g.name, g.color, g.sort) for g in repos.groups.list()]

    _wipe_ledger(repos, keep_reference=True)
    repos.session.flush()

    # 恢复分组（账户已清空，重建同名分组）
    for code, name, symbol, rate_micro, kind in kept_currencies:
        if not repos.currencies.exists(code):
            repos.currencies.create({"code": code, "name": name, "symbol": symbol,
                                     "rate_micro": rate_micro, "kind": kind})
    for group_id, name, color, sort in kept_groups:
        if not repos.groups.exists(group_id):
            repos.groups.create({"id": group_id, "name": name, "color": color, "sort": sort})

    # 补齐默认标签（由个人模块负责）
    from ..modules.personal.services.seed import (
        seed_personal_category_tree,
        seed_personal_defaults,
    )
    seed_personal_defaults(repos)

    # 🚨 清空连**科目树骨架**（五个根科目 + 收支分类树）一起清掉，所以必须**当场**
    # 重建，不能等下次启动：清完之后应用还在跑，用户随手点「新增账户」，父指针落回
    # `root_id_for(nature)` 那一步就会 400 ——「父科目不存在：root_asset」。
    # 这与 purge 是同一口径（那边注释写的「清完立刻重建基础目录」就是这个意思）。
    seed_reference_data(repos)          # 标的类型 / 系统科目 / 五个根科目
    seed_personal_category_tree(repos)  # 23 个收支分类预设（挂在那两棵树上）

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

    seed_reference_data(repos)          # 核心基础目录（系统科目/根科目/标的类型）
    # 补齐个人模块默认目录（币种/分组/标签/分类树）
    from ..modules.personal.services.seed import seed_personal_reference_data
    seed_personal_reference_data(repos)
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
    """清空账本表。``keep_reference`` 为真时保留币种、分组与标的类型目录。

    已结账期间必须一并清掉：流水没了，期间记录却留着的话，
    用户会莫名其妙地被「该期间已结账」挡住 —— 而那些月份可能已经没有任何数据。

    🚨 **已知缺口（2026-10-05 记录，未修，别单独修一半）**：下面清的是
    「账本」口径的表，**后加的 5 张 per-user 表没有跟上** ——
    `recurring_plans` / `todos` / `todo_rules` / `notifications` / `attachments`。
    后果：`clear_all`（清空全部数据）/ `reset_to_demo`（重置为示例）/
    `purge_ledger`（清除账本数据）/ 两条 `import_*` 之后，**这 5 张表的数据仍在**
    —— 与它们各自「清空 / 回到出厂状态」的承诺矛盾。

    ⚠️ **为什么不能只在这里补 `repos.todos.clear()` 就完事**：`import_state()` 与
    `backup.import_state_zip()` 都调本函数，而**备份载荷里根本不含这 5 张表**
    （见 `backup.py::export_state_zip`）。先清后无 —— 导入会**把用户的待办 /
    定期计划永久删掉且无法恢复**。比「残留旧数据」严重得多。
    正确的修复顺序是**两件事一起做**：① 备份纳入（至少 `todos` / `todo_rules` /
    `recurring_plans` / `notifications`，并为老包保留向后兼容）；
    ② 再在这里补清。只做 ② 会丢数据。
    """
    repos.closings.clear()
    repos.journal.clear_lines()
    repos.reconciliations.clear()
    # 🚨 回收站必须**先显式清掉**。`transactions.clear()` 走的是 `scope()`，而
    # ``TransactionRepository.scope()`` 会追加 `deleted_at IS NULL` ⇒ 光靠它
    # **一条回收站里的行也删不掉**。实测：软删一笔再调 `/api/state/clear`，
    # 回收站 `total` 仍是 1（`probe-trash` 还在），而 `/api/state/clear` 的语义是
    # 「清空全部业务数据」——「清空之后回收站里还挂着旧流水」是自相矛盾的。
    # 与 `/api/db/purge`（清库）保持同口径：那里的 `removed.transactions` 明确是
    # 「在用 + 回收站」，即回收站**算账本的一部分**。`purge_trash()` 自带用户作用域。
    repos.transactions.purge_trash()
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
        # 标的类型目录属于**参考数据**：整库覆盖（purge / import）时要一起清掉，
        # 否则上一份账本里用户自定义的类型会残留下来，与刚导进来的币种对不上
        # —— `currencies.kind` 指向一个本不该存在的类型代码。清完由
        # `seed_instrument_kinds`（purge）或导入载荷（import）重建。
        repos.instrument_kinds.clear()
    else:
        repos.parties.clear()
        repos.tags.clear()
    repos.session.flush()


def export_state(repos: Repositories) -> dict:
    """导出整份账本（与旧版 JSON 备份结构兼容）。"""
    from .state import build_state

    state = build_state(repos)
    # 备份文件会离开本机（发给人 / 传网盘 / 进 git），**LLM 凭据不跟着走**：
    # `settings` 段里那 6 个键一律剔掉。导入侧本来也只读 baseCurrency / theme /
    # accent / navOrder / wallpaper（见 import_state），剔掉不影响导出→导入往返。
    # ⚠️ 别改成「导出时打码」：带 `sk-***` 的备份导回来会把真 key 覆盖成掩码，
    # 而掩码是没法再变回 key 的 —— 那是不可逆的静默破坏，比不导出更糟。
    for _k in ("aiPanelOpenaiApiKey", "aiPanelOpenaiModel", "aiPanelOpenaiBaseUrl",
               "aiPanelLocalApiKey", "aiPanelLocalModel", "aiPanelLocalBaseUrl"):
        (state.get("settings") or {}).pop(_k, None)
    state["exportedAt"] = dt.datetime.now().isoformat(timespec="seconds")
    state["format"] = "ledger-json"
    return state


def import_state(repos: Repositories, payload: dict) -> dict:
    """导入旧版/新版 JSON 备份，整体覆盖当前账本。"""
    accounts = payload.get("accounts") or []
    if not isinstance(accounts, list):
        raise RepositoryError("导入失败：accounts 字段格式不正确")

    _wipe_ledger(repos)

    # ---- 标的类型（**必须先于币种**：币种的 kind 要能在目录里查到）----
    # 备份里带着的类型原样还原（含用户自定义的）；再补一份默认项兜底老备份
    # （老备份没有 instrumentKinds 这一段）。不补默认项的话，老备份里的
    # 「股票 / 基金」会因为目录里没有对应记录而**静默**退化成现金口径。
    for item in payload.get("instrumentKinds") or []:
        code = str(item.get("code") or "").strip().lower()
        if not code or code == CURRENCY_KIND or repos.instrument_kinds.exists(code):
            continue
        repos.instrument_kinds.create({
            "code": code,
            "name": item.get("name") or code,
            "sort": int(item.get("sort") or 0),
        })
    seed_instrument_kinds(repos)

    # ---- 币种 ----
    for cur in payload.get("currencies") or []:
        code = str(cur.get("code") or "").strip().upper()
        if not code:
            continue
        repos.currencies.create({
            "code": code,
            "name": cur.get("name") or code,
            "symbol": cur.get("symbol") or code,
            "rate_micro": to_micro(cur.get("rate") or 1),
            # kind 必须一起还原：丢了它，备份里的股票 / 基金 / 期货会全部退化成
            # 「货币」，于是持仓科目标记、买卖校验、持仓读模型一起失效 —— 静默的。
            "kind": cur.get("kind") or CURRENCY_KIND,
        })

    # ---- 分组 / 标签 / 对象 ----
    for group in payload.get("groups") or []:
        gid = group.get("id")
        if not gid or repos.groups.exists(gid):
            continue
        repos.groups.create({
            "id": gid, "name": group.get("name") or gid,
            "color": group.get("color") or "#4f6ef7",
            "sort": int(group.get("sort") or 1),
        })

    valid_tag_ids = set()
    for tag in payload.get("tags") or []:
        tid = tag.get("id")
        if not tid or repos.tags.exists(tid):
            continue
        repos.tags.create({
            "id": tid, "name": tag.get("name") or tid,
            "color": tag.get("color") or "#737b95",
        })
        valid_tag_ids.add(tid)

    # 补齐默认目录数据（币种/分组/标签），由个人模块负责
    from ..modules.personal.services.seed import seed_personal_defaults
    seed_personal_defaults(repos)
    # 所有库中存在的标签都是有效的（payload 带来的 + 默认补齐的）
    for tag in repos.tags.list():
        valid_tag_ids.add(tag.id)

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
            "nature": acc.get("nature") or "asset",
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
            "category": inst.get("category") or default_category(repos, "expense"),
            "tag_ids": [t for t in (inst.get("tagIds") or []) if t in valid_tag_ids],
            "note": inst.get("note") or "",
            "status": inst.get("status") or "active",
            "kind": inst.get("kind") or "payment",
            "contra_account_id": inst.get("contraAccountId"),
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

        # 买卖：标的与它的持仓科目都是**派生物**，按 instrument 重新解析一遍，
        # 不信备份里那两条腿的 id。理由是备份可能来自「手工改过的 JSON」或旧版本，
        # 一旦 accountId / toAccountId 指不到真实科目，就会被上面静默置 None ——
        # 买入会悄无声息地丢掉数量腿，余额与持仓一起错。
        tx_type = tx.get("type") or "expense"
        instrument = (tx.get("instrument") or "").strip().upper()
        if tx_type in {"buy", "sell"}:
            fund_id = account_id if tx_type == "buy" else to_account_id
            fund_acc = repos.accounts.get(fund_id) if fund_id else None
            if fund_acc is None:
                # 资金腿都找不到了，这笔买卖留着只会污染余额，直接跳过更安全
                continue
            if not instrument:
                # 老备份没有 instrument：从证券腿账户的币种反推（旧模型下它存的就是标的）
                sec_id = to_account_id if tx_type == "buy" else account_id
                sec_acc = repos.accounts.get(sec_id) if sec_id else None
                instrument = (sec_acc.currency if sec_acc else "") or ""
            if not instrument:
                continue
            holding = _resolve_instrument_account(repos, instrument)
            account_id = fund_acc.id if tx_type == "buy" else holding.id
            to_account_id = holding.id if tx_type == "buy" else fund_acc.id

        # 标的类型：备份里带着就原样还原（它是**当时那一笔**的快照，比现查标的表更准）；
        # 老备份没这个字段，买卖从标的表反推、其余按现金。
        row_kind = (tx.get("kind") or "").strip()
        if not row_kind:
            instrument_row = repos.currencies.get(instrument) if instrument else None
            row_kind = (instrument_row.kind if instrument_row else "") or CURRENCY_KIND

        tx_rows.append({
            "id": tx.get("id") or new_id("t_"),
            "date": _to_date(tx.get("date"), strict=False) or dt.date.today(),
            "type": tx_type,
            "account_id": account_id,
            "to_account_id": to_account_id,
            "amount_minor": amount_minor,
            "to_amount_minor": 0,
            "currency": currency,
            "rate_micro": rate_micro,
            "base_amount_minor": base_amount_minor,
            "qty_minor": to_qty_minor(tx.get("qty") or 0),
            "price_micro": to_micro(tx.get("price") or 0),
            "instrument": instrument,
            "kind": row_kind,
            "category": tx.get("category") or default_category(repos, tx_type),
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
        # 菜单顺序是「用户偏好」那一类，跟着主题 / 壁纸一起回灌 ——
        # 导出的 JSON 里本来就有它（`settings_out` 会下发），不读回来就是**静默丢弃**
        # 一项用户在导出前刚拖过的设置。
        if isinstance(raw_settings.get("navOrder"), list):
            patch["nav_order"] = raw_settings["navOrder"]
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
