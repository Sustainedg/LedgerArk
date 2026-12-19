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
    - 进 `CHECKS`（**18 个**，数字写错当场变红）：
      `README.md`（根，门面）、`docs/README.md`（总索引）、
      `docs/架构/{后端架构, 前端架构, 模块化架构}.md`、`docs/架构/前后端架构图.html`、
      `docs/核心/{分类与账户统一模型, PWA 与离线策略, 核心账务系统}.md`、
      `docs/模块/README.md`（2026-10-15 补：功能模块数 / 可关停模块数 / **接口口径对照表**）、
      `frontend/README.md`、`backend/tests/README.md`、`backend/app/README.md`、
      `backend/app/{core, db, repositories, routers, services}/README.md`。
    - 只受 `FORBIDDEN` 保护（**22 个**，旧值会被拦、新数字无人校对）：`backend/README.md`、
      `backend/app/{domain, schemas}/README.md`、
      `backend/app/modules/{reports, income_share, recurring, wardrobe}/README.md`、
      `docs/核心/README.md`、
      `docs/模块/{投资模块, 个人记账模块, 分期模块, 折旧模块, 定期交易模块, 待办提醒模块, 报表中心模块, 电子衣柜模块, 资产管理模块}.md`、
      `docs/评估/{前端引入Vue可行性分析, 后端引入全局缓存机制可行性分析}.md`、
      `frontend/vendor/README.md`。
    - 另有 **33 份零覆盖**（既不在 `CHECKS` 也不在 `FORBIDDEN`，只能靠人肉数），
      逐份清单见 `docs/README.md` 的「文档纪律」一节。
      📌 2026-11-06 实测重算（增量重算三件套入库后）：三档由 18 + 22 + 33 = **73** 份。
      相对上一版（18 + 20 + 28 = 66）的差额 = 新增的三件套（`docs/架构/system-architecture.md` /
      `docs/规范/coding-standards.md` / `docs/拆解/增量重算任务拆解.md`，全落零覆盖）+ 此前遗留漏统计的
      `docs/规范/ai编码规范.md` 与 `frontend-mobile/{index.html, ai编码规范.md}`。
      📌 2026-10-21 实测重算（此前长期写 17 / 12 / 20，2026-10-20 改成 18 / 20 / 24）：
      三档由 18 + 20 + 28 = **66** 份（版本库跟踪的 `.md`/`.html`，不含 `frontend/index.html`；
      其中 `backend/app/modules/{enterprise, financial_statements}/README.md` 是本轮新补的两份），
      算法 = `CHECKS` 的 `doc_single` 文档参数 ∪ `FORBIDDEN` 目标文件，再与
      `git ls-files '*.md' '*.html'` 求差（改动脚本后**必须重算并同步两处**：
      本 docstring 与 `docs/README.md` 的同一段 —— 它们是同一事实的两处抄写点）。
    `docs/待开发/**`（未实施的设计稿）**故意不参与 CHECKS** ——
    它不承诺与代码一致，钉死只会逼着人把规划稿改得不像规划。
    （📌 2026-12-16 起该目录**已有内容**：`docs/待开发/ai-assistant/` —— 移动端 AI 记账搭子
    20 款界面设计稿；豁免约定不变，`docs/README.md` 的「待开发」一节已登记索引。）
    原 `docs/归档/**`（一次性快照）已于 2026-10-05 整层移除。

🚨 **2026-10-08 新增第三类检查：`check_completeness()`（5 项）——「清单完整性」。**

    上面 `CHECKS` 里每一条断言的都是「**一个数字**对不对」，于是它们**天然漏掉
    「清单少了一行」**：2026-10-08 审计时本脚本 **255 项全绿**，而下面四处各缺一整块 ——
    `repositories/README.md` 少4 个仓储、`db/README.md` 少 6 张表、
    `routers/README.md` 文件清单少 3 个路由文件、`schemas/README.md` 少 24 个契约类。
    **其中「仓储数 24」「28 张业务表」那两条计数断言当时照样通过** ——
    数字确实没错，**只是清单没列**。这是「计数对 ≠ 文档对」最干净的一个例子。

    所以补了 5 项**不看数字、只看「有没有被提到」**的检查：把代码里每个仓储类 /
    数据表名 / 契约类 / 路由文件 / 功能模块目录逐个拿到对应 README 里整词搜一遍。
    判据：**假装把某个文档删掉一行，脚本必须立刻变红** —— 已反向验证过
    （删掉 `LedgerRepository` 那行 ⇒ 报「1 个仓储没登记」；恢复后258 项全绿）。

    ⚠️ **清单完整性 ≠ 文档写对了**：它只保证「每个东西都被提到」，
    不保证「这段说明与实现一致」。后者仍要靠人读。

🚨 **同日新增第四类检查：`check_tree_line_counts()`（3 项）——「目录树逐文件行数」。**

    `CHECKS` 逐个钉住的是**层合计**（core/db/schemas/services）与 4 个单文件，
    而 `docs/核心/核心账务系统.md` §二 那张目录树给**每个文件**都标了行数。
    2026-10-08 审计时那些数字有 **6 处漂移**（config 1014→945、engine 516→278、
    dialects 235→240、attachments 405→388、database 294→306，
    外加 **`version.py` 根本没列进树**），而脚本当时 254 项全绿。

    现在那三行树注记**逐个**与磁盘对（同一把 `wc -l` 尺子），另外两件事：
    ① 树里出现**磁盘上已改名/已删除**的文件 ⇒ 报「名字对不上」
       （指向不存在文件的说明比过期数字更毒）；
    ② 核心六层的每个 `.py` 都**必须**在树里被列出 ⇒ 防止「新增文件忘了写进文档」，
       这正是 `version.py` 漏掉的那一类。
    同样做过反向验证：把 `config.py` 标成 946 / 删掉 `migrations.py` 那行 ⇒ 各自变红。

🚨 **同日再加第五类检查：`check_action_shards()`（4 项）—— 「动作分片清单」。**

    `frontend/README.md` 把 `js/actions/` 每个分片的条数**逐个列了出来**，
    而 `CHECKS` 只钉**总数 160**。**总数对、清单错**完全可能发生 ——
    审计当天就抓到 `assets.js 资产管理 12` 被**连写两遍**，清单加起来 144，
    而总数断言一路绿灯。
    现在判四件事：每个分片**恰好出现一次**、没有漏登记、
    清单之和 **等于** 动作表总数、每个分片的数字 **等于** 该文件实际注册数。
    同样做过反向验证：把那一行复制一遍 ⇒ 立刻报「被列了不止一次」。

🚨 **2026-10-13 新增第六类检查：`PREFIX_EXPECT` —— 「接口面按前缀拆分」（22 项）。**
    📌 2026-10-15 加 `/api/audit` 后是 **24 项**（12 个前缀 × 2 个方向）；
    📌 2026-10-21 加 `/api/ai-assistant` 后是 **30 项**（15 个前缀 × 2 个方向）。

    与上面五类都不同，这个不是「一个总数对不对」，而是**同一个总数底下每个模块各自对不对**。
    `routers/README.md` 开头那张路由表逐个模块写着「N 条路径 / M 个操作」，
    而此前只钉**全库 157 / 229**。2026-10-13 审计时本脚本 **341 项全绿**，而实际有：
      · assets 节写「5 条路径 / 10 个操作」，实测 **15 / 26** ——
        附件分组、换组、流水关联、关联规则、回收站**整整五族端点一个字没写**；
      · wardrobe 节写「7 条路径 / 15 个操作」，实测 **9 / 18** ——
        漏了 2026-10-11「照片统一规格」加的 `GET|PUT /settings` + `POST /attachments/{id}/normalize`
        与聚合快照，**而同一份文档开头路由表却写着 9 / 18，自相矛盾**。
    **而 157 / 229 两个总数两次都照样通过**，因为别的模块同期在涨，总数被抵消了。
    ⇒ 教训：**总数对 ≠ 每个模块对**；「别的模块在涨」会把单个模块的漂移吃掉，
      计数类事实必须留一个「总数之外的分解维度」。

    15 个前缀，每个**钉两个方向**：代码实测（`app.openapi()` 拆前缀）+ 文档声明
    （正则从 `routers/README.md` 抠）。⚠️ **只钉代码实测是没用的** —— 第一次补时就只钉了
    那半边，结果把文档改回旧值脚本照样全绿；必须同时抠文档声明值，反向验证才成立
    （已验证：把 assets 改回 5/10、wardrobe 改回 7/15 ⇒ 立刻报 2 项红）。
    `taxonomy` 故意不在表里：文档写的是「五套 CRUD 形状一致」的**分组口径**（20 个端点），
    按前缀拆是 10 / 20，两种口径都对，不该用同一把尺子量。

🚨 **2026-10-13 新增第七类检查：`check_completeness()` 的第 ⑥ 项 —— 「公开函数登记」。**

    ①②③④⑤ 五项完整性检查全都只查**类 / 表 / 文件 / 目录**，**一个函数都查不到**
    ⇒ 「某个公开函数改了名或删了、文档那行还是旧的」这类漂移根本没人管。
    2026-10-13 审计时正是这样抓到 `wardrobe_tag_out`（早已改名 `wardrobe_type_out`）
    与另外 6 个从未登记的公开符号（`modules_enabled` / `current_revision` / `base36`
    / `scoped_id` / `is_contra_account` / `is_transfer_counterparty` / `plans.summary`）。

    两条排除必须保留，否则立刻被误报刷屏：
      · **不做 `routers` 层** —— 它按端点表文档化，不写处理函数名，真做会 100% 误报；
        端点完整性由上面 `PREFIX_EXPECT` 负责。
      · **不做 `services` 层** —— 它的 CRUD 族（`create_group` / `update_tag`…）在文档里
        用通配写法（`*_group` /「增删改」批量表述）覆盖，整词搜会刷出几十条假缺失。
    ⚠️ 这里用**整词**匹配而不是 `_missing()` 的精确反引号：文档里写 `` `foo()` ``
    或正文裸写都很自然，要求精确 `` `foo` `` 太苛刻（第一版就这么写，结果刚补的
    `modules_enabled()` 反而被判「没登记」）。

🚨 **2026-10-15 新增第八类检查：`check_module_index_api()`（10 项）—— 「接口口径表的第二个抄写点」。**

    第六类检查（`PREFIX_EXPECT`）只读 `routers/README.md` 的自述计数，
    **读不到 `docs/模块/README.md` 的「接口口径对照」表** —— 而那张表把同样的
    「N 路径 / M 操作」又抄了一遍（9 行 + 1 行合计）。全库审计时它整表停在
    income_share 落地前：`installment` 写 5/8、**整行 income_share 缺失**、
    合计停在「八模块 63/99」，而**全站 160/232 一直是对的** —— 又是「别的模块在涨
    把掉队那个抵消掉」的同一病症，只是换了一处抄写点。
    ⇒ 单行值直接取 `PREFIX_EXPECT[pfx]`（不另存一份），合计行则与**逐行相加**对撞：
    这样「某行改了、合计没跟」与「合计改了、某行没跟」两种半同步都会当场变红。
    ⚠️ 与前六类不同，这条**不依赖 OpenAPI**（值全来自 `PREFIX_EXPECT` 字面量），
    所以 `--no-api` 下也照样跑。

📌 **`docs/架构/前后端架构图.html`：条目曾于 2026-10-04 整体摘除，2026-10-05 已加回。**
摘除不是因为它不重要，恰恰相反 —— **它是 `.html`，不在 `.md` 扫描范围内**，历史上抄过
**12 处旧值且是最晚被发现的一处**（俗称「烂得最久」）。2026-10-04 该文件重排版式，
怕「改到一半被脚本判红」而**整体摘除** CHECKS 与 FORBIDDEN 里指向它的条目；
2026-10-05 版式定稿、逐字核对「图里的数都已是对的」之后，**照当前文案重写加回**
（条数：原 13 → 现 29，见 `CHECKS` 末段；新增了功能模块数 / **可关停模块数** / 数据表数 / store 容器数等抄写点，
原「设置标签数」用的 `个页面、N 个设置标签` 写法已变，改按新版式另起一条）。

    ⚠️ 搬运 / 重命名文档时，必须同步本文件的 `CHECKS` 与 `FORBIDDEN` 路径，以及 `docs/README.md` 的索引。
    📌 2026-10-05 `docs/` 重组（`说明文档/` 拆成 `架构/` + `核心/`、`专项设计/` 与 `归档/` 移除、
    架构图搬进 `架构/`）时，本文件已同步过一次路径 —— 那次 27 项失败全部是路径失效导致的，
    唯一的真计数漂移是 `app.js` 296 → 300 行。
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

BACKEND = pathlib.Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent

# 🚨 「接口面**按前缀**拆分」的期望值 —— 口径 = 9 个可关停模块全开。
#
# 为什么必须在总数之外再钉一层：2026-10-13 审计时本脚本 341 项**全绿**，
# 而 `routers/README.md` 的 assets 节挂着「5 条路径 / 10 个操作」，
# 实测是 15 / 26（缺附件分组、换组、流水关联、关联规则、回收站五族，整块没写）——
# **而 157 / 229 两个总数照样通过**，因为别的模块同时在涨，总数被抵消了。
# 教训：**总数对 ≠ 每个模块都对**，「别的模块在涨」会把单个模块的漂移吃掉。
#
# taxonomy 故意不在表里：它在文档里是「五套 CRUD 形状一致」的**分组口径**（20 个端点），
# 按前缀拆出来是 10 路径 / 20 操作，两种口径都对，不适合用同一把尺子量。
PREFIX_EXPECT: dict[str, tuple[int, int]] = {
    "/api/assets": (15, 26),
    "/api/wardrobe": (9, 18),
    "/api/ledgers": (8, 13),
    "/api/income-share": (4, 7),
    "/api/installments": (7, 12),
    "/api/todo": (14, 19),
    "/api/attachments": (16, 17),
    "/api/reports": (6, 8),
    "/api/depreciations": (4, 7),
    "/api/recurring": (5, 8),
    "/api/investment": (2, 2),
    "/api/financial_statements": (3, 3),
    # 操作日志：两个端点都是**只读**（列表 + 概览），写路径由中间件自动落库，
    # 不经 HTTP 边界 ⇒ 这里只该有 GET。
    "/api/audit": (2, 2),
    # 借贷记账凭证（企业模块）：POST /api/vouchers + PATCH/DELETE /api/vouchers/{tx_id}
    "/api/vouchers": (2, 3),
    # AI 助手：会话列表(GET/DELETE) + 单会话(GET/DELETE) + 测试(POST) + 对话(POST)
    "/api/ai-assistant": (5, 7),
    # 系统更新：检测更新(GET) + 一键更新(POST) + 回滚(POST)
    "/api/system": (3, 3),
}

# 🚨 「每个可关停模块 → 它的路由前缀」—— 给 `docs/模块/README.md` 那张接口口径表用。
# 该表是**同一批数字的第二个抄写点**：`check_openapi()` 只读 `routers/README.md` 的
# 自述计数，读不到这张表。2026-10-15 审计时它整表停在 income_share 落地前
# （`installment` 写 5/8、压根没有 income_share 行、合计停在「八模块 63/99」）——
# 而**全站总数 160/232 照样通过**，因为别的模块同时在涨把它抵消掉了。
# 与 `PREFIX_EXPECT` 的键必须能对上：这里的值直接取 `PREFIX_EXPECT[pfx]`，不另存一份，
# 免得两处数字各自漂移（那正是这张表当初坏掉的方式）。
MODULE_PREFIX_ROW: dict[str, str] = {
    "investment": "/api/investment",
    "installment": "/api/installments",
    "depreciation": "/api/depreciations",
    "recurring": "/api/recurring",
    "income_share": "/api/income-share",
    "reports": "/api/reports",
    "todo": "/api/todo",
    "wardrobe": "/api/wardrobe",
    "assets": "/api/assets",
    "financial_statements": "/api/financial_statements",
    "enterprise（vouchers）": "/api/vouchers",
    "ai_assistant": "/api/ai-assistant",
}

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
    """动作表条目数：actions/ 各分片里 `data-act` 名 → 处理函数的键数。

    🚨 2026-10-07 动作表按域拆分到 `frontend/js/actions/<域>.js` 之后，
    这里必须扫**整个目录**而不是 `actions.js` 单文件 —— 后者只剩一个汇总入口，
    会数出0 条，于是 10 处文档断言（根 README / frontend / 前端架构 / 架构图
    的目录树与表格）集体变红，而代码其实一点问题都没有。
    口径与 e2e_test.py 的 `static_checks()` 保持一致（同一份动作表，
    两处独立校验才互为对照）。
    """
    keys: set[str] = set()
    for js in sorted((ROOT / "frontend/js/actions").glob("*.js")):
        keys |= set(re.findall(r"^\s*'([a-z][a-z0-9-]*)'\s*:", read(js.relative_to(ROOT)), re.M))
    return len(keys)


def truth_store_globals() -> int:
    return grep_count("frontend/js/core/store.js", r"^export let ", re.M)


def truth_store_setters() -> int:
    return grep_count("frontend/js/core/store.js", r"^export function set", re.M)


def truth_store_containers() -> int:
    """可变容器（`new Set` / `new Map` / `{}` / `[]`）——**不含只读查找表**。

    🚨 **`readonly` 里必须逐个列全只读表，漏一个就虚增**。这些都是
    **字面量常量**、全项目只被读取（`.includes()` / `[key]`），从不被改：

    - `WORTH_NATURES`（`['asset', 'liability']`）
    - `NON_FUNDING_ASSET_TYPES`（`['prepaid', 'fixed', 'intangible']`）
    - `ASSET_STATUS_CLASS`（`{in_use:'info', …}` —— 状态徽标的配色，只被 `[status]` 读）

    ⚠️ 后者是**后加的**，当时只把 `WORTH_NATURES` 排除了 ⇒ 容器数一度从 **7 虚增到 8**，
    **那次是架构图那处「7 个可变容器」对、文档错**（真值当时 = 7）。但 2026-10-14 起真值
    **就是 8 了**：`STAT_FILTER`（随统计页）退役，同时新增了流水页折叠用的
    `ASSET_MONTH_OPEN` / `ASSET_TX_SEARCH` 两个可变对象 ⇒ 7 − 1 + 2 = 8。
    所以本节当年那条「8 = 虚增」的禁令**已经失效**，必须撤掉 ——
    **旧值禁令会随着真值移动而变成假阳性**，这是这类脚本最容易踩的坑：
    真值一旦走到禁令上，绿色断言会突然变红，而「照着禁令改文档」会把对的改错。
    现值 = 9：`TX_SEL` / `TRASH_SEL` / `RECON_SEL`（3 个 `Set`）+ `PAGE_IDS` /
    `INVEST_KIND_FILTER` / `TX_FILTER` / `AUDIT_FILTER`（4 个筛选对象）+ `ASSET_MONTH_OPEN` /
    `ASSET_TX_SEARCH`（2 个折叠态对象）。

    判据：**「全项目只读」= 该名字除定义行外，只出现在 `.includes(...)` 一类只读调用里。**
    加新容器时若拿不准，先 `grep` 它的名字看有没有赋值点。
    """
    src = read("frontend/js/core/store.js")
    hits = re.findall(r"^export const ([A-Za-z_$][\w$]*)\s*=\s*(?:new (?:Set|Map)\(|\[|\{)",
                      src, re.M)
    readonly = {"WORTH_NATURES", "NON_FUNDING_ASSET_TYPES", "ASSET_STATUS_CLASS"}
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


def strip_py_noise(source: str) -> list[str]:
    """把 Python 源码里的**注释与字符串字面量**抹掉，按行返回「纯代码」。

    为什么需要：按「行内是否含某符号」统计调用点时，docstring 里为了解释
    而写的 ``foo()`` 会被算成一次调用。于是**给某个函数写一段解释它为什么不
    该被调用的注释，就会把文档里的计数顶高** —— 实测在 todo 的 notify 服务里
    补了 3 行这样的说明，`get_singleton` 就从 35 变成 38。

    做法：用 :mod:`tokenize` 拿到每个 token 的行列，把 COMMENT / STRING /
    FSTRING 覆盖区域清空（字符串是 FSTRING 的一部分，Python 3.12+ 有独立
    token 类型；更早版本里 f-string 整体是 STRING，同样被清掉）。
    解析失败（语法错误）时退回原始行 —— 那是别处的错，不该在这里静默变成 0。
    """
    try:
        import io
        import tokenize

        blanked = [list(row) for row in source.splitlines()]
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type not in (
                tokenize.COMMENT,
                tokenize.STRING,
                getattr(tokenize, "FSTRING_START", None),
                getattr(tokenize, "FSTRING_MIDDLE", None),
            ):
                continue
            (r0, c0), (r1, c1) = tok.start, tok.end
            for r in range(r0 - 1, min(r1, len(blanked))):
                line = blanked[r]
                lo = c0 if r == r0 - 1 else 0
                hi = c1 if r == r1 - 1 else len(line)
                blanked[r][lo:hi] = " " * max(0, hi - lo)
        return ["".join(row) for row in blanked]
    except Exception:                                  # noqa: BLE001
        return source.splitlines()


def truth_get_singleton() -> int:
    """`get_singleton()` 的真实**调用点**。

    两个坑都要避开：

    1. 不能用 `grep -rn … | wc -l`：那会把 `repositories/README.md` 自己那一行
       也算进去（得到 21）。这里只数 .py 并排除定义处。
    2. **不能把注释 / 文档字符串里的提及算成调用**。这个坑是实测踩到的：
       在 docstring 里写一句「不能直接用 ``get_singleton()``，它取的是 id==1 那行」
       是必要的解释，但按「行内含 `get_singleton()` 就 +1」会把 35 数成 38 ——
       **文档里的数被注释改动了**，那等于让注释拥有改文档的权限。
       所以这里逐行剥掉注释与字符串字面量后再数。
    """
    total = 0
    for path in py_files("backend/app"):
        for line in strip_py_noise(path.read_text(encoding="utf-8")):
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


def truth_module_keys() -> int:
    """``MODULE_SETTINGS_OWNERS`` 登记的模块键总数（module_settings_test.py 冻结值的同源事实）。

    数法：登记表字典块里 **8 空格缩进**的 ``"键名",`` 行 —— 模块 id 是 4 空格缩进
    且后跟 ``:``，天然不计。读源码而不是 import：本脚本刻意只做静态检查
    （不拉 app 依赖链）。
    """
    src = read("backend/app/services/module_settings.py")
    m = re.search(r"^MODULE_SETTINGS_OWNERS[^=]*=\s*\{(.*?)^\}", src, re.S | re.M)
    if not m:
        raise ValueError("module_settings.py 里找不到 MODULE_SETTINGS_OWNERS 字典块")
    return len(re.findall(r'^\s{8}"([a-z_0-9]+)",\s*$', m.group(1), re.M))


def truth_core_settings() -> int:
    """``CORE_SETTINGS_COLUMNS``（仍住用户级 ``settings`` 的核心列）的真实列数。"""
    src = read("backend/app/services/module_settings.py")
    m = re.search(r"^CORE_SETTINGS_COLUMNS[^=]*=\s*frozenset\(\{(.*?)\n\}\)", src, re.S | re.M)
    if not m:
        raise ValueError("module_settings.py 里找不到 CORE_SETTINGS_COLUMNS")
    return len(re.findall(r'"([a-z_0-9]+)"', m.group(1)))


def truth_app_js_lines() -> int:
    """前端入口 `app.js` 的行数。"""
    return len(read("frontend/js/app.js").splitlines())


def truth_app_dirs() -> int:
    """`backend/app/` 下的**功能层目录**数（`main.py` 是组装根，不计；`__pycache__` 不算）。"""
    return len([p for p in (ROOT / "backend/app").iterdir()
                if p.is_dir() and not p.name.startswith("__")])


def truth_modules() -> int:
    """`backend/app/modules/` 下的**功能模块**数（`__pycache__` 不计）。

    真值 = 13：`personal` + `enterprise`（**2 个常驻**）+ 10 个可关停
    （investment / installment / depreciation / recurring / income_share /
    reports / todo / wardrobe / assets / **ai_assistant**）+ 1 个系统级
    （`financial_statements`，`MODULES` 里标 `system: True`，始终启用、不可禁用）。

    📌 2026-10-19 `enterprise`（企业记账）落地 ⇒ 11→12。
    本函数只数目录、不认「可关停」，所以它**自己不会漂**；漂的永远是文档里
    那句「N 个模块 / M 个可关停」—— 那两句由 CHECKS 的两条 `doc_single` 钉住。
    """
    return len([p for p in (ROOT / "backend/app/modules").iterdir()
                if p.is_dir() and not p.name.startswith("__")])


def truth_stoppable_modules() -> int:
    """`core/config.py::MODULES` 里**用户真的能关停**的条目数 —— 「可关停模块」的真相源。

    真值 = 9。`MODULES` 共 10 个条目，其中 `financial_statements` 标了
    ``"system": True``（**系统级：始终启用、不可禁用**，见 `routers/modules.py`
    的 `locked` / `lockHint`）⇒ 可关停 = 10 − 1 = **9**。

    与目录数的关系：`truth_modules()` 数 `backend/app/modules/` 的目录 = **12**
    （personal + enterprise 两个常驻 + `MODULES` 的 10 个条目，其中 1 个系统级）。
    所以 **12 = 2 常驻 + 9 可关停 + 1 系统级**。

    📌 **为什么补这个函数**：2026-10-15 审计发现 `income_share`（2026-10-11 落地）
    造成**全库级静默漂移** —— 12 份文档同时停在「9 个模块 / 8 个可关停」，而本脚本
    **415 项全绿**：它当时压根不管「可关停数」这条事实（架构图那两条 `doc_single`
    只是把 `· 8 个可关停` 当**正则字面量**写死，数字变了只是「匹配不上」，
    而这一条当时恰好有别的抄写点撑着）。现在它是**真值函数**，不再靠字面量。

    🚨 **2026-10-20 修正口径**：`financial_statements` 落地时曾被算进「可关停」，
    文档一度写「10 个可关停」—— 与同一页表格里的「系统级 🔒 始终开」以及
    `/api/modules` 返回的 `locked: true` 直接打架。现在**排除 `system` 条目**：
    `MODULES` 10 条 = 9 可关停 + 1 系统级。
    """
    src = read("backend/app/core/config.py")
    block = src.split("MODULES: tuple[dict[str, str], ...] = (", 1)[1]
    block = block.split("\n)", 1)[0]
    # 每个条目以 `"id": "` 开头；`"system": True` 落在它自己那一段里，故逐段判断。
    chunks = block.split('"id": "')[1:]
    return len([c for c in chunks if '"system": True' not in c])


def truth_view_files() -> int:
    """`frontend/js/views/` 下的 `.js` 文件数（**递归**，含 `views/settings/` 等子目录）。

    注意它与 `truth_views()` 是**两件事**：那个是 `catalog.js` 里 `VIEWS` 的**条目数**（18），
    这个是「一个视图一个文件」的**文件数**（55 = 顶层 20 + 子目录 35）。
    架构图目录树写「一个视图一个文件（55 个 = 顶层 20 个 .js …）」，说的是这个 55。
    📌 2026-10-14 统计页下线：删掉 `views/stats.js` ⇒ 顶层 21→20、合计 56→55。
    """
    return len(list((ROOT / "frontend/js/views").rglob("*.js")))


def _wc_l(path: pathlib.Path) -> int:
    """精确复刻 `wc -l`：**数换行符个数**，不是内容行数。

    🚨 这两把尺子对「不以换行结尾的文件」差恰好 1。实测 `storage_providers.py`
    就没有末尾换行 ⇒ 内容行 1551 / `wc -l` 1550。本项目的
    `docs/核心/核心账务系统.md` 在「怎么算出来的」列里自报用 `wc -l`，
    所以这里必须数换行符，否则层合计会系统性偏大。
    """
    with open(path, "rb") as fh:
        return fh.read().count(b"\n")


def _one_file_lines(rel: str) -> int:
    """单个文件的 `wc -l` 行数（与 `truth_core_layer_lines` 同一把尺子）。"""
    return _wc_l(ROOT / rel)


def truth_core_layer_lines(layer: str) -> int:
    """核心六层某一层的代码行数 —— **用 `wc -l` 口径**（不是内容行）。

    🚨 **尺子必须与文档自报的一致**：`docs/核心/核心账务系统.md` 的「实测基线」表在
    「怎么算出来的」列里写明用 `wc -l`，而多数 `.py` 不以换行结尾 ⇒ `wc -l` 比
    `len(read_text().splitlines())` **少 1**。2026-10-07 审计时第一遍全用内容行核，
    得出「9 处漂移」的**假结论**；按 `wc -l` 复核后才是真值。

    判据：**核行数前先读那行声明的「怎么算出来的」列，按它写的那把尺子核。**
    """
    return sum(_wc_l(f) for f in py_files(f"backend/app/{layer}"))


def truth_core_layers_total() -> int:
    """核心六层合计行数（`core`/`db`/`domain`/`repositories`/`schemas`/`services`）。"""
    return sum(truth_core_layer_lines(d) for d in
               ("core", "db", "domain", "repositories", "schemas", "services"))


def truth_category_presets() -> int:
    """个人侧分类预设条目数（`CATEGORY_TREE` 里的 `id` 个数）。"""
    src = read("backend/app/modules/personal/domain/catalog.py")
    m = re.search(r"^CATEGORY_TREE[^=]*=\s*\[(.*?)^\]", src, re.S | re.M)
    if not m:
        raise ValueError("catalog.py 里找不到 CATEGORY_TREE")
    return len(re.findall(r"[\"']id[\"']\s*:", m.group(1)))


# ----------------------------------------------------------------------
# 🚨 2026-10-08 新增：**清单完整性**检查（与上面的计数检查是两种维度）
#
# 为什么必须单独一组：上面所有 `truth_*` 断言的都是「**一个数字**对不对」，
# 于是它们天然漏掉「**清单少了一行**」这类漏项—— 2026-10-08 审计时脚本
# 255 项全绿，而下面这四处清单各缺一整块：
#   · `repositories/README.md` 少登记 4 个仓储（Ledger / LedgerMember /
#     AssetItem / AssetCategory）—— 而「仓储数 24」那条断言**照样通过**
#     （26 个 class − `TaggedRepository` − `Repositories` = 24，数字没错，
#     **只是清单没列**）。这正是「计数对 ≠ 文档对」最干净的一个例子。
#   · `db/README.md` 少 `ledgers` / `ledger_members` / `organizations` /
#     `org_members` / `asset_categories` / `asset_items` 共 6 行
#     —— 「28 张业务表」同样照样通过。
#   · `routers/README.md` 文件清单少 `ledgers.py` / `assets.py` / `wardrobe.py`。
#   · `schemas/README.md` 模型清单少多账本 / 待办 / 附件 / 定期 / 衣柜 / 资产
#     共 24 个契约类。
#
# **判据**：把代码里的每个 `class` / `__tablename__` / router 文件逐个拿到对应
# README 里整词搜一遍，**搜不到就报**。这一组不看数字，只看「有没有被提到」。
# ----------------------------------------------------------------------
def _missing(rel: str, names: list[str]) -> list[str]:
    """返回 `names` 里在文档 `rel` 中一次都没被提到的那些（整词、反引号内）。"""
    doc = read(rel)
    out = []
    for n in names:
        if f"`{n}`" not in doc:
            out.append(n)
    return out


def check_completeness() -> None:
    """清单完整性：**代码里定义了、文档一次都没提**的名字逐个报出。"""

    # ---- ① 具体仓储类 → repositories/README.md 的仓储表 ----
    # 口径与 `truth_repositories` 一致：全部 class 减去中间基类与聚合门面。
    repo_classes = [c for c in re.findall(r"^class (\w+)", read("backend/app/repositories/repos.py"), re.M)
                     if c not in {"TaggedRepository", "Repositories"}]
    miss = _missing("backend/app/repositories/README.md", repo_classes)
    check("仓储清单完整性（repositories/README.md）", not miss,
          f"{len(miss)} 个仓储没登记：{'、'.join(miss)}")

    # ---- ② 数据表 → db/README.md 的数据表段 ----
    models_src = read("backend/app/db/models.py")
    tables = re.findall(r'^\s+__tablename__ = "([a-z_]+)"', models_src, re.M)
    tables += re.findall(r"^([a-z_]+) = Table\(", models_src, re.M)
    miss = _missing("backend/app/db/README.md", tables)
    check("数据表清单完整性（db/README.md）", not miss,
          f"{len(miss)} 张表没登记：{'、'.join(miss)}")

    # ---- ③ 契约模型类 → schemas/README.md 的模型清单 ----
    # 只查「不以 _ 开头、也不是基类/别名」的模型类；基类另有一节专表。
    contract_classes = [c for c in re.findall(r"^class (\w+)", read("backend/app/schemas/contracts.py"), re.M)
                        if not c.startswith("_") and c not in {"CamelModel", "PatchModel"}]
    miss = _missing("backend/app/schemas/README.md", contract_classes)
    check("契约清单完整性（schemas/README.md）", not miss,
          f"{len(miss)} 个契约没登记：{'、'.join(miss)}")

    # ---- ④ 路由模块文件 → routers/README.md 的文件清单 ----
    routers_dir = ROOT / "backend/app/routers"
    router_files = sorted(p.name for p in routers_dir.glob("*.py")
                          if p.name not in {"__init__.py", "README.md"})
    miss = _missing("backend/app/routers/README.md", router_files)
    check("路由文件清单完整性（routers/README.md）", not miss,
          f"{len(miss)} 个路由文件没登记：{'、'.join(miss)}")

    # ---- ⑤ 功能模块目录 → docs/模块/README.md 的模块索引 ----
    mod_dir = ROOT / "backend/app/modules"
    modules = sorted(p.name for p in mod_dir.iterdir()
                     if p.is_dir() and not p.name.startswith("__"))
    miss = _missing("docs/模块/README.md", modules)
    check("功能模块清单完整性（docs/模块/README.md）", not miss,
          f"{len(miss)} 个模块没登记：{'、'.join(miss)}")

    # ---- ⑥ 核心各层的**模块级公开函数** → 对应层 README（2026-10-13 新增）----
    #
    # ①②③④⑤ 全都只查**类 / 表 / 文件 / 目录**，一个**函数**都查不到 ⇒
    # 「某个公开函数改了名或删了，文档里那行还是旧的」这类漂移完全没人管。
    # 2026-10-13 审计时就是这样抓到 `wardrobe_tag_out`（早已改名 `wardrobe_type_out`）
    # 与另外 5 个从未登记的公开符号（`modules_enabled` / `current_revision` / `base36`
    # / `scoped_id` / `is_contra_account` / `is_transfer_counterparty`）。
    #
    # ⚠️ **为什么 routers 层不做这项检查**：`routers/README.md` 按**端点表**文档化，
    # 压根不写处理函数名，真做会 100% 全报成「未提及」，全是误报。
    # 端点清单的完整性由 `check_openapi()` 的 `PREFIX_EXPECT` 负责。
    #
    # ⚠️ `services` 层的 CRUD 族（`create_group` / `update_tag` …）在文档里用
    # 通配写法（`*_group` / 「增删改」批量表述）覆盖，整词搜会刷出几十条假缺失 ——
    # 故 services 层**不查函数**，只查前五项里它已有的登记。
    for layer in ("core", "db", "domain", "repositories", "schemas"):
        funcs: list[str] = []
        for py in sorted((ROOT / "backend/app" / layer).glob("*.py")):
            if py.name == "__init__.py":
                continue
            funcs += re.findall(r"^def (\w+)", read(str(py.relative_to(ROOT))), re.M)
        funcs = [f for f in funcs if not f.startswith("_")]
        miss = _missing_words(f"backend/app/{layer}/README.md", funcs)
        check(f"公开函数登记完整性（{layer}/README.md）", not miss,
              f"{len(miss)} 个函数没登记：{'、'.join(miss[:8])}")


def _missing_words(rel: str, names: list[str]) -> list[str]:
    """`names` 里在文档中**整词**一次都没出现的那些。

    与 `_missing` 的区别：那个要求反引号**精确**包住符号名（`` `foo` ``），
    写 `` `foo(bar)` `` 就算没提到 —— 对函数太苛刻：文档里写
    `` `modules_enabled()` `` 或正文里裸写都很自然。
    """
    doc = read(rel)
    return [n for n in names if not re.search(r"\b" + re.escape(n) + r"\b", doc)]


# ----------------------------------------------------------------------
# 🚨 2026-10-08 第四类检查：`check_tree_line_counts()` —— 「目录树里的逐文件行数」
#
# 为什么必须单独一组：`CHECKS` 里逐个钉住的只有**层合计**（core/db/schemas/services）
# 与 4 个单文件（storage_providers / ledger / models / contracts），
# 而 `docs/核心/核心账务系统.md` §二 那张目录树给**每一个文件**都标了行数 ——
# 2026-10-08 审计时那些数字有 6 处漂移（config 1014→945、engine 516→278、
# dialects 235→240、attachments 405→388、database 294→306，以及
# **`version.py` 根本没列**），而脚本 254 项全绿。
#
# 与 `truth_core_layer_lines` 同把尺子（`wc -l`，数换行符）——
# 理由见那个函数的 docstring：不以换行结尾的文件会差 1。
#
# 判据：把树里任意一行的数字改错、或删掉某个文件行，脚本必须立刻变红。
# ⚠️ 树里若出现磁盘上**已改名/已删除**的文件，`_resolve_tree_name()` 会直接报
# 「名字对不上」而不是静默跳过 —— 指向不存在文件的说明比过期数字更毒。
# ----------------------------------------------------------------------
_TREE_LAYERS = ("core", "db", "domain", "repositories", "schemas", "services")


def _resolve_tree_name(layer: str, name: str) -> pathlib.Path | None:
    """把树里的一个条目名解析成磁盘路径；解析不出来返回 `None`（= 失效名字）。"""
    cand = ROOT / "backend/app" / layer / name
    if cand.exists():
        return cand
    return None


def check_tree_line_counts() -> None:
    """`核心账务系统.md` §二 目录树里每个 `#  NNN 行` 标注都必须与磁盘一致。"""
    src = read("docs/核心/核心账务系统.md")
    m = re.search(r"## 二、目录结构与规模.*?```text\n(.*?)```", src, re.S)
    if not m:
        check("目录树逐文件行数（核心账务系统.md §二）", False, "找不到 §二 的 ```text 目录树（标题改了？）")
        return
    bad: list[str] = []
    unknown: list[str] = []
    seen: set[str] = set()
    layer: str | None = None          # 当前所在的层目录（由 `├── core/` 那种行设置）
    for line in m.group(1).splitlines():
        # 层目录行：`├── core/                      #  1472 行 · 内核层`
        hit = re.match(r"^[^A-Za-z0-9]*[├└]──\s+([a-z_]+)/\s+#\s*(\d+) 行", line)
        if hit:
            layer, declared = hit.group(1), int(hit.group(2))
            if layer not in _TREE_LAYERS:
                continue
            path = ROOT / "backend/app" / layer
            if not path.is_dir():
                unknown.append(f"{layer}/")
            else:
                got = sum(_wc_l(f) for f in py_files(f"backend/app/{layer}"))
                if got != declared:
                    bad.append(f"{layer}/ 标 {declared} / 实际 {got}")
            continue
        # 文件行：`│   ├── config.py              #   945 行 · 配置读写唯一入口`
        hit = re.match(r"^[^A-Za-z0-9]*[├└]──\s+([\w.]+\.py)\s+#\s*(\d+) 行", line)
        if not hit or layer is None:
            continue
        name, declared = hit.group(1), int(hit.group(2))
        seen.add(f"{layer}/{name}")
        path = _resolve_tree_name(layer, name)
        if path is None:
            unknown.append(f"{layer}/{name}")
        elif _wc_l(path) != declared:
            bad.append(f"{layer}/{name} 标 {declared} / 实际 {_wc_l(path)}")
    check("目录树逐文件行数（核心账务系统.md §二）", not bad,
          f"{len(bad)} 处漂移：{'；'.join(bad)}")
    check("目录树无失效文件名（核心账务系统.md §二）", not unknown,
          f"树里这些名字在磁盘上找不到：{'、'.join(unknown)}")
    # 反向：核心六层的每个 .py 都必须在树里被提到（防「新增文件忘了写进文档」）。
    missing = [f"{layer}/{p.name}"
               for layer in _TREE_LAYERS for p in py_files(f"backend/app/{layer}")
               if f"{layer}/{p.name}" not in seen]
    check("目录树清单完整性（六层每个 .py 都被列出）", not missing,
          f"{len(missing)} 个文件没列进树：{'、'.join(missing)}")


# ----------------------------------------------------------------------
# 🚨 2026-10-20 第六类检查：`check_module_tree()` —— 「模块化架构.md 的模块树清单」
#
# 为什么必须单列：`check_tree_line_counts()` 只管网 `核心账务系统.md` 的
# **核心六层**，`modules/` 一个字都不管 —— 而 2026-10-20 自检实测，正是这一层
# 漏了两类问题（当天「全库文档与代码对齐」提交也没发现）：
#   · **正向漂移**：§一 目录树与 §7.6 表格把 `modules/reports/domain/prompts.py`
#     与 `modules/reports/services/llm.py` 当**现存文件**（已随当天的「去 AI 化」
#     删除）—— 照文档去找符号的人会扑空；
#   · **反向缺口**：`modules/personal/domain/liabilities.py` 真实存在却不在树里。
# 病根与核心六层那次完全相同：**文档里声称的文件清单没有任何东西在守**。
#
# 判据（正反两向都查）：
#   ① §一 目录树里每个 `xxx.py` 必须在磁盘上存在；反之，磁盘上每个非
#      `__init__.py` 的模块文件也必须被树列出；
#   ② §7 表格里「`xxx.py` | `modules/<模块>/<domain|services>/`」这种行，
#      拼出来的路径必须存在。
# ⚠️ 解析只取 `#` 注释**之前**的文件名 —— 说明文字里会顺带提到别的文件
#    （如 `reports.py` 那行写着「调 services/balances.py 取数」），
#    把注释一起算进去会造出**假漂移**（实测踩过一次）。
# ----------------------------------------------------------------------
_MODULE_DOC = "docs/架构/模块化架构.md"


def check_module_tree() -> None:
    """`模块化架构.md` 声明的模块文件清单必须与 `backend/app/modules/` 一致。"""
    src = read(_MODULE_DOC)
    app_root = ROOT / "backend/app"
    disk = {str(p.relative_to(app_root)) for p in (app_root / "modules").rglob("*.py")
            if p.name != "__init__.py"}

    m = re.search(r"## 一、三层架构概览.*?```\n(.*?)```", src, re.S)
    if not m:
        check("模块树清单（模块化架构.md §一）", False, "找不到 §一 的 ``` 目录树（标题改了？）")
        return
    block = m.group(1).split("\n")
    starts = [i for i, ln in enumerate(block) if re.match(r"^\s*modules/\s", ln)]
    if not starts:
        check("模块树清单（模块化架构.md §一）", False, "§一 树里找不到 modules/ 子树")
        return
    head = starts[0]
    base = len(block[head]) - len(block[head].lstrip())
    module = subdir = None
    claimed: list[str] = []
    for ln in block[head + 1:]:
        if not ln.strip():
            continue
        ind = len(ln) - len(ln.lstrip())
        if ind <= base:
            break                       # 离开 modules 子树
        dirs = re.findall(r"([a-z_]+)/", ln)
        if ind == base + 2 and dirs:    # 模块一级目录
            module, subdir = dirs[0], None
            continue
        if ind == base + 4 and dirs and dirs[0] in ("domain", "services"):
            subdir = dirs[0]
            continue
        if ind == base + 6 and module and subdir:
            for name in re.findall(r"([\w.]+\.py)", ln.split("#")[0]):
                claimed.append(f"modules/{module}/{subdir}/{name}")

    missing = [c for c in claimed if not (app_root / c).is_file()]
    check("模块树无失效文件名（模块化架构.md §一）", not missing,
          f"文档里有、磁盘上没有：{'、'.join(missing)}")
    unlisted = sorted(disk - set(claimed))
    check("模块树清单完整性（每个模块 .py 都被列出）", not unlisted,
          f"{len(unlisted)} 个文件没列进树：{'、'.join(unlisted)}")

    # §7 表格：`| `xxx.py` | `modules/<模块>/<domain|services>/` | ... |`
    table_bad: list[str] = []
    for line in src.split("\n"):
        if not line.startswith("|") or "modules/" not in line:
            continue
        cells = [c.strip().strip("`") for c in line.strip("|").split("|")]
        for pc in [c for c in cells if re.search(r"modules/\w+/(?:domain|services)/?$", c)]:
            for nm in [c for c in cells if re.fullmatch(r"[\w.]+\.py", c)]:
                rel = pc.rstrip("/") + "/" + nm
                if not (app_root / rel).is_file():
                    table_bad.append(rel)
    check("模块树无失效文件名（模块化架构.md §7 表格）", not table_bad,
          f"表格行指向的文件不存在：{'、'.join(sorted(set(table_bad)))}")


# ----------------------------------------------------------------------
# 🚨 2026-10-08 第五类检查：`check_action_shards()` —— 「动作分片清单」
#
# 为什么单列：`frontend/README.md` 把 `js/actions/` 每个分片的动作条数**逐个列了出来**，
# 而 `CHECKS` 只钉**总数 160**。总数对、清单错的情形完全可能发生 ——
# 2026-10-08 审计时 `assets.js 资产管理 12` 就被**连写了两遍**，
# 清单加起来是 144，而总数断言照样通过。
#
# 三件事一起判：每个分片文件**恰好出现一次**（多一次 = 重复行，少一次 = 漏登记）、
# 清单里的和**等于**动作表总数、每个分片的数字**等于**该文件实际注册数。
# 判据同前：删一行 / 加一行 / 改一个数，脚本都必须变红。
# ----------------------------------------------------------------------
def check_action_shards() -> None:
    doc = read("frontend/README.md")
    # 清单行形如：`    account.js        账户与分类树 14`
    listed: dict[str, int] = {}
    dup: list[str] = []
    for name, cnt in re.findall(r"^\s{2,}([a-z_]+\.js)\s+\S.*?(\d+)\s*$", doc, re.M):
        if name in listed:
            dup.append(name)
        listed[name] = int(cnt)
    shard_dir = ROOT / "frontend/js/actions"
    real = {p.name for p in shard_dir.glob("*.js") if p.name != "ctx.js"}
    check("动作分片清单：无重复行（frontend/README.md）", not dup,
          f"这些分片被列了不止一次：{'、'.join(dup)}")
    missing = sorted(real - set(listed))
    check("动作分片清单完整性（frontend/README.md）", not missing,
          f"{len(missing)} 个分片没登记：{'、'.join(missing)}")
    check("动作分片条数之和 = 动作表总数（frontend/README.md）",
          sum(listed.values()) == truth_actions(),
          f"清单加起来 {sum(listed.values())}，动作表实际 {truth_actions()}")
    drift = [f"{n} 标 {c} / 实际 {truth_shard_count(n)}"
             for n, c in sorted(listed.items())
             if n in real and truth_shard_count(n) != c]
    check("动作分片逐个条数（frontend/README.md）", not drift,
          f"{len(drift)} 处漂移：{'；'.join(drift)}")


def truth_shard_count(name: str) -> int:
    """单个分片文件注册的 `data-act` 键数（口径与 `truth_actions` 相同）。"""
    return len(set(re.findall(r"^\s*'([a-z][a-z0-9-]*)'\s*:",
                              read(f"frontend/js/actions/{name}"), re.M)))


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
    # 期望值 = 2026-10-08 实测（资产管理模块落地后）。**改代码后必须重新实测回写，不要按旧值加增量。**
    # 复核命令见各 truth_ 函数的 docstring；接口面用
    #   python -c "from app.main import app; s=app.openapi()['paths']; print(len(s), ...)"
    # ==================================================================
    ("接口路径数", 180, None,
     doc_single("backend/app/routers/README.md", r"接口总览（路径 (\d+) 条", "routers 路径数")),
    ("接口操作数", 261, None,
     doc_single("backend/app/routers/README.md", r"/ 操作 (\d+) 个）", "routers 操作数")),
    # 同一文件的「最近复核」行也写了一遍这两个数，且**形状与上面的标题行不同** ⇒
    # 上面两条 regex 抓不到它，它曾长期停在 124 / 171（衣柜 / 资产两次都没改到它）。
    ("接口路径数（最近复核行）", 180, None,
     doc_single("backend/app/routers/README.md", r"最近复核：\d{4}-\d{2}-\d{2}，实测 (\d+)", "routers 最近复核路径数")),
    ("接口操作数（最近复核行）", 261, None,
     doc_single("backend/app/routers/README.md", r"最近复核：\d{4}-\d{2}-\d{2}，实测 \d+ / (\d+)", "routers 最近复核操作数")),
    # 🚨 下面两条「断言数」是 `CHECKS` 里**唯一两处没有代码侧真值**（`truth_fn=None`）：
    # 断言数只有**跑一遍**才知道，静态数不出来。所以默认模式下它们只做「两处文档
    # 抄写点互相一致」的比对 —— **代码少了几条断言，护栏是瞎的**（2026-10-20 实测确认）。
    # 补法是可选的 `--suites`：真跑两个套件、从输出里抠「通过 N 项 / 失败 M 项」
    # 与同一个 expected 对撞（见 `check_suites()`）。
    ("后端冒烟断言数", 1305, None,
     doc_single("backend/tests/README.md", r"通过 (\d+) 项 / 失败 0 项", "smoke 断言数")),
    # 📌 2026-10-14 V0.11：318 → **337**（统计页下线、用户标签合并、分类树折叠 + 拖拽、
    # 记一笔字段过滤各自补了断言的**净增**）。下面 5 处「同一个数抄在不同文件」
    # 全部同步 —— 这正是本节反复强调的「半同步状态比全错更坏」。
    # 📌 2026-10-15：337 → **341**（「操作日志」页进 §2 一级视图循环，每个视图 4 条断言）。
    # 同一次还改了 §1 的两条菜单断言（14 → 15 项，声明顺序数组补 `audit`）——
    # 那两条**不是**「尺子旧了」，而是**代码真的多了一项菜单**，所以改的是断言本身。
    # 📌 2026-10-15 再 +1 → **342**：`static_checks()` 补了一条「记账人姓名优先取后端
    # `actor`」的源码级断言。为什么值得占一条：前端退回「只信 `DB.members`」是**静默**
    # 的 —— 单成员账本里那一格永远是对的（就是你自己），只有成员**被移出账本**之后
    # 才露馅（流水还在、名字没了，只剩裸 id `u_xxx`）。**计数变化的原因是断言真的多了一条。**
    # 📌 2026-10-15 晚再 +5 → **347**：`static_checks()` 补的是「按记账人筛选」那套
    # 接线 —— ① `TX_FILTER` 字面量与 `resetTxFilter()` 键名逐字一致；② 每个键在
    # `VIEW_ROUTES.tx` 的 encode / decode **两侧**都写了；③ `userId` 进了请求体；
    # ④ 记账人下拉的取值域来自后端 `TXPAGE.actors` 而不是 `DB.members`；
    # ⑤ 每次刷新都重填下拉。这五条都是**静默**退化（漏一处 = 筛选刷新后丢失、
    # 或「看得见他的账、却筛不出他」），而真浏览器跑一遍也未必撞得上 —— 所以用
    # 源码级断言钉住（同 `audit_test.py` §4c 是后端侧的对应物）。
    # ⚠️ 这个数**是实测的**（`env -u PYTHONPATH python frontend/tests/e2e_test.py`
    # 在本机跑出 347/0），不是按增量推算的。
    ("前端 e2e 断言数", 530, None,
     doc_single("frontend/README.md", r"通过 (\d+) 项 / 失败 0 项", "e2e 断言数")),
    # 📌 2026-10-08 **删掉**了「分片上传单测断言数」这一项：它钉的是
    # `upload_chunked_test.py` 的 62 条断言，而那个文件整份都在测 Cloudreve
    # 分片上传，随适配器一并删除。**断言对象没了，就该删断言本身** ——
    # 留着它会每次跑都红，而「跑红」并不会提醒任何人去补一个新测试。
    # ⇒ 由此产生的**已知覆盖缺口**（WebDAV 的 `_parse_propfind` / `rename_file`
    # 只有 e2e 间接覆盖）记在 `backend/tests/README.md` 的「常见改动」表里。
    # 同一批测试数在「核心账务系统 · 实测基线」表里又抄了一遍 ——
    # 半同步状态比全错更坏（后来人看到有的地方是对的，就不会再核对剩下的）。
    ("e2e 断言数（核心账务系统实测表）", 530, None,
     doc_single("docs/核心/核心账务系统.md", r"\| 前端 e2e 断言 \| \*\*(\d+)\*\*", "e2e（实测表）")),
    # 📌 2026-10-08 同上，「分片单测（实测表）」那一项也一并删除 ——
    # 同一个被测文件在**两处**各抄了一遍断言数（README 一处、实测表一处），
    # 删的时候**两处都要删**：只删一处的话，剩下一处会每次跑都红，
    # 而那条红信息指向的是一个已经不存在的文件，看起来像「文档漂移」，
    # 实际上是被测对象没了。**这就是「半同步状态比全错更坏」的实例。**
    ("冒烟断言数（核心账务系统实测表）", 1305, None,
     doc_single("docs/核心/核心账务系统.md", r"\| 后端冒烟断言 \| \*\*(\d+)\*\*", "冒烟（实测表）")),
    # 📌 2026-10-27 分层：三份 report_* 从「孤儿脚本」迁到 _harness 并补进测试 README 表
    #   （此前它们零文档、且在 import 期执行整套用例 ⇒ pytest tests 直接 INTERNALERROR）。
    #   这三个数与 smoke / e2e 同性质：**只有跑一遍才知道**，所以 truth_fn 仍是 None；
    #   代码侧真值由 `--suites` 提供（已把三份脚本加进 check_suites 的 targets）。
    #   ⚠️ 正则必须**锚定脚本名**：`共 **34 项**` 在 README 里出现两次（multi_ledger 与
    #   report_dual_layout），不锚定就会命中 2 处 ⇒ doc_single 直接报「写法变了」。
    ("report_blank_widget 断言数", 21, None,
     doc_single("backend/tests/README.md",
                r"report_blank_widget_test\.py.*?共 \*\*(\d+) 项\*\*", "report_blank_widget 项数")),
    ("report_dual_layout 断言数", 34, None,
     doc_single("backend/tests/README.md",
                r"report_dual_layout_test\.py.*?共 \*\*(\d+) 项\*\*", "report_dual_layout 项数")),
    # 📌 2026-10-27：tx_types 是**可实跑的静态护栏**（纯 AST，秒级、不碰库），所以它比
    #   smoke/e2e 强一档：两只抄写点都登记，代码侧真值交给 --suites（已加进 targets）。
    #   实测发现文档两处都写 19、实际跑出 21 项 —— 与 e2e 的 477 同一个洞：护栏自己的数没人守。
    ("tx_types 断言数", 21, None,
     doc_single("backend/tests/README.md",
                r"tx_types_test\.py.*?共 \*\*(\d+) 项\*\*", "tx_types 项数（tests README）")),
    ("tx_types 断言数（核心账务系统实测表）", 21, None,
     doc_single("docs/核心/核心账务系统.md",
                r"交易类型分派护栏 \| \*\*(\d+) 项\*\*", "tx_types 项数（实测表）")),
    ("report_heatmap_dup 断言数", 12, None,
     doc_single("backend/tests/README.md",
                r"report_heatmap_dup_test\.py.*?共 \*\*(\d+) 项\*\*", "report_heatmap_dup 项数")),

    # ------------------------------------------------------------------
    # 2026-10-07 新增：核心六层行数。
    # 🚨 **这一组此前完全没有断言，是脚本最大的盲区** —— 2026-10-07 审计时
    # `core`/`db`/`schemas`/`services` 四层行数全部漂移（当时 14641 → 16080，
    # 此后随多账本 / 电子衣柜 / 资产管理等演进又涨到 17266，
    # `storage_providers.py` 一个文件就因引入 WebDAV 从 393 涨到 1550），
    # 而脚本 193 项**全绿**。判据：**没被登记的事实等于没人管**。
    # ⚠️ 尺子用 `wc -l`，理由见 `truth_core_layer_lines` 的 docstring。
    # ------------------------------------------------------------------
    # 📌 2026-10-15：`services/` 9692 → **9754**（六层合计 21069 → 21131）。
    # 涨的是「记账人姓名」那条链：`serializers.py` 新增 `user_labels` / `actor_of`
    # 两个公开函数与 `transaction_out` 的 `actor` 出参（+56 行）、`state.py` 的
    # `_attach_fx` 逐行挂 `actor`（+12 行）、`audit.py` 把私有实现上收成别名（−6 行）。
    # 📌 2026-10-15 晚再涨一次：`repositories/` 2363 → **2414**、`services/` 9754 → **9818**
    # （六层合计 21131 → **21246**）。涨的是「按记账人筛选」那条链：`repos.py` 新增
    # `SYSTEM_ACTOR_ID` 哨兵 + `build_filters(user_id=…)` + `actor_counts()`（+51 行）、
    # `serializers.py` 新增 `actor_label` / `actor_options` 与 `recurringId` 出参（+64 行）、
    # `personal/services/state.py` 的入参 + 取值域（+12 行）。
    # 📌 2026-10-16：`domain/` 3180 → **3265**、`services/` 9818 → **9844**
    # （六层合计 21246 → **21357**）。涨的是「老账本历史作用域后缀」这条链：
    # `domain/catalog.py` 新增 `resolve_scoped_id` / `resolve_root_id_for` 两个公开
    # 函数（纯推导出来的 id 不保证在库里 —— 账本化之前播种老账本的骨架后缀是
    # `__u_<uid>`，用它挂科目会撞外键 500），`domain/double_entry.py` +
    # `domain/closing.py` 改走解析，`services/{ledger,fx_pnl}.py` 的兜底父科目 /
    # 汇兑损益取数同样改为解析。`ledger.py` 2053 → **2073**。
    # 📌 2026-10-16：`db/` 2555 → **2594**、`schemas/` 1558 → **1580**、
    # `services/` 9844 → **10192**（六层合计 21357 → **21766**）。涨的是
    # 「Bark 推送补齐图标 / 多设备 Key / 级别 / 端到端加密」那条链：
    # `services/bark.py` 140 → 434（多 Key 拆分、白名单归一、AES-128·192·256 ×
    # CBC·ECB·GCM 加密、请求体两条路径）、`services/ledger.py` 2073 → 2117
    # （多 Key 归一 + 密钥长度保存期校验）、`db/models.py` 1844 → 1883 与
    # `schemas/contracts.py` 1346 → 1368（六个新设置字段）、
    # `services/serializers.py` 991 → 1001（下发新字段）。
    # 📌 2026-10-16：「收入 / 支出颜色」设置那条链 —— `db/models.py` 1883 → 1894、
    # `schemas/contracts.py` 1368 → 1375（`IncomeExpenseColor` + `SettingsPatch` 字段）、
    # `services/serializers.py` 1001 → 1004（下发 `incomeExpenseColor`）、
    # `services/ledger.py` 2117 → 2122（`reset_to_demo` 的保留设置补进两套颜色方案）。
    # 六层合计 21766 → 21792；动作表 +1（`set-income-expense-color`）：159 → 160。
    # 📌 2026-10-17 补记（10-16 那批提交漏了同步文档与脚本）：
    # 「记一笔移动端优化 + 可选时刻」（`47f318f`）给流水加了可选时刻 ——
    # `db/models.py` 1894 → 1898、`schemas/contracts.py` 1375 → 1378、
    # `services/ledger.py` 2122 → 2129、`services/backup.py` 690 → 703
    # （备份包带上时刻）、`services/serializers.py` 1004 → 1005；六层合计 21792 → 21820。
    # 同一天的两次前端改动（`902bb2c` +27 行、`8607bd3` +26 行）把 `js/app.js`
    # 334 → 387 行，四个抄写点一起改。
    # **代码行数变了就改这里的 expected + 同步文档，不许按旧值硬凑。**
    # 📌 2026-10-19：「转账往来类型」链 —— db/ 2688 → 2701、schemas/ 1661 → 1674、
    # services/ 10624 → 10663（六层合计 22542 → 22607）。涨的是：models.py 的
    # transfer_type 列 + 迁移、contracts.py 的 TransferType 与入参出参、ledger.py 的
    # 校验归一与 PATCH 合并、backup.py 的备份回放、serializers.py 的 transferType 出参。
    # 文件级：models 1962 → 1975、contracts 1442 → 1455、ledger 2129 → 2156、
    # backup 679 → 685、serializers 1022 → 1028。
    # 📌 2026-10-20 V0.04 发布：core/ 1880 → 1918（version.py +5 / changelog.py +33）、
    # db/ 2587 → 2569、schemas/ 1666 → 1670、services/ 11024 → 11075
    # （六层合计 23122 → 23197）。文件级：models 1855 → 1837、contracts 1447 → 1451、
    # ledger 1664 → 1693、ledger_maintenance 573 → 583、backup 683 → 685、
    # serializers 1032 → 1035、module_settings 275 → 282。
    # 📌 2026-12-15：`update_settings` 纯展示偏好不再触发重算（侧栏折叠 / 主题等
    #   不再把 scope=None 降级成 GLOBAL）⇒ ledger.py 1019 → 1021、services/ +2、
    #   六层合计 28220 → 28222。
    ("核心六层合计行数", 28222, truth_core_layers_total,
     doc_single("docs/核心/核心账务系统.md", r"\*\*合计 (\d+) 行\*\*", "六层合计")),
    ("core/ 行数", 3220, lambda: truth_core_layer_lines("core"),
     doc_single("docs/核心/核心账务系统.md", r"^├── core/\s+#\s+(\d+) 行", "core 行数")),
    ("db/ 行数", 2705, lambda: truth_core_layer_lines("db"),
     doc_single("docs/核心/核心账务系统.md", r"^├── db/\s+#\s+(\d+) 行", "db 行数")),
    ("schemas/ 行数", 1980, lambda: truth_core_layer_lines("schemas"),
     doc_single("docs/核心/核心账务系统.md", r"^├── schemas/\s+#\s+(\d+) 行", "schemas 行数")),
    ("services/ 行数", 13197, lambda: truth_core_layer_lines("services"),
     doc_single("docs/核心/核心账务系统.md", r"^└── services/\s+#\s+(\d+) 行", "services 行数")),
    # `domain/` 与 `repositories/` 文档里没单独强调层合计，只在实测基线表里 —— 同样钉住。
    ("domain/ 行数（实测基线表）", 4473, lambda: truth_core_layer_lines("domain"),
     doc_single("docs/核心/核心账务系统.md", r"\| `domain/` \| (\d+) 行", "domain 行数")),
    ("repositories/ 行数（实测基线表）", 2647, lambda: truth_core_layer_lines("repositories"),
     doc_single("docs/核心/核心账务系统.md", r"\| `repositories/` \| (\d+) 行", "repositories 行数")),
    # 🚨 2026-10-13 补齐：§十二「实测基线」表里 `core/` / `db/` / `schemas/` / `services/`
    # 四行与同表的总计**从来没被断言过**，实测已漂移（1473/2295/1411/8673 vs 真值
    # 1534/2479/1558/9177，总计 18489 vs 19674）。判据同前：改回旧值必须立刻变红。
    ("core/ 行数（实测基线表）", 3220, lambda: truth_core_layer_lines("core"),
     doc_single("docs/核心/核心账务系统.md", r"\| `core/` \| (\d+) 行", "core 行数")),
    ("db/ 行数（实测基线表）", 2705, lambda: truth_core_layer_lines("db"),
     doc_single("docs/核心/核心账务系统.md", r"\| `db/` \| (\d+) 行", "db 行数")),
    ("schemas/ 行数（实测基线表）", 1980, lambda: truth_core_layer_lines("schemas"),
     doc_single("docs/核心/核心账务系统.md", r"\| `schemas/` \| (\d+) 行", "schemas 行数")),
    ("services/ 行数（实测基线表）", 13197, lambda: truth_core_layer_lines("services"),
     doc_single("docs/核心/核心账务系统.md", r"\| `services/` \| (\d+) 行", "services 行数")),
    ("核心六层合计行数（实测基线表）", 28222, truth_core_layers_total,
     doc_single("docs/核心/核心账务系统.md", r"\| 核心六层代码行数 \| \*\*(\d+)\*\*", "六层合计（表）")),
    # 目录树里逐个文件也钉住（`storage_providers.py` 是漂移最大的那个）
    ("storage_providers.py 行数", 829,
     lambda: _one_file_lines("backend/app/services/storage_providers.py"),
     doc_single("docs/核心/核心账务系统.md",
                r"storage_providers\.py\s+#\s+(\d+) 行", "storage_providers 行数")),
    ("ledger.py 行数", 1021,
     lambda: _one_file_lines("backend/app/services/ledger.py"),
     doc_single("docs/核心/核心账务系统.md", r"ledger\.py\s+#\s+(\d+) 行", "ledger 行数")),
    ("models.py 行数", 1973,
     lambda: _one_file_lines("backend/app/db/models.py"),
     doc_single("docs/核心/核心账务系统.md", r"models\.py\s+#\s+(\d+) 行", "models 行数")),
    ("contracts.py 行数", 1714,
     lambda: _one_file_lines("backend/app/schemas/contracts.py"),
     doc_single("docs/核心/核心账务系统.md", r"contracts\.py\s+#\s+(\d+) 行", "contracts 行数")),

    ("前端 js 模块数（frontend）", 144, truth_js_modules,
     doc_single("frontend/README.md", r"^js/\s+共 (\d+) 个模块", "frontend js 模块数")),
    ("前端 js 模块数（docs 索引）", 144, truth_js_modules,
     doc_single("docs/README.md", r"（(\d+) 个模块", "docs 索引模块数")),
    ("前端 js 模块数（docs 架构）", 144, truth_js_modules,
     doc_single("docs/架构/前端架构.md", r"共 (\d+) 个模块", "前端架构模块数")),

    ("动作表条目数（根 README）", 159, truth_actions,
     doc_single("README.md", r"动作表（(\d+) 条）", "根 README 动作表")),
    ("动作表条目数（frontend）", 159, truth_actions,
     doc_single("frontend/README.md", r"处理函数（(\d+) 条）", "frontend 动作表")),

    ("store 可变全局数", 46, truth_store_globals,
     doc_single("frontend/README.md", r"\*\*(\d+) 个可变全局", "frontend store 全局")),
    ("store 可变容器数", 9, truth_store_containers,
     doc_single("frontend/README.md", r"\d+ 个可变全局 \+ (\d+) 个可变容器", "frontend store 容器")),
    ("store setter 数", 43, truth_store_setters,
     doc_single("frontend/README.md", r"只有 \*\*(\d+) 个 setter", "frontend store setter")),

    ("数据表数", 38, truth_tables,
     doc_single("backend/app/db/README.md", r"\*\*(\d+) 张业务表\*\*", "db 表数")),
    ("方言能力位字段数", 6, truth_capability_fields,
     doc_single("backend/app/db/README.md", r"能力位\*\*共 (\d+) 个字段\*\*", "方言能力位")),
    ("仓储数", 34, truth_repositories,
     doc_single("backend/app/repositories/README.md", r"\*\*(\d+) 个具体仓储", "仓储数")),
    ("get_singleton 调用点", 26, truth_get_singleton,
     doc_single("backend/app/repositories/README.md", r"真实调用点是 \*\*(\d+) 处", "get_singleton")),
    ("parse_date 调用点", 24, truth_parse_date,
     doc_single("backend/app/core/README.md", r"\*\*(\d+) 处调用\*\*", "parse_date")),
    ("根科目数", 5, truth_root_accounts,
     doc_single("backend/app/services/README.md",
                r"`seed_root_accounts`\*\*（补齐 (\d+) 个根科目", "根科目数")),
    ("系统科目数", 3, truth_system_accounts,
     doc_single("backend/app/services/README.md",
                r"`SYSTEM_ACCOUNTS` 里的 \*\*(\d+) 个系统科目", "系统科目数")),
    # 📌 2026-10-27：模块设置「规模冻结」进本护栏。起因：5e01c83（2026-10-26
    #   「会话超时自动新开」）给 ai_assistant 加 2 键（38→40），module_settings_test
    #   当场红，而文档抄写点漂着旧口径（20 键 / 核心 18 列 / 护栏 12 项）时本护栏
    #   照样全绿 —— 这组数此前只有那一个测试钉，文档侧零保护。truth 从
    #   services/module_settings.py 现算（登记表长一格这里先红），同一事实的全部
    #   抄写点都登记；断言数（14）与 smoke/e2e 同性质（只有跑一遍才知道），
    #   truth_fn=None、代码侧真值交给 --suites（已加 target）。
    ("模块设置键总数", 48, truth_module_keys,
     doc_single("backend/app/services/README.md",
                r"ai_assistant 17，共 (\d+)）", "模块键总数（services README）")),
    ("核心设置列数", 8, truth_core_settings,
     doc_single("backend/app/services/README.md",
                r"仍住用户级 `settings` 的 \*\*(\d+)\*\* 列", "核心列数（services README）")),
    ("模块设置键总数（db README）", 48, truth_module_keys,
     doc_single("backend/app/db/README.md",
                r"per-ledger 模块设置，(\d+) 个键", "模块键总数（db README）")),
    ("核心设置列数（db README）", 8, truth_core_settings,
     doc_single("backend/app/db/README.md",
                r"迁移后本表只剩 (\d+) 列", "核心列数（db README）")),
    ("模块设置键总数（模块化架构）", 48, truth_module_keys,
     doc_single("docs/架构/模块化架构.md",
                r"，(\d+) 个键 = investment", "模块键总数（模块化架构 §二）")),
    ("模块设置键总数（模块化架构 §7）", 48, truth_module_keys,
     doc_single("docs/架构/模块化架构.md",
                r"module_settings`（JSON，(\d+) 个键）", "模块键总数（模块化架构 §7）")),
    ("module_settings 断言数", 14, None,
     doc_single("backend/tests/README.md",
                r"module_settings_test\.py.*?共 \*\*(\d+) 项\*\*", "module_settings 项数（tests README）")),
    ("module_settings 断言数（services README）", 14, None,
     doc_single("backend/app/services/README.md",
                r"module_settings_test\.py`（\*\*(\d+) 项\*\*）钉住", "module_settings 项数（services README）")),
    ("module_settings 断言数（核心账务系统实测表）", 14, None,
     doc_single("docs/核心/核心账务系统.md",
                r"模块设置护栏 \| \*\*(\d+) 项\*\*", "module_settings 项数（实测表）")),
    ("import-linter 包数", 6, truth_contract_packages,
     doc_single("docs/架构/模块化架构.md", r"这 (\d+) 个包", "契约包数")),
    ("core-no-modules 豁免条数", 8, truth_core_ignores, doc_core_ignores),

    # ---- 根 README：同一批事实的第二处抄写点 ----
    ("前端 js 模块数（根 README）", 144, truth_js_modules,
     doc_single("README.md", r"零构建 · (\d+) 个模块", "根 README 模块数")),
    ("app.js 行数（根 README）", 405, truth_app_js_lines,
     doc_single("README.md", r"app\.js\s+入口（(\d+) 行）", "根 README app.js 行数")),
    ("接口路径数（根 README）", 180, None,
     doc_single("README.md", r"HTTP 边界\s+→ (\d+) 路径", "根 README 路径数")),
    ("接口操作数（根 README）", 261, None,
     doc_single("README.md", r"路径 / (\d+) 操作", "根 README 操作数")),

    # ---- 分层 / 目录数 ----
    ("app/ 功能层目录数", 8, truth_app_dirs,
     doc_single("backend/app/README.md", r"分成 (\d+) 个目录", "app 目录数")),
    ("功能层数（后端架构）", 8, truth_app_dirs,
     doc_single("docs/架构/后端架构.md", r"九个单元：\*\*(\d+) 个功能层", "功能层数")),

    # ---- 前端架构.md 里的 store 计数（与 frontend/README.md 是同一组事实，两处都得对）----
    ("store 可变全局数（前端架构）", 46, truth_store_globals,
     doc_single("docs/架构/前端架构.md",
                r"(\d+) 个可变全局 \+ \d+ 个可变容器", "前端架构可变全局")),
    ("store 可变容器数（前端架构）", 9, truth_store_containers,
     doc_single("docs/架构/前端架构.md",
                r"\d+ 个可变全局 \+ (\d+) 个可变容器", "前端架构可变容器")),

    # ---- 个人侧分类预设 ----
    ("分类预设数", 27, truth_category_presets,
     doc_single("docs/核心/分类与账户统一模型.md", r"(\d+) 个分类预设", "分类预设数")),

    # ---- 视图数（VIEWS：18 = 14 非 hidden + 4 hidden；2026-10-14 统计页下线，19→18）----
    # 📌 2026-10-13 P2 改过这句的写法：原句「把 N 个视图全静态引入」在
    # `3f3d8b1 perf(frontend): 首屏瘦身`（视图改 `registry.js` 懒加载）之后就**已经是假的**，
    # 而那次提交没同步任何文档。改写时把 regex 一起换掉 —— 否则脚本会红在「文档写法变了」，
    # 看起来像文档漂移，实际是断言自己过期了。
    ("视图数（PWA 文档）", 31, truth_views,
     doc_single("docs/核心/PWA 与离线策略.md",
                r"静态表列了 (\d+) 个视图", "PWA 视图数")),

    # ---- 设置页标签数（SETTINGS_TABS）----
    ("设置页标签数（frontend）", 8, truth_settings_tabs,
     doc_single("frontend/README.md",
                r"(\d+) 个设置标签", "frontend 标签数")),
    ("设置页标签数（前端架构）", 8, truth_settings_tabs,
     doc_single("docs/架构/前端架构.md",
                r"\+ (\d+) 个设置标签", "前端架构标签数")),
    ("设置页标签数（后端架构）", 8, truth_settings_tabs,
     doc_single("docs/架构/后端架构.md",
                r"`SETTINGS_TABS` 声明（现 (\d+) 个", "后端架构标签数")),

    # ---- 动作表条数 ----
    ("动作表条数（前端架构）", 159, truth_actions,
     doc_single("docs/架构/前端架构.md",
                r"动作表：(\d+) 条动作", "前端架构动作表")),
    ("动作表条数（frontend 兜底句）", 159, truth_actions,
     doc_single("frontend/README.md",
                r"点不到全部 (\d+) 个动作", "frontend 动作表兜底")),

    # ---- 前端 e2e 断言数：除 frontend/README.md 之外还有两个抄写点 ----
    ("前端 e2e 断言数（docs 索引）", 530, None,
     doc_single("docs/README.md", r"\*\*(\d+) 项断言\*\*", "docs 索引 e2e 数")),
    ("前端 e2e 断言数（前端架构）", 530, None,
     doc_single("docs/架构/前端架构.md", r"\*\*(\d+) 项断言\*\*", "前端架构 e2e 数")),

    # ---- 前端 js 模块数：前端架构.md 里的「find 结果」也是抄写点 ----
    ("前端 js 模块数（前端架构 · find 结果）", 144, truth_js_modules,
     doc_single("docs/架构/前端架构.md", r"wc -l` = (\d+)", "前端架构 find 数")),

    # ==================================================================
    # `docs/架构/前后端架构图.html` —— 同一批数字的**视觉抄写点**（2026-10-05 加回）。
    #
    # 它为什么值得单列一大段：**.html 不在 .md 扫描范围内**，而它把「接口面 / js 模块数 /
    # 动作表 / store 计数 / 视图数 / 功能模块数 / 数据表数」全抄了一遍，且**抄在 7 个不同区段**里
    # （顶栏 chips、② 后端层、③ 前端层、目录树、正文表格、状态卡、页脚实测行）。
    # 历史上它一次被查出 **12 处旧值**、是「烂得最久」的一处 —— 所以这里**逐处钉**，而不是
    # 只钉一处「权威写法」：某一处改了、另一处没跟，正是它的典型病。
    #
    # ⚠️ 文档侧正则必须**逐字对应当前文案**；改排版时脚本会以「命中 N 处（期望 1 处）」报红，
    # 那是提示「写法变了，请人工核对后同步本处」，不是脚本坏了。
    # ==================================================================
    # ---- ③ 前端层概述段（L265 那一句挤了 VIEWS / 菜单 / 设置标签 / app.js 四个数）----
    ("视图数（架构图 · 前端层）", 31, truth_views,
     doc_single("docs/架构/前后端架构图.html", r"<code>VIEWS</code> 声明 (\d+) 项", "架构图 VIEWS 数")),
    ("设置页标签数（架构图 · 前端层）", 8, truth_settings_tabs,
     doc_single("docs/架构/前后端架构图.html", r"设置页 (\d+) 个标签", "架构图标签数")),
    ("app.js 行数（架构图 · 前端层）", 405, truth_app_js_lines,
     doc_single("docs/架构/前后端架构图.html",
                r'入口 <code>app\.js</code> 仅 <span class="num">(\d+)</span> 行', "架构图 app.js 行数 1")),

    # ---- 顶栏 chips ----
    ("前端 js 模块数（架构图 · 顶栏）", 144, truth_js_modules,
     doc_single("docs/架构/前后端架构图.html", r"前端 (\d+) 个 JS 模块 · 零构建", "架构图模块数 1")),
    ("接口路径数（架构图 · 顶栏）", 180, None,
     doc_single("docs/架构/前后端架构图.html", r"后端 (\d+) 接口路径 · \d+ 操作", "架构图路径数 1")),
    ("接口操作数（架构图 · 顶栏）", 261, None,
     doc_single("docs/架构/前后端架构图.html", r"后端 \d+ 接口路径 · (\d+) 操作", "架构图操作数 1")),
    ("功能模块数（架构图 · 顶栏）", 13, truth_modules,
     doc_single("docs/架构/前后端架构图.html", r"核心层 \+ (\d+) 个功能模块 · \d+ 个可关停", "架构图模块数 2")),
    ("可关停模块数（架构图 · 顶栏）", 10, truth_stoppable_modules,
     doc_single("docs/架构/前后端架构图.html", r"核心层 \+ \d+ 个功能模块 · (\d+) 个可关停", "架构图可关停数 1")),

    # ---- ② 后端层段（用 <span class="num"> 写法）----
    ("接口路径数（架构图 · 后端层）", 180, None,
     doc_single("docs/架构/前后端架构图.html", r'<span class="num">(\d+)</span> 个接口路径', "架构图路径数 2")),
    ("接口操作数（架构图 · 后端层）", 261, None,
     doc_single("docs/架构/前后端架构图.html", r'个接口路径 / <span class="num">(\d+)</span> 个操作', "架构图操作数 2")),

    # ---- ③ 前端目录树 ----
    ("前端 e2e 断言数（架构图 · 目录树）", 530, None,
     doc_single("docs/架构/前后端架构图.html", r"无头浏览器，(\d+) 项断言", "架构图 e2e 数")),
    ("app.js 行数（架构图 · 目录树）", 405, truth_app_js_lines,
     doc_single("docs/架构/前后端架构图.html", r"入口：启动、顶栏交互（(\d+) 行）", "架构图 app.js 行数 2")),
    ("视图文件数（架构图 · 目录树）", 68, truth_view_files,
     doc_single("docs/架构/前后端架构图.html", r"一个视图一个文件（(\d+) 个 =", "架构图视图文件数")),
    ("动作表条数（架构图 · 目录树）", 159, truth_actions,
     doc_single("docs/架构/前后端架构图.html", r"动作表：data-act → 处理函数（(\d+) 条）", "架构图动作表 1")),
    ("store 可变全局数（架构图 · 目录树）", 46, truth_store_globals,
     doc_single("docs/架构/前后端架构图.html", r"运行期状态（(\d+) 个可变全局", "架构图全局 1")),
    ("store 可变容器数（架构图 · 目录树）", 9, truth_store_containers,
     doc_single("docs/架构/前后端架构图.html",
                r"运行期状态（\d+ 个可变全局 \+ (\d+) 个可变容器", "架构图容器 1")),

    # ---- ③ 前端层说明：动作表的另外三个抄写点 ----
    ("动作表条数（架构图 · 层级说明）", 159, truth_actions,
     doc_single("docs/架构/前后端架构图.html", r"actions 是 (\d+) 条按钮动作表", "架构图动作表 2")),
    ("动作表条数（架构图 · 模块卡）", 159, truth_actions,
     doc_single("docs/架构/前后端架构图.html", r'<span class="mod">(\d+) 条动作表</span>', "架构图动作表 3")),
    ("动作表条数（架构图 · 表格）", 159, truth_actions,
     doc_single("docs/架构/前后端架构图.html", r"由一张 (\d+) 条的表决定点它执行什么", "架构图动作表 4")),

    # ---- ④ 前端状态卡 ----
    # ⚠️ 这两条正则**刻意不写死 38 / 9**：早先写成 `<span class="num">38</span> … + <span class="num">(\d+)</span>`，
    # 于是「全局数」一改，容器那条的正则就**再也匹配不上**（报「命中 0 处」而不是数字不符）——
    # 一条断言因为另一条断言的改动而失效，比没有断言更坏。改成两个位置都用 `\d+`，
    # 只靠「哪个数字带捕获组」区分，两条互不牵连。
    ("store 可变全局数（架构图 · 状态卡）", 46, truth_store_globals,
     doc_single("docs/架构/前后端架构图.html",
                r'<span class="num">(\d+)</span> 个可变全局 \+ <span class="num">\d+</span> 个可变容器',
                "架构图全局 2")),
    ("store 可变容器数（架构图 · 状态卡）", 9, truth_store_containers,
     doc_single("docs/架构/前后端架构图.html",
                r'<span class="num">\d+</span> 个可变全局 \+ <span class="num">(\d+)</span> 个可变容器',
                "架构图容器 2")),
    ("store setter 数（架构图 · 状态卡）", 43, truth_store_setters,
     doc_single("docs/架构/前后端架构图.html",
                r'<span class="num">(\d+)</span> 个 setter', "架构图 setter")),

    # ---- 页脚「依据实测」行：6 个事实挤在一句里，最易腐烂 ----
    ("接口路径数（架构图 · 页脚）", 180, None,
     doc_single("docs/架构/前后端架构图.html", r"后端 <strong>(\d+) 路径 / \d+ 操作</strong>", "架构图路径数 3")),
    ("接口操作数（架构图 · 页脚）", 261, None,
     doc_single("docs/架构/前后端架构图.html", r"后端 <strong>\d+ 路径 / (\d+) 操作</strong>", "架构图操作数 3")),
    ("前端 js 模块数（架构图 · 页脚）", 144, truth_js_modules,
     doc_single("docs/架构/前后端架构图.html", r"前端 <strong>(\d+) 个 JS 模块</strong>", "架构图模块数 3")),
    ("app.js 行数（架构图 · 页脚）", 405, truth_app_js_lines,
     doc_single("docs/架构/前后端架构图.html", r"入口 (\d+) 行 / 动作表", "架构图 app.js 行数 3")),
    ("动作表条数（架构图 · 页脚）", 159, truth_actions,
     doc_single("docs/架构/前后端架构图.html", r"入口 \d+ 行 / 动作表 (\d+) 条", "架构图动作表 5")),
    ("功能模块数（架构图 · 页脚）", 13, truth_modules,
     doc_single("docs/架构/前后端架构图.html", r"功能模块 (\d+) 个（\d+ 个可关停 \+ 1 系统级 \+ personal/enterprise 两个常驻）", "架构图模块数 4")),
    ("功能模块数（模块索引）", 13, truth_modules,
     doc_single("docs/模块/README.md", r"共 \*\*(\d+) 个\*\*功能模块", "模块索引模块数")),
    ("可关停模块数（模块索引）", 10, truth_stoppable_modules,
     doc_single("docs/模块/README.md", r"\*\*2 个常驻\*\* \+ \*\*(\d+) 个可关停\*\*", "模块索引可关停数")),
    ("数据表数（架构图 · 页脚）", 38, truth_tables,
     doc_single("docs/架构/前后端架构图.html", r"数据表 (\d+) 张", "架构图表数")),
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
    # ------------------------------------------------------------------
    # 2026-10-07 新增：核心六层行数的旧值禁令。
    # 🚨 上一轮只加了正面断言 —— **被淘汰的旧值没人管，文档可以静默停回去**。
    # 这正是本项目栽过最狠的跟头（`115 路径/157 操作` 从没进过禁令表，4 份文档
    # 一起停在旧值上很久）。**判据：假装把文档改回旧值，脚本应当立刻变红。**
    # 淘汰值：合计 14641、core 1372、db 1636、schemas 1034、services 7089。
    # ⚠️ 只禁这些**整行数字**，别顺手扩到 `1034` / `7089` 这种可能出现在别处的串。
    # ------------------------------------------------------------------
    ("docs/核心/核心账务系统.md",
     r"合计 14641 行|\*\*14641\*\*|core/\s+#\s+1372 行|db/\s+#\s+1636 行|"
     r"schemas/\s+#\s+1034 行|services/\s+#\s+7089 行|"
     r"\| `core/` \| 1372 行|\| `db/` \| 1636 行|"
     r"\| `schemas/` \| 1034 行|\| `services/` \| 7089 行|"
     r"storage_providers\.py\s+#\s+393 行|models\.py\s+#\s+913 行|"
     r"contracts\.py\s+#\s+888 行|config\.py\s+#\s+903 行|"
     r"engine\.py\s+#\s+420 行|serializers\.py\s+#\s+451 行|"
     r"database\.py\s+#\s+286 行|attachments\.py\s+#\s+273 行|"
     r"scheduler\.py\s+#\s+58 行",
     "旧核心六层行数（2026-10-07 实测前的值）"),

    # ------------------------------------------------------------------
    # 🚨 2026-10-13 死代码清理（未用 import / 零调用函数 / 死导出 / 死仓储方法）。
    # 删掉的每一行都让层行数与 store 计数**下降**，旧值必须登记，否则会静默回流。
    # 淘汰值：总量 19754、db 2493、services 9199、domain 2849、repositories 2121，
    # 树内 engine 278 / dialects 240 / cycles 209 / repos 1917 / plans 831 /
    # seed 488 / state 262；§十二 表内 18489 / 1473 / 2295 / 1411 / 8673
    # （后五个**本来就没被断言过**，同批补上了正面断言）；
    # store「41 个可变全局」/「39 个 setter」/ 注释里的「31 个可变全局 + 7 个可变容器」。
    # ⚠️ 逐条确认过都不是今天的真值（真值：19674 / 2479 / 9177 / 2835 / 2091 / 38 / 36）。
    # ------------------------------------------------------------------
    ("docs/核心/核心账务系统.md",
     r"合计 19754 行|\*\*19754\*\*|\*\*18489\*\*|"
     r"db/\s+#\s+2493 行|domain/\s+#\s+2849 行|repositories/\s+#\s+2121 行|"
     r"services/\s+#\s+9199 行|engine\.py\s+#\s+278 行|dialects\.py\s+#\s+240 行|"
     r"cycles\.py\s+#\s+209 行|repos\.py\s+#\s+1917 行|plans\.py\s+#\s+831 行|"
     r"seed\.py\s+#\s+488 行|state\.py\s+#\s+262 行|"
     r"\| `core/` \| 1473 行|\| `db/` \| 2295 行|\| `domain/` \| 2849 行|"
     r"\| `repositories/` \| 2121 行|\| `schemas/` \| 1411 行|\| `services/` \| 8673 行",
     "旧核心六层行数（2026-10-13 死代码清理前的值）"),

    ("frontend/README.md",
     r"\*\*41 个可变全局|只有 \*\*39 个 setter", "旧 store 计数（41 全局 / 39 setter）"),
    ("docs/架构/前端架构.md", r"41 个可变全局", "旧 store 全局数 41"),
    ("docs/架构/前后端架构图.html",
     r"41 个可变全局|<span class=\"num\">39</span> 个 setter",
     "旧 store 计数（41 全局 / 39 setter）"),
    ("docs/评估/前端引入Vue可行性分析.md",
     r"41 个可变全局|39 个 setter", "旧 store 计数（41 全局 / 39 setter）"),
    # 📌 2026-10-15：该评估文档的「现状盘点」表也在随计数走 —— 111 模块 / 85 文件 /
    # 41 全局 / 约 22,100 行 都是操作日志页加进来之前的快照，必须同步（否则它比
    # 正文其它已同步的数字更早「过时」，而它偏偏是最先被引用的那张表）。
    ("docs/评估/前端引入Vue可行性分析.md",
     r"\*\*111 个\*\*|85 个（views 55|41 全局|约 22,100 行|21,000 行",
     "旧前端盘点（111 模块 / 85 文件 / 41 全局 / 22,100 行）"),
    ("frontend/js/core/store.js",
     r"31 个可变全局|7 个可变容器", "旧 store 计数（31 全局 / 7 容器）"),

    # 📌 2026-12-15：动作表 **159** 已从禁令表**摘除** ——
    #   自更新改造新增 `perform-rollback` 动作，158 → 159，
    #   而 159 原先是「旧动作表条数」禁令里的一项。
    #   这正是 ai编码规范.md §三 点名的陷阱：「FORBIDDEN 旧值禁令会反过来挡住新合法值」
    #   —— 旧值一旦变回当前真值，就必须从禁令里摘除，否则正确的文档会被判红。
    #   同理，「动作表 160」当年也做过一次同样的摘除（见上方 1089 行的注释）。
    # 🚨 2026-10-07：接口面 118/160 之前的 117/159 从没进过禁令表，
    # `backend/tests/README.md` 因此把「OpenAPI 117/159」「接口 117/159」写了很久。
    # ⚠️ `前端 258` 是**当前真值**（e2e 实跑 258 项），不能禁 ——
    # 禁旧值时先确认那个值不是今天的真值，否则会把正确的句子判红。
    ("backend/tests/README.md",
     r"117/159|117 路径|159 操作|模块 76|动作表 106|前端 252|前端 253|前端 254"
     r"|动作表 108|表 24|仓储 20|OpenAPI 124/171|124/171",
     "旧计数（接口面 / 模块数 / 动作表 / e2e）"),

    # 🚨 账本路径：`backend/data/` 目录从来不存在，同一文件 104 行还正确地写着
    # 「真实账本在仓库根的 `data/`」—— 同一份文档自相矛盾，且矛盾那侧会让人以为
    # `--base` 附加模式的闸门圈错了地方。
    ("backend/tests/README.md", r"`backend/data/ledger\.db`", "旧账本路径（该目录不存在）"),

    # 🚨 已改名的测试文件：`test_*.py` 命中 `.gitignore` 的「临时测试」规则，
    # 所以文档里提这两个名字 = 指向一个**永远不会被 clone 出来**的文件。
    ("backend/tests/README.md",
     r"test_upload_chunked\.py|test_auth_guard\.py", "旧测试文件名（已改名为 *_test.py 才入库）"),

    ("README.md",
     r"\b4[24] 个?模块|\b56 路径|\b81 操作|\b57 路径|\b82 操作|\b165 项|\b651 条|\b675 项|\b726 项|\b69 条|\b183 项"
     r"|\b134 路径|\b191 操作|\b144 路径|\b207 操作",
     "旧计数"),

    ("docs/架构/前端架构.md", r"2[24] 个可变全局|754 行|350 行", "旧计数"),

    # ---- 2026-10-07 动作表按域拆分 ----
    # js 模块数 76 → 86（`actions.js` 拆成 1 个汇总入口 + 10 个分片文件）。
    # 🚨 正面断言只保证「已登记的数」没漂，不保证「没人登记的东西」对 ——
    # 所以淘汰掉的旧值必须一并登记，否则文档可以静默停在 76 上没人管。
    ("README.md", r"76 (?:个 )?js|js 模块数.*76", "旧 js 模块数 76"),
    ("frontend/README.md", r"76 (?:个 )?js|js 模块数.*76", "旧 js 模块数 76"),
    ("docs/README.md", r"76 (?:个 )?js|js 模块数.*76", "旧 js 模块数 76"),
    ("docs/架构/前端架构.md", r"76 (?:个 )?js|js 模块数.*76", "旧 js 模块数 76"),
    ("docs/架构/前后端架构图.html", r"76 (?:个 )?js|js 模块数.*76", "旧 js 模块数 76"),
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
    ("frontend/README.md", r"69 个动作|\*\*7 个设置标签\*\*", "旧动作表 69 / 旧设置标签数 7（2026-10-31 加科目管理标签后 7 不再合法）"),
    ("docs/架构/前端架构.md", r"= 44|\+ 7 个设置标签", "旧模块数 44 / 旧设置标签数 7（2026-10-31 加科目管理标签后 7 不再合法）"),
    ("docs/架构/后端架构.md", r"声明（现 10 个|声明（现 7 个", "旧设置标签数 10 / 7（2026-10-31 加科目管理标签后 7 不再合法）"),
    ("docs/README.md", r"\*\*现 7 个\*\*", "旧设置标签数 7（2026-10-31 加科目管理标签后 7 不再合法）"),
    ("README.md", r"设置页 \*\*7 个标签\*\*", "旧设置标签数 7（2026-10-31 加科目管理标签后 7 不再合法）"),
    ("docs/架构/前后端架构图.html", r"设置页 7 个标签|7 个设置标签中的", "旧设置标签数 7（2026-10-31 加科目管理标签后 7 不再合法）"),
    ("docs/核心/PWA 与离线策略.md", r"44 个模块|11 个视图|57 条|82 个",
     "旧模块数 44 / 旧视图数 11 / 旧接口计数 57-82"),
    ("backend/tests/README.md", r"57/82", "旧接口计数 57/82"),
    # ⚠️ 这段注释曾经写「容器数 8 是当前真值、不禁」，**那句是错的**：
    # 「22 + 8」当年里的 8 是**虚增**出来的（`NON_FUNDING_ASSET_TYPES` 漏排除，见
    # `truth_store_containers()`），当时真值是 **7**。旧注释比旧数字更危险 ——
    # 它会让后来的人**照着注释把 8 当正确的写回去**，而脚本当时已经不查这一句了。
    # ⚠️ 2026-10-14：真值已**走到 8**（`STAT_FILTER` 退役 + 新增两个折叠态对象，
    # 见 `truth_store_containers()` 的说明）⇒ 「8 个可变容器」不再是旧值，
    # 这一条只剩 `22 个可变全局` 还过时。**别再把 8 加回禁令**：
    # 那是当年 7 时代的事实，现在的 8 是对的，禁它等于禁止写当前真值。
    ("frontend/js/core/store.js", r"22 个可变全局",
     "旧 store 可变全局数 22"),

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
    # ⚠️ 数字前必须加 `\b`：否则 `58 路径` 会被 `158 路径`（**当前真值**）命中 ——
    # 这条「旧值残留」检查于是对着刚更新过的正确数字报红，而修法看起来像「把 158 改回 157」。
    ("README.md", r"\b58 路径|\b83 操作|\b103 路径|\b144 操作|\b117 路径|\b159 操作|\b170 路径|\b248 操作|75 个模块|96 条|109 条",
     "旧接口面 / js 模块数 / 动作表条数"),
    ("frontend/README.md", r"51 个模块|75 个模块|73 个动作|96 个动作|109 个动作|10 个主菜单",
     "旧 js 模块数 / 动作表条数 / 主菜单数"),
    ("docs/README.md", r"51 个模块|75 个模块|207 项断言|183 项断言",
     "旧 js 模块数 / e2e 断言数"),
    ("docs/架构/前端架构.md",
     r"51 个模块|75 个模块|73 条动作|96 条动作|109 条动作|207 项断言|183 项断言|9 个一级视图",
     "旧 js 模块数 / 动作表 / e2e 断言数 / 视图数"),
    ("docs/架构/后端架构.md",
     r"\b58 路径|\b83 操作|\b103 路径|\b144 操作|10 个一级菜单|39 路径",
     "旧接口面 / 一级菜单数"),
    ("docs/核心/PWA 与离线策略.md",
     r"75 个模块|51 个模块|14 个视图|10 个视图|11 个视图",
     "旧 js 模块数 / 视图数"),
    ("docs/架构/模块化架构.md",
     r"五个可关停模块|18 个路由模块",
     "旧可关停模块数（现 9 个）/ 路由模块数（现 26 个）"),
    ("docs/核心/核心账务系统.md",
     r"81 路径|114 操作|89 路径|125 操作|103 路径|144 操作|115 路径|157 操作|117 路径|159 操作|118 路径|160 操作|13 个仓储|15 个一级菜单",
     "旧接口面 / 仓储数"),
    ("docs/模块/README.md",
     r"89 路径|125 操作|81 路径|114 操作|115 路径|157 操作|117 路径|159 操作|118 路径|160 操作|五模块合计|五个可关停模块",
     "旧接口面 / 可关停模块数"),
    ("docs/模块/投资模块.md",
     r"81 路径|114 操作|115 路径|157 操作|117 路径|159 操作|118 路径|160 操作|四模块全开",
     "旧接口面 / 全开态模块数"),
    # 2026-10-06 补：`待办提醒模块.md` 原先没有正/反断言，它那句「全站 N 路径」是
    # 唯一还在写 115/157 的地方 ⇒ 接口面从 115/157 涨到 117/159 时没人发现。
    # 教训同「文档当时照抄同一份清单，所以两边一致也没发现它」。
    ("docs/模块/待办提醒模块.md", r"115 路径|157 操作|117 路径|159 操作|118 路径|160 操作",
     "旧接口面"),
    ("backend/app/db/README.md", r"19 张表|14 张表|20 张业务表", "旧表数"),
    ("backend/app/repositories/README.md", r"17 个具体仓储|13 个具体仓储|18 个具体仓储",
     "旧仓储数"),
    ("backend/app/routers/README.md",
     r"接口总览（路径 (?:58|103|89|81|117|144|170) 条|/ 操作 (?:83|144|125|114|159|207|248) 个）"
     r"|实测 144 / 207|实测 170 / 248",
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

    # ------------------------------------------------------------------
    # `docs/架构/前后端架构图.html`（2026-10-05 随 CHECKS 一并加回）。
    # 它把同一批数字抄在 7 个区段里：正面断言逐个钉住「当前值」，这里再按**事实**禁一遍
    # 「旧值回流」—— 只靠正面断言，没被钉到的那个抄写点仍会把旧值带回来。
    #
    # ⚠️ 这里**故意不含** `350 行`：架构图正文有一句「以前是**约 350 行**的 if 判断链」，
    # 那是**描述历史设计**的散文（讲重构前那个 if 链有多长），不是「当前的计数」。
    # 旧版 FORBIDDEN 曾把它一并禁掉 —— 直接加回会把一句正确的历史描述判红。
    # 教训：**按事实禁，也要逐个确认这个数字在当前文案里真的只当「当前值」用。**
    # ------------------------------------------------------------------
    ("docs/架构/前后端架构图.html",
     r"\b56 接口路径|\b56 路径|\b81 操作|\b57 接口路径|\b57 路径|\b82 操作"
     r"|\b103 路径|\b144 操作|\b89 路径|\b125 操作|\b58 路径|\b83 操作|\b81 路径|\b114 操作"
     r"|\b117 接口路径|\b117 路径|\b159 操作|\b118 接口路径|\b118 路径|\b160 操作"
     r"|\b134 接口路径|\b191 操作|\b144 路径|\b207 操作"
     r"|\b170 接口路径|\b170 路径|\b248 操作",
     "旧接口面"),
    ("docs/架构/前后端架构图.html", r"124 行", "旧 app.js 行数 124"),
    # 2026-10-25 第十二轮：AI 形象按需加载 —— initAiAssistant() 变 async 并在建悬浮球前
    # await 形象代码（`await initAiAssistant()` 一处 + 三行注释）⇒ app.js 383 → 386。
    ("README.md", r"入口（383 行）", "旧 app.js 行数 383（根 README）"),
    ("docs/架构/前后端架构图.html",
     r"仅 <span class=\"num\">383</span> 行|入口只剩 383 行|顶栏交互（383 行）|· 入口 · 383 行|入口 383 行",
     "旧 app.js 行数 383（架构图四处抄写点）"),
    ("docs/架构/前后端架构图.html", r"126 项|207 项断言|183 项断言", "旧 e2e 断言数 126 / 207 / 183"),
    ("docs/架构/前后端架构图.html", r"6[45] 条|72 条|69 条|96 条|109 条", "旧动作表条数 64 / 65 / 72 / 69 / 96 / 109"),
    ("docs/架构/前后端架构图.html", r"\b4575\b|22 个(?:可变)?全局",
     "旧 legacy 行数 4575 / store 可变全局数 22"),
    ("docs/架构/前后端架构图.html",
     r"5 个功能模块|4 个功能模块|五个可关停|四个可关停|5 个可关停|4 个可关停|51 个模块|75 个模块",
     "旧功能模块数 / 可关停模块数 / js 模块数"),
    ("docs/架构/前后端架构图.html", r"19 张表|14 张表", "旧数据表数"),

    # 2026-10-08：电子衣柜模块落地时，全库又扫出这批「上一轮漏改」的旧值。
    # 它们当时都在脚本视线之外（既无正面断言、也无禁令），所以能静默停留很久 ——
    # 这正是「半同步状态比全错更坏」：同一事实抄进 5~8 个文件，改一处不够。
    ("backend/tests/README.md", r"动作表 108|表 24|仓储 20|OpenAPI 124/171",
     "旧动作表 108 / 旧表数 24 / 旧仓储 20 / 旧 OpenAPI 面 124/171"),
    ("backend/README.md", r"\b980 项", "旧冒烟断言数 980"),
    ("docs/架构/后端架构.md", r"\b980 项", "旧冒烟断言数 980"),
    ("docs/核心/PWA 与离线策略.md", r"\b76 个模块", "旧 js 模块数 76"),
    ("frontend/README.md", r"\b87 个模块|424 条依赖边", "旧 js 模块数 87 / 旧依赖边数 424"),
    ("docs/架构/前端架构.md", r"\b87 个模块|424 条依赖边", "旧 js 模块数 87 / 旧依赖边数 424"),
    # 2026-10-25：AI 助手形象按「一只一文件」拆分（`js/mascots/` 新增 9 个模块），
    # js 模块数 125 → 134、import 语句数 646 → 665（delta 实测，不是推算）。
    # 🚨 禁令**必须带上下文**：裸的 `125` 在别处还是两个**完全不同**的事实 ——
    #    「接口面 89 路径 / 125 操作」与 lint-imports 的「125 文件 / 467 依赖」（后端 py）。
    #    写成裸 `\b125\b` 会把它们一起判红（架构图 638 行那句已经踩过一次）。
    ("README.md", r"125 模块|125 个模块", "旧 js 模块数 125（根 README）"),
    ("frontend/README.md", r"共 125 个模块|125 个模块、\*\*646\*\*",
     "旧 js 模块数 125 / 旧 import 语句数 646（frontend）"),
    ("docs/README.md", r"（125 个模块", "旧 js 模块数 125（docs 索引）"),
    ("docs/架构/前端架构.md", r"共 125 个模块|= 125）|\*\*125\*\* 个模块|\*\*646\*\* 条",
     "旧 js 模块数 125 / 旧 import 语句数 646（前端架构）"),
    ("docs/架构/前后端架构图.html", r"125 个 JS 模块|← 125 个模块|拆成了 125 个模块",
     "旧 js 模块数 125（架构图）"),
    ("docs/架构/模块化架构.md", r"当前是\*\*七个\*\*模块|之外的六个",
     "旧模块数 7（modules-no-cross 现列 10 个）"),
    ("docs/模块/待办提醒模块.md",
     r"\b124 路径|\b171 操作|六模块合计|\b39 路径|\b55 操作|其余六个的状态变更",
     "旧接口面 124/171 / 旧六模块合计 39-55 / 旧模块数 6"),
    ("docs/模块/投资模块.md",
     r"\b124 路径|\b171 操作|六模块合计|六模块全开态|\b39 路径|\b55 操作|115 − 39",
     "旧接口面 124/171 / 旧六模块合计 39-55"),

    # 2026-10-08：电子衣柜模块落地，架构图的「模块段 / 表数 / 测试数 / 视图文件数」一并更新。
    # 🚨 上一轮只改了正面数字、**没登记禁令** —— 于是这些旧值可以静默抄回来，
    # 而正面断言只钉住「权威写法」那一处，抄写点有十几处。补上禁令才算真正闭环。
    ("docs/架构/前后端架构图.html",
     r"\b87 个模块|\b124 路径|\b21 个路由模块|\b7 个模块|\b六个可关停|\b七个模块"
     r"|\b20 张表|\b980 项|\b254 项|声明 15 项|\b9 个分片|<b>18 个</b>",
     "旧 js 模块数 87 / 旧接口路径 124 / 旧路由模块数 21 / 旧功能模块数 7 / 旧可关停数 6 / "
     "旧数据表数 20 / 旧冒烟 980 / 旧 e2e 254 / 旧 VIEWS 15 / 旧 actions 分片 9 / 旧仓储 18"),

    # ------------------------------------------------------------------
    # 2026-10-06 文档审计：本轮修掉的**过期值**登记（正面断言只钉新值，
    # 被淘汰的旧值不登记就仍会静默回流 —— 参见 PITFALLS「登记旧值比断言新值更重要」）。
    #
    # ① `Currency.rate` —— **语义与代码相反**，模型上那列早就叫 `rate_micro`
    #    （`fx.mid_rate_micro()` 与 `balances.valuation_price_map()` 都读它）。
    #    这类比计数漂移更毒：照着 `Currency.rate` 找属性的人会找不到。
    # ② `page ≥1` —— Cloudreve v4 的 `page` **从 0 起**（`Query(0, ge=0)`）。
    #    写成 ≥1 会让人以为第一页是 1 ⇒ 翻页漏掉第一页（与 2026-10-06 那次
    #    「探针脚本一直读到空数组」是同一个坑的两面）。
    # ③ e2e 的 `252 / 2` —— Cloudreve 那条断言早已修好；**2026-10-07 实跑是 `251 / 3`**，
    #    而这 3 条**当天就全部修掉了**（见下面 2026-10-07 那批），实跑 `255 / 0`。
    #    把已修好的当「既有债务」照抄 = 让它永远不被复核。
    #    ⚠️ 修之前用 `git stash` 回基线复跑过：基线跑出**逐条相同**的 251/3
    #    ⇒ 确认是真债务、不是上一轮改动带出来的回归。
    # ④ ai_panel 层 README 的 `285 行` / recurring 的 `222 行` / `money.py` 的 `84 行`
    #    —— 行数漂移。
    # ------------------------------------------------------------------
    ("backend/app/services/README.md", r"Currency\.rate\b",
     "失效字段 Currency.rate（真名 currencies.rate_micro）"),
    ("backend/app/routers/README.md", r"`page`\s*≥1",
     "旧 page 口径 ≥1（Cloudreve v4 从 0 起）"),
    ("frontend/README.md", r"252 项 / 失败 2|252 通过 \+ 2 失败",
     "旧 e2e 实测 252/2（2026-10-07 修完三条后 254/0）"),
    ("README.md", r"252 通过 / 2 失败", "旧 e2e 实测 252/2（2026-10-07 修完三条后 254/0）"),
    ("docs/模块/报表中心模块.md", r"285 行", "旧 ai_panel 层 README 行数 285（真值 288）"),
    ("docs/模块/定期交易模块.md", r"\*\*222\*\*", "旧 recurring 模块行数 222（真值 196）"),
    ("docs/核心/核心账务系统.md", r"money\.py` 全文只有 84 行",
     "旧 money.py 行数 84（真值 83）"),

    # ------------------------------------------------------------------
    # 2026-10-07 待办规则「标题模板自动生成默认值」。两条：
    # ① `forms/todo_rule.js` 189 → 252 行（+63：defaultTitle / selectedLabel /
    #    autoTitle 判定 / 事件委托 / 占位符纪律注释），文档「实测基线」的
    #    `143 + 57 + 189 = 389` 跟着改成 `143 + 57 + 252 = 452`。
    # ② **旧 placeholder 文案** —— 「如：账户 {account_name} 余额低于 {threshold}」
    #    是本轮修掉的真缺陷：它不随 condition_type 变，切到频次/时间类型仍显示
    #    这句，而频次规则根本没有 account_name 变量 ⇒ 用户照着填出来的标题是错的。
    #    这类「过期文案」比过期数字更隐蔽 —— 数字对不上会有人发现，
    #    一句读起来仍然通顺的错提示没人会去看。
    # ------------------------------------------------------------------
    ("docs/模块/待办提醒模块.md", r"143 \+ 57 \+ 189|\*\*389 行\*\*",
     "旧前端行数 143+57+189=389（真值 452）"),
    ("frontend/js/forms/todo_rule.js", r"placeholder=\"如：账户 \{account_name\}",
     "旧标题模板 placeholder（不随 condition_type 变，会引导用户填错占位符）"),

    # ------------------------------------------------------------------
    # 2026-10-07 修完 e2e 那三条失败。登记两类东西：
    #
    # ① **动作表 109 → 107 → 108 → 120**（删 `recon-diff`；补 `todo-view-att`；
    #    再拆成 10 个分片并新增电子衣柜 12 条）。
    #    与 PITFALLS「被淘汰的旧值也得登记」同一个道理 ——
    #    **107 与 108 现在都是旧值**，真值 120。
    # ② **`recon-diff` 这个动作名本身**：已连同 `views/recon.js::openFirstDiffBoard`
    #    一起删除（功能被账户卡片的「对账差异」徽标取代）。
    #    ⚠️ 禁的是**动作名**，不是「对账差异」四个字 —— 账户卡片那个徽标
    #    还要照常用这个词，按关键词一刀切会把活着的功能判红。
    # ------------------------------------------------------------------
    ("README.md", r"动作表（107 条）|动作表（108 条）", "旧动作表条目数 107 / 108（真值 120）"),
    ("frontend/README.md", r"处理函数（107 条）|处理函数（108 条）|点不到全部 107 个动作|点不到全部 108 个动作",
     "旧动作表条目数 107 / 108（真值 120）"),
    ("docs/架构/前端架构.md", r"动作表：107 条动作|动作表：108 条动作", "旧动作表条目数 107 / 108（真值 120）"),
    ("docs/架构/前后端架构图.html",
     r"动作表：data-act → 处理函数（107 条）|actions 是 107 条按钮动作表"
     r'|<span class="mod">107 条动作表</span>|由一张 107 条的表决定点它执行什么'
     r"|入口 \d+ 行 / 动作表 107 条|动作表 108 条|\b108 条按钮动作表",
     "旧动作表条目数 107 / 108（真值 120）"),
    ("frontend/js/actions/recon.js", r"recon-diff|openFirstDiffBoard",
     "已删动作 recon-diff（功能由账户卡片的差异徽标承担）"),
    ("frontend/js/views/recon.js", r"openFirstDiffBoard",
     "已删函数 openFirstDiffBoard（唯一调用方是已删的 recon-diff）"),
    ("frontend/README.md", r"未被引用：`recon-diff`",
     "旧已知债务 recon-diff 无入口（2026-10-07 已删该动作）"),

    # ------------------------------------------------------------------
    # ④ e2e 那三条**修完之后**的旧值。此前 `253/1`、`252/2`、`252/2(README)`
    # 都禁了，唯独「三条并存时的 251/3」没禁 —— 补上。
    # ⚠️ `262 项 / 失败 0` 是**当前真值**，所以禁的是它的**反面**（任何非零失败数）。
    #    写死「251」不如写个「失败 [1-9] 项」的形状：e2e 的总断言数会随用例增减，
    #    真正该禁的是「有失败」这件事本身。
    # ------------------------------------------------------------------
    ("frontend/README.md", r"通过 \d+ 项 / 失败 [1-9] 项|失败 [1-9] 项",
     "e2e 有失败项（2026-10-08 起实测 262/0 全绿）"),

    # ------------------------------------------------------------------
    # 2026-10-08：资产管理模块落地（第 9 个功能模块 / 第 8 个可关停）。
    # 与「电子衣柜」那一批同一条教训：**只改正面数字不够，被淘汰的旧值必须登记**，
    # 否则文档能静默停在旧值，而正面断言只钉「权威写法」一处（抄写点有 5~8 处）。
    #
    # 本批淘汰（括号内为当前真值）：
    #   模块 8（9）· 可关停 7（8）· 接口面 129/181（134/191）·「其余 85 路径」不变
    #   冒烟 1033（1085）· e2e 258（262）· 业务表 26（28）· 仓储 22（24）
    #   js 模块 90（93）· 动作表 120（132）· store 全局 33（34）/ setter 31（32）
    #   视图 16（17）· 核心六层 16941（17266）
    #
    # ⚠️ 逐条确认过「不是今天的真值」才不会误判：
    #   `八个可关停模块` / `其余八个模块` / `九个模块` = **当前真值**，一律不禁；
    #   `258 行`（`domain/balances.py` 约 258 行）是**无关事实**，只禁 e2e 的「258 项」形状。
    # ------------------------------------------------------------------
    ("README.md",
     r"\b129 路径|\b181 操作|1033 项|1033 断言|通过 258 项|258 项断言",
     "旧接口面 129/181 / 旧冒烟 1033 / 旧 e2e 258"),
    ("backend/README.md", r"\b129 路径|\b181 操作|1033 项", "旧接口面 129/181 / 旧冒烟 1033"),
    ("backend/app/README.md", r"七个可关停模块", "旧可关停模块数 7"),
    ("backend/tests/README.md", r"129/181|\b129 路径|\b181 操作|1033 项",
     "旧接口面 129/181 / 旧冒烟 1033"),
    ("docs/架构/后端架构.md",
     r"\b129 路径|\b181 操作|1033 项|\*\*8 个子模块|其余七个可关停",
     "旧接口面 129/181 / 旧冒烟 1033 / 旧子模块数 8 / 旧可关停数 7"),
    ("docs/架构/模块化架构.md", r"七个可关停模块的路由", "旧可关停模块数 7"),
    ("docs/核心/README.md", r"八个模块清单", "旧模块数 8"),
    ("docs/模块/README.md",
     r"\b129 路径|\b181 操作|七模块合计|7 个可关停|共 \*\*8 个\*\*功能模块|合计 (?:50|52) 个 py|八个模块的关系",
     "旧接口面 129/181 / 旧可关停数 7 / 旧模块数 8 / 旧代码量"),
    ("docs/模块/投资模块.md",
     r"\b129 路径|\b181 操作|七模块合计|七模块全开态|129 − 44|八个模块里",
     "旧接口面 129/181 / 旧模块数 8 / 旧合计口径"),
    ("docs/模块/电子衣柜模块.md",
     r"\b129 路径|\b181 操作|8 个功能模块里|八个模块的总览",
     "旧接口面 129/181 / 旧模块数 8"),
    ("docs/模块/待办提醒模块.md",
     r"\b129 路径|\b181 操作|七模块合计|7 个可关停|其余七个的状态|八个模块的总览",
     "旧接口面 129/181 / 旧可关停数 7 / 旧模块数 8"),
    ("docs/模块/折旧模块.md", r"八个模块里|七个可关停模块全开", "旧模块数 8 / 旧可关停数 7"),
    ("docs/模块/分期模块.md", r"七个可关停模块全开", "旧可关停数 7"),
    ("docs/模块/报表中心模块.md", r"七个可关停模块全开", "旧可关停数 7"),
    ("docs/模块/个人记账模块.md", r"其余七个模块", "旧模块数 8"),
    ("frontend/README.md",
     r"\b90 个模块|处理函数（120 条）|120 个动作|33 个可变全局|31 个 setter|\b16 个视图|258 项断言",
     "旧 js 模块数 90 / 旧动作表 120 / 旧 store 计数 / 旧视图数 16 / 旧 e2e 258"),
    ("docs/架构/前端架构.md",
     r"\b90 个模块|动作表：120 条动作|120 条动作|33 个可变全局|31 个 setter|\b16 个视图|258 项断言",
     "旧 js 模块数 90 / 旧动作表 120 / 旧 store 计数 / 旧视图数 16 / 旧 e2e 258"),
    ("docs/README.md", r"\b90 个模块|258 项断言", "旧 js 模块数 90 / 旧 e2e 258"),
    ("docs/核心/PWA 与离线策略.md", r"\b90 个模块|\b16 个视图", "旧 js 模块数 90 / 旧视图数 16"),
    ("docs/核心/核心账务系统.md",
     r"合计 16941 行|\*\*16941\*\*|core/\s+#\s+1481 行|db/\s+#\s+1985 行|"
     r"schemas/\s+#\s+1164 行|services/\s+#\s+8552 行|"
     r"\| `core/` \| 1481 行|\| `db/` \| 1985 行|"
     r"\| `schemas/` \| 1164 行|\| `services/` \| 8552 行|"
     r"storage_providers\.py\s+#\s+1553 行|models\.py\s+#\s+1166 行|"
     r"contracts\.py\s+#\s+996 行|config\.py\s+#\s+1002 行|"
     r"repos\.py\s+#\s+1227 行|serializers\.py\s+#\s+505 行|\b26 张业务表",
     "旧核心六层行数（资产管理模块落地前的值）"),
    ("docs/架构/前后端架构图.html",
     r"\b90 个模块|\b26 张业务表|具体仓库（22 个|22 个具体仓库",
     "旧 js 模块数 90 / 旧表数 26 / 旧仓储 22"),

    # ------------------------------------------------------------------
    # 2026-10-08 本轮（存储改名 + Alembic + 系统版本号）淘汰的值。
    # ① **顶部徽章表**是全库最隐蔽的一处抄写点：它把「模块数 / 冒烟数 / e2e 数」
    #    又抄了一遍，而 `零构建 · (\d+) 个模块` 这条正面断言**抓不到它** ——
    #    徽章写「87 模块」（少一个「个」字），架构图写「94 个模块」，
    #    正则只命中后者，于是徽章可以静默停在旧值上。
    #    禁的是**形状**（徽章那行的写法），不是某个数字。
    # ② app.js 310 → 322：入口近半年里又长了一轮，四个抄写点里有 5 处
    #    （其中 2 处不在 CHECKS 视线内），所以连**旧行数**一起禁。
    # ③ `LIGHT_COLUMNS` / `LIGHT_WIDTHS` / `sync_schema()`：随 Alembic 引入删除的
    #    手工登记表。**失效符号比过期数字更毒** —— 照着它去改代码的人会找不到。
    #    ⚠️ 只禁**「照着它做」的那类写法**（「登记到 `LIGHT_COLUMNS`」），
    #    **不禁**「它们已被删除」的历史说明 —— 那种句子是必要的，一刀切会把
    #    正确的历史记录判红（同 FORBIDDEN 里「故意不含 350 行」那段教训）。
    # ------------------------------------------------------------------
    ("README.md",
     r"后端 980 \+ 前端 254 断言|零构建 · 87 模块|app\.js\s+入口（310 行）",
     "旧徽章表计数（87 模块 / 980 冒烟 / 254 e2e）/ 旧 app.js 行数 310"),
    ("docs/架构/前后端架构图.html",
     r"仅 <span class=\"num\">310</span> 行|入口只剩 310 行|顶栏交互（310 行）|· 入口 · 310 行|入口 310 行",
     "旧 app.js 行数 310"),
    ("backend/app/db/README.md",
     r"登记(?:到|进)[^|\n]{0,30}LIGHT_(?:COLUMNS|WIDTHS|INDEXES)",
     "失效符号（Alembic 引入时删除的三张手工登记表；「已删除」的历史说明不在禁列）"),
    ("README.md", r"跑轻量迁移|建表 → 轻量迁移", "旧启动序列（建表 / 轻量迁移，Alembic 之后已无此步骤）"),
    ("docs/架构/前后端架构图.html", r"内建表 \+ 轻量迁移|门面/轻量迁移/探测", "旧启动序列（轻量迁移）"),
    ("backend/README.md", r"自动建表并补齐基础目录数据", "旧启动序列（seed 负责建表）"),
    # 「云存储」已改名为「存储」（2026-10-08）：**菜单 / 页面名**不许再写回旧名。
    # 只禁「菜单名」那几处，**描述性用法**（照片存到云端某目录）不在禁列。
    ("docs/架构/前后端架构图.html", r"一级菜单</strong>（[^<]*云存储|统计 / 云存储|改云存储 /", "旧菜单名「云存储」（已改名「存储」）"),
    ("docs/架构/后端架构.md", r"\*\*待办提醒\*\* / \*\*云存储\*\*", "旧菜单名「云存储」（已改名「存储」）"),
    ("backend/app/routers/README.md", r"前端「云存储」页", "旧菜单名「云存储」（已改名「存储」）"),
    ("README.md", r"\*\*云存储附件\*\*", "旧功能名「云存储附件」（已改名「存储与附件」）"),
    # 「可关停模块」的个数：后端架构那句曾写「五个」（AI 分析 / 电子衣柜 / 资产管理落地前）。
    ("docs/架构/后端架构.md", r"五个是\*\*可关停模块\*\*", "旧可关停模块数（现 9 个）"),

    # ------------------------------------------------------------------
    # 2026-10-10：通知设置（Bark 推送）+ 待办「到期时间」改造。
    # 这一轮动到了核心六层（新增 `services/bark.py`）、前端新增 `core/markdown.js`、
    # 动作表 +2（通知设置保存 / Bark 测试推送）、`get_singleton` +1、接口面 +1。
    # 🚨 **只更新正面断言、不登记旧值，文档就会静默停回去** —— 所以逐个登记。
    # ------------------------------------------------------------------
    ("docs/核心/核心账务系统.md",
     r"合计 17313 行|\*\*17313\*\*|\*\*17248\*\*|core/\s+#\s+1472 行|db/\s+#\s+2216 行|"
     r"schemas/\s+#\s+1328 行|services/\s+#\s+8067 行|"
     r"\| `db/` \| 2216 行|\| `schemas/` \| 1328 行|\| `services/` \| 8067 行|"
     r"models\.py\s+#\s+1491 行|contracts\.py\s+#\s+1139 行|"
     r"ledger\.py\s+#\s+2026 行|serializers\.py\s+#\s+707 行|config\.py\s+#\s+945 行",
     "旧核心六层行数（2026-10-10 通知设置 / 到期时间改造前的值）"),
    # 2026-10-13：security.py 的 bcrypt 注释纠错（+7 行）后回写的真值。
    # 旧值 19747 / 1527 / 62 已退役 —— 按纪律 #16 必须登记，否则会静默回流。
    ("docs/核心/核心账务系统.md",
     r"合计 19747 行|\*\*19747\*\*|core/\s+#\s+1527 行|security\.py\s+#\s+62 行|"
     r"\*\*合计 19747 行\*\*",
     "旧核心六层行数（2026-10-13 bcrypt 注释纠错前的值）"),

    # 📌 2026-10-21：「API Token 可回看」（加密落库 + 可读 GET）改动了单文件行数 ——
    # security.py 69 → 111（两个公开加解密函数）、models.py 1846 → 1854
    # （api_token_encrypted 列）；层合计 core/ 2035 → 2077、db/ 2578 → 2586、
    # 六层合计 23497 → 23547。旧值按纪律必须登记，否则文档会静默停回去。
    ("docs/核心/核心账务系统.md",
     r"core/\s+#\s+2035 行|\| `core/` \| 2035 行|db/\s+#\s+2578 行|\| `db/` \| 2578 行|"
     r"models\.py\s+#\s+1846 行|security\.py\s+#\s+69 行|"
     r"合计 23497 行|\*\*23497\*\*|\| 核心六层代码行数 \| \*\*23497\*\*",
     "旧核心六层行数（2026-10-21 API Token 加密落库前的值）"),
    ("docs/模块/待办提醒模块.md", r"全站 134 路径|\b191 操作", "旧接口面 134/191"),
    ("docs/模块/README.md", r"全站 134 路径|\b191 操作", "旧接口面 134/191"),
    ("docs/模块/投资模块.md", r"全站 134 路径|\b191 操作", "旧接口面 134/191"),
    ("docs/模块/电子衣柜模块.md", r"全站 134 路径|\b191 操作", "旧接口面 134/191"),
    ("docs/模块/资产管理模块.md", r"全站 134 路径|\b191 操作", "旧接口面 134/191"),
    ("README.md", r"HTTP 边界\s+→ 174 路径|路径 / 255 操作", "旧接口面 174/255（根 README）"),
    ("docs/架构/前后端架构图.html",
     r"后端 174 接口路径|后端 · 174 路径|<span class=\"num\">174</span> 个接口路径|"
     r"174 路径 / 255 操作|37 张业务表",
     "旧接口面 174/255 / 旧业务表数 37（架构图）"),
    ("docs/核心/核心账务系统.md", r"\*\*174 路径 / 255 操作\*\*|\| 数据表 \| \*\*36 张\*\*",
     "旧接口面 174/255 / 旧数据表数 36（核心账务系统）"),
    ("docs/模块/README.md", r"全站 174 路径 / 255 操作", "旧接口面 174/255（模块索引）"),
    ("docs/模块/待办提醒模块.md", r"全站 174 路径 / 255 操作", "旧接口面 174/255（待办）"),
    ("docs/模块/电子衣柜模块.md", r"全站 174 路径 / 255 操作", "旧接口面 174/255（衣柜）"),
    ("docs/模块/资产管理模块.md", r"全站 174 路径 / 255 操作", "旧接口面 174/255（资产）"),
    ("docs/模块/投资模块.md", r"全站 \*\*174 路径 / 255 操作\*\*|\*\*174 − 75 = 99\*\*",
     "旧接口面 174/255 / 旧投资面 99（投资模块）"),
    ("frontend/README.md", r"通过 511 项 / 失败 0 项", "旧 e2e 断言数 511（frontend）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，511 项断言|共 <span class=\"num\">511</span> 项断言|"
     r"前端 e2e <strong>511 项", "旧 e2e 断言数 511（架构图）"),
    ("docs/架构/前端架构.md", r"\*\*511 项断言\*\*", "旧 e2e 断言数 511（前端架构）"),
    ("docs/README.md", r"\*\*511 项断言\*\*", "旧 e2e 断言数 511（docs 索引）"),
    ("docs/核心/核心账务系统.md", r"\| 前端 e2e 断言 \| \*\*511\*\*", "旧 e2e 断言数 511（核心账务系统）"),
    ("backend/tests/README.md", r"前端 e2e \*\*511\*\*|1305 / 511）|接口 \*\*172/250\*\*",
     "旧 e2e 断言数 511 / 旧接口面 172/250（tests README）"),
    ("docs/规范/ai编码规范.md", r"e2e 断言数（当前 511）", "旧 e2e 断言数 511（编码规范）"),
    ("frontend/README.md", r"共 101 个模块|处理函数（140 条）|点不到全部 140 个动作",
     "旧 js 模块数 101 / 旧动作表 140"),
    ("docs/README.md", r"（101 个模块", "旧 js 模块数 101"),
    ("docs/架构/前端架构.md", r"共 101 个模块|wc -l` = 101|动作表：140 条动作",
     "旧 js 模块数 101 / 旧动作表 140"),
    ("backend/app/repositories/README.md", r"\*\*35 处调用\*\*|真实调用点是 \*\*35 处\*\*",
     "旧 get_singleton 调用点数 35"),
    ("backend/app/repositories/README.md",
     r"全项目 \*\*25 处调用\*\*|逐项相加 = 17 \+ 3 \+ 3 \+ 1 \+ 1 = \*\*25\*\*",
     "旧 get_singleton 调用点数 25（repositories）"),
    ("backend/app/db/README.md",
     r"命中数（37，|\*\*37 张业务表\*\*",
     "旧业务表数 37（db）"),
    ("backend/app/routers/README.md",
     r"全开态 \*\*175 / 256\*\*",
     "旧接口面 175/256（routers）"),
    ("docs/核心/核心账务系统.md",
     r"domain/\s+#\s+3576 行|repositories/\s+#\s+2450 行|"
     r"\*\*32 具体\*\*|32 个具体仓储|36 张业务表（\+ 7 张关联表）",
     "旧核心层行数 / 旧仓储数 / 旧业务表数（核心账务系统）"),
    ("README.md", r"零构建 · 101 个模块|101 个模块（core|动作表（140 条）",
     "旧 js 模块数 101 / 旧动作表 140"),
    ("docs/架构/前后端架构图.html",
     r"前端 101 个 JS 模块|140 条动作表|（140 条）|140 条的表|140 个动作|后端 · 134 路径",
     "旧 js 模块数 101 / 旧动作表 140 / 旧接口面 134"),

    # ------------------------------------------------------------------
    # 2026-10-10：分期「利息 / 利率 / 还款方式 + 实际金额」与资产「分组 / 关联 / 规则」
    # 两轮功能落地后的旧值（括号内为当前真值）。
    #
    # 这一轮的特殊之处：**旧值本身曾经是对的**。`assets` 的 5 路径 / 10 操作、
    # 6 py / 389 行在 2026-10-08 是实测值；`installment` 的 155 行同理。
    # 「已经改对」不等于「不会被抄回去」—— 照着旧文档抄一遍的人不会查 git，
    # 所以每一批淘汰值都要在这里按**事实**登记。
    # ⚠️ 禁令一律**带上下文**：`5 / 10` 在模块对照表里是 `wardrobe` 那一行（当前值），
    # 只禁 `**5 / 10**`（旧的 assets 加粗行）；`155` 在别处可能是无关数字。
    # ------------------------------------------------------------------
    ("docs/模块/README.md",
     r"\b146 路径|\b209 操作|合计 56 个 py|6710 行|9 py / 1124 行|"
     r"4 py / 155 行|6 py / 389 行|\| assets \| 5 \| 10 \|"
     r"\*\*49\*\*",
     "旧模块代码量 / 旧接口面 146-209 / 旧的「assets 不读流水」口径（\*\*75\*\* 已于 2026-10-21 成为合法值：十二模块合计，故从禁令摘除）"),
    ("docs/模块/资产管理模块.md",
     r"6 个 py / 389 行|\*\*877\*\*|\*\*12 路径 / 21 操作\*\*|\*\*5 / 10\*\*|"
     r"\*\*6\*\* \| \*\*389\*\*|路由文件 \| 286 行|代码行数 \| \*\*8\*\*|"
     r"assets\.js 资产管理 20|每一条路径都不读写任何账务表|不读写任何账本表|"
     r"views/assets\.js` \| 370|views/assets-admin\.js` \| 180|"
     r"views/asset-detail\.js` \| 542|ui/gallery\.js` \| 789|"
     r"README\.md\s+#\s+77 行|`app/routers/assets\.py`（136 行）|"
     r"（\*\*不在模块内\*\*，341 行）|全站 149 路径 / 214 操作",
     "旧 assets 代码量 / 旧接口面 / 旧前端行数 / 被推翻的「完全不碰账本」口径"),
    ("docs/模块/分期模块.md",
     r"4 个 py / 155 行|# 137 行|137 行 · 三个专属写操作|"
     r"代码行数 \| \*\*155\*\*|只有 155 行|为什么只有 155 行|"
     r"\| `services/plans\.py` \| 137|views/installments\.js` \| 82|forms/installment\.js` \| 85",
     "旧 installment 代码量 / 旧前端行数"),
    ("backend/app/routers/README.md",
     r"接口总览（路径 146 条|/ 操作 209 个）|实测 146 / 209",
     "旧接口面 146 / 209"),
    ("backend/tests/README.md", r"\b1159 项|\b1190 项|\b1174 项", "旧后端冒烟断言数 1159 / 1190"),
    ("frontend/README.md",
     r"通过 304 项|共 102 个模块|处理函数（142 条）|全部 142 个动作|"
     r"assets\.js         资产管理 20|实测 34 个可变全局",
     "旧前端计数（js 模块 102 / 动作表 142 / e2e 304）"),
    ("docs/README.md", r"（102 个模块|\*\*304 项断言\*\*", "旧前端 js 模块数 102 / 旧 e2e 304"),
    ("docs/架构/前端架构.md",
     r"共 102 个模块|wc -l` = 102|动作表：142 条动作|资产管理 18 条|"
     r"\*\*304 项断言\*\*|"
     r"\*\*455\*\* 条静态|481 条静态|逆分层 \*\*1\*\*",
     "旧前端计数 + 已收口的「逆分层 1」（2026-10-11 起 逆分层 0 / 570 条语句为真值，"
     "「逆分层 0」不再是旧值 —— 它曾在 1 处真值时被误禁，教训见内存 #7）"),
    ("docs/架构/前后端架构图.html",
     r"前端 102 个 JS 模块|后端 146 接口路径|<span class=\"num\">145</span>|"
     r"<span class=\"num\">208</span>|146 路径 / 209 操作|后端 · 146 路径|"
     r"（142 条）|142 条动作表|142 条的表|142 个动作|142 条按钮动作表|"
     r"<span class=\"num\">304</span>|无头浏览器，304 项断言|"
     r"后端冒烟 <strong>1159 项|前端 e2e <strong>304 项",
     "旧前端 / 接口面 / 测试数（架构图抄写点最多，逐处禁）"),
    ("README.md",
     r"零构建 · 102 个模块|零构建 · 100 模块|动作表（142 条）|"
     r"HTTP 边界\s+→ 146 路径|路径 / 209 操作|后端 1159|前端 304 断言|"
     r"1085 断言|通过 1085 项|通过 262 项|262 项\)|= \*\*1085\*\*|= \*\*1017\*\*|= \*\*1174\*\*|"
     r"无头浏览器，262 项",
     "旧接口面 / 旧前端与测试计数（根 README）"),
    ("docs/核心/核心账务系统.md",
     r"合计 17506 行|合计 18023 行|\*\*17506\*\*|\*\*18023\*\*|"
     r"domain/\s+#\s+2531 行|domain/plans\.py\s+#\s+339 行|"
     r"services/\s+#\s+8454 行|services/plans\.py\s+#\s+654 行|"
     r"state\.py\s+#\s+247 行|\| `domain/` \| 2531 行|\| `services/` \| 8454 行|"
     r"后端冒烟断言 \| \*\*1190\*\*",
     "旧核心六层行数 / 旧测试数"),

    # ------------------------------------------------------------------
    # 2026-10-10 晚：电子衣柜**相册化重构**（旧「衣物实体 + 季节标签」模型退役，
    # 槽位四分 + 类型目录 + 季节字段 + 搭配三件套）。旧值一律按事实禁掉 ——
    # 这批旧值（5/10 接口、6 py/385 行、3 张表、12 条动作、1204 断言、153/221 接口面）
    # 在重构前**全部是实测真值**，被抄回去的风险极高。
    # ⚠️ `tagId` / `tags` / `WardrobeTag` 这些词在**账本交易**语境下仍是真值，
    # 禁令一律**钉在衣柜自己的文档文件里**，不做全库禁。
    # ------------------------------------------------------------------
    ("docs/模块/电子衣柜模块.md",
     r"\*\*5 路径 / 10 操作\*\*|\*\*5 / 10\*\*|6 个 py / 385 行|\*\*385\*\*|"
     r"wardrobe_tags|wardrobe_item_tags|WardrobeTag|季节标签|秋装 / 冬装 / 夏装|"
     r"夏装 / 秋装 / 冬装|入手价|price_minor|priceMinor|totalValueMinor|"
     r"clothes` 衣服|`pants` 裤子|衣服 / 裤子 / 鞋子|"
     r"\| `frontend/js/views/wardrobe\.js` \| 326|\| `frontend/js/forms/wardrobe\.js` \| 271|"
     r"\| `frontend/js/actions/wardrobe\.js` \| 78|326 \+ 271 \+ 78|"
     r"ensure_default_tags|DEFAULT_TAGS|双标签页|衣服 / 裤子 / 鞋子 归档",
     "旧衣柜模型（衣物+季节标签）/ 旧代码量 / 旧接口面 / 旧金额字段"),
    ("backend/app/modules/wardrobe/README.md",
     r"wardrobe_tags|wardrobe_item_tags|WardrobeTag|季节标签|price_minor|入手价|"
     r"tag_counts|detach_tag|6 个 py / 385 行",
     "旧衣柜模型 / 旧代码量"),
    ("backend/app/routers/README.md",
     r"衣物 5 条 \+ 季节标签 5 条|\*\*5 条路径 / 10 个操作\*\*` \| `/api/wardrobe`|"
     r"\| 电子衣柜（5 条 / 10 个） \| 129 / 181 \|",
     "旧 wardrobe 接口面（文件行 / 关停表行）"),
    ("backend/app/db/README.md",
     r"wardrobe_tags \| `WardrobeTag`|wardrobe_item_tags \| `Table`|"
     r"\*\*32 张业务表\*\*|\*\*28 个具体仓储\*\*",
     "旧衣柜表清单 / 旧表数 / 旧仓储数"),
    ("backend/app/repositories/README.md",
     r"WardrobeTagRepository|tag_counts\(\)|detach_tag\(|\*\*28 个具体仓储\*\*",
     "旧衣柜仓储清单 / 旧仓储数"),
    ("backend/app/schemas/README.md",
     r"WardrobeCategory|WardrobeTagIn|WardrobeTagPatch|`tagIds`（\*\*衣柜标签\*\*",
     "旧衣柜契约（类别枚举 / 标签契约）"),
    ("docs/模块/README.md",
     r"\| `wardrobe` \| 电子衣柜 \| 可关停 \| 6 py / 385 行|合计 67 个 py / 8839 行|"
     r"\| wardrobe \| 5 \| 10 \||\*\*59\*\* \| \*\*91\*\*",
     "旧 wardrobe 代码量 / 旧合计"),
    ("backend/tests/README.md",
     r"通过 1204 项|衣物 / 季节标签，与账本完全脱钩",
     "旧冒烟断言数 / 旧 §19b 标题"),
    ("docs/架构/前后端架构图.html",
     r"后端 153 接口路径|153 路径 / 221 操作|（154 条）|154 条动作表|154 条按钮动作表|"
     r"wardrobe 12 · assets 12|wardrobe_tags</code> / <code>wardrobe_items|"
     r"秋装 / 冬装 / 夏装的<strong>季节标签</strong>|入手价只记录不生成流水|"
     r"数据表 32 张业务",
     "旧接口面 / 旧动作表 / 旧衣柜模型 / 旧表数（架构图）"),
    ("docs/架构/前端架构.md",
     r"动作表：154 条动作|电子衣柜 12 条|电子衣柜表单（衣物 \+ 季节标签）",
     "旧动作表 / 旧 wardrobe 分片条数 / 旧表单描述"),
    ("frontend/README.md",
     r"处理函数（154 条）|wardrobe\.js       电子衣柜 12|全部 154 个动作",
     "旧动作表总数 / 旧 wardrobe 分片条数"),
    ("README.md",
     r"153 路径 / 221 操作|后端 1204|（154 条）|通过 1204 项|= \*\*1204\*\*|1204 断言",
     "旧接口面 / 旧冒烟 / 旧动作表（根 README）"),    ("docs/核心/核心账务系统.md",
     r"合计 18949 行|\*\*18949\*\*|db/\s+#\s+2392 行|models\.py\s+#\s+1667 行|"
     r"repos\.py\s+#\s+1742 行|contracts\.py\s+#\s+1295 行|"
     r"serializers\.py\s+#\s+783 行|repositories/\s+#\s+1946 行|"
     r"schemas/\s+#\s+1499 行|services/\s+#\s+8777 行|"
     r"31 张业务表|27 个具体仓储|72 个契约类|"
     r"后端冒烟断言 \| \*\*1204\*\*",
     "旧核心六层行数 / 旧表与仓储数 / 旧契约类数 / 旧冒烟数"),

    # ------------------------------------------------------------------
    # 2026-10-11 凌晨：搭配支持**可选配饰**（0~N，`wardrobe_outfit_accessories`
    # 关联表，迁移 0015），搭配页改纵向拼装 + 配饰右列。旧值禁令 ——
    # ⚠️ `1216` 在根 README 里是「附加模式」的**现值**（1232 − 16），不能全库禁；
    #    只禁「它作为自起总数」的精确形状。
    # ------------------------------------------------------------------
    ("docs/模块/电子衣柜模块.md",
     r"7 个 py / 595 行|outfits\.py\s+#\s+109 行|99 / 109 行|"
     r"\| `frontend/js/views/wardrobe\.js` \| 433 \||\| `frontend/js/forms/wardrobe\.js` \| 339 \|"
     r"|数据表 \| \*\*4 张\*\*|仓储专属方法 \| \*\*7\*\*|搭配：`by_ids`。",
     "配饰重构前旧值（模块代码量 / 表数 / 仓储方法）"),
    ("backend/app/modules/wardrobe/README.md",
     r"7 个 py / 595 行|outfits\.py\s+#\s+109 行",
     "配饰重构前旧代码量"),
    ("backend/tests/README.md",
     r"通过 1216 项|通过 1232 项",
     "旧冒烟自起总数（现为 1305）"),
    ("docs/核心/核心账务系统.md",
     r"合计 19117 行|db/\s+#\s+2426 行|models\.py\s+#\s+1701 行|"
     r"repos\.py\s+#\s+1821 行|contracts\.py\s+#\s+1314 行|"
     r"serializers\.py\s+#\s+813 行|repositories/\s+#\s+2025 行|"
     r"schemas/\s+#\s+1524 行|services/\s+#\s+8807 行|"
     r"\+ 5 张关联表 ⇒ `Base\.metadata` 共 33|后端冒烟断言 \| \*\*1216\*\*"
     r"|后端冒烟断言 \| \*\*1232\*\*|合计 19218 行|db/\s+#\s+2454 行"
     r"|models\.py\s+#\s+1729 行|contracts\.py\s+#\s+1321 行"
     r"|schemas/\s+#\s+1531 行|services/\s+#\s+8819 行|serializers\.py\s+#\s+825 行",
     "配饰重构前旧核心六层行数 / 旧表口径 / 旧冒烟数"),
    ("README.md",
     r"后端 1216 \+ 前端 312|（1216 断言）|通过 1216 项|默认自起 = \*\*1216\*\*|= \*\*1200\*\*"
     r"|后端 1232 \+ 前端 312|（1232 断言）|通过 1232 项|默认自起 = \*\*1232\*\*|= \*\*1216\*\*"
     # 📌 2026-10-19「往来转账」上线（smoke 新增 §21，33 条断言）：1237 → 1270。
     r"|后端 1237 \+ 前端 347|（1237 断言）|通过 1237 项|默认自起 = \*\*1237\*\*"
     # 📌 2026-10-19 晚「负债管理页」上线（smoke 新增 §22、e2e 菜单 +1 与视图循环 +4）：
     #   e2e 348 → 352、smoke 1270 → 1296。
     r"|后端 1270 \+ 前端 348|（1270 断言）|通过 1270 项|默认自起 = \*\*1270\*\*",
     "旧冒烟自起总数 / 旧附加模式数（根 README；现为 1305）"),
    ("docs/模块/README.md",
     r"7 py / 595 行|合计 68 个 py / 9049 行",
     "配饰重构前旧 wardrobe 代码量 / 旧合计"),
    ("docs/架构/前后端架构图.html",
     r"数据表 33 张业务 \+ 5 张关联|共 31 张业务表|搭配 = 上衣\+下衣\+鞋子",
     "配饰重构前旧表口径 / 旧搭配描述（架构图）"),

    # ------------------------------------------------------------------
    # 2026-10-11：电子衣柜**照片统一规格**（「相册」更名「衣橱」、类型管理迁入
    # 衣柜专属设置页、缩略图缩小、上传自动抠图 + 统一尺寸，迁移 0017）。
    # 旧值（155/226 接口面、wardrobe 7/15、动作表 158、wardrobe.js 分片 16、
    # get_singleton 37、旧六层行数、全站 147/210）在本次改动前**全部是实测真值**。
    # ⚠️ `155` 单独出现可能是无关数字（分期 plans.py 曾 155 行），禁令一律带上下文。
    # ------------------------------------------------------------------
    ("backend/app/routers/README.md",
     r"接口总览（路径 155 条|/ 操作 226 个）|最近复核：2026-10-10，实测 155 / 226",
     "旧接口面 155 / 226（routers）"),
    ("README.md",
     r"→ 155 路径 / 226 操作",
     "旧接口面 155/226（根 README）"),
    # 📌 2026-10-31：动作表 161 → **158**（删 `add-instrument` / `del-cur` /
    # `manage-currencies` 三条，随「标的与汇率管理」卡片退役）。**158 于是变回真值**，
    # 上面这批「旧动作表 158」禁令必须摘掉，否则新文档会被自己的守卫判红。
    ("frontend/README.md",
     r"wardrobe\.js\s+电子衣柜 16",
     "旧 wardrobe 分片 16（frontend）"),
    ("docs/架构/前后端架构图.html",
     r"后端 155 接口路径|155 路径 / 226 操作|"
     r"<span class=\"num\">155</span> 个接口路径|<span class=\"num\">226</span> 个操作",
     "旧接口面 155/226（架构图）"),
    ("docs/评估/后端引入全局缓存机制可行性分析.md",
     r"全项目 \*\*37 处调用\*\*",
     "旧 get_singleton 调用点 37（缓存评估）"),
    ("backend/app/repositories/README.md",
     r"真实调用点是 \*\*37 处\*\*",
     "旧 get_singleton 调用点 37（repositories）"),
    ("docs/核心/核心账务系统.md",
     r"合计 19227 行|db/\s+#\s+2458 行|models\.py\s+#\s+1733 行|"
     r"schemas/\s+#\s+1534 行|contracts\.py\s+#\s+1324 行|"
     r"__init__\.py\s+#\s+210 行|78 个契约类",
     "旧核心六层行数 / 旧契约类数（核心账务系统）"),
    ("docs/模块/README.md",
     r"全站 147 路径 / 210 操作|\| wardrobe \| 7 \| 15 \||\*\*61\*\* \| \*\*96\*\*|7 py / 649 行",
     "旧全站接口面 147/210 / 旧 wardrobe 7/15 / 旧八模块合计 / 旧 wardrobe 代码量（模块 README）"),
    ("docs/模块/电子衣柜模块.md",
     r"\*\*7 路径 / 15 操作\*\*|7 个 py / 649 行|全站 155 路径 / 226 操作|"
     r"wardrobe 7 路径 / 15 操作|195 行 \| 核心 `app/routers/wardrobe\.py`|"
     r"\| `frontend/js/views/wardrobe\.js` \| 509 \||\| `frontend/js/forms/wardrobe\.js` \| 480 \|"
     r"|\| `frontend/js/actions/wardrobe\.js` \| 88 \|",
     "旧接口面 / 旧代码量 / 旧路由与前端行数（衣柜模块文档）"),
    ("backend/app/modules/wardrobe/README.md",
     r"7 个 py / 649 行|195 行，7 路径 / 15 操作",
     "旧代码量 / 旧接口面（衣柜层内 README）"),
    # 🚨 2026-10-13 补：上面那一整套禁令**只盯着 docs/ 侧**，`routers/README.md` 自己
    # 反而没人管 —— 于是它同时挂着两个错值还全绿过：assets「5 条路径 / 10 个操作」
    # （实测 15 / 26，整整五族端点没写）与 wardrobe「7 条路径 / 15 个操作」（实测 9 / 18，
    # 漏了 2026-10-11 加的 settings 2 条 + normalize 1 条 + 聚合快照 1 个）。
    # **同一份文档里开头路由表写 9/18、章节正文写 7/15，自相矛盾也没人发现。**
    # 注意 `FORBIDDEN` 是 (文件, 正则) 逐条读单个文件，所以每处旧值必须按它所在文件分开登记。
    #
    # ⚠️ 但 `5 条路径 / 10 个操作` **只在「接口演进史」那几行里是合法的**：
    # routers/README.md 开头有一段倒叙「129/181 → 141/202 是资产管理模块，
    # assets.py 的 5 条路径 / 10 个操作」—— 那描述的是 2026-10-10 当时的真实状态，
    # 不是当前口径断言，禁掉它会把正确的史料判红（项目踩过：曾把真值当旧值禁掉）。
    # ⇒ 这里只禁**当前口径**那几处（章节抬头与开头路由表），历史段落放行。
    # 判据：文档里同一个数字有两种角色时，只有「声称现在是这样」的那种才该禁。
    ("backend/app/routers/README.md",
     r"### assets · 资产管理（可关停）\n\n> 5 条路径 / 10 个操作|"
     r"assets（\*\*资产管理模块\*\*：家当 5 条 \+ 分类 5 条|"
     r"三类衣物（`clothes`|`wardrobe_tags`",
     "旧接口面拆分 / 旧衣柜相册化前模型（routers README）"),
    ("backend/app/services/README.md",
     r"`wardrobe_tag_out`",
     "旧序列化函数名 wardrobe_tag_out（应为 wardrobe_type_out）"),
    ("docs/架构/前后端架构图.html",
     r"<code>wardrobe_tags</code> 是与流水完全无关的两张表|items 衣物 / tags 季节标签",
     "旧衣柜相册化前模型（架构图 HTML）"),

    # ------------------------------------------------------------------
    # 2026-10-13：图片缓存方案 **P2 —— Service Worker 附件图豁免**
    # （`sw.js` 一条缓存优先分支 + 独立 `ledgerark-images-*` 命名空间 + 登出清空）。
    #
    # 这一轮**同一次**扫出来三批旧值，全都在这条禁令里：
    #   ① e2e 断言数 312 → **318**（新增 2 条源码静态断言 + 4 条离线附件图断言）。
    #      它在 8 个文件里各抄了一遍 —— 正是「改一处不够」的典型。
    #   ② PWA 文档里关于 Service Worker 的旧说法：「三条分支 / 三类请求」
    #      （现为四条）、「附件**也不进 SW**」（现在是唯一进 SW 的 /api 路径）、
    #      以及 `ledgerark-shell-v1` 这个**早已过期的缓存名**（现为 `-shell-${VERSION}`）。
    #   ③ 「视图全静态引入 / 一次在线就等于全量预热 / Chart.js 经 CDN 引入」——
    #      这两条在 `3f3d8b1 perf(frontend): 首屏瘦身`（视图改懒加载 + CDN 本地化）
    #      之后**就已经是假的**，而那一次提交没同步任何文档，于是漂了很久。
    #      P2 改的正是同一节（§三）的缓存策略，原地留着它们会让新写的内容自相矛盾。
    # ⚠️ 禁令一律带上下文：「312」单独出现到处都是（CSS 色值、Cloudreve 文档里的 hash），
    #    绝不会单独禁一个裸数字。
    # ------------------------------------------------------------------
    ("frontend/README.md", r"通过 312 项|全量静态引入|前端没有动态|CDN 引入",
     "旧 e2e 断言数 312 / 旧视图加载与 CDN 说法（frontend）"),
    ("docs/README.md", r"312 项断言", "旧 e2e 断言数 312（docs 索引）"),
    ("docs/架构/前端架构.md", r"312 项断言|一百来行|经 CDN 引入|视图模块\*\*现在在首屏一次加载完",
     "旧 e2e 断言数 312 / 旧行数 / 旧 CDN 与视图加载说法"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*312\*\*", "旧 e2e 断言数 312（实测表）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，312 项断言|>312</span>|前端 e2e <strong>312 项",
     "旧 e2e 断言数 312（架构图三处抄写点）"),
    ("docs/评估/前端引入Vue可行性分析.md", r"312 项|2,630 行",
     "旧 e2e 断言数 312 / 旧 e2e 行数"),
    ("README.md", r"前端 312 断言|通过 312 项|（无头浏览器，312 项）",
     "旧 e2e 断言数 312（根 README 三处抄写点）"),
    # 📌 2026-10-21：API Token「查看 / 复制」新增 9 条前端断言 ⇒ e2e 441 → 450。
    # 同时顺手纠正一处**从未被断言过的历史漂移**：bad3c16 把 443 改成 441 时
    # 漏改了根 README 的三处，那三行一直挂着 443；根 README 的 e2e 抄写点此前
    # **不在任何 CHECKS 里**（前端 e2e 断言数只钉 frontend/README、docs 索引、
    # 前端架构、架构图、实测表），所以这一漂移能静默存活。这里把两个旧值一起登记，
    # 顺带补上根 README 这条禁令 —— 数字再回流即变红。
    ("README.md", r"前端 441 断言|通过 441 项|（无头浏览器，441 项）|"
                  r"前端 443 断言|通过 443 项|（无头浏览器，443 项）",
     "旧 e2e 断言数 441 / 443（根 README 抄写点）"),
    ("backend/tests/README.md", r"前端 e2e \*\*441\*\*|前端 e2e \*\*443\*\*|断言数 1305 / 441|断言数 1305 / 443|"
                  r"前端 441|前端 443",
     "旧 e2e 断言数 441 / 443（后端测试 README）"),
    ("docs/架构/新增模块清单.md", r"e2e（441）|e2e（443）", "旧 e2e 断言数 441 / 443（新增模块清单）"),
    ("docs/模块/企业记账模块.md", r"前端 e2e \*\*441\*\*|前端 e2e \*\*443\*\*", "旧 e2e 断言数 441 / 443（企业记账模块）"),
    # 📌 2026-10-24：AI 弹窗不再刷新自动弹出 + AI 回复 Markdown 渲染。
    #   §8 / §8b 的「自动打开」断言改成「不自动弹出 + 点悬浮球打开」，
    #   净增 3 条断言 ⇒ e2e 450 → 453。登记旧值 450 防回流。
    # 📌 2026-10-24：MCP 页面删除「接入配置」段 + 删协议兼容口径断言
    #   ⇒ e2e 453 → 452。登记旧值 453 防回流。
    # 📌 2026-10-24：设置 · 外观「左侧菜单」按账本类型过滤（个人账本不再列
    #   「财务报表 / 收入分摊」，企业账本不再列「负债管理 / 电子衣柜」），
    #   补 3 条 e2e 断言（与侧栏同口径）⇒ e2e 452 → 455。登记旧值 452 防回流。
    ("README.md", r"前端 450 断言|通过 450 项|（无头浏览器，450 项）",
     "旧 e2e 断言数 450（根 README 抄写点）"),
    ("frontend/README.md", r"通过 450 项", "旧 e2e 断言数 450（frontend README）"),
    ("docs/README.md", r"\*\*450 项断言\*\*", "旧 e2e 断言数 450（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*450 项断言\*\*", "旧 e2e 断言数 450（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，450 项断言|>450</span>|前端 e2e <strong>450 项",
     "旧 e2e 断言数 450（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*450\*\*", "旧 e2e 断言数 450（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*450\*\*|断言数 1305 / 450", "旧 e2e 断言数 450（后端测试 README）"),
    ("README.md", r"前端 453 断言|通过 453 项|（无头浏览器，453 项）",
     "旧 e2e 断言数 453（根 README 抄写点）"),
    ("frontend/README.md", r"通过 453 项", "旧 e2e 断言数 453（frontend README）"),
    ("docs/README.md", r"\*\*453 项断言\*\*", "旧 e2e 断言数 453（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*453 项断言\*\*", "旧 e2e 断言数 453（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，453 项断言|>453</span>|前端 e2e <strong>453 项",
     "旧 e2e 断言数 453（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*453\*\*", "旧 e2e 断言数 453（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*453\*\*|断言数 1305 / 453", "旧 e2e 断言数 453（后端测试 README）"),
    ("README.md", r"前端 452 断言|通过 452 项|（无头浏览器，452 项）",
     "旧 e2e 断言数 452（根 README 抄写点）"),
    ("frontend/README.md", r"通过 452 项", "旧 e2e 断言数 452（frontend README）"),
    ("docs/README.md", r"\*\*452 项断言\*\*", "旧 e2e 断言数 452（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*452 项断言\*\*", "旧 e2e 断言数 452（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，452 项断言|>452</span>|前端 e2e <strong>452 项",
     "旧 e2e 断言数 452（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*452\*\*", "旧 e2e 断言数 452（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*452\*\*|断言数 1305 / 452", "旧 e2e 断言数 452（后端测试 README）"),
    # 📌 2026-10-24：AI 聊天页消息重做视觉（助手消息去灰底方块 + 头像 + 宽度上限），
    #   补 2 条**几何/计算样式**断言（文本断言对样式回退完全无感）⇒ e2e 455 → 457。
    #   登记旧值 455 防回流。
    ("README.md", r"前端 455 断言|通过 455 项|（无头浏览器，455 项）",
     "旧 e2e 断言数 455（根 README 抄写点）"),
    ("frontend/README.md", r"通过 455 项", "旧 e2e 断言数 455（frontend README）"),
    ("docs/README.md", r"\*\*455 项断言\*\*", "旧 e2e 断言数 455（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*455 项断言\*\*", "旧 e2e 断言数 455（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，455 项断言|>455</span>|前端 e2e <strong>455 项",
     "旧 e2e 断言数 455（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*455\*\*", "旧 e2e 断言数 455（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*455\*\*|断言数 1305 / 455", "旧 e2e 断言数 455（后端测试 README）"),
    # 📌 2026-10-24 同日再一轮：AI 历史会话列表重做（修「外层按钮没有规则 ⇒ 标题与
    #   元信息挤在同一行、长标题折行、行高参差」这个真 bug + 日期分组），补 3 条
    #   几何断言 ⇒ e2e 457 → 460。登记旧值 457 防回流。
    ("README.md", r"前端 457 断言|通过 457 项|（无头浏览器，457 项）",
     "旧 e2e 断言数 457（根 README 抄写点）"),
    ("frontend/README.md", r"通过 457 项", "旧 e2e 断言数 457（frontend README）"),
    ("docs/README.md", r"\*\*457 项断言\*\*", "旧 e2e 断言数 457（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*457 项断言\*\*", "旧 e2e 断言数 457（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，457 项断言|>457</span>|前端 e2e <strong>457 项",
     "旧 e2e 断言数 457（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*457\*\*", "旧 e2e 断言数 457（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*457\*\*|断言数 1305 / 457", "旧 e2e 断言数 457（后端测试 README）"),
    # 📌 2026-10-24 第三轮：桌面端聊天面板支持拖拽改尺寸（把手在左上/上/左，锚点仍是
    #   视口右下角；尺寸落 localStorage 并在开面板时套用），补 3 条断言 ⇒ e2e 460 → 463。
    #   登记旧值 460 防回流。
    ("README.md", r"前端 460 断言|通过 460 项|（无头浏览器，460 项）",
     "旧 e2e 断言数 460（根 README 抄写点）"),
    ("frontend/README.md", r"通过 460 项", "旧 e2e 断言数 460（frontend README）"),
    ("docs/README.md", r"\*\*460 项断言\*\*", "旧 e2e 断言数 460（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*460 项断言\*\*", "旧 e2e 断言数 460（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，460 项断言|>460</span>|前端 e2e <strong>460 项",
     "旧 e2e 断言数 460（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*460\*\*", "旧 e2e 断言数 460（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*460\*\*|断言数 1305 / 460", "旧 e2e 断言数 460（后端测试 README）"),
    # 📌 2026-10-24 第四轮：AI 助手形象（mascot 注册表 + 会动小熊），补 4 条断言 ⇒ e2e 463 → 467。
    #   登记旧值 463 防回流。
    ("README.md", r"前端 463 断言|通过 463 项|（无头浏览器，463 项）",
     "旧 e2e 断言数 463（根 README 抄写点）"),
    ("frontend/README.md", r"通过 463 项", "旧 e2e 断言数 463（frontend README）"),
    ("docs/README.md", r"\*\*463 项断言\*\*", "旧 e2e 断言数 463（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*463 项断言\*\*", "旧 e2e 断言数 463（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，463 项断言|>463</span>|前端 e2e <strong>463 项",
     "旧 e2e 断言数 463（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*463\*\*", "旧 e2e 断言数 463（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*463\*\*|断言数 1305 / 463", "旧 e2e 断言数 463（后端测试 README）"),
    # 📌 2026-10-24 第五轮：新增搪胶风的「星星人」吉祥物（多模型注册表 + 切换断言），
    #   补 1 条断言 ⇒ e2e 467 → 468。登记旧值 467 防回流。
    #   ⚠️ 架构图里还有一处 `125 文件 / 467 依赖`（lint-imports 的依赖边数）—— 那是巧合，
    #   不是 e2e 数，禁令必须带上下文，别写成裸 `467`。
    ("README.md", r"前端 467 断言|通过 467 项|（无头浏览器，467 项）",
     "旧 e2e 断言数 467（根 README 抄写点）"),
    ("frontend/README.md", r"通过 467 项", "旧 e2e 断言数 467（frontend README）"),
    ("docs/README.md", r"\*\*467 项断言\*\*", "旧 e2e 断言数 467（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*467 项断言\*\*", "旧 e2e 断言数 467（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，467 项断言|>467</span>|前端 e2e <strong>467 项",
     "旧 e2e 断言数 467（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*467\*\*", "旧 e2e 断言数 467（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*467\*\*|断言数 1305 / 467", "旧 e2e 断言数 467（后端测试 README）"),
    # 📌 2026-10-24 第六轮：新增「星星娃」吉祥物（第三个 mascot 模型 + 切换断言），
    #   补 1 条断言 ⇒ e2e 468 → 469。登记旧值 468 防回流。
    #   ⚠️ `docs/模块/电子衣柜模块.md` 里的 `468` 是**行数**，不是断言数 —— 禁令必须带上下文。
    ("README.md", r"前端 468 断言|通过 468 项|（无头浏览器，468 项）",
     "旧 e2e 断言数 468（根 README 抄写点）"),
    ("frontend/README.md", r"通过 468 项", "旧 e2e 断言数 468（frontend README）"),
    ("docs/README.md", r"\*\*468 项断言\*\*", "旧 e2e 断言数 468（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*468 项断言\*\*", "旧 e2e 断言数 468（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，468 项断言|>468</span>|前端 e2e <strong>468 项",
     "旧 e2e 断言数 468（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*468\*\*", "旧 e2e 断言数 468（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*468\*\*|断言数 1305 / 468", "旧 e2e 断言数 468（后端测试 README）"),
    # 📌 2026-10-24 第七轮：新增「龙猫」吉祥物（第四个 mascot 模型 + 切换断言），
    #   补 1 条断言 ⇒ e2e 469 → 470。登记旧值 469 防回流。
    #   ⚠️ 禁令必须带上下文：`469` 也可能出现在别的计数里（行数 / 依赖边数），别写裸数字。
    ("README.md", r"前端 469 断言|通过 469 项|（无头浏览器，469 项）",
     "旧 e2e 断言数 469（根 README 抄写点）"),
    ("frontend/README.md", r"通过 469 项", "旧 e2e 断言数 469（frontend README）"),
    ("docs/README.md", r"\*\*469 项断言\*\*", "旧 e2e 断言数 469（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*469 项断言\*\*", "旧 e2e 断言数 469（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，469 项断言|>469</span>|前端 e2e <strong>469 项",
     "旧 e2e 断言数 469（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*469\*\*", "旧 e2e 断言数 469（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*469\*\*|断言数 1305 / 469", "旧 e2e 断言数 469（后端测试 README）"),
    # 📌 2026-10-24 第八轮：新增「魔女」吉祥物（第五个 mascot 模型 + 切换断言），
    #   补 1 条断言 ⇒ e2e 470 → 471。登记旧值 470 防回流。
    #   ⚠️ `470` 还出现在 `backend/tests/README.md` 的「历史错值清单」（288 / 276 / 470 / 501），
    #   那是**历史叙述**不是当前值 —— 所以禁令一律带上下文词，绝不写裸数字。
    ("README.md", r"前端 470 断言|通过 470 项|（无头浏览器，470 项）",
     "旧 e2e 断言数 470（根 README 抄写点）"),
    ("frontend/README.md", r"通过 470 项", "旧 e2e 断言数 470（frontend README）"),
    ("docs/README.md", r"\*\*470 项断言\*\*", "旧 e2e 断言数 470（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*470 项断言\*\*", "旧 e2e 断言数 470（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，470 项断言|>470</span>|前端 e2e <strong>470 项",
     "旧 e2e 断言数 470（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*470\*\*", "旧 e2e 断言数 470（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*470\*\*|断言数 1305 / 470", "旧 e2e 断言数 470（后端测试 README）"),
    # 📌 2026-10-25 第九轮：新增「煤炭精灵」吉祥物（第六个 mascot）+「助手大小」四档，
    #   补 3 条断言（切到煤炭精灵 / 四档存在且默认标准 / 点大后悬浮球 80px）⇒ e2e 471 → 474。
    #   登记旧值 471 防回流。
    ("README.md", r"前端 471 断言|通过 471 项|（无头浏览器，471 项）",
     "旧 e2e 断言数 471（根 README 抄写点）"),
    ("frontend/README.md", r"通过 471 项", "旧 e2e 断言数 471（frontend README）"),
    ("docs/README.md", r"\*\*471 项断言\*\*", "旧 e2e 断言数 471（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*471 项断言\*\*", "旧 e2e 断言数 471（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，471 项断言|>471</span>|前端 e2e <strong>471 项",
     "旧 e2e 断言数 471（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*471\*\*", "旧 e2e 断言数 471（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*471\*\*|断言数 1305 / 471", "旧 e2e 断言数 471（后端测试 README）"),
    # 📌 2026-10-25 第十轮：助手大小滑轨上限 104 → 200，补 1 条断言（拖到上限真的
    #   200px 且拖到右下角不出视口）⇒ e2e 474 → 475。登记旧值 474 防回流。
    ("README.md", r"前端 474 断言|通过 474 项|（无头浏览器，474 项）",
     "旧 e2e 断言数 474（根 README 抄写点）"),
    ("frontend/README.md", r"通过 474 项", "旧 e2e 断言数 474（frontend README）"),
    ("docs/README.md", r"\*\*474 项断言\*\*", "旧 e2e 断言数 474（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*474 项断言\*\*", "旧 e2e 断言数 474（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，474 项断言|>474</span>|前端 e2e <strong>474 项",
     "旧 e2e 断言数 474（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*474\*\*", "旧 e2e 断言数 474（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*474\*\*|断言数 1305 / 474", "旧 e2e 断言数 474（后端测试 README）"),
    # 📌 2026-10-25 第十一轮：AI 助手形象按「一只一文件」拆到 js/mascots/，补 1 条断言
    #   （六只形象各有一份独立文件、注册表的 build/full/face 是同一份引用）⇒ 475 → 476。
    #   🚨 这条断言是**结构契约**不是渲染检查：旧版本的同类断言只验「页面上有六张卡」，
    #     卡片在但 3D 模型没接上时照样全绿（手抄的 MODELS 表漏一项就是这种静默失效）。
    ("README.md", r"前端 475 断言|通过 475 项|（无头浏览器，475 项）",
     "旧 e2e 断言数 475（根 README 抄写点）"),
    ("frontend/README.md", r"通过 475 项", "旧 e2e 断言数 475（frontend README）"),
    ("docs/README.md", r"\*\*475 项断言\*\*", "旧 e2e 断言数 475（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*475 项断言\*\*", "旧 e2e 断言数 475（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，475 项断言|>475</span>|前端 e2e <strong>475 项",
     "旧 e2e 断言数 475（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*475\*\*", "旧 e2e 断言数 475（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*475\*\*|断言数 1305 / 475", "旧 e2e 断言数 475（后端测试 README）"),
    # 📌 2026-10-25 第十二轮：六只形象的代码改成**按需加载**（首屏只下载选中的那只），
    #   补 1 条断言（硬刷新后 performance 资源条目里只有选中的那只被请求）⇒ 476 → 477。
    #   🚨 这条钉的是**真实网络流量**而不是内存状态：把六只静态 import 回去之后，
    #     卡片断言（第 476 条）照样全绿，只有流量条目会立刻从 1 条变成 6 条。
    ("README.md", r"前端 476 断言|通过 476 项|（无头浏览器，476 项）",
     "旧 e2e 断言数 476（根 README 抄写点）"),
    ("frontend/README.md", r"通过 476 项", "旧 e2e 断言数 476（frontend README）"),
    ("docs/README.md", r"\*\*476 项断言\*\*", "旧 e2e 断言数 476（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*476 项断言\*\*", "旧 e2e 断言数 476（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，476 项断言|>476</span>|前端 e2e <strong>476 项",
     "旧 e2e 断言数 476（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*476\*\*", "旧 e2e 断言数 476（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*476\*\*|断言数 1305 / 476", "旧 e2e 断言数 476（后端测试 README）"),
    # 📌 2026-10-26 第十三轮：AI 助手 / MCP / API Token / 部署那一批一起涨 ⇒ 477 → **496** → 511（2026-10-27 外观账本化 + AI 形象按配置出现 + 账本切换感知那批）。
    #   🚨 这一轮的旧值禁令**当时漏登记了 477**（474 / 475 / 476 都登记了）—— 后果是根 README
    #     的 3 处（:13 / :372 / :430）与 backend/tests/README.md 的 2 处（:52 / :336）一直停在
    #     477，而脚本 546 项**全绿**：那几处既没有 current-value CHECKS 条目，也没有旧值禁令
    #     ⇒ 零覆盖。2026-10-27 分层审查实测发现，同日补齐禁令 + 改掉那 5 处。
    #   ⚠️ 写法**必须限定在这五种形状**：裸 \b477\b 会误伤 docs/模块/投资模块.md 的「477 行」
    #     （domain/returns.py 的文件行数）与 docs/评估/AI能力分层重构方案评估.md:321。
    ("README.md", r"前端 477 断言|通过 477 项|（无头浏览器，477 项）",
     "旧 e2e 断言数 477（根 README 抄写点）"),
    ("frontend/README.md", r"通过 477 项", "旧 e2e 断言数 477（frontend README）"),
    ("docs/README.md", r"\*\*477 项断言\*\*", "旧 e2e 断言数 477（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*477 项断言\*\*", "旧 e2e 断言数 477（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，477 项断言|>477</span>|前端 e2e <strong>477 项",
     "旧 e2e 断言数 477（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*477\*\*", "旧 e2e 断言数 477（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*477\*\*|断言数 1305 / 477", "旧 e2e 断言数 477（后端测试 README）"),
    # 📌 2026-10-27：496 → 511（外观账本化 + AI 形象按配置出现 + 账本切换感知）。
    # 📌 2026-11-06：511 → **526**（增量重算 T14）：`static_checks()` 补了 2 条
    #    「重算范围提示」的源码级断言 —— ①前端 12 个原因码标签与后端
    #    `schemas.RecomputeReason` 逐字镜像；②`api.js` 必须把 `data.recompute` 交给
    #    `announceRecompute`。为什么值得占 2 条：范围提示是**静默**的 —— 后端算对了
    #    而前端忘接线时，界面只是不提示，没有任何报错。本机无 Chrome，数字按
    #    `static_checks()` 14 → 16 的确定性增量推算（全量 e2e 待有 Chrome 时复核）。
    #    同一批形状登记 496 的禁令，防止文档静默停回旧值。
    ("README.md", r"前端 496 断言|通过 496 项|（无头浏览器，496 项）",
     "旧 e2e 断言数 496（根 README 抄写点）"),
    ("frontend/README.md", r"通过 496 项", "旧 e2e 断言数 496（frontend README）"),
    ("docs/README.md", r"\*\*496 项断言\*\*", "旧 e2e 断言数 496（docs 索引）"),
    ("docs/架构/前端架构.md", r"\*\*496 项断言\*\*", "旧 e2e 断言数 496（前端架构）"),
    ("docs/架构/前后端架构图.html", r"无头浏览器，496 项断言|>496</span>|前端 e2e <strong>496 项",
     "旧 e2e 断言数 496（架构图三处抄写点）"),
    ("docs/核心/核心账务系统.md", r"前端 e2e 断言 \| \*\*496\*\*", "旧 e2e 断言数 496（实测表）"),
    ("backend/tests/README.md", r"前端 e2e \*\*496\*\*|断言数 1305 / 496", "旧 e2e 断言数 496（后端测试 README）"),
    ("docs/核心/PWA 与离线策略.md",
     r"三条分支|三类请求|三种做法|也不进 SW|全静态引入|全量预热|93 个模块|"
     r"经 CDN 引入|不在离线缓存内|一百来行|ledgerark-shell-v1(?![0-9])",
     "旧 SW 分支数 / 旧视图加载与 CDN 说法 / 旧外壳缓存名 / 旧行数（PWA 文档）"),
    ("backend/app/modules/reports/README.md", r"Chart\.js（CDN）|经 CDN 引入|`sw\.js` 不缓存",
     "旧 CDN 说法（分析报表 README）"),
    ("frontend/sw.js", r"没有动态 import|一次在线访问就等于全量预热|cacheFirst 兜底",
     "旧视图加载说法 / 错把 networkFirst 写成 cacheFirst（sw.js 注释）"),

    # ------------------------------------------------------------------
    # 2026-10-14 V0.11 前的一轮 UI 精简：统计页下线（VIEWS 19→18、视图文件 56→55）、
    # 设置「用户管理」并入「用户资料」（标签 10→9）、账户分组管理搬去账户页、
    # 交易对象表单去掉标签、记一笔字段重排。
    #
    # 这一批淘汰的**全部是当时的实测真值**：视图 19 / 设置标签 10 / js 模块 112 /
    # 动作表 160 / store 40-9-38 / 视图文件 56（顶层 21）。改完一次就红了 35 处 ——
    # 每个数字都在 4~8 个文件里各抄了一遍，「改一处不够」的又一例。
    # ⚠️ 禁令一律带上下文：`112` / `160` / `19` / `10` 单独出现到处都是
    #    （行数、色值、路径数），绝不禁裸数字。
    # ⚠️ store 计数这一批**特别容易看成回流**：`38 个可变全局` / `36 个 setter` 曾是
    #    更早的旧值、后来升成 40 / 38，这次删掉 `STATS` / `fxExpanded` / `STAT_FILTER`
    #    又降回 38 / 36 —— 所以旧禁令里那两条（`\*\*38 个可变全局` / `只有 \*\*36 个 setter`）
    #    必须同时删掉，否则会把今天的真值判红。
    #
    # 🚨 **2026-10-15 操作日志（审计）落地，上面这批数字里有一半又涨回去了** ——
    #    新增一个视图（`views/audit.js` + `VIEWS` 一条）与两个快照容器
    #    （`AUDIT_PAGE` / `AUDIT_STATS`）+ 一个筛选容器（`AUDIT_FILTER`）：
    #      视图 18→**19** · 视图文件 55→**56** · js 模块 111→**112** ·
    #      store 38-8-36→**40-9-38**
    #    ⇒ 上面这批禁令里凡是**已变回真值**的那几条必须**删掉**（只留动作表 160 与
    #    设置标签 10 —— 这两项这次没动），否则「照着禁令改文档」会把对的改错。
    #    这正是本条注释自己预警过的失效方式，第二次踩：**旧值禁令会随着真值移动而
    #    变成假阳性**。教训：禁令里的值必须带足够的上下文，且每次真值变动都要回头
    #    清一遍这条列表，而不是只往里加。
    #
    # 🚨 **2026-10-16 第三次踩**：「收入 / 支出颜色」设置新增一个动作
    #    （`set-income-expense-color`）⇒ 动作表 159 → **160**。上面那批禁令里的
    #    「动作表 160」于是**变回真值**，必须换成**现在的旧值 159**；只加不禁的话，
    #    新版文档会被自己的守卫判红（正是本节开头说的失效方式）。
    # ------------------------------------------------------------------
    ("README.md", r"动作表（160 条）",
     "旧动作表 160（根 README）"),
    ("frontend/README.md",
     r"处理函数（160 条）|点不到全部 160 个动作|10 个设置标签",
     "旧前端计数（160 动作 / 10 标签）"),
    ("docs/架构/前端架构.md",
     r"动作表：160 条动作|\+ 10 个设置标签",
     "旧前端计数（160 动作 / 10 标签）"),
    ("docs/架构/后端架构.md", r"`SETTINGS_TABS` 声明（现 10 个", "旧设置标签数 10"),
    ("docs/架构/前后端架构图.html",
     r"设置页 10 个标签|"
     r"处理函数（160 条）|actions 是 160 条按钮动作表|<span class=\"mod\">160 条动作表|"
     r"由一张 160 条的表决定点它执行什么|动作表 160 条",
     "旧前端计数（10 标签 / 160 动作）"),

    # ------------------------------------------------------------------
    # 2026-10-15 操作日志（审计）这一批淘汰的旧值。
    # 口径 = 上一次实测真值；**加了上下文才禁**（裸数字到处都是）。
    # ------------------------------------------------------------------
    ("backend/app/routers/README.md",
     r"接口总览（路径 158 条|/ 操作 230 个）|实测 158 / 230",
     "旧接口面 158/230（routers README）"),
    ("README.md", r"零构建 · 111 个模块|→ 158 路径 / 230 操作|js/\s+111 个模块",
     "旧 js 模块数 111 / 旧接口面 158-230（根 README）"),
    ("frontend/README.md",
     r"js/ 共 111 个模块|\*\*38 个可变全局|个可变全局 \+ 8 个可变容器|"
     r"只有 \*\*36 个 setter|实测 38 个可变全局|覆盖：18 个视图",
     "旧前端计数（111 模块 / store 38-8-36 / 18 视图）"),
    ("docs/README.md", r"（111 个模块", "旧 js 模块数 111（docs 索引）"),
    ("docs/架构/前端架构.md",
     r"共 111 个模块|wc -l` = 111|38 个可变全局 \+ 8 个可变容器|"
     r"38 个可变全局收在|覆盖 18 个视图",
     "旧前端计数（111 模块 / store 38-8 / 18 视图）"),
    ("docs/核心/PWA 与离线策略.md", r"静态表列了 18 个视图", "旧视图数 18"),
    ("docs/架构/前后端架构图.html",
     r"前端 111 个 JS 模块|前端 <strong>111 个 JS 模块|后端 158 接口路径 · 230 操作|"
     r"后端 · 158 路径|<span class=\"num\">158</span> 个接口路径|"
     r"个接口路径 / <span class=\"num\">230</span> 个操作|"
     r"共 111 个模块|js/  ← 111 个模块|"
     r"一个视图一个文件（55 个 =|运行期状态（38 个可变全局|"
     r"<span class=\"num\">38</span> 个可变全局|个可变全局 \+ <span class=\"num\">8</span>|"
     r"共 33 张业务表|数据表 33 张|后端 <strong>158 路径 / 230 操作|前端 <strong>111 个 JS 模块",
     "旧前端计数 / 旧接口面（架构图 7 个抄写点）"),
    ("docs/评估/前端引入Vue可行性分析.md",
     r"38 个可变全局 \+ 8 个可变容器 \+ 36 个 setter|38 个可变全局 \+ 36 个 setter",
     "旧 store 计数 38-8-36（Vue 评估）"),
    ("backend/app/db/README.md", r"\*\*33 张业务表\*\*", "旧数据表数 33"),
    ("backend/app/repositories/README.md", r"\*\*29 个具体仓储\*\*", "旧仓储数 29"),
    ("backend/app/core/README.md", r"\*\*11 处调用\*\*", "旧 parse_date 调用点 11"),
    # ---- 2026-10-15 第二批（同一个功能的后续修正）----
    # 写测试时抓到两处真缺陷，都改在 `domain/audit.py` 里：
    #   ① `reset-demo` 没登记 ⇒ 落到「POST ⇒ create」兜底，日志里显示成「新增账本数据」；
    #   ② `storage-test` / `drive/download-url` 两个用 POST 表达的**只读**操作
    #      会各长出一排「新增附件」。
    # 后果是 `domain/audit.py` +13 行 ⇒ `domain/` 与六层合计各 +13。
    # 同一批还把 `TARGET_TYPES` 从 **34 纠正为 35** —— 当初写文档时数漏了一种资源，
    # 而**没有任何断言量过它**，所以它一直是错的（判据：没被登记的事实等于没人管）。
    ("docs/核心/核心账务系统.md",
     r"├── domain/\s+#\s+3167 行|\| `domain/` \| 3167 行 / 11 文件|"
     r"\*\*合计 20981 行\*\*|\| 核心六层代码行数 \| \*\*20981\*\*|"
     r"audit\.py\s+#\s+281 行",
     "旧核心六层行数 / 旧 domain/audit.py 行数（2026-10-15 词汇表补登前的值）"),
    # ---- 2026-10-15 第三批：操作日志页锁定「当前账本」----
    # 页面去掉 `mine` / `all` 两档范围（只发缺省的 `ledger`），后端**接口保留**
    # 这三档供 `?scope=` 直连排查 ⇒ 是一次**纯文档 / 注释**改动，没有增删接口。
    # 但它动了 `services/audit.py`（+6 行）与 `repositories/repos.py`（+4 行）
    # ⇒ `services/` / `repositories/` 与六层合计各跟着动。旧值一律禁回流。
    # ⚠️ **2026-10-15 补注：这条原本还禁着 `├── audit.py # 316 行`，已摘掉。**
    # 「记账人姓名」那次改动把 `services/audit.py` 从 322 行**改回了 316 行**
    # （私有实现上收成 `serializers.user_labels` 的别名，−6 行），于是那个「旧值」
    # 又变回了**真值** —— 留着它，文档写对了反而报红。这正是本节反复强调的坑：
    # **旧值禁令会随着真值移动变成假阳性**；禁令只能按「事实」禁，
    # 不能按「曾经写过的数字」禁。
    ("docs/核心/核心账务系统.md",
     r"├── repositories/\s+#\s+2294 行|repos\.py\s+#\s+2073 行|"
     r"└── services/\s+#\s+9686 行|\*\*合计 20994 行\*\*|"
     r"\| 核心六层代码行数 \| \*\*20994\*\*|"
     r"\| `repositories/` \| 2294 行|\| `services/` \| 9686 行",
     "旧核心六层行数（2026-10-15 操作日志页锁定当前账本前的值）"),
    ("backend/app/db/README.md", r"target_type`（34 种资源）",
     "旧 TARGET_TYPES 口径 34（真值 35）"),
    ("backend/app/domain/README.md", r"TARGET_TYPES`\*\*（34 种资源）",
     "旧 TARGET_TYPES 口径 34（真值 35）"),
    # 同一批顺手修掉的一处**自相矛盾**：`backend/tests/README.md` 开头与「两个数字别混」
    # 表里一直写着 1085 / 1069，而同文件下方「预期输出结尾」写的是 1237 ——
    # 半同步状态比全错更坏（看到有一处是对的，就不会再核对其余的）。
    ("backend/tests/README.md",
     r"1085 项接口断言|\*\*1085\*\*|\*\*1069\*\*",
     "旧冒烟断言数 1085 / 旧附加模式数 1069（同一文件下方早已写着 1237）"),
    ("docs/核心/核心账务系统.md",
     r"models\.py\s+#\s+1768 行|├── db/\s+#\s+2479 行|"
     r"├── domain/\s+#\s+2886 行|├── repositories/\s+#\s+2137 行|"
     r"repos\.py\s+#\s+1916 行|└── services/\s+#\s+9279 行|"
     r"serializers\.py\s+#\s+832 行|state\.py\s+#\s+261 行|"
     r"\*\*合计 20060 行\*\*|核心六层代码行数 \| \*\*20060\*\*|"
     r"\| `db/` \| 2479 行|\| `domain/` \| 2886 行|\| `repositories/` \| 2137 行|"
     r"\| `services/` \| 9279 行|\| 数据表 \| \*\*33 张\*\*|33 张业务表（\+ 7 张关联表|"
     r"⇒ `Base\.metadata` 共 39",
     "旧核心六层行数 / 旧数据表数（核心账务系统）"),
    ("docs/模块/README.md", r"全站 158 路径 / 230 操作", "旧接口面 158/230（模块索引）"),
    ("docs/模块/电子衣柜模块.md", r"全站 158 路径 / 230 操作", "旧接口面 158/230（衣柜）"),

    # ------------------------------------------------------------------
    # 2026-10-15 全库文档审计：`income_share`（2026-10-11 落地）造成的**全库级静默漂移**。
    #
    # 🚨 本脚本当时 **415 项全绿**（`--no-api` 389 全绿），却**压根不管「模块数 /
    #    可关停数 / 路由模块数 / 模块代码量」这几条事实** ⇒ 十来份文档同时停在旧值
    #    而无人报错。这正是「守卫全绿时，要专门去找它没覆盖的那类事实」的教科书案例。
    #    本轮已补 `truth_stoppable_modules()` + 3 条 `doc_single`（架构图顶栏 / 模块索引）。
    #
    # 本批淘汰（括号内为当前真值）：
    #   功能模块 9（10）· 可关停 8（9）· 路由模块 24（26 —— 芯片列表此前连 `audit`
    #   都没列）· 模块索引合计 69 py / 9381 行（71 py / 9715 行）
    #   · 九模块接口合计 49/75（69/110）· 全站接口 149/214（160/232）
    #   另有一整批**逐文件行数**（income_share 整表 / wardrobe / todo / assets /
    #   installment / recurring / ai_panel / investment / personal / 核心账务系统）。
    # ⚠️ 同批顺手修掉 `assets` 那两条**从未生效**的禁令：旧写法 `` \| `views/assets\.js` \| 370 ``
    #    要求路径以 `views/` 开头，而文档写的是 `frontend/js/views/assets.js`
    #    ⇒ 正则永不命中，「已登记」是假的。**禁令也要反向验证一次能不能红。**
    # ------------------------------------------------------------------
    ("docs/架构/前后端架构图.html",
     r"· 9 个模块|8 个可关停|8 个可以整体关停|\b24 个路由模块|现已列全 9 个模块名|"
     r"149 路径 / 214 操作",
     "income_share 落地前：功能模块数 9 / 可关停数 8 / 路由模块数 24 / 接口面 149-214"),
    ("docs/模块/README.md",
     r"共 \*\*9 个\*\*功能模块|\*\*8 个可关停\*\*|69 个 py|9381 行|八模块合计|"
     r"\| 5 \| 8 \| `/api/installments`|\*\*63\*\*|1970 行|1102 行",
     "income_share 落地前：模块数 9 / 可关停数 8 / 代码量 / 旧接口口径"),
    ("docs/模块/投资模块.md",
     r"八模块合计|八模块全开态|九个模块里|1970 行|9 个文件 / 1373 行|"
     r"index\.js\s+101 行|analysis\.js\s+96 行|134 − 49",
     "旧模块数 9 / 旧代码量 / 旧前端行数 / 旧接口口径（投资模块）"),
    ("docs/模块/待办提醒模块.md",
     r"\b1124 行|task\.py\s+#\s+84 行|rules\.py\s+#\s+299 行|notify\.py\s+#\s+211 行|"
     r"scheduler\.py\s+#\s+105 行|README\.md\s+# 172 行|views/todo\.js` \| 202|"
     r"forms/todo\.js` \| 181|八模块合计|recurring,ai_panel,wardrobe,assets\}|"
     r"9 个模块全列|全站 146 路径",
     "旧 todo 代码量 / 旧模块数 9 / 旧模块清单（漏 income_share）/ 旧接口口径"),
    ("docs/模块/分期模块.md",
     r"4 个 py / 258 行|plans\.py\s+#\s+240 行|"
     r"views/installments\.js` \| 164|forms/installment\.js` \| 195",
     "旧 installment 代码量 / 旧前端行数"),
    ("docs/模块/定期交易模块.md",
     r"5 个 py / 196 行|plans\.py\s+#\s+127 行|scheduler\.py\s+#\s+53 行",
     "旧 recurring 代码量"),
    ("docs/模块/报表中心模块.md",
     r"7 个 py / 586 行|widget_schema\.py\s+#\s+172 行",
     "旧 ai_panel 代码量"),
    ("docs/模块/电子衣柜模块.md",
     r"10 个 py / 953 行|types\.py\s+#\s+99 行|settings\.py\s+#\s+48 行",
     "旧 wardrobe 代码量"),
    ("backend/app/modules/wardrobe/README.md",
     r"10 个 py / 953 行|types\.py\s+#\s+99 行|settings\.py\s+#\s+48 行",
     "旧 wardrobe 代码量（层内 README）"),
    ("backend/app/modules/income_share/README.md",
     r"domain/amortization\.py` \| 200|services/shared\.py` \| 431|"
     r"services/state\.py` \| 179|services/plans\.py` \| 290|"
     r"services/scheduler\.py` \| 56|domain/__init__\.py` \| 18|`__init__\.py` \| 25",
     "旧 income_share 文件清单行数（整表手写且从未复核）"),
    ("docs/模块/个人记账模块.md",
     r"9 个 py / 1970 行|catalog\.py\s+#\s+260 行|analytics\.py\s+#\s+371 行|"
     r"state\.py\s+#\s+669 行|ledger\.py\s+#\s+235 行|其余八个模块",
     "旧 personal 代码量 / 旧模块数 8"),
    ("docs/核心/核心账务系统.md",
     r"double_entry\.py`（545 行）|closing\.py`（379 行）|dialects\.py`（240 行）",
     "旧核心层单文件行数（double_entry 545 / closing 379 / dialects 240）"),
    ("docs/架构/后端架构.md",
     r"约 57 行|硬编码\*\*的 6 个标签页",
     "旧定位行号（TX_TABS 约 57 行，现约 65）与旧页签数 6（现 5）"),
    ("docs/架构/模块化架构.md",
     r"当前是\*\*九个\*\*模块|之外的八个|app\.modules\.recurring\n    app\.modules\.ai_panel|第 7 张卡",
     "旧模块数 9 / 漏 income_share 的逐字契约片段 / 旧卡片序号（wardrobe 现第 8 张）"),
    ("frontend/vendor/README.md",
     r"VENDOR_CACHE_MAXAGE",
     "失效符号（main.py 里真身是 IMMUTABLE_DIRS / IMMUTABLE_CACHE_CONTROL）"),
    # 📌 2026-10-27：模块设置 38→40 解冻（ai_assistant +2 键）同步登记的旧值禁令 ——
    #   全是本轮实测漂移过的口径（20 键 / 核心 18 列 / 护栏 12 项），改回必须当场红。
    #   五个目标文件都已在 CHECKS 文档清单里，不影响三档分布（18 / 20 / 28）。
    ("backend/tests/README.md",
     r"module_settings_test\.py.*?20 个模块键已搬到|module_settings_test\.py.*?核心 18 列|"
     r"键数逐模块冻结（investment 3 / wardrobe 3 / reports 2 / todo 12）",
     "旧模块键口径（20 键 / 核心 18 列 / 冻结清单停在 todo 12）"),
    ("backend/app/services/README.md",
     r"todo 12，共 20）|的 \*\*18\*\* 列|（12 项）钉住|恰好等于\*\*核心 18 列",
     "旧模块键口径（共 20 / 核心 18 列 / 护栏 12 项，services README）"),
    ("backend/app/db/README.md",
     r"后本表只剩 18 列|模块设置，20 个键|20 个模块键搬去",
     "旧模块键口径（20 键 / 核心 18 列，db README）"),
    ("docs/架构/模块化架构.md",
     r"，20 个键 = investment|（JSON，20 个键）",
     "旧模块键总数 20（模块化架构两处）"),
    ("docs/核心/核心账务系统.md",
     r"模块设置护栏 \| \*\*12 项\*\*",
     "旧护栏断言数 12（实测表）"),
]


def check_openapi() -> None:
    """接口路径 / 操作数：实测 `app.openapi()`。需要 fastapi 等依赖可导入。"""
    tmpdir = tempfile.mkdtemp(prefix="ledger_doc_counts_")
    env = dict(os.environ, LEDGER_DB_URL=f"sqlite+pysqlite:///{tmpdir}/probe.db")
    code = (
        "from app.main import app\n"
        "p = app.openapi()['paths']\n"
        "M = ('get','post','put','patch','delete')\n"
        "ops = sum(len([m for m in v if m in M]) for v in p.values())\n"
        "print(len(p), ops)\n"
        # 🚨 再按「可关停模块 / 大前缀」拆一遍：全库总数对，单个前缀错位它看不出来。
        # 实测栽过：assets 实测 15 路径 / 26 操作，文档挂的是「5 条路径 / 10 个操作」
        # （少了附件分组 / 换组 / 流水关联 / 关联规则 / 回收站五族），
        # 而 157 / 229 两个总数**照样通过** —— 因为别的模块同时在涨，总数被抵消了。
        "import json\n"
        "print(json.dumps({k: [len(sel), sum(len([m for m in v if m in M]) for v in sel.values())]\n"
        # ⚠️ 这份键清单必须与上面 `PREFIX_EXPECT` 的键**逐字一致**：
        # 它是个字符串里的字面量，漏一个键的后果不是报错，而是 `.get(pfx, [0, 0])`
        # 静默拿到 (0, 0) ⇒ 那条断言必然红，而红信息说「实测 0 路径 / 0 操作」，
        # 看起来像「接口没注册」，实际是这里漏登记了（2026-10-15 加 /api/audit 时踩过）。
        "  for k in ['/api/assets', '/api/wardrobe', '/api/ledgers', '/api/income-share',\n"
        "            '/api/installments', '/api/todo', '/api/attachments', '/api/reports',\n"
        "            '/api/depreciations', '/api/recurring', '/api/investment',\n"
        "            '/api/financial_statements', '/api/audit', '/api/vouchers',\n"
        "            '/api/ai-assistant', '/api/system']\n"
        "  for sel in [{p2: v for p2, v in p.items() if p2.startswith(k)}]},\n"
        "  ensure_ascii=False))\n"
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
        head, payload = out.stdout.strip().split("\n", 1)
        paths, ops = (int(x) for x in head.split())
    except ValueError:
        check("OpenAPI 路径/操作数", False, f"无法解析输出：{out.stdout!r}")
        return
    check("OpenAPI 路径数", paths == 180, f"实测 {paths}，文档写 180")
    check("OpenAPI 操作数", ops == 261, f"实测 {ops}，文档写 261")

    # ── 按前缀拆分：总数对 ≠ 每个模块都对 ──────────────────────────────
    # `routers/README.md` 开头那张路由表里逐个模块写着「N 条路径 / M 个操作」，
    # 那是**当前口径断言**，必须同时对着「代码实测」与「文档声明」两边钉：
    # 只比代码实测没用（文档写错也绿），只比文档没用（代码漂移也绿）。
    per_prefix = json.loads(payload)
    for pfx, want in PREFIX_EXPECT.items():
        got_paths, got_ops = per_prefix.get(pfx, [0, 0])
        check(
            f"接口面拆分 · {pfx}（代码实测）",
            (got_paths, got_ops) == want,
            f"实测 {got_paths} 路径 / {got_ops} 操作，期望 {want[0]} / {want[1]}",
        )
        # 文档侧：每个前缀在 routers/README.md 里必须有一处自述计数，且与实测一致
        m = re.search(r"`" + re.escape(pfx) + r"`[^\n]*?(\d+)\s*条路径\s*/\s*(\d+)\s*个操作", read("backend/app/routers/README.md"))
        if m is None:
            m = re.search(r"`" + re.escape(pfx) + r"`[^\n]*?共\s*(\d+)\s*个操作", read("backend/app/routers/README.md"))
        if m is None:
            check(f"接口面拆分 · {pfx}（文档声明）", False,
                  f"routers/README.md 里找不到 {pfx} 的自述计数（路径数/操作数）—— 补上或同步本表")
            continue
        if m.lastindex == 2:
            dp, do = int(m.group(1)), int(m.group(2))
            ok = (dp, do) == want
            detail = f"文档写 {dp} 路径 / {do} 操作，期望 {want[0]} / {want[1]}"
        else:
            do = int(m.group(1))
            ok = do == want[1]
            detail = f"文档写 {do} 个操作，期望 {want[1]}"
        check(f"接口面拆分 · {pfx}（文档声明）", ok, detail)


def check_module_index_api() -> None:
    """`docs/模块/README.md` 的「接口口径对照」表：逐行 + 合计都要对。

    为什么单独钉这一处：这张表和 `routers/README.md` 的自述计数是**两处独立抄写**，
    而 `check_openapi()` 只读后者 ⇒ 前者既无正面断言、也不在它的视线里。
    它坏起来的样子很有代表性（2026-10-15 实测）：`installment` 停在 5/8、
    整行 `income_share` 缺失、合计停在「八模块 63/99」——**而全站 160/232 一直是对的**，
    因为涨起来的模块把掉队的那个抵消了。**总数对 ≠ 每行都对**。
    """
    src = read("docs/模块/README.md")
    total_paths = total_ops = 0
    for mod, pfx in MODULE_PREFIX_ROW.items():
        m = re.search(
            rf"^\|\s*{re.escape(mod)}\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*`{re.escape(pfx)}`\s*\|",
            src, re.M)
        want = PREFIX_EXPECT[pfx]
        if m is None:
            check(f"模块索引接口表 · {mod}", False,
                  f"找不到「| {mod} | N | M | `{pfx}` |」这一行 —— 行名或前缀改了？")
            continue
        dp, do = int(m.group(1)), int(m.group(2))
        check(f"模块索引接口表 · {mod}", (dp, do) == want,
              f"文档写 {dp} / {do}，期望 {want[0]} / {want[1]}")
        total_paths += dp
        total_ops += do
    m = re.search(r"^\|\s*\*\*十二模块合计\*\*\s*\|\s*\*\*(\d+)\*\*\s*\|\s*\*\*(\d+)\*\*\s*\|", src, re.M)
    if m is None:
        check("模块索引接口表 · 十二模块合计", False, "找不到「**十二模块合计**」行（写法变了？）")
    else:
        dp, do = int(m.group(1)), int(m.group(2))
        check("模块索引接口表 · 十二模块合计", (dp, do) == (total_paths, total_ops),
              f"文档写 {dp} / {do}，逐行相加是 {total_paths} / {total_ops}")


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


def check_suites(targets: tuple | None = None) -> None:
    """`--suites`：**真跑**套件，把「断言数」的代码侧事实补上。

    为什么需要（这是 `CHECKS` 里唯一一处「文档 ↔ 文档互抄」的窟窿）：
    「后端冒烟断言数 1305」「前端 e2e 断言数 511」以及三份 report_* 的断言数的
    `truth_fn` 都是 `None` —— 这些数**只有跑一遍才知道**，静态数不出来。于是它们
    此前只能做「文档抄写点互相一致」的比对：**代码真的少了几条断言，护栏是瞎的**
    （2026-10-20 自检实测确认：那两条的「代码事实」栏就是 `None`；
    2026-10-27 又实测到 e2e 的 477 在 5 处文档里漂了很久而护栏全绿 —— 同一个洞）。

    每个 target 自带**结果行正则**（smoke / e2e 是「通过 N 项 / 失败 M 项」，三份
    report_* 走 _harness 的 summary()，是「（测试）汇总：N 通过 / M 失败」），抠出来的
    N / M 与同一个 `expected` 对撞。⚠️ 套件**没跑起来**（未找到 Chrome、临时后端起不来）
    时输出里没有结果行 —— 那按**失败**报，绝不当作通过（e2e 文档里明写「以未找到
    Chrome 退出（0 项断言），从外观上看和测试通过很难区分」，这里就是那道闸）。
    """
    print("\n" + "=" * 62)
    print("  --suites：实跑套件（每个都会起临时实例，请勿与其它测试并行）")
    print("=" * 62)
    #: (标题, 期望值, 脚本, cwd, 结果行正则)。⚠️ 每份脚本的**输出形状不同**：smoke / e2e
    #: 打印「通过 N 项 / 失败 M 项」，三份 report_* 走 _harness 的 summary() 打印
    #: 「（测试）汇总：N 通过 / M 失败」—— 所以正则是**每个 target 自带**的，不能共用一条。
    if targets is None:
        targets = (
            ("后端冒烟断言数", 1305, ROOT / "backend/tests/smoke_test.py", ROOT / "backend",
             r"通过 (\d+) 项 / 失败 (\d+) 项"),
            ("前端 e2e 断言数", 530, ROOT / "frontend/tests/e2e_test.py", ROOT,
             r"通过 (\d+) 项 / 失败 (\d+) 项"),
            ("report_blank_widget 断言数", 21,
             ROOT / "backend/tests/report_blank_widget_test.py", ROOT / "backend",
             r"汇总：(\d+) 通过 / (\d+) 失败"),
            ("report_dual_layout 断言数", 34,
             ROOT / "backend/tests/report_dual_layout_test.py", ROOT / "backend",
             r"汇总：(\d+) 通过 / (\d+) 失败"),
            ("report_heatmap_dup 断言数", 12,
             ROOT / "backend/tests/report_heatmap_dup_test.py", ROOT / "backend",
             r"汇总：(\d+) 通过 / (\d+) 失败"),
            # 纯静态护栏（秒级、不起实例），顺手也纳入实跑核对。
            ("tx_types 断言数", 21, ROOT / "backend/tests/tx_types_test.py", ROOT / "backend",
             r"通过 (\d+) 项 / 失败 (\d+) 项"),
            # 纯静态护栏（秒级、不起实例），顺手也纳入实跑核对。
            ("tx_types 断言数", 21, ROOT / "backend/tests/tx_types_test.py", ROOT / "backend",
             r"通过 (\d+) 项 / 失败 (\d+) 项"),
            # 同上：module_settings 断言数（静态、秒级，真值与上面 CHECKS 的 14 对撞）。
            ("module_settings 断言数", 14,
             ROOT / "backend/tests/module_settings_test.py", ROOT / "backend",
             r"通过 (\d+) 项 / 失败 (\d+) 项"),
        )
    for title, expected, script, cwd, result_re in targets:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        if not env.get("CHROME_PATH"):
            for cand in ("chromium", "chromium-browser", "google-chrome"):
                found = shutil.which(cand)
                if found:
                    env["CHROME_PATH"] = found
                    break
        try:
            proc = subprocess.run([sys.executable, str(script)], cwd=str(cwd), env=env,
                                  capture_output=True, text=True, timeout=1800)
        except subprocess.TimeoutExpired:
            check(f"{title}（--suites 实跑）", False, f"{script.name} 超时（1800s）未跑完")
            continue
        out = (proc.stdout or "") + (proc.stderr or "")
        m = re.search(result_re, out)
        if not m:
            check(f"{title}（--suites 实跑）", False,
                  f"{script.name} 没有输出结果行（没跑起来？退出码 {proc.returncode}）")
            continue
        got, failed = int(m.group(1)), int(m.group(2))
        check(f"{title}（--suites 实跑）", got == expected and failed == 0,
              f"实跑 {got} 通过 / {failed} 失败，期望 {expected} / 0")


def main() -> None:
    ap = argparse.ArgumentParser(description="文档计数断言")
    ap.add_argument("--no-api", action="store_true", help="跳过 OpenAPI（需要 fastapi 依赖）")
    ap.add_argument("--suites", action="store_true",
                    help="重度：真跑 smoke_test.py、frontend e2e、三份 report_* 与静态护栏"
                         "（tx_types / module_settings），把「断言数」的代码侧事实补上"
                         "（e2e 与 report_* 各起临时实例 / 无头 Chrome，合计约数分钟；"
                         "不得与其它自起实例并行）")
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
    check_completeness()
    check_tree_line_counts()
    check_module_tree()
    check_action_shards()
    check_module_index_api()

    if not args.no_api:
        check_openapi()

    if args.suites:
        check_suites()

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
