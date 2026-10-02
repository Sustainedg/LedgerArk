// AI生成
/* ============================================================
 * 应用入口：装配全局 click 委托、顶栏交互与启动流程。
 * ============================================================ */
import { API } from './core/api.js';
import { isLoggedIn, clearAuth, getUser } from './core/auth.js';
import { showLogin, showSetup, logout } from './core/auth-view.js';
import { $, escapeHtml, num } from './core/dom.js';
import { compressImage } from './core/image.js';
import { handleError, toast } from './core/notify.js';
import { initPWA } from './core/pwa.js';
import { requestRender, setRenderer } from './core/render-hook.js';
import { applyRoute, onRouteEvent, setUrl } from './core/router.js';
import { loadState, reload } from './core/session.js';
import { DB, ROUTE_HASH, setMETA, setROUTE_HASH } from './core/store.js';
import { applyTheme } from './core/theme.js';
import { openTxForm } from './forms/tx-form.js';
import { render, renderShell } from './registry.js';
import { initGlobalChat } from './views/ai_panel/global-chat.js';
/* 副作用导入：全站唯一的 click 委托挂在这里，没有别的模块引用它 */
import './actions.js';

/* 把真正的 render 注入底层：store / router 只认 requestRender() */
setRenderer(render);

/* ============================================================
 * 二十、顶栏与文件导入
 * ============================================================ */
/** 给顶栏控件挂事件（**元素不存在就跳过**）。
 *
 *  ⚠️ 不能写成 `$('#x').addEventListener(...)`：未登录时启动流程会在
 *  DOMContentLoaded **之前**就把 #app 换成登录页（模块脚本先于该事件执行，
 *  见下面 init() 里的顺序说明），那几个顶栏控件此刻已经被移出文档 ——
 *  硬绑会当场抛 TypeError，把整个启动流程打断。
 *  它们本来也只在「已登录的应用壳」里存在，判空是语义正确的写法。 */
const bind = (sel, event, handler) => {
  const el = $(sel);
  if (el) el.addEventListener(event, handler);
};

document.addEventListener('DOMContentLoaded', () => {
  bind('#base-cur', 'change', async e => {
    try {
      await API.updateSettings({ baseCurrency: e.target.value });
      await reload();
    } catch (err) { handleError(err); }
  });

  bind('#btn-theme', 'click', async () => {
    const next = DB.settings.theme === 'dark' ? 'light' : 'dark';
    try {
      await API.updateSettings({ theme: next });
      DB.settings.theme = next;
      applyTheme();
      await reload();
    } catch (err) { handleError(err); }
  });

  bind('#btn-quick-add', 'click', () => openTxForm());

  bind('#btn-sidebar-toggle', 'click', async () => {
    const collapsed = !document.getElementById('app').classList.contains('sidebar-collapsed');
    document.getElementById('app').classList.toggle('sidebar-collapsed', collapsed);
    try {
      await API.updateSettings({ sidebarCollapsed: collapsed });
      DB.settings.sidebarCollapsed = collapsed;
    } catch (err) { handleError(err); }
  });

  /* JSON 导入与壁纸上传 */
  document.addEventListener('change', e => {
    const t = e.target;
    if (!(t instanceof HTMLInputElement)) return;
    if (t.type !== 'file' || !t.dataset.act) return;

    if (t.dataset.act === 'import-json') {
      const f = t.files[0]; if (!f) return;
      const r = new FileReader();
      r.onload = async () => {
        try {
          const obj = JSON.parse(r.result);
          if (!obj || !Array.isArray(obj.accounts)) throw new Error('JSON 缺少 accounts 字段');
          if (!confirm('将覆盖当前所有数据，确定导入？')) { t.value = ''; return; }
          await API.importState(obj);
          await reload();
          toast('导入成功', 'success');
        } catch (err) {
          handleError(err);
          toast('导入失败：' + (err.message || err), 'error');
        } finally { t.value = ''; }
      };
      r.readAsText(f);
      return;
    }

    if (t.dataset.act === 'upload-wallpaper') {
      const f = t.files[0]; if (!f) return;
      if (!f.type.startsWith('image/')) { toast('请选择图片文件', 'error'); t.value = ''; return; }
      compressImage(f, 1600, 0.85).then(async dataUrl => {
        await API.updateSettings({
          wallpaper: {
            id: 'custom', custom: dataUrl,
            opacity: num(DB.settings.wallpaper.opacity),
            blur: num(DB.settings.wallpaper.blur),
          },
        });
        await reload();
        toast('自定义壁纸已设置', 'success');
      }).catch(err => {
        toast('图片处理失败：' + (err.message || err), 'error');
      }).finally(() => { t.value = ''; });
      return;
    }
  });
});

/* ============================================================
 * 二十一、启动
 * ============================================================ */
export async function init() {
  // 排在最前面：即使后端没起（离线冷启动），也希望 Service Worker 已经注册上，
  // 否则「打开就是白屏 + 无法连接后端」时连缓存外壳都用不上
  initPWA();

  /* 未登录 → **先同步画出登录页**，再回头问后端「要不要初始化」。
     ⚠️ 顺序是修出来的，别改回去：原先写成先 `await API.setupStatus()`、再由结果决定
     显示哪一页，那一次网络往返就是用户看到的「停顿」—— 而且此时页面还停在
     index.html 的静态骨架（**已登录形态**，侧栏 + 顶部「工作台 / 总览」）上，
     于是既闪错内容、又要等。现在首次绘制只读 localStorage 里的令牌，零网络，
     登录页立刻到位；只有「首次部署」这个一次性场景才会在拿到 needsSetup 后
     换成初始化向导 —— 那是同一张居中卡片上的内容替换，不是换屏。 */
  if (!isLoggedIn()) {
    showLogin();
    try {
      const status = await API.setupStatus();
      if (status.needsSetup) showSetup();
    } catch {
      /* 后端未启动：停在登录页，提交时接口会给出「无法连接」的提示 */
    }
    return;
  }

  try {
    setMETA(await API.meta());
    await loadState();

    // 地址栏是真相源：先按 hash 建状态，再把空 / 非法 / 简写地址规范化
    // （#/settings → #/settings/appearance，空地址 → #/dashboard），然后才挂监听。
    setROUTE_HASH(applyRoute(location.hash));
    if (location.hash !== ROUTE_HASH) setUrl(ROUTE_HASH, false);
    window.addEventListener('popstate', onRouteEvent);
    window.addEventListener('hashchange', onRouteEvent);

    renderShell();
    if (DB.settings.sidebarCollapsed) {
      document.getElementById('app').classList.add('sidebar-collapsed');
    }
    watchLogout();
    initGlobalChat();
    await requestRender();
  } catch (err) {
    /* 401 = token 失效，清除并检测是否需要初始化 */
    if (err.status === 401) {
      clearAuth();
      try {
        const status = await API.setupStatus();
        if (status.needsSetup) { showSetup(); return; }
      } catch { /* 后端不可用，走默认登录页 */ }
      showLogin();
      return;
    }
    $('#view').innerHTML = `
      <div class="empty">
        <div style="font-size:15px;margin-bottom:8px"><strong>无法连接后端服务</strong></div>
        <div class="muted small">请先启动后端：<code>python backend/run.py</code></div>
        <div class="muted small" style="margin-top:8px">${escapeHtml(err.message || String(err))}</div>
      </div>`;
    handleError(err);
  }
}

/* MutationObserver：每次 renderShell 重写 #nav-bottom 后，追加登出按钮 */
function watchLogout() {
  const navBottom = $('#nav-bottom');
  if (!navBottom) return;
  const inject = () => {
    if (document.getElementById('btn-logout')) return;
    const user = getUser();
    if (!user) return;
    const btn = document.createElement('a');
    btn.className = 'nav-item';
    btn.id = 'btn-logout';
    btn.href = 'javascript:void(0)';
    btn.title = '登出';
    btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/></svg><span>${escapeHtml(user.displayName || user.username)}</span>`;
    btn.addEventListener('click', () => { if (confirm('确定登出？')) logout(); });
    navBottom.appendChild(btn);
  };
  inject();
  new MutationObserver(inject).observe(navBottom, { childList: true });
}

init();
