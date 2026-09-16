#!/usr/bin/env python3
"""文档计数断言：把「文档里写死的数字」变成可执行的检查。

由来：这个项目的类型账（接口路径 / 操作数、断言条数、模块数、调用点数）**全都栽过跟头** ——
`routers/README.md` 自己就控诉过「这里曾长期挂着错值（288 / 276 / 470 / 501 都出现过）」，
`frontend/README.md` 甚至把错误的 110 标注成「实测」，`docs/README.md` 的「38 个文件」
与根 README 的「42 模块」长期自相矛盾。

问题的根因不是「某个人写错了」，而是**这些数字只能靠人肉去数**，而数的人很容易
「按旧值加上这次新增」而不是重新数一遍。于是这个脚本把两端都钉住：

1. **代码事实**：从源码算出真实值；
2. **文档声明**：用正则从文档里抠出它写的值；
3. 两者都必须等于下表里的 `expected` —— 任意一端漂移都报错。

用法：
    python tests/check_doc_counts.py            # 全部检查（含 OpenAPI）
    python tests/check_doc_counts.py --no-api   # 跳过 OpenAPI（未装依赖时也能查静态计数）

退出码：0 = 全对；1 = 有漂移。

参与断言的文档（`docs/` 按状态分了三层，只有「说明文档」这层受约束）：
    - `docs/README.md`（总索引）
    - `docs/说明文档/{前端架构,分类与账户统一模型,模块化架构}.md`
    `docs/待开发/**`（未实施的设计稿）与 `docs/归档/**`（一次性快照）**故意不参与** ——
    它们不承诺与代码一致，钉死只会逼着人把规划稿改得不像规划。
    ⚠️ 搬运/重命名文档时，必须同步本文件 `CHECKS` 里的路径与 `docs/README.md` 的索引。
"""
from __future__ import annotations

import argparse
import os
import pathlib
import re
import subprocess
import sys
import tempfile

BACKEND = pathlib.Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent

PASS: list[str] = []
FAIL: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(label if ok else f"{label} | {detail}")


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def grep_count(rel: str, pattern: str, flags: int = 0) -> int:
    """在文件里数「正则命中次数」——注意用 finditer 而不是 len(split)，
    因为同一行里可能出现两次（如 `parse_date(a), parse_date(b)`）。"""
    return len(re.findall(pattern, read(rel), flags))


def py_files(rel_dir: str) -> list[pathlib.Path]:
    return sorted((ROOT / rel_dir).rglob("*.py"))


# ----------------------------------------------------------------------
# 每个条目：(标题, 期望值, 取代码事实的函数, 取文档声明的函数)
# ----------------------------------------------------------------------
def truth_js_modules() -> int:
    return len(list((ROOT / "frontend/js").rglob("*.js")))


def truth_actions() -> int:
    """动作表条目数：`buildActions` 里 return 的那个对象字面量的键数。"""
    src = read("frontend/js/actions.js")
    start = src.find("return {")
    if start < 0:
        raise ValueError("actions.js 里找不到 `return {`")
    end = src.find("\n  };", start)
    body = src[start:] if end < 0 else src[start:end]
    return len(re.findall(r"^    (?:'([^']+)'|([A-Za-z_$][\w$-]*))\s*:", body, re.M))


def truth_store_globals() -> int:
    return grep_count("frontend/js/core/store.js", r"^export let ", re.M)


def truth_store_setters() -> int:
    return grep_count("frontend/js/core/store.js", r"^export function set", re.M)


def truth_store_containers() -> int:
    """可变容器（`new Set` / `new Map` / `{}` / `[]`）——**不含** `WORTH_NATURES` 这类
    只读查找表。判据与 `frontend/README.md`「状态」一节的表一致。"""
    src = read("frontend/js/core/store.js")
    hits = re.findall(r"^export const ([A-Za-z_$][\w$]*)\s*=\s*(?:new (?:Set|Map)\(|\[|\{)",
                      src, re.M)
    readonly = {"WORTH_NATURES"}
    return len([h for h in hits if h not in readonly])


def truth_tables() -> int:
    return grep_count("backend/app/db/models.py", r"^    __tablename__", re.M)


def truth_repositories() -> int:
    """具体仓储类 = repos.py 里全部 class − 中间基类 − 聚合门面。"""
    classes = re.findall(r"^class (\w+)", read("backend/app/repositories/repos.py"), re.M)
    skip = {"TaggedRepository", "Repositories"}
    return len([c for c in classes if c not in skip])


def truth_get_singleton() -> int:
    """`get_singleton()` 的真实**调用点**。

    不能用 `grep -rn … | wc -l`：那会把 `repositories/README.md` 自己那一行也算进去
    （得到 21）。这里只数 .py 里的调用，并排除定义处。
    """
    total = 0
    for path in py_files("backend/app"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "get_singleton()" in line and "def get_singleton" not in line:
                total += line.count("get_singleton()")
    return total


def truth_parse_date() -> int:
    """`parse_date` 的真实调用点（排除 `def` 与 import 行）。"""
    total = 0
    for path in py_files("backend/app"):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith(("from ", "import ")) or "def parse_date" in line:
                continue
            total += line.count("parse_date(")
    return total


def truth_root_accounts() -> int:
    return _count_catalog_list("ROOT_ACCOUNTS")


def truth_system_accounts() -> int:
    return _count_catalog_list("SYSTEM_ACCOUNTS")


def _count_catalog_list(name: str) -> int:
    """数一个 `list[dict]` 常量里的条目数（值形如 `{"id": ..., "name": ...}`）。"""
    src = read("backend/app/domain/catalog.py")
    m = re.search(rf"^{name}[^=]*=\s*\[(.*?)^\]", src, re.S | re.M)
    if not m:
        raise ValueError(f"catalog.py 里找不到 {name}")
    return len(re.findall(r"[\"']id[\"']\s*:", m.group(1)))


def truth_capability_fields() -> int:
    """`DialectCapabilities` 的字段数（含 `name` 之外的能力位）。"""
    src = read("backend/app/db/dialects.py")
    m = re.search(r"class DialectCapabilities:.*?(?=\n\nclass |\n\n# ---)", src, re.S)
    if not m:
        raise ValueError("dialects.py 里找不到 DialectCapabilities")
    fields = re.findall(r"^    (\w+):\s", m.group(0), re.M)
    return len([f for f in fields if f != "name"])


def truth_contract_packages() -> int:
    """setup.cfg 里 contract 的 `source_modules` 包数。"""
    src = read("backend/setup.cfg")
    contracts = re.findall(r"source_modules =\n((?:    app\.\w+\n)+)", src)
    return sum(len(re.findall(r"^    app\.\w+", block, re.M)) for block in contracts)


# ----------------------------------------------------------------------
# 文档声明（正则必须恰好抠出**一个**数字，否则视为写法变了、需要人来核对）
# ----------------------------------------------------------------------
def doc_single(rel: str, pattern: str, label: str):
    def get() -> int:
        hits = re.findall(pattern, read(rel), re.M)
        if len(hits) != 1:
            raise ValueError(
                f"{rel} 里 `{pattern}` 命中 {len(hits)} 处（期望 1 处）—— 文档写法变了，请人工核对")
        return int(hits[0])
    return get


CHECKS = [
    # (标题, 期望值, 代码事实, 文档声明)
    ("接口路径数", 57, None,
     doc_single("backend/app/routers/README.md", r"接口总览（路径 (\d+) 条", "routers 路径数")),
    ("接口操作数", 82, None,
     doc_single("backend/app/routers/README.md", r"/ 操作 (\d+) 个）", "routers 操作数")),
    ("后端冒烟断言数", 675, None,
     doc_single("backend/tests/README.md", r"通过 (\d+) 项 / 失败 0 项", "smoke 断言数")),
    ("前端 e2e 断言数", 183, None,
     doc_single("frontend/README.md", r"通过 (\d+) 项 / 失败 0 项", "e2e 断言数")),

    ("前端 js 模块数（frontend）", 44, truth_js_modules,
     doc_single("frontend/README.md", r"^js/\s+共 (\d+) 个模块", "frontend js 模块数")),
    ("前端 js 模块数（docs 索引）", 44, truth_js_modules,
     doc_single("docs/README.md", r"（(\d+) 个模块", "docs 索引模块数")),
    ("前端 js 模块数（docs 架构）", 44, truth_js_modules,
     doc_single("docs/说明文档/前端架构.md", r"共 (\d+) 个模块", "前端架构模块数")),

    ("动作表条目数（根 README）", 69, truth_actions,
     doc_single("README.md", r"动作表（(\d+) 条）", "根 README 动作表")),
    ("动作表条目数（frontend）", 69, truth_actions,
     doc_single("frontend/README.md", r"处理函数（(\d+) 条）", "frontend 动作表")),

    ("store 可变全局数", 24, truth_store_globals,
     doc_single("frontend/README.md", r"\*\*(\d+) 个可变全局", "可变全局数")),
    ("store 可变容器数", 7, truth_store_containers,
     doc_single("frontend/README.md", r"个可变全局 \+ (\d+) 个可变容器", "可变容器数")),
    ("store setter 数", 22, truth_store_setters,
     doc_single("frontend/README.md", r"只有 \*\*(\d+) 个 setter\*\*", "setter 数")),

    ("数据表数", 14, truth_tables,
     doc_single("backend/app/db/README.md", r"\| (\d+) 张表 \+ 3 张关联表 \|", "db 表数")),
    ("方言能力位字段数", 6, truth_capability_fields,
     doc_single("backend/app/db/README.md", r"\*\*(\d+) 个字段，与 `dialects\.py`", "能力位字段数")),
    ("仓储数", 13, truth_repositories,
     doc_single("backend/app/repositories/README.md", r"(\d+) 个具体仓储", "仓储数")),

    ("get_singleton 调用点", 21, truth_get_singleton,
     doc_single("backend/app/repositories/README.md", r"全项目 \*\*(\d+) 处调用\*\*",
                "get_singleton 调用点")),
    ("parse_date 调用点", 9, truth_parse_date,
     doc_single("backend/app/core/README.md", r"（\*\*(\d+) 处调用\*\*",
                "parse_date 调用点")),

    ("根科目数", 5, truth_root_accounts,
     doc_single("docs/说明文档/分类与账户统一模型.md", r"根科目（(\d+) 个）", "根科目数")),
    ("系统科目数", 3, truth_system_accounts,
     doc_single("docs/说明文档/分类与账户统一模型.md", r"系统科目（(\d+) 个）", "系统科目数")),

    ("import-linter 包数", 6, truth_contract_packages,
     doc_single("docs/说明文档/模块化架构.md", r"这 (\d+) 个包必须", "契约包数")),
]


def check_openapi() -> None:
    """接口路径 / 操作数：实测 `app.openapi()`。需要 fastapi 等依赖可导入。"""
    tmpdir = tempfile.mkdtemp(prefix="ledger_doc_counts_")
    env = dict(os.environ, LEDGER_DB_URL=f"sqlite+pysqlite:///{tmpdir}/probe.db")
    code = (
        "from app.main import app\n"
        "p = app.openapi()['paths']\n"
        "ops = sum(len([m for m in v if m in ('get','post','put','patch','delete')]) "
        "for v in p.values())\n"
        "print(len(p), ops)\n"
    )
    try:
        out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env,
                             capture_output=True, text=True, timeout=120)
    except Exception as exc:  # noqa: BLE001
        check("OpenAPI 路径/操作数", False, f"启动失败：{exc}")
        return
    if out.returncode != 0:
        tail = (out.stderr or "").strip().splitlines()[-1:] or [""]
        check("OpenAPI 路径/操作数", False, f"导入 app.main 失败：{tail[0]}")
        return
    try:
        paths, ops = (int(x) for x in out.stdout.split())
    except ValueError:
        check("OpenAPI 路径/操作数", False, f"无法解析输出：{out.stdout!r}")
        return
    check("OpenAPI 路径数", paths == 57, f"实测 {paths}，文档写 57")
    check("OpenAPI 操作数", ops == 82, f"实测 {ops}，文档写 82")


def main() -> None:
    ap = argparse.ArgumentParser(description="文档计数断言")
    ap.add_argument("--no-api", action="store_true", help="跳过 OpenAPI（需要 fastapi 依赖）")
    args = ap.parse_args()

    for title, expected, truth_fn, doc_fn in CHECKS:
        if truth_fn is not None:
            try:
                got = truth_fn()
            except Exception as exc:  # noqa: BLE001
                check(f"{title} · 代码", False, f"取值失败：{exc}")
            else:
                check(f"{title} · 代码", got == expected, f"实测 {got}，期望 {expected}")
        try:
            declared = doc_fn()
        except Exception as exc:  # noqa: BLE001
            check(f"{title} · 文档", False, str(exc))
        else:
            check(f"{title} · 文档", declared == expected,
                  f"文档写 {declared}，期望 {expected}")

    if not args.no_api:
        check_openapi()

    print(f"\n{'=' * 62}")
    print(f"  通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
    print("=" * 62)
    if FAIL:
        print("\n漂移明细：")
        for item in FAIL:
            print(f"  ✗ {item}")
        print("\n修法：文档写错了就改文档；计数本身变了就先改本脚本的 expected，再同步文档。")
        sys.exit(1)
    print("\n文档计数全部一致 ✅")


if __name__ == "__main__":
    main()
