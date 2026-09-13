"""交易流水接口。"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_repos, patch_payload
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from ..schemas import TransactionIn, TransactionPatch
from ..services import ledger, state

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


def _parse_date(value: str | None) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise RepositoryError(f"日期格式应为 YYYY-MM-DD，收到：{value}") from exc


@router.get("", summary="流水列表（筛选 + 分页 + 区间汇总）")
def list_transactions(
    type: str | None = Query(None, description="expense / income / transfer"),
    account_id: str | None = Query(None, alias="accountId"),
    tag_ids: list[str] | None = Query(None, alias="tagIds"),
    party_id: str | None = Query(None, alias="partyId"),
    currency: str | None = None,
    category: str | None = None,
    q: str | None = Query(None, description="关键字：备注/分类/对象/标签/账户名"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    page: int = Query(0, ge=0, description="从 0 开始的页码"),
    size: int = Query(50, ge=1, le=500),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return state.build_transaction_page(
        repos,
        type=type,
        account_id=account_id,
        tag_ids=tag_ids,
        party_id=party_id,
        currency=currency,
        category=category,
        keyword=q,
        date_from=_parse_date(date_from),
        date_to=_parse_date(date_to),
        page=page,
        size=size,
    )


@router.get("/{tx_id}", summary="流水详情")
def get_transaction(tx_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    tx = repos.transactions.get_or_404(tx_id, "交易")
    from ..services.serializers import transaction_out

    return transaction_out(tx)


@router.post("", status_code=201, summary="新增流水")
def create_transaction(payload: TransactionIn,
                       repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.create_transaction(repos, payload.model_dump(by_alias=False))


@router.patch("/{tx_id}", summary="修改流水")
def update_transaction(tx_id: str, payload: TransactionPatch,
                       repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_transaction(repos, tx_id, patch_payload(payload))


@router.delete("/{tx_id}", summary="删除流水")
def delete_transaction(tx_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_transaction(repos, tx_id)
