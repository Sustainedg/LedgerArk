/* ============================================================
 * 提示条与统一错误处理。
 * ============================================================ */
import { $ } from '../core/dom.js';

/* ============================================================
 * 四、取数与统一错误处理
 * ============================================================ */
export function toast(msg, type = 'info') {
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  $('#toast').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .3s'; setTimeout(() => el.remove(), 300); }, 2600);
}

export function handleError(err) {
  console.error('[ledger]', err);
  if (err && err.name === 'ApiError' && err.status === 0) {
    toast('后端服务不可达，请确认服务已启动', 'error');
  } else {
    toast((err && err.message) || '操作失败', 'error');
  }
}
