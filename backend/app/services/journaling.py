# AI生成
"""会计分录落库编排（供服务层与引导逻辑共用，避免循环依赖）。

2026-11-06 收口（T7）：本模块**不再持有第二条重算路径**。原 ``rebuild_journal`` 的
「清空 + 全量重建」整段逻辑已并入 ``services/recompute.recompute`` ——
全仓唯一的重算入口就是它，``rebuild_journal`` 只是签名保持兼容的壳。

保留在本模块的只有一段职责：**把 domain 生成的凭证 / 分录行落库**
（:func:`write_entries`）。它是唯一一处「凭证头 + 分录行」的写入实现，
重算与全量重建都走它，避免第二套写入口径。
"""
from __future__ import annotations

from ..db.base import new_id
from ..db.models import JournalLine
from ..repositories.repos import Repositories


def write_entries(repos: Repositories, entries) -> None:
    """把 domain 生成的凭证（含分录行）落库。

    🚨 user_id / ledger_id 都必须跟着凭证头一起写，漏一个都有后果且不报错：
    ① ``JournalRepository.clear_lines()`` / ``delete_period_range()`` 按作用域删行
       ⇒ 永远是删不掉或删错账本的行（见那里的文档：历史行全是 NULL 时越叠越多；
       按 user_id 删时会误删同一用户的**另一本账本**的凭证）；
    ② 按科目读分录的出口（``lines_by_account`` / ``lines_with_account``）
       只按 ``account_id`` 过滤，别人的行会被当成本账的行算进余额。
    """
    for item in entries:
        entry = repos.journal.create({
            "date": item["date"],
            # opening = 期初建账（不对应 transactions 记录）；transaction = 业务流水
            "source_type": item.get("source_type", "transaction"),
            "source_id": item["source_id"],
            "description": item["description"],
        })
        for line in item["lines"]:
            repos.session.add(JournalLine(
                id=new_id("l_"),
                user_id=repos.user_id,
                ledger_id=repos.ledger_id,
                entry_id=entry.id,
                account_id=line["account_id"],
                direction=line["direction"],
                currency=line["currency"],
                amount_minor=line["amount_minor"],
                base_amount_minor=line["base_amount_minor"],
                rate_micro=line["rate_micro"],
                category=line["category"],
            ))
    repos.session.flush()


def rebuild_journal(repos: Repositories, scope=None) -> dict | None:
    """重算本作用域的分录 —— **收口**到唯一入口 ``services.recompute.recompute``。

    任何改变交易 / 账户 / 币种 / 基准币种 / 已结账期间 / **成本结转方法**的写操作后
    调用，保证分录与业务数据一致；删除交易后其分录（含汇兑损益行）随之消失，
    反结账后该期间的结转凭证也随之消失。

    :param scope: ``domain.recompute.RecomputeScope``。**必须是显式的变更描述**：
        传了它才会只重算必要区间。不传 = 调用点没有变更描述 ⇒ 失败安全，按
        ``GLOBAL``（原因码 ``boundary_unresolvable``）处理 —— 宁可多算，不可少算。
    :return: ``RecomputeReport``（dict，camelCase）或 ``None``（无账本作用域时）。
    """
    # 延迟导入：``services.recompute`` 依赖本模块的 ``write_entries``，模块级互相
    # 导入会成环；导入发生在调用期而非导入期，不构成层级依赖。
    from .recompute import recompute

    report = recompute(repos, scope)

    # 分录重建完成 ⇒ 此刻「哪只标的还有仓位」是最新事实，正好回收孤儿持仓科目
    # （改了买卖的标的代码之后，旧标的按代码自动建的那条科目就成了空壳）。
    # 延迟导入：seed 只在函数内部用 journaling，避免模块层的相互引用。
    from .seed import retire_orphan_holdings

    retire_orphan_holdings(repos)
    return report
