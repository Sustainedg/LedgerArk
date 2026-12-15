# AI生成
"""GitHub Release 协议适配：把 Release JSON 翻成本项目能用的结构。

为什么单独一个文件
------------------
GitHub 的 Release JSON 是**外部协议**，它的形状（``tag_name`` / ``assets[]`` /
``browser_download_url`` / ``body``）随时可能变，而系统更新机制关心的是
「哪个版本、产物在哪、多大、校验值是多少」。两者的映射关系集中在本文件，
外部协议变了只改这里，更新机制的其他部分不受影响。

它与 :mod:`app.core.selfupdate` 分开的原因同 :mod:`app.domain.release_version`：
**解析是纯函数**（吃 dict 出 dataclass，不做 IO），**安装是 IO 编排**。
混在一个文件里时，"哪一段会碰网络" 就说不清了。

关键判据：产物缺失 ≠ 没有新版本
------------------------------
一个 tag 形如 ``v0.06`` 的 Release 若**没带产物包**，那是一次**没发完的发布**，
不是「没有新版本」。此时必须让调用方**报错**（缺什么说清楚），
而不是返回 ``None`` 让界面显示「已是最新」—— 那把发布事故伪装成了好消息，
是这套机制最容易犯、也最难被发现的错。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..domain.release_version import normalize_version

#: 产物包文件名（由 ``scripts/release.sh`` 打包时固定）。
#: GitHub 的源码 tarball（``tarball_url``）**不用**：它不带预构建产物，
#: 也不保证与发布时的依赖清单一致 —— 只有 Release 附带的资产才是发布者认可的那一份。
ASSET_NAME = "ledgerark.tar.gz"

#: SHA256 校验值的十六进制形状（64 位）。
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class SelfUpdateError(Exception):
    """自更新失败。message 面向用户，可直接透传到界面。"""


@dataclass(frozen=True)
class ReleaseAsset:
    """Release 里的一个产物包。"""

    name: str
    url: str
    size: int


@dataclass(frozen=True)
class Release:
    """一个可安装的 GitHub Release 摘要。"""

    tag: str
    version: str
    title: str
    notes: str
    published_at: str
    asset_name: str
    asset_url: str
    asset_size: int
    sha256: str | None

    def to_dict(self) -> dict:
        """出参（camelCase，与既有接口风格一致）。

        **只增不改**：字段名与语义是前端契约的一部分，
        破坏性变更必须走两轮发布（``docs/规范/coding-standards.md`` §4.2）。
        """
        return {
            "tag": self.tag,
            "version": self.version,
            "title": self.title,
            "notes": self.notes,
            "publishedAt": self.published_at,
            "assetName": self.asset_name,
            "assetSize": self.asset_size,
            "hasSha256": self.sha256 is not None,
        }


def _text(data: dict, key: str) -> str:
    """取字符串字段；类型不对或缺失一律给空串（由调用方决定是否可用）。"""
    value = data.get(key)
    return value if isinstance(value, str) else ""


def extract_sha256_from_notes(notes: str | None) -> str | None:
    """从 Release 正文里找 ``sha256: <64位hex>``；找不到返回 ``None``。

    发布脚本会把校验值**同时**写进 ``.sha256`` 资产与 Release 正文，这里是第二来源。
    冒号中英文都认、大小写都认；**没有冒号不算** —— 正文里随便出现一串 64 位
    十六进制（某个 commit hash、某个测试用例的常量）不该被当成校验值，
    误判会让安装以「校验失败」告终，而包其实没问题。
    """
    match = re.search(r"sha256\s*[:：]\s*([0-9a-fA-F]{64})", notes or "", re.IGNORECASE)
    if not match:
        return None
    digest = match.group(1).lower()
    return digest if _SHA256_RE.match(digest) else None


def find_asset(data: dict, asset_name: str = ASSET_NAME) -> ReleaseAsset | None:
    """在 Release 的 ``assets`` 里找指定名字的产物；没有返回 ``None``。"""
    assets = data.get("assets")
    if not isinstance(assets, list):
        return None
    for item in assets:
        if not isinstance(item, dict):
            continue
        if _text(item, "name") != asset_name:
            continue
        url = _text(item, "browser_download_url")
        if not url:
            continue
        size = item.get("size")
        return ReleaseAsset(
            name=asset_name,
            url=url,
            size=size if isinstance(size, int) and size >= 0 else 0,
        )
    return None


def parse_release(data: dict, asset_name: str = ASSET_NAME) -> Release | None:
    """Release JSON → :class:`Release`；不是版本发布或没有产物时返回 ``None``。

    返回 ``None`` 有两种含义，调用方必须区分：

    * tag 不是版本号（``main`` / ``nightly``）—— **这一条 Release 不是版本发布**，
      界面上应显示「最新 Release 不是版本发布」。
    * tag 是版本号但**产物缺失** —— 这次发布**没发完**。调用方拿到 ``None``
      后应当**检查 tag 本身是不是版本号**，是的话必须报错而不是静默返回。
      判定辅助见 :func:`is_version_tag`。
    """
    tag = _text(data, "tag_name")
    version = normalize_version(tag)
    if version is None:
        return None
    asset = find_asset(data, asset_name)
    if asset is None:
        return None
    notes = _text(data, "body")
    return Release(
        tag=tag,
        version=version,
        title=_text(data, "name") or tag,
        notes=notes,
        published_at=_text(data, "published_at"),
        asset_name=asset.name,
        asset_url=asset.url,
        asset_size=asset.size,
        sha256=extract_sha256_from_notes(notes),
    )


def is_version_tag(tag: str | None) -> bool:
    """tag 本身是否是版本 tag（不看有没有产物）。"""
    return normalize_version(tag) is not None


__all__ = [
    "ASSET_NAME",
    "SelfUpdateError",
    "Release",
    "ReleaseAsset",
    "extract_sha256_from_notes",
    "find_asset",
    "is_version_tag",
    "parse_release",
]
