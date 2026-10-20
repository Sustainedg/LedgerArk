"""核心状态快照服务。

前端不再自己做任何业务计算：
    * ``build_state`` —— 首屏 / 每次变更后的全量快照
    * ``build_trash_page`` —— 回收站

流水列表（含区间汇总）由个人模块 ``modules/personal/services/state.py`` 负责。
"""
from __future__ import annotations

import datetime as dt
import functools
from decimal import Decimal
from typing import Sequence

from sqlalchemy import select

from ..db.models import Ledger, LedgerMember, User
from ..domain.balances import compute_net_worth, is_funding_account
from ..domain.hierarchy import category_presets, leaf_ids
from ..domain.cycles import cycle_of, cycle_range_label
from ..domain.money import from_micro
from ..domain.plans import kind_of
from ..repositories.repos import Repositories
from . import module_settings
from . import balances as balances_service
from . import fx_pnl
from . import serializers as S

STATE_VERSION = 2


def json_safe(fn):
    """把返回值里的 ``Decimal`` / ``date`` 递归转成 JSON 可直接序列化的类型。"""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return S.decimal_payload(fn(*args, **kwargs))

    return wrapper


# ------------------------------------------------------------------
# 公共辅助
# ------------------------------------------------------------------
def rate_map(repos: Repositories) -> dict[str, int]:
    """标的代码 -> **估值单价 / 汇率**（微单位）。

    走 :func:`services.balances.valuation_price_map` 这个唯一出口：
    行情 → 建档价 → **证券的成本价兜底** → 1。名称与出参字段（``rates``）
    保持不变，前端与既有接口形状都不动。
    """
    return balances_service.valuation_price_map(repos)


def _balances(repos: Repositories) -> tuple[list, dict[str, int]]:
    """全部账户 + 余额（最小单位）。

    转发 :mod:`services.balances` —— 那里是「算余额」的唯一实现，
    系统科目补分录的逻辑只此一处。
    """
    return balances_service.account_balances(repos)


def members_of(repos: Repositories) -> list[dict]:
    """当前账本的成员名单（``userId`` → 用户名 / 显示名 / 角色）。

    用途只有一个：把流水上的 ``userId``（记账人）翻译成人能读的名字
    （``frontend/js/ui/tx-common.js::txMetaText``）。**下发的成员名单不会**进
    ``/api/state/export`` 的备份文件 —— 备份是**账本内容**，成员是**用户**，
    两者不是一回事（``services/backup.py`` 只挑白名单键，天然不带它）。

    三条边界：
      * ``ledger_id`` 为空（老库未迁移 / 未设默认账本）⇒ 回退成「只有我自己」，
        至少不会让 `记账人` 那一格显示成空白；
      * **owner 一定在内**，即使它没有 ``ledger_members`` 行（设计要求里 owner
        被建议写一行，但 ``routers/ledgers.py::_resolve_role`` 对 owner 是短路判定
        ⇒ 不能假设那一行存在，否则「账本创建者」会在成员名单里凭空消失）；
      * 查不到 ``users`` 行的成员（用户已被删）**过滤掉** —— 名单是给「翻译名字」
        用的，翻译不了就交给前端降级显示原始 id，不必在这里塞一个占位名。
    """
    ledger_id = repos.ledger_id
    if not ledger_id:
        rows = repos.session.execute(
            select(User.id, User.username, User.display_name).where(User.id == repos.user_id)
        ).all()
        return [{"userId": r[0], "username": r[1] or "",
                 "displayName": r[2] or r[1] or r[0], "role": "owner"} for r in rows]

    rows = repos.session.execute(
        select(LedgerMember.user_id, LedgerMember.role, User.username, User.display_name)
        .join(User, User.id == LedgerMember.user_id)
        .where(LedgerMember.ledger_id == ledger_id)
        .order_by(LedgerMember.joined_at)
    ).all()
    out = {r[0]: {"userId": r[0], "username": r[2] or "",
                  "displayName": r[3] or r[2] or r[0], "role": r[1]} for r in rows}
    owner = repos.session.execute(
        select(Ledger.owner_user_id).where(Ledger.id == ledger_id)
    ).scalar_one_or_none()
    if owner and owner not in out:
        user = repos.session.execute(
            select(User.username, User.display_name).where(User.id == owner)
        ).first()
        if user:
            out[owner] = {"userId": owner, "username": user[0] or "",
                          "displayName": user[1] or user[0] or owner, "role": "owner"}
    return list(out.values())


def _is_funding(account, leaves: set[str] | None = None) -> bool:
    """是否资金账户 —— **实现在** :func:`domain.balances.is_funding_account`。

    判定下沉到领域层，是因为投资模块（``modules/investment``）要用**同一条**判据
    算「投资现金」，而模块的领域层只允许依赖 ``app.domain``（不许反向 import
    services）。这里保留同名转发，纯为「调用点一处都不改」——
    做法与 ``positions.cost_method`` → ``balances.cost_method`` 一致。
    """
    return is_funding_account(account, leaves)


def _is_category(account) -> bool:
    """是否收支科目（收入 / 支出两棵树）。"""
    return (not account.is_system
            and (account.nature or "") in ("income", "expense"))


def _attach_fx(rows: Sequence, fx_by_tx: dict,
               repos: Repositories | None = None) -> list[dict]:
    """流水出参的**统一漏斗**：挂汇兑损益（``fxAmount``）+ 记账人姓名（``actor``）。

    ``/api/state``、``/api/dashboard``、``/api/transactions`` 三处都要走它，
    否则换个页面看同一笔兑币就是两种呈现、看同一个人就是两种名字。

    :param repos: 传了才查**记账人姓名**。按批查一次（同一批流水的记账人通常只有
        一两个人），不是逐行查 —— 这是它与 ``S.transaction_out`` 的唯一区别。
        ``None`` 时 ``actor`` 恒为 ``None``（= 本接口不下发名字）。
    """
    labels = (S.user_labels(repos.session, [getattr(r, "user_id", None) for r in rows])
              if repos is not None else {})
    # 借贷记账凭证的 N 借 M 贷腿：按批一次取全（避免逐行 N+1）。
    # 只有 ``type="voucher"`` 的流水才有子表行，个人账本这笔查询恒空。
    from ..domain.double_entry import VOUCHER
    voucher_ids = [r.id for r in rows if getattr(r, "type", "") == VOUCHER]
    voucher_rows = (
        repos.voucher_lines.lines_for_many(voucher_ids)
        if voucher_ids and repos is not None else {}
    )
    items = []
    for row in rows:
        item = S.transaction_out(row, actor=S.actor_of(labels, getattr(row, "user_id", None)))
        if row.id in fx_by_tx:
            item["fxAmount"] = float(fx_by_tx[row.id])
        if row.id in voucher_rows:
            from ..modules.enterprise.services.vouchers import voucher_lines_out
            item["lines"] = voucher_lines_out(voucher_rows[row.id])
        items.append(item)
    return items


# ------------------------------------------------------------------
# 全量快照
# ------------------------------------------------------------------
@json_safe
def build_state(repos: Repositories, *, with_holdings: bool = False) -> dict:
    """全量快照。

    :param with_holdings: 是否把**标的持仓科目**一起下发。缺省 ``False`` ——
        它们是后端按标的自动维护的，用户既创建不了也选不中，混在 ``accounts``
        里只会让账户页、账户下拉、科目树平白多出几行「看不见的账户」。
        **只有导出备份时传 ``True``**：备份必须完整，否则买卖流水的数量腿
        会丢在半路上（见 ``ledger_maintenance.export_state``）。

        注意「不下发」只影响这一份展示用的列表：净资产、试算平衡、
        持仓读模型读的都是全量账户，持仓该算的钱一分不少。
    """
    all_accounts, balances_minor = _balances(repos)
    accounts = all_accounts if with_holdings else balances_service.exclude_holdings(all_accounts)
    rates = rate_map(repos)
    today = dt.date.today()

    transactions = repos.transactions.list()
    installments = repos.installments.list()
    reconciliations = repos.reconciliations.list()
    closed_periods = repos.closings.periods()

    # 证券标的代码集合：余额是数量（qty_minor），折算时须走「数量 × 单价」。
    # 判定与算式都收口在 services.balances（唯一出口），这里只取用。
    sec_codes = balances_service.security_codes(repos)

    # 净资产、折算表、科目树层级、周期、计数一律按**全量账户**算：
    # 持仓科目是真实的资产科目，漏了它净资产就会凭空少一块（而且不报错）。
    # 只有下面 ``accounts`` 那个键用过滤后的列表 —— 它决定前端能看到哪些账户。
    net_worth = compute_net_worth(all_accounts, balances_minor, rates,
                                   security_codes=sec_codes)
    #: 每个账户的余额折算值（本位币金额）—— 账户卡片、侧栏与 balances 都读这一份
    values = balances_service.account_values(all_accounts, balances_minor, rates, sec_codes)
    #: 科目树的层级信息（depth / hasChildren），前端下拉据此缩进
    tree_info = S.tree_of(all_accounts)
    #: 每个科目被多少笔流水用到（资金腿 + 分类腿）：前端「新增科目」弹窗据此
    #: 把「已有流水、不能再挂子科目」的科目置灰，判据只有后端这一处
    usage_counts = repos.accounts.posting_counts()
    #: 资金账户的叶子集合：侧栏计数与取数口径都只认叶子
    funding_leaves = leaf_ids(all_accounts)
    # 兑币产生的已实现汇兑损益逐笔附在交易上，供流水行渲染
    fx_by_tx = fx_pnl.by_source(repos)
    cycles = {
        a.id: {
            **cycle_of(a, today).to_dict(),
            "label": cycle_range_label(a),
        }
        for a in all_accounts
    }

    return {
        "version": STATE_VERSION,
        "settings": S.settings_out(module_settings.view(repos)),
        "currencies": [S.currency_out(c) for c in repos.currencies.list()],
        "groups": [S.group_out(g) for g in repos.groups.list()],
        "accounts": [
            S.account_out(a, balance=values.get(a.id, Decimal("0")), tree=tree_info,
                          usage=usage_counts)
            for a in accounts
        ],
        "tags": [S.tag_out(t) for t in repos.tags.list()],
        "parties": [S.party_out(p) for p in repos.parties.list()],
        # 「标的类型」目录（债券 / 基金 / 股票 / 期货 …，可在设置页增删改）。
        # 前端据此渲染买入 / 卖出那个「类型」下拉、给流水打类型徽标 ——
        # 不再自己维护一张 kind → 中文名的映射（加一种类型就漏一处）。
        # 不含现金：现金是保留类型，由 /api/meta 的 instrumentKinds 负责呈现。
        "instrumentKinds": [S.instrument_kind_out(k) for k in repos.instrument_kinds.list()],
        # 分类下拉：**由科目树反合成**（v/lbl/ic 沿用旧契约，额外带 depth/disabled）。
        # 不再读 catalog.CATEGORY_PRESETS —— 分类已经是可增删繁殖的账户了，
        # 继续用硬编码常量会立刻变成第二个真相源。
        "categories": category_presets(all_accounts),
        #: 本账本成员名单。**只给前端翻译「记账人」的 userId 用** ——
        #: 而它只是**兜底**：姓名的权威来源是流水出参里逐行下发的 ``actor``
        #: （见 :func:`serializers.user_labels`），因为成员**会被移出账本**，
        #: 而流水比成员关系活得久。它不进备份文件（见 :func:`members_of` 的三条边界）。
        "members": members_of(repos),
        "transactions": _attach_fx(transactions, fx_by_tx, repos),
        "reconciliations": [S.reconciliation_out(r) for r in reconciliations],
        "installments": [S.installment_out(i) for i in installments],
        "balances": {a.id: float(values.get(a.id, Decimal("0"))) for a in all_accounts},
        "netWorth": {k: float(v) for k, v in net_worth.items()},
        #: **还没配价的证券标的**。它们的余额会被兜底价 1 估值（1000 股 = 1000 元），
        #: 这里显式报出来，避免「静默算错」；数值行为与改造前完全一致。
        "unpricedInstruments": sorted(balances_service.unpriced_security_codes(repos)),
        # 折算用的权威汇率（优先当日中间价）。下发给前端是为了让前端展示折算值时
        # 与后端净资产 / 汇兑损益用同一张表，不再各自读 Currency.rate 造成分叉。
        "rates": {code: float(from_micro(value)) for code, value in rates.items()},
        "cycles": cycles,
        #: 已结账（封存）的会计期间，升序。空数组 = 从未结账
        "closedPeriods": closed_periods,
        "counts": {
            # 「分类 = 账户」之后，一张 accounts 表里同时装着资金账户与收支科目，
            # 侧栏「账户 N」指的自然是**资金账户**（资产 / 负债类），
            # 收支科目单列成 counts.categories —— 否则清空流水后侧栏会显示
            # 「账户 40」这种把分类也算进去的荒谬数字。
            # 两个计数都按**全量**账户过 ``_is_funding``：判定只有那一处，
            # 别再叠一层「已经过滤掉的列表」—— 两份口径叠在一起，将来改一处就分叉。
            "accounts": sum(1 for a in all_accounts if _is_funding(a, funding_leaves)),
            "activeAccounts": sum(
                1 for a in all_accounts if _is_funding(a, funding_leaves) and not a.archived
            ),
            #: 收入 / 支出科目条数（含各级父科目），供设置页展示科目规模
            "categories": sum(1 for a in all_accounts if _is_category(a)),
            # 退役后归档的旧系统科目（gl_income / gl_expense）不该再占位
            "systemAccounts": sum(
                1 for a in all_accounts if a.is_system and not a.archived
            ),
            "transactions": len(transactions),
            # 回收站条数：侧栏「回收站」角标。transactions 已排除软删除，
            # 两者相加才是库里真实的行数。
            "trashed": repos.transactions.trashed_count(),
            "installments": len(installments),
            #: 侧栏「分期」/「折旧」两个角标：**按 kind 分开数**「进行中」的笔数。
            #: 🚨 口径在**后端**，前端只渲染 —— 此前 `registry.js::navBadge` 在前端
            #: `DB.installments.filter(...)` 自己数，于是「什么算进行中」这条判据
            #: 存在了两份，而且分页/筛选一变就得同步改两处。
            #: `kind_of` 取自 `domain/plans`（老库无 `kind` 列时默认 payment），
            #: 与写接口的守卫 `require_plan_kind` 是**同一份**判据。
            "installmentsActive": sum(
                1 for i in installments
                if i.status == "active" and kind_of(i) == "payment"
            ),
            "depreciationsActive": sum(
                1 for i in installments
                if i.status == "active" and kind_of(i) == "depreciation"
            ),
            "reconciliations": len(reconciliations),
            #: 已结账期间数（设置 · 月末结账的角标）
            "closings": len(closed_periods),
            "groups": repos.groups.count(),
            "tags": repos.tags.count(),
            "parties": repos.parties.count(),
            "currencies": repos.currencies.count(),
        },
    }


# ------------------------------------------------------------------

# 回收站（软删除的流水）
# ------------------------------------------------------------------
@json_safe
def build_trash_page(
    repos: Repositories,
    *,
    keyword: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict:
    """回收站列表 + 分类型笔数。

    与流水列表的关键差别：这里是**唯一**允许读已删除流水的读取路径，
    必须显式 ``include_deleted`` 才能真正拿到行。
    """
    rows = repos.transactions.trashed(keyword=keyword, limit=limit, offset=offset)
    total = repos.transactions.trashed_count(keyword=keyword)

    by_type: dict[str, int] = {}
    for row in repos.transactions.trashed(keyword=keyword):
        by_type[row.type] = by_type.get(row.type, 0) + 1

    # 回收站同样是**读**接口 ⇒ 同样下发记账人姓名（与 :func:`_attach_fx` 同一口径）。
    labels = S.user_labels(repos.session, [r.user_id for r in rows])

    return {
        "items": [S.trash_transaction_out(r, actor=S.actor_of(labels, r.user_id)) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        #: 按交易类型统计的笔数，供回收站头部展示
        "byType": by_type,
    }

