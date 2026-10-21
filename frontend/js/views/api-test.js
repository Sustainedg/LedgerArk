/* ============================================================
 * 视图：API 测试 —— 交互式接口调试器。
 * ------------------------------------------------------------
 * 在页面上直接构造并发送 API 请求，查看响应。用于：
 *   · 测试刚生成的 API Token 能不能用；
 *   · 调试接口的入参 / 出参；
 *   · 验证 X-Ledger-Id 账本切换是否生效。
 *
 * 请求用当前登录态的 JWT 发送（与页面上其他操作同一套凭证）；
 * 也可切到「用 API Token」模式，粘贴 lat_ token 后用它发请求。
 *
 * 不进设置页 —— 它是一个**工具页**，与操作日志 / 凭证明细同级，
 * 放在左侧菜单底部「设置」之上（由 catalog.js 的 VIVES 声明决定位置）。
 * ============================================================ */
import { API } from '../core/api.js';
import { getToken } from '../core/auth.js';
import { $, escapeHtml } from '../core/dom.js';
import { toast } from '../core/notify.js';

/* 常用接口快捷按钮：点一下填入 method + path，省得手打。 */
const SHORTCUTS = [
  { label: '我的信息', method: 'GET', path: '/api/auth/me' },
  { label: '账本列表', method: 'GET', path: '/api/ledgers' },
  { label: '账户列表', method: 'GET', path: '/api/accounts' },
  { label: '流水列表', method: 'GET', path: '/api/transactions' },
  { label: '币种列表', method: 'GET', path: '/api/currencies' },
  { label: '分组列表', method: 'GET', path: '/api/groups' },
  { label: '标签列表', method: 'GET', path: '/api/tags' },
  { label: '科目树', method: 'GET', path: '/api/accounts?flat=false' },
  { label: 'Token 状态', method: 'GET', path: '/api/auth/api-token' },
  { label: '模块状态', method: 'GET', path: '/api/meta' },
];

function shortcutsHTML() {
  return SHORTCUTS.map(s =>
    `<button class="btn sm" data-sc-method="${s.method}" data-sc-path="${escapeHtml(s.path)}">${escapeHtml(s.label)}</button>`
  ).join('');
}

export async function renderApiTest(view) {
  view.innerHTML = `
    <div class="card">
      <div class="card-h">
        <h3>API 测试</h3>
        <span class="muted small">构造请求 → 发送 → 查看响应</span>
      </div>

      <div class="field">
        <label>快捷接口</label>
        <div class="row" style="gap:6px;flex-wrap:wrap">
          ${shortcutsHTML()}
        </div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>请求</label>
        <div class="row" style="gap:8px;align-items:flex-start">
          <select class="input" id="api-method" style="width:120px;flex:none">
            <option value="GET">GET</option>
            <option value="POST">POST</option>
            <option value="PUT">PUT</option>
            <option value="PATCH">PATCH</option>
            <option value="DELETE">DELETE</option>
          </select>
          <input class="input" id="api-path" type="text" placeholder="/api/auth/me" value="/api/auth/me" autocomplete="off" style="flex:1">
          <button class="btn primary" id="api-send" style="white-space:nowrap">发送</button>
        </div>
      </div>

      <div class="grid grid-2" style="margin-top:10px">
        <div class="field">
          <label>认证方式</label>
          <select class="input" id="api-auth-mode">
            <option value="jwt">登录态 JWT（当前用户）</option>
            <option value="token">API Token（粘贴 lat_ 开头的 token）</option>
            <option value="none">无认证</option>
          </select>
        </div>
        <div class="field">
          <label>X-Ledger-Id（可选，指定目标账本）</label>
          <input class="input" id="api-ledger-id" type="text" placeholder="留空 = 用当前默认账本" autocomplete="off">
        </div>
      </div>

      <div class="field" id="api-token-field" style="display:none">
        <label>API Token</label>
        <input class="input" id="api-token-input" type="text" placeholder="lat_xxxxxxxx..." autocomplete="off" style="font-family:monospace">
      </div>

      <div class="field" id="api-body-field" style="display:none">
        <label>请求体（JSON）</label>
        <textarea class="input" id="api-body" rows="6" placeholder='{"key": "value"}' style="font-family:monospace;font-size:13px"></textarea>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h">
        <h3>响应</h3>
        <span id="api-status-badge" class="muted small">尚未发送</span>
      </div>
      <div id="api-response" class="empty">点击「发送」查看响应</div>
    </div>
  `;

  /* —— 交互绑定 —— */

  const methodSel = $('#api-method');
  const pathInput = $('#api-path');
  const authModeSel = $('#api-auth-mode');
  const tokenField = $('#api-token-field');
  const tokenInput = $('#api-token-input');
  const ledgerIdInput = $('#api-ledger-id');
  const bodyField = $('#api-body-field');
  const bodyInput = $('#api-body');
  const sendBtn = $('#api-send');
  const responseEl = $('#api-response');
  const statusBadge = $('#api-status-badge');

  /* 方法切换 → 显隐请求体 */
  const updateBodyVisibility = () => {
    bodyField.style.display = methodSel.value === 'GET' ? 'none' : '';
  };
  methodSel.addEventListener('change', updateBodyVisibility);
  updateBodyVisibility();

  /* 认证方式切换 → 显隐 token 输入 */
  authModeSel.addEventListener('change', () => {
    tokenField.style.display = authModeSel.value === 'token' ? '' : 'none';
  });

  /* 快捷按钮 */
  view.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-sc-method]');
    if (!btn) return;
    methodSel.value = btn.dataset.scMethod;
    pathInput.value = btn.dataset.scPath;
    updateBodyVisibility();
  });

  /* 发送按钮 */
  sendBtn.addEventListener('click', async () => {
    const method = methodSel.value;
    const path = pathInput.value.trim();
    if (!path) { toast('请输入请求路径', 'error'); return; }

    const authMode = authModeSel.value;
    const headers = { 'Accept': 'application/json' };

    if (authMode === 'jwt') {
      const jwt = getToken();
      if (jwt) headers['Authorization'] = `Bearer ${jwt}`;
    } else if (authMode === 'token') {
      const token = tokenInput.value.trim();
      if (!token) { toast('请输入 API Token', 'error'); return; }
      headers['Authorization'] = `Bearer ${token}`;
    }

    const ledgerId = ledgerIdInput.value.trim();
    if (ledgerId) headers['X-Ledger-Id'] = ledgerId;

    let body = undefined;
    if (method !== 'GET') {
      const raw = bodyInput.value.trim();
      if (raw) {
        try { body = JSON.parse(raw); }
        catch { toast('请求体不是合法 JSON', 'error'); return; }
        headers['Content-Type'] = 'application/json';
      }
    }

    responseEl.innerHTML = '<div class="empty">发送中…</div>';
    statusBadge.textContent = '发送中…';
    statusBadge.className = 'muted small';

    const startTime = performance.now();
    let resp;
    try {
      resp = await fetch(API.BASE + path, {
        method,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch (err) {
      const elapsed = Math.round(performance.now() - startTime);
      statusBadge.textContent = `连接失败 · ${elapsed}ms`;
      statusBadge.className = 'badge warn';
      responseEl.innerHTML = `<pre class="api-resp error">${escapeHtml(err.message || String(err))}</pre>`;
      return;
    }

    const elapsed = Math.round(performance.now() - startTime);
    const text = await resp.text();
    let data;
    let formatted;
    if (text) {
      try {
        data = JSON.parse(text);
        formatted = JSON.stringify(data, null, 2);
      } catch {
        formatted = text;
      }
    } else {
      formatted = '(空响应体)';
    }

    /* 状态码着色 */
    const ok = resp.status >= 200 && resp.status < 300;
    const statusClass = ok ? 'success' : (resp.status >= 400 && resp.status < 500 ? 'warn' : 'error');
    statusBadge.textContent = `${resp.status} ${resp.statusText} · ${elapsed}ms`;
    statusBadge.className = `badge ${statusClass}`;

    /* 响应头（只展示几个关键的） */
    const interestingHeaders = ['content-type', 'x-ledger-id', 'content-length'];
    const headerLines = [];
    for (const [k, v] of resp.headers.entries()) {
      if (interestingHeaders.includes(k.toLowerCase())) {
        headerLines.push(`${k}: ${v}`);
      }
    }

    responseEl.innerHTML = `
      ${headerLines.length ? `<div class="muted small" style="margin-bottom:8px">${escapeHtml(headerLines.join(' · '))}</div>` : ''}
      <pre class="api-resp ${ok ? '' : 'error'}">${escapeHtml(formatted)}</pre>
    `;
  });
}