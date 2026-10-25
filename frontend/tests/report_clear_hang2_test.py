#!/usr/bin/env python3
"""端到端复现 v2：完整用户场景（热力图 + 柱状图 + 预览切换 + 清空 + 刷新）。

捕获：网络请求时间线（风暴/挂起）、控制台异常、页面响应性。
用真实 confirm 对话框（CDP Page.javascriptDialogOpening 自动接受）。
"""
from __future__ import annotations

import json, os, pathlib, socket, subprocess, sys, tempfile, time
import urllib.request, urllib.error

BACKEND_DIR = pathlib.Path("/code/项目/LedgerArk/backend")
FRONTEND_DIR = pathlib.Path("/code/项目/LedgerArk/frontend")
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"
CHROME = "/usr/bin/chromium"
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
PASS, FAIL = [], []

def check(label, ok, detail=""):
    if ok:
        PASS.append(label); print(f"  ✅ {label}")
    else:
        FAIL.append((label, detail)); print(f"  ❌ {label}")
        if detail: print(f"     {detail}")

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-hang2-"))
bport = _free_port()
BASE = f"http://127.0.0.1:{bport}"
out = []
for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
    if line.startswith("    path: ../data/ledger.db"):
        out.append(f"    path: {(TMP / 'test.db').as_posix()}")
    elif line == "  port: 8000":
        out.append(f"  port: {bport}")
    else: out.append(line)
cfg = TMP / "config.yaml"; cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
env = os.environ.copy(); env["LEDGER_CONFIG_PATH"] = str(cfg)
for key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"): env.pop(key, None)
blog = (TMP / "backend.log").open("w", encoding="utf-8")
bproc = subprocess.Popen(["python3", "run.py"], cwd=str(BACKEND_DIR), env=env,
                         stdout=blog, stderr=subprocess.STDOUT)
deadline = time.time() + 90
while time.time() < deadline:
    if bproc.poll() is not None: print("后端启动失败"); sys.exit(1)
    try:
        with _OPENER.open(BASE + "/api/health", timeout=3) as r:
            if r.status == 200: break
    except: time.sleep(0.5)
else: print("后端没起来"); sys.exit(1)
print(f"后端：{BASE}")

import uuid
_user = f"hng2_{uuid.uuid4().hex[:6]}"
def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token: headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        resp = _OPENER.open(req, timeout=15); raw = resp.read()
        try: return resp.status, json.loads(raw)
        except: return resp.status, raw.decode(errors="replace")
    except urllib.error.HTTPError as e: return e.code, e.read().decode(errors="replace")
    except Exception as e: return 0, str(e)

call("POST", "/api/auth/register", {"username": _user, "password": "test12345"})
st, resp = call("POST", "/api/auth/login", {"username": _user, "password": "test12345"})
TOKEN = (resp or {}).get("token")

# Seed: 热力图 + 柱状图（用户场景：两种组件都在）
widgets_seeded = []
for wid, wtype, extra, title in [
    ("w_heat", "calendar_heatmap", {"data_source": "daily_income_expense"}, "收支日历图"),
    ("w_bar", "bar_chart", {"data_source": "monthly_income_expense"}, "收支对比柱状图"),
]:
    st, wresp = call("POST", "/api/reports/widget_data", {
        "widget": {"widgetType": wtype, "title": title, "time_range": "6m", **extra}
    }, TOKEN)
    fw = (wresp or {}).get("widget", {}); fw["id"] = wid; fw["widgetType"] = wtype
    widgets_seeded.append(fw)

layout_seeded = []
for i, fw in enumerate(widgets_seeded):
    layout_seeded.append({"id": fw["id"], "x": 0, "y": i * 3, "w": 6, "h": 3,
                          "widgetType": fw["widgetType"], "title": fw.get("title"),
                          **({"data_source": fw.get("data_source")} if fw.get("data_source") else {}),
                          "time_range": "6m", "data": fw.get("data")})
call("PUT", "/api/reports/panels/default/layout",
     {"layout": layout_seeded, "widgets": widgets_seeded, "mobile": False}, TOKEN)
print(f"seeded {len(widgets_seeded)} widgets (heatmap + bar)")

# 🚨 注入「翻倍 bug」存量脏库：API 的保存路径已有去重，必须从库侧直接写。
# 用户报告的卡死正是这种形态 —— 修复前的库已被污染，而读取路径没有自愈。
POLLUTED_COUNT = 600
inject = subprocess.run(
    ["python3", str(pathlib.Path(__file__).resolve().parents[2] / "backend" / "tests" / "_inject_panel_pollution.py"), BASE, TOKEN, str(POLLUTED_COUNT), str(TMP / "test.db")],
    capture_output=True, text=True, timeout=30)
print(inject.stdout.strip() or inject.stderr.strip()[:300])

# 注入后立即用 API 验证后端是否看得到污染（区分「注入没生效」vs「前端渲染问题」）
st, pcheck = call("GET", "/api/reports", None, TOKEN)
pc = (pcheck or {}).get("panels", [{}])[0]
print(f"注入后 API 视角: layout={len(pc.get('layout') or [])}, mobileLayout={len(pc.get('mobileLayout') or [])}, widgets={len(pc.get('widgets') or [])}")

cport = _free_port()
cargs = [CHROME, "--headless=new", f"--remote-debugging-port={cport}",
         f"--user-data-dir={TMP / 'chrome'}", "--no-first-run", "--disable-gpu",
         "--no-sandbox", "--window-size=1400,900", "about:blank"]
clog = (TMP / "chrome.log").open("w", encoding="utf-8")
cproc = subprocess.Popen(cargs, stdout=clog, stderr=subprocess.STDOUT, cwd=str(TMP))
deadline = time.time() + 30
while time.time() < deadline:
    try:
        with _OPENER.open(f"http://127.0.0.1:{cport}/json/version", timeout=2) as r:
            if r.status == 200: break
    except: time.sleep(0.3)
else: print("Chrome 没起来"); sys.exit(1)

import asyncio
async def main():
    import websockets
    with _OPENER.open(f"http://127.0.0.1:{cport}/json/list", timeout=3) as r:
        targets = json.loads(r.read())
    page = next(t for t in targets if t["type"] == "page")
    ws_url = page["webSocketDebuggerUrl"]

    async with websockets.connect(ws_url, max_size=50 * 1024 * 1024) as ws:
        _id = 0
        events = []          # network + console timeline
        dialog_seen = []

        async def pump_until(pred, timeout=15):
            """接收事件直到 pred(msg) 为真或超时；返回触发的 msg 或 None"""
            t0 = time.time()
            while time.time() - t0 < timeout:
                try:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=max(0.5, timeout - (time.time()-t0))))
                except asyncio.TimeoutError:
                    return None
                _handle_event(msg)
                if pred(msg): return msg
            return None

        def _handle_event(msg):
            m = msg.get("method", "")
            if m == "Network.requestWillBeSent":
                p = msg["params"]
                events.append(("req", time.time(), p.get("request", {}).get("method"), p.get("request", {}).get("url", "")[:110]))
            elif m == "Network.loadingFailed":
                p = msg["params"]
                events.append(("fail", time.time(), p.get("errorText", ""), p.get("requestId", "")))
            elif m == "Runtime.consoleAPICalled":
                p = msg["params"]
                txt = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:150]
                events.append(("console", time.time(), p.get("type", ""), txt))
            elif m == "Runtime.exceptionThrown":
                p = msg["params"]
                d = p.get("exceptionDetails", {})
                events.append(("EXC", time.time(), d.get("text", ""), str(d.get("exception", {}).get("description", ""))[:200]))
            elif m == "Page.javascriptDialogOpening":
                dialog_seen.append(msg["params"].get("message", ""))
                events.append(("dialog", time.time(), "confirm", msg["params"].get("message", "")[:80]))

        async def cmd(method, params=None):
            nonlocal _id
            _id += 1
            await ws.send(json.dumps({"id": _id, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
                _handle_event(msg)
                if msg.get("id") == _id: return msg

        async def eval_js(expr, timeout=8):
            r = await cmd("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("result", {}).get("value")

        await cmd("Runtime.enable")
        await cmd("Network.enable")
        await cmd("Page.enable")

        # ---- boot with token ----
        await cmd("Page.navigate", {"url": f"{BASE}/favicon.ico"})
        await asyncio.sleep(0.5)
        await cmd("Runtime.evaluate", {"expression": f"localStorage.clear(); localStorage.setItem('ledger_token', {json.dumps(TOKEN)}); 'ok'"})
        nav = await cmd("Page.navigate", {"url": f"{BASE}/"})
        await asyncio.sleep(4)
        await cmd("Runtime.evaluate", {"expression": "location.hash = '#/reports_default'; 'ok'"})
        await asyncio.sleep(2.5)

        items = await eval_js("document.querySelectorAll('#reports-grid .grid-stack-item').length")
        print(f"面板组件数: {items}（污染库 600 份重复 → 自愈后应为 1 个唯一组件）")
        check("污染数据被读取路径自愈（600 份重复 → 1 个组件，页面不卡死）", items == 1,
              f"items={items} —— 期望 1（注入数据只含唯一 id w_bar_001）")

        # ---- 用户操作 1: 切手机预览再退出来（用户之前触发过 bug 的路径）----
        await eval_js("document.querySelector('[data-act=\"toggle-mobile-preview\"]').click(); 'ok'")
        await asyncio.sleep(1.5)
        await eval_js("document.querySelector('[data-act=\"toggle-mobile-preview\"]').click(); 'ok'")
        await asyncio.sleep(1.5)
        items = await eval_js("document.querySelectorAll('#reports-grid .grid-stack-item').length")
        print(f"预览来回切换后组件数: {items}")
        check("预览来回切换后组件数仍为 1（不翻倍）", items == 1, f"items={items}")

        # ---- 用户操作 2: 点「清空面板」（真实 confirm —— CDP 自动接受） ----
        # ⚠️ confirm() 是原生模态：JS 线程会阻塞在对话框上，Runtime.evaluate 的
        # 响应要等对话框处理完才回来。所以这里**只发不收**，先泵对话框事件。
        events.clear()
        dialog_seen.clear()
        _id += 1
        click_id = _id
        await ws.send(json.dumps({
            "id": click_id,
            "method": "Runtime.evaluate",
            "params": {"expression": "document.querySelector('[data-act=\"clear-panel\"]').click(); 'clicked'", "returnByValue": True},
        }))

        # 泵事件：等 confirm 对话框出现（同时收集网络/异常事件）
        dlg = await pump_until(lambda m: m.get("method") == "Page.javascriptDialogOpening", timeout=8)
        if dlg:
            print("confirm 对话框出现:", (dlg["params"].get("message") or "")[:60])
            await cmd("Page.handleJavaScriptDialog", {"accept": True})
            print("已接受")
        else:
            print("⚠️ 8 秒内没看到 confirm 对话框 —— JS 可能卡在别处")

        # 等 3 秒让异步 handler 走完
        await asyncio.sleep(3)

        # 响应性检查
        try:
            v = await eval_js("3+3", timeout=5)
            check("清空后页面可响应", v == 6, f"v={v}")
        except asyncio.TimeoutError:
            check("清空后页面可响应", False, "JS 求值 5 秒超时 —— 页面卡死！")

        items = await eval_js("document.querySelectorAll('#reports-grid .grid-stack-item').length")
        print(f"清空后组件数: {items}")
        check("清空后网格为空", items == 0, f"items={items}")

        # 检查请求风暴：统计 reports 相关请求数
        reports_reqs = [e for e in events if e[0] == "req" and "/api/reports" in e[3]]
        print(f"清空操作触发的 /api/reports 请求数: {len(reports_reqs)}")
        for e in reports_reqs[:10]:
            print(f"    {e[2]:7s} {e[3]}")
        check("清空没有触发请求风暴（< 8 个请求）", len(reports_reqs) < 8, f"{len(reports_reqs)} 个请求")

        # ---- 验证后端最终状态（复活竞态检查）----
        st, p = call("GET", "/api/reports", None, TOKEN)
        panel = (p or {}).get("panels", [{}])[0]
        desk_n = len(panel.get("layout") or [])
        mob_n = len(panel.get("mobileLayout") or [])
        wid_n = len(panel.get("widgets") or [])
        print(f"清空后 DB 状态: layout={desk_n}, mobileLayout={mob_n}, widgets={wid_n}")
        check("清空后 DB 三处皆空（无复活竞态）", desk_n == 0 and mob_n == 0 and wid_n == 0,
              f"layout={desk_n} mobile={mob_n} widgets={wid_n}")

        # ---- 用户操作 3: 刷新页面（用户报告转圈的地方） ----
        events.clear()
        t0 = time.time()
        # ⚠️ 用 Page.reload 强制真实重载（= 用户按 F5）。
        # Page.navigate 到相同 hash URL 是同文档导航，页面不会重载 ——
        # 之前测出的「0 请求 / 0.5s 就绪」都是这个假象。
        nav = await cmd("Page.reload", {"ignoreCache": True})
        # 不等 loadEventFired（可能不来）：轮询「应用就绪」信号
        # （#reports-grid 出现 + title 变化 + nav 渲染）
        ready_at = None
        for i in range(40):  # 最多 20 秒
            await asyncio.sleep(0.5)
            try:
                v = await eval_js("!!document.querySelector('#reports-grid') && document.querySelectorAll('#nav li, #nav a, .nav-item').length > 0", timeout=3)
                if v:
                    ready_at = time.time() - t0
                    break
            except asyncio.TimeoutError:
                # JS 还卡着 —— 继续等
                pass
        ready_dt = ready_at if ready_at is not None else -1
        print(f"刷新后应用就绪耗时: {ready_dt:.2f}s")

        # 打印刷新阶段的请求时间线（前 15 条）
        reqs = [e for e in events if e[0] == "req"]
        print(f"刷新阶段请求数: {len(reqs)}")
        for e in reqs[:15]:
            print(f"    +{e[1]-t0:6.2f}s {e[2]:7s} {e[3][:100]}")
        # 各请求间隔分析：有没有「最后一个请求之后长时间无动静」的挂起形态
        if reqs:
            last_req_t = max(e[1] for e in reqs)
            print(f"    最后一个请求在 +{last_req_t-t0:.2f}s")
        state_reqs = [e for e in events if e[0] == "req" and "/api/state" in e[3]]

        try:
            v = await eval_js("4+4", timeout=8)
            check(f"刷新后页面可响应（就绪 {ready_dt:.1f}s）", v == 8, f"v={v}")
        except asyncio.TimeoutError:
            check("刷新后页面可响应", False, "刷新后 JS 求值 8 秒超时 —— 转圈卡死复现！")

        items = await eval_js("document.querySelectorAll('#reports-grid .grid-stack-item').length")
        has_grid = await eval_js("!!document.querySelector('#reports-grid')")
        title = await eval_js("document.title")
        print(f"刷新后: hasGrid={has_grid}, items={items}, title={title}")
        check("刷新后面板正常渲染", bool(has_grid) and items == 0, f"hasGrid={has_grid} items={items}")

        # ---- 打印时间线里所有异常 ----
        excs = [e for e in events if e[0] in ("EXC", "fail")]
        console_errors = [e for e in events if e[0] == "console" and e[2] == "error"]
        print(f"\n刷新阶段异常: {len(excs)}, console.error: {len(console_errors)}")
        for e in (excs + console_errors)[:8]:
            print(f"    [{e[0]}] {e[2]} | {e[3][:140]}")

asyncio.run(main())

cproc.terminate()
try: cproc.wait(timeout=5)
except: cproc.kill()
bproc.terminate()
try: bproc.wait(timeout=5)
except: bproc.kill()
import shutil; shutil.rmtree(TMP, ignore_errors=True)

print(f"\n汇总：{len(PASS)} 通过 / {len(FAIL)} 失败")
for label, detail in FAIL:
    print(f"  ❌ {label}: {detail}")
sys.exit(1 if FAIL else 0)
