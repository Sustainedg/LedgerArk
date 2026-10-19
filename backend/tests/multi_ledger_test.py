#!/usr/bin/env python3
"""多账本骨架回归：新建账本必须开箱自带骨架，新增分类必须看得见（2026-10-14 实测缺陷）。

背景
----
播种实体的 id 一度只带 **用户** 后缀（``root_expense__u_<uid>``），而「这个 id 有没有
已经建过」的判据走的是 ``session.get()`` —— **全局主键查，不认账本过滤**。两者叠起来
产生一个静默失败：

* 第一本账本播种后，``root_expense__u_<uid>`` 等 id 已存在且**属于第一本账本**；
* 第二本账本播种时逐个 ``continue`` ⇒ 五个根科目、系统科目、分类树、默认分组 / 标签 /
  对象**一个都没长出来**；
* 用户在第一本账本的空壳里新增分类：前端找不到本账本的根 ⇒ 传空 ``parentId``；
  后端兜底 ``root_id_for(...)`` 算出的却是**第一本账本**的根，而当时的存在性校验
  也放过了它（同一个 ``session.get()`` 缺陷）⇒ 新分类成了「父指针指向别的账本」的
  悬空节点。

**症状就是用户报的那句话：「提示新增了，但实际看不到」。** ``/api/accounts`` 其实
返回了那个分类，但视图是按根科目渲染树的 —— 根不在本账本，它永远画不出来。

本测试钉死四件事
----------------
1. ``POST /api/ledgers`` 建出来的第二本账本**立刻**有 5 个根科目 + 系统科目 + 分类树
   （不是「重启后由骨架回填补上」—— 回填只救存量空账本，救不了新建这条路）；
2. 两本账本的科目 id **完全不相交**，且各自的作用域后缀互不出现（种子实体带
   ``__l_<账本>``，用户手建的科目走随机 id、本来就不带后缀）；
3. 在新账本里新增收支分类 → 可见、且父指针指向**本账本**的根；
4. 拿别的账本的科目当 ``parentId`` → 400（不能静默接受）。

用法（不需要起服务）::

    cd backend && python tests/multi_ledger_test.py
    cd backend && python tests/multi_ledger_test.py --keep   # 保留临时目录

⚠️ 与 ``smoke_test.py`` / ``attachment_cache_test.py`` 同一套纪律：
**绝不碰 ``data/ledger.db``** —— 复制 ``config.yaml`` 到临时目录、改写其中的
``sqlite.path``，用 ``LEDGER_CONFIG_PATH`` 指过去，跑完删掉临时目录。

为什么用 ``setdefault`` 而不是无条件覆盖 ``LEDGER_CONFIG_PATH``：``settings`` 是
**import 时载入的快照**，同一进程里第二个这么写的测试模块只会改变量、改不动已经
建好的引擎 —— 那样两边的测试会各以为自己在用自己的临时库，实际共用同一个。
``attachment_cache_test`` 已经先设过就沿用它（本来就是临时库），否则自己建一个。
"""
from __future__ import annotations

import atexit
import os
import pathlib
import shutil
import sys
import tempfile
import uuid

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

# ==================================================================
# 临时实例（这一段存在的唯一理由是「别把真实账本卷进来」）
# ==================================================================
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-multi-"))
_KEEP = "--keep" in sys.argv


def _make_config(tmp: pathlib.Path) -> pathlib.Path:
    """复制 config.yaml，只改 sqlite.path 指向临时库（判据同 smoke_test）。"""
    out: list[str] = []
    for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
        if line.startswith("    path: ../data/ledger.db"):
            out.append(f"    path: {(tmp / 'multi.db').as_posix()}")
        else:
            out.append(line)
    cfg = tmp / "config.yaml"
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
    if (tmp / "multi.db").as_posix() not in cfg.read_text(encoding="utf-8"):
        raise SystemExit(
            "临时配置没写进 sqlite 路径（config.yaml 的 database.sqlite.path 变了？）"
        )
    return cfg


if "LEDGER_CONFIG_PATH" not in os.environ:
    os.environ["LEDGER_CONFIG_PATH"] = str(_make_config(_TMP))
    for _key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        os.environ.pop(_key, None)
    _OWNS_TMP = True
else:
    # 同进程里已经有测试模块配过临时库，沿用它 —— 别改（见模块文档）
    _OWNS_TMP = False
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}"
          + (f" —— {detail}" if detail and not cond else ""))


def _cleanup() -> None:
    if _OWNS_TMP and _TMP.exists() and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)
    if _OWNS_TMP:
        print(f"  临时目录：{_TMP}（{'保留（--keep）' if _KEEP else '已删除'}）")


atexit.register(_cleanup)


# ==================================================================
# 工具
# ==================================================================
def _roots(accounts: list[dict]) -> dict[str, dict]:
    """按 ``meta_data.root`` 取根科目 —— 判据与前端 ``rootIdOfNature`` 同源。"""
    return {a["nature"]: a for a in accounts
            if (a.get("metaData") or {}).get("root")}


def _suffix(acc: dict) -> str:
    """播种实体的作用域 token（``__`` 后的那截）。

    🚨 **只有播种出来的实体带后缀**（``root_expense__l_xxx``）；用户手建的科目 / 分类
    走随机 id（``a_7fk2...``），本来就没有后缀 —— 它们是全局唯一的，不需要作用域。
    因此「某某的后缀必须是本账本」这种断言只能对**播种实体**用；对手建实体该断言的是
    「它的 id 不沾别的账本的作用域」。写错过一次。
    """
    return acc["id"].split("__")[-1] if "__" in acc["id"] else ""


def _tokens(accounts: list[dict]) -> set[str]:
    """这批科目里出现过的**作用域 token** 集合（只取带 ``__`` 的）。"""
    return {_suffix(a) for a in accounts if "__" in a["id"]}


def test_multi_ledger_skeleton_and_scope() -> None:
    """新建账本开箱自带骨架；新增分类可见；跨账本父指针被拒。"""
    tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False

        r = c.post("/api/auth/register",
                   json={"username": f"mlt{tag}", "password": "pass1234"})
        assert r.status_code in (200, 201), (r.status_code, r.text[:400])
        body = r.json()
        token = body.get("token") or body.get("accessToken")
        assert token, f"注册没回令牌：{body}"
        H = {"Authorization": f"Bearer {token}"}

        # ---------- §1 全新用户的默认（演示）账本本身必须是完整的 ----------
        leds = c.get("/api/ledgers", headers=H).json()["ledgers"]
        assert leds, "新用户连一本账本都没有"
        demo = leds[0]["id"]
        acc_demo = c.get("/api/accounts", headers=H).json()
        roots_demo = _roots(acc_demo)
        check("§1 默认账本有五个根科目",
              set(roots_demo) == {"asset", "liability", "equity", "income", "expense"},
              f"实际 {sorted(roots_demo)}")
        check("§1 默认账本有系统科目（gl_*）",
              any(a["id"].startswith("gl_") for a in acc_demo))
        check("§1 默认账本的作用域后缀带自己的账本",
              _tokens(acc_demo) == {demo.replace("led_", "l_")},
              f"实际 {sorted(_tokens(acc_demo))}")

        # ---------- §2 新建第二本账本：开箱必须自带骨架（这就是原来的缺陷点） ----------
        r = c.post("/api/ledgers", headers=H,
                   json={"name": "日常", "kind": "personal", "baseCurrency": "CNY"})
        assert r.status_code == 200, (r.status_code, r.text[:400])
        new = r.json()["ledger"]["id"]
        assert new != demo
        c.put(f"/api/ledgers/default/{new}", headers=H)

        acc_new = c.get("/api/accounts", headers=H).json()
        roots_new = _roots(acc_new)
        check("§2 新建账本立刻有五个根科目（不是重启后才补）",
              set(roots_new) == {"asset", "liability", "equity", "income", "expense"},
              f"实际 {sorted(roots_new)} / 共 {len(acc_new)} 科目")
        check("§2 新建账本有系统科目（gl_*）",
              any(a["id"].startswith("gl_") for a in acc_new))
        check("§2 新建账本有分类树（不只是空壳）",
              len(acc_new) > 5, f"只有 {len(acc_new)} 个科目")

        # ---------- §3 两本账本的科目 id 必须完全不相交 ----------
        ids_demo = {a["id"] for a in acc_demo}
        ids_new = {a["id"] for a in acc_new}
        overlap = ids_demo & ids_new
        check("§3 两本账本的科目 id 不相交", not overlap, f"重叠 {sorted(overlap)[:5]}")
        check("§3 新账本的播种科目后缀全部带自己的账本",
              _tokens(acc_new) == {new.replace("led_", "l_")},
              f"实际 {sorted(_tokens(acc_new))}")

        # ---------- §4 新增收支分类：必须可见且落在本账本的根下 ----------
        for nature, name in (("expense", f"测试支出{tag}"), ("income", f"测试收入{tag}")):
            pid = roots_new[nature]["id"]
            r = c.post("/api/accounts", headers=H,
                       json={"name": name, "nature": nature, "type": "none",
                             "currency": "CNY", "parentId": pid})
            assert r.status_code in (200, 201), (nature, r.status_code, r.text[:300])

        acc_after = c.get("/api/accounts", headers=H).json()
        by_name = {a["name"]: a for a in acc_after}
        demo_token = demo.replace("led_", "l_")
        for nature, name in (("expense", f"测试支出{tag}"), ("income", f"测试收入{tag}")):
            got = by_name.get(name)
            check(f"§4 新增的 {nature} 分类可见", got is not None)
            if got is None:
                continue
            check(f"§4 新增的 {nature} 分类父指针指向本账本的根",
                  got.get("parentId") == roots_new[nature]["id"],
                  f"实际 {got.get('parentId')} / 期望 {roots_new[nature]['id']}")
            check(f"§4 新增的 {nature} 分类 id 不沾别的账本",
                  _suffix(got) != demo_token and got["id"] not in ids_demo,
                  f"实际 {got['id']}")
            # 它必须真的能画进树里：根可达 ⇒ 父指针在本账本的科目集合内
            check(f"§4 新增的 {nature} 分类挂在可渲染的树上",
                  got.get("parentId") in {a["id"] for a in acc_after})

        # ---------- §5 不传 parentId 时，兜底也必须是本账本的根 ----------
        r = c.post("/api/accounts", headers=H,
                   json={"name": f"无父支出{tag}", "nature": "expense",
                         "type": "none", "currency": "CNY"})
        assert r.status_code in (200, 201), (r.status_code, r.text[:300])
        orphan = next((a for a in c.get("/api/accounts", headers=H).json()
                       if a["name"] == f"无父支出{tag}"), None)
        check("§5 不传 parentId 也不会落到别的账本",
              orphan is not None and orphan.get("parentId") == roots_new["expense"]["id"],
              f"实际 {orphan and orphan.get('parentId')} / 期望 {roots_new['expense']['id']}")

        # ---------- §6 跨账本父指针必须被拒（不能静默成功） ----------
        foreign = roots_demo["expense"]["id"]
        r = c.post("/api/accounts", headers=H,
                   json={"name": f"跨界{tag}", "nature": "expense", "type": "none",
                         "currency": "CNY", "parentId": foreign})
        check("§6 拿别的账本的科目当 parentId 被拒（400）",
              r.status_code == 400, f"实际 {r.status_code} {r.text[:200]}")

        # ---------- §7 切回演示账本：不能被串味 ----------
        c.put(f"/api/ledgers/default/{demo}", headers=H)
        names_demo = {a["name"] for a in c.get("/api/accounts", headers=H).json()}
        check("§7 演示账本里没有第二本账本的分类",
              not any(n.startswith(("测试支出", "测试收入", "无父支出", "跨界"))
                      for n in names_demo),
              f"串味 {sorted(n for n in names_demo if '测试' in n or '跨界' in n)}")
        check("§7 演示账本科目数没被改动",
              len(c.get("/api/accounts", headers=H).json()) == len(acc_demo))
        check("§7 演示账本里没有出现第二本账本的作用域",
              new.replace("led_", "l_") not in _tokens(
                  c.get("/api/accounts", headers=H).json()))


def test_ensure_ledger_skeletons_is_idempotent() -> None:
    """骨架回填补丁必须幂等：账本已有根科目时**一个都不能再种**。

    判据取「有没有根科目」而不是「有没有科目」—— 后者会把「用户在第一本账本的空壳里
    手建了几个分类、根还没长出来」的账本漏掉，而那正是本次缺陷的现场。
    重复播种的后果比缺根科目更糟：两套并存的根科目，树会画出两份。
    """
    from sqlalchemy import select

    from app.db.engine import db as engine
    from app.db.models import Ledger
    from app.repositories.repos import Repositories
    from app.services.seed import ensure_ledger_skeletons, repair_cross_ledger_parents

    with TestClient(app):           # 借 lifespan 保证建表 + 迁移已完成
        pass

    with engine.transaction() as s:
        assert ensure_ledger_skeletons(s) == 0, "健康的库不该被回填"
        assert repair_cross_ledger_parents(s) == 0, "健康的库不该有悬空父指针"

    with engine.transaction() as s:
        for L in s.execute(select(Ledger)).scalars().all():
            accounts = Repositories(s, user_id=L.owner_user_id,
                                    ledger_id=L.id).accounts.list()
            roots = [a for a in accounts if (a.meta_data or {}).get("root")]
            assert len(roots) == 5, (L.id, [a.id for a in roots])
            own = {a.id for a in accounts}
            dangling = [a for a in accounts if a.parent_id and a.parent_id not in own]
            assert not dangling, (L.id, [a.id for a in dangling])


def test_module_overrides_are_per_ledger() -> None:
    """模块开关必须**每账本独立**（2026-10-19 修复的跨账本串台 bug）。

    曾经的存储是 ``settings.module_overrides`` —— 那是**用户级单行表**，于是：

    * 企业账本里关一个模块 ⇒ 个人账本跟着消失（用户报告的原话）；
    * 新建一本「默认全关」的账本 ⇒ 其它账本刚开的模块被顺手关掉；
    * 演示账本播种「全开」 ⇒ 覆盖用户在别的账本里做的任何关停。

    修复后覆盖存 ``ledger_settings``（每账本一行）。这里钉死四件事：

    1. 在账本 A 关掉的模块，账本 B 里原样开着（双向都验）；
    2. 新建账本写「默认全关」不影响既有账本；
    3. ``/api/meta`` 的 modules（前端菜单的真相源）在两本账本里各自正确；
    4. 底层存储真的分了行：``ledger_settings`` 每账本恰好一行，且
       ``settings`` 表里不再有 module_overrides 列（0028 已 DROP）。
    """
    with TestClient(app) as c:
        # 注册 → 两本演示账本（个人 + 企业，均默认全模块开）
        r = c.post("/api/auth/register", json={
            "username": "iso", "password": "iso12345", "displayName": "隔离测试",
        })
        token = (r.json().get("token")
                 or c.post("/api/auth/login", json={
                     "username": "iso", "password": "iso12345"}).json()["token"])
        H = {"Authorization": f"Bearer {token}"}

        ledgers = c.get("/api/ledgers", headers=H).json()["ledgers"]
        ent = next(l["id"] for l in ledgers if l["kind"] == "enterprise")
        per = next(l["id"] for l in ledgers if l["kind"] == "personal")

        def states_of(ledger_id: str) -> dict[str, bool]:
            c.put(f"/api/ledgers/default/{ledger_id}", headers=H)
            return {m["id"]: m["running"]
                    for m in c.get("/api/modules", headers=H).json()["modules"]}

        # 通用模块（两类账本都可见、非系统级）：拿它做开关载体
        before_ent = states_of(ent)
        before_per = states_of(per)
        probe = next(mid for mid in before_ent
                     if mid in before_per and before_ent[mid] and before_per[mid])
        check("§iso 前置：两本账本里探针模块都开着", bool(before_ent[probe]) and bool(before_per[probe]))

        # ---- 1. 企业账本里关掉，个人账本不受影响 ----
        c.put(f"/api/ledgers/default/{ent}", headers=H)
        r = c.put("/api/modules", headers=H, json={"name": probe, "enabled": False})
        check("§iso 企业账本关模块成功", r.status_code == 200 and r.json()["changed"])
        after_per = states_of(per)
        check("§iso 个人账本不受企业账本关停影响（探针仍开）",
              bool(after_per[probe]),
              f"probe={probe} 个人账本 running={after_per[probe]}")

        # ---- 反向：个人账本关另一个模块，企业账本不受影响 ----
        probe2 = next((mid for mid in after_per
                       if mid != probe and mid in before_ent and after_per[mid]), None)
        if probe2:
            c.put(f"/api/ledgers/default/{per}", headers=H)
            c.put("/api/modules", headers=H, json={"name": probe2, "enabled": False})
            ent_now = states_of(ent)
            check("§iso 企业账本不受个人账本关停影响",
                  bool(ent_now[probe2]),
                  f"probe2={probe2} 企业账本 running={ent_now[probe2]}")
        else:
            check("§iso 企业账本不受个人账本关停影响（无可第二探针，跳过）", True)

        # ---- 2. 新建「默认全关」的账本，不动既有账本 ----
        c.put(f"/api/ledgers/default/{per}", headers=H)
        c.put("/api/modules", headers=H, json={"name": probe, "enabled": True})  # 个人账本重新打开
        r = c.post("/api/ledgers", headers=H, json={
            "name": "第三本", "kind": "personal", "baseCurrency": "CNY"})
        check("§iso 新建第三本账本", r.status_code == 200)
        third = r.json()["ledger"]["id"]
        third_states = states_of(third)
        check("§iso 新账本默认全关（通用模块 OFF）",
              not third_states.get(probe, True),
              f"probe={probe} 新账本 running={third_states.get(probe)}")
        per_again = states_of(per)
        check("§iso 新账本的默认值没有波及个人账本（探针仍开）",
              bool(per_again[probe]),
              f"个人账本 running={per_again.get(probe)}")

        # ---- 3. /api/meta 的 modules 与 /api/modules 同源同值 ----
        c.put(f"/api/ledgers/default/{per}", headers=H)
        meta_per = c.get("/api/meta", headers=H).json()["modules"]
        c.put(f"/api/ledgers/default/{ent}", headers=H)
        meta_ent = c.get("/api/meta", headers=H).json()["modules"]
        check("§iso meta（个人账本）探针开", bool(meta_per.get(probe)))
        check("§iso meta（企业账本）探针关", not meta_ent.get(probe, True))

        # ---- 4. 存储层：每账本一行；settings 不再有该列 ----
        from sqlalchemy import inspect as sa_inspect, select

        from app.db.engine import db as engine
        from app.db.models import Ledger, LedgerSetting, Setting

        with engine.transaction() as s:
            rows = list(s.execute(select(LedgerSetting)).scalars().all())
            by_ledger: dict[str, int] = {}
            for row in rows:
                by_ledger[row.ledger_id] = by_ledger.get(row.ledger_id, 0) + 1
            mine = [l.id for l in s.execute(select(Ledger)).scalars().all()]
            check("§iso ledger_settings 每账本至多一行",
                  all(n == 1 for n in by_ledger.values()),
                  f"行分布={by_ledger}")
            # 三本账本（个人演示 / 企业演示 / 第三本）都写过覆盖
            check("§iso 至少三本账本各有自己的覆盖行",
                  len([l for l in mine if l in by_ledger]) >= 3,
                  f"有覆盖行的账本数={len([l for l in mine if l in by_ledger])}")
            cols = [c_col["name"] for c_col in
                    sa_inspect(s.get_bind()).get_columns("settings")]
            check("§iso settings 表不再有 module_overrides 列",
                  "module_overrides" not in cols, f"columns={cols}")
            # 静态检查：Setting 模型也不再声明该属性（防有人加回来）
            check("§iso Setting 模型不再声明 module_overrides",
                  not hasattr(Setting, "module_overrides"))


def _main() -> int:
    print("=== §多账本骨架回归 ===")
    test_multi_ledger_skeleton_and_scope()
    test_ensure_ledger_skeletons_is_idempotent()
    test_module_overrides_are_per_ledger()
    print(f"\n通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", *FAIL, sep="\n  - ")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
