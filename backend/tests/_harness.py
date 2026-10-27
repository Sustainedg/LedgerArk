# AI生成
"""测试层的共享基础设施：临时库 / 临时实例 / 断言计数（唯一实现）。

分层约定（本目录的「功能分层」就落在这个文件 + pytest.ini 上）
----------------------------------------------------------------
四个层，职责单一，逐层可单独复用：

1. 环境层 bootstrap_temp_db() —— 把本进程的库指到临时处。
   （_tmpdb.ensure_temp_db_env() 是它的轻量变体：写最小配置、供 pytest 全局兜底；
   本函数的判据是「复制真实 config.yaml 再改写 sqlite.path」，供需要完整配置的独立
   脚本用。两者都用 LEDGER_CONFIG_PATH，都不许在 import 期动手。）
2. 实例层 start_temp_backend() / wait_health() —— 真起 run.py 的临时实例
   （真实端口 + 真实配置文件）。只有「必须走真实 HTTP / 真实落盘配置」的脚本用它。
3. 断言层 Checker / check() / section() / summary() —— 计数、打印、退出码。
   与用例层分离：用例只说「断言什么」，怎么记 / 怎么报 / 退几由这里决定。
4. 用例层 各 *_test.py 自己。

为什么要收成一个文件
--------------------
2026-10-27 分层审查实测：_make_config 复制 9 份、_cleanup 9 份、_free_port 4 份、
check() 18 份，自起实例 3 套互不共享（随机端口 / 写死 59880 / 写死 python3）——
改一条临时库判据要人肉同步 9 个文件，是「模板从纯静态复制出去」必然的维护成本。

三条硬约束
----------
- 只用标准库：脚本必须能在没装 pytest 的环境直接 python tests/xxx.py 跑。
- import 时零副作用：_tmpdb.py 的教训 —— settings / engine 是 import 时载入的模块级
  单例，谁先 import app.* 谁就决定了这一进程用哪个库。所以环境改动只能发生在显式调用
  里，绝不能写在模块顶层。
- 不改变既有脚本的行为：迁移过来的脚本必须保持「同断言数、同退出码、同输出形状」。
"""
from __future__ import annotations

import atexit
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

#: 后端目录（本文件位于 backend/tests/）与仓库根
BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
CONFIG_SRC = REPO_ROOT / "config" / "config.yaml"

#: config.yaml 里真实账本的那一行。只改这一行 ⇒ 配置文件结构再变也不会静默失效。
_SQLITE_PATH_LINE = "    path: ../data/ledger.db"
_PORT_LINE = "  port: 8000"

#: 回环地址不能走代理：环境里的 HTTP_PROXY / http_proxy 会把 127.0.0.1 也代理掉，表现为
#: 整场测试全失败、错误长成 'str' object has no attribute 'get'。装空 ProxyHandler 强制
#: 直连，与 curl --noproxy '*' 同义。
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class HarnessError(RuntimeError):
    """启动/等待失败。由调用方决定怎么报、退几 —— 基础设施不该决定退出码。"""


# ==================================================================
# 1. 环境层：临时库
# ==================================================================
def make_temp_config(
    tmp: pathlib.Path,
    *,
    db_name: str = "ledger.db",
    port: int | None = None,
    extra: dict[str, str] | None = None,
) -> pathlib.Path:
    """复制 config.yaml 到 tmp，只改 sqlite.path（与可选的 port），回读校验。

    为什么不写「最小配置」：这些脚本要的是与真实配置同形状的实例（存储引擎、缓存
    目录、模块开关都在里面），少一项就可能走不到被测分支。_tmpdb.py 走的是另一条路
    （最小配置 + _DEFAULTS 深合并），两者按需选用。

    回读校验不是形式主义：config.yaml 的缩进一改，逐行替换就会静默失配，而症状是
    「你以为在测临时库，实际连着真实账本」—— 所以宁可启动前就炸。
    """
    db_path = (tmp / db_name).as_posix()
    out: list[str] = []
    replaced_db = False
    replaced_port = port is None
    for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
        if line.startswith(_SQLITE_PATH_LINE):
            out.append(f"    path: {db_path}")
            replaced_db = True
            continue
        if port is not None and line == _PORT_LINE:
            out.append(f"  port: {port}")
            replaced_port = True
            continue
        out.append(line)
    if not replaced_db:
        raise HarnessError(
            f"临时配置没写进 sqlite 路径：{CONFIG_SRC} 里找不到 {_SQLITE_PATH_LINE!r}"
            "（database.sqlite.path 改了？）"
        )
    if not replaced_port:
        raise HarnessError(f"临时配置没写进端口：找不到 {_PORT_LINE!r}（server.port 改了？）")
    cfg = tmp / "config.yaml"
    text = "\n".join(out) + "\n"
    if extra:
        for key, val in extra.items():
            text = text.replace(key, val)
    cfg.write_text(text, encoding="utf-8")
    back = cfg.read_text(encoding="utf-8")
    if db_path not in back:
        raise HarnessError(f"回读校验失败：{db_path} 不在临时配置里")
    if port is not None and f"  port: {port}" not in back:
        raise HarnessError(f"回读校验失败：端口 {port} 不在临时配置里")
    return cfg


class TempDb:
    """一次临时库的现场。owns 为假时表示沿用了同进程里别人配好的临时库。"""

    def __init__(self, tmp: pathlib.Path, config: pathlib.Path, owns: bool, keep: bool):
        self.tmp = tmp
        self.config = config
        self.owns = owns
        self.keep = keep

    def cleanup(self) -> None:
        if self.owns and self.tmp.exists() and not self.keep:
            shutil.rmtree(self.tmp, ignore_errors=True)
        if self.owns:
            print(f"  临时目录：{self.tmp}（{'保留（--keep）' if self.keep else '已删除'}）")


def _minimal_config(tmp: pathlib.Path, db_name: str) -> pathlib.Path:
    """**最小配置**口径（与 `_tmpdb.ensure_temp_db_env` 同一判据，2026-10-27 收进本层）。

    只写 `database.sqlite`，其余靠 `Settings.load` 的 `_DEFAULTS` 深合并补齐 ——
    不复制真实 `config.yaml`。两种口径的分工：复制版给「要与真实配置同形状的实例」
    （存储引擎 / 缓存目录 / 模块开关都在里面），最小版给「只关心被测分支、真实 config
    的模块开关反而会把断言带偏」的用例（mcp 就是这种：测协议面与工具集，
    不想被真实 config 的模块状态影响 `module_states`）。
    """
    cfg = tmp / "config.yaml"
    cfg.write_text(
        "database:\n"
        "  driver: sqlite\n"
        "  echo: false\n"
        "  sqlite:\n"
        f"    path: {(tmp / db_name).as_posix()}\n"
        "    wal: true\n",
        encoding="utf-8",
    )
    return cfg


def bootstrap_temp_db(
    *,
    prefix: str = "ledger-test-",
    db_name: str = "ledger.db",
    keep: bool | None = None,
    atexit_cleanup: bool = True,
    minimal: bool = False,
) -> TempDb:
    """把本进程的库指到临时处。必须在 import 任何 app.* 之前调用。

    已经配过（同一次 pytest 里别的模块先设了）就原样沿用 —— 与仓库既有的 setdefault
    纪律一致：settings 是 import 时载入的快照，第二个模块改不动已经建好的引擎，两边会
    各自以为在用「自己的」临时库（实测踩过）。

    minimal=True 走最小配置口径（见 _minimal_config），默认复制真实 config.yaml。
    """
    keep = ("--keep" in sys.argv) if keep is None else keep
    existing = os.environ.get("LEDGER_CONFIG_PATH")
    if existing:
        cfg = pathlib.Path(existing)
        return TempDb(cfg.parent, cfg, owns=False, keep=keep)

    tmp = pathlib.Path(tempfile.mkdtemp(prefix=prefix))
    cfg = _minimal_config(tmp, db_name) if minimal else make_temp_config(tmp, db_name=db_name)
    os.environ["LEDGER_CONFIG_PATH"] = str(cfg)
    # 这两个环境变量会接管数据库选择，优先级高于配置文件 —— 必须让开
    for key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        os.environ.pop(key, None)
    db = TempDb(tmp, cfg, owns=True, keep=keep)
    if atexit_cleanup:
        atexit.register(db.cleanup)
    return db


def instance_env(config: pathlib.Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """给被测进程用的环境：临时配置 + 让开接管变量 + 剥掉 PYTHONPATH。

    剥 PYTHONPATH 是 2026-10-15 那条实测坑的固化：测试脚本用
    subprocess.Popen([sys.executable, "run.py"], env=os.environ.copy()) 时，父进程的
    PYTHONPATH 会被原样带进后端；若里面挂着 sitecustomize 形式的钩子（IDE / 沙箱 /
    运行器注入的文件 I/O 代理），后端读包元数据时会去等一个只服务于「发起调用的那一刻」
    的代理连接，表现为启动卡死在 lifespan 里、最终只报「临时后端 90 秒内没起来」。
    PYTHONPATH 本来就不该进被测进程，这里直接剥掉。
    """
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["LEDGER_CONFIG_PATH"] = str(config)
    for key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        env.pop(key, None)
    if extra:
        env.update(extra)
    return env


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ensure_backend_on_path() -> None:
    """把 backend/ 放进 sys.path（供 import app.*）。幂等。"""
    p = str(BACKEND_DIR)
    if p not in sys.path:
        sys.path.insert(0, p)


# ==================================================================
# 2. 实例层：临时后端
# ==================================================================
class TempBackend:
    """一个真起着的后端进程。terminate() 幂等。"""

    def __init__(self, proc: subprocess.Popen, base: str, port: int,
                 log_path: pathlib.Path, log_fh) -> None:
        self.proc = proc
        self.base = base
        self.port = port
        self.log_path = log_path
        self._log_fh = log_fh

    def url(self, path: str = "") -> str:
        return self.base + path

    def tail(self, n: int = 3000) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8")[-n:]
        except OSError:
            return ""

    def terminate(self, timeout: float = 10.0) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    pass
        try:
            self._log_fh.close()
        except Exception:  # noqa: BLE001
            pass


def wait_health(base: str, *, proc: subprocess.Popen | None = None,
                timeout: float = 90.0, interval: float = 0.5,
                log_path: pathlib.Path | None = None) -> None:
    """轮询 /api/health 直到 200。进程提前退出 / 超时都抛 HarnessError（带日志尾巴）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            tail = log_path.read_text(encoding="utf-8")[-3000:] if log_path and log_path.exists() else ""
            raise HarnessError(f"临时后端已退出（code={proc.returncode}）：\n{tail}")
        try:
            with OPENER.open(base + "/api/health", timeout=3) as resp:
                if resp.status == 200:
                    return
        except Exception:  # noqa: BLE001
            time.sleep(interval)
    tail = log_path.read_text(encoding="utf-8")[-3000:] if log_path and log_path.exists() else ""
    raise HarnessError(f"临时后端 {timeout:.0f} 秒内没起来：\n{tail}")


def start_temp_backend(
    *,
    tmp: pathlib.Path | None = None,
    db_name: str = "test.db",
    port: int | None = None,
    config: pathlib.Path | None = None,
    cwd: pathlib.Path | None = None,
    timeout: float = 90.0,
    extra_env: dict[str, str] | None = None,
) -> TempBackend:
    """起一个临时实例并等它健康。用 sys.executable（不是写死 python3）。"""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-inst-")) if tmp is None else tmp
    port = free_port() if port is None else port
    config = make_temp_config(tmp, db_name=db_name, port=port) if config is None else config
    base = f"http://127.0.0.1:{port}"
    log_path = tmp / "backend.log"
    log_fh = log_path.open("w", encoding="utf-8")  # noqa: SIM115
    proc = subprocess.Popen(
        [sys.executable, "run.py"], cwd=str(cwd or BACKEND_DIR),
        env=instance_env(config, extra_env), stdout=log_fh, stderr=subprocess.STDOUT,
    )
    backend = TempBackend(proc, base, port, log_path, log_fh)
    try:
        wait_health(base, proc=proc, timeout=timeout, log_path=log_path)
    except HarnessError:
        backend.terminate()
        raise
    return backend


# ==================================================================
# 3. 断言层
# ==================================================================
class Checker:
    """通过/失败计数 + 打印 + 退出码。用例层只用它，不碰计数细节。"""

    def __init__(self, title: str = "") -> None:
        self.title = title
        self.passed: list[str] = []
        self.failed: list[tuple[str, str]] = []

    def check(self, label: str, ok: bool, detail: str = "") -> bool:
        if ok:
            self.passed.append(label)
        else:
            self.failed.append((label, detail))
        print(f"  {'✅' if ok else '❌'} {label}" + (f" —— {detail}" if detail and not ok else ""))
        return bool(ok)

    def section(self, title: str) -> None:
        print(f"\n{'=' * 70}")
        print(f"  {title}")
        print(f"{'=' * 70}")

    def summary(self, style: str = "slash", head: str = "") -> int:
        """打印结果行并返回退出码（0 全通过 / 1 有失败）。

        style: "slash" → 「通过 N 项 / 失败 M 项」（check_doc_counts --suites 的解析口径）
               "cn"    → 「通过 N 项，失败 M 项」
               "sum"   → 「汇总：N 通过 / M 失败」
               "plain" → 「通过 N / 失败 M」（api_token / smoke 等老脚本的原始形状）
        """
        p, f = len(self.passed), len(self.failed)
        line = {"slash": f"通过 {p} 项 / 失败 {f} 项",
                "cn": f"通过 {p} 项，失败 {f} 项",
                "sum": f"汇总：{p} 通过 / {f} 失败",
                "plain": f"通过 {p} / 失败 {f}"}.get(style)
        if line is None:
            raise ValueError(f"未知 style={style!r}（可用 slash / cn / sum / plain）")
        print(f"\n{head}{line}")
        if f:
            print("失败项：", *[f"{lab} | {det}" for lab, det in self.failed], sep="\n  - ")
            return 1
        print("全部通过 ✅")
        return 0


_DEFAULT = Checker()

#: 兼容仓库既有的「模块级 PASS/FAIL 列表」写法（from _harness import PASS, FAIL）
PASS: list[str] = _DEFAULT.passed
FAIL: list[tuple[str, str]] = _DEFAULT.failed


def check(label: str, ok: bool, detail: str = "") -> bool:
    return _DEFAULT.check(label, ok, detail)


def section(title: str) -> None:
    _DEFAULT.section(title)


def summary(style: str = "slash", head: str = "") -> int:
    return _DEFAULT.summary(style=style, head=head)


def info(msg: str) -> None:
    """进度行（不断言、不计数）—— 与 check 同一套输出缩进风格。

    bark / scheduler 原先各有一份本地实现（2026-10-27 收进本层）。
    """
    print(f"  ·  {msg}")


# ==================================================================
# 4. pytest 分层标记（供 conftest.py 自动打标，规则一处生效）
# ==================================================================
_INSTANCE_RE = re.compile(r"\bsubprocess\.Popen\s*\(|\bstart_temp_backend\s*\(")
#: 中间层判据是「**真的 boot 应用**」：app.main（装配根）或 TestClient。
#: ⚠️ 不能写成宽泛的 from app —— tx_types / module_settings / plans_schedule / ai_acp_runner
#: 这类护栏只 import 被检的子模块（domain / db.models / services.acp），不 boot 应用、不碰
#: 数据库、不起进程，它们属于 static。2026-10-27 首版就写成宽泛的 app，结果 static 恒为 0、
#: 16 份全挤进 inproc —— 分层标签要区分得开才有意义。
_APP_RE = re.compile(r"^\s*from\s+app\.main\b|^\s*import\s+app\.main\b"
                     r"|^\s*from\s+fastapi\.testclient\b|^\s*import\s+fastapi\.testclient\b", re.M)


def classify_for_pytest(source: str) -> str:
    """按依赖给测试模块分层，不维护名单（名单一定会漏）。

    - instance：真起进程（自起临时实例，彼此不得并行）
    - inproc：boot 了 app.main / 用 TestClient（临时库，不起真实端口）
    - static：其余 —— 纯源码 / AST 护栏 / 进程内不 boot 应用的单测
    """
    if _INSTANCE_RE.search(source):
        return "instance"
    if _APP_RE.search(source):
        return "inproc"
    return "static"
