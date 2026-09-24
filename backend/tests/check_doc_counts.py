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
    - `README.md`（根，门面）、`前后端架构图.html`（可视化架构图 —— 它抄了同一批数字，
      所以必须一起钉；此前它一直没人管，正因为**不在 `.md` 扫描范围里**）
    - `docs/README.md`（总索引）
    - `docs/说明文档/{后端架构, 前端架构, 分类与账户统一模型, 模块化架构, PWA 与离线策略}.md`
    - `frontend/README.md`、`backend/tests/README.md`、`backend/app/README.md`
    - `backend/app/{core, db, repositories, routers}/README.md`
    `docs/待开发/**`（未实施的设计稿）与 `docs/归档/**`（一次性快照）**故意不参与 CHECKS** ——
    它们不承诺与代码一致，钉死只会逼着人把规划稿改得不像规划。
    但 **`FORBIDDEN` 对它们同样生效**：规划稿里「当前值」那一列抄的是活事实、引用的函数名
    也得真实存在。那不是「钉住规划」，只是把已知错值清出去。
    ⚠️ 搬运 / 重命名文档时，必须同步本文件的 `CHECKS` 与 `FORBIDDEN` 路径，以及 `docs/README.md` 的索引。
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


def truth_app_js_lines() -> int:
    """前端入口 `app.js` 的行数。"""
    return len(read("frontend/js/app.js").splitlines())


def truth_css_lines() -> int:
    """前端样式表 `css/style.css` 的行数。

    「不拆 CSS」这条决策的理由就写在行数上（见 `docs/说明文档/前端架构.md`
    的「明确不做的事」），所以它是个会被引用的活事实，不是随手一提 ——
    此前它没有任何断言看着，862 挂了很久没人发现。
    """
    return len(read("frontend/css/style.css").splitlines())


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
    ("接口路径数", 72, None,
     doc_single("backend/app/routers/README.md", r"接口总览（路径 (\d+) 条", "routers 路径数")),
    ("接口操作数", 103, None,
     doc_single("backend/app/routers/README.md", r"/ 操作 (\d+) 个）", "routers 操作数")),
    ("后端冒烟断言数", 853, None,
     doc_single("backend/tests/README.md", r"通过 (\d+) 项 / 失败 0 项", "smoke 断言数")),
    ("前端 e2e 断言数", 241, None,
     doc_single("frontend/README.md", r"通过 (\d+) 项 / 失败 0 项", "e2e 断言数")),

    ("前端 js 模块数（frontend）", 58, truth_js_modules,
     doc_single("frontend/README.md", r"^js/\s+共 (\d+) 个模块", "frontend js 模块数")),
    ("前端 js 模块数（docs 索引）", 58, truth_js_modules,
     doc_single("docs/README.md", r"（(\d+) 个模块", "docs 索引模块数")),
    ("前端 js 模块数（docs 架构）", 58, truth_js_modules,
     doc_single("docs/说明文档/前端架构.md", r"共 (\d+) 个模块", "前端架构模块数")),

    ("动作表条目数（根 README）", 80, truth_actions,
     doc_single("README.md", r"动作表（(\d+) 条）", "根 README 动作表")),
    ("动作表条目数（frontend）", 80, truth_actions,
     doc_single("frontend/README.md", r"处理函数（(\d+) 条）", "frontend 动作表")),

    ("store 可变全局数", 28, truth_store_globals,
     doc_single("frontend/README.md", r"\*\*(\d+) 个可变全局", "可变全局数")),
    ("store 可变容器数", 8, truth_store_containers,
     doc_single("frontend/README.md", r"个可变全局 \+ (\d+) 个可变容器", "可变容器数")),
    ("store setter 数", 26, truth_store_setters,
     doc_single("frontend/README.md", r"只有 \*\*(\d+) 个 setter\*\*", "setter 数")),

    ("数据表数", 15, truth_tables,
     doc_single("backend/app/db/README.md", r"\| (\d+) 张表 \+ 3 张关联表 \|", "db 表数")),
    ("方言能力位字段数", 6, truth_capability_fields,
     doc_single("backend/app/db/README.md", r"\*\*(\d+) 个字段，与 `dialects\.py`", "能力位字段数")),
    ("仓储数", 13, truth_repositories,
     doc_single("backend/app/repositories/README.md", r"(\d+) 个具体仓储", "仓储数")),

    ("get_singleton 调用点", 24, truth_get_singleton,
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

    # ---- 根 README 与可视化架构图：同一批事实的第二、第三处抄写点 ----
    # 这两处以前完全没人管：根 README 一度同时写着 42 与 44 个模块，
    # 而 `前后端架构图.html` 抄了 12 处旧值且不在 `.md` 扫描范围内，所以烂得最久。
    ("前端 js 模块数（根 README）", 58, truth_js_modules,
     doc_single("README.md", r"零构建 · (\d+) 个模块", "根 README 模块数")),
    ("app.js 行数（根 README）", 189, truth_app_js_lines,
     doc_single("README.md", r"app\.js\s+入口（(\d+) 行）", "根 README app.js 行数")),
    ("接口路径数（根 README）", 72, None,
     doc_single("README.md", r"HTTP 边界\s+→ (\d+) 路径", "根 README 路径数")),
    ("接口操作数（根 README）", 103, None,
     doc_single("README.md", r"路径 / (\d+) 操作", "根 README 操作数")),

    ("前端 js 模块数（架构图）", 58, truth_js_modules,
     doc_single("前后端架构图.html", r"前端 (\d+) 个 JS 模块 · 零构建", "架构图模块数")),
    ("app.js 行数（架构图）", 189, truth_app_js_lines,
     doc_single("前后端架构图.html", r"入口：启动、顶栏交互（(\d+) 行）", "架构图 app.js 行数")),
    ("接口路径数（架构图）", 72, None,
     doc_single("前后端架构图.html", r"后端 (\d+) 接口路径 · \d+ 操作", "架构图路径数")),
    ("接口操作数（架构图）", 103, None,
     doc_single("前后端架构图.html", r"后端 \d+ 接口路径 · (\d+) 操作", "架构图操作数")),

    # ---- 分层 / 目录数 ----
    ("app/ 功能层目录数", 8, truth_app_dirs,
     doc_single("backend/app/README.md", r"分成 (\d+) 个目录", "app 目录数")),
    ("功能层数（后端架构）", 8, truth_app_dirs,
     doc_single("docs/说明文档/后端架构.md", r"九个单元：\*\*(\d+) 个功能层", "功能层数")),

    # ---- 前端架构.md 里的 store 计数（与 frontend/README.md 是同一组事实，两处都得对）----
    ("store 可变全局数（前端架构）", 28, truth_store_globals,
     doc_single("docs/说明文档/前端架构.md",
                r"(\d+) 个可变全局 \+ \d+ 个可变容器", "前端架构可变全局")),
    ("store 可变容器数（前端架构）", 8, truth_store_containers,
     doc_single("docs/说明文档/前端架构.md",
                r"\d+ 个可变全局 \+ (\d+) 个可变容器", "前端架构可变容器")),
    ("store 可变全局数（前端架构 · 状态收口）", 28, truth_store_globals,
     doc_single("docs/说明文档/前端架构.md", r"(\d+) 个可变全局收在", "前端架构 store 收口")),

    # ---- 个人侧分类预设 ----
    ("分类预设数", 27, truth_category_presets,
     doc_single("docs/说明文档/分类与账户统一模型.md", r"(\d+) 个分类预设", "分类预设数")),

    # ==================================================================
    # 以下一组是 2026-09-16 晚复查补上的。
    # 此前 `check_doc_counts` 79/79 全绿，却仍有 12 处计数过期 ——
    # 根因就是「视图数 / 设置标签数 / 动作表在架构图里的抄写点 / store 可变全局在架构图里的写法」
    # 全都不在断言范围里。凡是**同一事实有多个抄写点**的，这里都要逐个钉住。
    # ==================================================================

    # ---- 视图数（VIEWS）----
    ("视图数（PWA 文档）", 11, truth_views,
     doc_single("docs/说明文档/PWA 与离线策略.md",
                r"把 (\d+) 个视图全静态引入", "PWA 视图数")),
    ("视图数（架构图）", 11, truth_views,
     doc_single("前后端架构图.html",
                r"一个视图一个文件（(\d+) 个", "架构图视图数")),

    # ---- 设置页标签数（SETTINGS_TABS；4 处抄写点）----
    ("设置页标签数（frontend）", 11, truth_settings_tabs,
     doc_single("frontend/README.md",
                r"个一级视图、(\d+) 个设置标签", "frontend 标签数")),
    ("设置页标签数（前端架构）", 11, truth_settings_tabs,
     doc_single("docs/说明文档/前端架构.md",
                r"\+ (\d+) 个设置标签", "前端架构标签数")),
    ("设置页标签数（后端架构）", 11, truth_settings_tabs,
     doc_single("docs/说明文档/后端架构.md",
                r"`SETTINGS_TABS` 声明（现 (\d+) 个", "后端架构标签数")),
    ("设置页标签数（架构图）", 11, truth_settings_tabs,
     doc_single("前后端架构图.html",
                r"个页面、(\d+) 个设置标签", "架构图标签数")),

    # ---- 动作表条数：架构图里抄了 5 遍，逐个钉 ----
    ("动作表条数（架构图 · 目录树）", 80, truth_actions,
     doc_single("前后端架构图.html",
                r"动作表：data-act → 处理函数（(\d+) 条）", "架构图动作表 1")),
    ("动作表条数（架构图 · 层级说明）", 80, truth_actions,
     doc_single("前后端架构图.html",
                r"actions 是 (\d+) 条按钮动作表", "架构图动作表 2")),
    ("动作表条数（架构图 · 模块卡）", 80, truth_actions,
     doc_single("前后端架构图.html",
                r'<span class="mod">(\d+) 条动作表</span>', "架构图动作表 3")),
    ("动作表条数（架构图 · 表格）", 80, truth_actions,
     doc_single("前后端架构图.html",
                r"由一张 (\d+) 条的表决定点它执行什么", "架构图动作表 4")),
    ("动作表条数（架构图 · e2e 段）", 80, truth_actions,
     doc_single("前后端架构图.html",
                r"因为 (\d+) 个按钮光靠浏览器点不完", "架构图动作表 5")),
    ("动作表条数（前端架构）", 80, truth_actions,
     doc_single("docs/说明文档/前端架构.md",
                r"动作注册表：(\d+) 条动作", "前端架构动作表")),
    ("动作表条数（frontend 兜底句）", 80, truth_actions,
     doc_single("frontend/README.md",
                r"点不到全部 (\d+) 个动作", "frontend 动作表兜底")),

    # ---- store 可变全局：架构图里的两个抄写点 ----
    ("store 可变全局数（架构图 · 目录树）", 28, truth_store_globals,
     doc_single("前后端架构图.html",
                r"运行期状态（(\d+) 个可变全局", "架构图全局 1")),
    ("store 可变全局数（架构图 · 状态卡）", 28, truth_store_globals,
     doc_single("前后端架构图.html",
                r"(\d+) 个可变全局 \+ 8 个可变容器全部收在", "架构图全局 2")),

    # ---- 前端 e2e 断言数：除 frontend/README.md 之外还有三个抄写点 ----
    ("前端 e2e 断言数（docs 索引）", 241, None,
     doc_single("docs/README.md", r"\*\*(\d+) 项断言\*\*", "docs 索引 e2e 数")),
    ("前端 e2e 断言数（前端架构）", 241, None,
     doc_single("docs/说明文档/前端架构.md", r"\*\*(\d+) 项断言\*\*", "前端架构 e2e 数")),
    ("前端 e2e 断言数（架构图 · 目录树）", 241, None,
     doc_single("前后端架构图.html", r"无头浏览器，(\d+) 项断言", "架构图 e2e 数 1")),
    ("前端 e2e 断言数（架构图 · PWA 段）", 241, None,
     doc_single("前后端架构图.html",
                r'共 <span class="num">(\d+)</span> 项断言', "架构图 e2e 数 2")),

    # ---- 冒烟 / e2e 断言数：同源数字散落在多个 README 与架构图里 ----
    # 这几个抄写点以前**完全没人管**（`backend/README.md` 一度还写着 739），
    # 而上面那批 `doc_single` 只钉住了其中一个文件 —— 加这一组补上。
    ("后端冒烟断言数（backend/README）", 853, None,
     doc_single("backend/README.md", r"通过 (\d+) 项 / 失败 0 项", "backend README 冒烟数")),
    ("后端冒烟断言数（根 README）", 853, None,
     doc_single("README.md", r"通过 (\d+) 项 / 失败 0 项", "根 README 冒烟数")),
    ("后端冒烟断言数（后端架构）", 853, None,
     doc_single("docs/说明文档/后端架构.md", r"接口冒烟测试（(\d+) 项断言）", "后端架构冒烟数")),
    ("前端 e2e 断言数（根 README）", 241, None,
     doc_single("README.md", r"（无头浏览器，(\d+) 项）", "根 README e2e 数")),
    ("前端 js 模块数（PWA 与离线）", 58, truth_js_modules,
     doc_single("docs/说明文档/PWA 与离线策略.md", r"不列全 (\d+) 个模块", "PWA 模块数")),
    ("前端 js 模块数（架构图 · 前端标签）", 58, truth_js_modules,
     doc_single("前后端架构图.html", r"前端 · (\d+) 模块", "架构图前端标签模块数")),

    # ---- 前端 js 模块数：前端架构.md 里的「find 结果」也是抄写点 ----
    ("前端 js 模块数（前端架构 · find 结果）", 58, truth_js_modules,
     doc_single("docs/说明文档/前端架构.md", r"wc -l` = (\d+)", "前端架构 find 数")),

    # ---- CSS 行数（2026-09-19 补上）：它此前是断言盲区，862 挂了很久 ----
    ("CSS 行数（前端架构）", 1109, truth_css_lines,
     doc_single("docs/说明文档/前端架构.md", r"\| (\d+) 行单文件", "前端架构 CSS 行数")),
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
    ("前后端架构图.html",
     r"4[24] 个 JS 模块|· 4[24] 模块|拆成(?:了)? 4[24] 个模块|← 4[24] 个模块|└── js/  ← 4[24] 个模块",
     "旧模块数 42 / 44"),
    ("前后端架构图.html",
     r"5[6789] 接口路径|5[6789] 路径|8[0-4] 操作"
     r"|>(?:5[6789])</span> 个接口路径|>(?:8[0-4])</span> 个操作",
     "旧接口计数 56/81 · 57/82 · 58/83 · 59/84（含 `<span class=\"num\">57</span> 个接口路径` 这种写法 ——"
     "它曾经从上面那条规则的缝里溜过去，同一页两处数字不一样）"),
    ("前后端架构图.html", r"124 行", "旧 app.js 行数 124"),
    ("前后端架构图.html", r"126 项", "旧 e2e 断言数 126"),
    ("前后端架构图.html", r"6[45] 条|7[24] 条", "旧动作表条数 64 / 65 / 72 / 74"),
    ("前后端架构图.html", r"4575", "旧 legacy 行数 4575"),
    ("前后端架构图.html", r"350 行", "旧 if 链行数 350"),
    ("前后端架构图.html", r"2[2-6] 个(?:可变)?全局|7 个可变容器", "旧 store 全局数 22 / 24 / 25 / 26 + 容器 7"),

    ("README.md",
     r"4[24] 个?模块|5[6789] 路径|8[0-4] 操作|165 项|651 条|675 项|726 项|69 条|183 项"
     r"|799 断言|799 项|227 项|74 条",
     "旧计数"),
    ("backend/app/routers/README.md", r"路径 5[89] 条|操作 8[34] 个", "旧接口计数 58/83 · 59/84"),
    ("backend/tests/README.md", r"冒烟 739|冒烟 799|通过 739|通过 799|739 / 0|799 / 0", "旧冒烟断言数 739 / 799"),
    ("frontend/README.md", r"\*\*2[256] 个可变全局|只有 \*\*2[234] 个 setter|通过 207|通过 227",
     "旧 store 计数 25 / setter 23 / 旧 e2e 断言数 207"),
    ("前后端架构图.html", r"207 项断言|>207<|25 个可变全局|2[245] 个可变容器", 
     "旧 e2e 断言数 207 / 旧 store 全局数 25"),
    ("docs/说明文档/前端架构.md", r"通过 207|25 个可变全局",
     "旧 e2e 断言数 207 / 旧 store 全局数 25"),

    ("docs/说明文档/前端架构.md", r"2[246] 个可变全局|754 行|350 行", "旧计数"),
    ("docs/说明文档/分类与账户统一模型.md", r"23 个分类预设", "旧分类预设数"),
    ("docs/说明文档/后端架构.md", r"七个是功能层|八个单元", "旧分层单元数"),
    ("docs/README.md", r"4575", "旧 legacy 行数 4575"),
    ("docs/README.md", r"\|\s*`#/positions`\s*\|", "旧「持仓」页路由行（已改为 #/investment）"),

    ("docs/说明文档/后端架构.md", r"持仓页|「持仓」页", "旧「持仓」页名（已改为投资页）"),

    ("frontend/manifest.webmanifest", r"#/positions", "旧 PWA 快捷方式地址（已改为 #/investment）"),

    ("backend/app/README.md", r"分成 7 个目录", "旧目录数 7"),

    # ---- 年度分析（2026-09-17）：新增 annual.js 与一组断言后的旧值 ----
    ("README.md",
     r"后端 739|前端 207|通过 739|739 断言|739 项|207 项|51 个模块|零构建 · 51",
     "旧断言数 739 / 207 与旧模块数 51"),
    ("backend/README.md", r"739|799", "旧冒烟断言数 739 / 799"),
    ("backend/tests/README.md", r"786|前端 211|模块 51",
     "旧断言数 786 / 211 与旧模块数 51"),
    ("docs/说明文档/后端架构.md", r"739|799", "旧冒烟断言数 739 / 799"),
    ("docs/README.md", r"211 项|227 项|51 个模块", "旧 e2e 数 211 / 227 · 旧模块数 51"),
    ("docs/说明文档/前端架构.md", r"211 项|227 项|共 51 个模块", "旧 e2e 数 211 / 227 · 旧模块数 51"),
    ("docs/说明文档/PWA 与离线策略.md", r"51 个模块", "旧模块数 51"),
    ("frontend/README.md", r"211 项|227 项|共 51 个模块", "旧 e2e 数 211 / 227 · 旧模块数 51"),
    ("前后端架构图.html", r"211 项|>211<|227 项|>227<|51 个 JS 模块|51 模块|← 51 个模块",
     "旧 e2e 数 211 / 旧模块数 51"),

    # ------------------------------------------------------------------
    # 2026-09-16 晚复查补上的一组。
    # 上一批 FORBIDDEN 只禁了「架构图里的旧值」，结果 `183 项断言` / `69 条` / `24 个可变全局` /
    # `44 个模块` / `11 个视图` / `8 个设置标签` / `57-82` 全部从缝里溜过去 ——
    # 四个文件仍写着旧值而脚本全绿。**禁止回流要按「事实」禁，不能按「文件」禁。**
    # ------------------------------------------------------------------
    ("前后端架构图.html", r"18\d 项断言|18\d 项", "旧 e2e 断言数 183"),
    ("docs/README.md", r"183 项", "旧 e2e 断言数 183"),
    ("docs/说明文档/前端架构.md", r"183 项", "旧 e2e 断言数 183"),
    ("backend/tests/README.md", r"前端 183|183、", "旧 e2e 断言数 183"),

    ("frontend/README.md", r"8 个设置标签|69 个动作", "旧设置标签数 8 / 旧动作表 69"),
    ("docs/说明文档/前端架构.md", r"8 个设置标签|= 44", "旧设置标签数 8 / 旧模块数 44"),
    ("docs/说明文档/后端架构.md", r"声明（现 8 个", "旧设置标签数 8"),
    ("前后端架构图.html",
     r"8 个设置标签|24 个可变全局|10 个 \+|69 条|69 个",
     "旧设置标签 8 / 旧全局数 24 / 旧视图数 10 / 旧动作表 69"),

    ("docs/说明文档/PWA 与离线策略.md", r"44 个模块|10 个视图|57 条|82 个",
     "旧模块数 44 / 旧视图数 10 / 旧接口计数 57-82"),
    ("backend/tests/README.md", r"57/82", "旧接口计数 57/82"),
    ("frontend/js/core/store.js", r"22 个可变全局|7 个可变容器", "旧 store 计数 22 + 7"),

    # ---- 存储与数据 / 模块管理（2026-09-17）----
    # 「数据管理」与「数据库」两个标签并成了 storage；旧标签 id 不许再回到 SETTINGS_TABS。
    ("frontend/js/core/catalog.js", r"t: 'data'|t: 'database'",
     "已并入 storage 的旧设置标签 id（data / database）"),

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
    ("docs/说明文档/后端架构.md", r"ensure_bootstrapped",
     "失效符号 ensure_bootstrapped（真名 main.py::_bootstrap）"),
    ("docs/说明文档/分类与账户统一模型.md", r"seed_account_tree",
     "失效符号 seed_account_tree（真名 seed_personal_category_tree）"),
    ("前后端架构图.html", r"ensure_bootstrapped|seed_account_tree",
     "失效符号 ensure_bootstrapped / seed_account_tree"),

    # ---- 侧栏改版（2026-09-17）：设置下沉到底部 + 菜单可拖动排序 ----
    # app.js 行数 128 → 123（去掉侧栏底部那几行的回填）。**按事实禁，不按文件禁** ——
    # 这个数字散在根 README / 架构图 / 前端架构三份文档里，逐个正断言只是补了「一处」。
    ("README.md", r"app\.js\s+入口（128 行）", "旧 app.js 行数 128"),
    ("前后端架构图.html", r"128 行", "旧 app.js 行数 128"),
    ("docs/说明文档/前端架构.md", r"共 128 行", "旧 app.js 行数 128"),
    # 已经移除的侧栏底部信息：锚点 / 样式类 / 文案都不许再回来
    ("frontend/index.html", r"sidebar-foot|foot-accounts|foot-api|数据存储", "旧侧栏底部信息"),
    ("frontend/js/registry.js", r"foot-accounts|foot-tx", "旧侧栏底部回填代码"),
    ("README.md", r"侧栏 \*\*7 个一级菜单", "旧侧栏菜单数 7（折旧加入后现 8）"),
    ("docs/说明文档/后端架构.md", r"前端有 7 个一级菜单", "旧侧栏菜单数 7"),

    # ---- 多用户支持（2026-09-18）：User 模型 / auth 路由 / user_id 隔离落地 ----
    # 前端多出 auth.js + auth-view.js（52→54），app.js 入口 123→175，
    # 数据表 +users（14→15），服务端 +auth 路由（60/86→64/91）。
    ("README.md", r"零构建 · 52|52 个模块", "旧前端模块数 52"),
    ("frontend/README.md", r"共 52 个模块", "旧前端模块数 52"),
    ("docs/README.md", r"（52 个模块", "旧前端模块数 52"),
    ("docs/说明文档/前端架构.md", r"共 52 个模块|= 52", "旧前端模块数 52"),
    ("docs/说明文档/PWA 与离线策略.md", r"不列全 52 个模块", "旧前端模块数 52"),
    ("前后端架构图.html", r"52 个 JS 模块|· 52 模块|52 个模块", "旧前端模块数 52"),
    ("README.md", r"入口（123 行）", "旧 app.js 行数 123"),
    ("前后端架构图.html", r"123 行", "旧 app.js 行数 123"),
    ("docs/说明文档/前端架构.md", r"共 123 行", "旧 app.js 行数 123"),
    ("backend/app/db/README.md", r"14 张表", "旧数据表数 14"),
    ("backend/app/routers/README.md", r"路径 60 条|操作 86 个|实测 60 / 86", "旧接口计数 60/86"),
    ("README.md", r"→ 60 路径|/ 86 操作", "旧接口计数 60/86"),
    ("前后端架构图.html", r"60 接口路径|60 路径|86 操作", "旧接口计数 60/86"),
    ("backend/tests/README.md", r"60/86", "旧接口计数 60/86"),

    # ---- 启动态修复（2026-09-18）：登录页不再先闪「工作台」再跳走 ----
    # app.js 入口 175 → 189（未登录分支改成「先同步画登录页，再问要不要初始化」，
    # 顶栏事件改成判空绑定）。同一次改动还把首屏归属搬到了 index.html 的内联脚本。
    ("README.md", r"入口（175 行）", "旧 app.js 行数 175"),
    ("前后端架构图.html", r"175</span> 行|175 行", "旧 app.js 行数 175"),
    ("docs/说明文档/前端架构.md", r"共 175 行", "旧 app.js 行数 175"),

    # ------------------------------------------------------------------
    # 用户管理 + 头像（2026-09-19）：前端 +2 模块（54→56）、设置标签 +2（9→11）、
    # 服务端 +4 路径 / +5 操作（64/91→68/96）、CSS 862→1051。
    # （2026-09-21 复查：CSS 随「凭证优化」再涨到 1109，已同步本文件的 CHECKS
    #  与 `docs/说明文档/前端架构.md`；此行以下的 1051 是那一次同步的历史记录。）
    #
    # 这一组的抄写点散在 8 份文档里 —— 逐个加正断言只钉得住「一处」，
    # 上一轮 42/44/183/69/24 就是这么漏过去的。**按事实禁，不按文件禁。**
    # ------------------------------------------------------------------
    ("README.md",
     r"零构建 · 54|54 个模块|→ 64 路径|/ 91 操作|设置页 \*\*9 个标签",
     "旧模块数 54 / 旧接口计数 64-91 / 旧设置标签 9"),
    ("frontend/README.md", r"共 54 个模块|、9 个设置标签",
     "旧模块数 54 / 旧设置标签 9"),
    ("docs/README.md", r"54 个模块", "旧模块数 54"),
    ("docs/说明文档/前端架构.md",
     r"共 54 个模块|= 54|设置页 9 个标签|\+ 9 个设置标签|862 行",
     "旧模块数 54 / 旧设置标签 9 / 旧 CSS 行数 862"),
    ("docs/说明文档/PWA 与离线策略.md",
     r"不列全 54 个模块|路径 5[89] 条|操作 8[34] 个",
     "旧模块数 54 / 旧接口计数 58-83 · 59-84"),
    ("docs/说明文档/后端架构.md", r"声明（现 9 个", "旧设置标签数 9"),
    ("backend/app/routers/README.md", r"路径 64 条|操作 91 个|实测 64 / 91",
     "旧接口计数 64/91"),
    ("前后端架构图.html",
     r"54 个 JS 模块|· 54 模块|54 个模块|64 接口路径|· 64 路径|64 路径 / 91 操作"
     r"|>64<|>91<|9 个设置标签|设置页 9 个标签|settings/ 8 个",
     "旧模块数 54 / 旧接口计数 64-91 / 旧设置标签 9 / 旧 settings 文件数 8"),

    # ---- 多用户.md 的失效符号（2026-09-19 重写时清掉）----
    # 这一篇曾被放在「说明文档/（已实施）」层却含设计稿里的虚构符号，
    # 而 FORBIDDEN 没覆盖它 —— ensure_bootstrapped 正是 09-16 清过一轮、
    # 又从这条缝里溜回来的那一个。文档搬到别的层也要同步这里的路径。
    ("docs/说明文档/多用户.md",
     r"ensure_bootstrapped|get_repos_no_user|migration\.py|migrate_to_multi_user"
     r"|seed_demo_on_register",
     "失效符号：真名分别是 main.py::_bootstrap / Depends(get_session) / 不存在 / 不存在 / 不存在"),

    # ---- 分期与折旧重构设计.md 的失效符号（2026-09-21 两次重写时清掉）----
    # 这一篇是「待开发」层：不参加 CHECKS（不承诺与代码一致），但 FORBIDDEN 对它生效 ——
    # 规划稿里「现状分析」抄的是活事实、引用的函数名也得真实存在。
    # 09-21 首次复查清掉：两个自创的常量名 + 一个不存在的交易类型登记表符号 + 一处写错的字段数。
    # 09-21 改写 v4.0 时又加了两条，它们是**设计结论**，写出来就等于方案回退：
    #   ① `amortize` —— v4.0 定为「摊销流水复用 expense、不新增交易类型」，
    #      正文里再出现这个词必然是在描述旧方案（哪怕作为对比表格的一格也不行）；
    #   ② `@root_validator` —— pydantic v1 写法，本仓是 >=2.9。
    # 注意本文件重写后**不要在正文里再写出这些字面量**（哪怕是为了说明「它不存在」）——
    # 那正是 ensure_bootstrapped 当年溜回来的路径。想说明「早期稿子写错了」，
    # 请写成「早期设计稿里那几个虚构符号」或「上一版那个专用的摊销类型」。
    ("docs/待开发/分期与折旧重构设计.md",
     r"PERSONAL_TX_TYPES|CASH_FLOW_TYPES|EXPENSE_TYPES|13 字段"
     r"|\bamortize\b|@root_validator",
     "失效符号：交易类型登记表的真名是 TRANSACTION_TYPES；另两个常量本仓从未存在；"
     "字段数被写错；摊销不新增交易类型（v4.0 改为复用 expense）；校验器写法是 v2 的"),

    # ------------------------------------------------------------------
    # 分期与折旧重构（2026-09-21，Phase 0~5 全落地）带来的计数跃迁：
    # 前端 +2 模块（56→58：depreciations.js + forms/depreciation.js）、
    # 动作表 +5（75→80）、store 全局 27→28、容器 7→8、setter 25→26、
    # 视图 +1（10→11：折旧）、一级菜单 7→8（折旧进侧栏）、分类预设 +2（25→27：
    # exp_dep / exp_amort）、服务端 +4 路径 / +7 操作（68/96→72/103：depreciations 四条路径）。
    # **按事实禁，不按文件禁** —— 这批数字散在 8+ 份文档与架构图里。
    # ------------------------------------------------------------------
    ("README.md", r"零构建 · 56|56 个模块|动作表（75 条）|→ 68 路径|/ 96 操作|7 个一级菜单",
     "旧前端模块 56 / 旧动作表 75 / 旧接口 68-96 / 旧一级菜单 7"),
    ("frontend/README.md",
     r"共 56 个模块|处理函数（75 条）|27 个可变全局|7 个可变容器|25 个 setter"
     r"|点不到全部 75|8 个一级视图|7 个主菜单",
     "旧前端模块 56 / 旧动作表 75 / 旧 store 27+7+25 / 旧一级视图 8 / 旧主菜单 7"),
    ("docs/README.md", r"（56 个模块", "旧前端模块 56"),
    ("docs/说明文档/前端架构.md",
     r"共 56 个模块|= 56|wc -l` = 56|27 个可变全局|7 个可变容器|动作注册表：75|8 个一级视图",
     "旧前端模块 56 / 旧 store 27+7 / 旧动作表 75 / 旧一级视图 8"),
    ("docs/说明文档/后端架构.md",
     r"前端有 7 个一级菜单|7 个一级菜单（总览",
     "旧一级菜单 7"),
    ("docs/说明文档/PWA 与离线策略.md",
     r"不列全 56 个模块|10 个视图全静态引入", "旧前端模块 56 / 旧视图数 10"),
    ("docs/说明文档/分类与账户统一模型.md", r"25 个分类预设", "旧分类预设数 25"),
    ("backend/app/routers/README.md",
     r"路径 68 条|操作 96 个|实测 68 / 96", "旧接口计数 68/96"),
    ("backend/app/repositories/README.md", r"23 处调用|真实调用点是 23 处", "旧 get_singleton 23"),
    ("前后端架构图.html",
     r"56 个 JS 模块|· 56 模块|56 个模块|68 接口路径|68 路径 / 96 操作|>68<|>96<"
     r"|68 路径|96 操作|75 条动作表|75 条按钮|一张 75 条|75 个按钮|27 个可变全局"
     r"|7 个可变容器|7 个一级菜单|10 个 \+ settings|8 个页面、11 个设置标签",
     "旧前端模块 56 / 旧接口 68-96 / 旧动作表 75 / 旧 store 27+7 / 旧一级菜单 7 / 旧视图 10 / 旧一级视图 8"),
    ("backend/app/main.py",
     r"64→62 / 91→89|路径 64 条 / 操作 91 个", "旧接口计数注释 64/91"),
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
    check("OpenAPI 路径数", paths == 72, f"实测 {paths}，文档写 72")
    check("OpenAPI 操作数", ops == 103, f"实测 {ops}，文档写 103")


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
