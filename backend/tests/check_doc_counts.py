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

参与断言的文档（`docs/` 2026-10-05 重组为四层，只有「已实施」的层受约束）：
    - `README.md`（根，门面）
    - `docs/README.md`（总索引）
    - `docs/架构/{后端架构, 前端架构, 模块化架构}.md`
    - `docs/核心/分类与账户统一模型.md`
    - `docs/核心/PWA 与离线策略.md`
    - `docs/核心/核心账务系统.md`、`docs/模块/README.md`、`docs/模块/投资模块.md`
    - `frontend/README.md`、`backend/tests/README.md`、`backend/app/README.md`
    - `backend/app/{core, db, repositories, routers, services}/README.md`
    `docs/待开发/**`（未实施的设计稿）**故意不参与 CHECKS** ——
    它不承诺与代码一致，钉死只会逼着人把规划稿改得不像规划。
    原 `docs/归档/**`（一次性快照）已于 2026-10-05 整层移除。

🚨 **`docs/架构/前后端架构图.html` 暂不参与断言**（2026-10-04 起）—— 该文件正在人工完善中，
CHECKS 与 FORBIDDEN 里指向它的条目已全部移除，避免「人工改到一半被脚本判红」。
它抄了同一批数字（接口面 / js 模块数 / 动作表 / store 计数 / 视图数），
**完善完请把条目加回来**（从 git 历史里取即可），否则它会重新变成无人管的腐烂点。

    ⚠️ 搬运 / 重命名文档时，必须同步本文件的 `CHECKS` 与 `FORBIDDEN` 路径，以及 `docs/README.md` 的索引。
    📌 2026-10-05 `docs/` 重组（`说明文档/` 拆成 `架构/` + `核心/`、`专项设计/` 与 `归档/` 移除、
    架构图搬进 `架构/`）时，本文件已同步过一次路径 —— 那次 27 项失败全部是路径失效导致的，
    唯一的真计数漂移是 `app.js` 296 → 300 行。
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
    """可变容器（`new Set` / `new Map` / `{}` / `[]`）——**不含只读查找表**。

    🚨 **`readonly` 里必须逐个列全只读表，漏一个就虚增**。这两个都是
    **字面量常量数组、全项目只被 `.includes()` 读**，从不被改：

    - `WORTH_NATURES`（`['asset', 'liability']`）
    - `NON_FUNDING_ASSET_TYPES`（`['prepaid', 'fixed', 'intangible']`）

    ⚠️ 后者是**后加的**，而当时只把 `WORTH_NATURES` 排除了 ⇒ 容器数从 **7 虚增到 8**，
    还顺着这个错值改了 `frontend/README.md` / `前端架构.md` / `store.js` 注释三处文档。
    **是架构图那处「7 个可变容器」对，文档错。** 真值 = 7：
    `TX_SEL` / `TRASH_SEL` / `RECON_SEL`（3 个 `Set`）+ `PAGE_IDS` /
    `INVEST_KIND_FILTER` / `TX_FILTER` / `STAT_FILTER`（4 个可变对象）。

    判据：**「全项目只读」= 该名字除定义行外，只出现在 `.includes(...)` 一类只读调用里。**
    加新容器时若拿不准，先 `grep` 它的名字看有没有赋值点。
    """
    src = read("frontend/js/core/store.js")
    hits = re.findall(r"^export const ([A-Za-z_$][\w$]*)\s*=\s*(?:new (?:Set|Map)\(|\[|\{)",
                      src, re.M)
    readonly = {"WORTH_NATURES", "NON_FUNDING_ASSET_TYPES"}
    return len([h for h in hits if h not in readonly])


def truth_catalog_list(name: str, key: str) -> int:
    """数 `frontend/js/core/catalog.js` 里某个表（`VIEWS` / `SETTINGS_TABS`）的条目数。

    数的是「值域里带 `{ v:` / `{ t:` 的行」，注释块与 `hidden` 标记都不影响 ——
    但**含 `hidden: true` 的视图照样计入**（它是 `VIEWS` 的成员，只是不进侧栏）。
    """
    src = read("frontend/js/core/catalog.js")
    m = re.search(rf"^export const {name} = \[(.*?)^\];", src, re.S | re.M)
    if not m:
        raise ValueError(f"catalog.js 里找不到 {name}（改名了？同步本函数与文档）")
    return len(re.findall(rf"\{{\s*{key}:", m.group(1)))


def truth_views() -> int:
    return truth_catalog_list("VIEWS", "v")


def truth_settings_tabs() -> int:
    return truth_catalog_list("SETTINGS_TABS", "t")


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
    """`core-no-modules` 契约 `source_modules` 里的**核心层包数**（文档里那个「6」）。

    只数 `app.<一层>` 形式，并且**只扫这一条契约**。
    `modules-no-cross` 契约的源码是 `app.modules.personal` 这种**两层包**，故意不计入 ——
    「核心六层必须逐个列全」与「功能模块之间互不依赖」是两件事，混进同一个数里，
    将来加一个功能模块就会让这个 6 无故漂移，而它跟文档里那句话毫无关系。
    """
    src = read("backend/setup.cfg")
    m = re.search(r"\[importlinter:contract:core-no-modules\](.*?)(?=\n\[|\Z)", src, re.S)
    if not m:
        raise ValueError("setup.cfg 里找不到 core-no-modules 契约（改名了？同步本函数与文档）")
    # 只数 ``source_modules`` 那一段：同一节里还有 ``forbidden_modules = app.modules``，
    # 把两者一起数会得到 7 —— 而文档那句「这 6 个包必须逐个列全」说的是源端。
    block = re.search(r"source_modules =\n((?:    app\.\w+\n?)+)", m.group(1))
    if not block:
        raise ValueError("core-no-modules 契约里找不到 source_modules（格式变了？）")
    return len(re.findall(r"^    app\.\w+$", block.group(1), re.M))


def truth_core_ignores() -> int:
    """`core-no-modules` 契约 `ignore_imports` 里的**有效豁免条数**（缩进行，`;` 注释不计）。

    它与 `truth_contract_packages` 是同一节里的两个数：那个数 `source_modules`（6 个包），
    这个数 `ignore_imports`（豁免）。含义不同、会各自独立漂移，所以分开钉。

    2026-10-05 新增 `services/backup.py:194` 那处豁免时，这个数从 3 涨到 4 ——
    而 `模块化架构.md` §6.1 贴着的那段「逐字片段」没跟（§6.3 改了、§6.1 没改）。
    这正是本项目栽过两次的老病：**配置加了豁免、逐字片段停在旧条数**，而 lint 照样绿。
    """
    src = read("backend/setup.cfg")
    m = re.search(r"\[importlinter:contract:core-no-modules\](.*?)(?=\n\[|\Z)", src, re.S)
    if not m:
        raise ValueError("setup.cfg 里找不到 core-no-modules 契约（改名了？同步本函数与文档）")
    block = re.search(r"ignore_imports =\n((?:[ \t]+\S.*\n?)+)", m.group(1))
    if not block:
        raise ValueError("core-no-modules 契约里找不到 ignore_imports（格式变了？）")
    return len([ln for ln in block.group(1).splitlines()
                if ln.strip() and not ln.lstrip().startswith(";")])


def doc_core_ignores() -> int:
    """`模块化架构.md` §6.1 那段逐字片段里抄的 `core-no-modules` 豁免条数。

    刻意按「`app.services.X -> app.modules.Y`」这个**箭头形式**数，而不去抠中文的
    「三条 / 四条」：中文数字正则一改就假绿，而「片段里少抄一行」恰是历史上真出过的错。
    只扫第一个 ```ini 围栏（§6.1 的 setup.cfg 片段），不波及 §6.2 的独立性契约片段。
    """
    src = read("docs/架构/模块化架构.md")
    m = re.search(r"```ini\n\[importlinter\](.*?)```", src, re.S)
    if not m:
        raise ValueError("模块化架构.md 里找不到 §6.1 的 ```ini 片段（写法变了？）")
    return len(re.findall(r"app\.services\.\w+ -> app\.modules\.\w+\.\w+", m.group(1)))


def truth_app_js_lines() -> int:
    """前端入口 `app.js` 的行数。"""
    return len(read("frontend/js/app.js").splitlines())


def truth_app_dirs() -> int:
    """`backend/app/` 下的**功能层目录**数（`main.py` 是组装根，不计；`__pycache__` 不算）。"""
    return len([p for p in (ROOT / "backend/app").iterdir()
                if p.is_dir() and not p.name.startswith("__")])


def truth_category_presets() -> int:
    """个人侧分类预设条目数（`CATEGORY_TREE` 里的 `id` 个数）。"""
    src = read("backend/app/modules/personal/domain/catalog.py")
    m = re.search(r"^CATEGORY_TREE[^=]*=\s*\[(.*?)^\]", src, re.S | re.M)
    if not m:
        raise ValueError("catalog.py 里找不到 CATEGORY_TREE")
    return len(re.findall(r"[\"']id[\"']\s*:", m.group(1)))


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
    # ==================================================================
    # 期望值 = 2026-10-04 晚实测。**改代码后必须重新实测回写，不要按旧值加增量。**
    # 复核命令见各 truth_ 函数的 docstring；接口面用
    #   python -c "from app.main import app; s=app.openapi()['paths']; print(len(s), ...)"
    # ==================================================================
    ("接口路径数", 115, None,
     doc_single("backend/app/routers/README.md", r"接口总览（路径 (\d+) 条", "routers 路径数")),
    ("接口操作数", 157, None,
     doc_single("backend/app/routers/README.md", r"/ 操作 (\d+) 个）", "routers 操作数")),
    ("后端冒烟断言数", 980, None,
     doc_single("backend/tests/README.md", r"通过 (\d+) 项 / 失败 0 项", "smoke 断言数")),
    ("前端 e2e 断言数", 254, None,
     doc_single("frontend/README.md", r"通过 (\d+) 项 / 失败 0 项", "e2e 断言数")),

    ("前端 js 模块数（frontend）", 76, truth_js_modules,
     doc_single("frontend/README.md", r"^js/\s+共 (\d+) 个模块", "frontend js 模块数")),
    ("前端 js 模块数（docs 索引）", 76, truth_js_modules,
     doc_single("docs/README.md", r"（(\d+) 个模块", "docs 索引模块数")),
    ("前端 js 模块数（docs 架构）", 76, truth_js_modules,
     doc_single("docs/架构/前端架构.md", r"共 (\d+) 个模块", "前端架构模块数")),

    ("动作表条目数（根 README）", 106, truth_actions,
     doc_single("README.md", r"动作表（(\d+) 条）", "根 README 动作表")),
    ("动作表条目数（frontend）", 106, truth_actions,
     doc_single("frontend/README.md", r"处理函数（(\d+) 条）", "frontend 动作表")),

    ("store 可变全局数", 31, truth_store_globals,
     doc_single("frontend/README.md", r"\*\*(\d+) 个可变全局", "frontend store 全局")),
    ("store 可变容器数", 7, truth_store_containers,
     doc_single("frontend/README.md", r"\d+ 个可变全局 \+ (\d+) 个可变容器", "frontend store 容器")),
    ("store setter 数", 29, truth_store_setters,
     doc_single("frontend/README.md", r"只有 \*\*(\d+) 个 setter", "frontend store setter")),

    ("数据表数", 20, truth_tables,
     doc_single("backend/app/db/README.md", r"\*\*(\d+) 张业务表\*\*", "db 表数")),
    ("方言能力位字段数", 6, truth_capability_fields,
     doc_single("backend/app/db/README.md", r"能力位\*\*共 (\d+) 个字段\*\*", "方言能力位")),
    ("仓储数", 18, truth_repositories,
     doc_single("backend/app/repositories/README.md", r"\*\*(\d+) 个具体仓储", "仓储数")),
    ("get_singleton 调用点", 35, truth_get_singleton,
     doc_single("backend/app/repositories/README.md", r"真实调用点是 \*\*(\d+) 处", "get_singleton")),
    ("parse_date 调用点", 11, truth_parse_date,
     doc_single("backend/app/core/README.md", r"\*\*(\d+) 处调用\*\*", "parse_date")),
    ("根科目数", 5, truth_root_accounts,
     doc_single("backend/app/services/README.md",
                r"`seed_root_accounts`\*\*（补齐 (\d+) 个根科目", "根科目数")),
    ("系统科目数", 3, truth_system_accounts,
     doc_single("backend/app/services/README.md",
                r"`SYSTEM_ACCOUNTS` 里的 \*\*(\d+) 个系统科目", "系统科目数")),
    ("import-linter 包数", 6, truth_contract_packages,
     doc_single("docs/架构/模块化架构.md", r"这 (\d+) 个包", "契约包数")),
    ("core-no-modules 豁免条数", 4, truth_core_ignores, doc_core_ignores),

    # ---- 根 README：同一批事实的第二处抄写点 ----
    ("前端 js 模块数（根 README）", 76, truth_js_modules,
     doc_single("README.md", r"零构建 · (\d+) 个模块", "根 README 模块数")),
    ("app.js 行数（根 README）", 300, truth_app_js_lines,
     doc_single("README.md", r"app\.js\s+入口（(\d+) 行）", "根 README app.js 行数")),
    ("接口路径数（根 README）", 115, None,
     doc_single("README.md", r"HTTP 边界\s+→ (\d+) 路径", "根 README 路径数")),
    ("接口操作数（根 README）", 157, None,
     doc_single("README.md", r"路径 / (\d+) 操作", "根 README 操作数")),

    # ---- 分层 / 目录数 ----
    ("app/ 功能层目录数", 8, truth_app_dirs,
     doc_single("backend/app/README.md", r"分成 (\d+) 个目录", "app 目录数")),
    ("功能层数（后端架构）", 8, truth_app_dirs,
     doc_single("docs/架构/后端架构.md", r"九个单元：\*\*(\d+) 个功能层", "功能层数")),

    # ---- 前端架构.md 里的 store 计数（与 frontend/README.md 是同一组事实，两处都得对）----
    ("store 可变全局数（前端架构）", 31, truth_store_globals,
     doc_single("docs/架构/前端架构.md",
                r"(\d+) 个可变全局 \+ \d+ 个可变容器", "前端架构可变全局")),
    ("store 可变容器数（前端架构）", 7, truth_store_containers,
     doc_single("docs/架构/前端架构.md",
                r"\d+ 个可变全局 \+ (\d+) 个可变容器", "前端架构可变容器")),

    # ---- 个人侧分类预设 ----
    ("分类预设数", 27, truth_category_presets,
     doc_single("docs/核心/分类与账户统一模型.md", r"(\d+) 个分类预设", "分类预设数")),

    # ---- 视图数（VIEWS：15 = 12 进侧栏 + 3 hidden）----
    ("视图数（PWA 文档）", 15, truth_views,
     doc_single("docs/核心/PWA 与离线策略.md",
                r"把 (\d+) 个视图全静态引入", "PWA 视图数")),

    # ---- 设置页标签数（SETTINGS_TABS）----
    ("设置页标签数（frontend）", 9, truth_settings_tabs,
     doc_single("frontend/README.md",
                r"(\d+) 个设置标签", "frontend 标签数")),
    ("设置页标签数（前端架构）", 9, truth_settings_tabs,
     doc_single("docs/架构/前端架构.md",
                r"\+ (\d+) 个设置标签", "前端架构标签数")),
    ("设置页标签数（后端架构）", 9, truth_settings_tabs,
     doc_single("docs/架构/后端架构.md",
                r"`SETTINGS_TABS` 声明（现 (\d+) 个", "后端架构标签数")),

    # ---- 动作表条数 ----
    ("动作表条数（前端架构）", 106, truth_actions,
     doc_single("docs/架构/前端架构.md",
                r"动作表：(\d+) 条动作", "前端架构动作表")),
    ("动作表条数（frontend 兜底句）", 106, truth_actions,
     doc_single("frontend/README.md",
                r"点不到全部 (\d+) 个动作", "frontend 动作表兜底")),

    # ---- 前端 e2e 断言数：除 frontend/README.md 之外还有两个抄写点 ----
    ("前端 e2e 断言数（docs 索引）", 254, None,
     doc_single("docs/README.md", r"\*\*(\d+) 项断言\*\*", "docs 索引 e2e 数")),
    ("前端 e2e 断言数（前端架构）", 254, None,
     doc_single("docs/架构/前端架构.md", r"\*\*(\d+) 项断言\*\*", "前端架构 e2e 数")),

    # ---- 前端 js 模块数：前端架构.md 里的「find 结果」也是抄写点 ----
    ("前端 js 模块数（前端架构 · find 结果）", 76, truth_js_modules,
     doc_single("docs/架构/前端架构.md", r"wc -l` = (\d+)", "前端架构 find 数")),
]

# ----------------------------------------------------------------------
# 旧值残留：这些数字**曾经写错过、已经改对**。它们再冒出来，说明有人照着旧文档抄了一遍。
# 只做「零命中」断言 —— 不关心它落在哪一句，出现即错。
#
# 为什么要有这一条：上面那些 `doc_single` 只钉住「一处权威写法」，
# 而 `前后端架构图.html` 这类文件把同一个事实抄了十几遍，
# 逐个加正则是维护噩梦。**清一遍 + 禁止回流**比逐处断言更耐用。
# ----------------------------------------------------------------------
FORBIDDEN = [
    ("README.md",
     r"4[24] 个?模块|56 路径|81 操作|57 路径|82 操作|165 项|651 条|675 项|726 项|69 条|183 项",
     "旧计数"),

    ("docs/架构/前端架构.md", r"2[24] 个可变全局|754 行|350 行", "旧计数"),
    ("docs/核心/分类与账户统一模型.md", r"23 个分类预设", "旧分类预设数"),
    ("docs/架构/后端架构.md", r"七个是功能层|八个单元", "旧分层单元数"),
    ("docs/README.md", r"4575", "旧 legacy 行数 4575"),
    ("docs/README.md", r"\|\s*`#/positions`\s*\|", "旧「持仓」页路由行（已改为 #/investment）"),

    ("docs/架构/后端架构.md", r"持仓页|「持仓」页", "旧「持仓」页名（已改为投资页）"),

    ("frontend/manifest.webmanifest", r"#/positions", "旧 PWA 快捷方式地址（已改为 #/investment）"),

    ("backend/app/README.md", r"分成 7 个目录", "旧目录数 7"),

    # ------------------------------------------------------------------
    # 2026-09-16 晚复查补上的一组。
    # 上一批 FORBIDDEN 只禁了「架构图里的旧值」，结果 `183 项断言` / `69 条` / `24 个可变全局` /
    # `44 个模块` / `11 个视图` / `8 个设置标签` / `57-82` 全部从缝里溜过去 ——
    # 四个文件仍写着旧值而脚本全绿。**禁止回流要按「事实」禁，不能按「文件」禁。**
    # ------------------------------------------------------------------
    ("docs/README.md", r"183 项", "旧 e2e 断言数 183"),
    ("docs/架构/前端架构.md", r"183 项", "旧 e2e 断言数 183"),
    ("backend/tests/README.md", r"前端 183|183、", "旧 e2e 断言数 183"),
    ("frontend/README.md", r"8 个设置标签|69 个动作", "旧设置标签数 8 / 旧动作表 69"),
    ("docs/架构/前端架构.md", r"8 个设置标签|= 44", "旧设置标签数 8 / 旧模块数 44"),
    ("docs/架构/后端架构.md", r"声明（现 8 个", "旧设置标签数 8"),
    ("docs/核心/PWA 与离线策略.md", r"44 个模块|11 个视图|57 条|82 个",
     "旧模块数 44 / 旧视图数 11 / 旧接口计数 57-82"),
    ("backend/tests/README.md", r"57/82", "旧接口计数 57/82"),
    # ⚠️ 只禁旧**全局**数（22）。容器数「8」是**当前真值**（实测 8），
    # 当年「22 + 8」里的 8 恰好与今天相同 —— 把 8 一起禁会把正确的当前值判红。
    # 教训：FORBIDDEN 按事实禁，**且要逐个数字确认它真的过时了**，
    # 「同一条旧记录里的两个数」可能一个过时一个没过时。
    ("frontend/js/core/store.js", r"22 个可变全局", "旧 store 可变全局数 22（容器数 8 是当前真值，不禁）"),

    # ------------------------------------------------------------------
    # 「文档里写了、代码里根本没有」的符号：真名见右侧说明，一次都不许再出现。
    # 这类比计数漂移更毒 —— 计数错了只是数字难看，符号错了会让改代码的人**照着不存在的函数找**。
    # ------------------------------------------------------------------
    ("backend/app/README.md", r"ensure_bootstrapped",
     "失效符号 ensure_bootstrapped（真名 main.py::_bootstrap）"),
    ("backend/app/services/README.md", r"ensure_bootstrapped",
     "失效符号 ensure_bootstrapped（真名 main.py::_bootstrap）"),
    ("backend/app/services/README.md", r"seed_account_tree",
     "失效符号 seed_account_tree（服务层是 seed_root_accounts / 个人模块是 seed_personal_category_tree）"),
    ("docs/架构/后端架构.md", r"ensure_bootstrapped",
     "失效符号 ensure_bootstrapped（真名 main.py::_bootstrap）"),
    ("docs/核心/分类与账户统一模型.md", r"seed_account_tree",
     "失效符号 seed_account_tree（真名 seed_personal_category_tree）"),
    ("README.md", r"58 路径|83 操作|103 路径|144 操作|75 个模块|96 条",
     "旧接口面 / js 模块数 / 动作表条数"),
    ("frontend/README.md", r"51 个模块|75 个模块|73 个动作|96 个动作|10 个主菜单",
     "旧 js 模块数 / 动作表条数 / 主菜单数"),
    ("docs/README.md", r"51 个模块|75 个模块|207 项断言|183 项断言",
     "旧 js 模块数 / e2e 断言数"),
    ("docs/架构/前端架构.md",
     r"51 个模块|75 个模块|73 条动作|96 条动作|207 项断言|183 项断言|9 个一级视图",
     "旧 js 模块数 / 动作表 / e2e 断言数 / 视图数"),
    ("docs/架构/后端架构.md",
     r"58 路径|83 操作|103 路径|144 操作|10 个一级菜单|39 路径",
     "旧接口面 / 一级菜单数"),
    ("docs/核心/PWA 与离线策略.md",
     r"75 个模块|51 个模块|14 个视图|10 个视图|11 个视图",
     "旧 js 模块数 / 视图数"),
    ("docs/架构/模块化架构.md",
     r"五个可关停模块|18 个路由模块",
     "旧可关停模块数（现 6 个）/ 路由模块数（现 23 个）"),
    ("docs/核心/核心账务系统.md",
     r"81 路径|114 操作|89 路径|125 操作|103 路径|144 操作|13 个仓储|15 个一级菜单",
     "旧接口面 / 仓储数"),
    ("docs/模块/README.md",
     r"89 路径|125 操作|81 路径|114 操作|五模块合计|五个可关停模块",
     "旧接口面 / 可关停模块数"),
    ("docs/模块/投资模块.md", r"81 路径|114 操作|四模块全开",
     "旧接口面 / 全开态模块数"),
    ("backend/app/db/README.md", r"19 张表|14 张表", "旧表数"),
    ("backend/app/repositories/README.md", r"17 个具体仓储|13 个具体仓储",
     "旧仓储数"),
    ("backend/app/routers/README.md",
     r"接口总览（路径 (?:58|103|89|81) 条|/ 操作 (?:83|144|125|114) 个）",
     "旧接口面"),
    ("backend/tests/README.md", r"103/144|58/83|89/125|81/114",
     "旧接口面"),
    ("backend/app/core/README.md", r"五个可关停模块", "旧可关停模块数"),
    ("backend/app/README.md", r"五个可关停模块|五个可关停功能模块",
     "旧可关停模块数"),

    # ---- 已删接口 / 已删符号：真实端点已改名的，一次都不许再出现 ----
    ("backend/app/routers/README.md", r"/api/recurring/\{id\}/pause|/api/recurring/\{id\}/resume",
     "已删端点 pause / resume（真身是 toggle 与 execute）"),
    ("backend/app/modules/recurring/README.md",
     r"advance_next_date|should_execute|\bis_due\b|run_once",
     "已删符号（排期推算真身是 domain/plans.py::calculate_next_date；本模块无 run_once）"),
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
    check("OpenAPI 路径数", paths == 115, f"实测 {paths}，文档写 115")
    check("OpenAPI 操作数", ops == 157, f"实测 {ops}，文档写 157")


def check_forbidden() -> None:
    """旧值回流检查：`FORBIDDEN` 里的正则必须**零命中**。"""
    for rel, pattern, label in FORBIDDEN:
        try:
            hits = re.findall(pattern, read(rel))
        except FileNotFoundError:
            check(f"旧值残留 · {label}", False, f"{rel} 不存在（文档被搬走了？同步 FORBIDDEN）")
            continue
        check(f"旧值残留 · {label}（{rel}）", not hits,
              f"命中 {len(hits)} 处：{hits[:5]}")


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

    check_forbidden()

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
