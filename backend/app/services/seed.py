"""首次启动的引导数据（基础目录 + 示例账本）。

与迁移前 ``app.js`` 的 ``defaultDB`` / ``seedTransactions`` /
``seedInstallments`` / ``seedReconciliations`` 一一对应，保证用户体验连续。
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy.orm import Session

from ..domain.catalog import (
    CATEGORY_TREE,
    DEFAULT_ACCOUNTS,
    DEFAULT_CURRENCIES,
    DEFAULT_GROUPS,
    DEFAULT_PARTIES,
    DEFAULT_TAGS,
    LEGACY_CATEGORY_IDS,
    ROOT_ACCOUNTS,
    SYSTEM_ACCOUNTS,
    nature_for_type,
)
from ..domain.cost_basis import DEFAULT_METHOD as DEFAULT_COST_METHOD
from ..domain.double_entry import base_minor
from ..domain.installments import fee_rate_from_percent
from ..domain.money import from_micro, from_minor, to_minor, to_micro
from ..repositories.repos import Repositories

#: 示例流水（date, type, accountId, toAccountId, amount, currency, category, partyId, tagIds, note, installmentId）
SEED_TRANSACTIONS: list[dict] = [
    # ---- 七月 ----
    {"date": "2026-07-02", "type": "expense", "accountId": "a_cmbcc", "amount": "89.50", "category": "exp_food_lunch", "partyId": "p_starbucks", "tagIds": ["t_cut"], "note": "冰美式 + 早餐"},
    {"date": "2026-07-03", "type": "expense", "accountId": "a_alipay", "amount": "62", "category": "trans", "partyId": "p_didi", "tagIds": [], "note": "打车回家"},
    {"date": "2026-07-05", "type": "expense", "accountId": "a_wechat", "amount": "34.80", "category": "exp_food_lunch", "partyId": "p_meituan", "tagIds": ["t_cut"], "note": "午餐"},
    {"date": "2026-07-06", "type": "income", "accountId": "a_cmb", "amount": "18500", "category": "salary", "partyId": "p_company", "tagIds": [], "note": "6月工资"},
    {"date": "2026-07-08", "type": "expense", "accountId": "a_alipay", "amount": "1280", "category": "shop", "partyId": "p_hema", "tagIds": ["t_req"], "note": "周末采购"},
    {"date": "2026-07-10", "type": "expense", "accountId": "a_cmb", "amount": "3500", "category": "house", "partyId": "p_landlord", "tagIds": ["t_req"], "note": "7月房租"},
    {"date": "2026-07-12", "type": "transfer", "accountId": "a_cmb", "toAccountId": "a_cmbcc", "amount": "2000", "category": "other", "tagIds": [], "note": "还信用卡"},
    {"date": "2026-07-15", "type": "expense", "accountId": "a_cmbcc", "amount": "266.66", "category": "other", "partyId": "p_apple", "tagIds": ["t_inst", "t_big"], "note": "iPhone 分期 第7期", "installmentId": "inst_iphone"},
    {"date": "2026-07-18", "type": "expense", "accountId": "a_alipay", "amount": "120", "category": "fun", "tagIds": [], "note": "电影"},
    {"date": "2026-07-22", "type": "expense", "accountId": "a_cmb", "amount": "380", "category": "trans", "partyId": "p_sinopec", "tagIds": ["t_req"], "note": "加油"},
    {"date": "2026-07-25", "type": "expense", "accountId": "a_wechat", "amount": "88", "category": "learn", "tagIds": ["t_study"], "note": "电子书"},
    {"date": "2026-07-28", "type": "expense", "accountId": "a_alipay", "amount": "599.83", "category": "other", "partyId": "p_lockfit", "tagIds": ["t_heal", "t_inst"], "note": "健身分期 第3期", "installmentId": "inst_lockfit"},
    # ---- 八月 ----
    {"date": "2026-08-02", "type": "expense", "accountId": "a_alipay", "amount": "218", "category": "shop", "partyId": "p_hema", "tagIds": ["t_req"], "note": "日用品"},
    {"date": "2026-08-05", "type": "income", "accountId": "a_cmb", "amount": "18500", "category": "salary", "partyId": "p_company", "tagIds": [], "note": "7月工资"},
    {"date": "2026-08-06", "type": "expense", "accountId": "a_cmbcc", "amount": "520", "category": "exp_food_lunch", "partyId": "p_meituan", "tagIds": ["t_cut"], "note": "招待朋友"},
    {"date": "2026-08-08", "type": "transfer", "accountId": "a_alipay", "toAccountId": "a_yuerj", "amount": "5000", "category": "other", "tagIds": [], "note": "转余额宝"},
    {"date": "2026-08-10", "type": "expense", "accountId": "a_cmb", "amount": "3500", "category": "house", "partyId": "p_landlord", "tagIds": ["t_req"], "note": "8月房租"},
    {"date": "2026-08-11", "type": "expense", "accountId": "a_alipay", "amount": "380", "category": "social", "partyId": "p_mom", "tagIds": ["t_fam"], "note": "家用"},
    {"date": "2026-08-13", "type": "expense", "accountId": "a_cmbcc", "amount": "266.66", "category": "other", "partyId": "p_apple", "tagIds": ["t_inst", "t_big"], "note": "iPhone 分期 第8期", "installmentId": "inst_iphone"},
    {"date": "2026-08-15", "type": "expense", "accountId": "a_wechat", "amount": "1083.33", "category": "other", "partyId": "p_jd", "tagIds": ["t_big", "t_inst"], "note": "笔记本分期 第5期", "installmentId": "inst_jd"},
    {"date": "2026-08-20", "type": "income", "accountId": "a_yuerj", "amount": "86.50", "category": "invest", "tagIds": [], "note": "余额宝收益"},
    {"date": "2026-08-22", "type": "expense", "accountId": "a_cmb", "amount": "199", "category": "tel", "tagIds": ["t_req"], "note": "话费"},
    {"date": "2026-08-28", "type": "expense", "accountId": "a_alipay", "amount": "599.83", "category": "other", "partyId": "p_lockfit", "tagIds": ["t_heal", "t_inst"], "note": "健身分期 第4期", "installmentId": "inst_lockfit"},
    {"date": "2026-08-30", "type": "expense", "accountId": "a_cmb", "amount": "980", "category": "shop", "partyId": "p_jd", "tagIds": ["t_big"], "note": "家电"},
    # ---- 九月 ----
    {"date": "2026-09-01", "type": "expense", "accountId": "a_cmbcc", "amount": "266.66", "category": "other", "partyId": "p_apple", "tagIds": ["t_inst", "t_big"], "note": "iPhone 分期 第9期", "installmentId": "inst_iphone"},
    {"date": "2026-09-03", "type": "expense", "accountId": "a_alipay", "amount": "78", "category": "exp_food_lunch", "partyId": "p_meituan", "tagIds": ["t_cut"], "note": "午餐"},
    {"date": "2026-09-05", "type": "income", "accountId": "a_cmb", "amount": "18650", "category": "salary", "partyId": "p_company", "tagIds": [], "note": "8月工资 + 津贴"},
    {"date": "2026-09-07", "type": "expense", "accountId": "a_cmbcc", "amount": "45", "category": "exp_food_coffee", "partyId": "p_starbucks", "tagIds": ["t_cut"], "note": "咖啡"},
    {"date": "2026-09-08", "type": "transfer", "accountId": "a_cmb", "toAccountId": "a_huabei", "amount": "1200", "category": "other", "tagIds": [], "note": "还花呗"},
    {"date": "2026-09-09", "type": "expense", "accountId": "a_alipay", "amount": "1680", "category": "shop", "partyId": "p_hema", "tagIds": ["t_req"], "note": "中秋礼品"},
    {"date": "2026-09-10", "type": "expense", "accountId": "a_cmb", "amount": "3500", "category": "house", "partyId": "p_landlord", "tagIds": ["t_req"], "note": "9月房租"},
    {"date": "2026-09-11", "type": "expense", "accountId": "a_cmbcc", "amount": "312", "category": "fun", "tagIds": [], "note": "演唱会门票"},
    {"date": "2026-09-12", "type": "expense", "accountId": "a_wechat", "amount": "1083.33", "category": "other", "partyId": "p_jd", "tagIds": ["t_big", "t_inst"], "note": "笔记本分期 第6期", "installmentId": "inst_jd"},
    {"date": "2026-09-13", "type": "expense", "accountId": "a_alipay", "amount": "42", "category": "exp_food_lunch", "partyId": "p_meituan", "tagIds": [], "note": "早餐"},
    {"date": "2026-09-13", "type": "expense", "accountId": "a_cmb", "amount": "186", "category": "shop", "tagIds": [], "note": "书籍"},
    # ---- 外币示例 ----
    {"date": "2026-09-05", "type": "income", "accountId": "a_usd", "amount": "1200", "currency": "USD", "category": "inc_other", "tagIds": [], "note": "美金入账"},
    {"date": "2026-09-09", "type": "expense", "accountId": "a_usd", "amount": "158.40", "currency": "USD", "category": "shop", "tagIds": [], "note": "Amazon 购物"},
    {"date": "2026-09-11", "type": "expense", "accountId": "a_hkd", "amount": "680", "currency": "HKD", "category": "exp_food_lunch", "tagIds": [], "note": "香港堂食"},
]

#: 示例分期计划
SEED_INSTALLMENTS: list[dict] = [
    {"id": "inst_iphone", "name": "iPhone 16 Pro", "partyId": "p_apple", "accountId": "a_cmbcc",
     "totalAmount": "7999", "periods": 12, "paidPeriods": 3, "startDate": "2026-01-15",
     "interval": "monthly", "feeRate": "0", "category": "other",
     "tagIds": ["t_inst", "t_big"], "note": "苹果官网 24期免息 - 已记录9个月", "status": "active"},
    {"id": "inst_lockfit", "name": "乐刻运动年卡", "partyId": "p_lockfit", "accountId": "a_alipay",
     "totalAmount": "3599", "periods": 6, "paidPeriods": 2, "startDate": "2026-05-28",
     "interval": "monthly", "feeRate": "0", "category": "other",
     "tagIds": ["t_inst", "t_heal"], "note": "", "status": "active"},
    {"id": "inst_jd", "name": "联想笔记本电脑", "partyId": "p_jd", "accountId": "a_cmbcc",
     "totalAmount": "12999", "periods": 12, "paidPeriods": 5, "startDate": "2026-04-12",
     "interval": "monthly", "feeRate": "0", "category": "other",
     "tagIds": ["t_inst", "t_big"], "note": "京东白条12期", "status": "active"},
]

#: 示例对账记录
SEED_RECONCILIATIONS: list[dict] = [
    {"accountId": "a_cmb", "date": "2026-08-31", "statementBalance": "52120.50",
     "status": "balanced", "note": "招商银行8月账单"},
    {"accountId": "a_alipay", "date": "2026-09-05", "statementBalance": "1842.50",
     "status": "diff", "note": "支付宝余额对账：差37.5元，疑为转账在途"},
]


def _category_id(raw: str | None) -> str:
    """示例数据里的历史短码 -> 科目树上的账号 id。

    ``transactions.category`` 在「分类 = 账户」之后存的就是 ``accounts.id``，
    这里只在**灌种子**这一处做一次转换；已经是账号 id 的值原样返回，
    所以示例数据将来直接写 ``exp_food`` 也能正常工作。

    歧义提醒：旧 schema 里收支两棵树都用了 ``other`` 这个短码，映射表把它定为
    ``exp_other``。唯一一笔收入的「其他」（美金入账）已显式改写成 ``inc_other``。
    """
    value = raw or "other"
    return LEGACY_CATEGORY_IDS.get(value, value)


# ------------------------------------------------------------------
# 引导
# ------------------------------------------------------------------
def seed_reference_data(repos: Repositories) -> None:
    """写入基础目录（币种 / 分组 / 标签 / 交易对象 / 系统科目），缺失则补。"""
    for cur in DEFAULT_CURRENCIES:
        if not repos.currencies.exists(cur["code"]):
            repos.currencies.create({
                "code": cur["code"],
                "name": cur["name"],
                "symbol": cur["symbol"],
                "rate_micro": to_micro(cur["rate"]),
            })

    # 回填老库 currencies.kind：ALTER TABLE ADD COLUMN 不带 default，老行 kind 为 NULL
    for cur in repos.currencies.list():
        if not cur.kind:
            cur.kind = "currency"

    # 同理回填 settings.cost_method：这一列同样是 ADD COLUMN 补出来的，
    # 老库那一行的值是 NULL，不回填的话设置页下拉框空白、成本账本却会静默用默认值
    # —— 「靠创建时打的标记识别的行，必须配一条回填路径」。
    setting = repos.settings.get_singleton()
    if not setting.cost_method:
        setting.cost_method = DEFAULT_COST_METHOD

    for group in DEFAULT_GROUPS:
        if not repos.groups.exists(group["id"]):
            repos.groups.create({
                "id": group["id"],
                "name": group["name"],
                "color": group["color"],
                "sort": group["sort"],
            })

    for tag in DEFAULT_TAGS:
        if not repos.tags.exists(tag["id"]):
            repos.tags.create({"id": tag["id"], "name": tag["name"], "color": tag["color"]})

    _ensure_system_accounts(repos)
    #: 科目树的骨架（五个根 + 分类树）与币种 / 分组同级：**无论用户有没有账本**
    #: 都要补齐。否则一个只建过自己账户的用户，记账时会挑不到任何分类。
    seed_account_tree(repos)

    repos.settings.get_singleton()
    repos.session.flush()


#: 「分类 = 账户」之前由 ``gl_income`` / ``gl_expense`` 承担收支汇总，
#: 改造后它们不再参与任何分录。**老库里这两行还在**，不处理就会一直出现在
#: 账户页的「系统科目」分组里，变成一个点不开也删不掉的历史残留。
#: 只归档不删除：万一哪个库还有指向它们的分录行，删了会把试算平衡打歪，
#: 归档则是可逆的、且不影响余额计算。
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
    """补齐系统科目（汇兑损益 / 期初权益 / 结转损益）。

    ``gl_income`` / ``gl_expense`` 已退役 —— 收入 / 支出各自成树，两棵树的根
    （``root_income`` / ``root_expense``）就承担了「本期合计」的职责。
    """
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


def seed_account_tree(repos: Repositories) -> None:
    """补齐**五个根科目**与**分类树**（收入 / 支出两棵）。

    顺序必须先根后叶，否则子科目的外键找不到父 —— SQLite 默认不检查外键，
    会让孤儿节点静默挂在树上（PostgreSQL 则会直接报外键错误，两种库表现不一致）。

    分类科目是**叶子才记账**约定下的普通 Account：``type`` 固定 ``none``
    （它只在资金账户上有意义），``nature`` 由所属树决定，
    ``currency`` 跟随本位币（收支持平一律用本位币结转）。
    """
    base = repos.settings.get_singleton().base_currency

    #: 科目树的 nature 只能靠父节点传下来（同一棵树内类别必须一致）。
    #: CATEGORY_TREE 是**按父亲在前**的顺序书写的，边写边记表即可，
    #: 不需要额外维护一张「哪个二级科目属于哪棵树」的映射。
    natures: dict[str, str] = {item["id"]: item["nature"] for item in ROOT_ACCOUNTS}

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
            #: 打上「根科目」标记：它在没有子节点时也是叶子，若不标注就会被
            #: 侧栏「账户 N」当成真实账户数进去（清库后凭空显示「账户 2」）
            "meta_data": {"root": True},
        })

    #: **回填根科目标记**。老库里的五个根先于 ``meta_data.root`` 存在，
    #: 上面的 ``continue`` 会跳过它们，于是它们既没有标记、又因为没有子节点
    #: 而满足「叶子」判据 —— 侧栏「账户 N」会凭空多出「资产 / 负债」两条。
    #: （真实库上就是这样漏的：9 个账户里混进 2 个根科目。）
    for item in ROOT_ACCOUNTS:
        row = repos.accounts.get(item["id"])
        if row is not None and not (row.meta_data or {}).get("root"):
            row.meta_data = {**(row.meta_data or {}), "root": True}

    for item in CATEGORY_TREE:
        if repos.accounts.exists(item["id"]):
            continue
        nature = natures.get(item["parent"]) or natures["root_expense"]
        natures[item["id"]] = nature
        repos.accounts.create({
            "id": item["id"],
            "name": item["name"],
            "type": "none",
            "nature": nature,
            "is_system": False,
            "currency": base,
            "parent_id": item["parent"],
            "sort": item["sort"],
            "icon": item["ic"],
            "initial_balance_minor": 0,
            "archived": False,
        })

    repos.session.flush()


def seed_demo_ledger(repos: Repositories) -> None:
    """写入完整示例账本：账户 + 对象 + 流水 + 分期 + 对账。"""
    seed_reference_data(repos)

    for acc in DEFAULT_ACCOUNTS:
        if not repos.accounts.exists(acc["id"]):
            repos.accounts.create({
                "id": acc["id"],
                "name": acc["name"],
                "type": acc["type"],
                "nature": acc.get("nature") or nature_for_type(acc["type"]),
                "currency": acc["currency"],
                "group_id": acc.get("groupId"),
                #: 演示用的三层资产树：流动资产 / 投资理财 / 外币账户 → 具体账户
                "parent_id": acc.get("parentId"),
                "initial_balance_minor": to_minor(acc["initialBalance"]),
                "icon": acc["icon"],
                "note": acc["note"],
                "archived": acc["archived"],
                "cycle_start_day": acc["cycleStartDay"],
                "cycle_end_day": acc["cycleEndDay"],
            })

    for party in DEFAULT_PARTIES:
        if not repos.parties.exists(party["id"]):
            repos.parties.create({
                "id": party["id"],
                "name": party["name"],
                "kind": party["kind"],
                "tag_ids": party["tagIds"],
            })

    repos.session.flush()

    for item in SEED_INSTALLMENTS:
        if repos.installments.exists(item["id"]):
            continue
        repos.installments.create({
            "id": item["id"],
            "name": item["name"],
            "party_id": item.get("partyId"),
            "account_id": item.get("accountId"),
            "total_amount_minor": to_minor(item["totalAmount"]),
            "currency": item.get("currency", "CNY"),
            "periods": item["periods"],
            "paid_periods": item["paidPeriods"],
            "start_date": dt.date.fromisoformat(item["startDate"]),
            "interval": item["interval"],
            "fee_rate_micro": to_micro(fee_rate_from_percent(item.get("feeRate", 0))),
            # 示例数据里写的仍是历史短码（"food"），统一换成科目树里的账号 id
            "category": _category_id(item.get("category", "other")),
            "tag_ids": item.get("tagIds", []),
            "note": item.get("note", ""),
            "status": item["status"],
        })

    for tx in SEED_TRANSACTIONS:
        currency = tx.get("currency", "CNY")
        cur = repos.currencies.get(currency)
        rate_micro = int(cur.rate_micro) if cur else 1_000_000
        amount_minor = to_minor(tx["amount"])
        base_amount_minor = base_minor(amount_minor, rate_micro)
        repos.transactions.create({
            "date": dt.date.fromisoformat(tx["date"]),
            "type": tx["type"],
            "account_id": tx.get("accountId"),
            "to_account_id": tx.get("toAccountId"),
            "amount_minor": amount_minor,
            "to_amount_minor": 0,
            "currency": currency,
            "rate_micro": rate_micro,
            "base_amount_minor": base_amount_minor,
            "category": _category_id(tx.get("category", "other")),
            "party_id": tx.get("partyId"),
            "tag_ids": tx.get("tagIds", []),
            "note": tx.get("note", ""),
            "installment_id": tx.get("installmentId"),
            "period_index": tx.get("periodIndex"),
        })

    for recon in SEED_RECONCILIATIONS:
        repos.reconciliations.create({
            "account_id": recon["accountId"],
            "date": dt.date.fromisoformat(recon["date"]),
            "statement_balance_minor": to_minor(recon["statementBalance"]),
            "system_balance_minor": to_minor(recon["statementBalance"]),
            "diff_minor": 0 if recon["status"] == "balanced" else to_minor("37.50"),
            "status": recon["status"],
            "note": recon["note"],
        })

    repos.session.flush()


def _has_real_ledger(repos: Repositories) -> bool:
    """库里是否已经有一个真账本。

    历史上这条判据是「非系统科目条数 == 0」，改成科目树之后它就失效了：
    五个根科目 + 整棵分类树一启动就是 30 条普通账户，示例账本会被永远
    判定成「用户已经建过账」从而再也不灌入。

    也不能退化成「有没有资产 / 负债叶子」—— ``root_asset`` / ``root_liability``
    在没有子节点时**自己就是**满足条件的叶子账户，同样会误判。

    可信的判据只有一条：**存不存在骨架之外的账户**。骨架（根科目 + 分类树 +
    系统科目）每次启动都会补齐，多出来的任何一个账户都只可能是用户或示例账本
    建出来的。后者为真时当然也不能重复灌。
    """
    skeleton = {item["id"] for item in ROOT_ACCOUNTS}
    skeleton |= {item["id"] for item in CATEGORY_TREE}
    skeleton |= {item["id"] for item in SYSTEM_ACCOUNTS}
    return any(a.id not in skeleton for a in repos.accounts.list())


def ensure_bootstrapped(session: Session) -> None:
    """启动时调用。

    * 基础目录（币种 / 分组 / 标签 / 设置 / 科目树）必须存在，缺失即补。
    * 账本里一个资金账户都没有时灌入示例数据，保持与迁移前一致的首次体验；
      一旦用户建过账户，就绝不会再自动灌示例——顺带修掉了原版
      「清空数据后刷新页面示例数据又冒出来」的问题。
    """
    from . import journaling

    repos = Repositories(session)
    seed_reference_data(repos)

    if not _has_real_ledger(repos):
        seed_demo_ledger(repos)

    journaling.rebuild_journal(repos)
    session.flush()
