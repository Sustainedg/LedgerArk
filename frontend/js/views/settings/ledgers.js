/* ============================================================
 * 设置 · 账本管理（CRUD + 成员管理 + 切换默认）
 * ============================================================
 * 后端接口：GET/POST /api/ledgers、PATCH/DELETE /api/ledgers/{id}、
 *   POST /api/ledgers/{id}/archive、PUT /api/ledgers/default/{id}、
 *   GET/POST /api/ledgers/{id}/members、PATCH/DELETE /api/ledgers/{id}/members/{uid}
 * ============================================================ */
import { API } from '../../core/api.js';
import { getUser } from '../../core/auth.js';
import { $, escapeHtml } from '../../core/dom.js';
import { openModal, closeModal } from '../../core/modal.js';
import { toast, handleError } from '../../core/notify.js';
import { reload, switchLedger } from '../../core/session.js';
import { LEDGERS, setLEDGERS, DB } from '../../core/store.js';

const ROLE_LABELS = { owner: '所有者', admin: '管理员', write: '可编辑', read: '只读' };
const ROLE_OPTIONS = ['read', 'write', 'admin'];

function currencyOptions(selected) {
  const curs = (DB?.currencies || []).filter(c => !c.kind || c.kind === 'currency');
  if (curs.length) {
    return curs.map(c => `<option value="${c.code}" ${c.code === selected ? 'selected' : ''}>${escapeHtml(c.name)} (${c.code})</option>`).join('');
  }
  return `<option value="CNY" ${selected === 'CNY' ? 'selected' : ''}>人民币 (CNY)</option>`;
}

async function refreshLedgers() {
  try {
    const data = await API.ledgers();
    setLEDGERS(data.ledgers || []);
    return LEDGERS;
  } catch (err) {
    handleError(err);
    return [];
  }
}

function ledgerRowHTML(led) {
  const me = getUser();
  const isDefault = me && me.defaultLedgerId === led.id;
  const kindLabel = led.kind === 'personal' ? '个人' : (led.kind === 'team' ? '团队' : '企业');
  const roleLabel = ROLE_LABELS[led.role] || led.role || '';
  const archivedBadge = led.isArchived ? '<span class="badge warn">已归档</span>' : '';
  const defaultBadge = isDefault ? '<span class="badge accent">当前</span>' : '';

  let actions = '';
  if (led.role === 'owner') {
    if (!isDefault) {
      actions += `<button class="btn sm primary" data-act="ledger-set-default" data-id="${led.id}">切换为当前</button>`;
    }
    actions += `<button class="btn sm" data-act="ledger-edit" data-id="${led.id}">编辑</button>`;
    actions += `<button class="btn sm" data-act="ledger-members" data-id="${led.id}">成员</button>`;
    if (!led.isArchived) {
      actions += `<button class="btn sm" data-act="ledger-archive" data-id="${led.id}">归档</button>`;
    }
    actions += `<button class="btn sm danger" data-act="ledger-delete" data-id="${led.id}">删除</button>`;
  } else if (led.role === 'admin' || led.role === 'write') {
    actions += `<button class="btn sm" data-act="ledger-edit" data-id="${led.id}">编辑</button>`;
    actions += `<button class="btn sm" data-act="ledger-members" data-id="${led.id}">成员</button>`;
  } else {
    actions += `<button class="btn sm" data-act="ledger-members" data-id="${led.id}">成员</button>`;
  }

  return `<div class="db-opt ${isDefault ? 'on' : ''}">
    <div class="db-opt-main">
      <div class="db-opt-t">
        <strong>${escapeHtml(led.name)}</strong>
        <span class="badge">${kindLabel}</span>
        <span class="badge">${roleLabel}</span>
        ${defaultBadge}${archivedBadge}
      </div>
      <div class="muted small">${escapeHtml(led.description || '')} · 本位币 ${escapeHtml(led.baseCurrency || 'CNY')}</div>
    </div>
    <div class="db-opt-act">${actions}</div>
  </div>`;
}

function openCreateModal(body) {
  openModal({
    title: '创建账本',
    body: `
      <div class="form-group">
        <label>名称</label>
        <input type="text" id="led-name" class="input" placeholder="如：日常记账" maxlength="64">
      </div>
      <div class="form-group">
        <label>账本类型</label>
        <div class="setup-db-options" id="led-kind-options">
          <label class="setup-db-option selected">
            <input type="radio" name="led-kind" value="personal" checked>
            <div class="setup-db-info">
              <div class="setup-db-name">个人账本</div>
              <div class="setup-db-desc">个人日常记账，适合家庭财务与个人资产</div>
            </div>
          </label>
          <label class="setup-db-option">
            <input type="radio" name="led-kind" value="enterprise">
            <div class="setup-db-info">
              <div class="setup-db-name">企业账本</div>
              <div class="setup-db-desc">企业级记账，适合公司账务与多成员协作</div>
            </div>
          </label>
        </div>
      </div>
      <div class="form-group" id="led-standard-group" style="display:none">
        <label>会计准则<span class="muted small">（创建后不可变更）</span></label>
        <select id="led-standard" class="select">
          <option value="general">企业会计准则</option>
          <option value="small_business" selected>小企业会计准则</option>
          <option value="non_profit">事业单位会计准则</option>
        </select>
      </div>
      <div class="form-group">
        <label>本位币</label>
        <select id="led-currency" class="select">${currencyOptions('CNY')}</select>
      </div>
      <div class="form-group">
        <label>说明</label>
        <textarea id="led-desc" class="input" rows="2" maxlength="200"></textarea>
      </div>
    `,
    footer: `
      <button class="btn ghost" data-close>取消</button>
      <button class="btn primary" id="led-create-btn">创建</button>
    `,
  });

  /* 账本类型卡片切换（复用 setup-db-option 的观感） */
  const kindOptions = document.getElementById('led-kind-options');
  const stdGroup = document.getElementById('led-standard-group');
  if (kindOptions) {
    kindOptions.querySelectorAll('input[name="led-kind"]').forEach(radio => {
      radio.addEventListener('change', () => {
        kindOptions.querySelectorAll('.setup-db-option').forEach(opt => opt.classList.remove('selected'));
        radio.closest('.setup-db-option').classList.add('selected');
        // 企业账本才显示会计准则选择
        if (stdGroup) stdGroup.style.display = radio.value === 'enterprise' ? '' : 'none';
      });
    });
  }

  $('#led-create-btn').addEventListener('click', async () => {
    const name = $('#led-name').value.trim();
    if (!name) return toast('请输入账本名称', 'warn');
    const kindEl = document.querySelector('input[name="led-kind"]:checked');
    const kind = kindEl ? kindEl.value : 'personal';
    const stdSel = document.getElementById('led-standard');
    try {
      await API.createLedger({
        name,
        kind,
        baseCurrency: $('#led-currency').value.trim() || 'CNY',
        description: $('#led-desc').value.trim(),
        icon: '',
        accountingStandard: kind === 'enterprise' && stdSel ? stdSel.value : 'general',
      });
      closeModal();
      await refreshLedgers();
      await mountSetLedgers(body);
      toast('账本已创建', 'success');
    } catch (err) { handleError(err); }
  });
}

function openEditModal(body, led) {
  openModal({
    title: '编辑账本',
    body: `
      <div class="form-group">
        <label>名称</label>
        <input type="text" id="led-name" class="input" value="${escapeHtml(led.name)}" maxlength="64">
      </div>
      <div class="form-group">
        <label>本位币</label>
        <select id="led-currency" class="select">${currencyOptions(led.baseCurrency || 'CNY')}</select>
      </div>
      <div class="form-group">
        <label>说明</label>
        <textarea id="led-desc" class="input" rows="2" maxlength="200">${escapeHtml(led.description || '')}</textarea>
      </div>
    `,
    footer: `
      <button class="btn ghost" data-close>取消</button>
      <button class="btn primary" id="led-save-btn">保存</button>
    `,
  });

  $('#led-save-btn').addEventListener('click', async () => {
    const name = $('#led-name').value.trim();
    if (!name) return toast('请输入账本名称', 'warn');
    try {
      await API.updateLedger(led.id, {
        name,
        baseCurrency: $('#led-currency').value.trim() || 'CNY',
        description: $('#led-desc').value.trim(),
      });
      closeModal();
      await refreshLedgers();
      await mountSetLedgers(body);
      toast('已保存', 'success');
    } catch (err) { handleError(err); }
  });
}

async function openMembersModal(body, led) {
  openModal({
    title: `成员管理 · ${led.name}`,
    large: true,
    body: '<div id="led-members-body">加载中…</div>',
  });
  const modalBody = $('#led-members-body');

  let members = [];
  try {
    const data = await API.ledgerMembers(led.id);
    members = data.members || [];
  } catch (err) { handleError(err); return; }

  const me = getUser();
  const canManage = led.role === 'owner' || led.role === 'admin';

  function renderMembers() {
    modalBody.innerHTML = `
      ${canManage ? `
      <div class="card" style="margin-bottom:16px">
        <div class="card-h"><h3>添加成员</h3></div>
        <div class="row" style="gap:8px;align-items:end">
          <div class="form-group" style="flex:1;margin:0">
            <label>用户名</label>
            <input type="text" id="mem-username" class="input" placeholder="输入已注册的用户名">
          </div>
          <div class="form-group" style="margin:0">
            <label>角色</label>
            <select id="mem-role" class="select">
              ${ROLE_OPTIONS.map(r => `<option value="${r}">${ROLE_LABELS[r]}</option>`).join('')}
            </select>
          </div>
          <button class="btn primary" id="mem-add-btn">添加</button>
        </div>
      </div>
      ` : ''}
      <div class="card">
        <div class="card-h"><h3>成员列表</h3></div>
        <div class="col" style="gap:10px">
          ${members.map(m => memberRowHTML(m, led, canManage)).join('')}
        </div>
      </div>
    `;

    if (canManage) {
      $('#mem-add-btn').addEventListener('click', async () => {
        const username = $('#mem-username').value.trim();
        const role = $('#mem-role').value;
        if (!username) return toast('请输入用户名', 'warn');
        try {
          const data = await API.addLedgerMember(led.id, { username, role });
          members.push(data.member);
          renderMembers();
          toast('已添加', 'success');
        } catch (err) { handleError(err); }
      });
    }
  }

  function memberRowHTML(m, led, canManage) {
    const isOwner = led.ownerUserId === m.userId;
    const roleLabel = isOwner ? '所有者' : (ROLE_LABELS[m.role] || m.role);
    let actions = '';
    if (canManage && !isOwner) {
      actions += `<select class="select sm" data-act="mem-role-change" data-uid="${m.userId}">
        ${ROLE_OPTIONS.map(r => `<option value="${r}" ${r === m.role ? 'selected' : ''}>${ROLE_LABELS[r]}</option>`).join('')}
      </select>`;
      actions += `<button class="btn sm danger" data-act="mem-remove" data-uid="${m.userId}">移除</button>`;
    }
    return `<div class="db-opt">
      <div class="db-opt-main">
        <div class="db-opt-t"><strong>${escapeHtml(m.username || m.userId)}</strong><span class="badge">${roleLabel}</span></div>
        <div class="muted small">加入于 ${escapeHtml((m.joinedAt || '').slice(0, 10))}</div>
      </div>
      <div class="db-opt-act">${actions}</div>
    </div>`;
  }

  renderMembers();

  modalBody.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.dataset.act;
    const uid = btn.dataset.uid;
    if (act === 'mem-remove') {
      if (!confirm('确定移除该成员？')) return;
      try {
        await API.removeLedgerMember(led.id, uid);
        members = members.filter(m => m.userId !== uid);
        renderMembers();
        toast('已移除', 'success');
      } catch (err) { handleError(err); }
    }
  });

  modalBody.addEventListener('change', async (e) => {
    const sel = e.target.closest('[data-act="mem-role-change"]');
    if (!sel) return;
    const uid = sel.dataset.uid;
    const role = sel.value;
    try {
      await API.updateLedgerMember(led.id, uid, { role });
      const m = members.find(x => x.userId === uid);
      if (m) m.role = role;
      toast('角色已更新', 'success');
    } catch (err) { handleError(err); }
  });
}

export async function mountSetLedgers(body) {
  body.innerHTML = '<div class="empty">加载中…</div>';
  const ledgers = LEDGERS || await refreshLedgers();

  body.innerHTML = `
    <div class="card">
      <div class="card-h">
        <h3>账本管理</h3>
        <button class="btn sm primary" data-act="ledger-create">创建账本</button>
      </div>
      <div class="col" style="gap:10px">
        ${ledgers.length ? ledgers.map(ledgerRowHTML).join('') : '<div class="empty">暂无账本</div>'}
      </div>
    </div>
  `;

  body.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.dataset.act;
    const id = btn.dataset.id;

    if (act === 'ledger-create') {
      openCreateModal(body);
      return;
    }

    const led = ledgers.find(l => l.id === id);
    if (!led) return;

    if (act === 'ledger-edit') {
      openEditModal(body, led);
    } else if (act === 'ledger-set-default') {
      try {
        await switchLedger(id);
        /* 顺序要紧：switchLedger 已回写 defaultLedgerId，
           reload() 后的 renderShell 才能把顶栏下拉框选中项一起切过来 */
        await reload();
        await refreshLedgers();
        await mountSetLedgers(body);
        toast('已切换为当前账本', 'success');
      } catch (err) { handleError(err); }
    } else if (act === 'ledger-archive') {
      if (!confirm(`确定归档账本「${led.name}」？归档后可在数据库中保留但不再活跃。`)) return;
      try {
        await API.archiveLedger(id);
        await refreshLedgers();
        await mountSetLedgers(body);
        toast('已归档', 'success');
      } catch (err) { handleError(err); }
    } else if (act === 'ledger-delete') {
      if (!confirm(`确定删除账本「${led.name}」？\n\n该操作不可撤销，账本内全部数据将被级联删除。`)) return;
      try {
        await API.deleteLedger(id);
        await reload();
        await refreshLedgers();
        await mountSetLedgers(body);
        toast('已删除', 'success');
      } catch (err) { handleError(err); }
    } else if (act === 'ledger-members') {
      openMembersModal(body, led);
    }
  });
}