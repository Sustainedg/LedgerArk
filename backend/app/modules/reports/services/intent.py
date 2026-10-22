"""数据意图解析：widget 描述 → 数据查询 → 填充真实数据。

widget 携带「数据查询意图」（如 metric: "month_expense"），
由本模块解析后调用现有数据查询函数获取真实数据，填充到 widget 描述中。

**架构约束**：reports（报表中心）作为功能模块，不能直接 import 其他功能模块
（import-linter 的 modules-no-cross 契约）。因此本模块只定义「需要什么数据」
的意图描述，实际的数据查询由 router 层（可自由 import 任何模块）完成，
通过 ``DataResolver`` 注入的方式避免跨模块依赖。
"""
from __future__ import annotations

from typing import Any, Protocol


class DataResolver(Protocol):
    """数据解析协议：router 层实现此接口，注入到 intent 模块。"""

    def resolve_metric(self, metric: str) -> dict[str, Any]: ...

    def resolve_data_source(
        self, data_source: str, widget: dict[str, Any]
    ) -> Any: ...


def resolve_widget_data(
    resolver: DataResolver, widget: dict[str, Any]
) -> dict[str, Any]:
    """解析 widget 中的数据查询意图，填充真实数据。

    Args:
        resolver: 数据解析器（由 router 层注入）
        widget: AI 生成的 widget 描述（含 metric / data_source 字段）

    Returns:
        填充了真实数据的 widget 描述
    """
    wtype = widget.get("widgetType")
    result = dict(widget)

    if wtype == "kpi_card":
        metric = widget.get("metric")
        if metric:
            result["data"] = resolver.resolve_metric(metric)

    elif wtype in ("bar_chart", "donut_chart", "trend_chart", "data_table", "calendar_heatmap"):
        data_source = widget.get("data_source")
        if data_source:
            result["data"] = resolver.resolve_data_source(data_source, widget)

    return result
