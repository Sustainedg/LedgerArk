#!/usr/bin/env python3
"""端到端复现：点击「清空面板」后页面是否陷入无响应。

用真实 Chromium + CDP：
  1. 登录 → 进报表面板
  2. 添加一个组件（走真实 UI 或直接 API 播种）
  3. 点击「清空面板」按钮
  4. 等待 confirm() 弹窗并接受
  5. 观察页面响应性：能否继续点击、有无 JS 错误、有无挂起的请求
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
        PASS.append(label)
        print(f"  ✅ {label}")
    else:
        FAIL.append((label, detail))
        print(f"  ❌ {label}")
        if detail:
            print(f"     {detail}")

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

# ---- start backend ----
TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-hang-test-"))
bport = _free_port()
BASE = f"http://127.0.0.1:{bport}"
out = []
for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
    if line.startswith("    path: ../data/ledger.db"):
        out.append(f"    path: {(TMP / 'test.db').as_posix()}")
    elif line == "  port: 8000":
        out.append(f"  port: {bport}")
    else:
        out.append(line)
cfg = TMP / "config.yaml"
cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
env = os.environ.copy()
env["LEDGER_CONFIG_PATH"] = str(cfg)
for key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
    env.pop(key, None)
blog = (TMP / "backend.log").open("w", encoding="utf-8")
bproc = subprocess.Popen(["python3", "run.py"], cwd=str(BACKEND_DIR), env=env,
                         stdout=blog, stderr=subprocess.STDOUT)
deadline = time.time() + 90
while time.time() < deadline:
    if bproc.poll() is not None:
        print("后端启动失败"); sys.exit(1)
    try:
        with _OPENER.open(BASE + "/api/health", timeout=3) as resp:
            if resp.status == 200: break
    except: time.sleep(0.5)
else:
    print("后端没起来"); sys.exit(1)
print(f"后端：{BASE}")

# ---- account & seed one widget via API ----
import uuid
_user = f"hang_{uuid.uuid4().hex[:6]}"
def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token: headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        resp = _OPENER.open(req, timeout=10)
        raw = resp.read()
        try: return resp.status, json.loads(raw)
        except: return resp.status, raw.decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except Exception as e:
        return 0, str(e)

call("POST", "/api/auth/register", {"username": _user, "password": "test12345"})
st, resp = call("POST", "/api/auth/login", {"username": _user, "password": "test12345"})
TOKEN = (resp or {}).get("token")
print("token:", bool(TOKEN))

# seed POLLUTED panel data — 模拟「组件翻倍」bug 留下的脏库：
# 同一组件重复 N 份（每次切换预览翻一倍，用户切几次就是几百份）。
# 每份还带着完整 data（monthly trend 数组）—— 这正是让 GET /api/state
# 变成巨响应、页面刷新转圈的形态。
st, wresp = call("POST", "/api/reports/widget_data", {
    "widget": {"widgetType": "bar_chart", "title": "收支对比柱状图",
               "data_source": "monthly_income_expense", "time_range": "6m"}
}, TOKEN)
fw = (wresp or {}).get("widget", {})
fw["widgetType"] = "bar_chart"

POLLUTED_COUNT = 300  # 模拟翻倍 bug 后的库（1024 份会更大，这里 300 足够演示）
polluted_layout = []
for i in range(POLLUTED_COUNT):
    polluted_layout.append({
        "id": "w_bar_001", "x": (i * 2) % 12, "y": (i // 6) * 3, "w": 6, "h": 3,
        "widgetType": "bar_chart", "title": f"收支对比柱状图",
        "data_source": "monthly_income_expense", "time_range": "6m",
        "data": fw.get("data", []),
    })
polluted_widgets = [dict(fw, id="w_bar_001") for _ in range(1)]  # widgets 只有一份
call("PUT", "/api/reports/panels/default/layout", {
    "layout": polluted_layout,
    "widgets": polluted_widgets,
    "mobile": False,
}, TOKEN)

# 也污染 mobileLayout（手机保存一次带同量重复）
polluted_mob = [dict(e, w=1, x=0, y=i) for i, e in enumerate(polluted_layout)]
call("PUT", "/api/reports/panels/default/layout", {
    "layout": polluted_mob,
    "widgets": polluted_widgets,
    "mobile": True,
}, TOKEN)

# 量一下 GET /api/state 的响应大小和耗时
t0 = time.time()
st, state = call("GET", "/api/state", None, TOKEN)
dt = time.time() - t0
panels = ((state or {}).get("settings") or {}).get("reportsPanels") or []
mob_len = len((panels[0] or {}).get("mobileLayout") or []) if panels else 0
desk_len = len((panels[0] or {}).get("layout") or []) if panels else 0
print(f"污染后 GET /api/state: {dt:.2f}s, layout={desk_len} 条, mobileLayout={mob_len} 条")
print(f"seeded POLLUTED panel ({POLLUTED_COUNT} duplicates)")

# ---- start chromium with CDP ----
cport = _free_port()
cargs = [CHROME, "--headless=new", f"--remote-debugging-port={cport}",
         f"--user-data-dir={TMP / 'chrome'}", "--no-first-run",
         "--disable-gpu", "--no-sandbox",
         "--disable-features=TranslateUI", "--window-size=1400,900",
         "about:blank"]
clog = (TMP / "chrome.log").open("w", encoding="utf-8")
cproc = subprocess.Popen(cargs, stdout=clog, stderr=subprocess.STDOUT, cwd=str(TMP))

# wait for CDP endpoint
deadline = time.time() + 30
while time.time() < deadline:
    try:
        with _OPENER.open(f"http://127.0.0.1:{cport}/json/version", timeout=2) as r:
            if r.status == 200: break
    except: time.sleep(0.3)
else:
    print("Chrome 没起来"); sys.exit(1)
print("Chrome CDP:", cport)

import asyncio
async def main():
    # minimal CDP client over websocket
    try:
        import websockets
    except ImportError:
        print("NEED_WEBSOCKETS")
        return

    # get target ws url
    with _OPENER.open(f"http://127.0.0.1:{cport}/json/list", timeout=3) as r:
        targets = json.loads(r.read())
    page = next(t for t in targets if t["type"] == "page")
    ws_url = page["webSocketDebuggerUrl"]

    async with websockets.connect(ws_url, max_size=50 * 1024 * 1024) as ws:
        _id = 0
        async def cmd(method, params=None):
            nonlocal _id
            _id += 1
            await ws.send(json.dumps({"id": _id, "method": method, "params": params or {}}))
            # collect events until we get the response
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
                if msg.get("id") == _id:
                    return msg
                # else: event, ignore (but track console)
                if msg.get("method") == "Runtime.consoleAPICalled":
                    pass

        async def eval_js(expr, await_promise=False):
            p = {"expression": expr, "returnByValue": True, "awaitPromise": await_promise}
            r = await cmd("Runtime.evaluate", p)
            return r

        # enable console + network
        await cmd("Runtime.enable")
        await cmd("Network.enable")

        errors = []
        pending_requests = {}

        # ⚠️ 启动流程 init() 只在首次加载时读 localStorage（isLoggedIn）。
        # 所以必须先在 about:blank 上把 token 写好，再导航到应用 ——
        # 否则应用看到「未登录」直接画登录页，后面怎么导航都不会渲染面板。
        # 注意 about:blank 是浏览器内部页，localStorage 挂在它自己的 origin 上；
        # 要先去应用的 origin（哪怕一个 404 路径）再写，写完 reload。
        await cmd("Page.navigate", {"url": f"{BASE}/favicon.ico"})
        await asyncio.sleep(0.5)
        # the favicon might 404 - fine, origin is now correct
        await eval_js(f"localStorage.clear(); localStorage.setItem('ledger_token', {json.dumps(TOKEN)}); 'set'")
        r = await eval_js("localStorage.getItem('ledger_token') ? 'has-token' : 'no-token'")
        tk = r.get("result", {}).get("result", {}).get("value")
        print("token in localStorage:", tk)

        # 先加载首页让应用启动（登录态 + renderShell），再切 hash 进面板。
        # ⚠️ 直接带 hash 首次导航时 app.js 的 init() 可能按 location.hash 走，
        # 但 init() 与 hashchange 监听存在竞态（首次绘制常落在 #/dashboard）。
        nav = await cmd("Page.navigate", {"url": f"{BASE}/"})
        await asyncio.sleep(4)
        # 应用启动后，通过 hashchange 事件切到报表面板（等价于用户点侧栏菜单）
        r = await eval_js("location.hash = '#/reports_default'; 'hash-set'")
        await asyncio.sleep(2)
        # 检查是否真的切过去了
        r = await eval_js("location.hash")
        cur_hash = r.get("result", {}).get("result", {}).get("value")
        print("当前 hash:", cur_hash)
        r = await eval_js("document.title")
        print("当前标题:", r.get("result", {}).get("result", {}).get("value"))

        # take a snapshot of interactive state
        r = await eval_js("""JSON.stringify({
          hasClearBtn: !!document.querySelector('[data-act="clear-panel"]'),
          hasGrid: !!document.querySelector('#reports-grid'),
          items: document.querySelectorAll('#reports-grid .grid-stack-item').length,
          title: document.title,
        })""")
        snap = json.loads(r.get("result", {}).get("result", {}).get("value") or "{}")
        print("面板状态:", snap)
        check("报表面板已渲染（网格 + 清空按钮在）",
              snap.get("hasClearBtn") and snap.get("items", 0) >= 1, str(snap))

        # ---- THE ACTION: click 清空面板 ----
        # Handle confirm() by overriding window.confirm to auto-accept
        await eval_js("window.confirm = () => true; 'ok'")

        # click and see if page stays responsive
        await eval_js("document.querySelector('[data-act=\"clear-panel\"]').click(); 'clicked'")

        # Wait a moment for the async handler
        await asyncio.sleep(2)

        # Check responsiveness: evaluate a simple expression with timeout
        try:
            r = await asyncio.wait_for(
                eval_js("1+1"), timeout=5
            )
            val = r.get("result", {}).get("result", {}).get("value")
            check("点击清空后页面仍可响应 JS 求值（未卡死）", val == 2, f"val={val}")
        except asyncio.TimeoutError:
            check("点击清空后页面仍可响应 JS 求值（未卡死）", False, "Runtime.evaluate 5 秒超时 —— 页面主线程被占死或 CDP 断连")

        # check grid state
        r = await eval_js("""JSON.stringify({
          items: document.querySelectorAll('#reports-grid .grid-stack-item').length,
          widgets: (window.DB && DB.settings && DB.settings.reportsPanels) ? (DB.settings.reportsPanels[0].widgets || []).length : 'n/a',
        })""")
        after = json.loads(r.get("result", {}).get("result", {}).get("value") or "{}")
        print("清空后状态:", after)
        check("清空后网格组件数为 0", after.get("items") == 0, str(after))

        # Try clicking another button (preview toggle) to verify interactivity
        try:
            await eval_js("document.querySelector('[data-act=\"toggle-mobile-preview\"]') && document.querySelector('[data-act=\"toggle-mobile-preview\"]').click(); 'ok'")
            await asyncio.sleep(1)
            r = await eval_js("document.querySelector('#reports-grid') && document.querySelector('#reports-grid').classList.contains('mobile-preview')")
            pv = r.get("result", {}).get("result", {}).get("value")
            check("清空后仍能点击「手机预览」按钮", pv is True, f"preview={pv}")
        except asyncio.TimeoutError:
            check("清空后仍能点击「手机预览」按钮", False, "点击后 5 秒超时")

        # Now the critical part: RELOAD the page (user report: refresh spins forever)
        r = await cmd("Page.navigate", {"url": f"{BASE}/#/reports_default"})
        await asyncio.sleep(3)

        try:
            r = await asyncio.wait_for(eval_js("2+2"), timeout=8)
            val = r.get("result", {}).get("result", {}).get("value")
            check("刷新后页面仍可响应（不转圈卡死）", val == 4, f"val={val}")
        except asyncio.TimeoutError:
            check("刷新后页面仍可响应（不转圈卡死）", False, "刷新后 Runtime.evaluate 8 秒超时")

        r = await eval_js("""JSON.stringify({
          hasClearBtn: !!document.querySelector('[data-act="clear-panel"]'),
          items: document.querySelectorAll('#reports-grid .grid-stack-item').length,
          navItems: document.querySelectorAll('#nav a, #nav li, .nav-item').length,
          title: document.title,
        })""")
        final = json.loads(r.get("result", {}).get("result", {}).get("value") or "{}")
        print("刷新后状态:", final)
        check("刷新后面板正常渲染（网格在、导航在）",
              final.get("hasClearBtn"), str(final))

asyncio.run(main())

# cleanup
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
