/* ============================================================
 * 模态表单：待办任务（手动创建 / 编辑）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { TODO_TASKS } from '../core/store.js';

const PRIORITIES = [
  { v: 1, lbl: '低' },
  { v: 2, lbl: '中' },
  { v: 3, lbl: '高' },
];

export function openTodoForm(id) {
  const task = id
    ? (TODO_TASKS || []).find(x => x.id === id)
    : null;
  const data = task ? { ...task } : {
    title: '', priority: 2, note: '', dueDate: '',
    refType: 'none', refId: null,
  };

  openModal({
    title: task ? '编辑待办' : '新增待办',
    body: `
      <div class="grid grid-2">
        <div class="field" style="grid-column:1/-1"><label>标题</label><input class="input" id="todo-title" value="${escapeHtml(data.title)}" placeholder="如：核对信用卡账单"></div>
        <div class="field"><label>优先级</label><select class="select" id="todo-priority">${PRIORITIES.map(p => `<option value="${p.v}" ${p.v === data.priority ? 'selected' : ''}>${p.lbl}</option>`).join('')}</select></div>
        <div class="field"><label>到期日期</label><input class="input" type="date" id="todo-due" value="${data.dueDate || ''}"></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><textarea class="input" id="todo-note" rows="3" style="resize:vertical">${escapeHtml(data.note || '')}</textarea></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="todo-save">保存</button>`,
    onMount() {
      $('#todo-save').addEventListener('click', async () => {
        const v = {
          title: $('#todo-title').value.trim(),
          priority: Number($('#todo-priority').value),
          note: $('#todo-note').value,
          dueDate: $('#todo-due').value || null,
          refType: 'none',
          refId: null,
        };
        if (!v.title) return toast('请填写标题', 'error');
        try {
          if (task) await API.updateTodoTask(task.id, v);
          else await API.createTodoTask(v);
          closeModal();
          await reload();
          toast(task ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}