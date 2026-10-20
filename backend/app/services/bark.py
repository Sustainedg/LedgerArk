"""Bark 推送（iOS 系统通知）。

Bark 是一个 iOS App：给它一个 device key，就能通过一个 HTTP 接口把
「标题 + 正文」推送到用户的手机上。本项目把它当作**系统通知通道** ——
待办任务到期 / 规则派生时，除了写一条站内信，还同步推一条到手机。

⚠️ 与站内信的分工（两条通道互不阻塞）：

* **站内信** —— 应用内的铃铛列表，永远有记录，受 ``todo_notify_in_app`` 控制（**账本级**：``ledger_settings.module_settings``）；
* **Bark**   —— 离开应用的系统级提醒，受 ``notify_bark_enabled`` 控制（**账本级**）。

Bark 推失败**不能**影响站内信落库，所以 :func:`send_from_settings` 把异常全部
吞掉并记 warning：提醒是锦上添花，绝不该让业务接口因为它 500。

接口形态（官方文档）::

    POST https://api.day.app/push
    body: {"device_key": "...", "title": "...", "body": "...", "group": "...",
           "sound": "...", "icon": "...", "level": "..."}

自建 Bark 服务器只是把 host 换掉，路径与字段不变。

多设备
------
设备 Key 可以填多个（一行一个）。此时改用 ``device_keys`` 数组一次推送：

* 官方公共服务器**单次最多 10 台**，自建服务器无上限；
* ``device_keys`` 需要 **bark-server ≥ 2.1.9**，旧服务端不认这个字段。
* 只有一个 Key 时仍走 ``device_key`` 单值形式 —— 它的兼容面比数组广得多
  （老版本服务端也认），没必要为了一台设备去踩版本要求。

端到端加密（可选）
------------------
开启后推送内容（标题 / 正文 / 铃声 / 分组 / 图标 / 级别）**整体加密**，
Bark 服务器与苹果 APNs 都只能看到密文，只有手机本机能解密。

实现口径**逐字对照** Bark 的文档与 iOS 源码（``AESCryptoModel`` /
``CiphertextProcessor``），三条硬约束：

1. **密钥与 IV 都是「字符串的 UTF-8 字节」直接当密钥用**，不是 base64、不是 hex。
   Bark 校验的是 ``algorithm.keyLength == key.count``（**字符数**），
   所以密钥是一串定长可打印 ASCII：AES128→16 / AES192→24 / AES256→32。
2. **填充由模式唯一决定**：``GCM`` 只允许 noPadding，``CBC`` / ``ECB`` 只允许 pkcs7。
   Bark App 的加密设置页就是这么联动的，所以本项目**不提供 padding 字段** ——
   少一个能和手机对不上的地方。
3. **IV 每次推送随机生成并经 ``iv`` 参数下发**（CBC 16 位 / GCM 12 位，
   字符集与 Bark App 自己生成脚本用的 ``0123456789abcdef`` 一致）。
   固定 IV 在 CBC 下会泄漏「两条密文是否相同」，属于不该有的偷懒。
   GCM 的密文是 ``密文 ‖ 认证标签``（Bark 的 ``.combined`` 模式）。

算法 / 模式 / 密钥三者必须与手机 App 里配的完全一致，否则手机上只显示
``Decryption Failed``。密钥长度对不上时由服务层在**保存那一刻**就 400 拦下
（见 ``services/ledger.update_settings``），不让它变成一条事后查不出的错。
"""
from __future__ import annotations

import base64
import json
import logging
import secrets

import requests

log = logging.getLogger("ledger.bark")

#: 官方 Bark 服务地址。用户没填 server 时的兜底值。
DEFAULT_BARK_SERVER = "https://api.day.app"

#: 单次推送的超时（秒）。本地个人应用不需要长超时 ——
#: 推不动就让调度器赶紧回到正事上，别把一次「锦上添花」拖成一次卡顿。
TIMEOUT = 6

#: 加密算法 → 密钥**字符数**（Bark 直接拿字符串的 UTF-8 字节当密钥，
#: 所以字符数就是字节数；非 ASCII 字符会同时破坏「长度对」与「密钥对」两件事，
#: 界面上的提示必须写明只填可打印字符）。
ALGORITHMS: dict[str, int] = {"AES128": 16, "AES192": 24, "AES256": 32}
DEFAULT_ALGO = "AES128"

#: 分组模式 → IV 字符数（``None`` = 这种模式不需要 IV）。
#: 数字与 Bark 的 ``AESCryptoModel.iv(for:)`` 一致：CBC 16、GCM 12、ECB 无。
IV_LENGTHS: dict[str, int] = {"CBC": 16, "ECB": 0, "GCM": 12}
DEFAULT_MODE = "CBC"

#: 与 Bark App 生成脚本同源的 IV 字符集（纯 ASCII ⇒ 字符数 = 字节数）。
IV_ALPHABET = "0123456789abcdef"

#: 推送级别白名单。**大小写敏感** —— ``timeSensitive`` 是驼峰，
#: 写成 ``timesensitive`` 会被 Bark 忽略并静默退回默认级别。
LEVELS: tuple[str, ...] = ("active", "timeSensitive", "passive", "critical")


# ------------------------------------------------------------------
# 取值归一（白名单 / 多 Key / 地址）
# ------------------------------------------------------------------
def normalize_server(url: str | None) -> str:
    """把用户填的服务地址归一成可用的 base：

    * 空 → 官方地址；
    * 缺 scheme（``api.day.app``）→ 补 ``https://``；
    * 去掉尾部的 ``/``（拼接 key 时不再重复补斜杠）。
    """
    text = (url or "").strip().rstrip("/")
    if not text:
        return DEFAULT_BARK_SERVER
    if not text.startswith(("http://", "https://")):
        text = "https://" + text
    return text


def parse_keys(raw) -> list[str]:
    """把用户填的设备 Key 归一成列表：拆分隔符 → 去空 → 去重（保序）。

    宽容三种写法，因为界面是一个多行文本框，而用户会从 App 里**复制整条地址**
    粘进来：

    * 一行一个（界面提示的写法）；
    * 逗号 / 分号 / 空格分隔；
    * 整条 ``https://api.day.app/xxxx``（取最后一段路径 —— Key 本身是
      ``[A-Za-z0-9]``，不含 ``/``，所以这样切不会误伤真正的 Key）。

    ``list`` 入参原样逐项清洗：``services/ledger`` 传进来的是字符串，
    但也允许调用方直接给列表。
    """
    if raw is None:
        return []
    items = raw if isinstance(raw, (list, tuple, set)) else [raw]
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        for token in str(item or "").replace(",", "\n").replace(";", "\n").split():
            # 整条地址 → 只留最后一段。没有 "/" 时 split 结果就是 token 本身。
            key = token.strip().split("/")[-1].strip()
            if key and key not in seen:
                seen.add(key)
                out.append(key)
    return out


def normalize_level(value: str | None) -> str | None:
    """推送级别归一到白名单；不在白名单（含空串）一律返回 ``None``。

    ``None`` 的语义是「不传 level」= 用 Bark 默认（``active``）。
    主要路径是**空串 → None**：界面用空串表示「用默认」，落库只留一个表示法。
    其余非法值由契约层的 ``Literal`` 更早拦下（422），正常到不了这里；
    但服务层允许被直接调用，所以这里仍然照白名单收一遍。
    """
    text = (value or "").strip()
    return text if text in LEVELS else None


def normalize_algo(value: str | None) -> str | None:
    """加密算法归一；未配（空串）→ ``None``，调用方回落 :data:`DEFAULT_ALGO`。

    大小写不敏感：Bark App 的下拉给的是 ``AES128``，而用户从别处抄来的
    可能是 ``aes128`` —— 这种差异不该表现成「密钥长度突然不对」。
    """
    text = (value or "").strip().upper()
    return text if text in ALGORITHMS else None


def normalize_mode(value: str | None) -> str | None:
    """分组模式归一；未配（空串）→ ``None``，调用方回落 :data:`DEFAULT_MODE`。"""
    text = (value or "").strip().upper()
    return text if text in IV_LENGTHS else None


def key_length(algo: str | None) -> int:
    """该算法要求的密钥字符数（算法为空 / 不合法时按默认算法算）。

    返回值给两处用：保存时的长度校验，以及界面上的「需要 N 个字符」提示。
    """
    return ALGORITHMS[normalize_algo(algo) or DEFAULT_ALGO]


def algo_label(algo: str | None) -> str:
    """``AES128`` → ``AES-128``（报错文案里好看一点，也能直接粘去搜）。"""
    normalized = normalize_algo(algo) or DEFAULT_ALGO
    return f"AES-{normalized[3:]}"


def is_configured(server: str | None, key) -> bool:
    """服务地址 + 至少一个 device key 是否都齐了。缺一个都发不出去。"""
    return bool((server or "").strip()) and bool(parse_keys(key))


# ------------------------------------------------------------------
# 端到端加密
# ------------------------------------------------------------------
def random_iv(mode: str | None) -> str | None:
    """按模式生成一个随机 IV（``CBC`` 16 位 / ``GCM`` 12 位 / ``ECB`` 无 ⇒ ``None``）。

    字符集与 Bark App 自己生成脚本用的 ``0123456789abcdef`` 一致 ——
    Bark 那边把 IV 当**字符串的 UTF-8 字节**用，所以这里必须是纯 ASCII
    （纯 ASCII 才能保证「字符数 = 字节数」，16 个字符正好 16 字节）。
    用 ``secrets`` 而不是 ``random``：CBC 下可预测的 IV 会让「两条密文是否
    相同」泄漏出去。
    """
    length = IV_LENGTHS[normalize_mode(mode) or DEFAULT_MODE]
    return "".join(secrets.choice(IV_ALPHABET) for _ in range(length)) if length else None


def _encrypt(text: str, key: str, algo: str, mode: str, iv: str | None) -> str:
    """用**指定**的 IV 加密，返回 base64 密文。

    ⚠️ 只有 :func:`encrypt_text`（随机 IV）与回归测试会调它 ——
    测试需要固定 IV 才能把结果与 Bark 文档给出的已知答案向量逐字比对。
    生产路径上**没有**任何地方可以指定 IV，以免有人图省事写死一个，
    在 CBC 下造成 IV 复用。

    延迟导入 ``cryptography``：它是 ``python-jose[cryptography]`` 带进来的传递
    依赖，本项目已直接 import 它，所以 requirements.txt 里单独登记了一条。
    放函数内是为了让「没开加密推送」的部署即使缺这个包也能跑其余功能。
    """
    from cryptography.hazmat.primitives import padding as sympadding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    key_bytes = key.encode("utf-8")
    if mode == "GCM":
        encryptor = Cipher(
            algorithms.AES(key_bytes), modes.GCM((iv or "").encode("utf-8"))
        ).encryptor()
        body = encryptor.update(text.encode("utf-8")) + encryptor.finalize()
        # Bark 用 combined 模式：密文与认证标签首尾相接后一起 base64
        raw = body + encryptor.tag
    else:
        cipher = (Cipher(algorithms.AES(key_bytes), modes.ECB())
                  if mode == "ECB"
                  else Cipher(algorithms.AES(key_bytes), modes.CBC((iv or "").encode("utf-8"))))
        encryptor = cipher.encryptor()
        padder = sympadding.PKCS7(128).padder()
        padded = padder.update(text.encode("utf-8")) + padder.finalize()
        raw = encryptor.update(padded) + encryptor.finalize()

    return base64.b64encode(raw).decode("ascii")


def encrypt_text(text: str, key: str, algo: str | None = None,
                 mode: str | None = None) -> tuple[str, str | None]:
    """按 Bark 的口径加密，返回 ``(base64 密文, IV 或 None)``。

    与 Bark iOS 的 ``AESCryptoModel`` 逐字对齐：

    * 密钥 = ``key.encode("utf-8")``，长度必须等于该算法的密钥长度；
    * ``CBC`` / ``ECB`` 用 PKCS7 填充；``GCM`` 不填充，密文尾部拼认证标签
      （Bark 的 ``GCM(iv:mode:.combined)``，``cryptography`` 的
      ``encryptor.tag`` 正好是同一段）；
    * ``ECB`` 不需要 IV，返回 ``None``；
    * 密文一律 base64；
    * **IV 每次随机生成**并经 ``iv`` 参数下发给手机（见 :func:`random_iv`）。

    密钥长度不对时抛 ``ValueError``（消息可直接给用户看）——
    调用方 :func:`send` 会把它转成「发送失败」而不是崩掉。
    """
    algorithm = normalize_algo(algo) or DEFAULT_ALGO
    block_mode = normalize_mode(mode) or DEFAULT_MODE
    secret = str(key or "")
    want = ALGORITHMS[algorithm]
    if len(secret) != want:
        raise ValueError(
            f"加密密钥长度不对：{algo_label(algorithm)} 需要 {want} 个字符，"
            f"当前 {len(secret)} 个"
        )
    iv = random_iv(block_mode)
    return _encrypt(text, secret, algorithm, block_mode, iv), iv


# ------------------------------------------------------------------
# 发送
# ------------------------------------------------------------------
def build_content(title: str, body: str, *, group: str | None = None,
                  sound: str | None = None, icon: str | None = None,
                  level: str | None = None) -> dict[str, str]:
    """拼出「推送内容」那几个参数（不含设备与加密相关字段）。

    单独抽出来是因为它与加密**同源**：明文推送直接把这份 dict 放进请求体，
    加密推送则把它序列化成 JSON 再整体加密 —— 两条路的参数集合必须一模一样，
    否则「开了加密就少个图标」这种漂移不会报错，只会让人以为 App 有 bug。
    """
    content: dict[str, str] = {
        "title": (title or "").strip()[:200] or "待办提醒",
        "body": (body or "").strip(),
    }
    for field, value in (("group", group), ("sound", sound),
                         ("icon", icon), ("level", normalize_level(level))):
        if (value or "").strip():
            content[field] = value.strip()
    return content


def send(
    server: str | None,
    keys,
    title: str,
    body: str = "",
    *,
    group: str | None = None,
    sound: str | None = None,
    icon: str | None = None,
    level: str | None = None,
    crypto: bool = False,
    crypto_key: str | None = None,
    crypto_algo: str | None = None,
    crypto_mode: str | None = None,
) -> tuple[bool, str]:
    """推送一条 Bark 通知，返回 ``(是否成功, 说明)``。

    刻意**不抛异常**：调用方（任务创建 / 到期检查）只关心「发了没有」，
    网络问题不该沿着调用链冒到接口层。失败原因写进返回值与日志。

    ``keys`` 可以是字符串（多行 / 逗号分隔）或列表，见 :func:`parse_keys`。
    """
    base = normalize_server(server)
    device_keys = parse_keys(keys)
    if not device_keys:
        return False, "未配置 Bark 设备 Key"

    content = build_content(title, body, group=group, sound=sound,
                            icon=icon, level=level)

    payload: dict = {}
    # 单设备走单值字段：``device_keys`` 数组要求 bark-server ≥ 2.1.9，
    # 只有一台设备时没必要为它抬版本门槛。
    if len(device_keys) == 1:
        payload["device_key"] = device_keys[0]
    else:
        payload["device_keys"] = device_keys

    if crypto:
        secret = (crypto_key or "").strip()
        if not secret:
            # 开了加密却没密钥：明确说出来，别让它表现成「推送莫名其妙不到了」。
            return False, "已开启加密推送，但未填写加密密钥"
        try:
            ciphertext, iv = encrypt_text(
                json.dumps(content, ensure_ascii=False),
                secret, crypto_algo, crypto_mode,
            )
        except ValueError as exc:
            return False, str(exc)
        payload["ciphertext"] = ciphertext
        # 随机 IV 必须随密文一起下发，否则手机只能拿配置里那个旧 IV 去解
        # ——解出来是乱码，界面显示 ``Decryption Failed``。
        if iv:
            payload["iv"] = iv
    else:
        payload.update(content)

    url = f"{base}/push"
    try:
        resp = requests.post(url, json=payload, timeout=TIMEOUT)
    except requests.exceptions.Timeout:
        log.warning("Bark 推送超时 | %s", base)
        return False, "请求超时"
    except requests.exceptions.SSLError as exc:
        log.warning("Bark 推送 SSL 失败 | %s | %s", base, exc)
        return False, "SSL 校验失败"
    except requests.exceptions.ConnectionError as exc:
        log.warning("Bark 推送连接失败 | %s | %s", base, exc)
        return False, "无法连接服务器"
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Bark 推送异常 | %s: %s", type(exc).__name__, exc)
        return False, f"{type(exc).__name__}: {exc}"

    # Bark 成功时回 ``{"code": 200, ...}``；自建服务器可能只回 200 不给 body，
    # 因此 body 解析失败**不算失败**（HTTP 200 已经足够）。
    try:
        data = resp.json()
    except ValueError:
        data = None
    if resp.status_code != 200:
        # 把 Bark 自己的 message 带出来（例如「device key 不存在」、
        # 「batch push count exceeds the maximum limit」），比裸状态码有用得多。
        detail = data.get("message") if isinstance(data, dict) else None
        return False, f"HTTP {resp.status_code}" + (f"：{detail}" if detail else "")
    if not isinstance(data, dict):
        return True, "已发送"
    code = data.get("code")
    if code is not None and int(code) != 200:
        return False, str(data.get("message") or f"code={code}")

    # 🚨 多设备（``device_keys``）的回执是**顶层 code 恒为 200 + 逐台结果**：
    #
    #     {"code":200,"message":"success","data":[{"code":400,…,"device_key":"K1"},
    #                                              {"code":200,…,"device_key":"K2"}]}
    #
    # 只看顶层 code 会把「三台设备全部 400」报成「已发送」—— 用户以为推了，
    # 其实一台都没到，而且**没有任何地方会报错**。实测（2026-10-16，对着自建
    # bark-server）就是这个形状，所以这里必须逐台数一遍。
    results = data.get("data")
    if isinstance(results, list) and results:
        good = [r for r in results if int((r or {}).get("code") or 0) == 200]
        bad = [r for r in results if int((r or {}).get("code") or 0) != 200]
        if bad:
            reason = (bad[0] or {}).get("message") or "未知原因"
            # 逐台失败一律算「没成功」，让调用方去记 warning —— 只报「部分成功」
            # 会把「某个 Key 填错了」这件事永远藏起来。
            return False, (f"部分送达 {len(good)}/{len(results)} 台设备：{reason}"
                           if good else
                           f"{len(results)} 台设备全部未送达：{reason}")
        return True, f"已发送（{len(results)} 台设备）"
    return True, "已发送"


def send_from_settings(setting, *, title: str, body: str = "") -> bool:
    """按某一行 ``Setting`` 的配置推送。开关关着 / 没配 key 时静默跳过。

    ``setting`` 可能是任意用户的设置行（调度器跨用户跑），所以它接收**行对象**
    而不是 ``repos`` —— 免得又把「按 user_id 取设置」的判断写进这里。

    ⚠️ 新增字段一律用 ``getattr(..., None)`` 取：老库 ``ALTER TABLE ADD COLUMN``
    之后同一时刻可能有另一半进程还拿着旧模型，直接属性访问会 AttributeError。
    """
    if setting is None or getattr(setting, "notify_bark_enabled", False) is not True:
        return False
    server = getattr(setting, "notify_bark_server", None)
    keys = getattr(setting, "notify_bark_key", None)
    if not is_configured(server, keys):
        return False
    ok, message = send(
        server,
        keys,
        title,
        body,
        group=getattr(setting, "notify_bark_group", None),
        sound=getattr(setting, "notify_bark_sound", None),
        icon=getattr(setting, "notify_bark_icon", None),
        level=getattr(setting, "notify_bark_level", None),
        crypto=bool(getattr(setting, "notify_bark_crypto", False)),
        crypto_key=getattr(setting, "notify_bark_crypto_key", None),
        crypto_algo=getattr(setting, "notify_bark_crypto_algo", None),
        crypto_mode=getattr(setting, "notify_bark_crypto_mode", None),
    )
    if not ok:
        log.info("Bark 推送未送达 | %s", message)
    return ok