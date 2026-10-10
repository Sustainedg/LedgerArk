/* ============================================================
 * 资产表单的「自定义字段」区（字段名 + 类型 + 值，字段名由用户当场起）。
 *
 * 为什么不是「字段定义表 + 值表」两段式
 * ----------------------------------------
 * 那样字段就变成「要先建好才能填」—— 为了记一件东西得先去另一个地方把字段
 * 定义建出来，自由度立刻被砍一半，还得额外做一套目录管理 UI。用户要的就是
 * 「随便自定义」，所以**字段名在这一行里直接起**，后端存 JSON。
 *
 * 值一律存**字符串**：后端契约是 `dict[str, str]`（key ≤ 40 / value ≤ 200 /
 * 条目 ≤ 40，pydantic 直接把数组与嵌套对象判成 422）。
 *
 * 🚨 类型**只影响这一行的输入控件**，不落库（`custom_fields` 里只有名值对）。
 *    所以编辑态回填一律按「文本」还原：猜类型（像日期就套 date）会在用户
 *    根本没动过的时候把他的值改掉，那是比「类型丢了」更糟的错。
 *    「多选」类型 2026-10-10 按用户要求剔除：它产出的（顿号拼接的）一条字符串
 *    用「文本」照样能敲，专属的标签控件却要多养一套交互与样式 —— 类型不落库，
 *    老数据里那些「甲、乙、丙」编辑时自然落回文本，不需要任何迁移。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { ASSETS } from '../core/store.js';

/** 值控件类型。`money` 是后加的（2026-10-09）。 */
const TYPES = [
  { v: 'text', label: '文本' },
  { v: 'number', label: '数字' },
  { v: 'money', label: '金额' },
  { v: 'date', label: '日期' },
];

let _seq = 0;
const nextId = () => 'f' + (++_seq) + Math.random().toString(36).slice(2, 6);

const typeInputHTML = row => {
  const t = row.type === 'date' ? 'date'
    : (row.type === 'number' || row.type === 'money') ? 'number' : 'text';
  /* 金额与数字都用 0.01 步进：金额天然两位小数，数字偶尔也要小数，
     统一给 step 比给两个分支省事。 */
  const step = t === 'number' ? ' step="0.01"' : '';
  const ph = row.type === 'money' ? '元' : '';
  return `<input class="input af-v" data-af-value type="${t}"${step}
    value="${escapeHtml(row.value)}" placeholder="${escapeHtml(ph)}">`;
};

const rowHTML = row => `
  <div class="af-row" data-af-id="${row.id}">
    <input class="input af-k" data-af-name value="${escapeHtml(row.label)}"
      placeholder="字段名" maxlength="40" list="af-known">
    <select class="input af-t" data-af-type>
      ${TYPES.map(t => `<option value="${t.v}"${row.type === t.v ? ' selected' : ''}>${t.label}</option>`).join('')}
    </select>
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
 * @param {HTMLElement} box  外层容器（`.field`）
 * @param {object} [init]
 * @param {object} [init.item]  已有资产（编辑态）或 null
 * @returns {() => object} 取值函数：返回 `{ custom }`
 */
export function mountCustomFields(box, { item } = {}) {
  if (!box) return () => ({ custom: {} });
  const rows = [];
  const list = $('#ai-fields', box);
  if (!list) return () => ({ custom: {} });

  const addRow = row => {
    rows.push(row);
    list.insertAdjacentHTML('beforeend', rowHTML(row));
    return row;
  };

  const newRow = (label = '', type = 'text', value = '') =>
    addRow({ id: nextId(), label, type, value });

  /* 编辑态：把**已有值**回填成行，不还原成空行 ——
     否则用户看不到自己当初填了什么；而空行一保存就把值清掉了。 */
  if (item) {
    Object.entries(item.customFields || {}).forEach(([k, v]) => {
      if (v !== '' && v != null) newRow(k, 'text', String(v));
    });
  }

  const known = collectKnownFields();
  if (known.length) {
    const dl = document.createElement('datalist');
    dl.id = 'af-known';
    dl.innerHTML = known.map(n => `<option value="${escapeHtml(n)}"></option>`).join('');
    box.appendChild(dl);
  }

  /* 🚨 监听挂在 `box` 而不是 `list`：「+ 添加字段」在 `.af-bar` 里，
     它**不在** `#ai-fields`（.af-rows）内部 —— 挂在 list 上这个按钮点了没反应。 */
  box.addEventListener('click', e => {
    if (e.target.closest('[data-af-add]')) {
      newRow();
      const last = list.lastElementChild;
      if (last) { const f = last.querySelector('[data-af-name]'); if (f) f.focus(); }
      return;
    }
    const del = e.target.closest('[data-af-del]');
    if (del) {
      const id = del.closest('.af-row').dataset.afId;
      const i = rows.findIndex(r => r.id === id);
      if (i >= 0) rows.splice(i, 1);
      del.closest('.af-row').remove();
    }
  });

  /* 类型切换要换控件（text ⇄ date ⇄ number ⇄ money），所以重画这一行。 */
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
    const next = sel.value;
    row.type = next;
    /* 旧值多半不符合新控件格式，宁可清空也别塞一个无效值进去 */
    const badNumber = (next === 'number' || next === 'money') && old && Number.isNaN(Number(old));
    row.value = badNumber ? '' : old;
    node.outerHTML = rowHTML(row);
  });

  return () => {
    const custom = {};
    for (const row of rows) {
      const node = list.querySelector(`[data-af-id="${row.id}"]`);
      if (!node) continue;
      const nameEl = node.querySelector('[data-af-name]');
      const key = ((nameEl || {}).value || row.label || '').trim();
      const val = String(((node.querySelector('[data-af-value]') || {}).value) || '').trim();
      if (!val) continue;              // 留空不保存：开了一行没填，不该占位
      if (key) custom[key.slice(0, 40)] = val.slice(0, 200);
    }
    return { custom };
  };
}
