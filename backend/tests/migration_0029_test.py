#!/usr/bin/env python3
"""0029 迁移专项测试：transactions.transfer_type 的**老库升级路径**。

smoke / multi_ledger / enterprise 那些套件全是**全新库**（迁移链从头跑到
head，0029 的 ADD COLUMN 分支天然空转），永远走不到「老库（0028）里已有
转账流水 → 升级 → 老行必须落到 internal」这条路。本测试专钉它：

1. 建一个只升到 **0028** 的库（老 schema：transactions 没有 transfer_type）；
2. 手工造一笔老 transfer（那时没有往来类型的概念）；
3. 跑 **0029**；
4. 断言：
   * 列已建出，老行取值 ``internal``（NOT NULL DEFAULT，非 NULL、非空串）；
   * downgrade 回 0028 列被真正删掉（batch 模式建新表拷数据的那条路）；
   * 再 upgrade，幂等且老行仍是 ``internal``。

用法（不需要起服务，也不碰 data/ledger.db）::

    cd backend && python tests/migration_0029_test.py

🚨 与 0028 测试同一纪律：**先设 ``LEDGER_DB_URL`` 再 import app** ——
``settings`` 是 import 时快照，顺序反了迁移会打到真实库上。
``command.downgrade(cfg, "0028")`` 的语义是「降到 0028」（执行 0029 的
downgrade），不是「降到 0029」—— 写错目标版本时它什么都不做且不报错，
断言会莫名其妙地绿（本测试的第一版就是这么写错的，实测踩过）。
"""
from __future__ import annotations

import os
import pathlib
import shutil
import sys
import tempfile

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-mig0029-"))
URL = f"sqlite+pysqlite:///{TMP / 'old.db'}"
# ⚠️ 必须在 import app 之前钉住：env.py 与 settings 都在 import 期读它。
os.environ["LEDGER_DB_URL"] = URL

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, inspect, text  # noqa: E402

from app.db.migrations import _config  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}"
          + (f" —— {detail}" if detail and not cond else ""))


def main() -> int:
    cfg = _config()
    engine = create_engine(URL)

    # ---- 1. 升到 0028（老 schema：没有 transfer_type 列）----
    command.upgrade(cfg, "0028")
    cols_28 = {c["name"] for c in inspect(engine).get_columns("transactions")}
    check("§1 老库（0028）transactions 没有 transfer_type 列",
          "transfer_type" not in cols_28, str(sorted(cols_28)))

    # ---- 2. 造一笔老转账（0029 之前的正常数据形状）----
    with engine.begin() as c:
        c.execute(text("""
            INSERT INTO transactions (id, user_id, ledger_id, date, type, account_id,
                to_account_id, amount_minor, to_amount_minor, currency, rate_micro,
                base_amount_minor, qty_minor, price_micro, kind, instrument, category,
                note, created_at, updated_at)
            VALUES ('t_old1', 'u_x', 'led_x', '2026-01-01', 'transfer', 'a1', 'a2',
                10000, 0, 'CNY', 1000000, 10000, 0, 0, 'currency', '', 'cat', 'n',
                CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"""))

    # ---- 3. 升到 0029：列出来，老行落 internal ----
    command.upgrade(cfg, "0029")
    cols_29 = {c["name"] for c in inspect(engine).get_columns("transactions")}
    check("§2 升 0029 后 transfer_type 列已建出", "transfer_type" in cols_29)
    with engine.connect() as c:
        vals = c.execute(text(
            "SELECT transfer_type FROM transactions WHERE id = 't_old1'")).all()
    check("§2 老行取值为 internal（NOT NULL DEFAULT 生效，非 NULL 非空串）",
          vals == [("internal",)], str(vals))

    # ---- 4. downgrade 回 0028：列要真删（SQLite 走 batch 建新表拷贝）----
    command.downgrade(cfg, "0028")
    # 旧 inspector 有缓存，用新反射 + 裸连接双重确认
    fresh = create_engine(URL)
    cols_down = {c["name"] for c in inspect(fresh).get_columns("transactions")}
    check("§3 降回 0028 后列已被删除", "transfer_type" not in cols_down,
          str(sorted(cols_down)))

    # ---- 5. 再升 0029：幂等，老行仍是 internal ----
    command.upgrade(cfg, "0029")
    with fresh.connect() as c:
        vals = c.execute(text(
            "SELECT DISTINCT transfer_type FROM transactions")).all()
    check("§4 再升 0029 幂等（老行仍 internal）", vals == [("internal",)], str(vals))

    print(f"\n通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
    if FAIL:
        for item in FAIL:
            print(f"  ✗ {item}")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)
