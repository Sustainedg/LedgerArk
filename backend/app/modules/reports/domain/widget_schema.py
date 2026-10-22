"""Widget Schema 协议定义。

widget 描述与前端之间的「合同」：手工创建 / 存量面板的 widget 必须符合此协议，
前端按协议渲染。

（历史注：AI 对话生成组件的链路已于 2026-10-20 随「报表中心」化改造移除，
本协议现在只服务**手动创建**的组件；``strip_json_fences`` / ``parse_llm_json``
两个 LLM 容错解析函数一并删除 —— 它们唯一的调用方就是已删除的 /chat 端点。）
"""
from __future__ import annotations

from typing import Any


# ------------------------------------------------------------------
# Widget 类型枚举
# ------------------------------------------------------------------
WIDGET_TYPES: dict[str, dict[str, Any]] = {
    "kpi_card": {
        "description": "单个关键指标卡片",
        "required": ["title", "metric"],
        "optional": ["subtitle", "trend", "color"],
        "metrics": [
            "net_worth", "month_income", "month_expense",
            "account_count", "savings_rate", "total_assets",
            "total_liabilities",
        ],
    },
    "bar_chart": {
        "description": "柱状图（收支对比等）",
        "required": ["title", "data_source"],
        "optional": ["time_range", "group_by"],
        "time_ranges": ["30d", "90d", "6m", "1y", "all"],
        "data_sources": [
            "monthly_income_expense", "category_breakdown",
            "account_balance",
        ],
    },
    "trend_chart": {
        "description": "趋势折线图",
        "required": ["title", "data_source"],
        "optional": ["time_range"],
        "time_ranges": ["30d", "90d", "6m", "1y", "all"],
        "data_sources": [
            "net_worth_trend", "expense_trend", "income_trend",
        ],
    },
    "donut_chart": {
        "description": "环形占比图",
        "required": ["title", "data_source"],
        "optional": ["time_range"],
        "time_ranges": ["30d", "90d", "6m", "1y", "all"],
        "data_sources": [
            "expense_by_category", "asset_structure",
            "income_by_category",
        ],
    },
    "calendar_heatmap": {
        "description": "日历热力图（按日收支强度）",
        "required": ["title", "data_source"],
        "optional": ["time_range"],
        "time_ranges": ["30d", "90d", "6m", "1y", "all"],
        "data_sources": [
            "daily_income_expense",
        ],
    },
    "data_table": {
        "description": "数据表格",
        "required": ["title", "data_source"],
        "optional": ["columns", "limit", "sort_by", "time_range"],
        "time_ranges": ["30d", "90d", "6m", "1y", "all"],
        "data_sources": [
            "recent_transactions", "account_list",
            "installment_schedule",
        ],
    },
    "text_summary": {
        "description": "手工输入的文字分析摘要",
        "required": ["title", "content"],
        "optional": [],
    },
}


def validate_widget(widget: dict[str, Any]) -> list[str]:
    """校验单个 widget 描述是否符合 schema，返回错误列表（空 = 合法）。"""
    errors: list[str] = []
    wtype = widget.get("widgetType")
    if not wtype:
        errors.append("缺少 widgetType")
        return errors
    if wtype not in WIDGET_TYPES:
        errors.append(f"未知 widgetType: {wtype}")
        return errors

    spec = WIDGET_TYPES[wtype]
    for field_name in spec["required"]:
        if field_name not in widget:
            errors.append(f"{wtype}: 缺少必填字段 {field_name}")

    # metric / data_source 的枚举校验
    if "metric" in widget:
        allowed = spec.get("metrics", [])
        if allowed and widget["metric"] not in allowed:
            errors.append(f"{wtype}: metric={widget['metric']} 不在允许列表中")
    if "data_source" in widget:
        allowed = spec.get("data_sources", [])
        if allowed and widget["data_source"] not in allowed:
            errors.append(f"{wtype}: data_source={widget['data_source']} 不在允许列表中")

    return errors