/* ============================================================
 * PWA 装配：Service Worker 注册 / 更新提示 / 离线提示。
 * ------------------------------------------------------------
 * 这里只做「接线」，不含任何业务语义，也不碰数据：
 *   - 离线策略在 sw.js 里（静态资源网络优先 + 缓存兜底、`/api` 只走网络、
 *     **附件图是唯一例外**：缓存优先 + 单独一份 `ledgerark-images-*`）
 *   - 数据出入口始终只有 core/api.js —— 本模块不发一个请求
 *     （`clearImageCache()` 是发消息给 Service Worker，不是请求后端）
 *
 * 三件事都刻意「安静失败」：不支持就跳过，不弹窗、不阻塞启动。
 * 手机 Safari 走 http://<局域网IP> 时是非安全上下文，Service Worker
 * 根本不存在；此时页面照常用，只是不能离线。
 * ============================================================ */
import { toast } from './notify.js';

const SW_URL = 'sw.js';

export function initPWA() {
  watchConnectivity();
  registerServiceWorker();
}

/* 清掉 Service Worker 的附件图缓存（`ledgerark-images-*`，见 sw.js 顶部②的例外）。
 *
 * 登出时调用：附件是 **per-user 的私密凭证照片**，缓存按 URL 键控、不带身份，
 * 留着就等于把上一个人的照片留给下一个在这台机器上登录的人。
 * 缓存名只在 sw.js 里写了一份 —— 这里发消息让它自己清，避免两处抄同一个名字。
 *
 * ⚠️ 没有 controller 时静默跳过：非安全上下文（`http://` + 局域网 IP）压根没有 SW，
 * 也就没有这份缓存；SW 刚更新、还没接管页面的那一瞬间同理。 */
export function clearImageCache() {
  const sw = navigator.serviceWorker;
  const ctl = sw && sw.controller;
  if (!ctl) return;
  ctl.postMessage({ type: 'CLEAR_IMAGE_CACHE' });
}

/* 断网 / 恢复各提示一次。
   ⚠️ 恢复后**不自动重拉数据**：用户可能正开着「记一笔」表单，
   后台静默重绘会把它冲掉。数据什么时候刷新，交回给用户。 */
function watchConnectivity() {
  window.addEventListener('offline', () => toast('已离线：只能浏览已缓存的页面', 'warn'));
  window.addEventListener('online', () => toast('网络已恢复', 'success'));
  // 冷启动就在离线状态（例如从桌面图标进来）时也要说一声，
  // 否则只会看到「无法连接后端服务」，看不出是网络断了还是没开后端。
  if (!navigator.onLine) toast('离线模式：账目数据需要后端，当前不可读', 'warn');
}

function registerServiceWorker() {
  if (!('serviceWorker' in navigator)) return;      // 非安全上下文（http + 局域网 IP）

  navigator.serviceWorker.register(SW_URL).then(reg => {
    reg.addEventListener('updatefound', () => {
      const sw = reg.installing;
      if (!sw) return;
      sw.addEventListener('statechange', () => {
        // 第一次安装也会走到 installed，但那时页面还没有 controller —— 不是「更新」
        if (sw.state !== 'installed' || !navigator.serviceWorker.controller) return;
        toast('已更新到新版本，刷新页面后生效', 'success');
        sw.postMessage({ type: 'SKIP_WAITING' });     // 让新版本立刻接管，不必等关掉所有标签页
      });
    });
  }).catch(err => {
    console.warn('[ledger] Service Worker 注册失败：', err);
  });
}
