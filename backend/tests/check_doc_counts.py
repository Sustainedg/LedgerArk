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
    python tests/check_doc_counts.py --replay   # 回放验证 FORBIDDEN（逐版本扫历史）

**改了 `FORBIDDEN` 就一定要跑一次 `--replay`**：禁令在当前工作区恒为零命中，
所以「正则写错」与「正则正确」在默认检查里表现完全一样（都是绿的）。
`--replay` 会把每条禁令拿去跑它所在文件的**全部历史版本**，把「从来没命中过」
的挑出来 —— 那些要么是廉价的预防性保险（可以接受），要么是正则本身写错了（必须修）。
实测教训：`唯一的豁免` 漏掉原文的 `**` 加粗 ⇒ 回放零命中才被发现。

退出码：0 = 全对；1 = 有漂移。

参与断言的文档（`docs/` 按状态分了三层）—— 当前 **16 份**：
    - `README.md`（根，门面）、`前后端架构图.html`（可视化架构图 —— 它抄了同一批数字，
      所以必须一起钉；此前它一直没人管，正因为**不在 `.md` 扫描范围里**）
    - `docs/README.md`（总索引）
    - `docs/说明文档/{后端架构, 前端架构, 分类与账户统一模型, 模块化架构, PWA 与离线策略}.md`
    - `frontend/README.md`、`backend/tests/README.md`、`backend/README.md`、`backend/app/README.md`
    - `backend/app/{core, db, repositories, routers}/README.md`
    （这份清单与 `CHECKS` 里出现过的路径一一对应；`docs/README.md` 的
    「文档改动的两条硬规矩」里抄了同一份，**改一处要改两处**。）

**只受 `FORBIDDEN` 保护、不进 `CHECKS`** 的文件 —— 当前 **9 个**。
它们「旧值回流会被拦，但没人校对」；其中**两个住在 `说明文档/`（=已实施层）里**，
这是已知的覆盖缺口，别以为是 `CHECKS` 漏了脚本 bug：
    - `docs/说明文档/专项设计/分期与折旧重构设计.md`（2026-09-29 从 `待开发/` 搬来 ——
      它 Phase 0–5 已落地，但通篇还是设计稿文体，见文首）
    - `docs/说明文档/业务模型/多用户.md`
    - `backend/app/main.py`、`backend/app/services/README.md`
    - `frontend/index.html`、`frontend/js/core/catalog.js`、`frontend/js/core/store.js`、
      `frontend/js/registry.js`、`frontend/manifest.webmanifest`

    ⚠️ 第三个原住在这里的 `docs/说明文档/专项设计/收益率计算方式设计.md`
    已于 2026-10-02 删除（339 行），连同它的 FORBIDDEN 条目一起清掉了。
    它是**唯一**讲「收益率口径设置怎么从 `Setting.return_method` 一路走到前端下拉框」
    的文档（七层链路：模型列 → `LIGHT_COLUMNS` 迁移 → contracts → serializers →
    meta 下发 `returnMethods` → `investment/settings.js` 的 `<select>`）——
    [`docs/模块/投资模块.md`](../docs/模块/投资模块.md) 第五章只讲**算法**（三法公式 /
    xirr 防御 / twr），不覆盖这条链路。该链路仍在代码里，删文档不等于功能消失。

`docs/待开发/**`（未实施的设计稿）与 `docs/归档/**`（一次性快照）**故意不参与 CHECKS** ——
    它们不承诺与代码一致，钉死只会逼着人把规划稿改得不像规划。
    但 **`FORBIDDEN` 对它们同样生效**：规划稿里「当前值」那一列抄的是活事实、引用的函数名
    也得真实存在。那不是「钉住规划」，只是把已知错值清出去。
    ⚠️ 搬运 / 重命名文档时，必须同步本文件的 `CHECKS` 与 `FORBIDDEN` 路径，以及 `docs/README.md` 的索引。

----------------------------------------------------------------------
实测基线（2026-09-29 复查，基线 `65c194c`；下表全部已改对并钉进 `CHECKS`）
----------------------------------------------------------------------
这份表是「下次有人改这些数字时，该去哪儿取真值」的答案。左列是**真值**，
不是「文档现在写的」；`FORBIDDEN` 里那串旧值就是它们的历史版本。

| 事实 | 真值 | 由谁算出 | 出现过的旧值（已进 FORBIDDEN） |
| --- | --- | --- | --- |
| 前端 js 模块数 | **72** | `truth_js_modules`（`find js -name '*.js'`） | 70 / 58 / 54 / 52 / 51 / 44 / 42 / 69 / 56 |
| 接口路径 / 操作数 | **89 / 125**（五个可关停模块**全开**） | `check_openapi()`（真起一个 app） | 81 / 114、72 / 103（= 关掉 ai_panel 的真值）、70 / 101、64 / 91、57 / 82、75 / 107 |
| 后端冒烟断言数 | **971** | 跑 `tests/smoke_test.py` 自己数 | 969 / 962 / 944 / 935 / 853 / 861 / 845 / 799 / 739 / 672 |
| 前端 e2e 断言数 | **251** | 跑 `frontend/tests/e2e_test.py` 自己数 | 254 / 253 / 241 / 183 / 165 / 126 / 227 / 211 |
| CSS 行数 | **1918** | `truth_css_lines` | 1670 / 1402 / 1109 / 1051 / 862 |
| `get_singleton()` 调用点 | **34** | `truth_get_singleton` | 24 / 28 |
| `VIEWS` 条目 / 一级菜单 / 设置标签 | **13 / 9 / 9** | `truth_views` / `truth_main_views` / `truth_settings_tabs` | 12 / 8 / 10、11 / 8 / 11、12 / 9 / 12 |
| 数据表（架构图口径） | **20 张 = 16 模型 + 4 关联表** | `truth_tables` | 18 张 = 15 + 3、17 张 = 14 + 3 |
| 动作表条目数 | **82** | `truth_actions` | 83 / 80 / 69 / 65 / 64 / 74 / 72 / 75 |
| store 可变全局 / 容器 / setter | **29 / 8 / 27** | `truth_store_globals` / `_containers` / `_setters` | 28 / 8 / 26、22–26 / 7 / — |
| 前端 `views/` 顶层文件数 | **12**（≠ `VIEWS` 的 13） | `truth_view_files("top")` | 11 |
| 弹窗表单 `forms/` 文件数 | **7** | `truth_form_files` | 6 / 5 |

三个**最容易互抄错**的数，含义不同，别互相推导：
**① `VIEWS` 条目 13 个**（含 `hidden` 的 recon/account/ai_panel 与 `bottom` 的 settings）
**② 一级菜单 9 个**（13 减掉那 4 个，`recurring` 进侧栏后 +1）
**③ `views/` 顶层只有 12 个 `.js`**（`investment/`/`ai_panel/`/`settings/` 是子目录，
里面的文件不在顶层 —— 但 13 个视图里确实有一半的实现在那些子目录里）。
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


def truth_main_views() -> int:
    """**一级菜单**数 = `VIEWS` 里既不 `hidden`、也不 `bottom` 的那几项。

    为什么不能拿 `truth_views()`（= `VIEWS` 的长度）当这个数：
    两者差 3 个，而每个差额都有明确语义 ——

    * `hidden: true` 的 `recon` / `account` **不进侧栏**，只用于页面标题与面包屑；
    * `bottom: true` 的 `settings` 渲染进侧栏**底部的独立一组**（分隔线之下）。

    所以 `VIEWS` = 12、一级菜单 = 9、设置标签 = 12，是**三个不同的数**，
    以前只有一个断言（`truth_views`），于是「一级菜单 8」这类旧值能在文档里活很久
    （2026-09-29 复查实测四处：根 README / 后端架构 / frontend README / 架构图）。
    """
    src = read("frontend/js/core/catalog.js")
    m = re.search(r"^export const VIEWS = \[(.*?)^\];", src, re.S | re.M)
    if not m:
        raise ValueError("catalog.js 里找不到 VIEWS（改名了？同步本函数与文档）")
    items = re.findall(r"\{\s*v:.*?\}", m.group(1), re.S)
    return len([it for it in items if "hidden:" not in it and "bottom:" not in it])


def truth_tables() -> int:
    return grep_count("backend/app/db/models.py", r"^    __tablename__", re.M)


def truth_view_files(which: str = "top") -> int:
    """`frontend/js/views/` 下的 `.js` 文件数。

    `which`：`top`（顶层）/ `investment` / `ai_panel` / `ai_panel_widgets` / `settings`。

    **为什么要单独钉这几个数**：`truth_views()` 数的是「视图」= `VIEWS` 的条目，
    与「目录里有几个文件」是两回事 —— 12 个视图对应顶层 11 个 `.js` + 三个子目录里的
    若干文件，谁也推不出谁。2026-09-29 复查实测：`视图 12 / 顶层文件 11` 这个错配
    让架构图的目录树注释含糊了整整一轮，而 `settings/ 10`（实为 11）、
    `forms/ 5`（实为 6）这两个真漂移没人发现。
    """
    base = ROOT / "frontend" / "js" / "views"
    if which == "top":
        target = base
    elif which == "ai_panel_widgets":
        target = base / "ai_panel" / "widgets"
    else:
        target = base / which
    return len(sorted(target.glob("*.js")))


def truth_form_files() -> int:
    """`frontend/js/forms/` 下的 `.js` 文件数。"""
    return len(sorted((ROOT / "frontend" / "js" / "forms").glob("*.js")))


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

    「不拆 CSS」这条决策的理由就写在行数上（见 `docs/说明文档/架构/前端架构.md`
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
    ("接口路径数", 89, None,
     doc_single("backend/app/routers/README.md", r"接口总览（路径 (\d+) 条", "routers 路径数")),
    ("接口操作数", 125, None,
     doc_single("backend/app/routers/README.md", r"/ 操作 (\d+) 个）", "routers 操作数")),
    ("后端冒烟断言数", 971, None,
     doc_single("backend/tests/README.md", r"通过 (\d+) 项 / 失败 0 项", "smoke 断言数")),
    ("前端 e2e 断言数", 251, None,
     doc_single("frontend/README.md", r"通过 (\d+) 项 / 失败 0 项", "e2e 断言数")),

    ("前端 js 模块数（frontend）", 72, truth_js_modules,
     doc_single("frontend/README.md", r"^js/\s+共 (\d+) 个模块", "frontend js 模块数")),
    ("前端 js 模块数（docs 索引）", 72, truth_js_modules,
     doc_single("docs/README.md", r"（(\d+) 个模块", "docs 索引模块数")),
    ("前端 js 模块数（docs 架构）", 72, truth_js_modules,
     doc_single("docs/说明文档/架构/前端架构.md", r"共 (\d+) 个模块", "前端架构模块数")),

    ("动作表条目数（根 README）", 82, truth_actions,
     doc_single("README.md", r"动作表（(\d+) 条）", "根 README 动作表")),
    ("动作表条目数（frontend）", 82, truth_actions,
     doc_single("frontend/README.md", r"处理函数（(\d+) 条）", "frontend 动作表")),

    # ---- tests/README.md 那段**散文式**的「当前值」列表 ----
    # 原文：「各层 README 里有一批写死的数字（接口 75/107、冒烟 935、前端 251、模块 69、
    #        动作表 80、表 15、仓储 13、`get_singleton()` 28 处、`parse_date` 9 处……）」
    # 这一段此前**一条断言都没有** —— 而那个文件的其它数字全绿，所以没人会去读这一句。
    # 实测里面 **2 个数已经烂了**（动作表写 75、`get_singleton()` 写 23），
    # 正是「散文里的数字最危险」：它长得不像「声明」，像「举例」。
    # 下面把这 5 个数逐个钉住；改了那句话的写法就会报「命中 0 处」，提示人工核对。
    ("动作表条目数（tests README 散文）", 82, truth_actions,
     doc_single("backend/tests/README.md", r"动作表 (\d+)、", "tests README 动作表")),
    ("数据表数（tests README 散文）", 16, truth_tables,
     doc_single("backend/tests/README.md", r"表 (\d+)、仓储", "tests README 数据表")),
    ("仓储数（tests README 散文）", 14, truth_repositories,
     doc_single("backend/tests/README.md", r"仓储 (\d+)、", "tests README 仓储数")),
    ("get_singleton 调用点（tests README 散文）", 34, truth_get_singleton,
     doc_single("backend/tests/README.md", r"`get_singleton\(\)` (\d+) 处",
                "tests README get_singleton")),
    # 2026-09-30 第四轮补：冒烟数在这句话里也是**散文举例**，此前只有
    # `通过 N 项 / 失败 0 项` 那三处被钉住，这句没人管 —— 一并钉上。
    ("后端冒烟断言数（tests README 散文）", 971, None,
     doc_single("backend/tests/README.md", r"冒烟 (\d+)、", "tests README 散文冒烟数")),
    ("parse_date 调用点（tests README 散文）", 11, truth_parse_date,
     doc_single("backend/tests/README.md", r"`parse_date` (\d+) 处", "tests README parse_date")),

    # ---- tests/README.md 的**命令注释**里那个数 ----
    # 2026-09-29 补：这一段是 `# 全部检查（含 OpenAPI 64/91，需 fastapi 依赖）`，
    # 藏在代码块的注释里，**两轮复查都没人管**（09-19 那轮把它从 56/81 改成 64/91 就收了）。
    # 同一页第 17 行写着 75/107 是对的 —— 于是同一份文件里两个数互相矛盾而没人发现。
    # 教训：代码块注释里的数字，比正文里的更难被看见。
    ("OpenAPI 路径数（tests README 命令注释）", 89, None,
     doc_single("backend/tests/README.md", r"含 OpenAPI (\d+)/\d+", "tests README OpenAPI 路径")),

    ("store 可变全局数", 29, truth_store_globals,
     doc_single("frontend/README.md", r"\*\*(\d+) 个可变全局", "可变全局数")),
    ("store 可变容器数", 8, truth_store_containers,
     doc_single("frontend/README.md", r"个可变全局 \+ (\d+) 个可变容器", "可变容器数")),
    ("store setter 数", 27, truth_store_setters,
     doc_single("frontend/README.md", r"只有 \*\*(\d+) 个 setter\*\*", "setter 数")),

    ("数据表数", 16, truth_tables,
     doc_single("backend/app/db/README.md", r"\| (\d+) 张表 \+ 4 张关联表 \|", "db 表数")),
    ("方言能力位字段数", 6, truth_capability_fields,
     doc_single("backend/app/db/README.md", r"\*\*(\d+) 个字段，与 `dialects\.py`", "能力位字段数")),
    ("仓储数", 14, truth_repositories,
     doc_single("backend/app/repositories/README.md", r"(\d+) 个具体仓储", "仓储数")),

    ("get_singleton 调用点", 34, truth_get_singleton,
     doc_single("backend/app/repositories/README.md", r"全项目 \*\*(\d+) 处调用\*\*",
                "get_singleton 调用点")),
    ("parse_date 调用点", 11, truth_parse_date,
     doc_single("backend/app/core/README.md", r"（\*\*(\d+) 处调用\*\*",
                "parse_date 调用点")),

    ("根科目数", 5, truth_root_accounts,
     doc_single("docs/说明文档/业务模型/分类与账户统一模型.md", r"根科目（(\d+) 个）", "根科目数")),
    ("系统科目数", 3, truth_system_accounts,
     doc_single("docs/说明文档/业务模型/分类与账户统一模型.md", r"系统科目（(\d+) 个）", "系统科目数")),

    ("import-linter 包数", 6, truth_contract_packages,
     doc_single("docs/说明文档/架构/模块化架构.md", r"这 (\d+) 个包必须", "契约包数")),

    # ---- 根 README 与可视化架构图：同一批事实的第二、第三处抄写点 ----
    # 这两处以前完全没人管：根 README 一度同时写着 42 与 44 个模块，
    # 而 `前后端架构图.html` 抄了 12 处旧值且不在 `.md` 扫描范围内，所以烂得最久。
    ("前端 js 模块数（根 README）", 72, truth_js_modules,
     doc_single("README.md", r"零构建 · (\d+) 个模块", "根 README 模块数")),
    ("app.js 行数（根 README）", 197, truth_app_js_lines,
     doc_single("README.md", r"app\.js\s+入口（(\d+) 行）", "根 README app.js 行数")),
    ("接口路径数（根 README）", 89, None,
     doc_single("README.md", r"HTTP 边界\s+→ (\d+) 路径", "根 README 路径数")),
    ("接口操作数（根 README）", 125, None,
     doc_single("README.md", r"路径 / (\d+) 操作", "根 README 操作数")),

    ("前端 js 模块数（架构图）", 72, truth_js_modules,
     doc_single("前后端架构图.html", r"前端 (\d+) 个 JS 模块 · 零构建", "架构图模块数")),
    ("app.js 行数（架构图）", 197, truth_app_js_lines,
     doc_single("前后端架构图.html", r"入口：启动、顶栏交互（(\d+) 行）", "架构图 app.js 行数")),
    ("接口路径数（架构图）", 89, None,
     doc_single("前后端架构图.html", r"后端 (\d+) 接口路径 · \d+ 操作", "架构图路径数")),
    ("接口操作数（架构图）", 125, None,
     doc_single("前后端架构图.html", r"后端 \d+ 接口路径 · (\d+) 操作", "架构图操作数")),

    # ---- 分层 / 目录数 ----
    ("app/ 功能层目录数", 8, truth_app_dirs,
     doc_single("backend/app/README.md", r"分成 (\d+) 个目录", "app 目录数")),
    ("功能层数（后端架构）", 8, truth_app_dirs,
     doc_single("docs/说明文档/架构/后端架构.md", r"九个单元：\*\*(\d+) 个功能层", "功能层数")),

    # ---- 前端架构.md 里的 store 计数（与 frontend/README.md 是同一组事实，两处都得对）----
    ("store 可变全局数（前端架构）", 29, truth_store_globals,
     doc_single("docs/说明文档/架构/前端架构.md",
                r"(\d+) 个可变全局 \+ \d+ 个可变容器", "前端架构可变全局")),
    ("store 可变容器数（前端架构）", 8, truth_store_containers,
     doc_single("docs/说明文档/架构/前端架构.md",
                r"\d+ 个可变全局 \+ (\d+) 个可变容器", "前端架构可变容器")),
    ("store 可变全局数（前端架构 · 状态收口）", 29, truth_store_globals,
     doc_single("docs/说明文档/架构/前端架构.md", r"(\d+) 个可变全局收在", "前端架构 store 收口")),

    # ---- 个人侧分类预设 ----
    ("分类预设数", 27, truth_category_presets,
     doc_single("docs/说明文档/业务模型/分类与账户统一模型.md", r"(\d+) 个分类预设", "分类预设数")),

    # ==================================================================
    # 以下一组是 2026-09-16 晚复查补上的。
    # 此前 `check_doc_counts` 79/79 全绿，却仍有 12 处计数过期 ——
    # 根因就是「视图数 / 设置标签数 / 动作表在架构图里的抄写点 / store 可变全局在架构图里的写法」
    # 全都不在断言范围里。凡是**同一事实有多个抄写点**的，这里都要逐个钉住。
    # ==================================================================

    # ---- 视图数（VIEWS）----
    ("视图数（PWA 文档）", 13, truth_views,
     doc_single("docs/说明文档/部署运维/PWA 与离线策略.md",
                r"把 (\d+) 个视图全静态引入", "PWA 视图数")),
    ("视图数（架构图）", 13, truth_views,
     doc_single("前后端架构图.html",
                r"一个视图一个文件（(\d+) 个", "架构图视图数")),

    # ---- 设置页标签数（SETTINGS_TABS；4 处抄写点）----
    ("设置页标签数（frontend）", 9, truth_settings_tabs,
     doc_single("frontend/README.md",
                r"个一级视图、(\d+) 个设置标签", "frontend 标签数")),
    ("设置页标签数（前端架构）", 9, truth_settings_tabs,
     doc_single("docs/说明文档/架构/前端架构.md",
                r"\+ (\d+) 个设置标签", "前端架构标签数")),
    ("设置页标签数（后端架构）", 9, truth_settings_tabs,
     doc_single("docs/说明文档/架构/后端架构.md",
                r"`SETTINGS_TABS` 声明（现 (\d+) 个", "后端架构标签数")),
    ("设置页标签数（架构图）", 9, truth_settings_tabs,
     doc_single("前后端架构图.html",
                r"个页面、(\d+) 个设置标签", "架构图标签数")),
    ("设置页标签数（根 README）", 9, truth_settings_tabs,
     doc_single("README.md", r"设置页 \*\*(\d+) 个标签", "根 README 标签数")),
    ("设置页标签数（架构图 · 总述）", 9, truth_settings_tabs,
     doc_single("前后端架构图.html", r"设置页 (\d+) 个标签", "架构图总述标签数")),

    # ---- 一级菜单数（VIEWS 里 `hidden` 与 `bottom` 之外的项）----
    # 2026-09-29 补。此前**只有** `truth_views`（VIEWS 长度 = 12）这一个断言，
    # 于是「一级菜单 8」（AI 面板落地前的值）在四处文档里活了下来 ——
    # 三个数差在语义上（视图 12 / 一级菜单 9 / 设置标签 12），必须分开钉。
    ("一级菜单数（根 README）", 9, truth_main_views,
     doc_single("README.md", r"侧栏 \*\*(\d+) 个一级菜单", "根 README 一级菜单")),
    ("一级菜单数（后端架构）", 9, truth_main_views,
     doc_single("docs/说明文档/架构/后端架构.md",
                r"\*\*前端有 (\d+) 个一级菜单", "后端架构一级菜单")),
    ("一级菜单数（frontend README）", 9, truth_main_views,
     doc_single("frontend/README.md", r"（(\d+) 个主菜单", "frontend 主菜单数")),
    ("一级菜单数（架构图）", 9, truth_main_views,
     doc_single("前后端架构图.html", r"(\d+) 个一级菜单", "架构图一级菜单")),
    ("一级菜单数（前端架构 · 目录树）", 9, truth_main_views,
     doc_single("docs/说明文档/架构/前端架构.md",
                r"# 视图：一级菜单 (\d+) 个", "前端架构一级菜单")),

    # ---- 目录树里的文件数（`views/` 各层与 `forms/`）----
    # 2026-09-29 补。这几个数此前**一个都没进断言**，所以「views/ 少了 3 个文件」
    # 这种漂移只能靠人肉 `ls` 才发现。注意与 `truth_views()`（= VIEWS 条目数）
    # 是**不同的量**：12 个视图 ≠ 顶层 11 个 .js。
    ("views 文件数（架构图）", 12, lambda: truth_view_files("top"),
     doc_single("前后端架构图.html", r"顶层 (\d+) 个 \.js", "架构图 views 顶层文件数")),
    ("views/investment 文件数（架构图）", 9, lambda: truth_view_files("investment"),
     doc_single("前后端架构图.html", r"investment/ (\d+) ", "架构图 investment 文件数")),
    ("views/ai_panel 文件数（架构图）", 4, lambda: truth_view_files("ai_panel"),
     doc_single("前后端架构图.html", r"ai_panel/ (\d+) ", "架构图 ai_panel 文件数")),
    ("views/settings 文件数（架构图）", 11, lambda: truth_view_files("settings"),
     doc_single("前后端架构图.html", r"settings/ (\d+)；", "架构图 settings 文件数")),
    ("widgets 渲染器数（架构图）", 7, lambda: truth_view_files("ai_panel_widgets"),
     doc_single("前后端架构图.html", r"widgets/ (\d+) 个渲染器", "架构图 widgets 渲染器数")),
    ("forms 文件数（架构图）", 7, truth_form_files,
     doc_single("前后端架构图.html", r"弹窗表单（(\d+) 个）", "架构图 forms 文件数")),
    ("forms 文件数（前端架构）", 7, truth_form_files,
     doc_single("docs/说明文档/架构/前端架构.md", r"# 模态表单（(\d+) 个）", "前端架构 forms 文件数")),
    ("settings 文件数（前端架构）", 11, lambda: truth_view_files("settings"),
     doc_single("docs/说明文档/架构/前端架构.md",
                r"# 设置页：(\d+) 个 \.js", "前端架构 settings 文件数")),

    # ---- 数据表数（架构图那一处此前无人管）----
    # 2026-10-02：15 → 16（定期交易 `recurring_plans`），关联表 3 → 4。
    ("数据表数（架构图 · 模型数）", 16, truth_tables,
     doc_single("前后端架构图.html", r"张表（(\d+) 个模型 \+ 4 张关联表）", "架构图模型数")),

    # ---- 动作表条数：架构图里抄了 5 遍，逐个钉 ----
    ("动作表条数（架构图 · 目录树）", 82, truth_actions,
     doc_single("前后端架构图.html",
                r"动作表：data-act → 处理函数（(\d+) 条）", "架构图动作表 1")),
    ("动作表条数（架构图 · 层级说明）", 82, truth_actions,
     doc_single("前后端架构图.html",
                r"actions 是 (\d+) 条按钮动作表", "架构图动作表 2")),
    ("动作表条数（架构图 · 模块卡）", 82, truth_actions,
     doc_single("前后端架构图.html",
                r'<span class="mod">(\d+) 条动作表</span>', "架构图动作表 3")),
    ("动作表条数（架构图 · 表格）", 82, truth_actions,
     doc_single("前后端架构图.html",
                r"由一张 (\d+) 条的表决定点它执行什么", "架构图动作表 4")),
    ("动作表条数（架构图 · e2e 段）", 82, truth_actions,
     doc_single("前后端架构图.html",
                r"因为 (\d+) 个按钮光靠浏览器点不完", "架构图动作表 5")),
    ("动作表条数（前端架构）", 82, truth_actions,
     doc_single("docs/说明文档/架构/前端架构.md",
                r"动作注册表：(\d+) 条动作", "前端架构动作表")),
    ("动作表条数（frontend 兜底句）", 82, truth_actions,
     doc_single("frontend/README.md",
                r"点不到全部 (\d+) 个动作", "frontend 动作表兜底")),

    # ---- store 可变全局：架构图里的两个抄写点 ----
    ("store 可变全局数（架构图 · 目录树）", 29, truth_store_globals,
     doc_single("前后端架构图.html",
                r"运行期状态（(\d+) 个可变全局", "架构图全局 1")),
    ("store 可变全局数（架构图 · 状态卡）", 29, truth_store_globals,
     doc_single("前后端架构图.html",
                r"(\d+) 个可变全局 \+ 8 个可变容器全部收在", "架构图全局 2")),

    # ---- 前端 e2e 断言数：除 frontend/README.md 之外还有三个抄写点 ----
    ("前端 e2e 断言数（docs 索引）", 251, None,
     doc_single("docs/README.md", r"\*\*(\d+) 项断言\*\*", "docs 索引 e2e 数")),
    ("前端 e2e 断言数（前端架构）", 251, None,
     doc_single("docs/说明文档/架构/前端架构.md", r"\*\*(\d+) 项断言\*\*", "前端架构 e2e 数")),
    ("前端 e2e 断言数（架构图 · 目录树）", 251, None,
     doc_single("前后端架构图.html", r"无头浏览器，(\d+) 项断言", "架构图 e2e 数 1")),
    ("前端 e2e 断言数（架构图 · PWA 段）", 251, None,
     doc_single("前后端架构图.html",
                r'共 <span class="num">(\d+)</span> 项断言', "架构图 e2e 数 2")),

    # ---- 冒烟 / e2e 断言数：同源数字散落在多个 README 与架构图里 ----
    # 这几个抄写点以前**完全没人管**（`backend/README.md` 一度还写着 739），
    # 而上面那批 `doc_single` 只钉住了其中一个文件 —— 加这一组补上。
    ("后端冒烟断言数（backend/README）", 971, None,
     doc_single("backend/README.md", r"通过 (\d+) 项 / 失败 0 项", "backend README 冒烟数")),
    ("后端冒烟断言数（根 README）", 971, None,
     doc_single("README.md", r"通过 (\d+) 项 / 失败 0 项", "根 README 冒烟数")),
    ("后端冒烟断言数（后端架构）", 971, None,
     doc_single("docs/说明文档/架构/后端架构.md", r"接口冒烟测试（(\d+) 项断言）", "后端架构冒烟数")),
    ("前端 e2e 断言数（根 README）", 251, None,
     doc_single("README.md", r"（无头浏览器，(\d+) 项）", "根 README e2e 数")),
    ("前端 js 模块数（PWA 与离线）", 72, truth_js_modules,
     doc_single("docs/说明文档/部署运维/PWA 与离线策略.md", r"不列全 (\d+) 个模块", "PWA 模块数")),
    ("前端 js 模块数（架构图 · 前端标签）", 72, truth_js_modules,
     doc_single("前后端架构图.html", r"前端 · (\d+) 模块", "架构图前端标签模块数")),

    # ---- 前端 js 模块数：前端架构.md 里的「find 结果」也是抄写点 ----
    ("前端 js 模块数（前端架构 · find 结果）", 72, truth_js_modules,
     doc_single("docs/说明文档/架构/前端架构.md", r"wc -l` = (\d+)", "前端架构 find 数")),

    # ---- CSS 行数（2026-09-19 补上）：它此前是断言盲区，862 挂了很久 ----
    ("CSS 行数（前端架构）", 1918, truth_css_lines,
     doc_single("docs/说明文档/架构/前端架构.md", r"\| (\d+) 行单文件", "前端架构 CSS 行数")),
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
    ("docs/说明文档/架构/前端架构.md", r"通过 207|25 个可变全局",
     "旧 e2e 断言数 207 / 旧 store 全局数 25"),

    ("docs/说明文档/架构/前端架构.md", r"2[246] 个可变全局|754 行|350 行", "旧计数"),
    ("docs/说明文档/业务模型/分类与账户统一模型.md", r"23 个分类预设", "旧分类预设数"),
    ("docs/说明文档/架构/后端架构.md", r"七个是功能层|八个单元", "旧分层单元数"),
    ("docs/README.md", r"4575", "旧 legacy 行数 4575"),
    ("docs/README.md", r"\|\s*`#/positions`\s*\|", "旧「持仓」页路由行（已改为 #/investment）"),

    ("docs/说明文档/架构/后端架构.md", r"持仓页|「持仓」页", "旧「持仓」页名（已改为投资页）"),

    ("frontend/manifest.webmanifest", r"#/positions", "旧 PWA 快捷方式地址（已改为 #/investment）"),

    ("backend/app/README.md", r"分成 7 个目录", "旧目录数 7"),

    # ---- 年度分析（2026-09-17）：新增 annual.js 与一组断言后的旧值 ----
    ("README.md",
     r"后端 739|前端 207|通过 739|739 断言|739 项|207 项|51 个模块|零构建 · 51",
     "旧断言数 739 / 207 与旧模块数 51"),
    ("backend/README.md", r"739|799", "旧冒烟断言数 739 / 799"),
    ("backend/tests/README.md", r"786|前端 211|模块 51",
     "旧断言数 786 / 211 与旧模块数 51"),
    ("docs/说明文档/架构/后端架构.md", r"739|799", "旧冒烟断言数 739 / 799"),
    ("docs/README.md", r"211 项|227 项|51 个模块", "旧 e2e 数 211 / 227 · 旧模块数 51"),
    ("docs/说明文档/架构/前端架构.md", r"211 项|227 项|共 51 个模块", "旧 e2e 数 211 / 227 · 旧模块数 51"),
    ("docs/说明文档/部署运维/PWA 与离线策略.md", r"51 个模块", "旧模块数 51"),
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
    ("docs/说明文档/架构/前端架构.md", r"183 项", "旧 e2e 断言数 183"),
    ("backend/tests/README.md", r"前端 183|183、", "旧 e2e 断言数 183"),

    ("frontend/README.md", r"8 个设置标签|69 个动作", "旧设置标签数 8 / 旧动作表 69"),
    ("docs/说明文档/架构/前端架构.md", r"8 个设置标签|= 44", "旧设置标签数 8 / 旧模块数 44"),
    ("docs/说明文档/架构/后端架构.md", r"声明（现 8 个", "旧设置标签数 8"),
    ("前后端架构图.html",
     # ⚠️ 这里**不能裸禁 `69 个`**：69 现在是架构图里**正确的模块数**，而且有四种写法
     # （`69 个 JS 模块` / `拆成了 69 个模块` / `← 69 个模块` / `拆成 69 个模块的前提`），
     # 负向断言只能排除其中一种 ⇒ 剩下三种会被自己的规则误杀（实测：3 处假阳性）。
     # 而 69 作为**旧动作表条数**（真值已 80）仍不许回来。正确做法是禁**语境**不是禁数字：
     # 只钉「69 + 动作表量词」的组合，让「69 个模块」这类正确写法自由通过。
     # ——「同一个数字在不同事实上一个已对、一个是错的」是 FORBIDDEN 最常见的假阳性来源。
     #
     # 📌 **回放取证（2026-09-29）**：这条规则**不是恒绿的哨兵** —— 逐版本回放
     # `git log --format=%h -- 前后端架构图.html`（13 个版本）后，在 `e345dd3` / `8e6bd68`
     # 两版里实测命中：`8 个设置标签`×1、`24 个可变全局`×2、`69 条`×4、`69 个按钮`×1。
     # 唯独 `69 个动作` 历史零命中，保留它只是因为「换一种量词写回来」的概率不低，
     # 属廉价保险，不是实测过的旧值。
     r"8 个设置标签|24 个可变全局|10 个 \+|69 条|69 个动作|69 个按钮",
     "旧设置标签 8 / 旧全局数 24 / 旧视图数 10 / 旧动作表 69"),

    ("docs/说明文档/部署运维/PWA 与离线策略.md", r"44 个模块|10 个视图|57 条|82 个",
     "旧模块数 44 / 旧视图数 10 / 旧接口计数 57-82"),
    ("backend/tests/README.md", r"57/82|64/91|56/81",
     "旧接口计数 57/82 · 64/91 · 56/81（同理放大到别处的两个更旧的写法）"),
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
    ("docs/说明文档/架构/后端架构.md", r"ensure_bootstrapped",
     "失效符号 ensure_bootstrapped（真名 main.py::_bootstrap）"),
    ("docs/说明文档/业务模型/分类与账户统一模型.md", r"seed_account_tree",
     "失效符号 seed_account_tree（真名 seed_personal_category_tree）"),
    ("前后端架构图.html", r"ensure_bootstrapped|seed_account_tree",
     "失效符号 ensure_bootstrapped / seed_account_tree"),

    # ---- 侧栏改版（2026-09-17）：设置下沉到底部 + 菜单可拖动排序 ----
    # app.js 行数 128 → 123（去掉侧栏底部那几行的回填）。**按事实禁，不按文件禁** ——
    # 这个数字散在根 README / 架构图 / 前端架构三份文档里，逐个正断言只是补了「一处」。
    ("README.md", r"app\.js\s+入口（128 行）", "旧 app.js 行数 128"),
    ("前后端架构图.html", r"128 行", "旧 app.js 行数 128"),
    ("docs/说明文档/架构/前端架构.md", r"共 128 行", "旧 app.js 行数 128"),
    # 已经移除的侧栏底部信息：锚点 / 样式类 / 文案都不许再回来
    ("frontend/index.html", r"sidebar-foot|foot-accounts|foot-api|数据存储", "旧侧栏底部信息"),
    ("frontend/js/registry.js", r"foot-accounts|foot-tx", "旧侧栏底部回填代码"),
    ("README.md", r"侧栏 \*\*7 个一级菜单", "旧侧栏菜单数 7（折旧加入后现 8）"),
    ("docs/说明文档/架构/后端架构.md", r"前端有 7 个一级菜单", "旧侧栏菜单数 7"),

    # ---- 多用户支持（2026-09-18）：User 模型 / auth 路由 / user_id 隔离落地 ----
    # 前端多出 auth.js + auth-view.js（52→54），app.js 入口 123→175，
    # 数据表 +users（14→15），服务端 +auth 路由（60/86→64/91）。
    ("README.md", r"零构建 · 52|52 个模块", "旧前端模块数 52"),
    ("frontend/README.md", r"共 52 个模块", "旧前端模块数 52"),
    ("docs/README.md", r"（52 个模块", "旧前端模块数 52"),
    ("docs/说明文档/架构/前端架构.md", r"共 52 个模块|= 52", "旧前端模块数 52"),
    ("docs/说明文档/部署运维/PWA 与离线策略.md", r"不列全 52 个模块", "旧前端模块数 52"),
    ("前后端架构图.html", r"52 个 JS 模块|· 52 模块|52 个模块", "旧前端模块数 52"),
    ("README.md", r"入口（123 行）", "旧 app.js 行数 123"),
    ("前后端架构图.html", r"123 行", "旧 app.js 行数 123"),
    ("docs/说明文档/架构/前端架构.md", r"共 123 行", "旧 app.js 行数 123"),
    ("backend/app/db/README.md", r"14 张表", "旧数据表数 14"),
    # 2026-10-02 定期交易模块 Phase 2 加了 `recurring_plans`（业务表 15→16）
    # 与 `recurring_tags`（关联表 3→4）。真值必须实测 `len(Base.metadata.tables)`，
    # 别靠推算 —— 推算正是「文档写少一张表」的原罪。
    ("backend/app/db/README.md", r"15 张表 \+ 3 张关联表", "旧表数 15 + 3（真值 16 + 4）"),
    ("backend/app/routers/README.md", r"路径 60 条|操作 86 个|实测 60 / 86", "旧接口计数 60/86"),
    ("README.md", r"→ 60 路径|/ 86 操作", "旧接口计数 60/86"),
    ("前后端架构图.html", r"60 接口路径|60 路径|86 操作", "旧接口计数 60/86"),
    ("backend/tests/README.md", r"60/86", "旧接口计数 60/86"),

    # ---- 启动态修复（2026-09-18）：登录页不再先闪「工作台」再跳走 ----
    # app.js 入口 175 → 189（未登录分支改成「先同步画登录页，再问要不要初始化」，
    # 顶栏事件改成判空绑定）。同一次改动还把首屏归属搬到了 index.html 的内联脚本。
    #
    # 📌 回放结论（2026-09-29）：`frontend/js/app.js` 确实在 `cef9ad7` 是 175 行，
    # 但 **README.md 与 前端架构.md 从没写过 175** —— 它们当时滞后停在 123，之后直接跳到 189
    # （`git --follow` 逐版本核对：只有 `前后端架构图.html` 写过 175）。
    # 所以这两条是**预防性哨兵**（防有人捡回旧稿），不是实测过的旧值，历史零命中属正常。
    ("README.md", r"入口（175 行）", "旧 app.js 行数 175"),
    ("前后端架构图.html", r"175</span> 行|175 行", "旧 app.js 行数 175"),
    ("docs/说明文档/架构/前端架构.md", r"共 175 行", "旧 app.js 行数 175"),

    # ------------------------------------------------------------------
    # 用户管理 + 头像（2026-09-19）：前端 +2 模块（54→56）、设置标签 +2（9→11）、
    # 服务端 +4 路径 / +5 操作（64/91→68/96）、CSS 862→1051。
    # （2026-09-21 复查：CSS 随「凭证优化」再涨到 1109，已同步本文件的 CHECKS
    #  与 `docs/说明文档/架构/前端架构.md`；此行以下的 1051 是那一次同步的历史记录。）
    #
    # 这一组的抄写点散在 8 份文档里 —— 逐个加正断言只钉得住「一处」，
    # 上一轮 42/44/183/69/24 就是这么漏过去的。**按事实禁，不按文件禁。**
    # ------------------------------------------------------------------
    ("README.md",
     r"零构建 · 54|54 个模块|→ 64 路径|/ 91 操作",
     "旧模块数 54 / 旧接口计数 64-91"),
    ("frontend/README.md", r"共 54 个模块",
     "旧模块数 54"),
    ("docs/README.md", r"54 个模块", "旧模块数 54"),
    ("docs/说明文档/架构/前端架构.md",
     r"共 54 个模块|= 54|862 行",
     "旧模块数 54 / 旧 CSS 行数 862"),
    ("docs/说明文档/部署运维/PWA 与离线策略.md",
     r"不列全 54 个模块|路径 5[89] 条|操作 8[34] 个",
     "旧模块数 54 / 旧接口计数 58-83 · 59-84"),
    ("backend/app/routers/README.md", r"路径 64 条|操作 91 个|实测 64 / 91",
     "旧接口计数 64/91"),
    ("前后端架构图.html",
     r"54 个 JS 模块|· 54 模块|54 个模块|64 接口路径|· 64 路径|64 路径 / 91 操作"
     r"|>64<|>91<|settings/ 8 个",
     "旧模块数 54 / 旧接口计数 64-91 / 旧 settings 文件数 8"),

    # ---- 多用户.md 的失效符号（2026-09-19 重写时清掉）----
    # 这一篇曾被放在「说明文档/（已实施）」层却含设计稿里的虚构符号，
    # 而 FORBIDDEN 没覆盖它 —— ensure_bootstrapped 正是 09-16 清过一轮、
    # 又从这条缝里溜回来的那一个。文档搬到别的层也要同步这里的路径。
    ("docs/说明文档/业务模型/多用户.md",
     r"ensure_bootstrapped|get_repos_no_user|migration\.py|migrate_to_multi_user"
     r"|seed_demo_on_register",
     "失效符号：真名分别是 main.py::_bootstrap / Depends(get_session) / 不存在 / 不存在 / 不存在"),

    # ---- 分期与折旧重构设计.md 的失效符号（2026-09-21 两次重写时清掉）----
    # ⚠️ 路径已于 2026-09-29 从 `docs/待开发/` 改为 `docs/说明文档/`（Phase 0–5 全落地，
    # 判据 `Installment.kind` 已被违反 ⇒ 按目录约定搬走）。搬文件时这条路径必须同步，
    # 否则 `check()` 会直接报「文档被搬走了？同步 FORBIDDEN」。
    # 它现在住在说明文档层，却是该层里**两篇不参加 CHECKS 的文档之一**
    # （另一篇：`多用户.md` —— 见模块 docstring 的覆盖缺口段）。
    # 规划稿里「现状分析」抄的是活事实、引用的函数名也得真实存在。
    # 09-21 首次复查清掉：两个自创的常量名 + 一个不存在的交易类型登记表符号 + 一处写错的字段数。
    # 09-21 改写 v4.0 时又加了两条，它们是**设计结论**，写出来就等于方案回退：
    #   ① `amortize` —— v4.0 定为「摊销流水复用 expense、不新增交易类型」，
    #      正文里再出现这个词必然是在描述旧方案（哪怕作为对比表格的一格也不行）；
    #   ② `@root_validator` —— pydantic v1 写法，本仓是 >=2.9。
    # 注意本文件重写后**不要在正文里再写出这些字面量**（哪怕是为了说明「它不存在」）——
    # 那正是 ensure_bootstrapped 当年溜回来的路径。想说明「早期稿子写错了」，
    # 请写成「早期设计稿里那几个虚构符号」或「上一版那个专用的摊销类型」。
    #
    # 📌 回放足迹（2026-09-29）：`--replay` 对当前路径报「零命中」是**工具盲区不是规则错** ——
    # 这篇在 `3a25a4b` 被 git 记成 `A 新路径 + D 旧路径`（正文改动过大，认不出改名），
    # `--follow` 跨不过去。它的前身 `docs/待开发/分期功能重构设计.md` 在 `bca31c0`
    # 对同一正则**命中 44 处**。**别因为回放报零命中就把这条删了。**
    ("docs/说明文档/专项设计/分期与折旧重构设计.md",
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
     r"|点不到全部 75|7 个主菜单",
     "旧前端模块 56 / 旧动作表 75 / 旧 store 27+7+25 / 旧一级视图 8 / 旧主菜单 7"),
    ("docs/README.md", r"（56 个模块", "旧前端模块 56"),
    ("docs/说明文档/架构/前端架构.md",
     r"共 56 个模块|= 56|wc -l` = 56|27 个可变全局|7 个可变容器|动作注册表：75",
     "旧前端模块 56 / 旧 store 27+7 / 旧动作表 75 / 旧一级视图 8"),
    ("docs/说明文档/架构/后端架构.md",
     r"前端有 7 个一级菜单|7 个一级菜单（总览",
     "旧一级菜单 7"),
    ("docs/说明文档/部署运维/PWA 与离线策略.md",
     r"不列全 56 个模块|10 个视图全静态引入", "旧前端模块 56 / 旧视图数 10"),
    ("docs/说明文档/业务模型/分类与账户统一模型.md", r"25 个分类预设", "旧分类预设数 25"),
    ("backend/app/routers/README.md",
     r"路径 68 条|操作 96 个|实测 68 / 96", "旧接口计数 68/96"),
    ("backend/app/repositories/README.md", r"23 处调用|真实调用点是 23 处", "旧 get_singleton 23"),
    ("前后端架构图.html",
     r"56 个 JS 模块|· 56 模块|56 个模块|68 接口路径|68 路径 / 96 操作|>68<|>96<"
     r"|68 路径|96 操作|75 条动作表|75 条按钮|一张 75 条|75 个按钮|27 个可变全局"
     r"|7 个可变容器|7 个一级菜单|10 个 \+ settings|8 个页面、11 个设置标签",
     "旧前端模块 56 / 旧接口 68-96 / 旧动作表 75 / 旧 store 27+7 / 旧一级菜单 7 / 旧视图 10 / 旧一级视图 8"),
    ("backend/app/main.py",
     r"64→62 / 91→89|路径 64 条 / 操作 91 个"
     r"|72 / 103|70 / 101|路径 72 条 / 操作 103 个"
     r"|75 / 107|73 / 105",
     "旧接口计数注释 64/91 · 72/103 · 70/101 · 75/107 · 73/105"
     "（真值 2026-09-30：开启态 81 / 114，关停投资 79 / 112）"),

    # ------------------------------------------------------------------
    # 2026-09-29 漂移复查：把这一轮同步掉的旧值全部禁回流。
    # 上一轮（09-21）把 expected 停在旧值，于是 `check_doc_counts.py` 自己
    # 给不出绿灯、也就没人再跑它 —— 旧值一路攒到 18 处（js 模块 58→69、
    # OpenAPI 72/103→75/107、e2e 241→251、CSS 1109→1402、get_singleton 24→28、
    # 视图 11→12、设置标签 11→12、冒烟 853→845）。
    # **禁回流要按「事实 + 语境」禁**：`58` 这种裸数字在文档里到处都是（行号、金额），
    # 只禁带量词的短语，否则 FORBIDDEN 自己就会变成假阳性制造机。
    # ------------------------------------------------------------------
    ("frontend/README.md", r"共 58 个模块|通过 241 项|11 个设置标签|241 项断言",
     "旧前端模块 58 / 旧 e2e 241 / 旧设置标签 11"),
    ("docs/README.md", r"58 个模块|241 项断言|241 项",
     "旧前端模块 58 / 旧 e2e 241"),
    ("docs/说明文档/架构/前端架构.md",
     r"共 58 个模块|= 58|wc -l` = 58|241 项断言|241 项|11 个设置标签|1109 行"
     r"|模态表单（5 个）|一个视图一个文件，各自导出",
     "旧前端模块 58 / 旧 e2e 241 / 旧设置标签 11 / 旧 CSS 1109 "
     "/ 旧 forms 文件数 5 / 旧 views 树首行"),
    ("docs/说明文档/部署运维/PWA 与离线策略.md",
     r"不列全 58 个模块|11 个视图|把 11 个|路径 72 条 / 操作 103 个|72 条 / 103 个",
     "旧前端模块 58 / 旧视图数 11 / 旧接口计数 72-103"),

    # `modules/investment/README.md` 的两处都不在 CHECKS 里（它是 §4.6 说的零覆盖之一），
    # 所以只能靠 FORBIDDEN 兜住这两个**已经改对过的**旧说法：
    #   · `59 → 57` 是接口计数的老值（真值：75 → 73）；
    #   · 「启动期读取，改了必须重启」漏掉了热切换入口 —— 设置页「模块管理」
    #     的开关是**本进程立即生效**的，只有「手改 config.yaml」才需要重启。
    ("backend/app/modules/investment/README.md",
     r"59 → 57|启动期读取，改了必须重启",
     "旧关停态接口计数 59→57 / 漏掉热切换入口的旧说法"),
    ("docs/说明文档/架构/后端架构.md",
     r"`SETTINGS_TABS` 声明（现 11|接口冒烟测试（853|接口冒烟测试（861|853 项断言|861 项断言",
     "旧设置标签 11 / 旧冒烟 853 / 旧冒烟 861"),
    ("backend/app/routers/README.md", r"路径 72 条|操作 103 个|实测 72 / 103|实测得到 70 / 101",
     "旧接口计数 72/103 / 旧关停态 70/101（真值：开启态 75 / 107，关停投资 73 / 105）"),
    ("backend/app/repositories/README.md", r"24 处调用|真实调用点是 24 处",
     "旧 get_singleton 24"),
    ("backend/tests/README.md",
     r"通过 853|853 项|853 / 0|861 项|冒烟 861|\*\*861\*\*|\*\*845\*\*|845 \|",
     "旧冒烟 853 / 旧冒烟 861 / 旧 envLock 冒烟 845"),
    ("backend/README.md", r"通过 853|853 项|通过 861|861 项|861 断言", "旧冒烟 853 / 旧冒烟 861"),
    ("README.md",
     r"零构建 · 58|58 个模块|→ 72 路径|/ 103 操作|通过 853|853 项|无头浏览器，241|241 项"
     r"|后端 861|通过 861|861 项|861 断言|= \*\*853\*\*|= \*\*837\*\*|— \*\*837\*\*"
     r"|设置页 \*\*11 个标签",
     "旧前端模块 58 / 旧接口 72-103 / 旧冒烟 853-837-861 / 旧 e2e 241 "
     "/ 旧设置标签 11"),
    ("前后端架构图.html",
     r"58 个 JS 模块|· 58 模块|58 个模块|72 接口路径|72 路径 / 103 操作|103 操作"
     r"|241 项断言|11 个设置标签|11 个视图|一个视图一个文件（11"
     r"|11 个标签|settings/ 10 个|弹窗表单（5 个）"
     r"|17 张表|14 个模型|reconciliation 对账 · analytics 统计",
     "旧前端模块 58 / 旧接口 72-103 / 旧 e2e 241 / 旧设置标签 11 / 旧视图 11 "
     "/ 旧 settings 与 forms 文件数 / 旧表数 17（14 模型）"
     "/ 旧 domain 行（把 personal 模块的 reconciliation 与 analytics 写进核心层）"),

    # ------------------------------------------------------------------
    # 2026-10-04：e2e 断言数 **254 → 251**。
    # 减的是 closing 标签移除（设置标签 10→9，循环少 1 项）+ 主菜单 9→10（+1 项）
    # + recurring 默认顺序校验。254 是上一轮的真值，按文件禁「254 + 量词」的词组。
    # （原 251 禁令已移除——251 现在是正确值。）
    # ------------------------------------------------------------------
    ("frontend/README.md", r"通过 254 项", "旧 e2e 254（真值 251）"),
    ("docs/README.md", r"254 项断言", "旧 e2e 254（真值 251）"),
    ("docs/说明文档/架构/前端架构.md", r"254 项断言", "旧 e2e 254（真值 251）"),
    ("前后端架构图.html", r"254 项断言", "旧 e2e 254（真值 251）"),
    ("README.md", r"无头浏览器，254|254 项|前端 254 断言", "旧 e2e 254（真值 251）"),
    ("backend/tests/README.md", r"前端 254", "旧 e2e 254（真值 251）"),

    # ------------------------------------------------------------------
    # 2026-10-01：e2e 断言数 **253 → 254**。
    # 增的是 §0 静态校验里那条「AI 组件池：后端发 id + 前端按下标定位」——
    # 池中组件没有 id 时，点「添加」会被 `if (!widget) return;` **静默吞掉**
    # （网格不动、弹窗不关、控制台一个字不报），正落在「浏览器点不到、日志不报」
    # 的盲区，只能静态扫。同样按文件禁「253 + 量词」的词组，别禁裸数字。
    # ------------------------------------------------------------------
    ("frontend/README.md", r"通过 253 项", "旧 e2e 253（真值 254）"),
    ("docs/README.md", r"253 项断言", "旧 e2e 253（真值 254）"),
    ("docs/说明文档/架构/前端架构.md", r"253 项断言", "旧 e2e 253（真值 254）"),
    ("前后端架构图.html", r"253 项断言", "旧 e2e 253（真值 254）"),
    ("README.md", r"无头浏览器，253|253 项", "旧 e2e 253（真值 254）"),
    ("backend/tests/README.md", r"前端 253", "旧 e2e 253（真值 254）"),

    # ------------------------------------------------------------------
    # 2026-09-29 修 P0-6 / P0-7 时补的一组**「说法」**禁令（不是计数）。
    # 这两类比数字漂移更毒：
    #   · 「四处必须一起动」——照着改的人会漏掉 `domain/closing.py` 的独立类型分派
    #     与 `services/ledger.py` 的导入字段白名单，两者都是**不报错的静默错误**；
    #   · 不存在的核心层 `analytics.py`——照着 `ls` 的人白找一圈。
    # 老规矩：**禁语境，别禁裸路径**。`domain/analytics.py` 这个相对写法在个人模块自己的
    # README（`backend/app/modules/personal/README.md` 表格）与 `docs/待开发/` 里都是
    # **正确**的（那些文件的上下文就是模块内），所以下面这条只作用于 `后端架构.md`，
    # 并且用负向后顾把 `…personal/domain/analytics.py` 这种**正确**写法排除掉。
    # ------------------------------------------------------------------
    ("docs/说明文档/架构/后端架构.md",
     r"四处必须一起动|app/domain/analytics\.py|(?<!personal/)domain/analytics\.py",
     "旧「四处落点」说法 + 不存在的统计聚合路径（真值：后端 9 处 + 前端 2 处；"
     "统计聚合真身在 modules/personal/domain/analytics.py）"),

    # 同上：`模块化架构.md` §6.3 曾把豁免写成「唯一」且只登记 `ledger.py` 一个文件。
    # 真值是 3 条 ignore_imports、2 个文件 6 处（详见该节表格）。
    # ⚠️ `唯一.{0,4}的豁免` 必须容忍 `**唯一**的豁免`（原文是加粗写法）——
    # 第一版写成 `唯一的豁免` 时**回放零命中**，是靠同一规则里的 `ledger.py:233` 才没漏掉。
    # 📌 回放取证：`git show HEAD:docs/说明文档/架构/模块化架构.md` 命中 `ledger.py:233` ×2。
    #
    # 后三条是 §一 文件树 / §7.2 归属表的旧形状，**不是计数**，所以用「结构特征串」禁：
    #   · `核心账务引擎（业务无关）` —— 旧 §一 里 `core/` 那一行的注释。旧版本的错在于把
    #     `domain`/`db`/`repositories`/`schemas`/`services` 五个**顶层包**塞进了 `core/`
    #     目录里，与 §6.1 的 `source_modules` 逐条列出的六个包对不上；
    #   · `个人消费场景特有` —— 旧 §7.2 里 `installments.py` 那一行的备注，它把读者引向一个
    #     已经下沉到核心层 `domain/plans.py` 的文件（同一个串在 `personal/services/*.py`
    #     里是**正常**注释，所以这条只作用于本文件）；
    #   · `### 7.4 共享层` —— 旧编号。§7 改成「7.1 核心 / 7.2 个人 / 7.3 投资 /
    #     7.4 分期 / 7.5 折旧 / 7.6 AI 面板 / 7.7 共享」后，7.4 不再是共享层。
    ("docs/说明文档/架构/模块化架构.md",
     r"唯一.{0,4}的豁免|ledger\.py:233"
     r"|核心账务引擎（业务无关）|个人消费场景特有|### 7\.4 共享层",
     "旧「唯一豁免」说法 / 旧行号 233（真值：3 条 ignore_imports，2 个文件共 6 处）；"
     "旧 §一 树（把核心六层塞进 core/）/ 旧 §7.2 的 installments.py 行 / 旧 §7 编号"),

    # ------------------------------------------------------------------
    # ⚠️ 原先这里有一条 `收益率计算方式设计.md` §6.1 的哨兵（该篇下拉框曾只写两个
    # option、缺 TWR）。该文档已于 2026-10-02 删除，条目随之移除 ——
    # 见本文件 docstring 的「只受 FORBIDDEN 保护」段。留着会报「文档被搬走了？」。
    # 那个坑的**结论仍然有效**，已落到 `docs/模块/投资模块.md` 第五章：
    # `RETURN_METHODS` 三项，选项由 `META.returnMethods` 下发，不是前端硬编码。
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # 2026-09-30 漂移复查：多面板重构 + 设置标签合并 + 新增 widget-picker.js
    # 导致一批计数漂移。把这一轮同步掉的旧值全部禁回流。
    # · js 模块 69→70（新增 widget-picker.js）
    # · app.js 189→191（多面板前端逻辑）
    # · CSS 1402→1670（多面板样式 + 深色模式修复）
    # · get_singleton 28→34（多面板后端接口）
    # · 接口 75/107→81/114（多面板 API：面板 CRUD + widget_pool）
    # · 设置标签 12→10（投资设置 + AI 面板设置合并进模块管理）
    # · 一级菜单 9→8（AI 分析改为 hidden，面板入口动态生成）
    # · views/ai_panel 文件 3→4（新增 widget-picker.js）
    # ------------------------------------------------------------------
    ("README.md",
     r"零构建 · 69|69 个模块|→ 75 路径|/ 107 操作|app\.js\s+入口（189"
     r"|设置页 \*\*12 个标签",
     "旧前端模块 69 / 旧接口 75-107 / 旧 app.js 189 / 旧设置标签 12"),
    ("frontend/README.md",
     r"共 69 个模块|12 个设置标签",
     "旧前端模块 69 / 旧设置标签 12"),
    ("docs/README.md", r"（69 个模块", "旧前端模块 69"),
    ("docs/说明文档/架构/前端架构.md",
     r"共 69 个模块|wc -l` = 69|1402 行|12 个设置标签"
     r"|ai_panel/\s+# AI 面板：index / chat / grid（3 个）",
     "旧前端模块 69 / 旧 CSS 1402 / 旧设置标签 12 / 旧 ai_panel 文件数 3"),
    ("docs/说明文档/架构/后端架构.md",
     r"`SETTINGS_TABS` 声明（现 12",
     "旧设置标签 12"),
    ("docs/说明文档/部署运维/PWA 与离线策略.md",
     r"不列全 69 个模块", "旧前端模块 69"),
    ("backend/app/routers/README.md",
     r"路径 75 条|操作 107 个|实测 75 / 107",
     "旧接口计数 75/107（真值：开启态 81 / 114）"),
    ("backend/app/repositories/README.md", r"28 处调用",
     "旧 get_singleton 28（真值：34）"),
    ("backend/tests/README.md",
     r"`get_singleton\(\)` 28 处|含 OpenAPI 75/",
     "旧 get_singleton 28 / 旧 OpenAPI 75"),
    ("前后端架构图.html",
     r"69 个 JS 模块|· 69 模块|75 接口路径|75 路径 / 107 操作|107 操作"
     r"|189 行|1402 行|12 个设置标签|ai_panel/ 3",
     "旧前端模块 69 / 旧接口 75-107 / 旧 app.js 189 / 旧 CSS 1402 "
     "/ 旧设置标签 12 / 旧 ai_panel 文件数 3"),

    # ------------------------------------------------------------------
    # 2026-09-30 第四轮：补 §19「AI 面板数据源」冒烟（+9 条）⇒ 935 → 944，
    # 附加模式 919 → 928。
    # 2026-09-30 第五轮：拆分期 / 折旧（+18 条：§10b 整节、§10 的分类兜底与系统
    # 标签断言，以及 6 条 `call(expect=)` 自带的状态码断言）⇒ 944 → 962，
    # 附加模式 928 → 946。
    # 2026-09-30 第六轮：补齐 `kind` 守卫（4 个跨端点方向 + 分期列表按 kind 过滤，
    # +6 条）与 §11b 对账的**周期锚点**（+1 条 `expect=`）⇒ 962 → 969，
    # 附加模式 946 → 953。
    # 2026-10-03：§13「导出 / 导入」跟上**备份改 zip 包**的新契约（导出取二进制、
    # 导入走 multipart，+4 条断言、删掉 1 条按旧 JSON 契约写的）⇒ 969 → 971，
    # 附加模式 953 → 955。
    # 这一对数字散在 5 个文件里，而**多数是散文里的「举例」**
    # 而不是声明（真正被 `doc_single` 钉住的只有 4 处：三处 `通过 N 项 / 失败 0 项`
    # + 后端架构的 `N 项断言`，外加本轮新钉的那句散文）⇒ 剩下这些按文件的写法各禁一次。
    # 🚨 禁令要**同时禁上两代值**：`--replay` 是拿正则去扫历史版本，而最新一代
    # （962 / 946）从未进过 git ⇒ 只禁它等于 0 版命中，看着像「正则写错了」。
    # 老规矩：禁「数字 + 量词 / 上下文」，不裸禁数字。
    # ------------------------------------------------------------------
    ("README.md",
     r"后端 (935|944|962|969)|冒烟测试（(935|944|962|969)|通过 (935|944|962|969) 项"
     r"|自起 = \*\*(935|944|962|969)\*\*|= \*\*(919|928|946|953)\*\*",
     "旧冒烟总数 935 / 944 / 962 / 969、旧附加模式 919 / 928 / 946 / 953（真值 971 / 955）"),
    ("backend/README.md",
     r"（(935|944|962|969) 项断言|通过 (935|944|962|969) 项"
     r"|自起 = \*\*(935|944|962|969)\*\*|= \*\*(919|928|946|953)\*\*",
     "旧冒烟总数 935 / 944 / 962 / 969、旧附加模式 919 / 928 / 946 / 953（真值 971 / 955）"),
    ("backend/tests/README.md",
     r"(935|944|962|969) 项接口断言|冒烟 (935|944|962|969)|通过 (935|944|962|969) 项"
     r"|\| \*\*(935|944|962|969)\*\* \||\| \*\*(919|928|946|953)\*\* \|",
     "旧冒烟总数 935 / 944 / 962 / 969、旧附加模式 919 / 928 / 946 / 953（真值 971 / 955）"),
    ("docs/说明文档/架构/后端架构.md",
     r"接口冒烟测试（(935|944|962|969)",
     "旧冒烟总数 935 / 944 / 962 / 969（真值 971）"),

    # ------------------------------------------------------------------
    # 2026-10-04：动作表条目数 **83 → 82**。
    # 减的是 `new-tx`（dead code：app.js 直接 bind `#btn-quick-add` 调 openTxForm()，
    # 不走 actions.js 派发）。83 是上一轮的真值，按文件禁「83 + 动作表量词」的词组。
    # ------------------------------------------------------------------
    ("README.md", r"动作表（83 条）", "旧动作表 83（真值 82）"),
    ("frontend/README.md", r"处理函数（83 条）|点不到全部 83", "旧动作表 83（真值 82）"),
    ("backend/tests/README.md", r"动作表 83、", "旧动作表 83（真值 82）"),
    ("docs/说明文档/架构/前端架构.md", r"动作注册表：83|83 个分支/83 条动作", "旧动作表 83（真值 82）"),
    ("前后端架构图.html",
     r"处理函数（83 条）|83 条按钮动作表|83 条动作表|一张 83 条|83 个按钮光靠",
     "旧动作表 83（真值 82）"),
]


def check_openapi() -> None:
    """接口路径 / 操作数：实测 `app.openapi()`。需要 fastapi 等依赖可导入。

    🚨 **必须把模块开关钉成「全开」**。路由是**启动期**按 `config.yaml` 的
    `modules:` 段注册的，所以这个数字会跟着本地配置漂：`ai_panel: false` 时
    实测就变成 83 / 116，而文档写的是一份全开的账本（89 / 125）——
    于是「文档计数」会因为**某次 e2e / 冒烟演练把开关留在关位**而莫名其妙地红，
    表现和「真的漂了计数」一模一样。环境变量优先级高于配置文件，
    用 `LEDGER_MODULES_*` 把 5 个模块显式钉住，这个断言才只反映代码事实。

    （模块名单来自 `core/config.py::MODULES`；加了新模块要同步这里。）
    """
    # 用 TemporaryDirectory（不是裸 mkdtemp）：它在 with 块结束时**自己删**。
    # 2026-09-29 实测：裸 mkdtemp 版本每次运行都在 %TEMP% 留下一个空目录，
    # 本机已攒到 114 个 `ledger_doc_counts_*` —— 测试脚本不该污染自己跑的机器。
    with tempfile.TemporaryDirectory(prefix="ledger_doc_counts_") as tmpdir:
        env = dict(
            os.environ,
            LEDGER_DB_URL=f"sqlite+pysqlite:///{tmpdir}/probe.db",
            LEDGER_MODULES_INVESTMENT="true",
            LEDGER_MODULES_AI_PANEL="true",
            LEDGER_MODULES_INSTALLMENT="true",
            LEDGER_MODULES_DEPRECIATION="true",
            LEDGER_MODULES_RECURRING="true",
        )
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
    check("OpenAPI 路径数", paths == 89, f"实测 {paths}，文档写 89")
    check("OpenAPI 操作数", ops == 125, f"实测 {ops}，文档写 125")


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


def _git(*args: str) -> str:
    """在仓库根跑一条 git 命令，返回 stdout（失败返回空串）。

    用列表传参（不走 shell），否则中文文档名与 `rev:path` 里的冒号会被转义吃掉。

    `-c core.quotepath=false` 是必须的：本仓的文档名全是中文，而 git 默认会把
    非 ASCII 路径**转义成 `"docs/\\345..."` 并加引号**，任何「拿路径做字符串比较」
    的调用（如 `_staged_rename_source`）都会静默匹配不上。
    """
    try:
        out = subprocess.run(["git", "-c", "core.quotepath=false", *args],
                             cwd=ROOT, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60)
    except Exception:  # noqa: BLE001
        return ""
    return out.stdout if out.returncode == 0 else ""


def _staged_rename_source(rel: str) -> str:
    """若 `rel` 是被 `git mv` 改过名、而**改名还停在暂存区**（没 commit），返回改名前的旧路径。

    为什么需要：`git log --follow -- <新路径>` 只看**提交**，暂存区里的改名它看不见
    ⇒ 刚 `git mv` 完还没 commit 时，新路径的历史是空的，回放会把一条本来能命中的规则
    报成 `❌ 不在 git 历史里`。这不是规则的错，是回放少看了一层。

    做法：直接问 `git diff --cached -M`（带改名检测）要「暂存区的 R 记录」。
    """
    out = _git("diff", "--cached", "--find-renames", "-M", "--name-status")
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0].startswith("R") and parts[2] == rel:
            return parts[1]
    return ""


def replay_forbidden() -> int:
    """**回放验证**：每条 `FORBIDDEN` 至少要能命中它所在文件的**某个历史版本**。

    为什么需要这个：`FORBIDDEN` 的正面用例是「旧值不该再出现」，所以它在当前工作区
    永远是**零命中**的 —— 一条写错（正则打错 / 语境写窄 / 文件路径搬走了）的禁令
    和一条正确的禁令，在默认检查里**表现完全一样**，都是绿的。
    上一轮就吃过这个：`唯一的豁免` 漏掉了原文的 `**` 加粗，零命中却看不出异常。

    做法：按文件分组，把该文件 `git log` 出的每个版本取出来跑一遍正则，
    统计「命中版本数」。**命中版本数为 0 的规则被标为可疑**。

    不放进默认检查：它要遍历历史（几十个文件 × 每个文件的全部版本），
    而且「历史零命中」不一定是错（有的禁令防的是**从没写出来过的**错值，
    比如换一种量词把同一个错误数字写回来）。所以它是**给写禁令的人用的**复查工具。

    ⚠️ **已知盲区：改过名的文档，历史可能追不全。** 这里用 `git log --follow` 尽量追，
    但 `--follow` **只在 git 认出改名（similarity ≥ 50%）时**才跨得过去。若一次「重构」
    同时改了文件名和大部分正文，git 会记成 `A 新路径` + `D 旧路径`（而不是 `R`），
    `--follow` 就断了 ⇒ 规则会**假报零命中**。
    实测例子：`docs/说明文档/专项设计/分期与折旧重构设计.md`（2026-09-29 前在 `docs/待开发/`）
    在 `3a25a4b` 被记成 A+D，它的前身是 `docs/待开发/分期功能重构设计.md`，
    那份在 `bca31c0` 里对同一正则 **命中 44 处** —— 规则是对的，是回放漏了。人工处置办法：
    `git log -S'<正则里的某个字面量>' --all -- '*.md'` 找到旧路径再回放。
    （注意这类文档**每搬一次家就会多断一层**：这次的 `待开发/ → 说明文档/` 又是一跳。）

    ⚠️ **另一个盲区（已缓解）：改名还停在暂存区时回放看不到历史。**
    `git log --follow` 读的是**提交**，`git mv` 之后没 commit 的话新路径一条历史都没有
    ⇒ 会被误报成 `❌ 不在 git 历史里`。现在先试 `_staged_rename_source()` 把暂存区里的
    `R` 记录接上（按老路径回放），接不上才降级：

    * 文件**在工作区、只是还没进任何提交**（新建 / 刚搬家没 commit）⇒ `⚠️ 未入历史`，
      **不算失败**（这是正常中间态，不是路径写错）；
    * 文件**在 git 历史和工作区都找不到** ⇒ `❌ 路径写错`，返回码 1。

    三条出口的判据就是「能不能拿到 revs」+「工作区有没有这个文件」，别再加第四种。
    """
    by_file: dict[str, list[tuple[int, str, str]]] = {}
    for idx, (rel, pattern, label) in enumerate(FORBIDDEN):
        by_file.setdefault(rel, []).append((idx, pattern, label))

    hits: dict[int, list[str]] = {i: [] for i in range(len(FORBIDDEN))}
    missing: list[str] = []      # 路径写错了：历史 + 工作区都找不到
    unborn: list[str] = []       # 正常中间态：在工作区，但一次提交都还没有
    rebased: list[str] = []      # 改名在暂存区，已按老路径回放

    for rel, rules in by_file.items():
        # `--follow`：尽量跨过「git 认得出」的改名。跨不过 A+D 式改名时会在输出里
        # 报成零命中 —— 属工具盲区，不是规则错（见 docstring）。
        revs = _git("log", "--follow", "--format=%h", "--", rel).split()
        probe = rel  # 回放时用来取内容的路径（可能因未提交的改名而换回老路径）
        if not revs:
            old = _staged_rename_source(rel)
            if old:
                revs = _git("log", "--follow", "--format=%h", "--", old).split()
                probe = old
                if revs:
                    rebased.append(f"{old} → {rel}")
        if not revs:
            (unborn if (ROOT / rel).exists() else missing).append(rel)
            continue
        for rev in revs:
            src = _git("show", f"{rev}:{probe}")
            if not src:
                continue
            for idx, pattern, _label in rules:
                if re.search(pattern, src):
                    hits[idx].append(rev)

    multi = [(i, r) for i, r in hits.items() if len(r) > 1]
    single = [(i, r) for i, r in hits.items() if len(r) == 1]
    zero = [(i, r) for i, r in hits.items() if not r]

    print("=" * 62)
    print("  FORBIDDEN 回放：每条禁令 × 该文件全部历史版本")
    print("=" * 62)
    for i, r in sorted(multi, key=lambda x: -len(x[1])):
        print(f"  ✅ {len(r):>3d} 版命中 · {FORBIDDEN[i][2]}")
    for i, r in single:
        print(f"  ✅ {len(r):>3d} 版命中 · {FORBIDDEN[i][2]}  （{FORBIDDEN[i][0]}）")
    for i, _ in zero:
        print(f"  ⚠️   0 版命中 · {FORBIDDEN[i][2]}  （{FORBIDDEN[i][0]}）")
    for rel in rebased:
        print(f"  ℹ️  改名停在暂存区，已按老路径回放 · {rel}")
    for rel in unborn:
        print(f"  ⚠️  未入历史（工作区有、还没 commit）· {rel}")
    for rel in missing:
        print(f"  ❌ 路径写错（历史与工作区都没有）· {rel}")

    print(f"\n共 {len(FORBIDDEN)} 条：多版命中 {len(multi)} / 单版命中 {len(single)} "
          f"/ 历史零命中 {len(zero)}")
    if zero:
        print("\n提示：历史零命中**不一定是错**，但必须人工确认它是「防从未出现过的错值」"
              "（如换量词写回同一个错误数字），而不是「正则写错了」。\n"
              "      上一轮实测：`唯一的豁免` 因原文是 `**唯一**的豁免` 而零命中，"
              "正是靠这一栏被发现的。\n"
              "      若该文件改过名，`--follow` 可能已断（git 把改名记成 A+D 时跨不过去）⇒ 用\n"
              "        git log -S'<正则里的一个**字面量**>' --all --format='%h %s' --name-only\n"
              "      找到旧路径，再拿上面的规则跑一遍旧路径的历史版本复核。")
    if unborn:
        print("\n「未入历史」大多是**刚 `git mv` 或刚新建、还没 commit** 的正常中间态："
              "commit 之后再回放一次，它就会落进「命中」栏。\n"
              "      若它一直是这一栏，说明该文件从未进过 git（忘了 add？）。")
    return 1 if missing else 0


def main() -> None:
    ap = argparse.ArgumentParser(description="文档计数断言")
    ap.add_argument("--no-api", action="store_true", help="跳过 OpenAPI（需要 fastapi 依赖）")
    ap.add_argument("--replay", action="store_true",
                    help="回放验证 FORBIDDEN：逐版本扫历史，找出「从来没命中过」的禁令"
                         "（给写禁令的人用；与默认检查互斥）")
    args = ap.parse_args()

    if args.replay:
        sys.exit(replay_forbidden())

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
