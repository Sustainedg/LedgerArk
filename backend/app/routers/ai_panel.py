"""分析报表接口（`ai_panel` 模块）。

支持多面板：每个面板独立存储 layout/widgets/widgetPool/globalTimeRange。
面板数据存储在 Setting.ai_panel_panels（JSON 列表）中。
旧字段（ai_panel_layout 等）保留用于首次迁移。
"""
from __future__ import annotations

import json
import logging
import uuid
import datetime as dt
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..core.deps import get_repos
from ..db.base import new_id
from ..db.models import Setting
from ..domain.balances import is_holding_account, net_worth_value, worth_leaves
from ..modules.ai_panel.domain.prompts import build_chat_prompt
from ..modules.ai_panel.domain.widget_schema import parse_llm_json, validate_widget
from ..modules.ai_panel.services.intent import resolve_widget_data
from ..modules.ai_panel.services.llm import LLMError, call_llm
from ..modules.personal.services import state as personal_state
from ..repositories.repos import Repositories
from ..services import asset_mix
from ..services import balances as balances_service

log = logging.getLogger("ledger.ai_panel")

router = APIRouter(prefix="/api/ai_panel", tags=["ai_panel"])


# ------------------------------------------------------------------
# 请求 / 响应模型
# ------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    context: dict | None = None
    panel_id: str | None = None


class WidgetDataRequest(BaseModel):
    widget: dict = Field(..., description="Widget 描述（含 widgetType, data_source/metric, time_range 等）")


class LayoutSaveRequest(BaseModel):
    layout: list[dict] = Field(default_factory=list)
    widgets: list[dict] = Field(default_factory=list)
    #: 2026-10-20 移动端双布局：为空表示「这次保存的是桌面布局」（老客户端 /
    #: 老调用方一律走这条默认路径，不传 mobile 字段不受影响）。
    mobile: bool = Field(default=False, description="True ⇒ 写 mobileLayout 而不是 layout")


class CreatePanelRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=32)
    icon: str = Field(default="layers")


class UpdatePanelRequest(BaseModel):
    name: str | None = None
    icon: str | None = None


class ClearLayoutRequest(BaseModel):
    """清空布局的请求体（DELETE 也带 body：mobile=True 只清手机布局）。"""
    mobile: bool = Field(default=False)


class GlobalTimeRangeRequest(BaseModel):
    time_range: str = Field(..., description="全局时间范围: 30d/90d/6m/1y/all")


# ------------------------------------------------------------------
# 面板数据读写辅助
# ------------------------------------------------------------------
def _get_panels(s: Setting) -> list[dict]:
    """读取面板列表，首次访问时自动从旧字段迁移。"""
    panels = s.ai_panel_panels
    if panels:
        return json.loads(json.dumps(panels))

    # 迁移：将旧字段数据转为第一个面板
    panel = {
        "id": "default",
        "name": s.ai_panel_name or "分析报表",
        "icon": "layers",
        "layout": s.ai_panel_layout or [],
        "widgets": s.ai_panel_widgets or [],
        "widgetPool": s.ai_panel_widget_pool or [],
        "globalTimeRange": s.ai_panel_global_time_range or "6m",
        # 手机布局：老面板没有 ⇒ 派生一份（桌面组件按原顺序单列排），
        # 前端首次在手机上打开就能直接用，也保证「桌面坐标不被手机读写碰」。
        "mobileLayout": _derive_mobile_layout(s.ai_panel_layout or []),
    }
    return [panel]


def _save_panels(repos: Repositories, s: Setting, panels: list[dict]) -> None:
    repos.settings.update(s, {"ai_panel_panels": json.loads(json.dumps(panels))})


def _find_panel(panels: list[dict], panel_id: str) -> dict | None:
    for p in panels:
        if p.get("id") == panel_id:
            return p
    return None


def _derive_mobile_layout(desktop_layout: list[dict]) -> list[dict]:
    """从桌面布局派生一份手机布局：按 y 再按 x 排序，全部压成单列（w=1）。

    只在「面板还没有 mobileLayout」时用一次（迁移 / 新建面板的兜底）。
    排序后逐个给 ``y = index``：桌面上的行序就是手机上的纵向阅读序，
    这是「没有手机布局」时最不坏的默认 —— 用户之后可随时改。
    保留原 x（GridStack 单列模式下会被忽略，但存进库里信息不丢）。
    """
    ordered = sorted(desktop_layout, key=lambda n: (n.get("y") or 0, n.get("x") or 0))
    out: list[dict] = []
    for idx, node in enumerate(ordered):
        item = dict(node)
        item["w"] = 1
        item["y"] = idx
        out.append(item)
    return out


def _ensure_widget_ids(panels: list[dict]) -> bool:
    """给组件池里缺 ``id`` 的组件补一个，返回「是否改动过」。

    🚨 组件池是**唯一**「靠 id 寻址、却没人保证 id 存在」的地方。``/chat`` 早先把
    ``resolve_widget_data()`` 的返回值原样存进池，而那个函数**不生成 id**（它只填数据），
    于是池里的组件 ``id`` 全是 ``None``。两类症状同源：

    1. 前端 ``widget-picker.js`` 用 ``widgetPool.find(w => w.id === wid)`` 取组件，
       而 DOM 上的 ``data-wid`` 是空串 —— ``undefined === ''`` 永假 ⇒ 点「添加」
       **静默无反应**（不报错、不白屏、控制台一个字都不说）；
    2. ``DELETE /panels/{panel_id}/widget_pool/{widget_id}`` **根本调用不了** ——
       前端手里没有 id 可传，「从池里移除」这条接口等于死的。

    这里一次性补齐，且**幂等**：老数据下次读面板就自愈，不用写数据迁移。

    ⚠️ 只补 ``widgetPool``，不碰 ``layout`` / ``widgets`` —— 那两组是**按 id 配对**的
    平行数组（前端 ``layoutData.find(l => l.id === wid)``），分别补 id 会把配对拆散。
    它们的 id 由前端 ``addWidget()`` 生成，一直有。
    """
    changed = False
    for panel in panels:
        for w in panel.get("widgetPool") or []:
            if isinstance(w, dict) and not w.get("id"):
                w["id"] = new_id("wg_")
                changed = True
    return changed


# ------------------------------------------------------------------
# DataResolver 实现（router 层可自由 import personal 模块）
# ------------------------------------------------------------------
class _PersonalDataResolver:
    """通过 personal 模块的 state 服务解析数据查询意图。"""

    def __init__(self, repos: Repositories) -> None:
        self._repos = repos

    def resolve_metric(self, metric: str) -> dict[str, Any]:
        try:
            dash = personal_state.build_dashboard(self._repos)
        except Exception as e:
            log.warning("build_dashboard 失败: %s", e)
            return {"value": "—", "subtitle": "数据加载失败"}

        kpis = dash.get("kpis", {})
        month = kpis.get("month", {})

        metric_map = {
            "net_worth": lambda: kpis.get("netWorth", 0),
            "month_income": lambda: month.get("income", 0),
            "month_expense": lambda: month.get("expense", 0),
            "account_count": lambda: kpis.get("accountCount", 0),
            "savings_rate": lambda: (
                round(month.get("net", 0) / month.get("income", 1) * 100, 1)
                if month.get("income", 0) else 0
            ),
            "total_assets": lambda: kpis.get("assets", 0),
            "total_liabilities": lambda: kpis.get("liab", 0),
        }

        fn = metric_map.get(metric)
        if not fn:
            return {"value": "—", "subtitle": f"未知指标: {metric}"}

        try:
            return {"value": fn()}
        except Exception as e:
            log.warning("resolve_metric(%s) 失败: %s", metric, e)
            return {"value": "—", "subtitle": "数据加载失败"}

    def resolve_data_source(
        self, data_source: str, widget: dict[str, Any]
    ) -> Any:
        time_range = widget.get("time_range", widget.get("period", "6m"))

        try:
            handler = {
                "monthly_income_expense": lambda: self._monthly_income_expense(time_range),
                "category_breakdown": lambda: self._category_breakdown(time_range),
                "account_balance": lambda: self._account_balance(),
                "net_worth_trend": lambda: self._net_worth_trend(time_range),
                "expense_trend": lambda: self._expense_trend(time_range),
                "income_trend": lambda: self._income_trend(time_range),
                "expense_by_category": lambda: self._expense_by_category(time_range),
                "asset_structure": lambda: self._asset_structure(),
                "income_by_category": lambda: self._income_by_category(time_range),
                "recent_transactions": lambda: self._recent_transactions(widget.get("limit", 10)),
                "account_list": lambda: self._account_list(),
                "installment_schedule": lambda: self._installment_schedule(),
            }.get(data_source)

            if not handler:
                log.warning("未知 data_source: %s", data_source)
                return []

            return handler()
        except Exception as e:
            log.warning("resolve_data_source(%s) 失败: %s", data_source, e)
            return []

    @staticmethod
    def _parse_custom_range(time_range: str) -> tuple[dt.date, dt.date] | None:
        if not time_range or not time_range.startswith("custom:"):
            return None
        parts = time_range[7:].split("~")
        if len(parts) != 2:
            return None
        try:
            return dt.date.fromisoformat(parts[0]), dt.date.fromisoformat(parts[1])
        except ValueError:
            return None

    def _stats_kwargs(self, time_range: str) -> dict:
        custom = self._parse_custom_range(time_range)
        if custom:
            return {"date_from": custom[0], "date_to": custom[1]}
        period_map = {"30d": "month", "90d": "quarter", "6m": "6m", "1y": "year", "all": "all"}
        return {"period": period_map.get(time_range, "6m")}

    # ---- bar_chart 数据源 ----

    def _monthly_income_expense(self, time_range: str) -> list[dict]:
        stats = personal_state.build_stats(self._repos, **self._stats_kwargs(time_range))
        trend = stats.get("trend", [])
        return [
            {
                "label": m.get("label", ""),
                "income": float(m.get("income", 0)),
                "expense": float(m.get("expense", 0)),
            }
            for m in trend
        ]

    def _category_breakdown(self, time_range: str) -> list[dict]:
        stats = personal_state.build_stats(self._repos, **self._stats_kwargs(time_range))
        cats = stats.get("categories", {})
        segments = cats.get("segments", [])
        account_names = {a.id: a.name for a in self._repos.accounts.list()}
        return [
            {
                "label": account_names.get(s.get("key", ""), "其他" if s.get("key") == "__other__" else s.get("key", "")),
                "income": float(s.get("amount", 0)),
                "expense": float(s.get("amount", 0)),
            }
            for s in segments
        ]

    def _account_balance(self) -> list[dict]:
        """各**分组**的余额（按用户新建的分组看），走 personal 的四条分工之一。

        ⚠️ 这一条**保留**对 personal 的依赖，因为它要的就是「个人记账怎么给账户分组」
        这个口径 —— ``build_dashboard`` 的 ``groupStructure`` 是仪表盘「账户结构」
        卡片的同一份数据，搬走/重算都会让两处各说各话。
        """
        dash = personal_state.build_dashboard(self._repos)
        groups = dash.get("groupStructure", [])
        return [
            {
                "label": g.get("name", ""),
                "income": float(g.get("amount", 0)),
                "expense": 0,
            }
            for g in groups
        ]

    # ---- trend_chart 数据源 ----

    def _net_worth_trend(self, time_range: str) -> list[dict]:
        custom = self._parse_custom_range(time_range)
        if custom:
            months = max(1, (custom[1].year - custom[0].year) * 12 + custom[1].month - custom[0].month + 1)
        else:
            months_map = {"30d": 3, "90d": 6, "6m": 6, "1y": 12, "all": 24}
            months = months_map.get(time_range, 6)
        series = balances_service.net_worth_series(self._repos, months=months)
        if custom:
            series = [r for r in series if custom[0] <= dt.date.fromisoformat(r["label"] + "-01") <= custom[1]]
        return [{"label": row["label"], "value": row["net"]} for row in series]

    def _expense_trend(self, time_range: str) -> list[dict]:
        custom = self._parse_custom_range(time_range)
        stats = personal_state.build_stats(self._repos, **self._stats_kwargs(time_range))
        trend = stats.get("trend", [])
        if not custom:
            months_map = {"30d": 3, "90d": 6, "6m": 6, "1y": 12, "all": 24}
            n = months_map.get(time_range, 6)
            trend = trend[-n:]
        return [
            {"label": m.get("label", ""), "value": float(m.get("expense", 0))}
            for m in trend
        ]

    def _income_trend(self, time_range: str) -> list[dict]:
        custom = self._parse_custom_range(time_range)
        stats = personal_state.build_stats(self._repos, **self._stats_kwargs(time_range))
        trend = stats.get("trend", [])
        if not custom:
            months_map = {"30d": 3, "90d": 6, "6m": 6, "1y": 12, "all": 24}
            n = months_map.get(time_range, 6)
            trend = trend[-n:]
        return [
            {"label": m.get("label", ""), "value": float(m.get("income", 0))}
            for m in trend
        ]

    # ---- donut_chart 数据源 ----

    def _expense_by_category(self, time_range: str) -> list[dict]:
        stats = personal_state.build_stats(self._repos, **self._stats_kwargs(time_range))
        cats = stats.get("categories", {})
        segments = cats.get("segments", [])
        account_names = {a.id: a.name for a in self._repos.accounts.list()}
        return [
            {
                "label": account_names.get(s.get("key", ""), "其他" if s.get("key") == "__other__" else s.get("key", "")),
                "value": float(s.get("amount", 0)),
            }
            for s in segments
        ]

    def _asset_structure(self) -> list[dict]:
        """资产构成，按**资产类型**（现金 / 股票 / 基金 / 债券…）归组。

        这里曾经与 ``_account_balance`` 取的是同一份 ``groupStructure`` ——
        于是「账户余额」和「资产结构」两个数据源画出来**一模一样**，
        而且都是**用户分组名**（日常消费 / 储蓄理财 / 信用负债），
        不是资产类型。归组判定现在走核心 ``services/asset_mix``，
        与账户详情页、投资分析**同一个函数**（否则会出现「账户详情说股票占 60%、
        分析报表说 55%」而两边都不报错）。

        ⚠️ 取数集合用 ``worth_leaves(include_holdings=True)``：股票/基金**是**用户的资产，
        必须算进来。这与「账户结构」（按分组看，必须剔掉持仓科目）是两回事 ——
        也正是这两个数据源现在终于不再重复的原因。
        """
        accounts, balances = balances_service.account_balances(self._repos)
        rates = balances_service.valuation_price_map(self._repos, accounts=accounts)
        codes = balances_service.security_codes(self._repos)
        kind_by_code = {c.code: (c.kind or "") for c in self._repos.currencies.list()}
        kind_label = {k.code: k.name for k in self._repos.instrument_kinds.list()}

        buckets: dict[str, dict] = {}
        for acc in worth_leaves(accounts, include_holdings=True):
            #: 「资产结构」只画资产。``worth_leaves`` 的集合是**资产 + 负债**两类
            #: （那是「账户结构」需要的口径），负债进来会被折成正数混进「现金」——
            #: 实测会把资产合计顶成「资产 + 负债」而不报错。
            if (getattr(acc, "nature", None) or "") != "asset":
                continue
            minor = int(balances.get(acc.id, 0))
            if not minor:
                continue
            base = net_worth_value(
                acc.currency, minor,
                rates.get(acc.currency, balances_service.DEFAULT_RATE_MICRO),
                codes,
            )
            row = (
                {"kind": "holding", "instrumentKind": kind_by_code.get(acc.currency, "")}
                if is_holding_account(acc) else {"kind": "cash"}
            )
            key, label = asset_mix.asset_type_of(row, kind_label)
            bucket = buckets.setdefault(key, {"label": label, "value": 0.0})
            bucket["value"] += float(base)

        out = [b for b in buckets.values() if b["value"]]
        out.sort(key=lambda r: -abs(r["value"]))
        return out

    def _income_by_category(self, time_range: str) -> list[dict]:
        rates = {}
        try:
            from ..services import balances as bs
            rates = bs.valuation_price_map(self._repos)
        except Exception:
            pass
        all_tx = self._repos.transactions.list()
        custom = self._parse_custom_range(time_range)
        if custom:
            all_tx = [t for t in all_tx if custom[0] <= t.date <= custom[1]]
        from ..modules.personal.domain.analytics import category_breakdown
        cats = category_breakdown(all_tx, rates, kind="income", top=6)
        segments = cats.get("segments", [])
        account_names = {a.id: a.name for a in self._repos.accounts.list()}
        return [
            {
                "label": account_names.get(s.get("key", ""), "其他" if s.get("key") == "__other__" else s.get("key", "")),
                "value": float(s.get("amount", 0)),
            }
            for s in segments
        ]

    # ---- data_table 数据源 ----

    def _recent_transactions(self, limit: int) -> dict:
        txs = self._repos.transactions.list(limit=limit)
        account_names = {a.id: a.name for a in self._repos.accounts.list()}
        return {
            "columns": ["日期", "备注", "金额", "账户"],
            "rows": [
                {
                    "日期": str(tx.date) if hasattr(tx, "date") else "",
                    "备注": tx.note or "",
                    "金额": float(tx.amount_minor / 100) if hasattr(tx, "amount_minor") else 0,
                    "账户": account_names.get(tx.account_id, tx.account_id or ""),
                }
                for tx in txs
            ],
        }

    def _account_list(self) -> dict:
        accounts = self._repos.accounts.list()
        return {
            "columns": ["名称", "币种", "余额"],
            "rows": [
                {
                    "名称": a.name,
                    "币种": a.currency,
                    "余额": float(a.balance_minor / 100) if hasattr(a, "balance_minor") else 0,
                }
                for a in accounts
            ],
        }

    def _installment_schedule(self) -> dict:
        installments = self._repos.installments.list()
        return {
            "columns": ["名称", "状态", "总额", "已还"],
            "rows": [
                {
                    "名称": inst.name if hasattr(inst, "name") else "",
                    "状态": inst.status if hasattr(inst, "status") else "",
                    "总额": float(inst.total_amount_minor / 100) if hasattr(inst, "total_amount_minor") else 0,
                    "已还": float(inst.paid_amount_minor / 100) if hasattr(inst, "paid_amount_minor") else 0,
                }
                for inst in installments
            ],
        }


# ------------------------------------------------------------------
# LLM 凭据
# ------------------------------------------------------------------
LLM_FIELDS: dict[str, tuple[str, str, str]] = {
    "openai": ("ai_panel_openai_api_key", "ai_panel_openai_model", "ai_panel_openai_base_url"),
    "local": ("ai_panel_local_api_key", "ai_panel_local_model", "ai_panel_local_base_url"),
}


def llm_options(setting: Setting, provider: str) -> dict[str, Any]:
    fields = LLM_FIELDS.get(provider)
    if not fields:
        return {}
    key_field, model_field, base_field = fields
    return {
        "api_key": getattr(setting, key_field, None),
        "model": getattr(setting, model_field, None),
        "base_url": getattr(setting, base_field, None),
    }


# ------------------------------------------------------------------
# 面板管理接口
# ------------------------------------------------------------------
@router.get("", summary="读取所有面板状态")
def get_panels(repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    panels = _get_panels(s)

    # 首次迁移：写入 ai_panel_panels 字段；顺带补齐池里缺 id 的组件（老数据自愈）。
    # ⚠️ 两个条件必须都判到：写成 `if not s.ai_panel_panels or _ensure_widget_ids(panels)`
    # 会因为短路，在「首次迁移」那一次跳过补 id。
    patched = _ensure_widget_ids(panels)
    # 2026-10-20 双布局：老面板没有 mobileLayout 的，顺手派生一份（幂等 ——
    # 有了就跳过）。不落库也没关系：前端拿到当次渲染就用，下次进来再派生。
    for p in panels:
        if "mobileLayout" not in p:
            p["mobileLayout"] = _derive_mobile_layout(p.get("layout") or [])
            patched = True
    if not s.ai_panel_panels or patched:
        _save_panels(repos, s, panels)

    return {
        "panels": panels,
        "llmProvider": s.ai_panel_llm_provider or "openai",
    }


@router.post("/panels", summary="创建新面板")
def create_panel(req: CreatePanelRequest, repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    panels = _get_panels(s)

    panel_id = f"panel_{uuid.uuid4().hex[:8]}"
    panel = {
        "id": panel_id,
        "name": req.name,
        "icon": req.icon,
        "layout": [],
        "mobileLayout": [],
        "widgets": [],
        "widgetPool": [],
        "globalTimeRange": "6m",
    }
    panels.append(panel)
    _save_panels(repos, s, panels)

    return {"ok": True, "panel": panel}


@router.put("/panels/{panel_id}", summary="更新面板配置（名称/图标）")
def update_panel(panel_id: str, req: UpdatePanelRequest, repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    if req.name is not None:
        panel["name"] = req.name
    if req.icon is not None:
        panel["icon"] = req.icon

    _save_panels(repos, s, panels)
    return {"ok": True, "panel": panel}


@router.delete("/panels/{panel_id}", summary="删除面板")
def delete_panel(panel_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    panels = _get_panels(s)

    if len(panels) <= 1:
        raise HTTPException(status_code=400, detail="至少保留一个面板")

    panels = [p for p in panels if p.get("id") != panel_id]
    _save_panels(repos, s, panels)
    return {"ok": True}


# ------------------------------------------------------------------
# 面板数据接口（布局/清空/时间范围/组件池）
# ------------------------------------------------------------------
@router.put("/panels/{panel_id}/layout", summary="保存面板布局")
def save_panel_layout(panel_id: str, req: LayoutSaveRequest, repos: Repositories = Depends(get_repos)) -> dict:
    """保存布局。``mobile=True`` 时写 ``mobileLayout``，桌面布局原样保留 ——
    这就是「移动端与桌面端互不影响」在持久层的那一半：手机上的任何拖拽 /
    缩放 / 增删都不碰桌面坐标，反之亦然。"""
    s = repos.settings.get_singleton()
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    if req.mobile:
        panel["mobileLayout"] = req.layout
        # widgets 是「组件清单」（类型 / 标题 / 数据源），两套布局共享同一份 ——
        # 只在桌面保存时更新，免得手机上一次保存把桌面刚改的标题冲回去。
        if req.widgets:
            panel["widgets"] = req.widgets
    else:
        panel["layout"] = req.layout
        panel["widgets"] = req.widgets
    _save_panels(repos, s, panels)
    return {"ok": True}


@router.delete("/panels/{panel_id}/layout", summary="清空面板")
def clear_panel_layout(panel_id: str, req_body: ClearLayoutRequest | None = None, repos: Repositories = Depends(get_repos)) -> dict:
    """清空布局。同样按 ``mobile`` 分盘：清手机布局不动桌面，反之亦然。"""
    s = repos.settings.get_singleton()
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    if req_body and req_body.mobile:
        panel["mobileLayout"] = []
    else:
        panel["layout"] = []
        panel["widgets"] = []
    _save_panels(repos, s, panels)
    return {"ok": True}


@router.put("/panels/{panel_id}/time_range", summary="更新面板全局时间范围")
def update_panel_time_range(panel_id: str, req: GlobalTimeRangeRequest, repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    panel["globalTimeRange"] = req.time_range
    _save_panels(repos, s, panels)
    return {"ok": True}


@router.delete("/panels/{panel_id}/widget_pool/{widget_id}", summary="从面板组件池中移除单个组件")
def remove_from_panel_pool(panel_id: str, widget_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    pool = panel.get("widgetPool", [])
    pool = [w for w in pool if w.get("id") != widget_id]
    panel["widgetPool"] = pool
    _save_panels(repos, s, panels)
    return {"ok": True}


@router.delete("/panels/{panel_id}/widget_pool", summary="清空面板组件池")
def clear_panel_pool(panel_id: str, repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    panel["widgetPool"] = []
    _save_panels(repos, s, panels)
    return {"ok": True}


# ------------------------------------------------------------------
# AI 对话与 Widget 数据
# ------------------------------------------------------------------
@router.post("/chat", summary="AI 对话")
async def chat(req: ChatRequest, repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    provider = s.ai_panel_llm_provider or "openai"

    panels = _get_panels(s)
    panel_id = req.panel_id or (panels[0]["id"] if panels else "default")
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    panel_name = panel.get("name", "分析报表")

    context = req.context or {}
    current_widgets = context.get("current_widgets", panel.get("widgets", []))

    messages = build_chat_prompt(req.message, current_widgets, panel_name)

    try:
        raw = await call_llm(messages, provider=provider,
                             **llm_options(s, provider))
    except LLMError as e:
        log.warning("LLM 调用失败: %s", e)
        return {
            "reply": f"AI 服务暂时不可用：{e}",
            "widgets": [],
        }
    except Exception as e:
        log.warning("LLM 调用异常: %s: %s", type(e).__name__, e)
        return {
            "reply": f"AI 服务连接失败：{type(e).__name__}",
            "widgets": [],
        }

    parsed = parse_llm_json(raw)
    if not parsed:
        log.warning("LLM 输出无法解析为 JSON，作为纯文本回复处理: %s", raw[:200])
        return {
            "reply": raw.strip() or "AI 返回格式异常，请重试。",
            "widgets": [],
        }

    reply = parsed.get("reply", "")
    widgets = parsed.get("widgets", [])

    resolver = _PersonalDataResolver(repos)
    valid_widgets = []
    for w in widgets:
        errors = validate_widget(w)
        if errors:
            log.warning("Widget 校验失败: %s -> %s", w, errors)
            continue
        filled = resolve_widget_data(resolver, w)
        valid_widgets.append(filled)

    # 将生成的组件存入对应面板的池。**id 由这里发**，不采信 LLM 给的：
    # 池要靠 id 寻址（前端「添加」按钮、`DELETE .../widget_pool/{widget_id}`），
    # 而模型可能重复给、也可能压根不给 —— 详见 `_ensure_widget_ids`。
    if valid_widgets:
        for w in valid_widgets:
            w["id"] = new_id("wg_")
        pool = panel.get("widgetPool", [])
        pool = pool + valid_widgets
        panel["widgetPool"] = pool
        _save_panels(repos, s, panels)

    return {
        "reply": reply,
        "widgets": valid_widgets,
    }


@router.post("/widget_data", summary="刷新单个 Widget 数据")
def refresh_widget_data(req: WidgetDataRequest, repos: Repositories = Depends(get_repos)) -> dict:
    widget = req.widget
    errors = validate_widget(widget)
    if errors:
        return {"ok": False, "errors": errors}

    resolver = _PersonalDataResolver(repos)
    filled = resolve_widget_data(resolver, widget)
    return {"ok": True, "widget": filled}
