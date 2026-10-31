#!/usr/bin/env python3
# AI生成
"""0041 迁移专项测试：operation_logs 加 detail 列的**老库升级路径**
（仿 migration_0038_test）。

smoke / e2e 全是**全新库**（迁移链从头跑到 head，0041 的回填分支天然空转——
新库 operation_logs 上没有存量行）。本测试专钉它：

1. 建一个只升到 **0040** 的库（老 schema：operation_logs 没有 detail 列）；
2. 手工造三条老形状的日志行：
   * 一条 summary 带 `` · `` 分隔的详情（老版 ``summarize(detail=...)`` 拼出）；
   * 一条 summary 不带分隔符（无详情，如「清空账本数据」）；
   * 一条 summary 里目标 id 后紧跟详情、但**基础摘要里不该有分隔符**的对照。
3. 跑 **0041**；
4. 断言：
   * ``detail`` 列已加、NOT NULL、存量无详情行为空串；
   * 带详情的行 ``detail`` = summary 第一个 `` · `` 之后的段；
   * 幂等：downgrade → upgrade 再跑一遍不炸、回填结果不变。

用法（不起服务、不碰 data/ledger.db）：

    cd backend && python tests/migration_0041_test.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "tests"))

from _tmpdb import ensure_temp_db_env  # noqa: E402

ensure_temp_db_env(prefix="ledger-mig0041-")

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


def _detail_of(conn, log_id: str) -> str | None:
    return conn.execute(text(
        "SELECT detail FROM operation_logs WHERE id = :i"
    ), {"i": log_id}).scalar()


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ledger-mig0041-"))
    url = f"sqlite+pysqlite:///{tmp / 'old.db'}"
    engine = create_engine(url)
    cfg = _cfg()
    os.environ["LEDGER_DB_URL"] = url

    # ---- 1) 只升到 0040（老 schema：operation_logs 无 detail 列）----
    command.upgrade(cfg, "0040")
    with engine.begin() as conn:
        cols = {c["name"] for c in inspect(conn).get_columns("operation_logs")}
        check("§0 老库没有 detail 列", "detail" not in cols, str(sorted(cols)))
        # 造三条老形状的日志行（INSERT 绕开 ORM：新模型已带 detail 列）
        conn.execute(text(
            "INSERT INTO operation_logs (id, user_id, ledger_id, action,"
            " target_type, target_id, summary, method, path, status, ip,"
            " affected, created_at)"
            " VALUES ('op_m1', NULL, NULL, 'create', 'transaction', 't_old',"
            " '新增流水（t_old） · 支出 · ¥10.00 · 午餐',"
            " 'POST', '/api/transactions', 201, NULL, 0, CURRENT_TIMESTAMP)"
        ))
        conn.execute(text(
            "INSERT INTO operation_logs (id, user_id, ledger_id, action,"
            " target_type, target_id, summary, method, path, status, ip,"
            " affected, created_at)"
            " VALUES ('op_m2', NULL, NULL, 'clear', 'state', NULL,"
            " '清空账本数据',"
            " 'POST', '/api/state/clear', 200, NULL, 0, CURRENT_TIMESTAMP)"
        ))
        conn.execute(text(
            "INSERT INTO operation_logs (id, user_id, ledger_id, action,"
            " target_type, target_id, summary, method, path, status, ip,"
            " affected, created_at)"
            " VALUES ('op_m3', NULL, NULL, 'create', 'account', 'a_old',"
            " '新增科目（a_old） · 余额宝 · 人民币',"
            " 'POST', '/api/accounts', 201, NULL, 0, CURRENT_TIMESTAMP)"
        ))

    # ---- 2) 跑 0041 ----
    command.upgrade(cfg, "0041")
    with engine.begin() as conn:
        cols = {c["name"] for c in inspect(conn).get_columns("operation_logs")}
        nullable = {c["name"]: c["nullable"]
                    for c in inspect(conn).get_columns("operation_logs")}
        check("§1 detail 列已加且 NOT NULL",
              "detail" in cols and nullable.get("detail") is False,
              str(sorted(cols)))
        # op_m1：第一个 · 之后整段抄进 detail（含详情内部再出现的 ·）
        check("§1 带详情的行回填了详情段",
              _detail_of(conn, "op_m1") == "支出 · ¥10.00 · 午餐",
              repr(_detail_of(conn, "op_m1")))
        # op_m2：无分隔符 → 空串（不是 NULL：列是 NOT NULL）
        check("§1 无详情的行为空串",
              _detail_of(conn, "op_m2") == "", repr(_detail_of(conn, "op_m2")))
        # op_m3：账户名自带 ·（余额宝 · 人民币）也要整体落进 detail，
        # 只按第一个分隔符切
        check("§1 账户名自带 · 的行只按第一个分隔符切",
              _detail_of(conn, "op_m3") == "余额宝 · 人民币",
              repr(_detail_of(conn, "op_m3")))

    # ---- 3) 幂等 + 可逆 ----
    command.downgrade(cfg, "0040")
    with engine.begin() as conn:
        cols = {c["name"] for c in inspect(conn).get_columns("operation_logs")}
        check("§3 downgrade 删掉了 detail 列", "detail" not in cols)
        check("§3 downgrade 后 summary 原样未动",
              conn.execute(text(
                  "SELECT summary FROM operation_logs WHERE id = 'op_m1'"
              )).scalar() == "新增流水（t_old） · 支出 · ¥10.00 · 午餐")
    command.upgrade(cfg, "0041")
    with engine.begin() as conn:
        check("§4 再 upgrade 后回填结果不变（幂等）",
              _detail_of(conn, "op_m1") == "支出 · ¥10.00 · 午餐"
              and _detail_of(conn, "op_m3") == "余额宝 · 人民币",
              f"m1={_detail_of(conn, 'op_m1')!r} m3={_detail_of(conn, 'op_m3')!r}")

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
    rc = main()
    # pytest 收集门槛：执行体收进 main()，import 零副作用。
    sys.exit(rc)
