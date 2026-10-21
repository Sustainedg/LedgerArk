# AI生成
"""**AI 框架可扩展性护栏**（对应 ``app/modules/ai_assistant/services/frameworks.py``）。

它守的是什么
------------
「加一个 Agent 框架」（如 hermes）在**执行层**是零路由改动的 —— 路由只认注册表
（``runner_for``）。但在**设置层**，这个仓库刻意把每个设置键类型化，于是同一个键名
要在几处各登记一遍：``SettingsPatch`` / 归一表 / 序列化下发 / ``MODULE_SETTINGS_OWNERS``。
手写清单漏掉一处的表现**全是静默的**：

  · 漏 ``SettingsPatch``  ⇒ 前端的值被 ``extra="forbid"`` 422 掉（还算好，会报）
  · 漏 ``MODULE_SETTINGS_OWNERS`` ⇒ 值落进用户级设置 / 或干脆写不进
  · 漏归一 ⇒ 空串没归成 None、长度没夹（粘 10 万字符那天才发作）
  · 漏下发 ⇒ **输入框回填空白**，接口 200

本测试把这几处互相钉住：**注册表声明了哪些字段，其余几处就必须都有**。
漏登记会在这里直接红，并指名道姓说漏了哪个键、该去哪补 —— 而不是等用户
「填了却不生效」。

跑法：``cd backend && python3 tests/ai_framework_test.py``（不起服务、不碰数据库），
或直接 ``pytest tests/ai_framework_test.py``。
"""

from __future__ import annotations

import os
import pathlib
import sys
import tempfile

BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# ==================================================================
# 🚨 **必须在 import 任何 app.* 之前**把库指到临时处。
#
# 本测试自己**不需要数据库**（纯静态检查），但它的导入链会带出
# ``app.core.config`` → ``app.db.engine`` —— 而 ``settings`` / ``db`` 都是
# **import 时载入的模块级单例**：一旦以真实配置载入，本进程里所有后继测试都
# **再也改不掉**（它们用 ``os.environ.setdefault('LEDGER_CONFIG_PATH', ...)``，
# 而引擎已经建好了）。后果是**其它测试脚本把夹具写进用户的真实
# ``data/ledger.db``** —— 且全程不报错。实测踩过：本文件按字母序排在
# ``attachment_cache_test.py`` 之前，一次 ``pytest tests/`` 往真实库塞进了
# 22 个账号、而 64 项断言全绿。
#
# 实现收口在 tests/_tmpdb.py（pytest 侧还有 conftest.py 兜底）。
# ==================================================================
from _tmpdb import ensure_temp_db_env  # noqa: E402

ensure_temp_db_env()

from pydantic.alias_generators import to_camel  # noqa: E402

from app.modules.ai_assistant.services import frameworks as F  # noqa: E402
from app.schemas.contracts import SettingsPatch  # noqa: E402
from app.services import ledger as L  # noqa: E402
from app.services import module_settings as M  # noqa: E402
from app.services import serializers as S  # noqa: E402

#: 前端 ``renderField`` 支持、且框架可以声明的字段类型
_FIELD_TYPES = {"text", "password", "number"}
#: 框架条目**必须**声明的契约键（漏了就无法被路由/编排正确驱动）
_REQUIRED_ENTRY_KEYS = (
    "id", "label", "kind", "tools", "summary", "fields",
    "runner", "tester", "configured", "assistant_persistence",
)


def _stub_row():
    """一个「所有设置列都是 None」的假设置行，专供 ``settings_out`` 用。

    只为验证「某个键会不会被下发」—— 不碰数据库，也不需要真实账本。
    """
    class _Row:
        pass

    row = _Row()
    for col in (M.CORE_SETTINGS_COLUMNS | M.MODULE_SETTINGS_COLUMNS):
        setattr(row, col, None)
    return row


def _declared_field_keys() -> list[tuple[str, str]]:
    """``[(框架 id, 字段键)]`` —— 注册表里声明过的全部框架字段键。"""
    out: list[tuple[str, str]] = []
    for f in F.FRAMEWORKS:
        for field in f.get("fields") or []:
            out.append((f["id"], field.get("key", "")))
    return out


# ------------------------------------------------------------------
# 一、框架条目本身的契约完整
# ------------------------------------------------------------------
def test_每个框架条目都声明了完整契约() -> None:
    for f in F.FRAMEWORKS:
        missing = [k for k in _REQUIRED_ENTRY_KEYS if k not in f]
        assert not missing, f"框架 {f.get('id')!r} 缺契约键：{missing}"


def test_框架_id_唯一且非空() -> None:
    ids = [f["id"] for f in F.FRAMEWORKS]
    assert all(ids), "存在空 id 的框架条目"
    dupes = {i for i in ids if ids.count(i) > 1}
    assert not dupes, f"框架 id 重复：{sorted(dupes)}"


def test_每个框架的驱动都能解析到真正的函数() -> None:
    """``runner_for`` / ``tester_for`` 会把「模块名.函数名」延迟解析成可调用对象。

    解析不了（模块名写错 / 函数不存在）⇒ 这个框架一被选中就在运行时炸，
    所以在这里就用真实解析把它钉住。
    """
    for f in F.FRAMEWORKS:
        runner = F.runner_for(f["id"])
        tester = F.tester_for(f["id"])
        assert callable(runner), f"{f['id']} 的 runner 不是可调用对象"
        assert callable(tester), f"{f['id']} 的 tester 不是可调用对象"


def test_未声明_落库责任_的框架会被启动期护栏拒绝() -> None:
    """``assistant_persistence`` 漏声明的后果是「回复看得见、刷新就没了」。

    宁可加框架时当场炸 —— 这里验证那道护栏真的在。
    """
    bad = {"id": "_probe_", "label": "x", "kind": "x", "tools": False, "summary": "",
           "fields": [], "runner": ("echo_runner", "stream"),
           "tester": ("echo_runner", "test"), "configured": lambda cfg: True}
    original = F.FRAMEWORKS
    F.FRAMEWORKS = (*original, bad)
    try:
        raised = False
        try:
            F.runner_for("_probe_")
        except ValueError:
            raised = True
        assert raised, "漏声明 assistant_persistence 的框架没有被拒绝（护栏失效）"
    finally:
        F.FRAMEWORKS = original


# ------------------------------------------------------------------
# 二、注册表声明 ↔ 设置层三处登记，逐项对齐
# ------------------------------------------------------------------
def test_字段键都已被_ai_assistant_认领() -> None:
    unowned = [f"{fid}.{key}" for fid, key in _declared_field_keys()
               if M.owner_of(key) != "ai_assistant"]
    assert not unowned, (
        f"这些框架字段键没登记进 MODULE_SETTINGS_OWNERS['ai_assistant']：{unowned} —— "
        f"去 app/services/module_settings.py 的 ai_assistant 元组里补上")


def test_字段键都在_SettingsPatch_上有类型化声明() -> None:
    missing = [f"{fid}.{key}" for fid, key in _declared_field_keys()
               if key not in SettingsPatch.model_fields]
    assert not missing, (
        f"这些框架字段键在 SettingsPatch 上没有字段：{missing} —— "
        f"去 app/schemas/contracts.py 的 SettingsPatch 里补上（要带 max_length）")


def test_字段键都会被下发给前端() -> None:
    """漏下发的症状是「填了、存了、输入框还是空白」，接口 200。"""
    emitted = S.settings_out(_stub_row())
    missing = [f"{fid}.{key}" for fid, key in _declared_field_keys()
               if to_camel(key) not in emitted]
    assert not missing, (
        f"这些框架字段键没被 settings_out 下发：{missing} —— "
        f"检查 serializers 的 _AI_NOT_SENT / _AI_SPECIAL 例外表，"
        f"以及该键是否登记进了 ai_assistant 归属")


def test_字段都有_label_且类型是前端支持的() -> None:
    for f in F.FRAMEWORKS:
        for field in f.get("fields") or []:
            assert field.get("label"), f"{f['id']} 的字段 {field.get('key')} 缺 label"
            assert field.get("type") in _FIELD_TYPES, (
                f"{f['id']}.{field.get('key')} 的 type={field.get('type')!r} "
                f"不在前端支持的类型 {sorted(_FIELD_TYPES)} 里")


# ------------------------------------------------------------------
# 三、设置层的例外表不许漂移
# ------------------------------------------------------------------
def test_归一表的键都不许是幽灵() -> None:
    """``_AI_LIMITS`` / ``_AI_NON_STRING`` 里出现的键必须真的属于 ai_assistant。"""
    owned = set(M.columns_of("ai_assistant"))
    ghosts = sorted((set(L._AI_LIMITS) | set(L._AI_NON_STRING)) - owned)
    assert not ghosts, (
        f"ledger 的 AI 归一表里有不属于 ai_assistant 的键：{ghosts} —— "
        f"要么删掉、要么在 module_settings 里登记")


def test_每个_ai_键都能经由_SettingsPatch_写入() -> None:
    """登记的每个 AI 键都必须在 ``SettingsPatch`` 上有字段 —— 否则**前端永远写不进去**。

    这一条管的是**全部** AI 键（不只框架字段）：漏一个非框架键（如以后加的
    ``ai_some_switch``）同样是静默失败 —— 前端发它会被 ``extra="forbid"`` 422 掉，
    或者用户根本找不到入口去设它。
    """
    missing = [k for k in M.columns_of("ai_assistant")
               if k not in SettingsPatch.model_fields]
    assert not missing, (
        f"这些已登记的 AI 键在 SettingsPatch 上没有字段：{missing} —— "
        f"去 app/schemas/contracts.py 的 SettingsPatch 里补上")


def test_非字符串键必须显式声明() -> None:
    """``_AI_NON_STRING`` 的作用是「别拿字符串归一去套它」。

    反过来看：任何**不是字符串**的 AI 键若忘了登记，就会在更新设置时被
    ``str()`` 改写（例如把 ``0.7`` 变成 ``"0.7"``、或把列表变成字符串的 repr）——
    类型悄悄变了、不报错。这里把当前的非字符串键钉住。
    """
    assert set(L._AI_NON_STRING) <= set(M.columns_of("ai_assistant")), (
        f"_AI_NON_STRING 里有不属于 ai_assistant 的键："
        f"{sorted(set(L._AI_NON_STRING) - set(M.columns_of('ai_assistant')))}")
    # 已知的非字符串键（新增非字符串键时必须连着改这里 —— 显式决定）
    assert {"ai_temperature", "ai_dsh_timeout", "ai_conversations"} <= set(L._AI_NON_STRING), (
        "ai_temperature / ai_dsh_timeout / ai_conversations 必须在 _AI_NON_STRING 里，"
        "否则会被字符串归一改写类型")


def test_序列化例外表里的键都属于_ai_assistant() -> None:
    owned = set(M.columns_of("ai_assistant"))
    ghosts = sorted((set(S._AI_NOT_SENT) | set(S._AI_SPECIAL)) - owned)
    assert not ghosts, f"serializers 的 AI 例外表里有不属于 ai_assistant 的键：{ghosts}"


def test_除例外外的_ai_键都必须被下发() -> None:
    """反向守：登记了却没下发（又不在例外表里）就是「输入框回填空白」。"""
    emitted = S.settings_out(_stub_row())
    missing = [k for k in M.columns_of("ai_assistant")
               if k not in S._AI_NOT_SENT and k not in S._AI_SPECIAL
               and to_camel(k) not in emitted]
    assert not missing, f"这些已登记的 AI 键没下发：{missing}"


# ------------------------------------------------------------------
# 独立跑法（与仓库里其它护栏脚本一致）
# ------------------------------------------------------------------
_STANDALONE = [
    test_每个框架条目都声明了完整契约,
    test_框架_id_唯一且非空,
    test_每个框架的驱动都能解析到真正的函数,
    test_未声明_落库责任_的框架会被启动期护栏拒绝,
    test_字段键都已被_ai_assistant_认领,
    test_字段键都在_SettingsPatch_上有类型化声明,
    test_字段键都会被下发给前端,
    test_字段都有_label_且类型是前端支持的,
    test_归一表的键都不许是幽灵,
    test_每个_ai_键都能经由_SettingsPatch_写入,
    test_非字符串键必须显式声明,
    test_序列化例外表里的键都属于_ai_assistant,
    test_除例外外的_ai_键都必须被下发,
]


def main() -> int:
    print("=" * 62)
    print("  AI 框架可扩展性护栏（app/modules/ai_assistant）")
    print("=" * 62)
    passed = 0
    failed: list[str] = []
    for fn in _STANDALONE:
        try:
            fn()
            passed += 1
            print(f"  ✅ {fn.__name__}")
        except AssertionError as exc:
            failed.append(f"{fn.__name__} —— {exc}")
            print(f"  ❌ {fn.__name__} —— {exc}")
    print()
    print("=" * 62)
    print(f"  通过 {passed} 项 / 失败 {len(failed)} 项")
    print("=" * 62)
    if failed:
        for item in failed:
            print(f"  ✗ {item}")
        print("FAILED")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
