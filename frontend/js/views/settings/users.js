/* ============================================================
 * 设置 · 用户管理（管理员）
 * ============================================================ */
import { API } from '../../core/api.js';
import { getUser } from '../../core/auth.js';
import { $, escapeHtml } from '../../core/dom.js';
import { openModal, closeModal } from '../../core/modal.js';
import { toast, handleError } from '../../core/notify.js';

let _usersCache = null;

async function loadUsers() {
  try {
    const data = await API.users();
    _usersCache = data.users || [];
    return _usersCache;
  } catch (err) {
    handleError(err);
    return [];
  }
}

function userRowHTML(u) {
  const me = getUser();
  const isSelf = me && u.id === me.id;
  const adminBadge = u.isAdmin ? '<span class="badge accent">管理员</span>' : '';
  const statusBadge = u.isActive
    ? '<span class="badge">活跃</span>'
    : '<span class="badge warn">已禁用</span>';

  let actions = '';
  if (!isSelf) {
    if (u.isActive) {
      actions += `<button class="btn sm danger" data-act="user-disable" data-id="${u.id}">禁用</button>`;
    } else {
      actions += `<button class="btn sm primary" data-act="user-enable" data-id="${u.id}">启用</button>`;
    }
    actions += `<button class="btn sm danger" data-act="user-delete" data-id="${u.id}">删除</button>`;
  }

  const avatar = u.avatarUrl
    ? `<div class="avatar sm"><img src="${escapeHtml(u.avatarUrl)}" alt=""></div>`
    : `<div class="avatar sm block">${escapeHtml(u.username.charAt(0).toUpperCase())}</div>`;

  return `<div class="db-opt ${u.isActive ? 'on' : ''}">
    <div class="db-opt-main">
      <div class="db-opt-t">${avatar}<strong>${escapeHtml(u.username)}</strong>${adminBadge}${statusBadge}${isSelf ? '<span class="muted small">（你）</span>' : ''}</div>
      <div class="muted small">${escapeHtml(u.displayName || '')} · 创建于 ${escapeHtml((u.createdAt || '').slice(0, 10))}</div>
    </div>
    <div class="db-opt-act">${actions}</div>
  </div>`;
}

export async function mountSetUsers(body) {
  body.innerHTML = '<div class="empty">加载中…</div>';
  const users = await loadUsers();

  body.innerHTML = `
    <div class="card">
      <div class="card-h">
        <h3>用户管理</h3>
        <button class="btn sm primary" data-act="user-create">创建用户</button>
      </div>
      <div class="col" style="gap:10px">
        ${users.map(userRowHTML).join('')}
      </div>
    </div>
  `;

  body.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;

    const act = btn.dataset.act;
    const id = btn.dataset.id;

    if (act === 'user-create') {
      openCreateModal(body);
    } else if (act === 'user-disable') {
      try {
        await API.updateUserStatus(id, false);
        toast('已禁用用户');
        await refresh(body);
      } catch (err) { handleError(err); }
    } else if (act === 'user-enable') {
      try {
        await API.updateUserStatus(id, true);
        toast('已启用用户');
        await refresh(body);
      } catch (err) { handleError(err); }
    } else if (act === 'user-delete') {
      openDeleteModal(id, body);
    }
  });
}

async function refresh(body) {
  const users = await loadUsers();
  const card = body.querySelector('.card .col');
  if (card) card.innerHTML = users.map(userRowHTML).join('');
}

function openCreateModal(body) {
  openModal({
    title: '创建用户',
    body: `
      <div class="col" style="gap:12px">
        <div class="field">
          <label>用户名</label>
          <input class="input" id="new-username" type="text" placeholder="2-64位，字母数字下划线连字符" autocomplete="off">
        </div>
        <div class="field">
          <label>密码</label>
          <input class="input" id="new-password" type="password" placeholder="至少6位" autocomplete="new-password">
        </div>
        <div class="field">
          <label>显示名称（可选）</label>
          <input class="input" id="new-displayname" type="text" placeholder="留空则用用户名" autocomplete="off">
        </div>
      </div>
    `,
    footer: `
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn primary" data-act="user-create-submit">创建</button>
    `,
    onMount: (bg) => {
      bg.addEventListener('click', async (e) => {
        if (!e.target.closest('[data-act="user-create-submit"]')) return;
        const username = $('#new-username').value.trim();
        const password = $('#new-password').value;
        const displayName = $('#new-displayname').value.trim();
        if (!username || !password) { toast('用户名和密码不能为空', 'error'); return; }
        if (password.length < 6) { toast('密码至少6位', 'error'); return; }
        try {
          await API.createUser({ username, password, displayName: displayName || undefined });
          toast('用户创建成功');
          closeModal();
          await refresh(body);
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openDeleteModal(id, body) {
  const user = (_usersCache || []).find(u => u.id === id);
  const name = user ? user.username : id;
  openModal({
    title: '删除用户',
    body: `<p>确认删除用户 <strong>${escapeHtml(name)}</strong>？</p>
           <p class="muted small">该用户的所有账本数据将被永久清除，不可恢复。</p>`,
    footer: `
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn danger" data-act="user-delete-confirm" data-id="${id}">删除</button>
    `,
    onMount: (bg) => {
      bg.addEventListener('click', async (e) => {
        const btn = e.target.closest('[data-act="user-delete-confirm"]');
        if (!btn) return;
        try {
          await API.deleteUser(id);
          toast('用户已删除');
          closeModal();
          await refresh(body);
        } catch (err) { handleError(err); }
      });
    },
  });
}
