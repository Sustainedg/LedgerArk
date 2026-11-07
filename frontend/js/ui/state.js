/* ============================================================
 * 共享状态片段：loading / empty / error / partial / disabled
 * ------------------------------------------------------------
 * LA-UI-03 起，登录、总览、流水等高频页面统一从这里取状态骨架，
 * 避免每个视图再手写一份 `.empty`。本文件只做展示，不取数、不做业务判断：
 *   - 文案由调用方给（错误信息仍来自后端信封）；
 *   - 重试/返回只是按钮，行为由调用方绑定；
 *   - 颜色/间距/圆角全部消费 design token（--c-* / --sp-* / --r-*）。
 * ============================================================ */
import { escapeHtml } from '../core/dom.js';

const ICONS = {
  empty: '<path d="M4 7h16v12H4z"/><path d="M8 7V5h8v2"/><path d="M9 12h6"/>',
  error: '<circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5v.01"/>',
  partial: '<path d="M12 3l9 16H3z"/><path d="M12 9v4M12 16.5v.01"/>',
  disabled: '<rect x="4" y="10" width="16" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  loading: '',
};

/** 可复用的状态块。
 *  kind: empty | error | partial | disabled | loading
 *  `action` 是**可信的**按钮/链接 HTML（调用方负责文案与 data-* 属性）。
 *  错误态使用 role=alert + assertive，其余使用 status/polite；
 *  不把视觉状态只交给颜色：图标 + 标题 + 说明文字同时存在。 */
export function stateHTML({ kind = 'empty', title = '', desc = '', action = '', compact = false } = {}) {
  const role = kind === 'error' ? 'alert' : 'status';
  const live = kind === 'error' ? 'assertive' : 'polite';
  const icon = ICONS[kind] || ICONS.empty;
  return `<div class="state state-${kind}${compact ? ' state-compact' : ''}" role="${role}" aria-live="${live}">
    ${icon ? `<svg class="state-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">${icon}</svg>` : ''}
    ${title ? `<div class="state-title">${escapeHtml(title)}</div>` : ''}
    ${desc ? `<p class="state-desc">${escapeHtml(desc)}</p>` : ''}
    ${action ? `<div class="state-actions">${action}</div>` : ''}
  </div>`;
}

/** 状态块里的主按钮。`attrs` 由调用方传入 data-* / id 等属性。 */
export function stateActionHTML(label, attrs = '') {
  return `<button type="button" class="btn primary state-action" ${attrs}>${escapeHtml(label)}</button>`;
}

export function stateLinkHTML(label, href, attrs = '') {
  return `<a class="btn state-action" href="${escapeHtml(href)}" ${attrs}>${escapeHtml(label)}</a>`;
}

export function emptyStateHTML(title, desc = '', action = '') {
  return stateHTML({ kind: 'empty', title, desc, action });
}

export function errorStateHTML(message, action = '', desc = '请检查网络或稍后重试；已有数据不会被修改。') {
  return stateHTML({ kind: 'error', title: '加载失败', desc: message || desc, action });
}

/** 页面顶部「部分数据」条：保留可用内容，同时明确告诉用户缺了什么。 */
export function partialBannerHTML(message, action = '') {
  return `<div class="state state-partial state-banner" role="status" aria-live="polite">
    <svg class="state-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">${ICONS.partial}</svg>
    <div class="state-copy">
      <div class="state-title">部分数据未加载</div>
      <p class="state-desc">${escapeHtml(message || '页面其余内容仍可正常使用。')}</p>
    </div>
    ${action ? `<div class="state-actions">${action}</div>` : ''}
  </div>`;
}

/** 首屏骨架：只用于「页面还没有任何可显示数据」的等待阶段。
 *  aria-label 给读屏一个稳定的等待语义，视觉块本身 aria-hidden。 */
export function loadingStateHTML(label = '正在加载…', rows = 3) {
  const cards = Array.from({ length: rows }, () =>
    `<div class="skeleton-card" aria-hidden="true"><span class="sk sk-line w40"></span><span class="sk sk-line w70"></span><span class="sk sk-line w55"></span></div>`
  ).join('');
  return `<div class="state-loading-wrap" role="status" aria-live="polite" aria-busy="true">
    <span class="sr-only">${escapeHtml(label)}</span>
    <div class="skeleton-grid" aria-hidden="true">${cards}</div>
  </div>`;
}

/** 轻量「刷新中」条：不盖住旧内容（符合刷新保留旧数据的验收口径）。 */
export function refreshingHTML(label = '正在刷新…') {
  return `<div class="state-refreshing" role="status" aria-live="polite"><span class="state-spinner" aria-hidden="true"></span>${escapeHtml(label)}</div>`;
}
