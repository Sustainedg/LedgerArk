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
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error

BACKEND_DIR = pathlib.Path("/code/项目/LedgerArk/backend")
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
PASS, FAIL = [], []

def check(label, ok, detail=""):
    if ok:
        PASS.append(label)
        print(f"  ✅ {label}")
    else:
        FAIL.append((label, detail))
        print(f"  ❌ {label}")
        if detail:
            print(f"     {detail}")

def section(title):
    print(f"\n{'='*70}")
    print(f"  {title}")
    print(f"{'='*70}")

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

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

# ---- 启动临时后端 ----
TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-report-test-"))
port = _free_port()
BASE = f"http://127.0.0.1:{port}"

# 写配置
out = []
for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
    if line.startswith("    path: ../data/ledger.db"):
        out.append(f"    path: {(TMP / 'test.db').as_posix()}")
    elif line == "  port: 8000":
        out.append(f"  port: {port}")
    else:
        out.append(line)
cfg = TMP / "config.yaml"
cfg.write_text("\n".join(out) + "\n", encoding="utf-8")

env = os.environ.copy()
env["LEDGER_CONFIG_PATH"] = str(cfg)
for key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
    env.pop(key, None)

log = (TMP / "backend.log").open("w", encoding="utf-8")
proc = subprocess.Popen(
    ["python3", "run.py"], cwd=str(BACKEND_DIR), env=env,
    stdout=log, stderr=subprocess.STDOUT,
)

deadline = time.time() + 90
while time.time() < deadline:
    if proc.poll() is not None:
        print("后端启动失败：")
        print((TMP / "backend.log").read_text(encoding="utf-8")[-3000:])
        sys.exit(1)
    try:
        with _OPENER.open(BASE + "/api/health", timeout=3) as resp:
            if resp.status == 200:
                break
    except Exception:
        time.sleep(0.5)
else:
    print("后端 90 秒内没起来")
    sys.exit(1)

print(f"临时后端已启动：{BASE}")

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

# ==================================================================
# 汇总
# ==================================================================
print(f"\n{'='*70}")
print(f"  测试汇总：{len(PASS)} 通过 / {len(FAIL)} 失败")
print(f"{'='*70}")
if FAIL:
    print("\n失败的断言：")
    for label, detail in FAIL:
        print(f"  ❌ {label}")
        if detail:
            print(f"     {detail}")

# 清理
proc.terminate()
try:
    proc.wait(timeout=10)
except:
    proc.kill()

import shutil
shutil.rmtree(TMP, ignore_errors=True)

sys.exit(1 if FAIL else 0)
