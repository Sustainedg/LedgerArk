/* ============================================================
 * 资产表单的「自定义字段」区（名字 + 值，字段名由用户当场起）。
 *
 * 为什么不是「字段定义表 + 值表」两段式
 * ----------------------------------------
 * 那样字段就变成「要先建好才能填」—— 为了记一件东西得先去另一个地方把字段
 * 定义建出来，自由度立刻被砍一半，还得额外做一套目录管理 UI。用户要的就是
 * 「随便自定义」，所以**字段名在这一行里直接起**，后端存 JSON。
 *
 * 🚨 四个「常用」快捷项是特例，别把它们当普通自定义字段：
 * 购入价 / 状态 / 存放位置 / 车牌号 映射回后端**结构化列**，因为它们已经有功能
 * 在用（购入价进 KPI 合计、状态进列表筛选、位置与标识显示在卡片上）。
 * 让它们退化成普通自定义字段，这三处会一起变空 —— 功能是悄悄丢掉的。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { ASSETS } from '../core/store.js';

/** 值控件类型。三种够用了，再多就该让用户去自定义字段而不是加控件类型。 */
const TYPES = [
  { v: 'text', label: '文本' },
  { v: 'number', label: '数字' },
  { v: 'date', label: '日期' },
];

/** 快捷项 -> 结构化字段。`kind` 在保存时把值分流到 payload 的对应字段。 */
/** 字典没到时的兜底，与后端 `modules/assets/domain/catalog.py` 逐字一致。 */
const FALLBACK_STATUS = [
  { value: 'in_use', label: '在用' },
  { value: 'idle', label: '闲置' },
  { value: 'disposed', label: '已处置' },
];

const QUICK = {
  price: { label: '购入价', type: 'number', hint: '会计入「购入价合计」' },
  status: { label: '状态', type: 'status', hint: '在用 / 闲置 / 已处置' },
  location: { label: '存放位置', type: 'text', hint: '' },
  identifier: { label: '车牌号 / 唯一标识', type: 'text', hint: '' },
};

let _seq = 0;
const nextId = () => 'f' + (++_seq) + Math.random().toString(36).slice(2, 6);

const typeInputHTML = row => {
  if (row.type === 'status') {
    /* 状态字典由后端 `GET /api/assets` 下发（`statuses`），**不在这里硬编码** ——
       否则后端加一个状态就会漏改前端一处，而漏改的表现是「选项少了但没人报错」。 */
    const list = (row.statuses || []).length ? row.statuses : FALLBACK_STATUS;
    return `<select class="input af-v" data-af-value>${list.map(o =>
      `<option value="${escapeHtml(o.value)}"${row.value === o.value ? ' selected' : ''}>${escapeHtml(o.label)}</option>`
    ).join('')}</select>`;
  }
  const t = row.type === 'number' ? 'number' : row.type === 'date' ? 'date' : 'text';
  const step = row.type === 'number' ? ' step="0.01"' : '';
  return `<input class="input af-v" data-af-value type="${t}"${step}
    value="${escapeHtml(row.value)}" placeholder="${escapeHtml(row.placeholder || '')}">`;
};

const rowHTML = row => `
  <div class="af-row" data-af-id="${row.id}">
    ${row.kind === 'custom'
      ? `<input class="input af-k" data-af-name value="${escapeHtml(row.label)}"
           placeholder="字段名" maxlength="40" list="af-known">
         <select class="input af-t" data-af-type>
           ${TYPES.map(t => `<option value="${t.v}"${row.type === t.v ? ' selected' : ''}>${t.label}</option>`).join('')}
         </select>`
      : `<span class="af-k af-k-fixed">${escapeHtml(row.label)}${
          row.hint ? `<em class="af-hint">${escapeHtml(row.hint)}</em>` : ''}</span>
         <input type="hidden" data-af-type value="${escapeHtml(row.type)}">`}
    ${typeInputHTML(row)}
    <button type="button" class="af-x" data-af-del title="删除这个字段">✕</button>
  </div>`;

/** 已有资产里用过的字段名（从 store 聚合，最多 30 个）—— 给字段名一个 datalist。 */
function collectKnownFields() {
  const out = [];
  for (const it of ((ASSETS || {}).items || [])) {
    for (const k of Object.keys(it.customFields || {})) {
      if (k && !out.includes(k)) out.push(k);
    }
    if (out.length >= 30) return out;
  }
  return out;
}

/**
 * 挂上自定义字段区。
 * @param {HTMLElement} box  外层容器���`.field`）
 * @param {object} [init]
 * @param {object} [init.item]  已有资产（编辑态）或 null
 * @returns {() => object} 取值函数：返回 `{ price, status, location, identifier, custom }`
 */
export function mountCustomFields(box, { item, statuses } = {}) {
  if (!box) return () => ({});
  const rows = [];
  const list = $('#ai-fields', box);
  if (!list) return () => ({});

  const addRow = row => {
    rows.push(row);
    list.insertAdjacentHTML('beforeend', rowHTML(row));
    return row;
  };

  /** 快捷项：已存在就聚焦它（别加出两行同名的），否则新增。 */
  const addQuick = kind => {
    const found = rows.find(r => r.kind === kind);
    if (found) {
      const el = list.querySelector(`[data-af-id="${found.id}"] [data-af-value]`);
      if (el) { el.focus(); if (el.select) el.select(); }
      return;
    }
    const q = QUICK[kind];
    const d = item || {};
    const value = kind === 'price'
      ? (d.priceMinor || d.price ? String(d.price ?? '') : '')
      : kind === 'status' ? (d.status || 'in_use')
      : kind === 'location' ? (d.location || '')
      : (d.identifier || '');
    addRow({
      id: nextId(), kind, label: q.label, type: q.type, hint: q.hint || '', statuses,
      placeholder: kind === 'price' ? '元' : kind === 'location' ? '如 家里 / 车库' : '',
      value,
    });
  };

  /* 编辑态：把**已有值**回填成行，不还原成空行 ——
     否则用户看不到自己当初填了什么；而空行一保存就把值清掉了。 */
  if (item) {
    ['price', 'status', 'location', 'identifier'].forEach(k => {
      const d = item;
      const has = k === 'price' ? !!(d.priceMinor || d.price)
        : k === 'status' ? !!(d.status && d.status !== 'in_use')
        : !!(d[k] && String(d[k]).trim());
      if (has) addQuick(k);
    });
    Object.entries(item.customFields || {}).forEach(([k, v]) => {
      if (v !== '' && v != null) addRow({ id: nextId(), kind: 'custom', label: k, type: 'text', value: String(v) });
    });
  }

  const known = collectKnownFields();
  if (known.length) {
    const dl = document.createElement('datalist');
    dl.id = 'af-known';
    dl.innerHTML = known.map(n => `<option value="${escapeHtml(n)}"></option>`).join('');
    box.appendChild(dl);
  }

  /* 🚨 监听挂在 `box` 而不是 `list`：「+ 添加字段」与常用快捷项在 `.af-bar` 里，
     它们**不在** `#ai-fields`（.af-rows）内部 —— 挂在 list 上这两个按钮点了没反应。 */
  box.addEventListener('click', e => {
    const add = e.target.closest('[data-af-add]');
    if (add) {
      addRow({ id: nextId(), kind: 'custom', label: '', type: 'text', value: '' });
      const last = list.lastElementChild;
      if (last) { const f = last.querySelector('[data-af-name]'); if (f) f.focus(); }
      return;
    }
    const quick = e.target.closest('[data-af-quick]');
    if (quick) return addQuick(quick.dataset.afQuick);
    const del = e.target.closest('[data-af-del]');
    if (del) {
      const id = del.closest('.af-row').dataset.afId;
      const i = rows.findIndex(r => r.id === id);
      if (i >= 0) rows.splice(i, 1);
      del.closest('.af-row').remove();
    }
  });

  /* 类型切换要换控件（text <-> date <-> number），所以重画这一行。 */
  list.addEventListener('change', e => {
    const sel = e.target.closest('[data-af-type]');
    if (!sel || sel.tagName !== 'SELECT') return;
    const node = sel.closest('.af-row');
    const row = rows.find(r => r.id === node.dataset.afId);
    if (!row) return;
    /* 🚨 **先把 DOM 里当前的字段名与值读回来**再重画。``node.outerHTML =`` 会整行
       替换，重画用的还是 row 里的旧值 —— 于是「先填字段名 → 再切类型」这种
       最自然的操作顺序，会把刚敲进去的字段名悄悄抹掉，保存时字段就没了。
       （实测踩过：填「品牌」→ 切类型 → 保存，卡片上什么都没有。） */
    const nameEl = node.querySelector('[data-af-name]');
    if (nameEl) row.label = nameEl.value;
    const valEl = node.querySelector('[data-af-value]');
    const old = valEl ? String(valEl.value || '') : (row.value || '');
    row.type = sel.value;
    /* 旧值多半不符合新控件格式，宁可清空也别塞一个无效值进去 */
    row.value = (row.type === 'number' && old && Number.isNaN(Number(old))) ? '' : old;
    node.outerHTML = rowHTML(row);
  });

  return () => {
    const out = { price: null, status: 'in_use', location: '', identifier: '', custom: {} };
    for (const row of rows) {
      const node = list.querySelector(`[data-af-id="${row.id}"]`);
      if (!node) continue;
      const raw = (node.querySelector('[data-af-value]') || {}).value || '';
      const val = String(raw).trim();
      if (!val) continue;              // 留空不保存：开了一行没填，不该占位
      if (row.kind === 'price') out.price = val;
      else if (row.kind === 'status') out.status = val;
      else if (row.kind === 'location') out.location = val;
      else if (row.kind === 'identifier') out.identifier = val;
      else {
        const nameEl = node.querySelector('[data-af-name]');
        const key = ((nameEl || {}).value || row.label || '').trim();
        if (key) out.custom[key.slice(0, 40)] = val.slice(0, 200);
      }
    }
    return out;
  };
}
