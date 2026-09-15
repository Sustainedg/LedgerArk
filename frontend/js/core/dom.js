/* ============================================================
 * DOM 与通用小工具（纯展示层，无业务语义）。
 * ============================================================ */

/* ============================================================
 * 二、通用工具（纯展示层）
 * ============================================================ */
export const $ = (s, r = document) => r.querySelector(s);

export const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

export const num = x => Number(x) || 0;

export const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
