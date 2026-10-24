/* ============================================================
 * 设置 · 用户（修改自己的资料 + 管理员管理其他用户）
 * ------------------------------------------------------------
 * 「用户资料」与「用户管理」原是两个设置标签，2026-10-14 合并成这一个 ——
 * 它们讲的是同一件事（「我是谁」与「这个实例上还有谁」），分两页只会让人
 * 为了改显示名点开一页、为了看成员再点开另一页。
 * 下半块由 `users.js::mountUsersSection` 渲染，**非管理员时它是空的**
 * （判据在那边，这里不重复判）。
 * ============================================================ */
import { API } from '../../core/api.js';
import { setAuth, getToken } from '../../core/auth.js';
import { $, escapeHtml } from '../../core/dom.js';
import { closeModal, openModal } from '../../core/modal.js';
import { toast, handleError } from '../../core/notify.js';
import { mountUsersSection } from './users.js';

let _userData = null;

/* API Token 的明文只在**内存**里活到下一次重画：既不写 localStorage，也不写进
   DOM 属性（只有用户点眼睛图标时才把明文放进那个只读元素的文本里）。 */
let _apiTokenPlain = null;
let _apiTokenMaskText = '';

/* 眼睛 / 划线眼睛与剪贴板三枚图标（与 core/auth-view.js 的密码显隐同一套内联 SVG
   语言，viewBox 24 与 CSS 显隐约定都照抄）。显隐按钮内部**同时**放两枚 SVG，
   由 CSS 按 .shown 类决定显示哪一枚 —— 不用 JS 去换图标字符串。 */
const ICON_EYE = `<svg class="ico-eye" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>`;
const ICON_EYE_OFF = `<svg class="ico-eye-off" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>`;
const ICON_COPY = `<svg class="ico-copy" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/></svg>`;

/* 旧 Token（hasToken 但明文没留存）时两个图标仍要渲染，只是置灰 + 点击给一句
   解释 —— 用户找不到按钮就是因为原实现把控件整个藏了。 */
const OLD_TOKEN_TIP = '旧 Token 未留存明文，点「重置」后可查看';
const OLD_TOKEN_TOAST = '旧 Token 未留存明文，请点「重置」生成一个可查看的 Token';

async function loadUser() {
  try {
    _userData = await API.me();
    return _userData;
  } catch (err) {
    handleError(err);
    return null;
  }
}

function avatarHTML(user) {
  return user.avatarUrl
    ? `<div class="avatar" id="avatar-wrap"><img src="${escapeHtml(user.avatarUrl)}" alt="头像"></div>`
    : `<div class="avatar block" id="avatar-wrap">${escapeHtml(user.username.charAt(0).toUpperCase())}</div>`;
}

export async function mountSetProfile(body) {
  body.innerHTML = '<div class="empty">加载中…</div>';
  const user = await loadUser();
  if (!user) { body.innerHTML = '<div class="empty">加载失败</div>'; return; }

  body.innerHTML = `
    <div class="card">
      <div class="card-h"><h3>我的资料</h3><span class="muted small">用户名、密码与头像</span></div>

      <div class="field">
        <label>头像</label>
        <div class="row" style="align-items:center;gap:14px">
          ${avatarHTML(user)}
          <div class="col" style="gap:6px">
            <input type="file" id="avatar-file" accept="image/png,image/jpeg,image/webp" style="display:none">
            <button class="btn sm" data-act="avatar-pick">选择图片</button>
            <span class="muted small">PNG / JPEG / WebP，≤ 2MB</span>
          </div>
        </div>
      </div>

      <div class="sep"></div>

      <div class="grid grid-2">
        <div class="field">
          <label>用户名</label>
          <input class="input" id="profile-username" type="text" value="${escapeHtml(user.username)}" autocomplete="off">
        </div>
        <div class="field">
          <label>显示名称</label>
          <input class="input" id="profile-displayname" type="text" value="${escapeHtml(user.displayName || '')}" autocomplete="off">
        </div>
      </div>
      <div class="muted small" style="margin-top:6px">用户名限 2-64 位，仅字母、数字、下划线、连字符。</div>
      <div class="row" style="margin-top:12px">
        <button class="btn primary" data-act="profile-save-info">保存资料</button>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>修改密码</label>
        <div class="row" style="gap:8px">
          <input class="input" type="password" id="profile-new-password" placeholder="新密码（至少6位）" autocomplete="new-password">
          <button class="btn" style="white-space:nowrap" data-act="profile-save-password">更新密码</button>
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>API Token</h3><span class="muted small">用于脚本 / 外部集成调用接口</span></div>
      <div id="api-token-section"><div class="empty">加载中…</div></div>
    </div>

    <div id="users-section" style="margin-top:14px"></div>
  `;

  body.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;

    if (btn.dataset.act === 'avatar-pick') {
      $('#avatar-file').click();
    } else if (btn.dataset.act === 'profile-save-info') {
      await saveInfo();
    } else if (btn.dataset.act === 'profile-save-password') {
      await savePassword();
    } else if (btn.dataset.act === 'api-token-generate') {
      await generateApiToken();
    } else if (btn.dataset.act === 'api-token-revoke') {
      await revokeApiToken();
    } else if (btn.dataset.act === 'api-token-toggle') {
      toggleApiToken(btn);
    } else if (btn.dataset.act === 'api-token-copy') {
      await copyApiToken();
    }
  });

  $('#avatar-file').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) { toast('头像文件不可超过 2MB', 'error'); return; }
    try {
      const data = await API.uploadAvatar(file);
      const wrap = $('#avatar-wrap');
      if (wrap) {
        wrap.classList.remove('block');
        wrap.innerHTML = `<img src="${escapeHtml(data.avatarUrl)}" alt="头像">`;
      }
      toast('头像已更新');
      const updatedUser = await API.me();
      setAuth(getToken(), updatedUser);
    } catch (err) { handleError(err); }
  });

  /* API Token 区块 */
  renderApiTokenSection();

  /* 下半块：用户管理（仅管理员）。非管理员进来时那个容器保持为空。 */
  mountUsersSection($('#users-section', body));
}

/* 复制到剪贴板。优先用异步 Clipboard API，失败退回 execCommand。
 *
 *  为什么两个都要：Clipboard API **只在安全上下文**（https / localhost）可用，
 *  而这个项目大量部署在局域网 http 上（自建服务）。那种环境下
 *  navigator.clipboard 直接是 undefined —— 只用它，「复制」按钮
 *  在那类部署里会**永远失败**，还只弹一句「复制失败」。
 *  （execCommand 已被标记废弃，但它仍是 http 页面下唯一能用的路子。
 *  与 views/mcp.js::copyText 同一套兜底，别让两处各漂各的。） */
async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* 落到下面的兜底 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    /* 必须留在文档里才能选中复制，所以挪到视口外而不是 display:none。 */
    ta.style.position = 'fixed';
    ta.style.top = '-1000px';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch { return false; }
}

/** 眼睛图标显隐：只在内存变量与那个只读元素的**文本**之间切换，
 *  不把明文写进任何属性 / 隐藏字段（属性会被整页快照、扩展、截图一类东西带走）。
 *  状态用 aria-pressed + title/aria-label 表达；图标显隐交给 CSS 的 .shown 类。 */
function toggleApiToken(btn) {
  const el = $('#api-token-value');
  if (!el) return;
  /* 旧 Token（明文没留存）：不静默，点一下如实说明为什么要先重置。 */
  if (_apiTokenPlain == null) {
    toast(OLD_TOKEN_TOAST, 'error');
    return;
  }
  const shown = btn.getAttribute('aria-pressed') === 'true';
  if (shown) {
    el.textContent = _apiTokenMaskText;
    btn.classList.remove('shown');
    btn.setAttribute('aria-pressed', 'false');
    btn.title = '显示 Token';
    btn.setAttribute('aria-label', '显示 Token');
  } else {
    el.textContent = _apiTokenPlain;
    btn.classList.add('shown');
    btn.setAttribute('aria-pressed', 'true');
    btn.title = '隐藏 Token';
    btn.setAttribute('aria-label', '隐藏 Token');
  }
}

/** 复制当前 token 的**完整明文**。明文读不到时如实拒绝（不复制掩码冒充）。 */
async function copyApiToken() {
  if (_apiTokenPlain == null) {
    toast(OLD_TOKEN_TOAST, 'error');
    return;
  }
  const ok = await copyText(_apiTokenPlain);
  toast(ok ? '已复制到剪贴板' : '复制失败，请点眼睛图标后手动选择复制', ok ? 'info' : 'error');
}

async function renderApiTokenSection() {
  const section = $('#api-token-section');
  if (!section) return;
  let status;
  try {
    status = await API.apiTokenStatus();
  } catch (err) {
    handleError(err);
    return;
  }
  if (status.hasToken) {
    const updated = status.updatedAt ? new Date(status.updatedAt).toLocaleString('zh-CN') : '';
    /* 明文只落在内存里；页面默认渲染**掩码**（前缀 + 省略号）。
       后端在 token 生成于加密功能上线之前时返回 token=null / readable=false ——
       那时**绝不**编一个假值出来，而是如实提示「重置后才能查看」。 */
    const readable = status.readable === true && typeof status.token === 'string' && status.token !== '';
    _apiTokenPlain = readable ? status.token : null;
    _apiTokenMaskText = `${status.prefix || 'lat_'}…`;
    /* 旧 Token 也渲染显隐 / 复制两枚图标，只是加 is-dim 置灰并且 title 说明原因。
       两者都记着「明文没留存」，区别只在可读时 title 是动作、不可读时是解释。 */
    const iconCls = readable ? 'btn sm icon' : 'btn sm icon is-dim';
    const toggleTitle = readable ? '显示 Token' : OLD_TOKEN_TIP;
    const copyTitle = readable ? '复制 Token' : OLD_TOKEN_TIP;
    section.innerHTML = `
      <div class="field">
        <label>当前 Token</label>
        <div class="row" style="align-items:center;gap:8px">
          <code class="input" id="api-token-value"
                style="font-family:monospace;flex:1;overflow:hidden;text-overflow:ellipsis">${escapeHtml(_apiTokenMaskText)}</code>
          <button class="${iconCls} token-ico" data-act="api-token-toggle"
                  aria-pressed="false" aria-label="${toggleTitle}" title="${toggleTitle}">${ICON_EYE}${ICON_EYE_OFF}</button>
          <button class="${iconCls}" data-act="api-token-copy"
                  aria-label="${copyTitle}" title="${copyTitle}">${ICON_COPY}</button>
          <button class="btn sm" data-act="api-token-generate">重置</button>
          <button class="btn sm danger" data-act="api-token-revoke">撤销</button>
        </div>
        ${readable
          ? `<div class="muted small" style="margin-top:6px">默认掩码显示（前缀仅用于识别）；点<strong>眼睛图标</strong>查看完整 token，点<strong>复制图标</strong>把完整明文放进剪贴板。${updated ? `最后更新：${escapeHtml(updated)}` : ''}</div>`
          : `<div class="muted small" style="margin-top:6px">⚠️ 这个 Token 生成于加密存储上线之前，明文没有留存，页面读不出来 —— 两枚图标已置灰，点它会再提示一次：请点「重置」生成一个可查看 / 可复制的新 Token。前缀仅用于识别，不改动它仍可继续使用。${updated ? `最后更新：${escapeHtml(updated)}` : ''}</div>`}
      </div>
      <div class="muted small" style="margin-top:8px">
        用法：在请求头中携带 <code>Authorization: Bearer &lt;token&gt;</code>，
        可选 <code>X-Ledger-Id: &lt;账本ID&gt;</code> 指定目标账本。
      </div>
    `;
  } else {
    _apiTokenPlain = null;
    _apiTokenMaskText = '';
    section.innerHTML = `
      <div class="field">
        <label>未设置</label>
        <div class="row" style="gap:8px">
          <button class="btn primary" data-act="api-token-generate">生成 Token</button>
        </div>
        <div class="muted small" style="margin-top:6px">生成后可用于脚本 / 外部集成通过 API 访问你的账本数据。</div>
      </div>
    `;
  }
}

async function generateApiToken() {
  try {
    const data = await API.apiTokenCreate();
    /* 先刷新状态区，再弹窗展示明文 */
    await renderApiTokenSection();
    openModal({
      title: 'API Token 已生成',
      body: `
        <div class="col" style="gap:12px">
          <div class="card" style="background:var(--bg-2);padding:10px 14px;border:1px solid var(--warn)">
            <p style="margin:0;color:var(--warn)"><strong>⚠️ Token 等同于密码。关闭后仍可在本页点眼睛图标 / 复制图标查看完整明文，但请勿把它贴到会被他人看到的地方。</strong></p>
          </div>
          <div class="field">
            <label>完整 Token</label>
            <textarea class="input" id="api-token-plaintext" readonly rows="3" style="font-family:monospace;font-size:13px;word-break:break-all">${escapeHtml(data.token)}</textarea>
          </div>
          <div class="muted small">
            用法示例：<br>
            <code>curl -H "Authorization: Bearer ${escapeHtml(data.token)}" http://your-host/api/auth/me</code>
          </div>
        </div>
      `,
      footer: `
        <span style="flex:1"></span>
        <button class="btn" data-close>关闭</button>
        <button class="btn primary" data-act="api-token-copy">复制 Token</button>
      `,
      onMount: (bg) => {
        bg.addEventListener('click', async (e) => {
          if (!e.target.closest('[data-act="api-token-copy"]')) return;
          const val = $('#api-token-plaintext')?.value;
          if (!val) return;
          const ok = await copyText(val);
          toast(ok ? '已复制到剪贴板' : '复制失败，请点「显示」后手动选择复制', ok ? 'info' : 'error');
        });
      },
    });
  } catch (err) { handleError(err); }
}

async function revokeApiToken() {
  openModal({
    title: '撤销 API Token',
    body: `<p>确认撤销当前 API Token？</p>
           <p class="muted small">撤销后，使用该 Token 的所有请求将立即失效（返回 401）。此操作不可撤销。</p>`,
    footer: `
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn danger" data-act="api-token-revoke-confirm">确认撤销</button>
    `,
    onMount: (bg) => {
      bg.addEventListener('click', async (e) => {
        if (!e.target.closest('[data-act="api-token-revoke-confirm"]')) return;
        try {
          await API.apiTokenRevoke();
          closeModal();
          toast('API Token 已撤销');
          await renderApiTokenSection();
        } catch (err) { handleError(err); }
      });
    },
  });
}

async function saveInfo() {
  const username = $('#profile-username').value.trim();
  const displayName = $('#profile-displayname').value.trim();
  const data = {};
  if (username && username !== _userData.username) data.username = username;
  if (displayName !== (_userData.displayName || '')) data.displayName = displayName;
  if (Object.keys(data).length === 0) { toast('没有修改'); return; }
  try {
    const updated = await API.updateMe(data);
    _userData = updated;
    setAuth(getToken(), updated);
    toast('资料已更新');
  } catch (err) { handleError(err); }
}

async function savePassword() {
  const newPassword = $('#profile-new-password').value;
  if (!newPassword) { toast('请输入新密码', 'error'); return; }
  if (newPassword.length < 6) { toast('密码至少6位', 'error'); return; }
  try {
    const updated = await API.updateMe({ password: newPassword });
    _userData = updated;
    setAuth(getToken(), updated);
    $('#profile-new-password').value = '';
    toast('密码已更新');
  } catch (err) { handleError(err); }
}