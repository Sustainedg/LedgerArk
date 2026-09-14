"""账户接口。"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select

from ..db.models import Transaction
from ..core.deps import get_repos, patch_payload
from ..domain.balances import compute_balances_minor
from ..domain.cycles import cycle_of, next_cycle, previous_cycle
from ..domain.catalog import SECURITY_KINDS
from ..domain.money import from_micro, from_minor, from_qty_minor
from ..repositories.repos import Repositories
from ..schemas import AccountIn, AccountPatch
from ..services import balances as balances_service
from ..services import ledger
from ..services import state as state_service
from ..services.serializers import account_out, tree_of

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


def _with_balances(repos: Repositories) -> list[dict]:
    accounts, balances = balances_service.account_balances(repos)
    sec_codes = frozenset(c.code for c in repos.currencies.list() if c.kind in SECURITY_KINDS)
    rates = balances_service.fx_service.mid_rate_map(repos)
    tree = tree_of(accounts)
    return [
        account_out(a, balance=(
            from_qty_minor(balances.get(a.id, 0)) * from_micro(rates.get(a.currency, 1_000_000))
            if a.currency in sec_codes
            else from_minor(balances.get(a.id, 0))
        ), tree=tree)
        for a in accounts
    ]


@router.get("", summary="账户列表（含余额）")
def list_accounts(
    # 同 reconciliations 的 accountId：查询参数要显式 alias，否则前端发 camelCase 会被静默忽略
    include_archived: bool = Query(True, alias="includeArchived", description="是否包含已归档账户"),
    repos: Repositories = Depends(get_repos),
) -> list[dict]:
    rows = _with_balances(repos)
    if not include_archived:
        rows = [r for r in rows if not r["archived"]]
    return rows


@router.get("/{account_id}", summary="账户详情（含周期与使用统计）")
def get_account(account_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    account = repos.accounts.get_or_404(account_id, "账户")
    sec_codes = frozenset(c.code for c in repos.currencies.list() if c.kind in SECURITY_KINDS)
    rates = balances_service.fx_service.mid_rate_map(repos)
    bal_minor = balances_service.balance_of(repos, account.id)
    data = account_out(
        account,
        balance=(from_qty_minor(bal_minor) * from_micro(rates.get(account.currency, 1_000_000))
                 if account.currency in sec_codes
                 else from_minor(bal_minor)),
    )
    # 走仓储而非手写 SQL：回收站里的流水不该继续计入（口径同侧栏角标）
    data["transactionCount"] = repos.accounts.usage_counts().get(account_id, 0)
    return data


@router.get("/{account_id}/statement", summary="指定日期的账面余额与账单周期")
def account_statement(
    account_id: str,
    on: str | None = Query(None, description="参考日期 YYYY-MM-DD，默认今天"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """对账表单需要：某一天的账面余额 + 该日所属周期 + 上/下周期。

    这些推算属于业务逻辑，留在后端；前端只负责展示。
    """
    account = repos.accounts.get_or_404(account_id, "账户")
    ref = dt.date.fromisoformat(on) if on else dt.date.today()

    balance_minor = _balance_as_of(repos, account_id, ref)
    return {
        "accountId": account_id,
        "currency": account.currency,
        "on": ref.isoformat(),
        "balance": float(from_minor(balance_minor)),
        "cycle": cycle_of(account, ref).to_dict(),
        "lastCycle": previous_cycle(account, ref).to_dict(),
        "nextCycle": next_cycle(account, ref).to_dict(),
        "cycleLabel": cycle_of(account, ref).label,
    }


def _balance_as_of(repos: Repositories, account_id: str, ref: dt.date) -> int:
    return balances_service.balance_of(repos, account_id, up_to=ref)


@router.get("/{account_id}/recon-board", summary="账户对账面板（账单周期的收支汇总与逐笔核对清单）")
def recon_board(
    account_id: str,
    on: str | None = Query(None, description="锚点日期 YYYY-MM-DD，落在哪个周期就看哪个周期，默认今天"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """账户对账页的唯一数据源：周期边界 + 收支汇总 + 流水清单 + 本期对账记录。

    周期推算、余额、收支口径全部在后端算完，前端只负责画与勾选。
    """
    ref = dt.date.fromisoformat(on) if on else None
    return state_service.build_recon_board(repos, account_id, ref)


@router.post("", status_code=201, summary="新增账户")
def create_account(payload: AccountIn, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.create_account(repos, payload.model_dump(by_alias=False))


@router.patch("/{account_id}", summary="修改账户")
def update_account(account_id: str, payload: AccountPatch,
                   repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_account(repos, account_id, patch_payload(payload))


@router.delete("/{account_id}", summary="删除账户（关联流水保留但解除关联）")
def delete_account(account_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_account(repos, account_id)


@router.post("/{account_id}/archive", summary="切换归档状态")
def toggle_archive(account_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.toggle_account_archive(repos, account_id)
