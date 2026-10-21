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

  /* 下半块：用户管理（仅管理员）。非管理员进来时那个容器保持为空。 */
  mountUsersSection($('#users-section', body));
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