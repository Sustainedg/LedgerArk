/* ============================================================
 * 设置 · 用户管理（管理员）
 * ------------------------------------------------------------
 * 它**不再单独占一个设置标签**：设置里的「用户资料」与「用户管理」讲的是同一件
 * 事 —— 「我是谁」和「这个实例上还有谁」，分成两页只会让人为了改个显示名
 * 点开一页、为了看成员再点开另一页。现在两者同属 `profile` 这一个标签，
 * 本模块只负责其中最下面那块「用户管理」，由 `profile.js` 调
 * :func:`mountUsersSection` 挂进去。
 *
 * 非管理员进来时整块不渲染（判据在这里，**调用方不要再判一遍**）。
 * ============================================================ */
import { API } from '../../core/api.js';
import { getUser } from '../../core/auth.js';
import { $, escapeHtml } from '../../core/dom.js';
import { closeModal, openModal } from '../../core/modal.js';
import { handleError, toast } from '../../core/notify.js';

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
    : `<div class="avatar sm block">${escapeHtml((u.username || '?').charAt(0).toUpperCase())}</div>`;

  return `<div class="db-opt ${u.isActive ? 'on' : ''}">
    <div class="db-opt-main">
      <div class="db-opt-t">${avatar}<strong>${escapeHtml(u.username)}</strong>${adminBadge}${statusBadge}${isSelf ? '<span class="muted small">（你）</span>' : ''}</div>
      <div class="muted small">${escapeHtml(u.displayName || '')} · 创建于 ${escapeHtml((u.createdAt || '').slice(0, 10))}</div>
    </div>
    <div class="db-opt-act">${actions}</div>
  </div>`;
}

/**
 * 把「用户管理」区块渲染进 `container`。
 *
 * `container` 是一个**空容器**（由 `profile.js` 放在用户资料卡片下方），
 * 本函数负责它的全部内容与刷新。非管理员时保持为空 —— 不是「渲染成隐藏」，
 * 而是根本不生成那份 HTML，免得用户列表出现在 view-source 里。
 */
export function mountUsersSection(container) {
  if (!container) return;
  if (!getUser()?.isAdmin) { container.innerHTML = ''; return; }

  /** 只重画「用户管理」这一块（不动上面那张用户资料卡片）。 */
  const paint = async () => {
    const users = await loadUsers();
    container.innerHTML = `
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
  };

  /* 每次重绘都是新容器 ⇒ 监听器跟着容器一起丢，这里挂一次即可 */
  container.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.dataset.act;
    const id = btn.dataset.id;

    if (act === 'user-create') {
      openCreateModal(paint);
    } else if (act === 'user-disable' || act === 'user-enable') {
      try {
        await API.updateUserStatus(id, act === 'user-enable');
        toast(act === 'user-enable' ? '已启用用户' : '已禁用用户');
        await paint();
      } catch (err) { handleError(err); }
    } else if (act === 'user-delete') {
      openDeleteModal(id, paint);
    }
  });

  paint();
}

function openCreateModal(onDone) {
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
          await onDone();
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openDeleteModal(id, onDone) {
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
          await onDone();
        } catch (err) { handleError(err); }
      });
    },
  });
}
