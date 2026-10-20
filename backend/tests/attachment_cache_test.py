#!/usr/bin/env python3
"""附件缓存回归（P0 响应头 / 304 + P1 读穿透磁盘缓存 · 2026-10-12）。

背景：图片缓存研究（``docs/评估/图片缓存与本地同步方案评估.md``）实测发现
``/view`` 原本既不发 ``Cache-Control`` 也不认 ``If-None-Match``：同一张
7MB 衣柜原图每次预览都回源 WebDAV（冷取 11.4s，本地盘读同一文件 18ms，
630 倍差距），且刷新就重复付一次。两个级别各自堵一层：

* **P0 · 浏览器层**：两条预览路径补 ``Cache-Control`` + ``ETag``，流式
  代理路径支持 ``If-None-Match`` → 304（零回源）；
* **P1 · 后端层**：读穿透磁盘缓存（``services/attachment_cache.py``）——
  第一次回源时顺手把字节落到本地盘，第二次起直接吐本地（18ms 级），
  覆盖首次访问 / 刷新验证 / 无 Service Worker 的非安全上下文。

§1–§4 覆盖 P0，§5 覆盖 P1：命中不回源、断连不留半成品、软删除传播
（去重共享的缓存要活着）、上传预热、local 引擎不写缓存、LRU 淘汰、
过期 ``.part`` 清扫、配置默认值与相对路径基准。

用法（不需要 pytest，也不需要起服务）::

    cd backend && python tests/attachment_cache_test.py
    cd backend && python tests/attachment_cache_test.py --keep   # 保留临时目录

⚠️ 与 ``smoke_test.py`` 同一套纪律：**绝不碰 ``data/ledger.db``** ——
本脚本复制 ``config.yaml`` 到临时目录、改写其中的 ``sqlite.path``，用
``LEDGER_CONFIG_PATH`` 指过去（必须在 import ``app.main`` **之前**设置：
settings 是 import 时载入的快照）。跑完删掉整个临时目录。缓存目录同样
指到临时处（``storage.cache_dir``），不碰仓库真实的 ``data/attachments-cache/``。

为什么不起真服务而是用 TestClient：被测行为全是**响应头、状态码与本地
文件系统效果**，走内存 ASGI 就能完整观测；起进程反而多一层端口占用与
清理不干净的风险。WebDAV 取数链路（PROPFIND / GET 的真实速度）不在这里
测 —— 研究阶段已用真网盘端到端验过，这里只关心「字节走对了没有」。
"""
from __future__ import annotations

import atexit
import os
import pathlib
import shutil
import sys
import tempfile
import time
from urllib.parse import quote

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

def _make_config(tmp: pathlib.Path) -> pathlib.Path:
    """复制 config.yaml，只改 sqlite.path 指向临时库。

    与 ``smoke_test._make_config`` 同一判据：用「新路径在不在」回读校验 ——
    抄写静默失效会让临时实例连回真实库，而本脚本虽不写业务数据，
    「连到真实库」这件事本身就不该发生。
    """
    out: list[str] = []
    for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
        if line.startswith("    path: ../data/ledger.db"):
            out.append(f"    path: {(tmp / 'attcache.db').as_posix()}")
        else:
            out.append(line)
    cfg = tmp / "config.yaml"
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
    text = cfg.read_text(encoding="utf-8")
    if (tmp / "attcache.db").as_posix() not in text:
        raise SystemExit(
            "临时配置没写进 sqlite 路径（config.yaml 的 database.sqlite.path 变了？）"
        )
    return cfg

def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    mark = "✅" if cond else "❌"
    print(f"  {mark} {name}" + (f" —— {detail}" if detail and not cond else ""))

def _cleanup() -> None:
    if _TMP.exists() and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)
    print(f"  临时目录：{_TMP}（{'保留（--keep）' if _KEEP else '已删除'}）")

def _fake_stream(self, file_key: str):
    _stream_calls["n"] += 1
    yield b"fake-webdav-image-bytes"

def main() -> None:
    """执行体（模块被 import 时不再运行）。

    ⚠️ 这段曾以**模块级**顺序执行 —— 于是 pytest 收集到本文件时会真把
    整套用例跑一遍（建临时库、注册用户、逐条断言），import 一个测试模块
    不该有这种副作用。收进 `main()` 并由 `__main__` 闸门调用后，import
    本模块零副作用，而断言一条不少、函数名一个不改（`check` / `_cleanup` /
    `_fake_stream` / `_make_config` 仍留在模块级）。

    下面那批 `global` 是**语义等价**的必需品（见 `smoke_test.py` 同一段说明）：
    它们原本都是模块级赋值，收进函数后会退化成局部名，而 `check()` 读的
    `PASS` / `FAIL`、`_cleanup()` 读的 `_TMP` 都必须是同一份。
    """
    global AUTH, Attachment, CACHE_KEY, ETAG_A, ETAG_B, EXPECT_CC, FAIL, LEDGER_ID, LOCAL_KEY, PASS, SHARED_KEY, SHA_A
    global SHA_B, TestClient, User, WEBDAV_KEY, WEBDAV_KEY_NO_DIGEST, _CACHE_DIR, _KEEP, _LOCAL_DIR, _TMP, _cache_path, _cleanup, _exploding_chunks
    global _fake_store, _fake_stream, _key, _make_config, _stream_calls, app, attachment_cache, before, check, client, db, fresh
    global it, it2, local_up_key, name, new_id, old_ts, r, row, s, saved_dir, saved_engine, saved_limit
    global saved_store, select, session, settings, sp, stale, static_url, token, up_key, user_id
    # ==================================================================
    # 临时实例（这一段存在的唯一理由是「别把真实账本卷进来」）
    # ==================================================================
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-attcache-"))
    _KEEP = "--keep" in sys.argv




    os.environ["LEDGER_CONFIG_PATH"] = str(_make_config(_TMP))
    for _key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        os.environ.pop(_key, None)
    sys.path.insert(0, str(BACKEND_DIR))

    from fastapi.testclient import TestClient  # noqa: E402
    from sqlalchemy import select  # noqa: E402

    from app.core.config import settings  # noqa: E402
    from app.db.engine import db  # noqa: E402
    from app.db.models import Attachment, User  # noqa: E402
    from app.main import app  # noqa: E402
    from app.services import storage_providers as sp  # noqa: E402

    PASS, FAIL = [], []






    atexit.register(_cleanup)


    # ==================================================================
    # 测试布置
    # ==================================================================
    # WebDAVProvider.stream 换成假生成器：被测行为是「响应头与状态码」，
    # 不需要真连网盘。带计数器 —— P1 要断言「缓存命中后不再调 provider」。
    _stream_calls = {"n": 0}




    sp.WebDAVProvider.stream = _fake_stream

    # storage_local_dir 是 property（读 raw），往 raw 里塞值即生效 ——
    # 默认值按 BACKEND_DIR 解析到仓库 data/attachments，测试文件不能落在那里。
    _LOCAL_DIR = _TMP / "local-attachments"
    _LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    settings.raw.setdefault("storage", {}).setdefault("local", {})["storage_dir"] = str(_LOCAL_DIR)

    # P1：读缓存目录同样指到临时处（config.yaml 里已按默认写好，但测试产物
    # 不能落在仓库真实的 data/attachments-cache/）。
    _CACHE_DIR = _TMP / "attachments-cache"
    settings.raw.setdefault("storage", {})["cache_dir"] = str(_CACHE_DIR)

    SHA_A = "a" * 64                      # 有摘要的 webdav 附件
    SHA_B = "b" * 64                      # 有摘要的 local 附件
    WEBDAV_KEY = "att_wdtest_IMG_9919.jpeg"
    WEBDAV_KEY_NO_DIGEST = "att_wdtest_无摘要.jpeg"
    # 带子目录 + 中文：锁住 LocalProvider.get_preview_url 的 quote(safe='/') 编码
    LOCAL_KEY = "待办/att_localtest_小票.jpg"
    EXPECT_CC = "private, max-age=31536000, immutable"

    with TestClient(app) as client:
        # Starlette 的 TestClient 默认**跟随重定向** —— 那会把 302 路径的断言
        # 全变成「最终落地的 200」，测不到重定向本身。显式关掉。
        client.follow_redirects = False

        # ── 注册 + 登录（多用户版之后一切请求都要令牌）──
        s = client.post("/api/auth/register", json={
            "username": "attcache", "password": "attcache12345",
            "displayName": "缓存探针",
        })
        check("注册测试用户", s.status_code in (200, 201), f"HTTP {s.status_code} {s.text[:120]}")
        token = s.json()["token"]
        user_id = s.json()["user"]["id"]
        AUTH = {"Authorization": f"Bearer {token}"}

        # get_repos 按 User.default_ledger_id 隔离（core/deps.py）。附件行的
        # ledger_id 必须填真实值，否则仓储的 ledger 作用域会把这些行当成
        # 「别人家的数据」——P1 的存活引用查询（delete_attachment 里的
        # siblings 检查）走的正是这条作用域。default_ledger_id 为 NULL 时
        # 作用域回退 user_id，传 None 与不传等价。
        with db.session() as session:
            row = session.execute(
                select(User.default_ledger_id).where(User.id == user_id)
            ).first()
        LEDGER_ID = row[0] if row else None

        # ── 造三行附件（绕过上传链路：upload_and_bind 会真 PUT 网盘）──
        with db.session() as session:
            session.add(Attachment(
                id="att_wd_a", user_id=user_id, ledger_id=LEDGER_ID, provider="webdav",
                file_key=WEBDAV_KEY, file_name="IMG_9919.jpeg",
                mime_type="image/jpeg", size_bytes=len(b"fake-webdav-image-bytes"),
                sha256=SHA_A, ref_type="asset", ref_id="probe_asset",
            ))
            session.add(Attachment(
                id="att_wd_nod", user_id=user_id, ledger_id=LEDGER_ID, provider="webdav",
                file_key=WEBDAV_KEY_NO_DIGEST, file_name="无摘要.jpeg",
                mime_type="image/jpeg", size_bytes=17, sha256=None,
                ref_type="asset", ref_id="probe_asset",
            ))
            session.add(Attachment(
                id="att_local_a", user_id=user_id, ledger_id=LEDGER_ID, provider="local",
                file_key=LOCAL_KEY, file_name="小票.jpg",
                mime_type="image/jpeg", size_bytes=11, sha256=SHA_B,
                ref_type="todo", ref_id="probe_todo",
            ))
            session.commit()
        # local 附件的真实文件（待办子目录：顺带锁住带子目录的 file_key）
        (_LOCAL_DIR / "待办").mkdir(parents=True, exist_ok=True)
        (_LOCAL_DIR / LOCAL_KEY).write_bytes(b"local-bytes")

        ETAG_A = f'"sha256-{SHA_A}"'
        ETAG_B = f'"sha256-{SHA_B}"'

        print("\n§1 webdav 流式代理：缓存头 + If-None-Match → 304")
        r = client.get("/api/attachments/att_wd_a/view", headers=AUTH)
        check("首次预览 200", r.status_code == 200, f"HTTP {r.status_code}")
        check("Cache-Control 正确", r.headers.get("cache-control") == EXPECT_CC,
              r.headers.get("cache-control"))
        check("ETag = sha256", r.headers.get("etag") == ETAG_A, r.headers.get("etag"))
        check("body 是代理流", r.content == b"fake-webdav-image-bytes", repr(r.content[:40]))

        r = client.get("/api/attachments/att_wd_a/view",
                       headers={**AUTH, "If-None-Match": ETAG_A})
        check("精确 ETag → 304", r.status_code == 304, f"HTTP {r.status_code}")
        check("304 无 body", not r.content, repr(r.content[:40]))
        check("304 带回 ETag", r.headers.get("etag") == ETAG_A)
        check("304 带回 Cache-Control", r.headers.get("cache-control") == EXPECT_CC)

        r = client.get("/api/attachments/att_wd_a/view",
                       headers={**AUTH, "If-None-Match": "*"})
        check("If-None-Match: * → 304", r.status_code == 304, f"HTTP {r.status_code}")

        r = client.get("/api/attachments/att_wd_a/view",
                       headers={**AUTH, "If-None-Match": f"W/{ETAG_A}"})
        check("W/ 弱标记 → 304", r.status_code == 304, f"HTTP {r.status_code}")

        r = client.get("/api/attachments/att_wd_a/view",
                       headers={**AUTH, "If-None-Match": f'"sha256-zzz", {ETAG_A}'})
        check("ETag 列表含正确值 → 304", r.status_code == 304, f"HTTP {r.status_code}")

        r = client.get("/api/attachments/att_wd_a/view",
                       headers={**AUTH, "If-None-Match": '"sha256-zzz"'})
        check("错误 ETag → 200 全量", r.status_code == 200, f"HTTP {r.status_code}")
        check("错误 ETag 仍给 body", r.content == b"fake-webdav-image-bytes")

        print("\n§2 无 sha256 的存量附件：只发 Cache-Control，绝不误 304")
        r = client.get("/api/attachments/att_wd_nod/view", headers=AUTH)
        check("200", r.status_code == 200, f"HTTP {r.status_code}")
        check("有 Cache-Control", r.headers.get("cache-control") == EXPECT_CC)
        check("无 ETag", "etag" not in r.headers, r.headers.get("etag"))
        r = client.get("/api/attachments/att_wd_nod/view",
                       headers={**AUTH, "If-None-Match": "*"})
        check("带 * 也不会 304（没有可验证的表示）", r.status_code == 200,
              f"HTTP {r.status_code}")

        print("\n§3 local 302 重定向：/view 与静态落点各发各的头")
        r = client.get("/api/attachments/att_local_a/view", headers=AUTH)
        check("/view → 302", r.status_code == 302, f"HTTP {r.status_code}")
        check("Location 指向静态落点",
              "/attachments-static/" in r.headers.get("location", ""),
              r.headers.get("location"))
        check("302 也带 Cache-Control", r.headers.get("cache-control") == EXPECT_CC,
              r.headers.get("cache-control"))
        r = client.get("/api/attachments/att_local_a/view",
                       headers={**AUTH, "If-None-Match": ETAG_B})
        check("带 If-None-Match 也回 302（304 只在流式代理路径）",
              r.status_code == 302, f"HTTP {r.status_code}")

        static_url = "/attachments-static/" + quote(LOCAL_KEY, safe="/")
        r = client.get(static_url, headers=AUTH)
        check("静态落点 200", r.status_code == 200, f"HTTP {r.status_code}")
        check("静态落点 Cache-Control", r.headers.get("cache-control") == EXPECT_CC,
              r.headers.get("cache-control"))
        check("静态落点 ETag 与 /view 同口径", r.headers.get("etag") == ETAG_B,
              r.headers.get("etag"))
        check("静态落点 body", r.content == b"local-bytes")
        r = client.get(static_url, headers={**AUTH, "If-None-Match": ETAG_B})
        check("静态落点 If-None-Match → 304", r.status_code == 304, f"HTTP {r.status_code}")

        print("\n§4 边界：404 / 鉴权 / 路径穿越不回归")
        r = client.get("/api/attachments/att_nope/view", headers=AUTH)
        check("不存在的附件 → 404", r.status_code == 404, f"HTTP {r.status_code}")
        r = client.get("/api/attachments/att_wd_a/view")
        check("无令牌 → 401/403", r.status_code in (401, 403), f"HTTP {r.status_code}")
        r = client.get("/attachments-static/att_wdtest_不存在.jpeg")
        check("静态落点不存在 → 404", r.status_code == 404, f"HTTP {r.status_code}")
        r = client.get("/attachments-static/..%2F..%2Fconfig%2Fconfig.yaml")
        check("路径穿越 → 400/404（绝不是 200）", r.status_code in (400, 404),
              f"HTTP {r.status_code}")

        print("\n§5 P1 读穿透磁盘缓存：命中不回源 / 断连不留半成品 / 删除传播 / 淘汰")

        from app.services import attachment_cache

        def _cache_path(key: str) -> pathlib.Path:
            return attachment_cache.cache_path_for(key)

        # ---- 5.1 未命中 → 回源并落盘；再访问 → 不再调 provider ----
        CACHE_KEY = "att_wdtest_cacheable_大图.jpeg"
        with db.session() as session:
            session.add(Attachment(
                id="att_wd_cache", user_id=user_id, ledger_id=LEDGER_ID, provider="webdav",
                file_key=CACHE_KEY, file_name="大图.jpeg",
                mime_type="image/jpeg", size_bytes=24, sha256="c" * 64,
                ref_type="asset", ref_id="probe_asset",
            ))
            session.commit()
        before = _stream_calls["n"]
        r = client.get("/api/attachments/att_wd_cache/view", headers=AUTH)
        check("首次预览 200（未命中，回源）", r.status_code == 200, f"HTTP {r.status_code}")
        check("首次只调一次 provider", _stream_calls["n"] == before + 1,
              f"calls={_stream_calls['n']} before={before}")
        check("回源后缓存文件已落盘", _cache_path(CACHE_KEY).is_file(), str(_cache_path(CACHE_KEY)))
        check("缓存内容与代理流一致",
              _cache_path(CACHE_KEY).read_bytes() == b"fake-webdav-image-bytes")
        r = client.get("/api/attachments/att_wd_cache/view", headers=AUTH)
        check("二次预览 200（命中本地缓存）", r.status_code == 200, f"HTTP {r.status_code}")
        check("命中不再调 provider", _stream_calls["n"] == before + 1,
              f"calls={_stream_calls['n']}")
        check("命中仍带 Cache-Control", r.headers.get("cache-control") == EXPECT_CC)
        check("命中仍带 ETag", r.headers.get("etag") == '"sha256-' + "c" * 64 + '"')
        check("命中 body 一致", r.content == b"fake-webdav-image-bytes")
        r = client.get("/api/attachments/att_wd_cache/view",
                       headers={**AUTH, "If-None-Match": '"sha256-' + "c" * 64 + '"'})
        check("命中 + If-None-Match → 304（连盘都不读）", r.status_code == 304,
              f"HTTP {r.status_code}")

        # ---- 5.2 上游炸 / 客户端断连：半成品当场扫掉 ----
        def _exploding_chunks():
            yield b"first-chunk"
            raise RuntimeError("网盘炸了（模拟）")

        it = attachment_cache.populate("att_wdtest_explode.jpeg", _exploding_chunks())
        check("tee 透传第一块", next(it) == b"first-chunk")
        try:
            next(it)
            check("上游异常向上抛", False, "异常没出来")
        except RuntimeError:
            check("上游异常向上抛", True)
        it.close()
        check("异常后无半成品缓存", not _cache_path("att_wdtest_explode.jpeg").is_file())
        check("异常后无 .part 残留", not list(_CACHE_DIR.glob(".part.*")))

        # 客户端断连 = 生成器被 close（GeneratorExit 落在 yield 上），
        # 与上游异常走同一段 except BaseException 兜底
        it2 = attachment_cache.populate("att_wdtest_abort.jpeg", iter([b"aa", b"bb", b"cc"]))
        check("断连前拿到一块", next(it2) == b"aa")
        it2.close()
        check("断连后无半成品缓存", not _cache_path("att_wdtest_abort.jpeg").is_file())
        check("断连后无 .part 残留", not list(_CACHE_DIR.glob(".part.*")))

        # ---- 5.3 删除传播：无存活引用才扫；去重共享的继续活 ----
        r = client.delete("/api/attachments/att_wd_cache", headers=AUTH)
        check("软删除 200", r.status_code == 200, f"HTTP {r.status_code}")
        check("软删除后缓存副本被扫掉", not _cache_path(CACHE_KEY).is_file())

        SHARED_KEY = "att_wdtest_shared.jpeg"
        with db.session() as session:
            session.add(Attachment(
                id="att_share_1", user_id=user_id, ledger_id=LEDGER_ID, provider="webdav",
                file_key=SHARED_KEY, file_name="shared.jpeg",
                mime_type="image/jpeg", size_bytes=24, sha256="e" * 64,
                ref_type="asset", ref_id="probe_asset",
            ))
            session.add(Attachment(
                id="att_share_2", user_id=user_id, ledger_id=LEDGER_ID, provider="webdav",
                file_key=SHARED_KEY, file_name="shared.jpeg",
                mime_type="image/jpeg", size_bytes=24, sha256="e" * 64,
                ref_type="todo", ref_id="probe_todo",
            ))
            session.commit()
        before = _stream_calls["n"]
        r = client.get("/api/attachments/att_share_1/view", headers=AUTH)
        check("共享 file_key 首次预览 200", r.status_code == 200, f"HTTP {r.status_code}")
        check("共享文件只落一份缓存", _cache_path(SHARED_KEY).is_file())
        check("首次只回源一次", _stream_calls["n"] == before + 1,
              f"calls={_stream_calls['n']} before={before}")
        r = client.delete("/api/attachments/att_share_1", headers=AUTH)
        check("删其中一条：缓存还在（另一条还活着）", _cache_path(SHARED_KEY).is_file())
        r = client.get("/api/attachments/att_share_2/view", headers=AUTH)
        check("存活引用仍命中缓存（没再回源）",
              r.status_code == 200 and _stream_calls["n"] == before + 1,
              f"calls={_stream_calls['n']} before={before}")
        r = client.delete("/api/attachments/att_share_2", headers=AUTH)
        check("最后一条也删了：缓存才扫掉", not _cache_path(SHARED_KEY).is_file())

        # ---- 5.4 上传路径预热；local 引擎不写缓存 ----
        from app.db.base import new_id

        def _fake_store(self, content, filename, content_type, folder=""):
            return f"比特球云盘/应用数据/LedgeArk/{new_id('att_')}_{filename}"

        saved_store = sp.WebDAVProvider.store
        saved_engine = settings.raw["storage"].get("engine")
        sp.WebDAVProvider.store = _fake_store
        # 钉成 webdav：本节替身了 WebDAVProvider.store/.stream，测的就是 webdav 上传预热落缓存。
        # 不钉的话，config.yaml 默认 engine=local 时上传按设计不写缓存，这条断言必红。
        settings.raw["storage"]["engine"] = "webdav"
        try:
            r = client.post(
                "/api/attachments/upload?refType=asset&refId=probe_upload",
                files={"file": ("probe.jpg", b"upload-bytes-1234", "image/jpeg")},
                headers=AUTH,
            )
            check("webdav 上传 201", r.status_code == 201, f"HTTP {r.status_code} {r.text[:120]}")
            up_key = r.json()["fileKey"]
            check("上传后缓存已有副本（零成本预热）", _cache_path(up_key).is_file(), up_key)

            # local 引擎：文件本就在本地盘，不写缓存
            settings.raw["storage"]["engine"] = "local"
            r = client.post(
                "/api/attachments/upload?refType=asset&refId=probe_upload",
                files={"file": ("local.jpg", b"local-upload-bytes", "image/jpeg")},
                headers=AUTH,
            )
            check("local 上传 201", r.status_code == 201, f"HTTP {r.status_code} {r.text[:120]}")
            local_up_key = r.json()["fileKey"]
            check("local 引擎不写缓存", not _cache_path(local_up_key).is_file())
            check("local 文件落在 storage_local_dir", (_LOCAL_DIR / local_up_key).is_file())
        finally:
            settings.raw["storage"]["engine"] = saved_engine if saved_engine is not None else "webdav"
            sp.WebDAVProvider.store = saved_store

        # ---- 5.5 淘汰：超限按 mtime 扫最旧的 ----
        saved_limit = settings.raw["storage"].get("cache_max_bytes")
        settings.raw["storage"]["cache_max_bytes"] = 40        # 每份 24 字节，放不下两份
        try:
            attachment_cache.store_bytes("k_old", b"o" * 24)
            time.sleep(0.01)                                   # 保证 mtime 有序
            attachment_cache.store_bytes("k_new", b"n" * 24)
            check("超限淘汰最旧的一份", not _cache_path("k_old").is_file())
            check("新写的活着", _cache_path("k_new").is_file())
        finally:
            if saved_limit is None:
                settings.raw["storage"].pop("cache_max_bytes", None)
            else:
                settings.raw["storage"]["cache_max_bytes"] = saved_limit

        # ---- 5.6 过期 .part 清扫；未过期的不动 ----
        stale = _CACHE_DIR / ".part.stale.999"
        stale.write_bytes(b"stale-part-junk")
        fresh = _CACHE_DIR / ".part.fresh.999"
        fresh.write_bytes(b"fresh-part-in-progress")
        old_ts = time.time() - 7200
        os.utime(stale, (old_ts, old_ts))
        attachment_cache.store_bytes("trigger", b"t" * 8)      # 任意写一次都会顺带清扫
        check("过期 .part 被扫掉", not stale.exists())
        check("未过期的 .part 不动", fresh.exists())
        fresh.unlink(missing_ok=True)

        # ---- 5.7 配置：默认值 / 相对路径基准 / 非法值兜底 ----
        saved_dir = settings.raw["storage"].pop("cache_dir", None)
        try:
            check("默认目录按 backend/ 解析",
                  settings.storage_cache_dir == (BACKEND_DIR / "../data/attachments-cache").resolve(),
                  str(settings.storage_cache_dir))
            check("默认容积 512MB", settings.storage_cache_max_bytes == 512 * 1024 * 1024)
            settings.raw["storage"]["cache_dir"] = "相对/探针"
            check("相对路径按 backend/ 基准解析",
                  settings.storage_cache_dir == (BACKEND_DIR / "相对/探针").resolve(),
                  str(settings.storage_cache_dir))
        finally:
            settings.raw["storage"]["cache_dir"] = saved_dir if saved_dir else str(_CACHE_DIR)
        settings.raw["storage"]["cache_max_bytes"] = "不是数字"
        check("非法容积回退默认", settings.storage_cache_max_bytes == 512 * 1024 * 1024)
        settings.raw["storage"]["cache_max_bytes"] = 0
        check("0 = 不限量", settings.storage_cache_max_bytes == 0)
        settings.raw["storage"].pop("cache_max_bytes", None)

    print(f"\n通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
    if FAIL:
        for name in FAIL:
            print(f"  ❌ {name}")
        raise SystemExit(1)
    print("全部通过 ✅")


if __name__ == "__main__":
    main()
