"""月末结账前端静态验收：入口、守卫、API 转发、无业务计算。

这类断言不替代人工浏览器验收，但能机械证明：菜单按账本类型收敛、个人路由在取数前
退回总览、页面只消费后端金额 / 权限 / 阻塞字段。
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
JS = ROOT / "frontend" / "js"


def _read(rel: str) -> str:
    return (JS / rel).read_text(encoding="utf-8")


def test_catalog_import_permission_matrix():
    script = r"""
(async () => {
  const m = await import(process.argv[1]);
  console.log(JSON.stringify({
    enterprise: m.viewAllowedForLedgerKind('closings', 'enterprise'),
    team: m.viewAllowedForLedgerKind('closings', 'team'),
    personal: m.viewAllowedForLedgerKind('closings', 'personal'),
    unknown: m.viewAllowedForLedgerKind('closings', ''),
  }));
})();
"""
    path = (JS / "core" / "catalog.js").as_uri()
    out = subprocess.check_output(["node", "-e", script, path], text=True)
    got = json.loads(out.strip().splitlines()[-1])
    assert got == {"enterprise": True, "team": True, "personal": False, "unknown": False}


def test_menu_declaration_and_registry_guard():
    catalog = _read("core/catalog.js")
    line = next(line for line in catalog.splitlines() if "v: 'closings'" in line)
    assert "module:" not in line and "月末结账" in line
    assert "ENTERPRISE_ONLY_VIEWS" in catalog and "'closings'" in catalog.split("ENTERPRISE_ONLY_VIEWS", 1)[1].split(";", 1)[0]
    allow = catalog.split("ENTERPRISE_ALLOWED_VIEWS", 1)[1].split("]);", 1)[0]
    assert "'closings'" in allow

    registry = _read("registry.js")
    assert "loadClosings = lazy('./views/closings.js')" in registry
    block = registry.split("  closings: {", 1)[1].split("  invoices: {", 1)[0]
    assert "kind === 'enterprise' || ledger.kind === 'team'" in block
    assert "fallback: 'dashboard'" in block
    assert "renderClosings" in block


def test_api_forwarders_and_no_frontend_calculations():
    api = _read("core/api.js")
    for needle in (
        "closings: () => get('/api/closings')",
        "closingPreview: (period) => get('/api/closings/preview', { period })",
        "closePeriod: (body) => post('/api/closings', body)",
        "reopenPeriod: (period) => del(`/api/closings/${encodeURIComponent(period)}`)",
        "if (data && data.code) err.code = data.code;",
    ):
        assert needle in api

    view = _read("views/closings.js")
    for needle in ("API.closings()", "API.closingPreview", "API.closePeriod", "API.reopenPeriod"):
        assert needle in view
    assert "preview.previewToken" in view and "period: preview.period" in view
    assert "preview_stale" in view and "earlier_period_open" in view
    assert "permissions?.canClose" in view
    assert "Math." not in view and ".reduce(" not in view
    for field in ("income", "expense", "carryNet", "closingNetWorth"):
        assert not re.search(rf"\b{field}\s*[-+*/]", view), f"前端不得自行计算 {field}"


def test_javascript_syntax():
    for rel in ("core/catalog.js", "core/api.js", "registry.js", "views/closings.js"):
        subprocess.run(["node", "--check", str(JS / rel)], check=True,
                       capture_output=True, text=True)
