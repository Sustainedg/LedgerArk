"""AI 助手的工具定义（Function Calling）。

每个工具 = OpenAI function-calling 格式的 JSON Schema + 一个执行函数。
执行在 services/executor.py 里派发，复用既有 service 层，不绕过业务规则。

工具分四组：查账（只读）/ 记账（写）/ 设置（写）/ 报表中心（写）。
"""
from __future__ import annotations

from typing import Any

TOOLS: list[dict[str, Any]] = [
    # ================================================================
    # 查账（只读）
    # ================================================================
    {
        "type": "function",
        "function": {
            "name": "get_dashboard",
            "description": "获取总览页数据：净资产、本月收支、账户余额汇总、最近流水。用于回答「我的财务状况如何」「本月花了多少」。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_accounts",
            "description": "获取所有账户列表（含余额、币种、类型）。用于回答「我有哪些账户」「各账户余额多少」。",
            "parameters": {
                "type": "object",
                "properties": {
                    "include_archived": {"type": "boolean", "description": "是否包含已归档账户，默认 false"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_transactions",
            "description": "查询流水明细列表（支持按类型/账户/日期/关键字筛选与分页）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["expense", "income", "transfer", "exchange", "buy", "sell"], "description": "交易类型筛选"},
                    "account_id": {"type": "string", "description": "按账户 id 筛选"},
                    "keyword": {"type": "string", "description": "关键字搜索（备注/分类/对象/标签）"},
                    "date_from": {"type": "string", "description": "起始日期 YYYY-MM-DD"},
                    "date_to": {"type": "string", "description": "结束日期 YYYY-MM-DD"},
                    "page": {"type": "integer", "description": "页码从0开始", "default": 0},
                    "size": {"type": "integer", "description": "每页条数", "default": 20},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_trial_balance",
            "description": "获取试算平衡表（全账借贷合计与各科目余额）。用于回答「账目是否平衡」「各科目余额」。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_account_overview",
            "description": "获取某账户的详情概览（资产构成、本期账单、最近流水、对账记录）。",
            "parameters": {
                "type": "object",
                "properties": {"account_id": {"type": "string", "description": "账户 id"}},
                "required": ["account_id"],
            },
        },
    },
    # ================================================================
    # 记账（写）
    # ================================================================
    {
        "type": "function",
        "function": {
            "name": "create_transaction",
            "description": "记一笔流水（支出/收入/转账/兑币/买入/卖出）。金额非负，方向由 type 表达。",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["expense", "income", "transfer", "exchange", "buy", "sell"], "description": "交易类型"},
                    "amount": {"type": "number", "description": "金额（非负）"},
                    "account_id": {"type": "string", "description": "主账户 id"},
                    "to_account_id": {"type": "string", "description": "转入账户 id（转账/兑币时需要）"},
                    "currency": {"type": "string", "description": "币种代码，默认 CNY"},
                    "category": {"type": "string", "description": "分类（科目 id）"},
                    "date": {"type": "string", "description": "交易日期 YYYY-MM-DD，默认今天"},
                    "note": {"type": "string", "description": "备注"},
                    "party_id": {"type": "string", "description": "交易对象 id"},
                },
                "required": ["type", "amount", "account_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_voucher",
            "description": "记一张借贷记账凭证（企业账本，N借M贷，借贷合计必须相等）。仅企业/团队账本可用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "凭证日期 YYYY-MM-DD"},
                    "note": {"type": "string", "description": "凭证备注"},
                    "lines": {
                        "type": "array",
                        "description": "凭证行列表",
                        "items": {
                            "type": "object",
                            "properties": {
                                "account_id": {"type": "string", "description": "科目 id"},
                                "direction": {"type": "string", "enum": ["debit", "credit"], "description": "借或贷"},
                                "amount": {"type": "number", "description": "金额（正数）"},
                                "summary": {"type": "string", "description": "行摘要"},
                            },
                            "required": ["account_id", "direction", "amount"],
                        },
                    },
                },
                "required": ["lines"],
            },
        },
    },
    # ================================================================
    # 设置（读/写）
    # ================================================================
    {
        "type": "function",
        "function": {
            "name": "get_settings",
            "description": "读取当前账本的设置（主题、基准币种、外观、模块开关状态等）。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_settings",
            "description": "修改设置（主题/基准币种/涨跌颜色/收支颜色/侧栏折叠等外观与口径配置）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "theme": {"type": "string", "enum": ["light", "dark", "auto"], "description": "主题"},
                    "base_currency": {"type": "string", "description": "基准币种代码"},
                    "gain_color": {"type": "string", "enum": ["green", "red"], "description": "涨跌颜色：green=绿涨红跌，red=红涨绿跌"},
                    "income_expense_color": {"type": "string", "enum": ["green", "red"], "description": "收支颜色：green=绿收红支，red=红收绿支"},
                    "sidebar_collapsed": {"type": "boolean", "description": "侧栏是否折叠"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "toggle_module",
            "description": "启用或停用一个功能模块（如投资、分期、报表中心等）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "模块 id"},
                    "enabled": {"type": "boolean", "description": "true=启用，false=停用"},
                },
                "required": ["name", "enabled"],
            },
        },
    },
    # ================================================================
    # 报表中心（写）
    # ================================================================
    {
        "type": "function",
        "function": {
            "name": "get_report_panels",
            "description": "获取报表中心所有面板列表（含布局与组件）。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_report_panel",
            "description": "在报表中心新建一个面板。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "面板名称"},
                    "icon": {"type": "string", "description": "面板图标 key（dashboard/chart/pie/trending等）"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_report_widget",
            "description": "向报表面板添加一个组件（KPI卡片/柱状图/趋势图/环形图/数据表格/文字摘要）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "panel_id": {"type": "string", "description": "面板 id"},
                    "widget_type": {"type": "string", "enum": ["kpi_card", "bar_chart", "trend_chart", "donut_chart", "data_table", "text_summary"], "description": "组件类型"},
                    "title": {"type": "string", "description": "组件标题"},
                    "metric": {"type": "string", "description": "KPI指标名（kpi_card用）：net_worth/month_income/month_expense等"},
                    "data_source": {"type": "string", "description": "数据源（图表用）：monthly_income_expense/category_breakdown/net_worth_trend等"},
                    "time_range": {"type": "string", "description": "时间范围：30d/90d/6m/1y/all"},
                    "content": {"type": "string", "description": "文字内容（text_summary用）"},
                },
                "required": ["panel_id", "widget_type", "title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_report_panel",
            "description": "删除报表中心的一个面板（至少保留一个）。",
            "parameters": {
                "type": "object",
                "properties": {"panel_id": {"type": "string", "description": "面板 id"}},
                "required": ["panel_id"],
            },
        },
    },
]

#: 工具名 → schema 的查表
TOOL_BY_NAME: dict[str, dict[str, Any]] = {
    t["function"]["name"]: t["function"] for t in TOOLS
}

#: 所有工具名
TOOL_NAMES: frozenset[str] = frozenset(TOOL_BY_NAME)


def tool_definitions() -> list[dict[str, Any]]:
    """返回传给 LLM 的工具定义列表（深拷贝，避免调用方误改）。"""
    import json
    return json.loads(json.dumps(TOOLS))
