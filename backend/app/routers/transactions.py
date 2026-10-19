"""交易流水接口。"""
from __future__ import annotations

import csv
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
from ..services.serializers import actor_label, actor_of, transaction_out, user_labels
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
    user_id: str | None = Query(
        None, alias="userId",
        description="记账人（用户 id）。传 __system__ 表示「没有记账人的那一桶」"
                    "（定时任务 / 折旧 / 分摊生成的流水；取值见返回体的 actors）"),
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
        user_id=user_id,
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
    # 「记账人」两列。**加在末尾**（而不是插在 note 旁边）：已有的脚本 / 表格
    # 按列序号取数，插在中间会把它们的每一列都错位一格。
    # ``userId`` 与 JSON 出参同名同值（落库的原始 id）；``actorName`` 是**给人看的
    # 那一行字**（见 ``serializers.actor_label``：姓名 → 裸 id → 「系统」）。
    # 两列都要：名字是给人读的，id 是给「拿 CSV 回填 / 二次加工」的人用的。
    "userId", "actorName",
    # 末尾追加：可选时刻，留空 = 只记到日期。加在最后不破坏已有脚本的列序号。
    "time",
    # 末尾再追加：转账往来类型（内转 / 借款 / 还款 / …）。同样只在末尾追加，
    # 非转账行统一为 internal —— 与 JSON 出参同口径（serializers.transaction_out）。
    "transferType",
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
    user_id: str | None = Query(None, alias="userId",
                               description="记账人。与列表页同一个口径，导出要跟着筛"),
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
        user_id=user_id,
    )
    items = repos.transactions.query(filters=filters, limit=None)
    # 导出也是**读**路径（JSON 导出直接就是上面那些字段的形状）⇒ 一律带上记账人姓名，
    # 否则导出的文件里只剩 ``userId`` 这种裸 id，而成员关系早就不在了。
    labels = user_labels(repos.session, [t.user_id for t in items])
    rows = [transaction_out(t, actor=actor_of(labels, t.user_id)) for t in items]

    if format == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            row = dict(r)
            if row.get("tagIds"):
                row["tagIds"] = ";".join(row["tagIds"])
            # ``actor`` 是**结构化**的（``{username, displayName}``），CSV 一格装不下
            # ⇒ 拍平成人看的那一行字；JSON 侧不动（那边保留结构）。
            row["actorName"] = actor_label(row.get("actor"), row.get("userId"))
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

    # 详情页**永远**显示「记账人」这一格，所以要在这里就把姓名查出来：
    # ``userId`` 只能靠本账本成员表翻译，而记账人**可能已经被移出账本**了
    # （成员关系比流水短命），那种情况下前端会渲染成裸 id。
    labels = user_labels(repos.session, [tx.user_id])
    return transaction_out(tx, actor=actor_of(labels, tx.user_id))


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
