/* ============================================================
 * 视图：待办与提醒（任务列表 + 规则配置）。
 *
 * Phase 2：标签切换（任务 / 规则），规则引擎 CRUD + 试运行。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { API } from '../core/api.js';
import { fmtDate, fmtDateTime } from '../core/format.js';
import { TODO_RULES, TODO_TASKS } from '../core/store.js';

let _tab = 'tasks';

const PRIORITY_BADGES = {
  1: '<span class="badge info">低</span>',
  2: '<span class="badge warn">中</span>',
  3: '<span class="badge exp">高</span>',
};

const STATUS_BADGES = {
  done: '<span class="badge success">已完成</span>',
  cancelled: '<span class="badge">已取消</span>',
};

const COND_LABELS = {
  threshold: '阈值',
  frequency: '频次',
  schedule: '时间',
};

const EDIT_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>';
const DEL_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>';

/* ── 附件（按任务懒加载，缓存到 ATTACHMENTS）── */

/* 附件不是 store 里的全局状态（每个任务一份、且要按需拉），
   用模块级缓存随视图重建丢弃即可。key = todoId。 */
let _attCache = null;

async function loadAttachments(taskIds) {
  const map = new Map();
  await Promise.all(taskIds.map(async id => {
    try {
      const list = await API.attachmentsList('todo', id);
      map.set(id, Array.isArray(list) ? list : []);
    } catch { map.set(id, []); }
  }));
  _attCache = map;
  requestRenderAttachments();
}

/** 附件区重绘：只换卡片里的附件片段，不整页重渲（避免打断滚动位置）。 */
function requestRenderAttachments() {
  document.querySelectorAll('[data-todo-att-host]').forEach(host => {
    const id = host.dataset.todoAttHost;
    host.innerHTML = attachmentChipsHTML(id);
  });
}

function attachmentChipsHTML(taskId) {
  const list = (_attCache && _attCache.get(taskId)) || null;
  if (list === null) return '<div class="muted small">附件加载中…</div>';
  if (!list.length) return '';
  return `<div class="row" style="gap:6px;flex-wrap:wrap">${list.map(a => `
    <span class="attachment-item" title="${escapeHtml(a.fileName || '')}">
      <span class="att-icon">📎</span>
      <span class="att-name att-link" data-act="todo-view-att" data-id="${a.id}">${escapeHtml(a.fileName || '未命名')}</span>
    </span>`).join('')}</div>`;
}

/* ── 任务列表 ── */

function todoCardHTML(t) {
  const isManual = t.source === 'manual';
  const priBadge = PRIORITY_BADGES[t.priority] || PRIORITY_BADGES[2];
  const statusBadge = STATUS_BADGES[t.status] || '';
  const sourceBadge = isManual ? '' : '<span class="badge">规则</span>';
  /* 逾期判据用「提醒时刻」而不是 dueDate —— 只设了具体时间、没设日期的任务
     也要能标红。两者都没设则永远不算逾期。 */
  const fireAt = t.remindAt || null;
  const overdue = t.status === 'open' && fireAt && new Date(fireAt) < new Date();

  /* 提醒时间文案：优先显示精确到分钟的 remindAt，其次退回 dueDate */
  const remindLine = t.remindAt
    ? `<span style="${overdue ? 'color:var(--exp);font-weight:600' : ''}">${overdue ? '已逾期 · ' : '提醒 · '}${fmtDateTime(t.remindAt)}</span>`
    : (t.dueDate
      ? `<span style="${t.dueDate < new Date().toDateString() ? 'color:var(--exp);font-weight:600' : ''}">到期 · ${fmtDate(t.dueDate)}</span>`
      : '<span class="muted">无提醒时间</span>');
  const earlyBadge = t.remindEarlyMinutes
    ? `<span class="badge info">提前 ${t.remindEarlyMinutes >= 1440 ? `${Math.round(t.remindEarlyMinutes / 1440)} 天` : `${t.remindEarlyMinutes} 分钟`}</span>`
    : '';
  const remindedBadge = t.remindedAt && t.status === 'open'
    ? '<span class="badge">已提醒</span>'
    : '';

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(t.title)}</div>
        <div class="muted small">${priBadge} ${sourceBadge} ${earlyBadge} ${remindedBadge} ${remindLine}</div>
      </div>
      <div class="row" style="gap:4px">
        ${statusBadge}
        ${isManual && t.status === 'open' ? `<button class="iconbtn" data-act="edit-todo" data-id="${t.id}" title="编辑">${EDIT_ICON}</button>` : ''}
        <button class="iconbtn" data-act="del-todo" data-id="${t.id}" title="删除">${DEL_ICON}</button>
      </div>
    </div>

    ${t.note ? `<div class="muted small" style="margin-bottom:8px;white-space:pre-wrap">${escapeHtml(t.note)}</div>` : ''}

    <div data-todo-att-host="${t.id}" style="margin-bottom:6px">${attachmentChipsHTML(t.id)}</div>

    <div class="row" style="gap:6px;margin-top:4px;flex-wrap:wrap">
      ${t.status === 'open' ? `<button class="btn sm primary" data-act="todo-complete" data-id="${t.id}">完成</button><button class="btn sm" data-act="todo-cancel" data-id="${t.id}">取消</button>` : ''}
      ${isManual && t.status !== 'open' ? `<button class="btn sm" data-act="todo-reopen" data-id="${t.id}">重新激活</button>` : ''}
    </div>
  </div>`;
}

function sectionHTML(title, list) {
  if (!list.length) return '';
  return `<div style="margin-bottom:18px">
    <div class="muted small" style="margin-bottom:8px;font-weight:600">${title}（${list.length}）</div>
    <div class="grid grid-2">${list.map(todoCardHTML).join('')}</div>
  </div>`;
}

function renderTasksTab() {
  const tasks = TODO_TASKS || [];
  /* 附件按需加载：先渲染卡片（显示「加载中」），数据回来后只重绘附件片段 */
  _attCache = null;
  if (!tasks.length) {
    $('#todo-content').innerHTML = '<div class="empty">还没有待办任务，<a data-act="new-todo" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  const open = tasks.filter(t => t.status === 'open');
  const done = tasks.filter(t => t.status === 'done');
  const cancelled = tasks.filter(t => t.status === 'cancelled');
  $('#todo-content').innerHTML =
    sectionHTML('待办', open) +
    sectionHTML('已完成', done) +
    sectionHTML('已取消', cancelled);
  loadAttachments(tasks.map(t => t.id));
}

/* ── 规则列表 ── */

function ruleCardHTML(r) {
  const condLabel = COND_LABELS[r.conditionType] || r.conditionType;
  const enabledBadge = r.enabled
    ? '<span class="badge info">启用</span>'
    : '<span class="badge">禁用</span>';
  const priBadge = PRIORITY_BADGES[r.template?.priority || 2] || '';

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(r.name)}</div>
        <div class="muted small">${enabledBadge} <span class="badge">${condLabel}</span> ${priBadge}</div>
      </div>
      <div class="row" style="gap:4px">
        <button class="iconbtn" data-act="test-todo-rule" data-id="${r.id}" title="试运行"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg></button>
        <button class="iconbtn" data-act="edit-todo-rule" data-id="${r.id}" title="编辑">${EDIT_ICON}</button>
        <button class="iconbtn" data-act="del-todo-rule" data-id="${r.id}" title="删除">${DEL_ICON}</button>
      </div>
    </div>

    <div class="muted small" style="margin-bottom:6px">标题模板：${escapeHtml(r.template?.title || '')}</div>
    <div class="muted small" style="margin-bottom:8px">参数：<code>${escapeHtml(JSON.stringify(r.params))}</code></div>

    <div class="row" style="gap:6px;margin-top:4px;flex-wrap:wrap">
      ${r.enabled ? `<button class="btn sm" data-act="disable-todo-rule" data-id="${r.id}">禁用</button>` : `<button class="btn sm primary" data-act="enable-todo-rule" data-id="${r.id}">启用</button>`}
    </div>
  </div>`;
}

function renderRulesTab() {
  const rules = TODO_RULES || [];
  if (!rules.length) {
    $('#todo-content').innerHTML = '<div class="empty">还没有规则，<a data-act="new-todo-rule" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#todo-content').innerHTML = `<div class="grid grid-2">${rules.map(ruleCardHTML).join('')}</div>`;
}

/* ── 外壳 ── */

export function renderTodo(view) {
  view.innerHTML = `
    <div class="tabs" style="margin-bottom:14px">
      <button class="${_tab === 'tasks' ? 'active' : ''}" data-act="todo-tab-tasks">任务</button>
      <button class="${_tab === 'rules' ? 'active' : ''}" data-act="todo-tab-rules">规则</button>
    </div>
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">${_tab === 'tasks' ? '管理待办任务。可手动创建，规则引擎生成的任务也会出现在列表中。' : '配置自动派生规则。条件满足时自动生成待办任务。'}</div>
      <button class="btn primary" data-act="${_tab === 'tasks' ? 'new-todo' : 'new-todo-rule'}">${_tab === 'tasks' ? '新增待办' : '新增规则'}</button>
    </div>
    <div id="todo-content"></div>
  `;
  if (_tab === 'tasks') renderTasksTab();
  else renderRulesTab();
}

export function setTodoTab(tab) { _tab = tab; }