#!/usr/bin/env python3
"""端到端：KPI 卡片说明行编辑（编辑模式下输入 → 保存 → 刷新不丢）。"""
from __future__ import annotations

import json, os, pathlib, socket, subprocess, sys, tempfile, time
import urllib.request, urllib.error

BACKEND_DIR = pathlib.Path("/code/项目/LedgerArk/backend")
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"
CHROME = "/usr/bin/chromium"
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
PASS, FAIL = [], []

def check(label, ok, detail=""):
    if ok: PASS.append(label); print(f"  ✅ {label}")
    else: FAIL.append((label, detail)); print(f"  ❌ {label}"); print(f"     {detail}" if detail else "")

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-subtitle-"))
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
    try:
        with _OPENER.open(BASE + "/api/health", timeout=3) as r:
            if r.status == 200: break
    except: time.sleep(0.5)
else: print("后端没起来"); sys.exit(1)
print(f"后端：{BASE}")

import uuid
_user = f"sub_{uuid.uuid4().hex[:6]}"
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

# Seed a KPI card (net_worth) without subtitle
st, wresp = call("POST", "/api/reports/widget_data", {
    "widget": {"widgetType": "kpi_card", "title": "净资产", "metric": "net_worth"}
}, TOKEN)
fw = (wresp or {}).get("widget", {}); fw["id"] = "w_kpi_001"; fw["widgetType"] = "kpi_card"
call("PUT", "/api/reports/panels/default/layout", {
    "layout": [{"id": "w_kpi_001", "x": 0, "y": 0, "w": 4, "h": 2,
                "widgetType": "kpi_card", "title": "净资产", "metric": "net_worth",
                "data": fw.get("data")}],
    "widgets": [fw], "mobile": False,
}, TOKEN)
print("seeded KPI card")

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
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=50*1024*1024) as ws:
        _id = 0
        async def cmd(method, params=None):
            nonlocal _id
            _id += 1
            await ws.send(json.dumps({"id": _id, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
                if msg.get("id") == _id: return msg
        async def ev(expr, timeout=10):
            r = await cmd("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("result", {}).get("value")

        await cmd("Runtime.enable"); await cmd("Network.enable"); await cmd("Page.enable")

        # boot with token
        await cmd("Page.navigate", {"url": f"{BASE}/favicon.ico"})
        await asyncio.sleep(0.5)
        await cmd("Runtime.evaluate", {"expression": f"localStorage.clear(); localStorage.setItem('ledger_token', {json.dumps(TOKEN)}); 'ok'"})
        await cmd("Page.navigate", {"url": f"{BASE}/"})
        await asyncio.sleep(4)
        await cmd("Runtime.evaluate", {"expression": "location.hash = '#/reports_default'; 'ok'"})
        await asyncio.sleep(2.5)

        # 1. 视图模式：空说明行应隐藏（is-empty）
        v = await ev("""JSON.stringify({
          hasSubtitleEl: !!document.querySelector('.kpi-subtitle'),
          isHidden: !!document.querySelector('.kpi-subtitle.is-empty'),
          computedDisplay: document.querySelector('.kpi-subtitle') ? getComputedStyle(document.querySelector('.kpi-subtitle')).display : 'none',
          editable: document.querySelector('.kpi-subtitle')?.getAttribute('contenteditable'),
        })""")
        s = json.loads(v or '{}')
        print("视图模式:", s)
        check("KPI 说明行元素存在且视图模式下隐藏（空值不占位）",
              s.get("hasSubtitleEl") and s.get("computedDisplay") == "none", str(s))

        # 2. 进入编辑模式
        await ev("document.querySelector('[data-act=\"toggle-edit\"]').click(); 'ok'")
        await asyncio.sleep(0.8)
        v = await ev("""JSON.stringify({
          editable: document.querySelector('.kpi-subtitle')?.getAttribute('contenteditable'),
          cls: document.querySelector('.kpi-subtitle')?.className,
          display: document.querySelector('.kpi-subtitle') ? getComputedStyle(document.querySelector('.kpi-subtitle')).display : 'none',
        })""")
        s = json.loads(v or '{}')
        print("编辑模式:", s)
        check("编辑模式下说明行变为可编辑（contenteditable=true）",
              s.get("editable") == "true", str(s))
        check("编辑模式下空说明行显示出来（等用户点击输入）",
              s.get("display") != "none", str(s))

        # 3. 输入说明文字（模拟点击+输入+blur）
        await ev("""(function(){
          const el = document.querySelector('.kpi-subtitle');
          el.textContent = '包含股票与基金持仓的实时估值';
          el.dispatchEvent(new Event('blur', {bubbles: false}));
          return 'typed';
        })()""")
        await asyncio.sleep(1.5)

        # 4. 前端即时显示
        txt = await ev("document.querySelector('.kpi-subtitle')?.textContent")
        check("说明文字已显示在卡片上", txt == '包含股票与基金持仓的实时估值', f"txt={txt!r}")

        # 5. 落库验证：widgets + 两套布局都带 subtitle
        st, p = call("GET", "/api/reports", None, TOKEN)
        panel = (p or {}).get("panels", [{}])[0]
        w = next((x for x in panel.get("widgets", []) if x.get("id") == "w_kpi_001"), {})
        dl = next((x for x in panel.get("layout", []) if x.get("id") == "w_kpi_001"), {})
        ml = next((x for x in panel.get("mobileLayout", []) if x.get("id") == "w_kpi_001"), {})
        check("subtitle 已存进 widgets", w.get("subtitle") == '包含股票与基金持仓的实时估值', f"w.subtitle={w.get('subtitle')!r}")
        check("subtitle 已同步进桌面 layout（共享字段）", dl.get("subtitle") == '包含股票与基金持仓的实时估值', f"layout.subtitle={dl.get('subtitle')!r}")
        check("subtitle 已同步进 mobileLayout（共享字段）", ml.get("subtitle") == '包含股票与基金持仓的实时估值', f"mobile.subtitle={ml.get('subtitle')!r}")

        # 6. 刷新页面（真实 reload）验证不丢
        await cmd("Page.reload", {"ignoreCache": True})
        await asyncio.sleep(4)
        # 应用启动后重进面板
        await cmd("Runtime.evaluate", {"expression": "location.hash = '#/reports_default'; 'ok'"})
        await asyncio.sleep(2.5)
        txt = await ev("document.querySelector('.kpi-subtitle')?.textContent")
        disp = await ev("document.querySelector('.kpi-subtitle') ? getComputedStyle(document.querySelector('.kpi-subtitle')).display : 'none'")
        check("刷新后说明文字仍在并显示（非编辑模式也可见）",
              txt == '包含股票与基金持仓的实时估值' and disp != "none", f"txt={txt!r} display={disp}")

        # 7. 切手机预览：说明也在（共享字段同步到移动端）
        await ev("document.querySelector('[data-act=\"toggle-mobile-preview\"]').click(); 'ok'")
        await asyncio.sleep(1.5)
        txt_m = await ev("document.querySelector('.kpi-subtitle')?.textContent")
        check("手机预览（移动端布局）说明文字也在", txt_m == '包含股票与基金持仓的实时估值', f"txt={txt_m!r}")
        await ev("document.querySelector('[data-act=\"toggle-mobile-preview\"]').click(); 'ok'")
        await asyncio.sleep(1)

        # 8. 刷新后应用回到非编辑态：先进编辑（验证可再编辑），再退出（验证只读恢复）
        # ⚠️ 刷新后 toggle-edit 一次点击 = 进入编辑模式（不是退出）
        await ev("document.querySelector('[data-act=\"toggle-edit\"]').click(); 'ok'")
        await asyncio.sleep(0.8)
        v = await ev("""JSON.stringify({
          editable: document.querySelector('.kpi-subtitle')?.getAttribute('contenteditable'),
        })""")
        s = json.loads(v or '{}')
        print("刷新后重新进入编辑模式:", s)
        check("刷新后可重新进入编辑模式（说明行可再编辑）", s.get("editable") == "true", str(s))

        # 再改一次说明（验证二次编辑也正常）
        await ev("""(function(){
          const el = document.querySelector('.kpi-subtitle');
          el.textContent = '第二版说明';
          el.dispatchEvent(new Event('blur', {bubbles: false}));
          return 'ok';
        })()""")
        await asyncio.sleep(1.2)
        st, p = call("GET", "/api/reports", None, TOKEN)
        panel = (p or {}).get("panels", [{}])[0]
        w = next((x for x in panel.get("widgets", []) if x.get("id") == "w_kpi_001"), {})
        check("二次编辑的说明也已落库", w.get("subtitle") == '第二版说明', f"w.subtitle={w.get('subtitle')!r}")

        # 清空说明 → 空值合法
        await ev("""(function(){
          const el = document.querySelector('.kpi-subtitle');
          el.textContent = '';
          el.dispatchEvent(new Event('blur', {bubbles: false}));
          return 'ok';
        })()""")
        await asyncio.sleep(1.2)
        st, p = call("GET", "/api/reports", None, TOKEN)
        panel = (p or {}).get("panels", [{}])[0]
        w = next((x for x in panel.get("widgets", []) if x.get("id") == "w_kpi_001"), {})
        check("清空说明合法（空串落库）", w.get("subtitle") == '', f"w.subtitle={w.get('subtitle')!r}")

        # 退出编辑模式
        await ev("document.querySelector('[data-act=\"toggle-edit\"]').click(); 'ok'")
        await asyncio.sleep(0.8)
        v = await ev("""JSON.stringify({
          editable: document.querySelector('.kpi-subtitle')?.getAttribute('contenteditable'),
          display: document.querySelector('.kpi-subtitle') ? getComputedStyle(document.querySelector('.kpi-subtitle')).display : 'none',
        })""")
        s = json.loads(v or '{}')
        print("退出编辑模式:", s)
        check("退出编辑模式后说明行只读（contenteditable 移除）", s.get("editable") is None, str(s))
        check("退出编辑模式后空说明行重新隐藏（is-empty 恢复）", s.get("display") == "none", str(s))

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
