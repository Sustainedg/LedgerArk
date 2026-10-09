"""Bark 推送（iOS 系统通知）。

Bark 是一个 iOS App：给它一个 device key，就能通过一个 HTTP 接口把
「标题 + 正文」推送到用户的手机上。本项目把它当作**系统通知通道** ——
待办任务到期 / 规则派生时，除了写一条站内信，还同步推一条到手机。

⚠️ 与站内信的分工（两条通道互不阻塞）：

* **站内信** —— 应用内的铃铛列表，永远有记录，受 ``Setting.todo_notify_in_app`` 控制；
* **Bark**   —— 离开应用的系统级提醒，受 ``Setting.notify_bark_enabled`` 控制。

Bark 推失败**不能**影响站内信落库，所以 :func:`send_from_settings` 把异常全部
吞掉并记 warning：提醒是锦上添花，绝不该让业务接口因为它 500。

接口形态（官方文档）::

    POST https://api.day.app/{key}
    body: {"title": "...", "body": "...", "group": "...", "sound": "..."}

自建 Bark 服务器只是把 host 换掉，路径与字段不变。
"""
from __future__ import annotations

import logging
import urllib.parse

import requests

log = logging.getLogger("ledger.bark")

#: 官方 Bark 服务地址。用户没填 server 时的兜底值。
DEFAULT_BARK_SERVER = "https://api.day.app"

#: 单次推送的超时（秒）。本地个人应用不需要长超时 ——
#: 推不动就让调度器赶紧回到正事上，别把一次「锦上添花」拖成一次卡顿。
TIMEOUT = 6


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


def is_configured(server: str | None, key: str | None) -> bool:
    """服务地址 + device key 是否都齐了。缺一个都发不出去。"""
    return bool((server or "").strip()) and bool((key or "").strip())


def send(
    server: str | None,
    key: str | None,
    title: str,
    body: str = "",
    *,
    group: str | None = None,
    sound: str | None = None,
) -> tuple[bool, str]:
    """推送一条 Bark 通知，返回 ``(是否成功, 说明)``。

    刻意**不抛异常**：调用方（任务创建 / 到期检查）只关心「发了没有」，
    网络问题不该沿着调用链冒到接口层。失败原因写进返回值与日志。
    """
    base = normalize_server(server)
    device_key = (key or "").strip()
    if not device_key:
        return False, "未配置 Bark 设备 Key"

    url = f"{base}/{urllib.parse.quote(device_key, safe='')}"
    payload: dict[str, str] = {
        "title": (title or "").strip()[:200] or "待办提醒",
        "body": (body or "").strip(),
    }
    if (group or "").strip():
        payload["group"] = group.strip()
    if (sound or "").strip():
        payload["sound"] = sound.strip()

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

    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code}"

    # Bark 成功时回 ``{"code": 200, ...}``；自建服务器可能只回 200 不给 body，
    # 因此 body 解析失败**不算失败**（HTTP 200 已经足够）。
    try:
        data = resp.json()
    except ValueError:
        return True, "已发送"
    code = data.get("code") if isinstance(data, dict) else None
    if code is not None and int(code) != 200:
        return False, str(data.get("message") or f"code={code}")
    return True, "已发送"


def send_from_settings(setting, *, title: str, body: str = "") -> bool:
    """按某一行 ``Setting`` 的配置推送。开关关着 / 没配 key 时静默跳过。

    ``setting`` 可能是任意用户的设置行（调度器跨用户跑），所以它接收**行对象**
    而不是 ``repos`` —— 免得又把「按 user_id 取设置」的判断写进这里。
    """
    if setting is None or getattr(setting, "notify_bark_enabled", False) is not True:
        return False
    server = getattr(setting, "notify_bark_server", None)
    key = getattr(setting, "notify_bark_key", None)
    if not is_configured(server, key):
        return False
    ok, message = send(
        server,
        key,
        title,
        body,
        group=getattr(setting, "notify_bark_group", None),
        sound=getattr(setting, "notify_bark_sound", None),
    )
    if not ok:
        log.info("Bark 推送未送达 | %s", message)
    return ok
