"""基础目录接口：账户分组 / 标签 / 交易对象 / 币种。

这四类资源的 CRUD 形状完全一致（list / create / patch / delete）。

实现是**手写的 16 个端点**，不是工厂生成 —— FastAPI 靠函数签名生成 OpenAPI
与请求校验，工厂闭包会把签名退化成 ``**kwargs``，接口文档与入参校验都会失真。
形状统一靠这四段代码彼此对齐来维持：改动其中一组时，请顺带看另外三组。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..core.deps import get_repos, patch_payload
from ..repositories.repos import Repositories
from ..schemas import (
    CurrencyIn,
    CurrencyPatch,
    GroupIn,
    GroupPatch,
    PartyIn,
    PartyPatch,
    TagIn,
    TagPatch,
)
from ..services import ledger
from ..services.serializers import currency_out, group_out, party_out, tag_out

groups = APIRouter(prefix="/api/groups", tags=["groups"])
tags = APIRouter(prefix="/api/tags", tags=["tags"])
parties = APIRouter(prefix="/api/parties", tags=["parties"])
currencies = APIRouter(prefix="/api/currencies", tags=["currencies"])


# ------------------------------------------------------------------
# 分组
# ------------------------------------------------------------------
@groups.get("", summary="分组列表（按 sort 升序）")
def list_groups(repos: Repositories = Depends(get_repos)) -> list[dict]:
    rows = repos.groups.list()
    counts = {g.id: 0 for g in rows}
    for acc in repos.accounts.list():
        if acc.group_id in counts:
            counts[acc.group_id] += 1
    return [{**group_out(g), "accountCount": counts.get(g.id, 0)} for g in rows]


@groups.post("", status_code=201, summary="新增分组")
def create_group(payload: GroupIn, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.create_group(repos, payload.model_dump(by_alias=False))


@groups.patch("/{group_id}", summary="修改分组")
def update_group(group_id: str, payload: GroupPatch,
                 repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_group(repos, group_id, patch_payload(payload))


@groups.delete("/{group_id}", summary="删除分组（组内账户变为未分组）")
def delete_group(group_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_group(repos, group_id)


# ------------------------------------------------------------------
# 标签
# ------------------------------------------------------------------
@tags.get("", summary="标签列表（含使用次数）")
def list_tags(repos: Repositories = Depends(get_repos)) -> list[dict]:
    counts = repos.tags.usage_counts()
    return [{**tag_out(t), "usageCount": counts.get(t.id, 0)} for t in repos.tags.list()]


@tags.post("", status_code=201, summary="新增标签")
def create_tag(payload: TagIn, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.create_tag(repos, payload.model_dump(by_alias=False))


@tags.patch("/{tag_id}", summary="修改标签")
def update_tag(tag_id: str, payload: TagPatch,
               repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_tag(repos, tag_id, patch_payload(payload))


@tags.delete("/{tag_id}", summary="删除标签（自动解除各处引用）")
def delete_tag(tag_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_tag(repos, tag_id)


# ------------------------------------------------------------------
# 交易对象
# ------------------------------------------------------------------
@parties.get("", summary="交易对象列表（含使用次数）")
def list_parties(repos: Repositories = Depends(get_repos)) -> list[dict]:
    counts = repos.parties.usage_counts()
    return [{**party_out(p), "usageCount": counts.get(p.id, 0)} for p in repos.parties.list()]


@parties.post("", status_code=201, summary="新增交易对象")
def create_party(payload: PartyIn, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.create_party(repos, payload.model_dump(by_alias=False))


@parties.patch("/{party_id}", summary="修改交易对象")
def update_party(party_id: str, payload: PartyPatch,
                 repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_party(repos, party_id, patch_payload(payload))


@parties.delete("/{party_id}", summary="删除交易对象")
def delete_party(party_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_party(repos, party_id)


# ------------------------------------------------------------------
# 币种
# ------------------------------------------------------------------
@currencies.get("", summary="币种列表")
def list_currencies(repos: Repositories = Depends(get_repos)) -> list[dict]:
    base = repos.settings.get_singleton().base_currency
    return [{**currency_out(c), "isBase": c.code == base} for c in repos.currencies.list()]


@currencies.post("", status_code=201, summary="新增币种")
def create_currency(payload: CurrencyIn,
                    repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.create_currency(repos, payload.model_dump(by_alias=False))


@currencies.patch("/{code}", summary="修改币种（名称 / 符号 / 汇率）")
def update_currency(code: str, payload: CurrencyPatch,
                    repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_currency(repos, code, patch_payload(payload))


@currencies.delete("/{code}", summary="删除币种")
def delete_currency(code: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_currency(repos, code)
