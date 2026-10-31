# AI生成
"""企业记账模块的播种：按会计准则播种企业科目表。

企业账本（``Ledger.kind == "enterprise"``）创建 / 骨架修补时调用。
个人账本**不**调这里 —— 它们的目录由 ``modules/personal`` 播种。

与个人侧 ``seed_personal_category_tree`` 的关系：两者是并列的兄弟实现，
都挂在「核心层根科目播种之后」这个前置条件上；企业版多走一步 ——
按 ``Ledger.accounting_standard`` 取对应的科目表骨架。
"""
from __future__ import annotations

from ....domain.catalog import scoped_id, ROOT_ACCOUNTS   # 核心层：作用域 + 根科目
from ..domain import chart_for
from ....repositories.repos import Repositories


def seed_enterprise_reference_data(repos: Repositories, *, standard: str | None = None) -> None:
    """播种企业账本的目录数据（币种 / 分组 / 标签 / 企业科目表），缺失则补。

    根科目与系统科目由核心层 ``services.seed.seed_reference_data`` 负责；
    币种 / 分组 / 标签与个人侧同源（``seed_personal_defaults`` 的目录部分
    是「任何账本都要」的基础数据，不属于个人专属词汇），由调用方先播。

    :param standard: 会计准则（``Ledger.accounting_standard``）。
        缺省时读账本实体；读不到（无账本上下文）回退 ``general``。
    """
    if not standard:
        ledger = repos.ledgers.get(repos.ledger_id) if repos.ledger_id else None
        standard = getattr(ledger, "accounting_standard", None) or "general"
    seed_enterprise_chart(repos, standard)
    repos.session.flush()


def seed_enterprise_chart(repos: Repositories, standard: str | None = None) -> None:
    """按会计准则播种企业科目表（chart of accounts）。

    幂等：科目 id 加域后已存在 ⇒ 跳过（与个人侧分类树同一判据）。
    必须在核心层根科目播种之后调用 —— 树的 parent 指向根科目。
    """
    chart = chart_for(standard)
    base = repos.settings.get_singleton().base_currency
    # 根科目的 nature 映射：企业科目表允许显式 nature，缺省时按根推导
    root_natures: dict[str, str] = {item["id"]: item["nature"] for item in ROOT_ACCOUNTS}

    for item in chart:
        aid = scoped_id(item["id"], repos.scope_token)
        if repos.accounts.exists(aid):
            continue
        parent_id = scoped_id(item["parent"], repos.scope_token)
        nature = item.get("nature") or root_natures.get(item["parent"]) or "expense"
        meta = {"contra": True} if item.get("contra") else {}
        repos.accounts.create({
            "id": aid,
            "name": item["name"],
            "type": item.get("type") or "none",
            "nature": nature,
            "code": item.get("code", ""),
            "is_system": False,
            "currency": base,
            "parent_id": parent_id,
            "sort": item.get("sort", 0),
            "icon": item.get("ic", "•"),
            "initial_balance_minor": 0,
            "archived": False,
            "meta_data": meta,
        })
