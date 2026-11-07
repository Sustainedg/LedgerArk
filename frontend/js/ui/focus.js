/* ============================================================
 * 弹窗键盘焦点收口（LA-UI-03）
 * ------------------------------------------------------------
 * `core/modal.js` 负责开关弹窗与 Esc，但关闭后焦点会掉回 <body>：
 * 键盘用户得从页首重新 Tab 一遍。本模块只做展示层补偿——
 *   - 弹窗出现时记住触发元素；
 *   - 弹窗被移除（Esc / 关闭按钮 / 遮罩）时把焦点还回去；
 *   - 顺带补上 role=dialog / aria-modal / aria-labelledby。
 * 不接管弹窗生命周期、不改表单、不发请求；重复调用只挂一次。
 * ============================================================ */
let installed = false;

export function installModalFocus() {
  if (installed) return;
  const root = document.getElementById('modal-root');
  if (!root) return;
  installed = true;

  let trigger = null;

  function decorate() {
    const modal = root.querySelector('.modal');
    if (!modal) return;
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    const title = modal.querySelector('.modal-h h3');
    if (title) {
      if (!title.id) title.id = 'modal-title';
      modal.setAttribute('aria-labelledby', title.id);
    }
  }

  new MutationObserver(() => {
    if (root.children.length) {
      if (!trigger) {
        const el = document.activeElement;
        /* 若弹窗自己已经把焦点拿进去了，就不要误记成「弹窗内元素」。 */
        trigger = el instanceof HTMLElement && el !== document.body && !root.contains(el) ? el : null;
      }
      decorate();
      return;
    }
    const el = trigger;
    trigger = null;
    if (el && el.isConnected) el.focus({ preventScroll: true });
  }).observe(root, { childList: true });
}
