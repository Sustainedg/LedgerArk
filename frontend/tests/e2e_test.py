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
    - Chrome 按「`CHROME_PATH` 环境变量 → 平台常见路径」定位；自动探测失败时用
      `CHROME_PATH` 指定，别改这个脚本里的路径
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
CONFIG_SRC = BACKEND / "config.yaml"

CHROME_ENV = "CHROME_PATH"


def _find_chrome() -> str:
    """定位 Chrome：`CHROME_PATH` 环境变量优先，其次按平台探测常见安装位置。

    这里**不要写死单个平台路径** —— 写死 macOS 路径的版本在 Windows 上会直接
    以「未找到 Chrome」退出（0 项断言），从外观上看和「测试通过」很难区分。
    """
    env = os.environ.get(CHROME_ENV, "").strip()
    if env:
        return env

    candidates: list[pathlib.Path | str] = []
    if sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ]
    elif os.name == "nt":
        roots = [
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("LOCALAPPDATA"),
        ]
        for root in roots:
            if not root:
                continue
            candidates += [
                pathlib.Path(root) / "Google/Chrome/Application/chrome.exe",
                pathlib.Path(root) / "Chromium/Application/chrome.exe",
            ]
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium",
                     "chromium-browser", "chrome"):
            found = shutil.which(name)
            if found:
                candidates.append(found)

    for cand in candidates:
        path = pathlib.Path(str(cand)).expanduser()
        if path.exists():
            return str(path)
    return str(candidates[0]) if candidates else ""


CHROME = _find_chrome()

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
    """拉起无头 Chrome 并等它的 CDP 端点就绪。

    返回 `(proc, port|None)`。**stderr 不丢进 DEVNULL 而是落到临时文件** ——
    Chrome 起不来时（headless 抢不到资源、user-data-dir 被锁、版本不兼容……）
    真实原因只在它的 stderr 里，只报一句「Chrome 启动」等于让人去猜。
    """
    args = [
        CHROME, "--headless=new", f"--remote-debugging-port={port}",
        f"--user-data-dir={tmp / 'chrome'}", "--no-first-run",
        "--no-default-browser-check", "--disable-gpu", "--no-sandbox",
        "--disable-dev-shm-usage", "--window-size=1440,900", "about:blank",
    ]
    err_path = tmp / "chrome.stderr.log"
    with open(err_path, "wb") as err_file:
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=err_file)
        deadline = time.time() + 30
        while time.time() < deadline:
            exited = proc.poll()

            # ⚠️ 只有**非 0 退出**才算起不来。Windows 上 Chrome 的启动器进程会
            # 以 0 立刻退出、把真正的浏览器留在后台跑 —— 早先这里写成
            # 「只要 poll() 不是 None 就判失败」，于是「启动器退出」与「CDP 就绪」
            # 谁先发生决定了这一轮过不过，表现为**随机失败**（本机实测 4 次里挂 2 次，
            # 且失败信息里一行 stderr 都没有）。
            if exited not in (None, 0):
                return proc, None, _chrome_err(err_path, f"Chrome 退出码 {exited}")

            try:
                with _OPENER.open(f"http://127.0.0.1:{port}/json/version", timeout=3) as r:
                    if r.status == 200:
                        return proc, port, ""
            except Exception:  # noqa: BLE001
                time.sleep(0.4)

    return proc, None, _chrome_err(
        err_path, "30s 内未就绪 —— 偶发资源竞争，重跑一次通常就好")


def _chrome_err(err_path: pathlib.Path, head: str) -> str:
    try:
        tail = err_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        tail = ""
    return f"{head}\n{tail}" if tail else f"{head}（Chrome 无 stderr 输出）"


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
        chrome_proc, ok, chrome_err = start_chrome(tmp, cdp_port)
        if not ok:
            FAIL.append(f"Chrome 启动 | {chrome_err or '无 stderr 输出'}")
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

            section("1. 首屏")
            first = await wait_boot(cdp)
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

            # 凭证明细是**按会计凭证版式**渲染的（不是普通列表行）：凭证号 / 摘要 /
            # 会计科目 × 借方 × 贷方 / 合计。这里盯住三件容易悄悄退化的东西：
            #   ① 凭证号是不是后端给的（前端拿列表下标编号的话，换区间就会漂移）
            #   ② 表头三列是否还在（缺一列不报错，只是看起来「不像凭证」了）
            #   ③ 合计行是否存在（借方/贷方分栏最容易漏掉表尾）
            section("3b. 凭证明细（会计凭证版式）")
            await visit(cdp, base, "#/settings/journal?period=all", "设置")
            vch = json.loads(await cdp.eval("""JSON.stringify((() => {
              const list = document.querySelector('#jr-list');
              if (!list) return {ok: false};
              const cards = list.querySelectorAll('.voucher');
              const first = cards[0] || null;
              const num = first ? [...first.querySelectorAll('.voucher-t tbody .vch-num')] : [];
              return {
                ok: true, n: cards.length,
                no: first ? ((first.querySelector('.voucher-no') || {}).textContent || '').trim() : '',
                cols: first ? [...first.querySelectorAll('.voucher-t thead th')].map(t => t.textContent.trim()) : [],
                foot: first ? [...first.querySelectorAll('.voucher-t tfoot td')].map(t => t.textContent.trim()) : [],
                desc: first ? ((first.querySelector('.voucher-desc') || {}).textContent || '').trim() : '',
                /* 一行只落一边：借方栏与贷方栏不能同时有值 */
                oneSided: num.every((el, i) => i % 2 === 0
                  ? !(el.textContent.trim() && num[i + 1].textContent.trim())
                  : true),
              };
            })())"""))
            check("凭证明细渲染出凭证卡片", vch.get("n", 0) > 0, str(vch))
            check("凭证卡片显示后端给的凭证号",
                  bool(re.fullmatch(r"(记-\d{6}-\d{4}|期初-\d{4}|结转-\d{6}-\d{4})",
                                    vch.get("no", ""))),
                  vch.get("no", ""))
            check("凭证表列为「会计科目 / 借方金额 / 贷方金额」",
                  vch.get("cols") == ["会计科目", "借方金额", "贷方金额"], str(vch.get("cols")))
            check("凭证表有合计行且首列是「合计」",
                  bool(vch.get("foot")) and vch["foot"][0] == "合计", str(vch.get("foot")))
            check("凭证有摘要行", vch.get("desc", "").startswith("摘要："), vch.get("desc", ""))
            check("借贷两栏一行只落一边", vch.get("oneSided"), "同一行借贷栏同时有值")

            # 买卖凭证：科目名由后端合成成「资金账户·腿类型」（用户的模型里
            # 「分类 = 账户」⇒ 买卖只是同一个账户下「股票」与「现金」之间的移动），
            # 数量腿的副行写「数量 + 均价」而不是「原币 + 汇率」，
            # 摘要没填备注时自动生成。三样都只在真的有一笔买卖时才看得出来，先造一笔。
            http_json("POST", f"{base}/api/currencies",
                      {"code": "600519", "name": "贵州茅台", "kind": "stock"})
            _st, _tres = http_json("POST", f"{base}/api/transactions",
                                   {"type": "buy", "accountId": "a_cmb", "instrument": "600519",
                                    "amount": 16800, "qty": 10, "price": 1680,
                                    "date": "2026-09-14", "note": ""})
            check("买卖造数成功（后面三条断言都靠它）", _st == 201, f"{_st} {_tres}")
            section("3c. 买卖凭证（科目名 / 数量腿 / 摘要）")
            # 先绕一站再回来：同一 hash 的 Page.navigate 不会重新加载文档，
            # 而刚造的那笔买卖要重新拉一次 /api/journal/entries 才会出现在列表里。
            await visit(cdp, base, "#/dashboard", "总览")
            await visit(cdp, base, "#/settings/journal?period=all", "设置")
            trade = json.loads(await cdp.eval("""JSON.stringify((() => {
              const cards = [...document.querySelectorAll('#jr-list .voucher')];
              const desc = c => ((c.querySelector('.voucher-desc') || {}).textContent || '').trim();
              const one = cards.find(c => desc(c).startsWith('摘要：买入')) || null;
              return {
                n: cards.length,
                noEmpty: cards.every(c => !c.textContent.includes('(无摘要)')),
                desc: one ? desc(one) : '',
                legs: one ? [...one.querySelectorAll('.vch-acc')].map(e => e.textContent.trim()) : [],
                subs: one ? [...one.querySelectorAll('.vch-sub')].map(e => e.textContent.trim()) : [],
              };
            })())"""))
            check("凭证明细里没有一张「(无摘要)」的凭证", trade.get("noEmpty") and trade.get("n", 0) > 0,
                  str(trade)[:200])
            check("买卖没填备注 ⇒ 摘要自动生成（买入 10 股 贵州茅台）",
                  trade.get("desc") == "摘要：买入 10 股 贵州茅台", trade.get("desc", ""))
            _legs = trade.get("legs") or []
            _sfx = sorted(str(x).split("·")[-1] for x in _legs)
            check("买卖凭证的科目名 = 资金账户·腿类型（招行储蓄卡·股票 / ·现金）",
                  len(_legs) == 2 and _sfx == ["现金", "股票"]
                  and all(str(x).startswith("招行储蓄卡") for x in _legs),
                  str(_legs))
            check("数量腿的副行写「数量 + 均价」（不是「原币 + 汇率」）",
                  any("数量 10 股" in s and "均价 1680" in s for s in trade.get("subs", [])),
                  str(trade.get("subs")))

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

            # ---- 6. 新增账户：多币种钱包（母账户 + 每币种一条科目）----
            # 「一个真实世界账户 👉 账上 N 条科目」这套结构，UI 上没有父科目可选，
            # 全靠弹窗里的币种多选撑起来。这里把「选第二个币种 → 期初变两行 →
            # 保存 → 列表聚合成一张卡 → 卡内切币种」整条路点一遍。
            section("6. 新增账户（多币种钱包）")
            await visit(cdp, base, "#/accounts", "账户")
            await cdp.eval("window.__feErrs = [];")
            await cdp.eval("""document.querySelector('[data-act="new-account"]').click()""")
            await asyncio.sleep(1.0)
            form = json.loads(await cdp.eval("""JSON.stringify({
                open: document.querySelector('#modal-root').innerHTML.length > 300,
                hasParent: !!document.querySelector('#ac-parent'),
                chips: Array.from(document.querySelectorAll('#ac-cur-chips .pill')).map(p => p.dataset.code),
                active: Array.from(document.querySelectorAll('#ac-cur-chips .pill.active')).map(p => p.dataset.code),
                initRows: Array.from(document.querySelectorAll('#ac-init-rows [data-init]')).map(i => i.dataset.init),
                hasNewCur: !!document.querySelector('#nc-save'),
                typeShown: document.querySelector('#ac-type-wrap').style.display !== 'none',
                errs: (window.__feErrs||[]).slice(),
            })"""))
            check("「新增账户」弹出表单", form["open"])
            check("父科目下拉已经不存在（资产/负债账户的结构是固定的两层）",
                  not form["hasParent"])
            check("币种列出全量可选（可多选）", len(form["chips"]) >= 3, str(form["chips"]))
            check("默认选中基准币", form["active"] == ["CNY"], str(form["active"]))
            check("期初按币种分行", form["initRows"] == ["CNY"], str(form["initRows"]))
            check("币种区带「就地新建币种」入口", form["hasNewCur"])
            check("资金账户显示「账户类型」", form["typeShown"])
            check("打开表单无 JS 异常", not form["errs"], str(form["errs"][:2]))

            # 五个性质 tab 是弹窗的「第一问」：换 tab 就是换树，字段跟着换形态
            await cdp.eval("""document.querySelector('#ac-natures .pill[data-nature="liability"]').click()""")
            await asyncio.sleep(0.4)
            liab = json.loads(await cdp.eval("""JSON.stringify({
                active: (document.querySelector('#ac-natures .pill.active') || {}).dataset.nature,
                types: Array.from(document.querySelectorAll('#ac-type option')).map(o => o.textContent),
                initLbl: (document.querySelector('#ac-init-lbl') || {}).textContent || '',
                curShown: document.querySelector('#ac-cur-wrap').style.display !== 'none',
                errs: (window.__feErrs||[]).slice(),
            })"""))
            check("点「负债」tab 就把树换到负债树", liab["active"] == "liability", str(liab))
            check("负债树只给负债类账户类型（信用卡 / 贷款）",
                  "信用卡" in liab["types"] and "储蓄卡" not in liab["types"], str(liab["types"]))
            check("负债树把期初措辞改成「初始欠款」",
                  liab["initLbl"].startswith("初始欠款"), liab["initLbl"])
            check("负债同样是资金账户形态（币种区照常）", liab["curShown"], str(liab))
            check("换 tab 无 JS 异常", not liab["errs"], str(liab["errs"][:2]))

            await cdp.eval("""document.querySelector('#ac-natures .pill[data-nature="asset"]').click()""")
            await asyncio.sleep(0.4)
            back_asset = json.loads(await cdp.eval("""JSON.stringify({
                active: (document.querySelector('#ac-natures .pill.active') || {}).dataset.nature,
                types: Array.from(document.querySelectorAll('#ac-type option')).map(o => o.textContent),
            })"""))
            check("点回「资产」tab 又回到资产树", back_asset["active"] == "asset", str(back_asset))
            check("资产树不给负债类账户类型",
                  "储蓄卡" in back_asset["types"] and "信用卡" not in back_asset["types"],
                  str(back_asset["types"]))

            # 多选一个币种 → 期初应当**变成两行**（一个币种一笔期初）
            second = [c for c in form["chips"] if c != "CNY"][0]
            await cdp.eval(
                f"""document.querySelector('#ac-cur-chips .pill[data-code="{second}"]').click()""")
            await asyncio.sleep(0.4)
            two = json.loads(await cdp.eval("""JSON.stringify({
                rows: Array.from(document.querySelectorAll('#ac-init-rows [data-init]')).map(i => i.dataset.init),
                hint: (document.querySelector('#ac-hint') || {}).textContent || '',
                errs: (window.__feErrs||[]).slice(),
            })"""))
            check(f"多选 {second} 后期初变成两行", sorted(two["rows"]) == sorted(["CNY", second]), str(two["rows"]))
            _hint = two["hint"].split("币种科目：")[-1]
            check(f"提示里列出了将建的 {len(two['rows'])} 个币种科目",
                  _hint.count("·") == len(two["rows"]), two["hint"][:80])
            check("多选币种无 JS 异常", not two["errs"], str(two["errs"][:2]))

            # 只剩一个时不允许再取消：至少一个币种是后端认可的硬约束
            await cdp.eval("""document.querySelector('#ac-cur-chips .pill[data-code="CNY"]').click()""")
            await asyncio.sleep(0.3)
            await cdp.eval(f"""document.querySelector('#ac-cur-chips .pill[data-code="{second}"]').click()""")
            await asyncio.sleep(0.3)
            guard = json.loads(await cdp.eval("""JSON.stringify({
                active: Array.from(document.querySelectorAll('#ac-cur-chips .pill.active')).map(p => p.dataset.code),
                rows: Array.from(document.querySelectorAll('#ac-init-rows [data-init]')).map(i => i.dataset.init),
            })"""))
            check("最后一个币种不允许取消勾选", len(guard["active"]) == 1, str(guard["active"]))

            await cdp.eval(f"""(function(){{
                var n = document.querySelector('#ac-name');
                n.value = 'E2E双币账户'; n.dispatchEvent(new Event('input', {{bubbles:true}}));
                if (!document.querySelector('#ac-cur-chips .pill[data-code="CNY"]').classList.contains('active'))
                    document.querySelector('#ac-cur-chips .pill[data-code="CNY"]').click();
                document.querySelector('[data-init="CNY"]').value = '1234.5';
                document.querySelector('[data-init="{second}"]').value = '20';
            }})()""")
            await asyncio.sleep(0.3)
            await cdp.eval("document.querySelector('#ac-save').click()")
            await asyncio.sleep(2.5)
            _, acc_rows = http_json("GET", f"{base}/api/accounts")
            wallets = [a for a in acc_rows if (a.get("metaData") or {}).get("wallet")]
            e2e_wallet = next((w for w in wallets if w["name"] == "E2E双币账户"), None)
            check("保存后生成一个母账户", e2e_wallet is not None, str([w["name"] for w in wallets][-3:]))
            if e2e_wallet:
                kids = [a for a in acc_rows if a.get("parentId") == e2e_wallet["id"]]
                check("母账户下站着两条币种科目", len(kids) == 2, str([k["currency"] for k in kids]))
                check("子名字 = 母名 · 币种",
                      all(k["name"].startswith("E2E双币账户 · ") for k in kids), str([k["name"] for k in kids]))
                check("期初按币种各自落库",
                      {k["currency"]: k["initialBalance"] for k in kids} == {"CNY": 1234.5, second: 20},
                      str({k["currency"]: k["initialBalance"] for k in kids}))
                check("母账户自身期初恒为 0", e2e_wallet["initialBalance"] == 0, e2e_wallet["initialBalance"])

            # 列表层：一个账户一张卡，卡内切币种
            await visit(cdp, base, "#/accounts", "账户")
            await cdp.eval("window.__feErrs = [];")
            await asyncio.sleep(0.8)
            card = json.loads(await cdp.eval("""(function(){
                var card = Array.from(document.querySelectorAll('.acc-card'))
                    .find(c => c.getAttribute('data-wallet'));
                if (!card) return JSON.stringify({found:false});
                var pills = Array.from(card.querySelectorAll('[data-act="wallet-cur"]'));
                return JSON.stringify({
                    found: true,
                    name: card.querySelector('.name').textContent,
                    pills: pills.map(p => p.dataset.cur),
                    active: (card.querySelector('[data-act="wallet-cur"].active') || {}).dataset,
                    total: card.querySelectorAll('.bal')[1].textContent,
                    errs: (window.__feErrs||[]).slice(),
                });
            })()"""))
            check("账户页按钱包出卡", card["found"])
            check("卡上有币种切换条", len(card.get("pills", [])) >= 1, str(card.get("pills")))
            check("卡上给出整户折本位合计", bool(card.get("total")), str(card.get("total")))

            multi = json.loads(await cdp.eval("""(function(){
                var card = Array.from(document.querySelectorAll('.acc-card'))
                    .find(c => c.querySelectorAll('[data-act="wallet-cur"]').length > 1);
                return JSON.stringify(card ? {id: card.getAttribute('data-wallet'), found:true} : {found:false});
            })()"""))
            check("多币种账户确实有一张卡带多个币种", multi["found"])
            if multi["found"]:
                await cdp.eval(f"""(function(){{
                    var card = document.querySelector('.acc-card[data-wallet="{multi['id']}"]');
                    var pills = card.querySelectorAll('[data-act="wallet-cur"]');
                    pills[pills.length - 1].click();
                }})()""")
                await asyncio.sleep(0.8)
                after = json.loads(await cdp.eval(f"""(function(){{
                    var card = document.querySelector('.acc-card[data-wallet="{multi['id']}"]');
                    return JSON.stringify({{
                        active: (card.querySelector('[data-act="wallet-cur"].active') || {{}}).dataset.cur,
                        errs: (window.__feErrs||[]).slice(),
                    }});
                }})()"""))
                check("点第二个币种就把卡片切过去了", bool(after.get("active")), str(after))
                check("切币种无 JS 异常", not after.get("errs"), str(after.get("errs")[:2]))

            # 同一张表单还要能建收支分类 —— 性质由弹窗里的五个 tab 决定
            await cdp.eval("""(function(){
                document.querySelector('#modal-root').innerHTML='';
                import('/js/forms/account.js').then(m => m.openAccountForm(null, {nature:'expense'}));
            })()""")
            await asyncio.sleep(1.2)
            cat = json.loads(await cdp.eval("""JSON.stringify({
                title: (document.querySelector('#modal-root .modal-h h3') || {}).textContent || '',
                natures: Array.from(document.querySelectorAll('#ac-natures .pill')).map(p => p.textContent.trim()),
                active: ((document.querySelector('#ac-natures .pill.active') || {}).textContent || '').trim(),
                curShown: document.querySelector('#ac-cur-wrap').style.display !== 'none',
                initShown: document.querySelector('#ac-init-wrap').style.display !== 'none',
                typeShown: document.querySelector('#ac-type-wrap').style.display !== 'none',
                cycleShown: document.querySelector('#ac-cycle-wrap').style.display !== 'none',
                errs: (window.__feErrs||[]).slice(),
            })"""))
            check("弹窗带齐五大性质 tab（资产 / 负债 / 权益 / 收入 / 支出）",
                  cat["natures"] == ["资产", "负债", "权益", "收入", "支出"], str(cat["natures"]))
            check("按调用方给的性质预选中 tab", cat["active"] == "支出", str(cat["active"]))
            check("分类形态标题是「新增分类」", cat["title"] == "新增分类", cat["title"])
            check("分类形态收起全部资金字段（币种 / 期初 / 类型 / 账单周期）",
                  not (cat["curShown"] or cat["initShown"] or cat["typeShown"] or cat["cycleShown"]),
                  str(cat))
            check("切换表单形态无 JS 异常", not cat["errs"], str(cat["errs"][:2]))
            await cdp.eval("""(function(){
                var n = document.querySelector('#ac-name');
                n.value = 'E2E外卖'; n.dispatchEvent(new Event('input', {bubbles:true}));
                document.querySelector('#ac-save').click();
            })()""")
            await asyncio.sleep(2.5)
            _, meta2 = http_json("GET", f"{base}/api/meta")
            names2 = [c["lbl"] for c in meta2["categories"]["expense"]]
            check("保存后成为支出树的正式分类", "E2E外卖" in names2, str(names2[:8]))
            errs2 = json.loads(await cdp.eval("JSON.stringify({errs:(window.__feErrs||[]).slice()})"))
            check("保存全流程无 JS 异常", not errs2["errs"], str(errs2["errs"][:2]))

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


async def wait_boot(cdp, timeout: float = 20.0, interval: float = 0.25) -> dict:
    """等首屏真正渲染完再断言，返回最后一次探测结果。

    ⚠️ **不要用固定的 `asyncio.sleep(n)` 代替它。** 原来这里是 `sleep(1.5)`：
    机器一忙（连跑多轮、后台还有别的任务、冷启动第一次拉快照），1.5 秒就不够，
    表现为**随机**的「侧栏渲染出 8 个一级菜单 | 实际 0」「侧栏脚注账户数已回填 | 账户 —」
    —— 断言没错，只是采样早于渲染，却会被读成「前端坏了」。
    这里改成轮询到「侧栏 / 脚注账户数 / 视图内容」三样都就位；
    出现 JS 异常则立即返回，让「首屏无 JS 异常」那条尽快报出来，不必白等。
    """
    deadline = time.time() + timeout
    snap: dict = {}
    while time.time() < deadline:
        snap = json.loads(await cdp.eval(PROBE))
        if snap.get("errs"):
            return snap
        if snap.get("nav") == 8 and "—" not in snap.get("footAcc", "") and snap.get("len", 0) > 80:
            return snap
        await asyncio.sleep(interval)
    return snap


def main() -> None:
    ap = argparse.ArgumentParser(description="LedgerArk · 前端渲染冒烟")
    ap.add_argument("--base", default="", help="已运行的服务地址；留空则自起临时后端")
    ap.add_argument("--keep", action="store_true", help="保留临时目录")
    args = ap.parse_args()

    if not (CHROME and pathlib.Path(CHROME).exists()):
        print(f"未找到 Chrome：{CHROME or '(未探测到)'}")
        print(f"请安装 Chrome，或用环境变量指定可执行文件：")
        print(f'  macOS/Linux  {CHROME_ENV}="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" '
              f"python frontend/tests/e2e_test.py")
        print(f'  Windows      set {CHROME_ENV}=C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe '
              f"&& python frontend/tests/e2e_test.py")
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
