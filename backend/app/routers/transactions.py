"""交易流水接口。"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json

from fastapi import APIRouter, Depends, Query, Response

from ..core.deps import get_repos, parse_date, patch_payload
from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from ..schemas import (
    TransactionBatchIn,
    TransactionIdsIn,
    TransactionIn,
    TransactionPatch,
    TransactionPurgeIn,
)
from ..services import ledger, state
from ..services.serializers import transaction_out
from ..modules.personal.services import state as personal_state

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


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
    return personal_state.build_transaction_page(
        repos,
        type=type,
        account_id=account_id,
        tag_ids=tag_ids,
        party_id=party_id,
        currency=currency,
        category=category,
        keyword=q,
        date_from=parse_date(date_from),
        date_to=parse_date(date_to),
        page=page,
        size=size,
    )


# ------------------------------------------------------------------
# 静态路径必须声明在 /{tx_id} 之前，否则 "trash" 会被当成交易 ID 匹配走。
# ------------------------------------------------------------------
@router.get("/trash", summary="回收站列表（已软删除的流水）")
def list_trash(
    q: str | None = Query(None, description="关键字：备注/分类/对象/标签/账户名"),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return state.build_trash_page(repos, keyword=q, limit=limit, offset=offset)


@router.post("/batch-delete", summary="批量删除流水（软删除，进回收站）")
def batch_delete_transactions(
    payload: TransactionBatchIn,
    repos: Repositories = Depends(get_repos),
) -> dict:
    return ledger.batch_delete_transactions(repos, payload.model_dump(by_alias=False))


@router.post("/batch-restore", summary="从回收站恢复流水")
def batch_restore_transactions(
    payload: TransactionIdsIn,
    repos: Repositories = Depends(get_repos),
) -> dict:
    return ledger.restore_transactions(repos, payload.ids)


@router.post("/batch-purge", summary="彻底删除回收站流水（不可恢复）")
def batch_purge_transactions(
    payload: TransactionPurgeIn,
    repos: Repositories = Depends(get_repos),
) -> dict:
    return ledger.purge_transactions(repos, payload.model_dump(by_alias=False))


# ------------------------------------------------------------------
# 导出 / 导入（静态路径必须在 /{tx_id} 之前）
# ------------------------------------------------------------------
CSV_COLUMNS = [
    "date", "type", "accountId", "toAccountId", "amount", "toAmount",
    "currency", "rate", "qty", "price", "instrument", "kind",
    "category", "partyId", "tagIds", "note",
]


@router.get("/export", summary="导出流水（JSON / CSV）")
def export_transactions(
    format: str = Query("json", description="json | csv"),
    type: str | None = Query(None),
    account_id: str | None = Query(None, alias="accountId"),
    tag_ids: list[str] | None = Query(None, alias="tagIds"),
    party_id: str | None = Query(None, alias="partyId"),
    currency: str | None = None,
    category: str | None = None,
    q: str | None = Query(None),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    repos: Repositories = Depends(get_repos),
) -> Response:
    filters = repos.transactions.build_filters(
        type=type,
        account_id=account_id,
        party_id=party_id,
        currency=currency,
        category=category,
        keyword=q,
        date_from=parse_date(date_from),
        date_to=parse_date(date_to),
        tag_ids=tag_ids,
    )
    items = repos.transactions.query(filters=filters, limit=None)
    rows = [transaction_out(t) for t in items]

    if format == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            row = dict(r)
            if row.get("tagIds"):
                row["tagIds"] = ";".join(row["tagIds"])
            writer.writerow(row)
        return Response(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=transactions.csv"},
        )

    return Response(
        content=json.dumps(rows, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=transactions.json"},
    )


@router.post("/import", summary="导入流水（JSON / CSV）")
def import_transactions(
    payload: dict,
    format: str = Query("json", description="json | csv"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    raw_items = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(raw_items, list):
        raise RepositoryError("导入数据应为数组格式", 400)

    created = 0
    errors: list[str] = []
    for i, item in enumerate(raw_items):
        try:
            if format == "csv":
                tag_ids_str = item.get("tagIds", "")
                item["tagIds"] = [t for t in tag_ids_str.split(";") if t] if tag_ids_str else []
            ledger.create_transaction(repos, item)
            created += 1
        except Exception as exc:
            errors.append(f"第 {i + 1} 行：{exc}")

    return {"created": created, "errors": errors}


@router.get("/{tx_id}", summary="流水详情")
def get_transaction(tx_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    tx = repos.transactions.get_or_404(tx_id, "交易")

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
