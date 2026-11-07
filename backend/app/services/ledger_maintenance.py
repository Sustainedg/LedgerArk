# AI生成
"""账本级「维护」操作：重置示例 / 清空 / 清除账本数据 / 整本导出 / 整本导入。

2026-10-20 从 ``services/ledger.py`` 拆出（原文件 2144 行、混装 8 类职责）。
拆分判据：**这些函数处理的是「整本账」而不是「一笔账」** —— 它们要么把整个账本
清空/重置，要么把整本账序列化成载荷再灌回来。记账引擎（账户 / 流水 / 币种 /
标的）仍住 ``ledger.py``；本模块**只调用**它，方向单向（本模块 → ``ledger``），
``ledger.py`` 不反向依赖本模块（否则成环）。

⚠️ 因此调用方要直接 import 本模块（不要指望 ``services.ledger`` 转出这几个名字）：

    from ..services import ledger_maintenance as ledger_ops   # routers/
    from .ledger_maintenance import _wipe_ledger              # services/backup.py

已知缺口（**与备份载荷是一对，必须一起修**）：``_wipe_ledger`` 手列的
「账本级表清单」漏了 5 张 per-user 表（``recurring_plans`` / ``todos`` /
``todo_rules`` / ``notifications`` / ``attachments``），而 ``backup.export_state_zip``
的载荷里也不含它们 —— 只补清空会**永久删掉用户的待办与定期计划**。
完整说明见**本文件** ``_wipe_ledger`` 的 docstring（2026-10-20 从 ``ledger.py`` 随函数一并搬来）。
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
from ..domain.tx_types import BUY, EXCHANGE, EXPENSE, INCOME, SELL, TRANSFER, USER_TX_TYPES
#: 从记账引擎取用的底层件（函数级拆分：本模块 → ``ledger.py`` 单向）。
from . import recompute as recompute_service
from .ledger import (  # noqa: F401
    _clamp,
    _existing_root,
    _rebuild_journal,
    _require,
    _resolve_instrument_account,
    _security_kinds,
    _to_date,
    default_category,
    resolve_instrument,
    update_settings,
)

def reset_to_demo(repos: Repositories) -> dict:
    """清空账本并恢复示例数据（保留设置）。"""
    from ..modules.personal.services.seed import (
        seed_demo_ledger,
        seed_personal_reference_data,
    )

    # 菜单顺序 / 隐藏项 / 分组（0034 起）与外观 8 键（0038 起）都是账本级配置
    # （住在 ledger_settings.module_settings），重置账本数据时一并保留 ——
    # 从 module_settings.view 读，属性名与旧列逐字相同。
    # 外观键走 module_settings.patch 回写：_wipe_ledger 不清 ledger_settings，
    # 但显式回写一次能把「view 合成」与「落库」对齐，且与其它模块键同一条路。
    from . import module_settings as _ms
    _view = _ms.view(repos)
    _APPEARANCE_KEYS = _ms.columns_of("appearance")
    preserved_core = {
        "base_currency": _view.base_currency,
        "sidebar_collapsed": _view.sidebar_collapsed,
    }
    # 外观与菜单布局都是**纯偏好**，跟着账本数据一起被重置没有任何理由：
    # 用户点了「重置为示例数据」，发现自己的深色主题 / 红收绿支 / 拖好的菜单
    # 悄悄变回默认，只会以为是设置没保存上。
    preserved_ledger = {
        "nav_order": _view.nav_order,
        "nav_hidden": _view.nav_hidden,
        "nav_groups": _view.nav_groups,
        # 只回写**已显式配置过**的键（None = 从未配置，写进去会把三态抹掉）：
        # blob 里已有的值本来就没被 _wipe_ledger 动过，这一步只为对齐语义。
        **{k: v for k in _APPEARANCE_KEYS
           if (v := getattr(_view, k)) is not None},
    }
    _wipe_ledger(repos)
    repos.settings.update(repos.settings.get_singleton(), preserved_core)
    _ms.patch(repos, preserved_ledger)
    seed_reference_data(repos)
    seed_personal_reference_data(repos)
    seed_demo_ledger(repos)
    # 与启动序列同口径：demo 播完还要走一遍「账户 → 币种」升层，
    # 否则重置出来的账本比首次启动的那份少一整层母账户（界面上就直接多了 N 张卡）。
    upgrade_accounts_to_wallets(repos)
    repos.session.flush()
    _rebuild_journal(repos, recompute_service.maintenance_scope(repos, "maintenance.reset"))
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
    _rebuild_journal(repos, recompute_service.maintenance_scope(repos, "maintenance.clear"))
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
    _rebuild_journal(repos, recompute_service.maintenance_scope(repos, "maintenance.purge"))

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
    # 整本账替换 / 清空不是流水写操作，不能逐笔过 ``assert_period_open``；
    # 它必须在动任何数据之前统一拒绝存在已结账期间的账本（§13.7-7）。
    # 放在本函数而不是散落在各入口，才能同时覆盖 JSON / zip 导入与 reset / clear / purge。
    closing_service.assert_ledger_open(repos)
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
    # `settings` 段里那 6 个键一律剔掉。导入侧本来也只读 baseCurrency /
    # theme（0038 起账本级）/ accent / navOrder / wallpaper（见 import_state），
    # 剔掉不影响导出→导入往返。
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
        if tx_type in {BUY, SELL}:
            fund_id = account_id if tx_type == BUY else to_account_id
            fund_acc = repos.accounts.get(fund_id) if fund_id else None
            if fund_acc is None:
                # 资金腿都找不到了，这笔买卖留着只会污染余额，直接跳过更安全
                continue
            if not instrument:
                # 老备份没有 instrument：从证券腿账户的币种反推（旧模型下它存的就是标的）
                sec_id = to_account_id if tx_type == BUY else account_id
                sec_acc = repos.accounts.get(sec_id) if sec_id else None
                instrument = (sec_acc.currency if sec_acc else "") or ""
            if not instrument:
                continue
            holding = _resolve_instrument_account(repos, instrument)
            account_id = fund_acc.id if tx_type == BUY else holding.id
            to_account_id = holding.id if tx_type == BUY else fund_acc.id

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
        # 菜单分组同 nav_order：导出会下发、不读回来就是静默丢弃用户刚配的分组。
        if isinstance(raw_settings.get("navGroups"), list):
            patch["nav_groups"] = raw_settings["navGroups"]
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
    _rebuild_journal(repos, recompute_service.maintenance_scope(repos, "maintenance.import"))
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

