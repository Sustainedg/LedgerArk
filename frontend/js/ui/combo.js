/* ============================================================
 * 联想输入框（combo）：一个文本框 + 一块浮层建议列表。
 * ------------------------------------------------------------
 * 为什么不用原生 <datalist>：datalist 的候选只能「按 value 过滤」，
 * 拿不到「已选 / 未选」这类状态（同一个标签选了之后没法变灰），
 * 也无法在列表里区分「这是已有的」和「这是你刚敲的、要新建的」。
 * 而「记一笔」的交易对象与标签恰恰都需要后两件事：
 *   ① 已存在的项点一下就选中，且选中的要显示出来；
 *   ② 敲进去的名字如果库里没有，**当场就能看出这是要新建的**。
 * 所以这里自绘浮层。原生 datalist 仍留在「标的代码」上（那里只要建议值）。
 *
 * 用法（两处共用，见 forms/tx-form.js）：
 *   const combo = createCombo({ input, list, getItems, onPick });
 *   combo.setValue(name);      // 回填（编辑模式，**不**触发 onPick）
 *   combo.getValue();          // 取当前输入框里的文字
 *   combo.pick(item);          // 以「程序选中」的方式落一条候选
 *
 * ⚠️ 组件**只管交互，不管落库**。新建的标签 / 交易对象在调用方保存成功前
 *    只是前端状态 —— 后端什么时候建由调用方决定。
 * ============================================================ */
import { escapeHtml } from '../core/dom.js';

/** 候选的默认渲染：色块（可选）+ 名字 + 副标题（可选）+ 「新建」角标。 */
function itemHTML(item, { query }) {
  const isNew = !!item.__new;
  return `<div class="combo-item${isNew ? ' is-new' : ''}${item.picked ? ' is-picked' : ''}" data-combo-idx="${item.idx}">
    ${item.color ? `<span class="swatch" style="background:${escapeHtml(item.color)}"></span>` : ''}
    <span class="combo-item-name">${escapeHtml(item.name)}</span>
    ${item.hint ? `<span class="combo-item-hint">${escapeHtml(item.hint)}</span>` : ''}
    ${item.picked ? '<span class="combo-item-hint">已选</span>' : ''}
    ${isNew ? `<span class="combo-item-new">新建「${escapeHtml(query)}」</span>` : ''}
  </div>`;
}

/**
 * 挂一个联想框。
 * @param {object} o
 * @param {HTMLElement} o.input        文本框
 * @param {HTMLElement} o.list         浮层容器（紧跟 input 的一个 div）
 * @param {() => Array} o.getItems     候选源：`{ name, hint?, color?, picked? }`
 * @param {(item) => void} o.onPick    点中一个候选（含新建项）时回调
 * @param {boolean} [o.allowCreate]    库里没有这个名字时是否给「新建」项（默认 true）
 * @param {boolean} [o.clearOnPick]    选中后是否清空输入框（标签框要，交易对象不要）
 * @param {number} [o.max]             最多显示多少条（默认 60）
 */
export function createCombo({ input, list, getItems, onPick, allowCreate = true, clearOnPick = false, max = 60 }) {
  if (!input || !list) throw new Error('createCombo 需要 input 与 list 两个元素');

  let items = [];      // 本轮渲染出来的候选（`__new` 项也在内）
  let cursor = -1;     // 键盘高亮下标
  let open = false;

  function close() {
    open = false;
    cursor = -1;
    list.hidden = true;
    list.innerHTML = '';
  }

  function markCursor() {
    Array.from(list.children).forEach((el, i) => el.classList.toggle('cursor', i === cursor));
  }

  /** 渲染候选列表。空查询 ⇒ 列出全部（聚焦即全量）。 */
  function paint(q = '') {
    const pool = (getItems() || []).slice(0, 500);
    const lower = q.toLowerCase();
    const hit = q ? pool.filter(x => String(x.name).toLowerCase().includes(lower)) : pool;
    items = hit.slice(0, max).map((x, i) => ({ ...x, idx: i }));

    /* 库里没有这个名字 ⇒ 追加一条「新建」项。敲了「星巴克」而库里只有
       「星巴克臻选店」时，这里会同时给出「选已有的」与「新建」两条路，
       由用户决定，而不是替他猜。 */
    if (allowCreate && q && !pool.some(x => String(x.name).toLowerCase() === lower)) {
      items.push({ idx: items.length, name: q, __new: true });
    }

    if (!items.length) { close(); return; }
    /* 默认高亮第一条**非新建**项：回车优先选「已存在的那个」，
       新建得再敲一次回车 —— 少写代码和少建垃圾数据之间，先保后者。 */
    cursor = items.findIndex(x => !x.__new);
    if (cursor < 0) cursor = 0;
    list.innerHTML = items.map(x => itemHTML(x, { query: q })).join('');
    list.hidden = false;
    open = true;
    markCursor();
    /* 弹窗是 `overflow:auto` 的滚动容器，浮层又是绝对定位 ⇒ 贴着输入框下方
       但在可视区之外时会被裁掉。滚进视野（只滚最小距离）即可，
       否则「输入框在弹窗底部 + 往下弹列表」会看到列表被切掉半截。 */
    try { list.scrollIntoView({ block: 'nearest' }); } catch (e) { /* 老浏览器忽略 */ }
  }

  function move(delta) {
    if (!open || !items.length) return;
    cursor = (cursor + delta + items.length) % items.length;
    markCursor();
  }

  /** 提交第 i 条候选。回车 / 点击都走这里。 */
  function choose(i) {
    const it = items[i];
    if (!it) return;
    close();
    if (clearOnPick) input.value = ''; else input.value = it.name;
    onPick({ ...it });
  }

  /** 外部回填：只改输入框，**不**触发 onPick（否则编辑模式一打开就误建一条）。 */
  const setValue = v => { input.value = v == null ? '' : String(v); };
  const getValue = () => input.value.trim();

  input.addEventListener('focus', () => paint(getValue()));
  input.addEventListener('input', () => paint(getValue()));
  input.addEventListener('blur', () => setTimeout(close, 120));

  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (!open) paint(getValue()); else move(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); if (open) move(-1); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      if (!open) paint(getValue());      // 没开先开：Enter 至少不该什么都不发生
      choose(cursor);
    } else if (e.key === 'Escape') { close(); }
  });

  list.addEventListener('mousedown', e => {
    const el = e.target.closest('[data-combo-idx]');
    if (!el) return;
    /* mousedown 先于 blur：这里 preventDefault 掉默认失焦，否则 blur 里的
       setTimeout(close) 会先把 innerHTML 清空，click 落在已消失的元素上 ⇒ 点不动。 */
    e.preventDefault();
    choose(Number(el.dataset.comboIdx));
  });

  return { getValue, setValue, focus, close, pick: choose, isOpen: () => open };
}

/**
 * 解析「标签输入」里的一批名字：按中英文逗号 / 分号 / 顿号切开。
 * 🚨 **不能按空白切** —— 标签名本身允许含空格（`car loan`），
 *    只有明确的分隔符才算分隔。
 */
export function splitTagInput(s) {
  return String(s || '')
    .split(/[,，;；、]+/)
    .map(x => x.trim())
    .filter(Boolean);
}
