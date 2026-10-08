/* ============================================================
 * 模态表单：衣物（新增 / 编辑）与衣柜标签（新增 / 编辑）。
 *
 * 🚨 这些表单**只打衣柜接口**：入手价 `price` 是「当初花了多少钱」这个衣柜属性，
 *    保存后不会生成流水、不动任何账户余额。想记一笔支出请去流水页 —— 两件事
 *    刻意不联动（用户要求「衣柜数据不要和账户数据混在一起」）。
 *
 * 照片：走**既有附件机制**（`refType='wardrobe'`），与待办表单同一套流程 ——
 * 选文件立即上传，新建时挂到临时 `temp_xxx`，保存成功后 `rebind` 归位到真实 id。
 * 后端按 `storage.engine` 把它们落到云存储默认路径下的「电子衣柜」目录。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { WARDROBE } from '../core/store.js';
import { refreshWardrobe } from '../views/wardrobe.js';

/** 类别 / 状态字典的兜底 —— 与后端 `modules/wardrobe/domain/catalog.py` 保持一致。
 *  正常情况下用的是 `GET /api/wardrobe` 下发的 `categories` / `statuses`，
 *  这个只在极端情况（字典没下来）兜一把，避免下拉是空的。 */
const FALLBACK_CATEGORIES = [
  { value: 'clothes', label: '衣服' },
  { value: 'pants', label: '裤子' },
  { value: 'shoes', label: '鞋子' },
];
const FALLBACK_STATUSES = [
  { value: 'in_use', label: '在穿' },
  { value: 'idle', label: '闲置' },
  { value: 'retired', label: '已淘汰' },
];

const opts = (list, cur) => (list || [])
  .map(o => `<option value="${o.value}" ${o.value === cur ? 'selected' : ''}>${escapeHtml(o.label)}</option>`)
  .join('');

/* ============================================================
 * 衣物表单
 * ============================================================ */
export function openWardrobeItemForm(id) {
  const data = WARDROBE || {};
  const item = id ? (data.items || []).find(x => x.id === id) : null;
  const tags = data.tags || [];
  const cats = (data.categories && data.categories.length) ? data.categories : FALLBACK_CATEGORIES;
  const statuses = (data.statuses && data.statuses.length) ? data.statuses : FALLBACK_STATUSES;

  const d = item ? { ...item } : {
    name: '', category: 'clothes', status: 'in_use',
    color: '', brand: '', size: '', acquiredAt: null, price: null, note: '',
    tagIds: [],
  };
  const chosen = new Set(d.tagIds || []);
  const hasPrice = d.priceMinor || d.price;
  const priceStr = hasPrice ? String(d.price ?? '') : '';

  openModal({
    title: item ? '编辑衣物' : '新增衣物',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field" style="grid-column:1/-1"><label>名称</label>
          <input class="input" id="wi-name" value="${escapeHtml(d.name)}" placeholder="如：藏青羊毛大衣"></div>
        <div class="field"><label>类别</label>
          <select class="select" id="wi-category">${opts(cats, d.category)}</select></div>
        <div class="field"><label>状态</label>
          <select class="select" id="wi-status">${opts(statuses, d.status)}</select></div>
        <div class="field"><label>颜色</label>
          <input class="input" id="wi-color" value="${escapeHtml(d.color)}" placeholder="如：藏青"></div>
        <div class="field"><label>品牌</label>
          <input class="input" id="wi-brand" value="${escapeHtml(d.brand)}" placeholder="选填"></div>
        <div class="field"><label>尺码</label>
          <input class="input" id="wi-size" value="${escapeHtml(d.size)}" placeholder="如：L / 42"></div>
        <div class="field"><label>入手日期</label>
          <input class="input" type="date" id="wi-acquired" value="${d.acquiredAt || ''}"></div>
        <div class="field"><label>入手价（元）</label>
          <input class="input num" type="number" step="0.01" min="0" id="wi-price" value="${escapeHtml(priceStr)}" placeholder="选填">
          <div class="muted small" style="margin-top:4px">只作衣柜展示，不会生成流水，也不进任何账面口径。</div>
        </div>
        <div class="field" style="grid-column:1/-1">
          <label>季节 / 场合标签</label>
          <div class="row" style="gap:8px;flex-wrap:wrap" id="wi-tags">
            ${tags.length
              ? tags.map(t => `<label class="badge" style="cursor:pointer;display:inline-flex;align-items:center;gap:6px;border-color:${t.color};color:${t.color}">
                  <input type="checkbox" data-tag="${t.id}" ${chosen.has(t.id) ? 'checked' : ''}>
                  ${escapeHtml(t.name)}</label>`).join('')
              : '<span class="muted small">还没有标签，可先保存衣物，再去「标签管理」建几个季节标签。</span>'}
          </div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label>
          <textarea class="input" id="wi-note" rows="3" style="resize:vertical">${escapeHtml(d.note || '')}</textarea></div>
        <div class="field" style="grid-column:1/-1">
          <label>照片</label>
          <div class="attachment-area">
            <div class="attachment-list" id="wi-attachment-list"></div>
            <button type="button" class="btn attachment-add-btn" id="wi-attachment-add">+ 添加照片</button>
            <input type="file" id="wi-attachment-input" accept="image/*" multiple hidden>
          </div>
          <div class="muted small" style="margin-top:4px">照片存到云存储默认路径下的「电子衣柜」目录。</div>
        </div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="wi-save">保存</button>`,
    onMount(modal) { mountAttachments(modal, 'wi', item); mountItemSave(item); },
  });
}

function mountItemSave(item) {
  const save = $('#wi-save');
  if (!save) return;
  save.addEventListener('click', async () => {
    const rawPrice = $('#wi-price').value.trim();
    const v = {
      name: $('#wi-name').value.trim(),
      category: $('#wi-category').value,
      status: $('#wi-status').value,
      color: $('#wi-color').value.trim(),
      brand: $('#wi-brand').value.trim(),
      size: $('#wi-size').value.trim(),
      acquiredAt: $('#wi-acquired').value || null,
      // 空串 = 清空入手价（PATCH 的「我要把它去掉」语义，后端把 null 归零）
      price: rawPrice === '' ? null : rawPrice,
      note: $('#wi-note').value,
      tagIds: Array.from(document.querySelectorAll('#wi-tags [data-tag]:checked')).map(x => x.dataset.tag),
    };
    if (!v.name) return toast('请填写名称', 'error');
    try {
      const host = $('#wi-attachment-list');
      const pending = host ? host._attachments : null;
      let saved;
      if (item) {
        saved = await API.updateWardrobeItem(item.id, v);
      } else {
        saved = await API.createWardrobeItem(v);
        /* 照片挂的是临时 refId，保存后归位到真实 item.id */
        if (pending && pending.tempRefId && pending.current.length > 0) {
          try { await API.attachmentRebind('wardrobe', pending.tempRefId, saved.id); }
          catch { toast('照片归位失败，可在云盘里手动处理', 'error'); }
        }
      }
      if (pending) {
        for (const aid of pending.removedIds) {
          try { await API.attachmentDelete(aid); } catch { /* 照片删不掉不该挡住保存 */ }
        }
      }
      closeModal();
      await refreshWardrobe();
      toast(item ? '已更新' : '已新增', 'success');
    } catch (err) { handleError(err); }
  });
}

/* ============================================================
 * 标签表单
 * ============================================================ */
export function openWardrobeTagForm(id) {
  const tag = id ? ((WARDROBE || {}).tags || []).find(t => t.id === id) : null;
  const d = tag ? { ...tag } : { name: '', color: '#737b95', sort: 40 };

  openModal({
    title: tag ? '编辑标签' : '新增标签',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label>
          <input class="input" id="wt-name" value="${escapeHtml(d.name)}" placeholder="如：春装"></div>
        <div class="field"><label>排序</label>
          <input class="input num" type="number" id="wt-sort" value="${num(d.sort)}">
          <div class="muted small" style="margin-top:4px">越小越靠前（默认季节：夏 10 / 秋 20 / 冬 30）。</div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>
          <input class="input" type="color" id="wt-color" value="${escapeHtml(d.color || '#737b95')}" style="height:38px;padding:2px"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="wt-save">保存</button>`,
    onMount() {
      $('#wt-save').addEventListener('click', async () => {
        const v = {
          name: $('#wt-name').value.trim(),
          color: $('#wt-color').value,
          sort: num($('#wt-sort').value),
        };
        if (!v.name) return toast('请填写标签名', 'error');
        try {
          if (tag) await API.updateWardrobeTag(tag.id, v);
          else await API.createWardrobeTag(v);
          closeModal();
          await refreshWardrobe();
          toast(tag ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ============================================================
 * 照片区（与 forms/todo.js 同一套：选文件即传，保存后归位）
 * ============================================================ */
function mountAttachments(modal, prefix, item) {
  const list = $(`#${prefix}-attachment-list`, modal);
  const add = $(`#${prefix}-attachment-add`, modal);
  const input = $(`#${prefix}-attachment-input`, modal);
  if (!list || !add || !input) return;

  const tempRefId = item ? item.id : ('temp_' + Math.random().toString(36).slice(2, 10));
  const st = { tempRefId, current: [], removedIds: [], uploading: [] };
  /* 把状态挂在列表节点上，保存回调里再取一次 —— 不必在两个函数间传一堆引用。 */
  list._attachments = st;

  const render = () => {
    const done = st.current.map(a => `
      <span class="attachment-item">
        <span class="att-icon">🖼️</span>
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
        const att = await API.attachmentUpload(f, 'wardrobe', tempRefId, controller.signal);
        st.current.push(att);
      } catch (e) {
        if (e.name !== 'AbortError') toast(`照片「${f.name}」上传失败`, 'error');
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
    API.attachmentsList('wardrobe', item.id)
      .then(l => { st.current = Array.isArray(l) ? l : []; render(); })
      .catch(() => { /* 读不到就当没有照片，不挡保存 */ });
  }
}
