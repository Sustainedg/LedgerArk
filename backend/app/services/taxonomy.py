# AI生成
"""目录类 CRUD 服务（分组 / 标签 / 交易对象 / 币种与标的 / 标的类型目录）。

2026-10-27 自 ``services/ledger.py`` 拆出（可维护性整改）：这五族是「目录类」写操作 ——
彼此独立、与记账核心（账户树 / 复式流水）零耦合，唯一共享 ``_rebuild_journal`` 这个
收尾副作用（改币种汇率 / 标的名称会重算历史折算值）。拆出后 ``ledger.py`` 收敛为
「账户 / 钱包 / 设置」，本文件收敛为「目录 CRUD + 目录相关校验」。

🚨 调用方零改写：``ledger.py`` 末尾把这些公共名 re-export 回去了（与 2026-10-20 拆
    ``ledger_maintenance`` 同一模式）。新代码请直接 ``from . import taxonomy``；
    ``ledger.xxx`` 的旧写法继续可用，但别再往那边加新的。
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import or_

from ..db.models import Transaction
from ..domain.balances import is_holding_account
from ..domain.catalog import CURRENCY_KIND
from ..domain.money import to_micro
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from . import recompute as recompute_service
from . import serializers as S
from .ledger import _rebuild_journal, _require
from .seed import retire_orphan_holdings


def _catalog_scope(repos: Repositories, trigger: str, *, rate: bool = False):
    """目录类写操作的**全局**范围（架构 §3.2）。

    改标高 / 历史汇率会重算全部历史折算与汇兑损益（``fx_rate_changed``）；
    其余（新增 / 改标的与类型目录）改变归集口径（``account_structure_changed``）。
    这里**不允许**降级成局部 —— 拿不准就全量。
    """
    reason = (recompute_service.resolve_domain.FX_RATE_CHANGED if rate
              else recompute_service.resolve_domain.ACCOUNT_STRUCTURE_CHANGED)
    return recompute_service.scope_global(repos, reason, trigger)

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
    report = _rebuild_journal(
        repos, _catalog_scope(repos, "currency.create"))
    return {**S.currency_out(row), **recompute_service.envelope(report)}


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
    report = _rebuild_journal(
        repos, _catalog_scope(repos, "currency.update", rate="rate" in data))
    return {**S.currency_out(row), **recompute_service.envelope(report)}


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
    report = None
    if unit_changed:
        # 摘要里带着单位，必须重算已落库的那一份（与改成本结转方法同一理由）
        report = _rebuild_journal(
            repos, _catalog_scope(repos, "instrument_kind.update"))
    return {**S.instrument_kind_out(row), **recompute_service.envelope(report)}


def delete_instrument_kind(repos: Repositories, code: str) -> dict:
    code = code.strip().lower()
    row = repos.instrument_kinds.get_or_404(code, "标的类型")
    used = repos.instrument_kinds.usage_counts().get(code, 0)
    if used:
        raise RepositoryError(f"仍有 {used} 只标的属于该类型，请先在设置里改掉它们的类型")
    repos.instrument_kinds.delete(row)
    return {"code": code, "deleted": True}



def _security_kinds(repos: Repositories) -> frozenset[str]:
    """可交易标的的类型代码集合（``instrument_kinds`` 表的全部内容）。

    ``services.balances.security_kinds`` 是唯一判定出口；本函数只是延迟导入的
    转发（``balances`` 与本模块存在相互引用，延迟导入最省心）。
    """
    from .balances import security_kinds

    return security_kinds(repos)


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

