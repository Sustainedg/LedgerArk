#!/usr/bin/env python3
"""报表中心：桌面端添加柱状图后，移动端预览不应出现空白组件。"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile
import urllib.error
import urllib.request

from _harness import (
    BACKEND_DIR,
    HarnessError,
    check,
    section,
    start_temp_backend,
    summary,
)

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE = ""


def call(method, path, body=None, token=None, expect=None):
    url = BASE + path
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        resp = _OPENER.open(req, timeout=10)
        st = resp.status
        raw = resp.read()
    except urllib.error.HTTPError as e:
        st = e.code
        raw = e.read()
    except Exception as e:
        return 0, str(e)
    try:
        parsed = json.loads(raw)
    except Exception:
        parsed = raw.decode("utf-8", errors="replace")
    if expect and st != expect:
        print(f"  ⚠️  {method} {path} => {st} (expected {expect})")
    return st, parsed


def main() -> int:
    global BASE
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-blank-test-"))
    try:
        backend = start_temp_backend(tmp=tmp, db_name="test.db", cwd=BACKEND_DIR, timeout=90)
    except HarnessError as exc:
        print(f"临时后端启动失败：{exc}")
        shutil.rmtree(tmp, ignore_errors=True)
        return 1
    BASE = backend.base
    print(f"临时后端：{BASE}")
    try:
        # Register/login
        import uuid
        _user = f"blk_{uuid.uuid4().hex[:6]}"
        call("POST", "/api/auth/register", {"username": _user, "password": "test12345"})
        st, resp = call("POST", "/api/auth/login", {"username": _user, "password": "test12345"})
        TOKEN = resp.get("token") if isinstance(resp, dict) else None
        if not TOKEN:
            st, resp = call("POST", "/api/auth/login", {"username": "smoke", "password": "smoke12345"})
            TOKEN = resp.get("token") if isinstance(resp, dict) else None
        if not TOKEN:
            print("无法获取 token"); sys.exit(1)

        def api(method, path, body=None, expect=None):
            return call(method, path, body, TOKEN, expect)

        # Get panel
        st, resp = api("GET", "/api/reports", expect=200)
        panel_id = resp["panels"][0]["id"]

        def get_panel():
            st, resp = api("GET", "/api/reports", expect=200)
            return resp["panels"][0]

        # ==================================================================
        section("场景 1: 桌面端添加柱状图 → 刷新 → 移动端预览不应空白")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        # 模拟前端 addWidget：先调 widget_data 获取数据，再保存布局
        st, wresp = api("POST", "/api/reports/widget_data", {
            "widget": {
                "widgetType": "bar_chart",
                "title": "收支对比柱状图",
                "data_source": "monthly_income_expense",
                "time_range": "6m",
            }
        })
        check("widget_data 返回 ok", st == 200 and wresp.get("ok") == True, f"st={st}")

        filled_widget = wresp.get("widget", {})
        widget_id = "w_bar_001"
        filled_widget["id"] = widget_id

        # 桌面端保存（mobile=false）
        desktop_layout_entry = {
            "id": widget_id,
            "x": 0, "y": 0, "w": 6, "h": 3,
            "widgetType": "bar_chart",
            "title": "收支对比柱状图",
            "data_source": "monthly_income_expense",
            "time_range": "6m",
            "data": filled_widget.get("data", []),
        }
        api("PUT", f"/api/reports/panels/{panel_id}/layout", {
            "layout": [desktop_layout_entry],
            "widgets": [filled_widget],
            "mobile": False,
        }, expect=200)

        # 刷新：重新拉取面板
        p = get_panel()
        mobile_layout = p.get("mobileLayout", [])
        mobile_ids = [n.get("id") for n in mobile_layout]
        widget_ids = [w.get("id") for w in p.get("widgets", [])]

        check("刷新后：mobileLayout 包含柱状图", widget_id in mobile_ids, f"mobile ids = {mobile_ids}")
        check("刷新后：widgets 包含柱状图", widget_id in widget_ids, f"widget ids = {widget_ids}")

        # 关键检查：mobileLayout 中的条目必须有 data 字段
        mobile_entry = next((n for n in mobile_layout if n.get("id") == widget_id), None)
        check("mobileLayout 条目存在", mobile_entry is not None, "未找到")

        if mobile_entry:
            has_data = "data" in mobile_entry and mobile_entry["data"] is not None
            data_is_list = isinstance(mobile_entry.get("data"), list)
            data_nonempty = len(mobile_entry.get("data") or []) > 0
            check("mobileLayout 条目有 data 字段", has_data, f"keys = {list(mobile_entry.keys())}")
            check("mobileLayout 条目的 data 是数组", data_is_list, f"data type = {type(mobile_entry.get('data'))}")
            check("mobileLayout 条目的 data 非空（柱状图不会空白）", data_nonempty,
                  f"data = {str(mobile_entry.get('data'))[:100]}")
            check("mobileLayout 条目有 data_source", "data_source" in mobile_entry,
                  f"keys = {list(mobile_entry.keys())}")
            check("mobileLayout 条目有 time_range", "time_range" in mobile_entry,
                  f"keys = {list(mobile_entry.keys())}")
            check("mobileLayout 条目有 widgetType", mobile_entry.get("widgetType") == "bar_chart",
                  f"widgetType = {mobile_entry.get('widgetType')}")

        # ==================================================================
        section("场景 2: 桌面端添加多个组件 → 刷新 → 移动端全部有 data")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        # 添加 KPI + 柱状图 + 趋势图
        widgets_to_add = [
            ("w_kpi", "kpi_card", {"metric": "net_worth", "title": "净资产"}),
            ("w_bar", "bar_chart", {"data_source": "monthly_income_expense", "title": "收支对比"}),
            ("w_trend", "trend_chart", {"data_source": "net_worth_trend", "title": "净资产趋势"}),
        ]

        all_widgets = []
        all_layout = []
        for wid, wtype, cfg in widgets_to_add:
            req_widget = {"widgetType": wtype, "title": cfg["title"], "time_range": "6m"}
            req_widget.update({k: v for k, v in cfg.items() if k != "title"})
            st, wresp = api("POST", "/api/reports/widget_data", {"widget": req_widget})
            if st == 200 and wresp.get("ok"):
                fw = wresp["widget"]
                fw["id"] = wid
                fw["widgetType"] = wtype
                all_widgets.append(fw)
                all_layout.append({
                    "id": wid, "x": 0, "y": len(all_layout) * 3, "w": 6, "h": 3,
                    "widgetType": wtype, "title": cfg["title"],
                    "data": fw.get("data"),
                    **{k: v for k, v in cfg.items() if k != "title"},
                    "time_range": "6m",
                })

        api("PUT", f"/api/reports/panels/{panel_id}/layout", {
            "layout": all_layout,
            "widgets": all_widgets,
            "mobile": False,
        }, expect=200)

        # 刷新
        p = get_panel()
        mobile_layout = p.get("mobileLayout", [])

        for wid, wtype, cfg in widgets_to_add:
            entry = next((n for n in mobile_layout if n.get("id") == wid), None)
            check(f"移动端 {wtype} 条目存在", entry is not None, f"未找到 {wid}")
            if entry:
                has_data = entry.get("data") is not None
                check(f"移动端 {wtype} 有 data（不会空白）", has_data,
                      f"keys = {list(entry.keys())}")

        # ==================================================================
        section("场景 3: 移动端添加组件 → 刷新 → 桌面端也不应空白")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        # 移动端添加柱状图
        st, wresp = api("POST", "/api/reports/widget_data", {
            "widget": {
                "widgetType": "bar_chart",
                "title": "移动端柱状图",
                "data_source": "monthly_income_expense",
                "time_range": "6m",
            }
        })
        filled = wresp.get("widget", {})
        filled["id"] = "w_mobile_bar"
        filled["widgetType"] = "bar_chart"

        mobile_entry = {
            "id": "w_mobile_bar", "x": 0, "y": 0, "w": 1, "h": 3,
            "widgetType": "bar_chart", "title": "移动端柱状图",
            "data_source": "monthly_income_expense", "time_range": "6m",
            "data": filled.get("data", []),
        }

        api("PUT", f"/api/reports/panels/{panel_id}/layout", {
            "layout": [mobile_entry],
            "widgets": [filled],
            "mobile": True,
        }, expect=200)

        # 刷新
        p = get_panel()
        desktop_layout = p.get("layout", [])
        desktop_entry = next((n for n in desktop_layout if n.get("id") == "w_mobile_bar"), None)

        check("桌面端有移动端添加的柱状图", desktop_entry is not None,
              f"layout ids = {[n.get('id') for n in desktop_layout]}")
        if desktop_entry:
            has_data = desktop_entry.get("data") is not None
            data_nonempty = len(desktop_entry.get("data") or []) > 0
            check("桌面端条目有 data（不会空白）", has_data,
                  f"keys = {list(desktop_entry.keys())}")
            check("桌面端条目 data 非空", data_nonempty,
                  f"data = {str(desktop_entry.get('data'))[:100]}")

        # ==================================================================
        section("场景 4: 桌面端改标题 → 刷新 → 移动端标题也同步")
        # ==================================================================
        # 验证非坐标字段的同步不只限于 data，也包括 title 等
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        # 先添加
        st, wresp = api("POST", "/api/reports/widget_data", {
            "widget": {"widgetType": "bar_chart", "title": "原标题",
                       "data_source": "monthly_income_expense", "time_range": "6m"}
        })
        fw = wresp.get("widget", {})
        fw["id"] = "w_title_test"
        fw["widgetType"] = "bar_chart"

        api("PUT", f"/api/reports/panels/{panel_id}/layout", {
            "layout": [{"id": "w_title_test", "x": 0, "y": 0, "w": 6, "h": 3,
                        "widgetType": "bar_chart", "title": "原标题",
                        "data_source": "monthly_income_expense", "time_range": "6m",
                        "data": fw.get("data", [])}],
            "widgets": [fw],
            "mobile": False,
        }, expect=200)

        # 移动端保存一次
        api("PUT", f"/api/reports/panels/{panel_id}/layout", {
            "layout": [{"id": "w_title_test", "x": 0, "y": 0, "w": 1, "h": 3,
                        "widgetType": "bar_chart", "title": "原标题",
                        "data_source": "monthly_income_expense", "time_range": "6m",
                        "data": fw.get("data", [])}],
            "widgets": [fw],
            "mobile": True,
        }, expect=200)

        # 桌面端改标题
        fw["title"] = "新标题"
        api("PUT", f"/api/reports/panels/{panel_id}/layout", {
            "layout": [{"id": "w_title_test", "x": 0, "y": 0, "w": 6, "h": 3,
                        "widgetType": "bar_chart", "title": "新标题",
                        "data_source": "monthly_income_expense", "time_range": "6m",
                        "data": fw.get("data", [])}],
            "widgets": [fw],
            "mobile": False,
        }, expect=200)

        # 刷新
        p = get_panel()
        mobile_entry = next((n for n in p.get("mobileLayout", []) if n.get("id") == "w_title_test"), None)
        if mobile_entry:
            check("桌面改标题后移动端标题同步", mobile_entry.get("title") == "新标题",
                  f"title = {mobile_entry.get('title')}")
            check("移动端 data 仍在", mobile_entry.get("data") is not None,
                  f"keys = {list(mobile_entry.keys())}")
        return summary(style="sum")
    finally:
        backend.terminate()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())


# ==================================================================
# pytest 薄包装（2026-10-27）：instance 族原本没有 def test_，pytest 收集不到
# ⇒ -m instance 选不出它们、「彼此不得并行」只能写在散文里。加一层
# test_main 后：pytest -m instance 可选（默认经 addopts deselect，见
# pytest.ini），运行时真正执行整份脚本（断言数 / 输出形状 / 退出码与直接跑
# 完全一致 —— SystemExit(0/1) 由 pytest 转成 passed/failed）。
# ==================================================================
def test_main() -> None:
    """整份脚本作为一条用例（instance：自起临时实例，勿并行）。

    SystemExit(0)（全部通过）转成正常返回；非零才重抛 —— 否则 pytest 会把
    「脚本成功跑完」也判成 FAILED（实测：SystemExit: 0 = 1 failed）。
    """
    try:
        raise SystemExit(main())
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise
