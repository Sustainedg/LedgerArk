/* ============================================================
 * 模态表单：资产（新增 / 编辑）与资产分类（新增 / 编辑）。
 *
 * 🚨 这些表单**只打资产接口**：购入价 `price` 是「当初花了多少钱」这个资产属性，
 *    保存后不会生成流水、不动任何账户余额。想记一笔支出请去流水页 —— 两件事
 *    刻意不联动（与电子衣柜同一条纪律）。
 *
 * 附件：走**既有附件机制**（`refType='asset'`），与衣柜 / 待办表单同一套流程 ——
 * 选文件立即上传，新建时挂到临时 `temp_xxx`，保存成功后 `rebind` 归位到真实 id。
 * 后端按 `storage.engine` 把它们落到云存储默认路径下的「资产管理」目录。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { ASSETS } from '../core/store.js';
import { refreshAssets } from '../views/assets.js';

/** 状态字典的兜底 —— 与后端 `modules/assets/domain/catalog.py` 保持一致。
 *  正常情况下用的是 `GET /api/assets` 下发的 `statuses`，
 *  这个只在极端情况（字典没下来）兜一把，避免下拉是空的。 */
const FALLBACK_STATUSES = [
  { value: 'in_use', label: '在用' },
  { value: 'idle', label: '闲置' },
  { value: 'disposed', label: '已处置' },
];

const opts = (list, cur) => (list || [])
  .map(o => `<option value="${o.value}" ${o.value === cur ? 'selected' : ''}>${escapeHtml(o.label)}</option>`)
  .join('');

/* ============================================================
 * 资产表单
 * ============================================================ */
export function openAssetItemForm(id) {
  const data = ASSETS || {};
  const item = id ? (data.items || []).find(x => x.id === id) : null;
  const cats = (data.categories || []);
  const statuses = (data.statuses && data.statuses.length) ? data.statuses : FALLBACK_STATUSES;

  const d = item ? { ...item } : {
    name: '', categoryId: (cats[0] || {}).id || '', status: 'in_use',
    acquiredAt: null, price: null, location: '', identifier: '', note: '',
  };
  const hasPrice = d.priceMinor || d.price;
  const priceStr = hasPrice ? String(d.price ?? '') : '';

  const catOpts = cats.length
    ? cats.map(c => `<option value="${c.id}" ${c.id === d.categoryId ? 'selected' : ''}>${escapeHtml((c.icon || '📦') + ' ' + c.name)}</option>`).join('')
    : '<option value="">（请先在「分类管理」里建一个分类）</option>';

  openModal({
    title: item ? '编辑资产' : '新增资产',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field" style="grid-column:1/-1"><label>名称</label>
          <input class="input" id="ai-name" value="${escapeHtml(d.name)}" placeholder="如：丰田凯美瑞 / 自住房"></div>
        <div class="field"><label>分类</label>
          <select class="select" id="ai-category">${catOpts}</select></div>
        <div class="field"><label>状态</label>
          <select class="select" id="ai-status">${opts(statuses, d.status)}</select></div>
        <div class="field"><label>购入日期</label>
          <input class="input" type="date" id="ai-acquired" value="${d.acquiredAt || ''}"></div>
        <div class="field"><label>购入价（元）</label>
          <input class="input num" type="number" step="0.01" min="0" id="ai-price" value="${escapeHtml(priceStr)}" placeholder="选填">
          <div class="muted small" style="margin-top:4px">只作资产展示，不会生成流水，也不进任何账面口径。</div>
        </div>
        <div class="field"><label>存放位置</label>
          <input class="input" id="ai-location" value="${escapeHtml(d.location)}" placeholder="如：家里 / 车库 / 老家"></div>
        <div class="field"><label>唯一标识</label>
          <input class="input" id="ai-identifier" value="${escapeHtml(d.identifier)}" placeholder="如：车牌号 / 序列号 / 产权证号"></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label>
          <textarea class="input" id="ai-note" rows="3" style="resize:vertical">${escapeHtml(d.note || '')}</textarea></div>
        <div class="field" style="grid-column:1/-1">
          <label>附件（照片 / 发票 / 产权证…）</label>
          <div class="attachment-area">
            <div class="attachment-list" id="ai-attachment-list"></div>
            <button type="button" class="btn attachment-add-btn" id="ai-attachment-add">+ 添加附件</button>
            <input type="file" id="ai-attachment-input" multiple hidden>
          </div>
          <div class="muted small" style="margin-top:4px">附件存到云存储默认路径下的「资产管理」目录。</div>
        </div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ai-save">保存</button>`,
    onMount(modal) { mountAttachments(modal, 'ai', item); mountItemSave(item); },
  });
}

function mountItemSave(item) {
  const save = $('#ai-save');
  if (!save) return;
  save.addEventListener('click', async () => {
    const rawPrice = $('#ai-price').value.trim();
    const v = {
      name: $('#ai-name').value.trim(),
      categoryId: $('#ai-category').value,
      status: $('#ai-status').value,
      acquiredAt: $('#ai-acquired').value || null,
      // 空串 = 清空购入价（PATCH 的「我要把它去掉」语义，后端把 null 归零）
      price: rawPrice === '' ? null : rawPrice,
      location: $('#ai-location').value.trim(),
      identifier: $('#ai-identifier').value.trim(),
      note: $('#ai-note').value,
    };
    if (!v.name) return toast('请填写名称', 'error');
    if (!v.categoryId) return toast('请先选择分类', 'error');
    try {
      const host = $('#ai-attachment-list');
      const pending = host ? host._attachments : null;
      let saved;
      if (item) {
        saved = await API.updateAssetItem(item.id, v);
      } else {
        saved = await API.createAssetItem(v);
        /* 附件挂的是临时 refId，保存后归位到真实 item.id */
        if (pending && pending.tempRefId && pending.current.length > 0) {
          try { await API.attachmentRebind('asset', pending.tempRefId, saved.id); }
          catch { toast('附件归位失败，可在云盘里手动处理', 'error'); }
        }
      }
      if (pending) {
        for (const aid of pending.removedIds) {
          try { await API.attachmentDelete(aid); } catch { /* 附件删不掉不该挡住保存 */ }
        }
      }
      closeModal();
      await refreshAssets();
      toast(item ? '已更新' : '已新增', 'success');
    } catch (err) { handleError(err); }
  });
}

/* ============================================================
 * 分类表单
 * ============================================================ */
export function openAssetCategoryForm(id) {
  const cat = id ? ((ASSETS || {}).categories || []).find(c => c.id === id) : null;
  const d = cat ? { ...cat } : { name: '', icon: '📦', color: '#737b95', sort: 70 };

  openModal({
    title: cat ? '编辑分类' : '新增分类',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label>
          <input class="input" id="ac-name" value="${escapeHtml(d.name)}" placeholder="如：乐器 / 手表"></div>
        <div class="field"><label>图标（一个 emoji）</label>
          <input class="input" id="ac-icon" value="${escapeHtml(d.icon || '📦')}" placeholder="📦" maxlength="4"></div>
        <div class="field"><label>排序</label>
          <input class="input num" type="number" id="ac-sort" value="${num(d.sort)}">
          <div class="muted small" style="margin-top:4px">越小越靠前（默认分类按 房产 10 → 其他 60）。</div>
        </div>
        <div class="field"><label>颜色</label>
          <input class="input" type="color" id="ac-color" value="${escapeHtml(d.color || '#737b95')}" style="height:38px;padding:2px"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ac-save">保存</button>`,
    onMount() {
      $('#ac-save').addEventListener('click', async () => {
        const v = {
          name: $('#ac-name').value.trim(),
          icon: $('#ac-icon').value.trim() || '📦',
          color: $('#ac-color').value,
          sort: num($('#ac-sort').value),
        };
        if (!v.name) return toast('请填写分类名', 'error');
        try {
          if (cat) await API.updateAssetCategory(cat.id, v);
          else await API.createAssetCategory(v);
          closeModal();
          await refreshAssets();
          toast(cat ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ============================================================
 * 附件区（与 forms/wardrobe.js / forms/todo.js 同一套：选文件即传，保存后归位）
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
        const att = await API.attachmentUpload(f, 'asset', tempRefId, controller.signal);
        st.current.push(att);
      } catch (e) {
        if (e.name !== 'AbortError') toast(`附件「${f.name}」上传失败`, 'error');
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
    API.attachmentsList('asset', item.id)
      .then(l => { st.current = Array.isArray(l) ? l : []; render(); })
      .catch(() => { /* 读不到就当没有附件，不挡保存 */ });
  }
}
