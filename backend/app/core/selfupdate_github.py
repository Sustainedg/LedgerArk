# AI生成
"""GitHub 交互：查 Release、下载产物包、校验 SHA256。

为什么从 ``selfupdate.py`` 拆出来
------------------------------
``selfupdate.py`` 讲的是「版本目录怎么摆、指针怎么切、回滚怎么走」——
**文件系统**那一侧；本模块讲的是「怎么从 GitHub 拿到那个产物包」——
**网络**那一侧。两者是两种完全不同的外部依赖：网络会超时、会被限流、
会返回 404；文件系统会写坏、会被填满、会遇到权限问题。

混在一个文件里时，「哪一段可能因为网络挂掉」就说不清了，
而这恰恰是排查时最先要问的问题。拆开后，两侧各自的失败边界一目了然。

它与 ``selfupdate_release.py`` 的分工：那边解析 Release **JSON**（纯函数），
这边负责**发起请求**（IO）。

凭据
----
公开仓库**匿名可读**，所以默认不带 token（少一份要保管的东西）。
设了 ``LEDGER_UPDATE_TOKEN`` 时才带上 —— 提高速率限制额度（匿名 60 次/小时），
以及支持私有仓库。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from typing import Any

import httpx

from ..domain.release_version import normalize_version
from .selfupdate_release import (
    ASSET_NAME,
    Release,
    SelfUpdateError,
    extract_sha256_from_notes,
    is_version_tag,
    parse_release,
)

log = logging.getLogger("ledger.selfupdate")

#: 发布仓库（``owner/repo``）。私有部署可用环境变量 ``LEDGER_UPDATE_REPO`` 指到自己的 fork。
DEFAULT_REPO = "Sustainedg/LedgerArk"

#: GitHub API 基址。自建 GitHub Enterprise 换 ``LEDGER_UPDATE_GITHUB_API``。
DEFAULT_API_BASE = "https://api.github.com"

#: 检测是小请求，下载的读超时放宽（大包在慢链路上要跑几分钟）。
CHECK_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
DOWNLOAD_TIMEOUT = httpx.Timeout(600.0, connect=10.0, read=120.0)

#: 产物包体积上限：backend 源码 + frontend 也就几 MB，给三倍余量防失控下载。
#: **下载侧与解压侧共用这一个值**（解压侧从 ``selfupdate.py`` 引用它）——
#: 两处各写一份的话，改了下载侧忘了改解压侧，
#: 就会出现「下载时拒收的包，解压时放行」的缝。
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024


def repo_slug() -> str:
    """发布仓库的 ``owner/repo``。"""
    return os.getenv("LEDGER_UPDATE_REPO") or DEFAULT_REPO


def api_base() -> str:
    """GitHub API 基址（无末尾斜杠）。"""
    return (os.getenv("LEDGER_UPDATE_GITHUB_API") or DEFAULT_API_BASE).rstrip("/")


def _client_kwargs() -> dict[str, Any]:
    """httpx 客户端参数。

    **代理**：GitHub 不是每个环境都直连得通。``httpx`` 默认采信环境里的
    ``HTTP_PROXY`` / ``HTTPS_PROXY``（与 ``requests`` 同口径），所以这里不额外设置
    ``trust_env`` —— 让它走默认行为，运维用标准环境变量就能接管。
    """
    return {"follow_redirects": True}


def _auth_headers() -> dict[str, str]:
    """请求头。

    公开仓库**匿名可读**，所以默认不带凭据（少一份要保管的东西）。
    设了 ``LEDGER_UPDATE_TOKEN`` 时才带上 —— 提高速率限制额度（匿名 60 次/小时），
    以及支持私有仓库。
    """
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("LEDGER_UPDATE_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_get(url: str, *, timeout: httpx.Timeout):
    """取一个 GitHub JSON 端点，返回解析后的 JSON（dict 或 list）。失败抛 SelfUpdateError。"""
    try:
        with httpx.Client(timeout=timeout, **_client_kwargs()) as client:
            response = client.get(url, headers=_auth_headers())
    except httpx.HTTPError as exc:
        raise SelfUpdateError(f"访问 GitHub 失败：{exc}") from None
    if response.status_code == 404:
        raise SelfUpdateError("发布仓库还没有任何 Release（先去 GitHub 上发一个版本）")
    if response.status_code == 403 and "rate limit" in response.text.lower():
        raise SelfUpdateError("GitHub 速率限制已用尽，请稍后再试，或配置 LEDGER_UPDATE_TOKEN")
    try:
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SelfUpdateError(f"访问 GitHub 失败：{exc}") from None
    try:
        return response.json()
    except ValueError:
        raise SelfUpdateError("GitHub 返回了意外的数据结构") from None


def _github_json(url: str, *, timeout: httpx.Timeout) -> dict:
    """取一个 GitHub JSON **对象**端点（单数形式）；失败抛 :class:`SelfUpdateError`。"""
    data = _github_get(url, timeout=timeout)
    if not isinstance(data, dict):
        raise SelfUpdateError("GitHub 返回了意外的数据结构")
    return data


def check_latest() -> Release | None:
    """查询 GitHub 最新 Release。

    返回 ``None`` 表示「最新 Release 不是版本发布」（tag 不是版本号）。
    版本 tag 存在但产物缺失时**抛错** —— 那是没发完的发布，不能伪装成「没有新版」。
    """
    url = f"{api_base()}/repos/{repo_slug()}/releases/latest"
    data = _github_json(url, timeout=CHECK_TIMEOUT)
    release = parse_release(data)
    if release is None:
        tag = data.get("tag_name")
        if is_version_tag(tag if isinstance(tag, str) else None):
            raise SelfUpdateError(
                f"最新 Release {tag} 缺少 {ASSET_NAME}（或产物名不正确），可能发布尚未完成；"
                "请维护者补传更新包与 .sha256 后再检测"
            )
    return release


def _fetch_release_by_version(version: str) -> Release:
    """按**版本号**取一个具体 Release（网络回滚时用）。

    不能按 `/releases/tags/{tag}` 直接拼：GitHub 的 tag **大小写敏感**
    （发版 tag 是小写 `v0.06`，而这里拿到的是归一化后的 `V0.06`），
    拼错就是 404。所以改为拉发布列表、按**归一化版本**匹配 —— 大小写两种写法都认。

    产物缺失时**抛错**，不返回 ``None`` —— 回滚目标不存在就该明说，
    不能装一个别的版本上去。
    """
    wanted = normalize_version(version)
    if wanted is None:
        raise SelfUpdateError(f"不是合法的版本号：{version}")
    url = f"{api_base()}/repos/{repo_slug()}/releases?per_page=30"
    data = _github_get(url, timeout=CHECK_TIMEOUT)
    if not isinstance(data, list):
        raise SelfUpdateError("GitHub 返回了意外的数据结构")
    for item in data:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        tag = item.get("tag_name")
        if not isinstance(tag, str) or normalize_version(tag) != wanted:
            continue
        release = parse_release(item)
        if release is None:
            raise SelfUpdateError(f"Release {tag} 没有 {ASSET_NAME} 产物，无法回滚到该版本")
        return release
    raise SelfUpdateError(f"GitHub 上没有找到版本 {wanted} 的 Release")


def _resolve_sha256(release: Release) -> str | None:
    """取产物包的 SHA256：先下载 ``.sha256`` 资产，没有再解析 Release 正文。

    两个来源都是发布脚本写的，先到先得。都没有时返回 ``None`` ——
    **没有校验值时安装照常进行，只是跳过校验**（并在界面上如实说明）。
    """
    url = f"{api_base()}/repos/{repo_slug()}/releases/tags/{release.tag}"
    try:
        with httpx.Client(timeout=CHECK_TIMEOUT, **_client_kwargs()) as client:
            response = client.get(url, headers=_auth_headers())
        assets = response.json().get("assets", []) if response.status_code == 200 else []
    except (httpx.HTTPError, ValueError):
        assets = []
    for item in assets if isinstance(assets, list) else []:
        if isinstance(item, dict) and item.get("name") == f"{ASSET_NAME}.sha256":
            try:
                download_url = item["browser_download_url"]
                with httpx.Client(timeout=CHECK_TIMEOUT, **_client_kwargs()) as client:
                    content = client.get(download_url, headers=_auth_headers()).text
                match = re.search(r"[0-9a-fA-F]{64}", content)
                if match:
                    return match.group(0).lower()
            except (httpx.HTTPError, KeyError):
                continue
    return extract_sha256_from_notes(release.notes)


def _download_asset(url: str, expected_sha256: str | None) -> bytes:
    """下载产物包并校验 SHA256（有校验值时）。"""
    try:
        with httpx.Client(timeout=DOWNLOAD_TIMEOUT, **_client_kwargs()) as client:
            response = client.get(url, headers=_auth_headers())
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SelfUpdateError(f"下载更新包失败：{exc}") from None
    archive = response.content
    if not archive:
        raise SelfUpdateError("下载到的更新包是空的")
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise SelfUpdateError("更新包体积异常，已拒绝安装")
    if expected_sha256:
        digest = hashlib.sha256(archive).hexdigest()
        if digest != expected_sha256:
            raise SelfUpdateError(
                f"更新包校验失败（sha256 不匹配：期望 {expected_sha256[:12]}…，实际 {digest[:12]}…）"
            )
    return archive


def previous_release_version(current: str) -> str | None:
    """在 GitHub 上找比 ``current`` 旧的最高**已发布**版本；没有则 ``None``。

    用于「本地没有旧版本目录」时的网络回滚：它决定该回滚到哪个版本。
    跳过 draft / prerelease（它们不是发布出去的版本），
    也跳过缺产物的发布（装了也跑不起来）。
    """
    from ..domain.release_version import version_key

    current_key = version_key(current)
    if current_key is None:
        return None
    url = f"{api_base()}/repos/{repo_slug()}/releases?per_page=30"
    data = _github_get(url, timeout=CHECK_TIMEOUT)
    if not isinstance(data, list):
        return None
    candidates: list[tuple[tuple[int, ...], str]] = []
    for item in data:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        release = parse_release(item)
        if release is None:
            continue
        key = version_key(release.version)
        if key is not None and key < current_key:
            candidates.append((key, release.version))
    if not candidates:
        return None
    return max(candidates)[1]
