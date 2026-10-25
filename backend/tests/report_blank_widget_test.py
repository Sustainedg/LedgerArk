#!/usr/bin/env python3
"""报表中心：桌面端添加柱状图后，移动端预览不应出现空白组件。"""
from __future__ import annotations

import json, os, pathlib, socket, subprocess, sys, tempfile, time
import urllib.request, urllib.error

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

# Start backend
TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-blank-test-"))
port = _free_port()
BASE = f"http://127.0.0.1:{port}"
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
proc = subprocess.Popen(["python3", "run.py"], cwd=str(BACKEND_DIR), env=env,
                        stdout=log, stderr=subprocess.STDOUT)
deadline = time.time() + 90
while time.time() < deadline:
    if proc.poll() is not None:
        print("后端启动失败"); sys.exit(1)
    try:
        with _OPENER.open(BASE + "/api/health", timeout=3) as resp:
            if resp.status == 200: break
    except: time.sleep(0.5)
else:
    print("后端没起来"); sys.exit(1)
print(f"临时后端：{BASE}")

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

# ==================================================================
print(f"\n{'='*70}")
print(f"  汇总：{len(PASS)} 通过 / {len(FAIL)} 失败")
print(f"{'='*70}")
if FAIL:
    print("\n失败：")
    for label, detail in FAIL:
        print(f"  ❌ {label}: {detail}")

proc.terminate()
try: proc.wait(timeout=10)
except: proc.kill()
import shutil; shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
