/* ============================================================
 * 表单附件区（共享 helper · 2026-10-11 自 todo / wardrobe 两份手写拷贝合一）。
 *
 * 「选文件即传，不等保存」：文件立刻上传挂到 refType + tempRefId（新建时用
 * `temp_xxx` 临时 refId），保存成功后由调用方 `attachmentRebind` 归位到真实 id；
 * 删除只记账（removedIds），保存时统一 attachmentDelete。
 *
 * `onUploaded(att, file)`：每张传完后的模块专属钩子 —— 衣柜用来做
 * 抠图 + 统一尺寸（wardrobeNormalize），待办不需要就省略。钩子自己兜错误，
 * **失败不挡上传**（原图已落库，只是没做后处理）。
 *
 * 状态对象同时 return 并挂在列表节点上（`list._attachments`）——
 * 保存回调里两种取法都行，不必在函数间传一堆引用。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { toast } from '../core/notify.js';

export function mountAttachments({ modal, prefix, refType, item = null, noun = '附件', icon = '🖼️', onUploaded = null }) {
  const list = $(`#${prefix}-attachment-list`, modal);
  const add = $(`#${prefix}-attachment-add`, modal);
  const input = $(`#${prefix}-attachment-input`, modal);
  if (!list || !add || !input) return null;

  const tempRefId = item ? item.id : ('temp_' + Math.random().toString(36).slice(2, 10));
  const st = { tempRefId, current: [], removedIds: [], uploading: [] };
  list._attachments = st;

  const render = () => {
    const done = st.current.map(a => `
      <span class="attachment-item">
        <span class="att-icon">${icon}</span>
        <span class="att-name att-link" data-att-view="${a.id}" title="${escapeHtml(a.fileName || '')}">${escapeHtml(a.fileName || '未命名')}</span>
        <span class="att-status done">已上传</span>
        <span class="remove" data-att-del="${a.id}">×</span>
      </span>`).join('');
    const pending = st.uploading.map(u => `
      <span class="attachment-item uploading">
        <span class="att-icon">⏳</span>
        <span class="att-name" title="${escapeHtml(u.name)}">${escapeHtml(u.name)}</span>
        <span class="att-status pending">上传中</span>
        <span class="remove" data-att-cancel="${u.id}" title="取消上传">×</span>
      </span>`).join('');
    list.innerHTML = done + pending;
  };

  add.addEventListener('click', () => input.click());
  input.addEventListener('change', async () => {
    const files = Array.from(input.files);
    input.value = '';
    for (const f of files) {
      const controller = new AbortController();
      const uploadId = 'up_' + Math.random().toString(36).slice(2, 10);
      st.uploading.push({ id: uploadId, name: f.name, controller });
      render();
      try {
        const att = await API.attachmentUpload(f, refType, tempRefId, controller.signal);
        st.current.push(att);
        render();
        if (onUploaded) await onUploaded(att, f);
      } catch (e) {
        if (e.name !== 'AbortError') toast(`${noun}「${f.name}」上传失败`, 'error');
      } finally {
        st.uploading = st.uploading.filter(u => u.id !== uploadId);
        render();
      }
    }
  });
  list.addEventListener('click', e => {
    const cancel = e.target.closest('[data-att-cancel]');
    if (cancel) {
      const u = st.uploading.find(x => x.id === cancel.dataset.attCancel);
      if (u) u.controller.abort();
      return;
    }
    const del = e.target.closest('[data-att-del]');
    if (del) {
      const aid = del.dataset.attDel;
      st.current = st.current.filter(a => a.id !== aid);
      st.removedIds.push(aid);
      render();
      return;
    }
    const view = e.target.closest('[data-att-view]');
    if (view) window.open(API.attachmentViewUrl(view.dataset.attView), '_blank');
  });

  render();
  if (item) {
    API.attachmentsList(refType, item.id)
      .then(l => { st.current = Array.isArray(l) ? l : []; render(); })
      .catch(() => { /* 读不到就当没有附件，不挡保存 */ });
  }
  return st;
}
