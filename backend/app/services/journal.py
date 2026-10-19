"""分录的**读取**口径：由 ``journal_lines`` 反推科目余额、试算平衡与凭证明细。

与 :mod:`journaling` 的分工
--------------------------
``journaling.py`` 是**写**（全量清空重建分录）；本模块是**读**，两者不要混。

读分录的第二个先例
------------------
项目里第一个读分录的是 :mod:`fx_pnl`（只取 ``gl_fx`` 一行科目，算汇兑损益）。
本模块是第一个**读全账**的：试算平衡、系统科目余额、凭证明细都从这里取数。

为什么需要它
------------
``domain/balances.py::compute_balances_minor`` 是逐笔遍历 **transactions** 算余额的，
只认 ``account_id`` / ``to_account_id``。系统科目（收入汇总 / 费用汇总 / 汇兑损益 /
期初权益）在任何一笔交易里都不是账户方，它们**只作为对手方出现在分录里**，
所以按交易法算出来永远是 0 —— 表现为「账户页那张汇兑损益卡片余额是 0」。

本模块提供第二条口径：**由分录反推**。配合 ``double_entry`` 里的期初建账凭证，
两条口径对**真实账户**必须给出同一个数（smoke 里有断言）。

哪些科目只有这一条口径见 :func:`nontransaction_balances_minor` ——
「分类 = 账户」之后收入 / 支出叶子科目也进了这个行列。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from ..db.models import VoucherLine
from ..domain.balances import (
    JOURNAL_ONLY_NATURES,
    is_holding_account,
    is_worth_account,
)
from ..domain.catalog import CURRENCY_KIND, CURRENCY_KIND_LABEL, NATURE_PREFIX
from ..domain.double_entry import CLOSING, INITIAL, balance_direction
from ..domain.money import from_micro, from_minor, from_qty_minor
from ..repositories.repos import Repositories

ZERO = 0


# ------------------------------------------------------------------
# 由分录反推科目余额
# ------------------------------------------------------------------
def account_balances_minor(
    repos: Repositories,
    *,
    as_of: dt.date | None = None,
) -> dict[str, int]:
    """由分录反推各科目余额（最小单位）。

    返回值已按**科目余额方向**摆正：正数 = 余额落在该科目的正常方向
    （资产 / 费用在借方，负债 / 权益 / 收入 / 汇兑损益在贷方）。
    因此对真实账户来说，它与 ``compute_balances_minor`` 的符号含义一致。

    ``as_of`` 为「截至某日」（含）。期初建账凭证的日期是 ``OPENING_DATE`` 哨兵，
    任何 ``as_of`` 都不会漏掉它。
    """
    natures = {a.id: a.nature for a in repos.accounts.list()}
    signed: dict[str, int] = {}
    for account_id, value in repos.journal.lines_with_account(date_to=as_of):
        signed[account_id] = signed.get(account_id, 0) + int(value or 0)
    return {
        account_id: value * balance_direction(natures.get(account_id))
        for account_id, value in signed.items()
    }


def nontransaction_balances_minor(
    repos: Repositories,
    *,
    as_of: dt.date | None = None,
) -> dict[str, int]:
    """:func:`account_balances_minor` 里**「不参与交易法」的那部分科目**的余额。

    ``services/balances`` 用它给这些科目补上真实余额；资金类账户仍走交易法
    （两条口径结果一致，但交易法少一次全表扫描）。

    哪些科目算进来，由三条**互补**的规则决定（缺一不可）：

    * ``is_system`` —— ``gl_fx`` / ``gl_equity`` / ``gl_closing`` 这类纯分录科目；
    * ``nature in JOURNAL_ONLY_NATURES`` —— 「分类 = 账户」改造后,
      **收入 / 支出叶子科目也是不走交易法的**（它们只在分录里当对手方，
      ``transactions.account_id`` 永远指向资金账户）。少了这条，
      账户页里所有分类科目的余额都会显示成 0。
    * **出现在借贷凭证行里的科目**（企业账本）—— 凭证流水的
      ``account_id`` / ``to_account_id`` 恒空，交易法永远看不到它的腿；
      应收账款 / 库存商品这类**资产 / 负债**科目只有分录这一条余额来源。
      少了这条，企业账本的科目余额与试算平衡会**静默漂开**（两边都不报错）。
      判据不是「账本是不是企业」而是「有没有凭证行落到这个科目」——
      口径跟着数据走，不跟着账本类型走。
    """
    rows = repos.accounts.list()
    # 凭证行落到的科目（一次按表查，不逐科目扫）
    vouchered: set[str] = set()
    if repos.ledger_id:
        vouchered = {
            r[0] for r in repos.session.execute(
                select(VoucherLine.account_id).where(
                    VoucherLine.ledger_id == repos.ledger_id,
                    VoucherLine.account_id.isnot(None),
                ).distinct()
            ).all()
        }
    target = {
        a.id for a in rows
        if a.is_system
        or (a.nature or "") in JOURNAL_ONLY_NATURES
        or a.id in vouchered
    }
    return {
        account_id: value
        for account_id, value in account_balances_minor(repos, as_of=as_of).items()
        if account_id in target
    }


# ------------------------------------------------------------------
# 试算平衡表
# ------------------------------------------------------------------
def trial_balance(repos: Repositories, *, as_of: dt.date | None = None) -> dict:
    """试算平衡表：逐科目借方合计 / 贷方合计 / 余额，并校验全账借贷相等。

    左侧（借）与右侧（贷）总额相等是复式记账的**结构性保证**，
    但只有当期初余额也入了账时才真正成立 —— 见 ``double_entry`` 的期初建账。
    因此本表可以作为长期的账务健康检查：``balanced`` 为 ``False`` 就说明有凭证没配平。

    :param as_of: 截至日期（含）；``None`` 表示全部
    """
    accounts = repos.accounts.list()
    info = {a.id: a for a in accounts}

    debit: dict[str, int] = {}
    credit: dict[str, int] = {}
    for account_id, value in repos.journal.lines_with_account(date_to=as_of):
        amount = int(value or 0)
        if amount >= 0:
            debit[account_id] = debit.get(account_id, 0) + amount
        else:
            credit[account_id] = credit.get(account_id, 0) - amount

    rows: list[dict] = []
    total_debit = 0
    total_credit = 0
    for account_id in sorted(set(debit) | set(credit)):
        acc = info.get(account_id)
        d = debit.get(account_id, 0)
        c = credit.get(account_id, 0)
        direction = balance_direction(acc.nature if acc else None)
        balance = (d - c) * direction
        total_debit += d
        total_credit += c
        rows.append({
            "accountId": account_id,
            "name": acc.name if acc else account_id,
            "nature": acc.nature if acc else "",
            "isSystem": bool(acc.is_system) if acc else False,
            "currency": acc.currency if acc else "",
            "debit": from_minor(d),
            "credit": from_minor(c),
            "balance": from_minor(balance),
        })

    return {
        "asOf": as_of,
        "rows": rows,
        "totals": {
            "debit": from_minor(total_debit),
            "credit": from_minor(total_credit),
            "diff": from_minor(total_debit - total_credit),
        },
        "balanced": total_debit == total_credit,
    }


# ------------------------------------------------------------------
# 凭证号
# ------------------------------------------------------------------
#: 凭证号前缀（会计实务里的「字」）：按来源区分，一眼看出这张是哪来的
VOUCHER_PREFIX = {INITIAL: "期初", CLOSING: "结转", "reconcile": "对账"}
DEFAULT_VOUCHER_PREFIX = "记"
#: 凭证号里序号的位数，不足补 0（记-202608-0001）
VOUCHER_SEQ_WIDTH = 4


def voucher_numbers(repos: Repositories) -> dict[str, dict]:
    """全账凭证号：按会计期间（月）分组，期内按「日期 → 单据创建时间 → 单据 id」升序编号。

    凭证号**不落库**，每次读取时现算。原因：分录是全量重建的（``rebuild_journal``
    先清空再写回），持久化一个自增列每次重建都得重排一遍；而排序键本身是确定的 ——
    只要账没变，算出来的号就不会变。

    🚨 **排序键是「单据」的字段，不是凭证 id**（见 ``repos._SOURCE_CREATED_AT``）：
    凭证 id 是重建时现生成的随机串，拿它排序会让同一天几张凭证的号每次写操作后互换。

    期初建账凭证的日期是 ``OPENING_DATE`` 哨兵（1970-01-01），它不属于任何会计
    期间，因此单独成组：前缀「期初」且不带期间段，避免显示成「记-197001-0001」。

    :return: ``{凭证 id: {"no", "seq", "period", "prefix"}}``；``period`` 形如 ``202608``
    """
    numbers: dict[str, dict] = {}
    counters: dict[tuple[str, str], int] = {}

    for entry_id, date, source_type in repos.journal.ordered_heads():
        prefix = VOUCHER_PREFIX.get(source_type, DEFAULT_VOUCHER_PREFIX)
        period = "" if source_type == INITIAL else f"{date.year:04d}{date.month:02d}"
        key = (prefix, period)
        seq = counters.get(key, 0) + 1
        counters[key] = seq

        tail = str(seq).zfill(VOUCHER_SEQ_WIDTH)
        numbers[entry_id] = {
            "no": f"{prefix}-{period}-{tail}" if period else f"{prefix}-{tail}",
            "seq": seq,
            "period": period,
            "prefix": prefix,
        }
    return numbers


# ------------------------------------------------------------------
# 凭证明细
# ------------------------------------------------------------------
def _trade_leg_labels(
    line_rows: list,
    source_type: str,
    by_id: dict,
    code_kinds: dict,
    kind_labels: dict,
) -> dict[int, dict]:
    """买卖凭证两条腿的**显示名**（其余凭证返回空 dict，调用方退回科目本名）。

    项目里「分类 = 账户、账户 = 科目」，买卖不过是同一个账户下「股票 / 基金…」
    与「现金」两种形态之间的移动，所以科目列写成 ``现金钱包·股票`` /
    ``现金钱包·现金`` —— **两条腿的账户名都是用户选的那个资金账户**
    （买入的付款方 / 卖出的收款方），区分它们的是**腿类型**：
    持仓腿取那只标的的类型名（来自 ``instrument_kinds`` 目录），资金腿恒为「现金」。

    判据不是「交易类型是不是 buy / sell」，而是「这张凭证里有没有持仓科目」：
    持仓科目由后端按标的自动维护（``meta_data.holding``），用户看不见也选不到，
    它一出现就说明这是买卖 —— 这样连导入 / 历史遗留凭证也不会被误判。
    """
    if source_type != "transaction":
        return {}

    holding = {i for i, row in enumerate(line_rows) if is_holding_account(by_id.get(row[0]))}
    if not holding:
        return {}

    # 资金腿 = 这笔买卖实际收付的那个账户。**不能简单地取「另一条腿」**：
    # 卖出凭证还有一条「理财收益」（income 性质），得按资金账户口径筛出来。
    fund = next(
        (i for i, row in enumerate(line_rows)
         if i not in holding
         and is_worth_account(getattr(by_id.get(row[0]), "nature", None))),
        None,
    )
    fund_name = ""
    if fund is not None:
        fund_name = getattr(by_id.get(line_rows[fund][0]), "name", "") or ""

    out: dict[int, dict] = {}
    for index, row in enumerate(line_rows):
        if index in holding:
            # 行的 ``currency`` 就是标的代码，据此问出腿类型
            kind = code_kinds.get(row[2], CURRENCY_KIND)
            suffix = kind_labels.get(kind) or kind
            out[index] = {
                "holding": True,
                "label": f"{fund_name}·{suffix}" if fund_name and suffix else "",
            }
        elif index == fund:
            name = getattr(by_id.get(row[0]), "name", "") or ""
            out[index] = {"label": f"{name}·{CURRENCY_KIND_LABEL}" if name else ""}
    return out


def entries(
    repos: Repositories,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    q: str | None = None,
    source_type: str | None = None,
    account_id: str | None = None,
    page: int = 0,
    page_size: int = 20,
) -> dict:
    """凭证明细（按日期倒序），每张凭证带「借贷是否配平」与凭证号。

    支持按摘要关键词 ``q`` 模糊搜索、来源类型 ``source_type`` 筛选、
    科目 ``account_id`` 筛选，以及 ``page``/``page_size`` 分页加载。

    收支类科目（income/expense）的 label 自动加上"收入-"/"支出-"前缀，
    买卖凭证腿的合成 label 优先，前缀化仅作用于无特殊 label 的收支行。

    期初建账凭证的 ``sourceId`` 形如 ``initial:<账户id>``，``sourceType`` 为 ``initial``；
    业务流水的 ``sourceType`` 为 ``transaction``，``sourceId`` 即 ``transactions.id``。
    """
    accounts = repos.accounts.list()
    names = {a.id: a.name for a in accounts}
    natures = {a.id: a.nature for a in accounts}
    by_id = {a.id: a for a in accounts}
    kinds = repos.instrument_kinds.list()
    kind_labels = {k.code: k.name for k in kinds}
    kind_labels[CURRENCY_KIND] = CURRENCY_KIND_LABEL
    kind_units = {k.code: (k.unit or "") for k in kinds}
    code_kinds = {c.code: (c.kind or CURRENCY_KIND) for c in repos.currencies.list()}
    numbers = voucher_numbers(repos)

    total_count = repos.journal.count_entries(
        date_from=date_from, date_to=date_to,
        q=q, source_type=source_type, account_id=account_id,
    )
    offset = page * page_size

    items: list[dict] = []
    unbalanced = 0

    for head, line_rows in repos.journal.entries_with_lines(
        date_from=date_from, date_to=date_to,
        q=q, source_type=source_type, account_id=account_id,
        limit=page_size, offset=offset,
    ):
        entry_id, date, source_type_, source_id, description = head
        legs = _trade_leg_labels(line_rows, source_type_, by_id, code_kinds, kind_labels)
        lines: list[dict] = []
        signed_total = 0
        debit_minor = 0
        credit_minor = 0

        for index, (account_id_, direction, currency, amount_minor,
                    base_amount_minor, rate_micro, category) in enumerate(line_rows):
            base = int(base_amount_minor or 0)
            signed_total += base
            if base >= 0:
                debit_minor += base
            else:
                credit_minor -= base
            leg = legs.get(index) or {}
            account_name = names.get(account_id_, account_id_)
            is_qty = bool(leg.get("holding"))
            leg_label = leg.get("label")
            if leg_label:
                label = leg_label
            else:
                nature = natures.get(account_id_)
                prefix = NATURE_PREFIX.get(nature, "")
                label = f"{prefix}{account_name}" if prefix else account_name
            lines.append({
                "accountId": account_id_,
                "accountName": account_name,
                "label": label,
                "direction": direction,
                "currency": currency,
                "amount": from_qty_minor(amount_minor) if is_qty else from_minor(amount_minor),
                "isQty": is_qty,
                "unit": kind_units.get(code_kinds.get(currency, ""), "") if is_qty else "",
                "baseAmount": from_minor(abs(base)),
                "baseSigned": from_minor(base),
                "rate": from_micro(rate_micro),
                "category": category,
            })

        balanced = signed_total == 0
        if not balanced:
            unbalanced += 1
        voucher = numbers.get(entry_id) or {}
        items.append({
            "id": entry_id,
            "voucherNo": voucher.get("no", ""),
            "voucherSeq": voucher.get("seq", 0),
            "voucherPeriod": voucher.get("period", ""),
            "date": date,
            "sourceType": source_type_,
            "sourceId": source_id,
            "isOpening": source_type_ == INITIAL,
            "description": description,
            "lines": lines,
            "debit": from_minor(debit_minor),
            "credit": from_minor(credit_minor),
            "balanced": balanced,
        })

    total_pages = (total_count + page_size - 1) // page_size if page_size > 0 else 0

    return {
        "items": items,
        "count": total_count,
        "totalPages": total_pages,
        "page": page,
        "pageSize": page_size,
        "unbalanced": unbalanced,
    }
