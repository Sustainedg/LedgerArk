# AI生成
"""发布版本号判据（唯一出口）。

版本比较的**唯一**实现处。系统更新机制（检测 / 安装 / 回滚）与设置页的版本展示
都调这里，任何地方都不得再写第二份版本比较 —— 尤其是**字符串比较**：
``"0.05" < "0.11"`` 在字符串口径下成立，但它比的是字符 ``'0'`` 与 ``'1'``，
一旦版本号出现位数不同的段（``"0.5"`` 与 ``"0.10"``）就会给出与直觉相反的答案。
本模块一律把版本号解析成**整数元组**再比。

口径
----
* **发布版本** = GitHub Release 的 tag。tag 形如 ``v0.06`` / ``V0.06``（大小写都认），
  归一后统一成大写 ``V`` 前缀（与 :data:`app.core.version.VERSION_PREFIX` 同口径）。
* **非版本 tag**（``main`` / ``nightly`` / ``vabc`` / ``v-1`` / ``../..``）**不是版本**，
  归一返回 ``None`` —— 调用方据此判断「这个 Release 不构成一次版本发布」。
* **缺省段补 0**：``V0.06`` 与 ``V0.06.0`` 是同一个版本。不补 0 的话
  ``(0, 6) < (0, 6, 0)``，更新器会反复提示「有新版本」却永远装不上同一个版本。

为什么不放 core
--------------
版本归一与比较是**纯函数**：给输入就能算输出，不碰 IO、不碰全局状态。
按分层判据（``docs/规范/ai编码规范.md`` §二「判层三问」）第一问，它属于 domain 层。
"""
from __future__ import annotations

import re

#: 版本 tag 的形状：``v`` / ``V`` 前缀 + 一段或多段数字。
#: 刻意只认这一种 —— tag 是要拼进目录名的，放任任意串等于让远端决定本地路径。
#: ``v-1`` 不匹配（负版本不存在），``vabc`` 不匹配，``../..`` 更不匹配。
_VERSION_TAG_RE = re.compile(r"^[vV]\d+(?:\.\d+)*$")

#: 本项目对外展示的版本前缀（与 ``core/version.py`` 的 ``VERSION_PREFIX`` 同口径）。
#: 这里独立写死而不是 import core —— domain 层不得依赖 core（依赖只许自上而下），
#: 两者同口径这件事由 ``tests/release_version_test.py`` 断言守住。
VERSION_PREFIX = "V"


def normalize_version(tag: str | None) -> str | None:
    """tag → 本项目口径的版本号；不是版本 tag 则返回 ``None``。

    ``"v0.06"`` / ``"V0.06"`` → ``"V0.06"``；``"main"`` / ``""`` / ``None`` → ``None``。

    大小写与 ``v`` 前缀都归一，是为了让发版时不必纠结 ``v0.06`` 还是 ``V0.06``：
    比较发生在归一之后，两种写法指向同一个版本。
    """
    if not tag:
        return None
    text = tag.strip()
    if not _VERSION_TAG_RE.match(text):
        return None
    return f"{VERSION_PREFIX}{text[1:]}"


def version_key(version: str | None) -> tuple[int, ...] | None:
    """版本号 → 可比较的整数元组；不是版本号则返回 ``None``。

    ``"V0.06"`` → ``(0, 6)``、``"v0.6.1"`` → ``(0, 6, 1)``。

    **末尾的 0 段要去掉**：``V0.06`` 与 ``V0.06.0`` 应当是同一个版本，
    去掉后两者的键都是 ``(0, 6)``。全 0 时保留一段（``"V0"`` → ``(0,)``），
    否则空元组在排序里会显得比任何版本都小。
    """
    normalized = normalize_version(version)
    if normalized is None:
        return None
    parts = [int(part) for part in normalized[len(VERSION_PREFIX) :].split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def version_gt(left: str | None, right: str | None) -> bool:
    """``left`` 是否严格新于 ``right``。

    任意一侧不是合法版本号时返回 ``False`` —— **无法比较时不得猜**。
    猜错的方向是「误报有新版」，用户点了装不上，比不提示更糟。
    """
    left_key = version_key(left)
    right_key = version_key(right)
    if left_key is None or right_key is None:
        return False
    return left_key > right_key


def version_eq(left: str | None, right: str | None) -> bool:
    """两个版本号是否指同一个版本（大小写与缺省段差异都不算不同）。"""
    left_key = version_key(left)
    right_key = version_key(right)
    if left_key is None or right_key is None:
        return False
    return left_key == right_key


def sort_versions(versions: list[str], *, descending: bool = True) -> list[str]:
    """版本列表排序（默认新→旧）。

    非版本号会被**剔除**而不是排到末尾 —— 它们不是版本，混进版本列表会让
    「可回滚版本」的候选里出现莫名其妙的一项。
    """
    keyed = [(version, version_key(version)) for version in versions]
    valid = [(version, key) for version, key in keyed if key is not None]
    valid.sort(key=lambda item: item[1], reverse=descending)
    return [version for version, _ in valid]


__all__ = [
    "VERSION_PREFIX",
    "normalize_version",
    "sort_versions",
    "version_eq",
    "version_gt",
    "version_key",
]
