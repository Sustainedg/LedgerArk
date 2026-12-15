# AI生成
"""系统自更新机制的护栏（对应 ``app/domain/release_version.py``、
``app/core/selfupdate_release.py``、``app/core/selfupdate.py``）。

钉死四件事，任何一条退化都在**测试**这一步报错，而不是在生产上静默出错：

1. **版本比较只有一个实现，且是数值口径**：``"V0.10" > "V0.9"`` 在字符串口径下
   是**错的**（比的是字符 ``'1'`` 与 ``'9'``）。缺省段必须补 0，
   否则 ``V0.06`` 与 ``V0.06.0`` 会被判成两个版本 —— 更新器会反复提示
   「有新版本」却永远装不上同一个版本。
2. **产物缺失 ≠ 没有新版本**：tag 是版本号但没带产物包，那是**没发完的发布**，
   必须报错。把发布事故伪装成「已是最新」是这套机制最容易犯的错。
3. **解压必须挡住路径穿越与符号链接**：产物包来自网络，
   一个指向 ``/etc/passwd`` 的软链能变成任意文件读取。
4. **回滚本地优先**：本地有版本目录时**不许联网** —— 回滚是故障时的救命操作，
   那时网络往往正是出问题的东西。

跑法：``cd backend && python3 -m pytest tests/selfupdate_test.py -q``
（纯函数 + 磁盘临时目录，**不起服务、不碰数据库**）。
"""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest

from app.core import selfupdate
from app.core.selfupdate import SelfUpdateError
from app.core.selfupdate_release import (
    ASSET_NAME,
    extract_sha256_from_notes,
    find_asset,
    is_version_tag,
    parse_release,
)
from app.domain.release_version import (
    normalize_version,
    sort_versions,
    version_eq,
    version_gt,
    version_key,
)


# ---------- 版本号解析与比较 ----------


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("v0.06", "V0.06"),
        ("V0.06", "V0.06"),
        ("v0.6.1", "V0.6.1"),
        ("main", None),
        ("nightly", None),
        ("", None),
        (None, None),
        ("vabc", None),
        ("../..", None),
        ("v-1", None),
        ("v0.06/../../etc", None),
    ],
)
def test_normalize_version(tag, expected):
    assert normalize_version(tag) == expected


def test_version_key_is_numeric_not_string():
    """版本键必须是整数元组 —— 字符串比较会把 0.10 判成比 0.9 小。"""
    assert version_key("V0.10") == (0, 10)
    assert version_key("V0.9") == (0, 9)
    assert version_gt("V0.10", "V0.9") is True
    assert version_gt("V0.9", "V0.10") is False


def test_version_compare_treats_missing_segment_as_zero():
    """缺省的段补 0：``V0.06`` 与 ``V0.06.0`` 是同一个版本。

    不补 0 时 ``(0, 6) < (0, 6, 0)``，更新器会认为「有新版」却永远装不上。
    """
    assert version_eq("V0.06", "V0.06.0")
    assert version_eq("V0.06", "v0.06.0")
    assert not version_gt("V0.06", "V0.06.0")
    assert not version_gt("V0.06.0", "V0.06")
    # 修订号真的更大时仍然算升级
    assert version_gt("V0.6.1", "V0.6")
    assert version_gt("V0.6.2", "V0.6.1")
    # 语义化版本：第二段 1 < 11，所以 V0.1.1 小于 V0.11（不是笔误）
    assert not version_gt("V0.1.1", "V0.11")


def test_version_compare_refuses_to_guess():
    """无法比较时返回 False —— 猜错的方向是「误报有新版」，比不提示更糟。"""
    assert version_gt("main", "V0.06") is False
    assert version_gt("V0.06", "main") is False
    assert version_eq("main", "V0.06") is False
    assert version_eq(None, None) is False


def test_sort_versions_drops_non_versions():
    """非版本号必须被剔除，不能混进「可回滚版本」列表。"""
    assert sort_versions(["V0.05", "V0.11", "main", "V0.10"]) == ["V0.11", "V0.10", "V0.05"]
    assert sort_versions(["V0.05", "V0.11"], descending=False) == ["V0.05", "V0.11"]


# ---------- Release JSON 解析 ----------


def _release_json(tag="v0.06", *, with_asset=True, asset_name=ASSET_NAME, body="说明"):
    assets = []
    if with_asset:
        assets.append(
            {
                "name": asset_name,
                "browser_download_url": f"https://example.invalid/{asset_name}",
                "size": 12345,
            }
        )
    return {
        "tag_name": tag,
        "name": "标题",
        "body": body,
        "published_at": "2026-12-15T00:00:00Z",
        "assets": assets,
    }


def test_parse_release_ok():
    release = parse_release(_release_json())
    assert release is not None
    assert release.version == "V0.06"
    assert release.tag == "v0.06"
    assert release.asset_size == 12345
    assert release.asset_url.endswith(ASSET_NAME)


@pytest.mark.parametrize(
    "payload",
    [
        {"tag_name": "nightly", "assets": []},  # tag 不是版本号
        {"tag_name": "v0.06", "assets": []},  # 版本 tag 但没有产物
        {"tag_name": "v0.06", "assets": [{"name": "other.zip"}]},  # 产物名不对
        {"tag_name": "v0.06"},  # 没有 assets 字段
        {"tag_name": "v0.06", "assets": "not-a-list"},
    ],
)
def test_parse_release_rejects(payload):
    assert parse_release(payload) is None


def test_is_version_tag_distinguishes_incomplete_release():
    """产物缺失时能靠 tag 本身判断「这是版本发布、只是没发完」。"""
    assert is_version_tag("v0.06") is True
    assert is_version_tag("nightly") is False
    assert is_version_tag(None) is False


@pytest.mark.parametrize(
    ("notes", "expected"),
    [
        ("说明\nsha256: " + "a" * 64, "a" * 64),
        ("SHA256：" + "b" * 64, "b" * 64),  # 中文冒号 + 大写关键字
        ("sha256 " + "c" * 64, None),  # 没有冒号不算（避免误吞正文里的哈希样文本）
        ("没有校验值", None),
        ("", None),
        (None, None),
    ],
)
def test_extract_sha256_from_notes(notes, expected):
    assert extract_sha256_from_notes(notes) == expected


def test_find_asset_requires_download_url():
    """没有下载 URL 的资产不算可用产物 —— 装了会失败。"""
    payload = {"assets": [{"name": ASSET_NAME, "size": 1}]}
    assert find_asset(payload) is None


# ---------- 解压安全 ----------


def _make_archive(entries):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, content in entries:
            data = content if isinstance(content, bytes) else content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


_GOOD_ARCHIVE = _make_archive(
    [
        ("backend/app/main.py", "# main"),
        ("backend/app/core/version.py", 'VERSION = "0.06"'),
        ("frontend/index.html", "<html>ok</html>"),
    ]
)


def test_safe_extract_good(tmp_path):
    selfupdate._safe_extract(_GOOD_ARCHIVE, tmp_path)
    assert (tmp_path / "backend/app/main.py").read_text(encoding="utf-8") == "# main"
    assert (tmp_path / "frontend/index.html").exists()


@pytest.mark.parametrize(
    "evil_name",
    ["../escape.txt", "/abs/escape.txt", "a/../../escape.txt", "../escape"],
)
def test_safe_extract_rejects_escape(evil_name, tmp_path):
    """路径穿越必须被拒绝 —— 产物包来自网络，写坏自己的磁盘比更新失败严重。"""
    archive = _make_archive([(evil_name, b"evil")])
    with pytest.raises(SelfUpdateError):
        selfupdate._safe_extract(archive, tmp_path)
    assert not (tmp_path.parent / "escape.txt").exists()


def test_safe_extract_skips_symlink(tmp_path):
    """符号链接必须被跳过 —— 指向 /etc/passwd 的软链能变成任意文件读取。"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        link = tarfile.TarInfo("evil-link")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        tf.addfile(link)
        regular = tarfile.TarInfo("backend/app/main.py")
        regular.size = 4
        tf.addfile(regular, io.BytesIO(b"x=1)"))
    selfupdate._safe_extract(buf.getvalue(), tmp_path)
    assert (tmp_path / "backend/app/main.py").exists()
    assert not (tmp_path / "evil-link").exists()
    assert not (tmp_path / "evil-link").is_symlink()


def test_safe_extract_rejects_not_tar(tmp_path):
    with pytest.raises(SelfUpdateError):
        selfupdate._safe_extract(b"not a tarball", tmp_path)


def test_verify_payload_rejects_incomplete():
    """标志文件不齐 = 这不是一个能启动的应用版本，必须拒绝。"""
    dest = Path("/tmp")  # 不会真的写入，只检查缺失时报错
    with pytest.raises(SelfUpdateError):
        selfupdate._verify_payload(dest)


# ---------- 部署形态与路径 ----------


def test_releases_root_points_at_project_root():
    """``releases/`` 必须在**项目根**下，不是 backend/ 下。

    少回溯一级会静默把版本装到没人读的地方 —— 不报错，只是永远不生效。
    """
    from app.core.config import PROJECT_DIR

    root = selfupdate.releases_root()
    assert root.name == "releases"
    assert root.parent == Path(PROJECT_DIR)


def test_deployment_mode_is_source_without_current_link():
    """没有 current 指针 = 开发模式（只检测不安装）。"""
    assert selfupdate.deployment_mode() == "source"
    assert selfupdate.managed_root() is None


def test_restart_command_uses_run_py_and_strips_reload():
    """execv 的 argv 必须指向 run.py，且剥掉 --reload（开发模式进程树，exec 语义不成立）。"""
    argv = selfupdate.restart_command()
    assert argv[0].endswith("python") or argv[0].endswith("python3")
    assert argv[1].endswith("run.py")
    assert "--reload" not in argv


# ---------- 回滚：本地优先 ----------


def _make_managed(tmp_path, versions, current):
    """搭一个假的托管目录（releases/<版本>/ + current 软链）。"""
    releases = tmp_path / "releases"
    releases.mkdir()
    for version in versions:
        directory = releases / version
        (directory / "backend/app").mkdir(parents=True)
        (directory / "backend/app/main.py").write_text("# main", encoding="utf-8")
        (directory / "frontend").mkdir(parents=True)
        (directory / "frontend/index.html").write_text("<html/>", encoding="utf-8")
    (releases / "current").symlink_to(current, target_is_directory=True)
    return releases


def test_managed_mode_detection(tmp_path, monkeypatch):
    releases = _make_managed(tmp_path, ["V0.05", "V0.06"], "V0.05")
    monkeypatch.setattr(selfupdate, "_app_root", lambda: tmp_path / "releases" / "V0.05")

    assert selfupdate.managed_root() == (releases / "V0.05").resolve()
    assert selfupdate.deployment_mode() == "managed"
    assert selfupdate.installed_versions() == ["V0.06", "V0.05"]


def test_rollback_local_does_not_touch_network(tmp_path, monkeypatch):
    """本地有版本目录时回滚**不许联网**。

    回滚是故障时的救命操作，那时网络往往正是出问题的东西。
    本地有货还去下载，等于把可用的回滚变成不可用。
    """
    releases = _make_managed(tmp_path, ["V0.05", "V0.06"], "V0.06")
    monkeypatch.setattr(selfupdate, "_app_root", lambda: tmp_path / "releases" / "V0.06")
    monkeypatch.setattr(selfupdate, "current_version", lambda: "V0.06")

    def _boom(*args, **kwargs):
        raise AssertionError("本地回滚不该访问网络")

    monkeypatch.setattr(selfupdate, "_fetch_release_by_version", _boom)
    monkeypatch.setattr(selfupdate, "_install_release", _boom)

    result = selfupdate.rollback("V0.05")
    assert result["action"] == "rollback"
    assert result["source"] == "local"
    assert result["version"] == "V0.05"
    # 指针确实切过去了
    assert (releases / "current").resolve() == (releases / "V0.05").resolve()


def test_rollback_target_is_highest_other_version(tmp_path, monkeypatch):
    releases = _make_managed(tmp_path, ["V0.05", "V0.06", "V0.07"], "V0.07")
    monkeypatch.setattr(selfupdate, "_app_root", lambda: tmp_path / "releases" / "V0.07")
    monkeypatch.setattr(selfupdate, "current_version", lambda: "V0.07")
    assert selfupdate.rollback_target() == "V0.06"


def test_switch_current_is_atomic(tmp_path, monkeypatch):
    """切指针走「临时软链 + rename」，不存在中间态。"""
    releases = _make_managed(tmp_path, ["V0.05", "V0.06"], "V0.05")
    monkeypatch.setattr(selfupdate, "_app_root", lambda: tmp_path / "releases" / "V0.05")
    selfupdate._switch_current(releases / "V0.06")
    assert (releases / "current").resolve() == (releases / "V0.06").resolve()
    # 没有残留的临时链
    assert not (releases / ".current.tmp").exists()


# ---------- GitHub 交互：异常路径（拆分后必须仍抛 SelfUpdateError） ----------


def test_self_update_error_is_the_same_class_everywhere():
    """三个模块必须指向**同一个** SelfUpdateError。

    拆分时它一度只留在 selfupdate.py 里，selfupdate_github 抛它时 NameError ⇒
    `/api/system/check-update` 直接 500。异常类收口到叶子模块后，
    这里钉死「谁 import 到的都是同一个对象」。
    """
    from app.core import selfupdate_github
    from app.core.selfupdate_release import SelfUpdateError as FromLeaf

    assert selfupdate.SelfUpdateError is FromLeaf
    assert selfupdate_github.SelfUpdateError is FromLeaf
    assert issubclass(FromLeaf, Exception)


def test_check_latest_raises_on_404(monkeypatch):
    """GitHub 上没有 Release（404）⇒ SelfUpdateError，**不是** NameError/500。"""
    from app.core import selfupdate_github

    def _raise_404(url, *, timeout):
        raise SelfUpdateError("发布仓库还没有任何 Release（先去 GitHub 上发一个版本）")

    monkeypatch.setattr(selfupdate_github, "_github_json", _raise_404)
    with pytest.raises(SelfUpdateError, match="还没有任何 Release"):
        selfupdate_github.check_latest()


def test_check_latest_rejects_incomplete_release(monkeypatch):
    """最新 Release 是版本号但没有产物包 ⇒ 报错（不能静默当成「没有新版」）。"""
    from app.core import selfupdate_github

    payload = _release_json("v0.06", with_asset=False)
    monkeypatch.setattr(selfupdate_github, "_github_json", lambda url, *, timeout: payload)
    with pytest.raises(SelfUpdateError, match=ASSET_NAME):
        selfupdate_github.check_latest()


def test_check_latest_returns_none_for_non_version_release(monkeypatch):
    """tag 不是版本号（如 nightly）⇒ 返回 None（不是版本发布，不构成更新）。"""
    from app.core import selfupdate_github

    payload = _release_json("nightly", with_asset=False)
    monkeypatch.setattr(selfupdate_github, "_github_json", lambda url, *, timeout: payload)
    assert selfupdate_github.check_latest() is None


def test_status_source_mode_does_not_need_release():
    """开发模式：没有 release 也能给出完整状态，界面据此提示「请用 git 更新」。"""
    st = selfupdate.status()
    assert st["mode"] == "source"
    assert st["canInstall"] is False
    assert st["rollbackAvailable"] is False
    assert st["latest"] is None


# ---------- 安装主链路（下载 → 校验 → 解压 → 原子改名 → 切指针） ----------


def _managed_layout(tmp_path: Path, versions: list[str], current: str) -> Path:
    """搭一个完整的假托管目录：每个版本带全部 PAYLOAD_MARKERS。"""
    releases = tmp_path / "releases"
    releases.mkdir()
    for version in versions:
        directory = releases / version
        (directory / "backend/app/core").mkdir(parents=True)
        (directory / "backend/app/main.py").write_text("# main", encoding="utf-8")
        (directory / "backend/app/core/version.py").write_text(
            f'VERSION = "{version[1:]}"', encoding="utf-8"
        )
        (directory / "frontend").mkdir(parents=True)
        (directory / "frontend/index.html").write_text("<html/>", encoding="utf-8")
    (releases / "current").symlink_to(current, target_is_directory=True)
    return releases


def _payload_archive(version: str) -> bytes:
    return _make_archive(
        [
            ("backend/app/main.py", "# main"),
            ("backend/app/core/version.py", f'VERSION = "{version[1:]}"'),
            ("frontend/index.html", "<html/>"),
        ]
    )


def test_install_release_end_to_end(tmp_path, monkeypatch):
    """安装主链路：校验 → 安全解压 → 原子改名成 releases/<版本> → 切 current。

    整条链跑完后，**旧版本目录原封不动**（回滚的前提）且 current 指向新版本。
    """
    import hashlib

    from app.core.selfupdate import Release

    releases = _managed_layout(tmp_path, ["V0.05"], "V0.05")
    monkeypatch.setattr(selfupdate, "_app_root", lambda: releases / "V0.05")
    monkeypatch.setattr(selfupdate, "current_version", lambda: "V0.05")
    monkeypatch.setattr(selfupdate, "_data_dir", lambda: tmp_path / "data")

    archive = _payload_archive("V0.06")
    digest = hashlib.sha256(archive).hexdigest()
    monkeypatch.setattr(selfupdate, "_download_asset", lambda url, sha: archive)
    monkeypatch.setattr(selfupdate, "_resolve_sha256", lambda release: digest)

    release = Release(
        tag="v0.06", version="V0.06", title="V0.06", notes="",
        published_at="", asset_name=ASSET_NAME,
        asset_url="https://example.invalid/ledgerark.tar.gz",
        asset_size=len(archive), sha256=digest,
    )
    result = selfupdate.install_release(release)

    assert result["action"] == "update"
    assert result["version"] == "V0.06"
    # 新版本目录已就位且标志文件齐全
    assert (releases / "V0.06" / "backend/app/main.py").is_file()
    assert (releases / "V0.06" / "frontend/index.html").is_file()
    # current 已切到新版本
    assert (releases / "current").resolve() == (releases / "V0.06").resolve()
    # 旧版本目录仍在原地（回滚的前提）
    assert (releases / "V0.05" / "backend/app/main.py").is_file()
    # 没有残留临时目录
    assert not list(releases.glob(".update-*"))
    # 重启记录写下了
    marker = json.loads((tmp_path / "data" / "restart-marker.json").read_text(encoding="utf-8"))
    assert marker["action"] == "update" and marker["version"] == "V0.06"


def test_download_asset_rejects_bad_sha(monkeypatch):
    """SHA256 不匹配 ⇒ `_download_asset` 必须拒绝（而不是把坏包交给解压）。"""
    from app.core import selfupdate_github

    class _FakeResponse:
        content = _payload_archive("V0.06")
        text = ""

        def raise_for_status(self):
            return None

    class _FakeClient:
        def __init__(self, *a, **kw):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def get(self, *a, **kw):
            return _FakeResponse()

    monkeypatch.setattr(selfupdate_github.httpx, "Client", _FakeClient)
    with pytest.raises(SelfUpdateError, match="校验失败"):
        selfupdate_github._download_asset("https://example.invalid/x", "0" * 64)


def test_install_aborts_without_switching_pointer_on_verify_failure(tmp_path, monkeypatch):
    """下载 / 校验失败 ⇒ 安装中止：**指针不动、不留新版本目录**（旧版本继续跑）。"""
    from app.core.selfupdate import Release

    releases = _managed_layout(tmp_path, ["V0.05"], "V0.05")
    monkeypatch.setattr(selfupdate, "_app_root", lambda: releases / "V0.05")
    monkeypatch.setattr(selfupdate, "current_version", lambda: "V0.05")
    monkeypatch.setattr(selfupdate, "_data_dir", lambda: tmp_path / "data")

    def _boom(url, sha):
        raise SelfUpdateError("更新包校验失败（sha256 不匹配：期望 000…，实际 abc…）")

    monkeypatch.setattr(selfupdate, "_download_asset", _boom)
    monkeypatch.setattr(selfupdate, "_resolve_sha256", lambda release: "0" * 64)

    release = Release(
        tag="v0.06", version="V0.06", title="", notes="", published_at="",
        asset_name=ASSET_NAME, asset_url="https://example.invalid/x",
        asset_size=1, sha256="0" * 64,
    )
    with pytest.raises(SelfUpdateError, match="校验失败"):
        selfupdate.install_release(release)

    # 指针没动，新版本目录没留下
    assert (releases / "current").resolve() == (releases / "V0.05").resolve()
    assert not (releases / "V0.06").exists()


# ---------- 托管模式下的相对路径基准（数据不能跑进版本目录） ----------


def test_relative_base_defaults_to_backend_dir(monkeypatch):
    from app.core import config

    monkeypatch.delenv("LEDGER_APP_ROOT", raising=False)
    assert config.relative_base() == config.BACKEND_DIR


def test_relative_base_follows_app_root_in_managed_mode(monkeypatch, tmp_path):
    """托管模式下 `../data/ledger.db` 必须仍落在 <app_root>/data，而不是版本目录里。

    没有这个基准，`releases/V0.06/backend/../data` = 版本目录内的空库 ——
    现有部署升级后账本「凭空消失」，且不报任何错。
    """
    from app.core import config

    monkeypatch.setenv("LEDGER_APP_ROOT", str(tmp_path))
    base = config.relative_base()
    assert base == (tmp_path / "backend").resolve()
    assert (base / "../data/ledger.db").resolve() == (tmp_path / "data" / "ledger.db").resolve()


# ---------- 本地没有旧版本时的网络回滚目标 ----------


def test_previous_release_version_picks_highest_older(monkeypatch):
    """从 GitHub 的 releases 列表里挑「比当前旧的最高已发布版本」；跳过 pre / draft。"""
    from app.core import selfupdate_github

    payload = [
        {"tag_name": "v0.07", "assets": [{"name": ASSET_NAME, "browser_download_url": "u", "size": 1}],
         "draft": False, "prerelease": False},
        {"tag_name": "v0.06", "assets": [{"name": ASSET_NAME, "browser_download_url": "u", "size": 1}],
         "draft": False, "prerelease": False},
        {"tag_name": "v0.05", "assets": [{"name": ASSET_NAME, "browser_download_url": "u", "size": 1}],
         "draft": False, "prerelease": False},
        {"tag_name": "v0.045", "assets": [{"name": ASSET_NAME, "browser_download_url": "u", "size": 1}],
         "draft": False, "prerelease": True},
    ]
    monkeypatch.setattr(selfupdate_github, "_github_get", lambda url, *, timeout: payload)
    assert selfupdate_github.previous_release_version("V0.06") == "V0.05"
    assert selfupdate_github.previous_release_version("V0.05") is None


def test_rollback_target_any_falls_back_to_network(tmp_path, monkeypatch):
    """本地只有当前版本 ⇒ 目标版本来自 GitHub 的上一发布（网络回滚）。"""
    releases = _managed_layout(tmp_path, ["V0.06"], "V0.06")
    monkeypatch.setattr(selfupdate, "_app_root", lambda: releases / "V0.06")
    monkeypatch.setattr(selfupdate, "current_version", lambda: "V0.06")
    assert selfupdate.rollback_target() is None
    monkeypatch.setattr(selfupdate, "previous_release_version", lambda current: "V0.05")
    assert selfupdate.rollback_target_any() == "V0.05"


def test_rollback_target_any_prefers_local(tmp_path, monkeypatch):
    """本地有旧版本目录 ⇒ 目标来自本地，**不去问 GitHub**。"""
    releases = _managed_layout(tmp_path, ["V0.05", "V0.06"], "V0.06")
    monkeypatch.setattr(selfupdate, "_app_root", lambda: releases / "V0.06")
    monkeypatch.setattr(selfupdate, "current_version", lambda: "V0.06")

    def _boom(current):
        raise AssertionError("本地有旧版本时不该访问 GitHub")

    monkeypatch.setattr(selfupdate, "previous_release_version", _boom)
    assert selfupdate.rollback_target_any() == "V0.05"


def test_fetch_release_by_version_matches_tag_case_insensitively(monkeypatch):
    """按版本找 Release：归一化版本 `V0.06` 要能匹配到小写 tag `v0.06`。

    GitHub 的 tag 大小写敏感 —— 直接拼 `/releases/tags/V0.06` 会 404。
    """
    from app.core import selfupdate_github

    payload = [
        {"tag_name": "v0.06", "draft": False, "prerelease": False,
         "body": "x", "name": "V0.06", "published_at": "",
         "assets": [{"name": ASSET_NAME, "browser_download_url": "https://x/a", "size": 3}]},
    ]
    monkeypatch.setattr(selfupdate_github, "_github_get", lambda url, *, timeout: payload)
    release = selfupdate_github._fetch_release_by_version("V0.06")
    assert release is not None and release.version == "V0.06"

    with pytest.raises(SelfUpdateError, match="没有找到版本"):
        selfupdate_github._fetch_release_by_version("V0.99")
