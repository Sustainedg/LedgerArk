# AI生成
"""会计分录重建编排（供服务层与引导逻辑共用，避免循环依赖）。"""
from __future__ import annotations

from ..db.base import new_id
from ..db.models import JournalLine
from ..domain import closing as closing_service
from ..domain import cost_basis as cost_basis_service
from ..domain.double_entry import build_journal
from ..repositories.repos import Repositories
from . import fx as fx_service


def rebuild_journal(repos: Repositories) -> None:
    """清空并全量重建会计分录（含汇兑损益、投资损益与月末结转损益）。

    任何改变交易 / 账户 / 币种 / 基准币种 / 已结账期间 / **成本结转方法**的写操作后调用，
    保证分录与业务数据一致；删除交易后其分录（含汇兑损益行）随之消失，
    反结账后该期间的结转凭证也随之消失。
    """
    accounts = repos.accounts.list()
    transactions = repos.transactions.list()
    settings = repos.settings.get_singleton()
    base_currency = settings.base_currency
    # 汇率的取值口由服务层注入：domain 层因此保持零 IO
    rate_for = fx_service.rate_for(repos, base_currency)

    # 持仓成本结转同样在服务层算好再注入：卖出腿按**成本价**结转，
    # 差额才是已实现投资损益。方法取自设置项 ``cost_method``（默认移动加权平均）。
    method = cost_basis_service.normalize_method(
        getattr(settings, "cost_method", None)
    )
    sell_costs = cost_basis_service.sell_costs(transactions, method=method)

    # 摘要里的数量单位（「买入 1000 **股** 贵州茅台」）来自标的类型目录，
    # 同样是注入进来的 IO —— 类型是用户可增删改的，代码里不许写死一份映射。
    kind_units = {k.code: (k.unit or "") for k in repos.instrument_kinds.list()}

    # 借贷记账凭证（``type="voucher"``）的 N 借 M 贷腿：同样注入，
    # ``double_entry`` 保持零 IO。本账本没有 voucher 流水时回调返回空，
    # 不影响既有账本（个人账本永远不会写这种流水）。
    def voucher_lines_of(tx_id: str) -> list:
        return repos.voucher_lines.lines_for(tx_id)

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
            sell_costs=sell_costs,
            scope=repos.scope_token,
            voucher_lines_of=voucher_lines_of,
        ),
        sell_costs=sell_costs,
        kind_units=kind_units,
        scope=repos.scope_token,
        voucher_lines_of=voucher_lines_of,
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
                # 🚨 user_id / ledger_id 都必须跟着凭证头一起写，漏一个都有后果且不报错：
                # ① ``JournalRepository.clear_lines()`` 按作用域删行 ⇒ 永远是删不掉
                #    或删错账本的行（见那里的文档：历史行全是 NULL 时越叠越多；
                #    按 user_id 删时会误删同一用户的**另一本账本**的凭证）；
                # ② 按科目读分录的出口（``lines_by_account`` / ``lines_with_account``）
                #    只按 ``account_id`` 过滤，别人的行会被当成本账的行算进余额。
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

    # 分录重建完成 ⇒ 此刻「哪只标的还有仓位」是最新事实，正好回收孤儿持仓科目
    # （改了买卖的标的代码之后，旧标的按代码自动建的那条科目就成了空壳）。
    # 延迟导入：seed 只在函数内部用 journaling，避免模块层的相互引用。
    from .seed import retire_orphan_holdings

    retire_orphan_holdings(repos)
