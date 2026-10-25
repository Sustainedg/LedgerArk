#!/usr/bin/env python3
"""报表中心专项：热力图 + 模式切换翻倍 + 重复 id 去重。

钉三个场景：
  场景 1: 添加热力图（calendar_heatmap）后所有端到端操作不 500
  场景 2: 桌面添加柱状图 → 手机保存 → 桌面再保存 → 三处 id 无重复
  场景 3: 库里已有重复 id 脏数据时，一次保存把去重修复
"""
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
        resp = _OPENER.open(req, timeout=15)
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
TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-heat-test-"))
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
        print("后端启动失败"); print((TMP / "backend.log").read_text()[-2000:]); sys.exit(1)
    try:
        with _OPENER.open(BASE + "/api/health", timeout=3) as resp:
            if resp.status == 200: break
    except: time.sleep(0.5)
else:
    print("后端没起来"); sys.exit(1)
print(f"临时后端：{BASE}")

# ---- 账号 ----
import uuid
_user = f"heat_{uuid.uuid4().hex[:6]}"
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

st, resp = api("GET", "/api/reports", expect=200)
panel_id = resp["panels"][0]["id"]

def get_panel():
    st, resp = api("GET", "/api/reports", expect=200)
    return resp["panels"][0]

def ids_of(arr):
    return [n.get("id") for n in (arr or []) if isinstance(n, dict)]

def dup_count(ids):
    return len(ids) - len(set(ids))

# ==================================================================
section("场景 1: 热力图全链路（添加 → 保存 → 读取 → 清空）")
# ==================================================================
api("DELETE", f"/api/reports/panels/{panel_id}/layout")

# 取热力图数据
st, wresp = api("POST", "/api/reports/widget_data", {
    "widget": {"widgetType": "calendar_heatmap", "title": "收支日历图",
               "data_source": "daily_income_expense", "time_range": "6m"}
})
check("widget_data(热力图) 返回 ok 且带 days 数据",
      st == 200 and wresp.get("ok") == True
      and isinstance((wresp.get("widget") or {}).get("data"), dict)
      and isinstance((wresp["widget"]["data"] or {}).get("days"), list),
      f"st={st} resp={str(wresp)[:150]}")

fw = wresp.get("widget", {})
fw["id"] = "w_heat_001"
fw["widgetType"] = "calendar_heatmap"

# 桌面保存
st, r = api("PUT", f"/api/reports/panels/{panel_id}/layout", {
    "layout": [{"id": "w_heat_001", "x": 0, "y": 0, "w": 8, "h": 4,
                "widgetType": "calendar_heatmap", "title": "收支日历图",
                "data_source": "daily_income_expense", "time_range": "6m",
                "data": fw.get("data")}],
    "widgets": [fw],
    "mobile": False,
}, expect=200)
check("桌面保存含热力图：200", st == 200, f"st={st}")

# 手机保存（模拟用户点「手机预览」后的一次保存）
st, r = api("PUT", f"/api/reports/panels/{panel_id}/layout", {
    "layout": [{"id": "w_heat_001", "x": 0, "y": 0, "w": 1, "h": 4,
                "widgetType": "calendar_heatmap", "title": "收支日历图",
                "data_source": "daily_income_expense", "time_range": "6m",
                "data": fw.get("data")}],
    "widgets": [fw],
    "mobile": True,
}, expect=200)
check("手机保存含热力图：200（不 500 —— destroy 错误在前端，这里钉后端不炸）", st == 200, f"st={st}")

p = get_panel()
mob_entry = next((n for n in p.get("mobileLayout", []) if n.get("id") == "w_heat_001"), None)
check("刷新后 mobileLayout 有热力图条目且带完整 days 数据",
      mob_entry is not None and isinstance(mob_entry.get("data"), dict)
      and isinstance((mob_entry.get("data") or {}).get("days"), list)
      and len((mob_entry.get("data") or {}).get("days", [])) > 0,
      f"entry keys = {list((mob_entry or {}).keys())}")

# ==================================================================
section("场景 2: 桌面添加 → 手机保存 → 桌面再保存（切换预览的完整 API 序列）")
# ==================================================================
api("DELETE", f"/api/reports/panels/{panel_id}/layout")

# 桌面添加柱状图
st, wresp = api("POST", "/api/reports/widget_data", {
    "widget": {"widgetType": "bar_chart", "title": "收支对比柱状图",
               "data_source": "monthly_income_expense", "time_range": "6m"}
})
fw_bar = wresp.get("widget", {})
fw_bar["id"] = "w_bar_001"
fw_bar["widgetType"] = "bar_chart"

desk_layout = [{"id": "w_bar_001", "x": 0, "y": 0, "w": 6, "h": 3,
                "widgetType": "bar_chart", "title": "收支对比柱状图",
                "data_source": "monthly_income_expense", "time_range": "6m",
                "data": fw_bar.get("data", [])}]

api("PUT", f"/api/reports/panels/{panel_id}/layout",
    {"layout": desk_layout, "widgets": [fw_bar], "mobile": False}, expect=200)

# 模拟用户连续 3 次切换预览（每次切换 setPanelMode → collectCurrentLayout → 保存）
for i in range(3):
    # 切到手机（保存 mobileLayout）
    mob_layout = [{"id": "w_bar_001", "x": 0, "y": 0, "w": 1, "h": 3,
                   "widgetType": "bar_chart", "title": "收支对比柱状图",
                   "data_source": "monthly_income_expense", "time_range": "6m",
                   "data": fw_bar.get("data", [])}]
    api("PUT", f"/api/reports/panels/{panel_id}/layout",
        {"layout": mob_layout, "widgets": [fw_bar], "mobile": True}, expect=200)
    # 切回桌面（保存 layout）
    api("PUT", f"/api/reports/panels/{panel_id}/layout",
        {"layout": desk_layout, "widgets": [fw_bar], "mobile": False}, expect=200)

p = get_panel()
desk_ids = ids_of(p.get("layout"))
mob_ids = ids_of(p.get("mobileLayout"))
wid_ids = ids_of(p.get("widgets"))

check(f"3 次切换后桌面 layout 无重复（实际 {desk_ids}）", dup_count(desk_ids) == 0, f"{desk_ids}")
check(f"3 次切换后 mobileLayout 无重复（实际 {mob_ids}）", dup_count(mob_ids) == 0, f"{mob_ids}")
check(f"3 次切换后 widgets 无重复（实际 {wid_ids}）", dup_count(wid_ids) == 0, f"{wid_ids}")
check("三处 id 集合一致", set(desk_ids) == set(mob_ids) == set(wid_ids),
      f"layout={desk_ids} mobile={mob_ids} widgets={wid_ids}")
check("组件数恒为 1（没有翻倍）",
      len(desk_ids) == 1 and len(mob_ids) == 1 and len(wid_ids) == 1,
      f"desk={len(desk_ids)} mob={len(mob_ids)} wid={len(wid_ids)}")

# ==================================================================
section("场景 3: 库里已有重复 id 脏数据 → 一次保存修复（存量自愈）")
# ==================================================================
# 直接写入脏数据：同 id 两份（模拟老 bug 期间落库的数据）
api("DELETE", f"/api/reports/panels/{panel_id}/layout")

dirty_desk = [
    {"id": "w_dup", "x": 0, "y": 0, "w": 6, "h": 3, "widgetType": "bar_chart",
     "title": "柱状图", "data_source": "monthly_income_expense", "time_range": "6m",
     "data": fw_bar.get("data", [])},
    {"id": "w_dup", "x": 0, "y": 3, "w": 6, "h": 3, "widgetType": "bar_chart",
     "title": "柱状图(重复)", "data_source": "monthly_income_expense", "time_range": "6m",
     "data": []},  # 这份缺 data —— 空白组件
]
dirty_mob = [
    {"id": "w_dup", "x": 0, "y": 0, "w": 1, "h": 3, "widgetType": "bar_chart",
     "title": "柱状图", "data_source": "monthly_income_expense", "time_range": "6m",
     "data": fw_bar.get("data", [])},
    {"id": "w_dup", "x": 0, "y": 3, "w": 1, "h": 3, "widgetType": "bar_chart",
     "title": "柱状图(重复)", "data_source": "monthly_income_expense", "time_range": "6m",
     "data": []},
]
dirty_widgets = [
    {"id": "w_dup", "widgetType": "bar_chart", "title": "柱状图",
     "data_source": "monthly_income_expense", "time_range": "6m",
     "data": fw_bar.get("data", [])},
]

# 先用不带重复 widgets 的方式写入脏 layout（直接 PUT 会走去重，先看看 get 前的形态）
# PUT 桌面：layout 有 2 份 w_dup，widgets 只有 1 份
api("PUT", f"/api/reports/panels/{panel_id}/layout",
    {"layout": dirty_desk, "widgets": dirty_widgets, "mobile": False}, expect=200)

p = get_panel()
desk_ids = ids_of(p.get("layout"))
check("脏数据写入后被去重（layout 里 w_dup 只剩 1 份）",
      dup_count(desk_ids) == 0 and desk_ids == ["w_dup"], f"{desk_ids}")

# 再写手机侧脏数据
api("PUT", f"/api/reports/panels/{panel_id}/layout",
    {"layout": dirty_mob, "widgets": dirty_widgets, "mobile": True}, expect=200)
p = get_panel()
mob_ids = ids_of(p.get("mobileLayout"))
check("手机侧脏数据同样被去重", dup_count(mob_ids) == 0 and mob_ids == ["w_dup"], f"{mob_ids}")

# 去重保留的条目必须带 data（保留的是最后一份还是第一份不重要，重要的是有数据）
entry = next((n for n in p.get("mobileLayout", []) if n.get("id") == "w_dup"), None)
check("去重后条目带完整 data（渲染不空白）",
      entry is not None and isinstance(entry.get("data"), list) and len(entry.get("data", [])) > 0,
      f"entry = {str(entry)[:120]}")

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
