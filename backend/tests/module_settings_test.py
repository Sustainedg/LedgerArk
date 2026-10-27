# AI生成
"""`settings` 单行表的列归属护栏（对应 ``app/services/module_settings.py``）。

钉死三件事：

1. **不许有未登记的列**：`settings` 模型里的每一列，要么在 `CORE_SETTINGS_COLUMNS`，
   要么被某个模块在 `MODULE_SETTINGS_OWNERS` 里认领 —— 加一列而不做决定，
   测试立刻红。这就是「大杂烩不再无声变大」的那道闸。
2. **登记表里不许有幽灵列**：反过来，登记表里的每一列都必须在模型上真实存在
   （防「列已删、登记表停在旧值」）。
3. **归属互斥 + 规模冻结**：同一列不许被两个模块同时认领；模块专属列数与逐模块
   列数冻结（40 = 3 + 3 + 2 + 12 + 3 + 17）—— 任何增长都必须是一次**显式决定**。

为什么值得占一个测试：`settings` 是 2026-10-20 自检里「数据层边界最弱」的一处 ——
40 列里 20 列属于 4 个功能模块（investment 3 / wardrobe 3 / reports 2 / todo 12），
任何模块想加设置都要改这张中心表 + 发一次迁移（`0030` 把 `ai_panel_*` 13 列收敛成
`reports_*` 2 列就是活证据）。**物理拆表是下一步**（见
``docs/架构/新增模块清单.md``「已知的结构性欠账」）；在那之前，本测试保证这张表
只能被**显式地**长大。

跑法：``cd backend && python3 tests/module_settings_test.py``
（不起服务、不碰数据库）。
"""

from __future__ import annotations

import pathlib
import re
import sys

BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.db.base import Base  # noqa: E402
import app.db.models  # noqa: E402,F401
from app.services import module_settings as M  # noqa: E402

_passed = 0
_failed: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global _passed
    if ok:
        _passed += 1
        print(f"  ✅ {name}")
    else:
        _failed.append(f"{name}{(' —— ' + detail) if detail else ''}")
        print(f"  ❌ {name}{(' —— ' + detail) if detail else ''}")


def section(title: str) -> None:
    print()
    print("-" * 62)
    print(f"  {title}")
    print("-" * 62)


def main() -> int:
    print("=" * 62)
    print("  settings 列归属护栏（app/services/module_settings.py）")
    print("=" * 62)

    settings_cols = {c.name for c in Base.metadata.tables["settings"].columns}
    ledger_cols = {c.name for c in Base.metadata.tables["ledger_settings"].columns}

    section("1. 搬迁已落地：模块键**不在**用户级 settings 上")
    # 2026-10-21（0031 迁移）：20 个模块键搬到账本级 ledger_settings.module_settings。
    # 这条断言就是「搬迁真的做完了」的判据 —— 只要 settings 上还留着任何一个模块列，
    # 就说明模型与迁移分叉了（多账本共享配置的 bug 会原样复活）。
    leaked = sorted(M.MODULE_SETTINGS_COLUMNS & settings_cols)
    check("settings 上没有任何模块键（都搬走了）", not leaked,
          f"仍残留：{leaked}（模型与 0031 迁移分叉了）")
    check("ledger_settings 有 module_settings 列", "module_settings" in ledger_cols,
          f"实际列：{sorted(ledger_cols)}")
    check("settings 的列**恰好**等于核心列集合", settings_cols == M.CORE_SETTINGS_COLUMNS,
          f"多出={sorted(settings_cols - M.CORE_SETTINGS_COLUMNS)} "
          f"缺失={sorted(M.CORE_SETTINGS_COLUMNS - settings_cols)}")

    section("2. 归属登记完整 + 互斥")
    dupes = []
    seen: dict[str, str] = {}
    for module, keys in M.MODULE_SETTINGS_OWNERS.items():
        for k in keys:
            if k in seen:
                dupes.append(f"{k}: {seen[k]} 与 {module}")
            seen[k] = module
    check("同一键不被两个模块认领", not dupes, f"重复={dupes}")
    check("核心键与模块键不相交",
          not (M.CORE_SETTINGS_COLUMNS & M.MODULE_SETTINGS_COLUMNS),
          f"交集={sorted(M.CORE_SETTINGS_COLUMNS & M.MODULE_SETTINGS_COLUMNS)}")
    check("owner_of 与登记表一致",
          all(M.owner_of(k) == m for m, keys in M.MODULE_SETTINGS_OWNERS.items() for k in keys)
          and all(M.owner_of(k) == "core" for k in M.CORE_SETTINGS_COLUMNS)
          and M.owner_of("不存在的键") is None)

    section("3. 规模冻结（增长必须是一次显式决定）")
    # 20 → 18：0032 迁移删掉了两个**从未被读写的残留列** ——
    #   · accounting_standard（准则镜像，权威在 Ledger.accounting_standard）；
    #   · ledger_id（批量加列残留；删它让 ledgers.py 的 LEDGER_CASCADE_SKIP 豁免名单清空）。
    # 18 → 19：0033 迁移加了 nav_groups（左侧菜单分组定义，用户级界面偏好）。
    # 19 → 16：0034 迁移把 nav_order / nav_hidden / nav_groups 从用户级搬到账本级
    #   （每本账有自己的菜单分组与顺序），核心列减 3；模块键加 3。
    # 这个数**变小是预期的**（是清理，不是丢功能）：若它再涨回去，先问
    # 「是不是又把某个模块/账本级的配置塞进用户级单行表了」。
    # —— 模块键侧另有一笔账（35 → 36 → 38）：AI 助手的 DeepSeek Harness 由
    #    「子进程 dsh」改为 **ACP over WebSocket** —— 配置面从 4 键
    #    （command / profile / cwd / timeout）换成 5 键
    #    （url / token / cwd / timeout / approval）：驱动方式变了，可配的东西
    #    跟着变。这是一次**等量替换 + 1**，不是「顺手给模块塞了新功能」。
    #    36 → 38（2026-10-21，桥插件升级）：ACP 桥新增**连接级模型路由**
    #    ``?provider=&model=``，于是多出 provider / model 两键 —— 同样是「对端
    #    能力变了，配置面跟着变」，不是模块自己长功能。
    #    38 → 40（2026-10-26，5e01c83「会话超时自动新开」）：ai_assistant 多
    #    ``ai_auto_new_session`` / ``ai_auto_new_session_mins`` 两键（bool 开关
    #    + 分钟阈值，全链路接线：``SettingsPatch`` 契约 → ``_AI_NON_STRING``
    #    归一 → 前端设置页）。落地提交当时没回来改本冻结值 —— 2026-10-27 按
    #    护栏自己的规矩**显式认下**这次增长（不是回退：功能已上线、有覆盖）。
    # —— 外观侧的一笔（2026-10-27，用户需求「外观设置只作用于当前账本」）：
    #    40 → 48 / 16 → 8：**appearance 8 键**（主题 / 强调色 / 壁纸×4 / 涨跌色 /
    #    收支色）随 0038 迁移从用户级 settings 搬到账本级 —— 与 nav 3 键（0034）
    #    同一理由：外观是「这本账的观感」，多本账共享一套必然串台。
    #    这是一次**显式决定**（认增长），不是顺手塞键：迁移回填 + 读取点兜底
    #    + reset_to_demo 保留口径 + 本冻结值 + check_doc_counts 全套同步。
    check("核心列 = 8（用户级 settings 只剩「与账本无关的个人偏好」）",
          len(M.CORE_SETTINGS_COLUMNS) == 8, f"实测 {len(M.CORE_SETTINGS_COLUMNS)}")
    check("模块键 = 48（3 + 3 + 2 + 12 + 3 + 8 + 17）", len(M.MODULE_SETTINGS_COLUMNS) == 48,
          f"实测 {len(M.MODULE_SETTINGS_COLUMNS)}："
          + ", ".join(f"{m}={len(k)}" for m, k in M.MODULE_SETTINGS_OWNERS.items()))
    check("逐模块键数冻结",
          {m: len(k) for m, k in M.MODULE_SETTINGS_OWNERS.items()}
          == {"investment": 3, "wardrobe": 3, "reports": 2, "todo": 12, "nav": 3,
              "appearance": 8, "ai_assistant": 17},
          str({m: len(k) for m, k in M.MODULE_SETTINGS_OWNERS.items()}))
    check("占了模块设置的模块 = 7 个", M.MODULE_SETTINGS_MODULES
          == ("investment", "wardrobe", "reports", "todo", "nav", "appearance", "ai_assistant"),
          str(M.MODULE_SETTINGS_MODULES))

    section("4. 账本级语义：外观按账本取模块键")
    # 迁移搬走的 20 个键（0031）+ nav 3 键（0034）+ 外观 8 键（0038）+ AI 助手 17 键（含 ACP 7 键）
    MOVED_KEYS = frozenset({
        "return_method", "investment_group_ids", "investment_include_ungrouped",
        "wardrobe_photo_size", "wardrobe_photo_matting", "wardrobe_outfit_order",
        "reports_name", "reports_panels", "todo_notify_in_app",
        "notify_bark_enabled", "notify_bark_server", "notify_bark_key",
        "notify_bark_group", "notify_bark_sound", "notify_bark_icon",
        "notify_bark_level", "notify_bark_crypto", "notify_bark_crypto_key",
        "notify_bark_crypto_algo", "notify_bark_crypto_mode"})
    NAV_KEYS = frozenset({"nav_order", "nav_hidden", "nav_groups"})
    #: 外观 8 键（0038 迁移从用户级 settings 搬来；键名 = 原列名）
    APPEARANCE_KEYS = frozenset({
        "theme", "accent", "wallpaper_id", "wallpaper_custom",
        "wallpaper_opacity", "wallpaper_blur", "gain_color", "income_expense_color"})
    #: AI 助手 17 键：LLM 7 键 + 会话 1 键 + ACP 驱动 7 键 + 会话超时自动新开 2 键
    #: （2026-10-21 起驱动方式是 ACP over WebSocket，旧的 dsh 4 键已退役；
    #:  同日桥插件升级后又多了 connection 级路由 2 键；
    #:  2026-10-26 再加 ai_auto_new_session / ai_auto_new_session_mins）
    AI_KEYS = frozenset({
        "ai_framework", "ai_provider", "ai_model", "ai_api_key", "ai_base_url",
        "ai_acp_url", "ai_acp_token", "ai_acp_provider", "ai_acp_model",
        "ai_acp_cwd", "ai_acp_timeout",
        "ai_acp_approval",
        "ai_temperature", "ai_system_prompt", "ai_conversations",
        "ai_auto_new_session", "ai_auto_new_session_mins"})
    check("登记表 = 迁移 20 + nav 3 + 外观 8 + AI 17（共 48，键名 = 原列名）",
          M.MODULE_SETTINGS_COLUMNS == (MOVED_KEYS | NAV_KEYS | APPEARANCE_KEYS | AI_KEYS),
          "键名必须与原列名逐字一致 —— 读取点靠这个「一字不改」")
    # 迁移文件里那 20 个键必须与登记表一致（防两处各写一份）
    mig = (BACKEND / "alembic/versions/0031_ledger_module_settings.py").read_text(encoding="utf-8")
    block = mig.split("MOVED_COLUMNS: tuple[str, ...] = (", 1)[1].split("\n)", 1)[0]
    # 只取引号内的标识符 —— 注释行（`# investment` 之类）必须排除，
    # 否则会把说明文字当键（第一版就是这么错的，本测试自己抓出来了）
    mig_keys = set(re.findall(r'"([a-z_]+)"', block))
    check("0031 迁移的 MOVED_COLUMNS = 0031 搬走的 20 键", mig_keys == MOVED_KEYS,
          f"迁移多出={sorted(mig_keys - MOVED_KEYS)} "
          f"登记表多出={sorted(MOVED_KEYS - mig_keys)}")

    section("5. 文档侧：模块键不许被说成住在用户级 settings（2026-10-21 新增）")

    # 🚨 为什么单列这一节（它是本仓库第一个**文档侧**的语义护栏）：
    # 2026-10-21 的搬迁之后，我用 `check_doc_counts.py` 全绿的前提下手工反查，
    # 仍然抓出 **14 处**过时文档 —— 全是「这一列住在哪张表」这类**叙述性事实**。
    # 原有护栏只管计数与清单完整性，**管不到语义**（`docs/README.md` 自己就写着
    # 「只保证每个东西都被提到，不保证说明与实现一致」）。这一节把那条盲区机器化。
    #
    # 判据：全库 `.md` / `.py` 里凡出现形如 `settings.<模块键>` 或
    # 「settings … 模块键」的写法 ⇒ 报错。**豁免有两种，都必须是本行可见的**：
    #   ① 文件位于 `backend/alembic/versions/` —— 迁移是**历史快照**，
    #      它描述的是「当时往哪张表加了列」，改写它等于伪造历史；
    #   ② 同一行含「历史信号词」（迁移 / 搬 / 原在 / 曾 / 已删 / drop …）
    #      或**强信号词**（账本级 / ledger_settings / module_settings）——
    #      即这一行自己说清了「现在在哪」或「那是过去」。
    #
    # ⚠️ **豁免刻意要求「同一行」**，不放宽到相邻行：宽窗口会让「注入一条真违规」
    # 也被误放行（实测 ±1 行时注入的一条「settings + 模块键」假注释就漏掉了
    # ⇒ 护栏**没牙齿**）。收紧到本行后：注入即报错、全库零假阳性 ——
    # 两个方向都验证过。（⚠️ 本条注释自己也刻意不写出那种字面形式：
    # 本护栏扫的是**整仓文本**，示例里的违规写法会被它自己抓到 —— 实测踩过一次，
    # 那次「报错的是测试文件自己」恰好证明规则在工作。）
    _HIST_WORDS = ("迁移", "搬", "原在", "原先", "曾", "旧", "历史", "改名",
                   "已删", "删除", "drop", "add_column", "drop_column",
                   "0031", "0028", "0030", "0017", "0018", "0008", "0020",
                   "去 AI", "ai_panel")
    _STRONG_WORDS = ("账本级", "ledger_settings", "module_settings")
    _rx_hist = re.compile("|".join(re.escape(w) for w in _HIST_WORDS), re.I)
    _rx_strong = re.compile("|".join(re.escape(w) for w in _STRONG_WORDS))
    _keys_alt = "|".join(sorted(M.MODULE_SETTINGS_COLUMNS))
    _pats = (
        re.compile(r"\bsettings\s*\.\s*(" + _keys_alt + r")\b"),
        re.compile(r"\bSetting\s*\.\s*(" + _keys_alt + r")\b"),
        re.compile(r"\bsettings\b[^\n]{0,40}?\b(" + _keys_alt + r")\b"),
    )
    _SKIP_DIRS = ("/node_modules/", "/.git/", "__pycache__", "/data/", "/.venv/")
    repo_root = BACKEND.parent
    offenders: list[str] = []
    exempted = 0
    for path in sorted(list(repo_root.rglob("*.md")) + list(repo_root.rglob("*.py"))):
        rel = str(path.relative_to(repo_root))
        if any(d in "/" + rel for d in _SKIP_DIRS):
            continue
        if rel.startswith("backend/alembic/versions/"):
            continue                      # ① 迁移 = 历史快照
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:                 # noqa: BLE001 —— 二进制 / 权限问题直接跳过
            continue
        for lineno, line in enumerate(text.split("\n"), 1):
            for pat in _pats:
                m = pat.search(line)
                if not m:
                    continue
                # ② 本行自证：讲历史 或 明确指向账本级
                if _rx_hist.search(line) or _rx_strong.search(line):
                    exempted += 1
                else:
                    offenders.append(f"{rel}:{lineno} [{m.group(1)}]")
                break
    check("全库没有把模块键说成住在用户级 settings 的表述", not offenders,
          ("；".join(offenders[:5]) + (" …" if len(offenders) > 5 else "")
           + "（改文件，或在该行写明「账本级 / 迁移搬走」）") if offenders else "")
    # 反向哨兵：豁免数掉到 0 说明扫描失效（正则坏了 / 目录换了），而不是「文档变干净了」
    check("文档扫描确实在工作（豁免数 > 0）", exempted > 0,
          f"豁免数 {exempted} —— 为 0 说明扫描没生效，请检查正则与目录")

    print()
    print("=" * 62)
    print(f"  通过 {_passed} 项 / 失败 {len(_failed)} 项")
    print("=" * 62)
    if _failed:
        for item in _failed:
            print(f"  ✗ {item}")
        print("FAILED")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())