# AI生成
"""复式记账：分录生成与已实现汇兑损益演算（纯函数，零 IO）。

设计要点
--------
* 每笔业务（Transaction）对应一张凭证（JournalEntry），内含若干借贷分录行。
* 分录行携带两个金额维度：**原币金额**（该行记账币种）与**本位币金额**（有符号，
  借方为正、贷方为负，凭证内求和应 ≈ 0，即借贷平衡）。
* 换汇（``exchange``）两条腿的本位币价值之差即**已实现汇兑损益**，
  由 ``gl_fx``（汇兑损益）科目兜平。

汇兑损益的口径
--------------
采用**点差口径**：转出腿按该笔交易的结算汇率（``base_amount_minor``，写库时已按
交易日中间价冻结）结转，转入腿按**交易日中间价**折算，两者差额即损益。

选这个口径的两个理由都是硬约束，不是风格问题：

1. **与净资产自洽。** ``balances.compute_net_worth`` 把所有外币余额一律按中间价估值，
   因此一次换汇对净资产的贡献恒等于 ``转入折本位币 − 转出折本位币``，正是这里的损益。
   于是 ``Δ净资产 = 收入 − 支出 + 汇兑损益`` 成立 —— 统计把汇兑损益并入收支之后，
   账面与净资产才对得上。
2. **历史稳定。** 转出腿的价值取自交易行自己冻结的 ``rate_micro`` / ``base_amount_minor``，
   改币种中间价不会改写历史损益。

历史提醒：早期实现用「账户移动加权平均账面汇率」结转转出腿，与第 1 条直接冲突 ——
同一笔换汇可能算出与净资产变动**符号相反**的损益（持仓成本 6.9、当日中间价 7.18 时，
点差口径亏 46.40，账面口径却显示赚 18.40）；又因为分录每次全量重建、账面汇率按
**当前**中间价演算，改一次币种中间价历史损益就会漂移（实测 46.40 → 55.13）。已废弃。
将来若要做**未实现**汇兑损益（外币持仓重估），需另建一套持仓账，不要复用这里。

买卖（``buy`` / ``sell``）的口径
-------------------------------
* **买入**：贷资金账户记**实付**金额，借证券账户记**数量**。证券腿的本位币金额取
  「实付」而不是「数量 × 成交价」，于是**手续费与前端舍入一并资本化进成本基础**，
  差额恒为 0 —— 既不再产生 ``gl_fx`` 行，也不需要另开一笔手续费支出。
* **卖出**：贷证券账户记**数量**（按**成本价**结转），借资金账户记**实收**金额。
  差额 = 实收 − 结转成本 = **已实现投资损益**，落到 ``inc_invest``「理财收益」。
  结转成本由 ``domain/cost_basis`` 回放历史买入算出（支持移动加权平均 / 先进先出），
  通过 ``sell_costs`` 参数注入 —— 本模块因此仍然零 IO。

于是证券账户在分录法里的余额 = **剩余成本**，试算平衡表的「借贷相等」性质不受影响；
它与账户页那张「数量 × 当前单价」的**市值**之差，正是未实现损益。

方向约定
--------
* 「钱进账户」（收入、转入）一律记 **借**；「钱出账户」（支出、转出、换汇转出）
  一律记 **贷**。这同时满足资产「借增贷减」与负债「借减贷增」，因此借贷方向
  与科目性质（资产 / 负债）解耦，天然自洽。
* 收入科目：贷方增加；费用科目：借方增加；汇兑损益：损失借记、收益贷记。

收入分摊（``share_*``）：方向相反的两种复合分录
--------------------------------------------------
「一次性收取年费、按月摊销确认为收入」是这个系统里**第一批与上述约定相反**
的业务形态，因此必须单独说清它的方向：

============================  ===================  ===================
交易类型                        借方腿（account_id）      贷方腿（to_account_id）
============================  ===================  ===================
``share_receipt`` 收款挂账      资金账户（钱进来了）      合同负债（欠客户更多了）
``share_release`` 按期摊销      合同负债（义务减少）      收入科目（收入确认）
``share_refund`` 提前终止退款   合同负债（义务清零）      资金账户（钱退回去）
============================  ===================  ===================

即**借方腿恒为 ``account_id``、贷方腿恒为 ``to_account_id``** —— 与 ``transfer``
（贷 ``account_id``、借 ``to_account_id``）恰好相反。这不是笔误，而是
「收款」与「转账」在业务上本就相反：转账是钱**离开**这个账户体系，
收款挂账是钱**进来**但同时背上一笔义务。

所以三型走的是同一个分支（:func:`_share_lines`），而不是复用 ``transfer`` ——
复用会让方向静默反过来，而方向的错误在单张凭证里看起来完全「配平」，
只有对照合同负债余额才发现。

``share_receipt`` **不确认任何损益**（它只是把资产与负债同时记增），
``share_release`` 才是收入确认、``share_refund`` 冲销未摊销部分 ——
三者的损益归属由 ``domain/closing`` 与个人模块的统计口径分别识别。

期初建账
--------
账户的 ``initial_balance_minor`` **本身也要入账**，否则分录只覆盖流水，
`gl_equity`（期初权益）永远没有分录行，而「分录反推的账户余额」会缺掉期初部分 ——
试算平衡就只剩「每张凭证自平」这个空壳，与账户余额对不上。

因此 :func:`build_journal` 会先为每个**期初余额非 0 的真实账户**生成一张
``initial:<账户id>`` 凭证：账户方按其**余额方向**记借贷，对方科目固定为
``gl_equity``。折算汇率取**当前中间价**（与 ``rate_map`` 同一取值），
理由与汇兑损益一致 —— 期初权益必须和净资产同源。

月末结账
--------
结转损益凭证（``source_type="closing"``）**不由本模块生成** —— 算结转额需要
「哪些期间已结账」这份 IO 数据，交给 ``domain/closing`` 算好后通过
``closing_entries`` 参数传进来，本模块继续零 IO。两条硬约束：

* 结转金额必须与 gl_income / gl_expense / gl_fx 的**分录行逐分相等**，
  否则结账后科目余额不归零（不报错，只是试算平衡表里永远挂着余额）；
* 因此结转额只能用 ``transactions.base_amount_minor``（交易日冻结汇率），
  不能用统计页那套「按当前中间价重估」的口径。

摘要
----
每张凭证的 ``description`` 由 :func:`entry_summary` 生成：**备注优先，没填就按业务
形态自动填**（``买入 1000 股 贵州茅台`` / ``转账 A → B`` / 收支退回分类名）。
凭证摘要为空在会计上是不合格的，而买卖这种结构化业务本来就自带全部信息。
"""
from __future__ import annotations

import datetime as dt
from typing import Callable, Iterable, Mapping, Sequence

from .catalog import (
    INVEST_PNL_ACCOUNT,
    ROOT_EXPENSE,
    ROOT_INCOME,
    resolve_scoped_id,
)
from .money import from_micro, from_minor, from_qty_minor, to_minor
from .tx_types import (  # noqa: F401  —— 类型名与语义集合的唯一真相源
    BUY,
    EXCHANGE,
    EXPENSE,
    INCOME,
    SELL,
    SHARE_RECEIPT,
    SHARE_REFUND,
    SHARE_RELEASE,
    SHARE_TYPES,
    TRANSFER,
    VOUCHER,
)

DEBIT = "debit"
CREDIT = "credit"

#: 系统科目 id 常量（与 catalog.SYSTEM_ACCOUNTS 对齐）。
#: ``gl_income`` / ``gl_expense`` 已退役 —— 收入 / 支出现在各自成树，
#: 对方科目就是树上那个具体分类科目本身（``tx.category`` 即 account_id）。
GL_FX = "gl_fx"
GL_EQUITY = "gl_equity"
GL_CLOSING = "gl_closing"

#: 收益科目的**兜底**落点：``tx.category`` 指不到具体科目时退回对应根科目，
#: 保证凭证永远配平（宁可挂在根上，也不能少一条腿）。正常路径下不会走到。
FALLBACK_INCOME = ROOT_INCOME
FALLBACK_EXPENSE = ROOT_EXPENSE

#: 期初建账凭证的日期哨兵：足够早，保证任何「截至某日」的试算平衡都包含期初。
#: 不用账户创建时间，是因为导入历史流水时账户创建时间可能晚于那些流水，
#: 会让「截至某日」的余额凭空缺掉期初部分。
OPENING_DATE = dt.date(1970, 1, 1)

#: 期初建账凭证的 ``source_id`` 前缀（不对应任何 transactions 记录）
OPENING_PREFIX = "initial:"

#: 凭证来源类型：期初建账（与 models.JournalEntry.source_type 的 vocabulary 对齐）
INITIAL = "initial"

#: 凭证来源类型：月末结转损益（``source_id`` 形如 ``closing:2026-08``）。
#: 读分录时要留意这个来源 —— 它把损益类科目的余额对冲成 0，
#: 按科目取数的旧口径（如 ``fx_pnl``）必须显式排除，否则会把结转当成本期损益。
CLOSING = "closing"
CLOSING_PREFIX = "closing:"

#: 借贷记账凭证（企业账本「记一笔」的形态）：凭证头是一条 ``type=VOUCHER``
#: 的流水，N 借 M 贷的腿在 ``voucher_lines`` 子表里，由服务层注入的
#: ``voucher_lines_of`` 回调取回 —— 本模块因此保持零 IO。
#:
#: 常量本体在 :mod:`app.domain.tx_types`（随上面的 import 进来），
#: 本模块只沿旧导入路径 re-export —— ``modules.enterprise.services.vouchers``
#: 与 ``domain.closing`` 从本模块取它。

#: 借方余额为正的科目性质；其余（负债 / 权益 / 收入 / 汇兑损益）贷方余额为正
DEBIT_BALANCE_NATURES = frozenset({"asset", "expense"})


# ------------------------------------------------------------------
# 凭证摘要
# ------------------------------------------------------------------
#: 各业务类型在自动摘要里的动作词。
SUMMARY_VERBS = {
    "buy": "买入",
    "sell": "卖出",
    "transfer": "转账",
    "exchange": "换汇",
}

#: 收入分摊三型在自动摘要里的动作词（见 ``modules/income_share``）。
SHARE_SUMMARY_VERBS = {
    SHARE_RECEIPT: "收款挂账",
    SHARE_RELEASE: "摊销确认收入",
    SHARE_REFUND: "提前终止退款",
}


def quantity_text(qty_minor: int) -> str:
    """微数量 → 摘要里的裸数字：去掉 8 位小数补齐的尾零（``1000.00000000`` → ``1000``）。

    摘要**不写千分位** —— 中文行文里「买入 1000 股」比「买入 1,000 股」自然；
    金额列的等宽数字照旧带千分位，两者不冲突。
    """
    text = format(from_qty_minor(qty_minor), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def entry_summary(
    tx_type: str,
    *,
    note: str = "",
    qty_minor: int = 0,
    unit: str = "",
    instrument: str = "",
    account: str = "",
    to_account: str = "",
    category: str = "",
) -> str:
    """一张凭证的摘要：**填了备注就用备注**，没填就按业务形态自动生成。

    这是「摘要不能为空」的**唯一出口**，``build_journal`` 拿它填
    ``journal_entries.description``。四类业务各有各的自然措辞：

    * 买入 / 卖出 —— ``买入 1000 股 贵州茅台``：数量 + 单位 + 标的名称。
      单位来自**标的类型目录**（``instrument_kinds.unit``），空则整段略过，
      退化成 ``买入 1000 贵州茅台``；数量为 0 时连数量也略过。
    * 转账 / 换汇 —— ``转账 招行储蓄卡 → 支付宝余额``。
    * 收入 / 支出 —— 退回**分类科目名**（``餐饮``）。「分类 = 账户」之后它就是
      会计意义上的摘要科目，总比一片空白强；想写「和谁吃了什么」得自己填备注。

    除 ``note`` / ``qty_minor`` 外，入参都是**给人看的科目名**
    （不是 id）—— 取名是调用方的事，本模块保持零 IO。
    """
    note = (note or "").strip()
    if note:
        return note

    if tx_type == VOUCHER:
        # 借贷记账凭证：备注优先；没填就写「记账凭证」占位。
        # N 借 M 贷没有统一的自然措辞，行级摘要在 ``voucher_lines.summary``，
        # 这里只保证凭证头摘要非空（会计上摘要不能空白）。
        return "记账凭证"

    if tx_type in {BUY, SELL}:
        parts = [SUMMARY_VERBS[tx_type]]
        if qty_minor:
            parts.append(quantity_text(qty_minor))
        if unit:
            parts.append(unit)
        parts.append(instrument)
        return " ".join(p for p in parts if p)

    if tx_type in {TRANSFER, EXCHANGE}:
        verb = SUMMARY_VERBS[tx_type]
        if account and to_account:
            return f"{verb} {account} → {to_account}"
        return " ".join(p for p in (verb, account or to_account) if p)

    # 收入分摊三型：写法与转账同构（两个账户 + 动作词），复用同一条措辞。
    # 之所以能复用，是因为本函数只管**怎么写**，方向由 build_journal 负责 ——
    # 摘要写成「摊销确认收入 合同负债 → 主营业务收入」正是业务本来的读法。
    if tx_type in SHARE_SUMMARY_VERBS:
        verb = SHARE_SUMMARY_VERBS[tx_type]
        if account and to_account:
            return f"{verb} {account} → {to_account}"
        return " ".join(p for p in (verb, account or to_account) if p)

    return category


def base_minor(amount_minor: int, rate_micro: int) -> int:
    """原币金额（最小单位）× 汇率（微单位）→ 本位币金额（最小单位）。"""
    if not amount_minor:
        return 0
    return to_minor(from_minor(amount_minor) * from_micro(rate_micro))


def balance_direction(nature: str | None) -> int:
    """科目余额方向：借方余额为正返回 ``+1``，贷方余额为正返回 ``-1``。

    分录行的 ``base_amount_minor`` 是**借贷原始符号**（借正贷负），乘以本方向系数
    才是会计意义上的「科目余额」，也才和 ``balances.compute_balances_minor``
    按交易算出来的账户余额**同号**。

    两种口径的对应关系（后面 :func:`account_balances_minor` 依赖它）：

    ============  ===========  ==================  ====================
    科目性质        余额方向      分录 signed          显示余额
    ============  ===========  ==================  ====================
    asset         借方(+)      +amount              +amount
    liability     贷方(-)      −amount              +amount
    expense       借方(+)      +amount              +amount
    income/fx/equity  贷方(-)  −amount              +amount
    ============  ===========  ==================  ====================
    """
    return 1 if (nature or "") in DEBIT_BALANCE_NATURES else -1


def _signed(amount_minor: int, direction: str) -> int:
    """把（正数金额, 方向）转成有符号本位币：借 +、贷 -。"""
    return amount_minor if direction == DEBIT else -amount_minor


def line(account_id, direction, currency, amount_minor,
         base_signed, rate_micro, category=None) -> dict:
    """构造一条分录行（``base_signed``：借正贷负）。

    公开给 ``domain/closing`` 复用 —— 结转凭证必须与业务凭证用同一种行结构，
    否则 ``journaling`` 落库时会漏字段。
    """
    return {
        "account_id": account_id,
        "direction": direction,
        "currency": currency,
        "amount_minor": amount_minor,
        "base_amount_minor": base_signed,
        "rate_micro": rate_micro,
        "category": category,
    }


#: 旧名保留：模块内历史调用点较多，重命名只改公开面
_line = line


def exchange_gain_minor(
    tx,
    to_account,
    rate_for: Callable[[str, dt.date | None], int],
    *,
    base_currency: str,
) -> int:
    """兑币的本位币已实现损益（**正 = 收益**）：转入腿按交易日中间价 − 转出腿按成交汇率。

    抽成函数是为了让「生成分录」与「月末结转」共用同一个算式 ——
    两边各写一遍迟早会分叉，而分叉的表现是「结账后 gl_fx 余额不归零」，
    不报错，只是每月悄悄差一点。
    """
    from_base = int(tx.base_amount_minor or 0) or base_minor(
        int(tx.amount_minor or 0), int(tx.rate_micro or 1_000_000)
    )
    to_amount = int(tx.to_amount_minor or 0)
    if not to_amount:
        # 未记录转入金额的旧数据：两条腿按同一个数结转，损益为 0
        return 0
    to_currency = to_account.currency if to_account is not None else base_currency
    return base_minor(to_amount, rate_for(to_currency, tx.date)) - from_base


def pnl_account_id(tx, account_map: Mapping, expected_nature: str, fallback: str) -> str:
    """收入 / 支出凭证的**对手科目** → 树上那个具体分类科目。

    ``transactions.category`` 在「分类 = 账户」之后存的就是 ``accounts.id``
    （例如 ``exp_food_lunch``），所以这里直接查账户表即可，不需要任何短码转换表。

    只接受**同类**匹配：一笔支出记录的 category 指向收入科目时退回兜底的根科目，
    否则这笔钱会记到完全错误的树上（而且不报错）。

    ``domain/closing`` 也用同一个算式挑科目 —— 结账时「挑哪些科目结转」必须和
    生成分录时「挑哪一腿」完全一致，两边各写一遍迟早会分叉，表现是结账后
    科目余额不归零。
    """
    acc = account_map.get(tx.category)
    if acc is not None and (getattr(acc, "nature", "") or "") == expected_nature:
        return acc.id
    return fallback


def _opening_entries(
    accounts: Sequence,
    base_currency: str,
    rate_for: Callable[[str, dt.date | None], int],
    scope: str | None = None,
) -> list[dict]:
    """为每个期初余额非 0 的**叶子资金账户**生成一张「期初建账」凭证。

    账户方按**余额方向**记借贷（资产期初是借方、负债期初是贷方），
    对方科目固定为 ``gl_equity``。折算汇率取**当前中间价**（``on_date`` 传 ``None``，
    与 ``state.rate_map`` 同一取值），这样期初权益与净资产同源。

    过滤条件有两重，都是模型带来的新约束：

    * 只认 asset / liability —— 收入支出科目没有「期初余额」这个概念；
    * 只认**叶子** —— 父科目是纯聚合文件夹，给它设期初会让子树重复计算。
    """
    from .balances import is_worth_account
    from .hierarchy import children_map, is_leaf

    children = children_map(accounts)
    # 期初权益的对方科目必须是**库里那个真的 gl_equity** —— 老账本的后缀是
    # 历史 ``__u_<uid>``，纯推导出来的 ``gl_equity__l_<账本>`` 在库里不存在，
    # 挂上去就是 journal_lines.account_id 外键报错（任何写操作 500）。
    equity_id = resolve_scoped_id(GL_EQUITY, {a.id for a in accounts}, scope)
    out: list[dict] = []
    for acc in sorted(accounts, key=lambda a: a.id):
        if not is_worth_account(getattr(acc, "nature", None)):
            continue
        if not is_leaf(acc.id, children):
            continue
        opening = int(acc.initial_balance_minor or 0)
        if not opening:
            continue

        # 当前中间价：与本位币恒 1 的口径一致，也避免哨兵日期取不到 fx_rates 行
        rate = rate_for(acc.currency)
        signed_base = base_minor(opening, rate) * balance_direction(acc.nature)
        if not signed_base:
            continue
        acc_dir = DEBIT if signed_base > 0 else CREDIT
        opp_dir = CREDIT if acc_dir == DEBIT else DEBIT

        out.append({
            "source_type": INITIAL,
            "source_id": OPENING_PREFIX + acc.id,
            "date": OPENING_DATE,
            "description": f"期初建账 · {acc.name}",
            "lines": [
                line(acc.id, acc_dir, acc.currency, opening, signed_base, rate),
                line(equity_id, opp_dir, base_currency,
                     abs(signed_base), -signed_base, 1_000_000),
            ],
        })
    return out


def build_journal(
    accounts: Sequence,
    transactions: Iterable,
    *,
    base_currency: str,
    rate_for: Callable[[str, dt.date | None], int],
    closing_entries: Sequence[dict] | None = None,
    sell_costs: Mapping[str, int] | None = None,
    kind_units: Mapping[str, str] | None = None,
    scope: str | None = None,
    voucher_lines_of: Callable[[str], list] | None = None,
    include_opening: bool = True,
) -> list[dict]:
    """按业务顺序生成全部凭证的分录行。

    :param accounts: 全部科目（含系统科目）
    :param transactions: 全部交易（含 rate_micro / base_amount_minor / to_amount_minor）
    :param base_currency: 本位币代码
    :param rate_for: ``(币种, 日期) -> 该币种折本位币的汇率（微单位）``。
        由调用方注入，本模块因此保持零 IO、可单测
    :param closing_entries: 月末结转损益凭证（由 ``domain/closing`` 生成）。
        本模块不自己算结转 —— 那需要「已结账期间」这份 IO 数据，
        传进来才能让这里保持纯函数。
    :param sell_costs: 交易 id -> 该笔卖出的**结转成本**（本位币最小单位），
        由 ``domain/cost_basis`` 算出后注入。缺省（``None`` 或缺某个 id）时退回
        「按本次卖出价结转」，即 Phase 1 的旧口径 —— 损益恒为 0，只为兼容旧调用方。
    :param kind_units: ``标的类型代码 -> 数量单位``（股 / 份 / 张 / 手…），
        只有自动摘要用得到（数字要跟着单位才读得懂）。同样由调用方注入。
    :param scope: 系统科目 id 的**作用域 token**（``l_<账本id 短串>``，
        账本化之前的库是 ``u_<uid>``）。由调用方从 ``Repositories.scope_token``
        取，本模块不自己推断 —— 凭证必须落在**当前账本**的 ``gl_equity`` /
        ``gl_fx`` 上，落到另一本账本的科目上会让试算平衡对不上且不报错。
        不传等于无认证场景（id 不加域）。
    :param voucher_lines_of: ``流水 id -> 凭证行列表``（``type="voucher"`` 的
        N 借 M 贷腿，来自 ``voucher_lines`` 子表）。由服务层注入 —— 本模块
        保持零 IO。缺省（``None``）时遇到 voucher 流水**跳过**（不出凭证，
        也不报错）—— 与 SHARE_TYPES 缺腿时「宁可不出凭证」同一取舍。
    :return: 每项 ``{"source_type", "source_id", "date", "description", "lines": [...]}``；
             每行 ``{"account_id", "direction", "currency", "amount_minor",
                     "base_amount_minor"(有符号), "rate_micro", "category"}``。
             首个凭证可能是期初建账（``source_type="initial"``，日期为 :data:`OPENING_DATE`）
    :param include_opening: 是否生成期初建账凭证。全量重建传 ``True``（默认，行为不变）；
        **增量重算按期间切片时必须传 ``False``** —— 期初凭证的日期是哨兵值、落在
        所有真实期间之前，重算区间的派生行删除不会碰到它，再生成一次就是重复凭证。
    """
    account_map = {a.id: a for a in accounts}
    account_ids = set(account_map)
    kind_units = kind_units or {}

    def account_name(account_id: str | None) -> str:
        acc = account_map.get(account_id) if account_id else None
        return getattr(acc, "name", "") or ""

    ordered = sorted(transactions, key=lambda t: (t.date, t.id))
    # 期初建账必须排在流水之前：日期是哨兵值，任何「截至某日」的查询都不会漏掉它
    entries: list[dict] = (
        _opening_entries(accounts, base_currency, rate_for, scope)
        if include_opening else []
    )

    # 已实现投资损益的承接科目（收入树叶子「理财收益」）。种子树里本来就有；
    # 万一账本里被删干净了，退回收入根科目 —— 宁可挂在根上，也不能少一条腿。
    invest_pnl = resolve_scoped_id(INVEST_PNL_ACCOUNT, account_ids, scope)
    fb_income = resolve_scoped_id(FALLBACK_INCOME, account_ids, scope)
    fb_expense = resolve_scoped_id(FALLBACK_EXPENSE, account_ids, scope)
    #: 汇兑损益科目同样要落到库里真实存在的那一个（见 resolve_scoped_id）。
    gl_fx = resolve_scoped_id(GL_FX, account_ids, scope)
    invest_account = (
        invest_pnl if invest_pnl in account_map else fb_income
    )
    sell_costs = sell_costs or {}

    for tx in ordered:
        tx_type = tx.type
        to_account = account_map.get(tx.to_account_id) if tx.to_account_id else None
        amount = int(tx.amount_minor or 0)
        base_amount = int(tx.base_amount_minor or 0)
        currency = tx.currency or base_currency
        rate_micro = int(tx.rate_micro or 1_000_000)

        lines: list[dict] = []
        # 收支凭证的对方科目（自动摘要要拿它的名字，见循环末尾）
        pnl_id = ""

        def add_line(account_id, direction, currency, amount_minor,
                     base_signed, rate_micro, category=None):
            lines.append(line(account_id, direction, currency, amount_minor,
                              base_signed, rate_micro, category))

        if tx_type == INCOME:
            # 借 账户（钱进），贷 **该笔的收入分类科目**（category 即 account_id）
            income_account = pnl_account_id(
                tx, account_map, "income", fb_income
            )
            pnl_id = income_account
            add_line(tx.account_id, DEBIT, currency, amount,
                     _signed(base_amount, DEBIT), rate_micro, tx.category)
            add_line(income_account, CREDIT, base_currency, base_amount,
                     _signed(base_amount, CREDIT), 1_000_000, tx.category)

        elif tx_type == EXPENSE:
            # 借 **该笔的支出分类科目**，贷 账户（钱出）
            expense_account = pnl_account_id(
                tx, account_map, "expense", fb_expense
            )
            pnl_id = expense_account
            add_line(expense_account, DEBIT, base_currency, base_amount,
                     _signed(base_amount, DEBIT), 1_000_000, tx.category)
            add_line(tx.account_id, CREDIT, currency, amount,
                     _signed(base_amount, CREDIT), rate_micro, tx.category)

        elif tx_type == TRANSFER:
            # 同币种转账：贷 转出账户，借 转入账户
            add_line(tx.account_id, CREDIT, currency, amount,
                     _signed(base_amount, CREDIT), rate_micro, tx.category)
            if to_account:
                add_line(tx.to_account_id, DEBIT, to_account.currency, amount,
                         _signed(base_amount, DEBIT), rate_micro, tx.category)

        elif tx_type == EXCHANGE:
            # 贷 转出账户（按本笔结算汇率结转），借 转入账户（按交易日中间价入账），
            # 差额进汇兑损益。
            from_base = base_amount or base_minor(amount, rate_micro)
            to_amount = int(tx.to_amount_minor or 0)
            to_currency = to_account.currency if to_account else base_currency
            to_rate = rate_for(to_currency, tx.date)
            to_base = base_minor(to_amount, to_rate) if to_amount else from_base
            gain = exchange_gain_minor(
                tx, to_account, rate_for, base_currency=base_currency
            )

            add_line(tx.account_id, CREDIT, currency, amount,
                     -from_base, rate_micro, tx.category)
            if to_account:
                add_line(tx.to_account_id, DEBIT, to_currency, to_amount,
                         to_base, to_rate, tx.category)
            if gain != 0:
                # 损失借记、收益贷记
                fx_dir = DEBIT if gain < 0 else CREDIT
                add_line(gl_fx, fx_dir, base_currency, abs(gain),
                         _signed(abs(gain), fx_dir), 1_000_000, None)

        elif tx_type == BUY:
            # 买入：贷 资金账户（**实付**金额），借 证券账户（转入数量，qty_minor，
            # 其分录行的 amount_minor 记「数量」、rate_micro 记「成交单价」）。
            # 证券腿的本位币金额取「实付」而非「数量 × 成交价」—— 手续费与前端舍入
            # 因此一并**资本化进成本基础**，差额恒为 0，不再产生 gl_fx 行。
            from_base = base_amount or base_minor(amount, rate_micro)
            qty = int(tx.qty_minor or 0)
            sec_currency = to_account.currency if to_account else base_currency
            sec_rate = int(tx.price_micro or 0) or rate_for(sec_currency, tx.date)

            add_line(tx.account_id, CREDIT, currency, amount,
                     -from_base, rate_micro, tx.category)
            if to_account:
                add_line(tx.to_account_id, DEBIT, sec_currency, qty,
                         from_base, sec_rate, tx.category)

        elif tx_type == SELL:
            # 卖出：贷 证券账户（转出数量，按**成本价**结转），借 资金账户（**实收**金额）。
            # 差额 = 实收 − 结转成本 = 已实现投资损益，落到 inc_invest（不再进 gl_fx）。
            qty = int(tx.qty_minor or 0)
            src_account = account_map.get(tx.account_id)
            sec_currency = src_account.currency if src_account else base_currency
            sec_rate = int(tx.price_micro or 0) or rate_for(sec_currency, tx.date)
            cost_base = sell_costs.get(tx.id)
            if cost_base is None:
                # 未注入成本：退回「按本次卖出价结转」（Phase 1 旧口径），损益为 0
                cost_base = to_minor(from_qty_minor(qty) * from_micro(sec_rate))
            cost_base = int(cost_base)
            to_base = base_amount or base_minor(amount, rate_micro)
            pnl = to_base - cost_base

            add_line(tx.account_id, CREDIT, sec_currency, qty,
                     -cost_base, sec_rate, tx.category)
            if to_account:
                add_line(tx.to_account_id, DEBIT, currency, amount,
                         to_base, rate_micro, tx.category)
            if pnl != 0:
                # 收益贷记、损失借记：与费用科目同一套符号约定，
                # 亏损表现为 inc_invest 的**负余额**，不另开损失科目。
                pnl_dir = CREDIT if pnl > 0 else DEBIT
                add_line(invest_account, pnl_dir, base_currency, abs(pnl),
                         _signed(abs(pnl), pnl_dir), 1_000_000, None)

        elif tx_type in SHARE_TYPES:
            # 收入分摊三型：**借 account_id / 贷 to_account_id**（与 transfer 相反）。
            # 详见模块 docstring「收入分摊」那张表 —— 方向的错在这里不会表现为
            # 凭证不平（两腿照样一借一贷），只会表现为合同负债余额反号，
            # 所以这一支必须是独立的、逐字写死的，不能复用 TRANSFER。
            if not tx.account_id or not tx.to_account_id:
                # 两条腿缺一就凑不出复合分录。宁可不出凭证，也不要出一张
                # 单腿的「配平」（少一条腿的凭证会让试算平衡表凭空挂一个差额）。
                continue
            # 贷方腿按**本位币**记账：合同负债与收入科目都是本位币科目，
            # 原币金额只留在借方腿上（本位币金额已按结算汇率折算过一次）。
            add_line(tx.account_id, DEBIT, currency, amount,
                     _signed(base_amount, DEBIT), rate_micro, tx.category)
            add_line(tx.to_account_id, CREDIT, base_currency, base_amount,
                     _signed(base_amount, CREDIT), 1_000_000, tx.category)

        elif tx_type == VOUCHER:
            # 借贷记账凭证（企业账本「记一笔」）：N 借 M 贷的腿在
            # ``voucher_lines`` 子表里，由服务层注入的回调取回。
            # 借贷平衡在**写入时**由企业模块的服务层校验（422/400 挡在
            # 落库之前）；这里信任输入直接摆腿 —— 分录行只做**转写**
            # （direction / 恒正 base_amount_minor → 有符号 base_amount_minor），
            # 不做金额算术。凭证行一条腿都没有（子表被清空）时跳过，
            # 与 SHARE_TYPES 缺腿同一取舍：宁可不出凭证，不出单腿凭证。
            rows = voucher_lines_of(tx.id) if voucher_lines_of else None
            if not rows:
                continue
            for row in rows:
                line_dir = row.direction if row.direction in (DEBIT, CREDIT) else None
                if line_dir is None or not row.account_id:
                    # 方向非法 / 科目缺失：跳过这一行（而不是猜一个方向）。
                    # 凭证少一行会被试算平衡暴露，猜错方向则静默错账。
                    continue
                line_amount = int(row.amount_minor or 0)
                line_base = int(row.base_amount_minor or 0)
                add_line(
                    row.account_id, line_dir,
                    row.currency or base_currency, line_amount,
                    _signed(line_base, line_dir),
                    int(row.rate_micro or 1_000_000),
                    None,
                )

        else:
            continue

        # 摘要：**备注优先**，没填就按业务形态自动生成（见 :func:`entry_summary`）。
        # 买卖的标的名称取**持仓科目的名字** —— 它跟着标的走（见 ledger 的
        # ``_resolve_instrument_account``），所以这里不用再回查标的注册表。
        if tx_type == BUY:
            instrument_name = account_name(tx.to_account_id)
        elif tx_type == SELL:
            instrument_name = account_name(tx.account_id)
        else:
            instrument_name = ""

        entries.append({
            "source_type": "transaction",
            "source_id": tx.id,
            "date": tx.date,
            "description": entry_summary(
                tx_type,
                note=tx.note or "",
                qty_minor=int(tx.qty_minor or 0),
                unit=kind_units.get(tx.kind or "", ""),
                instrument=instrument_name,
                account=account_name(tx.account_id),
                to_account=account_name(tx.to_account_id),
                category=account_name(pnl_id),
            ),
            "lines": lines,
        })

    # 月末结转损益凭证（按期间升序由调用方给定），追加在业务凭证之后。
    # 读取方按日期排序，插入顺序不影响任何口径。
    entries.extend(closing_entries or [])
    return entries
