# AI生成
"""个人记账模块的播种数据与逻辑。

包含个人消费记账场景的示例流水、分期计划、对账记录，
以及个人目录（默认币种/分组/标签/分类树）的播种逻辑。
"""
from __future__ import annotations

import datetime as dt

from ....domain.catalog import ROOT_ACCOUNTS, scoped_id
from ....domain.double_entry import base_minor
from ....domain.money import to_minor, to_micro
from ....repositories.repos import Repositories
from ..domain.catalog import (
    CATEGORY_TREE,
    DEFAULT_ACCOUNTS,
    DEFAULT_CURRENCIES,
    DEFAULT_GROUPS,
    DEFAULT_PARTIES,
    DEFAULT_TAGS,
    LEGACY_CATEGORY_IDS,
    nature_for_type,
)
from ....domain.plans import fee_rate_from_percent

#: 示例流水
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
    {"date": "2026-09-03", "type": "expense", "accountId": "a_alipay", "amount": "78", "category": "exp_food_lunch", "partyId": "p_meituan", "tagIds": ["t_cut"], "note": "早餐"},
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
     "tagIds": ["t_inst", "t_big"], "note": "苹果官网 24期免息 - 已记录9个月", "status": "active",
     "kind": "payment"},
    {"id": "inst_lockfit", "name": "乐刻运动年卡", "partyId": "p_lockfit", "accountId": "a_alipay",
     "totalAmount": "3599", "periods": 6, "paidPeriods": 2, "startDate": "2026-05-28",
     "interval": "monthly", "feeRate": "0", "category": "other",
     "tagIds": ["t_inst", "t_heal"], "note": "", "status": "active",
     "kind": "payment"},
    {"id": "inst_jd", "name": "联想笔记本电脑", "partyId": "p_jd", "accountId": "a_cmbcc",
     "totalAmount": "12999", "periods": 12, "paidPeriods": 5, "startDate": "2026-04-12",
     "interval": "monthly", "feeRate": "0", "category": "other",
     "tagIds": ["t_inst", "t_big"], "note": "京东白条12期", "status": "active",
     "kind": "payment"},
]

#: 示例对账记录
SEED_RECONCILIATIONS: list[dict] = [
    {"accountId": "a_cmb", "date": "2026-08-31", "statementBalance": "52120.50",
     "status": "balanced", "note": "招商银行8月账单"},
    {"accountId": "a_alipay", "date": "2026-09-05", "statementBalance": "1842.50",
     "status": "diff", "note": "支付宝余额对账：差37.5元，疑为转账在途"},
]


def _category_id(raw: str | None) -> str:
    """示例数据里的历史短码 -> 科目树上的账号 id。"""
    value = raw or "other"
    return LEGACY_CATEGORY_IDS.get(value, value)


def seed_personal_reference_data(repos: Repositories) -> None:
    """播种个人记账模块的目录数据（币种/分组/标签/分类树/非资金资产科目），缺失则补。

    根科目和系统科目由核心层 ``services.seed.seed_reference_data`` 负责，
    本函数只处理个人模块专属的目录数据。
    """
    seed_personal_defaults(repos)
    seed_personal_category_tree(repos)
    seed_non_funding_asset_accounts(repos)
    repos.session.flush()


def seed_personal_defaults(repos: Repositories) -> None:
    """补齐个人模块的默认目录数据（币种/分组/标签），不含分类树。

    供 ``import_state`` / ``clear_all`` 等核心层操作在补齐默认参考数据时调用，
    避免核心层直接引用个人模块的常量。
    """
    for cur in DEFAULT_CURRENCIES:
        if not repos.currencies.exists(cur["code"]):
            repos.currencies.create({
                "code": cur["code"],
                "name": cur["name"],
                "symbol": cur["symbol"],
                "rate_micro": to_micro(cur["rate"]),
            })

    scope = repos.scope_token
    for group in DEFAULT_GROUPS:
        gid = scoped_id(group["id"], scope)
        if not repos.groups.exists(gid):
            repos.groups.create({
                "id": gid,
                "name": group["name"],
                "color": group["color"],
                "sort": group["sort"],
            })

    for tag in DEFAULT_TAGS:
        tid = scoped_id(tag["id"], scope)
        if not repos.tags.exists(tid):
            repos.tags.create({"id": tid, "name": tag["name"], "color": tag["color"]})

    repos.session.flush()


def seed_personal_category_tree(repos: Repositories) -> None:
    """补齐个人分类树（收入/支出两棵树的叶子科目）。

    必须在核心层的根科目播种之后调用——分类树的 parent 指向根科目。
    """
    base = repos.settings.get_singleton().base_currency
    natures: dict[str, str] = {item["id"]: item["nature"] for item in ROOT_ACCOUNTS}

    for item in CATEGORY_TREE:
        aid = scoped_id(item["id"], repos.scope_token)
        if repos.accounts.exists(aid):
            continue
        nature = natures.get(item["parent"]) or natures["root_expense"]
        natures[item["id"]] = nature
        repos.accounts.create({
            "id": aid,
            "name": item["name"],
            "type": "none",
            "nature": nature,
            "is_system": False,
            "currency": base,
            "parent_id": scoped_id(item["parent"], repos.scope_token),
            "sort": item["sort"],
            "icon": item["ic"],
            "initial_balance_minor": 0,
            "archived": False,
        })


#: 非资金资产科目骨架（预付费用 / 固定资产 / 无形资产 + 备抵科目）
#: 清库重建骨架时必须建出来，否则折旧功能无法使用。
NON_FUNDING_SKELETON: list[dict] = [
    {"id": "ast_prepaid", "parent": "root_asset", "name": "预付费用", "type": "prepaid",
     "icon": "📋", "meta_data": {}},
    {"id": "ast_fixed", "parent": "root_asset", "name": "固定资产", "type": "fixed",
     "icon": "🖥", "meta_data": {}},
    {"id": "a_fixed_contra", "parent": "ast_fixed", "name": "累计折旧", "type": "fixed",
     "icon": "📉", "meta_data": {"contra": True}},
    {"id": "ast_intangible", "parent": "root_asset", "name": "无形资产", "type": "intangible",
     "icon": "💡", "meta_data": {}},
    {"id": "a_intangible_contra", "parent": "ast_intangible", "name": "累计摊销", "type": "intangible",
     "icon": "📉", "meta_data": {"contra": True}},
]


def seed_non_funding_asset_accounts(repos: Repositories) -> None:
    """补齐非资金资产科目骨架（预付费用/固定资产/无形资产 + 备抵科目）。

    必须在核心层的根科目播种之后调用——这些科目的 parent 指向根科目或其子节点。
    """
    base = repos.settings.get_singleton().base_currency
    for item in NON_FUNDING_SKELETON:
        aid = scoped_id(item["id"], repos.scope_token)
        if repos.accounts.exists(aid):
            continue
        parent_id = scoped_id(item["parent"], repos.scope_token)
        repos.accounts.create({
            "id": aid,
            "name": item["name"],
            "type": item["type"],
            "nature": "asset",
            "is_system": False,
            "currency": base,
            "parent_id": parent_id,
            "sort": 0,
            "icon": item["icon"],
            "initial_balance_minor": 0,
            "archived": False,
            "meta_data": dict(item["meta_data"]),
        })


def seed_demo_ledger(repos: Repositories) -> None:
    """写入完整示例账本：账户 + 对象 + 流水 + 分期 + 对账。"""
    scope = repos.scope_token
    for acc in DEFAULT_ACCOUNTS:
        aid = scoped_id(acc["id"], scope)
        if not repos.accounts.exists(aid):
            repos.accounts.create({
                "id": aid,
                "name": acc["name"],
                "type": acc["type"],
                "nature": acc.get("nature") or nature_for_type(acc["type"]),
                "currency": acc["currency"],
                "group_id": scoped_id(acc["groupId"], scope) if acc.get("groupId") else None,
                "parent_id": scoped_id(acc["parentId"], scope) if acc.get("parentId") else None,
                "initial_balance_minor": to_minor(acc["initialBalance"]),
                "icon": acc["icon"],
                "note": acc["note"],
                "archived": acc["archived"],
                "cycle_start_day": acc["cycleStartDay"],
                "cycle_end_day": acc["cycleEndDay"],
                "meta_data": acc.get("metaData") or {},
            })

    for party in DEFAULT_PARTIES:
        pid = scoped_id(party["id"], scope)
        if not repos.parties.exists(pid):
            repos.parties.create({
                "id": pid,
                "name": party["name"],
                "kind": party["kind"],
                "tag_ids": [scoped_id(t, scope) for t in party["tagIds"]],
            })

    repos.session.flush()

    for item in SEED_INSTALLMENTS:
        iid = scoped_id(item["id"], scope)
        if repos.installments.exists(iid):
            continue
        repos.installments.create({
            "id": iid,
            "name": item["name"],
            "party_id": scoped_id(item["partyId"], scope) if item.get("partyId") else None,
            "account_id": scoped_id(item["accountId"], scope) if item.get("accountId") else None,
            "total_amount_minor": to_minor(item["totalAmount"]),
            "currency": item.get("currency", "CNY"),
            "periods": item["periods"],
            "paid_periods": item["paidPeriods"],
            "start_date": dt.date.fromisoformat(item["startDate"]),
            "interval": item["interval"],
            "fee_rate_micro": to_micro(fee_rate_from_percent(item.get("feeRate", 0))),
            "category": scoped_id(_category_id(item.get("category", "other")), scope),
            "tag_ids": [scoped_id(t, scope) for t in item.get("tagIds", [])],
            "note": item.get("note", ""),
            "status": item["status"],
            "kind": item.get("kind", "payment"),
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
            "account_id": scoped_id(tx["accountId"], scope) if tx.get("accountId") else None,
            "to_account_id": scoped_id(tx["toAccountId"], scope) if tx.get("toAccountId") else None,
            "amount_minor": amount_minor,
            "to_amount_minor": 0,
            "currency": currency,
            "rate_micro": rate_micro,
            "base_amount_minor": base_amount_minor,
            "category": scoped_id(_category_id(tx.get("category", "other")), scope),
            "party_id": scoped_id(tx["partyId"], scope) if tx.get("partyId") else None,
            "tag_ids": [scoped_id(t, scope) for t in tx.get("tagIds", [])],
            "note": tx.get("note", ""),
            "installment_id": scoped_id(tx["installmentId"], scope) if tx.get("installmentId") else None,
            "period_index": tx.get("periodIndex"),
        })

    for recon in SEED_RECONCILIATIONS:
        repos.reconciliations.create({
            "account_id": scoped_id(recon["accountId"], scope),
            "date": dt.date.fromisoformat(recon["date"]),
            "statement_balance_minor": to_minor(recon["statementBalance"]),
            "system_balance_minor": to_minor(recon["statementBalance"]),
            "diff_minor": 0 if recon["status"] == "balanced" else to_minor("37.50"),
            "status": recon["status"],
            "note": recon["note"],
        })

    repos.session.flush()


def _has_real_ledger(repos: Repositories) -> bool:
    """这个库是否已经是一本「有人在用」的账 —— 决定还要不要播示例账本。

    判据（任一成立即算有真账本）：

    1. **已经有流水** —— 最直接的「在用」信号；
    2. **已经有资金账户** —— 兜住「流水被删光、账户还留着」的回头路。
       走 ``domain.balances.is_funding_account``（全项目唯一的「算不算一个
       资金账户」判据），不在这里自己写第二套。

    🚨 **不要退回「骨架之外的账户」那种差集判据。** 骨架会被别的功能不断加科目
    （分期/折旧往分类树与非资金资产骨架里加了 `ast_fixed` / `a_fixed_contra` /
    `ast_intangible` / `a_intangible_contra` / `ast_prepaid`），任何一次骨架扩容
    都会让那个判据**在示例账本播下来之前**就先返回 True。实测后果：
    新用户拿到一本 44 账户 / **0 流水**的空账，而四处文档承诺「开箱即用」。

    🚨 也不能用「`DEFAULT_ACCOUNTS` 里的账户已存在」当判据 —— `DEFAULT_ACCOUNTS`
    与 `NON_FUNDING_SKELETON` 有 **3 条 id 重合**（`ast_prepaid` /
    `a_fixed_contra` / `a_intangible_contra`），骨架播完这 3 条就先命中了。
    必须用「资金账户」这个能把骨架**全部**排除掉的判据。
    """
    from ....domain.balances import is_funding_account

    if repos.transactions.list():
        return True
    return any(is_funding_account(a) for a in repos.accounts.list())


# ==================================================================
# 企业级账本演示数据
# ==================================================================
#: 企业演示账本的账户（小企业会计准则口径）
ENTERPRISE_ACCOUNTS: list[dict] = [
    # ---- 资产 → 流动资产 ----
    {"id": "ast_current", "name": "流动资产", "parentId": "root_asset", "type": "other",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "🏦",
     "note": "", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_cash", "name": "库存现金", "parentId": "ast_current", "type": "cash", "currency": "CNY", "groupId": "g_daily",
     "initialBalance": "5000", "icon": "💵", "note": "备用金", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_bank_icbc", "name": "工行基本户", "parentId": "ast_current", "type": "debit", "currency": "CNY", "groupId": "g_savings",
     "initialBalance": "320000", "icon": "🏦", "note": "基本存款账户", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_bank_cmb", "name": "招行一般户", "parentId": "ast_current", "type": "debit", "currency": "CNY", "groupId": "g_savings",
     "initialBalance": "185000", "icon": "🏦", "note": "一般存款账户", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_ar", "name": "应收账款", "parentId": "ast_current", "type": "other", "currency": "CNY", "groupId": "g_savings",
     "initialBalance": "68000", "icon": "📋", "note": "客户应收款", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_inventory", "name": "库存商品", "parentId": "ast_current", "type": "prepaid", "currency": "CNY", "groupId": "g_savings",
     "initialBalance": "120000", "icon": "📦", "note": "存货", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    # ---- 资产 → 非流动资产 ----
    {"id": "ast_fixed", "name": "固定资产", "parentId": "root_asset", "type": "fixed",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "🖥",
     "note": "", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_equipment", "name": "办公设备", "parentId": "ast_fixed", "type": "fixed", "currency": "CNY",
     "initialBalance": "80000", "icon": "🖥", "note": "电脑 / 打印机等", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_fixed_contra", "name": "累计折旧", "parentId": "ast_fixed", "type": "fixed",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "📉",
     "note": "备抵科目", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31,
     "metaData": {"contra": True}},
    {"id": "ast_intangible", "name": "无形资产", "parentId": "root_asset", "type": "intangible",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "💡",
     "note": "", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_software", "name": "软件资产", "parentId": "ast_intangible", "type": "intangible", "currency": "CNY",
     "initialBalance": "30000", "icon": "💡", "note": "财务软件", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "a_intangible_contra", "name": "累计摊销", "parentId": "ast_intangible", "type": "intangible",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "📉",
     "note": "备抵科目", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31,
     "metaData": {"contra": True}},
    {"id": "ast_prepaid", "name": "预付费用", "parentId": "root_asset", "type": "prepaid",
     "nature": "asset", "currency": "CNY", "initialBalance": "0", "icon": "📋",
     "note": "", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    # ---- 负债 ----
    {"id": "lia_card", "name": "流动负债", "parentId": "root_liability", "type": "other",
     "nature": "liability", "currency": "CNY", "initialBalance": "0", "icon": "💳",
     "note": "", "archived": False, "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_ap", "name": "应付账款", "parentId": "lia_card", "type": "other", "currency": "CNY", "groupId": "g_credit",
     "initialBalance": "45000", "icon": "📋", "note": "供应商应付款", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_tax", "name": "应交税费", "parentId": "lia_card", "type": "other", "currency": "CNY", "groupId": "g_credit",
     "initialBalance": "12000", "icon": "🧾", "note": "增值税 / 所得税", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_salary_payable", "name": "应付职工薪酬", "parentId": "lia_card", "type": "other", "currency": "CNY", "groupId": "g_credit",
     "initialBalance": "28000", "icon": "👥", "note": "本月工资待发", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
    {"id": "e_loan", "name": "短期借款", "parentId": "lia_card", "type": "loan", "currency": "CNY", "groupId": "g_credit",
     "initialBalance": "100000", "icon": "🏦", "note": "经营周转贷款", "archived": False,
     "cycleStartDay": 1, "cycleEndDay": 31},
]

#: 企业演示流水（2026 年 10 月的经营数据）
ENTERPRISE_TRANSACTIONS: list[dict] = [
    # 销售收入
    {"date": "2026-10-05", "type": "income", "accountId": "e_bank_icbc", "amount": "156000",
     "category": "inc_salary", "note": "10 月销售收入 - 客户A"},
    {"date": "2026-10-12", "type": "income", "accountId": "e_bank_icbc", "amount": "98000",
     "category": "inc_invest", "note": "10 月销售收入 - 客户B"},
    {"date": "2026-10-18", "type": "income", "accountId": "e_bank_cmb", "amount": "67000",
     "category": "inc_salary", "note": "10 月销售收入 - 客户C"},
    # 采购支出
    {"date": "2026-10-03", "type": "expense", "accountId": "e_bank_icbc", "amount": "82000",
     "category": "exp_food_lunch", "note": "原材料采购"},
    {"date": "2026-10-08", "type": "expense", "accountId": "e_bank_icbc", "amount": "15000",
     "category": "exp_trans", "note": "物流运输费"},
    # 工资
    {"date": "2026-10-15", "type": "expense", "accountId": "e_bank_icbc", "amount": "28000",
     "category": "exp_food_lunch", "note": "10 月工资发放"},
    # 日常费用
    {"date": "2026-10-06", "type": "expense", "accountId": "e_bank_cmb", "amount": "3500",
     "category": "exp_trans", "note": "办公水电费"},
    {"date": "2026-10-10", "type": "expense", "accountId": "e_bank_cmb", "amount": "5200",
     "category": "exp_food_lunch", "note": "办公用品采购"},
    {"date": "2026-10-14", "type": "expense", "accountId": "e_cash", "amount": "800",
     "category": "exp_trans", "note": "差旅报销"},
    # 税费缴纳
    {"date": "2026-10-20", "type": "expense", "accountId": "e_bank_icbc", "amount": "12000",
     "category": "exp_food_lunch", "note": "缴纳增值税"},
    # 内部转账
    {"date": "2026-10-02", "type": "transfer", "accountId": "e_bank_icbc", "toAccountId": "e_cash",
     "amount": "5000", "note": "提取备用金"},
]


def seed_demo_enterprise_ledger(repos: Repositories) -> None:
    """写入企业级示例账本：账户 + 流水。

    与 ``seed_demo_ledger``（个人版）同构，但用的是企业会计科目：
    库存现金 / 银行存款 / 应收账款 / 存货 / 固定资产 / 应付账款 / 应交税费 等。
    收支分类复用个人模块的 ``CATEGORY_TREE``（企业也可以用它做明细分类）。
    """
    scope = repos.scope_token
    for acc in ENTERPRISE_ACCOUNTS:
        aid = scoped_id(acc["id"], scope)
        if not repos.accounts.exists(aid):
            repos.accounts.create({
                "id": aid,
                "name": acc["name"],
                "type": acc["type"],
                "nature": acc.get("nature") or nature_for_type(acc["type"]),
                "currency": acc["currency"],
                "group_id": scoped_id(acc["groupId"], scope) if acc.get("groupId") else None,
                "parent_id": scoped_id(acc["parentId"], scope) if acc.get("parentId") else None,
                "initial_balance_minor": to_minor(acc["initialBalance"]),
                "icon": acc["icon"],
                "note": acc["note"],
                "archived": acc["archived"],
                "cycle_start_day": acc["cycleStartDay"],
                "cycle_end_day": acc["cycleEndDay"],
                "meta_data": acc.get("metaData") or {},
            })
    repos.session.flush()

    for tx in ENTERPRISE_TRANSACTIONS:
        currency = tx.get("currency", "CNY")
        cur = repos.currencies.get(currency)
        rate_micro = int(cur.rate_micro) if cur else 1_000_000
        amount_minor = to_minor(tx["amount"])
        base_amount_minor = base_minor(amount_minor, rate_micro)
        repos.transactions.create({
            "date": dt.date.fromisoformat(tx["date"]),
            "type": tx["type"],
            "account_id": scoped_id(tx["accountId"], scope) if tx.get("accountId") else None,
            "to_account_id": scoped_id(tx["toAccountId"], scope) if tx.get("toAccountId") else None,
            "amount_minor": amount_minor,
            "to_amount_minor": 0,
            "currency": currency,
            "rate_micro": rate_micro,
            "base_amount_minor": base_amount_minor,
            "category": scoped_id(_category_id(tx.get("category", "other")), scope),
            "party_id": None,
            "tag_ids": [],
            "note": tx.get("note", ""),
        })
    repos.session.flush()