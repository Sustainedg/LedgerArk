#!/usr/bin/env python3
"""LedgerArk 设计稿演示站 · 单端口静态服务（可选 Basic Auth 闸门）。

用途
----
把 ``docs/demos`` 目录下的静态设计稿（当前是「AI 记账搭子 20 款移动端主界面」）
以一个静态站点暴露到局域网，供选型评审与 pypanel 面板统一管理。

为什么不用 ``python3 -m http.server``
-------------------------------------
1. 设计稿属于**未选定的设计方案**，``http.server`` 直接绑 ``0.0.0.0`` 等于全网可读；
   本包装器支持 Basic Auth 闸门（设置 ``DEMO_PASSWORD`` 即开启，留空则免认证）。
2. 需要正确的 MIME 类型（``.js`` / ``.css`` / ``.svg``），否则浏览器可能拒绝加载。
3. 需要防路径穿越（解析后的路径必须仍在 root 内），并阻断 ``.git`` 等内部目录。
4. 需要适配 pypanel：日志走标准 logging（stdout），收到 SIGTERM 时优雅退出。

零第三方依赖
------------
只依赖 Python 标准库。pypanel 会为服务创建独立虚拟环境，若脚本依赖第三方包，
每次启动都要联网安装，与「简单优先、可部署性」相悖。

用法
----
    python3 deploy/demo-station.py --root docs/demos/ai-assistant --port 8100 --host 0.0.0.0

环境变量
--------
    DEMO_USER      Basic Auth 用户名（默认 ``demo``，仅认证开启时生效）
    DEMO_PASSWORD  Basic Auth 密码；为空 = 不启用认证
"""

from __future__ import annotations

import argparse
import base64
import functools
import hmac
import http.server
import logging
import os
import signal
import socket
import socketserver
import sys
import threading
from pathlib import Path

LOGGER = logging.getLogger("ledgerark.demo-station")

LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

# 不对外暴露的目录（内部工具与临时产物）
BLOCKED_DIRS = frozenset({".tools", ".tmp", ".shots", ".git", "__pycache__"})

EXTRA_MIME_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json",
    ".woff2": "font/woff2",
    ".map": "application/json; charset=utf-8",
}


def _client_host(handler: http.server.BaseHTTPRequestHandler) -> str:
    """取真实客户端 IP：优先 X-Forwarded-For 首段，回落 socket 对端。"""
    forwarded = handler.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return handler.client_address[0] if handler.client_address else ""


class AuthedHandler(http.server.SimpleHTTPRequestHandler):
    """静态文件 + 可选 Basic Auth。"""

    server_version = "LedgerArkDemoStation/1.0"

    def _is_local(self) -> bool:
        return _client_host(self) in LOCAL_HOSTS

    def _unauthorized(self) -> None:
        self.send_response(401)
        # realm 必须是 latin-1 可编码的纯 ASCII：HTTP 头不允许中文，
        # 否则 send_header 抛 UnicodeEncodeError，连接直接断掉。
        self.send_header("WWW-Authenticate", 'Basic realm="LedgerArk Demos"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _authorized(self) -> bool:
        expected = os.environ.get("DEMO_PASSWORD", "")
        if not expected:
            return True  # 未配置密码 = 不启用认证
        if self._is_local():
            return True  # 本机免认证（本地自查）
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            raw = base64.b64decode(header[6:]).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        user, _, given = raw.partition(":")
        expect_user = os.environ.get("DEMO_USER", "demo")
        # 用 compare_digest 避免计时侧信道
        return hmac.compare_digest(user, expect_user) and hmac.compare_digest(
            given, expected
        )

    def translate_path(self, path: str) -> str:
        """相对 root 定位文件，并阻断内部目录与路径穿越。"""
        rel = path.split("?", 1)[0].split("#", 1)[0].lstrip("/")
        parts = [p for p in rel.split("/") if p and p not in (".", "..")]
        if any(p in BLOCKED_DIRS for p in parts):
            parts = ["__blocked__"]
        root = Path(self.directory).resolve()
        target = root.joinpath(*parts)
        try:
            resolved = target.resolve()
        except OSError:
            return str(root)
        if resolved != root and root not in resolved.parents:
            return str(root)
        return str(target)

    def guess_type(self, path):  # 覆写标准库签名（StrPath）
        suffix = Path(str(path)).suffix.lower()
        if suffix in EXTRA_MIME_TYPES:
            return EXTRA_MIME_TYPES[suffix]
        return super().guess_type(path)

    def do_GET(self) -> None:  # noqa: N802 - 标准库命名
        if not self._authorized():
            self._unauthorized()
            return
        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802 - 标准库命名
        if not self._authorized():
            self._unauthorized()
            return
        super().do_HEAD()

    def log_message(self, fmt: str, *args) -> None:  # noqa: ANN002 - 参数名需与标准库一致
        LOGGER.info("%s %s", _client_host(self), fmt % args)


class DualStackServer(socketserver.ThreadingTCPServer):
    """按地址族选 socket：显式 IPv6 用 AF_INET6，通配地址用 AF_INET。"""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, *, bind_and_activate: bool = True):
        host = addr[0] if isinstance(addr, tuple) else addr
        if isinstance(host, str) and ":" in host:
            self.address_family = socket.AF_INET6
            if host == "0.0.0.0":
                addr = ("::", addr[1]) if isinstance(addr, tuple) else "::"
        else:
            self.address_family = socket.AF_INET
        super().__init__(addr, handler, bind_and_activate=bind_and_activate)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LedgerArk 设计稿演示站")
    parser.add_argument("--root", default="docs/demos/ai-assistant", help="要发布的静态目录")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址（默认 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8100, help="监听端口（默认 8100）")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-5s %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        LOGGER.error("根目录不存在或不是目录：%s", root)
        return 1
    if not 1 <= args.port <= 65535:
        LOGGER.error("端口超出范围（1-65535）：%s", args.port)
        return 1

    handler = functools.partial(AuthedHandler, directory=str(root))
    try:
        server = DualStackServer((args.host, args.port), handler)
    except OSError as exc:
        LOGGER.error("端口 %s 绑定失败：%s", args.port, exc)
        return 1

    auth_on = bool(os.environ.get("DEMO_PASSWORD"))
    LOGGER.info("LedgerArk 设计稿演示站已启动")
    LOGGER.info("  目录：%s", root)
    LOGGER.info("  地址：http://%s:%d/", args.host, args.port)
    LOGGER.info("  认证：%s", "已开启（Basic Auth，本机免认证）" if auth_on else "未启用（局域网免认证）")
    LOGGER.info("  阻塞目录：%s", ", ".join(sorted(BLOCKED_DIRS)))

    def _shutdown(signum: int, _frame: object) -> None:
        # server.shutdown() 必须在**另一个线程**调用：与 serve_forever 同线程会相互等待 → 死锁，
        # 导致进程收到 SIGTERM 后无法退出（pypanel 停止服务时会卡住）。
        LOGGER.info("收到信号 %s，正在优雅退出…", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, _shutdown)

    try:
        server.serve_forever()
    finally:
        server.server_close()
        LOGGER.info("演示站已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
