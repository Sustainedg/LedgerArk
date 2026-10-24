#!/usr/bin/env python3
"""个人 API Token 测试：生成 / 查询 / 撤销 / 鉴权 / X-Ledger-Id 账本切换。

覆盖：
1. 生成 → 返回 ``lat_`` 前缀明文 → 用明文调 ``GET /api/auth/me`` 成功；
2. ``GET /api/auth/api-token`` 返回 prefix / hasToken，并**再给出明文**（可逆密文解出，
   ``token`` == 生成时那串、``readable=true``）；
3. 重置 → 旧 token 立即失效（401），新 token 可用且新明文同样可读；
4. 撤销 → 旧 token 401；
5. ``X-Ledger-Id`` 头：用 API Token + 指定另一个有权限的账本 → 读接口返回该账本的数据；
6. ``X-Ledger-Id`` 指向无权限账本 → 403。

用法（不需要起服务）::

    cd backend && python tests/api_token_test.py
    cd backend && python tests/api_token_test.py --keep

与 ``multi_ledger_test.py`` 同一套临时库纪律：绝不碰 ``data/ledger.db``。
"""
from __future__ import annotations

import atexit
import os
import pathlib
import shutil
import sys
import tempfile
import uuid

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

# ==================================================================
# 临时实例（这一段存在的唯一理由是「别把真实账本卷进来」）
# ==================================================================
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-api-token-"))
_KEEP = "--keep" in sys.argv


def _make_config(tmp: pathlib.Path) -> pathlib.Path:
    """复制 config.yaml，只改 sqlite.path 指向临时库。"""
    out: list[str] = []
    for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
        if line.startswith("    path: ../data/ledger.db"):
            out.append(f"    path: {(tmp / 'api_token.db').as_posix()}")
        else:
            out.append(line)
    cfg = tmp / "config.yaml"
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
    return cfg


if "LEDGER_CONFIG_PATH" not in os.environ:
    os.environ["LEDGER_CONFIG_PATH"] = str(_make_config(_TMP))
    for _key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        os.environ.pop(_key, None)
    _OWNS_TMP = True
else:
    _OWNS_TMP = False
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}"
          + (f" —— {detail}" if detail and not cond else ""))


def _cleanup() -> None:
    if _OWNS_TMP and _TMP.exists() and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)
    if _OWNS_TMP:
        print(f"  临时目录：{_TMP}（{'保留（--keep）' if _KEEP else '已删除'}）")


atexit.register(_cleanup)


def test_api_token_lifecycle() -> None:
    """生成 → 查询 → 鉴权 → 重置 → 撤销。"""
    tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False

        # 注册一个测试用户
        r = c.post("/api/auth/register",
                   json={"username": f"atk{tag}", "password": "pass1234"})
        assert r.status_code in (200, 201), (r.status_code, r.text[:400])
        jwt_token = r.json()["token"]
        H = {"Authorization": f"Bearer {jwt_token}"}

        # ---------- §1 生成 API Token ----------
        r = c.post("/api/auth/api-token", headers=H)
        check("§1 生成返回 200", r.status_code == 200, f"{r.status_code} {r.text[:200]}")
        body = r.json()
        plaintext = body.get("token", "")
        check("§1 token 以 lat_ 开头", plaintext.startswith("lat_"), f"got {plaintext[:20]}")
        check("§1 返回 prefix", bool(body.get("prefix")))
        check("§1 返回 updatedAt", bool(body.get("updatedAt")))

        # ---------- §2 查询状态：可逆密文解出、明文 == 生成时那串 ----------
        r = c.get("/api/auth/api-token", headers=H)
        check("§2 查询返回 200", r.status_code == 200)
        status = r.json()
        check("§2 hasToken=True", status.get("hasToken") is True)
        check("§2 返回 prefix", bool(status.get("prefix")))
        check("§2 返回 token 字段", "token" in status, f"keys={list(status.keys())}")
        check("§2 GET 明文 == POST 生成的 token",
              status.get("token") == plaintext,
              f"got {str(status.get('token'))[:20]} want {plaintext[:20]}")
        check("§2 readable=True", status.get("readable") is True)

        # ---------- §3 用 API Token 调 me 成功 ----------
        H_api = {"Authorization": f"Bearer {plaintext}"}
        r = c.get("/api/auth/me", headers=H_api)
        check("§3 API Token 调 me 返回 200", r.status_code == 200, f"{r.status_code} {r.text[:200]}")
        check("§3 me 返回正确用户", r.json().get("username") == f"atk{tag}")

        # ---------- §4 重置 → 旧 token 失效 ----------
        r = c.post("/api/auth/api-token", headers=H)
        new_plaintext = r.json()["token"]
        check("§4 重置返回新 token", new_plaintext != plaintext)

        r = c.get("/api/auth/me", headers={"Authorization": f"Bearer {plaintext}"})
        check("§4 旧 token 失效 (401)", r.status_code == 401, f"{r.status_code}")

        r = c.get("/api/auth/me", headers={"Authorization": f"Bearer {new_plaintext}"})
        check("§4 新 token 可用 (200)", r.status_code == 200, f"{r.status_code}")

        r = c.get("/api/auth/api-token", headers=H)
        check("§4 重置后新 token 可读",
              r.json().get("token") == new_plaintext and r.json().get("readable") is True,
              f"got {str(r.json().get('token'))[:20]}")

        # ---------- §5 撤销 → token 失效 ----------
        r = c.delete("/api/auth/api-token", headers=H)
        check("§5 撤销返回 200", r.status_code == 200, f"{r.status_code}")

        r = c.get("/api/auth/api-token", headers=H)
        check("§5 撤销后 hasToken=False", r.json().get("hasToken") is False)
        check("§5 撤销后 token=null / readable=false",
              r.json().get("token") is None and r.json().get("readable") is False,
              f"got {r.json()}")

        r = c.get("/api/auth/me", headers={"Authorization": f"Bearer {new_plaintext}"})
        check("§5 撤销后 token 失效 (401)", r.status_code == 401, f"{r.status_code}")


def test_api_token_x_ledger_id() -> None:
    """X-Ledger-Id 头：切换账本 + 无权限账本 403。"""
    tag = uuid.uuid4().hex[:8]
    with TestClient(app) as c:
        c.follow_redirects = False

        # 注册用户 A
        r = c.post("/api/auth/register",
                   json={"username": f"xlh{tag}", "password": "pass1234"})
        assert r.status_code in (200, 201), (r.status_code, r.text[:400])
        token_a = r.json()["token"]
        H_a = {"Authorization": f"Bearer {token_a}"}

        # 用户 A 的账本列表
        leds_a = c.get("/api/ledgers", headers=H_a).json()["ledgers"]
        assert len(leds_a) >= 1, "用户 A 至少有一本账"
        ledger_a1 = leds_a[0]["id"]

        # 创建第二本账本
        r = c.post("/api/ledgers", headers=H_a,
                   json={"name": f"第二本-{tag}", "kind": "personal"})
        check("§X 创建第二本账本", r.status_code in (200, 201), f"{r.status_code} {r.text[:200]}")
        ledger_a2 = r.json()["ledger"]["id"]

        # 生成 API Token
        r = c.post("/api/auth/api-token", headers=H_a)
        api_token = r.json()["token"]
        H_api = {"Authorization": f"Bearer {api_token}"}

        # ---------- §X1 用 X-Ledger-Id 指定第一本账本 ----------
        r = c.get("/api/accounts", headers={**H_api, "X-Ledger-Id": ledger_a1})
        check("§X1 X-Ledger-Id 指定账本1 返回 200",
              r.status_code == 200, f"{r.status_code} {r.text[:200]}")

        # ---------- §X2 用 X-Ledger-Id 指定第二本账本 ----------
        r = c.get("/api/accounts", headers={**H_api, "X-Ledger-Id": ledger_a2})
        check("§X2 X-Ledger-Id 指定账本2 返回 200",
              r.status_code == 200, f"{r.status_code} {r.text[:200]}")

        # ---------- §X3 注册用户 B，A 用 X-Ledger-Id 访问 B 的账本 → 403 ----------
        r = c.post("/api/auth/register",
                   json={"username": f"xlb{tag}", "password": "pass1234"})
        assert r.status_code in (200, 201)
        token_b = r.json()["token"]
        H_b = {"Authorization": f"Bearer {token_b}"}
        leds_b = c.get("/api/ledgers", headers=H_b).json()["ledgers"]
        ledger_b = leds_b[0]["id"]

        r = c.get("/api/accounts", headers={**H_api, "X-Ledger-Id": ledger_b})
        check("§X3 无权限账本返回 403",
              r.status_code == 403, f"{r.status_code} {r.text[:200]}")

        # ---------- §X4 不存在的账本 id → 403 ----------
        r = c.get("/api/accounts", headers={**H_api, "X-Ledger-Id": "led_nonexistent"})
        check("§X4 不存在的账本返回 403",
              r.status_code == 403, f"{r.status_code} {r.text[:200]}")


if __name__ == "__main__":
    test_api_token_lifecycle()
    print()
    test_api_token_x_ledger_id()
    print()
    print(f"{'=' * 50}")
    print(f"通过 {len(PASS)} / 失败 {len(FAIL)}")
    if FAIL:
        print(f"失败项：{FAIL}")
        sys.exit(1)