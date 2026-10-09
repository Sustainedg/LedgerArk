/* ============================================================
 * 模态表单：待办任务（手动创建 / 编辑）。
 *
 * 附件：选文件后立即上传，不等保存。新建时没有 todo.id，
 * 附件先挂到临时 `temp_xxx`，保存成功后调 rebind 归位
 * （与 tx-form 同一套流程，见 forms/tx-form.js 的注释）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { renderMarkdown } from '../core/markdown.js';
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

      /* ---------- 附件：选文件即传，不等保存 ---------- */
      const tempRefId = task ? task.id : ('temp_' + Math.random().toString(36).slice(2, 10));
      let currentAttachments = [];
      let removedIds = [];
      let uploading = [];

      const renderAttachments = () => {
        const list = $('#todo-attachment-list', modal);
        if (!list) return;
        const done = currentAttachments.map(a => `
          <span class="attachment-item">
            <span class="att-icon">📄</span>
            <span class="att-name att-link" data-att-view="${a.id}" title="${escapeHtml(a.fileName || '')}">${escapeHtml(a.fileName || '未命名')}</span>
            <span class="att-status done">已上传</span>
            <span class="remove" data-att-del="${a.id}">×</span>
          </span>`).join('');
        const pending = uploading.map(u => `
          <span class="attachment-item uploading">
            <span class="att-icon">⏳</span>
            <span class="att-name" title="${escapeHtml(u.name)}">${escapeHtml(u.name)}</span>
            <span class="att-status pending">上传中</span>
            <span class="remove" data-att-cancel="${u.id}" title="取消上传">×</span>
          </span>`).join('');
        list.innerHTML = done + pending;
      };

      const attAdd = $('#todo-attachment-add', modal);
      const attInput = $('#todo-attachment-input', modal);
      if (attAdd) {
        attAdd.addEventListener('click', () => attInput.click());
        attInput.addEventListener('change', async () => {
          const files = Array.from(attInput.files);
          attInput.value = '';
          for (const f of files) {
            const controller = new AbortController();
            const uploadId = 'up_' + Math.random().toString(36).slice(2, 10);
            uploading.push({ id: uploadId, name: f.name, controller });
            renderAttachments();
            try {
              const att = await API.attachmentUpload(f, 'todo', tempRefId, controller.signal);
              currentAttachments.push(att);
            } catch (e) {
              if (e.name === 'AbortError') { /* 用户取消，不提示 */ }
              else toast(`附件「${f.name}」上传失败`, 'error');
            } finally {
              uploading = uploading.filter(u => u.id !== uploadId);
              renderAttachments();
            }
          }
        });
        $('#todo-attachment-list', modal).addEventListener('click', e => {
          const cancel = e.target.closest('[data-att-cancel]');
          if (cancel) {
            const u = uploading.find(x => x.id === cancel.dataset.attCancel);
            if (u) u.controller.abort();
            return;
          }
          const del = e.target.closest('[data-att-del]');
          if (del) {
            const aid = del.dataset.attDel;
            currentAttachments = currentAttachments.filter(a => a.id !== aid);
            removedIds.push(aid);
            renderAttachments();
            return;
          }
          const view = e.target.closest('[data-att-view]');
          if (view) window.open(API.attachmentViewUrl(view.dataset.attView), '_blank');
        });
        renderAttachments();
        if (task) {
          API.attachmentsList('todo', task.id)
            .then(list => { currentAttachments = Array.isArray(list) ? list : []; renderAttachments(); })
            .catch(() => { /* 读不到就当没有附件，不挡保存 */ });
        }
      }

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
            if (currentAttachments.length > 0) {
              try { await API.attachmentRebind('todo', tempRefId, saved.id); }
              catch { toast('附件归位失败，可在云盘里手动处理', 'error'); }
            }
          }
          for (const aid of removedIds) {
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
