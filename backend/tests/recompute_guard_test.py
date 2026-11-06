#!/usr/bin/env python3
"""T7/T13 护栏 · 全仓「清空 + 重建」只有一个实现，且所有调用点都显式传范围。

判据（任务拆解 T7 验收点 ①）
---------------------------
1. **唯一实现**：``JournalRepository.clear_lines()``（「清空派生行」）只允许出现在
   * ``app/services/recompute.py`` —— 唯一的重算入口；
   * ``app/services/ledger_maintenance.py`` —— ``_wipe_ledger`` 清账本数据（不是重算）。
   再冒出来一处「清空 + 重建」，这里立刻变红。
2. **调用点全部带范围**：所有 ``*rebuild_journal(...)`` 调用要么传了 ``scope``，
   要么在下面的白名单里逐条列名。落空 ⇒ 变红。
3. **判定只有一份**：全仓只有 ``app/domain/recompute.py`` 定义 ``resolve_scope``。
4. **反向验证（护栏的牙齿）**：把一份「第二处重算实现」喂给扫描函数 ⇒ 必须被识别。

用法::

    cd backend && python -m pytest tests/recompute_guard_test.py -q
    cd backend && python tests/recompute_guard_test.py
"""
from __future__ import annotations

import ast
import pathlib
import sys

from _harness import check, section, summary

APP = pathlib.Path(__file__).resolve().parents[1] / "app"

#: 允许「清空派生行」的文件（唯一实现 + 清账本数据），逐条列名。
CLEAR_LINES_WHITELIST: frozenset[str] = frozenset({
    "services/recompute.py",
    "services/ledger_maintenance.py",
})

#: 允许**不传范围**调用 rebuild_journal 的文件（失败安全 GLOBAL 的显式白名单）。
#: 当前为空 —— 每个调用点都显式传了范围（结账 / 清空 / 导入 / 播种各用自己的原因码）。
UNSCOPED_CALL_WHITELIST: frozenset[str] = frozenset()


def _py_files(root: pathlib.Path):
    return [p for p in root.rglob("*.py") if "__pycache__" not in str(p)]


def scan_clear_lines(sources: dict[str, str]) -> set[str]:
    """返回「调用了 clear_lines()」的文件集合（相对 app/ 的路径）。"""
    hits: set[str] = set()
    for rel, src in sources.items():
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else (
                    func.id if isinstance(func, ast.Name) else None)
                if name == "clear_lines":
                    hits.add(rel)
    return hits


def scan_unscoped_rebuild_calls(sources: dict[str, str]) -> set[str]:
    """返回「调用了 rebuild_journal 却没传范围」的文件集合。"""
    hits: set[str] = set()
    for rel, src in sources.items():
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else (
                func.id if isinstance(func, ast.Name) else None)
            if not name or not name.endswith("rebuild_journal"):
                continue
            if len(node.args) >= 2 or node.keywords:
                continue
            hits.add(rel)
    return hits


def scan_resolve_scope_defs(sources: dict[str, str]) -> set[str]:
    """核心层（``domain/`` + ``services/``）里定义 ``resolve_scope`` 的文件。

    只扫核心层：``modules/investment`` 恰好也有一个同名的**投资范围**判定，
    与重算无关 —— 把它算进来是误报，不是漏报（判定层的边界就是核心层）。
    """
    hits: set[str] = set()
    for rel, src in sources.items():
        if not (rel.startswith("domain/") or rel.startswith("services/")):
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name == "resolve_scope":
                    hits.add(rel)
    return hits


def _sources() -> dict[str, str]:
    return {str(p.relative_to(APP)): p.read_text(encoding="utf-8") for p in _py_files(APP)}


def run_checks() -> int:
    from _harness import FAIL as _FAIL

    before = len(_FAIL)
    srcs = _sources()

    clear = scan_clear_lines(srcs)
    extra = clear - CLEAR_LINES_WHITELIST
    check("清空派生行只出现在白名单文件", not extra, f"多出来的实现：{sorted(extra)}")
    missing = CLEAR_LINES_WHITELIST - clear
    check("唯一重算入口确实清空派生行", not missing, f"白名单里的文件没调用：{sorted(missing)}")

    unscoped = scan_unscoped_rebuild_calls(srcs)
    extra2 = unscoped - UNSCOPED_CALL_WHITELIST
    check("所有 rebuild_journal 调用点都显式传范围", not extra2,
          f"未传范围的调用点：{sorted(extra2)}")

    defs = scan_resolve_scope_defs(srcs)
    check("范围判定（核心层）只有一份实现", defs == {"domain/recompute.py"},
          f"定义处：{sorted(defs)}")

    # 反向验证：扫描函数必须有牙齿
    fake = {
        "services/evil.py": (
            "def rebuild_all(repos):\n"
            "    repos.journal.clear_lines()\n"
            "    rebuild_journal(repos)\n"
        ),
        "services/other.py": "def resolve_scope(a, b):\n    return a\n",
    }
    check("反向验证：第二处『清空 + 重建』必被识别",
          "services/evil.py" in scan_clear_lines(fake))
    check("反向验证：未传范围的调用必被识别",
          "services/evil.py" in scan_unscoped_rebuild_calls(fake))
    check("反向验证：重复的范围判定必被识别",
          scan_resolve_scope_defs(fake) == {"services/other.py"},
          str(scan_resolve_scope_defs(fake)))
    return len(_FAIL) - before


def test_single_recompute_implementation() -> None:
    assert run_checks() == 0


if __name__ == "__main__":
    section("T7 收口护栏（唯一重算实现 + 调用点全部带范围）")
    run_checks()
    raise SystemExit(summary(style="cn"))
