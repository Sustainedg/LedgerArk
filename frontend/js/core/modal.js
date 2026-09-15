/* ============================================================
 * 模态框骨架与配色行控件。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { META } from '../core/store.js';

/* ============================================================
 * 六、Modal 与表单片段
 * ============================================================ */
export function openModal({ title, body, footer, large = false, onMount }) {
  const root = $('#modal-root');
  root.innerHTML = `
    <div class="modal-bg">
      <div class="modal ${large ? 'large' : ''}" data-modal>
        <div class="modal-h">
          <h3>${escapeHtml(title)}</h3>
          <button class="iconbtn close" data-close><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg></button>
        </div>
        <div class="modal-b">${body}</div>
        ${footer ? `<div class="modal-f">${footer}</div>` : ''}
      </div>
    </div>`;
  const bg = root.querySelector('.modal-bg');
  bg.addEventListener('mousedown', e => { bg._downOnBg = (e.target === bg); });
  bg.addEventListener('click', e => {
    if (e.target === bg) { closeModal(); return; }
    if (e.target.closest('[data-close]') && bg._downOnBg === false) closeModal();
  });
  if (onMount) onMount(bg);
}

export function closeModal() { $('#modal-root').innerHTML = ''; }

export function colorRow(name, value) {
  return `<div class="swatch-row" data-color="${name}">
    ${META.tagColors.map(c => `<button type="button" style="background:${c};${c === value ? 'outline:2px solid var(--text);outline-offset:1px' : ''}" data-c="${c}"></button>`).join('')}
  </div>`;
}

export function bindColorRow(scope, name, defaultColor) {
  const wrap = scope.querySelector(`[data-color="${name}"]`);
  wrap.addEventListener('click', e => {
    const b = e.target.closest('[data-c]'); if (!b) return;
    wrap.querySelectorAll('[data-c]').forEach(x => x.style.outline = '');
    b.style.outline = '2px solid var(--text)'; b.style.outlineOffset = '1px';
    wrap.dataset.value = b.dataset.c;
  });
  wrap.dataset.value = defaultColor;
  return () => wrap.dataset.value || defaultColor;
}

/** 买入 / 卖出表单的那个「类型」下拉：**非现金标的**（债券 / 基金 / 股票 / 期货…）。
 *  选项由后端下发（`META.securityKinds`，由 `instrument_kinds` 目录过滤掉现金得到）——
 *  前端不再自己按 `kind !== 'currency'` 过滤一遍，加一种标的类型不会漏改这里。 */
