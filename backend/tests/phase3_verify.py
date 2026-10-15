#!/usr/bin/env python3
"""Phase 3 验证脚本：检查跨层依赖修复后的功能完整性。

⚠️ **本脚本当前跑不过，且这与迁移机制无关。**
   在 ``currencies.user_id`` 播种处报 ``NOT NULL constraint failed`` ——
   多用户化之后 per-user 列都成了 NOT NULL，而这里的播种调用没有传``user_id``。
   用 git stash 回到引入 Alembic 之前的 ``engine.py`` 实测，报的是同一个错，
   所以它是**既有问题**，不是本次改动引入的回归。
   真正的回归检查请用 ``tests/smoke_test.py``（1085项）与
   ``frontend/tests/e2e_test.py``（262 项），两者都在回归三件套里且全绿。

   📌 2026-10-15 补充：修它时**必须**把 ``Repositories(session)`` 换成带
   ``user_id`` + ``ledger_id`` 的实例 —— 本文件第 48 行那种「无作用域」的写法
   现在会被 ``JournalRepository.clear_lines()`` 直接拒掉（那里的
   ``ledger_id`` / ``user_id`` 双空分支原先会删**整张** journal 表，
   已改成抛 ``RepositoryError``）。

   修好之后请把本段删掉。

⚠️ 用**临时文件库**而不是 ``sqlite:///:memory:``。
   Alembic 迁移会自己新建一个引擎连接（``NullPool``，用完即弃），
   而 SQLite 的内存库是**按连接**隔离的：迁移在连接 A 上建的表，
   本脚本在连接 B 上根本看不见，一查就是「no such table」。
   改用文件库后，迁移与后续操作看到的是同一个库。
"""
import os
import tempfile
from pathlib import Path

_TMP_DB = Path(tempfile.gettempdir()) / "ledgerark_phase3_verify.db"
for _suffix in ("", "-wal", "-shm"):
    _p = Path(str(_TMP_DB) + _suffix)
    if _p.exists():
        _p.unlink()
os.environ["LEDGER_DB_URL"] = f"sqlite+pysqlite:///{_TMP_DB}"

import datetime as dt
from app.db.engine import db
from app.db.migrations import upgrade_to_head
from app.repositories.repos import Repositories
from app.services import ledger
from app.services.seed import seed_reference_data
from app.modules.personal.services.seed import (
    seed_personal_reference_data,
    seed_demo_ledger,
)
from app.services import journaling

# 建表走与后端启动完全相同的路径（Alembic），不再用 create_all()：
# 这样这个脚本验的就是真实启动流程，而不是另一套建表方式。
upgrade_to_head(db)

with db.transaction() as session:
    repos = Repositories(session)
    seed_reference_data(repos)
    seed_personal_reference_data(repos)
    seed_demo_ledger(repos)
    journaling.rebuild_journal(repos)
    session.flush()

    # 1. 验证基本数据
    accounts = repos.accounts.list()
    txs = repos.transactions.list()
    print(f"1. 基本数据: 账户 {len(accounts)}, 流水 {len(txs)}")
    assert len(accounts) > 40, "账户数量不足"
    assert len(txs) > 30, "流水数量不足"

    # 2. 验证 build_transaction_page
    from app.modules.personal.services.state import build_transaction_page
    page = build_transaction_page(repos, page=0, size=10)
    print(f"2. build_transaction_page: total={page['total']}, summary_keys={len(page['summary'])}")
    assert page["total"] > 0, "流水列表为空"
    assert "income" in page["summary"], "汇总缺少 income"

    # 3. 验证 resolve_period
    from app.domain.cycles import resolve_period
    today = dt.date.today()
    start, end = resolve_period("month", None, None, today)
    print(f"3. resolve_period('month'): {start} to {end}")
    assert start == today.replace(day=1), "resolve_period month 起始日错误"

    # 4. 验证 nature_for_type（通过 router 层推导）
    from app.modules.personal.domain.catalog import nature_for_type
    assert nature_for_type("credit") == "liability"
    assert nature_for_type("debit") == "asset"
    print(f"4. nature_for_type: credit={nature_for_type('credit')}, debit={nature_for_type('debit')}")

    # 5. 验证 clear_all
    result = ledger.clear_all(repos)
    tags = repos.tags.list()
    print(f"5. clear_all: cleared={result['cleared']}, tags={len(tags)}")
    assert result["cleared"] is True, "clear_all 失败"
    assert len(tags) > 0, "clear_all 后标签未恢复"

    # 6. 验证 reset_to_demo
    result = ledger.reset_to_demo(repos)
    txs = repos.transactions.list()
    print(f"6. reset_to_demo: reset={result['reset']}, txs={len(txs)}")
    assert result["reset"] is True, "reset_to_demo 失败"
    assert len(txs) > 30, "reset_to_demo 后流水数量不足"

    # 7. 验证 purge_ledger
    result = ledger.purge_ledger(repos)
    tags = repos.tags.list()
    groups = repos.groups.list()
    print(f"7. purge_ledger: purged={result['purged']}, tags={len(tags)}, groups={len(groups)}")
    assert result["purged"] is True, "purge_ledger 失败"
    assert len(tags) > 0, "purge_ledger 后标签未恢复"
    assert len(groups) > 0, "purge_ledger 后分组未恢复"

    # 8. 验证 import_state（简化测试）
    export = ledger.export_state(repos)
    result = ledger.import_state(repos, export)
    print(f"8. import_state: imported={result['imported']}")
    assert result["imported"] is True, "import_state 失败"

print("\n=== All 8 checks passed! ===")