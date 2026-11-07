#!/usr/bin/env python3
"""系统架构只读页回归（T6）：服务端清单 / 读取 / 渲染 / API / 鉴权 / 同源。

覆盖 AC-3 / AC-4 / AC-5 / AC-6 / AC-8，并直接命中 ``/api/meta/architecture``：
既有 ``auth_guard_test.py`` 把整个 ``/api/meta`` 前缀列为免检，**不能**证明新增
端点已鉴权 —— 本文件用匿名 / 普通用户 / 管理员 / 禁用用户四种身份实测。
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

from _harness import bootstrap_temp_db, ensure_backend_on_path

#: 必须在 import app.* 之前备好临时库（settings 是 import 时快照）。
_TMPDB = bootstrap_temp_db(prefix="ledger-arch-", db_name="arch.db")
ensure_backend_on_path()

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.db.engine import db  # noqa: E402
from app.db.models import User  # noqa: E402
from app.main import app  # noqa: E402
from app.services import architecture_docs as docs  # noqa: E402
from app.services import architecture_render as render  # noqa: E402

FILES = {
    "overview": ("前后端架构图.html", "html"),
    "frontend": ("前端架构.md", "markdown"),
    "backend": ("后端架构.md", "markdown"),
    "modules": ("模块化架构.md", "markdown"),
    "checklist": ("新增模块清单.md", "markdown"),
}


def _write_docs(root: Path, *, marker: str = "第一版") -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "前后端架构图.html").write_text(
        "<!doctype html><html><head><title>架构图</title><style>body{color:#111}</style></head>"
        f"<body><h1 id=\"top\">{marker}架构图</h1><a href=\"#top\">回顶部</a>"
        "<script>alert('x')</script></body></html>",
        encoding="utf-8",
    )
    for doc_id, (filename, _kind) in FILES.items():
        if doc_id == "overview":
            continue
        (root / filename).write_text(
            f"# {doc_id} 架构 {marker}\n\n## 小节一\n\n内容 {marker}。\n\n"
            "[外链](https://example.com) [仓库](../../backend/app/main.py)\n",
            encoding="utf-8",
        )


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def users(client):
    """第一个注册用户改为管理员；第二个保持普通用户。"""
    suffix = uuid.uuid4().hex[:8]
    admin_name = f"arch_admin_{suffix}"
    user_name = f"arch_user_{suffix}"
    admin = client.post("/api/auth/register", json={
        "username": admin_name, "password": "pass1234", "displayName": "架构管理员",
    }).json()
    normal = client.post("/api/auth/register", json={
        "username": user_name, "password": "pass1234", "displayName": "架构用户",
    }).json()
    with db.session() as session:
        u = session.get(User, admin["user"]["id"])
        assert u is not None
        u.is_admin = True
        session.commit()
    return {
        "admin": admin["token"], "admin_id": admin["user"]["id"],
        "normal": normal["token"], "normal_id": normal["user"]["id"],
    }


@pytest.fixture()
def docs_root(tmp_path, monkeypatch):
    root = tmp_path / "docs-架构"
    _write_docs(root)
    monkeypatch.setattr(Settings, "architecture_docs_dir", property(lambda self: root))
    return root


# ------------------------------------------------------------------
# 服务层：清单 / 路径 / 状态
# ------------------------------------------------------------------
def test_service_manifest_order_and_unknown_id(tmp_path):
    """AC-3：清单固定 5 项、顺序固定；未知 id 查不到（不是拼路径）。"""
    root = tmp_path / "docs"
    _write_docs(root)
    items = docs.list_documents(root)
    assert [d.id for d in items] == ["overview", "frontend", "backend", "modules", "checklist"]
    assert [d.kind for d in items] == ["html", "markdown", "markdown", "markdown", "markdown"]
    assert docs.get_spec("nope") is None
    assert docs.get_spec("../backend/app/main.py") is None
    assert docs.get_spec("overview").filename == "前后端架构图.html"


def test_service_missing_and_too_large_and_bad_utf8(tmp_path):
    """AC-5：缺失 / 超限 / 非 UTF-8 逐份降级，不抛到整页。"""
    root = tmp_path / "docs"
    _write_docs(root)
    (root / "前端架构.md").unlink()
    (root / "后端架构.md").write_bytes(b"\xff\xfe\x00")
    (root / "模块化架构.md").write_bytes(b"x" * (docs.MAX_DOCUMENT_BYTES + 1))

    by_id = {d.id: d for d in docs.list_documents(root)}
    assert by_id["frontend"].status == "missing"
    assert by_id["backend"].status == "available"      # 编码问题在读取时才发现
    assert by_id["modules"].status == "too_large"
    assert by_id["overview"].status == "available"
    assert len(by_id) == 5

    spec_bad_utf8 = docs.get_spec("backend")
    read = docs.read_document(root, spec_bad_utf8)
    assert read.status == "unavailable" and read.source is None
    read_missing = docs.read_document(root, docs.get_spec("frontend"))
    assert read_missing.status == "missing" and read_missing.message == "该文档暂不可用"


def test_service_rejects_symlink_escape_and_non_regular(tmp_path):
    """AC-8：符号链接逃逸 / 目录 / 带分隔符的 spec 一律 unavailable。"""
    root = tmp_path / "docs"
    _write_docs(root)
    outside = tmp_path / "secret.md"
    outside.write_text("secret", encoding="utf-8")
    (root / "前端架构.md").unlink()
    (root / "前端架构.md").symlink_to(outside)
    assert docs.read_document(root, docs.get_spec("frontend")).status == "unavailable"

    (root / "后端架构.md").unlink()
    (root / "后端架构.md").mkdir()
    assert docs.read_document(root, docs.get_spec("backend")).status == "unavailable"

    evil = docs.ArchitectureDocumentSpec("evil", "../secret.md", "越界", "markdown")
    assert docs.read_document(root, evil).status == "unavailable"


# ------------------------------------------------------------------
# 渲染层：XSS / 链接降级 / 目录 / CSP
# ------------------------------------------------------------------
def test_render_markdown_xss_and_link_rules():
    """AC-3 / AC-8：恶意 HTML 全清；外链保留；仓库相对链接降级为文本。"""
    source = (
        "# 标题\n\n## 小节\n\n"
        "<script>alert(1)</script><img src=x onerror=alert(2)>\n\n"
        "[外链](https://example.com) [仓库](../../backend/app/main.py) "
        "[js](javascript:alert(1))\n\n"
        "![图](../a.png)\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    )
    out = render.render_document("markdown", source, "backend")
    low = out.html.lower()
    # 原始 HTML 被转义为文本是允许的；危险的是「真的成为标签 / 属性 / 协议」。
    assert "<script>" not in low and "<img" not in low
    assert 'href="javascript:' not in low and "<iframe" not in low
    assert 'href="https://example.com"' in out.html
    assert 'target="_blank"' in out.html and 'rel="noopener noreferrer"' in out.html
    assert "md-link-disabled" in out.html
    assert "md-image-disabled" in out.html
    assert "<table>" in out.html
    anchors = [i.anchor for i in out.outline]
    assert anchors == ["arch-backend-1", "arch-backend-2"]
    assert len(set(anchors)) == len(anchors)
    assert out.html.count('id="arch-backend-1"') == 1


def test_render_diagram_csp_and_isolation():
    """AC-7 / AC-8：完整文档、CSP 注入、脚本与外部 CSS 资源被清。"""
    source = (
        "<html><head><title>T</title><style>body{color:red}"
        "@import url(http://evil/x.css); div{background:url(http://evil/a.png)}</style></head>"
        "<body><h1>图</h1><a href=\"#top\">ok</a><a href=\"https://evil\">out</a>"
        "<script>x</script><iframe srcdoc=\"x\"></iframe></body></html>"
    )
    out = render.render_document("html", source, "overview").html
    low = out.lower()
    assert low.startswith("<!doctype html>")
    assert "content-security-policy" in low and "script-src" in low
    assert "<script" not in low and "<iframe" not in low
    assert "@import" not in low and "http://evil/a.png" not in low
    assert 'href="#top"' in low and 'href="https://evil"' not in low


def test_render_diagram_removes_top_level_navigation_meta():
    """B2：源文档的 meta 一律清掉，只留服务端注入的 CSP / charset。"""
    source = (
        "<html><head>"
        "<meta http-equiv=\"refresh\" content=\"0;url=https://evil.example/\">"
        "<meta name=\"referrer\" content=\"unsafe-url\">"
        "</head><body><h1>图</h1></body></html>"
    )
    out = render.render_document("html", source, "overview").html
    low = out.lower()
    assert "http-equiv=\"refresh\"" not in low and "evil.example" not in low
    assert "name=\"referrer\"" not in low
    assert low.count("<meta") == 2  # 服务端自己的 charset + CSP


def test_render_diagram_css_escapes_are_dropped():
    """B3：CSS 反斜杠转义可绕过 url() 正则，含转义的 style 整段降级。"""
    source = (
        "<html><head><style>div{background:u\\72l(http://evil.example/x)}</style></head>"
        "<body><h1>图</h1>"
        "<div style=\"background:u\\72l(http://evil.example/y)\">块</div>"
        "<div style=\"background:url('http://evil.example/z')\">引号</div>"
        "<div style=\"background:url(data:image/png;base64,AAAA)\">图</div>"
        "<div style=\"background:url(data:text/html,<script>alert(1)</script>)\">坏图</div>"
        "</body></html>"
    )
    out = render.render_document("html", source, "overview").html
    assert "u\\72l" not in out
    assert "evil.example" not in out
    assert "data:text/html" not in out
    assert "data:image/png;base64,AAAA" in out


@pytest.mark.parametrize("source", [
    "<html><head><title>只有标题</title></head><body></body></html>",
    "<html><head><style>body{color:red}</style></head><body> </body></html>",
])
def test_render_diagram_without_visible_body_text_is_unavailable(source):
    """B4：清理 head/title/style 后没有正文 → RenderError，不生成空白 iframe。"""
    with pytest.raises(render.RenderError):
        render.render_document("html", source, "overview")


# ------------------------------------------------------------------
# API：鉴权 / no-store / 契约 / 同源 / 降级
# ------------------------------------------------------------------
def test_api_auth_contract_and_no_store(client, users, docs_root):
    """AC-4 / AC-6 / AC-8：匿名 401、普通 / 管理员 200、no-store、固定五项。"""
    assert client.get("/api/meta/architecture").status_code == 401

    for role in ("normal", "admin"):
        r = client.get("/api/meta/architecture", headers={"Authorization": f"Bearer {users[role]}"})
        assert r.status_code == 200, r.text
        assert r.headers.get("cache-control") == "no-store"
        body = r.json()
        assert body["schemaVersion"] == 1
        assert [d["id"] for d in body["documents"]] == list(FILES)
        assert all(d["status"] == "available" for d in body["documents"])

    r = client.get("/api/meta/architecture/backend", headers={"Authorization": f"Bearer {users['normal']}"})
    assert r.status_code == 200 and r.headers.get("cache-control") == "no-store"
    detail = r.json()
    assert detail["status"] == "available" and detail["outline"]
    assert "第一版" in detail["html"]

    unknown = client.get("/api/meta/architecture/nope", headers={"Authorization": f"Bearer {users['normal']}"})
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == "architecture_doc_not_found"


def test_api_disabled_user_is_401(client, users, docs_root):
    """AC-8：禁用用户即使持旧令牌也必须 401（直接命中新端点）。"""
    h_admin = {"Authorization": f"Bearer {users['admin']}"}
    h_user = {"Authorization": f"Bearer {users['normal']}"}
    try:
        r = client.patch(f"/api/users/{users['normal_id']}/status", json={"isActive": False}, headers=h_admin)
        assert r.status_code == 200, r.text
        assert client.get("/api/meta/architecture", headers=h_user).status_code == 401
    finally:
        client.patch(f"/api/users/{users['normal_id']}/status", json={"isActive": True}, headers=h_admin)
    assert client.get("/api/meta/architecture", headers=h_user).status_code == 200


def test_api_missing_degrades_only_that_document(client, users, docs_root):
    """AC-5：删一份后清单仍 5 项，该份 missing，其余 available。"""
    h = {"Authorization": f"Bearer {users['normal']}"}
    (docs_root / "后端架构.md").unlink()
    body = client.get("/api/meta/architecture", headers=h).json()
    by_id = {d["id"]: d for d in body["documents"]}
    assert len(by_id) == 5
    assert by_id["backend"]["status"] == "missing"
    assert by_id["frontend"]["status"] == "available"
    detail = client.get("/api/meta/architecture/backend", headers=h).json()
    assert detail["status"] == "missing" and detail["html"] is None and detail["outline"] == []


def test_api_same_source_refresh(client, users, docs_root):
    """AC-4：不改文件读到旧标记，改文件后同端点立刻返回新标记。"""
    h = {"Authorization": f"Bearer {users['normal']}"}
    first = client.get("/api/meta/architecture/frontend", headers=h).json()
    assert "第一版" in first["html"] and "第二版" not in first["html"]
    _write_docs(docs_root, marker="第二版")
    second = client.get("/api/meta/architecture/frontend", headers=h).json()
    assert "第二版" in second["html"] and "第一版" not in second["html"]


def test_openapi_only_two_gets_and_path_is_id_only():
    """AC-6：只新增两个 GET；路径参数名是 id 语义，不接受文件路径。"""
    paths = app.openapi()["paths"]
    assert set(paths["/api/meta/architecture"]) == {"get"}
    detail = paths["/api/meta/architecture/{docId}"]
    assert set(detail) == {"get"}
    params = detail["get"].get("parameters", [])
    assert [p["name"] for p in params] == ["docId"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
