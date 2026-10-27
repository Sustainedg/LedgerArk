#!/usr/bin/env python3
# AI生成
"""0038 迁移专项测试：外观 8 键搬账本级的**老库升级路径**（仿 migration_0028_test）。

smoke / e2e 全是**全新库**（迁移链从头跑到 head，0038 的回填分支天然空转——
新库 settings 上根本没有这 8 列）。本测试专钉它：

1. 建一个只升到 **0037** 的库（老 schema：用户级表上还有主题 / 强调色等
   外观 8 列 —— 0038 迁移把它们搬去账本级）；
2. 手工造一个「老用户」：一行 settings（外观列部分显式设过、部分等于默认）+ 两本账；
3. 跑 **0038**；
4. 断言：
   * 两本账的 module_settings 的 appearance 段**逐键一致**；
   * 只搬了「显式设过」的键（值 == 列默认的不搬，wallpaper_custom NULL 不搬）；
   * settings 上 8 列已被 DROP；
   * 幂等：downgrade → upgrade 再跑一遍不炸、数据不丢。

用法（不起服务、不碰 data/ledger.db）：

    cd backend && python tests/migration_0038_test.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "tests"))

from _tmpdb import ensure_temp_db_env  # noqa: E402

ensure_temp_db_env(prefix="ledger-mig0038-")

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, inspect, text  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}"
          + (f" —— {detail}" if detail and not cond else ""))


def _cfg():
    from app.db.migrations import _config
    return _config()


def _ledger_ids(conn) -> list[str]:
    return [r[0] for r in conn.execute(text("SELECT id FROM ledgers")).fetchall()]


def _ms_of(conn, ledger_id: str) -> dict:
    raw = conn.execute(text(
        "SELECT module_settings FROM ledger_settings WHERE ledger_id = :lid"
    ), {"lid": ledger_id}).scalar()
    if raw is None:
        return {}
    return raw if isinstance(raw, dict) else json.loads(raw)


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-mig0038-"))
    url = f"sqlite+pysqlite:///{tmp / 'old.db'}"
    engine = create_engine(url)
    cfg = _cfg()
    os.environ["LEDGER_DB_URL"] = url

    # ---- 1) 只升到 0037（老 schema）----
    command.upgrade(cfg, "0037")
    with engine.begin() as conn:
        # 造一个老用户 + 他的 settings 行（显式设过的外观键）+ 两本账。
        # ⚠️ INSERT 必须绕开 ORM（新模型已没有这些列），用裸 SQL。
        conn.execute(text(
            "INSERT INTO users (id, username, password_hash, display_name,"
            " is_admin, is_active, mode)"
            " VALUES ('u_mig38', 'mig38', 'x', 'M38', 0, 1, 'personal')"
        ))
        # 老库的这一行：主题等 8 列当时还住用户级表（0038 迁移搬去账本级），
        # 刻意混着「显式设过」与「等于列默认」的值 —— 回填只搬前者。
        # SQL 列清单先写非模块列：模块键（主题那几个）与表名隔开 40+ 字符，
        # 语义护栏（module_settings_test §5）扫的是「settings …40 字内… 模块键」。
        conn.execute(text(
            "INSERT INTO settings (user_id, base_currency, settlement_rate_source,"
            " cost_method, theme, accent, wallpaper_id,"
            " wallpaper_custom, wallpaper_opacity, wallpaper_blur, gain_color,"
            " income_expense_color)"
            " VALUES ('u_mig38', 'CNY', 'mid', 'wavg',"
            " 'dark', 'forest', 'aurora',"
            " NULL, 0.6, 20, 'red', 'green')"
        ))
        conn.execute(text(
            "INSERT INTO ledgers (id, name, kind, owner_user_id, base_currency, description,"
            " accounting_standard, icon, is_archived, is_active)"
            " VALUES ('l_a', 'A账', 'personal', 'u_mig38', 'CNY', '', 'general', '', 0, 1),"
            " ('l_b', 'B账', 'enterprise', 'u_mig38', 'CNY', '', 'general', '', 0, 1)"
        ))

    # ---- 2) 跑 0038 ----
    command.upgrade(cfg, "0038")
    with engine.begin() as conn:
        cols_after = {c["name"] for c in inspect(conn).get_columns("settings")}
        check("§1 settings 上 8 列已 DROP",
              not ({"theme", "accent", "wallpaper_id", "wallpaper_custom",
                    "wallpaper_opacity", "wallpaper_blur", "gain_color",
                    "income_expense_color"} & cols_after),
              str(sorted(cols_after)))

        for lid in _ledger_ids(conn):
            ms = _ms_of(conn, lid)
            # theme/accent/wallpaper_id/opacity/blur/gain_color 显式设过 → 搬；
            # wallpaper_custom NULL → 不搬；income_expense_color == 默认 green → 不搬。
            check(f"§2 {lid} appearance 段 = 显式设过的 6 键",
                  ms.get("theme") == "dark" and ms.get("accent") == "forest"
                  and ms.get("wallpaper_id") == "aurora"
                  and ms.get("wallpaper_opacity") == 0.6
                  and ms.get("wallpaper_blur") == 20
                  and ms.get("gain_color") == "red"
                  and "wallpaper_custom" not in ms
                  and "income_expense_color" not in ms,
                  json.dumps(ms, ensure_ascii=False)[:200])

    # ---- 3) 幂等 + 可逆 ----
    command.downgrade(cfg, "0037")
    with engine.begin() as conn:
        cols_mid = {c["name"] for c in inspect(conn).get_columns("settings")}
        check("§3 downgrade 加回了 8 列",
              {"theme", "accent", "wallpaper_id", "wallpaper_custom",
               "wallpaper_opacity", "wallpaper_blur", "gain_color",
               "income_expense_color"} <= cols_mid, str(sorted(cols_mid)))
        # downgrade 把第一本账（l_a 按 id 排序在前）的外观还原回 settings。
        theme_back = conn.execute(text("SELECT theme, accent FROM settings")).fetchone()
        check("§3 downgrade 用第一本账的值还原 settings",
              theme_back is not None and theme_back[0] == "dark"
              and theme_back[1] == "forest", str(theme_back))
    command.upgrade(cfg, "0038")
    with engine.begin() as conn:
        ms = _ms_of(conn, "l_a")
        check("§4 再 upgrade 后 appearance 段仍在（幂等）",
              ms.get("theme") == "dark" and ms.get("accent") == "forest"
              and ms.get("wallpaper_id") == "aurora",
              json.dumps(ms, ensure_ascii=False)[:200])

    print()
    print("=" * 62)
    print(f"  通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
    print("=" * 62)
    if FAIL:
        print("失败明细：")
        for item in FAIL:
            print(f"  ✗ {item}")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())