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
from . import module_settings
from . import recompute as recompute_service
from .seed import (
    _ensure_system_accounts,
    retire_orphan_holdings,
    seed_instrument_kinds,
    seed_reference_data,
    upgrade_accounts_to_wallets,
)
from ..domain.tx_types import BUY, EXCHANGE, EXPENSE, INCOME, SELL, TRANSFER, USER_TX_TYPES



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


def _guard_code_unique(repos: Repositories, code: str, *, exclude_id: str | None = None) -> None:
    """同一账本内，科目编码不能重复（空串豁免）。

    企业账本里编码是凭证录入的检索键，重复了会让用户分不清选的是哪条科目。
    个人账本的 code 全是空串，自然全部豁免。根科目与系统科目在播种时各持唯一
    编码，用户新建科目若填了已有编码会被这里拦住。
    """
    code = (code or "").strip()
    if not code:
        return
    for acc in repos.accounts.list():
        if exclude_id and acc.id == exclude_id:
            continue
        if (acc.code or "") == code:
            raise RepositoryError(
                f"科目编码「{code}」已被「{acc.name}」占用", 400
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
    _guard_code_unique(repos, payload.get("code") or "")
    account = repos.accounts.create({
        "name": payload["name"],
        "code": payload.get("code") or "",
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
    scope = _accounts_scope(
        repos, trigger="account.create",
        opening=int(account.initial_balance_minor or 0) != 0,
    )
    report = _rebuild_journal(repos, scope)
    accounts = repos.accounts.list()
    return {
        **S.account_out(account, tree=S.tree_of(accounts),
                        usage=repos.accounts.posting_counts()),
        **recompute_service.envelope(report),
    }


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
    account_code = (payload.get("code") or "").strip()
    _guard_code_unique(repos, account_code)
    meta = dict(payload.get("meta_data") or {})
    meta[WALLET_FLAG] = True
    initials = _initials_of(payload, codes)

    wallet = repos.accounts.create({
        "name": name[:WALLET_NAME_LIMIT],
        "code": account_code,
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

    scope = _accounts_scope(
        repos, trigger="wallet.create",
        opening=any(int(v or 0) != 0 for v in initials.values()),
    )
    report = _rebuild_journal(repos, scope)
    return {**wallet_out(repos, wallet), **recompute_service.envelope(report)}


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
    report = _rebuild_journal(
        repos, _accounts_scope(repos, trigger="wallet.delete", opening=False))
    return {
        "deleted": wallet.id,
        "children": len(kids),
        **recompute_service.envelope(report),
    }


def update_account(repos: Repositories, account_id: str, payload: dict) -> dict:
    account = repos.accounts.get_or_404(account_id, "账户")
    data = dict(payload)
    wallet = is_wallet_account(account)
    #: 本次是否动了期初余额 —— 决定全量的原因码（期初 vs 科目结构）。
    opening = "initial_balance" in data or "initial_balances" in data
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
    if "code" in data:
        _guard_code_unique(repos, data["code"] or "", exclude_id=account.id)

    account = repos.accounts.update(account, data)

    if wallet:
        # 母账户只是个壳：这些「整户共享」的属性必须顺着落给每个币种科目，
        # 否则会出现「在列表里归了档、下拉里还选得到」这种半生效状态。
        shared = {k: v for k, v in data.items()
                  if k in ("group_id", "icon", "archived", "nature", "code",
                           "cycle_start_day", "cycle_end_day")}
        if shared:
            for kid in kids:
                repos.accounts.update(kid, shared)
        if "name" in data:
            _rename_wallet_children(repos, account, _currency_labels(repos))
        if codes is not None:
            sync_wallet_currencies(repos, account, codes, initials)
        report = _rebuild_journal(
            repos, _accounts_scope(repos, trigger="wallet.update", opening=opening))
        return {**wallet_out(repos, account), **recompute_service.envelope(report)}

    report = _rebuild_journal(
        repos, _accounts_scope(repos, trigger="account.update", opening=opening))
    accounts = repos.accounts.list()
    return {
        **S.account_out(account, balance=_balance_of(repos, account.id),
                        tree=S.tree_of(accounts), usage=repos.accounts.posting_counts()),
        **recompute_service.envelope(report),
    }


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
    report = _rebuild_journal(
        repos, _accounts_scope(repos, trigger="account.delete", opening=False))
    return {
        "id": account_id,
        "deleted": True,
        **recompute_service.envelope(report),
    }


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

# 设置
# ==================================================================
#: AI 设置里**长度上限**的表（不在表里的走 _AI_DEFAULT_LIMIT）。
#: 键名一律用原列名；新增键只有在**上限不等于默认 256** 时才需要在这里写一行。
#: （ai_acp_url / ai_acp_token 的上限恰好就是默认 256，故**不**列在这里；
#:  它们照旧走下面的默认夹取，与 SettingsPatch 的 max_length 天然一致。）
_AI_LIMITS: dict[str, int] = {
    "ai_framework": 32, "ai_provider": 32, "ai_model": 64,
    "ai_base_url": 256, "ai_api_key": 256, "ai_acp_cwd": 512,
    "ai_acp_approval": 16, "ai_acp_provider": 32, "ai_acp_model": 64,
    "ai_system_prompt": 4000,
}
#: 不在上表里的 AI 字符串键的默认长度（端点 / token / 模型名这类够用）
_AI_DEFAULT_LIMIT = 256
#: AI 设置里**不是普通字符串**的键（各自有下面的专门归一）
_AI_NON_STRING: frozenset[str] = frozenset({
    "ai_temperature", "ai_acp_timeout", "ai_conversations",
    # 会话超时自动新开：bool 开关 + int 分钟阈值，不是字符串。
    "ai_auto_new_session", "ai_auto_new_session_mins",
})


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

    if data.get("nav_groups") is not None:
        # 左侧菜单分组：结构夹取 + 去重，不校验视图 id 合法性（同 nav_order）。
        # 期望元素形如 {"id": str, "name": str, "items": [str,...], "collapsed": bool}。
        # 一个视图 id 最多出现在一个分组里 —— 出现多次时只保留第一次所属的分组。
        cleaned_groups: list[dict] = []
        claimed: set[str] = set()
        for grp in data["nav_groups"]:
            if not isinstance(grp, dict):
                continue
            gid = str(grp.get("id") or "").strip()[:24]
            if not gid:
                continue
            gname = str(grp.get("name") or "").strip()[:32]
            raw_items = grp.get("items")
            items: list[str] = []
            if isinstance(raw_items, list):
                for vid in raw_items:
                    vid = str(vid or "").strip()[:24]
                    if vid and vid not in claimed and vid not in items:
                        claimed.add(vid)
                        items.append(vid)
            cleaned_groups.append({
                "id": gid,
                "name": gname,
                "items": items[:32],
                "collapsed": bool(grp.get("collapsed")),
            })
        data["nav_groups"] = cleaned_groups[:16]

    # （历史注：AI 时代的 LLM 凭据归一 / 长度夹取（ai_panel_openai_* 等 6 个字段）
    #  已随 2026-10-20「报表中心」化改造删除 —— 那几列不再存在。）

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
    # 「生效后」= 本次补丁里的值优先，没传才看**本账**已有的那一份
    # （用户可能只改算法、只改密钥，两种都要能对上）。密钥为空时不算错 ——
    # 那只是「还没配完」。
    # 🚨 2026-10-21：这两个字段已搬到**账本级** ``ledger_settings.module_settings``，
    #    不能再 `getattr(row, ...)` —— 那是用户级设置行，读出来的会是**别的账本**
    #    （或搬迁前遗留的）配置，于是「长度校验」在错误的算法上通过或拒绝。
    _blob = module_settings.blob(repos)
    _eff_algo = data.get("notify_bark_crypto_algo", _blob.get("notify_bark_crypto_algo"))
    _eff_key = data.get("notify_bark_crypto_key", _blob.get("notify_bark_crypto_key"))
    if _eff_key:
        _want = bark_service.key_length(_eff_algo)
        if _want and len(_eff_key) != _want:
            raise RepositoryError(
                f"加密密钥长度不对：{bark_service.algo_label(_eff_algo)} 需要 {_want} 个字符，"
                f"当前 {len(_eff_key)} 个。密钥必须与 Bark App 里填的那一份完全一致。",
                400,
            )

    # —— AI 助手凭据归一 ——
    # 与 Bark 同一套：空串归一成 None（「没配」在库里只有一个表示法），
    # 长度夹取防滥用。API Key 不做加密 —— 它存在账本级 module_settings JSON 里，
    # 与 Bark Key 同等信任级别（都是后端持有的凭据）。
    # 🚨 **从归属登记表派生**，不再逐个手写：AI 框架会越加越多，每个框架又带
    #    自己的配置键；手写清单漏一个键的表现是「设置存进去了、但没做空串归一 /
    #    长度没夹」——不报错，直到某天有人在输入框里粘进 10 万字符。
    #    现在：登记进 module_settings 的 ai_assistant 名下的键**默认**按字符串归一，
    #    只有下面两张显式表里的键例外（各有自己的类型）。
    #    新增一个普通字符串键 ⇒ 本处**零改动**。
    for _field in module_settings.columns_of("ai_assistant"):
        if _field in data and _field not in _AI_NON_STRING:
            _limit = _AI_LIMITS.get(_field, _AI_DEFAULT_LIMIT)
            data[_field] = str(data[_field] or "").strip()[:_limit] or None
    if "ai_temperature" in data and data["ai_temperature"] is not None:
        try:
            data["ai_temperature"] = max(0.0, min(2.0, float(data["ai_temperature"])))
        except (TypeError, ValueError):
            data["ai_temperature"] = None
    if "ai_acp_timeout" in data and data["ai_acp_timeout"] is not None:
        # 与 SettingsPatch 的 ge=10 / le=7200 同一区间：直接调服务层（不经 Pydantic）
        # 时也把超时夹住 —— 一个 0 会变成「连上就断」，一个 10**9 则等于「永不超时」。
        try:
            data["ai_acp_timeout"] = max(10, min(7200, int(data["ai_acp_timeout"])))
        except (TypeError, ValueError):
            data["ai_acp_timeout"] = None

    # —— 按归属拆分载荷（2026-10-21）——
    # 在这之前，`data` 里混着 20 个模块键，会被 `repos.settings.update(row, data)`
    # 整批写进**用户级**单行表 ⇒ 一个用户的多本账共享同一份模块配置
    # （在 A 账本设的投资范围跑到 B 账本去，且**不报错**）。
    # 现在：模块键 → 本账的 ``ledger_settings.module_settings``；
    #       核心键 → 用户级 ``settings`` 行（主题 / 壁纸 / 基准币…本就是「这个人的界面」）。
    module_payload = {
        k: v for k, v in data.items()
        if module_settings.owner_of(k) not in (None, "core")
    }
    core_payload = {k: v for k, v in data.items() if k not in module_payload}

    row = repos.settings.update(row, core_payload)
    if module_payload:
        module_settings.patch(repos, module_payload)
    # 只有改变派生物入参的会计口径字段才触发重算（架构 §3.2 / 4.5）：
    # 基准币种 / 成本结转方法。纯展示偏好（侧栏折叠 / 主题 / 壁纸 / 通知…）
    # **不重算** —— 不能把 scope=None 交给失败安全判定，那会被升级为
    # GLOBAL（boundary_unresolvable），每次切换界面都清空并重建全部历史。
    reason = None
    if "base_currency" in payload:
        reason = recompute_service.resolve_domain.BASE_CURRENCY_CHANGED
    elif "cost_method" in payload:
        reason = recompute_service.resolve_domain.COST_METHOD_CHANGED
    report = None
    if reason:
        scope = recompute_service.scope_global(repos, reason, "settings.update")
        report = _rebuild_journal(repos, scope)
    return {**S.settings_out(module_settings.view(repos)),
            **recompute_service.envelope(report)}


# ==================================================================
# 状态级操作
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


def _rebuild_journal(repos: Repositories, scope=None) -> dict | None:
    """重算会计分录（含汇兑损益）。

    :param scope: ``domain.recompute.RecomputeScope``；不传 = 失败安全的全量重算。
    :return: ``RecomputeReport``（dict）或 ``None``。
    """
    from . import journaling

    return journaling.rebuild_journal(repos, scope)


def _accounts_scope(repos: Repositories, *, trigger: str, opening: bool):
    """账户类写操作的影响范围：**必然是全局**（架构 §3.2 / 4.5）。

    科目结构或期初余额一改，其后全部历史的余额承接都变 —— 判定层也写成
    ``global`` 并带上原因码：期初变了报 ``opening_balance_changed``，
    其余（科目树 / 父科目 / 科目性质）报 ``account_structure_changed``。
    这里**不允许**降级成局部（AC-5 的反向用例会断言 kind 必为 global）。
    """
    reason = (recompute_service.resolve_domain.OPENING_BALANCE_CHANGED if opening
              else recompute_service.resolve_domain.ACCOUNT_STRUCTURE_CHANGED)
    return recompute_service.scope_global(repos, reason, trigger)


# ==================================================================
# 兼容 re-export（2026-10-27 拆出 taxonomy.py / transactions.py）
# ------------------------------------------------------------------
# 「目录类 CRUD」与「交易流水」两族服务已搬去各自模块；本层保留它们的
# 名字，旧调用方（routers / plans / backup / ledger_maintenance /
# AI executor）一个字都不用改。新代码请直接 import 对应模块。
# 与 2026-10-20 拆 ledger_maintenance 是同一模式。
# ==================================================================
from .taxonomy import (  # noqa: E402,F401
    _assert_known_kind,
    _security_kinds,
    _sync_holding_name,
    create_currency,
    create_group,
    create_instrument_kind,
    create_party,
    create_tag,
    delete_currency,
    delete_group,
    delete_instrument_kind,
    delete_party,
    delete_tag,
    update_currency,
    update_group,
    update_instrument_kind,
    update_party,
    update_tag,
)
from .transactions import (  # noqa: E402,F401
    _prepare_transaction,
    _resolve_instrument_account,
    batch_delete_transactions,
    create_transaction,
    default_category,
    delete_transaction,
    purge_transactions,
    register_instrument,
    resolve_instrument,
    restore_transactions,
    update_transaction,
)
