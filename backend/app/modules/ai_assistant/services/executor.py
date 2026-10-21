"""工具执行器：把 LLM 的 tool_call 派发到既有 service 层。

每个工具函数接收 (repos, args) 并返回一个可 JSON 序列化的 dict。
所有写操作都走既有 service（ledger.create_transaction 等），
不绕过业务规则、不直接碰数据库。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any

from ....repositories.base import RepositoryError
from ....repositories.repos import Repositories

log = logging.getLogger("ledger.ai.executor")


def _ok(data: Any, summary: str = "") -> dict[str, Any]:
    return {"success": True, "data": data, "summary": summary}


def _fail(message: str) -> dict[str, Any]:
    return {"success": False, "error": message}


def _parse_date(s: str | None) -> dt.date | None:
    if not s:
        return None
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


# ------------------------------------------------------------------
# 查账（只读）
# ------------------------------------------------------------------
def _get_dashboard(repos: Repositories, args: dict) -> dict:
    from ....modules.personal.services import state as personal_state
    return _ok(personal_state.build_dashboard(repos), "已获取总览数据")


def _get_accounts(repos: Repositories, args: dict) -> dict:
    """账户列表 —— **逐字复用** ``routers/accounts.py::_with_balances`` 那套唯一出口。

    ⚠️ 不要自己拼 ``balance_of``（它返回**最小单位 int**，而 ``account_out`` 的
    ``balance`` 要的是**主单位 Decimal**）—— 混用会让金额差 100 倍且不报错。
    也不要自己按 nature 手写过滤：账户口径的唯一判据在 services/balances。
    """
    from decimal import Decimal

    from ....services import balances as balances_service
    from ....services.serializers import account_out, tree_of

    accounts, balances = balances_service.account_balances(repos)
    codes = balances_service.security_codes(repos)
    rates = balances_service.valuation_price_map(repos, accounts=accounts)
    values = balances_service.account_values(accounts, balances, rates, codes)
    tree = tree_of(accounts)
    usage = repos.accounts.posting_counts()
    rows = [
        account_out(a, balance=values.get(a.id, Decimal("0")), tree=tree, usage=usage)
        for a in balances_service.exclude_holdings(accounts)
    ]
    if not args.get("include_archived", False):
        rows = [r for r in rows if not r.get("archived")]
    return _ok(rows, f"共 {len(rows)} 个账户")


def _get_transactions(repos: Repositories, args: dict) -> dict:
    from ....modules.personal.services import state as personal_state
    page = personal_state.build_transaction_page(
        repos,
        type=args.get("type"),
        account_id=args.get("account_id"),
        keyword=args.get("keyword"),
        date_from=_parse_date(args.get("date_from")),
        date_to=_parse_date(args.get("date_to")),
        page=args.get("page", 0),
        size=args.get("size", 20),
    )
    items = page.get("items", [])
    return _ok({
        "items": items,
        "total": page.get("total", 0),
        "page": page.get("page", 0),
        "pages": page.get("pages", 1),
    }, f"共 {page.get('total', 0)} 笔，当前页 {len(items)} 笔")


def _get_trial_balance(repos: Repositories, args: dict) -> dict:
    from ....services import journal as journal_service
    return _ok(journal_service.trial_balance(repos), "已获取试算平衡表")


def _get_account_overview(repos: Repositories, args: dict) -> dict:
    from ....modules.personal.services import state as personal_state
    account_id = args.get("account_id")
    if not account_id:
        return _fail("缺少 account_id")
    return _ok(personal_state.build_account_overview(repos, account_id), "已获取账户概览")


# ------------------------------------------------------------------
# 记账（写）
# ------------------------------------------------------------------
def _create_transaction(repos: Repositories, args: dict) -> dict:
    from ....services import ledger
    payload = {
        "type": args.get("type", "expense"),
        "amount": args.get("amount", 0),
        "account_id": args.get("account_id"),
        "currency": args.get("currency", "CNY"),
        "note": args.get("note", ""),
        "category": args.get("category", ""),
    }
    if args.get("to_account_id"):
        payload["to_account_id"] = args["to_account_id"]
    if args.get("party_id"):
        payload["party_id"] = args["party_id"]
    date = _parse_date(args.get("date"))
    if date:
        payload["date"] = date
    result = ledger.create_transaction(repos, payload)
    return _ok(result, f"已记账：{args.get('type', 'expense')} {args.get('amount', 0)}")


def _create_voucher(repos: Repositories, args: dict) -> dict:
    from ....modules.enterprise.services import vouchers
    payload = {"lines": args.get("lines", [])}
    if args.get("note"):
        payload["note"] = args["note"]
    date = _parse_date(args.get("date"))
    if date:
        payload["date"] = date
    result = vouchers.create_voucher(repos, payload)
    return _ok(result, "已创建凭证")


# ------------------------------------------------------------------
# 设置（读/写）
# ------------------------------------------------------------------
def _get_settings(repos: Repositories, args: dict) -> dict:
    from ....services.serializers import settings_out
    from ....services import module_settings as ms
    return _ok(settings_out(ms.view(repos)), "已获取当前设置")


def _update_settings(repos: Repositories, args: dict) -> dict:
    from ....services import ledger
    # 只取已知的外观/口径字段
    allowed = {"theme", "base_currency", "gain_color", "income_expense_color", "sidebar_collapsed"}
    payload = {k: v for k, v in args.items() if k in allowed and v is not None}
    if not payload:
        return _fail("没有可更新的设置字段")
    result = ledger.update_settings(repos, payload)
    return _ok(result, f"已更新设置：{', '.join(payload.keys())}")


def _toggle_module(repos: Repositories, args: dict) -> dict:
    from ....services.module_states import set_module_override, compute_module_states
    name = args.get("name")
    enabled = args.get("enabled")
    if not name or enabled is None:
        return _fail("缺少模块名或启用状态")
    states = set_module_override(repos, name, bool(enabled))
    return _ok({"modules": states}, f"模块 {name} 已{'启用' if enabled else '停用'}")


# ------------------------------------------------------------------
# 报表中心（写）
# ------------------------------------------------------------------
def _get_report_panels(repos: Repositories, args: dict) -> dict:
    from ....services import module_settings as ms
    s = ms.view(repos)
    panels = getattr(s, "reports_panels", None) or []
    return _ok(panels, f"共 {len(panels)} 个面板")


def _create_report_panel(repos: Repositories, args: dict) -> dict:
    import uuid
    from ....services import module_settings as ms
    s = ms.view(repos)
    panels = list(getattr(s, "reports_panels", None) or [])
    panel_id = f"panel_{uuid.uuid4().hex[:8]}"
    panel = {
        "id": panel_id,
        "name": args.get("name", "新面板"),
        "icon": args.get("icon", "dashboard"),
        "layout": [],
        "mobileLayout": [],
        "widgets": [],
        "globalTimeRange": "6m",
    }
    panels.append(panel)
    ms.patch(repos, {"reports_panels": panels})
    return _ok(panel, f"已创建面板「{panel['name']}」")


def _add_report_widget(repos: Repositories, args: dict) -> dict:
    import uuid
    from ....services import module_settings as ms
    s = ms.view(repos)
    panels = list(getattr(s, "reports_panels", None) or [])
    panel_id = args.get("panel_id")
    panel = next((p for p in panels if p.get("id") == panel_id), None)
    if not panel:
        return _fail(f"面板 {panel_id} 不存在")

    widget_type = args.get("widget_type", "kpi_card")
    widget = {
        "id": f"w_{uuid.uuid4().hex[:8]}",
        "widgetType": widget_type,
        "title": args.get("title", "新组件"),
    }
    if args.get("metric"):
        widget["metric"] = args["metric"]
    if args.get("data_source"):
        widget["data_source"] = args["data_source"]
    if args.get("time_range"):
        widget["time_range"] = args["time_range"]
    if args.get("content"):
        widget["content"] = args["content"]

    panel.setdefault("widgets", []).append(widget)
    # 布局项：自动追加到末尾
    panel.setdefault("layout", []).append({
        "id": widget["id"],
        "x": 0, "y": 999, "w": 4, "h": 2,
    })
    ms.patch(repos, {"reports_panels": panels})
    return _ok(widget, f"已向面板添加组件「{widget['title']}」")


def _delete_report_panel(repos: Repositories, args: dict) -> dict:
    from ....services import module_settings as ms
    s = ms.view(repos)
    panels = list(getattr(s, "reports_panels", None) or [])
    panel_id = args.get("panel_id")
    if len(panels) <= 1:
        return _fail("至少保留一个面板")
    panels = [p for p in panels if p.get("id") != panel_id]
    ms.patch(repos, {"reports_panels": panels})
    return _ok({"panel_id": panel_id}, "已删除面板")


# ------------------------------------------------------------------
# 派发表
# ------------------------------------------------------------------
_DISPATCH: dict[str, Any] = {
    "get_dashboard": _get_dashboard,
    "get_accounts": _get_accounts,
    "get_transactions": _get_transactions,
    "get_trial_balance": _get_trial_balance,
    "get_account_overview": _get_account_overview,
    "create_transaction": _create_transaction,
    "create_voucher": _create_voucher,
    "get_settings": _get_settings,
    "update_settings": _update_settings,
    "toggle_module": _toggle_module,
    "get_report_panels": _get_report_panels,
    "create_report_panel": _create_report_panel,
    "add_report_widget": _add_report_widget,
    "delete_report_panel": _delete_report_panel,
}


def execute_tool(repos: Repositories, name: str, arguments: dict | str) -> dict[str, Any]:
    """执行一个工具调用。

    Args:
        name: 工具名
        arguments: 工具参数（dict 或 JSON 字符串）

    Returns:
        {"success": bool, "data"/"error": ..., "summary": ...}
    """
    handler = _DISPATCH.get(name)
    if not handler:
        return _fail(f"未知工具：{name}")

    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments) if arguments.strip() else {}
        except json.JSONDecodeError:
            return _fail(f"工具参数 JSON 解析失败：{arguments}")

    try:
        return handler(repos, arguments)
    except RepositoryError as exc:
        log.warning("工具 %s 业务错误: %s", name, exc.message)
        return _fail(exc.message)
    except Exception as exc:
        log.exception("工具 %s 执行异常", name)
        return _fail(f"执行失败：{exc}")
