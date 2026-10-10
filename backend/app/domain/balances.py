"""余额与净资产计算（后端唯一的权威实现）。

原实现散落在前端 ``app.js`` 的 ``accBalance`` / ``netWorth`` 里，且存在
「调用名 ``accountBalance`` 与定义名 ``accBalance`` 不一致」的真实缺陷；
迁移到后端后统一为这里的实现，前端只消费结果。

符号约定（与原前端保持一致）
--------------------------
* 资产类账户：``支出`` 减少余额、``收入`` 增加余额、``转出`` 减少余额、``转入`` 增加余额
* 负债类账户：乘数取 ``-1``，即 ``支出`` 增加欠款、``还款（转出）`` 减少欠款
  账户的 ``initial_balance`` 对负债类即「初始欠款」。

换汇（``exchange``）的特别之处
----------------------------
兑币的两条腿发生在**不同币种**的账户上，因此转入方不能用 ``amount_minor``
（那是转出币种金额），必须用 ``to_amount_minor``（转入币种金额）。两者缺一即回退，
以保证历史数据（``to_amount_minor`` 为 0 的旧记录）行为不变。

收入分摊（``share_*``）的特别之处
---------------------------------
「一次性收款、按月摊销」在会计上是**两笔复合分录**，既不是收支也不是转账：

* ``share_receipt`` 收款挂账 —— 借 资金账户 / 贷 合同负债
* ``share_release`` 按期摊销 —— 借 合同负债 / 贷 收入科目
* ``share_refund`` 提前终止退款 —— 借 合同负债 / 贷 资金账户

三型共用同一条腿方向约定：**借方腿恒为 ``account_id``，贷方腿恒为
``to_account_id``** —— 恰好与 ``transfer``（贷出、转入）相反，所以下面必须
另开一支，不能复用 ``TRANSFER``。

由此推出本模块的**通用腿公式**（下面三型都按它算）::

    余额变化 = 腿符号 × 科目符号 × 金额      # 腿符号：借 +1、贷 −1

* 借资金账户（asset，符号 +1）：``+A`` 钱进来了
* 贷合同负债（liability，符号 −1）：``+A`` 欠客户的更多了
* 借合同负债：``−A`` 履约义务减少
* 贷收入科目（income）：科目余额由分录反推，**不由交易法算** ⇒ 跳过

最后一条是唯一需要「跳过」的情形：收入 / 支出 / 权益科目的余额一律由
``services/journal.account_balances_minor`` 从分录反推（见
:data:`JOURNAL_ONLY_NATURES`），在 :func:`compute_balances_minor` 里碰它们
就会与分录口径打架。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Collection, Iterable, Mapping, Sequence

from .catalog import HOLDING_FLAG, WALLET_FLAG, CONTRA_FLAG, NON_FUNDING_ASSET_TYPES
from .hierarchy import leaf_ids
from .money import convert, from_micro, from_minor, from_qty_minor

#: 交易类型常量
EXPENSE = "expense"
INCOME = "income"
TRANSFER = "transfer"
EXCHANGE = "exchange"
BUY = "buy"
SELL = "sell"

#: 收入分摊模块（``modules/income_share``）的三个**系统生成**交易类型。
#:
#: 🚨 它们**刻意不进** ``services/ledger`` 的用户可建类型白名单，也**刻意不进**
#: ``schemas.TxType``：那一组是「用户在流水表单里能选的」，而这三型必须由分摊
#: 引擎按固定方向成对生成（借方腿恒为 ``account_id``），让用户手工拼一笔只会
#: 造出方向错乱的账。留着它们不进白名单，用户在流水页就**只能看、不能改** ——
#: 要改就改分摊计划，账与计划才不会分叉。
SHARE_RECEIPT = "share_receipt"
SHARE_RELEASE = "share_release"
SHARE_REFUND = "share_refund"

#: 收入分摊三型的集合。下游凡是要「这批 share_* 流水怎么处理」的分支都问它，
#: 不要各写各的字面量集合（漏一个的表现是某处静默不算它）。
SHARE_TYPES = frozenset({SHARE_RECEIPT, SHARE_RELEASE, SHARE_REFUND})

#: 参与「资产 / 负债」汇总的财务元类别。**只有这两类进净资产** ——
#: 收入 / 支出 / 权益是损益或权益科目，它们的金额已经通过资产负债表另一侧
#: 体现出来了，再计一次就是重复计算。
WORTH_NATURES = frozenset({"asset", "liability"})

#: 不走「交易法」的科目类别：它们在任何一笔交易里都不是账户方，
#: 只能由分录反推余额（见 ``services/journal.account_balances_minor``）。
JOURNAL_ONLY_NATURES = frozenset({"income", "expense", "equity", "fx"})


def is_liability_nature(nature: str | None) -> bool:
    """是否负债类 —— **只看 ``nature``**，与账户叫什么、是信用卡还是房贷无关。

    历史实现走的是 ``type in LIABILITY_TYPES``（credit / loan），这在「分类 = 账户」
    之后会出两个后果：① 收支科目的 ``type`` 是无意义的，会被当成资产算进净资产；
    ② 用户新增的负债子类型只要没登记进 ``LIABILITY_TYPES`` 就永远判不出来。
    """
    return (nature or "") == "liability"


def account_sign_of(account) -> int:
    """按**财务元类别**取流量乘数：负债类 -1，其余 +1。"""
    return -1 if is_liability_nature(getattr(account, "nature", None)) else 1


def is_worth_account(nature: str | None) -> bool:
    """是否计资产阶级 / 负债科目。"""
    return (nature or "") in WORTH_NATURES


def is_holding_account(account) -> bool:
    """是否**标的持仓科目**：后端按标的代码自动维护、承载数量与成本的那一个。

    它是一条真实的会计科目（买入的借方腿就挂在它上面，见
    ``domain/double_entry.build_journal``），但**不是用户账户** ——
    用户在买入表单里只选「资金账户 + 标的类型 + 标的」。
    因此净资产、试算平衡、持仓读模型都要**算上**它，
    而账户页 / 账户下拉 / 侧栏计数 / 结构图必须**排除**它。

    判据只看标记，不看币种：币种是证券代码的账户也可能是历史遗留的普通账户，
    「是不是持仓」这个决定由 ``services.seed.adopt_holding_accounts`` 的回填盖戳。
    """
    return bool((getattr(account, "meta_data", None) or {}).get(HOLDING_FLAG))


def is_wallet_account(account) -> bool:
    """是否**钱包母账户**：「一个真实世界账户」在界面上的那一层壳。

    壳自己不装钱（流水只挂在它的币种子账户上），它的存在是为了让「招行有
    人民币 + 美元」在底层是两个分立科目、在界面上是一张卡。
    判据同样只看标记 —— 是不是钱包由创建时的写法决定
    （``services.ledger.create_wallet`` / ``services.seed.upgrade_accounts_to_wallets``）。
    """
    return bool((getattr(account, "meta_data", None) or {}).get(WALLET_FLAG))


def is_funding_account(account, leaves: set[str] | None = None) -> bool:
    """是否资金账户（侧栏「账户 N」的计数口径）。**五重排除，缺一不可**：

    * 系统科目 —— 分录对手方，从来不是账户；
    * 非资产 / 负债类 —— 收支科目是分类，不是账户；
    * **根科目与中间层** —— 它们只是聚合文件夹。根科目尤其隐蔽：清库后它没有
      子节点，按「叶子」判据会被当成真实账户数进去，于是侧栏凭空显示「账户 2」。
      靠 ``meta_data.root`` 标记识别。
    * **标的持仓科目** —— 后端按标的自动维护（``meta_data.holding``），
      用户既不创建也不选择它；算进来会让「账户 N」跟着买过几只票一起涨。
    * **非资金资产科目** —— 预付费用 / 固定资产 / 无形资产是科目不是钱包，
      不装钱、不计数。

    :param leaves: 叶子科目 id 集合（``domain.hierarchy.leaf_ids``）。
        传 ``None`` 表示不按叶子过滤。

    **这是「算不算一个资金账户」的唯一判据。** 侧栏计数与投资模块的
    「投资现金」都走它（后者只多套一层「分组落在范围内」）。两边共用同一个函数，
    才不会出现「侧栏说 8 个账户、投资模块列了 9 个」而两边都不报错。
    """
    if account.is_system or (account.nature or "") not in WORTH_NATURES:
        return False
    if (account.meta_data or {}).get("root"):
        return False
    if is_holding_account(account):
        return False
    if is_contra_account(account):
        return False
    if (getattr(account, "type", "") or "") in NON_FUNDING_ASSET_TYPES:
        return False
    return leaves is None or account.id in leaves


def worth_leaves(accounts: Sequence, *, include_holdings: bool = False) -> list:
    """结构图 / 资产构成口径的取数集合：**未归档、非系统、资产 / 负债类、且必须是叶子**。

    五条一起过滤，少任何一条都会让结构图悄悄错（而且不报错）：

    * 剔 system —— 它们是分录对手方，不是用户持有的资产；
    * 剔 income / expense / equity —— 「分类 = 账户」之后，分类科目也有余额了，
      不剔会把结构图撑爆，并且和净资产口径打架；
    * 剔非叶子 —— 树模型特有：``资产 → 流动资产 → 招行`` 这条链上的每一层
      都带着同一笔钱，全算进来就是重复计数；
    * 剔**标的持仓科目** —— 它们是后端按标的自动维护的（``meta_data.holding``），
      用户在账户页看不到也管不着。留着会让结构图/币种分布凭空多出
      「600519 / 未分组」这种条目。

    :param include_holdings: 「资产构成」要把它**收回来** —— 股票/基金本来就是
        用户的资产，剔掉会让构成图只剩现金。而「账户结构」（按用户分组看）
        必须剔，否则会出现账户页里根本不存在的条目。这正是两个口径的**唯一差别**，
        所以做成一个开关而不是两份实现。

    原住在 ``modules/personal/domain/analytics.py``（私有函数 ``_worth_leaves``），
    2026-09-30 下沉 —— AI 面板的资产构成也要用它，但核心层不许 import 功能模块。
    """
    leaves = leaf_ids(accounts)
    return [
        a for a in accounts
        if not getattr(a, "archived", False)
        and not getattr(a, "is_system", False)
        and (getattr(a, "nature", None) or "") in WORTH_NATURES
        and a.id in leaves
        and (include_holdings or not is_holding_account(a))
    ]


def is_contra_account(account) -> bool:
    """是否**备抵科目**（累计折旧 / 累计摊销）。

    备抵科目是资产的减项，余额方向与正常资产相反。它不是资金账户，
    也不是转账对手方，只作为折旧计提的分录贷方腿。
    """
    return bool((getattr(account, "meta_data", None) or {}).get(CONTRA_FLAG))


def is_transfer_counterparty(account, leaves: set[str] | None = None) -> bool:
    """能否作为转账的对手方 —— 购置固定资产就靠它。

    比 ``is_funding_account`` 宽松：**非资金资产科目放行**（钱换成设备是资产
    内部的重分类）；比它严格的地方：备抵科目不做转账目标（它是计提的对手方，
    不是钱能流进的地方）。
    """
    if account.is_system or (account.nature or "") not in WORTH_NATURES:
        return False
    if (account.meta_data or {}).get("root"):
        return False
    if is_holding_account(account):
        return False
    if is_contra_account(account):
        return False
    return leaves is None or account.id in leaves


def fund_account_id(tx) -> str | None:
    """买卖流水的**资金腿**账户 id（买入 = 转出方，卖出 = 转入方），其余类型为 ``None``。

    为什么单给这一个字段：买卖在库里是「资金腿 ↔ 持仓科目」两条腿，哪一条落在
    ``account_id`` 属于复式记账的实现细节（数量腿在 src 还是 dst），调用方不该去猜
    —— 猜错的表现是「卖出流水显示成从某个看不见的科目收钱」。

    **这是「某笔买卖经由哪个账户」的唯一判据。** 个人模块用它回答
    「本账户买卖过哪些标的」（``_traded_holdings``），投资模块用它把持仓
    派生归属到账户集合上（``modules/investment/domain/scope.py``）。
    两边共用同一个函数，才不会出现「账户详情说你有茅台、投资页说没有」
    这种**两边都不报错**的错。
    """
    if tx.type == BUY:
        return tx.account_id
    if tx.type == SELL:
        return tx.to_account_id
    return None


# ------------------------------------------------------------------
# 账户余额 -> 本位币金额（**唯一出口**）
# ------------------------------------------------------------------
def security_value(qty_minor: int, price_micro: int) -> Decimal:
    """证券持仓的市值（本位币）：数量（×1e8）× 单价（×1e6）。"""
    return from_qty_minor(qty_minor) * from_micro(price_micro)


def account_value(
    currency: str,
    balance_minor: int,
    rate_micro: int,
    security_codes: Collection[str] = (),
) -> Decimal:
    """账户余额 → **账户自身口径**的金额（账户页 / 快照里那个 ``balance`` 字段）。

    * **证券**：余额是**数量**（``qty_minor``，×1e8）→ ``数量 × 单价``。
      证券单价隐含以本位币计价，所以这一步得到的已经是本位币金额。
    * **货币 / 其他**：余额是**原币金额**（``amount_minor``，×100）→ 直接返回，
      **不做汇率折算**。

    为什么不折算：账户页回答的是「这个账户里有多少钱」，币种账户就应当显示它自己的
    币种（500 USD 显示 500）。把折算塞进来会让「原币」与「本位币」两个口径混在一个
    字段里 —— 曾经真的这么错过：USD 账户的本期减少被乘上 7.18，
    「换汇转出 100 USD」在账户页显示成减少 718。

    需要**本位币**口径请用 :func:`net_worth_value`。
    """
    if currency in security_codes:
        return security_value(balance_minor, rate_micro)
    return from_minor(balance_minor)


def net_worth_value(
    currency: str,
    balance_minor: int,
    rate_micro: int,
    security_codes: Collection[str] = (),
) -> Decimal:
    """账户余额 → **本位币**金额（净资产口径）：与 :func:`account_value` 只差货币腿。

    货币腿必须按中间价折算，否则「资产 + 负债」会把 500 USD 当成 500 元记账。
    这两个函数**都必须**走这里，然后由调用方按需求选一个：

    ==================  ====================  ==========================
    用途                 用哪个                理由
    ==================  ====================  ==========================
    账户页 / 快照        ``account_value``     展示该账户自己币种下的余额
    净资产 / 结构统计    ``net_worth_value``   必须折成本位币才能相加
    ==================  ====================  ==========================
    """
    if currency in security_codes:
        return security_value(balance_minor, rate_micro)
    return convert(from_minor(balance_minor), rate_micro)


# ------------------------------------------------------------------
# 单次遍历算出全部账户余额
# ------------------------------------------------------------------
def compute_balances_minor(
    accounts: Sequence,
    transactions: Iterable,
    *,
    up_to=None,
) -> dict[str, int]:
    """一次遍历算出所有账户余额（最小单位整数），避免 N+1 查询。

    :param up_to: 只统计该日期（含）之前的流水；``None`` 表示全部
    """
    balances: dict[str, int] = {
        a.id: int(a.initial_balance_minor or 0) for a in accounts
    }
    #: 流量乘数按**财务元类别**取，不再看业务子类型（见 is_liability_nature 的说明）
    signs: dict[str, int] = {a.id: account_sign_of(a) for a in accounts}
    #: 🚨 损益 / 权益科目的余额**由分录反推**（见 JOURNAL_ONLY_NATURES），
    #: 不走交易法。收入分摊的贷方腿正好会落在收入科目上，所以必须显式排除，
    #: 否则同一个科目会在这里算一遍、在分录口径里再算一遍，两边慢慢漂开。
    journal_only: set[str] = {
        a.id for a in accounts if (getattr(a, "nature", "") or "") in JOURNAL_ONLY_NATURES
    }

    for tx in transactions:
        if up_to is not None and tx.date > up_to:
            continue
        amount = int(tx.amount_minor or 0)
        tx_type = tx.type
        # 换汇 / 证券交易即使本币金额为 0 也可能有数量腿需要处理
        if not amount and tx_type not in (EXCHANGE, BUY, SELL):
            continue

        src = tx.account_id
        if src in balances:
            sign = signs[src]
            if tx_type == EXPENSE:
                balances[src] -= sign * amount
            elif tx_type == INCOME or tx_type in SHARE_TYPES:
                # 收入分摊三型：**借方腿恒为 account_id**，与 income 同方向 ——
                # 收款时钱进资金账户，摊销 / 退款时钱从合同负债流出。
                balances[src] += sign * amount
            elif tx_type in (TRANSFER, EXCHANGE, BUY):
                # 转出方：转账 / 换汇 / 买入都让金额离开账户
                balances[src] -= sign * amount
            elif tx_type == SELL:
                # 卖出：转出的是证券**数量**（qty_minor）
                balances[src] -= sign * int(tx.qty_minor or 0)

        if tx_type in SHARE_TYPES:
            # **贷方腿恒为 to_account_id**（与 transfer 相反，故另开一支）。
            # 按通用腿公式「贷记 = −科目符号 × 金额」更新：
            #   贷合同负债（−1）⇒ +A  义务增加（收款挂账）
            #   贷资金账户（+1）⇒ −A  钱退给客户（提前终止退款）
            # 收入科目（摊销确认那条腿）余额由分录反推，跳过。
            dst = tx.to_account_id
            if dst in balances and dst not in journal_only:
                balances[dst] -= signs[dst] * amount
        elif tx_type in (TRANSFER, EXCHANGE):
            dst = tx.to_account_id
            if dst in balances:
                # 转入方金额：转账即同币种金额；换汇是「转入币种」金额，缺失时回退
                moved = int(tx.to_amount_minor or 0) or amount
                balances[dst] += signs[dst] * moved
        elif tx_type in (BUY, SELL):
            dst = tx.to_account_id
            if dst in balances:
                if tx_type == BUY:
                    # 买入：转入证券账户的是**数量**
                    balances[dst] += signs[dst] * int(tx.qty_minor or 0)
                else:
                    # 卖出：转入资金账户的是**金额**
                    balances[dst] += signs[dst] * amount

    return balances


# ------------------------------------------------------------------
# 净资产
# ------------------------------------------------------------------
def compute_net_worth(
    accounts: Sequence,
    balances_minor: Mapping[str, int],
    rate_micro: Mapping[str, int],
    *,
    security_codes: frozenset[str] = frozenset(),
) -> dict[str, Decimal]:
    """按账户标的折算后汇总资产 / 负债 / 净资产。

    三重过滤，省掉任何一条都会让结果悄悄错，而且不报错：

    1. **跳过系统科目**（``is_system``）—— 它们是分录的对手方，不是用户持有的资产；
    2. **只认 asset / liability 两类**（``WORTH_NATURES``）—— 收入 / 支出 / 权益科目
       的金额已经通过另一侧体现，再计一次就是重复计算；
    3. **只按叶子聚合**（``hierarchy.leaf_ids``）—— 有了科目树之后，
       「资产 → 流动资产 → 招行」这条链上每一层都带着同一笔钱，全加起来会翻好几倍。
       这是树模型引入的新口径，也是最容易被漏掉的一条。

    :param security_codes: 证券标的代码集合。命中时该账户余额是**数量**（qty_minor，×1e8）
        按「数量 × 单价」估值；未命中时余额是**金额**（amount_minor，×100）按汇率折算。
        两者最后都落到本位币金额再相加 —— 这正是「数量不与金额同维求和」的防线
        （见 `docs/核心/标的与持仓模型.md` §四 P4）。
    """
    from .hierarchy import leaf_ids

    assets = Decimal("0")
    liabilities = Decimal("0")
    leaves = leaf_ids(accounts)

    for acc in accounts:
        nature = getattr(acc, "nature", None)
        if not is_worth_account(nature):
            continue
        if getattr(acc, "is_system", False):
            continue
        if acc.id not in leaves:
            continue
        balance = balances_minor.get(acc.id, 0)
        amount = net_worth_value(
            acc.currency, balance, rate_micro.get(acc.currency, 1_000_000),
            security_codes,
        )
        if is_liability_nature(nature):
            liabilities += amount
        else:
            assets += amount

    return {
        "assets": assets,
        "liab": liabilities,
        "net": assets - liabilities,
    }
