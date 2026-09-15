"""核心层播种：系统科目、标的类型目录、根科目、持仓生命周期回填。

个人记账模块的目录数据（币种/分组/标签/分类树）和示例账本
由 ``modules/personal/services/seed.py`` 负责。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy.orm import Session

from ..domain.catalog import (
    CURRENCY_KIND,
    DEFAULT_INSTRUMENT_KINDS,
    HOLDING_FLAG,
    ROOT_ACCOUNTS,
    ROOT_ASSET,
    SYSTEM_ACCOUNTS,
)
from ..domain.cost_basis import DEFAULT_METHOD as DEFAULT_COST_METHOD
from ..domain.money import to_micro
from ..repositories.repos import Repositories


def _security_kinds(repos: Repositories) -> frozenset[str]:
    """``services.balances.security_kinds`` 的本地别名（延迟导入避免循环依赖）。"""
    from .balances import security_kinds

    return security_kinds(repos)


#: 「分类 = 账户」之前由 ``gl_income`` / ``gl_expense`` 承担收支汇总，
#: 改造后它们不再参与任何分录。老库里这两行还在，归档即可。
RETIRED_SYSTEM_ACCOUNT_IDS = ("gl_income", "gl_expense")


def retire_legacy_accounts(repos: Repositories) -> int:
    """归档已退役的系统科目，返回实际归档的行数（幂等）。"""
    n = 0
    for acc_id in RETIRED_SYSTEM_ACCOUNT_IDS:
        row = repos.accounts.get(acc_id)
        if row is not None and not row.archived:
            row.archived = True
            n += 1
    return n


def _ensure_system_accounts(repos: Repositories) -> None:
    """补齐系统科目（汇兑损益 / 期初权益 / 结转损益）。"""
    base = repos.settings.get_singleton().base_currency
    for item in SYSTEM_ACCOUNTS:
        if repos.accounts.exists(item["id"]):
            continue
        repos.accounts.create({
            "id": item["id"],
            "name": item["name"],
            "type": item["type"],
            "nature": item["nature"],
            "is_system": True,
            "currency": base,
            "archived": False,
        })
    retire_legacy_accounts(repos)


def seed_instrument_kinds(repos: Repositories) -> None:
    """播种「标的类型」目录，并认领历史遗留的类型代码（幂等）。"""
    for item in DEFAULT_INSTRUMENT_KINDS:
        if not repos.instrument_kinds.exists(item["code"]):
            repos.instrument_kinds.create({
                "code": item["code"], "name": item["name"], "sort": item["sort"],
            })

    known = {k.code for k in repos.instrument_kinds.list()} | {CURRENCY_KIND}
    orphans = sorted({
        (c.kind or "").strip() for c in repos.currencies.list()
        if (c.kind or "").strip() and (c.kind or "").strip() not in known
    })
    for offset, code in enumerate(orphans):
        repos.instrument_kinds.create({"code": code, "name": code, "sort": -100 + offset})

    repos.session.flush()


def seed_root_accounts(repos: Repositories) -> None:
    """补齐五个根科目（科目树的顶层）。

    分类树（收入/支出叶子科目）由个人模块负责播种。
    """
    base = repos.settings.get_singleton().base_currency

    for item in ROOT_ACCOUNTS:
        if repos.accounts.exists(item["id"]):
            continue
        repos.accounts.create({
            "id": item["id"],
            "name": item["name"],
            "type": "none",
            "nature": item["nature"],
            "is_system": False,
            "currency": base,
            "parent_id": None,
            "sort": item["sort"],
            "icon": item["ic"],
            "initial_balance_minor": 0,
            "archived": False,
            "meta_data": {"root": True},
        })

    #: 回填根科目标记（老库里的根先于 meta_data.root 存在）
    for item in ROOT_ACCOUNTS:
        row = repos.accounts.get(item["id"])
        if row is not None and not (row.meta_data or {}).get("root"):
            row.meta_data = {**(row.meta_data or {}), "root": True}

    repos.session.flush()


def adopt_holding_accounts(repos: Repositories) -> int:
    """把币种是证券标的的账户就地认领为「持仓科目」（幂等），返回本次改动的行数。"""
    codes = {c.code for c in repos.currencies.list() if c.kind in _security_kinds(repos)}
    touched = 0
    for acc in repos.accounts.list():
        if acc.is_system or acc.currency not in codes:
            continue
        meta = dict(acc.meta_data or {})
        if meta.get(HOLDING_FLAG) and acc.parent_id:
            continue
        meta[HOLDING_FLAG] = True
        acc.meta_data = meta
        if not acc.parent_id:
            acc.parent_id = ROOT_ASSET
        touched += 1
    if touched:
        repos.session.flush()
    return touched


def retire_orphan_holdings(repos: Repositories) -> int:
    """回收没有流水支撑的持仓科目（幂等），返回本次回收的行数。"""
    from sqlalchemy import select

    from ..db.models import Account, JournalLine, Transaction
    from ..domain.balances import is_holding_account

    holdings = [
        a for a in repos.accounts.list()
        if not a.is_system and is_holding_account(a) and int(a.initial_balance_minor or 0) == 0
    ]
    if not holdings:
        return 0
    ids = [a.id for a in holdings]
    codes = [a.currency for a in holdings if a.currency]

    referenced: set[str] = set()
    for col in (Transaction.account_id, Transaction.to_account_id):
        referenced.update(
            i for i in repos.session.execute(select(col).where(col.in_(ids))).scalars().all()
            if i
        )
    traded = set()
    if codes:
        traded = set(repos.session.execute(
            select(Transaction.instrument).where(Transaction.instrument.in_(codes))
        ).scalars().all())
    lined = set(repos.session.execute(
        select(JournalLine.account_id).where(JournalLine.account_id.in_(ids))
    ).scalars().all())
    parents = set(repos.session.execute(
        select(Account.parent_id).where(Account.parent_id.in_(ids))
    ).scalars().all())

    touched = 0
    for acc in holdings:
        if (acc.id in referenced or acc.id in lined or acc.id in parents
                or acc.currency in traded):
            continue
        repos.accounts.delete(acc)
        touched += 1
    return touched


def backfill_trade_instruments(repos: Repositories) -> int:
    """给老库补两样与「这笔动了什么标的」有关的东西，返回补的行数。"""
    info = {a.id: a for a in repos.accounts.list()}
    touched = 0
    for tx in repos.transactions.list(include_deleted=True):
        if tx.type not in {"buy", "sell"} or (tx.instrument or ""):
            continue
        sec = info.get(tx.to_account_id if tx.type == "buy" else tx.account_id)
        code = (sec.currency if sec else "") or ""
        if not code:
            continue
        tx.instrument = code
        touched += 1

    kind_of = {c.code: (c.kind or CURRENCY_KIND) for c in repos.currencies.list()}
    for tx in repos.transactions.list(include_deleted=True):
        if tx.kind:
            continue
        tx.kind = kind_of.get(tx.instrument, CURRENCY_KIND) if tx.instrument else CURRENCY_KIND
        touched += 1

    if touched:
        repos.session.flush()
    return touched


def seed_reference_data(repos: Repositories) -> None:
    """写入核心基础目录（标的类型/系统科目/根科目），缺失则补。

    个人模块的目录数据（币种/分组/标签/分类树）由
    ``modules/personal/services/seed.seed_personal_reference_data`` 负责。
    """
    # 回填老库 currencies.kind
    for cur in repos.currencies.list():
        if not cur.kind:
            cur.kind = "currency"

    # 回填 settings.cost_method
    setting = repos.settings.get_singleton()
    if not setting.cost_method:
        setting.cost_method = DEFAULT_COST_METHOD

    seed_instrument_kinds(repos)
    _ensure_system_accounts(repos)
    seed_root_accounts(repos)

    repos.settings.get_singleton()
    repos.session.flush()


def ensure_bootstrapped(session: Session) -> None:
    """启动时调用。

    编排核心层和个人模块的初始化顺序：
    1. 核心基础目录（标的类型/系统科目/根科目）
    2. 个人模块目录数据（币种/分组/标签/分类树）
    3. 持仓生命周期回填
    4. 示例账本（仅首次）
    5. 分录全量重建
    """
    from . import journaling
    from ..modules.personal.services.seed import (
        seed_personal_reference_data,
        seed_demo_ledger,
        _has_real_ledger,
    )

    repos = Repositories(session)
    seed_reference_data(repos)
    seed_personal_reference_data(repos)

    adopt_holding_accounts(repos)
    backfill_trade_instruments(repos)

    if not _has_real_ledger(repos):
        seed_demo_ledger(repos)

    journaling.rebuild_journal(repos)
    session.flush()
