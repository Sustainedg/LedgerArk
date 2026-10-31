# AI生成
"""财务报表接口（``financial_statements`` 模块）。

**系统级模块**（不可关停）—— 会计的基本职能，与试算平衡表同属账务基础设施。
仅企业 / 团队账本可用：个人账本（``kind=personal``）不显示财务报表 ——
个人记账不需要资产负债表与利润表，入口反而干扰。路由层对个人账本直接 404。
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query

from ..core.deps import get_repos, parse_date
from ..db.models import Ledger
from ..domain.cycles import resolve_period
from ..modules.financial_statements.services import reports
from ..repositories.repos import Repositories
from ..services.serializers import decimal_payload

router = APIRouter(prefix="/api/financial_statements", tags=["financial_statements"])


def _require_enterprise_ledger(repos: Repositories) -> str:
    """校验当前账本非个人账本，返回会计准则。

    个人账本（``kind=personal``）不提供财务报表 —— 路由层直接 404，
    与模块关停同姿态（不是运行时判断，而是路由根本不响应）。

    会计准则从 ``Ledger.accounting_standard`` 读取（创建时选定，不可变更）。
    """
    if not repos.ledger_id:
        # 未迁移到多账本的老库：默认视为个人账本
        raise HTTPException(status_code=404, detail="财务报表仅适用于企业 / 团队账本")
    ledger = repos.session.get(Ledger, repos.ledger_id)
    if ledger and ledger.kind == "personal":
        raise HTTPException(status_code=404, detail="财务报表仅适用于企业 / 团队账本")
    # 会计准则从账本读取（创建时选定，不可变更）
    standard = getattr(ledger, "accounting_standard", None) or "general"
    return standard


@router.get("/balance-sheet", summary="资产负债表")
def balance_sheet(
    as_of: str | None = Query(
        None, alias="asOf",
        description="截至日期 YYYY-MM-DD，默认全部（当前时点）",
    ),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """资产负债表：资产 = 负债 + 权益。

    * 资产按**市值**口径（持仓科目用数量 × 单价，其余按汇率折算）。
    * 备抵科目（累计折旧 / 摊销）显示为资产减项。
    * 未实现损益（持仓浮动盈亏）作为权益的插项，使两边配平。
    * 报表格式按**会计准则**设置调整（企业 / 小企业 / 事业单位）。
    """
    standard = _require_enterprise_ledger(repos)
    return decimal_payload(
        reports.balance_sheet(repos, as_of=parse_date(as_of), standard=standard)
    )


@router.get("/income-statement", summary="利润表")
def income_statement(
    period: str = Query("all", description="month / 3m / year / custom / all"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """利润表：收入 − 支出 = 本期净利润。

    本期发生额 = 期末余额 − 期初余额。
    ``period=all`` 或不传 ``from`` / ``to`` 时为累计（从建账起）。
    """
    standard = _require_enterprise_ledger(repos)
    start, end = resolve_period(period, parse_date(date_from), parse_date(date_to))
    payload = reports.income_statement(
        repos, date_from=start, date_to=end, standard=standard,
    )
    payload["range"] = {
        "period": period,
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
    }
    return decimal_payload(payload)


@router.get("/cash-flow", summary="现金流量表")
def cash_flow(
    period: str = Query("all", description="month / 3m / year / custom / all"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    """现金流量表（直接法）：经营活动 / 投资活动 / 筹资活动。

    逐笔流水按类型与涉及科目归入三大类，每类分流入与流出。
    ``period=all`` 或不传 ``from`` / ``to`` 时为累计（从建账起）。
    """
    standard = _require_enterprise_ledger(repos)
    start, end = resolve_period(period, parse_date(date_from), parse_date(date_to))
    payload = reports.cash_flow_statement(
        repos, date_from=start, date_to=end, standard=standard,
    )
    payload["range"] = {
        "period": period,
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
    }
    return decimal_payload(payload)
