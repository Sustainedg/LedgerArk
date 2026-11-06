# AI生成
"""核心层播种：系统科目、标的类型目录、根科目、持仓生命周期回填。

个人记账模块的目录数据（币种/分组/标签/分类树）和示例账本
由 ``modules/personal/services/seed.py`` 负责。
"""
from __future__ import annotations

import datetime as dt


from ..domain.catalog import (
    CURRENCY_KIND,
    DEFAULT_INSTRUMENT_KINDS,
    HOLDING_FLAG,
    ROOT_ACCOUNTS,
    ROOT_ASSET,
    SYSTEM_ACCOUNTS,
    WALLET_FLAG,
    scoped_id,
)
from ..domain.cost_basis import DEFAULT_METHOD as DEFAULT_COST_METHOD
from ..repositories.repos import Repositories
from ..domain.tx_types import BUY, SELL


def _seed_scope(repos: Repositories, trigger: str = "seed"):
    """播种建账 / 演示数据统一走「全局 + 科目结构变更」范围。

    建账时科目树与期初是一起生成的，没有可界定的局部边界；判定层据此
    报 ``global`` + ``account_structure_changed``，而不是留空让它去猜。
    """
    from . import recompute as _recompute

    return _recompute.seed_scope(repos, trigger)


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
    scope = repos.scope_token
    for item in SYSTEM_ACCOUNTS:
        aid = scoped_id(item["id"], scope)
        if repos.accounts.exists(aid):
            continue
        repos.accounts.create({
            "id": aid,
            "name": item["name"],
            "type": item["type"],
            "nature": item["nature"],
            "code": item.get("code", ""),
            "is_system": True,
            "currency": base,
            "archived": False,
        })
    retire_legacy_accounts(repos)


def seed_instrument_kinds(repos: Repositories) -> None:
    """播种「标的类型」目录，并认领历史遗留的类型代码（幂等）。"""
    units = {item["code"]: item.get("unit", "") for item in DEFAULT_INSTRUMENT_KINDS}
    for item in DEFAULT_INSTRUMENT_KINDS:
        if not repos.instrument_kinds.exists(item["code"]):
            repos.instrument_kinds.create({
                "code": item["code"], "name": item["name"],
                "sort": item["sort"], "unit": item.get("unit", ""),
            })

    # 「数量单位」是后加的列：``ADD COLUMN`` 不带默认值，老库那四行补出来是 **NULL**。
    # 这正好与「用户手动把单位清空」分得开（那写进去的是空串），因此回填**只认 NULL** ——
    # 认空串的话，每次启动都会把用户清掉的单位又塞回去。
    for kind in repos.instrument_kinds.list():
        if kind.unit is None:
            repos.instrument_kinds.update(kind, {"unit": units.get(kind.code, "")})

    known = {k.code for k in repos.instrument_kinds.list()} | {CURRENCY_KIND}
    orphans = sorted({
        (c.kind or "").strip() for c in repos.currencies.list()
        if (c.kind or "").strip() and (c.kind or "").strip() not in known
    })
    for offset, code in enumerate(orphans):
        repos.instrument_kinds.create({
            "code": code, "name": code, "sort": -100 + offset, "unit": "",
        })

    repos.session.flush()


def seed_root_accounts(repos: Repositories) -> None:
    """补齐五个根科目（科目树的顶层）。

    分类树（收入/支出叶子科目）由个人模块负责播种。
    """
    base = repos.settings.get_singleton().base_currency
    scope = repos.scope_token

    for item in ROOT_ACCOUNTS:
        aid = scoped_id(item["id"], scope)
        if repos.accounts.exists(aid):
            continue
        repos.accounts.create({
            "id": aid,
            "name": item["name"],
            "type": "none",
            "nature": item["nature"],
            "code": item.get("code", ""),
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
        aid = scoped_id(item["id"], scope)
        row = repos.accounts.get(aid)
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
            acc.parent_id = scoped_id(ROOT_ASSET, repos.scope_token)
        touched += 1
    if touched:
        repos.session.flush()
    return touched


def adopt_orphan_accounts(repos: Repositories) -> int:
    """把游离的科目收回到它所属性质的根科目下，返回收养的行数（幂等）。

    历史数据里的资金账户大多是 ``parent_id = NULL`` 建出来的 —— 那时
    「新增账户」表单压根不上报父指针。它们是与 ``root_asset`` 平级的
    **第二棵根**：不在任何汇总之下，却照样按叶子口径参与净资产，
    于是「资产根的余额 = 各资产之和」这条恒等式静默失效（不报错，只是对不上）。

    收养只写 ``parent_id``，不碰 nature / 余额 / 分录，因此幂等且无损；
    ``nature`` 不在五大要素里的科目（如系统科目专用的 ``fx``）没有对应的树，
    原样放过。
    """
    root_ids = {scoped_id(item["id"], repos.scope_token) for item in ROOT_ACCOUNTS}
    root_of = {item["nature"]: scoped_id(item["id"], repos.scope_token) for item in ROOT_ACCOUNTS}
    moved = 0
    for acc in repos.accounts.list():
        if acc.is_system or acc.parent_id or acc.id in root_ids:
            continue                                  # 系统科目 / 已有父 / 根自己
        target = root_of.get(acc.nature)
        if not target or target == acc.id:
            continue
        acc.parent_id = target
        moved += 1
    if moved:
        repos.session.flush()
    return moved


def upgrade_accounts_to_wallets(repos: Repositories) -> int:
    """把历史「平铺」的资金账户升级成**两层钱包**（幂等），返回本次改建的户数。

    改造前的世界里「一个币种就是一行账户」且直接挂在根科目下 —— 那时新增账户
    的表单既不上报父指针，也没有多币种的概念，于是「招行同时有人民币和美元」
    只能建成两个互不相识的账户，界面上也看不出它们是一家人。

    这里给它们补一层共同的母账户，**流水一行都不动**：只改旧行的 ``parent_id``
    与 ``name``，母账户自身期初恒为 0。正因为不碰流水，这个动作是幂等且无损的；
    幂等判据是「旧行的父已经不再是根科目」—— 跑第二遍时自然匹配不到任何行。

    反过来如果把母账户省掉，改让那条已经有流水的旧账户直接当父科目，就会撞上
    ``ledger._guard_no_postings`` 那条铁律（有流水的科目不能再长子科目）。

    🚨 **筛选口径必须走 ``domain.balances.is_funding_account``，不要退回
    ``nature not in ("asset","liability")``。** 那个宽判据会把「累计折旧」
    「累计摊销」「预付费用」这类**非资金资产科目**也当成资金账户，给它们套一层
    随机 id 的钱包壳（原科目被改名成「预付费用 · 人民币」）—— 科目树里凭空多出
    三个文件夹，而且与本项目「算不算一个资金账户」的唯一判据自相矛盾。
    """
    from ..domain.balances import is_funding_account, is_wallet_account
    from ..domain.catalog import root_id_for

    accounts = repos.accounts.list()
    index = {a.id: a for a in accounts}
    #: 没有任何子节点的 = 叶子。demo 账本里的一级资金账户并不直接挂在根科目下
    #: （中间还隔着「流动资产」「外币账户」这类老式文件夹），所以判据不能用
    #: 「父是不是根科目」，而要用「自己是不是没 coatings 子节点的资金叶子」。
    has_kids = {a.parent_id for a in accounts if a.parent_id}
    labels = {c.code: (c.name or c.code) for c in repos.currencies.list()}

    upgraded = 0
    for acc in accounts:
        # 只动「叶子级的资金账户」。**「算不算资金账户」只认 is_funding_account**
        # —— 它已把系统科目、收支分类、根科目、持仓科目、备抵科目、非资金资产科目
        # 全部排除；这里只需再补「有子节点的文件夹」与「已收纳到钱包下」两条。
        if not is_funding_account(acc):
            continue
        if is_wallet_account(acc):
            continue
        if acc.id in has_kids:
            continue
        parent = index.get(acc.parent_id or "")
        if parent is not None and is_wallet_account(parent):
            continue
        origin_name = acc.name
        wallet = repos.accounts.create({
            "name": origin_name[:64],
            "type": acc.type,
            "nature": acc.nature,
            "currency": acc.currency,
            "group_id": acc.group_id,
            # 挂回它原来所在的那一节下面：母账户只是替身，不改它在这棵树里的位置
            "parent_id": acc.parent_id or root_id_for(acc.nature, repos.scope_token),
            "sort": int(acc.sort or 0),
            "meta_data": {WALLET_FLAG: True},
            "initial_balance_minor": 0,
            "icon": acc.icon,
            "note": acc.note,
            "archived": bool(acc.archived),
            "cycle_start_day": acc.cycle_start_day,
            "cycle_end_day": acc.cycle_end_day,
        })
        acc.parent_id = wallet.id
        acc.name = f"{origin_name} · {labels.get(acc.currency, acc.currency)}"[:64]
        upgraded += 1
    if upgraded:
        repos.session.flush()
    return upgraded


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
        if tx.type not in {BUY, SELL} or (tx.instrument or ""):
            continue
        sec = info.get(tx.to_account_id if tx.type == BUY else tx.account_id)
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

    # 回填老库 installments.kind（Phase 3 新增列，老库 ADD COLUMN 后为 NULL）
    for inst in repos.installments.list():
        if not inst.kind:
            inst.kind = "payment"

    # 回填 settings.cost_method
    setting = repos.settings.get_singleton()
    if not setting.cost_method:
        setting.cost_method = DEFAULT_COST_METHOD

    seed_instrument_kinds(repos)
    _ensure_system_accounts(repos)
    seed_root_accounts(repos)

    repos.settings.get_singleton()
    repos.session.flush()


def seed_user_data(session, user_id: str) -> None:
    """为新用户播种 per-user 数据（默认账本 + 设置 / 币种 / 科目 / 示例账本等）。

    放在本模块而非 ``main.py``，避免 ``routers.auth → main`` 循环导入。

    多账本改造后：先创建一个 ``personal`` 账本，再用带 ``ledger_id`` 的
    Repositories 播种账本内数据，最后设为用户的默认账本。
    """
    from ..modules.personal.services.seed import (
        seed_personal_reference_data,
        seed_demo_ledger,
        seed_demo_enterprise_ledger,
        _has_real_ledger,
    )
    from .journaling import rebuild_journal
    from .module_states import default_overrides_for_new_ledger
    from ..db.models import Ledger, LedgerMember, User

    # 演示账本的模块默认值：非系统模块也全开（演示账本要让用户看到所有功能）。
    # 与 create_ledger API 不同 —— 那里新账本默认纯净（全关）。
    demo_overrides = {mid: True for mid in default_overrides_for_new_ledger()}

    # 1. 创建个人演示账本（含示例数据，帮助新用户了解功能）
    ledger = Ledger(
        name="演示账本",
        kind="personal",
        owner_user_id=user_id,
        base_currency="CNY",
        description="包含示例账户与流水，帮助您快速了解功能。可随时删除或归档后创建自己的账本。",
    )
    session.add(ledger)
    session.flush()
    # 2. 写 owner 成员记录
    member = LedgerMember(
        ledger_id=ledger.id,
        user_id=user_id,
        role="owner",
        joined_at=dt.datetime.now(),
    )
    session.add(member)
    session.flush()
    # 3. 设默认账本
    user = session.get(User, user_id)
    if user is not None:
        user.default_ledger_id = ledger.id
    session.flush()
    # 4. 用带 ledger_id 的 Repositories 播种账本内数据
    repos = Repositories(session, user_id=user_id, ledger_id=ledger.id)
    seed_reference_data(repos)
    seed_personal_reference_data(repos)
    adopt_holding_accounts(repos)
    adopt_orphan_accounts(repos)
    backfill_trade_instruments(repos)
    if not _has_real_ledger(repos):
        seed_demo_ledger(repos)
    upgrade_accounts_to_wallets(repos)
    rebuild_journal(repos, _seed_scope(repos, "seed.personal"))
    # 演示账本：所有模块开（让用户看到完整功能）。
    # 🚨 写**这本账自己的** ledger_settings 行 —— 演示账本的开关不再和
    # 用户其它账本共享一行（那是 0028 修掉的 bug）。
    from .module_states import write_ledger_overrides
    write_ledger_overrides(repos, demo_overrides)
    session.flush()

    # 5. 创建企业演示账本（小企业会计准则，含示例经营数据）
    ent_ledger = Ledger(
        name="演示企业账本",
        kind="enterprise",
        owner_user_id=user_id,
        base_currency="CNY",
        accounting_standard="small_business",
        description="小企业会计准则演示账本：含库存商品 / 应收应付 / 固定资产等科目与经营流水。",
    )
    session.add(ent_ledger)
    session.flush()
    ent_member = LedgerMember(
        ledger_id=ent_ledger.id,
        user_id=user_id,
        role="owner",
        joined_at=dt.datetime.now(),
    )
    session.add(ent_member)
    session.flush()
    ent_repos = Repositories(session, user_id=user_id, ledger_id=ent_ledger.id)
    seed_reference_data(ent_repos)
    # 企业账本只播基础目录（币种/分组/标签）+ 企业科目表，
    # **不种个人分类树**（餐饮/交通那套词汇不属于企业账）。
    from ..modules.personal.services.seed import seed_personal_defaults
    from ..modules.enterprise.services.seed import seed_enterprise_reference_data
    seed_personal_defaults(ent_repos)
    seed_enterprise_reference_data(ent_repos, standard="small_business")
    adopt_holding_accounts(ent_repos)
    adopt_orphan_accounts(ent_repos)
    backfill_trade_instruments(ent_repos)
    if not _has_real_ledger(ent_repos):
        seed_demo_enterprise_ledger(ent_repos)
    upgrade_accounts_to_wallets(ent_repos)
    rebuild_journal(ent_repos, _seed_scope(ent_repos, "seed.enterprise"))
    # 演示企业账本：所有模块开（同样只写这本账自己的行）
    write_ledger_overrides(ent_repos, demo_overrides)
    session.flush()

def _ledger_backfill_tables() -> list:
    """有 ``user_id`` + ``ledger_id`` 的 per-user 数据表（排除 ``ledger_members`` 自身）。

    与 ``routers.users._user_scoped_tables`` 同样从 ``Base.metadata`` 现推，
    加新表不必回来补一行。
    """
    from ..db.base import Base

    return [
        t for t in Base.metadata.sorted_tables
        if "ledger_id" in t.columns and "user_id" in t.columns
        and t.name != "ledger_members"
        and any(fk.column.table.name == "users"
                for fk in t.columns["user_id"].foreign_keys)
    ]


def _has_root_accounts(repos: Repositories) -> bool:
    """这本账本有没有根科目（``meta_data.root`` 标记，判据与前端 ``rootIdOfNature`` 同源）。"""
    return any((a.meta_data or {}).get("root") for a in repos.accounts.list())


def ensure_ledger_skeletons(session) -> int:
    """给「一个根科目都没有」的账本补上完整骨架，返回补了几本（幂等）。

    账本创建那条路（``routers.ledgers.create_ledger``）本来就调
    ``seed_reference_data`` + ``seed_personal_reference_data``，但在
    「id 后缀只带 user_id」的年代，**第二本账本播种时每个 id 都判定为已存在**
    （其实属于第一本账本）⇒ 整棵树被静默跳过 ⇒ 那本账本连五个根科目、
    系统科目、分类树、默认分组标签对象全都没有。用户看到的现象是
    「新建账本 → 新增收支分类提示成功，却看不到」。

    修好作用域基准之后，**已经落在库里的空账本不会自己长出骨架** —— 这个补丁
    补的就是它们。

    🚨 判据取「有没有根科目」而不是「有没有科目」：后者会把「有子科目但根被删了」
    的账本漏掉；也不能取「有没有任何科目就跳过」—— 那正是「日常」这种账本的
    状态（用户在第一本账本的空壳里建了两个分类，父指针还指向**别的账本**的根）。
    有根科目就说明这本账本的骨架已经种过（哪怕后缀是老的 ``__u_<uid>``），
    此时**绝不能**再种一遍：会得到两套并存的根科目，比缺根科目更难收拾。
    """
    from sqlalchemy import select

    from ..db.models import Ledger
    from .journaling import rebuild_journal

    from ..modules.personal.services.seed import (
        seed_personal_defaults,
        seed_personal_reference_data,
    )
    from ..modules.enterprise.services.seed import seed_enterprise_reference_data

    ledgers = list(session.execute(select(Ledger)).scalars().all())
    filled = 0
    for ledger in ledgers:
        repos = Repositories(session, user_id=ledger.owner_user_id, ledger_id=ledger.id)
        if _has_root_accounts(repos):
            continue
        seed_reference_data(repos)          # 标的类型 / 系统科目 / 五个根科目
        # 科目表按账本类型分派（与 create_ledger 同一判据）：
        # 个人 → 个人分类树；企业 → 企业科目表（按它的会计准则）
        seed_personal_defaults(repos)       # 币种 / 分组 / 标签（两类账本同源）
        if ledger.kind == "enterprise":
            seed_enterprise_reference_data(
                repos, standard=ledger.accounting_standard,
            )
        else:
            seed_personal_reference_data(repos)
        rebuild_journal(repos, _seed_scope(repos, "seed.backfill"))
        filled += 1
    if filled:
        session.flush()
    return filled


def repair_cross_ledger_parents(session) -> int:
    """把「父指针指向别的账本」的悬空科目收回本账本对应的根科目下（幂等）。

    这些悬空节点是「id 后缀只带 user_id」年代的产物：在第二本账本里新增分类时，
    父指针的兜底值 ``root_id_for(nature, user_id)`` 算出来的是**第一本账本**的
    根科目 id，而当时的存在性校验（``session.get()``，不认账本）放过了它。
    于是那个新科目在自己的账本里是个**孤儿** —— 不在任何一棵树下，
    既不参与汇总也画不出树来，而列表接口其实是返回它的（所以「看不到但确实建了」）。

    只改 ``parent_id``，不碰 nature / 余额 / 分录，因此幂等且无损。
    父指针本来就指向本账本、或性质不在五大要素里（如系统科目的 ``fx``，
    它连自己的树都没有）的，原样放过。
    """
    from sqlalchemy import select

    from ..db.models import Ledger

    moved = 0
    for ledger in session.execute(select(Ledger)).scalars().all():
        repos = Repositories(session, user_id=ledger.owner_user_id, ledger_id=ledger.id)
        accounts = repos.accounts.list()
        if not accounts:
            continue
        own = {a.id for a in accounts}
        root_of = {item["nature"]: scoped_id(item["id"], repos.scope_token)
                   for item in ROOT_ACCOUNTS}
        for acc in accounts:
            if not acc.parent_id or acc.parent_id in own:
                continue
            target = root_of.get(acc.nature)
            acc.parent_id = target if target in own else None
            moved += 1
    if moved:
        session.flush()
    return moved


def migrate_to_ledgers(session) -> int:
    """把老用户迁移到多账本体系（幂等），返回迁移的用户数。

    对每个 ``default_ledger_id IS NULL`` 的用户：

      1. 从该用户的 ``settings`` 行取 ``base_currency``（取不到则 ``CNY``）
      2. 创建一个 ``personal`` 账本
      3. 写 ``owner`` 成员记录
      4. 回填 17 张 per-user 数据表的 ``ledger_id``（只写 ``IS NULL`` 的行）
      5. 设 ``user.default_ledger_id``

    幂等：``default_ledger_id`` 已有值的用户直接跳过，跑第二遍什么都不做。
    """
    from sqlalchemy import select, update

    from ..db.models import Ledger, LedgerMember, Setting, User

    old_users = list(session.execute(
        select(User).where(User.default_ledger_id.is_(None))
    ).scalars().all())
    if not old_users:
        return 0

    tables = _ledger_backfill_tables()
    migrated = 0
    for user in old_users:
        setting = session.execute(
            select(Setting).where(Setting.user_id == user.id)
        ).scalars().first()
        base_ccy = setting.base_currency if setting else "CNY"

        ledger = Ledger(
            name="默认账本",
            kind="personal",
            owner_user_id=user.id,
            base_currency=base_ccy,
        )
        session.add(ledger)
        session.flush()

        session.add(LedgerMember(
            ledger_id=ledger.id,
            user_id=user.id,
            role="owner",
            joined_at=dt.datetime.now(),
        ))

        for table in tables:
            session.execute(
                update(table)
                .where(
                    table.c.user_id == user.id,
                    table.c.ledger_id.is_(None),
                )
                .values(ledger_id=ledger.id)
            )

        user.default_ledger_id = ledger.id
        migrated += 1

    session.flush()
    return migrated


def ensure_enterprise_demo_for_existing_users(session) -> int:
    """为存量用户补建企业演示账本（幂等），返回补建数。

    每个没有企业演示账本的用户都会得到一本独立的 ``演示企业账本``，
    数据写在 per-ledger 表里（按 ``ledger_id`` 隔离），**用户之间互不影响** ——
    A 改了自己的企业账本数据，B 的企业账本一分钱不变。

    幂等判据：该用户名下已有 ``kind=enterprise AND name='演示企业账本'`` 的账本 ⇒ 跳过。
    """
    from sqlalchemy import select

    from ..db.models import Ledger, LedgerMember, User
    from ..modules.personal.services.seed import (
        seed_personal_reference_data,
        seed_demo_enterprise_ledger,
        _has_real_ledger,
    )
    from .journaling import rebuild_journal
    from .module_states import default_overrides_for_new_ledger

    users = list(session.execute(select(User)).scalars().all())
    created = 0
    for user in users:
        # 已有企业演示账本 ⇒ 跳过
        existing = session.execute(
            select(Ledger).where(
                Ledger.owner_user_id == user.id,
                Ledger.kind == "enterprise",
                Ledger.name == "演示企业账本",
            )
        ).scalars().first()
        if existing:
            continue

        ledger = Ledger(
            name="演示企业账本",
            kind="enterprise",
            owner_user_id=user.id,
            base_currency="CNY",
            accounting_standard="small_business",
            description="小企业会计准则演示账本：含库存商品 / 应收应付 / 固定资产等科目与经营流水。",
        )
        session.add(ledger)
        session.flush()
        session.add(LedgerMember(
            ledger_id=ledger.id,
            user_id=user.id,
            role="owner",
            joined_at=dt.datetime.now(),
        ))
        session.flush()

        repos = Repositories(session, user_id=user.id, ledger_id=ledger.id)
        seed_reference_data(repos)
        # 企业演示账本：只播基础目录 + 企业科目表（演示账本固定小企业准则，
        # 见 seed_user_data 里 Ledger(accounting_standard="small_business")），
        # 不种个人分类树 —— 餐饮/交通那套词汇不属于企业账。
        from ..modules.personal.services.seed import seed_personal_defaults
        from ..modules.enterprise.services.seed import (
            seed_enterprise_reference_data,
        )
        seed_personal_defaults(repos)
        seed_enterprise_reference_data(repos, standard="small_business")
        adopt_holding_accounts(repos)
        adopt_orphan_accounts(repos)
        backfill_trade_instruments(repos)
        if not _has_real_ledger(repos):
            seed_demo_enterprise_ledger(repos)
        upgrade_accounts_to_wallets(repos)
        rebuild_journal(repos, _seed_scope(repos, "seed.enterprise"))
        # 演示账本：所有模块开（只写这本账自己的 ledger_settings 行）
        demo_overrides = {mid: True for mid in default_overrides_for_new_ledger()}
        from .module_states import write_ledger_overrides
        write_ledger_overrides(repos, demo_overrides)
        session.flush()
        created += 1

    return created

