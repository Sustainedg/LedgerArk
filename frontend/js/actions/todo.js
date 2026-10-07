/* ============================================================
 * 动作分片 · 待办任务与规则。
 * ============================================================ */
import { API } from '../core/api.js';
import { escapeHtml } from '../core/dom.js';
import { openModal } from '../core/modal.js';
import { requestRender } from '../core/render-hook.js';
import { toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { TODO_RULES } from '../core/store.js';
import { openTodoForm } from '../forms/todo.js';
import { openTodoRuleForm } from '../forms/todo_rule.js';
import { setTodoTab } from '../views/todo.js';

export function buildTodoActions({ id, guard }) {
  return {
    /* ---------- 待办任务 ---------- */
    'new-todo': async () => openTodoForm(),
    'edit-todo': async () => openTodoForm(id),
    'del-todo': async () => {
      if (!confirm('确定删除该待办任务？')) return;
      return guard(async () => { await API.deleteTodoTask(id); await reload(); toast('已删除', 'success'); });
    },
    'todo-complete': async () => {
      return guard(async () => { await API.completeTodoTask(id); await reload(); toast('已完成', 'success'); });
    },
    'todo-cancel': async () => {
      return guard(async () => { await API.cancelTodoTask(id); await reload(); toast('已取消', 'success'); });
    },
    'todo-reopen': async () => {
      return guard(async () => { await API.reopenTodoTask(id); await reload(); toast('已重新激活', 'success'); });
    },
    /* ---------- 待办附件 ---------- */
    'todo-view-att': async () => {
      window.open(API.attachmentViewUrl(id), '_blank');
    },
    /* ---------- 待办规则 ---------- */
    'todo-tab-tasks': async () => { setTodoTab('tasks'); requestRender(); },
    'todo-tab-rules': async () => { setTodoTab('rules'); requestRender(); },
    'new-todo-rule': async () => openTodoRuleForm(),
    'edit-todo-rule': async () => openTodoRuleForm(id),
    'del-todo-rule': async () => {
      if (!confirm('确定删除该规则？已派生的任务不会被删除。')) return;
      return guard(async () => { await API.deleteTodoRule(id); await reload(); toast('已删除', 'success'); });
    },
    'enable-todo-rule': async () => {
      return guard(async () => { await API.enableTodoRule(id); await reload(); toast('已启用', 'success'); });
    },
    'disable-todo-rule': async () => {
      return guard(async () => { await API.disableTodoRule(id); await reload(); toast('已禁用', 'success'); });
    },
    'test-todo-rule': async () => {
      return guard(async () => {
        const results = await API.testTodoRule(id);
        const rule = (TODO_RULES || []).find(r => r.id === id);
        openModal({
          title: `试运行：${rule?.name || id}`,
          body: results.length
            ? `<div class="muted small" style="margin-bottom:10px">当前条件下会派生 ${results.length} 个任务：</div>
               <div class="grid grid-1">${results.map(r => `<div class="card" style="padding:10px">
               <div style="font-weight:600">${escapeHtml(r.title)}</div>
               <div class="muted small">优先级：${r.priority} · 到期：${r.dueDate || '无'} · 去重键：${escapeHtml(r.dedupKey)}</div>
             </div>`).join('')}</div>`
            : '<div class="empty">当前条件下不会派生任何任务</div>',
          footer: `<span style="flex:1"></span><button class="btn" data-close>关闭</button>`,
        });
      });
    },
  };
}