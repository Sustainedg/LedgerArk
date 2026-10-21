"""构建给 LLM 的账本上下文摘要。

LLM 需要知道当前账本里「有哪些账户、哪些分类科目、哪些币种与交易对象」，
才能把用户的话翻译成正确的 id 去调用工具。这里只取**摘要**（id + 名称 + 类型），
不取余额等动态数据 —— 那些由工具按需查。

⚠️ 判据一律走项目的**唯一出口**：
  · 资金账户 → ``domain/balances.is_funding_account``（侧栏「账户 N」同一判据）
  · 叶子科目 → ``domain/hierarchy.leaf_ids``（汇总口径的唯一取数集合）
别再自己按 ``nature`` 手写一套过滤：那样「AI 眼里的账户」与「侧栏数的账户」
会各算各的，而两边都不报错（本项目已经踩过同类的坑）。
"""
from __future__ import annotations

from typing import Any

from ....domain.balances import is_funding_account
from ....domain.hierarchy import leaf_ids
from ....repositories.repos import Repositories

#: 收支分类科目所属的财务元类别（即 ``Transaction.category`` 引用的那些叶子）
_CATEGORY_NATURES = ("income", "expense")


def build_context(repos: Repositories) -> dict[str, Any]:
    """构建当前账本的上下文摘要，作为 system prompt 的补充。"""
    all_accounts = list(repos.accounts.list())
    leaves = leaf_ids(all_accounts)

    # 资金账户：与侧栏「账户 N」/ 投资现金同一判据
    accounts = []
    for a in all_accounts:
        if getattr(a, "archived", False):
            continue
        if not is_funding_account(a, leaves):
            continue
        accounts.append({
            "id": a.id,
            "name": a.name,
            "nature": a.nature,
            "type": getattr(a, "type", "") or "",
            "currency": a.currency,
        })

    # 收支分类科目（记账时 category 传对应的 id）
    categories = []
    for a in all_accounts:
        if getattr(a, "archived", False) or getattr(a, "is_system", False):
            continue
        if (a.nature or "") not in _CATEGORY_NATURES:
            continue
        if a.id not in leaves:
            continue
        categories.append({"id": a.id, "name": a.name, "nature": a.nature})

    currencies = [
        {"code": c.code, "name": c.name}
        for c in repos.currencies.list()
    ]
    parties = [
        {"id": p.id, "name": p.name}
        for p in repos.parties.list()
    ]

    # 账本信息
    ledger_name = ""
    ledger_kind = ""
    from ....db.models import Ledger
    if repos.ledger_id:
        ledger = repos.session.get(Ledger, repos.ledger_id)
        if ledger is not None:
            ledger_name = ledger.name
            ledger_kind = ledger.kind or ""

    return {
        "ledger": {"id": repos.ledger_id or "", "name": ledger_name, "kind": ledger_kind},
        "accounts": accounts[:50],
        "categories": categories[:80],
        "currencies": currencies[:20],
        "parties": parties[:30],
    }


def context_to_text(ctx: dict[str, Any]) -> str:
    """把上下文摘要转成文本，拼进 system prompt。"""
    lines = []
    ledger = ctx.get("ledger", {})
    lines.append(f"当前账本：{ledger.get('name') or '未知'}（类型：{ledger.get('kind') or '未知'}）")

    accounts = ctx.get("accounts", [])
    if accounts:
        lines.append("\n可用资金账户（记账时 account_id / to_account_id 传左侧 id）：")
        for a in accounts[:30]:
            lines.append(f"  - {a['id']} | {a['name']} | {a['nature']}/{a['type']} | {a['currency']}")
    else:
        lines.append("\n（本账本暂无资金账户）")

    categories = ctx.get("categories", [])
    if categories:
        lines.append("\n收支分类科目（记账时 category 传左侧 id）：")
        for c in categories[:40]:
            lines.append(f"  - {c['id']} | {c['name']} | {c['nature']}")

    currencies = ctx.get("currencies", [])
    if currencies:
        lines.append("\n币种：" + "、".join(f"{c['code']}({c['name']})" for c in currencies[:10]))

    parties = ctx.get("parties", [])
    if parties:
        lines.append("\n交易对象（记账时 party_id 传左侧 id）：")
        for p in parties[:15]:
            lines.append(f"  - {p['id']} | {p['name']}")

    return "\n".join(lines)
