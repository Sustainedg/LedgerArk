#!/usr/bin/env python3
"""前端渲染冒烟测试：无头 Chrome + CDP。

后端有 600+ 条接口断言，前端长期是**零测试** —— 任何一处 JS 引用断了都只能靠肉眼发现
白屏。这个脚本补上前端那一半：驱动真实浏览器把每个视图、每个设置标签、每条深链都走一遍，
断言「没有 JS 异常 + 真的渲染出了内容」。

用法：
    python frontend/tests/e2e_test.py                    # 自起临时后端（临时库 + 独立端口）
    python frontend/tests/e2e_test.py --base http://127.0.0.1:8877   # 只测已运行的服务
    python frontend/tests/e2e_test.py --keep             # 保留临时目录便于排查

约定（与 backend/tests/smoke_test.py 一致）：
    - 自起模式每轮换**全新**临时目录，复用目录会让计数断言假失败
    - 回环请求一律绕代理（环境里的 HTTP_PROXY 会把 127.0.0.1 也代理掉）
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BACKEND = pathlib.Path(__file__).resolve().parents[2] / "backend"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CONFIG_SRC = BACKEND / "config.yaml"

PASS: list[str] = []
FAIL: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> bool:
    (PASS if ok else FAIL).append(f"{label}{' | ' + detail if detail and not ok else ''}")
    return ok


def section(title: str) -> None:
    print(f"\n{'=' * 62}\n  {title}\n{'=' * 62}")


# ----------------------------------------------------------------------
# 基础设施
# ----------------------------------------------------------------------
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_json(method: str, url: str, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                headers={"Content-Type": "application/json"})
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, (json.loads(resp.read().decode() or "null"))
    except urllib.error.HTTPError as exc:  # noqa: F821
        return exc.code, exc.read().decode()
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_config(tmp: pathlib.Path, port: int) -> pathlib.Path:
    """复制一份 config.yaml，只改 sqlite 路径与端口。

    用 `LEDGER_CONFIG_PATH` 而不是 `LEDGER_DB_URL`：后者会「接管驱动选择」，
    让设置页的「切换数据库」被禁用 —— 而「数据库」标签正是要测的一个页面。
    """
    raw = CONFIG_SRC.read_text(encoding="utf-8").splitlines()
    out = []
    for line in raw:
        if line.startswith("    path: ../data/ledger.db"):
            out.append(f"    path: {tmp / 'ledger.db'}")
        elif line == "  port: 8000":
            out.append(f"  port: {port}")
        else:
            out.append(line)
    cfg = tmp / "config.yaml"
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
    return cfg


def start_backend(cfg: pathlib.Path, logfile) -> subprocess.Popen:
    env = os.environ.copy()
    env["LEDGER_CONFIG_PATH"] = str(cfg)
    for k in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        env.pop(k, None)
    return subprocess.Popen(
        [sys.executable, "run.py"], cwd=str(BACKEND), env=env,
        stdout=logfile, stderr=subprocess.STDOUT,
    )


def wait_health(base: str, proc: subprocess.Popen, timeout=90) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            print(f"  后端进程已退出（code={proc.returncode}）")
            return False
        status, _ = http_json("GET", base + "/api/health")
        if status == 200:
            return True
        time.sleep(0.5)
    return False


def start_chrome(tmp: pathlib.Path, port: int):
    args = [
        CHROME, "--headless=new", f"--remote-debugging-port={port}",
        f"--user-data-dir={tmp / 'chrome'}", "--no-first-run",
        "--no-default-browser-check", "--disable-gpu", "--no-sandbox",
        "--disable-dev-shm-usage", "--window-size=1440,900", "about:blank",
    ]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            return proc, None
        try:
            with _OPENER.open(f"http://127.0.0.1:{port}/json/version", timeout=3) as r:
                if r.status == 200:
                    return proc, port
        except Exception:  # noqa: BLE001
            time.sleep(0.4)
    return proc, None


# ----------------------------------------------------------------------
# CDP
# ----------------------------------------------------------------------
HOOK = """
window.__feErrs = [];
window.addEventListener('error', e => window.__feErrs.push('error: ' + (e.message || e)));
window.addEventListener('unhandledrejection', e => window.__feErrs.push('rejection: ' + e.reason));
(function () {
  const orig = console.error;
  console.error = function (...a) {
    window.__feErrs.push('console.error: ' + a.map(String).join(' '));
    orig.apply(console, a);
  };
})();
"""

PROBE = """
(() => {
  const v = document.querySelector('#view');
  const crumb = document.querySelector('#crumb');
  const empty = v ? v.querySelector(':scope > .empty') : null;
  return JSON.stringify({
    errs: (window.__feErrs || []).slice(),
    title: document.title,
    crumb: crumb ? crumb.textContent : '',
    nav: document.querySelectorAll('#nav a').length,
    len: v ? v.innerHTML.length : 0,
    text: v ? v.textContent.trim().replace(/\\s+/g, ' ').slice(0, 240) : '',
    /* 错误态是整块 `.empty`（「未实现」/「加载失败：…」）。
       不能拿 text 做子串匹配 —— 正常页面里到处是「未实现损益」「未实现浮盈」。 */
    empty: empty ? empty.textContent.trim().slice(0, 160) : '',
    footAcc: (document.querySelector('#foot-accounts') || {}).textContent || '',
  });
})()
"""


class Cdp:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def cmd(self, method, params=None):
        self._id += 1
        mid = self._id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("id") == mid:
                return msg

    async def eval(self, expr: str):
        res = await self.cmd("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True,
        })
        return res.get("result", {}).get("result", {}).get("value")


async def page_ws(port: int):
    import websockets

    deadline = time.time() + 20
    url = None
    while time.time() < deadline:
        try:
            with _OPENER.open(f"http://127.0.0.1:{port}/json/list", timeout=3) as r:
                for t in json.loads(r.read().decode()):
                    if t.get("type") == "page":
                        url = t["webSocketDebuggerUrl"]
                        break
            if url:
                break
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(0.4)
    if not url:
        return None
    return await websockets.connect(url, max_size=None)


async def visit(cdp: Cdp, base: str, route: str, expect_title: str, timeout=25) -> dict:
    """跳到某个 hash 路由，等到渲染稳定后返回探针结果。"""
    await cdp.eval("window.__feErrs = [];")
    await cdp.cmd("Page.navigate", {"url": base + "/" + route})
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        await asyncio.sleep(0.3)
        raw = await cdp.eval(PROBE)
        try:
            last = json.loads(raw)
        except Exception:  # noqa: BLE001
            continue
        if last.get("len", 0) > 80 and "加载中" not in last.get("text", ""):
            if not expect_title or expect_title in last.get("title", ""):
                break
    return last


# ----------------------------------------------------------------------
# 用例
# ----------------------------------------------------------------------
VIEWS = [
    ("dashboard", "总览"), ("accounts", "账户"), ("positions", "持仓"),
    ("tx", "流水"), ("fx", "汇兑"), ("installments", "分期"),
    ("stats", "统计"), ("settings", "设置"),
]
TABS = ["appearance", "currency", "taxonomy", "data", "database", "closing", "trash", "journal"]


def static_checks() -> None:
    """不启动浏览器的静态校验。

    浏览器只能点到少数几个动作，剩下几十个 `data-act` 全靠这一条兜底：
    模板里写出来的 action，动作表里必须有对应项，否则点了没反应且不报错。
    """
    section("0. 静态校验（动作表完整性）")
    js = pathlib.Path(__file__).resolve().parents[1] / "js"

    table = set(re.findall(r"^\s*'([a-z][a-z0-9-]*)': ",
                           (js / "actions.js").read_text(encoding="utf-8"), re.M))
    used: set[str] = set()
    exempt: set[str] = set()   # 不走 click 委托：change 事件或 querySelector 单独绑定
    for f in sorted(js.rglob("*.js")):
        t = f.read_text(encoding="utf-8")
        used |= set(re.findall(r"""['"]data-act['"]\s*:\s*['"]([a-z][a-z0-9-]*)['"]""", t))
        # 只看 data-act 这个属性值的内部：
        #   静态  data-act="tx-sel-clear"
        #   动态  data-act="${isTx ? 'tx-sel-clear' : 'trash-sel-clear'}"
        # 按整行扫会把同一行的 class="${x ? 'active' : ''}" 也误当成 action
        for m in re.finditer(r"""data-act=\\?"(.*?)\\?""" + '"', t):
            seg = m.group(1)
            used |= set(re.findall(r"'([a-z][a-z0-9-]+)'", seg))
            if re.fullmatch(r"[a-z][a-z0-9-]*", seg):
                used.add(seg)
        exempt |= set(re.findall(r"""\[data-act=\\?["']([a-z][a-z0-9-]+)""", t))
        exempt |= set(re.findall(r"""dataset\.act\s*===\s*['"]([a-z][a-z0-9-]+)['"]""", t))

    missing = sorted(used - exempt - table)
    check(f"模板用到的 {len(used)} 个 data-act 都有处理函数", not missing,
          "未实现：" + ", ".join(missing))

    unused = sorted(table - used - exempt)
    check(f"{len(table)} 个动作表项都有人使用", not unused, "未被引用：" + ", ".join(unused))


async def run(args) -> None:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-fe-"))
    backend_proc = chrome_proc = None
    base = args.base.rstrip("/")
    try:
        if not args.base:
            port = free_port()
            cfg = make_config(tmp, port)
            log = open(tmp / "backend.log", "w", encoding="utf-8")  # noqa: SIM115
            backend_proc = start_backend(cfg, log)
            if not wait_health(f"http://127.0.0.1:{port}", backend_proc):
                print("后端启动失败，日志：")
                print((tmp / "backend.log").read_text(encoding="utf-8")[-3000:])
                FAIL.append("后端启动")
                return
            base = f"http://127.0.0.1:{port}"
        print(f"  目标服务：{base}")

        # 造数据：空库视图内容太少，断言「渲染出内容」会失去意义
        http_json("POST", base + "/api/state/reset-demo")
        _, accounts = http_json("GET", base + "/api/accounts")
        funding = [a for a in (accounts or []) if a.get("nature") in ("asset", "liability")]
        acc_id = (funding[0]["id"] if funding else (accounts or [{}])[0].get("id", ""))

        cdp_port = free_port()
        chrome_proc, ok = start_chrome(tmp, cdp_port)
        if not ok:
            FAIL.append("Chrome 启动")
            return
        ws = await page_ws(cdp_port)
        if ws is None:
            FAIL.append("CDP 连接")
            return

        async with ws:
            cdp = Cdp(ws)
            await cdp.cmd("Page.enable")
            await cdp.cmd("Runtime.enable")
            await cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {"source": HOOK})
            await cdp.cmd("Page.navigate", {"url": base + "/"})
            await asyncio.sleep(1.5)

            section("1. 首屏")
            first = json.loads(await cdp.eval(PROBE))
            check("首屏无 JS 异常", not first["errs"], str(first["errs"][:3]))
            check("侧栏渲染出 8 个一级菜单", first["nav"] == 8, f"实际 {first['nav']}")
            check("侧栏脚注账户数已回填", "账户 " in first["footAcc"] and "—" not in first["footAcc"],
                  first["footAcc"])

            section("2. 八个一级视图")
            for route, label in VIEWS:
                r = await visit(cdp, base, f"#{route}", label)
                check(f"#{route} 无 JS 异常", not r.get("errs"), str(r.get("errs", [])[:2]))
                check(f"#{route} 标题为「{label}」", label in r.get("title", ""), r.get("title", ""))
                check(f"#{route} 渲染出内容", r.get("len", 0) > 80, f"len={r.get('len')}")
                empty = r.get("empty", "")
                check(f"#{route} 未落到错误态",
                      not (empty.startswith("加载失败") or empty == "未实现"), empty)

            section("3. 设置页八个标签")
            for tab in TABS:
                r = await visit(cdp, base, f"#/settings/{tab}", "设置")
                check(f"设置/{tab} 无 JS 异常", not r.get("errs"), str(r.get("errs", [])[:2]))
                check(f"设置/{tab} 渲染出内容", r.get("len", 0) > 80, f"len={r.get('len')}")
                check(f"设置/{tab} 面包屑含标签名", bool(r.get("crumb")), r.get("crumb", ""))

            section("4. 深链（刷新可复现）")
            deep = [
                (f"#/tx?type=expense&page=1", "流水"),
                (f"#/stats?period=year", "统计"),
                (f"#/settings/journal?period=all", "设置"),
            ]
            if acc_id:
                deep.append((f"#/recon/{acc_id}", "对账"))
            for route, label in deep:
                r = await visit(cdp, base, route, label)
                check(f"{route} 无 JS 异常", not r.get("errs"), str(r.get("errs", [])[:2]))
                check(f"{route} 命中「{label}」", label in r.get("title", ""), r.get("title", ""))
                check(f"{route} 渲染出内容", r.get("len", 0) > 80, f"len={r.get('len')}")

            section("5. 关键交互")
            await visit(cdp, base, "#/dashboard", "总览")
            await cdp.eval("document.querySelector('#btn-quick-add').click()")
            await asyncio.sleep(1.0)
            modal = await cdp.eval(
                "JSON.stringify({len: document.querySelector('#modal-root').innerHTML.length, "
                "errs: (window.__feErrs||[]).slice()})")
            modal = json.loads(modal)
            check("「记一笔」弹出表单", modal["len"] > 200, f"len={modal['len']}")
            check("弹窗过程无 JS 异常", not modal["errs"], str(modal["errs"][:2]))

            # 下面这组专测「记一笔」弹窗的两个回归点：
            #   ① 切页签只重建字段区，不关掉弹窗重开（重开会重放遮罩淡入 + 弹窗弹出动画，
            #      体感就是整页闪一下）—— 判断办法是给弹窗打标记，切完标记还在 ⇒ 没被重建
            #   ② 买入金额 = 数量 × 单价 + 费用，卖出金额 = 数量 × 单价 − 费用
            await cdp.eval("document.querySelector('.modal').dataset.mark = 'keep'")
            await cdp.eval("""document.querySelector('#tx-type-tabs button[data-t=buy]').click()""")
            await asyncio.sleep(0.6)
            trade = json.loads(await cdp.eval("""JSON.stringify({
                same: (document.querySelector('.modal') || {}).dataset.mark === 'keep',
                active: (document.querySelector('#tx-type-tabs button[data-t=buy]') || {}).className,
                has: !!document.querySelector('#tx-qty'),
            })"""))
            check("切到「买入」不重建弹窗（否则会整页闪烁）", trade["same"])
            check("「买入」页签高亮", "active" in (trade["active"] or ""), trade["active"])
            check("「买入」渲染出数量/单价字段", trade["has"])

            async def fill(sel, val):
                await cdp.eval(f"""(function(){{
                    var el = document.querySelector('{sel}');
                    el.value = '{val}';
                    el.dispatchEvent(new Event('input', {{bubbles:true}}));
                }})()""")
                await asyncio.sleep(0.15)

            await fill("#tx-qty", "100")
            await fill("#tx-price", "12.5")
            await fill("#tx-fee", "5")
            buy_amt = await cdp.eval("document.querySelector('#tx-amount').value")
            check("买入金额 = 数量 × 单价 + 费用", buy_amt == "1255", f"实际 {buy_amt}")

            await cdp.eval("""document.querySelector('#tx-type-tabs button[data-t=sell]').click()""")
            await asyncio.sleep(0.6)
            sell_amt = await cdp.eval("document.querySelector('#tx-amount').value")
            check("切到「卖出」金额按 − 费用重算", sell_amt == "1245", f"实际 {sell_amt}")
            check("切页签沿用已填的数量/单价/费用",
                  await cdp.eval("document.querySelector('#tx-qty').value") == "100")
            tx_errs = json.loads(await cdp.eval(
                "JSON.stringify({errs: (window.__feErrs||[]).slice()})"))
            check("买卖金额联动无 JS 异常", not tx_errs["errs"], str(tx_errs["errs"][:2]))
            await cdp.eval("document.querySelector('#modal-root').innerHTML='';")

            await cdp.eval("document.querySelector('#btn-theme').click()")
            await asyncio.sleep(0.6)
            theme = await cdp.eval(
                "JSON.stringify({theme: document.documentElement.dataset.theme || "
                "document.body.className, errs: (window.__feErrs||[]).slice()})")
            theme = json.loads(theme)
            check("切换主题无 JS 异常", not theme["errs"], str(theme["errs"][:2]))

            # 下面两条专测 `navTo` 的可选分支 —— 它们只在真实点击时才走得到，
            # 直接改 hash 走的是 applyRoute，覆盖不到（setter 漏改就藏在这条路上）
            await visit(cdp, base, "#/accounts", "账户")
            await cdp.eval("window.__feErrs = [];")
            await cdp.eval("""document.querySelector('[data-act="recon"]').click()""")
            await asyncio.sleep(2.0)
            r = json.loads(await cdp.eval(PROBE))
            check("点账户卡片「对账」进入对账页", "对账" in r.get("title", ""), r.get("title", ""))
            check("对账跳转无 JS 异常", not r.get("errs"), str(r.get("errs")[:2]))

            await visit(cdp, base, "#/settings", "设置")
            await cdp.eval("window.__feErrs = [];")
            await cdp.eval("document.querySelectorAll('[data-set-tab]')[1].click()")
            await asyncio.sleep(2.0)
            r = json.loads(await cdp.eval(PROBE))
            check("点标签切到另一个设置页", bool(r.get("crumb")), r.get("crumb", ""))
            check("切标签无 JS 异常", not r.get("errs"), str(r.get("errs")[:2]))

            # 关掉弹窗，避免影响收尾
            await cdp.eval("document.querySelector('#modal-root').innerHTML='';")
    finally:
        for proc in (chrome_proc, backend_proc):
            if proc:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
        if args.keep:
            print(f"\n  临时目录保留：{tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="个人记账工作台 · 前端渲染冒烟")
    ap.add_argument("--base", default="", help="已运行的服务地址；留空则自起临时后端")
    ap.add_argument("--keep", action="store_true", help="保留临时目录")
    args = ap.parse_args()

    if not args.base and not pathlib.Path(CHROME).exists():
        print(f"未找到 Chrome：{CHROME}")
        sys.exit(2)

    static_checks()
    asyncio.run(run(args))

    print(f"\n{'=' * 62}")
    print(f"  通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
    print("=" * 62)
    if FAIL:
        print("\n失败明细：")
        for item in FAIL:
            print(f"  ✗ {item}")
        sys.exit(1)
    print("\n全部通过 ✅")


if __name__ == "__main__":
    main()
