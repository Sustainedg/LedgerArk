#!/usr/bin/env python3
"""移动端 e2e 冒烟测试（Vue 3 + Vant 版本）。

先 ``npm run build`` 再跑本测试。
用文本内容检测代替 CSS 类名检测（更鲁棒，不依赖 Vant 内部类名）。
"""
from __future__ import annotations

import argparse, asyncio, json, os, pathlib, shutil, subprocess, sys, time, urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"

_HARNESS_PATH = BACKEND / "tests" / "_harness.py"
import importlib.util
_spec = importlib.util.spec_from_file_location("backend_test_harness", _HARNESS_PATH)
_h = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_h)
start_temp_backend = _h.start_temp_backend
free_port = _h.free_port

def _find_chrome():
    env = os.environ.get("CHROME_PATH", "").strip()
    if env: return env
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found: return found
    raise RuntimeError("未找到 Chrome")

CHROME = _find_chrome()
PASS = 0
FAIL = []

def check(label, ok, detail=""):
    global PASS
    if ok: PASS += 1
    else: FAIL.append(f"{label} | {detail}")

HOOK = """
window.__feErrs = [];
window.addEventListener('error', e => window.__feErrs.push('error: ' + (e.message || e)));
window.addEventListener('unhandledrejection', e => window.__feErrs.push('rejection: ' + e.reason));
(function(){const o=console.error;console.error=function(...a){window.__feErrs.push('console.error: '+a.map(String).join(' '));o.apply(console,a);};})();
// 触感反馈探针：包一层 navigator.vibrate（headless 无振动硬件，也要能断言「确实调用了」）
window.__vibes = [];
(function(){const fake=function(v){window.__vibes.push(v);return true;};
  try{Object.defineProperty(navigator,'vibrate',{value:fake,configurable:true,writable:true});}
  catch(e){try{navigator.vibrate=fake;}catch(e2){}}})();
"""

class Cdp:
    def __init__(self, ws): self.ws = ws; self._id = 0
    async def cmd(self, method, params=None):
        self._id += 1; mid = self._id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("id") == mid: return msg
    async def eval(self, expr):
        res = await self.cmd("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return res.get("result", {}).get("result", {}).get("value")

async def page_ws(port):
    import websockets
    deadline = time.time() + 20
    url = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as r:
                for t in json.loads(r.read().decode()):
                    if t.get("type") == "page": url = t["webSocketDebuggerUrl"]; break
            if url: break
        except: time.sleep(0.4)
    return await websockets.connect(url) if url else None

def start_chrome(tmp, port):
    args = [CHROME, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={tmp/'chrome'}",
            "--no-first-run", "--no-default-browser-check", "--disable-gpu", "--no-sandbox",
            "--disable-dev-shm-usage", "--window-size=390,844", "about:blank"]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() not in (None, 0): return proc, False
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=3) as r:
                if r.status == 200: return proc, True
        except: time.sleep(0.4)
    return proc, False

async def get_text(cdp):
    """获取页面文本 + 错误"""
    raw = await cdp.eval("""
    JSON.stringify({
      errs: (window.__feErrs || []).slice(),
      title: document.title,
      text: (document.body || {}).textContent?.trim().replace(/\\s+/g, ' ') || '',
      len: (document.body || {}).innerHTML?.length || 0,
    })
    """)
    return json.loads(raw) if raw else {"errs": ["eval失败"], "text": "", "len": 0}

async def wait_for(cdp, predicate, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = await get_text(cdp)
        if predicate(s): return s
        await asyncio.sleep(0.5)
    return await get_text(cdp)

async def run_tests(base):
    import tempfile
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="mobile-e2e-"))
    try:
        cdp_port = free_port()
        chrome_proc, ok = start_chrome(tmp, cdp_port)
        if not ok: FAIL.append("Chrome 启动"); return
        ws = await page_ws(cdp_port)
        if ws is None: FAIL.append("CDP 连接"); return

        async with ws:
            cdp = Cdp(ws)
            await cdp.cmd("Page.enable")
            await cdp.cmd("Runtime.enable")
            await cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {"source": HOOK})

            # 1. 未登录 → 登录页
            await cdp.cmd("Page.navigate", {"url": base + "/m/"})
            s = await wait_for(cdp, lambda x: "LedgerArk" in x.get("text", "") or x.get("len", 0) > 50, timeout=15)
            check("页面加载无 JS 异常", not s.get("errs"), str(s.get("errs", [])[:3]))
            check("页面标题是 LedgerArk", s.get("title") == "LedgerArk", f"实际 {s.get('title')!r}")
            check("未登录显示登录表单", "登录" in s.get("text", "") or "初始化" in s.get("text", ""), f"text={s.get('text')[:80]!r}")

            # 2. 注册 + 登录 + 注入 auth
            def api_post(path, body):
                data = json.dumps(body).encode()
                req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req) as r: return json.loads(r.read())
            def api_get(path, token=None):
                headers = {}
                if token: headers["Authorization"] = f"Bearer {token}"
                req = urllib.request.Request(base + path, headers=headers)
                with urllib.request.urlopen(req) as r: return json.loads(r.read())

            api_post("/api/auth/register", {"username": "admin", "password": "admin123", "displayName": "管理员"})
            auth = api_post("/api/auth/login", {"username": "admin", "password": "admin123"})
            token = auth["token"]; user = auth["user"]
            req = urllib.request.Request(base + "/api/state/reset-demo", method="POST",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req) as r: json.loads(r.read())

            auth_seed = f"localStorage.setItem('ledger_token',{json.dumps(token)});localStorage.setItem('ledger_user',{json.dumps(json.dumps(user))});"
            await cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {"source": HOOK + auth_seed})

            # 3. 已登录 → 账户列表
            # 先在当前页面（同源）设 localStorage，再 reload 强制新文档
            await cdp.eval(auth_seed)
            await cdp.cmd("Page.reload")
            await asyncio.sleep(1)
            await cdp.cmd("Page.navigate", {"url": base + "/m/#/accounts"})
            s = await wait_for(cdp, lambda x: "净资产" in x.get("text", "") and "账户" in x.get("text", ""), timeout=20)

            check("已登录无 JS 异常", not s.get("errs"), str(s.get("errs", [])[:3]))
            text = s.get("text", "")
            check("底部 tab bar 渲染（文本含 账户/报表/设置）",
                  "账户" in text and "报表" in text and "设置" in text,
                  f"text={text[:100]!r}")
            check("净资产卡片渲染", "净资产" in text, f"text={text[:80]!r}")
            check("账户列表有内容（含 ¥ 或余额）", "¥" in text or "0.00" in text, f"text={text[:100]!r}")

            # 3b. 分组默认折叠 + 点击展开 + 触感反馈
            raw = await cdp.eval("""
            (()=>{
              const cells=[...document.querySelectorAll('.van-cell')];
              const heads=cells.filter(c=>c.querySelector('.van-icon-arrow, .van-icon-arrow-down'));
              return JSON.stringify({heads:heads.length, rows:cells.length-heads.length});
            })()
            """)
            lay = json.loads(raw) if raw else {"heads": 0, "rows": 0}
            check("账户页默认折叠（有分组头、无账户行）",
                  lay["heads"] > 0 and lay["rows"] == 0, f"{lay}")

            expanded_ok = await cdp.eval("""
            (async()=>{
              const h=[...document.querySelectorAll('.van-cell')].find(c=>c.querySelector('.van-icon-arrow'));
              if (!h) return false;
              h.click();
              await new Promise(r=>setTimeout(r,400));
              const cells=[...document.querySelectorAll('.van-cell')];
              const rows=cells.filter(c=>!c.querySelector('.van-icon-arrow, .van-icon-arrow-down'));
              return rows.length>0;
            })()
            """)
            check("点击分组头可展开账户", expanded_ok, "展开后仍无账户行")

            # 再点一次收起，然后重新展开（供第 4 步点击账户），并确认两个方向都发了触感
            toggle_ok = await cdp.eval("""
            (async()=>{
              const rowsNow=()=>[...document.querySelectorAll('.van-cell')]
                .filter(c=>!c.querySelector('.van-icon-arrow, .van-icon-arrow-down')).length;
              const open=[...document.querySelectorAll('.van-cell')].find(c=>c.querySelector('.van-icon-arrow-down'));
              if(!open) return false;
              open.click(); await new Promise(r=>setTimeout(r,350));
              if(rowsNow()!==0) return false;           // 收起成功
              const shut=[...document.querySelectorAll('.van-cell')].find(c=>c.querySelector('.van-icon-arrow'));
              shut.click(); await new Promise(r=>setTimeout(r,350));
              return rowsNow()>0;                        // 重新展开成功
            })()
            """)
            check("再次点击分组头可收起（并可重新展开）", toggle_ok, "收起 / 再展开失败")

            vibes = await cdp.eval("(window.__vibes||[]).length")
            check("展开/折叠触发触感反馈（navigator.vibrate）", (vibes or 0) > 0, f"vibrate 调用数={vibes}")

            # 4. 点第一个有 ¥ 的账户 cell 进详情（跳过分组头：分组头带折叠箭头）
            clicked = await cdp.eval("""
            (()=>{
              const cells = document.querySelectorAll('.van-cell');
              for (const c of cells) {
                if (c.querySelector('.van-icon-arrow, .van-icon-arrow-down')) continue; // 跳过分组头
                const t = c.textContent || '';
                if (t.includes('¥') && !t.includes('净资产')) { c.click(); return true; }
              }
              return false;
            })()
            """)
            check("点击第一个账户进详情", clicked, "未找到可点击账户")

            s = await wait_for(cdp, lambda x: "记一笔" in x.get("text", "") or "流水" in x.get("text", ""), timeout=15)
            check("账户详情无 JS 异常", not s.get("errs"), str(s.get("errs", [])[:3]))
            check("账户详情有记一笔按钮", "记一笔" in s.get("text", ""), f"text={s.get('text')[:80]!r}")

            # 5. 记一笔表单
            await cdp.cmd("Page.navigate", {"url": base + "/m/#/tx/new"})
            s = await wait_for(cdp, lambda x: "支出" in x.get("text", "") and "保存" in x.get("text", ""), timeout=15)
            check("记一笔表单无 JS 异常", not s.get("errs"), str(s.get("errs", [])[:3]))
            text = s.get("text", "")
            check("表单有支出/收入/转账", "支出" in text and "收入" in text and "转账" in text, f"text={text[:80]!r}")
            check("表单有保存按钮", "保存" in text, f"text={text[:80]!r}")

            # 6. 报表 tab
            await cdp.cmd("Page.navigate", {"url": base + "/m/#/reports"})
            s = await wait_for(cdp, lambda x: "报表" in x.get("text", ""), timeout=15)
            check("报表页无 JS 异常", not s.get("errs"), str(s.get("errs", [])[:3]))
            check("报表页有内容", "报表" in s.get("text", ""), f"text={s.get('text')[:80]!r}")

            # 7. 设置 tab
            await cdp.cmd("Page.navigate", {"url": base + "/m/#/settings"})
            s = await wait_for(cdp, lambda x: "退出登录" in x.get("text", "") or "外观" in x.get("text", "") or "本位币" in x.get("text", ""), timeout=15)
            check("设置页无 JS 异常", not s.get("errs"), str(s.get("errs", [])[:3]))
            text = s.get("text", "")
            check("设置页有退出按钮", "退出" in text, f"text={text[:80]!r}")
            check("设置页有账务/外观设置", "外观" in text or "账务" in text or "本位币" in text, f"text={text[:100]!r}")

            # 7b. 系统架构（AC-1/2/3/6/7/9）
            entry = await cdp.eval("""
            (()=>{
              const cells=[...document.querySelectorAll('.van-cell')];
              const c=cells.find(x=>(x.textContent||'').includes('系统架构'));
              return JSON.stringify({has:!!c, cls:c?c.className:'', txt:c?(c.textContent||'').trim():''});
            })()
            """)
            entry = json.loads(entry or '{}')
            check("AC-1 设置「关于」分组有系统架构入口",
                  entry.get('has') and '系统架构' in entry.get('txt',''), str(entry))
            await cdp.eval("""
            (()=>{
              const c=[...document.querySelectorAll('.van-cell')]
                .find(x=>(x.textContent||'').includes('系统架构'));
              if(c) c.click();
              return !!c;
            })()
            """)
            await asyncio.sleep(2.0)
            arch = json.loads(await cdp.eval("""
            JSON.stringify((()=>{
              const tabs=[...document.querySelectorAll('.arch-tabs button')];
              const f=document.querySelector('iframe.arch-frame');
              const wrap=f?f.parentElement:null;
              return {hash:location.hash, errs:(window.__feErrs||[]).slice(),
                tabs:tabs.map(t=>(t.textContent||'').trim().replace(/\s+/g,' ')),
                active:(tabs.find(t=>t.className.includes('active'))||{}).textContent||'',
                frame:!!f, sandbox:f?f.getAttribute('sandbox'):null,
                srcdoc:f?(f.getAttribute('srcdoc')||'').length:0,
                scrollable:!!(wrap && wrap.scrollWidth>wrap.clientWidth)};
            })())
            """) or '{}')
            check("AC-2/9 390×844 可打开系统架构页且无 JS 异常",
                  arch.get('hash') == '#/architecture' and not arch.get('errs'), str(arch)[:260])
            check("AC-3 移动端五个标签齐全并默认架构图",
                  len(arch.get('tabs', [])) == 5 and '可视化架构图' in arch.get('active',''), str(arch.get('tabs'))[:200])
            check("AC-9 架构图在移动端可横向滚动（不是隐藏 / 破版）",
                  arch.get('frame') and arch.get('sandbox') == '' and arch.get('srcdoc',0) > 10000
                  and arch.get('scrollable'), str(arch)[:260])

            await cdp.eval("""
            (()=>{
              const b=[...document.querySelectorAll('.arch-tabs button')]
                .find(x=>(x.textContent||'').includes('前端架构'));
              if(b) b.click(); return !!b;
            })()
            """)
            await asyncio.sleep(2.0)
            md = json.loads(await cdp.eval("""
            JSON.stringify((()=>{
              const body=document.querySelector('.arch-md');
              return {errs:(window.__feErrs||[]).slice(),
                headings:body?body.querySelectorAll('h1,h2,h3').length:0,
                text:body?(body.textContent||'').slice(0,60):'',
                outline:document.querySelectorAll('.arch-outline-item').length,
                overflow:document.documentElement.scrollWidth>document.documentElement.clientWidth+2};
            })())
            """) or '{}')
            check("AC-3/7 前端架构在移动端渲染正文与目录",
                  md.get('headings',0)>0 and len(md.get('text',''))>10 and md.get('outline',0)>0, str(md)[:220])
            check("AC-9 正文不横向溢出破版且无 JS 异常",
                  not md.get('overflow') and not md.get('errs'), str(md)[:220])

            await cdp.eval("""
            (()=>{const b=document.querySelector('.tb-back'); if(b) b.click(); return !!b;})()
            """)
            await asyncio.sleep(1.2)
            back = json.loads(await cdp.eval("JSON.stringify({hash:location.hash, errs:(window.__feErrs||[]).slice()})"))
            check("AC-2/9 返回落回移动端设置页",
                  back.get('hash','').startswith('#/settings') and not back.get('errs'), str(back))

            # B1 回归：返回用 router.back()，不是再 push 一条设置页历史。
            # 旧实现 push 后浏览器后退会重新进入 #/architecture。
            await cdp.eval("history.back()")
            await asyncio.sleep(1.2)
            back2 = json.loads(await cdp.eval("JSON.stringify({hash:location.hash, errs:(window.__feErrs||[]).slice()})"))
            check("AC-2/9 返回后浏览器再后退不会回到架构页",
                  not back2.get('hash','').startswith('#/architecture') and not back2.get('errs'), str(back2))

            # 8. 企业账本提示
            ledgers = api_get("/api/ledgers", token)
            ent = next((l for l in ledgers.get("ledgers", []) if l.get("kind") == "enterprise"), None)
            if ent:
                req = urllib.request.Request(base + f"/api/ledgers/default/{ent['id']}", method="PUT",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
                with urllib.request.urlopen(req) as r: json.loads(r.read())
                await cdp.eval(auth_seed)
                await cdp.cmd("Page.reload")
                await asyncio.sleep(1)
                await cdp.cmd("Page.navigate", {"url": base + "/m/#/accounts"})
                s = await wait_for(cdp, lambda x: "暂不支持" in x.get("text", "") or "净资产" in x.get("text", ""), timeout=15)
                check("企业账本显示暂不支持", "暂不支持" in s.get("text", ""), f"text={s.get('text')[:80]!r}")

            chrome_proc.terminate()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="")
    args = parser.parse_args()
    if args.base:
        asyncio.run(run_tests(args.base.rstrip("/")))
    else:
        backend = start_temp_backend()
        try: asyncio.run(run_tests(backend.base))
        finally: backend.terminate()
    print(f"\n{'='*62}\n  通过 {PASS} 项 / 失败 {len(FAIL)} 项\n{'='*62}")
    if FAIL:
        print("\n失败明细：")
        for f in FAIL: print(f"  ✗ {f}")
    sys.exit(1 if FAIL else 0)

if __name__ == "__main__":
    main()