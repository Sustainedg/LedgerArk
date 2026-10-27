#!/usr/bin/env python3
"""frontend/tests 的 ``_harness`` shim：**薄 re-export**，不复制实现。

为什么这样接（2026-10-27 frontend 接入）：
backend/tests/_harness.py 是四层基建的唯一实现（临时库 / 临时实例 / 断言计数 /
分层规则）。frontend 的三份 report_* 端到端脚本此前各写一份 ``_free_port`` /
复制 config / 健康轮询（且写死 ``python3`` 与**绝对路径** BACKEND_DIR ——
换机器即废）。本文件只做两件事：

1. 用 importlib 显式加载 backend 的 _harness.py 并 re-export（**不能** ``from
   _harness import``：本文件自己就叫 _harness，那是自导入 —— 实测 ImportError）；
2. 提供 frontend 侧的路径常量（BACKEND_DIR 相对推导，不再写死机器路径）。

刻意**不** re-export ``bootstrap_temp_db``：frontend 端到端要的是「临时实例」
（start_temp_backend 自带临时库），不是进程内临时库。
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

#: backend/tests/_harness.py 的真实路径（相对本文件：../../backend/tests）
_HARNESS_PATH = pathlib.Path(__file__).resolve().parents[2] / "backend" / "tests" / "_harness.py"

_spec = importlib.util.spec_from_file_location("backend_test_harness", _HARNESS_PATH)
_h = importlib.util.module_from_spec(_spec)
# backend 的 _harness 依赖「本文件位于 backend/tests/」推导 BACKEND_DIR ——
# spec_from_file_location 不改 __file__，其内部推导不受影响。
_spec.loader.exec_module(_h)  # type: ignore[union-attr]

HarnessError = _h.HarnessError
OPENER = _h.OPENER
TempBackend = _h.TempBackend
free_port = _h.free_port
instance_env = _h.instance_env
make_temp_config = _h.make_temp_config
start_temp_backend = _h.start_temp_backend
wait_health = _h.wait_health

#: backend 目录（相对推导 —— 修掉 report_* 里写死的 /code/项目/LedgerArk/backend）
BACKEND_DIR = pathlib.Path(__file__).resolve().parents[2] / "backend"

__all__ = [
    "HarnessError", "OPENER", "TempBackend",
    "free_port", "instance_env", "make_temp_config",
    "start_temp_backend", "wait_health", "BACKEND_DIR",
]
