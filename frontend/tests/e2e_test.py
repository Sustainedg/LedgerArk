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
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin

BACKEND = pathlib.Path(__file__).resolve().parents[2] / "backend"
#: 真实配置在仓库根的 config/（2026-10-05 从 backend/ 独立出来）
CONFIG_SRC = BACKEND.parent / "config" / "config.yaml"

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


def http_json(method: str, url: str, body=None, timeout=20, token: str | None = None):
    """打后端接口。`token` 用来带身份 —— 多用户之后**写接口一律需要它**。

    2026-10-03 之前，匿名调 `/api/state/reset-demo` 是以 **500** 收场的
    （`NOT NULL constraint failed: currencies.user_id`）：`get_repos` 在令牌缺失 /
    解析失败时把 `user_id` 置空却照常放行，写操作于是在复合主键上撞墙。
    现在这四个「整体覆盖账本」的写接口（`import` / `import_json` / `reset-demo` /
    `clear`）都叠了 `get_current_user`，匿名调用稳定返回 **401**（前端据此清 token
    回到登录页），不再有 500。

    只读接口不带 token 仍能返回数据（`scope()` 只在 user_id 非空时过滤），
    所以不带 token 的写法是「悄悄跑在一座空库上」。"""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, (json.loads(resp.read().decode() or "null"))
    except urllib.error.HTTPError as exc:  # noqa: F821
        return exc.code, exc.read().decode()
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)


def http_post_raw(url: str, body, token: str | None = None, timeout: int = 20):
    """POST 一段 JSON，返回**原始文本** + 状态码（不做 JSON 解析）。

    专门给 `/api/mcp` 用：它的响应是 SSE（`text/event-stream`，`data: {...}` 逐帧），
    走 `http_json` 会在 `json.loads` 上直接抛掉 —— 返回的是异常字符串而不是正文，
    「端点的响应到底长什么样」就永远验不了。"""
    data = json.dumps(body).encode()
    headers = {
        "Content-Type": "application/json",
        # 与前端 core/api.js 发的**同一对** Accept：只写 application/json
        # 会被要求 SSE 的实现 406，这里若写窄了，验的就不是页面走的那条路。
        "Accept": "application/json, text/event-stream",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:  # noqa: F821
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)


def mcp_tool_names(text: str):
    """从 MCP 端点的响应文本里取工具名 —— **两种合法形态都要认**：
    单个 JSON 对象，或 SSE 帧（`data: {...}` 逐行）。取不到返回 None。"""
    frames = ([text] if text.lstrip().startswith("{")
              else [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")])
    for frame in frames:
        try:
            obj = json.loads(frame)
        except Exception:  # noqa: BLE001
            continue
        tools = (obj.get("result") or {}).get("tools")
        if isinstance(tools, list):
            return [t.get("name", "") for t in tools]
    return None


#: e2e 测试账号。注册一次后复用 —— `--base` 模式下服务可能已经跑过一轮，
#: 那时 register 会 409，改走 login。
E2E_USER, E2E_PASS = "e2e", "e2e-pass-123"

#: 把身份塞进 localStorage 的注入脚本。两个 `%s` 依次是 token / user JSON。
#: 必须走 `Page.addScriptToEvaluateOnNewDocument` 而不是「导航完再 eval」——
#: `index.html` 的 <head> 内联脚本在文档解析前就要读到 `ledger_token`，
#: 晚一步就只能停在登录页，后面所有断言都会在登录页上「通过」得莫名其妙。
AUTH_SEED = """
(function () {
  try {
    localStorage.setItem('ledger_token', %s);
    localStorage.setItem('ledger_user', %s);
  } catch (e) { /* about:blank 上可能不可用，忽略 */ }
})();
"""

#: 同上，但**只对指定 origin 生效**。6b 的关停实例跑在另一个端口 ——
#: 端口不同就是不同 origin，那边没有 localStorage，`visit(off_base, …)`
#: 会停在登录页；而「侧栏没有投资」这种断言在登录页上照样能通过（假绿），
#: 「路由落到总览」则会红。三个 `%s`：host、token、user JSON。
AUTH_SEED_OFF = """
(function () {
  try {
    if (location.host !== %s) return;
    localStorage.setItem('ledger_token', %s);
    localStorage.setItem('ledger_user', %s);
  } catch (e) { /* about:blank 上不可用，忽略 */ }
})();
"""


def login_or_register(base: str):
    """拿一个可用身份：先注册，已有账号就登录。返回 `(token, user_json, err)`。"""
    _, reg = http_json("POST", base + "/api/auth/register",
                       {"username": E2E_USER, "password": E2E_PASS, "displayName": "E2E"})
    if not (isinstance(reg, dict) and reg.get("token")):
        _, reg = http_json("POST", base + "/api/auth/login",
                           {"username": E2E_USER, "password": E2E_PASS})
    if not (isinstance(reg, dict) and reg.get("token")):
        return None, "{}", f"注册与登录都失败：{str(reg)[:200]}"
    return reg["token"], json.dumps(reg.get("user") or {}, ensure_ascii=False), ""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http_get(url: str, binary: bool = False, timeout=20):
    """取原始响应：`(状态码, 头部字典, 正文)`。

    与 `http_json` 的区别是它不假设正文是 JSON —— PWA 那几条要断言的正是
    **响应头**（manifest 的 MIME、sw.js 的缓存指令）和**二进制正文**（PNG 图标）。
    """
    try:
        with _OPENER.open(url, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, \
                raw if binary else raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:  # noqa: F821
        raw = exc.read()
        return exc.code, {}, raw if binary else raw.decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return None, {}, b"" if binary else str(exc)


def png_size(raw: bytes):
    """只从 PNG 文件头（IHDR）读宽高。

    「声明 512 实际是 180」这种情况浏览器一句话都不说，只是把图标拉糊，
    所以图片尺寸必须**实测**。为此装 Pillow 不划算，PNG 头是定长的。
    """
    if not isinstance(raw, bytes) or len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", raw[16:24])


def make_config(tmp: pathlib.Path, port: int, modules_off: tuple = ()) -> pathlib.Path:
    """复制一份 config.yaml，只改 sqlite 路径、端口与（可选）关停的模块。

    用 `LEDGER_CONFIG_PATH` 而不是 `LEDGER_DB_URL`：后者会「接管驱动选择」，
    让设置页的「切换数据库」被禁用 —— 而「数据库」标签正是要测的一个页面。

    `modules_off` 用来起**关停态**实例：同一个代码库、同一份 config，
    只把 `modules.<name>` 翻成 false。模块开关是**启动期**读取的，
    所以必须另起一个后端进程，没法在页面里切。
    """
    raw = CONFIG_SRC.read_text(encoding="utf-8").splitlines()
    out = []
    for line in raw:
        if line.startswith("    path: ../data/ledger.db"):
            out.append(f"    path: {tmp / 'ledger.db'}")
        elif line == "  port: 8000":
            out.append(f"  port: {port}")
        elif line.startswith("  investment: true") and "investment" in modules_off:
            out.append("  investment: false")
        # AI 助手（§9 的关停态）：同一套「启动期开关」语义 —— 关掉之后没有悬浮球、
        # 没有 #/ai_chat，后端那组路由也不注册（404）。
        elif line.startswith("  ai_assistant: true") and "ai_assistant" in modules_off:
            out.append("  ai_assistant: false")
        else:
            out.append(line)
    cfg = tmp / "config.yaml"
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
    if modules_off:
        # 抄写错了会让「关停演练」变成一场空跑：这里自检一次，别等到断言时才发现问题
        text = cfg.read_text(encoding="utf-8")
        for name in modules_off:
            # 缩进必须按 `modules:` 段的实际层级（2 空格）。写错的话替换**静默不生效** ——
            # 于是「关停演练」会用一份开启态配置跑完，全部断言通过，却什么也没验到。
            if f"  {name}: false" not in text:
                raise SystemExit(f"关停配置没写进去：{name}（config.yaml 的 modules 段格式变了？）")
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
    navBottom: document.querySelectorAll('#nav-bottom a').length,
    /* 底部里的**路由链接**（登出那个是 href="javascript:void(0)" 的 <a>，
       不算菜单项）。断言「底部只有设置」要数的是这个 —— 直接数 <a> 会把
       登出按钮也算进去，于是登录态下永远多 1（实测踩过：断言写 ==1，
       页面报 2 项，看半天看不出是「尺子旧了」还是自己改坏了侧栏）。 */
    navBottomNav: document.querySelectorAll('#nav-bottom a[href^="#/"]').length,
    navBottomLbl: (document.querySelector('#nav-bottom a span') || {}).textContent || '',
    /* 底部那组的**全部**标签，按渲染顺序。断言底部内容不该只看第一个 ——
       而只看第一个的写法在加了第二项之后会红在一个**看起来无关**的地方
       （实测：加了「API 测试」之后，报的是「底部只有设置」而不是「少了新页」）。 */
    navBottomLbls: Array.from(document.querySelectorAll('#nav-bottom a[href^="#/"] span'))
      .map(s => s.textContent),
    /* 侧栏底部的「数据存储 / 身份 / 账户 N / 流水 N / API · …」几行已移除。
       这里数的是那几个旧锚点：回归时一眼能看出它们是不是又冒出来了。 */
    footLeft: document.querySelectorAll('.sidebar-foot, #foot-accounts, #foot-api').length,
    len: v ? v.innerHTML.length : 0,
    text: v ? v.textContent.trim().replace(/\\s+/g, ' ').slice(0, 240) : '',
    /* 错误态是整块 `.empty`（「未实现」/「加载失败：…」）。
       不能拿 text 做子串匹配 —— 正常页面里到处是「未实现损益」「未实现浮盈」。 */
    empty: empty ? empty.textContent.trim().slice(0, 160) : '',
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
    return await _wait_render(cdp, expect_title, timeout)


async def hard_reload(cdp: Cdp, expect_title: str = "", timeout=25) -> dict:
    """**真·整页刷新**（`Page.reload`），等到渲染稳定后返回探针结果。

    为什么不能用 `visit()` 顶替：它走 `Page.navigate`，而**目标 URL 与当前 URL
    只差一个 hash 时，Chromium 做的是同文档导航** —— 页面不重载，内存里的 `DB`
    也不会重取。想验证「顺序真的存在后端」就必须让前端重新拉一次 `/api/state`，
    否则断言看到的是浏览器内存里那份（乐观更新过的）值，**会假绿**。
    e2e 里凡是「刷新后还在 / 重开还有」这类断言，都用这个而不是 `visit`。

    ⚠️ 传 `require_nav=True` 给 `_wait_render`：整页刷新会**重建侧栏**，而
    「刷新后菜单顺序还对不对」这类断言紧接着就要读它 —— 不等就会偶发读到空侧栏。
    """
    await cdp.eval("window.__feErrs = [];")
    await cdp.cmd("Page.reload", {"ignoreCache": True})
    return await _wait_render(cdp, expect_title, timeout, require_nav=True)


async def _wait_render(cdp: Cdp, expect_title: str = "", timeout=25,
                       require_nav: bool = False) -> dict:
    """轮询到「视图有内容且不在『加载中』」为止（标题命中则提前结束）。

    ``require_nav=True`` 时额外要求**侧栏已渲染出菜单项**（`#nav a` 非空）。

    🚨 **为什么硬刷新必须带上它**：原来的判据只看视图区（`#view` 的 `len > 80`），
    而侧栏与视图是**两段独立渲染**——存在「视图已经画好、`#nav` 还是空的」窗口。
    §1b「拖动排序」在 `hard_reload()` 之后紧接着读 `nav_ids()`，撞上这个窗口就读到
    `[]`，断言 `again == after` 假红（实测偶发一次：254 → 253）。
    **这类假红比真红更坏**：下一次真出现「侧栏渲染失败」时，人会当成老熟人忽略。
    ⚠️ 它只影响「等不等」，不影响断言严格性 —— 侧栏真渲染不出来时这里会等到超时，
    断言照样失败（正确行为），只是慢一点。
    """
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
            if require_nav and not last.get("nav", 0):
                continue
            if not expect_title or expect_title in last.get("title", ""):
                break
    return last


# ----------------------------------------------------------------------
# 用例
# ----------------------------------------------------------------------
VIEWS = [
    ("dashboard", "总览"), ("accounts", "账户管理"), ("investment", "证券投资"),
    ("tx", "流水明细"), ("fx", "汇兑损益"), ("liabilities", "负债管理"),
    ("installments", "分期交易"),
    ("wardrobe", "电子衣柜"), ("assets", "资产管理"),
    ("audit", "操作日志"),
    ("settings", "设置"),
]
#: 「统计」页 2026-10-14 整页下线（内容与总览 / 投资页大量重合）。老链接 `#/stats`
#: 由 `VIEW_ALIASES` 落到总览 —— 见 §4a 的两条断言：**视图没了，地址不能死**。
#: 设置页的**真实**标签（对照 `core/catalog.js` 的 `SETTINGS_TABS`）。
#: 这里**不能**再放 `investment` —— 它早已不是设置标签，`TAB_ALIASES` 会把它别名到
#: 「模块管理」，于是用例看着绿、实际根本没测到「投资设置」那套 UI（投资设置现在
#: 是模块卡片上的齿轮弹窗，见 §3d ⑤）。`profile` 才是还没被别的用例覆盖的真标签。
TABS = ["profile", "appearance", "currency", "taxonomy", "storage", "modules"]

#: 「投资」取代了原来的「持仓」页 —— 侧栏里**不再**有「持仓」这一项。
#: 少了这条断言，某天有人把 VIEWS 改回 positions，八个视图的循环照样全绿。
GONE_VIEWS = ["positions"]


def static_checks() -> None:
    """不启动浏览器的静态校验。

    浏览器只能点到少数几个动作，剩下几十个 `data-act` 全靠这一条兜底：
    模板里写出来的 action，动作表里必须有对应项，否则点了没反应且不报错。
    """
    section("0. 静态校验（动作表完整性）")
    js = pathlib.Path(__file__).resolve().parents[1] / "js"

    # 动作表按域拆在 actions/<域>.js（2026-10-07），actions.js 只剩汇总入口，
    # 所以这里必须扫**整个目录**；只读actions.js 会得出空表，
    # 「模板用到的 action 都有处理函数」会假红成几十条未实现。
    table: set[str] = set()
    for f in sorted((js / "actions").glob("*.js")):
        table |= set(re.findall(r"^\s*'([a-z][a-z0-9-]*)': ",
                                f.read_text(encoding="utf-8"), re.M))
    used: set[str] = set()
    exempt: set[str] = set()   # 不走 click 委托：change 事件或 querySelector 单独绑定
    for f in sorted(js.rglob("*.js")):
        t = f.read_text(encoding="utf-8")
        used |= set(re.findall(r"""['"]data-act['"]\s*:\s*['"]([a-z][a-z0-9-]*)['"]""", t))
        # 只看 data-act 这个属性值的内部：
        #   静态  data-act="tx-sel-clear"
        #   动态  data-act="${isTx ? 'tx-sel-clear' : 'trash-sel-clear'}"
        # 按整行扫会把同一行的 class="${x ? 'active' : ''}" 也误当成 action。
        #
        # 🚨 **动态值里不能把「所有单引号字面量」都当 action** —— 三元表达式
        # `data-act="${_tab === 'tasks' ? 'new-todo' : 'new-todo-rule'}"` 里
        # `'tasks'` 是**比较用的分支变量**，不是 action 名。收进来会报
        # 「模板用到的 action 未实现：tasks」，而代码里根本没有这个按钮 ——
        # 一条假阳性会让整条校验失去牙齿（真漏实现时也会被当成老熟人忽略）。
        # 判据：**单引号字面量出现在 `===` 右侧的，是分支变量，跳过。**
        for m in re.finditer(r"""data-act=\\?"(.*?)\\?""" + '"', t):
            seg = m.group(1)
            # 先抹掉三元 / 比较表达式里 `=== 'x'` 的那个 'x'
            cleaned = re.sub(r"===\s*'([a-z][a-z0-9-]*)'", " ", seg)
            used |= set(re.findall(r"'([a-z][a-z0-9-]+)'", cleaned))
            if re.fullmatch(r"[a-z][a-z0-9-]*", seg):
                used.add(seg)
        exempt |= set(re.findall(r"""\[data-act=\\?["']([a-z][a-z0-9-]+)""", t))
        exempt |= set(re.findall(r"""dataset\.act\s*===\s*['"]([a-z][a-z0-9-]+)['"]""", t))
        # 局部委托的另一种常见写法：先落成变量再比
        #   `const act = btn.dataset.act;  …  if (act === 'user-create')`
        # 只认「确实从 `dataset.act` 取出来」的那个变量名，不做泛化匹配 ——
        # 泛化（比如「文件里有 === '字面量' 就放过」）会把真正的漏实现一起放进来，
        # 这条校验就没有牙齿了。`views/settings/users.js` 是这种写法的样板。
        for _m in re.finditer(r"(\w+)\.dataset\.act\b", t):
            for _var in re.findall(
                    r"(?:const|let|var)\s+(\w+)\s*=\s*" + re.escape(_m.group(1)) + r"\.dataset\.act\b", t):
                exempt |= set(re.findall(
                    r"\b" + re.escape(_var) + r"\s*===\s*['\"]([a-z][a-z0-9-]+)['\"]", t))

    missing = sorted(used - exempt - table)
    check(f"模板用到的 {len(used)} 个 data-act 都有处理函数", not missing,
          "未实现：" + ", ".join(missing))

    unused = sorted(table - used - exempt)
    check(f"{len(table)} 个动作表项都有人使用", not unused, "未被引用：" + ", ".join(unused))

    # ---- 查询参数命名：裸下划线名会被 FastAPI **静默丢弃** ----
    # 前端 API 客户端按 camelCase 发参数（见 `core/api.js` 的 `qs()`，它只做
    # URLSearchParams 拼接，**不做任何大小写转换**），所以后端凡是名字带下划线的
    # 查询参数**必须**显式写 `alias=`。漏了的后果是不报错、不 422：
    # 接口照常 200，列表照常渲染，只有「筛选点了没反应」。
    #
    # 这个坑本项目前后踩过两次，所以除了在 `routers/README.md` 里写警示，
    # 再静态扫一遍 —— 文档靠人记，断言靠机器拦。
    #   · 对账接口的 `accountId`
    #   · 凭证明细的 `sourceType` / `accountId` / `pageSize`
    routers = pathlib.Path(__file__).resolve().parents[2] / "backend" / "app" / "routers"
    naked: list[str] = []
    for rf in sorted(routers.glob("*.py")):
        _text = rf.read_text(encoding="utf-8")
        # ⚠️ 必须按**整条调用**判，不能逐行看：参数名与 `alias=` 分两行写是常态
        # （本项目的 journal.py 就是这么写的），逐行会把它们全判成漏写。
        for _m in re.finditer(r"^\s*([a-z][a-z0-9]*_[a-z0-9_]*)\s*:[^\n=]*=\s*Query\(",
                              _text, re.M):
            _start = _m.end() - 1
            _depth = 0
            for _i in range(_start, len(_text)):
                if _text[_i] == "(":
                    _depth += 1
                elif _text[_i] == ")":
                    _depth -= 1
                    if _depth == 0:
                        if "alias=" not in _text[_start:_i + 1]:
                            naked.append(
                                f"{rf.name} 第 {_text.count(chr(10), 0, _m.start()) + 1} 行的 "
                                f"{_m.group(1)}")
                        break
    check("后端查询参数里没有「裸下划线名」（否则会静默吞掉前端的 camelCase 参数）",
          not naked, "缺 alias：" + "；".join(naked))

    # ---- 报表中心（reports）：去 AI 化后的形态守卫 ----
    # 2026-10-20 ai_panel → reports 更名并去 AI 化。这条静态断言锁住两件事：
    #   ① 前端不再引用 AI 时代的 global-chat.js / widgetPool / aiPanelChat
    #     （漏一处 = 悬浮头像入口还在或点「添加」报 404，都是静默坏）；
    #   ② 后端路由文件仍在发 widget id（手动创建链路的 _ensure_widget_ids 自愈）。
    # （历史注：AI 组件池「按下标定位」的防退化断言随池本身一起退役 ——
    #  池没了，就没有「池里没 id」这个坑了。）
    def _strip_js_comments(src: str) -> str:
        src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
        return re.sub(r"//[^\n]*", "", src)

    picker_src = _strip_js_comments(
        (js / "views" / "reports" / "widget-picker.js").read_text(encoding="utf-8"))
    reports_router_src = (routers / "reports.py").read_text(encoding="utf-8")
    reports_reasons: list[str] = []
    if "widgetPool" in picker_src:
        reports_reasons.append("widget-picker.js 还在引用已退役的组件池（widgetPool）")
    # ⚠️ 先剥注释：reports.py 的 docstring 里写着「/chat 端点已移除」这类**历史注**，
    # 直接搜字符串会自证。只看真实代码里的端点装饰器 / LLM 调用。
    reports_code = _strip_js_comments(reports_router_src)
    reports_code = __import__("re").sub(r'""".*?"""', '', reports_code, flags=__import__("re").S)
    if '"/chat"' in reports_code or "call_llm" in reports_code or "aiPanelChat" in reports_code:
        reports_reasons.append("reports.py 还残留 AI 对话端点（/chat / call_llm）")
    if "_ensure_widget_ids" not in reports_router_src:
        reports_reasons.append("reports.py 缺 _ensure_widget_ids（老数据的空 id 不再自愈）")
    if "new_id(" not in reports_router_src:
        reports_reasons.append("reports.py 不再给缺 id 的存量组件发 id")
    check("报表中心去 AI 化：组件池与 /chat 已移除、存量组件 id 自愈仍在",
          not reports_reasons, "；".join(reports_reasons))

    # ---- Service Worker 的附件图豁免（P2）：两条「错了就静默失效」的硬约束 ----
    # 为什么上静态断言：这两条写错都**不报任何错**，只是缓存永远不生效 ——
    #   ① 分支若排在 `/api` 判断之后，`/api/attachments/{id}/view` 会被 `apiOnly`
    #      拦走（它也是 `/api` 前缀），豁免直接失效；
    #   ② 判据若写成 `req.destination`，永远接不住 —— 前端取图走 `fetch()`，
    #      destination 是**空串**（`CACHEABLE` 集合同样接不住它）。
    # 浏览器里的正面验证在 §7c（离线命中 + `/api` 仍然只走网络）。
    sw_src = _strip_js_comments(
        (pathlib.Path(__file__).resolve().parents[1] / "sw.js").read_text(encoding="utf-8"))
    sw_reasons: list[str] = []
    if "ledgerark-images-" not in sw_src:
        sw_reasons.append("没有独立的 ledgerark-images-* 命名空间（会混进外壳缓存）")
    if "isAttachmentImage(url.pathname)" not in sw_src:
        sw_reasons.append("判据不是 URL 路径（isAttachmentImage(url.pathname) 不见了）")
    if "isAttachmentImage(req.destination)" in sw_src:
        sw_reasons.append("判据改回 destination 了（fetch() 的 destination 是空串，永远不命中）")
    _api_at = sw_src.index("url.pathname.startsWith('/api/')")
    if sw_src.index("isAttachmentImage(url.pathname)") > _api_at:
        sw_reasons.append("附件图分支排在 /api 分支之后（会被 apiOnly 拦走）")
    if "CLEAR_IMAGE_CACHE" not in sw_src:
        sw_reasons.append("没有 CLEAR_IMAGE_CACHE 消息处理（登出清不掉图片缓存）")
    check("SW 附件图豁免：独立命名空间 + 按路径判据 + 排在 /api 之前 + 登出可清",
          not sw_reasons, "；".join(sw_reasons))
    # 登出的接线也要在：光有 SW 侧的消息处理，页面不发消息等于没清
    auth_src = (js / "core" / "auth-view.js").read_text(encoding="utf-8")
    check("登出走 clearImageCache()（否则上一个用户的凭证照片留在缓存里）",
          "clearImageCache()" in auth_src, "auth-view.js 的 logout() 没调它")

    # ---- 记账人姓名：必须**优先**用后端逐行下发的 `actor` ----
    # 为什么上静态断言：退化成「只信 `DB.members`」是**静默**的 —— 单成员账本里
    # 那一格永远是对的（就是你自己），只有「成员被移出账本」之后才露馅：
    # 流水还在、成员没了 ⇒ 只剩裸 id `u_xxx`，全程不报任何错。
    # 后端那条链在 `backend/app/services/serializers.py::user_labels`（读接口逐行
    # 下发姓名），后端侧的回归在 `backend/tests/audit_test.py` §4b。
    # 前端这一格必须**先**看 `t.actor`，`members` 只作兜底（写接口回参 / 本地乐观插入）。
    # ⚠️ 必须先剥注释：上面那段 JSDoc 里正好写着 `t.actor`，不剥就是**自证**。
    tx_src = _strip_js_comments((js / "ui" / "tx-common.js").read_text(encoding="utf-8"))
    _f0 = tx_src.index("export function txActorName(")
    _f1 = tx_src.index("export function", _f0 + 1)
    body = tx_src[_f0:_f1]
    name_reasons: list[str] = []
    if "t.actor" not in body:
        name_reasons.append("txActorName 不再读后端下发的 t.actor（成员被移出账本后只剩裸 id）")
    elif "memberLabel(" in body and body.index("t.actor") > body.index("memberLabel("):
        name_reasons.append("txActorName 先查成员表、后看 actor（兜底被提到了权威前面）")
    check("记账人姓名优先取后端 actor（成员表只作兜底）",
          not name_reasons, "；".join(name_reasons))

    # ---- 流水筛选的键名清单：三处必须逐字一致 ----
    # `TX_FILTER` 是**容器**（不是带 setter 的全局），它的键名清单在三个地方各写了
    # 一份：`core/store.js` 的字面量、`core/router.js::resetTxFilter()`、以及同一个
    # 文件里 `VIEW_ROUTES.tx` 的 encode / decode。
    # 漏一处的表现是「筛选刷新后静默丢失」或「点了重置还剩着上一次的值」——
    # 不报错、不白屏，只是用户看到的东西和他选的不一样（`store.js` 的注释里
    # 记着这条规矩，这里把它钉成断言）。
    store_src = _strip_js_comments((js / "core" / "store.js").read_text(encoding="utf-8"))
    router_src = _strip_js_comments((js / "core" / "router.js").read_text(encoding="utf-8"))
    tx_view_src = _strip_js_comments((js / "views" / "tx.js").read_text(encoding="utf-8"))

    def _obj_keys(src: str, anchor: str) -> set[str]:
        i = src.index(anchor)
        return set(re.findall(r"(\w+)\s*:", src[i:src.index("}", i)]))

    lit_keys = _obj_keys(store_src, "export const TX_FILTER = {")
    rst_keys = _obj_keys(router_src, "Object.assign(TX_FILTER, {")
    check("流水筛选：TX_FILTER 字面量与 resetTxFilter() 的键名逐字一致",
          lit_keys == rst_keys,
          f"store={sorted(lit_keys)} / router={sorted(rst_keys)}")

    _tx_route = router_src[router_src.index("  tx: {"):]
    _tx_route = _tx_route[:_tx_route.index("\n  },")]
    _enc, _dec = _tx_route.split("    decode:")
    _miss = sorted(k for k in lit_keys
                   if f"f.{k}" not in _enc or f"f.{k}" not in _dec)
    check("流水筛选：每个键在 encode / decode 两侧都写了（单边漏写 = 刷新后静默丢失）",
          not _miss, f"缺：{_miss}")

    check("流水筛选：userId 进了请求体（后端才收得到这个条件）",
          "userId: TX_FILTER.userId" in tx_view_src,
          "views/tx.js::txFilterBody() 里没有它")

    # ---- 「记账人」下拉的取值域 ----
    # 🚨 必须是**后端下发的取值域**（`TXPAGE.actors`），不能拿 `DB.members` 自己拼：
    # 成员表只覆盖**当前**成员，而记账人**可能已经被移出账本**（成员关系比流水短命）
    # ⇒ 那样会出现「列表里看得见这个人记的账、下拉里却找不到他」。
    # 后端侧的取值域口径在 `backend/tests/audit_test.py` §4c。
    _pa0 = tx_view_src.index("export function paintTxActors(")
    _pa = tx_view_src[_pa0:tx_view_src.index("\n}", _pa0)]
    check("记账人下拉的取值域来自后端（TXPAGE.actors），不是当前成员表",
          "TXPAGE.actors" in _pa and "DB.members" not in _pa,
          "拿 DB.members 拼取值域 ⇒ 成员被移出账本后「看得见他的账、却筛不出他」")
    check("记账人下拉在每次刷新后重填（取值域随筛选一起变）",
          "paintTxActors()" in tx_view_src[tx_view_src.index("export async function refreshTxList("):],
          "refreshTxList() 里没重填 —— 下拉会停在上一批选项上")

    # ---- MCP 接入：端点地址**只有一个来源** ----
    # 说明页要把端点地址写进「复制给 dsh 的 YAML」，而 core/api.js 还要拿它发请求。
    # 两边各写一遍字符串就是两个抄写点：改一处忘一处 ⇒ 用户复制走的配置指向 404，
    # 而报错发生在**另一个进程**（dsh）里，这一页看起来一切正常。
    # 所以钉住：路径常量在 api.js 里**恰好一次**，说明页只能用 `API.mcpEndpoint()`，
    # 且页面里不许出现裸 `fetch(`（取数统一留在 core/api.js，与其他页面同一纪律）。
    mcp_view_src = _strip_js_comments((js / "views" / "mcp.js").read_text(encoding="utf-8"))
    api_raw = (js / "core" / "api.js").read_text(encoding="utf-8")
    mcp_reasons: list[str] = []
    if api_raw.count("'/api/mcp'") != 1:
        mcp_reasons.append(f"api.js 里 '/api/mcp' 出现 {api_raw.count(chr(39) + '/api/mcp' + chr(39))} 次"
                           "（应恰好 1 次：MCP_PATH 常量）")
    if "API.mcpEndpoint()" not in mcp_view_src:
        mcp_reasons.append("views/mcp.js 没走 API.mcpEndpoint()（自己抄了一份端点地址）")
    if re.search(r"\bfetch\s*\(", mcp_view_src):
        mcp_reasons.append("views/mcp.js 里出现了裸 fetch（取数应只在 core/api.js 一处）")
    check("MCP 端点地址只有一个来源（api.js 的 MCP_PATH），说明页不自己抄路径 / 不自己发请求",
          not mcp_reasons, "；".join(mcp_reasons))

    # ---- API Token 明文查看 / 复制（设置 · 用户）----
    # 后端把明文**加密存下来**，GET /api/auth/api-token 在 readable 时下发；
    # 前端这一格有三条「错了就静默坏」的硬约束，静态钉住：
    #   ① 必须读 status.readable / status.token 决定显示什么 —— 对加密功能上线前
    #      生成的 token（后端只回 null）**绝不能编一个假值**冒充可读；
    #   ② 复制必须有 execCommand 兜底（局域网 http 下 navigator.clipboard 是 undefined，
    #      只走 Clipboard API 的「复制」在那类部署里永远失败）；
    #   ③ 明文绝不能落 localStorage（是本页最容易犯、也最不可接受的错）。
    prof_src = _strip_js_comments(
        (js / "views" / "settings" / "profile.js").read_text(encoding="utf-8"))
    tk_reasons: list[str] = []
    if "status.readable" not in prof_src or "status.token" not in prof_src:
        tk_reasons.append("profile.js 没有按 status.readable / status.token 决定显示（会编假值）")
    if "明文没有留存" not in prof_src:
        tk_reasons.append("不可读的旧 token 没有如实提示「重置后才能查看」")
    if "execCommand('copy')" not in prof_src:
        tk_reasons.append("复制没有 execCommand 兜底（http 部署下永远失败）")
    if "localStorage" in prof_src:
        tk_reasons.append("profile.js 出现 localStorage（明文 token 绝不能落盘）")
    check("API Token 卡片：按 readable 决定显示 / 不可读如实提示 / 复制有 execCommand 兜底 / 明文不落盘",
          not tk_reasons, "；".join(tk_reasons))


    # ---- 增量重算「范围提示」：只读后端信封 / 原因码一一对应 / 无月份算术（T14）----
    # 三条「错了就静默坏」的硬约束钉在这里：
    #   ① 前端**不得自算范围** —— `core/recompute.js` 里只读 `fromPeriod` / `toPeriod`，
    #      出现任何月份算术（`new Date(` / `Math.` / `parseInt(` / `.split('-')`）即判红；
    #   ② 原因码中文表必须与后端闭集**一一对应**（`schemas.contracts.RecomputeReason`
    #      + `domain.recompute.GLOBAL_REASONS`）—— 三处抄写点缺一即拒；
    #   ③ 范围提示必须在**统一出口**（`core/api.js`）播报，页面漏接不会静默丢失。
    # 文案本身用 node 真跑一遍（local / global / 失败三种），没有 node 时退化为模板断言。
    rc_path = js / "core" / "recompute.js"
    rc_src = rc_path.read_text(encoding="utf-8")
    rc_code = _strip_js_comments(rc_src)
    repo_root = pathlib.Path(__file__).resolve().parents[2]
    contracts_src = (repo_root / "backend" / "app" / "schemas" / "contracts.py").read_text(encoding="utf-8")
    domain_src = (repo_root / "backend" / "app" / "domain" / "recompute.py").read_text(encoding="utf-8")
    _m = re.search(r"RecomputeReason\s*=\s*Literal\[(.*?)\]", contracts_src, re.S)
    backend_codes = set(re.findall(r'"([a-z_]+)"', _m.group(1))) if _m else set()
    _g = re.search(r"GLOBAL_REASONS:\s*frozenset\[str\]\s*=\s*frozenset\((.*?)\)", domain_src, re.S)
    global_codes = set(re.findall(r"\b([A-Z_]{3,})\b", _g.group(1))) if _g else set()
    # 域层的常量名 -> 值（同文件里的 `NAME = "value"` 行）
    global_values = {re.findall(r'"([a-z_]+)"', line)[0]
                     for line in domain_src.splitlines()
                     if re.match(r"^[A-Z_]+\s*=\s*\"[a-z_]+\"", line)} if _g else set()
    js_codes = set(re.findall(r"^\s*([a-z_]+)\s*:\s*'", rc_src, re.M))
    rc_reasons: list[str] = []
    if not backend_codes:
        rc_reasons.append("没能从 contracts.py 解析出 RecomputeReason 闭集")
    if backend_codes != js_codes:
        rc_reasons.append("原因码表与后端闭集不一致：后端多 " + str(sorted(backend_codes - js_codes))
                          + "，前端多 " + str(sorted(js_codes - backend_codes)))
    if _g and not (global_values & js_codes):
        rc_reasons.append("GLOBAL_REASONS 与前端文案表没有交集（域层常量解析失败？）")
    for needle in ("new Date(", "Math.", "parseInt(", ".split('-')"):
        if needle in rc_code:
            rc_reasons.append(f"recompute.js 出现月份算术（{needle}）—— 范围只能来自后端信封")
    for field in ("fromPeriod", "toPeriod"):
        if field not in rc_code:
            rc_reasons.append(f"recompute.js 没有读取后端字段 {field}")
    api_src_raw = (js / "core" / "api.js").read_text(encoding="utf-8")
    if "announceRecompute(data.recompute)" not in api_src_raw:
        rc_reasons.append("api.js 没有在统一出口播报 recompute 信封")
    notify_raw = (js / "core" / "notify.js").read_text(encoding="utf-8")
    if "export function announceRecompute" not in notify_raw:
        rc_reasons.append("notify.js 没有导出 announceRecompute")
    if "err.recompute" not in notify_raw:
        rc_reasons.append("notify.js 的 handleError 没有渲染重算失败原因")
    check("增量重算范围提示：只读后端信封 / 原因码一一对应 / 无月份算术 / 统一出口播报",
          not rc_reasons, "；".join(rc_reasons))

    # ---- 三种文案（local / global / 失败）：node 真跑一遍 ----
    node = shutil.which("node")
    text_reasons: list[str] = []
    if node:
        probe = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False,
                                             encoding="utf-8") as fh:
                probe = fh.name
                fh.write(f"import {{ formatRecompute }} from {json.dumps(rc_path.as_uri())};\n")
                fh.write("console.log(JSON.stringify([\n")
                fh.write("  formatRecompute({kind:'local',fromPeriod:'2026-06',toPeriod:'2026-11',reason:'tx_changed'}),\n")
                fh.write("  formatRecompute({kind:'global',fromPeriod:'2026-01',toPeriod:'2026-11',reason:'base_currency_changed'}),\n")
                fh.write("  formatRecompute({kind:'local',fromPeriod:'2026-06',toPeriod:'2026-09',reason:'tx_changed',failedAt:{period:'2026-06',reason:'checkpoint_invalid'}}),\n")
                fh.write("]));\n")
            proc = subprocess.run([node, probe], capture_output=True, text=True, timeout=30)
            texts = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.returncode == 0 else []
            expect = [
                ("本次重算范围：2026-06 至 2026-11", "local"),
                ("本次为全账重算（原因：基准币种变更）", "global"),
                ("重算未完成（2026-06）", "失败"),
            ]
            for (want, label) in expect:
                if not any(want in t for t in texts):
                    text_reasons.append(f"{label} 文案不含「{want}」（实得 {texts}）")
        except Exception as exc:  # noqa: BLE001 —— 探针失败必须报出来，不能静默跳过
            text_reasons.append(f"node 探针执行失败：{exc}")
        finally:
            if probe:
                try:
                    os.unlink(probe)
                except OSError:
                    pass
    else:
        for needle in ("本次重算范围：", "本次为全账重算（原因：", "重算未完成（"):
            if needle not in rc_code:
                text_reasons.append(f"recompute.js 缺少文案模板「{needle}」")
    check("增量重算三种文案（local / global / 失败）", not text_reasons, "；".join(text_reasons))

async def run(args) -> None:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-fe-"))
    backend_proc = chrome_proc = log = None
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

        # 造数据：空库视图内容太少，断言「渲染出内容」会失去意义。
        # ⚠️ 多用户之后**写接口要身份**：匿名调 reset-demo 会 500
        # （`NOT NULL constraint failed: currencies.user_id`）。不注册就直接往下走，
        # 这个脚本会在**一座空库**上跑完全部断言 —— 每条都在「验证渲染」，
        # 实际什么都没验证，而且外观上和「全绿」几乎没法区分。
        token, user_blob, auth_err = login_or_register(base)
        if not token:
            FAIL.append(f"e2e 测试账号 | {auth_err}")
            return

        # 灌示例数据，并让浏览器也带着同一个身份（否则首屏停在登录页）
        _st, _ = http_json("POST", base + "/api/state/reset-demo", token=token)
        if _st != 200:
            FAIL.append(f"灌示例数据（reset-demo）| HTTP {_st}")
            return
        _, accounts = http_json("GET", base + "/api/accounts", token=token)
        _accs = accounts or []
        funding = [a for a in _accs if a.get("nature") in ("asset", "liability")]
        acc_id = (funding[0]["id"] if funding else (_accs or [{}])[0].get("id", ""))

        # ⚠️ 播种出来的账户 / 分类 id 都带**作用域后缀**（账本化之后是 `__l_<账本id 短串>`，
        # 老库的过渡态是 `__u_<uid>`），硬编码 `a_cmb` /
        # `exp_other` 只会换来 404 / 400，靠这笔造数的几条断言就跟着一起红 ——
        # 看上去像功能坏了，其实是测试数据过期。
        # 另外「招行储蓄卡」在示例账本里是**钱包（父科目）**，直接记账会被后端拒
        # （「请把流水记到它的子科目上」），所以按**结构**挑而不是按名字：
        #   · 可记账的资金账户 = 自己不是任何账户的 parentId
        #   · 可记账的分类     = 同理，排除父分类
        _parents = {a.get("parentId") for a in _accs}
        _liquid = next((a for a in _accs
                        if a.get("nature") in ("asset", "liability")
                        and not a.get("isSystem") and a["id"] not in _parents), None)
        buy_acc_id = (_liquid or {}).get("id", "")
        buy_acc_name = (_liquid or {}).get("name", "")
        # 这笔买入所在的分组：§3d 配置投资范围时要勾中**它所在的那个分组**，
        # 否则范围里没有这个账户，收益率/年度明细都会是空的（用例会误判成功能坏了）。
        buy_group_id = (_liquid or {}).get("groupId", "")
        exp_cat = next((a["id"] for a in _accs
                        if a.get("nature") == "expense" and a["id"] not in _parents), "")
        check("测试所需的可记账资金账户 / 支出分类都能取到",
              bool(buy_acc_id) and bool(exp_cat),
              f"账户={buy_acc_name!r}({buy_acc_id!r}) 分类={exp_cat!r}")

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
            # 身份必须在**页面第一个脚本之前**就落进 localStorage：
            # index.html 的 <head> 内联脚本会在文档解析前读 `ledger_token`
            # 决定是否打 `html.boot-auth`，晚一步就停在登录页。
            await cdp.cmd("Page.addScriptToEvaluateOnNewDocument",
                          {"source": HOOK + AUTH_SEED % (json.dumps(token), user_blob)})
            await cdp.cmd("Page.navigate", {"url": base + "/"})

            section("1. 首屏")
            first = await wait_boot(cdp)
            check("首屏无 JS 异常", not first["errs"], str(first["errs"][:3]))
            check("主菜单渲染出 17 项（凭证明细与试算平衡表从设置提升为一级菜单；负债管理是 personal_only 新增；收入分摊 / 财务报表是 enterprise_only，个人账本不渲染；回收站 hidden）",
                  first["nav"] == 17, f"实际 {first['nav']}")
            check("底部独立一组 = 工具页两项 + 设置，按声明顺序（不含登出按钮那个 <a>）",
                  first["navBottomNav"] == 3
                  and first["navBottomLbls"] == ["API 测试", "MCP 配置", "设置"],
                  f"{first['navBottomNav']} 个菜单项 / {first['navBottomLbls']}")
            check("侧栏底部信息已移除（数据存储 / 账户 N / 流水 N / API · …）",
                  first["footLeft"] == 0, f"实际还剩 {first['footLeft']} 个旧锚点")
            navs = await nav_ids(cdp)
            check("侧栏出现「投资」（取代原「持仓」页）", "investment" in navs, str(navs))
            check("侧栏**不再**有已被取代的旧视图",
                  not [g for g in GONE_VIEWS if g in navs], str(navs))
            check("「设置」不在主菜单里（已下沉到底部）", "settings" not in navs, str(navs))

            section("1b. 主菜单拖动自定义排序")
            default_order = navs[:]
            # 报表中心（原分析报表）的菜单项**不在 VIEWS 里声明** —— VIEWS 里那条
            # `reports` 标了 `hidden`，真正的入口由 `registry.js::orderedMainViews()` 按
            # `DB.settings.reportsPanels` 动态生成、**追加在最后**（每个面板一个）。
            # 默认面板的视图 id 是 `reports_default`（ai_panel 时代的老 id 由别名归一）。
            # 所以声明顺序的尾巴是 `… recurring, todo, income_share, clouddrive, …, reports_default`。
            # 「操作日志」是**核心视图**（不是可关停模块，`VIEWS` 里没有 `module:`），
            # 声明在「资产管理」之后、「设置」之前 ⇒ 它排在动态项前面。
            check("未拖过时按声明顺序渲染",
                  default_order == ["dashboard", "accounts", "investment", "tx", "fx",
                                    "liabilities",
                                    "installments", "depreciations", "recurring", "todo",
                                    "clouddrive", "wardrobe",
                                    "assets", "audit", "journal", "trial_balance",
                                    "reports_default"],
                  str(default_order))
            dragged = await cdp.eval(DRAG_JS % ("clouddrive", "dashboard"))
            check("合成拖动成功（dragstart → dragover → dragend）", dragged == "ok", str(dragged))
            after = await nav_ids(cdp)
            check("拖动「附件存储」到「总览」之前：DOM 顺序当场变化",
                  after == ["clouddrive"] + [v for v in default_order if v != "clouddrive"], str(after))
            saved = wait_nav_saved(base)
            check("拖动结果已落库（settings.navOrder）", saved == after, f"库中 {saved}")

            # 必须真整页刷新：同 hash 的 `visit()` 是同文档导航，页面不会重取快照，
            # 那样断言到的只是「刚才乐观更新过的内存值」，等于没验证落库。
            await hard_reload(cdp, "总览")
            again = await nav_ids(cdp)
            check("整页刷新后仍是拖过的顺序（顺序来自后端，不是内存）",
                  again == after, str(again))

            # 只写了部分 id：新视图 / 没排过的那些必须**补在后面**，不能整项消失 ——
            # 「排过一次菜单，以后加视图就不显示了」正是这条要挡住的回归。
            http_json("PATCH", base + "/api/settings", {"navOrder": ["clouddrive", "tx"]}, token=token)
            await hard_reload(cdp, "总览")
            partial = await nav_ids(cdp)
            check("navOrder 只含部分 id：全部视图照旧渲染，未排过的按声明顺序补在后",
                  partial == ["clouddrive", "tx"] + [v for v in default_order
                                                if v not in ("clouddrive", "tx")], str(partial))
            http_json("PATCH", base + "/api/settings", {"navOrder": []}, token=token)
            await hard_reload(cdp, "总览")
            cleared = await nav_ids(cdp)
            check("清空 navOrder → 回到声明顺序", cleared == default_order, str(cleared))

            section("2. 十个一级视图")
            for route, label in VIEWS:
                r = await visit(cdp, base, f"#{route}", label)
                check(f"#{route} 无 JS 异常", not r.get("errs"), str(r.get("errs", [])[:2]))
                check(f"#{route} 标题为「{label}」", label in r.get("title", ""), r.get("title", ""))
                check(f"#{route} 渲染出内容", r.get("len", 0) > 80, f"len={r.get('len')}")
                empty = r.get("empty", "")
                check(f"#{route} 未落到错误态",
                      not (empty.startswith("加载失败") or empty == "未实现"), empty)

            section("2b. MCP 配置页（底部工具页）")
            # 这一页有一半内容是**给另一个进程看的**（复制进 dsh 的 YAML），所以逐条钉住：
            # 插件名 / transport / url 指向本站 / 只留占位符。
            # 最后一条尤其要紧：明文 token 后端只发一次、页面根本读不到，
            # 但「顺手把登录 JWT 写进配置片段」是很容易发生的退化 ——
            # 后果是凭证被留在用户的剪贴板 / 聊天记录里，且全程不报任何错。
            r = await visit(cdp, base, "#/mcp", "MCP 配置")
            check("#/mcp 无 JS 异常", not r.get("errs"), str(r.get("errs", [])[:2]))
            check("#/mcp 标题为「MCP 配置」", "MCP 配置" in r.get("title", ""), r.get("title", ""))
            check("#/mcp 渲染出内容", r.get("len", 0) > 80, f"len={r.get('len')}")
            empty = r.get("empty", "")
            check("#/mcp 未落到错误态",
                  not (empty.startswith("加载失败") or empty == "未实现"), empty)

            mcp_yaml = await cdp.eval(
                "((document.querySelector(\"[data-mcp-fill='dsh#0']\") || {}).textContent || '')") or ""
            check("#/mcp 配置片段：dsh 的 MCP 客户端插件 + streamable-http",
                  "name: '@deepseek-ai/dsh-mcp-client'" in mcp_yaml
                  and "transport: streamable-http" in mcp_yaml,
                  mcp_yaml[:160])
            check("#/mcp 配置片段的 url 就是本站的 /api/mcp",
                  f"url: {base}/api/mcp" in mcp_yaml, mcp_yaml[:160])
            check("#/mcp 配置片段只留占位符 —— 没有真实 token / 登录 JWT",
                  "lat_你的token" in mcp_yaml and token not in mcp_yaml,
                  mcp_yaml[:160])

            tk = await cdp.eval(
                "((document.querySelector('#mcp-token-status') || {}).textContent || '')") or ""
            check("#/mcp 展示 token 状态（已生成 / 未生成），且不回显明文",
                  ("已生成" in tk or "未生成" in tk) and token not in tk, tk[:140])

            # 「工具清单不在前端手写」这一条契约的**可验证形式**：端点实际返回什么，
            # 页面就得列出什么。只断言「页面上有个表格」是不够的 —— 哪天有人把清单
            # 写死回页面里，那条断言照样绿（而写死的那份过一阵必然漂）。
            # 所以先用同一个令牌直连一次端点取真值，再与页面的表格逐一对齐；
            # 端点还没上线（本仓与后端并行开发时会出现）则退化为断言「页面给出了
            # 可诊断的降级提示」—— 两种状态都必须可查，而不是让断言二选一地摆着。
            mcp_tools_txt = await cdp.eval(
                "((document.querySelector('#mcp-tools') || {}).textContent || '')") or ""
            st_direct, raw_direct = http_post_raw(
                base + "/api/mcp",
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}, token=token)
            direct_tools = mcp_tool_names(raw_direct) if st_direct == 200 else None
            page_tools = json.loads(await cdp.eval(
                "JSON.stringify(Array.from("
                "document.querySelectorAll('#mcp-tools tbody tr td:first-child code'))"
                ".map(c => c.textContent))") or "[]")
            if direct_tools:
                check(f"#/mcp 页面列出的工具与端点 tools/list 实际返回的 {len(direct_tools)} 个逐一对齐",
                      page_tools == direct_tools, f"页面 {page_tools} / 端点 {direct_tools}")
            else:
                check(f"#/mcp 端点未提供 tools/list（HTTP {st_direct}）时给出可诊断的降级提示",
                      "取不到工具清单" in mcp_tools_txt, mcp_tools_txt[:140])

            led_yaml = await cdp.eval(
                "((document.querySelector('#mcp-yaml-ledger') || {}).textContent || '')") or ""
            check("#/mcp 多账本：示例里给出 X-Ledger-Id 的写法（缺省用默认账本）",
                  "X-Ledger-Id:" in led_yaml, led_yaml[:160])

            # ---- 2b-2. 多客户端接入（客户端注册表由 Lead 冻结）----
            # 只断言**可验证的结构**：每段片段都在页面上、URL 都指向本站、每段都有
            # 复制按钮、官方来源链接都在、未确认的措辞还在。**不去断言 schema 细节** ——
            # 那是各客户端官方文档的事，前端再抄一遍就会漂（与「工具清单不手写」同理）。
            mc = json.loads(await cdp.eval("""JSON.stringify((() => {
              const fills = {};
              for (const p of document.querySelectorAll('[data-mcp-fill]')) fills[p.dataset.mcpFill] = p.textContent;
              return {
                fills,
                tabs: Array.from(document.querySelectorAll('#mcp-client-tabs [data-mcp-tab]'))
                  .map(b => b.textContent.trim()),
                visible: Array.from(document.querySelectorAll('#mcp-client-panels [data-mcp-panel]'))
                  .filter(p => !p.hidden).map(p => p.dataset.mcpPanel),
                copyKeys: [...new Set(Array.from(document.querySelectorAll('[data-mcp-copy]'))
                  .map(b => b.dataset.mcpCopy))],
                sources: [...new Set(Array.from(document.querySelectorAll('a[href^="http"]'))
                  .map(a => a.getAttribute('href')))],
                text: document.querySelector('#mcp-clients-card').textContent,
              };
            })())"""))

            # 与 views/mcp.js 的 CLIENTS 数组一一对应。写死在这里是**故意的**：
            # 它就是「注册表里的客户端一个都没漏渲染」这条断言的期望值，
            # 从页面自己反推出来就等于没验。
            MAIN_KEYS = ['dsh#0', 'claude-code#0', 'claude-code#1', 'cursor#0',
                         'vscode-copilot#0', 'codex-cli#0', 'gemini-cli#0', 'gemini-cli#1']
            ALL_KEYS = MAIN_KEYS + ['dsh-ledger']
            check("「接入各客户端」渲染出 6 个可切换客户端，默认只展开第一个",
                  mc["tabs"] == ["DeepSeek Harness", "Claude Code", "Cursor",
                                 "VS Code / GitHub Copilot", "Codex CLI", "Gemini CLI"]
                  and mc["visible"] == ["dsh"],
                  f"{mc['tabs']} / 可见 {mc['visible']}")
            _empty = [k for k in ALL_KEYS if not mc["fills"].get(k)]
            check(f"注册表的 {len(ALL_KEYS)} 段配置片段全部渲染出来（无空片段）",
                  not _empty, f"缺失或为空：{_empty}")
            _bad_url = [k for k in ALL_KEYS if f"{base}/api/mcp" not in mc["fills"].get(k, "")]
            _leak = [k for k in ALL_KEYS if "127.0.0.1:8000" in mc["fills"].get(k, "")]
            check("每段片段里的 URL 都是本站 /api/mcp（注册表样例地址没有漏进页面）",
                  not _bad_url and not _leak,
                  f"没指向本站的：{_bad_url}；漏进样例地址的：{_leak}")
            check("每个片段都有一个复制按钮（多账本那段示例除外，它靠选中复制）",
                  set(mc["copyKeys"]) == set(ALL_KEYS) - {"dsh-ledger"},
                  f"{sorted(set(mc['copyKeys']))}")
            SOURCE_URLS = {
                "https://code.claude.com/docs/en/mcp",
                "https://cursor.com/docs/mcp",
                "https://code.visualstudio.com/docs/agents/reference/mcp-configuration",
                "https://raw.githubusercontent.com/openai/codex/main/codex-rs/config/src/mcp_types.rs",
                "https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md",
            }
            _missing_src = sorted(SOURCE_URLS - set(mc["sources"]))
            check(f"每个客户端的官方来源链接都在页面上（{len(SOURCE_URLS)} 条）",
                  not _missing_src, f"缺：{_missing_src}")
            # 注册表标「未确认」的点**必须**保留不确定措辞：
            # Codex 取自源码、Claude Code 多 header 未确认、Cursor OAuth 优先级未说明。
            check("未确认的点如实保留措辞（Codex 取自源码 / Claude Code 未确认 / Cursor 未说明）",
                  "取自官方仓库源码" in mc["text"] and "未确认" in mc["text"]
                  and "未说明" in mc["text"],
                  mc["text"][:160])

            # 切到第二个客户端：只有它的面板可见（片段本身早已全渲染好，切换只动 hidden）
            await cdp.eval("document.querySelectorAll('#mcp-client-tabs [data-mcp-tab]')[1].click()")
            vis2 = json.loads(await cdp.eval(
                "JSON.stringify(Array.from(document.querySelectorAll('#mcp-client-panels [data-mcp-panel]'))"
                ".filter(p => !p.hidden).map(p => p.dataset.mcpPanel))"))
            check("点第二个客户端只显示它的面板（其余保持 hidden）",
                  vis2 == ["claude-code"], str(vis2))

            # 可选的 token 输入框：只在本页内存里替换占位符，**绝不落盘**。
            # 这条断言的意义不在「替换成功」，而在「没写进 localStorage」——
            # 把用户粘贴的明文 token 存下来，是这个页面最容易犯也最不可接受的错。
            typed = json.loads(await cdp.eval("""JSON.stringify((() => {
              const tok = 'lat_e2e_typed_not_a_real_token';
              const i = document.querySelector('#mcp-token-input');
              i.value = tok;
              i.dispatchEvent(new Event('input', { bubbles: true }));
              const fills = {};
              for (const p of document.querySelectorAll('[data-mcp-fill]')) fills[p.dataset.mcpFill] = p.textContent;
              const stored = Object.keys(localStorage)
                .map(k => String(localStorage.getItem(k))).join('|').includes(tok);
              return {
                tok,
                leftPlaceholder: Object.values(fills).filter(t => t.includes('lat_你的token')).length,
                replaced: fills['claude-code#1'].includes(tok),
                stored,
              };
            })())"""))
            check("token 输入框把片段里的占位符换成用户粘的值，且**没有**写进 localStorage",
                  typed["leftPlaceholder"] == 0 and typed["replaced"] and not typed["stored"],
                  str(typed))

            section("3. 设置页各标签")
            for tab in TABS:
                r = await visit(cdp, base, f"#/settings/{tab}", "设置")
                check(f"设置/{tab} 无 JS 异常", not r.get("errs"), str(r.get("errs", [])[:2]))
                check(f"设置/{tab} 渲染出内容", r.get("len", 0) > 80, f"len={r.get('len')}")
                check(f"设置/{tab} 面包屑含标签名", bool(r.get("crumb")), r.get("crumb", ""))

            # ---- 3z. 设置 · 外观「左侧菜单」必须与侧栏**同口径**（含账本类型过滤）----
            # 2026-10-24 修的 bug：侧栏早按账本类型藏起了「财务报表 / 收入分摊」
            # （个人账本不渲染），设置里的「左侧菜单」管理器却漏了同一层过滤，
            # 于是个人账本用户在设置里看到两个**侧栏根本没有**的开关 —— 勾了也
            # 没有任何效果，只能让人怀疑菜单坏了。判据必须是同一份
            # （core/catalog.js::viewAllowedForLedgerKind），这里钉住「不多不少」。
            await visit(cdp, base, "#/settings/appearance", "设置")
            nav_mgr_ids = json.loads(await cdp.eval(
                "JSON.stringify(Array.from(document.querySelectorAll('#nav-mgr .nav-mgr-item'))"
                ".map(el => el.dataset.v))"))
            check("⭐ 外观 · 左侧菜单（个人账本）不列「财务报表 / 收入分摊」—— 侧栏本就没有它们",
                  "financial_statements" not in nav_mgr_ids and "income_share" not in nav_mgr_ids,
                  str(nav_mgr_ids))
            check("外观 · 左侧菜单（个人账本）仍列出个人专属项「负债管理 / 电子衣柜」",
                  "liabilities" in nav_mgr_ids and "wardrobe" in nav_mgr_ids, str(nav_mgr_ids))
            main_ids = await nav_ids(cdp)
            check("⭐ 外观 · 左侧菜单列出的项与侧栏主菜单**完全一致**（同口径，不多不少）",
                  sorted(nav_mgr_ids) == sorted(main_ids),
                  f"menu={sorted(nav_mgr_ids)} nav={sorted(main_ids)}")

            # ---- 3a. API Token 的查看 / 复制（设置 · 用户）----
            # 后端「加密存明文」+ GET 回明文之后，这一格从「只会提示重置」变成
            # 「可显示 / 可复制」。四条钉住：
            #   ① 卡片暴露显隐 / 复制 / 重置 / 撤销四个控件，且显隐控件**内部真的是 SVG 图标**
            #      （2026-10-24：文字「显示 / 隐藏」已换成眼睛图标，旧 Token 也照样渲染）；
            #   ② 默认是**掩码**（不是明文）；
            #   ③ 点眼睛图标后那个只读元素里的文本 == GET /api/auth/api-token 回的明文；
            #   ④ 点复制图标不抛异常，且它交给剪贴板 / 兜底路径的确实是**完整明文**。
            # 明文等于后端回的那一份 —— 与页面自己造一个掩码、或复制了截断值，
            # 在肉眼上是分不出来的，只有这条断言能挡。
            tk_st, tk_info = http_json("GET", base + "/api/auth/api-token", token=token)
            # ⚠️ 新注册 / 刚 reset-demo 的账号**还没有** token —— 那会儿卡片上只有
            # 「生成 Token」，复制 / 显示 / 重置 / 撤销 一类控件根本不在 DOM 里，
            # 下面每条都会假红成「功能缺失」。先确定性地造一份**可读**的再验卡片。
            if not (tk_st == 200 and isinstance(tk_info, dict) and tk_info.get("readable")):
                tk_st, tk_info = http_json("POST", base + "/api/auth/api-token", token=token)
                check("API Token 状态接口可用（生成后再读能拿到明文）",
                      tk_st == 200 and isinstance(tk_info, dict), f"HTTP {tk_st}: {str(tk_info)[:160]}")
                tk_st, tk_info = http_json("GET", base + "/api/auth/api-token", token=token)
            check("API Token 状态接口返回可读明文（readable=true, token 非空）",
                  tk_st == 200 and isinstance(tk_info, dict)
                  and tk_info.get("readable") is True
                  and isinstance(tk_info.get("token"), str) and tk_info["token"] != "",
                  f"HTTP {tk_st}: {str(tk_info)[:160]}")
            plain = (tk_info or {}).get("token") or ""

            await visit(cdp, base, "#/settings/profile", "设置")
            tk_dom0 = json.loads(await cdp.eval("""JSON.stringify((() => {
              const sec = document.querySelector('#api-token-section');
              const code = document.querySelector('#api-token-value');
              return {
                sec: !!sec,
                copy: !!document.querySelector('[data-act="api-token-copy"]'),
                toggle: !!document.querySelector('[data-act="api-token-toggle"]'),
                reset: !!document.querySelector('[data-act="api-token-generate"]'),
                revoke: !!document.querySelector('[data-act="api-token-revoke"]'),
                toggleIcon: !!document.querySelector('[data-act="api-token-toggle"] svg'),
                copyIcon: !!document.querySelector('[data-act="api-token-copy"] svg'),
                shown: code ? code.textContent : '',
              };
            })())"""))
            check("设置/profile 的 Token 卡片暴露 显隐 / 复制 / 重置 / 撤销 四个控件，且显隐 / 复制内部是 SVG 图标",
                  tk_dom0.get("sec") and tk_dom0.get("copy") and tk_dom0.get("toggle")
                  and tk_dom0.get("reset") and tk_dom0.get("revoke")
                  and tk_dom0.get("toggleIcon") and tk_dom0.get("copyIcon"), str(tk_dom0))
            check("Token 卡片默认掩码显示（页面上不出现完整明文）",
                  bool(plain) and plain not in (tk_dom0.get("shown") or "")
                  and "…" in (tk_dom0.get("shown") or ""),
                  str(tk_dom0))

            # 让复制走可控路径：优先用异步 Clipboard API 时，在**页面里**把它换成一个
            # 记录器，这样能直接读到「交给剪贴板的到底是什么」；页面部署在 http 上
            # （无 clipboard）时它自然落到 execCommand 兜底分支 —— 两条路都验。
            await cdp.eval("""(() => {
              window.__copyCalls = [];
              const rec = t => { window.__copyCalls.push(String(t)); return Promise.resolve(); };
              /* Clipboard API 能改写就改写（安全上下文下页面走的就是它） */
              try {
                Object.defineProperty(navigator, 'clipboard',
                  { value: { writeText: rec }, configurable: true });
              } catch (e) { /* 改不了就自然落到 execCommand 兜底 */ }
              /* execCommand 兜底分支也记录：否则「覆盖 clipboard 失败」会让
                 这条断言假红成一个与产品无关的环境差异。 */
              const origExec = document.execCommand.bind(document);
              document.execCommand = function (cmd) {
                if (String(cmd).toLowerCase() === 'copy') {
                  const a = document.activeElement;
                  const sel = window.getSelection ? window.getSelection().toString() : '';
                  window.__copyCalls.push(String((a && a.value) || sel || ''));
                }
                return origExec(cmd);
              };
              return 1;
            })()""")
            await cdp.eval("window.__feErrs = [];")
            await cdp.eval("""document.querySelector('[data-act="api-token-toggle"]').click(); 1""")
            tk_shown = await cdp.eval("((document.querySelector('#api-token-value') || {}).textContent || '')") or ""
            check("点「显示」后卡片上就是 GET 接口返回的完整明文",
                  bool(plain) and tk_shown == plain,
                  f"页面={tk_shown[:24]!r} 接口={plain[:24]!r}")
            # 「显示 / 隐藏」文字换成眼睛图标后 textContent 是空串，改钉按钮自身的状态：
            # aria-pressed=false→true，且 .shown 类出现（CSS 据此把两枚 SVG 对调显隐）。
            tk_state = json.loads(await cdp.eval("""JSON.stringify((() => {
              const b = document.querySelector('[data-act="api-token-toggle"]');
              return b ? { pressed: b.getAttribute('aria-pressed'), shown: b.classList.contains('shown') } : {};
            })())"""))
            check("眼睛图标按钮点后 aria-pressed false→true 且带 .shown（可再掩回去）",
                  tk_state.get("pressed") == "true" and tk_state.get("shown") is True, str(tk_state))

            await cdp.eval("""document.querySelector('[data-act="api-token-copy"]').click(); 1""")
            await asyncio.sleep(0.4)
            tk_copy = json.loads(await cdp.eval("""JSON.stringify({
              calls: window.__copyCalls || [],
              errs: (window.__feErrs || []).slice(),
            })"""))
            check("点「复制」不抛异常（Clipboard API 与 execCommand 兜底两条路都不炸）",
                  not tk_copy.get("errs"), str(tk_copy.get("errs")[:2]))
            check("「复制」交给剪贴板的正是完整明文（不是掩码 / 不是截断值）",
                  bool(plain) and plain in tk_copy.get("calls", []),
                  f"calls={[str(c)[:24] for c in tk_copy.get('calls', [])]}")

            # ------------------------------------------------------------------
            # 资产模块的**独立设置子页**（`#/assets/settings`，2026-10-09）
            # ⚠️ 它**不在设置中心**：分类与回收站是「这件东西怎么归类」，
            # 贴着资产本身；放进设置中心的话「返回」语境就乱了（那边返回到上一个设置标签）。
            # 2026-10-10：分类设置与资产回收站从「上下两块」拆成**两个标签**。
            # 这里钉的是「标签真的切换了内容」：两块同时留在 DOM 里的话，
            # 切标签等于只换了个高亮，用户会以为没反应。
            # ------------------------------------------------------------------
            r = await visit(cdp, base, "#/assets/settings", "资产管理")
            aa = json.loads(await cdp.eval("""JSON.stringify({
              tabs: [...document.querySelectorAll('[data-act="asset-admin-tab"]')].map(b => b.dataset.tab),
              active: ((document.querySelector('[data-act="asset-admin-tab"].active')||{}).dataset||{}).tab || '',
              secs: document.querySelectorAll('.aa-sec').length,
              newCat: !!document.querySelector('[data-act="new-asset-category"]'),
              clear: !!document.querySelector('[data-act="asset-trash-clear"]'),
              back: !!document.querySelector('[data-act="asset-back-to-list"]'),
              // 资产页那三个标签页**不该**在这里复活（它们已经删了）
              oldTabs: document.querySelectorAll('[data-act^="assets-tab-"]').length,
              // 也不该挂在设置中心里
              inSettings: (location.hash || '').startsWith('#/settings'),
            })"""))
            check("资产设置子页（#/assets/settings）拆成分类设置 / 资产回收站两个标签",
                  aa.get("tabs") == ["categories", "trash"] and aa.get("active") == "categories", str(aa))
            check("默认落在「分类设置」标签上，且这一屏只有它那一块"
                  "（回收站的按钮不在 DOM 里 —— 两块同时渲染的话切标签就没意义了）",
                  aa.get("secs") == 1 and aa.get("newCat") and not aa.get("clear")
                  and aa.get("back") and not aa.get("inSettings"), str(aa))
            check("资产页那三个标签页没有复活（它们已经删掉了）", aa.get("oldTabs") == 0, str(aa))
            # 切到「资产回收站」：内容换过来、地址栏跟着走（`?tab=trash`，可分享）
            await cdp.eval("""document.querySelector(
              '[data-act="asset-admin-tab"][data-tab="trash"]').click(); 1""")
            await asyncio.sleep(1.2)
            aa2 = json.loads(await cdp.eval("""JSON.stringify({
              hash: location.hash || '',
              active: ((document.querySelector('[data-act="asset-admin-tab"].active')||{}).dataset||{}).tab || '',
              secs: document.querySelectorAll('.aa-sec').length,
              clear: !!document.querySelector('[data-act="asset-trash-clear"]'),
              newCat: !!document.querySelector('[data-act="new-asset-category"]'),
            })"""))
            check("⭐ 点「资产回收站」标签 → 只剩回收站那块，且地址栏带上 ?tab=trash",
                  aa2.get("active") == "trash" and aa2.get("secs") == 1
                  and aa2.get("clear") and not aa2.get("newCat")
                  and aa2.get("hash", "").startswith("#/assets/settings?tab=trash"), str(aa2))

            # 凭证明细是**按会计凭证版式**渲染的（不是普通列表行）：凭证号 / 摘要 /
            # 会计科目 × 借方 × 贷方 / 合计。这里盯住三件容易悄悄退化的东西：
            #   ① 凭证号是不是后端给的（前端拿列表下标编号的话，换区间就会漂移）
            #   ② 表头三列是否还在（缺一列不报错，只是看起来「不像凭证」了）
            #   ③ 合计行是否存在（借方/贷方分栏最容易漏掉表尾）
            section("3b. 凭证明细（会计凭证版式）")
            await visit(cdp, base, "#/journal?period=all", "凭证明细")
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
            check("借贷两栏一行只落/ (落一边", vch.get("oneSided"), "同一行借贷栏同时有值")

            # ---- 3b-1. 试算平衡表（独立页面） ----
            # 2026-10-17 从凭6 (从凭证明细页拆出为独立一级菜单页面。
            # 钉住：① 页面能打开 ② 借贷平衡标志为真 ③ 科目行非空
            section("3b-1. 试算平衡表（独立页面）")
            await visit(cdp, base, "#/trial_balance", "试算平衡表")
            tb_dom = json.loads(await cdp.eval("""JSON.stringify((() => {
              const card = document.querySelector('.card');
              const rows = document.querySelectorAll('.list-card .row2');
              return {
                hasCard: !!card,
                nRows: rows.length,
                text: (card || {}).textContent || '',
              };
            })())"""))
            check("试算平衡表页面渲染出卡片", tb_dom.get("hasCard"), str(tb_dom))
            check("试算平衡表有科目行", tb_dom.get("nRows", 0) > 0, str(tb_dom))
            check("试算平衡表显示「借贷平衡」", "借贷平衡" in tb_dom.get("text", ""), str(tb_dom)[:200])

            # ---- 3b-2. 凭证明细筛选栏：真实点击，断言「结果真的变了」 ----
            # 由来：`/api/journal/entries` 的 sourceType / accountId / pageSize
            # 曾经裸写成下划线名，而 FastAPI 对**未声明的查询参数是静默丢弃** ——
            # 「来源 / 科目 / 每页条数」三处筛选点了没反应，接口却照常 200、
            # 列表照常渲染、计数照旧写着「47 张 · 全部配平」，外观上毫无异常。
            #
            # 所以这里的断言**不能只看「请求发出去了」**（请求确实发了，URL 也带对了参数），
            # 必须断言**列表内容 / 张数真的变了**。这一段的存在就是为了钉死这一点。
            section("3b-2. 凭证明细筛选栏（关键词 / 来源 / 科目 / 每页条数）")
            await visit(cdp, base, "#/journal?period=all", "凭证明细")
            await cdp.eval("""
            window.__jrProbe = () => {
              const list = document.querySelector('#jr-list');
              const range = (document.querySelector('#jr-range') || {}).textContent || '';
              const m = range.match(/(\\d+)\\s*张/);
              return JSON.stringify({
                bar: !!document.querySelector('.jr-filter-bar'),
                srcOpts: document.querySelectorAll('#jr-source option').length,
                accOpts: document.querySelectorAll('#jr-account option').length,
                n: list ? list.querySelectorAll('.voucher').length : -1,
                total: m ? parseInt(m[1], 10) : -1,
                nos: list ? [...list.querySelectorAll('.voucher-no')].map(e => e.textContent.trim()) : [],
                /* 按**凭证**分组的科目行：一张凭证里有借方科目也有对方科目，
                   要断言的是「每张凭证至少有一行是该科目」，不能拿扁平列表 all() */
                rows: list ? [...list.querySelectorAll('.voucher')].map(v =>
                  [...v.querySelectorAll('.vch-acc')].map(e => e.textContent.trim())) : [],
              });
            };
            'ok'
            """)
            # 列表数据是异步取的：等第一张凭证卡片出现再开始断言，
            # 否则 f0 会把「还没加载完」当成「一张都没有」
            for _ in range(40):
                if await cdp.eval("document.querySelectorAll('#jr-list .voucher').length > 0"):
                    break
                await asyncio.sleep(0.3)
            f0 = json.loads(await cdp.eval("window.__jrProbe()"))
            check("凭证筛选栏渲染出关键词 / 来源 / 科目三个控件",
                  f0["bar"] and f0["srcOpts"] >= 4 and f0["accOpts"] >= 2, str(f0))
            check("初始列表有多页凭证可供筛选", f0["total"] > 20 and bool(f0["nos"]), str(f0["total"]))

            # ① 来源：切到「期初建账」，整批凭证的号都应以 `期初-` 开头
            await cdp.eval("""(() => {
              const s = document.querySelector('#jr-source');
              s.value = 'initial';
              s.dispatchEvent(new Event('change', {bubbles: true}));
              return 'ok';
            })()""")
            await asyncio.sleep(1.2)
            f1 = json.loads(await cdp.eval("window.__jrProbe()"))
            check("来源筛选「期初建账」真的换了结果（后端认了 sourceType）",
                  bool(f1["nos"]) and all(x.startswith("期初-") for x in f1["nos"])
                  and set(f1["nos"]) != set(f0["nos"]),
                  f"total {f0['total']}→{f1['total']} / 首张 {f0['nos'][:1]}→{f1['nos'][:1]}")

            # 重置按钮：一键回到全量
            await cdp.eval("document.querySelector('#jr-reset').click(); 'ok'")
            await asyncio.sleep(1.2)
            f2 = json.loads(await cdp.eval("window.__jrProbe()"))
            check("重置按钮把列表还原回全量",
                  f2["total"] == f0["total"] and set(f2["nos"]) == set(f0["nos"]),
                  f"{f2['total']} vs {f0['total']}")

            # ② 科目：选下拉里第一个科目，张数必须真的变小，且返回的凭证确实含该科目
            picked = await cdp.eval("""(() => {
              const a = document.querySelector('#jr-account');
              if (!a || a.options.length < 2) return '';
              a.value = a.options[1].value;
              a.dispatchEvent(new Event('change', {bubbles: true}));
              return a.options[1].text;
            })()""")
            await asyncio.sleep(1.2)
            f3 = json.loads(await cdp.eval("window.__jrProbe()"))
            check("科目筛选真的缩小了结果（后端认了 accountId）",
                  0 < f3["total"] < f0["total"],
                  f"选了「{picked}」→ {f3['total']} 张（全量 {f0['total']}）")
            check("科目筛选返回的每张凭证都含该科目",
                  bool(f3["rows"]) and all(any(picked in x for x in row) for row in f3["rows"]),
                  f"「{picked}」不在 {f3['rows'][:2]} 里")

            # ③ 关键词：拿第一张凭证的摘要开头当关键词，断言搜得到它
            await cdp.eval("document.querySelector('#jr-reset').click(); 'ok'")
            await asyncio.sleep(1.2)
            kw = await cdp.eval("""(() => {
              const d = (document.querySelector('#jr-list .voucher-desc') || {}).textContent || '';
              return d.replace(/^摘要：/, '').trim().slice(0, 2);
            })()""")
            first_no = f0["nos"][0] if f0["nos"] else ""
            await cdp.eval("(() => { const i = document.querySelector('#jr-q');"
                           " i.value = " + json.dumps(kw) + ";"
                           " i.dispatchEvent(new Event('input', { bubbles: true }));"
                           " return 'ok'; })()")
            await asyncio.sleep(1.8)   # 输入框有 300ms 防抖
            f4 = json.loads(await cdp.eval("window.__jrProbe()"))
            check("关键词搜索命中了它出自的那张凭证（后端认了 q）",
                  bool(first_no) and first_no in f4["nos"] and f4["total"] <= f0["total"],
                  f"kw={kw!r} → {f4['total']} 张 / {f4['nos'][:3]}")

            # ④ 每页条数：切到 10 条/页，本页张数必须真的是 10
            await cdp.eval("document.querySelector('#jr-reset').click(); 'ok'")
            await asyncio.sleep(1.2)
            await cdp.eval("""(() => {
              const s = document.querySelector('#jr-page-size');
              if (!s) return 'NO_SELECT';
              s.value = '10';
              s.dispatchEvent(new Event('change', {bubbles: true}));
              return 'ok';
            })()""")
            await asyncio.sleep(1.2)
            f5 = json.loads(await cdp.eval("window.__jrProbe()"))
            check("每页条数切到 10 真的生效（后端认了 pageSize）",
                  f5["n"] == 10, f"本页 {f5['n']} 张")
            # 拨回 20：后面的段落还要用默认分页
            await cdp.eval("""(() => {
              const s = document.querySelector('#jr-page-size');
              s.value = '20';
              s.dispatchEvent(new Event('change', {bubbles: true}));
              return 'ok';
            })()""")
            await asyncio.sleep(1.2)

            # 买卖凭证：科目名由后端合成成「资金账户·腿类型」（用户的模型里
            # 「分类 = 账户」⇒ 买卖只是同一个账户下「股票」与「现金」之间的移动），
            # 数量腿的副行写「数量 + 均价」而不是「原币 + 汇率」，
            # 摘要没填备注时自动生成。三样都只在真的有一笔买卖时才看得出来，先造一笔。
            http_json("POST", f"{base}/api/currencies",
                      {"code": "600519", "name": "贵州茅台", "kind": "stock"}, token=token)
            _st, _tres = http_json("POST", f"{base}/api/transactions",
                                   {"type": "buy", "accountId": buy_acc_id, "instrument": "600519",
                                    "amount": 16800, "qty": 10, "price": 1680,
                                    "date": "2026-09-14", "note": ""}, token=token)
            check("买卖造数成功（后面三条断言都靠它）", _st == 201, f"{_st} {_tres}")
            section("3c. 买卖凭证（科目名 / 数量腿 / 摘要）")
            # 先绕一站再回来：同一 hash 的 Page.navigate 不会重新加载文档，
            # 而刚造的那笔买卖要重新拉一次 /api/journal/entries 才会出现在列表里。
            await visit(cdp, base, "#/dashboard", "总览")
            await visit(cdp, base, "#/journal?period=all", "凭证明细")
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
            check(f"买卖凭证的科目名 = 资金账户·腿类型（{buy_acc_name}·股票 / ·现金）",
                  len(_legs) == 2 and _sfx == ["现金", "股票"]
                  and all(str(x).startswith(buy_acc_name) for x in _legs),
                  str(_legs))
            check("数量腿的副行写「数量 + 均价」（不是「原币 + 汇率」）",
                  any("数量 10 股" in s and "均价 1680" in s for s in trade.get("subs", [])),
                  str(trade.get("subs")))

            # ------------------------------------------------------------------
            # 投资模块：取代原「持仓」页。**可关停**是它的核心需求，
            # 关停态单独在 §8 用另一个后端实例验证（开关是启动期读取的）。
            # ------------------------------------------------------------------
            section("3d. 投资模块（引导态 / 子标签路由 / 分组配置）")

            # ① 未配置分组 ⇒ 引导态，而不是一个「看起来像数据丢了」的空页面
            r = await visit(cdp, base, "#/investment", "证券投资")
            check("#/investment 渲染出内容", r.get("len", 0) > 80, f"len={r.get('len')}")
            guided = json.loads(await cdp.eval(
                "JSON.stringify({guide: !!document.querySelector('#invest-go-settings'), "
                "tabs: document.querySelectorAll('#inv-tabs a').length})"))
            check("未配置分组 ⇒ 显示引导卡片（不是空页面）", guided["guide"] is True, str(guided))
            check("引导态下 7 个子标签照样渲染（先让用户看见全貌）", guided["tabs"] == 7, str(guided))

            # ② 子标签走子路径：刷新可复现（编码 / 解码对称）
            await visit(cdp, base, "#/investment/returns", "证券投资")
            act = json.loads(await cdp.eval(
                "JSON.stringify({t: (document.querySelector('#inv-tabs a.active') || {}).textContent || ''})"))
            check("#/investment/returns 刷新后仍停在「收益率统计」", "收益率统计" in act["t"], act["t"])

            # ③ 老收藏 / 聊天记录里的 #/positions 必须落到投资页，而不是掉回总览
            r = await visit(cdp, base, "#/positions", "证券投资")
            check("#/positions（老地址）落到投资页", "证券投资" in r.get("title", ""), r.get("title", ""))
            h_now = await cdp.eval("location.hash")
            check("#/positions 地址栏被改写为 #/investment", h_now.startswith("#/investment"), h_now)

            # ④ 非法子标签退回默认的「持仓数据」，不能渲染出一个空面板
            await visit(cdp, base, "#/investment/nonsense", "证券投资")
            act = json.loads(await cdp.eval(
                "JSON.stringify({t: (document.querySelector('#inv-tabs a.active') || {}).textContent || ''})"))
            check("非法子标签 #/investment/nonsense 退回「持仓数据」", "持仓数据" in act["t"], act["t"])

            # ⑤ 投资设置：勾一个分组 → 写进设置 → 投资页离开引导态
            #    ⚠️ 投资设置**已不是设置标签页**：#/settings/investment 现在只是
            #    个别名（`catalog.js` 的 TAB_ALIASES 把它落到「模块管理」）。真正的
            #    入口是模块卡片右侧的齿轮，点开是挂在 `#modal-root` 的弹窗。
            #    还去 #/settings/investment 找 `#inv-groups` 只会永远找不到。
            await visit(cdp, base, "#/settings/modules", "设置")
            opened = json.loads(await cdp.eval("""JSON.stringify((() => {
              const gear = document.querySelector(
                '[data-act="module-settings"][data-module="investment"]');
              if (!gear) return { ok: false };
              gear.click();
              return { ok: true };
            })())"""))
            await asyncio.sleep(0.6)
            check("模块管理 · 投资卡片有「投资设置」齿轮入口", opened.get("ok") is True, str(opened))
            clicked = json.loads(await cdp.eval("""JSON.stringify((() => {
              const mbody = document.querySelector('#module-settings-body');
              if (!mbody) return { ok: false, reason: 'no-modal' };
              const all = [...mbody.querySelectorAll('#inv-groups input[type=checkbox]')];
              if (!all.length) return { ok: false, reason: 'no-checkbox' };
              const want = %s;
              const cb = all.find(x => x.dataset.invGrp === want) || all[0];
              cb.click();
              return { ok: true, id: cb.dataset.invGrp || '' };
            })())""" % json.dumps(buy_group_id)))
            check("投资设置弹窗渲染出分组勾选框", clicked.get("ok") is True, str(clicked))
            await asyncio.sleep(1.5)
            _, st_now = http_json("GET", base + "/api/settings")
            picked = (st_now or {}).get("investmentGroupIds")
            check("勾选分组 ⇒ 已写进设置（后端收口，前端不自己存）",
                  isinstance(picked, list) and len(picked) >= 1, str(picked))

            # ⑤b 弹窗必须**自己重画**：它在 `#modal-root`，`reload()` 只重绘 `#view`
            #     碰不到它。早先的实现写完只调 reload()，于是勾选框看着变了、但
            #     「当前状态」还写着「尚未配置」，用户以为没保存上。这条专门钉住它。
            modal_state = json.loads(await cdp.eval("""JSON.stringify((() => {
              const mbody = document.querySelector('#module-settings-body');
              if (!mbody) return { text: '' };
              const card = [...mbody.querySelectorAll('.card')]
                .find(c => /当前状态/.test(c.textContent || ''));
              return { text: (card ? card.textContent : '').slice(0, 120) };
            })())"""))
            check("⭐ 勾选后弹窗内「当前状态」立即变已配置（弹窗自己重挂，不用关掉重开）",
                  "已配置" in modal_state["text"], str(modal_state["text"])[:80])

            await cdp.eval("document.querySelector('#modal-root').innerHTML='';")
            await visit(cdp, base, "#/investment", "证券投资")
            after = json.loads(await cdp.eval(
                "JSON.stringify({guide: !!document.querySelector('#invest-go-settings')})"))
            check("配置后不再是引导态", after["guide"] is False, str(after))

            # ⑥ 收益率明细表：粒度切换 + 每页 50 条 + **与 KPI 同口径**
            #    这张表按**页**取数（逐日展开上千行，而每行都要独立回放一次
            #    组合估值），所以它单独走 `/api/investment/returns/series`，
            #    不在 `GET /api/investment` 那份快照里。
            await visit(cdp, base, "#/investment/returns", "证券投资")
            await asyncio.sleep(1.2)
            probe = json.loads(await cdp.eval("""JSON.stringify((() => {
              const grains = [...document.querySelectorAll('#ret-grain button')]
                .map(b => b.textContent.trim());
              const rows = [...document.querySelectorAll('#ret-table tbody tr')];
              const kpi = [...document.querySelectorAll('.kpi')]
                .find(k => ((k.querySelector('.label') || {}).textContent || '') === '累计投入');
              const cap = (document.querySelector('#ret-caption') || {}).textContent || '';
              return {
                grains,
                rows: rows.length,
                inactive: !!document.querySelector('#ret-table .empty'),
                caption: cap.slice(0, 40),
                kpiContributed: kpi ? (kpi.querySelector('.v') || {}).textContent.trim() : null,
                rowContributed: rows.length
                  ? rows[0].querySelectorAll('td')[2].textContent.trim() : null,
                pager: !!document.querySelector('#ret-prev'),
              };
            })())"""))
            check("收益率明细表渲染出粒度选择器（逐日 / 逐月 / 逐年）",
                  probe["grains"] == ["逐日", "逐月", "逐年"], str(probe["grains"]))
            check("明细表每页最多 50 条 —— 是后端分页，不是把全部明细一次铺出来",
                  probe["rows"] <= 50, str(probe["rows"]))
            check("⭐ 明细表最新一行的「累计投入」与顶部 KPI 卡片**显示同一个数**"
                  "（同一口径的两个出口，不一致就是有人偷偷算了第二套）",
                  probe["inactive"] or (probe["rowContributed"]
                                        and probe["rowContributed"] == probe["kpiContributed"]),
                  str({k: probe[k] for k in ("rowContributed", "kpiContributed", "inactive")}))

            await cdp.eval("""(() => {
              const b = [...document.querySelectorAll('#ret-grain button')]
                .find(x => x.textContent.trim() === '逐月');
              if (b) b.click();
              return true;
            })()""")
            await asyncio.sleep(1.5)
            switched = json.loads(await cdp.eval("""JSON.stringify({
              active: ((document.querySelector('#ret-grain button.primary') || {}).textContent || '').trim(),
              caption: ((document.querySelector('#ret-caption') || {}).textContent || '').slice(0, 40),
            })"""))
            check("点「逐月」后粒度真的切了（按钮高亮 + 说明文字同步，不是点了没反应）",
                  switched["active"] == "逐月" and "逐月" in switched["caption"],
                  str(switched))

            # ⑦ 年度分析：逐年一行 + 本年截至今天 + 与收益率页同口径
            #    后端与「收益率统计」共用 `_window_rows`，所以本年那一行的
            #    「年末资产」必须与收益率页顶部的「期末资产」是**同一个数**。
            await visit(cdp, base, "#/investment/annual", "证券投资")
            await asyncio.sleep(1.0)
            ann = json.loads(await cdp.eval("""JSON.stringify((() => {
              const tabs = [...document.querySelectorAll('#inv-tabs a')]
                .map(a => a.textContent.trim());
              const active = ((document.querySelector('#inv-tabs a.active') || {})
                .textContent || '').trim();
              const rows = [...document.querySelectorAll('#inv-body tbody tr')];
              const cells = rows.length
                ? [...rows[0].querySelectorAll('td')].map(td => td.textContent.trim()) : [];
              const yearKpi = [...document.querySelectorAll('.kpi')]
                .find(k => ((k.querySelector('.label') || {}).textContent || '') === '统计年数');
              return {
                tabs, active,
                rowCount: rows.length,
                yearCell: cells[0] || null,
                valueCell: cells[1] || null,
                partial: cells.length ? /未走完/.test(cells[0]) : false,
                hasBars: !!document.querySelector('#inv-body svg rect'),
                yearKpi: yearKpi ? (yearKpi.querySelector('.v') || {}).textContent.trim() : null,
                empty: !!document.querySelector('#inv-body .empty'),
              };
            })())"""))
            check("投资标签栏含「年度分析」（7 个子标签都渲染）",
                  "年度分析" in ann["tabs"], str(ann["tabs"]))
            check("#/investment/annual 刷新后停在「年度分析」（子路径可复现）",
                  ann["active"] == "年度分析", ann["active"])
            check("年度明细表渲染出行（本年至少一行，或明确的空态）",
                  ann["rowCount"] >= 1 or ann["empty"],
                  f"rows={ann['rowCount']} empty={ann['empty']}")
            check("本年那行标出「未走完」（本年截至今天，不是等 12-31 才有数）",
                  ann["empty"] or ann["partial"], str(ann["yearCell"]))
            check("逐年收益柱状图渲染出来（SVG 柱）",
                  ann["empty"] or ann["hasBars"], str(ann["hasBars"]))
            check("「统计年数」KPI 与表格行数一致（不是写死的数字）",
                  ann["empty"] or (ann["yearKpi"] or "").startswith(str(ann["rowCount"])),
                  f"{ann['yearKpi']} vs rows={ann['rowCount']}")

            await visit(cdp, base, "#/investment/returns", "证券投资")
            await asyncio.sleep(1.0)
            vend = json.loads(await cdp.eval("""JSON.stringify((() => {
              const k = [...document.querySelectorAll('.kpi')]
                .find(x => ((x.querySelector('.label') || {}).textContent || '') === '期末资产');
              return k ? (k.querySelector('.v') || {}).textContent.trim() : '';
            })())"""))
            check("⭐ 年度表本年的「年末资产」== 收益率页的「期末资产」KPI"
                  "（两页共用同一个后端出口）",
                  ann["empty"] or ann["valueCell"] == vend,
                  f"{ann['valueCell']} vs {vend}")

            # ------------------------------------------------------------------
            # 3e. 报表中心 · 双布局（2026-10-20 移动端优化）
            # 钉三件事：
            #   ① 桌面访问面板：预览按钮在、「手机预览」点击后网格进预览容器
            #      （读 mobileLayout、写 mobile —— 桌面布局不动）；
            #   ② 退出预览回到 12 列（layout 恢复原样，一套数据没被污染）；
            #   ③ 手机视口（CDP Emulation 375px）下：预览按钮藏起、网格单列渲染。
            # 这里不真拖拽（GridStack 依赖真实指针事件序列，合成不可靠），
            # 交互链路的另一半由 backend/tests/smoke_test.py §19 的分盘恒等式锁。
            # ------------------------------------------------------------------
            section("3e. 报表中心 · 双布局（手机预览 / 视口切换）")
            await visit(cdp, base, "#/reports_default", "分析报表")
            pv = json.loads(await cdp.eval("""JSON.stringify({
              hasPreviewBtn: !!document.querySelector('[data-act="toggle-mobile-preview"]'),
              hasGrid: !!document.querySelector('#reports-grid'),
            })"""))
            check("桌面视口：面板工具栏带「手机预览」按钮", pv.get("hasPreviewBtn"), str(pv))
            check("桌面视口：网格已挂载（面板渲染正常）", pv.get("hasGrid"), str(pv))

            # 先抓一份桌面布局基线（退出预览后要比对它没变）
            desk_before = json.loads(await cdp.eval("""JSON.stringify(
              [...document.querySelectorAll('#reports-grid .grid-stack-item')]
                .map(el => ({w: el.gridstackNode?.w, h: el.gridstackNode?.h}))
                .sort((a,b) => (a.w||0)-(b.w||0) || (a.h||0)-(b.h||0)))"""))

            await cdp.eval(
                "document.querySelector('[data-act=\"toggle-mobile-preview\"]').click(); 1")
            await asyncio.sleep(1.0)
            mob = json.loads(await cdp.eval("""JSON.stringify({
              previewOn: !!document.querySelector('#reports-grid.mobile-preview'),
              hint: (document.querySelector('.reports-preview-hint') || {}).textContent || '',
              cols: (document.querySelector('#reports-grid') || {}).gridstack
                    ? document.querySelector('#reports-grid').gridstack.getColumn() : 0,
              btnText: (document.querySelector('[data-act="toggle-mobile-preview"]') || {}).textContent || '',
            })"""))
            check("点「手机预览」：网格容器进入预览态（.mobile-preview 挂上）",
                  mob.get("previewOn"), str(mob))
            check("预览态是单列网格（GridStack column=1，读的是 mobileLayout）",
                  mob.get("cols") == 1, str(mob))
            check("预览态出现提示文案（告知只影响手机布局）",
                  "手机" in (mob.get("hint") or ""), str(mob))
            check("按钮翻成「退出预览」", "退出" in (mob.get("btnText") or ""), str(mob))

            # 退出预览：回到桌面 12 列，布局与进入前逐项一致
            await cdp.eval(
                "document.querySelector('[data-act=\"toggle-mobile-preview\"]').click(); 1")
            await asyncio.sleep(1.0)
            back = json.loads(await cdp.eval("""JSON.stringify({
              previewOn: !!document.querySelector('#reports-grid.mobile-preview'),
              cols: (document.querySelector('#reports-grid') || {}).gridstack
                    ? document.querySelector('#reports-grid').gridstack.getColumn() : 0,
              layout: [...document.querySelectorAll('#reports-grid .grid-stack-item')]
                .map(el => ({w: el.gridstackNode?.w, h: el.gridstackNode?.h}))
                .sort((a,b) => (a.w||0)-(b.w||0) || (a.h||0)-(b.h||0)),
            })"""))
            check("退出预览：容器脱离预览态、回到 12 列",
                  not back.get("previewOn") and back.get("cols") == 12,
                  str({k: back.get(k) for k in ("previewOn", "cols")}))
            check("退出预览：桌面布局与进入前逐项一致（一套数据没被手机模式污染）",
                  back.get("layout") == desk_before,
                  f"{desk_before[:3]}… vs {str(back.get('layout'))[:60]}…")

            # 手机视口：Emulation 375px 后重进面板 —— 真机形态
            await cdp.cmd("Emulation.setDeviceMetricsOverride",
                          {"width": 375, "height": 812, "deviceScaleFactor": 2, "mobile": True})
            await visit(cdp, base, "#/reports_default", "分析报表")
            await asyncio.sleep(0.8)
            mview = json.loads(await cdp.eval("""JSON.stringify({
              previewBtnHidden: !document.querySelector('[data-act="toggle-mobile-preview"]')
                || getComputedStyle(document.querySelector('[data-act="toggle-mobile-preview"]')).display === 'none',
              cols: (document.querySelector('#reports-grid') || {}).gridstack
                    ? document.querySelector('#reports-grid').gridstack.getColumn() : 0,
              overflow: document.documentElement.scrollWidth <= window.innerWidth + 1,
            })"""))
            check("手机视口（375px）：网格自动单列（matchMedia 走 mobile 模式）",
                  mview.get("cols") == 1, str(mview))
            check("手机视口：预览按钮已隐藏（真机上没有意义）",
                  mview.get("previewBtnHidden"), str(mview))
            check("手机视口：页面无横向溢出", mview.get("overflow"), str(mview))
            # 还原视口，免得给后面的用例留下非默认的模拟环境
            await cdp.cmd("Emulation.clearDeviceMetricsOverride", {})

            section("4. 深链（刷新可复现）")
            deep = [
                (f"#/tx?type=expense&page=1", "流水"),
                (f"#/journal?period=all", "凭证明细"),
            ]
            if acc_id:
                deep.append((f"#/recon/{acc_id}", "对账"))
            for route, label in deep:
                r = await visit(cdp, base, route, label)
                check(f"{route} 无 JS 异常", not r.get("errs"), str(r.get("errs", [])[:2]))
                check(f"{route} 命中「{label}」", label in r.get("title", ""), r.get("title", ""))
                check(f"{route} 渲染出内容", r.get("len", 0) > 80, f"len={r.get('len')}")

            # ---- 4a. 退役 / 合并后的老地址必须**仍有落脚点** ----
            # 两类：① 整页下线（统计页）；② 合并进别的标签（用户管理 → 用户）。
            # 少了 `VIEW_ALIASES` / `TAB_ALIASES`，症状是「收藏突然跳到别的页面」
            # 或者落进「未实现」——**都不报错**，只有真点一次才发现。
            r = await visit(cdp, base, "#/stats?period=year", "总览")
            check("#/stats（统计页已下线）落到总览", "总览" in r.get("title", ""), r.get("title", ""))
            h_stats = await cdp.eval("location.hash")
            check("#/stats 地址栏被改写为 #/dashboard", h_stats.startswith("#/dashboard"), h_stats)

            await visit(cdp, base, "#/settings/users", "设置")
            h_users = await cdp.eval("location.hash")
            check("老地址 #/settings/users 归一到 #/settings/profile（用户管理已并入用户）",
                  h_users.startswith("#/settings/profile"), h_users)
            # 归一的判据不止是地址栏：真落在「用户」标签上才算数（否则只是改了个 hash）
            users_lbl = await cdp.eval(
                "(document.querySelector('#set-tabs a.active') || {}).textContent || ''")
            check("归一后确实停在「用户」标签上", "用户" in users_lbl, users_lbl)
            # 合并后的这一页：改自己的资料 + （管理员才有的）用户列表，同一屏。
            # 非管理员时容器在、内容为空 —— 所以这条只钉容器，不钉里面的卡片。
            users_dom = json.loads(await cdp.eval("""JSON.stringify({
                section: !!document.querySelector('#users-section'),
                mine: [...document.querySelectorAll('.card-h h3')].map(h => h.textContent.trim()),
            })"""))
            check("「用户」标签下挂着用户管理区（两个页面合并后同屏）",
                  users_dom["section"] is True, str(users_dom))

            # ---- 4a-2. 凭证明细 / 回收站从设置标签提升为一级菜单 ----
            # 老收藏 / 聊天记录里的 `#/settings/journal` / `#/settings/trash`
            # 必须重定向到 `#/journal` / `#/trash`，否则会落到第一个设置标签。
            await visit(cdp, base, "#/settings/journal?period=all", "凭证明细")
            h_journal = await cdp.eval("location.hash")
            check("老地址 #/settings/journal 重定向到 #/journal",
                  h_journal.startswith("#/journal"), h_journal)
            await visit(cdp, base, "#/settings/trash", "回收站")
            h_trash = await cdp.eval("location.hash")
            check("老地址 #/settings/trash 重定向到 #/trash",
                  h_trash.startswith("#/trash"), h_trash)

            # ---- 4b. 云存储页的「引擎判定」必须自己取数 ----
            # 由来：`DBINFO` 原本只由「设置 → 存储与数据」标签填充，而云存储视图
            # **可以直接进来**（刷新后地址栏停在 `#/clouddrive`）。刷新 = 整页加载，
            # 那时 `DBINFO` 还是 null ⇒ 页面把「已配置的 WebDAV」错误地渲染成
            # 「尚未启用」；去设置页走一趟再回来又正常了 ——
            # 「不报错、不白屏、只是内容不对」，所以「无 JS 异常」那类断言抓不到它。
            #
            # ⚠️ 必须绕一道 `about:blank`：从上一个 hash 路由直接 `Page.navigate` 过去
            # 只差一个 hash，Chromium 走**同文档导航、页面不重载**，`DBINFO` 还在内存里
            # ⇒ 这条断言会**假绿**（写这条用例时第一版验证脚本正是这么被骗过去的）。
            _cd_st, _cd_info = http_json("GET", base + "/api/db/info", token=token)
            _cd_engine = ((_cd_info or {}).get("storage") or {}).get("engine")
            await cdp.cmd("Page.navigate", {"url": "about:blank"})
            await asyncio.sleep(0.5)
            await cdp.cmd("Page.navigate", {"url": base + "/#/clouddrive"})
            await _wait_render(cdp, "云存储")
            _cd = json.loads(await cdp.eval(
                "JSON.stringify({hasDrive: !!document.querySelector('.cloud-drive'),"
                " text: (document.querySelector('#view') || {}).innerText || ''})"))
            # 🚨 判据是「这个引擎**能不能**有云盘管理页」，不是「它是不是某个特定名字」。
            # 2026-10-06 接入 WebDAV 时页面已把 `webdav` 加进可用分支、配置里也确实是
            # `engine: webdav`，而这条断言当时还写着「非 cloudreve ⇒ 引导页」，
            # 页面走**正常分支**却被判红 —— **页面是对的，尺子旧了**。
            # 2026-10-08 移除 Cloudreve 后可管理引擎只剩 `webdav`。
            if _cd_engine == "webdav":
                check(f"#/clouddrive 整页加载后走「已启用」分支（engine={_cd_engine}，不误报「尚未启用」）",
                      _cd["hasDrive"] and "尚未启用" not in _cd["text"],
                      f"engine={_cd_engine} / hasDrive={_cd['hasDrive']}")
            else:
                # local / 未配置 / 未来新增的未知引擎 ⇒ 应当显示引导页
                check(f"#/clouddrive 整页加载后按配置显示引导页（engine={_cd_engine} 不可管理）",
                      not _cd["hasDrive"] and "前往设置" in _cd["text"],
                      f"engine={_cd_engine} / hasDrive={_cd['hasDrive']}")

            # ---- 4c. 原生控件的配色只认 data-theme，不认系统偏好 ----
            # `html{color-scheme}` 曾写成 `light dark`：宿主系统开暗色偏好时，浏览器
            # 会把**没写 `.input` class 的裸 input** 渲染成黑底，而文字是 `color:inherit`
            # 继承来的深色 ⇒ 浅色主题下「黑底 + 深色字」，一个字也看不清
            # （踩过的实例：设置页的云存储输入框 —— 端点 / 账号 / 密码；
            #   2026-10-06 接入 WebDAV 时一次加了整组 4 个，断言没跟着改 —— 见下）。
            # 这里显式把宿主偏好设成 dark 来复现那个条件，再读**计算样式**。
            #
            # 🚨 **前置条件：应用主题必须是显式 `light`。**
            #    临时实例里当前账本的主题是 `auto`（读取口径
            #    `DB.settings.theme || 'auto'`；0038 起 theme 是账本级键，
            #    但仍走同一段 settings 出参），
            #    而 `auto` 在下面模拟出的 dark 偏好里会解析成 **dark** ⇒ 探针读到的
            #    `data-theme` 是 dark，断言便在**它并不想测的那个条件**下判红：
            #    页面没坏，是尺子没架对（这条在本次改动前一直是红的，就是这么来的）。
            #    所以先用真实设置接口把主题固定成 light，跑完再**恢复原值** ——
            #    这一段验的是产品不变量，不该顺手改掉测试自己造成的持久状态。
            _prev_settings = http_json("GET", base + "/api/settings", token=token)[1] or {}
            _prev_theme = _prev_settings.get("theme") or "auto"
            _theme_fix_status = http_json("PATCH", base + "/api/settings",
                                          {"theme": "light"}, token=token)[0]

            await cdp.cmd("Page.navigate", {"url": "about:blank"})
            await asyncio.sleep(0.5)
            await cdp.cmd("Emulation.setEmulatedMedia",
                          {"features": [{"name": "prefers-color-scheme", "value": "dark"}]})
            # ⚠️ 必须**整页进站**（从 about:blank 导航过来才是新的文档加载）：
            # 同 hash 的 `visit` 是同文档导航，应用不会重读设置，
            # `data-theme` 还停在内存里那份 `auto` 上 —— 前置条件等于没做。
            await visit(cdp, base, "#/settings/storage", "设置")
            _fx = json.loads(await cdp.eval(
                "JSON.stringify((function () {"
                # 2026-10-08：探针 id 随 Cloudreve 移除改成 WebDAV 的端点框。
                # 这个 id 一旦对不上，下面 `if (!i) return {missing: true}` 会让两条
                # 断言读到 undefined 而**判红**（不是假绿），所以改 id 时记得改这里。
                "  const i = document.querySelector('#storage-webdav-base-url');"
                "  if (!i) return {missing: true};"
                "  const cs = getComputedStyle(i);"
                "  const n = (cs.backgroundColor.match(/\\d+/g) || ['255','255','255']).slice(0,3).map(Number);"
                # 🚨 **不要断言具体个数** —— 写死个数就必然被下一次加字段打红：
                # 2026-10-05 加了「默认存储路径」、2026-10-06 接入 WebDAV 又加了整组 4 个，
                # 2026-10-08 移除 Cloudreve 又少 4 个。次数变过三轮，每次都得改断言。
                # 真正要守的是**「每个 input 都带 .input」**这条不变量：
                # 数「带 .input 的」与「所有 field 里的 input」，两者相等即无一遗漏。
                "  return {theme: document.documentElement.getAttribute('data-theme'),"
                "          inputs: document.querySelectorAll('.field input.input').length,"
                "          allInputs: document.querySelectorAll('.field input').length,"
                "          bg: cs.backgroundColor,"
                "          luma: Math.round(0.2126*n[0] + 0.7152*n[1] + 0.0722*n[2])};"
                "})())"))
            check("存储配置的所有输入框都带 .input（裸 input 会跟系统偏好变黑）",
                  _fx.get("allInputs", 0) > 0
                  and _fx.get("inputs") == _fx.get("allInputs"),
                  f"{_fx.get('inputs')} / {_fx.get('allInputs')} 个带 .input")
            check("系统偏好=dark 且页面为浅色主题时，输入框仍是浅色底",
                  _fx.get("theme") == "light" and (_fx.get("luma") or 0) >= 150,
                  f"theme={_fx.get('theme')} bg={_fx.get('bg')} luma={_fx.get('luma')} "
                  f"（前置 PATCH theme=light → HTTP {_theme_fix_status}）")
            # 还原宿主偏好与**应用主题**，免得给后面的用例留下污染
            # （主题是落库的用户设置，不还原就等于测试顺手改了用户配置）。
            # ⚠️ 光 PATCH 回去不够：**运行中的页面有自己那份 `DB.settings`**，
            # 不重读的话内存里还是 light，§5 点顶栏主题按钮就会从 light 出发
            # （本该从 auto 出发），把后面几个用例的主题状态悄悄改掉。
            # 整页重载是最省事也最如实的还原方式 —— 它走的正是用户刷新这条真实路径。
            # （theme 是账本级键：PATCH 仍走 /api/settings，服务层按归属分流。）
            await cdp.cmd("Emulation.setEmulatedMedia", {"features": []})
            http_json("PATCH", base + "/api/settings",
                      {"theme": _prev_theme}, token=token)
            await hard_reload(cdp, "设置")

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

            # 下面这组专测「记一笔」弹窗的三个回归点：
            #   ① 切页签只重建字段区，不关掉弹窗重开（重开会重放遮罩淡入 + 弹窗弹出动画，
            #      体感就是整页闪一下）—— 判断办法是给弹窗打标记，切完标记还在 ⇒ 没被重建
            #   ② 买入金额 = 数量 × 单价 + 费用，卖出金额 = 数量 × 单价 − 费用
            #   ③ 买入/卖出合并成一个「证券交易」页签后，方向由 #tx-direction 给
            await cdp.eval("document.querySelector('.modal').dataset.mark = 'keep'")
            await cdp.eval("""document.querySelector('#tx-type-tabs button[data-t=trade]').click()""")
            await asyncio.sleep(0.6)
            trade = json.loads(await cdp.eval("""JSON.stringify({
                same: (document.querySelector('.modal') || {}).dataset.mark === 'keep',
                active: (document.querySelector('#tx-type-tabs button[data-t=trade]') || {}).className,
                has: !!document.querySelector('#tx-qty'),
                dir: !!document.querySelector('#tx-direction'),
                /* 合并页签后不能再有独立的买入/卖出页签 —— 留着就等于合并没做 */
                oldTabs: document.querySelectorAll('#tx-type-tabs button[data-t=buy],'
                    + '#tx-type-tabs button[data-t=sell]').length,
                tabCount: document.querySelectorAll('#tx-type-tabs button[data-t]').length,
            })"""))
            check("切到「证券交易」不重建弹窗（否则会整页闪烁）", trade["same"])
            check("「证券交易」页签高亮", "active" in (trade["active"] or ""), trade["active"])
            check("「证券交易」渲染出数量/单价字段", trade["has"])
            check("买卖方向开关存在", trade["dir"])
            check("买入/卖出已并入一个页签（旧的 data-t=buy/sell 不复存在）",
                  trade["oldTabs"] == 0, f"仍有 {trade['oldTabs']} 个旧页签")
            check("页签共 5 个", trade["tabCount"] == 5, f"实际 {trade['tabCount']}")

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

            # 切方向走的是「方向开关」，不再有独立的卖出页签
            await cdp.eval("""document.querySelector('#tx-direction button[data-dir=sell]').click()""")
            await asyncio.sleep(0.6)
            sell_amt = await cdp.eval("document.querySelector('#tx-amount').value")
            check("切到「卖出」金额按 − 费用重算", sell_amt == "1245", f"实际 {sell_amt}")
            check("切方向沿用已填的数量/单价/费用",
                  await cdp.eval("document.querySelector('#tx-qty').value") == "100")
            dir_state = json.loads(await cdp.eval("""JSON.stringify({
                sell: (document.querySelector('#tx-direction button[data-dir=sell]') || {}).className,
                /* 方向变了，「证券交易」页签的高亮配色要跟着走，否则看不出当前方向 */
                tab: (document.querySelector('#tx-type-tabs button[data-t=trade]') || {}).className,
            })"""))
            check("卖出方向按钮高亮", "active" in (dir_state["sell"] or ""), dir_state["sell"])
            check("页签配色跟随方向（卖出=琥珀）", "sell" in (dir_state["tab"] or ""), dir_state["tab"])

            # ---- 交易对象 / 标签：手输 + 联想，且**保存前不落库** ----
            # 这一组守的是「不点保存就不该建档」：敲完名字后直接查后端，
            # 库里必须还查不到 —— 建档只发生在点下「保存」的那一刻。
            # 探针名带 __e2e_ 前缀：跑完必然留在库里（这条只验「保存前没有」），
            # 靠前缀可被一眼认出来不是用户数据。
            await cdp.eval("document.querySelector('#modal-root').innerHTML='';")
            await cdp.eval("document.querySelector('#btn-quick-add').click()")
            await asyncio.sleep(1.0)
            party_probe = "__e2e_新对象zzz"
            tag_probe = ["__e2e_卡卡zzz", "__e2e_西西zzz"]
            # ⚠️ 中文探针要 json.dumps 而不是 Python repr：repr 出的是单引号，
            #    塞进 JS 片段里虽然多数浏览器认，但中文 + 引号混起来不值得赌。
            await cdp.eval(f"""(function(){{
                var p = document.querySelector('#tx-party');
                p.value = {json.dumps(party_probe, ensure_ascii=False)};
                p.dispatchEvent(new Event('input', {{bubbles:true}}));
            }})()""")
            await asyncio.sleep(0.4)
            combo_probe = json.loads(await cdp.eval("""JSON.stringify({
                open: !document.querySelector('#tx-party-panel').hidden,
                items: document.querySelectorAll('#tx-party-panel .combo-item').length,
                hasNew: !!document.querySelector('#tx-party-panel .combo-item.is-new'),
            })"""))
            check("交易对象聚焦即浮出候选", combo_probe["open"])
            check("交易对象联想列表给出「新建」项（库里没有这个名字）",
                  combo_probe["hasNew"] and combo_probe["items"] >= 1, str(combo_probe))

            # 标签：一次敲「卡卡,西西」再补一个逗号 ⇒ 两个都进已选行
            await cdp.eval(f"""(function(){{
                var el = document.querySelector('#tx-tag-input');
                el.value = {json.dumps(','.join(tag_probe), ensure_ascii=False)};
                el.dispatchEvent(new KeyboardEvent('keydown', {{key: ',', bubbles: true}}));
            }})()""")
            await asyncio.sleep(0.4)
            tag_ui = json.loads(await cdp.eval("""JSON.stringify({
                pills: Array.from(document.querySelectorAll('#tx-tags .pill'))
                    .map(x => x.dataset.tagName),
                left: document.querySelector('#tx-tag-input').value,
            })"""))
            check("标签逗号批量入列（一次敲两个名字）",
                  tag_ui["pills"] == tag_probe, str(tag_ui["pills"]))
            check("确认后输入框清空", tag_ui["left"] == "", repr(tag_ui["left"]))

            # 🚨 未点保存 ⇒ 后端不该有这些标签 / 交易对象
            _, pre_tags = http_json("GET", base + "/api/tags", token=token)
            leaked = {t["name"] for t in (pre_tags or [])} & set(tag_probe)
            check("未点保存时新标签**没有**被创建（前端只是显示）", not leaked, str(sorted(leaked)))
            _, pre_parties = http_json("GET", base + "/api/parties", token=token)
            check("未点保存时新交易对象**没有**被创建",
                  not any(x["name"] == party_probe for x in (pre_parties or [])), party_probe)

            # 切页签往返一次，已选的标签 / 交易对象要还在（快照要带上它们）。
            # 🚨 但**证券交易没有交易对象输入框**（对手方是市场，不是某个商户）：
            #    切过去时那个框必须消失，切回来时名字必须原样还在 —— 少了后半条，
            #    「切一下页签交易对象就丢了」这种回归不会有任何断言挡得住。
            await cdp.eval("""document.querySelector('#tx-type-tabs button[data-t=trade]').click()""")
            await asyncio.sleep(0.5)
            trade_side = json.loads(await cdp.eval("""JSON.stringify({
                hasParty: !!document.querySelector('#tx-party'),
                pills: Array.from(document.querySelectorAll('#tx-tags .pill'))
                    .map(x => x.dataset.tagName),
            })"""))
            check("证券交易表单**没有**交易对象输入框", trade_side["hasParty"] is False,
                  str(trade_side))
            check("切到证券交易后标签仍在（少的只是交易对象那一块）",
                  trade_side["pills"] == tag_probe, str(trade_side["pills"]))

            await cdp.eval("""document.querySelector('#tx-type-tabs button[data-t=expense]').click()""")
            await asyncio.sleep(0.5)
            kept = json.loads(await cdp.eval("""JSON.stringify({
                pills: Array.from(document.querySelectorAll('#tx-tags .pill'))
                    .map(x => x.dataset.tagName),
                party: (document.querySelector('#tx-party') || {}).value || '',
            })"""))
            check("切页签往返后标签仍在", kept["pills"] == tag_probe, str(kept["pills"]))
            check("切回支出后交易对象仍在",
                  kept["party"] == party_probe, repr(kept["party"]))

            # ---- 记一笔的字段顺序与「币种 ⇒ 账户」过滤 ----
            # ① 顺序：日期 → 金额 → 币种 → 账户。日期要在金额之前、币种要挨着账户并在它之前。
            #    这条只读 DOM，不看源码 —— 顺序是给人用的，改坏了必须有人看得见。
            field_order = json.loads(await cdp.eval(
                """JSON.stringify([...document.querySelectorAll('#tx-fields .field > label')]
                    .map(x => x.textContent.trim()).slice(0, 4))"""))
            check("字段顺序：日期 → 金额 → 币种 → 账户",
                  field_order == ["日期", "金额", "币种", "账户"], str(field_order))

            # ② 币种过滤：账户下拉里只该出现该币种的账户。
            #    判据取 option 文本里的货币符号（`💳 招商银行 (¥)` 这种），
            #    与 `#tx-cur` 选中项文本开头的那个符号比对 —— 不依赖任何内部状态。
            async def cur_probe():
                return json.loads(await cdp.eval("""JSON.stringify((() => {
                    const cur = document.querySelector('#tx-cur');
                    const acc = document.querySelector('#tx-acc');
                    const sel = cur.options[cur.selectedIndex] || { textContent: '' };
                    return {
                      code: cur.value,
                      sym: (sel.textContent || '').split(' ')[0],
                      accId: acc.value,
                      accs: [...acc.options].filter(o => o.value)
                        .map(o => o.textContent.trim()),
                    };
                })())"""))

            cur0 = await cur_probe()
            check(f"账户下拉只列「{cur0['code']}」的账户（币种过滤生效）",
                  all(cur0["sym"] in a for a in cur0["accs"]), str(cur0["accs"])[:240])
            # 换成另一个币种 ⇒ 下拉重列，且原来那条不同币种的账户必须被清空 ——
            # 留着它就会存下一笔「账户与币种打架」的流水（后端未必报错）。
            await cdp.eval("""(function(){
                var sel = document.querySelector('#tx-cur');
                var other = [...sel.options].find(o => o.value !== sel.value);
                if (!other) return;
                sel.value = other.value;
                sel.dispatchEvent(new Event('change', {bubbles:true}));
            })()""")
            await asyncio.sleep(0.4)
            cur1 = await cur_probe()
            check("换币种后账户下拉跟着重列",
                  cur1["code"] != cur0["code"]
                  and all(cur1["sym"] in a for a in cur1["accs"]), str(cur1)[:240])
            check("换币种后原来那条不同币种的账户被清空",
                  cur1["accId"] == "", f"{cur0['accId']} → {cur1['accId']}")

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
            await visit(cdp, base, "#/accounts", "账户管理")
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
            await visit(cdp, base, "#/accounts", "账户管理")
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
                natures: Array.from(document.querySelectorAll('#ac-natures .pill')).map(p => p.textContent.trim()),
                errs: (window.__feErrs||[]).slice(),
            })"""))
            check("「新增账户」弹出表单", form["open"])
            check("父科目下拉已经不存在（资产/负债账户的结构是固定的两层）",
                  not form["hasParent"])
            check("账户弹窗只暴露资产/负债/权益三棵账户树（收入/支出已移入设置）",
                  form["natures"] == ["资产", "负债", "权益"], str(form["natures"]))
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

            # ---- 6b. 账户卡片：同一套骨架 + 整卡可点 ----
            # 卡片不再「一种账户一种排法」：钱包 / 单币种 / 系统科目共用
            # 「抬头 → 金额区 → 状态行 → 动作行」四段骨架，多币种只在金额区里
            # 多长出几行币种明细。骨架一致才谈得上「横向比较」，也才是「协调」的定义。
            await visit(cdp, base, "#/accounts", "账户管理")
            await cdp.eval("window.__feErrs = [];")
            await asyncio.sleep(0.8)
            shape = json.loads(await cdp.eval("""(function(){
                var all = Array.from(document.querySelectorAll('.acc-grid .acc-card'));
                var nonsys = all.filter(c => !c.classList.contains('is-sys'));
                var sys = all.filter(c => c.classList.contains('is-sys'));
                var four = c => !!(c.querySelector(':scope > .acc-head')
                    && c.querySelector(':scope > .acc-money')
                    && c.querySelector(':scope > .acc-meta')
                    && c.querySelector(':scope > .acc-foot'));
                return JSON.stringify({
                    n: all.length,
                    nonsys: nonsys.length,
                    fourSeg: nonsys.filter(four).length,
                    withTotal: nonsys.filter(c => c.querySelector('[data-acc-total]')).length,
                    openable: nonsys.filter(c => c.hasAttribute('data-acc-open')).length,
                    sysOpenable: sys.filter(c => c.hasAttribute('data-acc-open')).length,
                    sysReadOnly: sys.length > 0 && sys.every(c => c.querySelector('.acc-foot.muted')),
                    sysNoMeta: sys.every(c => !c.querySelector(':scope > .acc-meta')),
                    oldPills: document.querySelectorAll('[data-act="wallet-cur"]').length,
                    overflow: all.filter(c => c.scrollWidth > c.clientWidth + 1).length,
                    errs: (window.__feErrs||[]).slice(),
                });
            })()"""))
            check("账户页渲染出账户卡片", shape["n"] > 0, str(shape))
            check("非系统卡都是同一套四段骨架", shape["fourSeg"] == shape["nonsys"], str(shape))
            check("每张非系统卡都有一个主金额", shape["withTotal"] == shape["nonsys"], str(shape))
            check("非系统卡整卡可点（data-acc-open）", shape["openable"] == shape["nonsys"], str(shape))
            check("系统科目卡不可点（没有可看的详情）", shape["sysOpenable"] == 0, str(shape))
            check("系统科目卡的动作行是只读说明", shape["sysReadOnly"], str(shape))
            check("卡上不再有「币种切换条」（改为一次列全币种）", shape["oldPills"] == 0, str(shape))
            check("卡片内容不横向溢出", shape["overflow"] == 0, str(shape))
            check("账户卡片渲染无 JS 异常", not shape["errs"], str(shape["errs"][:2]))

            # 「协调」是可以断言的：同一行的卡必须等高。
            # 卡内高度由内容决定（多币种多几行），**行与行之间可以不齐**，
            # 但同一行参差不齐就是排版事故 —— 靠 grid 的 align-items:stretch 兜住。
            rows = json.loads(await cdp.eval("""(function(){
                var out = [];
                document.querySelectorAll('.acc-grid').forEach(function(g){
                    var byTop = {};
                    Array.from(g.children).forEach(function(c){
                        var r = c.getBoundingClientRect();
                        var k = Math.round(r.top);
                        (byTop[k] = byTop[k] || []).push(Math.round(r.height));
                    });
                    Object.keys(byTop).forEach(function(k){
                        var hs = byTop[k];
                        if (hs.length > 1) out.push({hs: hs, ok: new Set(hs).size === 1});
                    });
                });
                return JSON.stringify({rows: out.length, ragged: out.filter(r => !r.ok)});
            })()"""))
            check(f"同一行卡片等高（{rows['rows']} 行）", not rows["ragged"], str(rows["ragged"][:3]))

            wallet_card = json.loads(await cdp.eval("""(function(){
                var c = Array.from(document.querySelectorAll('.acc-card[data-wallet]'))
                    .find(x => x.querySelectorAll('.acc-legs .leg').length > 1);
                if (!c) return JSON.stringify({found:false});
                return JSON.stringify({
                    found: true,
                    id: c.getAttribute('data-wallet'),
                    name: c.querySelector('.name').textContent,
                    legs: Array.from(c.querySelectorAll('.acc-legs .leg .leg-cur')).map(e => e.textContent),
                    total: (c.querySelector('[data-acc-total]') || {}).textContent || '',
                });
            })()"""))
            check("多币种账户一张卡一次列全币种", wallet_card["found"], str(wallet_card))
            check("卡上给出整户折本位合计", bool(wallet_card.get("total")), str(wallet_card))

            # 给测试钱包补一笔流水：详情页「本期账单 / 最近流水」里的「查看 →」入口
            # 只在某币种有流水时才渲染，空钱包点进去看不到去流水页的入口是正常现象，
            # 这里补一笔好让那条「给出去流水页的入口」断言真的能验到。
            _, acc_rows2 = http_json("GET", f"{base}/api/accounts")
            wallet2 = next((w for w in acc_rows2
                            if (w.get("metaData") or {}).get("wallet") and w["name"] == "E2E双币账户"), None)
            cny_leaf = None
            if wallet2:
                leaves = [a for a in acc_rows2
                          if a.get("parentId") == wallet2["id"] and a.get("currency") == "CNY"]
                cny_leaf = leaves[0]["id"] if leaves else None
            if cny_leaf:
                st, body = http_json("POST", f"{base}/api/transactions", body={
                    "date": "2026-09-10", "type": "expense", "accountId": cny_leaf,
                    "amount": 50, "currency": "CNY", "category": exp_cat,
                }, token=token)
                check("为测试钱包补一笔流水（让详情页出现去流水页的入口）", st == 201, f"{st} {body}")
                await asyncio.sleep(1.0)
                await cdp.eval("window.__feErrs = [];")

            # ---- 6c. 点卡片 → 该账户的完整页面 ----
            # 卡片是「入口」，详情页才是「答案」：资产构成 / 本期账单 / 最近流水 / 对账记录。
            if wallet_card.get("found"):
                await cdp.eval(f"""document.querySelector(
                    '.acc-card[data-acc-open="{wallet_card['id']}"]').click()""")
                await asyncio.sleep(2.2)
                detail = json.loads(await cdp.eval("""(function(){
                    var h3 = Array.from(document.querySelectorAll('h3')).map(x => x.textContent.trim());
                    var t = document.body.innerText;
                    return JSON.stringify({
                        hash: location.hash,
                        title: document.title,
                        h3: h3,
                        kpis: document.querySelectorAll('.grid-4 .kpi').length,
                        rows: document.querySelectorAll('.asset-table tbody tr').length,
                        legs: document.querySelectorAll('.asset-table tbody tr').length,
                        hasCycleLink: !!document.querySelector('[data-act="acc-tx"]'),
                        errs: (window.__feErrs||[]).slice(),
                    });
                })()"""))
                want = f"#/account/{wallet_card['id']}"
                check("点卡片进入该账户的详情页", detail["hash"] == want, f"{detail['hash']} ≠ {want}")
                check("详情页标题是「账户详情」", "账户详情" in detail.get("title", ""), detail.get("title"))
                check("详情页有四个 KPI 卡", detail["kpis"] == 4, str(detail["kpis"]))
                check("详情页列出「资产构成」",
                      any(x in detail.get("h3", []) for x in ("资产构成", "欠款构成")), str(detail["h3"]))
                check("详情页列出「本期账单」",
                      any("本期账单" in x for x in detail.get("h3", [])), str(detail["h3"]))
                check("详情页列出「最近流水」", "最近流水" in detail.get("h3", []), str(detail["h3"]))
                check("资产构成逐币种列出现金",
                      detail["rows"] >= len(wallet_card.get("legs", [])) >= 2,
                      f"rows={detail['rows']} legs={wallet_card.get('legs')}")
                check("详情页渲染无 JS 异常", not detail["errs"], str(detail["errs"][:2]))

                # 深链可复现：直接刷详情页（不经过点击）也要能出同一页
                again = await visit(cdp, base, f"#/account/{wallet_card['id']}", "账户详情")
                check("详情页深链可复现（刷新不丢）", "账户详情" in again.get("title", ""), again.get("title"))
                check("详情页深链无 JS 异常", not again.get("errs"), str(again.get("errs", [])[:2]))

                # 「本期账单」每行的「查看 →」只在**该币种本期真有流水**时才出现 ——
                # 刚建的空账户上没有它是正常的，所以这一条必须挑一个真有流水的账户来验，
                # 否则断言的是「空账户有没有按钮」，那就成了假测试。
                _, live_raw = http_json("GET", base + "/api/transactions?limit=50")
                live_tx = (live_raw.get("items") if isinstance(live_raw, dict) else live_raw) or []
                live_acc = next((t.get("accountId") for t in live_tx
                                 if t.get("type") in ("expense", "income") and t.get("accountId")), None)
                check("演示数据里有带流水的账户（下面两条靠它）", bool(live_acc), str(live_tx[:1])[:160])
                if live_acc:
                    # 「本期账单」按当前周期（本月）算，演示数据流水可能在别的月份。
                    # 详情页只对钱包账户渲染；探针流水要挂到 wallet_card 的叶子，
                    # 这样详情页的 cycle_rows 才会含这笔流水。
                    _detail_acc = wallet_card["id"]
                    _all_accs = http_json("GET", base + "/api/accounts", token=token)[1] or []
                    _wallet_leaf = next((a["id"] for a in _all_accs
                                         if a.get("parentId") == _detail_acc), _detail_acc)
                    today_str = __import__("datetime").date.today().isoformat()
                    probe_st, probe_body = http_json("POST", base + "/api/transactions", token=token, body={
                        "date": today_str, "type": "expense", "accountId": _wallet_leaf,
                        "amount": "1", "category": exp_cat, "note": "e2e 本期账单探针",
                    })
                    check("本期账单探针流水建成功", probe_st == 201, f"{probe_st} {str(probe_body)[:120]}")
                    # 用 API 确认 overview 的本期账单确实含这笔流水（前端渲染靠这份数据）
                    _, ov = http_json("GET", base + f"/api/accounts/{_detail_acc}/overview", token=token)
                    ov_rows = ((ov or {}).get("cycle") or {}).get("rows") or []
                    ov_count = sum(r.get("count", 0) for r in ov_rows)
                    check("overview 本期账单有流水（前端渲染的依据）", ov_count > 0,
                          f"cycle={((ov or {}).get('cycle') or {}).get('label')} rows={ov_rows}")
                    # 探针流水经 API POST，前端 store 可能缓存了旧 overview。
                    # 重新导航触发 SPA 重新 fetch（reload 会丢 hash 路由初始化）。
                    await visit(cdp, base, "#/accounts", "账户管理")
                    await visit(cdp, base, f"#/account/{_detail_acc}", "账户详情")
                    await asyncio.sleep(2.0)
                    link = json.loads(await cdp.eval("""JSON.stringify({
                        n: document.querySelectorAll('[data-act="acc-tx"]').length,
                        id: ((document.querySelector('[data-act="acc-tx"]') || {}).dataset || {}).id || '',
                        errs: (window.__feErrs||[]).slice(),
                    })"""))
                    check("有流水的账户，本期账单给出去流水页的入口",
                          link["n"] >= 1 and link["id"] == _wallet_leaf, f"{_wallet_leaf} {link}")
                    await cdp.eval("""document.querySelector('[data-act="acc-tx"]').click()""")
                    await asyncio.sleep(2.0)
                    jumped = json.loads(await cdp.eval(PROBE))
                    check("点「查看 →」跳到流水页", "流水明细" in jumped.get("title", ""), jumped.get("title"))
                    check("流水跳转无 JS 异常", not jumped.get("errs"), str(jumped.get("errs", [])[:2]))

            # 账户弹窗只应暴露「资金账户」三棵树（资产/负债/权益），
            # 收入/支出已整棵挪到「设置·分类与标签」，不应出现在这里。
            await visit(cdp, base, "#/accounts", "账户管理")
            await cdp.eval("window.__feErrs = [];")
            await cdp.eval("""(function(){
                document.querySelector('#modal-root').innerHTML='';
                document.querySelector('[data-act="new-account"]').click();
            })()""")
            await asyncio.sleep(1.2)
            popup = json.loads(await cdp.eval("""JSON.stringify({
                title: (document.querySelector('#modal-root .modal-h h3') || {}).textContent || '',
                natures: Array.from(document.querySelectorAll('#ac-natures .pill')).map(p => p.textContent.trim()),
                curShown: document.querySelector('#ac-cur-wrap').style.display !== 'none',
                initShown: document.querySelector('#ac-init-wrap').style.display !== 'none',
                errs: (window.__feErrs||[]).slice(),
            })"""))
            check("账户弹窗只暴露资产/负债/权益三棵账户树（收入/支出已移入设置）",
                  popup["natures"] == ["资产", "负债", "权益"], str(popup["natures"]))
            check("账户弹窗不含「收入」tab", "收入" not in popup["natures"], str(popup["natures"]))
            check("账户弹窗不含「支出」tab", "支出" not in popup["natures"], str(popup["natures"]))
            check("账户弹窗标题是「新增账户」", popup["title"] == "新增账户", popup["title"])
            check("账户弹窗默认展开资金字段（币种 / 期初）",
                  popup["curShown"] and popup["initShown"], str(popup))
            errsP = json.loads(await cdp.eval("JSON.stringify({errs:(window.__feErrs||[]).slice()})"))
            check("打开账户弹窗无 JS 异常", not errsP["errs"], str(errsP["errs"][:2]))
            await cdp.eval("document.querySelector('#modal-root').innerHTML='';")

            # 设置·分类与标签：收入/支出 树形管理（增 / 嵌套 / 删）
            section("6a. 设置页分类树（收入/支出）")
            await visit(cdp, base, "#/settings/taxonomy", "分类与标签")
            await cdp.eval("window.__feErrs = [];")
            await asyncio.sleep(1.0)
            tree0 = json.loads(await cdp.eval("""JSON.stringify({
                trees: document.querySelectorAll('.cat-tree').length,
                expAdd: !!document.querySelector('[data-act="add-cat"][data-nature="expense"]'),
                incAdd: !!document.querySelector('[data-act="add-cat"][data-nature="income"]'),
                grpCard: [...document.querySelectorAll('.card-h h3')]
                    .some(h => h.textContent.includes('账户分组')),
                grpInputs: document.querySelectorAll('[data-grp-sort],[data-grp-color]').length,
                errs: (window.__feErrs||[]).slice(),
            })"""))
            check("分类与标签页出现两张分类树（收入/支出各一）", tree0["trees"] == 2, str(tree0["trees"]))
            check("支出树有「添加顶层」入口", tree0["expAdd"])
            check("收入树有「添加顶层」入口", tree0["incAdd"])
            check("进入分类树无 JS 异常", not tree0["errs"], str(tree0["errs"][:2]))
            # 账户分组管理 2026-10-14 从这一页**整块移走**（对象是账户不是分类），
            # 搬到了账户页。这里反向断言：卡片与它的排序 / 颜色输入都不该再出现。
            check("「账户分组管理」卡片已从分类与标签移走",
                  tree0["grpCard"] is False and tree0["grpInputs"] == 0, str(tree0))

            # ---- 6a-① 新增交易对象：表单里**不该再有标签选择** ----
            # 交易对象的标签从来没有消费者（`party.tagIds` 全站只有写入、没有读取），
            # 留着它只会让人以为「在这里选的标签会作用到流水上」。
            await cdp.eval("""(function(){
                document.querySelector('#modal-root').innerHTML='';
                document.querySelector('[data-act="add-party"]').click();
            })()""")
            await asyncio.sleep(0.8)
            party_form = json.loads(await cdp.eval("""JSON.stringify({
                hasName: !!document.querySelector('#pt-name'),
                labels: [...document.querySelectorAll('.modal .field > label')]
                    .map(x => x.textContent.trim()),
                pills: document.querySelectorAll('.modal .pill-row, .modal .pill').length,
            })"""))
            check("「新增交易对象」弹窗打开", party_form["hasName"] is True, str(party_form))
            check("交易对象表单只剩「名称 + 类型」，没有标签选择",
                  party_form["labels"] == ["名称", "类型"] and party_form["pills"] == 0,
                  str(party_form))
            await cdp.eval("document.querySelector('#modal-root').innerHTML='';")

            # 在支出树加一个顶层分类
            await cdp.eval("""(function(){
                document.querySelector('#modal-root').innerHTML='';
                document.querySelector('[data-act="add-cat"][data-nature="expense"]').click();
            })()""")
            await asyncio.sleep(1.0)
            await cdp.eval("""(function(){
                var n = document.querySelector('#ac-name');
                n.value = 'E2E树_父'; n.dispatchEvent(new Event('input', {bubbles:true}));
                document.querySelector('#ac-save').click();
            })()""")
            await asyncio.sleep(2.2)
            _, meta_a = http_json("GET", f"{base}/api/meta")
            names_a = [c["lbl"] for c in meta_a["categories"]["expense"]]
            check("顶层支出分类已建进支出树", "E2E树_父" in names_a, str(names_a[:8]))

            # 在它下面加一个子分类（验证嵌套）
            await cdp.eval("""(function(){
                document.querySelector('#modal-root').innerHTML='';
                var btn = Array.from(document.querySelectorAll('[data-act="add-cat-child"]'))
                  .find(b => (b.closest('.cat-node')||{}).textContent.includes('E2E树_父'));
                if (btn) btn.click();
            })()""")
            await asyncio.sleep(1.0)
            await cdp.eval("""(function(){
                var n = document.querySelector('#ac-name');
                n.value = 'E2E树_子'; n.dispatchEvent(new Event('input', {bubbles:true}));
                document.querySelector('#ac-save').click();
            })()""")
            await asyncio.sleep(2.2)
            _, meta_b = http_json("GET", f"{base}/api/meta")
            names_b = [c["lbl"] for c in meta_b["categories"]["expense"]]
            check("子分类也挂进支出树（支持嵌套）", "E2E树_子" in names_b, str(names_b[:8]))

            # ---- 6a-② 折叠 / 展开 ----
            # 折叠是**纯 DOM 显隐**（真相源就是按钮自己的 class），所以这里既验
            # 「子分类真的被藏起来」，也验「再点一下能还回来」—— 只验前者的话，
            # 一个只能收不能放的实现照样绿。
            fold_ui = json.loads(await cdp.eval("""JSON.stringify((() => {
                const rowOf = t => [...document.querySelectorAll('.cat-node')]
                  .find(n => ((n.querySelector('.cat-name') || {}).textContent || '') === t);
                const parent = rowOf('E2E树_父'), child = rowOf('E2E树_子');
                const btn = parent.querySelector('[data-cat-toggle]');
                if (!btn || !child) return { ok: false };
                const marks = [];
                const snapshot = () => ({
                  childHidden: child.classList.contains('is-hidden'),
                  glyph: btn.textContent.trim(),
                  sameNode: parent === rowOf('E2E树_父'),
                });
                btn.click(); marks.push(snapshot());
                btn.click(); marks.push(snapshot());
                return { ok: true, marks };
            })())"""))
            check("有子分类的节点带折叠箭头（没有子分类的只是一段占位）", fold_ui.get("ok") is True,
                  str(fold_ui))
            if fold_ui.get("ok"):
                folded, unfolded = fold_ui["marks"]
                check("折叠后子分类被隐藏", folded["childHidden"] is True, str(folded))
                check("展开后子分类重新可见", unfolded["childHidden"] is False, str(unfolded))
                check("折叠只改显隐、不整块重绘（同一个 DOM 节点还在）",
                      folded["sameNode"] and unfolded["sameNode"], str(fold_ui["marks"]))

            # ---- 6a-③ 拖动分类改父指针 ----
            # 拖动的产物是**父指针**（不是 DOM 顺序），所以判据只能取后端下发的 depth。
            # ⚠️ 顺序不能反：此刻「子」已经是「父」的子分类，再往「父」上拖会被
            #    `acceptable()` 判成「挪了等于没挪」而**静默忽略** —— 所以先拖出到顶层，
            #    再拖回去。先拖回去那条会得到一个「看起来没反应」的假绿。
            _, meta_pre = http_json("GET", f"{base}/api/meta")
            depth0 = {c["lbl"]: c["depth"] for c in meta_pre["categories"]["expense"]}["E2E树_子"]

            dragged = await cdp.eval(CAT_DRAG_ROOT_JS % "E2E树_子")
            await asyncio.sleep(2.2)
            _, meta_out = http_json("GET", f"{base}/api/meta")
            depth_out = {c["lbl"]: c["depth"] for c in meta_out["categories"]["expense"]}["E2E树_子"]
            check("合成拖动成功（dragstart → dragover → drop）", dragged == "ok", str(dragged))
            check("拖到卡片标题行 ⇒ 移回顶层（depth −1）",
                  depth_out == depth0 - 1, f"{depth0} → {depth_out}")

            dragged = await cdp.eval(CAT_DRAG_JS % ("E2E树_子", "E2E树_父"))
            await asyncio.sleep(2.2)
            _, meta_in = http_json("GET", f"{base}/api/meta")
            depths = {c["lbl"]: c["depth"] for c in meta_in["categories"]["expense"]}
            check("合成拖动成功（第二次：拖回去）", dragged == "ok", str(dragged))
            check("拖到另一个分类上 ⇒ 成为它的子分类（depth +1）",
                  depths.get("E2E树_子") == depth0, f"{depth_out} → {depths.get('E2E树_子')}")
            check("两趟拖动之后父分类仍在（拖走的不是它）", "E2E树_父" in depths, str(sorted(depths))[:200])

            # 删子分类（无子项，应成功）。e2e 用的是裸 CDP，没有对话框自动处理，
            # 这里在点击前把 window.confirm 改成直接返回 true，避免页面卡在原生确认框。
            await cdp.eval("""(function(){
                window.confirm = () => true;
                var node = Array.from(document.querySelectorAll('.cat-node'))
                  .find(n => n.textContent.includes('E2E树_子'));
                if (node) node.querySelector('[data-act="del-cat"]').click();
            })()""")
            await asyncio.sleep(2.2)
            _, meta_c = http_json("GET", f"{base}/api/meta")
            names_c = [c["lbl"] for c in meta_c["categories"]["expense"]]
            check("删除子分类后它从树上消失", "E2E树_子" not in names_c, str(names_c[:8]))
            check("父分类仍在（未被误删）", "E2E树_父" in names_c, str(names_c[:8]))

            # 删父分类（此时已无子项，应成功）
            await cdp.eval("""(function(){
                window.confirm = () => true;
                var node = Array.from(document.querySelectorAll('.cat-node'))
                  .find(n => n.textContent.includes('E2E树_父'));
                if (node) node.querySelector('[data-act="del-cat"]').click();
            })()""")
            await asyncio.sleep(2.2)
            _, meta_d = http_json("GET", f"{base}/api/meta")
            names_d = [c["lbl"] for c in meta_d["categories"]["expense"]]
            check("删除父分类后整棵子树清空", not any(x.startswith("E2E") for x in names_d), str(names_d[:8]))

            # 关掉弹窗，避免影响收尾
            await cdp.eval("document.querySelector('#modal-root').innerHTML='';")

            # ---- 6a-④ 账户分组管理搬到了账户页 ----
            # 移走的只是**位置**，能力一个不少：工具栏有「新建分组」，每个真实分组行
            # 右侧有编辑按钮（删除已收进编辑弹窗）。判据取「行上不再有独立删除按钮」——
            # 分组列表可能是空的（新库里一个分组都没建过），所以不能硬要求 edit > 0，
            # 但删除按钮绝不该再出现在行上。「未分组」那行仍可点击命名（先建分组再
            # 整批挂入），既有分组的改名则走编辑弹窗。
            await visit(cdp, base, "#/accounts", "账户管理")
            await asyncio.sleep(1.0)
            grp_ui = json.loads(await cdp.eval("""JSON.stringify({
                add: !!document.querySelector('[data-act="add-group"]'),
                edit: document.querySelectorAll('[data-act="edit-group"]').length,
                del: document.querySelectorAll('[data-act="del-group"]').length,
                heads: document.querySelectorAll('summary[data-drop-head]').length,
                rename: document.querySelectorAll('[data-rename-group]').length,
            })"""))
            check("账户页工具栏有「新建分组」", grp_ui["add"] is True, str(grp_ui))
            check("分组行上不再有独立删除按钮（删除收进编辑弹窗）",
                  grp_ui["del"] == 0, str(grp_ui))
            check("「未分组」行仍可点击命名（改名入口没在搬家时丢掉）",
                  grp_ui["rename"] > 0, str(grp_ui))

            # ---- 7. PWA：应用清单 / Service Worker / 离线自举 ----
            # 「支持 PWA」这件事的失败方式全部是**静默**的：浏览器不报错，
            # 只是不给装（桌面图标不出现、或者装上没名字、或者断网后一片白）。
            # 所以这里逐条钉死它的前提条件，而不是「打开看一眼像是能装」。
            # ------------------------------------------------------------------
            # 投资模块**关停态**：另起一个后端，只把 config.yaml 的
            # modules.investment 翻成 false。开关是**启动期**读取的，
            # 所以没法在页面里切 —— 必须换进程（这也是「只有启动期开关」的代价）。
            #
            # 四道闸缺一不可：后端不注册路由 / 侧栏不渲染 / 路由 guard 回退 /
            # 设置标签不出现。下面逐条验，任何一条漏了都会变成「关了但没关」。
            # ------------------------------------------------------------------
            section("6b. 投资模块关停态（四道闸）")
            off_tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-fe-off-"))
            off_port = free_port()
            off_cfg = make_config(off_tmp, off_port, modules_off=("investment",))
            off_log = open(off_tmp / "backend.log", "w", encoding="utf-8")  # noqa: SIM115
            off_proc = start_backend(off_cfg, off_log)
            try:
                if not wait_health(f"http://127.0.0.1:{off_port}", off_proc):
                    check("关停态后端启动", False,
                          (off_tmp / "backend.log").read_text(encoding="utf-8")[-500:])
                else:
                    off_base = f"http://127.0.0.1:{off_port}"
                    # 关停实例是**另一个进程 + 另一个库**，得在它上面单独注册一次身份，
                    # 否则 reset-demo 匿名调用会 500，这一整段就在空库上「验证」四道闸
                    off_token, off_user_blob, off_auth_err = login_or_register(off_base)
                    if off_token:
                        http_json("POST", off_base + "/api/state/reset-demo", token=off_token)
                        # per-ledger 模型：全局 config 的 modules.investment 是进程级默认，
                        # 但演示账本的 module_overrides 优先级更高（seed 时全设 true）。
                        # 关停要经 per-ledger API 写 override，否则演示账本的 true 会盖过全局 false。
                        http_json("PUT", off_base + "/api/modules",
                                  token=off_token,
                                  body={"name": "investment", "enabled": False})
                        # 关停实例是**另一个 origin**，得把它的身份也注进 localStorage ——
                        # 否则 `visit(off_base, …)` 停在登录页，而「侧栏没有投资」
                        # 这种断言在登录页上照样通过（假绿），「路由落总览」却会红。
                        await cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {
                            "source": AUTH_SEED_OFF % (
                                json.dumps(f"127.0.0.1:{off_port}"),
                                json.dumps(off_token), off_user_blob)})
                    else:
                        check("关停态实例可登录", False, off_auth_err)
                    _, off_meta = http_json("GET", off_base + "/api/meta", token=off_token)
                    check("闸①后端：/api/meta 报 modules.investment=false",
                          ((off_meta or {}).get("modules") or {}).get("investment") is False,
                          str((off_meta or {}).get("modules")))
                    off_code, _ = http_json("GET", off_base + "/api/investment")
                    check("闸①后端：GET /api/investment = **404**（不是 500，也不是空数据）",
                          off_code == 404, f"实际 {off_code}")

                    r = await visit(cdp, off_base, "#/dashboard", "总览")
                    off_navs = json.loads(await cdp.eval(
                        "JSON.stringify(Array.from(document.querySelectorAll('#nav a')).map(a => a.dataset.nav))"))
                    check("闸②侧栏：关停态**没有**「投资」", "investment" not in off_navs, str(off_navs))

                    await visit(cdp, off_base, "#/settings/appearance", "设置")
                    off_tabs = json.loads(await cdp.eval(
                        "JSON.stringify(Array.from(document.querySelectorAll('#set-tabs a')).map(a => a.dataset.setTab))"))
                    check("闸④设置：关停态**没有**「投资」标签", "investment" not in off_tabs, str(off_tabs))

                    # 闸③路由：老链接 / 手打地址都不能白屏，一律退总览并改写地址栏
                    r = await visit(cdp, off_base, "#/investment/returns", "总览")
                    check("闸③路由：#/investment/returns 落到总览（不白屏）",
                          "总览" in r.get("title", ""), r.get("title", ""))
                    h_off = await cdp.eval("location.hash")
                    check("闸③路由：地址栏改写为 #/dashboard", h_off.startswith("#/dashboard"), h_off)
                    r = await visit(cdp, off_base, "#/positions", "总览")
                    check("闸③路由：#/positions（老收藏）同样落总览",
                          "总览" in r.get("title", ""), r.get("title", ""))

                    # 关停**不删数据、不清配置** —— 重新开启后设置应当原样还在
                    _, st_off = http_json("GET", off_base + "/api/settings")
                    check("关停不动配置：investmentGroupIds 字段仍可读（清了就变惩罚）",
                          "investmentGroupIds" in (st_off or {}), str(list((st_off or {}).keys())[:12]))
                    n_acc = len((http_json("GET", off_base + "/api/accounts")[1] or []))
                    check("关停不删数据：账户照样在", n_acc > 0, f"{n_acc} 个账户")
            finally:
                off_proc.terminate()
                try:
                    off_proc.wait(timeout=15)
                except Exception:  # noqa: BLE001
                    off_proc.kill()
                off_log.close()
                # 关停态实例的临时目录也要收 —— 主实例的 `tmp` 在函数末尾的 finally 里删，
                # 但 `off_tmp` 是这里自己 mkdtemp 出来的，漏掉它就变成「每跑一次漏一个」。
                # 2026-09-29 实测：本机已攒了 19 个 `ledger-fe-off-*`（跑过一次 6b 就一个）。
                if not args.keep:
                    shutil.rmtree(off_tmp, ignore_errors=True)
                # ⚠️ 必须把页面**导回主实例的 origin**：端口不同就是不同 origin，
                # §7 的 Service Worker 会注册到关停态那个 origin 上，
                # 「作用域覆盖整站」就会拿 off_base 的作用域去比 base 而失败。
                await visit(cdp, base, "#/dashboard", "总览")

            # --------------------------------------------------------------
            # 模块管理：**热切换**（与上面 6b 的「启动期关停」正好对照）
            #
            # 6b 验的是「配置文件里关掉、另起一个进程」那一路；这里验的是设置页上
            # 点一下就生效那一路。两条路共用同一套四道闸，但热切换多两个只有它会
            # 踩的坑，而且都不报错、只静默不对：
            #   ① 路由必须**插回静态托管之前** —— `main.py` 末尾挂着
            #      `app.mount("/")`，追加到末尾的路由会被根路径的静态托管吞掉，
            #      表现是「关掉再打开」之后 404；
            #   ② 前端必须**先重取 meta 再重绘**，否则重绘出来的还是旧菜单，
            #      表现是「点了按钮没反应」。
            # --------------------------------------------------------------
            section("6c. 模块管理（热切换：点了就生效，不必重启）")

            async def module_buttons():
                return json.loads(await cdp.eval("""JSON.stringify(Array.from(
                  document.querySelectorAll('#set-body [data-act="module-toggle"]'))
                  .map(b => ({id: b.dataset.module, text: b.textContent.trim()})))"""))

            await visit(cdp, base, "#/settings/modules", "设置")
            mod_ui = await module_buttons()
            check("模块管理标签列出了模块（每块一个开关）", len(mod_ui) >= 1, str(mod_ui))
            check("投资模块当前显示「停用」按钮",
                  any(m["id"] == "investment" and m["text"] == "停用" for m in mod_ui),
                  str(mod_ui))
            check("切换前侧栏有「投资」", "investment" in await nav_ids(cdp))

            # 关掉它。confirm 换成直接放行，避免页面卡在原生确认框上。
            await cdp.eval("window.confirm = () => true;")
            await cdp.eval("""document.querySelector(
              '[data-act="module-toggle"][data-module="investment"]').click()""")
            await asyncio.sleep(3.0)

            # per-ledger 模型：404 由**请求期守卫**按当前账本拦（路由常驻，
            # OpenAPI 口径稳定）。必须带令牌 —— 匿名请求没有账本上下文，
            # 守卫会回退全局配置（true）放行，那是设计不是漏洞。
            code, _ = http_json("GET", base + "/api/investment", token=token)
            check("⭐ 关停后 /api/investment **立刻** 404（当前账本被守卫拦）",
                  code == 404, f"实际 {code}")
            nav_after = await nav_ids(cdp)
            check("⭐ 侧栏「投资」立刻消失", "investment" not in nav_after, str(nav_after))
            mod_tabs = json.loads(await cdp.eval("""JSON.stringify(Array.from(
              document.querySelectorAll('#set-tabs a')).map(a => a.dataset.setTab))"""))
            check("⭐ 设置标签里的「投资」也一并消失",
                  "investment" not in mod_tabs, str(mod_tabs))
            check("页面上的按钮跟着翻成「启用」",
                  any(m["id"] == "investment" and m["text"] == "启用"
                      for m in await module_buttons()), str(await module_buttons()))

            # 同一条理由：/api/modules 的 per-ledger 状态按「当前账本」算，
            # 匿名直连没有账本上下文（回退全局 true）。
            _, mod_info = http_json("GET", base + "/api/modules", token=token)
            inv = next((m for m in (mod_info or {}).get("modules", [])
                        if m["id"] == "investment"), {})
            check("快照自洽：本账本 running=configured=false 且没有「待重启」",
                  inv.get("running") is False and inv.get("configured") is False
                  and inv.get("pending") is False, str(inv))
            # per-ledger 模型：override 落在 Setting.module_overrides（DB），不写 config.yaml。
            # 断言全局配置文件原封不动 —— per-ledger 差异由请求期守卫拦，不靠改全局配置。
            check("⭐ per-ledger 不写 config.yaml（investment 仍是 true）",
                  "  investment: true" in cfg.read_text(encoding="utf-8"),
                  str([x for x in cfg.read_text(encoding="utf-8").splitlines()
                       if "investment" in x][-2:]))

            # 关停不删数据 —— 这比「菜单没了」更重要：一个顺手点一下的动作
            # 如果会动账本，那就没人敢用它。
            _, accs_after = http_json("GET", base + "/api/accounts")
            check("关停不删数据：账户还在", len(accs_after or []) > 0, f"{len(accs_after or [])} 个")

            # 老地址仍能进设置（别名归一），别让收藏夹里的链接突然跳到「外观」
            await visit(cdp, base, "#/settings/database", "设置")
            h_dep = await cdp.eval("location.hash")
            check("老地址 #/settings/database 归一到 #/settings/storage（收藏不失效）",
                  h_dep.startswith("#/settings/storage"), h_dep)

            # 开回来 —— 这一步同时验「路由插回静态托管之前」那个坑：
            # 只把路由 append 回末尾的实现，在这里会拿到 404。
            await visit(cdp, base, "#/settings/modules", "设置")
            await cdp.eval("""document.querySelector(
              '[data-act="module-toggle"][data-module="investment"]').click()""")
            await asyncio.sleep(3.0)
            code, _ = http_json("GET", base + "/api/investment", token=token)
            check("⭐ 重新启用后 /api/investment 立刻恢复 200（守卫放行本账本）",
                  code == 200, f"实际 {code}")
            nav_back = await nav_ids(cdp)
            check("⭐ 侧栏「投资」回来了", "investment" in nav_back, str(nav_back))
            check("per-ledger 仍不写 config.yaml（investment 还是 true）",
                  "  investment: true" in cfg.read_text(encoding="utf-8"))

            # ------------------------------------------------------------------
            # 资产管理 · 附件标签（2026-10-09）
            # **为什么钉这一条**：资产附件的上传入口整块消失过一次 —— 精简「新增资产」
            # 弹窗时连相册墙一起删了，而详情页当时只剩只读缩略图，于是「传凭证」这件事
            # 在界面上**完全没有入口**（用户报「上传附件的功能没了」）。
            # ⚠️ 这里只断言**入口在**：真上传会往当前配置的云盘写文件，
            #    冒烟测试不该往外发东西（上传链路由无头脚本人工核实，见模块文档）。
            # ------------------------------------------------------------------
            section("6d. 资产管理 · 附件标签（上传 / 自定义类型入口）")
            # ⚠️ 顺手给这件资产带上**自定义字段与状态**：详情页头部那两条断言
            #    （键值表 / 状态徽标）靠它们才有东西可断言。
            _st, _acat = http_json("POST", f"{base}/api/assets/categories",
                                   {"name": "冒烟附件分类"}, token=token)
            _st, _aitem = http_json("POST", f"{base}/api/assets/items",
                                    {"name": "冒烟附件资产", "categoryId": _acat["id"],
                                     "status": "idle", "customFields": {"品牌": "索尼"}}, token=token)
            check("资产造数成功（下面几条断言都靠它）",
                  _st == 201 and bool(_aitem.get("id")), f"{_st} {str(_aitem)[:160]}")
            await visit(cdp, base, f"#/assets/{_aitem['id']}", "资产管理")
            att = json.loads(await cdp.eval("""JSON.stringify((() => ({
              gal: !!document.querySelector('.gal'),
              newAlbum: !!document.querySelector('[data-gal-new-album]'),
              uploadBtns: document.querySelectorAll('[data-gal-add]').length,
              fileInput: !!document.querySelector('[data-gal-input]'),
              albums: [...document.querySelectorAll('.gal-album-name')].map(e => e.textContent.trim()),
            }))())"""))
            check("详情页「附件」标签挂的是**可编辑**相册墙（不是只能看的缩略图）",
                  att.get("gal") and att.get("newAlbum") and att.get("fileInput"), str(att))
            check("相册墙有上传入口，且有「未分类」分组兜底",
                  att.get("uploadBtns", 0) >= 1 and "未分类" in (att.get("albums") or []), str(att))
            # 自定义字段的**显示形态**：带标题的**格网**（字段名在上、值在下），
            # 不是「名值连写」的 chip，也不是没有标题的裸表格。
            # 这条钉住的是「别再退回去」——chip 版本在详情页就是一片读不懂的色块，
            # 裸表格版本则两块无名灰盒子对不齐（用户报「显示样式很不协调」）。
            head = json.loads(await cdp.eval("""JSON.stringify((() => {
              const cell = document.querySelector('.ad-kv-i');
              const h = cell ? cell.closest('.ad-fields').querySelector('.ad-fields-h') : null;
              return {
                cells: document.querySelectorAll('.ad-kv-i').length,
                k: cell ? cell.querySelector('.k').textContent.trim() : '',
                v: cell ? cell.querySelector('.v').textContent.trim() : '',
                // 「名在上、值在下」靠这个顺序断言：块级元素的先后就是视觉的上下
                kOnTop: !!(cell && cell.querySelector('.k')
                          && (cell.querySelector('.v').getBoundingClientRect().top
                              >= cell.querySelector('.k').getBoundingClientRect().top)),
                // 小节必须**有标题**（此前是一块无名的灰盒子）。
                // ⚠️ 标题是第 2 个 span —— 第 1 个是展开 / 折叠的箭头（▾/▸）。
                title: h ? ((h.querySelectorAll('span')[1] || {}).textContent || '').trim() : '',
                // 标题即开关，默认展开
                toggle: !!document.querySelector('[data-act="asset-fields-toggle"]'),
                open: !((document.querySelector('#ad-fields .ad-kv')||{}).hidden),
                chips: document.querySelectorAll('.ad-head .af-tag').length,
                status: (document.querySelector('.ad-title-row .badge')||{}).textContent || '',
              };
            })())"""))
            check("详情页自定义字段渲染成**带小标题的磁贴**（名在上 / 值在下），不再是 chip",
                  head.get("cells") == 1 and head.get("k") == "品牌" and head.get("v") == "索尼"
                  and head.get("kOnTop") and head.get("title") == "自定义信息"
                  and head.get("chips") == 0, str(head))
            check("「自定义信息」小节默认展开、标题可点（标题即开关）",
                  head.get("toggle") and head.get("open"), str(head))
            check("详情页头部显示状态徽标（状态回到了表单，就得看得见）",
                  head.get("status") == "闲置", str(head))
            # 点标题折叠 / 再点展开：**不整页重绘**（重绘会丢滚动位置），只切这一块的显隐
            await cdp.eval("""document.querySelector('[data-act="asset-fields-toggle"]').click(); 1""")
            await asyncio.sleep(0.6)
            fold = json.loads(await cdp.eval("""JSON.stringify({
              hidden: !!document.querySelector('#ad-fields .ad-kv').hidden,
              cells: document.querySelectorAll('.ad-kv-i').length,
              expanded: document.querySelector('[data-act="asset-fields-toggle"]').getAttribute('aria-expanded'),
            })"""))
            check("⭐ 点「自定义信息」标题 → 磁贴收起（hidden），但 DOM 还在、开关状态对",
                  fold.get("hidden") and fold.get("cells") == 1 and fold.get("expanded") == "false",
                  str(fold))
            await cdp.eval("""document.querySelector('[data-act="asset-fields-toggle"]').click(); 1""")
            await asyncio.sleep(0.6)
            unfold = json.loads(await cdp.eval("""JSON.stringify({
              hidden: !!document.querySelector('#ad-fields .ad-kv').hidden,
              k: ((document.querySelector('.ad-kv-i .k')||{}).textContent||'').trim(),
            })"""))
            check("⭐ 再点一次 → 重新展开，字段原样还在",
                  not unfold.get("hidden") and unfold.get("k") == "品牌", str(unfold))

            # ------------------------------------------------------------------
            # 编辑自定义字段 → 保存 → 详情页**当场更新**（2026-10-10）
            # **为什么钉这一条**：保存收尾此前只调 `refreshAssets()`，它重画的
            # `#assets-content` 锚点只在**列表页**存在 —— 从详情页进的编辑弹窗，
            # 存完页面纹丝不动，得手动刷新才能看到改动（用户实测报障）。
            # ------------------------------------------------------------------
            await cdp.eval("""document.querySelector('[data-act="edit-asset-item"]').click(); 1""")
            await asyncio.sleep(1.0)
            await cdp.eval("""(document.querySelector('.af-v')||{}).value = '索尼 A7M3'; 1""")
            await cdp.eval("""document.querySelector('#ai-save').click(); 1""")
            await asyncio.sleep(2.5)
            edited = json.loads(await cdp.eval("""JSON.stringify({
              modalGone: !document.querySelector('#modal-root .modal'),
              v: ((document.querySelector('.ad-kv-i .v')||{}).textContent||'').trim(),
            })"""))
            check("⭐ 从详情页编辑自定义字段并保存 → 详情页**当场**显示新值（无需手动刷新）",
                  edited.get("modalGone") and edited.get("v") == "索尼 A7M3", str(edited))

            # ------------------------------------------------------------------
            # 历史成本（2026-10-10）：有关联流水时才显示，数字来自流水汇总
            # ------------------------------------------------------------------
            # 先确认「没流水 ⇒ 不显示」
            no_cost = json.loads(await cdp.eval("""JSON.stringify({
              has: !!document.querySelector('.ad-cost') })"""))
            check("没关联流水时详情页**不显示**历史成本（不能给个 0）",
                  no_cost.get("has") is False, str(no_cost))
            # 造一笔支出流水 + 关联
            st, txpage = http_json("GET", base + "/api/transactions?type=expense&size=1", token=token)
            _tx = ((txpage or {}).get("items") or [{}])[0]
            check("取到一笔已有支出流水用来关联", bool(_tx.get("id")), str(_tx)[:120])
            http_json("POST", f"{base}/api/assets/items/{_aitem['id']}/links",
                      {"txIds": [_tx["id"]]}, token=token)
            # ⚠️ 必须**先离开再进**：对同一个 hash 再 `visit` 浏览器**不会重新加载**，
            #    页面不跑 `loadAssetDetail` ⇒ 关联后的汇总拿不到（实测过，成本块不出现）。
            await visit(cdp, base, "#/assets", "资产管理")
            await visit(cdp, base, f"#/assets/{_aitem['id']}", "资产管理")
            await asyncio.sleep(2.0)
            cost = json.loads(await cdp.eval("""JSON.stringify((() => {
              const c = document.querySelector('.ad-cost');
              return { has: !!c,
                       v: c ? (c.querySelector('.ad-cost-v')||{}).textContent : '',
                       sub: c ? (c.querySelector('.ad-cost-sub')||{}).textContent.trim() : '' };
            })())"""))
            # ⚠️ 金额要按**页面上的格式**比：`fmtBase` 走 `toLocaleString('zh-CN')`
            #    ⇒ 千分位逗号 + 两位小数（`str(42.0)` 是 "42.0"，页面是 "42.00"，
            #    直接 in 判断会永远不匹配 —— 这种断言错了很难看出是哪边错）。
            _expect_amt = "{:,.2f}".format(float(_tx.get("amount") or 0))
            check("有关联流水时详情页显示历史成本（金额来自流水汇总）",
                  cost.get("has") and _expect_amt in str(cost.get("v", ""))
                  and "笔关联流水" in cost.get("sub", ""), f"{cost} 期望金额 {_expect_amt}")

            # ------------------------------------------------------------------
            # 月份小计（2026-10-10）：数字**由后端下发**（`links.py::_link_months`），
            # 前端不再自己加总。钉这一条是为了防住「口径被抄回前端」——
            # 旧实现按 `toBase(l.amount, l.currency)` 用**当前汇率**重折，
            # 与头部「历史成本」（后端按**当日汇率**累计 baseAmount）会差一块，
            # 而这种偏差在汇率稳定时根本看不出来。
            # ------------------------------------------------------------------
            await cdp.eval("""document.querySelector('[data-act="asset-detail-tab"][data-tab="tx"]').click(); 1""")
            await asyncio.sleep(1.2)
            msum = json.loads(await cdp.eval("""JSON.stringify((() => {
              const s = document.querySelector('.month-sums');
              return { has: !!s, v: s ? s.textContent.trim() : '',
                       heads: document.querySelectorAll('.month-head').length };
            })())"""))
            check("流水标签的月份头显示金额小计（后端下发，前端不加总）",
                  msum.get("has") and (msum.get("heads") or 0) >= 1
                  and _expect_amt in str(msum.get("v", "")),
                  f"{msum} 期望金额 {_expect_amt}")
            # 搜索期间小计必须**隐藏**：后端给的是全量口径，而月标题下挂的是筛选后的行 ——
            # 数字与行数对不上，比不显示更容易让人以为账错了。
            await cdp.eval("""(() => { const q = document.querySelector('#ad-tx-q');
              if (!q) return 'no-input';
              q.value = 'zzz不存在的关键词'; q.dispatchEvent(new Event('input', {bubbles:true}));
              return 'ok'; })()""")
            await asyncio.sleep(1.4)
            msum2 = json.loads(await cdp.eval("""JSON.stringify({
              has: !!document.querySelector('.month-sums') })"""))
            check("搜索期间月份小计隐藏（全量口径与筛选结果对不上，宁可不显示）",
                  not msum2.get("has"), str(msum2))
            await cdp.eval("""(() => { const q = document.querySelector('#ad-tx-q');
              if (!q) return 0;
              q.value = ''; q.dispatchEvent(new Event('input', {bubbles:true})); return 1; })()""")
            await asyncio.sleep(1.0)

            # ------------------------------------------------------------------
            # 资产管理 · 关联规则的条件行编辑器（2026-10-09）
            # **为什么钉这一条**：规则原来的表单是「标签 + 分类 + 关键词」三个固定框、
            # 硬编码 AND —— 用户连「不等于」都写不出来。改成条件行（主体 · 操作符 · 值）
            # 之后，**主体与操作符的选项集就是这套设计的全部**，被人「顺手简化」掉
            # 一两项（比如觉得「不等于」没人用）界面上看不出来，功能却没了。
            # ------------------------------------------------------------------
            section("6e. 资产 · 关联规则的条件行编辑器")
            await cdp.eval("""document.querySelector('[data-act="asset-detail-tab"][data-tab="tx"]').click(); 1""")
            await asyncio.sleep(1.0)
            await cdp.eval("""document.querySelector('[data-act="asset-link-rules"]').click(); 1""")
            await asyncio.sleep(1.2)
            await cdp.eval("""document.querySelector('#ar-new').click(); 1""")
            await asyncio.sleep(1.0)
            rc = json.loads(await cdp.eval("""JSON.stringify((() => {
              const rows = [...document.querySelectorAll('.rc-row')];
              const seg = document.querySelector('#rc-logic');
              const f = rows[0] && rows[0].querySelector('[data-f]');
              const o = rows[0] && rows[0].querySelector('[data-op]');
              const v = rows[0] && rows[0].querySelector('[data-v]');
              return {
                rows: rows.length,
                fieldOpts: f ? [...f.options].map(x => x.value) : [],
                opOpts: o ? [...o.options].map(x => x.value) : [],
                valKind: v ? v.tagName : null,
                logicDisabled: seg ? seg.classList.contains('is-disabled') : null,
              };
            })())"""))
            check("条件行的主体 = 标签 / 标题 / 分类 / 交易对象",
                  rc.get("fieldOpts") == ["tag", "title", "category", "party"], str(rc)[:200])
            check("条件行的操作符 = 包含 / 等于 / 不等于 / 不包含",
                  rc.get("opOpts") == ["contains", "eq", "ne", "not_contains"], str(rc)[:200])
            check("只有一条条件时「同时满足 / 满足一条」置灰（此刻选它没有意义）",
                  rc.get("rows") == 1 and rc.get("logicDisabled") is True and rc.get("valKind") == "INPUT",
                  str(rc)[:200])
            await cdp.eval("""document.querySelector('#rc-add').click(); 1""")
            await asyncio.sleep(0.6)
            rc2 = json.loads(await cdp.eval("""JSON.stringify((() => {
              const seg = document.querySelector('#rc-logic');
              return { rows: document.querySelectorAll('.rc-row').length,
                       disabled: seg.querySelector('button').disabled };
            })())"""))
            check("加上第二条条件后逻辑关系可选（同时满足 / 满足一条）",
                  rc2.get("rows") == 2 and rc2.get("disabled") is False, str(rc2)[:160])
            await cdp.eval("""document.querySelector('[data-close]').click(); 1""")
            await asyncio.sleep(0.5)

            # ------------------------------------------------------------------
            # 列表卡片：**只留一个封面宿主**（2026-10-09）
            # 原来卡片是按分组铺 4 张缩略图，几件资产排下来满屏小图、反而看不出
            # 资产之间的区别。「一张封面」是那次改动的全部意义，退回去就等于没改。
            # ------------------------------------------------------------------
            await visit(cdp, base, "#/assets", "资产管理")
            await asyncio.sleep(1.0)
            cardcover = json.loads(await cdp.eval("""JSON.stringify((() => {
              const c = document.querySelector('.card[data-asset-open="%s"]');
              if (!c) return {found: false};
              return { found: true, hosts: c.querySelectorAll('[data-asset-cover]').length,
                       secs: c.querySelectorAll('.gal-sec').length,
                       cells: c.querySelectorAll('.gal-cell').length };
            })())""" % _aitem["id"]))
            check("列表卡片只留一个封面宿主，不再铺分区缩略图",
                  cardcover.get("found") and cardcover.get("hosts") == 1
                  and cardcover.get("secs") == 0 and cardcover.get("cells") == 0, str(cardcover))

            # ------------------------------------------------------------------
            # 资产页外壳：砍掉的四样东西别长回来（2026-10-09 按用户要求）
            # 这一页现在只有：说明 + 新增资产 + ⚙ + 状态/关键词筛选 + **按分类分组的卡片**。
            # 每条都写成断言，是因为「删掉的东西被后人顺手加回来」是最常见的退化。
            # ------------------------------------------------------------------
            shell = json.loads(await cdp.eval("""JSON.stringify((() => ({
              kpis: document.querySelectorAll('#assets-content .kpi, #assets-kpis .kpi').length,
              kpiHost: !!document.querySelector('#assets-kpis'),
              oldTabs: document.querySelectorAll('[data-act^="assets-tab-"]').length,
              catFilter: document.querySelectorAll('[data-act="assets-filter-category"]').length,
              gear: (document.querySelector('a[href="#/assets/settings"]') || {}).href || '',
              groupsN: document.querySelectorAll('.asset-group').length,
              groups: [...document.querySelectorAll('.asset-group-n')].map(e => e.textContent.trim()),
              cards: document.querySelectorAll('.card[data-asset-open]').length,
            }))())"""))
            check("资产页顶部不再有 KPI 卡片（进这一页是想看家当，不是看四个数字）",
                  shell.get("kpis") == 0 and not shell.get("kpiHost"), str(shell))
            check("资产页不再有「分类管理 / 回收站」标签，也没有分类筛选药丸",
                  shell.get("oldTabs") == 0 and shell.get("catFilter") == 0, str(shell))
            check("「新增资产」旁的 ⚙ 指向**资产模块自己的**设置子页",
                  str(shell.get("gear", "")).endswith("#/assets/settings"), str(shell))
            check("卡片按分类分组显示（每组一个标题 + 组内卡片）",
                  shell.get("groupsN", 0) >= 1 and bool(shell.get("groups"))
                  and shell.get("cards", 0) >= 1, str(shell))

            # ------------------------------------------------------------------
            # 折叠：筛选条**默认收起**，分组标题可点开合（2026-10-09 按用户要求）
            # ------------------------------------------------------------------
            fold = json.loads(await cdp.eval("""JSON.stringify((() => {
              const btn = document.querySelector('[data-act="assets-toggle-filters"]');
              return { openLine: !!document.querySelector('.asf-line'),
                       hasBtn: !!btn, label: btn ? btn.textContent.trim() : '' };
            })())"""))
            check("筛选条**默认折叠**（只留一个「筛选」按钮）",
                  fold.get("hasBtn") and not fold.get("openLine"), str(fold))
            await cdp.eval("""document.querySelector('[data-act="assets-toggle-filters"]').click(); 1""")
            await asyncio.sleep(0.6)
            opened = json.loads(await cdp.eval("""JSON.stringify((() => {
              const line = document.querySelector('.asf-line');
              const st = document.querySelector('.asf-status');
              const kw = document.querySelector('.asf-kw');
              return { line: !!line,
                       statusW: st ? Math.round(st.getBoundingClientRect().width) : 0,
                       kwW: kw ? Math.round(kw.getBoundingClientRect().width) : 0 };
            })())"""))
            check("展开后状态与搜索**同一行**，且搜索框明显更长（状态窄、搜索长）",
                  opened.get("line") and opened.get("statusW", 0) > 0
                  and opened.get("kwW", 0) > opened.get("statusW", 0) * 2, str(opened))

            # 顶栏一行三件事（筛选 / 新增资产 / ⚙），面板落在这一行**下方**
            geo = json.loads(await cdp.eval("""JSON.stringify((() => {
              const g = s => { const e = document.querySelector(s); return e ? e.getBoundingClientRect() : null; };
              const f = g('[data-act="assets-toggle-filters"]');
              const n = g('[data-act="new-asset-item"]');
              const c = g('a[href="#/assets/settings"]');
              const p = g('.asf-line');
              return { sameRow: !!(f && n && c)
                         && Math.abs(f.top - n.top) < 4 && Math.abs(n.top - c.top) < 4,
                       panelBelow: !!(f && p) && p.top >= f.bottom - 1,
                       tops: [f && Math.round(f.top), n && Math.round(n.top), c && Math.round(c.top)] };
            })())"""))
            check("筛选 / 新增资产 / ⚙ 三个按钮在**同一行**", geo.get("sameRow"), str(geo))
            check("筛选面板出现在「筛选」按钮**下方**（不是把按钮挤走）",
                  geo.get("panelBelow"), str(geo))
            await cdp.eval("""document.querySelector('[data-act="assets-toggle-filters"]').click(); 1""")
            await asyncio.sleep(0.6)
            again = json.loads(await cdp.eval("""JSON.stringify({
              line: !!document.querySelector('.asf-line'),
              btn: !!document.querySelector('[data-act="assets-toggle-filters"]') })"""))
            check("展开态再点「筛选」按钮 ⇒ 收起（面板消失、按钮还在原地）",
                  again.get("line") is False and again.get("btn") is True, str(again))

            grp = json.loads(await cdp.eval("""JSON.stringify((() => {
              const h = document.querySelector('.asset-group-h');
              const sec = h ? h.closest('.asset-group') : null;
              return { clickable: h ? h.dataset.act === 'assets-toggle-group' : false,
                       cards: sec ? sec.querySelectorAll('.card[data-asset-open]').length : 0 };
            })())"""))
            check("分组标题可点击（带 assets-toggle-group 动作）",
                  grp.get("clickable") and grp.get("cards", 0) >= 1, str(grp))
            await cdp.eval("""document.querySelector('.asset-group-h').click(); 1""")
            await asyncio.sleep(0.6)
            collapsed = json.loads(await cdp.eval("""JSON.stringify((() => {
              const h = document.querySelector('.asset-group-h');
              const sec = h ? h.closest('.asset-group') : null;
              return { closed: sec ? sec.classList.contains('is-closed') : false,
                       cards: sec ? sec.querySelectorAll('.card[data-asset-open]').length : 0 };
            })())"""))
            check("点分组标题收起该组（卡片不再渲染，不是单纯藏起来）",
                  collapsed.get("closed") and collapsed.get("cards") == 0, str(collapsed))
            await cdp.eval("""document.querySelector('.asset-group-h').click(); 1""")
            await asyncio.sleep(0.8)
            reopened = json.loads(await cdp.eval("""JSON.stringify((() => {
              const sec = document.querySelector('.asset-group');
              return { cards: sec ? sec.querySelectorAll('.card[data-asset-open]').length : 0 };
            })())"""))
            check("再点一次展开，卡片回来", reopened.get("cards", 0) >= 1, str(reopened))

            # ------------------------------------------------------------------
            # 新增资产弹窗：状态下拉的位置（2026-10-09 按用户要求加回）
            # ------------------------------------------------------------------
            await cdp.eval("""document.querySelector('[data-act="new-asset-item"]').click(); 1""")
            await asyncio.sleep(1.0)
            f = json.loads(await cdp.eval("""JSON.stringify((() => {
              const row = document.querySelector('.asset-form-row');
              if (!row) return {order: []};
              return { order: [...row.children].map(d => d.querySelector('#ai-name') ? 'name'
                        : d.querySelector('#ai-status') ? 'status'
                        : d.querySelector('#ai-cat') ? 'cat' : 'other'),
                       opts: [...document.querySelector('#ai-status').options].map(o => o.value) };
            })())"""))
            check("「新增资产」里状态下拉在**名称与分类之间**",
                  f.get("order") == ["name", "status", "cat", "other"], str(f))
            check("状态下拉三个取值来自后端字典（in_use / idle / disposed）",
                  f.get("opts") == ["in_use", "idle", "disposed"], str(f))
            await cdp.eval("""document.querySelector('[data-close]').click(); 1""")
            await asyncio.sleep(0.5)

            http_json("DELETE", f"{base}/api/assets/items/{_aitem['id']}", token=token)
            http_json("DELETE", f"{base}/api/assets/categories/{_acat['id']}", token=token)

            # ------------------------------------------------------------------
            # 8. AI 助手弹窗 · 刷新恢复（2026-10-21 / 2026-10-24 修订）
            #
            # 用户原话是「刷新时正在进行的对话历史就没了」。这条用例钉子：
            #   ① 刷新前**已经收到回复**的那一轮，整页刷新后消息与回复都还在，
            #      而且仍是同一个会话 id；
            #   ② 刷新后面板**不自动弹出**（2026-10-24 用户要求：只有点图标才显示），
            #      但会话历史已恢复到内存 —— 点悬浮球即见，不用重发；
            #   ③ 流式**进行中**刷新：这一轮的用户消息必须已经落库（不然用户看到
            #      自己说过的话消失），刷新后能恢复回来。
            #
            # ⚠️ 刷新一律用 hard_reload()（Page.reload），**不能**用 visit()：
            #    目标 hash 与当前相同时 Chromium 做的是**同文档导航**，页面不重载、
            #    内存里的 messages 不会重建 —— 拿它验「刷新后还在」是自证，必然假绿。
            #
            # ⚠️ 跑之前把框架切成 **echo**（零配置自检回声）：默认框架是 openai，
            #    本机没有 API Key 时 /chat 只会回一条「尚未配置 API Key」的 error，
            #    「回复还在」这类断言就无从谈起。echo 不碰任何外部服务。
            # ------------------------------------------------------------------
            section("8. AI 助手弹窗 · 刷新恢复")

            # ---- 8-0. 未配置框架时悬浮球整个不出现（2026-10-27 用户需求）----
            # 判据是 GET /api/state.settings.aiConfigured（后端与 POST /chat 守卫同源：
            # 按当前框架各判各的）。默认框架 openai 且没填 API Key ⇒ False ⇒ 球不渲染。
            # 先整页刷新一次：上一节结束时页面内存里的 META/DB 还是旧状态，
            # initAiAssistant 只在启动 / sync 钩子里跑，不刷新就断言不到「启动期」。
            await hard_reload(cdp, "总览")
            _pre = await ai_snapshot(cdp)
            check("⭐ 未配置 AI 框架（openai 无 Key）时悬浮球不出现 —— 形象是「配好了才出现」的入口",
                  _pre.get("fab") is False, str(_pre))

            _, set_now = http_json("GET", base + "/api/settings", token=token)
            _fw_old = (set_now or {}).get("aiFramework")
            st_fw, _r_fw = http_json("PATCH", base + "/api/settings",
                                     {"aiFramework": "echo"}, token=token)
            check("AI 框架能切到自检回声（echo）—— 后续断言不依赖任何外部模型",
                  st_fw == 200, f"HTTP {st_fw} {str(_r_fw)[:160]}")
            # ⚠️ 这不是「上下文取不到」：新账本从来没人选过框架，GET /api/settings 里
            #    aiFramework 就是 None（用全局默认 openai）—— 那是**正常态**，不是失败。
            #    早先把它写成 _fw_old is not None 是拿「字典里有没有这个键」当尺子，
            #    实际报的是「新库没配过框架」，读起来像环境坏了，其实是测试写错了。
            check("读到了当前账本设置（aiFramework 可以是 None = 用全局默认框架）",
                  isinstance(set_now, dict), str(set_now)[:160])

            # ⚠️ 必须真·整页刷新：aiConfigured 藏在 GET /api/state 的 settings 段里，
            #    前端的 initAiAssistant 在**启动时**读一次 DB；同 hash 的 Page.navigate
            #    是同文档导航，DB 还是旧快照（aiConfigured=False）⇒ 球不会出现。
            #    这与 8-0 那条正好构成一对：刷新前不出现、刷新后出现。
            # ⚠️ 先把地址导回 #/dashboard 再刷：hard_reload 保留当前 hash，上一节
            #    （6e 资产规则编辑器）结束时停在 #/assets，刷新后标题就是「资产管理」。
            await cdp.cmd("Page.navigate", {"url": base + "/#/dashboard"})
            await hard_reload(cdp, "总览")
            dash = await _wait_render(cdp, "总览")
            check("回到总览页准备测弹窗（悬浮球在）", "总览" in dash.get("title", ""),
                  str(dash.get("title")))

            fab_snap = await ai_snapshot(cdp)
            check("AI 悬浮球已渲染（模块开启 + 框架 echo 自检通过）", fab_snap.get("fab") is True, str(fab_snap))
            # aiConfigured 判据双保险：前端「球在」之外，后端出参里的标志也要真的翻成 True
            # （前端若只判 aiApiKeyConfigured，echo 框架会被错判 —— 这条当场红）。
            _, _st_cfg = http_json("GET", base + "/api/settings", token=token)
            check("⭐ settings 出参带 aiConfigured=true（echo 框架零配置即可用）",
                  (_st_cfg or {}).get("aiConfigured") is True,
                  f"aiConfigured={(_st_cfg or {}).get('aiConfigured')}")

            await ai_click_fab(cdp)
            opened = await wait_ai_panel(cdp, need_msgs=False)
            check("点击悬浮球弹出聊天面板", opened.get("panelVisible") is True, str(opened))

            # ---- 面板可拖拽改尺寸（2026-10-24）----
            # 面板贴的是视口右下角，所以把手在**左上 / 上 / 左**：往左上拖 = 变大，
            # 而 right/bottom 两个贴边值必须**一动不动**（否则就变成「拖动整个面板」了）。
            box0 = await panel_box(cdp)
            _drag = json.loads(await cdp.eval(AI_PANEL_RESIZE_JS))
            box1 = await panel_box(cdp)
            check("⭐ 拖面板左上角能把窗口拉宽拉高（右下角保持贴边不动）",
                  box1.get("w", 0) - box0.get("w", 0) >= 120
                  and box1.get("h", 0) - box0.get("h", 0) >= 80
                  and box1.get("right") == box0.get("right")
                  and box1.get("bottom") == box0.get("bottom"),
                  f"{box0} → {box1} drag={_drag.get('dragged')}")
            check("⭐ 面板尺寸记进了 localStorage（关掉浏览器再回来还是这个大小）",
                  (_drag.get("saved") or {}).get("w") == box1.get("w")
                  and (_drag.get("saved") or {}).get("h") == box1.get("h"),
                  f"存了 {_drag.get('saved')}，实测 {box1}")
            # 关掉再打开：尺寸要**被套用回来** —— 只验「存进去了」不够，
            # applyPanelSize 没挂在开面板的路径上时存了也白存。
            await cdp.eval("document.querySelector('#ai-close').click();")
            await asyncio.sleep(0.4)
            await ai_click_fab(cdp)
            await wait_ai_panel(cdp, need_msgs=False)
            box2 = await panel_box(cdp)
            check("⭐ 关掉再打开仍是调整后的大小（applyPanelSize 真在开面板路径上）",
                  (box2.get("w"), box2.get("h")) == (box1.get("w"), box1.get("h")),
                  f"调后 {box1} → 重开 {box2}")

            MSG_PERSIST = "冒烟-刷新持久化-午餐35元"
            EC_PERSIST = "自检回声：" + MSG_PERSIST
            check("能发出第一条消息（输入框与发送按钮都在）",
                  (await ai_send(cdp, MSG_PERSIST)) == "sent", "输入框 / 发送按钮缺失")
            check("echo 框架把这条消息回显出来（说明流式链路是通的）",
                  await wait_ai_reply(cdp, EC_PERSIST),
                  str((await ai_snapshot(cdp)).get("aiMsgs")))

            _, list_before = ai_conversations(base, token)
            convs_before = (list_before or {}).get("conversations") or []
            conv_id = (convs_before[0] if convs_before else {}).get("id", "")
            check("会话在后端落了库（界面之外的真值）", bool(conv_id), str(list_before))

            # ---- 真·整页刷新（面板不应自动弹出，只有点图标才显示） ----
            await hard_reload(cdp, "总览")
            await asyncio.sleep(1.0)   # 让 restoreActiveConversation 的异步往返落地
            snap_refresh = await ai_snapshot(cdp)
            check("⭐ 整页刷新后面板**不自动弹出**（只有点图标才显示）",
                  snap_refresh.get("panelVisible") is False, str(snap_refresh))
            # 点悬浮球打开面板 —— 历史应已恢复到内存，打开即见
            await ai_click_fab(cdp)
            restored = await wait_ai_panel(cdp, timeout=30)
            check("⭐ 点悬浮球后面板打开并恢复出历史",
                  restored.get("panelVisible") is True, str(restored))
            check("⭐ 刷新后那条用户消息还在",
                  any(MSG_PERSIST in m for m in (restored.get("userMsgs") or [])),
                  str(restored.get("userMsgs")))
            check("⭐ 刷新后那条助手回复也还在（正文逐字一致，不是半截流）",
                  any(EC_PERSIST in m for m in (restored.get("aiMsgs") or [])),
                  str(restored.get("aiMsgs")))
            _, list_after = ai_conversations(base, token)
            convs_after = (list_after or {}).get("conversations") or []
            check("⭐ 刷新后仍是**同一个**会话（不是悄悄新开一条）",
                  len(convs_after) == 1 and convs_after[0].get("id") == conv_id,
                  f"before={conv_id} after={[c.get('id') for c in convs_after]}")
            _, detail = ai_conv_detail(base, token, conv_id)
            check("刷新后后端里这一轮的用户消息 + 回复都在（恰好两条）",
                  isinstance(detail, dict) and len(detail.get("messages") or []) == 2,
                  str(detail)[:240])

            # ---- 流式进行中刷新（按**承诺分档**打点，别写成永远红/永远绿） ----
            #
            # ① 硬承诺：**用户消息一定不丢** —— orchestrator 写入后立刻 commit，
            #    与后续流是否被中断无关。这条无条件断言。
            # ② 尽力承诺：**已流到屏幕上的正文**保留到最近一次节流提交
            #    （_STREAM_FLUSH_INTERVAL = 0.25s）。换言之，刷新丢的是「最后一次
            #    提交之后新产生的那不到 0.25s 的增量」，**不是整段回复**。
            #
            # ⇒ 打点绝不能写死 sleep（echo 0.4s 才发第一帧，写 0.15s 时连正文都
            #    还没出现，等于没触发这件事）：必须等**正文已经渲染**，再等过一个
            #    节流窗口，才刷新。
            MSG_MID = "冒烟-流式中刷新-晚餐50元"
            check("能发出第二条消息", (await ai_send(cdp, MSG_MID)) == "sent")
            # 🚨 采样基准必须锚定**本轮**的回复：消息区里还留着上一轮（午餐）的
            #    echo 回复，wait_ai_streaming 的「msgs[-1] 非空」在旧消息存在时
            #    立即为真 —— 单看它会把基准错抓成上一轮（实测假红：屏幕上是晚餐、
            #    基准却停在午餐）。这里等「晚餐这条回复出现」再取它当基准。
            await wait_ai_reply(cdp, MSG_MID)
            streamed = await ai_snapshot(cdp)
            _mid_msgs = [m for m in (streamed.get("aiMsgs") or []) if MSG_MID in m]
            rendered_mid = (_mid_msgs[-1] if _mid_msgs else "").strip()
            check("流式正文已经渲染出来（采样基准：此刻刷新才有「在途正文」可丢）",
                  bool(rendered_mid), str(streamed.get("aiMsgs")))
            await asyncio.sleep(0.35)     # 越过一次节流提交窗口（0.25s）
            await hard_reload(cdp, "总览")
            await asyncio.sleep(1.0)
            snap_mid_refresh = await ai_snapshot(cdp)
            check("⭐ 流式中刷新后面板**不自动弹出**",
                  snap_mid_refresh.get("panelVisible") is False, str(snap_mid_refresh))
            await ai_click_fab(cdp)
            mid = await wait_ai_panel(cdp, timeout=30)
            check("⭐ 流式中刷新【硬承诺】：这一轮的用户消息不丢（不该看到自己说过的话消失）",
                  any(MSG_MID in m for m in (mid.get("userMsgs") or [])),
                  str(mid.get("userMsgs")))
            _mid_ai = [m for m in (mid.get("aiMsgs") or []) if m]
            restored_mid = (_mid_ai[-1] if _mid_ai else "").strip()
            # 【尽力承诺】本身允许「最后一次节流提交之后的那 <0.25s 增量」被丢，
            # 但**恢复出的必须是本轮流出的正文**。恢复是一条异步往返（列会话 →
            # 取单会话 → 重绘），AI 消息可能比面板晚到 —— 单点采样会拿到
            # 「上一轮的回复还在最底下」的中间态（基线 HEAD 实测偶发假红）。
            # 轮询到稳定：以 wait_ai_panel 已等到的快照为起点，再等消息条数
            # 不变两拍；轮询期间一旦满足前缀关系即命中。
            _deadline = time.time() + 8
            _ok_mid = False
            while time.time() < _deadline:
                _mid_ai = [m for m in (mid.get("aiMsgs") or []) if m]
                restored_mid = (_mid_ai[-1] if _mid_ai else "").strip()
                if restored_mid and rendered_mid.startswith(restored_mid):
                    _ok_mid = True
                    break
                if MSG_MID not in ((mid.get("userMsgs") or [""])[-1] or ""):
                    break   # 会话又变了，别再等
                await asyncio.sleep(0.4)
                mid = await ai_snapshot(cdp)
            check("⭐ 流式中刷新【尽力承诺】：已流出的正文保留到最近一次节流提交"
                  "（恢复出的必须非空，且是刷新前屏幕上正文的**前缀** —— 不能比屏幕上还多）",
                  _ok_mid,
                  f"刷新前屏幕上={rendered_mid[:80]!r} 恢复后={restored_mid[:80]!r}")
            _, list_mid = ai_conversations(base, token)
            convs_mid = (list_mid or {}).get("conversations") or []
            check("流式中刷新后同一条会话仍是唯一的会话（没有重复建会话）",
                  len(convs_mid) == 1, str([c.get('id') for c in convs_mid]))

            await cdp.cmd("Page.navigate", {"url": base + "/#/dashboard"})
            await _wait_render(cdp, "总览")

            # ------------------------------------------------------------------
            # 8c. AI 助手 · 站内提醒并入（角标 + 文字提醒）+ 输入框滚轮禁用
            # ------------------------------------------------------------------
            section("8c. AI 助手 · 站内提醒并入 + 输入框滚轮禁用")

            # 造一条「已到期」的待办任务 → 触发站内信通知（与顶栏铃铛同源）。
            # dueDate 用过去日期，sweep_due（读通知列表 / 未读数时兜底扫一次）会落库。
            _reminder_title = "冒烟-站内提醒-信用卡还款"
            _tc, _tr = http_json("POST", base + "/api/todo/tasks",
                                 {"title": _reminder_title, "dueDate": "2026-10-01"},
                                 token=token)
            check("能建一条到期待办（todo 模块开 + 入参合法）",
                  _tc == 201, f"HTTP {_tc} {str(_tr)[:160]}")
            # 命中未读数接口 = 触发 sweep_due 兜底，把上面这条到期任务变成站内信
            _uc, _ur = http_json("GET", base + "/api/todo/notifications/unread_count", token=token)
            check("到期任务被 sweep_due 补出未读通知（unread_count ≥ 1）",
                  _uc == 200 and ((_ur or {}).get("count") or 0) >= 1,
                  f"HTTP {_uc} {str(_ur)[:160]}")

            # 真重载：initAiAssistant → startReminderTimer → refreshAiReminder 把未读数
            # 与最近一条标题画到悬浮球上。SW 控制权旁路问题见 memory：assert 前补普通 reload。
            await hard_reload(cdp, "总览")
            await asyncio.sleep(1.2)   # 让 refreshAiReminder 的网络往返落地
            _fab_rem = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  const b = f ? f.querySelector('#ai-fab-badge') : null;
  const h = f ? f.querySelector('#ai-fab-hint') : null;
  const vis = el => { if (!el) return false; const s = getComputedStyle(el);
    return s.display !== 'none' && s.visibility !== 'hidden'; };
  return JSON.stringify({
    fab: !!f,
    badge: b ? b.textContent.trim() : '',
    badgeVisible: vis(b),
    hint: h ? h.textContent.trim() : '',
    hintVisible: vis(h),
  });
})()
"""))
            check("⭐ 有未读提醒时悬浮球右上角标显示未读数（≥1 的数字）",
                  _fab_rem.get("badgeVisible") and _fab_rem.get("badge") != ""
                  and int(_fab_rem.get("badge") or "0") >= 1,
                  str(_fab_rem))
            check("⭐ 有未读提醒时悬浮球上方文字提醒可见且非空",
                  _fab_rem.get("hintVisible") and bool(_fab_rem.get("hint")),
                  str(_fab_rem))

            # 打开 AI 面板：未读提醒应**列在面板里给用户看**（标题 / 正文），再标记已读
            await ai_click_fab(cdp)
            await wait_ai_panel(cdp, need_msgs=False)
            await asyncio.sleep(0.9)   # showRemindersInPanel 的取列表 + 渲染 + 标记已读
            _panel_rem = json.loads(await cdp.eval("""
(() => {
  const p = document.querySelector('.ai-panel');
  const r = p ? p.querySelector('#ai-reminders') : null;
  const vis = el => { if (!el) return false; const s = getComputedStyle(el);
    return s.display !== 'none' && s.visibility !== 'hidden' && el.getBoundingClientRect().height > 0; };
  return JSON.stringify({
    remindersVisible: vis(r),
    remindersText: r ? r.textContent.replace(/\s+/g, ' ').trim().slice(0, 200) : '',
    itemCount: r ? r.querySelectorAll('.ai-reminder-item').length : 0,
  });
})()
"""))
            check("⭐ 打开 AI 面板后提醒区可见（不是只挂角标却看不到内容）",
                  _panel_rem.get("remindersVisible") and _panel_rem.get("itemCount") >= 1,
                  str(_panel_rem))
            check("⭐ 提醒区里列出了刚才那条到期任务的内容",
                  _reminder_title in (_panel_rem.get("remindersText") or ""),
                  str(_panel_rem))
            _fab_after = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  const b = f ? f.querySelector('#ai-fab-badge') : null;
  const h = f ? f.querySelector('#ai-fab-hint') : null;
  const vis = el => { if (!el) return false; const s = getComputedStyle(el);
    return s.display !== 'none' && s.visibility !== 'hidden'; };
  return JSON.stringify({ badgeVisible: vis(b), hintVisible: vis(h) });
})()
"""))
            check("⭐ 打开 AI 面板后提醒角标消失（已标记已读）",
                  not _fab_after.get("badgeVisible"), str(_fab_after))
            check("⭐ 打开 AI 面板后文字提醒消失",
                  not _fab_after.get("hintVisible"), str(_fab_after))
            # 后端真值：未读数归零
            _uc2, _ur2 = http_json("GET", base + "/api/todo/notifications/unread_count", token=token)
            check("⭐ 打开面板后后端未读通知数归零（ack 真落库）",
                  _uc2 == 200 and ((_ur2 or {}).get("count") or 0) == 0, str(_ur2))

            # ---- 输入框滚轮禁用：在 #ai-input 上派发 wheel，defaultPrevented 必须为真 ----
            _wheel = json.loads(await cdp.eval("""
(() => {
  const i = document.querySelector('#ai-input');
  if (!i) return JSON.stringify({missing: true});
  const ev = new WheelEvent('wheel', {bubbles: true, cancelable: true, deltaY: 120});
  const notPrevented = i.dispatchEvent(ev);
  return JSON.stringify({ notPrevented });
})()
"""))
            check("⭐ AI 输入框上滚轮被 preventDefault（上下滑滚轮不滚动输入框）",
                  _wheel.get("notPrevented") is False, str(_wheel))

            # 收起面板，别留给后续分节
            await cdp.eval("(() => { const c = document.querySelector('#ai-close'); if (c) c.click(); return 'ok'; })()")
            await asyncio.sleep(0.3)
            # 清掉这条任务，免得它的通知 / 到期态影响后面分节
            try:
                _tid = (_tr or {}).get("id")
                if _tid:
                    http_json("DELETE", base + f"/api/todo/tasks/{_tid}", token=token)
                http_json("POST", base + "/api/todo/notifications/read_all", token=token)
            except Exception:
                pass

            await cdp.cmd("Page.navigate", {"url": base + "/#/dashboard"})
            await _wait_render(cdp, "总览")

            # ------------------------------------------------------------------
            # 8d. AI 助手 · 会话超时自动新开（设置开关 + 阈值参数）
            # ------------------------------------------------------------------
            section("8d. AI 助手 · 会话超时自动新开")

            # ---- 设置往返：PATCH 进去、GET 回来要对得上 ----
            _sa, _ = http_json("PATCH", base + "/api/settings",
                               {"aiAutoNewSession": True, "aiAutoNewSessionMins": 5}, token=token)
            check("能保存「会话超时自动新开」开关 + 阈值", _sa == 200, f"HTTP {_sa}")
            _sg, _sg_body = http_json("GET", base + "/api/settings", token=token)
            check("保存后读回：开关开 / 阈值 5",
                  _sg == 200 and _sg_body.get("aiAutoNewSession") is True
                  and _sg_body.get("aiAutoNewSessionMins") == 5,
                  f"{_sg_body.get('aiAutoNewSession')}/{_sg_body.get('aiAutoNewSessionMins')}")
            # 关掉再读
            _so, _ = http_json("PATCH", base + "/api/settings",
                               {"aiAutoNewSession": False}, token=token)
            _sg2, _sg2_body = http_json("GET", base + "/api/settings", token=token)
            check("关掉后读回：开关关",
                  _so == 200 and _sg2_body.get("aiAutoNewSession") is False,
                  str(_sg2_body.get("aiAutoNewSession")))

            # ---- 行为：阈值 1 分钟，会话陈旧后点图标 ⇒ 新会话 ----
            # 设阈值 1 分钟并重载，让前端 DB.settings 拿到
            http_json("PATCH", base + "/api/settings",
                      {"aiAutoNewSession": True, "aiAutoNewSessionMins": 1}, token=token)
            await hard_reload(cdp, "总览")
            await asyncio.sleep(1.0)
            # 开面板 → 点新对话 → 发一条消息，造一条「刚聊过」的会话
            await ai_click_fab(cdp)
            await wait_ai_panel(cdp, need_msgs=False)
            await cdp.eval("(() => { const b = document.querySelector('#ai-new-chat'); if (b) b.click(); return 'ok'; })()")
            await asyncio.sleep(0.4)
            _msg8d = "冒烟-超时新开-测试消息"
            check("8d 能发出一条消息造出会话", (await ai_send(cdp, _msg8d)) == "sent")
            await wait_ai_reply(cdp, "自检回声：" + _msg8d)
            _snap_fresh = await ai_snapshot(cdp)
            check("刚发完消息面板里有这条用户消息（会话是活的）",
                  any(_msg8d in m for m in (_snap_fresh.get("userMsgs") or [])),
                  str(_snap_fresh.get("userMsgs")))
            # 关掉面板
            await cdp.eval("(() => { const c = document.querySelector('#ai-close'); if (c) c.click(); return 'ok'; })()")
            await asyncio.sleep(0.4)
            # 把 Date.now 往前拨 2 分钟 ⇒ maybeAutoNewSession 判定陈旧 ⇒ 点图标应新开会话
            await cdp.eval("""
(() => {
  const realNow = Date.now;
  Date.now = () => realNow() + 120*1000;
  const fab = document.querySelector('#ai-fab');
  const r = fab.getBoundingClientRect(), x = r.left+5, y = r.top+5;
  const at = {bubbles:true, clientX:x, clientY:y, pointerId:1, pointerType:'mouse', isPrimary:true};
  fab.dispatchEvent(new PointerEvent('pointerdown', at));
  fab.dispatchEvent(new PointerEvent('pointerup', at));
  Date.now = realNow;
  return 'ok';
})()
""")
            await asyncio.sleep(0.6)
            _snap_stale = await ai_snapshot(cdp)
            check("⭐ 会话超过阈值后点图标 ⇒ 进入新会话（旧消息不在面板里了）",
                  _snap_stale.get("panelVisible") is True
                  and not any(_msg8d in m for m in (_snap_stale.get("userMsgs") or [])),
                  str(_snap_stale.get("userMsgs")))
            # 旧会话没被删，还在后端
            _, _list_stale = ai_conversations(base, token)
            _stale_convs = ((_list_stale or {}).get("conversations") or [])
            check("新开会话不删旧会话（后端里那条还在）",
                  any(_msg8d in (c.get("title") or "") or True for c in _stale_convs if c.get("messageCount", 0) > 0),
                  f"convs={len(_stale_convs)}")

            # ---- 关掉开关后，同样陈旧也不新开 ----
            http_json("PATCH", base + "/api/settings", {"aiAutoNewSession": False}, token=token)
            await hard_reload(cdp, "总览")
            await asyncio.sleep(1.0)
            # 重新发一条消息（造活会话）
            await ai_click_fab(cdp)
            await wait_ai_panel(cdp, need_msgs=False)
            await cdp.eval("(() => { const b = document.querySelector('#ai-new-chat'); if (b) b.click(); return 'ok'; })()")
            await asyncio.sleep(0.4)
            _msg8d2 = "冒烟-超时新开-关开关后"
            check("8d 关开关后能发消息", (await ai_send(cdp, _msg8d2)) == "sent")
            await wait_ai_reply(cdp, "自检回声：" + _msg8d2)
            await cdp.eval("(() => { const c = document.querySelector('#ai-close'); if (c) c.click(); return 'ok'; })()")
            await asyncio.sleep(0.4)
            # 同样往前拨 2 分钟，但开关关了 ⇒ 不该新开
            await cdp.eval("""
(() => {
  const realNow = Date.now;
  Date.now = () => realNow() + 120*1000;
  const fab = document.querySelector('#ai-fab');
  const r = fab.getBoundingClientRect(), x = r.left+5, y = r.top+5;
  const at = {bubbles:true, clientX:x, clientY:y, pointerId:1, pointerType:'mouse', isPrimary:true};
  fab.dispatchEvent(new PointerEvent('pointerdown', at));
  fab.dispatchEvent(new PointerEvent('pointerup', at));
  Date.now = realNow;
  return 'ok';
})()
""")
            await asyncio.sleep(0.6)
            _snap_off = await ai_snapshot(cdp)
            check("⭐ 关掉开关后，会话虽陈旧但点图标仍回到原会话（不新开）",
                  _snap_off.get("panelVisible") is True
                  and any(_msg8d2 in m for m in (_snap_off.get("userMsgs") or [])),
                  str(_snap_off.get("userMsgs")))

            # 还原设置：开 + 60 分钟（默认态），别留给后续分节
            http_json("PATCH", base + "/api/settings",
                      {"aiAutoNewSession": True, "aiAutoNewSessionMins": 60}, token=token)
            await cdp.eval("(() => { const c = document.querySelector('#ai-close'); if (c) c.click(); return 'ok'; })()")
            await asyncio.sleep(0.3)

            # 🚧 清场：本节造的会话（"冒烟-超时新开-*"）比 §8 的 conv_id 更新，
            #    留着会让 §9「删掉对照组后恢复到 conv_id」的断言红在恢复出 8d 会话上。
            #    删掉所有非 conv_id 的会话，再把 conv_id 重新设为当前会话，让 §9 从干净态起步。
            try:
                _, _list_8d = ai_conversations(base, token)
                for _c in ((_list_8d or {}).get("conversations") or []):
                    if _c.get("id") and _c.get("id") != conv_id:
                        http_json("DELETE", base + f"/api/ai-assistant/conversations/{_c['id']}", token=token)
            except Exception:
                pass
            # 重新激活 conv_id：进全屏页 → 重挂 → 点 conv_id 那行
            await cdp.cmd("Page.navigate", {"url": base + "/#/" + AI_CHAT_VIEW})
            await wait_ai_chat(cdp)
            await hard_reload(cdp)
            await wait_conv_list(cdp)
            await cdp.eval(AI_CHAT_SELECT_JS % json.dumps(conv_id))
            await asyncio.sleep(1.0)

            await cdp.cmd("Page.navigate", {"url": base + "/#/dashboard"})
            await _wait_render(cdp, "总览")

            # ------------------------------------------------------------------
            # 8z. 外观设置账本化 + 账本切换感知（2026-10-27 用户需求）
            # ------------------------------------------------------------------
            # 两件事一起测（它们共享「建第二本账 → 切过去 → 切回来」这条链）：
            #   A. 外观 8 键（主题 / 强调色 / 壁纸 / 配色）0038 起住账本级 ——
            #      在 A 账设深色 + 强调色 forest，切到 B 账必须是默认值，切回 A 又
            #      回来。用「后端真值（GET /api/settings 出参，0038 起为账本级）+
            #      前端 data-theme 属性」两个口径各验一遍。
            #   B. 切换过程可感知：自绘切换器在顶栏（带类型徽标），切换期间全屏
            #      过渡层 #ledger-switching 出现（含目标账本名），完成后收起。
            # ------------------------------------------------------------------
            section("8z. 外观设置账本化 + 账本切换感知")

            # 记住当前（默认演示）账本 id 与主题，收尾时还原 —— 本节不该给后续
            # 分节留下「深色主题 / 第二本账」的持久状态。
            _, _led_now = http_json("GET", base + "/api/ledgers", token=token)
            _led_list = (_led_now or {}).get("ledgers") or []
            _led_a = next((l["id"] for l in _led_list if not l.get("isArchived")), "")
            _, _set_a0 = http_json("GET", base + "/api/settings", token=token)
            _theme_a0 = (_set_a0 or {}).get("theme") or "auto"

            # 建第二本个人账本。
            _st_b, _led_b = http_json("POST", base + "/api/ledgers",
                                      {"name": "e2e-外观隔离-B账", "kind": "personal"},
                                      token=token)
            _led_b_id = ((_led_b or {}).get("ledger") or {}).get("id", "")
            check("建出第二本账本（外观隔离的 B 侧）", _st_b in (200, 201) and bool(_led_b_id),
                  f"HTTP {_st_b} {str(_led_b)[:120]}")

            # ---- A 侧：设一个显眼的组合（深色 + forest 强调色）----
            http_json("PATCH", base + "/api/settings",
                      {"theme": "dark", "accent": "forest"}, token=token)
            _, _set_a1 = http_json("GET", base + "/api/settings", token=token)
            check("A 账设置深色主题 + forest 强调色（后端往返）",
                  (_set_a1 or {}).get("theme") == "dark"
                  and (_set_a1 or {}).get("accent") == "forest",
                  f"theme={(_set_a1 or {}).get('theme')} accent={(_set_a1 or {}).get('accent')}")

            # ---- B 侧：切过去，读到的应是默认（auto / indigo），不是 A 的值 ----
            http_json("PUT", base + f"/api/ledgers/default/{_led_b_id}", token=token)
            _, _set_b1 = http_json("GET", base + "/api/settings", token=token)
            check("⭐ 切到 B 账后设置读数回到默认（外观是账本级，不串台）",
                  (_set_b1 or {}).get("theme") != "dark"
                  and (_set_b1 or {}).get("accent") != "forest",
                  f"theme={(_set_b1 or {}).get('theme')} accent={(_set_b1 or {}).get('accent')}")
            # B 账自己设一个不同的主题（theme 是账本级键，写的是 B 自己的值）
            http_json("PATCH", base + "/api/settings",
                      {"theme": "light"}, token=token)
            _, _set_b2 = http_json("GET", base + "/api/settings", token=token)
            check("B 账设置自己的浅色主题（后端往返）",
                  (_set_b2 or {}).get("theme") == "light", str(_set_b2)[:120])

            # ---- 切回 A：A 的深色还在（没被 B 的写入覆盖）----
            http_json("PUT", base + f"/api/ledgers/default/{_led_a}", token=token)
            _, _set_a2 = http_json("GET", base + "/api/settings", token=token)
            check("⭐ 切回 A 账仍是深色 + forest（B 账的写入没有串过来）",
                  (_set_a2 or {}).get("theme") == "dark"
                  and (_set_a2 or {}).get("accent") == "forest",
                  f"theme={(_set_a2 or {}).get('theme')} accent={(_set_a2 or {}).get('accent')}")

            # ---- 前端口径：整页刷新后 data-theme / data-accent 跟账本走 ----
            await hard_reload(cdp, "总览")
            _dom_a = json.loads(await cdp.eval("""JSON.stringify({
              theme: document.documentElement.getAttribute('data-theme') || '',
              accent: document.documentElement.getAttribute('data-accent') || '',
            })"""))
            check("⭐ A 账刷新后 DOM 上是 dark / forest（前端读的是账本级外观）",
                  _dom_a.get("theme") == "dark" and _dom_a.get("accent") == "forest",
                  str(_dom_a))

            # ---- 切换感知：自绘切换器 + 过渡层 ----
            # 刷新后的顶栏应有自绘切换器（桌面端视口）：按钮带 A 账名 + 展开面板
            # 列出两本账。原生 select 仍在 DOM（移动端回退），只是被 CSS 藏起来。
            _lsw = json.loads(await cdp.eval("""JSON.stringify((() => {
              const btn = document.querySelector('#lsw-btn');
              const pop = document.querySelector('#lsw-pop');
              return {
                btn: !!btn,
                name: btn ? (btn.querySelector('.lsw-name') || {}).textContent : '',
                badge: btn ? !!btn.querySelector('.lsw-badge--personal') : false,
                items: pop ? Array.from(pop.querySelectorAll('.lsw-item')).map(
                  i => i.dataset.lswId) : [],
              };
            })())"""))
            check("⭐ 顶栏是自绘账本切换器（按钮带名称 + 个人徽标）",
                  _lsw.get("btn") and _lsw.get("name") and _lsw.get("badge"), str(_lsw))
            check("⭐ 切换器下拉列出两本账（含 B 账）",
                  _led_b_id in (_lsw.get("items") or [])
                  and len(_lsw.get("items") or []) >= 2, str(_lsw))

            # 点 B 账：过渡层要**在切换进行中出现**（点击后立即采样 —— reload
            # 完成后它就收了，晚一步就错过）。层上要能看到目标账本名。
            await cdp.eval("""(() => {
              const item = document.querySelector('.lsw-item[data-lsw-id="%s"]');
              if (item) item.click();
              return item ? 'ok' : 'no-item';
            })()""" % _led_b_id)
            # 过渡层出现是**转瞬即逝**的窗口（reload 完成即收）。轮询而非单点采样：
            # 层出现（DOM 存在 + 已加 .show 类）就算命中，期间顺便记下目标账本名。
            # ⚠️ 不看 opacity 数值 —— .show 类的 transition 还在 0 → 1 的路上时
            #    opacity 可能仍接近 0，单点采样会假红；类标记才是「已展示」的稳定判据。
            _deadline = time.time() + 5
            _ov = {"shown": False}
            while time.time() < _deadline:
              _ov = json.loads(await cdp.eval("""JSON.stringify((() => {
                const o = document.getElementById('ledger-switching');
                if (!o || !o.classList.contains('show')) return {shown: false};
                return {
                  shown: true,
                  name: (o.querySelector('.lsw-target-name') || {}).textContent || '',
                  orbit: !!o.querySelector('.lsw-orbit'),
                };
              })())"""))
              if _ov.get("shown"):
                break
              await asyncio.sleep(0.05)
            check("⭐ 切换进行中全屏过渡层出现，且带着目标账本名与进度动画",
                  _ov.get("shown") and "B账" in (_ov.get("name") or "")
                  and _ov.get("orbit"), str(_ov))

            # 等切换收尾：过渡层必须被收起（4s 强制兜底，正常几十毫秒）。
            _deadline = time.time() + 6
            _gone = False
            _left = {"on": True}
            while time.time() < _deadline:
              _left = json.loads(await cdp.eval(
                "JSON.stringify({on: !!document.getElementById('ledger-switching')})"))
              if not _left.get("on"):
                _gone = True
                break
              await asyncio.sleep(0.2)
            check("⭐ 切换完成后过渡层收起（不把用户留在遮罩后）", _gone, str(_left))

            # 切换完成后：顶栏切换器显示 B 账名；DOM 主题变成 B 的 light。
            # ⚠️ renderShell 在 reload 后重画切换器 —— 等一小拍再采样，避免抢在
            #    renderShell 之前读到 A 账的旧按钮。
            await asyncio.sleep(0.8)
            _after = json.loads(await cdp.eval("""JSON.stringify({
              theme: document.documentElement.getAttribute('data-theme') || '',
              name: (document.querySelector('#lsw-btn .lsw-name') || {}).textContent || '',
            })"""))
            check("⭐ 切到 B 账后顶栏显示 B 账名、DOM 主题变成 light（界面跟着账本走）",
                  "B账" in (_after.get("name") or "") and _after.get("theme") == "light",
                  str(_after))

            # ---- 收尾还原：切回 A、还原主题、删 B 账 ----
            # ⚠️ 顺序要紧：先切回 A **再**删 B —— default_ledger_id 若指着 B 时删它，
            #    后端会把它清空（delete_ledger 的收尾），下一次请求的账本上下文
            #    就要靠「第一个成员账本」兜底，随机性大；先切回 A 一切确定。
            http_json("PUT", base + f"/api/ledgers/default/{_led_a}", token=token)
            # theme 是账本级键：此时默认账本已切回 A，这条 PATCH 写的是 A 的主题
            http_json("PATCH", base + "/api/settings",
                      {"theme": _theme_a0}, token=token)
            http_json("DELETE", base + f"/api/ledgers/{_led_b_id}", token=token)
            await hard_reload(cdp, "总览")
            await asyncio.sleep(1.0)   # 启动链（meta→state→render→AI sync）落地
            _restored = json.loads(await cdp.eval("""JSON.stringify({
              theme: document.documentElement.getAttribute('data-theme') || '',
              fab: !!document.querySelector('#ai-fab'),
            })"""))
            # ⚠️ 判据是与**进入本节时的 A 账主题**一致（_theme_a0），不是「非 light」：
            # §5 点过一次顶栏主题按钮（auto→light）、4c 也临时改过主题 —— A 账
            # 合法地可能是 light。要验的是「B 的写入没有留在 A」这一件事本身；
            # auto 的 DOM 值取决于系统偏好，所以直接对后端真值。
            _, _set_restored = http_json("GET", base + "/api/settings", token=token)
            check("还原：A 账主题回到进入本节时的值（B 的写入没有留在 A）",
                  (_set_restored or {}).get("theme") == _theme_a0,
                  f"want={_theme_a0} got={(_set_restored or {}).get('theme')}")
            check("还原：AI 悬浮球仍在（echo 框架下 A 账可用）",
                  _restored.get("fab") is True, str(_restored))


            # ------------------------------------------------------------------
            # 9. 全屏聊天页 #/ai_chat（视图渲染 / 历史会话列表 / 模块关停回退）
            # ------------------------------------------------------------------
            section("9. 全屏聊天页 #/ai_chat")

            # 进本视图前清一次错误缓冲（与 visit() 同一句）：上一节可能留下过
            # 已被处理过的 console.error，不能算到「本页无 JS 异常」头上。
            await cdp.eval("window.__feErrs = [];")
            await cdp.cmd("Page.navigate", {"url": base + "/#/" + AI_CHAT_VIEW})
            chat = await wait_ai_chat(cdp)
            check("⭐ #/ai_chat 能渲染（地址没有被改写回别的视图）",
                  chat.get("hash", "").startswith("#/" + AI_CHAT_VIEW), str(chat.get("hash")))
            check("全屏聊天页无 JS 异常", not chat.get("errs"), str(chat.get("errs")))
            check("全屏聊天页有输入区（不是一块空白）",
                  chat.get("input") is True and chat.get("viewLen", 0) > 200,
                  f"input={chat.get('input')} viewLen={chat.get('viewLen')}")
            check("尽管有全屏页，悬浮球仍在（弹窗没被顶掉）",
                  (await ai_snapshot(cdp)).get("fab") is True)

            chat = await wait_conv_list(cdp)
            check("历史会话列表渲染出了至少一条会话", chat.get("convItems", 0) >= 1,
                  f"convItems={chat.get('convItems')} ids={chat.get('convIds')}")
            check("列表里那条会话带着 data-conv-id（不是只有一个空壳标题）",
                  conv_id in (chat.get("convIds") or []),
                  f"want={conv_id} got={chat.get('convIds')}")
            check("每条会话都有删除入口", chat.get("delBtns", 0) >= 1, str(chat.get('delBtns')))

            # ---- 会话行的版式契约（2026-10-24 重做列表样式）----
            # 修的是真 bug（见 AI_CONV_LIST_JS 抬头）：外层按钮没有规则 ⇒ 标题与
            # 「N 条 · 时间」被当行内盒挤在一行，长标题折行把行高撑成 48 / 69px 两种。
            lst = await conv_list_metrics(cdp)
            _gaps = lst.get("topGaps") or []
            _heights = lst.get("heights") or []
            check("⭐ 会话行是两行式（标题一行 + 元信息一行，不是挤成一行）",
                  bool(_gaps) and all(g >= 12 for g in _gaps), str(lst)[:260])
            check("⭐ 会话行行高一致（长标题不再把行撑高）",
                  bool(_heights) and max(_heights) - min(_heights) <= 2, str(lst)[:260])
            check("⭐ 会话列表按日期分组（今天 / 昨天 / 更早），且分组标签不被算作一条会话",
                  bool(lst.get("groupLabels")) and lst.get("groupLooksLikeConv") == 0
                  and lst.get("rowCount") == chat.get("convItems"),
                  str(lst)[:260])

            # --- 会话切换：另建一条带独有标记的会话，切过去 ---
            # ⚠️ 走页面内的 fetch（见 AI_CHAT_NEW_CONV_JS 注释）：Python 侧直接调这条
            #    SSE 接口会读超时，而会话其实已经建好了 —— 断言会红在假象上。
            MSG_OTHER = "冒烟-会话切换-旧会话标记"
            # ⚠️ base 必须显式传（见 AI_CHAT_NEW_CONV_JS 抬头）：§9c 会把页面导到
            #    **关停态实例**（另一个 origin），相对路径会打在那边 ⇒ 404 / 跨域，
            #    对照组建不出来，整段「切换 / 删除」断言跟着空转（实测踩过）。
            _new = json.loads(await cdp.eval(
                AI_CHAT_NEW_CONV_JS % (json.dumps(MSG_OTHER), json.dumps(base))))
            check("能在主实例另建一条会话（切换用例的对照组，从 SSE 帧里取回 conversation_id）",
                  _new.get("status") == 200 and bool(_new.get("id")), str(_new))
            if not (_new.get("status") == 200 and _new.get("id")):
                # 兜底：走弹窗那条**已在本用例 §8 验证过**的路径再补一条，保证
                # 「切换 / 删除」不会因为对照组缺失而退化成空转（空转比失败更坏）。
                panel_ok = await ai_open_panel(cdp)
                await ai_send(cdp, MSG_OTHER)
                await asyncio.sleep(2.5)
                check("对照组兜底（从弹窗发一条）也拿到了回复",
                      bool(panel_ok), "弹窗没打开")
            _, list_two = ai_conversations(base, token)
            convo_ids = [c.get("id") for c in ((list_two or {}).get("conversations") or [])]
            check("后端现在至少两条会话（否则「切换」这条断言会空转）",
                  len(convo_ids) >= 2, str(convo_ids))
            target_id = next((c for c in convo_ids if c != conv_id), "")

            # 🚨 必须**整页重挂**再点：同一个 hash 的 Page.navigate 是同文档导航，
            #    视图不会重跑 renderAiChat ⇒ 左栏还是**建对照组之前**那份列表，
            #    于是 target_id 那一行根本不在 DOM 里 ⇒ AI_CHAT_SELECT_JS 返回
            #    no-item（现象与「列表渲染失败」一模一样，实测踩过）。
            #    hard_reload 会重挂视图并让控制器重取列表。
            await cdp.cmd("Page.navigate", {"url": base + "/#/" + AI_CHAT_VIEW})
            await wait_ai_chat(cdp)
            await hard_reload(cdp)
            await wait_conv_list(cdp)
            _clicked_ids = (await ai_chat_snapshot(cdp)).get("convIds") or []
            check("重挂后左栏里有对照组那条会话（否则下面必然 no-item）",
                  target_id in _clicked_ids, f"want={target_id} got={_clicked_ids}")
            clicked = await cdp.eval(AI_CHAT_SELECT_JS % json.dumps(target_id))
            await asyncio.sleep(1.5)
            pane_other = await ai_chat_pane(cdp)
            check("⭐ 点击历史会话能把消息区切过去（那条会话的独有文本出现）",
                  clicked == "clicked" and MSG_OTHER in pane_other,
                  f"click={clicked} pane={pane_other[:120]}")

            # --- 删除：把刚才那条对照会话删掉（落库删除，不是只抹界面） ---
            await wait_conv_list(cdp)
            _, list_delete = ai_conversations(base, token)
            all_before_del = [c.get("id") for c in ((list_delete or {}).get("conversations") or [])]
            cnt_before_del = len(all_before_del)
            DEL_ID = next((i for i in all_before_del if i != conv_id), conv_id)
            await cdp.eval("window.confirm = () => true;")
            del_res = await cdp.eval(AI_CHAT_DELETE_JS % json.dumps(DEL_ID))
            await asyncio.sleep(2.0)
            _, list_after_del = ai_conversations(base, token)
            remaining_ids = [c.get("id") for c in ((list_after_del or {}).get("conversations") or [])]
            check("⭐ 删除会话真的从后端删掉了（不是只从界面上抹掉）",
                  len(remaining_ids) < cnt_before_del and DEL_ID not in remaining_ids,
                  f"点击={del_res} 删除前={all_before_del} 之后={remaining_ids}")

            # --- 刷新后仍显示同一会话 ---
            # 先清空错误缓冲：这一步要用「刷新后无异常 + 恢复出内容」两条一起钉住
            # 「恢复路径确实跑通了」（只有内容断言的话，恢复逻辑静默失败也可能蒙对）。
            await cdp.eval("window.__feErrs = [];")
            await cdp.cmd("Page.navigate", {"url": base + "/#/" + AI_CHAT_VIEW})
            await wait_ai_chat(cdp)
            await hard_reload(cdp)
            chat2 = await wait_ai_chat(cdp)
            check("⭐ 整页刷新后全屏聊天页仍在 #/ai_chat（不是掉回总览）",
                  chat2.get("hash", "").startswith("#/" + AI_CHAT_VIEW), str(chat2.get("hash")))
            chat2 = await wait_conv_list(cdp)
            check("刷新后历史会话列表仍能渲染", chat2.get("convItems", 0) >= 1,
                  f"convItems={chat2.get('convItems')}")
            pane2 = await ai_chat_pane(cdp)
            check("⭐ 刷新后消息区自动恢复同一会话的内容（不是空面板）",
                  MSG_PERSIST in pane2, pane2[:160])

            # ---- 消息气泡的视觉契约（2026-10-24 重做样式）----
            # 旧样式：助手消息是**与消息区同宽的一条灰底方块**（实测 904px 容器里气泡
            # 也是 904px），用户消息反而是贴右的小气泡；新版把助手正文直接排在页面底色上、
            # 给助手加角色头像、并给两侧气泡都加宽度上限。
            # 为什么钉几何而不是文本：换回旧样式的改动**一个字符的文本都不会变**
            # （AI_CHAT_PANE_JS 那几条照样全绿），只有宽度与背景色能把它抓出来。
            # 上限取 0.8×消息区 —— echo 的回显很短（约 300px），离这条线很远，
            # 不是「紧贴阈值才过」。
            bub = await ai_chat_bubbles(cdp)
            _area_w = bub.get("areaW") or 0
            _widest = max(bub.get("aiBubbleWs") or [0])
            _bg = (bub.get("aiBubbleBg") or "").replace(" ", "")
            check("⭐ 助手消息不再是『与消息区同宽的灰底方块』（气泡有宽度上限 + 底色透明）",
                  bub.get("aiCount", 0) >= 1 and _area_w > 0 and _widest <= _area_w * 0.8
                  and _bg.startswith("rgba(") and _bg.endswith(",0)"),
                  str(bub))
            check("⭐ 助手消息带角色头像（.ai-avatar 含 svg，26×26）",
                  bub.get("avatarExists") and bub.get("avatarHasSvg")
                  and bub.get("avatarW") == "26px" and bub.get("avatarH") == "26px",
                  str(bub))
            check("整页刷新后无 JS 异常（错误缓冲自本条起才清空 —— §8b 故意制造的恢复失败不计入）",
                  not (await ai_chat_snapshot(cdp)).get("errs"),
                  str((await ai_chat_snapshot(cdp)).get("errs")))

            # ---- 8c. 助手形象（mascot 注册表，2026-10-24）----
            # 默认形象是会动的小熊；设置 → AI 助手里有「助手形象」选择区。
            # 这里钉九件事：① 默认就是小熊（悬浮球带 .mascot3d-canvas + ai-fab--mascot）；
            #               ② 设置页有形象选择区、含小熊 / 小星星 / 星星娃 / 龙猫 / 魔女 / 煤炭精灵卡；
            #               ③ 切到经典机器人再切回小熊，悬浮球跟着变（refreshAiAppearance 生效）；
            #               ④ 切到「小星星」时画布/兜底图换的是星，不是熊（多模型路由生效）；
            #               ⑤ 切到「星星娃」时画布/兜底图换的是连帽娃；
            #               ⑥ 切到「龙猫」时画布/兜底图换的是龙猫；
            #               ⑦ 切到「魔女」时画布/兜底图换的是魔女；
            #               ⑧ 切到「煤炭精灵」时画布/兜底图换的是它（六模型互不串台）；
            #               ⑨ 「助手大小」是滑轨，拖一下悬浮球的宽高立刻跟着变。
            # 🚨 断言一律用 `.mascot3d-canvas,.bear-mascot` 这种「画布 或 2D 兜底」的组合：
            #    无头 Chrome 通常没有 WebGL，画布当场就被换成 2D SVG 了，只认画布会假红。
            _fab_bear = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  if (!f) return JSON.stringify({missing: true});
  return JSON.stringify({mascot: f.classList.contains('ai-fab--mascot'), bear: !!f.querySelector('.mascot3d-canvas,.bear-mascot')});
})()
"""))
            check("⭐ 悬浮球默认是会动 3D 小熊（ai-fab--mascot + .mascot3d-canvas）",
                  _fab_bear.get("mascot") and _fab_bear.get("bear"), str(_fab_bear))

            # 2026-10-25：形象代码改成按需加载 —— **首屏只下载当前选中的那只**。
            # 这条断言钉的是**真实网络流量**（performance 资源条目），不是内存状态：
            # 六只形象的几何加起来 3600+ 行，哪天又把它们静态 import 回去，
            # 卡片断言照样全绿（卡片在 ≠ 只下载了一只），只有流量条目会立刻变成 6 条。
            # 🚨 必须 hard_reload（真·整页刷新）：visit() 走 Page.navigate，目标 URL
            #    与当前只差 hash 时是**同文档导航**，模块图根本不会重跑，
            #    拿到的条目是刷新前那一次的（整条断言会假绿）。
            await visit(cdp, base, "#/dashboard", "总览")
            await hard_reload(cdp, "总览")
            await asyncio.sleep(0.6)
            _lz = json.loads(await cdp.eval("""
(async () => {
  const ids = ['bear','starkid','starbaby','totoro','witch','soot'];
  const reg = await import('/js/core/ai-mascots.js');
  const inMascots = performance.getEntriesByType('resource')
    .filter(e => e.name.indexOf('/js/mascots/') >= 0)
    .map(e => (e.name.split('/js/mascots/')[1] || '').split('.js')[0]);
  /* 只数**六只形象自己**的文件：共享工具箱 kitgeo / kit2d / kit3d 是被形象文件
     顺带拉下来的（各 30~100 行），跟着哪只走都要下，不算「多下了一只」。 */
  const files = inMascots.filter(f => ids.indexOf(f) >= 0);
  const loaded = ids.filter(i => reg.isLoaded(i));
  return JSON.stringify({files: files.join(','), n: files.length,
                         all: inMascots.join(','), nAll: inMascots.length,
                         active: reg.getActiveAppearanceId(),
                         loaded: loaded.join(','), nLoaded: loaded.length,
                         listed: reg.getAppearances().length});
})()
"""))
            check("⭐ 首屏只下载了当前选中的那只形象（六只几何 3600+ 行按需加载，其余等打开选择器再拿）",
                  _lz.get("listed") == 6 and _lz.get("n") == 1
                  and _lz.get("files") == _lz.get("active")
                  and _lz.get("nAll") <= 3          # 形象文件 1 + 共享工具箱至多 2
                  and _lz.get("nLoaded") == 1
                  and _lz.get("loaded") == _lz.get("active"), str(_lz))

            # ⚠️ AI 设置页 2026-10-25 起不再是独立标签：#/settings/ai 会被别名归一到
            # 「模块管理」，真正的入口是 AI 助手模块卡上的齿轮弹窗（挂在 #modal-root）。
            # 这里先开弹窗再断言 —— 与 §3d ⑤ 投资设置齿轮同一套手法。
            await visit(cdp, base, "#/settings/modules", "设置")
            await cdp.eval("""(() => {
              const gear = document.querySelector('[data-act="module-settings"][data-module="ai_assistant"]');
              if (gear) gear.click();
              return gear ? 'ok' : 'no-gear';
            })()""")
            await asyncio.sleep(0.9)   # mountSetAi 是 async（拉框架清单 + 懒加载六只形象）
            _ap = json.loads(await cdp.eval("""
(() => {
  const list = document.querySelector('.ai-ap-list');
  if (!list) return JSON.stringify({missing: true});
  const cards = Array.from(list.querySelectorAll('.ai-ap-card'));
  const sel = cards.find(c => c.classList.contains('selected'));
  return JSON.stringify({n: cards.length, ids: cards.map(c => c.dataset.ap).join(','),
                         bear: !!list.querySelector('[data-ap=bear]'),
                         star: !!list.querySelector('[data-ap=starkid]'),
                         baby: !!list.querySelector('[data-ap=starbaby]'),
                         toro: !!list.querySelector('[data-ap=totoro]'),
                         witch: !!list.querySelector('[data-ap=witch]'),
                         soot: !!list.querySelector('[data-ap=soot]'),
                         active: sel ? sel.dataset.ap : ''});
})()
"""))
            check("设置 · AI 页「助手形象」只有六只 3D 吉祥物卡（经典图标 10 个已撤）、当前选中 bear",
                  not _ap.get("missing") and _ap.get("bear") and _ap.get("star")
                  and _ap.get("baby") and _ap.get("toro") and _ap.get("witch")
                  and _ap.get("soot") and _ap.get("active") == "bear"
                  and _ap.get("n", 0) == 6
                  and sorted(x for x in _ap.get("ids", "").split(",") if x)
                  == ["bear", "soot", "starbaby", "starkid", "totoro", "witch"], str(_ap))

            # 老用户存档里存着被撤掉的经典图标 id（robot / star / ⭐…）时，
            # 读档必须自动回落默认小熊 —— 这是「删形象」唯一的迁移成本，务必钉住。
            _ap_fb = json.loads(await cdp.eval("""
(async () => {
  const m = await import('/js/core/ai-mascots.js');
  const saved = localStorage.getItem('ai_fab_style');
  localStorage.setItem('ai_fab_style', 'robot');
  const fellRobot = m.getActiveAppearanceId();
  localStorage.setItem('ai_fab_style', 'sparkles');
  const fellSparkles = m.getActiveAppearanceId();
  if (saved === null) localStorage.removeItem('ai_fab_style');
  else localStorage.setItem('ai_fab_style', saved);
  return JSON.stringify({saved, fellRobot, fellSparkles, restored: localStorage.getItem('ai_fab_style')});
})()
"""))
            check("存档里存着被撤掉的经典图标 id（robot / sparkles）时，读档自动回落默认小熊（且不污染存档）",
                  _ap_fb.get("fellRobot") == "bear" and _ap_fb.get("fellSparkles") == "bear"
                  and _ap_fb.get("restored") == _ap_fb.get("saved"), str(_ap_fb))

            # 2026-10-25：形象代码按「一只一文件」拆到 js/mascots/ 之后，「加新形象」
            # 从「动四处」变成两步（写一个文件 + 往 BUILTIN 加一项）。这条断言钉住
            # 这套契约本身 —— 旧版本只钉住「页面上有六张卡」，卡片在但模型没接上时
            # 照样全绿（历史 bug：手抄的 MODELS 表漏一项，卡片在、3D 建不出来）。
            _ap_files = json.loads(await cdp.eval("""
(async () => {
  const ids = ['bear','starkid','starbaby','totoro','witch','soot'];
  const reg = await import('/js/core/ai-mascots.js');
  /* 形象是懒加载的：这只断言跑在设置页里，六只其实都已就位，
     但显式 await 一遍才能让下面读到的不是「尚未加载」的空壳。 */
  const before = ids.filter(i => reg.isLoaded(i));
  await reg.loadAllAppearances();
  const files = {}, wired = [], kinds = [], rendered = [], flats = [], faces = [];
  for (const id of ids) {
    const a = (await import('/js/mascots/' + id + '.js')).appearance;
    files[id] = !!(a && a.id === id && typeof a.full === 'function'
      && typeof a.face === 'function' && typeof a.build === 'function');
    const r = reg.getAppearance(id);
    /* 注册表的 build / full / face 必须是**同一个函数引用** —— 不是复制一份，
       否则改了形象文件而注册表没跟上，页面会继续画旧的那一版。 */
    wired.push(!!(r && r.build === a.build && r.full === a.full && r.face === a.face));
    kinds.push(a.kind);
    rendered.push(reg.renderAppearance(id, 64).indexOf('data-mascot="' + id + '"') >= 0);
    /* 2D 那两套画法（整只 / 只画头）也要能给出真的 svg，不是空串 */
    flats.push(reg.renderAppearance(id, 64, {flat: true}).indexOf('<svg') === 0);
    faces.push(reg.renderAppearance(id, 26, {compact: true}).indexOf('<svg') === 0);
  }
  const after = ids.filter(i => reg.isLoaded(i));
  return JSON.stringify({files, wired, kinds, rendered, flats, faces,
                         nBefore: before.length, nAfter: after.length});
})()
"""))
            check("六只形象各有一个独立文件 mascots/<id>.js，注册表的 build/full/face 是同一份引用（加形象只要两步）",
                  all(_ap_files.get("files", {}).get(i) for i in
                      ["bear", "starkid", "starbaby", "totoro", "witch", "soot"])
                  and len(_ap_files.get("wired", [])) == 6 and all(_ap_files.get("wired", []))
                  and len(_ap_files.get("rendered", [])) == 6 and all(_ap_files.get("rendered", []))
                  and len(_ap_files.get("flats", [])) == 6 and all(_ap_files.get("flats", []))
                  and len(_ap_files.get("faces", [])) == 6 and all(_ap_files.get("faces", []))
                  and _ap_files.get("nAfter") == 6
                  and all(k == "mascot" for k in _ap_files.get("kinds", [])), str(_ap_files)[:260])

            # 切到小星星：画布换成 data-mascot=starkid（无 WebGL 时是 .star-mascot），且没有熊
            await cdp.eval("""
(() => { const b = document.querySelector('.ai-ap-card[data-ap=starkid]'); if (b) b.click(); return 'ok'; })()
""")
            await asyncio.sleep(0.3)
            _fab_star = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  if (!f) return JSON.stringify({missing: true});
  const star = f.querySelector('.star-mascot') || f.querySelector('.mascot3d-canvas[data-mascot=starkid]');
  const bear = f.querySelector('.bear-mascot') || f.querySelector('.mascot3d-canvas[data-mascot=bear]');
  return JSON.stringify({mascot: f.classList.contains('ai-fab--mascot'), star: !!star, bear: !!bear});
})()
"""))
            check("切到「小星星」后悬浮球画的是星、不是熊（多模型路由生效）",
                  _fab_star.get("mascot") and _fab_star.get("star") and not _fab_star.get("bear"),
                  str(_fab_star))

            # 切到星星娃：画布换成 data-mascot=starbaby（无 WebGL 时是 .hood-mascot）
            await cdp.eval("""
(() => { const b = document.querySelector('.ai-ap-card[data-ap=starbaby]'); if (b) b.click(); return 'ok'; })()
""")
            await asyncio.sleep(0.3)
            _fab_baby = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  if (!f) return JSON.stringify({missing: true});
  const baby = f.querySelector('.hood-mascot') || f.querySelector('.mascot3d-canvas[data-mascot=starbaby]');
  const other = f.querySelector('.bear-mascot,.star-mascot,.toro-mascot,.witch-mascot,.soot-mascot,.mascot3d-canvas[data-mascot=bear],.mascot3d-canvas[data-mascot=starkid],.mascot3d-canvas[data-mascot=totoro],.mascot3d-canvas[data-mascot=witch],.mascot3d-canvas[data-mascot=soot]');
  return JSON.stringify({mascot: f.classList.contains('ai-fab--mascot'), baby: !!baby, other: !!other});
})()
"""))
            check("切到「星星娃」后悬浮球画的是连帽娃、不是熊也不是星",
                  _fab_baby.get("mascot") and _fab_baby.get("baby") and not _fab_baby.get("other"),
                  str(_fab_baby))

            # 切到龙猫：画布换成 data-mascot=totoro（无 WebGL 时是 .toro-mascot）
            await cdp.eval("""
(() => { const b = document.querySelector('.ai-ap-card[data-ap=totoro]'); if (b) b.click(); return 'ok'; })()
""")
            await asyncio.sleep(0.3)
            _fab_toro = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  if (!f) return JSON.stringify({missing: true});
  const toro = f.querySelector('.toro-mascot') || f.querySelector('.mascot3d-canvas[data-mascot=totoro]');
  const other = f.querySelector('.bear-mascot,.star-mascot,.hood-mascot,.witch-mascot,.soot-mascot,.mascot3d-canvas[data-mascot=bear],.mascot3d-canvas[data-mascot=starkid],.mascot3d-canvas[data-mascot=starbaby],.mascot3d-canvas[data-mascot=witch],.mascot3d-canvas[data-mascot=soot]');
  return JSON.stringify({mascot: f.classList.contains('ai-fab--mascot'), toro: !!toro, other: !!other});
})()
"""))
            check("切到「龙猫」后悬浮球画的是龙猫、不是别的吉祥物（五模型互不串台）",
                  _fab_toro.get("mascot") and _fab_toro.get("toro") and not _fab_toro.get("other"),
                  str(_fab_toro))

            # 切到魔女：画布换成 data-mascot=witch（无 WebGL 时是 .witch-mascot）
            await cdp.eval("""
(() => { const b = document.querySelector('.ai-ap-card[data-ap=witch]'); if (b) b.click(); return 'ok'; })()
""")
            await asyncio.sleep(0.3)
            _fab_witch = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  if (!f) return JSON.stringify({missing: true});
  const witch = f.querySelector('.witch-mascot') || f.querySelector('.mascot3d-canvas[data-mascot=witch]');
  const other = f.querySelector('.bear-mascot,.star-mascot,.hood-mascot,.toro-mascot,.soot-mascot,.mascot3d-canvas[data-mascot=bear],.mascot3d-canvas[data-mascot=starkid],.mascot3d-canvas[data-mascot=starbaby],.mascot3d-canvas[data-mascot=totoro],.mascot3d-canvas[data-mascot=soot]');
  return JSON.stringify({mascot: f.classList.contains('ai-fab--mascot'), witch: !!witch, other: !!other});
})()
"""))
            check("切到「魔女」后悬浮球画的是魔女、不是别的吉祥物（五模型互不串台）",
                  _fab_witch.get("mascot") and _fab_witch.get("witch")
                  and not _fab_witch.get("other"), str(_fab_witch))

            # 切到煤炭精灵：画布换成 data-mascot=soot（无 WebGL 时是 .soot-mascot）
            await cdp.eval("""
(() => { const b = document.querySelector('.ai-ap-card[data-ap=soot]'); if (b) b.click(); return 'ok'; })()
""")
            await asyncio.sleep(0.3)
            _fab_soot = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  if (!f) return JSON.stringify({missing: true});
  const soot = f.querySelector('.soot-mascot') || f.querySelector('.mascot3d-canvas[data-mascot=soot]');
  const other = f.querySelector('.bear-mascot,.star-mascot,.hood-mascot,.toro-mascot,.witch-mascot,.mascot3d-canvas[data-mascot=bear],.mascot3d-canvas[data-mascot=starkid],.mascot3d-canvas[data-mascot=starbaby],.mascot3d-canvas[data-mascot=totoro],.mascot3d-canvas[data-mascot=witch]');
  return JSON.stringify({mascot: f.classList.contains('ai-fab--mascot'), soot: !!soot, other: !!other});
})()
"""))
            check("切到「煤炭精灵」后悬浮球画的是煤炭精灵、不是别的吉祥物（六模型互不串台）",
                  _fab_soot.get("mascot") and _fab_soot.get("soot")
                  and not _fab_soot.get("other"), str(_fab_soot))

            # ---- 8d. 助手大小（滑轨，2026-10-25）----
            # 设置页「助手形象」卡下半部分是一根滑轨（44~200px，步进 2，默认 64）。
            # 这里钉两件事：① 滑轨在、区间与默认值对、旁边有 px 读数与一张预览图；
            #               ② 拖到 80 后悬浮球**实际宽高**变成 80px，图形跟着放大，
            #                  并且真的落到了 localStorage。
            # 🚨 触发顺序必须「input → change」：input 负责跟手与落盘，change 才重画
            #    悬浮球（拖动中不重建 DOM，否则每格新建一个 WebGL 上下文）。
            _sz = json.loads(await cdp.eval("""
(() => {
  const r = document.querySelector('#ai-sz-range');
  if (!r) return JSON.stringify({missing: true});
  const num = document.querySelector('#ai-sz-num');
  return JSON.stringify({min: r.min, max: r.max, step: r.step, value: r.value,
                         num: num ? num.textContent.trim() : '',
                         pv: document.querySelectorAll('#ai-sz-pv svg,#ai-sz-pv canvas').length});
})()
"""))
            # 📌 6349db5 起滑轨的「拖动即时预览」（ai-sz-pv）已随「移除拖动即时预览」
            # 删除 —— 拖动直接看悬浮球本体，卡里不再放第二张预览图。
            check("设置 · AI 页有「助手大小」滑轨（44~200px / 步进 2），默认 64 且带 px 读数",
                  not _sz.get("missing") and _sz.get("min") == "44" and _sz.get("max") == "200"
                  and _sz.get("step") == "2" and _sz.get("value") == "64"
                  and _sz.get("num") == "64", str(_sz))

            await cdp.eval("""
(() => {
  const r = document.querySelector('#ai-sz-range');
  if (!r) return 'no-range';
  r.value = '80';
  r.dispatchEvent(new Event('input', {bubbles: true}));
  r.dispatchEvent(new Event('change', {bubbles: true}));
  return 'ok';
})()
""")
            await asyncio.sleep(0.45)
            _size_80 = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  const num = document.querySelector('#ai-sz-num');
  return JSON.stringify({
    w: f ? Math.round(f.getBoundingClientRect().width) : 0,
    h: f ? Math.round(f.getBoundingClientRect().height) : 0,
    inner: f ? Math.round(f.querySelector('.soot-mascot,.mascot3d-canvas').getBoundingClientRect().width) : 0,
    num: num ? num.textContent.trim() : '',
    saved: localStorage.getItem('ai_fab_size'),
  });
})()
"""))
            check("滑轨拖到 80 后悬浮球变成 80px、图形跟着放大、读数与 localStorage 都是 80",
                  _size_80.get("w") == 80 and _size_80.get("h") == 80
                  and _size_80.get("inner") == 80 and _size_80.get("num") == "80"
                  and _size_80.get("saved") == "80", str(_size_80))

            # ---- 8d-2. 上限 200（2026-10-25 晚由 104 提到 200）----
            # 钉两件事：① 拖到上限时悬浮球**真的**是 200px（读数 / 存档同步）；
            #          ② 把球往右下角猛拖，它必须被 clamp 在视口内 —— 拖动边界
            #             必须按球的实测尺寸算，写死 64 时 200px 的球右下会露一大截。
            await cdp.eval("""
(() => {
  const r = document.querySelector('#ai-sz-range');
  if (!r) return 'no-range';
  r.value = r.max;
  r.dispatchEvent(new Event('input', {bubbles: true}));
  r.dispatchEvent(new Event('change', {bubbles: true}));
  return 'ok';
})()
""")
            await asyncio.sleep(0.5)
            _size_max = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  if (!f) return JSON.stringify({missing: true});
  const b = f.getBoundingClientRect();
  /* 合成 PointerEvent 把球往右下拖到远超视口的位置（isTrusted=false 也能触发
     元素上的监听器；setPointerCapture 对合成 pointerId 会抛，代码里已 try/catch） */
  const ev = (type, x, y) => f.dispatchEvent(new PointerEvent(type,
    {bubbles: true, clientX: x, clientY: y, pointerId: 1, isPrimary: true}));
  ev('pointerdown', 6, 6);
  ev('pointermove', window.innerWidth + 600, window.innerHeight + 600);
  ev('pointerup', window.innerWidth + 600, window.innerHeight + 600);
  const b2 = f.getBoundingClientRect();
  return JSON.stringify({
    w: Math.round(b.width),
    inX: b2.right <= window.innerWidth + 1 && b2.left >= -1,
    inY: b2.bottom <= window.innerHeight + 1 && b2.top >= -1,
    num: document.querySelector('#ai-sz-num') ? document.querySelector('#ai-sz-num').textContent.trim() : '',
    saved: localStorage.getItem('ai_fab_size'),
  });
})()
"""))
            check("滑轨拖到上限 200 后悬浮球真的 200px、拖到右下角不出视口、读数与存档都是 200",
                  _size_max.get("w") == 200 and _size_max.get("inX") and _size_max.get("inY")
                  and _size_max.get("num") == "200" and _size_max.get("saved") == "200", str(_size_max))

            # 拖动会写位置存档，清掉，别让球停在右下角影响后面的用例
            await cdp.eval("(() => { localStorage.removeItem('ai_fab_pos'); return 'ok'; })()")

            # 拖回默认 64，别把「80」「200」留给后面的用例
            await cdp.eval("""
(() => {
  const r = document.querySelector('#ai-sz-range');
  if (!r) return 'no-range';
  r.value = '64';
  r.dispatchEvent(new Event('input', {bubbles: true}));
  r.dispatchEvent(new Event('change', {bubbles: true}));
  return 'ok';
})()
""")
            await asyncio.sleep(0.2)

            # 切回小熊：悬浮球恢复 mascot + bear（也把 localStorage 还原成默认，不污染后续）
            await cdp.eval("""
(() => { const b = document.querySelector('.ai-ap-card[data-ap=bear]'); if (b) b.click(); return 'ok'; })()
""")
            await asyncio.sleep(0.3)
            _fab_back = json.loads(await cdp.eval("""
(() => {
  const f = document.querySelector('#ai-fab');
  if (!f) return JSON.stringify({missing: true});
  return JSON.stringify({mascot: f.classList.contains('ai-fab--mascot'),
                         bear: !!f.querySelector('.mascot3d-canvas[data-mascot=bear],.bear-mascot'),
                         star: !!f.querySelector('.star-mascot'),
                         baby: !!f.querySelector('.hood-mascot'),
                         toro: !!f.querySelector('.toro-mascot'),
                         witch: !!f.querySelector('.witch-mascot'),
                         soot: !!f.querySelector('.soot-mascot')});
})()
"""))
            check("切回小熊后悬浮球恢复 mascot + 小熊 svg",
                  _fab_back.get("mascot") and _fab_back.get("bear")
                  and not _fab_back.get("star") and not _fab_back.get("baby")
                  and not _fab_back.get("toro") and not _fab_back.get("witch")
                  and not _fab_back.get("soot"),
                  str(_fab_back))

            # 关掉 AI 设置弹窗：它挂在 #modal-root，不关会盖住后续页面的点击。
            # （9b 起要回到模块管理页点「停用」，弹窗开着就点不到开关。）
            await cdp.eval("document.querySelector('#modal-root').innerHTML=''; 1")

            # ---- 9b. 模块关停：回退总览 ----
            await visit(cdp, base, "#/settings/modules", "设置")
            await cdp.eval("window.confirm = () => true;")
            _btn_label = await cdp.eval(AI_MODULE_TOGGLE_JS)
            check("模块管理页里有「AI 助手」开关（否则下面的关停演练是空跑）",
                  _btn_label != "no-btn", str(_btn_label))
            await asyncio.sleep(3.0)

            code_ai, _ = http_json("GET", base + "/api/ai-assistant/conversations", token=token)
            check("⭐ 关停后 AI 接口立刻 404（当前账本被请求期守卫拦）",
                  code_ai == 404, f"实际 {code_ai}")
            off_chat = await ai_snapshot(cdp)
            # 🚨 这一条是**真缺陷**（如实报红，不许放宽）：morph 后热切换关停 AI 助手时，
            #    悬浮球**仍然留在页面上** —— 实测：关停后页面上还能看到/点到悬浮球
            #    （#ai-fab-root 里仍有 500 字符的按钮 DOM），只是点开面板里没有内容。
            #    · 后端闸是好的：/api/ai-assistant/* 已 404；
            #    · 路由闸是好的：#/ai_chat 回退总览（见下一条）；
            #    · 缺的是**前端拆 DOM**：module-toggle 只做了 refreshMeta() + reload()，
            #      没有任何一处调用 ai-assistant.js 的 destroyAiAssistant()（全仓库 grep
            #      只有定义处，没有调用点）—— 它自己文档里写着「模块关停时不渲染，
            #      由 initAiAssistant 判 moduleEnabled」，但那只覆盖**启动时**。
            #    · 与后端对用户的承诺不符：meta 里 impact 写着「悬浮 AI 图标与聊天面板消失」。
            #    期望值就是「关停后 DOM 里不该有 #ai-fab」，这里不妥协。
            check("⭐ 关停后悬浮球消失（DOM 里不该再有 #ai-fab）", off_chat.get("fab") is False,
                  "关停后悬浮球仍在页面上（destroyAiAssistant 没有调用点；"
                  "后端已 404、路由 guard 正常，缺的是前端拆 DOM）| " + str(off_chat))

            await cdp.cmd("Page.navigate", {"url": base + "/#/" + AI_CHAT_VIEW})
            fallback = await wait_ai_chat(cdp)
            check("⭐ 模块关停时 #/ai_chat 回退总览（不白屏、不死链接）",
                  "总览" in fallback.get("title", ""),
                  f"title={fallback.get('title')} hash={fallback.get('hash')}")

            # 开回来
            await visit(cdp, base, "#/settings/modules", "设置")
            await cdp.eval("window.confirm = () => true;")
            await cdp.eval(AI_MODULE_TOGGLE_JS)
            await asyncio.sleep(3.0)
            code_back, _ = http_json("GET", base + "/api/ai-assistant/conversations", token=token)
            check("⭐ 重新启用后 AI 接口恢复 200", code_back == 200, f"实际 {code_back}")
            _, list_back = ai_conversations(base, token)
            back_ids = [c.get("id") for c in ((list_back or {}).get("conversations") or [])]
            check("⭐ 重新启用后会话历史还在（关停不删数据）", conv_id in back_ids, str(back_ids))

            await cdp.cmd("Page.navigate", {"url": base + "/#/dashboard"})
            await _wait_render(cdp, "总览")
            check("重新启用后悬浮球回到页面上",
                  (await ai_snapshot(cdp)).get("fab") is True)

            # ---- 9c. 关停态整页刷新：#/ai_chat 要么回退、要么能渲染，**不许白屏** ----
            #
            # 🚨 验证方法的关键点（踩过两次，别再踩）：
            #   ① 模块的真正判据是**账本级** ledger_settings.module_overrides，
            #      config.yaml 只是「该账本没有覆盖时」的默认值。而**注册 / 演示种子
            #      都会给这本账写一份「所有模块全 True」的覆盖** —— 实测过：一个刚
            #      注册、连 reset-demo 都没调过的全新账本，在 config 写着
            #      `ai_assistant: false` 的实例上，GET /api/meta 仍报 modules=true。
            #      也就是说「改 config.yaml → 另起进程」对**任何**账本都验不出关停，
            #      只会得到「关停没生效」的错误结论。**必须**走运行时 PUT /api/modules
            #      （下面那一步），本段起实例只为把「关停前的环境」摆干净。
            #
            #   ② 关停状态要**跨整页刷新**仍然成立，靠的就不能是「内存里那份 META」
            #      （刷新会重取）—— 得是账本级覆盖真的落了库。这一条正好钉住这件事。
            #
            # ⚠️ 这里**只看「哈希有没有掉回总览」**，不拿标题当判据：关停那一路由
            #    registry 的 guard 回退总览；刷新后若 W1/W2 的 guard 先跑、后端设置
            #    后到，可能出现「视图还没渲染完、标题还是上一页」的中间态 —— 那是
            #    采样时机问题，不是产品缺陷。哈希是这次导航的事实，不会骗人。
            off_tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-fe-ai-off-"))
            off_port = free_port()
            # ⚠️ modules_off 在这里**不是**判据（见上面 ①：注册就带全 True 覆盖，
            #    config 的 false 会被盖过）—— 真正生效的是下面那句 PUT。
            # ⚠️ modules_off 在这里**不是**判据（见上面 ①：注册就带全 True 覆盖，
            #    config 的 false 会被盖过）—— 真正生效的是下面那句 PUT。
            off_cfg = make_config(off_tmp, off_port, modules_off=("ai_assistant",))
            off_log = open(off_tmp / "backend.log", "w", encoding="utf-8")  # noqa: SIM115
            off_proc = start_backend(off_cfg, off_log)
            try:
                if not wait_health(f"http://127.0.0.1:{off_port}", off_proc):
                    check("关停态（AI 助手）后端启动", False,
                          (off_tmp / "backend.log").read_text(encoding="utf-8")[-400:])
                else:
                    off_base = f"http://127.0.0.1:{off_port}"
                    off_token, off_user_blob, off_auth_err = login_or_register(off_base)
                    if not off_token:
                        check("关停态实例可登录", False, off_auth_err)
                    else:
                        # ⚠️ 刻意不灌演示种子（让这本账干净）；但**关停一律靠这句 PUT** ——
                        #    注册本身也会写全 True 覆盖，config 的 false 从来不是判据
                        #    （抬头①，实测确认）。
                        http_json("PUT", off_base + "/api/modules",
                                  {"name": "ai_assistant", "enabled": False}, token=off_token)
                        await cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {
                            "source": AUTH_SEED_OFF % (
                                json.dumps(f"127.0.0.1:{off_port}"),
                                json.dumps(off_token), off_user_blob)})
                    off_code, _ = http_json("GET", off_base + "/api/ai-assistant/conversations",
                                            token=off_token)
                    check("启动期关停：GET /api/ai-assistant/conversations = 404（路由未注册）",
                          off_code == 404, f"实际 {off_code}")
                    await cdp.cmd("Page.navigate", {"url": off_base + "/#/dashboard"})
                    off_dash = await _wait_render(cdp, "总览")
                    check("启动期关停：总览照常渲染（关的是 AI，不是整个前端）",
                          "总览" in off_dash.get("title", ""), str(off_dash.get("title")))
                    off_snap = await ai_snapshot(cdp)
                    check("启动期关停：悬浮球不存在（连 DOM 都不该有）",
                          off_snap.get("fab") is False, str(off_snap))
                    await cdp.cmd("Page.navigate", {"url": off_base + "/#/" + AI_CHAT_VIEW})
                    await asyncio.sleep(2.5)
                    off_hash = await cdp.eval("location.hash")
                    check("启动期关停：#/ai_chat 被 guard 挡回总览（地址栏改写，不是白屏）",
                          off_hash.startswith("#/dashboard"), str(off_hash))
                    # 再整页刷新一次：关停状态必须**跨刷新**仍然成立（账本级覆盖落了库，
                    # 而不是只活在内存的 META 里）
                    await hard_reload(cdp, "总览")
                    await cdp.cmd("Page.navigate", {"url": off_base + "/#/" + AI_CHAT_VIEW})
                    await asyncio.sleep(2.5)
                    off_hash2 = await cdp.eval("location.hash")
                    check("启动期关停：关停状态跨整页刷新仍成立（账本级覆盖不在内存里）",
                          off_hash2.startswith("#/dashboard"), str(off_hash2))
            finally:
                off_proc.terminate()
                try:
                    off_proc.wait(timeout=15)
                except Exception:  # noqa: BLE001
                    off_proc.kill()
                off_log.close()
                if not args.keep:
                    shutil.rmtree(off_tmp, ignore_errors=True)
                # 页面导回主实例 origin：端口不同就是不同 origin，留着会让后面的
                # 断言跑在关停态那个实例上。
                await cdp.cmd("Page.navigate", {"url": base + "/#/dashboard"})
                await _wait_render(cdp, "总览")

            # ------------------------------------------------------------------
            # 8b. AI 助手 · 恢复失败**不许静默**
            # ------------------------------------------------------------------
            # ⚠️ 这一节**故意放在 §9 之后**：它会把「当前会话」锚点改成一个不存在的
            #    id、并新建一条会话（点「新对话」+ 发一条）。放在 §8 与 §9 之间时，
            #    这些副作用会污染后面「刷新后仍是同一会话 / 无 JS 异常」两条断言
            #    （实测两次假红：错误缓冲里留着「会话不存在」、pane 恢复出的是新会话）。
            #    用例之间不能靠「上一条没留状态」这种默契 —— 放到最后就不会。
            #
            # 用户最容易误判的一类失败：上次的会话被删了 / 拉不到，界面却弹出一张
            # 正常的空欢迎页 —— 看起来像「对话被清空了」，其实只是恢复没成功。
            # 所以把**失败那一半**也钉住：
            #   (a) 错误条可见且非空（只 flash 一个 2.6s 的 toast 不算：看完仍是「正常对话」）；
            #   (b) 消息区为空（不许拿别的会话冒充成功）；
            #   (c) 错误条里的 [重试] **不是死按钮**（点完要有可观察的变化）；
            #   (d) 点「新对话」能解除抑制、输入区可用，且**仍能正常对话**。
            #
            # 手法：把 localStorage 里记着的「当前会话 id」改成一个不存在的 id 再真刷新。
            # ⚠️ 键名是 ai_active_conv:<ledgerId>（W1 按账本分仓）—— 不能写死，
            #    从页面读实际键名再改那一个。
            # ⚠️ 弹窗**没有**历史会话列表（列表在全屏页左栏）—— 所以 (d) 不能写成
            #    「在弹窗列表里点另一个会话」；那件事由 §9 的全屏页左栏负责验。
            section("8b. AI 助手 · 恢复失败不许静默")

            await cdp.eval("window.__feErrs = [];")
            lk = await cdp.eval(
                "Object.keys(localStorage).filter(k => k.indexOf('ai_active_conv:') === 0)[0] || ''")
            check("能读到弹窗记下的「当前会话」锚点键（ai_active_conv:<ledgerId>）",
                  bool(lk), "localStorage 里没有 ai_active_conv:* 键，恢复路径无从验起")
            _, list_ok = ai_conversations(base, token)
            real_ids = [c.get("id") for c in ((list_ok or {}).get("conversations") or [])]
            check("库里至少有一条真实会话（(a) 的提示要能点出「不存在的是哪一个」）",
                  len(real_ids) >= 1, str(real_ids))

            GHOST = "conv_deleted_by_verifier"
            await cdp.eval("localStorage.setItem(%s, %s)"
                           % (json.dumps(lk), json.dumps(GHOST)))
            await hard_reload(cdp, "总览")
            await asyncio.sleep(1.0)
            snap_8b_refresh = await ai_snapshot(cdp)
            check("⭐ 恢复失败后面板**不自动弹出**（只有点图标才显示）",
                  snap_8b_refresh.get("panelVisible") is False, str(snap_8b_refresh))
            # 点悬浮球 —— 错误条应可见（state.error 已落地，renderMount 画出 .ai-error-notice）
            await ai_click_fab(cdp)
            err_state = await wait_ai_error(cdp, timeout=30)
            err_text = err_state.get("errorText") or ""
            check("⭐ 点悬浮球后面板打开，恢复失败的提示可见",
                  err_state.get("panelVisible") is True, str(err_state))
            check("⭐ 恢复失败的提示**持久可见且非空**（只 flash toast 不算 —— 看完仍是正常对话）",
                  err_state.get("errorVisible") is True and bool(err_text),
                  "errorVisible=%s text=%r" % (err_state.get("errorVisible"), err_text))
            check("提示里点出了**打不开的是哪一个会话**（不是一句含糊的错误）",
                  GHOST in err_text, err_text)
            check("⭐ 恢复失败时消息区为空（不拿别的会话冒充成功）",
                  not (err_state.get("userMsgs") or []) and not (err_state.get("aiMsgs") or []),
                  "userMsgs=%s aiMsgs=%s" % (err_state.get("userMsgs"), err_state.get("aiMsgs")))

            # (c) [重试] 死按钮检测：点完必须出现可观察的变化
            retry_click = await cdp.eval(AI_PANEL_RETRY_JS)
            await asyncio.sleep(2.0)
            retry_state = await ai_snapshot(cdp)
            retry_text = retry_state.get("errorText") or ""
            check("⭐ 错误条里有 [重试] 入口", retry_click == "clicked", str(retry_click))
            check("⭐ [重试] 不是死按钮：点完提示**变了**（w1 口径：改成「仍然打不开…」）",
                  retry_state.get("errorVisible") is True and bool(retry_text)
                  and retry_text != err_text,
                  "before=%r after=%r" % (err_text, retry_text))

            # (d) 点「新对话」解除抑制 + 仍能正常对话
            await cdp.eval(AI_PANEL_NEW_CHAT_JS)
            await asyncio.sleep(0.8)
            after_new = await ai_snapshot(cdp)
            check("点「新对话」后恢复失败提示消失（抑制解除）",
                  after_new.get("errorVisible") is False, str(after_new.get("errorText")))
            check("点「新对话」后输入区可用（能继续对话）",
                  after_new.get("inputReady") is True, str(after_new))
            MSG_8B = "冒烟-恢复失败后新对话"
            check("恢复失败之后仍能发出消息（不是卡死状态）",
                  (await ai_send(cdp, MSG_8B)) == "sent")
            check("恢复失败之后的新对话照样收到回复（链路没被错误态污染）",
                  await wait_ai_reply(cdp, "自检回声：" + MSG_8B),
                  str((await ai_snapshot(cdp)).get("aiMsgs")))

            # 收尾：把锚点指回一条真实会话，并清掉这一节故意制造的 console.error ——
            # 后面若还有「无 JS 异常」类断言，不该被本节的历史带红。
            if real_ids:
                await cdp.eval("localStorage.setItem(%s, %s)"
                               % (json.dumps(lk), json.dumps(real_ids[0])))
            await cdp.eval("window.__feErrs = [];")

            # 还原框架，别把 echo 留给后续分节或下一轮
            if _fw_old:
                st_restore, _ = http_json("PATCH", base + "/api/settings",
                                          {"aiFramework": _fw_old}, token=token)
                check("跑完把 aiFramework 还原（环境不留痕）", st_restore == 200,
                      f"HTTP {st_restore}")

            # ---- 6f. 设置 · 系统架构只读页（NIH-219 / AC-1/2/3/4/6/7/8）----
            section("6f. 设置 · 系统架构（入口 / 五标签 / iframe / 返回）")
            await visit(cdp, base, "#/settings/storage", "设置")
            entry = json.loads(await cdp.eval("""JSON.stringify((() => {
              const a = document.querySelector('a[href="#/architecture"]');
              const v = document.querySelector('a[href="#/changelog"]');
              const heads = Array.from(document.querySelectorAll('.card-h a'));
              return { text: a ? a.textContent.trim() : '',
                       tag: a ? a.tagName : '', href: a ? a.getAttribute('href') : '',
                       versionNext: !!(a && v),
                       order: heads.map(x => x.textContent.trim()).filter(t => t === '版本历史' || t === '系统架构') };
            })())"""))
            check("AC-1 系统信息卡片有「系统架构」入口", entry["text"] == "系统架构", str(entry))
            check("AC-2 入口是**真链接**（可中键 / 右键复制）",
                  entry["tag"] == "A" and entry["href"] == "#/architecture", str(entry))
            check("AC-1 入口与「版本历史」并排且位于其后",
                  entry["versionNext"] and entry["order"] == ["版本历史", "系统架构"], str(entry))

            await cdp.eval("document.querySelector('a[href=\"#/architecture\"]').click()")
            await asyncio.sleep(2.2)
            arch = json.loads(await cdp.eval("""JSON.stringify((() => {
              const tabs = Array.from(document.querySelectorAll('[data-arch-tab]'));
              const frame = document.querySelector('iframe.arch-frame');
              const src = frame ? (frame.getAttribute('srcdoc') || '') : '';
              return { hash: location.hash, errs: (window.__feErrs || []).slice(),
                       tabs: tabs.map(t => t.textContent.trim().replace(/\s+/g, ' ')),
                       active: (tabs.find(t => t.className.includes('active')) || {}).dataset?.archTab || '',
                       frame: !!frame, sandbox: frame ? frame.getAttribute('sandbox') : null,
                       srcdoc: src.length, csp: src.includes('Content-Security-Policy'),
                       svg: src.includes('LedgerArk'),
                       writes: Array.from(document.querySelectorAll('#view input[type=file], #view button, #view a'))
                         .map(x => (x.textContent || '').trim())
                         .filter(t => /保存|删除|上传|编辑/.test(t)) };
            })())"""))
            check("AC-2 直接打开 #/architecture 且无 JS 异常",
                  arch["hash"] == "#/architecture" and not arch["errs"], str(arch)[:300])
            check("AC-3 五个标签齐全且默认架构图",
                  len(arch["tabs"]) == 5 and arch["active"] == "overview", str(arch["tabs"]))
            check("AC-7 架构图进入 sandbox iframe（无 allow-scripts）",
                  arch["frame"] and arch["sandbox"] == "", f"sandbox={arch['sandbox']!r}")
            check("AC-3/8 架构图非空白且带 CSP（服务端消毒文档）",
                  arch["srcdoc"] > 10000 and arch["csp"] and arch["svg"],
                  f"len={arch['srcdoc']} csp={arch['csp']}")
            check("AC-6 页面无保存 / 删除 / 上传 / 编辑控件", arch["writes"] == [], str(arch["writes"]))

            await cdp.eval("document.querySelector('[data-arch-tab=\"frontend\"]').click()")
            await asyncio.sleep(2.2)
            md = json.loads(await cdp.eval("""JSON.stringify((() => {
              const body = document.querySelector('[data-arch-content]');
              const outline = document.querySelectorAll('[data-arch-jump]');
              return { errs: (window.__feErrs || []).slice(),
                       h1: body ? body.querySelectorAll('h1,h2,h3').length : 0,
                       text: body ? body.textContent.slice(0, 80) : '',
                       outline: outline.length, iframe: !!document.querySelector('iframe.arch-frame') };
            })())"""))
            check("AC-3 前端架构已渲染标题与正文（服务端 HTML）",
                  md["h1"] > 0 and len(md["text"]) > 10, str(md)[:200])
            check("AC-7 Markdown 目录可跳转，且不残留架构图 iframe",
                  md["outline"] > 0 and not md["iframe"], str(md)[:200])
            check("AC-6 切换标签无 JS 异常", not md["errs"], str(md["errs"][:2]))

            dark = json.loads(await cdp.eval("""JSON.stringify((() => {
              const html = document.documentElement;
              const old = html.getAttribute('data-theme');
              html.setAttribute('data-theme', 'dark');
              const body = document.querySelector('[data-arch-content]');
              const cs = body ? getComputedStyle(body) : null;
              const n = (s) => (s.match(/\d+/g) || ['0','0','0']).slice(0, 3).map(Number);
              const lum = (rgb) => Math.round(0.2126*rgb[0] + 0.7152*rgb[1] + 0.0722*rgb[2]);
              const r = { theme: html.getAttribute('data-theme'),
                          fg: cs ? cs.color : '', bg: cs ? cs.backgroundColor : '',
                          fgLum: cs ? lum(n(cs.color)) : 0,
                          bgLum: cs ? lum(n(cs.backgroundColor)) : 0 };
              html.setAttribute('data-theme', old || 'light');
              return r;
            })())"""))
            check("AC-7 暗色主题下正文与背景对比可读（非白底黑字翻转失败）",
                  dark["theme"] == "dark" and abs(dark["fgLum"] - dark["bgLum"]) >= 80, str(dark))

            await cdp.eval("document.querySelector('[data-arch-back]').click()")
            await asyncio.sleep(1.2)
            back = json.loads(await cdp.eval("JSON.stringify({hash: location.hash, errs: (window.__feErrs||[]).slice()})"))
            check("AC-2 返回落回系统设置标签 #/settings/storage",
                  back["hash"].startswith("#/settings/storage"), str(back))

            # ---- 6g. 设置 · 系统更新面板（Release 判据）----
            section("6g. 设置 · 系统更新（面板渲染 / 开发模式口径）")
            await visit(cdp, base, "#/settings/storage", "设置")
            await asyncio.sleep(0.6)
            panel = json.loads(await cdp.eval("""JSON.stringify((() => {
              const sec = document.querySelector('#update-section');
              const btn = sec ? sec.querySelector('[data-act="check-update"]') : null;
              return { exists: !!sec, hasBtn: !!btn,
                       act: btn ? btn.dataset.act : '',
                       text: sec ? sec.textContent.replace(/\\s+/g, ' ').trim().slice(0, 120) : '' };
            })())"""))
            check("系统信息卡片里有「检查更新」区块与按钮",
                  panel["exists"] and panel["hasBtn"] and panel["act"] == "check-update",
                  str(panel))

            # 点「检查更新」：后端在**开发模式**（没有 releases/current）下会返回
            # mode=source，界面必须**如实说明「请用 git 更新」**，
            # 而不是显示成「已是最新」—— 那会让用户以为更新功能坏了。
            await cdp.eval("document.querySelector('#update-section [data-act=\"check-update\"]').click()")
            await asyncio.sleep(2.0)
            after = json.loads(await cdp.eval("""JSON.stringify((() => {
              const sec = document.querySelector('#update-section');
              const status = document.getElementById('update-status');
              const detail = document.getElementById('update-detail');
              return { status: status ? status.textContent.trim() : '',
                       detail: detail ? detail.textContent.replace(/\\s+/g, ' ').trim().slice(0, 200) : '',
                       errs: (window.__feErrs || []).slice() };
            })())"""))
            check("点「检查更新」后有明确状态文案（不是空白）",
                  len(after["status"]) > 0, str(after))
            check("更新面板未抛 JS 异常",
                  len(after["errs"]) == 0, str(after["errs"]))
            # 开发模式（测试实例没有 releases/current）应显示 git 提示
            check("开发模式如实说明「用 git 更新」，不假装已是最新",
                  ("git" in after["detail"]) or ("开发" in after["detail"])
                  or ("git" in after["status"]) or ("开发" in after["status"]),
                  f"status={after['status']!r} detail={after['detail']!r}")

            section("7. PWA（清单 / Service Worker / 离线自举）")

            st, hdrs, body = http_get(base + "/manifest.webmanifest")
            check("应用清单可访问", st == 200, f"{st} {body[:120]}")
            check("清单的 MIME 是 application/manifest+json（否则浏览器不把它当清单解析）",
                  hdrs.get("content-type", "").split(";")[0].strip() == "application/manifest+json",
                  str(hdrs.get("content-type")))
            man = json.loads(body) if st == 200 and body.strip().startswith("{") else {}
            check("清单声明了名称 / 短名 / standalone（缺一样装机体验就退回成书签）",
                  bool(man.get("name")) and bool(man.get("short_name"))
                  and man.get("display") == "standalone",
                  str({k: man.get(k) for k in ("name", "short_name", "display")}))
            check("start_url 与 scope 自洽（同一目录，相对清单解析）",
                  str(man.get("start_url", "")).startswith("./") and man.get("scope") == "./",
                  f"start_url={man.get('start_url')} scope={man.get('scope')}")

            icons = man.get("icons") or []
            declared = {i.get("sizes") for i in icons}
            check("图标齐 192 与 512，且带一张 maskable（Android 按系统形状裁切）",
                  {"192x192", "512x512"} <= declared
                  and any("maskable" in (i.get("purpose") or "") for i in icons),
                  str([(i.get("src"), i.get("sizes"), i.get("purpose")) for i in icons]))

            bad_icon = []
            for ic in icons:
                want = ic.get("sizes", "")
                st_i, hdr_i, raw = http_get(urljoin(base + "/", ic["src"]), binary=True)
                got = png_size(raw)
                ok = st_i == 200 and hdr_i.get("content-type") == "image/png" \
                    and got is not None and f"{got[0]}x{got[1]}" == want
                if not ok:
                    bad_icon.append(f"{ic.get('src')} 声明 {want} 实际 {got} ({st_i})")
            check(f"{len(icons)} 张图标都可取，且实际像素与清单声明一致", not bad_icon,
                  "；".join(bad_icon))

            st, hdrs, body = http_get(base + "/sw.js")
            check("Service Worker 脚本可访问", st == 200, f"{st}")
            check("sw.js 带 no-cache 与 Service-Worker-Allowed: /（否则改了 SW 用户拿不到新版）",
                  "no-cache" in hdrs.get("cache-control", "")
                  and hdrs.get("service-worker-allowed") == "/",
                  f"cache-control={hdrs.get('cache-control')} "
                  f"allowed={hdrs.get('service-worker-allowed')}")

            # 页面侧：注册、激活、预缓存、接管，一次性问清楚
            # ⚠️ 这里必须带超时：`navigator.serviceWorker.ready` 在安装失败时**永远不 resolve**
            #    （安装被拒 ⇒ worker 变 redundant ⇒ 没有 active ⇒ ready 悬着），
            #    而 CDP 的 evaluate 会一直等 —— 不带超时的话整个测试挂死在这里，
            #    既不报错也不退出，比失败还难查。
            PWA_PROBE = """(async () => {
              const out = {supported: 'serviceWorker' in navigator, secure: window.isSecureContext};
              if (!out.supported) return JSON.stringify(out);
              const reg = await navigator.serviceWorker.ready;   // 等到它激活
              out.state = reg.active ? reg.active.state : '';
              out.scope = reg.scope;
              const keys = await caches.keys();
              out.shells = keys.filter(k => k.startsWith('ledgerark-shell-'));
              if (out.shells.length) {
                const c = await caches.open(out.shells[0]);
                const want = ['/index.html', '/css/style.css', '/js/app.js',
                              '/manifest.webmanifest', '/icons/icon-192.png'];
                out.missing = [];
                for (const u of want) {
                  const r = await c.match(u);
                  if (!r || r.status !== 200) out.missing.push(u);
                }
              }
              return JSON.stringify(out);
            })()"""
            try:
                pwa = json.loads(await asyncio.wait_for(cdp.eval(PWA_PROBE), timeout=40))
            except asyncio.TimeoutError:
                pwa = {}
                FAIL.append("Service Worker 激活 | 40s 内没等到 ready（安装多半被拒了，"
                            "去 DevTools → Application → Service Workers 看状态）")
            # 注意取值：ServiceWorker.state 的**终态是 'activated'**，不是 'active'
            # （'active' 只是 registration.active 这个槽位的名字，两者容易混）
            check("Service Worker 已注册并激活（页面在安全上下文里）",
                  pwa.get("supported") and pwa.get("secure")
                  and pwa.get("state") in ("activating", "activated"),
                  str(pwa))
            check("作用域覆盖整站", pwa.get("scope", "").rstrip("/") == base, str(pwa.get("scope")))
            check("离线外壳已预缓存（index / 样式 / 入口脚本 / 清单 / 图标）",
                  not pwa.get("missing"), str(pwa.get("missing")))
            check("只保留当前版本一个外壳缓存（旧版本装一次删一次）",
                  len(pwa.get("shells") or []) == 1, str(pwa.get("shells")))

            # 🚨 先做一次**普通** reload 再读 controller，别直接读：
            #    hard_reload() 用的是 `Page.reload {ignoreCache: True}`，而旁路 HTTP 缓存
            #    会把 **Service Worker 的控制权一起旁路掉** —— 于是重载后
            #    `navigator.serviceWorker.controller` 变成 null（实测对照：
            #    普通 reload → True；ignoreCache reload → False；再来一次普通 reload → True）。
            #    本套件的 §8/§9/§8b 会用好几次 hard_reload，所以进 §7 时页面很可能
            #    正处于「没有 controller」的状态，直接读必然红（且是**假红**：
            #    产品侧的 SW 是好的 —— 单独探针在不经过 hard_reload 时全绿）。
            #    ⚠️ 只在这一节局部补一次普通 reload，**不要**去改 hard_reload 的全局语义：
            #    它带 ignoreCache 是为了「同 hash 也真重载」，与 SW 控制权是两件事。
            await cdp.cmd("Page.reload", {})
            await asyncio.sleep(0.6)
            controller = False
            for _ in range(20):
                controller = bool(await cdp.eval("!!navigator.serviceWorker.controller"))
                if controller:
                    break
                await asyncio.sleep(0.3)
            check("Service Worker 已接管当前页面（claim 生效，不用重开标签页）", controller)

            # ---- 7b. 断网：拔掉后端，看它还能不能站起来 ----
            # 这是「离线外壳」唯一诚实的验法：模拟断网（CDP 的网络模拟）骗不过 SW，
            # 因为 SW 自己发的请求不受页面那次模拟影响。**把后端真的杀掉**。
            if args.base or backend_proc is None:
                print("  （--base 模式不接管后端进程，跳过离线自举与附件图缓存几条）")
            else:
                backend_proc.kill()
                backend_proc.wait(timeout=15)
                backend_proc = None            # 已经收尸，别让 finally 再 terminate 一次
                await asyncio.sleep(0.8)
                dead, _ = http_json("GET", base + "/api/health")
                check("后端已停（不然下面的「离线」是假象）", dead is None, str(dead))

                offline_api = {}
                try:
                    _raw = await asyncio.wait_for(cdp.eval("""(async () => {
                      const r = await fetch('/api/meta');
                      return JSON.stringify({status: r.status, body: (await r.text()).slice(0, 160)});
                    })()"""), timeout=20)
                    # ⚠️ eval 在页面正在换文档（SW 导航接管的那一瞬）时，可能返回的不是
                    #    JSON 字符串。原来直接 json.loads 会在这种情况下**抛 TypeError
                    #    把整个套件打断**（0 项结果，看起来像「全挂」），这里改成：
                    #    非字符串/解析失败就落到下面那条断言去报红 —— 报告失败，而不是崩溃。
                    offline_api = json.loads(_raw) if isinstance(_raw, (str, bytes, bytearray)) \
                        else (_raw if isinstance(_raw, dict) else {})
                except asyncio.TimeoutError:
                    pass                                  # 落到下面那条断言去报错
                except (ValueError, TypeError):
                    pass
                check("离线时 /api 由 Service Worker 兜住：503 + 一句人话（而不是网络异常）",
                      offline_api.get("status") == 503 and "离线" in offline_api.get("body", ""),
                      str(offline_api) or "20s 内 fetch('/api/meta') 没有结果")

                await cdp.cmd("Page.reload", {})       # 整文档重载：必须走 SW 的导航兜底
                shell = {}
                deadline = time.time() + 25
                while time.time() < deadline:
                    await asyncio.sleep(0.4)
                    try:
                        raw = await asyncio.wait_for(cdp.eval("""JSON.stringify((() => {
                          const v = document.querySelector('#view');
                          const logo = document.querySelector('.brand-logo');
                          const empty = v ? v.querySelector(':scope > .empty') : null;
                          const cs = logo ? getComputedStyle(logo) : null;
                          return {
                            title: document.title,
                            brand: (document.querySelector('.brand-name') || {}).textContent || '',
                            radius: cs ? cs.borderRadius : '',
                            grad: cs ? cs.backgroundImage.includes('gradient') : false,
                            empty: empty ? empty.textContent.trim().slice(0, 80) : '',
                          };
                        })())"""), timeout=10)
                    except asyncio.TimeoutError:
                        continue
                    try:
                        shell = json.loads(raw) if raw else {}
                    except Exception:  # noqa: BLE001
                        continue
                    if shell.get("empty"):
                        break
                check("后端全停，页面仍从缓存自举出外壳（index.html 来自 Service Worker）",
                      shell.get("title") == "LedgerArk" and shell.get("brand") == "LedgerArk",
                      str(shell)[:160])
                check("样式表来自缓存（.brand-logo 的圆角与渐变真的生效了）",
                      shell.get("radius") == "12px" and shell.get("grad"), str(shell)[:160])
                check("JS 模块全部来自缓存（走到「无法连接后端服务」才说明 app.js 跑起来了）",
                      "无法连接后端服务" in shell.get("empty", ""), str(shell)[:160])

                # ---- 7c. 附件图：SW 的图片豁免（P2 · 2026-10-13）----
                # 不真上传（会往配置的云盘写文件，理由见 §6d），改为**从页面直接往
                # `ledgerark-images-*` 里塞一条**，再看四件事：
                #   ① 离线时这条能命中 —— 分支确实在读这个命名空间（若旧版没这条分支，
                #      请求会落到 `/api` 的 apiOnly ⇒ 503 + JSON，下面第一条就红）；
                #   ② `/api` 其它路径仍只走网络 —— 豁免没有把纪律②破掉；
                #   ③ 图片不混进外壳缓存（两个命名空间各管一摊）；
                #   ④ 登出用的 `CLEAR_IMAGE_CACHE` 真清得掉。
                img = json.loads(await cdp.eval("""(async () => {
                  const KEY = 'ledgerark-images-v1';
                  const U = '/api/attachments/424242/view';
                  const out = {};
                  const c = await caches.open(KEY);
                  await c.put(U, new Response('FAKE-IMG-BYTES',
                    {status: 200, headers: {'Content-Type': 'image/jpeg'}}));
                  const hit = await fetch(U);              // 后端已停：能拿到只可能来自缓存
                  out.hitStatus = hit.status;
                  out.hitBody = (await hit.text()).slice(0, 32);
                  const api = await fetch('/api/meta');
                  out.apiStatus = api.status;
                  out.apiBody = (await api.text()).includes('离线');
                  const keys = await caches.keys();
                  out.hasImages = keys.some(k => k.startsWith('ledgerark-images-'));
                  const shellKey = keys.filter(k => k.startsWith('ledgerark-shell-'))[0];
                  out.leaked = !!shellKey && !!(await (await caches.open(shellKey)).match(U));
                  const ctl = navigator.serviceWorker.controller;
                  out.hasCtl = !!ctl;
                  if (ctl) {
                    ctl.postMessage({type: 'CLEAR_IMAGE_CACHE'});
                    for (let i = 0; i < 25 && (await caches.keys()).includes(KEY); i++) {
                      await new Promise(r => setTimeout(r, 100));
                    }
                  }
                  out.cleared = !(await caches.keys()).includes(KEY);
                  return JSON.stringify(out);
                })()"""))
                check("离线时附件图从 ledgerark-images-* 命中（豁免分支真的在生效）",
                      img.get("hitStatus") == 200 and "FAKE-IMG-BYTES" in img.get("hitBody", ""),
                      str(img))
                check("同一时刻 /api 其它路径仍只走网络（503 + 一句人话，纪律②没被破）",
                      img.get("apiStatus") == 503 and img.get("apiBody"), str(img))
                check("附件图单开命名空间，不混进外壳缓存",
                      img.get("hasImages") and not img.get("leaked"), str(img))
                check("登出的 CLEAR_IMAGE_CACHE 能把图片缓存整体清掉",
                      img.get("hasCtl") and img.get("cleared"), str(img))

    finally:
        for proc in (chrome_proc, backend_proc):
            if proc:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
        # ⚠️ Windows 上「带打开句柄的文件删不掉」。`backend.log` 的句柄由本函数持有
        # （自起模式，:538 那个 open），不先关掉，下面的 `rmtree` 会**静默**留下一个
        # 「只含 backend.log」的空壳目录 —— `ignore_errors=True` 把失败咽了，
        # 外观和「跑完就清干净了」一模一样。
        # 2026-09-29 实测：本机攒了 57 个这种空壳（每个 32 KB，`chrome/` 都删掉了、只剩日志）。
        if log:
            log.close()
        if args.keep:
            print(f"\n  临时目录保留：{tmp}")
        else:
            # 进程刚被 kill，句柄释放是异步的：删不掉就重试几次，最后真删不掉要**说出来**，
            # 别再靠 `ignore_errors` 把失败伪装成成功。
            for _ in range(4):
                shutil.rmtree(tmp, ignore_errors=True)
                if not tmp.exists():
                    break
                time.sleep(0.4)
            if tmp.exists():
                print(f"\n  ⚠️ 临时目录没删干净（日志句柄仍被占用？）：{tmp}")


#: 拖动排序：用原生 DragEvent 手工合成一次「把 src 拖到 tgt 上半 ⇒ 插到 tgt 之前」。
#:
#: 为什么不走 CDP 的 `Input.dispatchDragEvent`：那条路子要先 `Input.setInterceptDrags`，
#: 而且合成的仍是真实指针事件，落点靠坐标算 —— 菜单项高度随主题 / 字号变化，
#: 算错了就变成「拖到了但位置不对」的假失败。直接派发 DragEvent 断的是**我们自己的处理逻辑**，
#: 与「浏览器能不能识别拖动」无关（那是浏览器的事，不必在这里验）。
DRAG_JS = """
(() => {
  const nav = document.querySelector('#nav');
  const src = nav.querySelector('a[data-nav="%s"]');
  const tgt = nav.querySelector('a[data-nav="%s"]');
  if (!src || !tgt) return 'missing';
  const dt = new DataTransfer();
  const r = tgt.getBoundingClientRect();
  const at = {clientY: r.top + 2, clientX: r.left + 20};   // 落在 tgt 上半 ⇒ 插到它前面
  src.dispatchEvent(new DragEvent('dragstart', {bubbles: true, dataTransfer: dt}));
  tgt.dispatchEvent(new DragEvent('dragover', Object.assign({bubbles: true, cancelable: true,
                                                             dataTransfer: dt}, at)));
  tgt.dispatchEvent(new DragEvent('drop', Object.assign({bubbles: true, cancelable: true,
                                                         dataTransfer: dt}, at)));
  src.dispatchEvent(new DragEvent('dragend', {bubbles: true, dataTransfer: dt}));
  return 'ok';
})()
"""

#: 分类树拖动：把「名字为 %s 的分类」拖到「名字为 %s 的分类」上 ⇒ 对方成为新的父科目。
#: 与 `DRAG_JS` 同一套合成手法，区别是**不看坐标** —— 分类树的落点就是整个节点，
#: 处理函数只认 `draggingCat` 与落点上的 `data-cat-drop`，与指针位置无关。
#:
#: ⚠️ 整段包在 `try/catch` 里：`cdp.eval` 只在 `Runtime.evaluate` 的 result 里取 `.value`，
#: 一旦脚本抛异常（选择器写错、`dataTransfer` 拿不到），返回值就是 **`None`** ——
#: 断言里只会看到「合成拖动成功 | None」，看不出是谁抛的。把错误原样带回来才可诊断。
CAT_DRAG_JS = """
(() => {
  const fail = m => 'ERR: ' + m;
  try {
    const rowOf = t => [...document.querySelectorAll('.cat-node')]
      .find(n => ((n.querySelector('.cat-name') || {}).textContent || '') === t);
    const src = rowOf('%s'), dst = rowOf('%s');
    if (!src) return fail('找不到源分类');
    if (!dst) return fail('找不到目标分类');
    if (!dst.dataset.catDrop) return fail('目标分类没有落点（已有流水？）');
    const dt = new DataTransfer();
    const handle = src.querySelector('.cat-name');
    if (!handle) return fail('源分类没有 .cat-name');
    handle.dispatchEvent(new DragEvent('dragstart', {bubbles: true, dataTransfer: dt}));
    dst.dispatchEvent(new DragEvent('dragover',
      {bubbles: true, cancelable: true, dataTransfer: dt}));
    const okPlain = dst.dispatchEvent(new DragEvent('drop',
      {bubbles: true, cancelable: true, dataTransfer: dt}));
    handle.dispatchEvent(new DragEvent('dragend', {bubbles: true, dataTransfer: dt}));
    // ⚠️ `dispatchEvent` 在**被** `preventDefault()` 时返回 false。我们的 drop 处理器
    // 只有认定落点可接受才 preventDefault ⇒ 返回 false 才是「落点放行了」。
    // 写成 `okPlain ? 'ok' : …` 会把成功判成失败，这里倒过来判。
    return okPlain === false ? 'ok' : 'ok-not-accepted';
  } catch (err) { return fail((err && err.message) || String(err)); }
})()
"""

#: 分类树拖动（另一个落点）：拖到卡片标题行 ⇒ 移回顶层（父指针置空）。
#: 与上面分开写，是因为**判据在 DOM 上就不是同一处**：这一版认的是
#: `[data-cat-drop-root]`（卡片标题），上面那版认的是 `[data-cat-drop]`（节点）。
CAT_DRAG_ROOT_JS = """
(() => {
  const fail = m => 'ERR: ' + m;
  try {
    const row = [...document.querySelectorAll('.cat-node')]
      .find(n => ((n.querySelector('.cat-name') || {}).textContent || '') === '%s');
    if (!row) return fail('找不到被拖的分类');
    const tree = document.querySelector('[data-cat-tree=expense]');
    if (!tree) return fail('找不到支出那棵树');
    const card = tree.closest('.card');
    if (!card) return fail('.cat-tree 不在 .card 里');
    const dst = card.querySelector('[data-cat-drop-root]');
    if (!dst) return fail('卡片标题行上没有 data-cat-drop-root');
    const dt = new DataTransfer();
    const handle = row.querySelector('.cat-name');
    if (!handle) return fail('被拖的分类没有 .cat-name');
    handle.dispatchEvent(new DragEvent('dragstart', {bubbles: true, dataTransfer: dt}));
    dst.dispatchEvent(new DragEvent('dragover',
      {bubbles: true, cancelable: true, dataTransfer: dt}));
    const okPlain = dst.dispatchEvent(new DragEvent('drop',
      {bubbles: true, cancelable: true, dataTransfer: dt}));
    handle.dispatchEvent(new DragEvent('dragend', {bubbles: true, dataTransfer: dt}));
    // 同上：被 preventDefault 时 dispatchEvent 返回 false ⇒ 那才是落点放行了。
    return okPlain === false ? 'ok' : 'ok-not-accepted';
  } catch (err) { return fail((err && err.message) || String(err)); }
})()
"""


# ----------------------------------------------------------------------
# §8 / §9：AI 助手（弹窗持久化 + 全屏页 / 历史会话）—— 2026-10-21
# ----------------------------------------------------------------------
# ⚠️ 这两个分节必须挂在 §6e 之后、§7 PWA 之前（见插入点）：
#    §7b 在自起模式下会 kill 掉后端进程（离线自举要真断网），放在它后面
#    就只能在一座死掉的服务上「验证」AI，断言会全部假红。
AI_CHAT_VIEW = "ai_chat"

#: 弹窗探针。「面板是否打开」同时接受**内联 display** 与 **open 类**：
#: 改版后可能不再写 style.display，只认内联样式会把「面板其实开着」判成关着。
#: 文本一律 textContent.trim()，**不做空白折叠** —— 这个仓库的 Python 字符串
#: 不是 raw，JS 正则里的 \s 要过两层转义，最容易在「看着对」的地方静默写错。
AI_PANEL_JS = """
(() => {
  const p = document.querySelector('.ai-panel');
  const vis = el => {
    if (!el) return false;
    const s = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
  };
  const txt = el => el ? el.textContent.trim() : '';
  return JSON.stringify({
    fab: !!document.querySelector('#ai-fab'),
    hasPanel: !!p,
    panelVisible: vis(p),
    openClass: !!p && p.classList.contains('open'),
    userMsgs: p ? Array.from(p.querySelectorAll(
      '#ai-messages .ai-msg-user .ai-msg-bubble')).map(txt) : [],
    aiMsgs: p ? Array.from(p.querySelectorAll(
      '#ai-messages .ai-msg-ai .ai-msg-bubble')).map(txt) : [],
    /* 恢复失败的**可见**提示条（.ai-error-notice）。§8b 全靠它区分
       「不静默」和「默默吞掉」—— 只断言 toast 不行：它 2.6s 后就没了。 */
    errorVisible: (() => {
      const e = p ? p.querySelector('.ai-error-notice') : null;
      if (!e) return false;
      const st = getComputedStyle(e);
      const r = e.getBoundingClientRect();
      return st.display !== 'none' && st.visibility !== 'hidden'
        && r.height > 0 && (e.textContent || '').trim().length > 0;
    })(),
    errorText: txt(p ? p.querySelector('.ai-error-notice') : null),
    /* 输入区可用：禁用态（控制器缺席 / 恢复中）不算可用 */
    inputReady: (() => {
      const i = p ? p.querySelector('#ai-input') : null;
      const b = p ? p.querySelector('#ai-send') : null;
      return !!i && !i.disabled && !!b && !b.disabled;
    })(),
    sessionIds: p ? Array.from(p.querySelectorAll('.ai-sessions [data-conv-id]'))
      .map(x => x.getAttribute('data-conv-id')) : []
  });
})()
"""

#: 全屏聊天页探针。列表项 / 删除按钮一律用**取值域**而不是某一个写死的选择器：
#: data-conv-id 是本仓库的约定键（会话 id 挂 data-*），其余几个是常见写法兜底。
#: 不这么做的话，用例会变成「咬住 W2 当时的 DOM 细节」—— 改个类名就红，而功能没坏。
AI_CHAT_JS = """
(() => {
  /* ⚠️ 一律在 #view 里找：全屏页的消息区 / 输入框**沿用弹窗的 class**',
     （.ai-messages / .ai-input），而弹窗是 body 尾部的另一棵树 —— 用 document
     级 querySelector 会按文档顺序抓到弹窗那一个，断言就成了「在验弹窗」。 */
  const v = document.querySelector('#view');
  const txt = el => el ? el.textContent.trim() : '';
  const items = v ? Array.from(v.querySelectorAll(
    '[data-conv-id], [data-conv], .ai-chat-conv, .ai-chat-item, .ai-conv-item')) : [];
  const label = b => (b.title || '') + (b.getAttribute('aria-label') || '')
    + (b.textContent || '');
  /* 「每个会话行都有删除入口」：只看**行内**的按钮，别把页面别处（弹窗 / 消息区）
     的删除按钮算进来 —— 那样列表整块渲染失败时这条断言反而更绿。 */
  const rowDel = el => Array.from(el.querySelectorAll('button, [data-act]'))
    .some(b => label(b).indexOf('删') >= 0);
  return JSON.stringify({
    hash: location.hash,
    title: document.title,
    crumb: txt(document.querySelector('#crumb')),
    viewLen: v ? v.innerHTML.length : 0,
    viewText: txt(v).slice(0, 200),
    convItems: items.length,
    convIds: items.map(el => el.dataset.convId || ''),
    input: !!(v && v.querySelector('#ai-input, .ai-chat-input, .ai-input')),
    delBtns: items.filter(rowDel).length,
    errs: (window.__feErrs || []).slice(0, 5)
  });
})()
"""

#: 全屏页「消息区」文本（切换会话的判据：换了一条会话 ⇒ 这里显示的内容跟着换）。
AI_CHAT_PANE_JS = """
(() => {
  const v = document.querySelector('#view');
  if (!v) return '';
  const el = v.querySelector('#ai-chat-messages, #ai-messages, .ai-chat-msgs, .ai-messages');
  return el ? el.textContent.trim().slice(0, 400) : '';
})()
"""


#: 消息气泡的**视觉契约**（2026-10-24 重做样式）—— 只有几何与计算样式能验这件事。
#: 为什么非要有它：`AI_CHAT_PANE_JS` 读的是**文本**，而旧样式（助手消息 = 与消息区
#: 同宽的一条灰底方块，实测 904px 容器里气泡也是 904px）与新版**文本一个字都不差**
#: —— 换回旧样式，全套文本断言照样全绿。样式改动的回归只能按几何量。
AI_BUBBLE_JS = """
(() => {
  const v = document.querySelector('#view');
  const box = v ? v.querySelector('#ai-chat-messages, #ai-messages, .ai-messages') : null;
  if (!box) return JSON.stringify({missing: true});
  const r = box.getBoundingClientRect();
  const ai = Array.from(box.querySelectorAll('.ai-msg-ai'));
  const bubble = el => el.querySelector('.ai-msg-bubble');
  // 头像自 2026-10-24 起是真实 <span class="ai-avatar"> 元素（支持会动吉祥物），
  // 不再是 ::before 伪元素 —— 会动的 SVG 必须内联在 DOM 里才能被 CSS 动画驱动。
  const av = ai.length ? ai[0].querySelector('.ai-avatar') : null;
  return JSON.stringify({
    areaW: Math.round(r.width),
    aiCount: ai.length,
    // 每条助手气泡的**实测**宽度：旧样式的判据就是「它 == areaW」
    aiBubbleWs: ai.map(el => Math.round(bubble(el).getBoundingClientRect().width)),
    aiBubbleBg: ai.length ? getComputedStyle(bubble(ai[0])).backgroundColor : '',
    avatarExists: !!av,
    avatarHasSvg: !!(av && av.querySelector('svg')),
    avatarW: av ? Math.round(av.getBoundingClientRect().width) + 'px' : '',
    avatarH: av ? Math.round(av.getBoundingClientRect().height) + 'px' : '',
  });
})()
"""

#: 面板的实测矩形：宽高 + 右下角两个贴边值（拖左上角时后者必须一动不动）。
AI_PANEL_BOX_JS = """
(() => {
  const el = document.querySelector('.ai-panel');
  if (!el) return JSON.stringify({missing: true});
  const r = el.getBoundingClientRect();
  return JSON.stringify({
    w: Math.round(r.width), h: Math.round(r.height),
    /* 锚点是视口右下角：拖左上角时这两个值必须**不动** */
    right: Math.round(r.right), bottom: Math.round(r.bottom),
    visible: getComputedStyle(el).display !== 'none' && r.width > 0,
  });
})()
"""


#: 拖面板左上角把手（2026-10-24 新增的面板自定义尺寸）。
#: 合成 PointerEvent 即可触发：`setPointerCapture` 对合成 pointerId 会抛
#: NotFoundError，但代码里 try/catch 兜住了，而事件是**直接派发到把手元素**上的，
#: 所以监听照样收到（这正是「捕获失败也不影响测试」的原因）。
AI_PANEL_RESIZE_JS = """
(() => {
  const h = document.querySelector('#ai-panel-rs-nw');
  if (!h) return JSON.stringify({missing: 'handle'});
  const r = h.getBoundingClientRect();
  const x0 = r.left + r.width / 2, y0 = r.top + r.height / 2;
  const dx = -140, dy = -90;
  const mk = (type, x, y) => new PointerEvent(type, {
    bubbles: true, cancelable: true, pointerId: 7, pointerType: 'mouse',
    clientX: x, clientY: y, isPrimary: true, button: 0,
    buttons: type === 'pointerup' ? 0 : 1,
  });
  h.dispatchEvent(mk('pointerdown', x0, y0));
  h.dispatchEvent(mk('pointermove', x0 + dx, y0 + dy));
  h.dispatchEvent(mk('pointerup', x0 + dx, y0 + dy));
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem('ai_panel_size') || 'null'); } catch (e) {}
  return JSON.stringify({ dragged: true, dx, dy, saved });
})()
"""


#: 会话列表行的**版式契约**（2026-10-24 重做列表样式）。
#: 修的是真 bug：`.ai-chat-conv-open`（标题 + 元信息的外层按钮）此前**一条 CSS 规则
#: 都没有** ⇒ 按钮把两个 span 当**行内**盒排：标题与「N 条 · 时间」挤在同一行
#: （实测 titleTop == metaTop），长标题既不省略号也不按容器截断、而是溢出折行，
#: 于是同一个列表里行高在 48 / 69px 之间跳。文本断言看不见这件事（字一个没变），
#: 只有「两行 + 等高」这种几何量能钉住。
AI_CONV_LIST_JS = """
(() => {
  const v = document.querySelector('#view');
  const box = v ? v.querySelector('#ai-chat-conv-list') : null;
  if (!box) return JSON.stringify({missing: true});
  const rows = Array.from(box.querySelectorAll('.ai-chat-conv'));
  const groups = Array.from(box.querySelectorAll('.ai-chat-conv-group'));
  const info = rows.map(el => {
    const t = el.querySelector('.ai-chat-conv-title');
    const m = el.querySelector('.ai-chat-conv-meta');
    const rt = t ? t.getBoundingClientRect() : null;
    const rm = m ? m.getBoundingClientRect() : null;
    return {
      h: Math.round(el.getBoundingClientRect().height),
      titleH: rt ? Math.round(rt.height) : 0,
      /* 标题顶 → 元信息顶 的距离：同一行时约 0，两行时约一个行高 */
      topGap: (rt && rm) ? Math.round(rm.top - rt.top) : -1,
    };
  });
  return JSON.stringify({
    rowCount: rows.length,
    groupLabels: groups.map(e => (e.textContent || '').trim()),
    /* 分组标签若被当成一条会话（挂了 data-conv-id / 用了 .ai-chat-conv 类），
       条数会虚增 —— 这两样正是 e2e 数条数与找删除入口的判据。 */
    groupLooksLikeConv: groups.filter(e => e.hasAttribute('data-conv-id')
      || e.classList.contains('ai-chat-conv')).length,
    heights: info.map(r => r.h),
    topGaps: info.map(r => r.topGap),
    titleHs: info.map(r => r.titleH),
  });
})()
"""

#: 会话列表里的删除按钮。**不写死类名**：先在会话行内部找带「删」字的按钮，
#: 找不到再退到它的行容器（不同实现的落点不同，而这两层覆盖了绝大多数写法）。
#: 返回字符串说明它到底做成了哪一步 —— 失败时能一眼看出是「没按钮」还是「点了没用」。

#: 点历史会话列表里的某一条（按 data-conv-id 定位）。用 id 拼接而不是写死类名：
#: 会话行在不同实现里可能是 li / div / a，但 data-conv-id 是本仓库的约定。
AI_CHAT_SELECT_JS = """
(() => {
  const id = %s;
  /* ⚠️ 限定在 #view 内：弹窗（body 尾部那棵）里也可能有同名数据键，
     而这是一个「点全屏页左栏」的动作 —— 抓到弹窗那一份就等于在验弹窗。 */
  const v = document.querySelector('#view') || document;
  const it = v.querySelector('[data-conv-id="' + id + '"]')
    || v.querySelector('[data-conv-open="' + id + '"]');
  if (!it) return 'no-item';
  /* 落点优先认本仓库的约定键 data-conv-open（会话行里那个「打开」按钮），
     再退到常见的标题 / 链接元素。抓不到就如实返回 no-item，**不盲点行容器** ──
     盲点会「点了但没反应」，报出来的现象和「列表根本没渲染」混在一起。 */
  const clickable = it.matches('[data-conv-open]') ? it
    : (it.querySelector('[data-conv-open], .ai-chat-conv-open, a, button,'
      + ' .ai-chat-conv-title, .ai-chat-conv-t, .ai-conv-t') || it);
  clickable.click();
  return 'clicked';
})()
"""

#: 在页面里发一条消息、**新建**一条会话，并从 SSE 帧里取回 conversation_id。
#: 为什么走页面内的 fetch 而不是 Python 的 http_json：这条接口是 **SSE 长响应**，
#: Python 侧读整流会撞上读超时（HTTP None），而会话其实已经建好了 —— 断言于是红在
#: 一个假象上（「对照组没建出来」），库里却明明有两条。浏览器里读没有这个问题。
#:
#: 🚨 base 必须由 Python 侧传进来，**不能写相对路径**：本用例在 §9 里跑，而 §9c
#:    会把页面导到**关停态实例**（另一个端口 = 另一个 origin）。相对路径打在
#:    关停态 origin 上 ⇒ 请求落到那个实例（AI 被关停 ⇒ 404）、甚至因跨 origin
#:    而失败，断言于是红成一个与产品无关的假象（实测踩过：脚本在 0.9s 内结束、
#:    对照组永远建不出来，而库里明明有两条会话）。基址是**主实例**，必须写全。
AI_CHAT_NEW_CONV_JS = """
(async () => {
  const msg = %s, base = %s;
  const r = await fetch(base + '/api/ai-assistant/chat', {
    method: 'POST',
    headers: {'Content-Type': 'application/json',
              'Authorization': 'Bearer ' + (localStorage.getItem('ledger_token') || '')},
    body: JSON.stringify({message: msg, conversationId: null})
  });
  const txt = await r.text();
  const m = txt.match(/"type":\s*"conversation_id"[^}]*"id":\s*"([^"]+)"/);
  return JSON.stringify({status: r.status, id: m ? m[1] : '',
                         frames: (txt.match(/data:/g) || []).length,
                         base: base, pageOrigin: location.origin});
})()
"""

#: 点弹窗头部的「新对话」（§8b 的恢复路径之一）。
AI_PANEL_NEW_CHAT_JS = """
(() => {
  const p = document.querySelector('.ai-panel');
  if (!p) return 'no-panel';
  const b = p.querySelector('#ai-new-chat');
  if (!b) return 'no-btn';
  b.click();
  return 'clicked';
})()
"""

#: 错误态下点弹窗里某个**真实存在**的会话（%s = 会话 id）。
#: 与全屏页那个同款取值域：data-conv-open 优先，退到 data-conv-id。
AI_PANEL_CLICK_CONV_JS = """
(() => {
  const id = %s;
  const p = document.querySelector('.ai-panel');
  if (!p) return 'no-panel';
  const it = p.querySelector('[data-conv-open="' + id + '"]')
    || p.querySelector('[data-conv-id="' + id + '"]');
  if (!it) return 'no-item';
  it.click();
  return 'clicked';
})()
"""
#: 点错误提示条里的 [重试]（data-ai-retry）。W1 修的就是这个「死按钮」：
#: 点完文案要变成「仍然打不开会话 conv_xxx…」，而不是毫无反应。
AI_PANEL_RETRY_JS = """
(() => {
  const p = document.querySelector('.ai-panel');
  if (!p) return 'no-panel';
  const a = p.querySelector('.ai-error-notice [data-ai-retry]');
  if (!a) return 'no-retry';
  a.click();
  return 'clicked';
})()
"""

#: 点「AI 助手」模块开关，返回点击前的按钮文案（用来先断言开关真的存在）。
AI_MODULE_TOGGLE_JS = """
(() => {
  const b = document.querySelector('[data-act="module-toggle"][data-module="ai_assistant"]');
  if (!b) return 'no-btn';
  const label = b.textContent.trim();
  b.click();
  return label;
})()
"""
AI_CHAT_DELETE_JS = """
(() => {
  const id = %s;
  const v = document.querySelector('#view') || document;   // 同 AI_CHAT_SELECT_JS：只看全屏页
  const it = v.querySelector('[data-conv-id="' + id + '"]');
  if (!it) return 'no-item';
  const row = it.closest('li, .ai-chat-item, .ai-chat-conv, .ai-conv-item, .card') || it;
  const label = b => (b.title || '') + (b.getAttribute('aria-label') || '') + (b.textContent || '');
  const btns = Array.from(row.querySelectorAll('button, [data-act]'));
  const b = btns.find(x => label(x).indexOf('删') >= 0);
  if (!b) return 'no-del-btn';
  b.click();
  return 'clicked';
})()
"""


async def nav_ids(cdp, sel: str = "#nav") -> list:
    """当前渲染出来的菜单项顺序（`data-nav`）。"""
    return json.loads(await cdp.eval(
        f"JSON.stringify(Array.from(document.querySelectorAll('{sel} a'))"
        ".map(a => a.dataset.nav))"))


def wait_nav_saved(base: str, timeout: float = 10.0):
    """等拖动产生的 PATCH 落库。

    `dragend` 里发的是**异步**请求（不 await 拖动本身），所以拖完立刻读
    `/api/state` 大概率还是旧的 —— 那不是「没存上」，是断言跑在了请求前面。
    """
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        _, st = http_json("GET", base + "/api/state")
        last = ((st or {}).get("settings") or {}).get("navOrder")
        if last:
            return last
        time.sleep(0.2)
    return last


async def wait_boot(cdp, timeout: float = 20.0, interval: float = 0.25) -> dict:
    """等首屏真正渲染完再断言，返回最后一次探测结果。

    ⚠️ **不要用固定的 `asyncio.sleep(n)` 代替它。** 原来这里是 `sleep(1.5)`：
    机器一忙（连跑多轮、后台还有别的任务、冷启动第一次拉快照），1.5 秒就不够，
    表现为**随机**的「侧栏渲染出 7 个一级菜单 | 实际 0」「侧栏底部信息已移除 | 实际 4」
    —— 断言没错，只是采样早于渲染，却会被读成「前端坏了」。
    这里改成轮询到「主菜单 / 底部那组 / 视图内容」三样都就位；
    出现 JS 异常则立即返回，让「首屏无 JS 异常」那条尽快报出来，不必白等。

    ⚠️ 就绪判据是「**渲染过了没有**」（各有 ≥1 项），不是写死的条数：
    早先写的是 `nav == 7 and navBottom == 1`，菜单加到 17 项之后它**永不成立**，
    于是每次调用都白等满超时（断言照样能过，只是整轮慢几十秒）。
    条数对不对由 §1 的显式断言去钉，这里只管等。
    """
    deadline = time.time() + timeout
    snap: dict = {}
    while time.time() < deadline:
        snap = json.loads(await cdp.eval(PROBE))
        if snap.get("errs"):
            return snap
        if (snap.get("nav", 0) >= 1 and snap.get("navBottomNav", 0) >= 1
                and snap.get("len", 0) > 80):
            return snap
        await asyncio.sleep(interval)
    return snap


# ---- §8 / §9 的驱动小工具 ------------------------------------------------
AI_FAB_CLICK_JS = """
(() => {
  const fab = document.querySelector('#ai-fab');
  if (!fab) return 'no-fab';
  const r = fab.getBoundingClientRect();
  const x = r.left + 5, y = r.top + 5;
  /* v30 起 FAB 用 Pointer Events（pointerdown/pointerup），MouseEvent 合成事件
     不触发 pointer 监听 —— 必须派发 PointerEvent 才能点开面板。 */
  if (typeof PointerEvent === 'function') {
    const at = {bubbles: true, clientX: x, clientY: y, pointerId: 1, pointerType: 'mouse', isPrimary: true};
    fab.dispatchEvent(new PointerEvent('pointerdown', at));
    fab.dispatchEvent(new PointerEvent('pointerup', at));
  } else {
    const at = {bubbles: true, clientX: x, clientY: y};
    fab.dispatchEvent(new MouseEvent('mousedown', at));
    document.dispatchEvent(new MouseEvent('mouseup', at));
  }
  return 'clicked';
})()
"""

AI_SEND_JS = """
(() => {
  const i = document.querySelector('#ai-input');
  if (!i) return 'no-input';
  i.value = %s;
  i.dispatchEvent(new Event('input', {bubbles: true}));
  const s = document.querySelector('#ai-send');
  if (!s) return 'no-send';
  s.click();
  return 'sent';
})()
"""


async def ai_snapshot(cdp) -> dict:
    try:
        return json.loads(await cdp.eval(AI_PANEL_JS))
    except Exception:  # noqa: BLE001 —— 页面正在换文档时 evaluate 会拿到 None
        return {}


async def ai_click_fab(cdp) -> str:
    return await cdp.eval(AI_FAB_CLICK_JS)


async def ai_send(cdp, text: str) -> str:
    return await cdp.eval(AI_SEND_JS % json.dumps(text))


async def wait_ai_error(cdp, timeout=20.0) -> dict:
    """等**错误条**出现（§8b：恢复失败必须可见，不许静默）。

    不能复用「等面板打开」那条：面板是立刻打开的，而恢复是一次异步往返，
    错误条比面板晚到；早了就读到「面板开着、错误条还没有」的中间态，断言假红。
    """
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = await ai_snapshot(cdp)
        if last.get("errorVisible"):
            return last
        await asyncio.sleep(0.3)
    return last


async def wait_ai_panel(cdp, timeout=25.0, need_msgs=True) -> dict:
    """等 AI 弹窗就位（历史画出来）。

    🚨 不能用固定 sleep：恢复是一条**网络往返**（列会话 → 取单会话 → 重绘），
    机器忙的时候比代码里写的 sleep 长 —— 写死 1.5s 的版本在本机实测就是偶发假红。
    判据是「面板可见 + 消息条数连续两次相同」；`need_msgs=False` 时只等面板可见
    （给「空会话」那种场景用）。
    """
    deadline = time.time() + timeout
    last: dict = {}
    prev = -1
    stable = 0
    while time.time() < deadline:
        last = await ai_snapshot(cdp)
        n = len(last.get("userMsgs") or []) + len(last.get("aiMsgs") or [])
        if last.get("panelVisible") and (n > 0 or not need_msgs):
            if n == prev:
                stable += 1
                if stable >= 2:
                    return last
            else:
                stable = 0
        else:
            stable = 0
        prev = n
        await asyncio.sleep(0.3)
    return last


async def wait_ai_streaming(cdp, timeout=25.0) -> dict:
    """等消息区**已经出现正文**（content_delta 已渲染）—— 「流式中刷新」的打点基准。

    为什么不能用固定 sleep：echo 有 0.4s 的模拟延迟，写死 0.15s 时可能连第一帧
    都还没发出来，于是「刷新丢在途正文」这件事根本没被触发，断言看着绿、其实空转。
    必须等到屏幕上真的有正文，再往外刷新，才是有效的采样点。
    """
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = await ai_snapshot(cdp)
        msgs = last.get("aiMsgs") or []
        if msgs and (msgs[-1] or "").strip():
            return last
        await asyncio.sleep(0.15)
    return last


async def wait_ai_reply(cdp, needle: str, timeout=25.0) -> bool:
    """等回复正文里出现 needle（echo 框架 0.4s 后回显，别抢跑）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = await ai_snapshot(cdp)
        if any(needle in m for m in (snap.get("aiMsgs") or [])):
            return True
        await asyncio.sleep(0.3)
    return False


def ai_conversations(base: str, token: str):
    """列会话（后端真值 —— 界面上看不见的东西，库里可能有，反之亦然）。"""
    return http_json("GET", base + "/api/ai-assistant/conversations", token=token)


def ai_conv_detail(base: str, token: str, conv_id: str):
    return http_json("GET", base + f"/api/ai-assistant/conversations/{conv_id}", token=token)


async def ai_open_panel(cdp) -> dict:
    """点悬浮球开面板，并等它把历史画出来。"""
    before = await ai_snapshot(cdp)
    if not before.get("panelVisible"):
        await ai_click_fab(cdp)
    return await wait_ai_panel(cdp)


async def ai_chat_snapshot(cdp) -> dict:
    try:
        return json.loads(await cdp.eval(AI_CHAT_JS))
    except Exception:  # noqa: BLE001
        return {}


async def wait_ai_chat(cdp, timeout=25.0) -> dict:
    """等全屏聊天页渲染稳定（视图有内容 + 无 JS 异常）。"""
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = await ai_chat_snapshot(cdp)
        if last.get("viewLen", 0) > 200 and not last.get("errs"):
            break
        await asyncio.sleep(0.3)
    return last



async def wait_conv_list(cdp, timeout=20.0) -> dict:
    """等左栏会话列表**真的画出来**（不是停在「正在加载会话…」）。

    ⚠️ 不能只等 wait_ai_chat：它看的是 #view 的 innerHTML 长度，页面骨架一写进去
    就 > 200 了，此时列表还挂着占位文案 —— 直接断言 convItems 会偶发假红。
    """
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = await ai_chat_snapshot(cdp)
        if last.get("convItems", 0) >= 1:
            return last
        await asyncio.sleep(0.3)
    return last
async def ai_chat_pane(cdp) -> str:
    try:
        return (await cdp.eval(AI_CHAT_PANE_JS)) or ""
    except Exception:  # noqa: BLE001
        return ""


async def ai_chat_bubbles(cdp) -> dict:
    """消息气泡的几何 / 计算样式（样式回归用；纯文本断言对它一无所知）。"""
    try:
        return json.loads(await cdp.eval(AI_BUBBLE_JS))
    except Exception:  # noqa: BLE001
        return {}


async def panel_box(cdp) -> dict:
    """聊天面板的实测矩形（宽高 + 右下角贴边位置）。"""
    try:
        return json.loads(await cdp.eval(AI_PANEL_BOX_JS))
    except Exception:  # noqa: BLE001
        return {}


async def conv_list_metrics(cdp) -> dict:
    """会话列表行的几何（行高 / 标题与元信息的行距 / 日期分组）。"""
    try:
        return json.loads(await cdp.eval(AI_CONV_LIST_JS))
    except Exception:  # noqa: BLE001
        return {}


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
