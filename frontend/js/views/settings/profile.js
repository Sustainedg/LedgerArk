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
    section.innerHTML = `
      <div class="field">
        <label>当前 Token</label>
        <div class="row" style="align-items:center;gap:8px">
          <code class="input" style="font-family:monospace;flex:1;overflow:hidden;text-overflow:ellipsis">${escapeHtml(status.prefix || 'lat_')}…</code>
          <button class="btn sm" data-act="api-token-generate">重置</button>
          <button class="btn sm danger" data-act="api-token-revoke">撤销</button>
        </div>
        <div class="muted small" style="margin-top:6px">前缀仅用于识别，完整 token 仅在生成时显示一次。${updated ? `最后更新：${escapeHtml(updated)}` : ''}</div>
      </div>
      <div class="muted small" style="margin-top:8px">
        用法：在请求头中携带 <code>Authorization: Bearer &lt;token&gt;</code>，
        可选 <code>X-Ledger-Id: &lt;账本ID&gt;</code> 指定目标账本。
      </div>
    `;
  } else {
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
            <p style="margin:0;color:var(--warn)"><strong>⚠️ 此 Token 仅显示一次，关闭后无法再次查看。请立即复制保存。</strong></p>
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
          if (val) {
            try { await navigator.clipboard.writeText(val); toast('已复制到剪贴板'); }
            catch { toast('复制失败，请手动选择复制', 'error'); }
          }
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