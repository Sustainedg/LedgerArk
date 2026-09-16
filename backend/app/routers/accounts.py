"""账户接口。"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select

from ..db.models import Transaction
from ..core.deps import get_repos, patch_payload
from ..domain.cycles import cycle_of, next_cycle, previous_cycle
from ..domain.money import from_minor
from ..repositories.repos import Repositories
from ..schemas import AccountIn, AccountPatch
from ..services import balances as balances_service
from ..services import ledger
from ..modules.personal.domain.catalog import nature_for_type
from ..modules.personal.services import state as personal_state
from ..services.serializers import account_out, tree_of

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


def _with_balances(repos: Repositories) -> list[dict]:
    accounts, balances = balances_service.account_balances(repos)
    # 证券判定与「余额 → 本位币金额」都走唯一出口（services.balances），
    # 这里不再自己写三元判断 —— 抄错一次就是一次静默算错（G4）
    codes = balances_service.security_codes(repos)
    # 估值单价走唯一出口（行情 → 建档价 → 证券的成本价兜底 → 1），
    # 别再自己调 fx.mid_rate_map，两套取价链必然对不上账
    rates = balances_service.valuation_price_map(repos, accounts=accounts)
    values = balances_service.account_values(accounts, balances, rates, codes)
    tree = tree_of(accounts)
    # 「这个科目被多少笔流水用过」：前端据此把不能挂子科目的父科目置灰，
    # 免得用户填完一整张表单才撞上 400。判据收在仓储层，前端不自己数流水。
    usage = repos.accounts.posting_counts()
    # 账户列表 = 用户自己的账户。**标的持仓科目**（后端按标的自动维护的那些）
    # 不在这里出现：用户既创建不了也选不中，露出来只会和持仓页重复一遍。
    return [
        account_out(a, balance=values.get(a.id, Decimal("0")), tree=tree, usage=usage)
        for a in balances_service.exclude_holdings(accounts)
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
    codes = balances_service.security_codes(repos)
    rates = balances_service.valuation_price_map(repos)
    bal_minor = balances_service.balance_of(repos, account.id)
    data = account_out(
        account,
        balance=balances_service.account_value(account, bal_minor, rates, codes),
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
    return personal_state.build_recon_board(repos, account_id, ref)


@router.get("/{account_id}/overview", summary="账户详情页数据源（资产构成 + 本期账单 + 最近流水 + 对账记录）")
def account_overview(
    account_id: str,
    repos: Repositories = Depends(get_repos),
) -> dict:
    """**账户详情页**的一次性数据源：一个账户的完整画像。

    与 ``/recon-board`` 的分工：那边只服务**对账这一个动作**（逐笔勾选 + 留结论），
    这边服务**看一眼就懂**（这个账户里有多少钱、什么币种、有没有股票、最近花了什么）。
    两者共用 ``recon_domain.cycle_*`` 与 ``balances_service``，不各自算一套。

    资产构成按**资产类型**归组下发（``assetGroups``）：现金一类、每种标的类型一类，
    每类带自己的小计与占比。「基准币」不是一种类型而是币种在折本位时的角色，
    所以本位币那一行仍归「现金」。
    """
    return personal_state.build_account_overview(repos, account_id)


@router.post("", status_code=201, summary="新增科目（账户 / 分类共用一张表）")
def create_account(payload: AccountIn, repos: Repositories = Depends(get_repos)) -> dict:
    data = payload.model_dump(by_alias=False)
    # 带币种集合 = 「新增一个（可能多币种的）资金账户」：服务端会建母账户 +
    # 每个币种一个叶子，返回钱包读模型；这是账户页唯一使用的姿势。
    if data.get("currencies"):
        if data.get("nature") is None:
            data["nature"] = nature_for_type(data.get("type"))
        return ledger.create_wallet(repos, data)
    # nature 的三条来源，优先级从高到低：父科目 > 显式指定 > 业务子类型推导。
    # 前两条在 services.ledger 里落地（子承父性质是硬约束），这里只补最后那条兜底 ——
    # 它同时也是「credit ⇒ liability」这种信用卡语义的唯一落点。
    if data.get("nature") is None and not data.get("parent_id"):
        data["nature"] = nature_for_type(data.get("type"))
    return ledger.create_account(repos, data)


@router.patch("/{account_id}", summary="修改科目")
def update_account(account_id: str, payload: AccountPatch,
                   repos: Repositories = Depends(get_repos)) -> dict:
    data = patch_payload(payload)
    # 🚨 只在「资金类科目」上让 type 反推 nature。收支科目的 type 是 "none"，
    # 若一并走推导，改一次分类名就会把它的 nature 改成 asset —— 一个支出分类
    # 当场变成资产科目，净资产与统计静默错位且不报错。
    if "type" in data and "nature" not in data:
        current = repos.accounts.get(account_id)
        if current is not None and current.nature in ("asset", "liability"):
            data["nature"] = nature_for_type(data["type"])
    return ledger.update_account(repos, account_id, data)


@router.delete("/{account_id}", summary="删除账户（关联流水保留但解除关联）")
def delete_account(account_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.delete_account(repos, account_id)


@router.post("/{account_id}/archive", summary="切换归档状态")
def toggle_archive(account_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.toggle_account_archive(repos, account_id)
