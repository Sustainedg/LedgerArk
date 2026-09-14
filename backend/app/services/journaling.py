"""会计分录重建编排（供服务层与引导逻辑共用，避免循环依赖）。"""
from __future__ import annotations

from ..db.base import new_id
from ..db.models import JournalLine
from ..domain import closing as closing_service
from ..domain.double_entry import build_journal
from ..repositories.repos import Repositories
from . import fx as fx_service


def rebuild_journal(repos: Repositories) -> None:
    """清空并全量重建会计分录（含汇兑损益与月末结转损益）。

    任何改变交易 / 账户 / 币种 / 基准币种 / 已结账期间的写操作后调用，
    保证分录与业务数据一致；删除交易后其分录（含汇兑损益行）随之消失，
    反结账后该期间的结转凭证也随之消失。
    """
    accounts = repos.accounts.list()
    transactions = repos.transactions.list()
    base_currency = repos.settings.get_singleton().base_currency
    # 汇率的取值口由服务层注入：domain 层因此保持零 IO
    rate_for = fx_service.rate_for(repos, base_currency)

    entries = build_journal(
        accounts, transactions,
        base_currency=base_currency,
        rate_for=rate_for,
        # 结转凭证由 domain/closing 按「已结账期间」算好传进来（同样零 IO）
        closing_entries=closing_service.closing_entries(
            accounts, transactions,
            base_currency=base_currency,
            rate_for=rate_for,
            closed_periods=repos.closings.periods(),
        ),
    )

    repos.journal.clear_lines()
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