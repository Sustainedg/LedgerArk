/* ============================================================
 * 提示条与统一错误处理。
 * ============================================================ */
import { $ } from '../core/dom.js';
import { formatRecompute, isGlobalRecompute } from '../core/recompute.js';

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

/**
 * 重算范围提示（T14 / 架构 §9.2）。
 *
 * 所有写接口的出参都可能带 `recompute` 信封；文案**全部**来自后端下发，
 * 这里只做渲染 —— 前端不得自己推算「重算了哪一段」（§9.3）。
 */
export function announceRecompute(report) {
  const text = formatRecompute(report);
  if (!text) return;
  toast(text, isGlobalRecompute(report) ? 'warn' : 'info');
}

export function handleError(err) {
  console.error('[ledger]', err);
  // 重算校验失败：出参里的 `recompute.failedAt` 比一句 ERR_XX 有信息量得多 ——
  // 用户要能读出「没算成、差在哪个月、账没被动过」（AC-8 / 架构 §7）。
  if (err && err.recompute) {
    toast(formatRecompute(err.recompute), 'error');
    return;
  }
  if (err && err.name === 'ApiError' && err.status === 0) {
    toast('后端服务不可达，请确认服务已启动', 'error');
  } else {
    toast((err && err.message) || '操作失败', 'error');
  }
}
