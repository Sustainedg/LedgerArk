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

/* ============================================================
 * 全局 Esc 关闭弹窗
 * ------------------------------------------------------------
 * 🚨 **必须在这里做，不能靠各表单自觉**：`.modal-bg` 是 `position:fixed; inset:0`，
 *    弹窗一旦关不掉，它就把**整页**罩住 —— 用户的每一次点击都打在遮罩上，
 *    页面看着完好、点任何东西都「没反应」，而且完全看不出原因。
 *    （实测踩过：在「关联流水」弹窗里按 Esc → 弹窗不关 → 之后点资产卡片
 *    进不去详情页，侧栏也点不动，排查时完全看不出是弹窗挡住了。）
 *
 * ⚠️ 大图灯箱（`ui/gallery.js`）也监听 Esc 且挂在 body 上：它开着的时候
 *    **不要**顺手把底下的弹窗一起关掉 —— 那时用户想的是「关掉大图」。
 */
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  if (document.querySelector('.lightbox')) return;
  const root = $('#modal-root');
  if (root && root.children.length) closeModal();
});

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
