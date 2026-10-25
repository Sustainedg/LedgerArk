#!/usr/bin/env python3
"""直接往 ledger_settings.module_settings 注入被「翻倍 bug」污染的面板数据。

绕过 API（保存路径已加去重，必须从库侧写才能模拟用户的存量脏库）。
"""
import json, os, pathlib, sqlite3, sys, tempfile, urllib.request

BASE = sys.argv[1]
TOKEN = sys.argv[2]
COUNT = int(sys.argv[3]) if len(sys.argv) > 3 else 500
DB = sys.argv[4]

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 1. 取一份真实 widget data（带完整 data 字段）
req = urllib.request.Request(
    BASE + "/api/reports/widget_data",
    data=json.dumps({"widget": {"widgetType": "bar_chart", "title": "收支对比柱状图",
                                 "data_source": "monthly_income_expense", "time_range": "6m"}}).encode(),
    headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"},
    method="POST")
resp = _OPENER.open(req, timeout=15)
fw = json.loads(resp.read())["widget"]
fw["id"] = "w_bar_001"; fw["widgetType"] = "bar_chart"

# 2. 造污染面板：COUNT 份重复条目（翻倍 bug 的形态）
dup_layout = []
for i in range(COUNT):
    dup_layout.append({"id": "w_bar_001", "x": (i * 2) % 12, "y": (i // 6) * 3,
                       "w": 6, "h": 3, "widgetType": "bar_chart",
                       "title": "收支对比柱状图", "data_source": "monthly_income_expense",
                       "time_range": "6m", "data": fw.get("data", [])})
dup_mob = [{"id": "w_bar_001", "x": 0, "y": i, "w": 1, "h": 3,
            "widgetType": "bar_chart", "title": "收支对比柱状图",
            "data_source": "monthly_income_expense", "time_range": "6m",
            "data": fw.get("data", [])} for i in range(COUNT)]

panel = {
    "id": "default", "name": "分析报表", "icon": "dashboard",
    "layout": dup_layout, "mobileLayout": dup_mob,
    "widgets": [fw], "globalTimeRange": "6m",
}

# 3. 直接写库
con = sqlite3.connect(DB)
cur = con.cursor()
# 找当前账本的 ledger_settings 行
rows = cur.execute("SELECT id, module_settings FROM ledger_settings LIMIT 5").fetchall()
target = None
for rid, ms in rows:
    if ms:
        try:
            data = json.loads(ms)
        except Exception:
            continue
        if "reports_panels" in data:
            target = (rid, data)
            break
if target is None:
    # 没有行就取第一行 / 建行 —— 测试库是新建的，走 GET 一遍后应有行
    if rows:
        target = (rows[0][0], json.loads(rows[0][1]) if rows[0][1] else {})
    else:
        # 没有任何行：造一行（user_id/ledger_id 随便填非空以过 NOT NULL）
        cur.execute("INSERT INTO ledger_settings (id, ledger_id) VALUES ('ls_test', 'lg_test')")
        target = ("ls_test", {})

rid, data = target
data["reports_panels"] = [panel]
cur.execute("UPDATE ledger_settings SET module_settings = ? WHERE id = ?",
            (json.dumps(data), rid))
con.commit()

# 验证
ms = cur.execute("SELECT module_settings FROM ledger_settings WHERE id = ?", (rid,)).fetchone()[0]
panels = json.loads(ms)["reports_panels"]
n_layout = len(panels[0]["layout"])
n_mob = len(panels[0]["mobileLayout"])
con.close()
print(f"注入完成: layout={n_layout} 条, mobileLayout={n_mob} 条 (重复 id w_bar_001)")
