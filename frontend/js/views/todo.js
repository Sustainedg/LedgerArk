/* ============================================================
 * 视图：待办与提醒（手动任务列表）。
 *
 * Phase 1 范围：手动任务的增删改查 + 状态流转。
 * 规则引擎（Phase 2）生成的派生任务在此只读展示，不可编辑。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { fmtDate } from '../core/format.js';
import { TODO_TASKS } from '../core/store.js';

const PRIORITY_BADGES = {
  1: '<span class="badge info">低</span>',
  2: '<span class="badge warn">中</span>',
  3: '<span class="badge exp">高</span>',
};

const STATUS_BADGES = {
  done: '<span class="badge success">已完成</span>',
  cancelled: '<span class="badge">已取消</span>',
};

function todoCardHTML(t) {
  const isManual = t.source === 'manual';
  const priBadge = PRIORITY_BADGES[t.priority] || PRIORITY_BADGES[2];
  const statusBadge = STATUS_BADGES[t.status] || '';
  const sourceBadge = isManual ? '' : '<span class="badge">规则</span>';
  const overdue = t.status === 'open' && t.dueDate && new Date(t.dueDate) < new Date(new Date().toDateString());

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(t.title)}</div>
        <div class="muted small">${priBadge} ${sourceBadge} ${t.dueDate ? `<span style="${overdue ? 'color:var(--exp);font-weight:600' : ''}">${overdue ? '已逾期 · ' : '到期 · '}${fmtDate(t.dueDate)}</span>` : '无到期日'}</div>
      </div>
      <div class="row" style="gap:4px">
        ${statusBadge}
        ${isManual && t.status === 'open' ? `<button class="iconbtn" data-act="edit-todo" data-id="${t.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>` : ''}
        <button class="iconbtn" data-act="del-todo" data-id="${t.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>

    ${t.note ? `<div class="muted small" style="margin-bottom:8px;white-space:pre-wrap">${escapeHtml(t.note)}</div>` : ''}

    <div class="row" style="gap:6px;margin-top:4px;flex-wrap:wrap">
      ${t.status === 'open' ? `<button class="btn sm primary" data-act="todo-complete" data-id="${t.id}">完成</button><button class="btn sm" data-act="todo-cancel" data-id="${t.id}">取消</button>` : ''}
      ${isManual && t.status !== 'open' ? `<button class="btn sm" data-act="todo-reopen" data-id="${t.id}">重新激活</button>` : ''}
    </div>
  </div>`;
}

function sectionHTML(title, list, emptyHint) {
  if (!list.length) return '';
  return `<div style="margin-bottom:18px">
    <div class="muted small" style="margin-bottom:8px;font-weight:600">${title}（${list.length}）</div>
    <div class="grid grid-2">${list.map(todoCardHTML).join('')}</div>
  </div>`;
}

export function renderTodo(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">管理待办任务与提醒。可手动创建任务，规则引擎生成的任务会自动出现在列表中。</div>
      <button class="btn primary" data-act="new-todo">新增待办</button>
    </div>
    <div id="todo-list"></div>
  `;

  const tasks = TODO_TASKS || [];
  const open = tasks.filter(t => t.status === 'open');
  const done = tasks.filter(t => t.status === 'done');
  const cancelled = tasks.filter(t => t.status === 'cancelled');

  if (!tasks.length) {
    $('#todo-list').innerHTML = '<div class="empty">还没有待办任务，<a data-act="new-todo" style="cursor:pointer">立即新增</a></div>';
    return;
  }

  $('#todo-list').innerHTML =
    sectionHTML('待办', open) +
    sectionHTML('已完成', done) +
    sectionHTML('已取消', cancelled);
}