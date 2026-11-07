# AI生成
"""各资源的具体仓储实现。

统一继承 ``BaseRepository``，只在必要时覆写钩子或增加专用查询方法。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any, Sequence

from sqlalchemy import and_, case, delete, false, func, or_, select, update

from ..domain.catalog import HOLDING_FLAG
from ..db.models import (
    Account,
    AccountGroup,
    AssetAlbum,
    AssetLinkRule,
    AssetTxLink,
    AssetCategory,
    AssetItem,
    Attachment,
    Currency,
    FxRate,
    Installment,
    IncomeShare,
    Invoice,
    InstrumentKind,
    JournalEntry,
    JournalLine,
    Ledger,
    LedgerMember,
    Notification,
    OperationLog,
    Party,
    PeriodClosing,
    RecomputeCheckpoint,
    Reconciliation,
    RecurringPlan,
    Setting,
    LedgerSetting,
    Tag,
    Todo,
    TodoRule,
    Transaction,
    VoucherLine,
    WardrobeItem,
    WardrobeOutfit,
    WardrobeType,
    installment_tags,
    party_tags,
    recurring_tags,
    transaction_tags,
    wardrobe_item_seasons,
    wardrobe_outfit_accessories,
    wardrobe_outfit_seasons,
)
from .base import BaseRepository, NotFound, RepositoryError, SoftDeleteRepository
from ..db.base import new_id


def _escape_like(s: str) -> str:
    """转义 LIKE 通配符，使搜索关键词按字面值匹配而非被 % 或 _ 干扰。"""
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ------------------------------------------------------------------
# 标签同步：交易 / 交易对象 / 分期计划共用
# ------------------------------------------------------------------
class TaggedRepository(BaseRepository):
    """支持 ``tag_ids`` 字段的仓储，写入关联表。"""

    def __init__(self, session, database=None, user_id=None, ledger_id=None) -> None:
        super().__init__(session, database, user_id, ledger_id)
        self._pending_tag_ids: list[str] | None = None

    def before_create(self, data: dict[str, Any]) -> dict[str, Any]:
        data = super().before_create(data)
        return self._extract_tags(data)

    def before_update(self, obj, data: dict[str, Any]) -> dict[str, Any]:
        data = super().before_update(obj, data)
        return self._extract_tags(data)

    def after_write(self, obj) -> None:
        if self._pending_tag_ids is not None:
            obj.tags = self._resolve_tags(self._pending_tag_ids)
            self.session.flush()
            self._pending_tag_ids = None

    # ---------- 内部 ----------
    def _extract_tags(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        if "tag_ids" in payload:
            self._pending_tag_ids = list(payload.pop("tag_ids") or [])
        return payload

    def _resolve_tags(self, tag_ids: Sequence[str]) -> list[Tag]:
        if not tag_ids:
            return []
        rows = self.session.execute(
            select(Tag).where(Tag.id.in_(list(dict.fromkeys(tag_ids))))
        ).scalars().all()
        return list(rows)


# ------------------------------------------------------------------
# 设置
# ------------------------------------------------------------------
class SettingRepository(BaseRepository):
    model = Setting
    pk_field = "id"
    #: 🚨 **必须是 `False`。** 设置是**用户级单行表**，不是账本数据 ——
    #: 主题 / 壁纸 / 菜单顺序 / 投资分组 / AI 凭据对「这个人的界面」生效，
    #: 不该随账本切换而变。
    #:
    #: 漏掉这一行的后果**极其隐蔽**（2026-10-08 实测）：`scope()` 会按
    #: `Setting.ledger_id == repos.ledger_id` 过滤，而 `get_singleton()` 建新行时
    #: **只写 `user_id`、`ledger_id` 留 NULL** ⇒ 每次请求都「查不到 → 建一行默认」
    #: ⇒ **任何设置都存不下来**（写进了一行此后再也读不到的新行），
    #: 而且每读一次设置就多一行垃圾。实测真实账本里已经堆了 **47 行**全默认的 settings。
    #: 接口全程 200、页面不报错，只是「改完刷新就回去了」。
    #:
    #: `Setting` 上那个 `ledger_id` 列是 a3e21b5 批量加列时顺带加的，
    #: 本表从未使用它；`Ledger` / `LedgerMember` / 两个全局目录表同样声明了
    #: `ledger_scoped = False`（见 `db/README.md` 的「用户级 vs 账本级」）。
    ledger_scoped = False
    #: 定序取最旧的那一行 —— 上面那个事故会留下多行同 user 的记录，
    #: 不定序的话「读哪一行」全看数据库的返回顺序（换驱动 / 换版本就换行），
    #: 属于「本地正常、线上偶发」的那类不确定性。
    default_order = "id"

    def get_singleton(self) -> Setting:
        """读取当前用户的设置，不存在则建默认行。

        没有请求人（``user_id`` 为空）但绑了账本时取**账本 owner** 那一行：

        设置是用户级的（本表 ``ledger_scoped = False``），而系统路径（调度器）
        里「这行该属于谁」唯一答得出来的就是账本 owner。少这一步会掉到
        ``Setting.id == 1`` —— 那是库里的**第一行**，可能是别人的基准币种 /
        成本结转方法，于是定时任务算出来的本位币金额、卖出成本与你手记的
        悄悄不一致（不报错，只是账对不上）。
        """
        owner_id = self.user_id or self._ledger_owner_id()
        obj = self.find_one(user_id=owner_id) if owner_id else self.session.get(Setting, 1)
        if obj is None:
            defaults = Setting.defaults()
            if owner_id:
                defaults["user_id"] = owner_id
            obj = Setting(**defaults)
            self.session.add(obj)
            self.session.flush()
        return obj

    def _ledger_owner_id(self) -> str | None:
        """当前账本的 owner（``ledger_id`` 为空 / 账本不存在时返回 ``None``）。"""
        if not self.ledger_id:
            return None
        return self.session.execute(
            select(Ledger.owner_user_id).where(Ledger.id == self.ledger_id)
        ).scalar_one_or_none()


class LedgerSettingRepository(BaseRepository):
    """账本级设置仓储（``ledger_settings``，每账本恰好一行）。

    与 :class:`SettingRepository` 的分工见 :class:`LedgerSetting` 的模型注释 ——
    那张是用户级单行，这张是账本级单行。``scope()`` 走基类的 ledger 优先
    （``ledger_scoped`` 默认 True），``user_id`` 列只做审计（谁最后一次写）。

    读不到账本上下文（``ledger_id`` 为空）时两个方法都返回 ``None``
    而不是建行 —— 没有账本就没有「账本级配置」可言，建出来的行会立刻
    变成孤儿（下次带账本的请求永远读不到它）。
    """
    model = LedgerSetting

    def for_current(self) -> LedgerSetting | None:
        """当前账本的设置行；没有则建（**确实要写**时才调）。

        只有写路径用这个：纯读（``compute_module_states``）走
        :meth:`peek_current`，读不到就当「无覆盖」—— 为一次读开关建一行
        空记录，是 ``SettingRepository`` 那次 47 行垃圾事故的同款。
        """
        if not self.ledger_id:
            return None
        obj = self.find_one(ledger_id=self.ledger_id)
        if obj is None:
            obj = LedgerSetting(
                id=new_id("ls_"),
                ledger_id=self.ledger_id,
                user_id=self.user_id,
                module_overrides=None,
            )
            self.session.add(obj)
            self.session.flush()
        return obj

    def peek_current(self) -> LedgerSetting | None:
        """当前账本的设置行（**只读**，不建行）。"""
        if not self.ledger_id:
            return None
        return self.find_one(ledger_id=self.ledger_id)


# ------------------------------------------------------------------
# 币种
# ------------------------------------------------------------------
class CurrencyRepository(BaseRepository):
    model = Currency
    pk_field = "code"
    default_order = "code"

    def get(self, pk: Any) -> Currency | None:
        """复合主键 (code, user_id)：按 code + scope 查找。"""
        if pk is None:
            return None
        return self.find_one(code=pk)

    def codes_in_use(self) -> set[str]:
        """仍被引用的币种 / 标的代码 —— 删除前的唯一判据。

        两条路径各有一个容易踩空的点，**两边都写全才对**：

        * **账户**：``meta_data.holding`` 标记出来的**持仓科目按「有没有分录行」分开看**。
          它是后端按标的代码自动维护的影子行（随买卖生灭，见
          ``services.ledger._resolve_instrument_account``）。用户把一笔买入的标的
          从 ``600519`` 改成 ``SH.600519`` 之后，旧代码下的科目就变成一个**看不见、
          也没余额的孤儿**（一条分录行都不剩），把它算成引用会让「我明明已经没有这只票的
          任何流水」的用户永远删不掉这只标的。孤儿由
          ``services.seed.retire_orphan_holdings`` 回收，这里是同一口径的第二重保险 ——
          就算哪次回收没跑到，也不该由用户承担。**还挂着分录行的持仓科目照旧算引用**：
          那说明它真有仓位（或期初），删掉标的会让一条有余额的科目失去单位。
        * **流水**：``currency`` 与 ``instrument`` **都要数**。买卖流水的 ``currency``
          是资金账户的本币，真正指着标的的是 ``instrument`` —— 少了后半句，
          上面剔掉持仓科目之后，「还有流水在买 / 卖」的标的也会变成可以删。

        最后一个刻意的取舍：**行数不滤回收站**（``deleted_at``）。软删的流水随时
        能被恢复，恢复之后它又是活引用；回收孤儿用的是同一条判据，两边必须同源，
        否则会出现「流水在回收站 ⇒ 科目不回收、但代码判成没人用」的悬空引用。
        要彻底删，先清空回收站。
        """
        used: set[str] = set()
        uid_filter = Account.user_id == self.user_id if self.user_id else None
        #: 一次取三列就够了（id 用于跟分录行对齐），不必把整行 ORM 对象拉回来
        acct_stmt = select(Account.id, Account.currency, Account.meta_data)
        if uid_filter is not None:
            acct_stmt = acct_stmt.where(uid_filter)
        rows = self.session.execute(acct_stmt).all()
        holding_ids: set[str] = set()
        for acc_id, currency, meta in rows:
            if not currency:
                continue
            if (meta or {}).get(HOLDING_FLAG):
                holding_ids.add(acc_id)
            else:
                used.add(currency)
        if holding_ids:
            jl_stmt = select(JournalLine.account_id).where(JournalLine.account_id.in_(list(holding_ids)))
            if self.user_id:
                jl_stmt = jl_stmt.where(JournalLine.user_id == self.user_id)
            lined = set(self.session.execute(jl_stmt).scalars().all())
            used.update(c for i, c, _ in rows if i in lined and c)
        for col in (Transaction.currency, Transaction.instrument):
            tx_stmt = select(col).distinct()
            if self.user_id:
                tx_stmt = tx_stmt.where(Transaction.user_id == self.user_id)
            used.update(
                c for c in self.session.execute(tx_stmt).scalars().all() if c
            )
        return used

    def ensure(self, code: str) -> Currency:
        obj = self.get(code)
        if obj is None:
            obj = self.create({"code": code, "name": code, "symbol": code, "rate_micro": 1_000_000})
        return obj


# ------------------------------------------------------------------
# 分组
# ------------------------------------------------------------------
class AccountGroupRepository(BaseRepository):
    model = AccountGroup
    default_order = "sort"


# ------------------------------------------------------------------
# 标的类型（可自定义目录）
# ------------------------------------------------------------------
class InstrumentKindRepository(BaseRepository):
    """「标的类型」目录（债券 / 基金 / 股票 / 期货 …）。

    硬删（与币种 / 标签一致），删之前由服务层校验「没有标的在用这个类型」——
    软删在这里没有意义：类型不是一个可恢复的实体，留一行隐形的记录只会让
    ``security_kinds()`` 多一个不该出现的代码。
    """

    model = InstrumentKind
    default_order = "sort"
    user_scoped = False
    ledger_scoped = False

    def usage_counts(self) -> dict[str, int]:
        """每个类型被多少只**标的**在用（删除前的前置校验 + 设置页展示）。

        只数 ``currencies``：流水上的 ``transactions.kind`` 是**历史快照**
        （它记的是当时那一笔的类型），不构成「这个类型还在被使用」——
        否则删掉一个不再有标的的类型会被永远拦住。
        """
        rows = self.session.execute(
            select(Currency.kind, func.count()).group_by(Currency.kind)
        ).all()
        return {kind: int(cnt) for kind, cnt in rows if kind}


# ------------------------------------------------------------------
# 账户
# ------------------------------------------------------------------
class AccountRepository(BaseRepository):
    model = Account
    default_order = "name"

    def usage_counts(self) -> dict[str, int]:
        """每个账户的流水条数（转出 **+ 转入**）；已进回收站的流水不计入。"""
        counts: dict[str, int] = {}
        for col in (Transaction.account_id, Transaction.to_account_id):
            rows = self.session.execute(
                select(col, func.count())
                .where(
                    col.is_not(None),
                    # 手写 SQL 不吃 BaseRepository.scope() 钩子，软删除条件必须自己补
                    Transaction.deleted_at.is_(None),
                )
                .group_by(col)
            ).all()
            for acc_id, cnt in rows:
                if acc_id:
                    counts[acc_id] = counts.get(acc_id, 0) + int(cnt)
        return counts

    def posting_counts(self) -> dict[str, int]:
        """每个科目**被多少笔流水用到**：资金腿（转出 / 转入）+ 分类腿（``category``）。

        与 :meth:`usage_counts` 只差分类腿，但那一腿恰恰是最容易漏、漏了最致命的：
        收支科目从来不是任何一笔流水的 ``account_id``，只能通过
        ``transactions.category`` 被引用。少算它，「餐饮」会被判成「没被用过」
        从而允许往它下面挂子科目 —— 而它名下其实挂着几十笔流水，
        挂完之后这些流水就从叶子口径里**凭空消失**了。

        「能不能往这个科目下挂子科目」的判据只有这一个出口（``ledger`` 的
        ``_guard_no_postings`` 与前端「新增科目」弹窗的父科目下拉都读它）。
        """
        counts = self.usage_counts()
        rows = self.session.execute(
            select(Transaction.category, func.count())
            .where(
                Transaction.category.is_not(None),
                Transaction.deleted_at.is_(None),
            )
            .group_by(Transaction.category)
        ).all()
        for acc_id, cnt in rows:
            if acc_id:
                counts[acc_id] = counts.get(acc_id, 0) + int(cnt)
        return counts

    def unassign_group(self, group_id: str) -> int:
        accounts = self.list(filters=[Account.group_id == group_id])
        for acc in accounts:
            acc.group_id = None
        self.session.flush()
        return len(accounts)


# ------------------------------------------------------------------
# 标签
# ------------------------------------------------------------------
class TagRepository(BaseRepository):
    model = Tag
    default_order = "name"

    def usage_counts(self) -> dict[str, int]:
        """标签被引用的次数（交易 + 对象 + 分期）。回收站里的交易不计。"""
        counts: dict[str, int] = {}

        def _accumulate(table, join_table=None) -> None:
            tag_col = table.c.tag_id
            stmt = select(tag_col, func.count()).select_from(table)
            if join_table is not None:
                # 软删除的交易不该继续算作「标签被引用」
                stmt = stmt.join(
                    join_table, join_table.id == table.c.transaction_id
                ).where(join_table.deleted_at.is_(None))
            rows = self.session.execute(stmt.group_by(tag_col)).all()
            for tag_id, cnt in rows:
                counts[tag_id] = counts.get(tag_id, 0) + int(cnt)

        _accumulate(transaction_tags, Transaction)
        _accumulate(party_tags)
        _accumulate(installment_tags)
        return counts

class PartyRepository(TaggedRepository):
    model = Party
    default_order = "name"

    def usage_counts(self) -> dict[str, int]:
        rows = self.session.execute(
            select(Transaction.party_id, func.count())
            .where(
                Transaction.party_id.is_not(None),
                Transaction.deleted_at.is_(None),
            )
            .group_by(Transaction.party_id)
        ).all()
        return {pid: int(cnt) for pid, cnt in rows if pid}


# ------------------------------------------------------------------
# 交易流水
# ------------------------------------------------------------------
#: 「**没有记账人**」这一桶的**筛选值**（定时任务 / 折旧 / 分摊生成的流水
#: ``user_id`` 为空，例如 `modules/recurring` 的 job 走的是系统身份）。
#:
#: 🚨 为什么需要一个哨兵而不是用 ``""``：查询参数里的**空串表示「不筛选」**
#: （``txFilterBody()`` 也是这么发的），拿空串去选「系统」的话，用户点开
#: 「系统」这一项看到的会是**全部流水** —— 界面不报错，只是数字悄悄变多。
#: 真实用户 id 一律 ``u_`` 前缀（``StrId("u_")``），撞不上这个值。
SYSTEM_ACTOR_ID = "__system__"

#: 上面那一桶在**人看的文本**里叫什么（CSV 的 ``actorName`` 用它）。
SYSTEM_ACTOR_LABEL = "系统"


class TransactionRepository(TaggedRepository):
    model = Transaction
    default_order = "date"
    default_order_desc = True

    # ------------------------------------------------------------------
    # 软删除作用域
    # ------------------------------------------------------------------
    def scope(self, *, include_deleted: bool = False) -> list[Any]:
        """默认只返回未删除的流水，叠加 user_id 过滤。"""
        conditions = super().scope(include_deleted=include_deleted)
        if not include_deleted:
            conditions.append(Transaction.deleted_at.is_(None))
        return conditions

    def build_filters(
        self,
        *,
        type: str | None = None,
        account_id: str | None = None,
        party_id: str | None = None,
        currency: str | None = None,
        category: str | None = None,
        keyword: str | None = None,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        tag_ids: Sequence[str] | None = None,
        user_id: str | None = None,
    ) -> list[Any]:
        """把查询参数翻译成 ``WHERE`` 条件。

        :param user_id: **记账人**筛选（``transactions.user_id``）。传
            :data:`SYSTEM_ACTOR_ID` 表示「没有记账人的那一桶」（``IS NULL``）。
            ⚠️ 别把 ``None`` 与 ``SYSTEM_ACTOR_ID`` 混为一谈：前者**不加条件**
            （不筛选），后者**加一条 ``IS NULL``**（就是一个真的筛选条件）。
            两者换来换去，表现是「筛了等于没筛」，而查询本身不会报错。
        """
        filters: list[Any] = []
        if type:
            filters.append(Transaction.type == type)
        if account_id:
            filters.append(
                or_(
                    Transaction.account_id == account_id,
                    Transaction.to_account_id == account_id,
                )
            )
        if party_id:
            filters.append(Transaction.party_id == party_id)
        if currency:
            filters.append(Transaction.currency == currency)
        if category:
            filters.append(Transaction.category == category)
        if keyword:
            like = f"%{keyword.strip().lower()}%"
            account_ids = select(Account.id).where(func.lower(Account.name).like(like))
            party_ids = select(Party.id).where(func.lower(Party.name).like(like))
            tag_tx_ids = (
                select(transaction_tags.c.transaction_id)
                .join(Tag, Tag.id == transaction_tags.c.tag_id)
                .where(func.lower(Tag.name).like(like))
            )
            filters.append(
                or_(
                    func.lower(Transaction.note).like(like),
                    func.lower(Transaction.category).like(like),
                    Transaction.party_id.in_(party_ids),
                    Transaction.account_id.in_(account_ids),
                    Transaction.to_account_id.in_(account_ids),
                    Transaction.id.in_(tag_tx_ids),
                )
            )
        if date_from:
            filters.append(Transaction.date >= date_from)
        if date_to:
            filters.append(Transaction.date <= date_to)
        if tag_ids:
            sub = (
                select(transaction_tags.c.transaction_id)
                .where(transaction_tags.c.tag_id.in_(list(tag_ids)))
                .distinct()
            )
            filters.append(Transaction.id.in_(sub))
        if user_id == SYSTEM_ACTOR_ID:
            filters.append(Transaction.user_id.is_(None))
        elif user_id:
            filters.append(Transaction.user_id == user_id)
        return filters

    def actor_counts(self, *, filters: Sequence[Any] | None = None) -> list[tuple[str | None, int]]:
        """按**记账人**分组计数：``[(user_id | None, 条数), …]``（多者在前）。

        它是「记账人」下拉的**取值域**。两条规矩，别的字段各不相同：

        1. **口径与列表页逐字一致** —— 都在 ``scope()``（账本 + 未软删）之上加
           ``filters``，所以「下拉里有这一项、选出来却一条都没有」不会发生。
           调用方要传的那份 ``filters`` 必须是**去掉「按记账人」那一条**的
           （见 ``modules.personal.services.state.build_transaction_page``）——
           带着它去统计，选中一个人之后下拉里就只剩他自己了。
        2. **不做「只列当前成员」的过滤** —— 记账人**可能已经被移出账本**
           （成员关系比流水短命），拿成员表当取值域就会出现「看得见他的账、
           却筛不出他」。名字由 ``serializers.user_labels`` 查，与列表行同源。

        ``None`` 是**合法的一组**（``user_id`` 为空的系统流水），调用方把它翻成
        :data:`SYSTEM_ACTOR_ID` 再下发给前端。
        """
        stmt = (
            select(Transaction.user_id, func.count())
            .where(*self.scope(), *(filters or []))
            .group_by(Transaction.user_id)
            .order_by(func.count().desc())
        )
        return [(uid, int(cnt)) for uid, cnt in self.session.execute(stmt).all()]

    # ------------------------------------------------------------------
    # 关联规则的条件行（见 ``modules/assets/services/rules.py``）
    # ------------------------------------------------------------------
    #: 条件行里的三个「文本主体」→ 一个能拿来比较的文本表达式。
    #: 标签不走这里：一笔流水有多个标签，没有单一值可比，走 ``EXISTS`` 子查询。
    @staticmethod
    def rule_value_expr(field: str):
        """条件行里某个主体的**文本表达式**（``party`` 交易对象 / ``category`` 分类 /
        ``title`` 标题）。

        · ``title`` = 交易对象名（有则用）否则**分类名** —— 口径**对齐**前端
          ``ui/tx-common.js::txTitle()``。⚠️ 兑币 / 买卖 / **转账**的界面字是各自
          的业务措辞，与这里的「分类名」有已知偏差（见 ``docs/模块/资产管理模块.md``）。
        · ⚠️ 一律 ``coalesce(..., '')`` 兜成空串：「不等于 / 不包含」要能把
          **没有交易对象 / 没有分类**的流水算成命中（它们确实不是那个对象），
          而 SQL 的三值逻辑会让 NULL 参与的比较整体变成 NULL —— 那些行会被静默
          漏掉，用户看到的现象是「规则没生效」。
        """
        if field == "party":
            sub = (
                select(Party.name)
                .where(Party.id == Transaction.party_id)
                .correlate(Transaction)
                .scalar_subquery()
            )
            return func.coalesce(sub, "")
        if field == "category":
            sub = (
                select(Account.name)
                .where(Account.id == Transaction.category)
                .correlate(Transaction)
                .scalar_subquery()
            )
            return func.coalesce(sub, "")
        party_name = (
            select(Party.name)
            .where(Party.id == Transaction.party_id)
            .correlate(Transaction)
            .scalar_subquery()
        )
        cat_name = (
            select(Account.name)
            .where(Account.id == Transaction.category)
            .correlate(Transaction)
            .scalar_subquery()
        )
        return func.coalesce(party_name, cat_name, "")

    def rule_condition_filters(self, conditions: Sequence[Any], logic: str = "all") -> list[Any]:
        """把规则的条件行翻译成过滤表达式列表（``all`` = AND / ``any`` = OR）。

        与 ``build_filters`` 的分工：那条路服务「流水页搜索 / 批量操作」，参数是
        固定的一组扁平字段；这条路服务「关联规则」，参数是「主体 · 操作符 · 值」
        的行列表 —— 四个操作符在 SQL 上是四种写法，所以收在 repository 里，
        规则服务层不必碰查询（``repos`` 之外不写 SQL）。

        ⚠️ 条件是**空**的时候返回 ``[false()]`` 而不是 ``[]``：调用方拿到空 filters
        就等于「没有 WHERE」= **命中全表**。一条条件是空的规则把全部流水关联到
        资产上是事故，这里兜住，服务层的校验是第二道。
        """
        exprs = [e for e in (self._rule_condition_expr(c) for c in (conditions or [])) if e is not None]
        if not exprs:
            return [false()]
        return [or_(*exprs)] if logic == "any" else [and_(*exprs)]

    @staticmethod
    def _rule_condition_expr(cond: Any):
        """一行条件 → SQLAlchemy 表达式；主体 / 值不合法时返回 ``None``（调用方丢弃）。"""
        if not isinstance(cond, dict):
            return None
        field = str(cond.get("field") or "")
        op = str(cond.get("op") or "contains")
        value = str(cond.get("value") or "").strip()
        if not value:
            return None
        low = value.lower()

        # 标签：EXISTS(transaction_tags) —— 含 / 不含
        if field == "tag":
            sub = (
                select(transaction_tags.c.transaction_id)
                .where(transaction_tags.c.tag_id == value)
                .distinct()
            )
            hit = Transaction.id.in_(sub)
            return ~hit if op in ("ne", "not_contains") else hit

        # 分类：界面「等于」选的是**科目 id**，手输的是**名字** —— 两种都翻成 id 集合。
        # （分类名不是唯一键，同名科目可能有多个，所以按名字比的是集合。）
        if field == "category":
            col = func.coalesce(Transaction.category, "")
            if op in ("eq", "ne"):
                ids = select(Account.id).where(or_(Account.id == value, func.lower(Account.name) == low))
                hit = col.in_(ids)
                return ~hit if op == "ne" else hit
            ids = select(Account.id).where(func.lower(Account.name).like(f"%{low}%"))
            hit = col.in_(ids)
            return ~hit if op == "not_contains" else hit

        if field not in ("title", "party"):
            return None

        expr = func.lower(TransactionRepository.rule_value_expr(field))
        if op == "eq":
            return expr == low
        if op == "ne":
            # ⚠️ coalesce 兜过空串，所以「没有交易对象」的行在这里算**命中**
            return expr != low
        if op == "not_contains":
            return ~expr.like(f"%{low}%")
        return expr.like(f"%{low}%")

    def query(
        self,
        *,
        filters: Sequence[Any],
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[Transaction]:
        order = [Transaction.date.desc(), Transaction.id.desc()]
        return self.list(filters=filters, order_by=order, limit=limit, offset=offset)

    def by_account(self, account_id: str, up_to: dt.date | None = None) -> list[Transaction]:
        idx = Transaction
        filters = [or_(idx.account_id == account_id, idx.to_account_id == account_id)]
        if up_to:
            filters.append(idx.date <= up_to)
        return self.list(filters=filters, order_by=[idx.date.asc(), idx.id.asc()])

    def by_installment(self, installment_id: str,
                       *, include_deleted: bool = False) -> list[Transaction]:
        return self.list(
            filters=[Transaction.installment_id == installment_id],
            order_by=[Transaction.date.asc()],
            include_deleted=include_deleted,
        )


    # ------------------------------------------------------------------
    # 回收站：软删除 / 恢复 / 彻底删除
    # ------------------------------------------------------------------
    def soft_delete(self, ids: Sequence[str], at: dt.datetime | None = None) -> int:
        """把流水移入回收站（置 ``deleted_at``）。已在回收站的不重复处理。"""
        ids = list(dict.fromkeys(i for i in ids if i))
        if not ids:
            return 0
        at = at or dt.datetime.now()
        result = self.session.execute(
            update(Transaction)
            .where(Transaction.id.in_(ids), Transaction.deleted_at.is_(None))
            .values(deleted_at=at, updated_at=at)
            .execution_options(synchronize_session=False)
        )
        # 批量 UPDATE 绕过了 ORM，内存里的对象仍是旧值 —— 必须失效，
        # 否则同一请求内后续读到的是过期属性（静默错值）。
        self.session.expire_all()
        self.session.flush()
        return int(result.rowcount or 0)

    def restore(self, ids: Sequence[str]) -> int:
        """从回收站恢复流水。"""
        ids = list(dict.fromkeys(i for i in ids if i))
        if not ids:
            return 0
        result = self.session.execute(
            update(Transaction)
            .where(Transaction.id.in_(ids), Transaction.deleted_at.is_not(None))
            .values(deleted_at=None, updated_at=dt.datetime.now())
            .execution_options(synchronize_session=False)
        )
        self.session.expire_all()
        self.session.flush()
        return int(result.rowcount or 0)

    def purge(self, ids: Sequence[str]) -> int:
        """彻底删除（不可恢复）。只允许删回收站里的行，避免误删正常流水。"""
        ids = list(dict.fromkeys(i for i in ids if i))
        if not ids:
            return 0
        target = select(Transaction.id).where(
            Transaction.id.in_(ids), Transaction.deleted_at.is_not(None)
        )
        # 关联表没有数据库级联保证，显式清理，保证两种数据库行为一致
        self.session.execute(
            delete(transaction_tags).where(
                transaction_tags.c.transaction_id.in_(target)
            )
        )
        return self.delete_where(Transaction.id.in_(target), include_deleted=True)

    def purge_trash(self) -> int:
        """清空回收站。"""
        target = select(Transaction.id).where(Transaction.deleted_at.is_not(None))
        self.session.execute(
            delete(transaction_tags).where(
                transaction_tags.c.transaction_id.in_(target)
            )
        )
        return self.delete_where(Transaction.deleted_at.is_not(None), include_deleted=True)

    def trashed(
        self,
        *,
        keyword: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[Transaction]:
        """回收站列表：只含已软删除的流水，按删除时间倒序。"""
        return self.list(
            filters=[
                Transaction.deleted_at.is_not(None),
                *self.build_filters(keyword=keyword),
            ],
            order_by=[Transaction.deleted_at.desc(), Transaction.id.desc()],
            limit=limit,
            offset=offset,
            include_deleted=True,
        )

    def trashed_count(self, *, keyword: str | None = None) -> int:
        return self.count(
            filters=[
                Transaction.deleted_at.is_not(None),
                *self.build_filters(keyword=keyword),
            ],
            include_deleted=True,
        )


class VoucherLineRepository(BaseRepository):
    """借贷记账凭证的**分录行**仓储（``type="voucher"`` 流水的子表）。

    查询按 ``ledger_id`` 走基类作用域；``replace_for`` 是凭证写操作的
    唯一出口（整批替换，见 ``modules/enterprise/services/vouchers``）——
    分散在各调用点逐行增删会让「编辑凭证」变成三次写、半途失败留残行。
    """
    model = VoucherLine
    default_order = "line_no"
    default_order_desc = False

    def lines_for(self, transaction_id: str) -> list[VoucherLine]:
        """某张凭证的全部行（按行序）。不筛软删 —— 凭证行没有软删。"""
        return self.list(filters=[VoucherLine.transaction_id == transaction_id])

    def lines_for_many(self, transaction_ids: list[str]) -> dict[str, list[VoucherLine]]:
        """一批流水 → ``{流水 id: [凭证行]}``（列表页一次取全，避免 N+1）。"""
        ids = [t for t in dict.fromkeys(transaction_ids or []) if t]
        if not ids:
            return {}
        rows = self.list(filters=[VoucherLine.transaction_id.in_(ids)])
        grouped: dict[str, list[VoucherLine]] = {}
        for row in rows:
            grouped.setdefault(row.transaction_id, []).append(row)
        for lines in grouped.values():
            lines.sort(key=lambda r: r.line_no)
        return grouped

    def replace_for(self, transaction_id: str, lines: list[dict]) -> None:
        """整批替换某张凭证的行（删除旧行 → 按行序插入新行）。"""
        from sqlalchemy import delete as sa_delete

        self.session.execute(
            sa_delete(VoucherLine).where(VoucherLine.transaction_id == transaction_id)
        )
        for no, data in enumerate(lines, start=1):
            payload = dict(data)
            payload["transaction_id"] = transaction_id
            payload["line_no"] = no
            self.session.add(VoucherLine(**payload))
        self.session.flush()


# ------------------------------------------------------------------
# 对账
# ------------------------------------------------------------------
class ReconciliationRepository(BaseRepository):
    model = Reconciliation
    default_order = "date"
    default_order_desc = True


# ------------------------------------------------------------------
# 分期计划
# ------------------------------------------------------------------
class InstallmentRepository(TaggedRepository):
    model = Installment
    default_order = "start_date"
    default_order_desc = True


class RecurringPlanRepository(TaggedRepository):
    model = RecurringPlan
    default_order = "next_date"
    default_order_desc = False

    def due_plans(self, ref_date: dt.date | None = None) -> list[RecurringPlan]:
        """返回所有 active 且 next_date <= ref_date 的计划。"""
        ref = ref_date or dt.date.today()
        return [
            p for p in self.list()
            if p.status == "active" and p.next_date <= ref
        ]


class IncomeShareRepository(BaseRepository):
    """收入分摊计划仓储。

    不继承 ``TaggedRepository``：分摊计划没有标签（``recurring_plans`` 有，
    因为定期交易是用户自己建的流水，通常要打标签；分摊是系统按合同生成的，
    归类靠「合同负债 / 收入科目」这两个账户字段就够了，再加标签是第二套分类）。
    """

    model = IncomeShare
    #: 按收款日**倒序**：列表页最上面是最近签的合同，这也是用户最常看的。
    default_order = "received_at"
    default_order_desc = True

    def active_plans(self) -> list[IncomeShare]:
        """所有仍在分摊中的计划（``active``）。

        调度器与「哪些计划还需要执行下一期」都问它。
        """
        return [p for p in self.list() if p.status == "active"]


class TodoRepository(BaseRepository):
    """待办任务仓储。手动任务与规则派生任务统一存储。"""

    model = Todo
    default_order = "created_at"
    default_order_desc = True


    def existing_dedup_keys(self, skip_predicate) -> set[str]:
        """已存在的应跳过任务的 dedup_key 集合（用于去重判定）。

        :param skip_predicate: 判断某状态是否应跳过新任务创建的谓词，
            由调用方从 ``domain/task.py::should_skip_dedup`` 传入，
            判据唯一来源在模块 domain 层，仓储层不写死状态字面量。
        """
        return {
            t.dedup_key for t in self.list()
            if t.dedup_key and skip_predicate(t.status)
        }


class NotificationRepository(BaseRepository):
    """站内信通知仓储。"""

    model = Notification
    default_order = "created_at"
    default_order_desc = True

    def unread_count(self) -> int:
        """未读通知数。"""
        return self.count(filters=[Notification.is_read.is_(False)])


class TodoRuleRepository(BaseRepository):
    """待办规则仓储。"""

    model = TodoRule
    default_order = "created_at"
    default_order_desc = True

    def enabled_rules(self) -> list[TodoRule]:
        """所有 enabled=True 的规则，按创建时间排序。"""
        return [r for r in self.list() if r.enabled]


# ------------------------------------------------------------------
# 附件（系统基础设施 · 对象存储）
# ------------------------------------------------------------------
class AttachmentRepository(BaseRepository):
    """附件元数据仓储。

    软删除：``deleted_at IS NULL`` 默认过滤，与 ``TransactionRepository``
    同一模式。多态关联 ``(ref_type, ref_id)`` 不建外键，存在性校验由服务层
    按 ``ref_type`` 分派到对应仓储完成。
    """

    model = Attachment
    default_order = "created_at"
    default_order_desc = True

    def scope(self, *, include_deleted: bool = False) -> list[Any]:
        """默认只返回未删除的附件，叠加 user_id 过滤。"""
        conditions = super().scope(include_deleted=include_deleted)
        if not include_deleted:
            conditions.append(Attachment.deleted_at.is_(None))
        return conditions

    def list_by_ref(self, ref_type: str, ref_id: str) -> list[Attachment]:
        """按业务实体查附件（自动叠加软删除与 user_id 作用域）。"""
        return self.list(
            filters=[Attachment.ref_type == ref_type, Attachment.ref_id == ref_id]
        )

    def find_by_sha256(self, sha256: str) -> Attachment | None:
        """按内容摘要找一条**可复用**的附件（上传去重用）。

        作用域自动叠加（ledger_id 优先、回退 user_id）：去重**只在同一账本 /
        用户内**做，不同用户的相同文件各存各的 —— 物理文件跨用户共享会让
        权限与删除语义纠缠不清，不值得。

        带 ``include_deleted=True`` 是刻意的：软删除只置 ``deleted_at``、
        **不删物理文件**，那份文件仍然好好躺在存储里，新上传完全可以指向它
        （复用后两条记录各自独立地「存在 / 已删」）。反过来若把已删行排除，
        「删了再传同一个文件」会因复用不了而白白多存一份 —— 那正是本次
        优化要省掉的东西。走 ``ix_attachments_user_sha256`` 索引。
        """
        rows = self.list(
            filters=[Attachment.sha256 == sha256],
            include_deleted=True,
            limit=1,
        )
        return rows[0] if rows else None

    def detach_album(self, album_id: str) -> int:
        """把某分组下的附件**整体回落成未分类**（``album_id=NULL``），返回条数。

        删资产分组时调用。**不是删附件** —— 那些文件是真金白银的凭证，
        用户删的只是「这个分组」，不是「这些文件」（同 ``delete_category``
        对资产的取舍：摘掉分类不能让凭证凭空消失）。

        带 ``include_deleted=True`` 是刻意的：已软删的附件行也顺手摘掉分组，
        否则回收站里会留一批指着已不存在分组的行。走 ``album_id`` 索引。
        """
        rows = self.list(
            filters=[Attachment.album_id == album_id],
            include_deleted=True,
        )
        for row in rows:
            row.album_id = None
        return len(rows)

    def get_in_ref(self, ref_type: str, ref_id: str, attachment_id: str) -> Attachment | None:
        """按 ``(ref_type, ref_id, id)`` **三重约束**取附件，越权与错挂都取不到。

        为什么不用 ``get(pk)``：``BaseRepository.get()`` 走 ``session.get()``（主键直查），
        **不叠加** ``scope()`` —— 既绕过 ``user_id`` 隔离，也绕过软删除过滤。
        拿别人的附件 id 打进来会返回别人的数据。走 ``list()`` 就自动带上了隔离与软删。
        """
        rows = self.list(filters=[
            Attachment.id == attachment_id,
            Attachment.ref_type == ref_type,
            Attachment.ref_id == ref_id,
        ])
        return rows[0] if rows else None

    def album_counts(self, album_ids: Sequence[str]) -> dict[str, int]:
        """每个分组下有多少条**未删除**附件（分组列表要显示「合同 (2)」）。

        「哪些附件算数」直接复用 ``self.scope()``（它同时管 user/ledger 隔离与
        软删除），**不在这里重写一遍条件** —— 否则又多一份会漂的判据。

        只查传入的那几个分组（``IN``），不是把整件资产的附件全拉回来在内存里数 ——
        一件房产挂几十个文件是常事，按需聚合更省。
        """
        clean = [i for i in dict.fromkeys(album_ids or []) if i]
        if not clean:
            return {}
        stmt = select(Attachment.album_id, func.count()).select_from(Attachment)
        for expr in self.scope():
            stmt = stmt.where(expr)
        rows = self.session.execute(
            stmt.where(Attachment.album_id.in_(clean)).group_by(Attachment.album_id)
        ).all()
        return {aid: int(cnt) for aid, cnt in rows if aid}


# ------------------------------------------------------------------
# 会计分录（复式记账）
# ------------------------------------------------------------------
#: 凭证排序用的「单据时间」= 对应流水的 ``created_at``；没有对应流水的
#: （期初 / 结转 / 对账）取哨兵值，排在当天最后。
#:
#: 🚨 **凭证的排序键绝不能落在 ``journal_entries.id`` 上。** 分录是全量重建的
#: （``clear_lines`` 删表后重插），``new_id`` 的随机段在前 ⇒ 每次重建同一天几张凭证
#: 的相对顺序都会随机颠倒 —— 表现是「改一笔流水之后，9 月 10 号那两张凭证的
#: 凭证号互换、列表也重新洗牌」。这与 ``domain/cost_basis._order_key`` 是同一条纪律：
#: 顺序必须取自**不随重建而变**的单据字段（``date → created_at → id``）。
_SOURCE_CREATED_AT = func.coalesce(Transaction.created_at, dt.datetime(9999, 12, 31))


class JournalRepository(BaseRepository):
    model = JournalEntry
    default_order = "date"
    default_order_desc = False

    def clear_lines(self) -> None:
        """清空**当前作用域**的分录行与凭证头（重建分录前调用）。

        🚨 **判据必须是账本，不能是 user_id。** 一个用户可以有多本账本，而
        ``rebuild_journal`` 是「清空后全量重插」：按 ``user_id`` 删的话，
        在第二本账本里记一笔流水就会把**第一本账本的全部凭证**删掉再按第二本重插
        —— 第一本账的余额、试算平衡、结转全部静默归零，而用户只是切换了账本。

        作用域条件**逐字照抄** :meth:`BaseRepository.scope` 的优先级
        （``ledger_id > user_id``），但必须**分别绑到 ``JournalEntry`` 与
        ``JournalLine`` 上** —— 拿 ``self.scope()``（绑在 ``JournalEntry`` 上）
        去 ``delete(JournalLine)`` 会生成跨表的 ``WHERE``，删不到任何行。

        行还有一条兜底：``ledger_id IS NULL`` 且 ``user_id`` 是我的历史行
        （``ledger_id`` 列是账本化时才加的，老行没有），它们不属于任何一本账本，
        只能在默认账本重建时顺手回收，否则会越叠越多。

        🚨 **没有任何作用域时直接拒绝，绝不「删全表」。** 这一分支曾经是
        ``delete(JournalLine)`` + ``delete(JournalEntry)`` 无 ``WHERE`` —— 也就是
        删掉**所有用户所有账本**的凭证。它唯一的触发条件是 ``ledger_id`` 与
        ``user_id`` **同时为空**，而 ``rebuild_journal`` 是「清空后全量重插」，
        真跑起来的结果是：重建到一半在别的地方失败 ⇒ 整笔回滚（数据侥幸没坏），
        那一瞬间的账本完整性其实是**靠一个崩溃在兜底**。2026-10-15 实测确认过
        这条链路（定期交易 job 用裸 ``Repositories(session)`` 执行 ⇒ 走到这里）。
        所以现在改成抛错：跨账本的调度器请用
        ``Repositories.for_ledger(entity.ledger_id)`` 逐个投作用域。
        """
        if self.ledger_id:
            entry_scope = [JournalEntry.ledger_id == self.ledger_id]
            line_scope = [JournalLine.ledger_id == self.ledger_id]
        elif self.user_id:
            entry_scope = [JournalEntry.user_id == self.user_id]
            line_scope = [JournalLine.user_id == self.user_id]
        else:
            entry_scope = line_scope = []

        if not entry_scope:
            raise RepositoryError(
                "拒绝清空分录：仓储的 ledger_id 与 user_id 都为空，"
                "这会删掉所有用户所有账本的凭证。"
                "跨账本调用方请用 Repositories.for_ledger(实体.ledger_id) 投作用域。",
                500,
            )

        mine_entries = select(JournalEntry.id).where(*entry_scope)
        line_filters = [*line_scope, JournalLine.entry_id.in_(mine_entries)]
        #: 历史行（``ledger_id`` 列是账本化时才加的）不属于任何一本账本，只能在
        #: **知道「我是谁」**的时候顺手回收。``self.user_id`` 为空说明这是系统路径，
        #: 此时 ``user_id == None`` 会翻成 ``IS NULL``、把全局孤行也扫进来 ——
        #: 那等于「重建一本账本，顺手删了别人的垃圾」，所以这条兜底必须带条件。
        if self.ledger_id and self.user_id:
            line_filters.append(and_(JournalLine.ledger_id.is_(None),
                                     JournalLine.user_id == self.user_id))
        self.session.execute(delete(JournalLine).where(or_(*line_filters)))
        self.session.execute(delete(JournalEntry).where(*entry_scope))
        self.session.flush()

    def _scope_columns(self, model):
        """把作用域条件绑到指定模型上（``clear_lines`` 的判据，供区间删除复用）。"""
        if self.ledger_id:
            return [model.ledger_id == self.ledger_id]
        if self.user_id:
            return [model.user_id == self.user_id]
        raise RepositoryError(
            "拒绝按区间删除分录：仓储的 ledger_id 与 user_id 都为空，"
            "这会删掉所有用户所有账本的凭证。"
            "跨账本调用方请用 Repositories.for_ledger(实体.ledger_id) 投作用域。",
            500,
        )

    def delete_period_range(self, date_from: dt.date, date_to: dt.date) -> int:
        """删除日期落在 ``[date_from, date_to]`` 内的凭证头与分录行。

        增量重算只重写**受影响区间**的派生行，区间之外的凭证必须一个字节都不动 ——
        这是「历史没有被这次重算意外改写」的直接保证（缝不变量 ②）。
        作用域判据与 :meth:`clear_lines` 逐字一致（``ledger_id > user_id``，
        并要求作用域存在），另附与它同源的历史空作用域行兜底。
        """
        head_scope = self._scope_columns(JournalEntry)
        line_scope = self._scope_columns(JournalLine)
        in_range = [JournalEntry.date >= date_from, JournalEntry.date <= date_to]
        heads = select(JournalEntry.id).where(*head_scope, *in_range)
        # 🚨 这里必须是 ``and_``（区间删除要删「本作用域 **且** 落在区间内」的行）。
        # 抄 ``clear_lines`` 的 ``or_`` 会把条件松成「本作用域的全部行」 ——
        # 结果是区间外的**分录行被清空、凭证头却留着**：余额静默归零、凭证页出现
        # 一排空凭证，而接口 200、不报错。删除条件比删除动作危险得多。
        deletes = [and_(*line_scope, JournalLine.entry_id.in_(heads))]
        if self.ledger_id and self.user_id:
            # 账本化之前的行 ``ledger_id`` 为空，只能在默认账本重建时顺手回收
            legacy_heads = select(JournalEntry.id).where(
                JournalEntry.ledger_id.is_(None),
                JournalEntry.user_id == self.user_id,
                *in_range,
            )
            deletes.append(and_(JournalLine.ledger_id.is_(None),
                                JournalLine.user_id == self.user_id,
                                JournalLine.entry_id.in_(legacy_heads)))
        self.session.execute(delete(JournalLine).where(or_(*deletes)))
        result = self.session.execute(delete(JournalEntry).where(*head_scope, *in_range))
        self.session.flush()
        return int(result.rowcount or 0)

    def range_digest(self, date_from: dt.date, date_to: dt.date, *, inside: bool) -> str:
        """区间内 / 区间外全部凭证行的内容摘要（缝不变量 ②③ 的比对证据）。

        摘要只取**业务字段**（科目 / 方向 / 币种 / 金额 / 汇率 / 分类 / 日期 / 来源），
        刻意不含 ``id`` —— 重建会生成新的随机主键，把 id 算进去就永远对不上，
        而我们要证明的恰恰是「内容没变」。
        """
        stmt = (
            select(
                JournalEntry.date, JournalEntry.source_type, JournalEntry.source_id,
                JournalLine.account_id, JournalLine.direction, JournalLine.currency,
                JournalLine.amount_minor, JournalLine.base_amount_minor,
                JournalLine.rate_micro, JournalLine.category,
            )
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        )
        for column in (JournalEntry, JournalLine):
            if self.ledger_id:
                stmt = stmt.where(column.ledger_id == self.ledger_id)
            elif self.user_id:
                stmt = stmt.where(column.user_id == self.user_id)
        if inside:
            stmt = stmt.where(JournalEntry.date >= date_from, JournalEntry.date <= date_to)
        else:
            stmt = stmt.where(or_(JournalEntry.date < date_from, JournalEntry.date > date_to))
            # 期初建账凭证的日期是哨兵值（1970-01-01），**不属于任何会计期间**：
            # 它只在「从首期重建」时生成一次，把它算进「区间外」会让首次重建
            # 必然报「区间外被改动了」——那是误报。真正的「区间外」是更早的真实期间。
            stmt = stmt.where(JournalEntry.source_type != "initial")
        rows = [
            (str(day), str(source_type), str(source_id), str(account_id), str(direction),
             str(currency), int(amount or 0), int(base or 0), int(rate or 0), str(category))
            for day, source_type, source_id, account_id, direction, currency,
                amount, base, rate, category in self.session.execute(stmt)
        ]
        payload = json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def lines_by_account(
        self,
        account_id: str,
        *,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        exclude_source_type: str | None = None,
    ) -> list[tuple[dt.date, str | None, int]]:
        """按科目读取分录行：``(凭证日期, 来源单据 id, 本位币金额)``。

        ``base_amount_minor`` 带符号（借正贷负）。这是项目里「读分录」的第一个入口：
        汇兑损益、将来的试算平衡 / 损益表都从这里取数。

        :param exclude_source_type: 排除某类来源的凭证。**按科目区间取数时必须**
            排除 ``closing``（月末结转损益）—— 那类凭证的作用是把损益科目对冲成 0，
            混进来会把结转当成本期损益（汇兑损益就会在结账后突然变成 0）。
        """
        stmt = (
            select(JournalEntry.date, JournalEntry.source_id, JournalLine.base_amount_minor)
            .join(JournalLine, JournalLine.entry_id == JournalEntry.id)
            .where(JournalLine.account_id == account_id)
        )
        if date_from is not None:
            stmt = stmt.where(JournalEntry.date >= date_from)
        if date_to is not None:
            stmt = stmt.where(JournalEntry.date <= date_to)
        if exclude_source_type is not None:
            stmt = stmt.where(JournalEntry.source_type != exclude_source_type)
        stmt = stmt.order_by(JournalEntry.date.asc(), JournalEntry.source_id.asc())
        return [tuple(row) for row in self.session.execute(stmt)]

    def lines_with_account(
        self,
        *,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
    ) -> list[tuple[str, int]]:
        """全部分录行的 ``(科目 id, 本位币金额)``，金额带符号（借正贷负）。

        供试算平衡与「由分录反推科目余额」使用 —— 与 :meth:`lines_by_account`
        的区别是它一次取全部科目，避免按科目 N+1 查询。

        🚨 必须叠加账本作用域（``ledger_id > user_id``，与 :meth:`clear_lines`
        同一判据）：调用方 ``trial_balance`` / ``account_balances_minor`` 用
        ``accounts.list()``（已按账本隔离）把 id 映射成科目名，漏了这层过滤
        就会把**其他账本**的分录也取出来，那些科目 id 在当前账本找不到 ⇒
        试算平衡表里整列显示成裸 id。
        """
        stmt = select(JournalLine.account_id, JournalLine.base_amount_minor)
        if self.ledger_id:
            stmt = stmt.where(JournalLine.ledger_id == self.ledger_id)
        elif self.user_id:
            stmt = stmt.where(JournalLine.user_id == self.user_id)
        if date_from is not None or date_to is not None:
            stmt = stmt.join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            if date_from is not None:
                stmt = stmt.where(JournalEntry.date >= date_from)
            if date_to is not None:
                stmt = stmt.where(JournalEntry.date <= date_to)
        return [tuple(row) for row in self.session.execute(stmt)]

    def ordered_heads(self) -> list[tuple[str, dt.date, str]]:
        """全部凭证头的 ``(id, date, source_type)``，按「日期 → 单据创建时间 → 单据 id」**升序**。

        供凭证号编号使用。这里**扫全表而不是只扫当前页**：凭证号必须由凭证在
        全账中的位置决定，否则同一张凭证在「本月」和「全部」两个区间会拿到
        两个不同的号。只取 3 个列，全表扫描的代价可以忽略。

        排序键取自 :data:`_SOURCE_CREATED_AT`（要 join 回流水才拿得到），
        **不能落在凭证 id 上** —— 那是每次重建都会变的随机串。
        """
        stmt = (
            select(JournalEntry.id, JournalEntry.date, JournalEntry.source_type)
            .select_from(JournalEntry)
            .outerjoin(Transaction, Transaction.id == JournalEntry.source_id)
            .order_by(
                JournalEntry.date.asc(),
                _SOURCE_CREATED_AT.asc(),
                JournalEntry.source_id.asc(),
            )
        )
        return [tuple(row) for row in self.session.execute(stmt)]

    def count_entries(
        self,
        *,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        q: str | None = None,
        source_type: str | None = None,
        account_id: str | None = None,
    ) -> int:
        """筛选后的凭证总数（用于分页计算 totalPages）。"""
        stmt = select(func.count(JournalEntry.id.distinct())).select_from(JournalEntry)
        if self.ledger_id:
            stmt = stmt.where(JournalEntry.ledger_id == self.ledger_id)
        elif self.user_id:
            stmt = stmt.where(JournalEntry.user_id == self.user_id)
        if date_from is not None:
            stmt = stmt.where(JournalEntry.date >= date_from)
        if date_to is not None:
            stmt = stmt.where(JournalEntry.date <= date_to)
        if q:
            stmt = stmt.where(JournalEntry.description.ilike(f"%{_escape_like(q)}%"))
        if source_type:
            stmt = stmt.where(JournalEntry.source_type == source_type)
        if account_id:
            stmt = stmt.where(
                JournalEntry.id.in_(
                    select(JournalLine.entry_id).where(JournalLine.account_id == account_id)
                )
            )
        return int(self.session.execute(stmt).scalar() or 0)

    def entries_with_lines(
        self,
        *,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        q: str | None = None,
        source_type: str | None = None,
        account_id: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[tuple[tuple, list[tuple]]]:
        """凭证（含分录行），按日期**倒序**；``[(entry_row, [line_row, ...]), ...]``。

        ``entry_row`` = ``(id, date, source_type, source_id, description)``；
        ``line_row``  = ``(account_id, direction, currency, amount_minor,
        base_amount_minor, rate_micro, category)``。
        先取凭证 id 再取行，避免 join + limit 把同一张凭证截断。

        支持按摘要关键词 ``q``（模糊匹配）、来源类型 ``source_type``、
        科目 ``account_id``（凭证含该科目即命中）筛选，以及 ``offset`` 分页。

        两种顺序都由**单据字段**决定，理由见 :data:`_SOURCE_CREATED_AT`：
        同一天的凭证按单据创建时间倒序、凭证内的行按「借在前贷在后、同向按科目」，
        否则每重建一次分录，列表就重新洗一次牌。
        """
        stmt = (
            select(
                JournalEntry.id,
                JournalEntry.date,
                JournalEntry.source_type,
                JournalEntry.source_id,
                JournalEntry.description,
            )
            .select_from(JournalEntry)
            .outerjoin(Transaction, Transaction.id == JournalEntry.source_id)
        )
        if self.ledger_id:
            stmt = stmt.where(JournalEntry.ledger_id == self.ledger_id)
        elif self.user_id:
            stmt = stmt.where(JournalEntry.user_id == self.user_id)
        if date_from is not None:
            stmt = stmt.where(JournalEntry.date >= date_from)
        if date_to is not None:
            stmt = stmt.where(JournalEntry.date <= date_to)
        if q:
            stmt = stmt.where(JournalEntry.description.ilike(f"%{_escape_like(q)}%"))
        if source_type:
            stmt = stmt.where(JournalEntry.source_type == source_type)
        if account_id:
            stmt = stmt.where(
                JournalEntry.id.in_(
                    select(JournalLine.entry_id).where(JournalLine.account_id == account_id)
                )
            )
        stmt = stmt.order_by(
            JournalEntry.date.desc(),
            _SOURCE_CREATED_AT.desc(),
            JournalEntry.source_id.desc(),
        )
        if limit:
            stmt = stmt.limit(limit)
        if offset:
            stmt = stmt.offset(offset)

        heads = [tuple(row) for row in self.session.execute(stmt)]
        if not heads:
            return []

        ids = [head[0] for head in heads]
        line_stmt = (
            select(
                JournalLine.entry_id,
                JournalLine.account_id,
                JournalLine.direction,
                JournalLine.currency,
                JournalLine.amount_minor,
                JournalLine.base_amount_minor,
                JournalLine.rate_micro,
                JournalLine.category,
            )
            .where(JournalLine.entry_id.in_(ids))
            .order_by(
                JournalLine.entry_id.asc(),
                case((JournalLine.direction == "debit", 0), else_=1),
                JournalLine.account_id.asc(),
            )
        )
        grouped: dict[str, list[tuple]] = {}
        for row in self.session.execute(line_stmt):
            grouped.setdefault(row[0], []).append(tuple(row[1:]))
        return [(head, grouped.get(head[0], [])) for head in heads]


# ------------------------------------------------------------------
# 月末结账（期间封存）
# ------------------------------------------------------------------
class PeriodClosingRepository(BaseRepository):
    model = PeriodClosing
    #: 主键就是期间字符串（``YYYY-MM``），天然按时间排序
    pk_field = "period"
    default_order = "period"

    def get(self, pk: Any) -> PeriodClosing | None:
        """复合主键 (period, user_id)：按 period + scope 查找。"""
        if pk is None:
            return None
        return self.find_one(period=pk)

    def periods(self) -> list[str]:
        """已结账期间的升序列表。"""
        return [row.period for row in self.list()]

    def is_closed(self, period: str) -> bool:
        return self.get(period) is not None

    def by_period(self, period: str) -> PeriodClosing | None:
        return self.get(period)


# ------------------------------------------------------------------
# 增量重算的边界快照
# ------------------------------------------------------------------
class RecomputeCheckpointRepository(BaseRepository):
    """边界快照的唯一读写入口（声明账本 + 用户双重隔离）。

    快照是**派生缓存**：读不到 / 失效就回退更早的有效快照，再不行就整体 ``GLOBAL``。
    因此这里的任何一次查询失败都不该是致命的 —— 调用方（``services.recompute``）
    负责把「没有可用快照」翻译成 ``checkpoint_invalid`` 的全量重算。
    """

    model = RecomputeCheckpoint
    pk_field = "id"
    #: 账本数据表：按 ledger_id 隔离（priority）并保留 user_id 行级隔离
    user_scoped = True
    ledger_scoped = True
    default_order = "period"

    def get_period(self, period: str) -> RecomputeCheckpoint | None:
        return self.find_one(period=period)

    def latest_at_or_before(self, period: str) -> RecomputeCheckpoint | None:
        """取期间 ≤ ``period`` 的最近一条快照（主键前缀扫描，期间数是账本月份数量级）。"""
        rows = self.list(
            filters=[RecomputeCheckpoint.period <= period],
            order_by=[RecomputeCheckpoint.period.desc()],
            limit=1,
        )
        return rows[0] if rows else None

    def upsert(
        self,
        period: str,
        *,
        alg_version: int,
        fingerprint: str,
        watermark: str,
        payload: str,
    ) -> RecomputeCheckpoint:
        data = {
            "alg_version": int(alg_version),
            "fingerprint": fingerprint,
            "watermark": watermark,
            "payload": payload,
        }
        row = self.get_period(period)
        if row is not None:
            return self.update(row, data)
        return self.create({"period": period, **data})

    def delete_from(self, period: str) -> int:
        """删除期间 ≥ ``period`` 的快照（重算区间内的快照一律重建）。"""
        return self.delete_where(RecomputeCheckpoint.period >= period)

    def delete_all(self) -> int:
        """删除本作用域**全部**快照（全局口径变更后重建）。"""
        return self.clear()


# ------------------------------------------------------------------
# 每日汇率中间价
# ------------------------------------------------------------------
class FxRateRepository(BaseRepository):
    model = FxRate
    default_order = "date"
    default_order_desc = True
    user_scoped = False
    ledger_scoped = False

    def for_currency(self, currency: str, *, before: dt.date | None = None) -> list[FxRate]:
        filters = [FxRate.currency == currency]
        if before:
            filters.append(FxRate.date <= before)
        return self.list(filters=filters)

    def latest(self, currency: str, *, before: dt.date | None = None) -> FxRate | None:
        rows = self.for_currency(currency, before=before)
        return rows[0] if rows else None

    def upsert_rate(self, currency: str, date: dt.date, rate_micro: int) -> FxRate:
        existing = self.find_one(currency=currency, date=date)
        if existing is not None:
            existing.rate_micro = rate_micro
            self.session.flush()
            return existing
        return self.create({"currency": currency, "date": date, "rate_micro": rate_micro})


# ------------------------------------------------------------------
# 账本与账本成员
# ------------------------------------------------------------------
class LedgerRepository(BaseRepository):
    """账本仓储。

    Ledger 本身是账本表，不按 ``ledger_id`` / ``user_id`` 隔离
    （它就是隔离边界的载体）。查询通过 ``owner_user_id`` 或
    ``LedgerMember`` 关联手动传 filters。
    """

    model = Ledger
    default_order = "created_at"
    user_scoped = False
    ledger_scoped = False

    def lock_for_closing(self, ledger_id: str) -> Ledger:
        """在结账 / 反结账期间锁住账本行（架构 §13.9 / §13.11）。

        PostgreSQL 用 ``SELECT … FOR UPDATE``；SQLite 用一次同值 UPDATE 取得
        写锁（WAL 下同值 UPDATE 仍会拿 RESERVED 锁，且不改变任何数据）。
        锁只在这一层做方言适配，service 不感知数据库类型。
        """
        ledger = self.session.get(Ledger, ledger_id)
        if ledger is None:
            raise NotFound("账本不存在")
        if self.db.backend.name == "sqlite":
            self.session.execute(
                update(Ledger).where(Ledger.id == ledger_id)
                .values(is_active=Ledger.is_active)
            )
        else:
            self.session.execute(
                select(Ledger.id).where(Ledger.id == ledger_id).with_for_update()
            ).scalar_one()
        return ledger


class LedgerMemberRepository(BaseRepository):
    """账本成员仓储。

    不按 ``ledger_id`` / ``user_id`` 隔离，查询时手动传 filters。
    """

    model = LedgerMember
    user_scoped = False
    ledger_scoped = False

    def role_of(self, ledger_id: str, user_id: str | None) -> str | None:
        """当前用户在账本中的角色（唯一读出口；owner 短路）。"""
        if not ledger_id or not user_id:
            return None
        ledger = self.session.get(Ledger, ledger_id)
        if ledger is None:
            return None
        if ledger.owner_user_id == user_id:
            return "owner"
        member = self.session.execute(
            select(LedgerMember).where(
                LedgerMember.ledger_id == ledger_id,
                LedgerMember.user_id == user_id,
            )
        ).scalar_one_or_none()
        return member.role if member else None


class OperationLogRepository(BaseRepository):
    """操作日志仓储（审计）。

    🚨 **本类是全项目唯一一个「查询钩子不直接复用 ``scope()``」的仓储**，
    所以先把理由摆在这里，免得后来人以为是漏写：

    接口支持三种观察范围（``services/audit.py::SCOPES``）。🚨 **日志页只用缺省的
    ``ledger``** —— 那一页只认当前账本，``mine`` / ``all`` 是留给 ``?scope=``
    直连排查的**接口能力**（2026-10-15 收敛，见 `docs/核心/操作日志.md` §六）：

    ==========  ==========================================  ==============================
    范围        过滤                                        对应用户的真实意图
    ==========  ==========================================  ==============================
    ``mine``    只看自己（``user_id``，**不管账本**）        「我干过什么」（跨账本）
    ``ledger``  看本账本全部成员（``ledger_id``）            「这本账上发生过什么」（**缺省**）
    ``all``     跨账本（仅管理员）                           「这台机器上发生过什么」
    ==========  ==========================================  ==============================

    ``scope()`` 的优先级是 ``ledger_id > user_id``（见 ``base.py``），**一条查询
    只能落在一个维度上**，而且它总是优先按账本 —— 于是：
      * ``mine`` 想看「我自己在**所有**账本里的操作」时会被强行收窄到当前账本；
      * ``all`` 会被强行收窄到当前账本（管理员根本看不到跨账本）。

    所以 :meth:`query` 自己组装条件（缺省的 ``ledger`` 恰好就等于 ``scope()`` 的行为，
    但三档必须共用同一份实现 —— 拆开写，就一定会有一天只改了其中一份）。
    **安全性没有被让掉**：``viewer_user_id`` /
    ``viewer_ledger_id`` 由路由层从**令牌**取，不来自查询串
    （``routers/audit.py`` 里没有任何一个「账本 id」参数）；``all`` 那道闸
    在服务层用 ``is_admin`` 判，不是靠这里自觉。

    另：本类**不覆写 ``get()``**。基类 ``get()`` 走 ``session.get()`` 不叠加
    ``scope()``，对日志的后果只是「用 id 直查能读到别的账本的日志」——
    但本仓储**没有任何调用方**按 id 直查（路由只有列表与概览两个只读端点），
    与其覆写一个永不执行的分支，不如在这里写明「出现第三个端点时要重新评估」。
    """

    model = OperationLog
    #: 作用域标记保持 True：基类的 list() / count() / create() 若被误用，
    #: 仍会按「账本优先、回退用户」过滤，而不是静默返回全库日志。
    user_scoped = True
    ledger_scoped = True
    default_order = "-created_at"

    def query(
        self,
        *,
        viewer_user_id: str | None,
        viewer_ledger_id: str | None,
        scope: str = "ledger",
        user_id: str | None = None,
        actions: Sequence[str] | None = None,
        target_types: Sequence[str] | None = None,
        target_id: str | None = None,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        keyword: str | None = None,
        page: int = 0,
        size: int = 50,
    ) -> tuple[list[OperationLog], int]:
        """分页取日志，返回 ``(本页行, 命中总数)``。"""

        def base_conditions() -> list[Any]:
            conds: list[Any] = []
            if scope == "mine":
                # 「我干过什么」——只看人，不看账本。viewer_user_id 为空（无令牌）
                # 时给一个恒假条件，绝不退化成「不过滤」。
                conds.append(OperationLog.user_id == viewer_user_id if viewer_user_id
                             else false())
            elif scope == "all":
                pass                      # 跨账本：由路由层用 is_admin 把关
            else:                         # ledger（缺省）
                conds.append(OperationLog.ledger_id == viewer_ledger_id
                             if viewer_ledger_id else false())
            return conds

        conds = base_conditions()
        # 「按人筛」是**叠加**在范围之上的，不是替代它：
        # 在 all 范围里选某个人 = 「他在这台机器上做过什么」。
        if user_id:
            conds.append(OperationLog.user_id == user_id)
        if actions:
            conds.append(OperationLog.action.in_(list(actions)))
        if target_types:
            conds.append(OperationLog.target_type.in_(list(target_types)))
        if target_id:
            conds.append(OperationLog.target_id == target_id)
        if date_from:
            conds.append(OperationLog.created_at >= dt.datetime.combine(date_from, dt.time.min))
        if date_to:
            # 含当天：上界取次日 0 点（而不是 23:59:59，免得漏掉那一秒里的记录）
            conds.append(OperationLog.created_at < dt.datetime.combine(date_to, dt.time.min)
                         + dt.timedelta(days=1))
        if keyword:
            like = f"%{_escape_like(keyword)}%"
            conds.append(or_(OperationLog.summary.like(like, escape="\\"),
                             OperationLog.path.like(like, escape="\\"),
                             OperationLog.target_id.like(like, escape="\\")))

        total = int(self.session.execute(
            select(func.count()).select_from(OperationLog).where(*conds)
        ).scalar_one() or 0)
        if total == 0:
            return [], 0
        rows = list(self.session.execute(
            select(OperationLog).where(*conds)
            .order_by(OperationLog.created_at.desc(), OperationLog.id.desc())
            .offset(max(0, page) * size).limit(size)
        ).scalars())
        return rows, total

    def group_counts(
        self,
        column: Any,
        *,
        viewer_user_id: str | None,
        viewer_ledger_id: str | None,
        scope: str = "ledger",
        limit: int = 50,
    ) -> list[tuple[Any, int]]:
        """按某一列分组计数（操作人 / 动作 / 资源类型三个下拉共用这一份实现）。

        抽成一个方法而不是写三份几乎一样的 `_stats()`：三份里的范围条件
        （``mine`` / ``ledger`` / ``all``）必须**逐字一致**，抄三遍就一定会
        有一天只改了其中一份 —— 那种不一致的表现是「筛选下拉里少了一项」，
        不报错、不白屏，最难发现。
        """
        conds: list[Any] = []
        if scope == "mine":
            conds.append(OperationLog.user_id == viewer_user_id if viewer_user_id else false())
        elif scope == "all":
            pass
        else:
            conds.append(OperationLog.ledger_id == viewer_ledger_id
                         if viewer_ledger_id else false())
        rows = self.session.execute(
            select(column, func.count()).where(*conds)
            .group_by(column).order_by(func.count().desc()).limit(limit)
        ).all()
        return [(r[0], int(r[1])) for r in rows]

    def count_in_scope(self, *, viewer_user_id: str | None, viewer_ledger_id: str | None,
                       scope: str, since: dt.datetime | None = None) -> int:
        """范围内总条数（``since`` 非空时只数该时刻之后的 —— 「今日」那一格用它）。"""
        conds: list[Any] = []
        if scope == "mine":
            conds.append(OperationLog.user_id == viewer_user_id if viewer_user_id else false())
        elif scope == "all":
            pass
        else:
            conds.append(OperationLog.ledger_id == viewer_ledger_id
                         if viewer_ledger_id else false())
        if since is not None:
            conds.append(OperationLog.created_at >= since)
        return int(self.session.execute(
            select(func.count()).select_from(OperationLog).where(*conds)
        ).scalar_one() or 0)


# ------------------------------------------------------------------
# 电子衣柜（wardrobe 模块）
# ------------------------------------------------------------------
#: 衣柜自己的三套仓储（类型目录 / 相册卡片 / 搭配），**不碰核心 ``tags`` 表**。
#: 季节关联表是 ``wardrobe_item_seasons``（固定枚举非外键），同步逻辑在
#: ``WardrobeItemRepository`` 里另写一份（与 ``TaggedRepository`` 同思路）。
class WardrobeTypeRepository(BaseRepository):
    """衣柜类型目录仓储（T恤 / 衬衫 / 运动鞋 …，用户可自建）。

    **硬删**（不是可恢复实体）：删前由服务层校验「有没有衣物在用」，
    在用 ⇒ 400，不会留下悬空 ``type_id``。
    """

    model = WardrobeType
    default_order = "sort"

    def name_exists(self, name: str, slot: str, exclude_id: str | None = None) -> bool:
        """同用户、同槽位内重名检查（不同槽位可以有同名的「类型」）。"""
        filters = [WardrobeType.name == name, WardrobeType.slot == slot]
        if exclude_id:
            filters.append(WardrobeType.id != exclude_id)
        return self.count(filters=filters) > 0


class WardrobeItemRepository(SoftDeleteRepository):
    """衣物（相册卡片）仓储。

    软删除：``deleted_at IS NULL`` 默认过滤（与 ``TransactionRepository`` /
    ``AttachmentRepository`` 同一模式）。``seasons``（多选）走
    ``wardrobe_item_seasons`` 关联表；``type_id`` 单值外键。
    """

    model = WardrobeItem
    default_order = "created_at"
    default_order_desc = True

    def __init__(self, session, database=None, user_id=None, ledger_id=None) -> None:
        super().__init__(session, database, user_id, ledger_id)
        self._pending_seasons: list[str] | None = None
        self._pending_type_id: str | None | bool = False
        #: 同一个会话里的类型仓储 —— `_resolve_type` 借它取数，
        #: 「类型怎么按用户 / 账本隔离」只有 `WardrobeTypeRepository.scope()` 一份判据。
        self._types = WardrobeTypeRepository(session, database, user_id, ledger_id)

    def before_create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._extract(super().before_create(data))

    def before_update(self, obj, data: dict[str, Any]) -> dict[str, Any]:
        return self._extract(super().before_update(obj, data))

    def after_write(self, obj) -> None:
        if self._pending_type_id is not False:
            # False = 本次没提交 type_id（保持原值）；None / str = 显式设置。
            # 类型对象已在 before 阶段解析成作用域内的 id，这里只管赋值。
            obj.type_id = self._pending_type_id
        if self._pending_seasons is not None:
            self._sync_seasons(obj, self._pending_seasons)
        self._pending_type_id = False
        self._pending_seasons = None

    def _extract(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        if "type_id" in payload:
            raw = payload.pop("type_id")
            # 服务层 ``_check_type`` 已对野 id 报 400 并校验槽位一致，正常请求
            # 到这里必然命中。此处「未命中置 None」只是仓储层的兜底 —— 宁可
            # 挂空也不留悬空引用，不代表野 id 是合法入参。
            resolved = self._types.by_ids([raw]) if raw else []
            self._pending_type_id = resolved[0].id if resolved else None
        if "seasons" in payload:
            self._pending_seasons = [s for s in (payload.pop("seasons") or []) if s]
        return payload

    def _sync_seasons(self, obj: WardrobeItem, seasons: list[str]) -> None:
        """把 ``wardrobe_item_seasons`` 里该衣物的行重置为 ``seasons``。

        关联表没有数据库级联保证（SQLite 默认不开外键），显式 delete + insert
        才能保证 SQLite 与 PostgreSQL 行为一致。
        """
        self.session.execute(
            delete(wardrobe_item_seasons).where(
                wardrobe_item_seasons.c.wardrobe_id == obj.id
            )
        )
        for season in dict.fromkeys(seasons):
            self.session.execute(
                wardrobe_item_seasons.insert().values(wardrobe_id=obj.id, season=season)
            )
        self.session.flush()

    def seasons_for(self, item_ids: Sequence[str]) -> dict[str, list[str]]:
        """批量读一批衣物的季节多选（避免序列化时 N+1）。

        返回 ``{wardrobe_id: [season, ...]}``，行序不保证 —— 展示顺序由服务层
        按 ``modules/wardrobe`` 的季节常量排（核心层不认识模块枚举）。
        """
        clean = [i for i in dict.fromkeys(item_ids or []) if i]
        if not clean:
            return {}
        rows = self.session.execute(
            select(
                wardrobe_item_seasons.c.wardrobe_id,
                wardrobe_item_seasons.c.season,
            ).where(wardrobe_item_seasons.c.wardrobe_id.in_(clean))
        ).all()
        out: dict[str, list[str]] = {}
        for wid, season in rows:
            if wid and season:
                out.setdefault(wid, []).append(season)
        return out

    def type_usage_counts(self) -> dict[str, int]:
        """每个类型被多少件（当前作用域内、未删除的）衣物用到。

        「哪些衣物算数」直接复用 `self.scope()`（它同时管 user/ledger 隔离与
        软删除），**不在这里重写一遍条件** —— 否则又多一份会漂的判据。
        类型列表的 ``usageCount`` 展示与「删类型前的引用校验」都吃这份。
        """
        live = select(WardrobeItem.id)
        for expr in self.scope():
            live = live.where(expr)
        rows = self.session.execute(
            select(WardrobeItem.type_id, func.count())
            .where(WardrobeItem.id.in_(live))
            .group_by(WardrobeItem.type_id)
        ).all()
        return {tid: int(cnt) for tid, cnt in rows if tid}

    def detach_from_outfits(self, item_id: str) -> int:
        """把某件衣物从所有搭配里摘掉（删衣物时调用，位置置 NULL）。

        ``wardrobe_outfits`` 四个位置列虽有 ``ondelete="SET NULL"``，但 SQLite
        默认不开 ``PRAGMA foreign_keys``，数据库级联不可依赖 —— 显式清理
        才能保证两种数据库行为一致。
        """
        touched = 0
        for col in ("top_item_id", "bottom_item_id", "shoes_item_id", "coat_item_id"):
            result = self.session.execute(
                update(WardrobeOutfit)
                .where(getattr(WardrobeOutfit, col) == item_id)
                .values(**{col: None})
            )
            touched += int(result.rowcount or 0)
        # 配饰位也摘掉：关联表两列都标了 CASCADE，但 SQLite 默认不开外键，
        # 级联不可依赖 —— 与上面四列同一理由，显式清理。
        acc = self.session.execute(
            delete(wardrobe_outfit_accessories).where(
                wardrobe_outfit_accessories.c.wardrobe_id == item_id
            )
        )
        touched += int(acc.rowcount or 0)
        self.session.flush()
        return touched


class WardrobeOutfitRepository(SoftDeleteRepository):
    """搭配仓储（上衣 + 下衣 + 鞋子 三件套）。

    软删除与 ``get()`` 覆写：理由与 ``WardrobeItemRepository`` 逐字相同 ——
    ``session.get()`` 不叠加 ``scope()``，不覆写就绕过软删除与 user/ledger 隔离。
    """

    model = WardrobeOutfit
    default_order = "created_at"
    default_order_desc = True

    def accessory_ids(self, outfit_ids: Sequence[str]) -> dict[str, list[str]]:
        """批量读若干套搭配的配饰 id（按 ``sort`` 升序，避免序列化 N+1）。

        返回 ``{outfit_id: [item_id, ...]}``。**只查关联表本身**，不判断衣物
        是否还在 —— 「哪些衣物算数」由服务层拿 ``WardrobeItemRepository.by_ids()``
        （带 scope）收敛，本层不做第二份判据。
        """
        clean = [i for i in dict.fromkeys(outfit_ids or []) if i]
        if not clean:
            return {}
        rows = self.session.execute(
            select(
                wardrobe_outfit_accessories.c.outfit_id,
                wardrobe_outfit_accessories.c.wardrobe_id,
            )
            .where(wardrobe_outfit_accessories.c.outfit_id.in_(clean))
            .order_by(wardrobe_outfit_accessories.c.sort.asc())
        ).all()
        out: dict[str, list[str]] = {}
        for oid, wid in rows:
            if oid and wid:
                out.setdefault(oid, []).append(wid)
        return out

    def set_accessories(self, outfit_id: str, item_ids: Sequence[str]) -> int:
        """整体替换一套搭配的配饰列表（先清后插，``item_ids`` 顺序即 ``sort``）。

        幂等：传同一批 id 结果一致。重复 id 自动去重。
        """
        clean = [i for i in dict.fromkeys(item_ids or []) if i]
        self.session.execute(
            delete(wardrobe_outfit_accessories).where(
                wardrobe_outfit_accessories.c.outfit_id == outfit_id
            )
        )
        for sort, wid in enumerate(clean):
            self.session.execute(
                wardrobe_outfit_accessories.insert().values(
                    outfit_id=outfit_id, wardrobe_id=wid, sort=sort,
                )
            )
        self.session.flush()
        return len(clean)

    # ---------- 季节（0~N，挂 wardrobe_outfit_seasons 关联表；2026-10-11 晚） ----------
    def season_map(self, outfit_ids: Sequence[str]) -> dict[str, list[str]]:
        """批量读若干套搭配的季节（按 ``wardrobe_item_seasons.season_map`` 同思路）。

        返回 ``{outfit_id: [season, ...]}``。**只查关联表本身**，值是否在
        白名单里由服务层在写入前保证（枚举字符串不会失效，读取无需收敛）。
        """
        clean = [i for i in dict.fromkeys(outfit_ids or []) if i]
        if not clean:
            return {}
        rows = self.session.execute(
            select(
                wardrobe_outfit_seasons.c.outfit_id,
                wardrobe_outfit_seasons.c.season,
            ).where(wardrobe_outfit_seasons.c.outfit_id.in_(clean))
        ).all()
        out: dict[str, list[str]] = {}
        for oid, season in rows:
            if oid and season:
                out.setdefault(oid, []).append(season)
        return out

    def set_seasons(self, outfit_id: str, seasons: Sequence[str]) -> int:
        """整体替换一套搭配的季节（先清后插；与 ``set_accessories`` 同一模式）。

        幂等：传同一批值结果一致。重复值自动去重。
        """
        clean = [s for s in dict.fromkeys(seasons or []) if s]
        self.session.execute(
            delete(wardrobe_outfit_seasons).where(
                wardrobe_outfit_seasons.c.outfit_id == outfit_id
            )
        )
        for season in clean:
            self.session.execute(
                wardrobe_outfit_seasons.insert().values(outfit_id=outfit_id, season=season)
            )
        self.session.flush()
        return len(clean)


# ------------------------------------------------------------------
# 资产管理（assets 模块）
# ------------------------------------------------------------------
#: 资产的数据与账务数据**不共用任何一张表**，与衣柜同一条纪律。
class AssetItemRepository(SoftDeleteRepository):
    """资产仓储。

    软删除：``deleted_at IS NULL`` 默认过滤（与 ``TransactionRepository`` /
    ``WardrobeItemRepository`` 同一模式）。分类走 ``category_id`` 单值外键
    （一件资产只属于一个分类），不涉及关联表。
    """

    model = AssetItem
    default_order = "created_at"
    default_order_desc = True

    def category_counts(self) -> dict[str, int]:
        """每个分类下有多少件（当前作用域内、未删除的）资产。删分类前的引用校验 + 前端展示。

        「哪些资产算数」直接复用 `self.scope()`（它同时管 user/ledger 隔离与软删除），
        **不在这里重写一遍条件** —— 否则又多一份会漂的判据。
        """
        stmt = select(AssetItem.category_id, func.count()).select_from(AssetItem)
        for expr in self.scope():
            stmt = stmt.where(expr)
        rows = self.session.execute(stmt.group_by(AssetItem.category_id)).all()
        return {cid: int(cnt) for cid, cnt in rows if cid}



    # ------------------------------------------------------------------
    # 回收站：软删除 / 恢复 / 彻底删除
    # ------------------------------------------------------------------
    # 与 ``TransactionRepository`` 同一套语义，**刻意保持一致**：
    # 软删只置 ``deleted_at``，连带清理只在 ``purge`` 里做 —— 所以「恢复」
    # 只需把标记清空，附件分组与流水关联原地就回来了。

    def restore(self, ids: Sequence[str]) -> int:
        """从回收站恢复资产。幂等：不在回收站里的不会被重复恢复。"""
        clean = [i for i in dict.fromkeys(ids or []) if i]
        if not clean:
            return 0
        result = self.session.execute(
            update(AssetItem)
            .where(AssetItem.id.in_(clean), AssetItem.deleted_at.is_not(None))
            .values(deleted_at=None, updated_at=dt.datetime.now())
            .execution_options(synchronize_session=False)
        )
        # 批量 UPDATE 绕过了 ORM，同请求内再读会拿到过期属性（静默错值）
        self.session.expire_all()
        self.session.flush()
        return int(result.rowcount or 0)

    def purge(self, ids: Sequence[str]) -> int:
        """彻底删除（不可恢复）。**只允许删回收站里的行**，避免误删正常资产。"""
        clean = [i for i in dict.fromkeys(ids or []) if i]
        if not clean:
            return 0
        target = select(AssetItem.id).where(
            AssetItem.id.in_(clean), AssetItem.deleted_at.is_not(None)
        )
        # ⚠️ `include_deleted=True` 不能省：默认 scope 会把 deleted_at 非空的行
        #    过滤掉，那样 WHERE 条件互相打架，rowcount 恒为 0（基类有同样的警告）。
        return self.delete_where(AssetItem.id.in_(target), include_deleted=True)

    def trashed(self, *, keyword: str | None = None,
                limit: int | None = None, offset: int | None = None) -> list[AssetItem]:
        """回收站列表：只含已软删除的资产，按**删除时间**倒序。

        ⚠️ 这是唯一允许读已删除资产的路径 —— 必须显式 ``include_deleted``。
        """
        filters: list[Any] = [AssetItem.deleted_at.is_not(None)]
        kw = (keyword or "").strip().lower()
        if kw:
            filters.append(or_(
                func.lower(AssetItem.name).like(f"%{kw}%"),
                func.lower(AssetItem.location).like(f"%{kw}%"),
                func.lower(AssetItem.identifier).like(f"%{kw}%"),
            ))
        return self.list(
            filters=filters,
            order_by=[AssetItem.deleted_at.desc(), AssetItem.id.desc()],
            limit=limit, offset=offset,
            include_deleted=True,
        )

    def trashed_count(self, *, keyword: str | None = None) -> int:
        kw = (keyword or "").strip().lower()
        filters: list[Any] = [AssetItem.deleted_at.is_not(None)]
        if kw:
            filters.append(or_(
                func.lower(AssetItem.name).like(f"%{kw}%"),
                func.lower(AssetItem.location).like(f"%{kw}%"),
                func.lower(AssetItem.identifier).like(f"%{kw}%"),
            ))
        return self.count(filters=filters, include_deleted=True)

class AssetCategoryRepository(BaseRepository):
    """资产分类仓储。**硬删**（不是可恢复实体），删前由服务层校验引用。

    ⚠️ 与 ``WardrobeTagRepository`` 的关键差别：删分类**不做「先解关联再删」** ——
    一件资产必须属于且仅属于一个分类，解关联会让它变成无分类的孤儿。
    所以服务层在仍被引用时直接抛 400（同 ``InstrumentKindRepository`` 的取舍）。
    """

    model = AssetCategory
    default_order = "sort"


class AssetAlbumRepository(BaseRepository):
    """资产附件分组（合同 / 发票 / 保单…）仓储。**硬删**，删前由服务层把附件回落成未分类。

    作用域是「**当前用户 + 某一件资产**」：同名冲突只在同一件资产内判定
    （「自住房」有「合同」，「车」也有「合同」，两者互不干扰）。
    """

    model = AssetAlbum
    default_order = "sort"

    def list_by_asset(self, asset_id: str) -> list[AssetAlbum]:
        """列某件资产下的全部分组（当前作用域内），按 ``sort`` 排。"""
        if not asset_id:
            return []
        return self.list(filters=[AssetAlbum.asset_id == asset_id])

    def name_exists(self, name: str, asset_id: str, exclude_id: str | None = None) -> bool:
        """同一资产下是否已有同名分组。**不跨资产** —— 两个资产各有「合同」是正常的。"""
        filters = [AssetAlbum.name == name, AssetAlbum.asset_id == asset_id]
        if exclude_id:
            filters.append(AssetAlbum.id != exclude_id)
        return self.count(filters=filters) > 0


# ------------------------------------------------------------------
# 仓储集合：一次装配，随会话注入
# ------------------------------------------------------------------

class AssetTxLinkRepository(BaseRepository):
    """资产 ↔ 流水 关联仓储。

    🔄 2026-10-09 起解除关联**不再是硬删**：改成给 ``excluded`` 打标记（软删），
       因为「关联规则」会自动补关联 —— 用户手动解除的流水若被规则反复加回来，
       那个「解除」按钮就变成了摆设。墓碑行还有个副作用是好的：唯一索引
       ``uq_asset_tx_links`` 因此能继续占位，规则不会重复插入。

    作用域是「当前用户 + 某一件资产」。表里只有两个 id，不存任何流水字段 ——
    金额 / 分类 / 备注一律实时从 ``transactions`` 读，所以流水改了这里不会过期。
    """

    model = AssetTxLink
    default_order = "created_at"

    def list_by_asset(self, asset_id: str, *, include_excluded: bool = False) -> list[AssetTxLink]:
        """列某件资产的全部关联（当前作用域内）。**默认不含墓碑行**。"""
        if not asset_id:
            return []
        # 排序走 `default_order`（created_at），**不要**传 order_by="created_at" ——
        # 那个参数收的是「列对象列表」，传字符串会被 list() 逐字符拆成 ['c','r',...]
        # 再被当成列名，SQLAlchemy 抛 KeyError: 'c'。
        filters = [AssetTxLink.asset_id == asset_id]
        if not include_excluded:
            filters.append(AssetTxLink.excluded.is_(False))
        return self.list(filters=filters)

    def list_by_assets(self, asset_ids: Sequence[str]) -> dict[str, list[AssetTxLink]]:
        """批量取多件资产的关联，返回 ``{asset_id: [链接…]}``（列表页用）。

        一次查询而不是每件资产一次 —— 列表页有几十件资产，N+1 会很难看。
        ⚠️ 同样**不含墓碑行**：卡片上的「🔗 流水 N」要跟详情页里数得出来的行数一致。
        """
        clean = [i for i in dict.fromkeys(asset_ids or []) if i]
        if not clean:
            return {}
        out: dict[str, list[AssetTxLink]] = {}
        for row in self.list(filters=[
            AssetTxLink.asset_id.in_(clean), AssetTxLink.excluded.is_(False)
        ]):
            out.setdefault(row.asset_id, []).append(row)
        return out

    def tx_ids_for_asset(self, asset_id: str) -> set[str]:
        """该资产**已有记录**的全部流水 id —— **含墓碑行**。

        规则应用时靠它判「这笔要不要插」：墓碑也算「已有」，插进去只会撞唯一索引。
        """
        if not asset_id:
            return set()
        return {row.tx_id for row in self.list_by_asset(asset_id, include_excluded=True)}

    def exclude_for_asset(self, asset_id: str, link_ids: Sequence[str]) -> int:
        """按 id 批量标记「已排除」（= 用户手动解除），返回改了几行。

        带上 ``asset_id`` 一起过滤：光按 id 改的话，传别的资产的 link id 也能改
        （虽然同属一个用户，但那是另一件资产的关联关系，不该由这个端点动）。
        """
        clean = [i for i in dict.fromkeys(link_ids or []) if i]
        if not clean or not asset_id:
            return 0
        rows = self.list(filters=[
            AssetTxLink.asset_id == asset_id, AssetTxLink.id.in_(clean),
            AssetTxLink.excluded.is_(False),
        ])
        # 逐行走 `update()`（而不是 UPDATE ... WHERE）：这样会经过 before_update /
        # after_write 两个钩子并各自 flush —— 与其余仓储的写路径保持同一条路。
        for row in rows:
            self.update(row, {"excluded": True})
        return len(rows)

    def revive_for_asset(self, asset_id: str, tx_ids: Sequence[str]) -> int:
        """把墓碑行**复活**（用户重新手动关联同一笔时），返回改了几行。"""
        clean = [i for i in dict.fromkeys(tx_ids or []) if i]
        if not clean or not asset_id:
            return 0
        rows = self.list(filters=[
            AssetTxLink.asset_id == asset_id, AssetTxLink.tx_id.in_(clean),
            AssetTxLink.excluded.is_(True),
        ])
        for row in rows:
            self.update(row, {"excluded": False})
        return len(rows)


class AssetLinkRuleRepository(BaseRepository):
    """流水关联规则仓储。作用域是「当前用户 + 某一件资产」。"""

    model = AssetLinkRule
    default_order = "sort"

    def list_by_asset(self, asset_id: str) -> list[AssetLinkRule]:
        """列某件资产的全部规则（启用的与停用的都要，界面要能看见并改回来）。"""
        if not asset_id:
            return []
        return self.list(filters=[AssetLinkRule.asset_id == asset_id])


class InvoiceRepository(SoftDeleteRepository):
    """发票管理仓储（企业账本专属，软删除）。

    查询按 ``ledger_id`` 走基类作用域；``deleted_at`` 由 ``SoftDeleteRepository``
    自动过滤。列表默认按开票日期降序。
    """
    model = Invoice
    default_order = "issue_date"
    default_order_desc = True

    def soft_delete(self, ids: list[str]) -> int:
        """软删除：置 ``deleted_at``，不物理删除。"""
        if not ids:
            return 0
        now = dt.datetime.now()
        rows = self.session.execute(
            update(Invoice)
            .where(
                Invoice.id.in_(ids),
                Invoice.deleted_at.is_(None),
                *self.scope(),
            )
            .values(deleted_at=now)
        )
        self.session.flush()
        return rows.rowcount or 0


# ------------------------------------------------------------------
# 仓储集合
# ------------------------------------------------------------------
class Repositories:
    """把全部仓储打包，方便按依赖注入传递。"""

    def __init__(self, session, database=None, user_id: str | None = None,
                 ledger_id: str | None = None) -> None:
        self.session = session
        self.user_id = user_id
        self.ledger_id = ledger_id
        self.settings = SettingRepository(session, database, user_id, ledger_id)
        self.ledger_settings = LedgerSettingRepository(session, database, user_id, ledger_id)
        self.currencies = CurrencyRepository(session, database, user_id, ledger_id)
        self.instrument_kinds = InstrumentKindRepository(session, database, user_id, ledger_id)
        self.groups = AccountGroupRepository(session, database, user_id, ledger_id)
        self.accounts = AccountRepository(session, database, user_id, ledger_id)
        self.tags = TagRepository(session, database, user_id, ledger_id)
        self.parties = PartyRepository(session, database, user_id, ledger_id)
        self.transactions = TransactionRepository(session, database, user_id, ledger_id)
        self.voucher_lines = VoucherLineRepository(session, database, user_id, ledger_id)
        self.invoices = InvoiceRepository(session, database, user_id, ledger_id)
        self.reconciliations = ReconciliationRepository(session, database, user_id, ledger_id)
        self.installments = InstallmentRepository(session, database, user_id, ledger_id)
        self.recurring = RecurringPlanRepository(session, database, user_id, ledger_id)
        self.income_shares = IncomeShareRepository(session, database, user_id, ledger_id)
        self.journal = JournalRepository(session, database, user_id, ledger_id)
        self.closings = PeriodClosingRepository(session, database, user_id, ledger_id)
        self.recompute = RecomputeCheckpointRepository(session, database, user_id, ledger_id)
        self.fx_rates = FxRateRepository(session, database, user_id, ledger_id)
        self.todos = TodoRepository(session, database, user_id, ledger_id)
        self.notifications = NotificationRepository(session, database, user_id, ledger_id)
        self.todo_rules = TodoRuleRepository(session, database, user_id, ledger_id)
        self.attachments = AttachmentRepository(session, database, user_id, ledger_id)
        self.wardrobe_items = WardrobeItemRepository(session, database, user_id, ledger_id)
        self.wardrobe_types = WardrobeTypeRepository(session, database, user_id, ledger_id)
        self.wardrobe_outfits = WardrobeOutfitRepository(session, database, user_id, ledger_id)
        self.asset_items = AssetItemRepository(session, database, user_id, ledger_id)
        self.asset_categories = AssetCategoryRepository(session, database, user_id, ledger_id)
        self.asset_albums = AssetAlbumRepository(session, database, user_id, ledger_id)
        self.asset_tx_links = AssetTxLinkRepository(session, database, user_id, ledger_id)
        self.asset_link_rules = AssetLinkRuleRepository(session, database, user_id, ledger_id)
        self.ledgers = LedgerRepository(session, database, user_id, ledger_id)
        self.ledger_members = LedgerMemberRepository(session, database, user_id, ledger_id)
        self.operation_logs = OperationLogRepository(session, database, user_id, ledger_id)

    def for_ledger(self, ledger_id: str | None, *,
                   user_id: str | None = None) -> "Repositories":
        """派生一个**绑定到指定账本**的仓储集合（共用同一个 session）。

        给「跨账本扫描、逐个实体执行」的调度器用：job 里的
        ``Repositories(session)`` 不带作用域，扫出来的却是**所有账本**的实体 ——
        直接拿它执行，写下去的行 ``ledger_id`` 为空，会被
        ``scope()``（``ledger_id == 当前账本``）永久挡在列表外：
        **接口 200、不报错、用户就是看不见**；更糟的是
        ``rebuild_journal`` 在无作用域时会退化成「全库重算」。
        所以每处理一个实体，都要用它自己所属的账本把作用域投回去。

        ``user_id`` 默认空 = 该动作**没有请求人**（系统定时生成）⇒ 写下去的
        流水 ``user_id`` 为空 ⇒ 前端显示「系统」。要留名的调用方显式传
        （例如站内信应当落到收件人名下）。

        两种「原样返回」都是**刻意的**，它们守的是同一件事：别把调用方已经
        绑好的作用域抹掉。

        * ``ledger_id`` 为空 —— 老库尚未账本化的行没有「自己的账本」，
          而请求路径下的调用方本来就绑着账本；
        * 已经绑在**同一个**账本上、又没显式指定操作人 —— 此时只有一个
          合理答案（沿用现状），再造一个 ``user_id=None`` 的实例等于把
          请求人的身份悄悄丢了（症状：手工点的操作在账上变成「系统」）。
        """
        if not ledger_id:
            return self
        if ledger_id == self.ledger_id and user_id is None:
            return self
        return Repositories(self.session, user_id=user_id, ledger_id=ledger_id)

    @property
    def scope_token(self) -> str | None:
        """播种实体 id 的作用域 token —— 直接借任意一个仓储的同一属性。

        **不要在这里再写一份「账本优先、回退用户」的判断**：判据一旦有两份，
        ``scoped_id`` 造出来的 id 和 ``scope()`` 过滤用的条件就会分叉，
        症状是「新增成功了但列表里查不到」（不报错）。唯一出口在
        ``BaseRepository.scope_token``。
        """
        return self.accounts.scope_token


__all__ = [
    "BaseRepository",
    "NotFound",
    "RepositoryError",
    "Repositories",
    "SettingRepository",
    "CurrencyRepository",
    "InstrumentKindRepository",
    "AccountGroupRepository",
    "AccountRepository",
    "TagRepository",
    "PartyRepository",
    "TransactionRepository",
    "ReconciliationRepository",
    "InstallmentRepository",
    "RecurringPlanRepository",
    "IncomeShareRepository",
    "JournalRepository",
    "PeriodClosingRepository",
    "FxRateRepository",
    "TodoRepository",
    "NotificationRepository",
    "TodoRuleRepository",
    "AttachmentRepository",
    "WardrobeItemRepository",
    "WardrobeTypeRepository",
    "WardrobeOutfitRepository",
    "AssetItemRepository",
    "AssetCategoryRepository",
    "AssetTxLinkRepository",
    "AssetLinkRuleRepository",
    "LedgerRepository",
    "LedgerMemberRepository",
    "OperationLogRepository",
]
