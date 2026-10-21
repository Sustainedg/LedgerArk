# AI生成
"""把本进程的测试库指到临时处的**唯一实现**（供 conftest.py 与需要独立跑法的脚本用）。

为什么必须有一个统一的入口
--------------------------
``app.core.config.settings`` 与 ``app.db.engine.db`` 都是 **import 时载入的
模块级单例**。谁先 import 到 ``app.*``，谁就决定了这一进程用哪个库 ——
之后 ``LEDGER_CONFIG_PATH`` 再改也没用（引擎已经建好）。

后果不是「某个测试失败」，而是**本项目其它测试脚本把夹具写进用户的真实
``data/ledger.db``**。实测踩过：给测试目录加了一个按字母序排在最前的文件
（``ai_framework_test.py``，``ai_`` < ``attachment_``），它的导入链带出了
``app.db.engine``；于是那一次 ``pytest tests/`` 往真实库塞进了 22 个测试账号，
而所有断言**全绿** —— 没有任何一处报错。

所以：**在 import 任何 ``app.*`` 之前**调用 :func:`ensure_temp_db_env`。
pytest 侧由 ``conftest.py`` 兜底（它在收集测试模块之前加载），
独立跑法的脚本自己调一次。
"""
from __future__ import annotations

import os
import pathlib
import tempfile

#: 写进临时配置的 sqlite 文件名
_DB_NAME = "ledger.db"
_DEFAULT_PREFIX = "ledger-test-"


def ensure_temp_db_env(prefix: str = _DEFAULT_PREFIX) -> str:
    """确保本进程的 ``LEDGER_CONFIG_PATH`` 指向临时库；返回该配置路径。

    已经指定过（同一次 pytest 里别的模块先设了）就**原样沿用** —— 与仓库里
    ``attachment_cache_test.py`` 等脚本的 ``setdefault`` 纪律一致：谁先配谁说话。

    ⚠️ 写的是**最小配置**（只有 ``database.sqlite.path``），其余项靠
    ``Settings.load`` 的 ``_DEFAULTS`` 深合并补齐 —— 不去复制 / 正则改写真实
    ``config.yaml``，免得真实文件一改结构这里就悄悄失效。
    """
    existing = os.environ.get("LEDGER_CONFIG_PATH")
    if existing:
        return existing

    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix=prefix))
    cfg = tmpdir / "config.yaml"
    cfg.write_text(
        "database:\n"
        "  driver: sqlite\n"
        "  echo: false\n"
        "  sqlite:\n"
        f"    path: {tmpdir / _DB_NAME}\n"
        "    wal: true\n",
        encoding="utf-8",
    )
    os.environ["LEDGER_CONFIG_PATH"] = str(cfg)
    # 这两个环境变量会**接管**数据库选择，优先级高于配置文件 —— 必须让开
    os.environ.pop("LEDGER_DB_URL", None)
    os.environ.pop("LEDGER_DB_DRIVER", None)
    return str(cfg)
