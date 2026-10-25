"""报表中心接口（`reports` 模块，2026-10-20 由 `ai_panel` 更名并去 AI 化）。

支持多面板：每个面板独立存储 layout/widgets/globalTimeRange。
面板数据存储在**账本级**设置 ``ledger_settings.module_settings``（JSON 列表）中，
   经 ``services/module_settings.py`` 读写。

本模块现在是**纯粹的 BI 报表**：组件由「添加组件」弹窗手动创建，
AI 对话（全局悬浮头像 + /chat 端点 + LLM 凭据）已整体移除。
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
from ..modules.reports.domain.widget_schema import validate_widget
from ..modules.reports.services.intent import resolve_widget_data
from ..modules.personal.services import state as personal_state
from ..repositories.repos import Repositories
from ..services import module_settings
from ..services import asset_mix
from ..services import balances as balances_service

log = logging.getLogger("ledger.reports")

router = APIRouter(prefix="/api/reports", tags=["reports"])


# ------------------------------------------------------------------
# 请求 / 响应模型
# ------------------------------------------------------------------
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
    #: 默认图标：仪表盘（2026-10-20 起，原 layers 图层）
    icon: str = Field(default="dashboard")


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
    """读取面板列表。

    历史迁移链（0030 迁移把 ai_panel_* 列改名为 reports_*，并把 AI 时代的
    widgetPool / LLM 字段清理干净）：
      - 老库的单面板字段（ai_panel_layout / ai_panel_widgets 等）在 0030 里
        统一折算进 reports_panels，这里不再做「首次迁移」兜底；
      - 老面板的 ``icon: "layers"`` 在 0030 里归一为 ``dashboard``。
    """
    panels = s.reports_panels
    if panels:
        return json.loads(json.dumps(panels))

    # 全新账号 / 被清空的库：给一个默认面板。
    # 面板名沿用 reports_name（默认「分析报表」—— 模块叫「报表中心」，里面的
    # 默认面板叫「分析报表」；用户的自定义名会带过去）。
    panel = {
        "id": "default",
        "name": s.reports_name or "分析报表",
        "icon": "dashboard",
        "layout": [],
        "widgets": [],
        "mobileLayout": [],
        "globalTimeRange": "6m",
    }
    return [panel]


def _save_panels(repos: Repositories, s, panels: list[dict]) -> None:
    """把面板列表落库到**本账本**的模块设置（``reports_panels``）。

    🚨 不能写 ``repos.settings.update(s, ...)``：``s`` 现在是
    ``module_settings.view(repos)`` 的**只读外观**（不是 ORM 行，`update()` 会炸），
    而且 ``reports_panels`` 已搬到账本级 ``ledger_settings.module_settings`` ——
    写用户级表会让面板在多账本间串台（本次改造要修的就是这个）。
    """
    module_settings.patch(repos, {"reports_panels": json.loads(json.dumps(panels))})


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
    """给存量数据里缺 ``id`` 的组件补一个，返回「是否改动过」。

    （历史注：AI /chat 端点曾经把无 id 的组件灌进 widgetPool —— 那条链路
    已随去 AI 化移除，widgetPool 字段也一并退役。这个函数保留，用于兜住
    0030 迁移前存量 ``layout`` / ``widgets`` / ``mobileLayout`` 里缺 id 的老组件。）
    """
    changed = False
    for panel in panels:
        for group in ("layout", "widgets", "mobileLayout"):
            for w in panel.get(group) or []:
                if isinstance(w, dict) and not w.get("id"):
                    w["id"] = new_id("wg_")
                    changed = True
    return changed


# ------------------------------------------------------------------


def _sync_widget_ids(panel: dict, widgets: list[dict]) -> None:
    """组件增删全局同步：确保 layout / mobileLayout 的 id 集合与 widgets 一致。

    核心需求：桌面端 / 移动端添加了组件，两端都要有；删除了组件，两端都要删。
    两者的不匹配只限于排版布局（x/y/w/h 坐标），组件清单（id 集合）必须一致。

    - widgets 里没有的 id：从 layout / mobileLayout 里删掉（否则切个模式出现空组件）
    - widgets 里有、但 layout / mobileLayout 里没有的 id：补一条默认坐标的条目
    - 已有条目：用 widget 的非坐标字段补齐缺失的 data / data_source / metric /
      time_range / settings / content 等，否则刷新后另一端渲染出空白组件。
    """
    # widgets 自身先去重：同一 id 出现多份时只留最后一份（谁在后面谁最新）。
    # 🚨 历史事故形态：前端 setPanelMode 重建网格时把残留 DOM 收编 + 重添组件，
    # 同 id 出现两份落库。这里不让重复 id 进任何一处存储。
    widget_map = {}
    for w in widgets:
        if isinstance(w, dict) and w.get("id"):
            widget_map[w["id"]] = w
    widget_ids = set(widget_map.keys())
    if not widget_ids:
        panel["layout"] = []
        panel["mobileLayout"] = []
        return

    # 坐标字段归布局管（两套各自独立），非坐标字段归 widget 管（共享）
    _COORD_KEYS = {"x", "y", "w", "h"}

    for group in ("layout", "mobileLayout"):
        existing = panel.get(group) or []
        existing_ids = {n.get("id") for n in existing if isinstance(n, dict)}

        # 删掉 widgets 里已经不存在的；对保留的条目用 widget 非坐标字段补齐；
        # 同 id 出现多份时只留最后一份（去重 —— 修「空白组件翻倍」的存量脏数据）
        kept = []
        seen_ids = set()
        for n in existing:
            if not isinstance(n, dict) or n.get("id") not in widget_ids:
                continue
            wid = n.get("id")
            if wid in seen_ids:
                continue
            seen_ids.add(wid)
            w = widget_map.get(wid, {})
            # 用 widget 的非坐标字段覆盖 / 补齐（坐标不动）
            synced = dict(n)
            for k, v in w.items():
                if k not in _COORD_KEYS and k != "id":
                    synced[k] = v
            kept.append(synced)

        # 补上 widgets 里有但布局里没有的
        missing_ids = widget_ids - existing_ids
        if missing_ids:
            is_mobile = group == "mobileLayout"
            for mid in sorted(missing_ids):
                w = widget_map.get(mid, {})
                entry = {k: v for k, v in w.items() if k not in _COORD_KEYS}
                entry["id"] = mid
                if is_mobile:
                    entry["x"] = 0
                    entry["y"] = len(kept)
                    entry["w"] = 1
                    entry["h"] = w.get("h", 2)
                else:
                    entry["x"] = 0
                    entry["y"] = len(kept) * 2
                    entry["w"] = 4
                    entry["h"] = w.get("h", 2)
                kept.append(entry)

        panel[group] = kept

# DataResolver 实现（router 层可自由 import personal 模块）
# ------------------------------------------------------------------
def _rate_map_safe(repos: Repositories) -> dict:
    """取汇率映射，失败回退空 dict（日历图不要求精确汇率）。"""
    try:
        from ..services import balances as bs
        return bs.valuation_price_map(repos)
    except Exception:
        return {}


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
                "daily_income_expense": lambda: self._daily_income_expense(time_range),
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

    def _resolve_range(self, time_range: str) -> tuple[dt.date | None, dt.date | None]:
        """把全局 time_range 解析成 (start, end) 日期对。

        日历热力图需要**显式的起止日期**来逐日铺格子（不像月度柱状图可以
        只返回有数据的月份）。``all`` 时回溯到最早流水日期，避免画一张
        跨数年的空日历。
        """
        custom = self._parse_custom_range(time_range)
        if custom:
            return custom[0], custom[1]
        today = dt.date.today()
        if time_range == "30d":
            return today - dt.timedelta(days=29), today
        if time_range == "90d":
            return today - dt.timedelta(days=89), today
        if time_range == "6m":
            return today - dt.timedelta(days=182), today
        if time_range == "1y":
            return today - dt.timedelta(days=364), today
        if time_range == "all":
            all_tx = self._repos.transactions.list()
            if not all_tx:
                return today - dt.timedelta(days=89), today
            return min(t.date for t in all_tx), today
        # 未知 range 兜底 6m
        return today - dt.timedelta(days=182), today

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

    def _daily_income_expense(self, time_range: str) -> dict:
        """按**日**聚合收入 / 支出，供日历热力图使用。

        与 ``_monthly_income_expense`` 同一口径（走 ``personal_state.build_stats``
        的 ``summarize`` 逐日分桶），但粒度到天 —— 日历图需要每天一个格子。

        返回 ``{days: [{date, income, expense, net}], maxExpense}``：
        ``maxExpense`` 是区间内单日支出最大值（前端用来给格子着色，0 表示无支出）。
        日期范围由全局 ``time_range`` 决定，与柱状图 / 趋势图一致。
        """
        start, end = self._resolve_range(time_range)
        if start is None or end is None:
            return {"days": [], "maxExpense": 0}

        rates = _rate_map_safe(self._repos)
        all_tx = self._repos.transactions.list()
        in_range = [t for t in all_tx if start <= t.date <= end]

        from ..domain.balances import INCOME, EXPENSE, SHARE_RELEASE, TRANSFER
        from ..modules.personal.domain.analytics import base_amount

        buckets: dict[dt.date, dict] = {}
        for tx in in_range:
            if tx.type == TRANSFER:
                continue
            amount = float(base_amount(
                tx.amount_minor, rates.get(tx.currency, 1_000_000)
            ))
            day = buckets.setdefault(tx.date, {"date": tx.date.isoformat(), "income": 0.0, "expense": 0.0})
            if tx.type == INCOME or tx.type == SHARE_RELEASE:
                day["income"] += amount
            elif tx.type == EXPENSE:
                day["expense"] += amount

        days = []
        max_expense = 0.0
        cur = start
        while cur <= end:
            b = buckets.get(cur)
            if b:
                net = round(b["income"] - b["expense"], 2)
                days.append({
                    "date": b["date"],
                    "income": round(b["income"], 2),
                    "expense": round(b["expense"], 2),
                    "net": net,
                })
                max_expense = max(max_expense, b["expense"])
            else:
                days.append({
                    "date": cur.isoformat(),
                    "income": 0,
                    "expense": 0,
                    "net": 0,
                })
            cur += dt.timedelta(days=1)

        return {"days": days, "maxExpense": round(max_expense, 2)}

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
        报表中心说 55%」而两边都不报错）。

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
# 面板管理接口
# ------------------------------------------------------------------
@router.get("", summary="读取所有面板状态")
def get_panels(repos: Repositories = Depends(get_repos)) -> dict:
    s = module_settings.view(repos)
    panels = _get_panels(s)

    # 老数据自愈（幂等）：补齐缺 id 的组件；mobileLayout 缺失的派生一份。
    # 不落库也没关系：前端拿到当次渲染就用，下次进来再派生。
    patched = _ensure_widget_ids(panels)
    for p in panels:
        if "mobileLayout" not in p:
            p["mobileLayout"] = _derive_mobile_layout(p.get("layout") or [])
            patched = True
        # 🚨 重复 id 自愈（2026-10-25）：「组件翻倍」事故期间落库的脏数据 ——
        # 同一 id 在 layout / mobileLayout / widgets 里各躺几百份。读取路径
        # 不去重的话，后端每次原样吐回、前端要渲染几百个 Chart 实例，
        # 页面直接冻死（「清空面板后无响应、刷新一直转圈」的事故形态）。
        # 保存路径的 _sync_widget_ids 永远等不到执行 —— 页面先卡死了。
        # 这里读一次修一次并落库（幂等），与 _ensure_widget_ids 同款模式。
        if _dedup_panel_ids(p):
            patched = True
    if patched and s.reports_panels:
        _save_panels(repos, s, panels)

    return {"panels": panels}

def _dedup_panel_ids(panel: dict) -> bool:
    """面板内 layout / mobileLayout / widgets 按 id 去重（各自独立）。

    返回「是否改动过」。同 id 多份时**保留最后一份**（谁在后面谁最新 ——
    与 _sync_widget_ids 的口径一致）。缺 id 的条目原样保留（归
    _ensure_widget_ids 管，它在调用顺序上先行）。
    """
    changed = False
    for group in ("layout", "mobileLayout", "widgets"):
        arr = panel.get(group)
        if not isinstance(arr, list) or not arr:
            continue
        seen: set[str] = set()
        kept = []
        for n in arr:
            if not isinstance(n, dict):
                changed = True
                continue
            nid = n.get("id")
            if nid is None:
                kept.append(n)   # 缺 id 的留给 _ensure_widget_ids
                continue
            if nid in seen:
                changed = True
                continue          # 重复：丢弃旧份（保留后面那份）
            seen.add(nid)
            kept.append(n)
        if changed or len(kept) != len(arr):
            panel[group] = kept
            if len(kept) != len(arr):
                changed = True
    return changed


@router.post("/panels", summary="创建新面板")
def create_panel(req: CreatePanelRequest, repos: Repositories = Depends(get_repos)) -> dict:
    s = module_settings.view(repos)
    panels = _get_panels(s)

    panel_id = f"panel_{uuid.uuid4().hex[:8]}"
    panel = {
        "id": panel_id,
        "name": req.name,
        "icon": req.icon,
        "layout": [],
        "mobileLayout": [],
        "widgets": [],
        "globalTimeRange": "6m",
    }
    panels.append(panel)
    _save_panels(repos, s, panels)

    return {"ok": True, "panel": panel}


@router.put("/panels/{panel_id}", summary="更新面板配置（名称/图标）")
def update_panel(panel_id: str, req: UpdatePanelRequest, repos: Repositories = Depends(get_repos)) -> dict:
    s = module_settings.view(repos)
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
    s = module_settings.view(repos)
    panels = _get_panels(s)

    if len(panels) <= 1:
        raise HTTPException(status_code=400, detail="至少保留一个面板")

    panels = [p for p in panels if p.get("id") != panel_id]
    _save_panels(repos, s, panels)
    return {"ok": True}


# ------------------------------------------------------------------
# 面板数据接口（布局/清空/时间范围）
# ------------------------------------------------------------------
@router.put("/panels/{panel_id}/layout", summary="保存面板布局")
def save_panel_layout(panel_id: str, req: LayoutSaveRequest, repos: Repositories = Depends(get_repos)) -> dict:
    """保存布局。``mobile=True`` 时写 ``mobileLayout``，桌面布局原样保留 ——
    这就是「移动端与桌面端互不影响」在持久层的那一半：手机上的任何拖拽 /
    缩放 / 增删都不碰桌面坐标，反之亦然。"""
    s = module_settings.view(repos)
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    if req.mobile:
        panel["mobileLayout"] = req.layout
        if req.widgets:
            panel["widgets"] = req.widgets
            # 组件增删全局同步：手机端删了/加了组件，桌面 layout 也要同步
            _sync_widget_ids(panel, req.widgets)
    else:
        panel["layout"] = req.layout
        panel["widgets"] = req.widgets
        # 组件增删全局同步：桌面端删了/加了组件，手机 mobileLayout 也要同步
        _sync_widget_ids(panel, req.widgets)
    _save_panels(repos, s, panels)
    return {"ok": True}


@router.delete("/panels/{panel_id}/layout", summary="清空面板")
def clear_panel_layout(panel_id: str, req_body: ClearLayoutRequest | None = None, repos: Repositories = Depends(get_repos)) -> dict:
    """清空布局。同样按 ``mobile`` 分盘：清手机布局不动桌面，反之亦然。"""
    s = module_settings.view(repos)
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    if req_body and req_body.mobile:
        panel["mobileLayout"] = []
    else:
        panel["layout"] = []
        panel["widgets"] = []
        # 清空是全局语义：桌面清空时手机布局也要清（否则手机端残留空组件）
        panel["mobileLayout"] = []
    _save_panels(repos, s, panels)
    return {"ok": True}


@router.put("/panels/{panel_id}/time_range", summary="更新面板全局时间范围")
def update_panel_time_range(panel_id: str, req: GlobalTimeRangeRequest, repos: Repositories = Depends(get_repos)) -> dict:
    s = module_settings.view(repos)
    panels = _get_panels(s)
    panel = _find_panel(panels, panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="面板不存在")

    panel["globalTimeRange"] = req.time_range
    _save_panels(repos, s, panels)
    return {"ok": True}


# ------------------------------------------------------------------
# Widget 数据刷新
# ------------------------------------------------------------------
@router.post("/widget_data", summary="刷新单个 Widget 数据")
def refresh_widget_data(req: WidgetDataRequest, repos: Repositories = Depends(get_repos)) -> dict:
    widget = req.widget
    errors = validate_widget(widget)
    if errors:
        return {"ok": False, "errors": errors}

    resolver = _PersonalDataResolver(repos)
    filled = resolve_widget_data(resolver, widget)
    return {"ok": True, "widget": filled}
