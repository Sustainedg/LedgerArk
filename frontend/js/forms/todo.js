/* ============================================================
 * 模态表单：待办任务（手动创建 / 编辑）。
 *
 * 附件：选文件后立即上传，不等保存。新建时没有 todo.id，
 * 附件先挂到临时 `temp_xxx`，保存成功后调 rebind 归位
 * （与 tx-form 同一套流程；挂载 UI 2026-10-11 起走共享 helper
 * forms/attachments.js —— 原先与衣柜表单各有一份手写拷贝）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { renderMarkdown } from '../core/markdown.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { TODO_TASKS } from '../core/store.js';
import { mountAttachments } from './attachments.js';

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
    title: '', priority: 2, note: '', dueDate: '', dueTime: '',
    refType: 'none', refId: null,
  };

  openModal({
    title: task ? '编辑待办' : '新增待办',
    body: `
      <div class="grid grid-2">
        <div class="field" style="grid-column:1/-1"><label>标题</label><input class="input" id="todo-title" value="${escapeHtml(data.title)}" placeholder="如：核对信用卡账单"></div>
        <div class="field"><label>优先级</label><select class="select" id="todo-priority">${PRIORITIES.map(p => `<option value="${p.v}" ${p.v === data.priority ? 'selected' : ''}>${p.lbl}</option>`).join('')}</select></div>
        <div class="field">
          <label>到期时间</label>
          <div class="row" style="gap:8px">
            <input class="input" type="date" id="todo-due" value="${data.dueDate || ''}" style="flex:1.5">
            <input class="input" type="time" id="todo-due-time" value="${data.dueTime || ''}" style="flex:1">
          </div>
          <div class="muted small" style="margin-top:4px">时间可留空 —— 只填日期时按当天 09:00 提醒。</div>
        </div>
        <div class="field" style="grid-column:1/-1">
          <label>备注 <span class="muted small">支持 Markdown</span></label>
          <textarea class="input" id="todo-note" rows="4" style="resize:vertical" placeholder="支持 Markdown：**加粗**、*斜体*、- 列表、'代码'、[链接](https://…)">${escapeHtml(data.note || '')}</textarea>
          <div class="md-body md-preview" id="todo-note-preview" style="margin-top:6px"></div>
        </div>
        <div class="field" style="grid-column:1/-1">
          <label>附件</label>
          <div class="attachment-area">
            <div class="attachment-list" id="todo-attachment-list"></div>
            <button type="button" class="btn attachment-add-btn" id="todo-attachment-add">+ 添加附件</button>
            <input type="file" id="todo-attachment-input" multiple hidden>
          </div>
          <div class="muted small" style="margin-top:4px">附件统一存到默认存储位置的「待办」文件夹下。</div>
        </div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="todo-save">保存</button>`,
    onMount(modal) {
      /* ---------- 备注：Markdown 实时预览 ---------- */
      const noteEl = $('#todo-note', modal);
      const previewEl = $('#todo-note-preview', modal);
      const renderPreview = () => {
        if (!previewEl) return;
        const html = renderMarkdown(noteEl.value);
        previewEl.innerHTML = html;
        previewEl.style.display = html ? '' : 'none';
      };
      noteEl.addEventListener('input', renderPreview);
      renderPreview();

      /* ---------- 附件：选文件即传，不等保存（共享 helper，见 forms/attachments.js） ---------- */
      const attState = mountAttachments({
        modal, prefix: 'todo', refType: 'todo', item: task, noun: '附件', icon: '📄',
      }) || { tempRefId: null, current: [], removedIds: [] };

      /* ---------- 保存 ---------- */
      $('#todo-save').addEventListener('click', async () => {
        const dueDate = $('#todo-due').value || null;
        const v = {
          title: $('#todo-title').value.trim(),
          priority: Number($('#todo-priority').value),
          note: $('#todo-note').value,
          dueDate,
          /* 没有到期日时「几点」没有意义，一并清掉 —— 否则库里会留下一列
             无从解释的 due_time（后端到期判定也会因缺日期直接跳过它）。 */
          dueTime: dueDate ? ($('#todo-due-time').value || null) : null,
          refType: 'none',
          refId: null,
        };
        if (!v.title) return toast('请填写标题', 'error');
        try {
          let saved;
          if (task) {
            saved = await API.updateTodoTask(task.id, v);
          } else {
            saved = await API.createTodoTask(v);
            /* 附件挂的是临时 refId，保存后归位到真实 todo.id */
            if (attState.current.length > 0) {
              try { await API.attachmentRebind('todo', attState.tempRefId, saved.id); }
              catch { toast('附件归位失败，可在云盘里手动处理', 'error'); }
            }
          }
          for (const aid of attState.removedIds) {
            try { await API.attachmentDelete(aid); } catch { /* ignore */ }
          }
          closeModal();
          await reload();
          toast(task ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}
