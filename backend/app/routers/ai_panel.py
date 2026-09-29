"""AI 动态分析面板接口。

路由**不放在** ``modules/ai_panel/`` 里：功能模块不自带 ``routers/`` 子包，
接口统一写在核心 ``app/routers/``、由 ``main.py`` 挂载 —— 与 investment、
installment、depreciation 同一条约定。
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..core.deps import get_repos
from ..db.models import Setting
from ..modules.ai_panel.domain.prompts import build_chat_prompt
from ..modules.ai_panel.domain.widget_schema import parse_llm_json, validate_widget
from ..modules.ai_panel.services.intent import resolve_widget_data
from ..modules.ai_panel.services.llm import LLMError, call_llm
from ..modules.personal.services import state as personal_state
from ..repositories.repos import Repositories

log = logging.getLogger("ledger.ai_panel")

router = APIRouter(prefix="/api/ai_panel", tags=["ai_panel"])


# ------------------------------------------------------------------
# 请求 / 响应模型
# ------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    context: dict | None = None


class LayoutSaveRequest(BaseModel):
    layout: list[dict] = Field(default_factory=list)
    widgets: list[dict] = Field(default_factory=list)


# ------------------------------------------------------------------
# DataResolver 实现（router 层可自由 import personal 模块）
# ------------------------------------------------------------------
class _PersonalDataResolver:
    """通过 personal 模块的 state 服务解析数据查询意图。"""

    def __init__(self, repos: Repositories) -> None:
        self._repos = repos

    def resolve_metric(self, metric: str) -> dict[str, Any]:
        dash = personal_state.build_dashboard(self._repos)

        metric_map = {
            "net_worth": lambda d: d.get("netWorth", 0),
            "month_income": lambda d: d.get("monthIncome", 0),
            "month_expense": lambda d: d.get("monthExpense", 0),
            "account_count": lambda d: d.get("accountCount", 0),
            "savings_rate": lambda d: d.get("savingsRate", 0),
            "total_assets": lambda d: d.get("totalAssets", 0),
            "total_liabilities": lambda d: d.get("totalLiabilities", 0),
        }

        fn = metric_map.get(metric)
        if not fn:
            return {"value": "—", "subtitle": f"未知指标: {metric}"}

        return {"value": fn(dash)}

    def resolve_data_source(
        self, data_source: str, widget: dict[str, Any]
    ) -> Any:
        period = widget.get("period", "6m")

        if data_source == "monthly_income_expense":
            return self._monthly_income_expense(period)

        if data_source == "expense_by_category":
            return self._expense_by_category()

        if data_source == "asset_structure":
            return self._asset_structure()

        if data_source == "recent_transactions":
            return self._recent_transactions(widget.get("limit", 10))

        if data_source == "account_list":
            return self._account_list()

        return []

    def _monthly_income_expense(self, period: str) -> list[dict]:
        months_map = {"3m": 3, "6m": 6, "year": 12, "all": 24}
        n = months_map.get(period, 6)

        stats = personal_state.build_stats(self._repos, period=period)
        monthly = stats.get("monthly", [])

        return [
            {
                "label": m.get("label", ""),
                "income": m.get("income", 0),
                "expense": m.get("expense", 0),
            }
            for m in monthly[-n:]
        ]

    def _expense_by_category(self) -> list[dict]:
        stats = personal_state.build_stats(self._repos, period="month")
        categories = stats.get("expenseByCategory", [])
        return [
            {"label": c.get("name", ""), "value": c.get("amount", 0)}
            for c in categories
        ]

    def _asset_structure(self) -> list[dict]:
        dash = personal_state.build_dashboard(self._repos)
        accounts = dash.get("accounts", [])
        return [
            {"label": a.get("name", ""), "value": a.get("balance", 0)}
            for a in accounts
            if a.get("balance", 0) > 0
        ]

    def _recent_transactions(self, limit: int) -> dict:
        txs = self._repos.transactions.list(limit=limit)
        return {
            "columns": ["日期", "描述", "金额", "账户"],
            "rows": [
                {
                    "日期": str(tx.date) if hasattr(tx, "date") else "",
                    "描述": tx.description or "",
                    "金额": float(tx.amount_minor / 100) if hasattr(tx, "amount_minor") else 0,
                    "账户": tx.account_id or "",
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


# ------------------------------------------------------------------
# LLM 凭据：settings 单行表 → llm 层的显式入参
# ------------------------------------------------------------------
#: provider → (api_key 字段, model 字段, base_url 字段)。
#: **写成显式字面量而不是 f"ai_panel_{provider}_api_key" 拼串**：拼串能让
#: `grep ai_panel_openai_api_key` 查不到任何东西，改名 / 删列时没人看得见关联。
LLM_FIELDS: dict[str, tuple[str, str, str]] = {
    "openai": ("ai_panel_openai_api_key", "ai_panel_openai_model", "ai_panel_openai_base_url"),
    "local": ("ai_panel_local_api_key", "ai_panel_local_model", "ai_panel_local_base_url"),
}


def llm_options(setting: Setting, provider: str) -> dict[str, Any]:
    """取出设置页保存的凭据，交给 ``call_llm`` 的三级回落去兜底。

    没配过的项返回 ``None``（列可空）⇒ `llm._resolve` 回落到环境变量与内置默认。
    ``provider`` 不在表里（用户手改了库 / 以后加了新 provider 但没加字段）时
    返回全 ``None``：报错交给 ``call_llm`` 抛「未知 LLM provider」，
    比在这里静默当成 openai 好定位。
    """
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
# 接口
# ------------------------------------------------------------------
@router.get("", summary="读取面板状态")
def get_panel(repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    return {
        "name": s.ai_panel_name or "AI 分析",
        "layout": s.ai_panel_layout or [],
        "widgets": s.ai_panel_widgets or [],
        "llmProvider": s.ai_panel_llm_provider or "openai",
    }


@router.post("/chat", summary="AI 对话")
async def chat(req: ChatRequest, repos: Repositories = Depends(get_repos)) -> dict:
    """接收用户消息，调用 LLM 生成 Widget 描述。

    流程：
    1. 构建 prompt（含 current_widgets 去重提示）
    2. 调用 LLM（凭据取设置页保存的值，未配的项回落环境变量），获取 JSON 响应
    3. 容错解析（剥离 Markdown 围栏）
    4. 校验 widget schema
    5. 意图解析：填充真实数据
    """
    s = repos.settings.get_singleton()
    provider = s.ai_panel_llm_provider or "openai"
    panel_name = s.ai_panel_name or "AI 分析"

    context = req.context or {}
    current_widgets = context.get("current_widgets", [])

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
        log.warning("LLM 输出无法解析为 JSON: %s", raw[:200])
        return {
            "reply": "AI 返回格式异常，请重试。",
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

    return {
        "reply": reply,
        "widgets": valid_widgets,
    }


@router.put("/layout", summary="保存面板布局")
def save_layout(req: LayoutSaveRequest, repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    repos.settings.update(s, {
        "ai_panel_layout": req.layout,
        "ai_panel_widgets": req.widgets,
    })
    return {"ok": True}


@router.delete("/layout", summary="清空面板")
def clear_layout(repos: Repositories = Depends(get_repos)) -> dict:
    s = repos.settings.get_singleton()
    repos.settings.update(s, {
        "ai_panel_layout": [],
        "ai_panel_widgets": [],
    })
    return {"ok": True}
