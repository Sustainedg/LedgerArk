#!/usr/bin/env python3
"""开发服务器启动脚本。

用法：
    python run.py                # 按 config.yaml 启动
    python run.py --reload       # 热重载（开发）
    LEDGER_DB_DRIVER=postgresql python run.py
"""
from __future__ import annotations

import argparse
import pathlib
import sys

BACKEND_DIR = pathlib.Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import uvicorn  # noqa: E402

from app.core.config import settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="LedgerArk 后端")
    parser.add_argument("--host", default=None, help="监听地址（默认取 config/config.yaml）")
    parser.add_argument("--port", type=int, default=None, help="监听端口")
    parser.add_argument("--reload", action="store_true", help="开启热重载")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args()

    host = args.host or settings.server.get("host", "127.0.0.1")
    port = args.port or int(settings.server.get("port", 8000))

    print("=" * 62)
    print("  LedgerArk · 后端服务")
    print("-" * 62)
    print(f"  数据库驱动 : {settings.driver}")
    print(f"  连接串     : {settings.build_db_url()}")
    print(f"  服务地址   : http://{host}:{port}")
    print(f"  接口文档   : http://{host}:{port}/docs")
    if settings.serve_static:
        print(f"  前端入口   : http://{host}:{port}/")
    print("=" * 62)

    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=args.reload,
        log_level=args.log_level,
        app_dir=str(BACKEND_DIR),
    )


if __name__ == "__main__":
    main()
