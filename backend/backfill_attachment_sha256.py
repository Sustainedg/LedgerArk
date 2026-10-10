#!/usr/bin/env python3
# AI生成
"""附件 sha256 摘要回填脚本（附件内容去重的存量数据补齐）。

背景：
    2026-10-10 起上传链路按 ``sha256`` 内容摘要去重（命中则复用物理文件，
    详见 ``docs/核心/WebDAV协议集成与附件内容去重.md``）。但在此之前落库的
    附件没有摘要（``sha256 IS NULL``），不参与去重 —— 本脚本把它们补上：
    从存储把文件内容读回来算一遍摘要、写回附件行。

行为：
    - 只处理 ``sha256 IS NULL`` 的附件行，**幂等**：跑多少遍都安全，
      已有摘要的行一律跳过。
    - 按 ``provider`` 分派读取方式：
        * ``local``  → 直接读 ``storage_local_dir/{file_key}``
        * ``webdav`` → ``WebDAVProvider.stream(file_key)`` 流式累计哈希
        * 其他（含已退役引擎如 ``cloudreve``）→ **跳过并警告**，
          那些文件不在本脚本能力范围内。
    - 读不到文件（被手动清了 / 网盘删了）只记失败继续跑，不中断整体；
      这些行保持 NULL，下次运行还会再试。

用法（在 backend/ 下执行）：

    python backfill_attachment_sha256.py            # 正式回填
    python backfill_attachment_sha256.py --dry-run  # 只统计，不写库

⚠️ WebDAV 引擎下每个附件都要拉一次远端流，附件多时耗时与流量都不可忽略 ——
   建议低峰期跑，或先 ``--dry-run`` 看看规模。
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select                      # noqa: E402

from app.core.config import settings               # noqa: E402
from app.db.engine import Database                 # noqa: E402
from app.db.models import Attachment               # noqa: E402
from app.services.storage_providers import WebDAVProvider  # noqa: E402


def _hash_local(file_key: str) -> str | None:
    """读本地文件算摘要；文件不存在返回 None（记失败，不抛）。"""
    path = settings.storage_local_dir / file_key
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hash_webdav(file_key: str) -> str | None:
    """流式拉 WebDAV 文件累计摘要；拉取失败返回 None。"""
    provider = WebDAVProvider()
    try:
        h = hashlib.sha256()
        for chunk in provider.stream(file_key):
            h.update(chunk)
        return h.hexdigest()
    except Exception as exc:                       # noqa: BLE001
        print(f"  !! WebDAV 拉取失败 file_key={file_key}: {exc}")
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    args = parser.parse_args()

    db = Database()
    done = failed = skipped = 0
    with db.transaction() as session:
        rows = session.execute(
            select(Attachment).where(Attachment.sha256.is_(None))
        ).scalars().all()
        print(f"待回填附件：{len(rows)} 条" + ("（dry-run，不写库）" if args.dry_run else ""))

        for row in rows:
            if row.provider == "local":
                digest = _hash_local(row.file_key)
            elif row.provider == "webdav":
                digest = _hash_webdav(row.file_key)
            else:
                print(f"  -- 跳过（引擎 {row.provider} 不支持自动回填）id={row.id}")
                skipped += 1
                continue

            if digest is None:
                print(f"  !! 读取失败 id={row.id} provider={row.provider} file_key={row.file_key}")
                failed += 1
                continue

            print(f"  ok id={row.id} sha256={digest[:12]}… provider={row.provider}")
            done += 1
            if not args.dry_run:
                row.sha256 = digest
        # dry-run 时事务正常结束但不曾改任何行，commit 无副作用
    print(f"完成：成功 {done}，失败 {failed}，跳过 {skipped}")


if __name__ == "__main__":
    main()
