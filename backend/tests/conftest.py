# AI生成
"""pytest 全局前置。

**唯一职责**：在 pytest 收集任何测试模块**之前**，把库指到临时处。

不这么做的后果见 ``_tmpdb.py`` 的说明 —— 测试脚本会把夹具写进用户的
真实 ``data/ledger.db``（实测发生过一次 22 个账号），而且全程不报错。
"""
from __future__ import annotations

import pathlib
import sys

_TESTS_DIR = pathlib.Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from _tmpdb import ensure_temp_db_env  # noqa: E402

ensure_temp_db_env()
