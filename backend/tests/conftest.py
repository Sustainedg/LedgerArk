# AI生成
"""pytest 全局前置。

两件事，都在 pytest 收集任何测试模块之前/之时完成：

1. **把库指到临时处**（本文件原本的唯一职责）—— 不这么做的后果见 _tmpdb.py 的说明：
   测试脚本会把夹具写进用户的真实 data/ledger.db（实测发生过一次 22 个账号），而且
   全程不报错。
2. **按依赖给每个用例自动打分层标记**（2026-10-27 分层）—— static / inproc / instance
   三类，规则只有一份实现（_harness.classify_for_pytest），所以不会出现「名单忘了更新」
   导致某份脚本掉出分层。标记让「谁必须串行」从散文变成机器可读：
   cd backend && pytest -m instance 就是那一组（**彼此不得并行**）。
"""
from __future__ import annotations

import pathlib
import sys

_TESTS_DIR = pathlib.Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from _tmpdb import ensure_temp_db_env  # noqa: E402

ensure_temp_db_env()


def pytest_report_header(config):  # noqa: ARG001
    """把三层归属（含 pytest 收集不到的那组脚本）直接印在 pytest 头部。

    为什么光有 marker 不够：instance 族（smoke / e2e / enterprise / report_*）**没有
    def test_**，pytest 根本不收集它们 ⇒ 标记贴不到、-m instance 也选不出来。串行约束
    （「自起临时实例的脚本彼此不得并行」）此前只写在 README 的散文里，并行跑出来的是
    「90 秒内没起来」的假红而不是「你不该这么跑」。这里在会话开始时把名单算出来印一次。
    """
    from _harness import classify_for_pytest  # noqa: E402

    roots = [pathlib.Path(__file__).resolve().parent,
             pathlib.Path(__file__).resolve().parents[2] / "frontend" / "tests"]
    buckets: dict[str, list[str]] = {"static": [], "inproc": [], "instance": []}
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*_test.py")):
            try:
                kind = classify_for_pytest(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            buckets[kind].append(path.name)
    lines = ["测试分层：static {} / inproc {} / instance {}".format(
        len(buckets["static"]), len(buckets["inproc"]), len(buckets["instance"]))]
    for kind in ("instance", "inproc", "static"):
        if buckets[kind]:
            lines.append(f"  {kind}: " + ", ".join(buckets[kind]))
    return lines


def pytest_collection_modifyitems(config, items):  # noqa: ARG001
    """按依赖打标：instance（起进程）/ inproc（import app）/ static（都不是）。

    规则在 _harness.classify_for_pytest 里 —— 这里只负责「把它贴到用例上」。
    读每个文件一次（同文件多条用例只读一次）。
    """
    import pytest  # 只在这个钩子里需要：没装 pytest 时脚本照常直接跑

    from _harness import classify_for_pytest  # noqa: E402

    cache: dict[str, str] = {}
    for item in items:
        path = pathlib.Path(str(getattr(item, "path", None) or item.fspath))
        kind = cache.get(str(path))
        if kind is None:
            try:
                kind = classify_for_pytest(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            cache[str(path)] = kind
        item.add_marker(getattr(pytest.mark, kind))
