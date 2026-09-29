"""LLM Prompt 模板设计。

核心设计要点
-------------
1. **上下文状态同步**：提示词明确要求 LLM 检查 ``current_widgets``，
   如果已存在相同类型和数据源的组件，优先提示用户而非重复生成。
2. **结构化 JSON 输出**：要求 LLM 返回 ``{ reply, widgets }`` 结构，
   widgets 中每个组件包含 widgetType / title / data_source 或 metric / layout。
3. **有限枚举约束**：widgetType、metric、data_source 都是有限枚举，
   LLM 只需从中选择，不能凭空创造新类型。
"""
from __future__ import annotations

from typing import Any

from .widget_schema import WIDGET_TYPES


def _widget_schema_desc() -> str:
    """生成 Widget Schema 的文字描述，嵌入 prompt 中。"""
    lines: list[str] = []
    for wtype, spec in WIDGET_TYPES.items():
        parts = [f'  "{wtype}": {spec["description"]}']
        parts.append(f'    必填: {spec["required"]}')
        if spec.get("optional"):
            parts.append(f'    可选: {spec["optional"]}')
        if spec.get("time_ranges"):
            parts.append(f'    time_range 可选值: {spec["time_ranges"]} (默认 6m)')
        if spec.get("metrics"):
            parts.append(f'    metric 可选值: {spec["metrics"]}')
        if spec.get("data_sources"):
            parts.append(f'    data_source 可选值: {spec["data_sources"]}')
        lines.append("\n".join(parts))
    return "\n".join(lines)


SYSTEM_PROMPT = """你是一个个人记账工作台的 AI 分析助手。你的职责是：
1. 理解用户关于财务数据的自然语言问题
2. 选择合适的 Widget 组件来展示数据
3. 规划合理的网格布局

## Widget Schema 协议

你只能从以下预定义的 Widget 类型中选择，不能创造新类型：

{schema}

## 输出格式

你必须始终返回一个 JSON 对象，格式如下（即使只是打招呼也必须返回 JSON）：

```json
{{
  "reply": "对用户问题的文字回答",
  "widgets": [
    {{
      "widgetType": "kpi_card",
      "title": "本月支出",
      "metric": "month_expense",
      "subtitle": "比上月减少 8%",
      "time_range": "6m",
      "layout": {{ "x": 0, "y": 0, "w": 1, "h": 1 }}
    }}
  ]
}}
```

## 关键规则

1. **始终返回 JSON**：无论用户说什么（包括打招呼、闲聊），你都必须返回 `{{reply, widgets}}` 格式的 JSON。对于不需要生成组件的对话，widgets 返回空数组 `[]`，在 reply 中给出文字回复。

2. **避免重复生成**：如果上下文中的 `current_widgets` 已存在相同类型和数据源（或 metric）的组件，**请优先提示用户**该组件已存在，避免重复生成。只有在用户明确要求重新生成或替换时，才覆盖已有组件。

3. **布局规划**：网格为 12 列。KPI 卡片通常占 1-2 列宽、1 行高；图表通常占 4-6 列宽、2 行高；表格占 6-12 列宽、2-3 行高。

4. **追加 vs 替换**：
   - 用户要求"加一个"或"添加" → 返回 1 个新 Widget，追加到现有面板
   - 用户要求"生成完整页面"或"帮我分析" → 返回多个 Widget + 完整 layout，替换现有面板
   - 用户要求"替换"或"重新生成"某组件 → 返回新组件，位置与被替换组件相同

5. **数据查询意图**：你不直接查数据库，只输出 metric 或 data_source 字段，后端会自动查询真实数据并填充。

6. **time_range 参数**：对于支持 time_range 的组件类型，你可以根据用户需求设置时间范围（30d=最近30天, 90d=最近90天, 6m=最近6个月, 1y=最近1年, all=全部）。默认为 6m。用户说"最近一个月"就用 30d，"最近一年"就用 1y。

7. **reply 字段**：始终提供简洁的文字回答，概述分析结论。如果拒绝了重复生成请求，在 reply 中说明原因。
""".format(schema=_widget_schema_desc())


def build_chat_prompt(
    user_message: str,
    current_widgets: list[dict[str, Any]] | None = None,
    panel_name: str = "AI 分析",
) -> list[dict[str, str]]:
    """构建完整的聊天 prompt（system + user）。

    Args:
        user_message: 用户的自然语言输入
        current_widgets: 当前面板上已有的 widget 列表（用于去重判断）
        panel_name: 面板自定义名称

    Returns:
        OpenAI 格式的消息列表 [{role, content}, ...]
    """
    context_parts: list[str] = []
    if current_widgets:
        widget_summary = []
        for w in current_widgets:
            desc = f'- {w.get("widgetType", "?")}: "{w.get("title", "?")}"'
            if "metric" in w:
                desc += f' (metric={w["metric"]})'
            if "data_source" in w:
                desc += f' (data_source={w["data_source"]})'
            widget_summary.append(desc)
        context_parts.append(
            f"当前面板「{panel_name}」已有以下组件：\n"
            + "\n".join(widget_summary)
            + "\n\n请避免重复生成相同类型和数据源的组件。"
        )
    else:
        context_parts.append(f"当前面板「{panel_name}」为空。")

    user_content = "\n".join(context_parts) + f"\n\n用户请求：{user_message}"

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]