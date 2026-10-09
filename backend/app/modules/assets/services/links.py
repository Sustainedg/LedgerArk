"""资产 ↔ 流水 的关联（**只读账本，绝不写**）。

🚨 本文件是模块「不碰账本表」硬边界**唯一**的例外处，理由与取舍写在
``db/models.py::AssetTxLink`` 的类文档里，一句话版本：

    关联只是**贴标签**（存两个 id），读流水是**只读**的；资产侧从不写
    ``transactions`` / ``journal_*``，登记资产也依然不生成任何流水。

三条实现纪律：

1. **写只碰本表**。``create_links`` 写 ``asset_tx_links``，读流水一律走
   ``repos.transactions.by_ids``（**只读**）。
2. **不建外键，所以校验必须两头兜**：``asset_id`` 要属于当前作用域，
   ``tx_id`` 也要属于当前作用域（否则能把别人的流水挂到自己的资产上，
   再从资产页读到别人的金额 —— 这是实打实的信息泄露）。
3. **流水被删（软删）后关联行留着**：``by_ids`` 默认过滤软删，于是那笔流水查不到，
   出参里给 ``missing: true``，前端显示「流水已删除」。跟着流水一起吞掉关联记录，
   等于让用户手工维护的东西无声消失。
"""
from __future__ import annotations

from typing import Any

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories
from ....services import serializers as S


def _get_asset(repos: Repositories, asset_id: str):
    """取资产并校验作用域（``get_or_404`` 叠加 ``scope()``，越权即 404）。"""
    if not asset_id:
        raise RepositoryError("缺少资产 id")
    return repos.asset_items.get_or_404(asset_id, "资产")


def _resolve_tx_ids(repos: Repositories, tx_ids: Any) -> list[str]:
    """把入参的流水 id 列表收敛成「**确实属于当前用户 / 账本且未删除**」的那些。

    🚨 这条校验不能省：``asset_tx_links`` 没有外键（两边都是软删除，加约束会撞
    ``FOREIGN KEY constraint failed``），不校验就能把**别人的流水 id** 挂到自己的
    资产上，然后从资产页读到别人的金额与备注 —— 实打实的越权读取。
    收敛（丢弃而非报错）与项目既有口径一致：用户勾了一堆流水，其中几笔刚被删掉，
    不该让整个关联失败。
    """
    clean = [str(t).strip() for t in (tx_ids or []) if str(t or "").strip()]
    clean = list(dict.fromkeys(clean))[:100]      # 去重 + 上限，防一次性灌爆
    if not clean:
        return []
    found = repos.transactions.by_ids(clean)
    ok = {t.id for t in found}
    return [t for t in clean if t in ok]


def _link_payload(link, row) -> dict:
    """一条关联 + 它那笔流水的摘要（``row`` 为 None 就是「流水已删除」）。

    金额给 ``amount``（原币）与 ``baseAmount``（本位币）两个口径 ——
    资产可能登记在多币种账本里，只给一个数字用户会以为自己记错了。
    """
    if row is None:
        return {"id": link.id, "txId": link.tx_id, "note": link.note, "missing": True}
    out = S.transaction_out(row)
    out.update({"id": link.id, "txId": link.tx_id, "note": link.note, "missing": False})
    return out


def list_links(repos: Repositories, asset_id: str) -> list[dict]:
    """列某件资产的全部关联流水（**按流水日期倒序**，与流水页的习惯一致）。

    ⚠️ 流水是**只读**的：这里只调 ``by_ids``，绝不写 ``transactions``。
    """
    _get_asset(repos, asset_id)
    links = repos.asset_tx_links.list_by_asset(asset_id)
    if not links:
        return []
    # ⚠️ `by_ids` **默认过滤软删**（走 scope()），所以那笔被删的流水会查不到 ——
    #    这正是我们要的：关联行留着，但如实告诉前端「这笔已删除」，而不是把关联一起吞掉。
    txs = {t.id: t for t in repos.transactions.by_ids([l.tx_id for l in links])}
    out = [_link_payload(l, txs.get(l.tx_id)) for l in links]
    # 分两段排：还看得到的按日期**倒序**在前，缺失的沉到末尾。
    # 一步到位做不到 —— 缺失项 date 为空串，倒序时会被顶到最前面。
    visible = sorted(
        (d for d in out if not d.get("missing")),
        key=lambda d: (d.get("date") or "", d.get("id") or ""),
        reverse=True,
    )
    gone = [d for d in out if d.get("missing")]
    return visible + gone


def create_links(repos: Repositories, asset_id: str, tx_ids: Any, note: str = "") -> dict:
    """批量关联流水到某件资产。**幂等**：已关联的静默跳过，不报 400。

    为什么幂等而不是报错：前端是「勾选 → 确定」，用户很容易重复点。
    唯一索引 ``uq_asset_tx_links`` 兜住并发，服务层再兜一次幂等语义。
    """
    _get_asset(repos, asset_id)
    wanted = _resolve_tx_ids(repos, tx_ids)
    if not wanted:
        raise RepositoryError("没有可关联的流水（可能已被删除）")
    exist = {l.tx_id for l in repos.asset_tx_links.list_by_asset(asset_id)}
    fresh = [t for t in wanted if t not in exist]
    payload = (note or "").strip()[:120]
    for tx_id in fresh:
        repos.asset_tx_links.create({"asset_id": asset_id, "tx_id": tx_id, "note": payload})
    return {"assetId": asset_id, "added": len(fresh), "skipped": len(wanted) - len(fresh)}


def remove_links(repos: Repositories, asset_id: str, link_ids: Any) -> dict:
    """解除关联（**只删关联行**，流水本身一个字都不动）。

    ⚠️ 这条是本模块对账本的**唯一**写操作，而它写的是**自己的表** ——
    「解除关联」绝不能变成「删除流水」，所以这里刻意不碰 ``transactions``。
    """
    _get_asset(repos, asset_id)
    ids = [str(x).strip() for x in (link_ids or []) if str(x or "").strip()]
    if not ids:
        raise RepositoryError("缺少要解除的关联 id")
    removed = repos.asset_tx_links.delete_for_asset(asset_id, ids)
    return {"assetId": asset_id, "removed": removed}


def tx_count_by_asset(repos: Repositories, asset_ids: list[str]) -> dict[str, int]:
    """批量统计各资产关联了几笔流水（列表页卡片显示「3 笔流水」）。"""
    if not asset_ids:
        return {}
    return {aid: len(rows) for aid, rows in repos.asset_tx_links.list_by_assets(asset_ids).items()}


__all__ = ["create_links", "list_links", "remove_links", "tx_count_by_asset"]
