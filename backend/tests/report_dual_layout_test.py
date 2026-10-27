#!/usr/bin/env python3
"""报表中心双布局回归测试（修复后）。

模拟前端 addWidget / removeWidget / clearGrid 的 API 调用序列，
验证桌面端与移动端的组件增删同步是否正确。

核心需求：
  - 桌面端排版布局不影响移动端排版布局，反之亦然
  - 但如果桌面端/移动端添加了组件，两端都要添加
  - 删除组件也是全局语义：两端都要删
  - 两者的不匹配只限于排版布局（x/y/w/h 坐标）
"""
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
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-report-test-"))
    try:
        backend = start_temp_backend(tmp=tmp, db_name="test.db", cwd=BACKEND_DIR, timeout=90)
    except HarnessError as exc:
        print(f"临时后端启动失败：{exc}")
        shutil.rmtree(tmp, ignore_errors=True)
        return 1
    BASE = backend.base
    print(f"临时后端已启动：{BASE}")
    try:
        # ---- 注册/登录测试账号 ----
        import uuid
        _test_user = f"rpttest_{uuid.uuid4().hex[:6]}"
        call("POST", "/api/auth/register", {"username": _test_user, "password": "test12345"})
        st, resp = call("POST", "/api/auth/login", {"username": _test_user, "password": "test12345"})
        TOKEN = resp.get("token") if isinstance(resp, dict) else None
        if not TOKEN:
            print("登录失败，尝试用 smoke 账号")
            st, resp = call("POST", "/api/auth/login", {"username": "smoke", "password": "smoke12345"})
            TOKEN = resp.get("token") if isinstance(resp, dict) else None
        if not TOKEN:
            print("无法获取 token，退出")
            sys.exit(1)

        def api(method, path, body=None, expect=None):
            return call(method, path, body, TOKEN, expect)

        # ---- 获取初始面板 ----
        st, resp = api("GET", "/api/reports", expect=200)
        panels = resp.get("panels", [])
        panel = panels[0] if panels else None
        if not panel:
            print("没有面板，退出")
            sys.exit(1)
        panel_id = panel["id"]
        print(f"面板 ID: {panel_id}")

        # 辅助函数
        def save_layout_desktop(layout, widgets):
            return api("PUT", f"/api/reports/panels/{panel_id}/layout",
                       {"layout": layout, "widgets": widgets, "mobile": False}, expect=200)

        def save_layout_mobile(mobile_layout, widgets):
            return api("PUT", f"/api/reports/panels/{panel_id}/layout",
                       {"layout": mobile_layout, "widgets": widgets, "mobile": True}, expect=200)

        def get_panel():
            st, resp = api("GET", "/api/reports", expect=200)
            return resp["panels"][0]

        def make_widget(wid, wtype="kpi_card", title="测试组件", **kw):
            w = {"id": wid, "widgetType": wtype, "title": title}
            if wtype == "kpi_card":
                w["metric"] = kw.get("metric", "net_worth")
            elif wtype in ("bar_chart", "trend_chart", "donut_chart"):
                w["data_source"] = kw.get("data_source", "monthly_income_expense")
            return w

        def make_layout_entry(wid, x=0, y=0, w=4, h=2, wtype="kpi_card", title="测试组件"):
            return {"id": wid, "x": x, "y": y, "w": w, "h": h, "widgetType": wtype, "title": title}

        # ==================================================================
        section("回归 1: 桌面端删除组件 → 移动端应同步删除")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        widget_a = make_widget("w_a", title="组件A")
        widget_b = make_widget("w_b", title="组件B")
        layout_a = make_layout_entry("w_a", x=0, y=0, title="组件A")
        layout_b = make_layout_entry("w_b", x=4, y=0, title="组件B")
        save_layout_desktop([layout_a, layout_b], [widget_a, widget_b])

        mob_a = {"id": "w_a", "x": 0, "y": 0, "w": 1, "h": 2, "widgetType": "kpi_card", "title": "组件A", "metric": "net_worth"}
        mob_b = {"id": "w_b", "x": 0, "y": 1, "w": 1, "h": 2, "widgetType": "kpi_card", "title": "组件B", "metric": "net_worth"}
        save_layout_mobile([mob_a, mob_b], [widget_a, widget_b])

        p = get_panel()
        check("初始：桌面 layout 有 2 个组件", len(p.get("layout", [])) == 2, f"实际 {len(p.get('layout', []))}")
        check("初始：mobileLayout 有 2 个组件", len(p.get("mobileLayout", [])) == 2, f"实际 {len(p.get('mobileLayout', []))}")
        check("初始：widgets 有 2 个组件", len(p.get("widgets", [])) == 2, f"实际 {len(p.get('widgets', []))}")

        # 桌面端删除组件 A
        save_layout_desktop([layout_b], [widget_b])

        p = get_panel()
        desktop_ids = [n.get("id") for n in p.get("layout", [])]
        mobile_ids = [n.get("id") for n in p.get("mobileLayout", [])]
        widget_ids = [w.get("id") for w in p.get("widgets", [])]

        check("删除后：桌面 layout 只剩 B", desktop_ids == ["w_b"], f"实际 {desktop_ids}")
        check("删除后：widgets 只剩 B", widget_ids == ["w_b"], f"实际 {widget_ids}")
        check("修复后：mobileLayout 不再残留已删除的 A",
              "w_a" not in mobile_ids, f"mobileLayout ids = {mobile_ids}")
        check("删除后：mobileLayout 应该也只剩 B（但实际残留了 A）",
              mobile_ids == ["w_b"], f"mobileLayout ids = {mobile_ids}")

        # ==================================================================
        section("回归 2: 移动端删除组件 → 桌面端应同步删除")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        save_layout_desktop([layout_a, layout_b], [widget_a, widget_b])
        save_layout_mobile([mob_a, mob_b], [widget_a, widget_b])

        # 移动端删除组件 A
        save_layout_mobile([mob_b], [widget_b])

        p = get_panel()
        desktop_ids = [n.get("id") for n in p.get("layout", [])]
        mobile_ids = [n.get("id") for n in p.get("mobileLayout", [])]
        widget_ids = [w.get("id") for w in p.get("widgets", [])]

        check("移动端删除后：mobileLayout 只剩 B", mobile_ids == ["w_b"], f"实际 {mobile_ids}")
        check("移动端删除后：widgets 只剩 B", widget_ids == ["w_b"], f"实际 {widget_ids}")
        check("修复后：桌面 layout 不再残留已删除的 A",
              "w_a" not in desktop_ids, f"layout ids = {desktop_ids}")
        check("移动端删除后：桌面 layout 应该也只剩 B（但实际残留了 A）",
              desktop_ids == ["w_b"], f"layout ids = {desktop_ids}")

        # ==================================================================
        section("回归 3: 桌面端添加组件 → 移动端应同步添加")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        save_layout_desktop([layout_a], [widget_a])
        save_layout_mobile([mob_a], [widget_a])

        # 桌面端再添加组件 B
        save_layout_desktop([layout_a, layout_b], [widget_a, widget_b])

        p = get_panel()
        desktop_ids = [n.get("id") for n in p.get("layout", [])]
        mobile_ids = [n.get("id") for n in p.get("mobileLayout", [])]
        widget_ids = [w.get("id") for w in p.get("widgets", [])]

        check("桌面添加后：桌面 layout 有 A 和 B", desktop_ids == ["w_a", "w_b"], f"实际 {desktop_ids}")
        check("桌面添加后：widgets 有 A 和 B", widget_ids == ["w_a", "w_b"], f"实际 {widget_ids}")
        check("修复后：mobileLayout 包含新添加的 B（两端同步添加）",
              "w_b" in mobile_ids, f"mobileLayout ids = {mobile_ids}")
        check("桌面添加后：mobileLayout 应该也有 B（但实际没有）",
              "w_b" in mobile_ids, f"mobileLayout ids = {mobile_ids}")

        # ==================================================================
        section("回归 4: 移动端添加组件 → 桌面端应同步添加")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        save_layout_desktop([layout_a], [widget_a])
        save_layout_mobile([mob_a], [widget_a])

        # 移动端再添加组件 B
        save_layout_mobile([mob_a, mob_b], [widget_a, widget_b])

        p = get_panel()
        desktop_ids = [n.get("id") for n in p.get("layout", [])]
        mobile_ids = [n.get("id") for n in p.get("mobileLayout", [])]
        widget_ids = [w.get("id") for w in p.get("widgets", [])]

        check("移动端添加后：mobileLayout 有 A 和 B", mobile_ids == ["w_a", "w_b"], f"实际 {mobile_ids}")
        check("移动端添加后：widgets 有 A 和 B", widget_ids == ["w_a", "w_b"], f"实际 {widget_ids}")
        check("修复后：桌面 layout 包含新添加的 B（两端同步添加）",
              "w_b" in desktop_ids, f"layout ids = {desktop_ids}")
        check("移动端添加后：桌面 layout 应该也有 B（但实际没有）",
              "w_b" in desktop_ids, f"layout ids = {desktop_ids}")

        # ==================================================================
        section("回归 5: 桌面端清空面板 → 移动端应同步清空")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        save_layout_desktop([layout_a, layout_b], [widget_a, widget_b])
        save_layout_mobile([mob_a, mob_b], [widget_a, widget_b])

        # 桌面端清空面板（不带 mobile body）
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        p = get_panel()
        desktop_ids = [n.get("id") for n in p.get("layout", [])]
        mobile_ids = [n.get("id") for n in p.get("mobileLayout", [])]
        widget_ids = [w.get("id") for w in p.get("widgets", [])]

        check("桌面清空后：桌面 layout 为空", desktop_ids == [], f"实际 {desktop_ids}")
        check("桌面清空后：widgets 为空", widget_ids == [], f"实际 {widget_ids}")
        check("修复后：mobileLayout 也被清空（不再残留空组件）",
              len(mobile_ids) == 0, f"mobileLayout ids = {mobile_ids}")
        check("桌面清空后：mobileLayout 应该也为空（但实际残留了）",
              mobile_ids == [], f"mobileLayout ids = {mobile_ids}")

        # ==================================================================
        section("回归 6: 移动端清空布局 → 桌面端 widgets 不应被清空")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        save_layout_desktop([layout_a, layout_b], [widget_a, widget_b])
        save_layout_mobile([mob_a, mob_b], [widget_a, widget_b])

        # 移动端清空布局（带 mobile: true）
        api("DELETE", f"/api/reports/panels/{panel_id}/layout", {"mobile": True})

        p = get_panel()
        desktop_ids = [n.get("id") for n in p.get("layout", [])]
        mobile_ids = [n.get("id") for n in p.get("mobileLayout", [])]
        widget_ids = [w.get("id") for w in p.get("widgets", [])]

        check("移动端清空后：mobileLayout 为空", mobile_ids == [], f"实际 {mobile_ids}")
        check("移动端清空后：桌面 layout 仍在（A, B）", desktop_ids == ["w_a", "w_b"], f"实际 {desktop_ids}")
        check("移动端清空后：widgets 仍在（A, B）", widget_ids == ["w_a", "w_b"], f"实际 {widget_ids}")

        # ==================================================================
        section("回归 7: 三处数组的 id 集合必须一致（核心不变式）")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        widget_c = make_widget("w_c", title="组件C")
        layout_c = make_layout_entry("w_c", x=0, y=1, title="组件C")
        save_layout_desktop([layout_a, layout_b, layout_c], [widget_a, widget_b, widget_c])

        mob_c = {"id": "w_c", "x": 0, "y": 2, "w": 1, "h": 2, "widgetType": "kpi_card", "title": "组件C", "metric": "net_worth"}
        save_layout_mobile([mob_a, mob_b, mob_c], [widget_a, widget_b, widget_c])

        # 桌面端删除 B
        save_layout_desktop([layout_a, layout_c], [widget_a, widget_c])

        p = get_panel()
        desktop_ids = set(n.get("id") for n in p.get("layout", []))
        mobile_ids = set(n.get("id") for n in p.get("mobileLayout", []))
        widget_ids = set(w.get("id") for w in p.get("widgets", []))

        check("删除后：桌面 layout = {A, C}", desktop_ids == {"w_a", "w_c"}, f"实际 {desktop_ids}")
        check("删除后：widgets = {A, C}", widget_ids == {"w_a", "w_c"}, f"实际 {widget_ids}")
        check("修复后：三处 id 集合一致（核心不变式成立）",
              desktop_ids == mobile_ids == widget_ids,
              f"layout={desktop_ids} mobile={mobile_ids} widgets={widget_ids}")
        check("不变式：layout ids == mobileLayout ids == widget ids",
              desktop_ids == mobile_ids == widget_ids,
              f"layout={desktop_ids} mobile={mobile_ids} widgets={widget_ids}")

        # ==================================================================
        section("回归 8: 连续操作 — 桌面添加→移动删除→刷新→检查")
        # ==================================================================
        api("DELETE", f"/api/reports/panels/{panel_id}/layout")

        save_layout_desktop([layout_a], [widget_a])
        save_layout_mobile([mob_a], [widget_a])
        save_layout_desktop([layout_a, layout_b], [widget_a, widget_b])
        # 移动端删除 A
        save_layout_mobile([mob_b], [widget_b])

        p = get_panel()
        desktop_ids = [n.get("id") for n in p.get("layout", [])]
        mobile_ids = [n.get("id") for n in p.get("mobileLayout", [])]
        widget_ids = [w.get("id") for w in p.get("widgets", [])]

        check("连续操作后：widgets = {B}", widget_ids == ["w_b"], f"实际 {widget_ids}")
        check("连续操作后：mobileLayout = {B}", mobile_ids == ["w_b"], f"实际 {mobile_ids}")
        check("修复后：桌面 layout 不再残留 A（移动端删的也同步到桌面）",
              "w_a" not in desktop_ids, f"layout ids = {desktop_ids}")
        check("连续操作后：桌面 layout 应该 = {B}（但残留了 A）",
              desktop_ids == ["w_b"], f"layout ids = {desktop_ids}")
        return summary(style="sum", head="测试")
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
