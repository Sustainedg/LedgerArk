"""月末结账前端静态验收：入口、守卫、API 转发、无业务计算。

这类断言不替代人工浏览器验收，但能机械证明：菜单按账本类型收敛、个人路由在取数前
退回总览、页面只消费后端金额 / 权限 / 阻塞字段。
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import tempfile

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
    # `preview_stale` 必须「刷新列表 → 自动重新拉预览并重新弹确认」，不能只刷列表。
    assert re.search(r"renderClosings\(view\);\s*\n\s*if \(retryOnStale\) await openPreview\(view, period, false\);", view), \
        "preview_stale 分支必须重新拉预览（renderClosings 后 openPreview(..., false)）"
    assert "permissions?.canClose" in view
    assert "Math." not in view and ".reduce(" not in view
    for field in ("income", "expense", "carryNet", "closingNetWorth"):
        assert not re.search(rf"\b{field}\s*[-+*/]", view), f"前端不得自行计算 {field}"


def test_javascript_syntax():
    for rel in ("core/catalog.js", "core/api.js", "registry.js", "views/closings.js"):
        subprocess.run(["node", "--check", str(JS / rel)], check=True,
                       capture_output=True, text=True)

# ============================================================
# 行为断言：`preview_stale` 必须自动重新拉预览（coding-standards §12.8 / 架构 §13.13.3）
# ------------------------------------------------------------
# 静态 `"preview_stale" in view` 只证明字符串存在，拦不住「只刷列表、不重拉预览」的偏差
# （QA 打回 B1 就是被这条弱断言放过的）。这里用 node 真跑 `views/closings.js`：
# 注入最小 DOM + fetch，断言「结账确认吃 409 preview_stale ⇒ 重新 GET /preview 并重弹确认」。
# ============================================================
_PROBE = r"""
import { pathToFileURL } from 'node:url';
const VIEW_URL = process.argv[2];
const JS = process.argv[3];

globalThis.window = { LEDGER_API_BASE: '' };
globalThis.location = { href: 'http://ledger.test/' };
globalThis.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };

function makeEl(seed) {
  const el = {
    children: [], style: {}, dataset: {}, value: '',
    className: '', _html: seed === undefined ? '' : String(seed),
    _listeners: {}, _cache: {},
    appendChild(c) { this.children.push(c); return c; },
    remove() {},
    addEventListener(type, fn) { (this._listeners[type] ||= []).push(fn); },
    click() { return Promise.all((this._listeners.click || []).map(fn => fn({}))); },
    querySelector(sel) {
      if (!(sel in this._cache)) this._cache[sel] = makeEl('');
      return this._cache[sel];
    },
    querySelectorAll() { return []; },
    get innerHTML() { return this._html; },
    set innerHTML(v) { this._html = String(v); this.children = []; },
  };
  return el;
}

const modalRoot = makeEl('');
const toastRoot = makeEl('');
const viewStub = makeEl('<div id="closing-preview"></div>');
const views = { '#modal-root': modalRoot, '#toast': toastRoot };
globalThis.document = {
  querySelector: sel => views[sel] || null,
  createElement: () => makeEl(''),
  addEventListener: () => {},
};

const seq = [];
let previewCalls = 0;
globalThis.fetch = async (url, init) => {
  const u = String(url);
  const method = (init && init.method) || 'GET';
  seq.push(method + ' ' + u);
  const json = (obj, status = 200) => ({ ok: status < 400, status, text: async () => JSON.stringify(obj) });
  if (u.includes('/api/closings/preview')) {
    previewCalls += 1;
    return json({ period: '2026-08', closable: true, income: 100, expense: 40,
                  carryNet: 60, closingNetWorth: 1000, previewToken: 'tok' + previewCalls, sweptPeriods: [] });
  }
  if (u.endsWith('/api/closings') && method === 'GET') {
    return json({ summary: {}, items: [], permissions: { canClose: true }, selectableRange: {} });
  }
  if (u.endsWith('/api/closings') && method === 'POST') {
    return json({ detail: '账务数据已变化，请重新预览', code: 'preview_stale' }, 409);
  }
  return json({}, 404);
};

const store = await import(pathToFileURL(JS + '/core/store.js').href);
store.setDB({ settings: { baseCurrency: 'CNY' }, currencies: [{ code: 'CNY', symbol: '$', rate: 1, name: 'CNY' }] });

const view = await import(VIEW_URL);

await view.openPreview(viewStub, '2026-08');
const firstConfirm = modalRoot.querySelector('.modal-bg').querySelector('#closing-confirm');
if (!(firstConfirm._listeners.click || []).length) { console.log('FAIL: confirm listener not mounted'); process.exit(2); }

await firstConfirm.click();
for (let i = 0; i < 50; i++) await Promise.resolve();

const previewGets = seq.filter(x => x === 'GET /api/closings/preview?period=2026-08').length;
const posts = seq.filter(x => x === 'POST /api/closings').length;
const secondConfirm = modalRoot.querySelector('.modal-bg').querySelector('#closing-confirm');
console.log(JSON.stringify({
  seq, previewGets, posts,
  remounted: (secondConfirm._listeners.click || []).length > 0,
  listRefreshed: seq.some(x => x === 'GET /api/closings'),
}));
"""


def test_preview_stale_refetches_preview_behavior(tmp_path):
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as fh:
        fh.write(_PROBE)
        probe = fh.name
    try:
        out = subprocess.check_output(
            ["node", probe, (JS / "views" / "closings.js").as_uri(), str(JS)],
            text=True, timeout=60,
        )
    finally:
        pathlib.Path(probe).unlink(missing_ok=True)
    got = json.loads(out.strip().splitlines()[-1])
    # 结账确认吃 409 preview_stale ⇒ 刷新列表 + 重新 GET /preview + 重新弹确认（新令牌）
    assert got["previewGets"] == 2, got
    assert got["posts"] == 1, got
    assert got["listRefreshed"] is True, got
    assert got["remounted"] is True, got
    assert got["seq"][-1] == "GET /api/closings/preview?period=2026-08", got
