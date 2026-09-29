"""Widget Schema 协议定义与 JSON 容错解析。

AI 与前端之间的「合同」：AI 输出必须符合此协议，前端按协议渲染。

JSON 容错策略
--------------
LLM 在返回结构化 JSON 时，偶尔会在外面包一层 ```json ... ``` 的 Markdown 标记，
或者在 JSON 前后附带解释性文字。``strip_json_fences`` 负责剥离这些非 JSON 字符，
确保前端反序列化不会因 Markdown 围栏而失败。
"""
from __future__ import annotations

import re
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
        "description": "AI 生成的文字分析摘要",
        "required": ["title", "content"],
        "optional": [],
    },
}


def valid_widget_types() -> tuple[str, ...]:
    return tuple(WIDGET_TYPES.keys())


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


# ------------------------------------------------------------------
# JSON 容错解析
# ------------------------------------------------------------------
_JSON_FENCE = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.DOTALL)


def strip_json_fences(raw: str) -> str:
    """剥离 LLM 输出中可能包裹的 Markdown 围栏与非 JSON 文字。

    LLM 偶尔会返回：
        ```json
        { "reply": "...", "widgets": [...] }
        ```
    或者：
        这是分析结果：
        ```json
        { ... }
        ```
        希望对你有帮助。

    本函数提取第一个 JSON 对象（从首个 ``{`` 到最后一个 ``}``），
    确保后续 ``json.loads`` 不会因围栏或附加文字而失败。
    """
    # 先尝试提取 ```json ... ``` 围栏内容
    m = _JSON_FENCE.search(raw)
    if m:
        return m.group(1).strip()

    # 没有围栏时，提取首个 { 到最后一个 } 之间的内容
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        return raw[start : end + 1]

    return raw.strip()


def parse_llm_json(raw: str) -> dict[str, Any] | None:
    """解析 LLM 返回的 JSON，带容错预处理。

    返回 None 表示无法解析为有效 JSON。
    """
    cleaned = strip_json_fences(raw)
    import json

    try:
        result = json.loads(cleaned)
        if isinstance(result, dict):
            return result
    except json.JSONDecodeError:
        pass

    # 二次尝试：有时 LLM 会输出单引号或尾随逗号，尝试宽松解析
    try:
        import ast

        result = ast.literal_eval(cleaned)
        if isinstance(result, dict):
            return result
    except (ValueError, SyntaxError):
        pass

    return None