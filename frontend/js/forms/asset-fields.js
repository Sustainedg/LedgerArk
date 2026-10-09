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
 * 条目 ≤ 40，pydantic 直接把数组与嵌套对象判成 422）。所以「多选」在前端拼成
 * 「甲、乙、丙」一串再存 —— 为了多选去把后端那列改成 JSON 数组，不值当。
 *
 * 🚨 类型**只影响这一行的输入控件**，不落库（`custom_fields` 里只有名值对）。
 *    所以编辑态回填一律按「文本」还原：猜类型（像日期就套 date）会在用户
 *    根本没动过的时候把他的值改掉，那是比「类型丢了」更糟的错。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { ASSETS } from '../core/store.js';
import { splitTagInput } from '../ui/combo.js';

/** 值控件类型。`money` / `multi` 是后加的（2026-10-09）。 */
const TYPES = [
  { v: 'text', label: '文本' },
  { v: 'number', label: '数字' },
  { v: 'money', label: '金额' },
  { v: 'date', label: '日期' },
  { v: 'multi', label: '多选' },
];

/* 多选的存储：拼成一条字符串（后端 value 上限 200 字）。10 个 20 字的标签
   拼起来正好压在坎上，所以单个标签与标签个数都在这里兜住，别指望用户自己算。 */
const TAG_MAX = 20;
const TAGS_MAX = 10;
const TAG_SEP = '、';

let _seq = 0;
const nextId = () => 'f' + (++_seq) + Math.random().toString(36).slice(2, 6);

/** 清洗一批标签：去重、截长、限量。 */
function normTags(list) {
  const out = [];
  for (const raw of list || []) {
    const t = String(raw == null ? '' : raw).trim().slice(0, TAG_MAX);
    if (t && !out.includes(t)) out.push(t);
    if (out.length >= TAGS_MAX) break;
  }
  return out;
}

const tagsHTML = tags => (tags || []).map(t =>
  `<span class="pill static af-pill" data-af-tag="${escapeHtml(t)}">${escapeHtml(t)}<span class="x" data-af-tag-del title="移除这个选项">×</span></span>`
).join('');

/** 多选这一行的值控件：已选项是 pill，右边一个输入框接着往下敲。
 *  ⚠️ 输入框**不能**复用 `.af-v`（`flex:1` 是给「横排一行」用的）——
 *     这里外层是竖排容器，`flex:1` 会让它去抢高度。 */
function multiHTML(tags) {
  return `<div class="af-multi" data-af-multi>
    <div class="pill-row af-multi-tags" data-af-multi-tags>${tagsHTML(tags)}</div>
    <input class="input af-multi-in" data-af-multi-in autocomplete="off" maxlength="60"
      placeholder="输入后回车添加，可用逗号分隔">
  </div>`;
}

const typeInputHTML = row => {
  if (row.type === 'multi') return multiHTML(row.multi);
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

/** 一行多选当前的值：已点亮的标签 + 输入框里还没按回车的那几个字。
 *  ⚠️ 保存时也要走这里 —— 用户敲完直接点保存是很自然的操作，
 *    只认「已变成 pill 的」会把它悄悄丢掉。 */
function multiValues(node) {
  const tags = Array.from(node.querySelectorAll('[data-af-tag]')).map(el => el.dataset.afTag || '');
  const input = node.querySelector('[data-af-multi-in]');
  return normTags(tags.concat(splitTagInput(input ? input.value : '')));
}

function paintTags(node, tags) {
  const box = node.querySelector('[data-af-multi-tags]');
  if (box) box.innerHTML = tagsHTML(tags);
}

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
    addRow({ id: nextId(), label, type, value, multi: [] });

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
    /* 多选里某个标签的 × */
    const tagDel = e.target.closest('[data-af-tag-del]');
    if (tagDel) {
      const node = tagDel.closest('.af-row');
      const gone = tagDel.closest('[data-af-tag]');
      paintTags(node, multiValues(node).filter(t => t !== (gone ? gone.dataset.afTag : '')));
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

  /* 多选输入框：回车 / 逗号 / 分号 / 顿号都算「这个标签敲完了」。
     空输入框按退格 = 删掉最后一个标签（与常见标签输入一致）。 */
  list.addEventListener('keydown', e => {
    const input = e.target.closest('[data-af-multi-in]');
    if (!input) return;
    const node = input.closest('.af-row');
    if (e.key === 'Enter' || /[,，;；、]/.test(e.key)) {
      e.preventDefault();
      paintTags(node, multiValues(node));
      input.value = '';
    } else if (e.key === 'Backspace' && !input.value) {
      const left = multiValues(node);
      if (left.length) { left.pop(); paintTags(node, left); }
    }
  });
  /* ⚠️ 刻意**不**在 blur 时把输入框里的字收成 pill：`innerHTML` 重画会把标签上
     的 `×` 一并销毁，而 blur 早于 click —— 输入框有焦点时点 `×` 会先触发重画，
     按钮就没了，那一下点不动。没按回车的字由 `multiValues` 在保存 / 切类型时收，
     值不会丢。 */

  /* 类型切换要换控件（text ⇄ date ⇄ number ⇄ money ⇄ multi），所以重画这一行。 */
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
    let old = '';
    if (row.type === 'multi') {
      row.multi = multiValues(node);
      old = row.multi.join(TAG_SEP);
    } else {
      const valEl = node.querySelector('[data-af-value]');
      old = valEl ? String(valEl.value || '') : (row.value || '');
    }
    const next = sel.value;
    row.type = next;
    /* 旧值多半不符合新控件格式，宁可清空也别塞一个无效值进去 */
    const badNumber = (next === 'number' || next === 'money') && old && Number.isNaN(Number(old));
    row.value = badNumber ? '' : old;
    /* 切进多选：把原来那条值按分隔符拆成几个标签；切出多选：拼回一条字符串 */
    row.multi = next === 'multi' ? normTags(splitTagInput(old)) : [];
    node.outerHTML = rowHTML(row);
  });

  return () => {
    const custom = {};
    for (const row of rows) {
      const node = list.querySelector(`[data-af-id="${row.id}"]`);
      if (!node) continue;
      const nameEl = node.querySelector('[data-af-name]');
      const key = ((nameEl || {}).value || row.label || '').trim();
      const val = row.type === 'multi'
        ? multiValues(node).join(TAG_SEP)
        : String(((node.querySelector('[data-af-value]') || {}).value) || '').trim();
      if (!val) continue;              // 留空不保存：开了一行没填，不该占位
      if (key) custom[key.slice(0, 40)] = val.slice(0, 200);
    }
    return { custom };
  };
}