# AI生成
"""附件本地读缓存（2026-10-12 P1 · 图片缓存方案）。

背景与完整论证见 ``docs/评估/图片缓存与本地同步方案评估.md`` §六 P1。

解决什么问题：``/view`` 的流式代理路径（webdav）此前**每次预览都回源网盘** ——
实测同一张 7MB 的衣柜原图反复扣 11.4s，而本地盘读同一份字节只要 18ms
（630 倍差距）。P0 让浏览器敢缓存了（``Cache-Control`` + ``ETag``/304），
但**首次**访问、刷新验证、换设备、以及无 Service Worker 的非安全上下文，
仍然每次回源。本模块在后端补一层**读穿透磁盘缓存**：第一次回源时顺手把
字节落到本地，之后全部本地吐。

设计约束（逐条来自评估报告 §六 / §七，都有实测背书）：

* **按 ``file_key`` 寻址**：``att_`` 随机前缀保证全局唯一，与内容去重
  （2026-10-10）天然兼容 —— 多条附件记录共享一个 ``file_key`` 时，缓存
  也只存一份。落盘路径用 ``sha256(file_key)`` 扁平化，避开中文 / 斜杠 /
  超长 key 在文件系统里的编码与长度问题。
* **原子替换**：回源流边回传边写 ``.part.<pid>.<tid>`` 临时文件，正常
  结束后 ``os.replace`` 换名。写一半时进程崩了 / 客户端断连，临时文件
  当场扫掉 —— 绝不会出现「半个文件当完整文件 serve」。
* **并发安全**：同步端点跑在线程池，两个请求同时回源同一文件时各写各的
  临时文件（pid + tid 后缀），后一个 ``os.replace`` 覆盖前一个，字节
  相同，无害。
* **删除传播**：软删除且**没有其它存活引用**时才扫本地副本；去重场景下
  另一条记录还指着同一份字节，缓存要继续活着（判据在
  ``services/attachments.py::delete_attachment``）。
* **权限**：缓存按 ``file_key`` 寻址、本身不含用户维度，但它只服务
  ``/view`` 已查到行的附件（``get_or_404`` 之后才查缓存），且附件 id 是
  ``att_`` 随机串、不可猜测；WebDAV 凭据是全局的，同一份字节对任何拿到
  id 的用户都一样 —— 缓存不扩大暴露面。按去重规则 ``file_key`` 也不会
  跨用户共享（去重按 ledger / user 作用域隔离）。
* **缓存永不挡路**：建不了目录 / 写不进去（磁盘满、权限）只记 warning，
  预览照常回源返回 —— 缓存是优化，不是正确性依赖。
* **local 引擎不参与**：它的文件本就在 ``storage_local_dir``（同机磁盘），
  再缓存一份纯属重复占地；上传预热也按同一判据跳过。

⚙️ 配置（``config.yaml`` → ``storage.cache_dir`` / ``storage.cache_max_bytes``，
默认 ``data/attachments-cache/`` / 512MB，超限按 mtime 淘汰最旧的）。
缓存目录是**纯派生数据**：随时可整个删掉，代价只是下次预览重新回源。
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Iterator

from ..core.config import settings

log = logging.getLogger("ledger.attachment_cache")

#: 临时文件前缀 —— 写一半的副本，正常绝不该被 serve。
_PART_PREFIX = ".part."
#: 超过这个年龄的 ``.part`` 一律当垃圾扫掉。没有 HTTP 流能活这么久；
#: 进程被 kill -9 时留下的半成品就靠它回收（启动时 + 每次写完后各扫一次）。
_PART_MAX_AGE_SECONDS = 3600
#: 读缓存时的块大小（与 ``WebDAVProvider.STREAM_CHUNK`` 同量级）。
_CHUNK = 1 << 20
#: 扩展名清洗：file_key 的尾巴可能带中文 / 奇怪符号，只留安全字符。
_SUFFIX_CLEAN = re.compile(r"[^A-Za-z0-9.]+")
#: 默认容积上限（512MB）—— 个人记账附件量级（几十 MB）远低于它，
#: 正常根本碰不到淘汰逻辑；写 0 或负值 = 不限量。
_DEFAULT_MAX_BYTES = 512 * 1024 * 1024


# ------------------------------------------------------------------
# 公开面
# ------------------------------------------------------------------
def cache_dir() -> Path:
    """缓存目录（每次现读 ``settings``，测试可以改写 ``raw`` 换目录）。"""
    return settings.storage_cache_dir


def cache_path_for(file_key: str) -> Path:
    """``file_key`` → 缓存文件路径（sha256 扁平化 + 原扩展名）。"""
    digest = hashlib.sha256(file_key.encode("utf-8")).hexdigest()
    suffix = _SUFFIX_CLEAN.sub("", Path(file_key).suffix)[:16]
    return cache_dir() / (f"{digest}{suffix}" if suffix else digest)


def lookup(file_key: str) -> Path | None:
    """查本地缓存；命中时顺手刷新 mtime（LRU 近似：常看的不会被淘汰）。"""
    path = cache_path_for(file_key)
    if not path.is_file():
        return None
    try:
        os.utime(path, None)                     # noqa: PTH102 —— 故意的：刷新 LRU 时间戳
    except OSError:
        pass                                     # 刷不到不挡路
    return path


def read_chunks(path: Path) -> Iterator[bytes]:
    """按块读缓存文件（路由层用 ``StreamingResponse`` 直接消费）。"""
    with open(path, "rb") as fh:
        while True:
            block = fh.read(_CHUNK)
            if not block:
                break
            yield block


def store_bytes(file_key: str, content: bytes) -> Path | None:
    """整块写入缓存（上传预热用：``content`` 已在内存，零额外 IO 成本）。

    已有副本（去重命中时常见）则**不重写** —— 字节一样，白费一次 IO。
    任何失败只记 warning 返回 ``None``：缓存失败不该让上传失败。
    """
    path = cache_path_for(file_key)
    if path.is_file():
        return path
    try:
        _ensure_dir()
        tmp = _part_path(path)
        tmp.write_bytes(content)
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("附件缓存写入失败（不影响上传）| file_key=%s err=%s", file_key, exc)
        return None
    _enforce_limit()
    return path


def populate(file_key: str, chunks: Iterator[bytes]) -> Iterator[bytes]:
    """边回传边落盘的 tee 生成器（回源路径用）。

    把 Provider 的原始迭代器交进来，返回的新迭代器**一边 yield 给浏览器、
    一边写 ``.part`` 临时文件**；上游迭代正常结束后原子换名成正式缓存。
    上游炸了 / 客户端断连（``GeneratorExit``）/ 磁盘写失败，半成品临时文件
    当场扫掉，异常原样向上抛（预览该失败就失败，缓存不拦路）。
    """
    path = cache_path_for(file_key)
    if path.is_file():
        yield from chunks                        # 已有副本：纯透传
        return
    try:
        _ensure_dir()
        tmp = _part_path(path)
    except OSError as exc:
        # 连临时文件都建不了（目录权限 / 磁盘满）：放弃缓存，照常回源
        log.warning("附件缓存不可用，本次回源不落盘 | file_key=%s err=%s", file_key, exc)
        yield from chunks
        return
    written = 0
    try:
        with open(tmp, "wb") as fh:
            for chunk in chunks:
                fh.write(chunk)
                written += len(chunk)
                yield chunk
        os.replace(tmp, path)
    except BaseException:
        # 客户端断连 / 上游异常 / 磁盘满：半成品不留。
        # 这是原子替换承诺的另一半 —— os.replace 保证「不会serve半个文件」，
        # 这里保证「不会攒下一堆半成品」。
        _quiet_unlink(tmp)
        raise
    _enforce_limit()
    log.info("附件缓存已落盘 | file_key=%s bytes=%s", file_key, written)


def discard(file_key: str) -> None:
    """扫掉本地副本（软删除传播用；文件不在就当无事发生）。"""
    _quiet_unlink(cache_path_for(file_key))


def sweep_stale_parts() -> int:
    """扫掉过期 ``.part`` 半成品，返回扫掉几个。

    两个调用点：``main.py``  lifespan（启动时回收上次 kill -9 的残留）与
    每次成功写完后（``_enforce_limit`` 内部同逻辑）。也供运维手动调用。
    """
    try:
        entries = list(os.scandir(cache_dir()))
    except OSError:
        return 0
    return _sweep_parts(entries, time.time())


# ------------------------------------------------------------------
# 内部
# ------------------------------------------------------------------
def _ensure_dir() -> None:
    cache_dir().mkdir(parents=True, exist_ok=True)


def _part_path(path: Path) -> Path:
    """临时文件路径：pid + 线程 id 保证并发请求各写各的、互不覆盖。"""
    return path.parent / f"{_PART_PREFIX}{path.name}.{os.getpid()}.{threading.get_ident()}"


def _quiet_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _sweep_parts(entries: list, now: float) -> int:
    """扫掉超过 :data:`_PART_MAX_AGE_SECONDS` 的 ``.part``。"""
    swept = 0
    for entry in entries:
        if not entry.name.startswith(_PART_PREFIX):
            continue
        try:
            if now - entry.stat().st_mtime > _PART_MAX_AGE_SECONDS:
                _quiet_unlink(Path(entry.path))
                swept += 1
        except OSError:
            continue
    return swept


def _enforce_limit() -> None:
    """LRU（mtime 近似）淘汰 + 过期 ``.part`` 清扫。每次成功写完后调用。"""
    try:
        entries = [e for e in os.scandir(cache_dir()) if e.is_file()]
    except OSError:
        return
    _sweep_parts(entries, time.time())

    limit = settings.storage_cache_max_bytes
    if limit <= 0:
        return                                  # 0 / 负值 = 不限量
    sized: list[tuple[float, int, str]] = []
    total = 0
    for entry in entries:
        if entry.name.startswith(_PART_PREFIX):
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        sized.append((st.st_mtime, st.st_size, entry.path))
        total += st.st_size
    if total <= limit:
        return
    sized.sort()                                 # 旧的在前，先淘汰
    for _mtime, size, path in sized:
        if total <= limit:
            break
        _quiet_unlink(Path(path))
        total -= size
