"""设置与统计聚合接口。"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Query

from ..core.deps import get_repos, parse_date, patch_payload
from ..domain.cycles import resolve_period
from ..repositories.repos import Repositories
from ..services import module_settings
from ..schemas import PeriodClosingIn, SettingsPatch
from ..services import closing as closing_service
from ..services import balances as balances_service
from ..services import ledger
from ..modules.personal.services import state as personal_state

settings_router = APIRouter(prefix="/api/settings", tags=["settings"])
analytics_router = APIRouter(prefix="/api", tags=["analytics"])
#: 月末结账（设置页的一个标签）。放本模块是因为它属于「设置」这一族操作，
#: 且与 /api/settings 同属单例配置类写操作，另开文件只会多一处 include_router。
closing_router = APIRouter(prefix="/api/closings", tags=["closings"])


# ------------------------------------------------------------------
# 设置
# ------------------------------------------------------------------
@settings_router.get("", summary="读取全局设置")
def read_settings(repos: Repositories = Depends(get_repos)) -> dict:
    from ..services.serializers import settings_out

    return settings_out(module_settings.view(repos))


@settings_router.patch("", summary="更新设置（部分字段）")
def update_settings(payload: SettingsPatch,
                    repos: Repositories = Depends(get_repos)) -> dict:
    return ledger.update_settings(repos, patch_payload(payload))


@settings_router.post("/bark/test", summary="发送一条 Bark 测试推送")
def test_bark_push(repos: Repositories = Depends(get_repos)) -> dict:
    """按**已保存**的通知设置发一条测试推送。

    刻意不接收请求体里的临时值：测试的意义就是「保存下来的这串 key 到底通不通」，
    拿还没落库的输入去测，测通了保存失败也没用。前端因此是「先保存、再测试」。

    文案把**生效口径**一并说出来（推几台设备 / 有没有加密 / 什么级别）：
    用户最容易搞错的正是「我改了设置但手机没变」——而那多半是没点保存，
    或者加密密钥与手机 App 里那份对不上。
    """
    from ..services import bark as bark_service

    setting = module_settings.view(repos)
    keys = bark_service.parse_keys(setting.notify_bark_key)
    if not bark_service.is_configured(setting.notify_bark_server, keys):
        return {"ok": False, "error": "请先填写 Bark 设备 Key 并保存"}
    ok, message = bark_service.send(
        setting.notify_bark_server,
        keys,
        "LedgerArk 测试通知",
        "如果你在手机上看到了这条，说明 Bark 配置正确。",
        group=setting.notify_bark_group,
        sound=setting.notify_bark_sound,
        icon=setting.notify_bark_icon,
        level=setting.notify_bark_level,
        crypto=setting.notify_bark_crypto is True,
        crypto_key=setting.notify_bark_crypto_key,
        crypto_algo=setting.notify_bark_crypto_algo,
        crypto_mode=setting.notify_bark_crypto_mode,
    )
    if ok and setting.notify_bark_crypto is True:
        # 加密是唯一一种「发出去了但手机可能解不开」的情况，
        # 回执里点出来，避免用户把「Decryption Failed」当成本项目的 bug。
        message += "；已加密，手机需用同一密钥才能解密"
    return {"ok": ok, "message": message}


# ------------------------------------------------------------------
# 聚合
# ------------------------------------------------------------------
@analytics_router.get("/dashboard", summary="总览页聚合")
def dashboard(repos: Repositories = Depends(get_repos)) -> dict:
    return personal_state.build_dashboard(repos)


@analytics_router.get("/stats", summary="统计聚合（供 AI 面板取数与冒烟测试；原「统计」页 2026-10-14 下线）")
def stats(
    period: str = Query("month", description="month / 3m / year / custom / all"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return personal_state.build_stats(
        repos,
        period=period,
        date_from=parse_date(date_from),
        date_to=parse_date(date_to),
    )


@analytics_router.get("/fx-pnl", summary="已实现汇兑损益（汇总 + 逐笔明细）")
def fx_pnl_list(
    period: str = Query("all", description="month / 3m / year / custom / all"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    from ..services import fx_pnl as fx_pnl_service
    from ..services.serializers import decimal_payload

    start, end = resolve_period(period, parse_date(date_from), parse_date(date_to))
    return decimal_payload({
        "range": {
            "period": period,
            "from": start.isoformat() if start else None,
            "to": end.isoformat() if end else None,
        },
        "totals": fx_pnl_service.totals(repos, date_from=start, date_to=end),
        "items": fx_pnl_service.detail(repos, date_from=start, date_to=end),
    })


# ------------------------------------------------------------------
# 负债管理页（个人账本的往来欠款读模型）
# ------------------------------------------------------------------
# 只读聚合，无写操作 —— 与 fx-pnl 同族。**只对个人账本有意义**：企业 / 团队
# 账本的「记一笔」是借贷凭证表单，没有往来转账这层语义（本功能明确只做
# 个人侧）。这里在**读路径**上按账本类型分派：企业账本访问时回 404
# （与可关停模块「关了就不注册」同一姿态），而不是返回一份永远为空的
# 列表 —— 空列表会把「按设计不适用」伪装成「你没有负债」。
@analytics_router.get("/liabilities", summary="负债管理：按交易对象归组的欠款读模型")
def liabilities_list(repos: Repositories = Depends(get_repos)) -> dict:
    _require_personal_ledger(repos)
    return personal_state.build_liabilities(repos)


@analytics_router.get("/liabilities/{party_id}",
                      summary="负债管理：某个交易对象的往来明细（懒加载）")
def liabilities_detail(party_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    _require_personal_ledger(repos)
    return personal_state.build_liabilities_detail(repos, party_id)


def _require_personal_ledger(repos: Repositories) -> None:
    """企业 / 团队账本没有「往来转账」语义，直接 404（理由见上方注释）。"""
    from ..repositories.base import RepositoryError

    ledger = repos.ledgers.get(repos.ledger_id) if repos.ledger_id else None
    if (getattr(ledger, "kind", None) or "personal") != "personal":
        raise RepositoryError("负债管理仅适用于个人账本", 404)


@analytics_router.get("/net-worth", summary="净资产明细")
def net_worth(repos: Repositories = Depends(get_repos)) -> dict:
    accounts, balances, totals = balances_service.net_worth_detail(repos)
    # 与 totals 同一条取价链（含证券的成本价兜底），否则「总额」与逐账户明细对不上
    rates = balances_service.valuation_price_map(repos, accounts=accounts)
    codes = balances_service.security_codes(repos)
    values = balances_service.account_values(accounts, balances, rates, codes)

    return {
        "totals": {k: float(v) for k, v in totals.items()},
        "accounts": [
            {
                "accountId": a.id,
                "name": a.name,
                "currency": a.currency,
                "archived": bool(a.archived),
                "balance": float(values.get(a.id, Decimal("0"))),
            }
            for a in accounts
            if not a.is_system
        ],
    }


# ------------------------------------------------------------------
# 月末结账
# ------------------------------------------------------------------
@closing_router.get("", summary="结账计划（每期损益 + 封存状态）")
def list_closings(repos: Repositories = Depends(get_repos)) -> dict:
    return closing_service.list_closings(repos)


# ⚠️ /preview 必须声明在 /{period} 之前，否则 "preview" 会被当成期间去解析
#    （与 transactions 里 /trash 的坑一模一样）。
@closing_router.get("/preview", summary="结账预览（不落库）")
def preview_closing(
    period: str = Query(..., description="会计期间 YYYY-MM"),
    repos: Repositories = Depends(get_repos),
) -> dict:
    return closing_service.preview(repos, period)


@closing_router.post("", status_code=201, summary="执行月末结账（封存期间 + 结转损益）")
def close_period(payload: PeriodClosingIn,
                 repos: Repositories = Depends(get_repos)) -> dict:
    return closing_service.close(
        repos, payload.period, payload.note, payload.preview_token)


@closing_router.delete("/{period}", summary="反结账（撤销结转并解除封存）")
def reopen_period(period: str,
                  repos: Repositories = Depends(get_repos)) -> dict:
    return closing_service.reopen(repos, period)

