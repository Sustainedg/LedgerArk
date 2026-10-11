/* ============================================================
 * 模态表单：衣物（衣橱卡片）/ 类型 / 搭配（新增 / 编辑）。
 *
 * 🚨 这些表单**只打衣柜接口**：不生成流水、不动任何账户余额。想记一笔买衣服
 *    的支出请去流水页 —— 两件事刻意不联动（用户要求「衣柜数据不要和账户数据
 *    混在一起」）。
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
import { refreshWardrobe, wardrobeCoverUrl } from '../views/wardrobe.js';

/** 槽位 / 季节 / 状态字典的兜底 —— 与后端 `modules/wardrobe/domain/catalog.py`
 *  保持一致。正常情况下用的是 `GET /api/wardrobe` 下发的字典，
 *  这个只在极端情况（字典没下来）兜一把，避免下拉是空的。 */
const FALLBACK_SLOTS = [
  { value: 'top', label: '上装' }, { value: 'bottom', label: '下装' },
  { value: 'coat', label: '外套' }, { value: 'shoes', label: '鞋子' },
  { value: 'accessory', label: '配饰' },
];
const FALLBACK_SEASONS = [
  { value: 'spring', label: '春' }, { value: 'summer', label: '夏' },
  { value: 'autumn', label: '秋' }, { value: 'winter', label: '冬' },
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
 * 衣物表单（衣橱卡片：一张照片 + 字段）
 * ============================================================ */
export function openWardrobeItemForm(id, presetSlot) {
  const data = WARDROBE || {};
  const item = id ? (data.items || []).find(x => x.id === id) : null;
  const types = data.types || [];
  const slots = (data.slots && data.slots.length) ? data.slots : FALLBACK_SLOTS;
  const seasons = (data.seasons && data.seasons.length) ? data.seasons : FALLBACK_SEASONS;
  const statuses = (data.statuses && data.statuses.length) ? data.statuses : FALLBACK_STATUSES;

  const d = item ? { ...item } : {
    slot: presetSlot || 'top', typeId: '', name: '', material: '',
    seasons: [], storageLocation: '', status: 'in_use', note: '',
  };
  const chosenSeasons = new Set(d.seasons || []);

  /** 类型下拉跟着槽位走：只列当前槽位下的类型（重选槽位时刷新）。 */
  const typeOptions = (slot, cur) => {
    const list = types.filter(t => t.slot === slot);
    return `<option value="">未分类</option>` + list
      .map(t => `<option value="${t.id}" ${t.id === cur ? 'selected' : ''}>${escapeHtml(t.name)}</option>`)
      .join('');
  };

  openModal({
    title: item ? '编辑衣物' : '上传衣物',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field" style="grid-column:1/-1">
          <label>照片</label>
          <div class="attachment-area">
            <div class="attachment-list" id="wi-attachment-list"></div>
            <button type="button" class="btn attachment-add-btn" id="wi-attachment-add">+ 添加照片</button>
            <input type="file" id="wi-attachment-input" accept="image/*" multiple hidden>
          </div>
          <div class="muted small" style="margin-top:4px">照片存到云存储默认路径下的「电子衣柜」目录，上传后自动抠图并统一为正方形白底（规格在 ⚙ 衣柜设置里调整）。</div>
        </div>
        <div class="field"><label>槽位</label>
          <select class="select" id="wi-slot">${opts(slots, d.slot)}</select></div>
        <div class="field"><label>类型</label>
          <select class="select" id="wi-type">${typeOptions(d.slot, d.typeId)}</select>
          <div class="muted small" style="margin-top:4px">T恤 / 衬衫 / 运动鞋…在「衣柜设置」（⚙ 按钮）里维护，挂在槽位下。</div>
        </div>
        <div class="field"><label>名称</label>
          <input class="input" id="wi-name" value="${escapeHtml(d.name || '')}" placeholder="选填，如：藏青羊毛大衣"></div>
        <div class="field"><label>材质</label>
          <input class="input" id="wi-material" value="${escapeHtml(d.material || '')}" placeholder="选填，如：纯棉 / 头层牛皮"></div>
        <div class="field"><label>状态</label>
          <select class="select" id="wi-status">${opts(statuses, d.status)}</select></div>
        <div class="field"><label>存储位置</label>
          <input class="input" id="wi-storage" value="${escapeHtml(d.storageLocation || '')}" placeholder="如：主卧衣柜·第二层"></div>
        <div class="field" style="grid-column:1/-1">
          <label>所属季节</label>
          <div class="row" style="gap:8px;flex-wrap:wrap" id="wi-seasons">
            ${seasons.map(s => `<label class="badge" style="cursor:pointer;display:inline-flex;align-items:center;gap:6px">
              <input type="checkbox" data-season="${s.value}" ${chosenSeasons.has(s.value) ? 'checked' : ''}>
              ${escapeHtml(s.label)}季</label>`).join('')}
          </div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label>
          <textarea class="input" id="wi-note" rows="3" style="resize:vertical">${escapeHtml(d.note || '')}</textarea></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="wi-save">保存</button>`,
    onMount(modal) {
      mountAttachments(modal, 'wi', item);
      // 槽位切换 → 类型下拉重列（旧类型不属于新槽位，直接清掉选择）
      const slotSel = $('#wi-slot', modal);
      const typeSel = $('#wi-type', modal);
      if (slotSel && typeSel) slotSel.addEventListener('change', () => {
        typeSel.innerHTML = typeOptions(slotSel.value, null);
      });
      mountItemSave(item);
    },
  });
}

function mountItemSave(item) {
  const save = $('#wi-save');
  if (!save) return;
  save.addEventListener('click', async () => {
    const v = {
      slot: $('#wi-slot').value,
      typeId: $('#wi-type').value || null,
      name: $('#wi-name').value.trim(),
      material: $('#wi-material').value.trim(),
      seasons: Array.from(document.querySelectorAll('#wi-seasons [data-season]:checked')).map(x => x.dataset.season),
      storageLocation: $('#wi-storage').value.trim(),
      status: $('#wi-status').value,
      note: $('#wi-note').value,
    };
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
      toast(item ? '已更新' : '已上传', 'success');
    } catch (err) { handleError(err); }
  });
}

/* ============================================================
 * 类型表单（挂在槽位下的用户自建目录）
 * ============================================================ */
export function openWardrobeTypeForm(id, presetSlot) {
  const data = WARDROBE || {};
  const type = id ? (data.types || []).find(t => t.id === id) : null;
  const slots = (data.slots && data.slots.length) ? data.slots : FALLBACK_SLOTS;
  const d = type ? { ...type } : { name: '', slot: presetSlot || 'top', sort: 0 };

  openModal({
    title: type ? '编辑类型' : '新增类型',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label>
          <input class="input" id="wt-name" value="${escapeHtml(d.name)}" placeholder="如：T恤 / 运动鞋 / 项链"></div>
        <div class="field"><label>槽位</label>
          <select class="select" id="wt-slot">${opts(slots, d.slot)}</select></div>
        <div class="field"><label>排序</label>
          <input class="input num" type="number" id="wt-sort" value="${num(d.sort)}">
          <div class="muted small" style="margin-top:4px">越小越靠前。</div>
        </div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="wt-save">保存</button>`,
    onMount() {
      $('#wt-save').addEventListener('click', async () => {
        const v = {
          name: $('#wt-name').value.trim(),
          slot: $('#wt-slot').value,
          sort: num($('#wt-sort').value),
        };
        if (!v.name) return toast('请填写类型名', 'error');
        try {
          if (type) await API.updateWardrobeType(type.id, v);
          else await API.createWardrobeType(v);
          closeModal();
          await refreshWardrobe();
          toast(type ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ============================================================
 * 搭配编辑器：网格陈列框 + 右侧照片菜单（2026-10-11）
 *
 * 左侧是一块固定形状的「网格陈列框」：左列上装 / 下装同宽对齐、
 * 中列外套贯通两行、右列鞋子 + 配饰竖排各占半高 —— 新建时就是一块空白陈列框，
 * 点任意格子，
 * 右侧照片菜单自动切到对应槽位；点菜单里的照片即上格（配饰是
 * 多选，再点一下取消）。照片缩略图走 views 的封面缓存（带鉴权头）。
 * ============================================================ */
const WO_EMOJI = { top: '👕', bottom: '👖', coat: '🧥', shoes: '👟', accessory: '🧣' };
const WO_CELLS = [
  { key: 'topItemId', slot: 'top', label: '上装', area: 'top' },
  { key: 'bottomItemId', slot: 'bottom', label: '下装', area: 'bottom' },
  { key: 'shoesItemId', slot: 'shoes', label: '鞋子', area: 'shoes' },
  { key: 'coatItemId', slot: 'coat', label: '外套', area: 'coat' },
];

export function openWardrobeOutfitForm(id) {
  const data = WARDROBE || {};
  const outfit = id ? (data.outfits || []).find(o => o.id === id) : null;
  const items = data.items || [];
  const slots = (data.slots && data.slots.length) ? data.slots : FALLBACK_SLOTS;
  const itemById = itemId => items.find(i => i.id === itemId) || null;
  const itemName = i => i ? (i.name || i.typeName || '未命名') : '';

  const d = outfit ? { ...outfit } : { name: '' };
  /** 编辑器状态：四个固定位置（单选）+ 配饰（多选）。 */
  const sel = {
    topItemId: d.topItemId || '',
    bottomItemId: d.bottomItemId || '',
    shoesItemId: d.shoesItemId || '',
    coatItemId: d.coatItemId || '',
    accessoryIds: new Set(d.accessoryIds || []),
  };
  let menuSlot = outfit ? 'top' : 'top';   // 右侧菜单当前过滤的槽位（'' = 全部）

  /* ---------- 左侧：网格陈列框 ---------- */
  function cellHTML(cell) {
    const item = itemById(sel[cell.key]);
    if (item) {
      return `<div class="wo-cell pick" style="grid-area:${cell.area}" data-cell="${cell.slot}" title="点击在右侧更换">
        <div class="wo-cell-media"><img alt="" data-cover="${item.id}" data-cover-slot="${item.slot}"></div>
        <span class="wo-cell-tag">${cell.label} · ${escapeHtml(itemName(item))}</span>
        <button type="button" class="wo-cell-clear" data-clear="${cell.key}" title="清空这个位置">×</button>
      </div>`;
    }
    return `<div class="wo-cell empty pick" style="grid-area:${cell.area}" data-cell="${cell.slot}"
        title="点击在右侧选择${cell.label}">
      <span class="wo-cell-empty">${WO_EMOJI[cell.slot]}<i>${cell.label} · 点击选择</i></span>
    </div>`;
  }

  function accCellHTML() {
    const accs = [...sel.accessoryIds].map(itemById).filter(Boolean);
    if (!accs.length) {
      return `<div class="wo-cell empty pick" style="grid-area:acc" data-cell="accessory"
          title="点击在右侧选择配饰">
        <span class="wo-cell-empty">🧣<i>配饰 · 点击选择</i></span></div>`;
    }
    return `<div class="wo-cell acc pick" style="grid-area:acc" data-cell="accessory" title="点击增删配饰">
      <div class="wo-acc-list">${accs.map(a =>
        `<span class="wo-acc-thumb"><img alt="" data-cover="${a.id}" data-cover-slot="accessory"></span>`).join('')}</div>
      <span class="wo-cell-tag">配饰 ${accs.length}</span>
      <button type="button" class="wo-cell-clear" data-clear="__accs" title="清空全部配饰">×</button>
    </div>`;
  }

  const gridHTML = () =>
    `<div class="wo-grid">${WO_CELLS.map(cellHTML).join('')}${accCellHTML()}</div>`;

  /* ---------- 右侧：照片菜单（按槽位分组、可过滤） ---------- */
  function menuHTML() {
    const groups = slots
      .filter(s => !menuSlot || s.value === menuSlot)
      .map(s => ({ slot: s.value, label: s.label, list: items.filter(i => i.slot === s.value) }))
      .filter(g => g.list.length);
    const chips = [{ v: '', l: '全部' }, ...slots.map(s => ({ v: s.value, l: s.label }))];
    const card = i => {
      const on = WO_CELLS.some(c => sel[c.key] === i.id) || sel.accessoryIds.has(i.id);
      return `<div class="wo-menu-item ${on ? 'on' : ''}" data-pick="${i.id}" data-pick-slot="${i.slot}"
          title="${escapeHtml(itemName(i))}${i.typeName ? ' · ' + escapeHtml(i.typeName) : ''}">
        <img alt="" data-cover="${i.id}" data-cover-slot="${i.slot}">
        <span class="nm">${escapeHtml(itemName(i))}</span>
        ${on ? '<span class="tick">✓</span>' : ''}
      </div>`;
    };
    return `
      <div class="wo-menu-chips">${chips.map(c =>
        `<button type="button" class="badge ${menuSlot === c.v ? 'accent' : ''}"
          style="cursor:pointer" data-menu-slot="${c.v}">${c.l}</button>`).join('')}</div>
      <div class="wo-menu-list">
        ${groups.length ? groups.map(g => `
          <div>
            <div class="wo-menu-group-title">${WO_EMOJI[g.slot]} ${g.label}（${g.list.length}）</div>
            <div class="wo-menu-items" style="margin-top:6px">${g.list.map(card).join('')}</div>
          </div>`).join('')
        : `<div class="muted small" style="padding:12px 0">这个槽位还没有衣物 —— 先去「衣橱」上传。</div>`}
      </div>`;
  }

  /* ---------- 渲染 + 填封面 ---------- */
  function paint(hosts) {
    hosts.grid.innerHTML = gridHTML();
    hosts.menu.innerHTML = menuHTML();
    fillCovers(hosts);
  }

  async function fillCovers({ root }) {
    for (const img of root.querySelectorAll('img[data-cover]')) {
      const url = await wardrobeCoverUrl(img.dataset.cover);
      if (url) { img.src = url; continue; }
      // 没照片：用槽位 emoji 兜底，保持格子形状
      const ph = document.createElement('span');
      ph.className = 'ph';
      ph.textContent = WO_EMOJI[img.dataset.coverSlot] || '🧺';
      img.replaceWith(ph);
    }
  }

  openModal({
    title: outfit ? '编辑搭配 · 网格陈列' : '新建搭配 · 网格陈列',
    large: true,
    body: `
      <div class="field" style="margin-bottom:10px"><label>搭配名称</label>
        <input class="input" id="wo-name" value="${escapeHtml(d.name || '')}" placeholder="如：周末休闲"></div>
      <div class="wo-editor">
        <div class="wo-editor-left">
          <div id="wo-grid-host"></div>
          <div class="field" style="margin:0"><label>备注</label>
            <textarea class="input" id="wo-note" rows="2" style="resize:vertical">${escapeHtml(outfit?.note || '')}</textarea></div>
        </div>
        <div class="wo-menu" id="wo-menu-host"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="wo-save">保存搭配</button>`,
    onMount(modal) {
      const hosts = {
        grid: $('#wo-grid-host', modal),
        menu: $('#wo-menu-host', modal),
        root: modal,
      };
      paint(hosts);

      /* 事件委托挂两棵子树一次即可（innerHTML 换内容不丢监听器）。 */
      hosts.grid.addEventListener('click', e => {
        const clear = e.target.closest('[data-clear]');
        if (clear) {
          e.stopPropagation();
          const k = clear.dataset.clear;
          if (k === '__accs') sel.accessoryIds.clear();
          else sel[k] = '';
          paint(hosts);
          return;
        }
        const cell = e.target.closest('[data-cell]');
        if (cell) { menuSlot = cell.dataset.cell; paint(hosts); }
      });
      hosts.menu.addEventListener('click', e => {
        const chip = e.target.closest('[data-menu-slot]');
        if (chip) { menuSlot = chip.dataset.menuSlot; paint(hosts); return; }
        const pick = e.target.closest('[data-pick]');
        if (!pick) return;
        const item = itemById(pick.dataset.pick);
        if (!item) return;
        if (item.slot === 'accessory') {
          // 配饰多选：再点一下取消
          sel.accessoryIds.has(item.id)
            ? sel.accessoryIds.delete(item.id)
            : sel.accessoryIds.add(item.id);
        } else {
          // 上装 / 下装 / 鞋子 / 外套：照片直接上到自己槽位的格子
          const cell = WO_CELLS.find(c => c.slot === item.slot);
          sel[cell.key] = sel[cell.key] === item.id ? '' : item.id;
        }
        paint(hosts);
      });

      $('#wo-save', modal).addEventListener('click', async () => {
        const v = {
          name: $('#wo-name', modal).value.trim(),
          topItemId: sel.topItemId || null,
          bottomItemId: sel.bottomItemId || null,
          shoesItemId: sel.shoesItemId || null,
          coatItemId: sel.coatItemId || null,
          accessoryItemIds: [...sel.accessoryIds],
          note: $('#wo-note', modal).value,
        };
        if (!v.name) return toast('请填写搭配名称', 'error');
        try {
          if (outfit) await API.updateWardrobeOutfit(outfit.id, v);
          else await API.createWardrobeOutfit(v);
          closeModal();
          await refreshWardrobe();
          toast(outfit ? '已更新' : '已新增', 'success');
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
        render();
        /* 抠图 + 统一尺寸（衣柜专属规格，2026-10-11）。失败不挡上传 ——
           原图已落库，只是没被规格化，照片仍然可用。 */
        try {
          const norm = await API.wardrobeNormalize(att.id);
          Object.assign(att, norm);   // file_key / sizeBytes 换成处理后的元数据
        } catch {
          toast(`照片「${f.name}」自动处理失败，保留原图`, 'error');
        }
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
