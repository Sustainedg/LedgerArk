#!/usr/bin/env python3
"""Bark 推送回归：多设备 Key / 图标 / 级别 / 端到端加密。

为什么值得单独一个测试文件
--------------------------
这一版给 Bark 通道补的四项能力里，**三项的错法都是静默的**，肉眼验收看不到：

* ``level`` 写错大小写（``timesensitive`` vs ``timeSensitive``）⇒ Bark 直接忽略，
  退回默认级别。用户只会觉得「我明明选了时效性，怎么还是不亮屏」。
* 多设备 Key 拼错分隔符 ⇒ 推出去的是「一个不存在的 Key」，一台手机都收不到。
* 加密**只要有一处对不上**（算法 / 模式 / 密钥长度），手机上就只显示
  ``Decryption Failed`` —— Bark 不会说哪里错了，这是最难从现象倒推的错。

所以本文件把四件事钉死：

1. 取值归一（多 Key 拆分 / 白名单 / 密钥期望长度）；
2. **加密口径与 Bark 逐字一致** —— 用 Bark 官方文档 ``docs/encryption.md`` 给出的
   两条已知答案向量直接比对密文（这是唯一能证明「我们算的就是 Bark 期望的」
   的办法，比自转自解的自洽测试强得多）；
3. 发出去的请求体形状（单设备 ``device_key`` / 多设备 ``device_keys`` /
   加密时**只发密文与 IV、明文一个字都不上传**）；
4. 设置接口的往返与保存期校验（长度不匹配当场 400，而不是留给手机报解密失败）。

用法（**不需要起服务**，与 ``scheduler_test.py`` / ``audit_test.py`` 同一套纪律）::

    cd backend && python tests/bark_test.py
    cd backend && python tests/bark_test.py --keep   # 保留临时目录

⚠️ **绝不碰 ``data/ledger.db``**：复制 ``config.yaml`` 到临时目录、改写其中的
``sqlite.path``，用 ``LEDGER_CONFIG_PATH`` 指过去，跑完删掉临时目录。
⚠️ 本文件会**自起临时后端**，别和其他「自起临时后端」的测试并行跑。

🚨 本文件**不发任何真实推送**：所有 ``requests.post`` 都被替身接住，
   连「测试推送」接口也是（假 Key + 替身），不会打扰任何人的手机。
"""
from __future__ import annotations

import atexit
import base64
import json
import os
import pathlib
import shutil
import sys
import tempfile
import uuid

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

# ==================================================================
# 临时实例（唯一目的：别把真实账本卷进来）
# ==================================================================
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-bark-"))
_KEEP = "--keep" in sys.argv


def _make_config(tmp: pathlib.Path) -> pathlib.Path:
    """复制 config.yaml，只改 sqlite.path 指向临时库（判据同 smoke_test）。"""
    out: list[str] = []
    for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
        if line.startswith("    path: ../data/ledger.db"):
            out.append(f"    path: {(tmp / 'bark.db').as_posix()}")
        else:
            out.append(line)
    cfg = tmp / "config.yaml"
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
    if (tmp / "bark.db").as_posix() not in cfg.read_text(encoding="utf-8"):
        raise SystemExit(
            "临时配置没写进 sqlite 路径（config.yaml 的 database.sqlite.path 变了？）"
        )
    return cfg


# ⚠️ setdefault 而不是无条件覆盖：settings 是 import 时载入的快照，
#    同进程里第二个这么写的测试模块只会改变量、改不动已经建好的引擎。
if "LEDGER_CONFIG_PATH" not in os.environ:
    os.environ["LEDGER_CONFIG_PATH"] = str(_make_config(_TMP))
    for _key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        os.environ.pop(_key, None)
    _OWNS_TMP = True
else:
    _OWNS_TMP = False
sys.path.insert(0, str(BACKEND_DIR))

import requests                            # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app                   # noqa: E402
from app.services import bark as bark_service  # noqa: E402

# ------------------------------------------------------------------
# pytest 是**可选**依赖（已在 requirements.txt 的「开发与测试」一节登记；
# 本脚本正门是直接 `python tests/bark_test.py`）—— 下面这个 fixture 装不装都能跑。
# `test_settings_api(c: TestClient)` 原先只由 `main()` 传一个 client 直调，
# 被 pytest 收集时 `c` 会被当成 fixture 名 ⇒ `fixture 'c' not found`
# （2026-10-20 实测：整目录 1 个 ERROR）。补上后两种跑法都成立。
# ------------------------------------------------------------------
try:
    import pytest  # noqa: E402
except ImportError:  # pragma: no cover
    pytest = None

if pytest is not None:

    @pytest.fixture
    def c():
        """给 pytest 用的临时客户端（函数级 lifespan）。"""
        with TestClient(app) as client:
            yield client

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}"
          + (f" —— {detail}" if detail and not cond else ""))


def info(msg: str) -> None:
    print(f"  ·  {msg}")


def _cleanup() -> None:
    if _OWNS_TMP and _TMP.exists() and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)
    if _OWNS_TMP:
        print(f"  临时目录：{_TMP}（{'保留（--keep）' if _KEEP else '已删除'}）")


atexit.register(_cleanup)


# ==================================================================
# 网络替身：接住所有推送，绝不真的发出去
# ==================================================================
class _FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeBark:
    """把 ``requests.post`` 换成记录器。用法：``with FakeBark() as fb: ...``"""

    def __init__(self, status_code: int = 200, payload=None):
        self.status_code = status_code
        self.payload = {"code": 200, "message": "success"} if payload is None else payload
        self.calls: list[dict] = []
        self._orig = None

    def __enter__(self):
        self._orig = requests.post
        outer = self

        def _post(url, json=None, timeout=None, **kw):   # noqa: A002
            outer.calls.append({"url": url, "payload": json, "timeout": timeout})
            return _FakeResponse(outer.status_code, outer.payload)

        requests.post = _post
        return self

    def __exit__(self, *exc):
        requests.post = self._orig
        return False

    @property
    def last(self) -> dict:
        return self.calls[-1]


def _decrypt_cbc(ciphertext_b64: str, key: str, iv: str) -> str:
    """独立解密（不经过被测代码），用来验证「密文的确是标准 AES-CBC/PKCS7」。"""
    from cryptography.hazmat.primitives import padding as sp
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    dec = Cipher(algorithms.AES(key.encode()), modes.CBC(iv.encode())).decryptor()
    raw = dec.update(base64.b64decode(ciphertext_b64)) + dec.finalize()
    unpadder = sp.PKCS7(128).unpadder()
    return (unpadder.update(raw) + unpadder.finalize()).decode()


def _decrypt_gcm(ciphertext_b64: str, key: str, iv: str) -> str:
    """独立解密 GCM（Bark 的 combined 模式：尾部 16 字节是认证标签）。"""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    raw = base64.b64decode(ciphertext_b64)
    body, tag = raw[:-16], raw[-16:]
    dec = Cipher(algorithms.AES(key.encode()), modes.GCM(iv.encode(), tag)).decryptor()
    return (dec.update(body) + dec.finalize()).decode()


def _decrypt_ecb(ciphertext_b64: str, key: str) -> str:
    from cryptography.hazmat.primitives import padding as sp
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    dec = Cipher(algorithms.AES(key.encode()), modes.ECB()).decryptor()
    raw = dec.update(base64.b64decode(ciphertext_b64)) + dec.finalize()
    unpadder = sp.PKCS7(128).unpadder()
    return (unpadder.update(raw) + unpadder.finalize()).decode()


# ==================================================================
# §1 取值归一
# ==================================================================
def test_normalize() -> None:
    P = bark_service.parse_keys
    check("多 Key：换行分隔", P("K1\nK2\nK3") == ["K1", "K2", "K3"], str(P("K1\nK2\nK3")))
    check("多 Key：逗号 / 分号 / 空格都认",
          P("K1, K2; K3 K4") == ["K1", "K2", "K3", "K4"], str(P("K1, K2; K3 K4")))
    check("多 Key：去重且保序", P("B\nA\nB") == ["B", "A"], str(P("B\nA\nB")))
    check("多 Key：整条地址只取最后一段",
          P("https://api.day.app/ABC123") == ["ABC123"], str(P("https://api.day.app/ABC123")))
    check("多 Key：空 / None ⇒ []", P("") == [] and P(None) == [] and P("  \n , ") == [])
    check("多 Key：也接受列表入参", P(["K1", "K2"]) == ["K1", "K2"])

    # 级别**大小写敏感**：写错必须落 None（Bark 会静默退回默认级）
    check("级别：驼峰 timeSensitive 认", bark_service.normalize_level("timeSensitive") == "timeSensitive")
    check("级别：全小写 timesensitive 不认（Bark 会静默忽略）",
          bark_service.normalize_level("timesensitive") is None)
    check("级别：空串 / 脏值 ⇒ None",
          bark_service.normalize_level("") is None and bark_service.normalize_level("loud") is None)
    check("级别：四个合法值都认",
          all(bark_service.normalize_level(v) == v
              for v in ("active", "timeSensitive", "passive", "critical")))

    check("算法：大小写不敏感", bark_service.normalize_algo("aes256") == "AES256")
    check("算法：脏值 ⇒ None", bark_service.normalize_algo("ROT13") is None)
    check("模式：大小写不敏感", bark_service.normalize_mode("gcm") == "GCM")
    check("模式：脏值 ⇒ None", bark_service.normalize_mode("ctr") is None)
    check("密钥期望长度：16 / 24 / 32",
          (bark_service.key_length("AES128"), bark_service.key_length("AES192"),
           bark_service.key_length("AES256")) == (16, 24, 32))
    check("密钥期望长度：没配算法时按默认 AES128 算",
          bark_service.key_length(None) == 16 and bark_service.key_length("ROT13") == 16)
    check("地址归一：缺 scheme 补 https、去尾斜杠",
          bark_service.normalize_server("api.day.app/") == "https://api.day.app")
    check("地址归一：空 ⇒ 官方地址",
          bark_service.normalize_server("") == bark_service.DEFAULT_BARK_SERVER)
    check("is_configured：地址 + 至少一个 Key",
          bark_service.is_configured("https://api.day.app", "K1\nK2") is True
          and bark_service.is_configured("https://api.day.app", "") is False)


# ==================================================================
# §2 加密口径必须与 Bark 逐字一致
# ==================================================================
def test_crypto_vectors() -> None:
    """Bark 官方文档 ``docs/encryption.md`` 给出的两条**已知答案向量**。

    这两条是 AES-128-CBC + PKCS7、IV 固定时算出来的密文。能逐字复现它们，
    才说明「我们算的正是 Bark 期望的」—— 自转自解的自洽测试证明不了这一点：
    口径整体偏了（例如把密钥当 base64 解、或漏了 PKCS7）照样能自洽。
    """
    plain = '{"body": "test", "sound": "birdsong"}'
    key = "1234567890123456"
    zh = "+aPt5cwN9GbTLLSFri60l3h1X00u/9j1FENfWiTxhNHVLGU+XoJ15JJG5W/d/yf0"
    en = "d3QhjQjP5majvNt5CjsvFWwqqj2gKl96RFj5OO+u6ynTt7lkyigDYNA3abnnCLpr"
    got_zh = bark_service._encrypt(plain, key, "AES128", "CBC", "1234567890123456")
    got_en = bark_service._encrypt(plain, key, "AES128", "CBC", "1111111111111111")
    check("加密：复现 Bark 文档 zh 向量（逐字一致）", got_zh == zh, got_zh)
    check("加密：复现 Bark 文档 en-us 向量（逐字一致）", got_en == en, got_en)

    # 九种算法 × 模式组合：自己加密 → **独立解密** → 必须回到原文
    text = '{"title": "工资", "body": "到账 12345.67"}'
    ok_all, detail = True, []
    for algo, klen in (("AES128", 16), ("AES192", 24), ("AES256", 32)):
        for mode in ("CBC", "ECB", "GCM"):
            secret = "k" * klen
            ciphertext, iv = bark_service.encrypt_text(text, secret, algo, mode)
            if mode == "GCM":
                got = _decrypt_gcm(ciphertext, secret, iv)
            elif mode == "ECB":
                got = _decrypt_ecb(ciphertext, secret)
            else:
                got = _decrypt_cbc(ciphertext, secret, iv)
            if got != text:
                ok_all = False
                detail.append(f"{algo}/{mode}")
    check("加密：AES128/192/256 × CBC/ECB/GCM 九种组合都能被独立实现解回原文",
          ok_all, "、".join(detail))

    # IV 长度与随机性（CBC 16 / GCM 12 / ECB 无）
    lens = {m: (len((iv := bark_service.encrypt_text(text, "k" * 16, "AES128", m)[1]) or ""))
            for m in ("CBC", "ECB", "GCM")}
    check("IV 长度：CBC 16 / ECB 无 / GCM 12",
          lens == {"CBC": 16, "ECB": 0, "GCM": 12}, str(lens))
    ivs = {bark_service.encrypt_text(text, "k" * 16, "AES128", "CBC")[1] for _ in range(50)}
    check("IV 每次随机（50 次不重复）—— 固定 IV 在 CBC 下会泄漏「两条密文是否相同」",
          len(ivs) == 50, f"去重后 {len(ivs)}")
    check("IV 只用 ASCII ⇒ 字符数 = 字节数",
          all(c in bark_service.IV_ALPHABET for c in next(iter(ivs))))

    # GCM 密文尾部必须带认证标签（16 字节）—— 且 GCM 不填充，
    # 所以正好是「明文长度 + 16」；CBC 则是「明文 + PKCS7 补齐到 16 的倍数」
    # （补 1..16 字节）。两条判据分开写，别拿两者长度相减去猜。
    ct_gcm, _ = bark_service.encrypt_text(text, "k" * 16, "AES128", "GCM")
    ct_cbc, _ = bark_service.encrypt_text(text, "k" * 16, "AES128", "CBC")
    raw_gcm = base64.b64decode(ct_gcm)
    raw_cbc = base64.b64decode(ct_cbc)
    plain_len = len(text.encode("utf-8"))
    check("GCM 密文 = 明文 + 16 字节认证标签（Bark 的 combined 模式，不填充）",
          len(raw_gcm) == plain_len + 16,
          f"gcm={len(raw_gcm)} 明文={plain_len}")
    check("CBC 密文 = PKCS7 补齐到 16 的倍数",
          len(raw_cbc) % 16 == 0 and 0 < len(raw_cbc) - plain_len <= 16,
          f"cbc={len(raw_cbc)} 明文={plain_len}")

    # 密钥长度不对 ⇒ 说人话的 ValueError（由 send 转成「发送失败」）
    for secret, algo, want in (("short", "AES128", 16), ("k" * 16, "AES256", 32)):
        try:
            bark_service.encrypt_text(text, secret, algo, "CBC")
            check(f"密钥长度校验：{algo} 用 {len(secret)} 位应报错", False)
        except ValueError as exc:
            check(f"密钥长度校验：{algo} 用 {len(secret)} 位报错且点到长度",
                  str(want) in str(exc), str(exc))


# ==================================================================
# §3 / §4 发出去的请求体形状
# ==================================================================
def test_send_payloads() -> None:
    title, body = "待办到期", "记得交房租 3200"
    with FakeBark() as fb:
        ok, msg = bark_service.send(
            "https://api.day.app", "KEY_ONE", title, body,
            group="记账", sound="alarm", icon="https://x/i.png", level="timeSensitive")
        check("明文推送：返回成功", ok is True, msg)
        check("明文推送：走 JSON 的 /push 端点", fb.last["url"] == "https://api.day.app/push",
              fb.last["url"])
        p = fb.last["payload"]
        check("单设备：用 device_key 单值字段（兼容老服务端，device_keys 要 bark-server ≥2.1.9）",
              p.get("device_key") == "KEY_ONE" and "device_keys" not in p, str(sorted(p)))
        pairs = (("title", title), ("body", body), ("group", "记账"),
                 ("sound", "alarm"), ("icon", "https://x/i.png"),
                 ("level", "timeSensitive"))
        check("明文推送：标题 / 正文 / 分组 / 铃声 / 图标 / 级别都在请求体里",
              all(p.get(k) == v for k, v in pairs), str(p))

    # 多设备：服务端会回**逐台结果**（顶层 code 恒 200 + data[]），
    # 台数只能从 data[] 数出来 —— 这里就按真实形状喂替身。
    batch3 = {"code": 200, "message": "success",
              "data": [{"code": 200, "device_key": k} for k in ("K1", "K2", "K3")]}
    with FakeBark(payload=batch3) as fb:
        ok, msg = bark_service.send("api.day.app", "K1\nK2\nK3", title, body)
        p = fb.last["payload"]
        check("多设备：用 device_keys 数组一次推三台",
              p.get("device_keys") == ["K1", "K2", "K3"] and "device_key" not in p, str(p))
        check("多设备：台数按服务端的**逐台结果**报（不是按本地填了几行）",
              ok is True and "3 台设备" in msg, msg)

    with FakeBark() as fb:
        # 老服务端 / 简版实现只回 ``{"code":200}`` 不给 data[]：没有逐台回执可数，
        # 就只能报「已发送」—— 这是如实反映，不是漏报。
        ok, msg = bark_service.send("api.day.app", "K1\nK2", title, body)
        check("多设备：服务端不给逐台回执 ⇒ 仍算成功且不编造台数",
              ok is True and msg == "已发送", msg)

    with FakeBark() as fb:
        ok, msg = bark_service.send(
            "https://api.day.app", "K1\nK2", title, body, group="记账",
            sound="birdsong", icon="https://x/i.png", level="critical",
            crypto=True, crypto_key="1234567890123456", crypto_algo="AES128",
            crypto_mode="CBC")
        check("加密推送：返回成功", ok is True, msg)
        p = fb.last["payload"]
        raw = json.dumps(p, ensure_ascii=False)
        check("🚨 加密推送：请求体只有 ciphertext / iv / device_keys，没有明文参数",
              sorted(p) == ["ciphertext", "device_keys", "iv"], str(sorted(p)))
        leaked = [s for s in (title, body, "记账", "birdsong", "https://x/i.png",
                              "critical") if s in raw]
        check("🚨 加密推送：正文 / 标题 / 分组 / 铃声 / 图标 / 级别一个字都不外泄",
              not leaked, f"泄漏：{leaked}")
        inner = json.loads(_decrypt_cbc(p["ciphertext"], "1234567890123456", p["iv"]))
        check("加密推送：手机解出来的内容含全部参数（与明文路径同一份 dict）",
              inner == {"title": title, "body": body, "group": "记账",
                        "sound": "birdsong", "icon": "https://x/i.png",
                        "level": "critical"}, json.dumps(inner, ensure_ascii=False))
        check("加密推送：IV 随密文下发（手机要用它解，而非配置里那个）",
              len(p["iv"]) == 16, str(p.get("iv")))

    # GCM 走加密路径也要能被 Bark 那侧解开
    with FakeBark() as fb:
        bark_service.send("https://api.day.app", "K1", title, body, crypto=True,
                          crypto_key="k" * 32, crypto_algo="AES256", crypto_mode="GCM")
        p = fb.last["payload"]
        inner = json.loads(_decrypt_gcm(p["ciphertext"], "k" * 32, p["iv"]))
        check("加密推送：AES256-GCM 也能被独立实现解开（12 位 IV）",
              inner["title"] == title and len(p["iv"]) == 12, str(inner)[:80])


# ==================================================================
# §5 失败路径必须说人话（不能静默吞掉）
# ==================================================================
def test_failure_paths() -> None:
    with FakeBark() as fb:
        ok, msg = bark_service.send("https://api.day.app", "", "t")
        check("没配 Key ⇒ 明确失败且不发请求", ok is False and not fb.calls, msg)
        ok, msg = bark_service.send("https://api.day.app", "K1", "t",
                                    crypto=True, crypto_key="")
        check("开了加密却没填密钥 ⇒ 明确说出来（否则表现成「推送莫名不到」）",
              ok is False and "密钥" in msg, msg)
        ok, msg = bark_service.send("https://api.day.app", "K1", "t",
                                    crypto=True, crypto_key="abc", crypto_algo="AES256")
        check("加密密钥长度不对 ⇒ 失败信息点到长度", ok is False and "32" in msg, msg)

    with FakeBark(status_code=400,
                  payload={"code": 400, "message": "device key not found"}) as fb:
        ok, msg = bark_service.send("https://api.day.app", "BADKEY", "t")
        check("HTTP 非 200 ⇒ 带上 Bark 自己的 message（比裸状态码有用）",
              ok is False and "device key not found" in msg, msg)

    with FakeBark(payload={"code": 500, "message": "boom"}) as fb:
        ok, msg = bark_service.send("https://api.day.app", "K1", "t")
        check("HTTP 200 但 body code != 200 ⇒ 也算失败", ok is False and "boom" in msg, msg)

    with FakeBark(payload=None) as fb:
        ok, msg = bark_service.send("https://api.day.app", "K1", "t")
        check("自建服务器只回 200 不给 body ⇒ 算成功（HTTP 200 已经足够）", ok is True, msg)

    # 🚨 多设备回执：**顶层 code 恒为 200**，逐台结果在 data[] 里。
    #    这是 2026-10-16 对着真实自建 bark-server 实测到的形状；只看顶层 code
    #    会把「全部失败」报成「已发送」—— 用户以为推了，其实一台都没到。
    batch_fail = {"code": 200, "message": "success", "data": [
        {"code": 400, "message": "failed to get device token: [K1]", "device_key": "K1"},
        {"code": 400, "message": "failed to get device token: [K2]", "device_key": "K2"},
    ]}
    with FakeBark(payload=batch_fail) as fb:
        ok, msg = bark_service.send("https://api.day.app", "K1\nK2", "t")
        check("🚨 多设备：顶层 200 但逐台全失败 ⇒ 必须报失败（不许假成功）",
              ok is False and "全部未送达" in msg and "[K1]" in msg, msg)

    batch_partial = {"code": 200, "message": "success", "data": [
        {"code": 200, "device_key": "K1"},
        {"code": 400, "message": "failed to get device token: [K2]", "device_key": "K2"},
    ]}
    with FakeBark(payload=batch_partial) as fb:
        ok, msg = bark_service.send("https://api.day.app", "K1\nK2", "t")
        check("🚨 多设备：部分失败 ⇒ 报失败并说清几台到了（不把填错的 Key 藏起来）",
              ok is False and "1/2" in msg, msg)

    batch_ok = {"code": 200, "message": "success", "data": [
        {"code": 200, "device_key": "K1"}, {"code": 200, "device_key": "K2"}]}
    with FakeBark(payload=batch_ok) as fb:
        ok, msg = bark_service.send("https://api.day.app", "K1\nK2", "t")
        check("多设备：逐台都成功 ⇒ 成功并写明台数",
              ok is True and "2 台设备" in msg, msg)


# ==================================================================
# §6 设置接口：往返 / 归一 / 保存期校验
# ==================================================================
def _register(c: TestClient) -> str:
    username = f"bark{uuid.uuid4().hex[:8]}"
    r = c.post("/api/auth/register", json={"username": username, "password": "pass1234"})
    assert r.status_code in (200, 201), (r.status_code, r.text[:300])
    return r.json()["token"]


def _bark_fields(c: TestClient, headers: dict) -> dict:
    got = c.get("/api/settings", headers=headers).json()
    return {k: v for k, v in got.items() if k.startswith("notifyBark")}


def test_settings_api(c: TestClient) -> None:
    token = _register(c)
    H = {"Authorization": f"Bearer {token}"}

    r = c.patch("/api/settings", headers=H, json={
        "notifyBarkEnabled": True,
        "notifyBarkServer": "https://bark.example.com",
        # 故意混用分隔符 + 重复项 + 整条 URL：验证归一
        "notifyBarkKey": "https://bark.example.com/KEYA\nKEYB, KEYA; KEYC",
        "notifyBarkGroup": "记账", "notifyBarkSound": "alarm",
        "notifyBarkIcon": "https://example.com/icon.png",
        "notifyBarkLevel": "timeSensitive",
        "notifyBarkCrypto": True, "notifyBarkCryptoKey": "1234567890123456",
        "notifyBarkCryptoAlgo": "AES128", "notifyBarkCryptoMode": "CBC",
    })
    check("设置接口：一次保存全部新字段 ⇒ 200", r.status_code == 200, r.text[:200])
    got = _bark_fields(c, H)
    check("设置接口：多 Key 归一成「一行一个、去重保序」",
          got.get("notifyBarkKey") == "KEYA\nKEYB\nKEYC", repr(got.get("notifyBarkKey")))
    check("设置接口：图标 / 级别 / 加密三段都存下来了",
          (got.get("notifyBarkIcon"), got.get("notifyBarkLevel"),
           got.get("notifyBarkCrypto"), got.get("notifyBarkCryptoKey"),
           got.get("notifyBarkCryptoAlgo"), got.get("notifyBarkCryptoMode"))
          == ("https://example.com/icon.png", "timeSensitive", True,
              "1234567890123456", "AES128", "CBC"), str(got))
    check("设置接口：回读与写入一致",
          _bark_fields(c, H) == got)

    r = c.patch("/api/settings", headers=H, json={"notifyBarkCryptoKey": "tooshort",
                                                 "notifyBarkCryptoAlgo": "AES256"})
    check("🚨 密钥长度与算法不匹配 ⇒ 保存时就 400（不留给手机报「解密失败」）",
          r.status_code == 400 and "32" in r.text, f"{r.status_code} {r.text[:160]}")

    r = c.patch("/api/settings", headers=H, json={"notifyBarkCryptoAlgo": "AES256"})
    check("🚨 只改算法、密钥沿用库里那一份 ⇒ 同样被拦（生效值取合并后的）",
          r.status_code == 400, f"{r.status_code} {r.text[:160]}")

    r = c.patch("/api/settings", headers=H, json={"notifyBarkLevel": "timesensitive"})
    check("非法级别由契约层挡下（422，而不是静默存进一个 Bark 不认的值）",
          r.status_code == 422, f"{r.status_code} {r.text[:120]}")

    r = c.patch("/api/settings", headers=H, json={"notifyBarkKey": "",
                                                 "notifyBarkIcon": "",
                                                 "notifyBarkLevel": ""})
    got = _bark_fields(c, H)
    check("设置接口：空串 = 清空（落库统一成 None，只有一个表示法）",
          r.status_code == 200 and got.get("notifyBarkKey") is None
          and got.get("notifyBarkIcon") is None and got.get("notifyBarkLevel") is None,
          str(got))

    # 测试推送接口：走真接口 + 网络替身，不打扰任何手机
    c.patch("/api/settings", headers=H, json={"notifyBarkKey": "KEYA", "notifyBarkCrypto": False})
    with FakeBark() as fb:
        r = c.post("/api/settings/bark/test", headers=H, json={})
        check("测试推送：走真接口且返回 ok", r.status_code == 200
              and r.json().get("ok") is True, r.text[:160])
        check("测试推送：用的是保存下来的配置（服务地址 + Key + 级别/图标）",
              fb.last["url"] == "https://bark.example.com/push"
              and fb.last["payload"].get("device_key") == "KEYA", str(fb.last)[:200])
    with FakeBark() as fb:
        c.patch("/api/settings", headers=H, json={"notifyBarkKey": "",
                                                 "notifyBarkServer": "https://bark.example.com"})
        r = c.post("/api/settings/bark/test", headers=H, json={})
        check("测试推送：没配 Key ⇒ 明确提示先填 Key，且不发请求",
              r.json().get("ok") is False and not fb.calls, r.text[:160])


# ==================================================================
# §7 send_from_settings 读全字段
# ==================================================================
def test_send_from_settings() -> None:
    class Row:
        notify_bark_enabled = True
        notify_bark_server = "https://bark.example.com"
        notify_bark_key = "K1\nK2"
        notify_bark_group = "记账"
        notify_bark_sound = "alarm"
        notify_bark_icon = "https://x/i.png"
        notify_bark_level = "passive"
        notify_bark_crypto = True
        notify_bark_crypto_key = "1234567890123456"
        notify_bark_crypto_algo = "AES128"
        notify_bark_crypto_mode = "CBC"

    with FakeBark() as fb:
        ok = bark_service.send_from_settings(Row(), title="到期", body="交房租")
        p = fb.last["payload"]
        check("send_from_settings：开关开着 + Key 配了 ⇒ 发", ok is True)
        inner = json.loads(_decrypt_cbc(p["ciphertext"], "1234567890123456", p["iv"]))
        check("send_from_settings：把分组 / 铃声 / 图标 / 级别一并带进密文",
              inner == {"title": "到期", "body": "交房租", "group": "记账",
                        "sound": "alarm", "icon": "https://x/i.png",
                        "level": "passive"}, json.dumps(inner, ensure_ascii=False))

    off = type("Off", (), {"notify_bark_enabled": False, "notify_bark_server": "x",
                           "notify_bark_key": "K"})()
    nokey = type("NoKey", (), {"notify_bark_enabled": True, "notify_bark_server": "x",
                               "notify_bark_key": ""})()
    with FakeBark() as fb:
        check("send_from_settings：总开关关着 ⇒ 静默跳过，不发请求",
              bark_service.send_from_settings(off, title="t") is False and not fb.calls)
        check("send_from_settings：开关开着但没 Key ⇒ 静默跳过（与旧行为一致）",
              bark_service.send_from_settings(nokey, title="t") is False and not fb.calls)
        check("send_from_settings：setting 为 None 也不炸",
              bark_service.send_from_settings(None, title="t") is False)


def _main() -> int:
    print("=== §Bark 推送回归（多设备 / 图标 / 级别 / 端到端加密）===")
    print("-- §1 取值归一 --")
    test_normalize()
    print("-- §2 加密口径与 Bark 逐字一致 --")
    test_crypto_vectors()
    print("-- §3/§4 请求体形状与密文不外泄 --")
    test_send_payloads()
    print("-- §5 失败路径 --")
    test_failure_paths()
    with TestClient(app) as c:
        c.follow_redirects = False
        print("-- §6 设置接口 --")
        test_settings_api(c)
    print("-- §7 send_from_settings --")
    test_send_from_settings()

    print(f"\n通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", *FAIL, sep="\n  - ")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(_main())