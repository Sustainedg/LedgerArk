#!/usr/bin/env python3
"""Cloudreve 分片上传的离线单测（**不联网**）。

用法::

    python backend/tests/upload_chunked_test.py

为什么要单独钉住这几条
----------------------
都是「错了也不会报错、只会表现成别的问题」的地方：

* **分片边界**：预签名 URL 把 ``content-length`` 签进了签名，片长与
  Cloudreve 算的不一致时，对象存储回的是 ``SignatureDoesNotMatch``，
  看起来像鉴权坏了。
* **413 的报错文案**：前置 nginx 拦下超限请求时回的是 **HTML**，原实现
  无脑 ``resp.json()``，于是用户看到 ``JSONDecodeError: Expecting value:
  line 1 column 1 (char 0)`` —— 与「文件太大」毫无关联。
* **重名重试**：会话接口不带 ``entity_type=version`` 会被拒成
  ``40004 Object existed``，而小文件那条路重名是直接成功的 ⇒
  「同一个文件，小于 32MB 能传、大于 32MB 报错」。
* **S3 收尾三件套**：分片 ETag 收集 → ``CompleteMultipartUpload`` →
  回调。少最后那步，对象就是 S3 里的**孤儿**（合并成功、空间占了，
  文件却不在目录里）。
"""
from __future__ import annotations

import inspect
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.services.storage_providers as sp                  # noqa: E402
from app.services.storage_providers import CloudreveProvider  # noqa: E402

MiB = 1024 * 1024
PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASSED if cond else FAILED).append(name)
    print(f"  {'✅' if cond else '❌'} {name}{'' if cond else '  ← ' + detail}")


class FakeResp:
    """够用的 ``requests.Response`` 替身。``payload=None`` 表示响应体不是 JSON。"""

    def __init__(self, payload=None, status_code: int = 200, text: str = "",
                 headers: dict | None = None) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = text or ("{}" if payload is None else str(payload))
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("Expecting value: line 1 column 1 (char 0)")
        return self._payload


class FakeRequests:
    """替换模块级 ``requests``，记录每次 put / post。"""

    def __init__(self, put_etags: bool = True) -> None:
        self.puts: list[tuple[str, dict]] = []
        self.posts: list[tuple[str, dict]] = []
        self.put_etags = put_etags

    def put(self, url, **kw):
        self.puts.append((url, kw))
        hdrs = {"ETag": f'"etag-{len(self.puts)}"'} if self.put_etags else {}
        return FakeResp({"ok": 1}, headers=hdrs)

    def post(self, url, **kw):
        self.posts.append((url, kw))
        return FakeResp(payload={}, text="")


class patch:
    """临时替换对象属性（免引入 pytest）。"""

    def __init__(self, obj, name, value):
        self.obj, self.name, self.value = obj, name, value

    def __enter__(self):
        self.had = hasattr(self.obj, self.name)
        self.old = getattr(self.obj, self.name, None)
        setattr(self.obj, self.name, self.value)
        return self.value

    def __exit__(self, *exc):
        if self.had:
            setattr(self.obj, self.name, self.old)
        else:
            delattr(self.obj, self.name)


def provider() -> CloudreveProvider:
    p = CloudreveProvider(base_url="https://cloud.example.com", email="a@b.c", password="x")
    p._login = lambda: "test-token"          # type: ignore[method-assign]
    return p


# ------------------------------------------------------------------
# 1. 分片边界
# ------------------------------------------------------------------
def test_iter_parts_bytes() -> None:
    """字节输入：片长 = chunk_size，最后一片是余数，内容与偏移一致。"""
    size, cs = 60 * MiB, 25 * MiB
    data = bytes(range(256)) * (size // 256)
    parts = list(CloudreveProvider._iter_parts(data, size, cs))
    check("分片数 = ceil(size/chunk_size)", len(parts) == 3, f"实际 {len(parts)}")
    check("分片下标连续从 0 开始", [i for i, _ in parts] == [0, 1, 2])
    check("前 n-1 片长度都等于 chunk_size",
          [len(b) for _, b in parts] == [25 * MiB, 25 * MiB, 10 * MiB],
          str([len(b) for _, b in parts]))
    check("最后一片是余数而非补齐", len(parts[-1][1]) == size - 2 * cs)
    check("第 2 片内容 = data[25MiB:50MiB]",
          parts[1][1] == data[cs:2 * cs])


def test_iter_parts_stream() -> None:
    """流输入：与字节输入产出完全一致的边界与内容（生产路径走这条）。"""
    size, cs = 60 * MiB, 25 * MiB
    data = b"A" * cs + b"B" * cs + b"C" * (10 * MiB)
    parts = list(CloudreveProvider._iter_parts(io.BytesIO(data), size, cs))
    check("流式分片数一致", len(parts) == 3, f"实际 {len(parts)}")
    check("流式分片长度一致", [len(b) for _, b in parts] == [25 * MiB, 25 * MiB, 10 * MiB])
    check("流式分片内容逐片一致",
          parts[0][1] == b"A" * cs and parts[1][1] == b"B" * cs and parts[2][1] == b"C" * (10 * MiB))


def test_iter_parts_truncated_stream() -> None:
    """流比声明的短 → 必须显式报错，不能静默少传一片（会拼出坏文件）。"""
    try:
        list(CloudreveProvider._iter_parts(io.BytesIO(b"x" * 10), 100, 8))
        check("流提前结束会抛错", False, "没有抛异常")
    except ValueError as e:
        check("流提前结束会抛错", "提前结束" in str(e), str(e)[:60])


def test_iter_parts_exact_multiple() -> None:
    """整除时不能多出一个 0 字节的尾巴（会多算一个 part，S3 直接失败）。"""
    parts = list(CloudreveProvider._iter_parts(b"x" * (50 * MiB), 50 * MiB, 25 * MiB))
    check("整除时恰好 2 片", [len(b) for _, b in parts] == [25 * MiB, 25 * MiB],
          str([len(b) for _, b in parts]))


# ------------------------------------------------------------------
# 2. 非 JSON 响应（413 的主要症状）
# ------------------------------------------------------------------
def test_explain_413() -> None:
    """413 的报错必须指向「请求体上限」，且不能是 JSON 解析天书。"""
    resp = FakeResp(status_code=413, text="<html><head><title>413 Request Entity Too Large</title>")
    msg = CloudreveProvider._explain_unparsable(resp)
    check("413 提到 HTTP 413", "413" in msg, msg[:60])
    check("413 提到 nginx 配置项", "client_max_body_size" in msg, msg[:80])
    check("413 不再是 JSON 解析天书", "Expecting value" not in msg)


def test_check_on_html_error() -> None:
    """回归：``_check`` 撞上 HTML 错误页时抛的是人话，不是 JSONDecodeError。"""
    resp = FakeResp(status_code=413, text="<html>413 Request Entity Too Large</html>")
    try:
        provider()._check(resp)
        check("_check 对 HTML 响应会抛 ValueError", False, "没有抛异常")
    except ValueError as e:
        check("_check 抛的是可读 ValueError", "413" in str(e), str(e)[:60])
        check("_check 不再冒出 JSONDecodeError 文案", "Expecting value" not in str(e))


def test_check_passes_json_error_through() -> None:
    """正常 JSON 的 ``code != 0`` 仍走原逻辑（别把真错误吃掉）。"""
    try:
        provider()._check(FakeResp({"code": 40004, "msg": "Object existed"}))
        check("JSON 错误码照常抛出", False, "没有抛异常")
    except ValueError as e:
        check("JSON 错误码照常抛出", str(e) == "Object existed", str(e))


# ------------------------------------------------------------------
# 3. 按大小分派
# ------------------------------------------------------------------
def test_dispatch_small_uses_single_put() -> None:
    """小于阈值 → 单请求 PUT /file/content。"""
    p = provider()
    seen: list[tuple] = []

    def fake_request(method, path, token=None, **kw):
        seen.append((method, path, kw))
        return FakeResp({"code": 0, "data": {"ok": True}})

    p._request = fake_request                       # type: ignore[method-assign]
    p.upload_file("cloudreve://my/a.bin", b"x" * (2 * MiB))
    check("小文件走单次 PUT", seen[0][0] == "PUT" and seen[0][1] == "/file/content",
          str(seen[0][1]))
    check("单次 PUT 用上传专用超时",
          seen[0][2].get("timeout") == CloudreveProvider.UPLOAD_TIMEOUT,
          str(seen[0][2].get("timeout")))


def test_dispatch_large_uses_chunked() -> None:
    """超过阈值 → 交给分片；且**不把整个文件读进内存**（字节是切片、流是逐片读）。"""
    p = provider()
    called: list[tuple] = []
    p._upload_chunked = lambda uri, content, size, ct: called.append((uri, size)) or {}  # type: ignore
    big = 60 * MiB
    p.upload_file("cloudreve://my/big.bin", io.BytesIO(b""), size=big)
    check("大文件走分片", called == [("cloudreve://my/big.bin", big)], str(called))


def test_stream_requires_size() -> None:
    """传流却不给 size → 必须报错（否则会按 0 字节上传建出空文件）。"""
    try:
        provider().upload_file("cloudreve://my/x.bin", io.BytesIO(b"abc"))
        check("流式上传缺 size 会报错", False, "没有抛异常")
    except ValueError as e:
        check("流式上传缺 size 会报错", "size" in str(e), str(e)[:60])


# ------------------------------------------------------------------
# 4. 会话创建：重名重试
# ------------------------------------------------------------------
def test_session_retries_on_object_existed() -> None:
    """40004 时第二次必须带 ``entity_type=version`` —— 这是「覆盖」语义。"""
    p = provider()
    reqs: list[dict] = []

    def fake_request(method, path, token=None, **kw):
        # ⚠️ 必须浅拷贝：重试是在**同一个 dict** 上加 entity_type 的，
        # 存引用会把第一次的记录也改掉，于是「首次不带 entity_type」永远假绿。
        reqs.append(dict(kw.get("json") or {}))
        if len(reqs) == 1:
            return FakeResp({"code": CloudreveProvider.ERR_OBJECT_EXISTED, "msg": "Object existed"})
        return FakeResp({"code": 0, "data": {"session_id": "s1", "chunk_size": 25 * MiB}})

    p._request = fake_request                       # type: ignore[method-assign]
    data = p._create_upload_session("cloudreve://my/a.bin", 40 * MiB, "application/octet-stream", "t")
    check("重名时确实重试了一次", len(reqs) == 2, f"实际 {len(reqs)} 次")
    check("首次不带 entity_type", "entity_type" not in reqs[0], str(reqs[0]))
    check("重试带 entity_type=version", reqs[1].get("entity_type") == "version", str(reqs[1]))
    check("重试后拿到会话", data.get("session_id") == "s1", str(data))


def test_session_other_error_not_retried() -> None:
    """别的错误码不该被当成重名去重试（会把真错误吞掉）。"""
    p = provider()
    n = [0]

    def fake_request(method, path, token=None, **kw):
        n[0] += 1
        return FakeResp({"code": 40000, "msg": "空间不足"})

    p._request = fake_request                       # type: ignore[method-assign]
    try:
        p._create_upload_session("cloudreve://my/a.bin", 40 * MiB, "x", "t")
        check("非重名错误直接抛出", False, "没有抛异常")
    except ValueError as e:
        check("非重名错误直接抛出", "空间不足" in str(e) and n[0] == 1, f"{e} / 调用 {n[0]} 次")


# ------------------------------------------------------------------
# 5. S3 收尾三件套
# ------------------------------------------------------------------
def test_s3_flow() -> None:
    """预签名分片 → CompleteMultipartUpload（带 PartNumber/ETag）→ 回调。"""
    p = provider()
    fake = FakeRequests()
    session = {
        "session_id": "sid-1",
        "chunk_size": 25 * MiB,
        "upload_urls": [f"https://r2.example.com/part{i}" for i in (1, 2, 3)],
        "completeURL": "https://r2.example.com/complete?uploadId=U",
        "callback_secret": "secret-1",
        "storage_policy": {"type": "s3", "id": "jnfm"},
    }
    calls: list[tuple] = []

    def fake_request(method, path, token=None, **kw):
        calls.append((method, path))
        return FakeResp({"code": 0, "data": {}})

    p._request = fake_request                       # type: ignore[method-assign]
    content = b"a" * (25 * MiB) + b"b" * (25 * MiB) + b"c" * (5 * MiB)
    with patch(sp, "requests", fake):
        p._upload_chunks_s3(session, content, len(content), 25 * MiB, "t")

    check("分片按 upload_urls 顺序 PUT", [u for u, _ in fake.puts] == session["upload_urls"],
          str([u.split("/")[-1] for u, _ in fake.puts]))
    check("分片请求体长度正确",
          [len(kw["data"]) for _, kw in fake.puts] == [25 * MiB, 25 * MiB, 5 * MiB])
    check("分片请求体是这一片的内容",
          fake.puts[1][1]["data"] == b"b" * (25 * MiB) and fake.puts[2][1]["data"] == b"c" * (5 * MiB))
    check("调了一次 CompleteMultipartUpload", len(fake.posts) == 1, f"实际 {len(fake.posts)}")
    xml = fake.posts[0][1]["data"].decode()
    check("合并请求打到 completeURL", fake.posts[0][0] == session["completeURL"], fake.posts[0][0])
    check("XML 含 3 个 Part 且 PartNumber 为 1..3",
          xml.count("<Part>") == 3 and all(f"<PartNumber>{i}</PartNumber>" in xml for i in (1, 2, 3)),
          xml[:120])
    check("XML 带上了各片 ETag",
          all(f"<ETag>\"etag-{i}\"</ETag>" in xml for i in (1, 2, 3)), xml[:160])
    check("最后回调了 Cloudreve 入库",
          calls == [("GET", "/callback/s3/sid-1/secret-1")], str(calls))


def test_s3_complete_error_hidden_in_200() -> None:
    """S3 的坑：合并失败也可能回 HTTP 200，错误藏在 ``<Error>`` 里。"""
    p = provider()

    class FakeReq(FakeRequests):
        def post(self, url, **kw):
            self.posts.append((url, kw))
            return FakeResp(status_code=200, text="<Error><Code>InternalError</Code></Error>")

    fake = FakeReq()
    session = {"session_id": "sid", "chunk_size": 25 * MiB,
               "upload_urls": ["https://r2/part1"], "completeURL": "https://r2/complete",
               "callback_secret": "s", "storage_policy": {"type": "s3"}}
    with patch(sp, "requests", fake):
        try:
            p._upload_chunks_s3(session, b"x" * MiB, MiB, 25 * MiB, "t")
            check("HTTP 200 + <Error> 会被判为失败", False, "静默当成功了")
        except ValueError as e:
            check("HTTP 200 + <Error> 会被判为失败", "合并失败" in str(e), str(e)[:70])


def test_s3_missing_etag_is_error() -> None:
    """缺 ETag 头必须报错：拿着空 ETag 去合并，S3 只会给一个更难懂的错。"""
    p = provider()
    fake = FakeRequests(put_etags=False)
    session = {"session_id": "sid", "chunk_size": 25 * MiB,
               "upload_urls": ["https://r2/part1"], "completeURL": "https://r2/complete",
               "callback_secret": "s", "storage_policy": {"type": "s3"}}
    with patch(sp, "requests", fake):
        try:
            p._upload_chunks_s3(session, b"x" * MiB, MiB, 25 * MiB, "t")
            check("缺 ETag 会报错", False, "没有抛异常")
        except ValueError as e:
            check("缺 ETag 会报错", "分片 1/1 上传失败" in str(e), str(e)[:70])


# ------------------------------------------------------------------
# 6. 本机 / 中继策略
# ------------------------------------------------------------------
def test_relay_flow() -> None:
    """本机策略：分片 POST 给 Cloudreve，顺序与 Content-Length 都要对。"""
    p = provider()
    calls: list[tuple] = []

    def fake_request(method, path, token=None, **kw):
        calls.append((method, path, kw))
        return FakeResp({"code": 0, "data": {}})

    p._request = fake_request                       # type: ignore[method-assign]
    session = {"session_id": "sid-9", "chunk_size": 25 * MiB,
               "storage_policy": {"type": "local"}}
    content = b"a" * (25 * MiB) + b"b" * (3 * MiB)
    p._upload_chunks_relay(session, content, len(content), 25 * MiB, "t")
    check("按 index 顺序 POST 分片",
          [c[1] for c in calls] == ["/file/upload/sid-9/0", "/file/upload/sid-9/1"],
          str([c[1] for c in calls]))
    check("每片带 Content-Length",
          [c[2]["headers"]["Content-Length"] for c in calls] == [str(25 * MiB), str(3 * MiB)],
          str([c[2]["headers"].get("Content-Length") for c in calls]))
    check("分片体长度正确", [len(c[2]["data"]) for c in calls] == [25 * MiB, 3 * MiB])


def test_encrypt_policy_refuses() -> None:
    """策略启用了服务端加密 → 必须拒绝，不能写出一个打不开的文件。"""
    p = provider()

    def fake_request(method, path, token=None, **kw):
        return FakeResp({"code": 0, "data": {"session_id": "s", "chunk_size": 25 * MiB,
                                             "encrypt_metadata": {"cipher": "aes-256-ctr"}}})

    p._request = fake_request                       # type: ignore[method-assign]
    try:
        p._upload_chunked("cloudreve://my/a.bin", b"x" * (40 * MiB), 40 * MiB, "x")
        check("加密策略被拒绝", False, "居然继续上传了")
    except ValueError as e:
        check("加密策略被拒绝", "加密" in str(e), str(e)[:60])


def test_upload_timeout_differs() -> None:
    """上传超时必须显著大于通用超时（否则大文件失败原因会变成 ReadTimeout）。"""
    check("存在独立的 UPLOAD_TIMEOUT",
          CloudreveProvider.UPLOAD_TIMEOUT > CloudreveProvider.TIMEOUT * 10,
          f"{CloudreveProvider.TIMEOUT} → {CloudreveProvider.UPLOAD_TIMEOUT}")
    check("上传类方法都传了 UPLOAD_TIMEOUT",
          all("UPLOAD_TIMEOUT" in inspect.getsource(f) for f in (
              CloudreveProvider._put_content, CloudreveProvider._session_json,
              CloudreveProvider._upload_chunks_s3, CloudreveProvider._upload_chunks_relay,
              CloudreveProvider._notify_s3_upload)))


# ------------------------------------------------------------------
# 7. 瞬时故障重试（SSL EOF / 连接被掐断）
#   实测：跨境链路上 25 MiB 的分片 PUT 约 22% 概率报 SSLEOFError，
#   而同一链路的小请求 40/40 全通 —— 必须靠重试兜住。
# ------------------------------------------------------------------
def test_retry_recovers_from_transient() -> None:
    """传输层瞬时故障要重试，第 N 次成功后返回结果。"""
    p = provider()
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise sp.requests.exceptions.SSLError("SSL: UNEXPECTED_EOF_WHILE_READING")
        return "ok"

    with patch(p, "PART_RETRY_BACKOFF", 0):
        out = p._retry(flaky, what="探针")
    check("瞬时故障重试到成功", out == "ok" and calls["n"] == 3, str(calls))


def test_retry_exhausts_raises_original() -> None:
    """重试用尽后必须抛**原始异常** —— 吞掉就再也分不出「网络坏」还是「参数错」。"""
    p = provider()
    calls = {"n": 0}

    def always_fail():
        calls["n"] += 1
        raise sp.requests.exceptions.SSLError("boom")

    with patch(p, "PART_RETRY_BACKOFF", 0):
        try:
            p._retry(always_fail, what="探针")
            check("重试用尽后抛错", False, "没有抛异常")
        except sp.requests.exceptions.SSLError as e:
            check("重试用尽后抛原始 SSLError", "boom" in str(e), str(e)[:40])
    check("重试次数 = PART_RETRIES", calls["n"] == CloudreveProvider.PART_RETRIES, str(calls))


def test_retry_skips_deterministic_errors() -> None:
    """确定性失败（签名错 / 业务错）**不**重试 —— 重试只会拖长排查时间。"""
    p = provider()
    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise ValueError("SignatureDoesNotMatch")

    with patch(p, "PART_RETRY_BACKOFF", 0):
        try:
            p._retry(boom, what="探针")
        except ValueError:
            pass
    check("确定性失败只跑一次", calls["n"] == 1, str(calls))


def test_s3_part_retry_recovers() -> None:
    """端到端：首片先报 SSL EOF，重试后整体仍要传完（不把整次上传废掉）。"""
    p = provider()
    state = {"n": 0}
    # ⚠️ 必须先取出来：下面会把 sp.requests 换成替身，届时
    # ``sp.requests.exceptions`` 就不存在了（踩过）。
    ssl_err = sp.requests.exceptions.SSLError

    class FlakyRequests(FakeRequests):
        def put(self, url, **kw):
            state["n"] += 1
            if state["n"] == 1:
                raise ssl_err("SSL: UNEXPECTED_EOF_WHILE_READING")
            return super().put(url, **kw)

    fr = FlakyRequests()
    size, cs = 30 * MiB, 25 * MiB
    session = {"session_id": "s", "uri": "cloudreve://my/x.bin", "chunk_size": cs,
               "completeURL": "https://s3/complete", "callback_secret": "sec",
               "storage_policy": {"type": "s3"},
               "upload_urls": ["https://s3/p0", "https://s3/p1"]}
    p._request = lambda *a, **kw: FakeResp({"code": 0, "data": {}})  # 离线：回调不联网
    with patch(sp, "requests", fr), patch(p, "PART_RETRY_BACKOFF", 0):
        p._upload_chunks_s3(session, b"x" * size, size, cs, "t")
    check("首片 SSL EOF 后重试成功", state["n"] == 3, f"尝试次数 {state['n']}")
    check("两片最终都发出去了", len(fr.puts) == 2, f"成功 put {len(fr.puts)}")


def test_chunk_network_error_message() -> None:
    """网络错必须点名「不是 Cloudreve 的锁」，并给出代理线索 —— 否则排查方向会跑偏。"""
    msg = CloudreveProvider._chunk_network_error(
        "x.bin 分片 1/3", sp.requests.exceptions.SSLError("EOF"), retries=3)
    check("网络错说明不是 Cloudreve 的锁", "不是 Cloudreve 的锁" in msg, msg[:120])
    check("网络错给出代理线索", "PROXY" in msg, msg[:120])
    check("网络错说明锁已释放", "锁已释放" in msg, msg[:120])


# ------------------------------------------------------------------
# 8. 上传会话锁（用户报的「文件被锁定无法上传」）
# ------------------------------------------------------------------
def test_lock_tokens_extracted() -> None:
    """40073 的 ``data`` 是列表，每项带 ``token`` —— 提取要稳，不能炸。"""
    raw = {"code": 40073, "msg": "Lock conflict",
           "data": [{"path": "cloudreve://my/a.bin", "token": "tk-1",
                     "owner": {"application": {"type": "upload"}}, "type": 0}]}
    check("从 40073 取出锁 token", CloudreveProvider._lock_tokens(raw) == ["tk-1"],
          str(CloudreveProvider._lock_tokens(raw)))
    check("data 非列表时安全返回空",
          CloudreveProvider._lock_tokens({"code": 40073, "data": None}) == [])
    check("缺 token 的项被跳过",
          CloudreveProvider._lock_tokens({"data": [{"path": "x"}, {"token": "tk-2"}]}) == ["tk-2"])


def test_create_session_force_unlocks_stale_lock() -> None:
    """★ 核心：被残留会话锁住时，带 version 也绕不过 → 强制解锁后重开成功。"""
    p = provider()
    seq: list[tuple[str, str, dict]] = []

    def fake_request(method, path, token=None, **kw):
        body = dict(kw.get("json") or {})
        seq.append((method, path, body))
        if method == "DELETE" and path == "/file/lock":
            return FakeResp({"code": 0, "data": {}})
        puts = [s for s in seq if s[1] == "/file/upload"]
        if len(puts) == 1:                      # 不带 version → 重名
            return FakeResp({"code": 40004, "msg": "Object existed"})
        if len(puts) == 2:                      # 带 version 也被锁住
            return FakeResp({"code": 40073, "msg": "Lock conflict",
                             "data": [{"path": "cloudreve://my/a.bin", "token": "tk-9"}]})
        return FakeResp({"code": 0, "data": {"session_id": "sid-ok"}})

    p._request = fake_request                # type: ignore[method-assign]
    s = p._create_upload_session("cloudreve://my/a.bin", 40 * MiB, "x", "t")
    check("★ 残留锁被自动解开并重开会话成功", s.get("session_id") == "sid-ok", str(s))
    check("解锁用的是 40073 回显的 token",
          any(m == "DELETE" and path == "/file/lock" and b.get("tokens") == ["tk-9"]
              for m, path, b in seq), str([(m, pt) for m, pt, _ in seq]))


def test_create_session_lock_error_is_human_readable() -> None:
    """解锁失败时，报错必须点名「残留会话锁」，不能是笼统的「API 错误」。"""
    p = provider()

    def fake_request(method, path, token=None, **kw):
        body = dict(kw.get("json") or {})
        if method == "DELETE":
            return FakeResp({"code": 40001, "msg": "nope"})
        if body.get("entity_type") == "version":
            return FakeResp({"code": 40073, "msg": "Lock conflict",
                             "data": [{"token": "t"}]})
        return FakeResp({"code": 40004, "msg": "Object existed"})

    p._request = fake_request                # type: ignore[method-assign]
    try:
        p._create_upload_session("cloudreve://my/a.bin", 40 * MiB, "x", "t")
        check("锁冲突应抛错", False, "没有抛异常")
    except ValueError as e:
        check("报错点名 40073 与「未完成的上传会话」",
              "40073" in str(e) and "未完成的上传会话" in str(e), str(e)[:90])


def test_upload_chunked_releases_session_on_failure() -> None:
    """★ 核心回归：分片失败**必须删会话放锁**。

    不删的话，目标路径之后**连小文件上传**都会被拒成 ``Lock conflict`` ——
    用户点「重试」时看到的就是这个，而不是最初真正的失败原因。
    """
    p = provider()
    calls: list[tuple[str, str]] = []

    def fake_request(method, path, token=None, **kw):
        calls.append((method, path))
        if method == "PUT" and path == "/file/upload":
            return FakeResp({"code": 0, "data": {
                "session_id": "sid-x", "uri": "cloudreve://my/big.bin",
                "chunk_size": 25 * MiB, "upload_urls": ["u0"], "completeURL": "cu",
                "storage_policy": {"type": "s3"}}})
        return FakeResp({"code": 0, "data": {}})

    def boom(*a, **kw):
        raise RuntimeError("模拟分片失败")

    p._request = fake_request                # type: ignore[method-assign]
    with patch(p, "_upload_chunks_s3", boom):
        try:
            p._upload_chunked("cloudreve://my/big.bin", b"x" * (40 * MiB), 40 * MiB, "x")
            check("分片失败向调用方抛出", False, "没有抛异常")
        except RuntimeError:
            check("分片失败向调用方抛出", True)
    released = [c for c in calls if c == ("DELETE", "/file/upload")]
    check("★ 失败后删除了上传会话（放锁）", len(released) == 1, str(calls))


def test_upload_chunked_keeps_session_on_success() -> None:
    """成功时**不能**删会话 —— 删了等于把刚入库的上传撤掉。"""
    p = provider()
    calls: list[tuple[str, str]] = []

    def fake_request(method, path, token=None, **kw):
        calls.append((method, path))
        if method == "PUT" and path == "/file/upload":
            return FakeResp({"code": 0, "data": {
                "session_id": "sid-y", "uri": "cloudreve://my/big.bin",
                "chunk_size": 25 * MiB, "upload_urls": ["u0"], "completeURL": "cu",
                "storage_policy": {"type": "s3"}}})
        return FakeResp({"code": 0, "data": {}})

    p._request = fake_request                # type: ignore[method-assign]
    with patch(p, "_upload_chunks_s3", lambda *a, **kw: None):
        p._upload_chunked("cloudreve://my/big.bin", b"x" * (40 * MiB), 40 * MiB, "x")
    check("成功后没有多余地删会话",
          ("DELETE", "/file/upload") not in calls, str(calls))


def test_put_content_heals_lock() -> None:
    """小文件路径撞上残留锁（40073）→ 强制解锁后重发一次（同文件大小文件也能救回来）。"""
    p = provider()
    seq: list[tuple[str, str, dict]] = []

    def fake_request(method, path, token=None, **kw):
        body = dict(kw.get("json") or {})
        seq.append((method, path, body))
        if method == "DELETE" and path == "/file/lock":
            return FakeResp({"code": 0, "data": {}})
        if method == "PUT" and path == "/file/content":
            n = len([s for s in seq if s[1] == "/file/content"])
            if n == 1:
                return FakeResp({"code": 40073, "msg": "Lock conflict",
                                 "data": [{"token": "tk-77"}]})
            return FakeResp({"code": 0, "data": {"uri": "cloudreve://my/small.bin"}})
        return FakeResp({"code": 0, "data": {}})

    p._request = fake_request                # type: ignore[method-assign]
    out = p.upload_file("cloudreve://my/small.bin", b"x" * 1024)
    check("★ 小文件路径也能自愈残留锁", bool(out), str(out))
    check("解锁 token 来自 40073 响应",
          any(m == "DELETE" and path == "/file/lock" and b.get("tokens") == ["tk-77"]
              for m, path, b in seq), str([(m, pt) for m, pt, _ in seq]))


def test_list_files_page_is_zero_based() -> None:
    """v4 文档 ``page ≥ 0``：默认必须是 0，否则（offset 模式下）第一页被跳过。"""
    src = inspect.getsource(CloudreveProvider.list_files)
    check("list_files 默认 page=0", "page: int = 0" in src, src.splitlines()[0])


def main() -> int:
    print("Cloudreve 分片上传 · 离线单测（不联网）\n")
    for fn in (test_iter_parts_bytes, test_iter_parts_stream, test_iter_parts_truncated_stream,
               test_iter_parts_exact_multiple, test_explain_413, test_check_on_html_error,
               test_check_passes_json_error_through, test_dispatch_small_uses_single_put,
               test_dispatch_large_uses_chunked, test_stream_requires_size,
               test_session_retries_on_object_existed, test_session_other_error_not_retried,
               test_s3_flow, test_s3_complete_error_hidden_in_200, test_s3_missing_etag_is_error,
               test_relay_flow, test_encrypt_policy_refuses, test_upload_timeout_differs,
               test_retry_recovers_from_transient, test_retry_exhausts_raises_original,
               test_retry_skips_deterministic_errors, test_s3_part_retry_recovers,
               test_chunk_network_error_message, test_lock_tokens_extracted,
               test_create_session_force_unlocks_stale_lock,
               test_create_session_lock_error_is_human_readable,
               test_upload_chunked_releases_session_on_failure,
               test_upload_chunked_keeps_session_on_success,
               test_put_content_heals_lock, test_list_files_page_is_zero_based):
        print(f"· {fn.__name__}")
        fn()
        print()
    print(f"{'=' * 60}\n通过 {len(PASSED)} / 失败 {len(FAILED)}")
    if FAILED:
        print("失败项：")
        for name in FAILED:
            print(f"  - {name}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
