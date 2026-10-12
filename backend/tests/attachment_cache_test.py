#!/usr/bin/env python3
"""附件缓存头回归（P0 · 2026-10-12）——Cache-Control / ETag / 304 三条路径。

背景：图片缓存研究（``docs/评估/图片缓存与本地同步方案评估.md``）实测发现
``/view`` 原本既不发 ``Cache-Control`` 也不认 ``If-None-Match``：同一张
7MB 衣柜原图每次预览都回源 WebDAV（冷取 11.4s，本地盘读同一文件 18ms，
630 倍差距），且刷新就重复付一次。P0 给两条预览路径补上缓存：

* **流式代理**（webdav，``preview_url=None``）：``/view`` 直接发头，
  并支持 ``If-None-Match`` → 304；
* **302 重定向**（local）：``/view`` 与它的落点
  ``/attachments-static/{file_key}`` 各发各的头（浏览器跟随后对落点发
  条件请求，所以 304 判定在落点那一侧，见 ``main.py::serve_attachment``）。

用法（不需要 pytest，也不需要起服务）::

    cd backend && python tests/attachment_cache_test.py
    cd backend && python tests/attachment_cache_test.py --keep   # 保留临时目录

⚠️ 与 ``smoke_test.py`` 同一套纪律：**绝不碰 ``data/ledger.db``** ——
本脚本复制 ``config.yaml`` 到临时目录、改写其中的 ``sqlite.path``，用
``LEDGER_CONFIG_PATH`` 指过去（必须在 import ``app.main`` **之前**设置：
settings 是 import 时载入的快照）。跑完删掉整个临时目录。

为什么不起真服务而是用 TestClient：被测行为全是**响应头与状态码**，
走内存 ASGI 就能完整观测；起进程反而多一层端口占用与清理不干净的风险。
WebDAV 取数链路（PROPFIND / GET 的真实速度）不在这里测 —— 研究阶段已用
真网盘端到端验过，这里只关心「头发得对不对」。
"""
from __future__ import annotations

import atexit
import os
import pathlib
import shutil
import sys
import tempfile
from urllib.parse import quote

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

# ==================================================================
# 临时实例（这一段存在的唯一理由是「别把真实账本卷进来」）
# ==================================================================
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-attcache-"))
_KEEP = "--keep" in sys.argv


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


os.environ["LEDGER_CONFIG_PATH"] = str(_make_config(_TMP))
for _key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
    os.environ.pop(_key, None)
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.engine import db  # noqa: E402
from app.db.models import Attachment  # noqa: E402
from app.main import app  # noqa: E402
from app.services import storage_providers as sp  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    mark = "✅" if cond else "❌"
    print(f"  {mark} {name}" + (f" —— {detail}" if detail and not cond else ""))


def _cleanup() -> None:
    if _TMP.exists() and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)
    print(f"  临时目录：{_TMP}（{'保留（--keep）' if _KEEP else '已删除'}）")


atexit.register(_cleanup)


# ==================================================================
# 测试布置
# ==================================================================
# WebDAVProvider.stream 换成假生成器：被测行为是「响应头与状态码」，
# 不需要真连网盘。
def _fake_stream(self, file_key: str):
    yield b"fake-webdav-image-bytes"


sp.WebDAVProvider.stream = _fake_stream

# storage_local_dir 是 property（读 raw），往 raw 里塞值即生效 ——
# 默认值按 BACKEND_DIR 解析到仓库 data/attachments，测试文件不能落在那里。
_LOCAL_DIR = _TMP / "local-attachments"
_LOCAL_DIR.mkdir(parents=True, exist_ok=True)
settings.raw.setdefault("storage", {}).setdefault("local", {})["storage_dir"] = str(_LOCAL_DIR)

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

    # ── 造三行附件（绕过上传链路：upload_and_bind 会真 PUT 网盘）──
    with db.session() as session:
        session.add(Attachment(
            id="att_wd_a", user_id=user_id, provider="webdav",
            file_key=WEBDAV_KEY, file_name="IMG_9919.jpeg",
            mime_type="image/jpeg", size_bytes=len(b"fake-webdav-image-bytes"),
            sha256=SHA_A, ref_type="asset", ref_id="probe_asset",
        ))
        session.add(Attachment(
            id="att_wd_nod", user_id=user_id, provider="webdav",
            file_key=WEBDAV_KEY_NO_DIGEST, file_name="无摘要.jpeg",
            mime_type="image/jpeg", size_bytes=17, sha256=None,
            ref_type="asset", ref_id="probe_asset",
        ))
        session.add(Attachment(
            id="att_local_a", user_id=user_id, provider="local",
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

print(f"\n通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
if FAIL:
    for name in FAIL:
        print(f"  ❌ {name}")
    raise SystemExit(1)
print("全部通过 ✅")
