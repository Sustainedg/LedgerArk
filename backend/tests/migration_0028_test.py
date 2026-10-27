#!/usr/bin/env python3
"""0028 迁移专项测试：per-ledger 模块开关搬迁的**老库升级路径**。

smoke / multi_ledger / enterprise 那些套件全是**全新库**（迁移链从头跑到
head，0028 的回填分支天然空转），永远走不到「老列里有数据 → 回填 →
DROP」这条路。本测试专钉它：

1. 建一个只升到 **0027** 的库（老 schema：``settings.module_overrides`` 还在）；
2. 手工造一个「老用户」：一行 settings 带 module_overrides JSON + 两本账本；
3. 跑 **0028**；
4. 断言：
   * 两本账本各有一行 ``ledger_settings``，内容与老 JSON **逐字一致**（保持
     迁移前「所有账本看到同一份状态」的现状语义）；
   * ``settings.module_overrides`` 列已被 DROP（模型与库对齐，不留双真相源）；
   * ``users.module_permissions`` 等**别的** JSON 列没被误伤；
   * 迁移幂等：重复跑 0028 的 downgrade→upgrade 不炸、数据不丢。

用法（不需要起服务，也不碰 data/ledger.db）::

    cd backend && python tests/migration_0028_test.py
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, inspect, text  # noqa: E402
from sqlalchemy import text as _text  # noqa: E402

PASS, FAIL = [], []


def _insert_settings(s, user_id: str, overrides_json: str | None) -> None:
    """按 0027 schema 造一行 settings —— 那张表一串 NOT NULL 无默认值的列
    （且随版本还在增减），裸 INSERT 会撞约束。这里**从当前 ORM 模型的
    ``Setting.defaults()`` 取默认值**，再按库里实际存在的列交集拼 INSERT ——
    列再怎么变，这条测试都不用跟着改。"""
    from sqlalchemy import inspect as _inspect

    from app.db.models import Setting

    defaults = Setting.defaults()
    fixed = {"user_id": user_id, "module_overrides": overrides_json}
    # 0027 库的列清单（inspect 一次，避免手抄漂移）。
    # ``s`` 是 Connection（engine.begin() 里的），直接传给 inspect 即可。
    cols = [c["name"] for c in _inspect(s).get_columns("settings")]
    names = [c for c in cols if c in defaults or c in fixed]
    values = [fixed.get(c, defaults.get(c)) for c in names]
    ph = ", ".join(":p%d" % i for i in range(len(names)))
    s.execute(_text(
        f"INSERT INTO settings ({', '.join(names)}) VALUES ({ph})"
    ), {f"p{i}": v for i, v in enumerate(values)})


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}"
          + (f" —— {detail}" if detail and not cond else ""))


def _cfg():
    from app.db.migrations import _config
    return _config()


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-mig0028-"))
    url = f"sqlite+pysqlite:///{tmp / 'old.db'}"
    engine = create_engine(url)
    cfg = _cfg()
    # 钉住本测试用的库：alembic 的 env.py 从哪儿拿 URL？
    # —— db/migrations._config() 读 alembic.ini；env.py 通常看 URL 配置项或
    #    环境变量。这里用环境变量 LEDGER_DB_URL 覆盖（与 smoke 套件同一姿势）。
    import os
    os.environ["LEDGER_DB_URL"] = url

    # ---- 1. 升到 0027（老 schema）----
    command.upgrade(cfg, "0027")
    cols = {c["name"] for c in inspect(engine).get_columns("settings")}
    check("§1 老库（0027）settings 有 module_overrides 列",
          "module_overrides" in cols, str(sorted(cols)))
    check("§1 老库（0027）还没有 ledger_settings 表",
          "ledger_settings" not in inspect(engine).get_table_names())

    # ---- 2. 造老用户：settings 行（带覆盖 JSON）+ 两本账本 ----
    with engine.begin() as s:
        s.execute(text(
            "INSERT INTO users (id, username, display_name, password_hash,"
            " is_admin, is_active, mode, created_at, updated_at)"
            " VALUES ('u_old', 'olduser', '老用户', 'x', 0, 1, 'personal',"
            " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ))
        old_json = {"investment": True, "todo": False, "wardrobe": True}
        _insert_settings(s, "u_old", json.dumps(old_json))
        for i, (lid, kind) in enumerate([("led_a", "personal"), ("led_b", "enterprise")]):
            s.execute(text(
                "INSERT INTO ledgers (id, name, kind, owner_user_id, base_currency,"
                " description, icon, is_archived, is_active, accounting_standard,"
                " created_at, updated_at)"
                " VALUES (:id, :name, :kind, 'u_old', 'CNY', '', '', 0, 1, 'general',"
                " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ), {"id": lid, "name": f"账本{i}", "kind": kind})
        # 一个 module_overrides 为 NULL 的邻居用户：迁移后不该有任何 ledger_settings 行
        s.execute(text(
            "INSERT INTO users (id, username, display_name, password_hash,"
            " is_admin, is_active, mode, created_at, updated_at)"
            " VALUES ('u_null', 'nulluser', '空用户', 'x', 0, 1, 'personal',"
            " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ))
        _insert_settings(s, "u_null", None)
        s.execute(text(
            "INSERT INTO ledgers (id, name, kind, owner_user_id, base_currency,"
            " description, icon, is_archived, is_active, accounting_standard,"
            " created_at, updated_at)"
            " VALUES ('led_c', '空用户的账本', 'personal', 'u_null', 'CNY', '', '', 0, 1,"
            " 'general', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ))

    # ---- 3. 跑 0028 ----
    command.upgrade(cfg, "head")

    # ---- 4. 断言 ----
    with engine.begin() as s:
        rows = s.execute(text(
            "SELECT ledger_id, module_overrides FROM ledger_settings"
        )).fetchall()
    by_ledger = {lid: mo for lid, mo in rows}
    check("§4 老用户的两本账本各有一行覆盖",
          set(by_ledger) == {"led_a", "led_b"}, str(sorted(by_ledger)))
    for lid in ("led_a", "led_b"):
        got = by_ledger.get(lid)
        if isinstance(got, str):
            got = json.loads(got)
        check(f"§4 账本 {lid} 的覆盖与老 JSON 逐字一致",
              got == old_json, f"got={got!r} want={old_json!r}")
    check("§4 空用户（NULL 覆盖）的账本没有行",
          "led_c" not in by_ledger, str(sorted(by_ledger)))

    cols_after = {c["name"] for c in inspect(engine).get_columns("settings")}
    check("§4 settings.module_overrides 已 DROP",
          "module_overrides" not in cols_after, str(sorted(cols_after)))
    check("§4 users.module_permissions 未被误伤",
          "module_permissions" in {c["name"] for c in inspect(engine).get_columns("users")})
    # theme / accent 当时还在 settings 上（0038 迁移才搬到账本级）—— 这里钉的
    # 是 0028 自己不动它们，不是「它们永远住在 settings」。
    check("§4 settings 其它列未动（theme / accent 在 0027→0028 时点仍在 settings）",
          {"theme", "accent"} <= cols_after)

    # ---- 5. downgrade → 再 upgrade（幂等 + 可逆）----
    command.downgrade(cfg, "0027")
    cols_back = {c["name"] for c in inspect(engine).get_columns("settings")}
    check("§5 downgrade 把 settings.module_overrides 加回来了",
          "module_overrides" in cols_back)
    with engine.begin() as s:
        restored = s.execute(text(
            "SELECT module_overrides FROM settings WHERE user_id = 'u_old'"
        )).scalar_one()
    if isinstance(restored, str):
        restored = json.loads(restored)
    check("§5 downgrade 还原出的 JSON 与原值一致",
          restored == old_json, f"got={restored!r}")

    command.upgrade(cfg, "head")
    with engine.begin() as s:
        rows2 = s.execute(text(
            "SELECT ledger_id, module_overrides FROM ledger_settings"
        )).fetchall()
    check("§5 再升级后覆盖行完整（两本账本）",
          {lid for lid, _ in rows2} == {"led_a", "led_b"})

    print(f"\n通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", *FAIL, sep="\n  - ")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
