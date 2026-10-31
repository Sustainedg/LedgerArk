// AI生成
/* ============================================================
 * 应用入口：装配全局 click 委托、顶栏交互与启动流程。
 * ============================================================ */
import { API } from './core/api.js';
import { isLoggedIn, clearAuth } from './core/auth.js';
import { showLogin, showSetup } from './core/auth-view.js';
import { $, escapeHtml, num } from './core/dom.js';
import { compressImage } from './core/image.js';
import { handleError, toast } from './core/notify.js';
import { initPWA } from './core/pwa.js';
import { requestRender, setRenderer } from './core/render-hook.js';
import { applyRoute, onRouteEvent, setUrl } from './core/router.js';
import { loadState, reload, syncAuthUser, switchLedger } from './core/session.js';
import { showLedgerSwitching, hideLedgerSwitching } from './core/ledger-switch.js';
import { DB, LEDGERS, META, ROUTE_HASH, setMETA, setROUTE_HASH, MODULES } from './core/store.js';
import { applyTheme, bindSystemThemeListener } from './core/theme.js';
import { fmtDateTime } from './core/format.js';
import { openTxForm } from './forms/tx-form.js';
import { openVoucherForm } from './forms/voucher-form.js';
import { render, renderShell } from './registry.js';
import { initAiAssistant } from './core/ai-assistant.js';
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

  bind('#ledger-switcher', 'change', async e => {
    const targetId = e.target.value;
    // 过渡层把「旧账本菜单还没拆 / 新数据还没画」的中间态盖住（2026-10-27
    // 用户需求：切换过程要可感知）。从 LEDGERS 里查目标账本的名字与类型，
    // 查不到（列表未加载）也照常切换 —— 层只是增强，不是前置条件。
    // 2026-10-31（用户需求）：切换动画至少 1 秒。hideLedgerSwitching 默认
    // minDuration=1000ms —— 即使网络往返只花 200ms，过渡层也会补满到 1 秒
    // 再淡出，让用户感知切换过程。
    const target = (LEDGERS || []).find(l => l.id === targetId);
    if (target) showLedgerSwitching(target.name, target.kind);
    try {
      await switchLedger(targetId);
      await reload();
      toast(`已切换到《${target ? target.name : '账本'}》`, 'success');
    } catch (err) {
      handleError(err);
    } finally {
      // 成败都收：失败时不能让遮罩一直盖着错误提示。
      // 3 秒最少展示同样适用于失败场景（让用户看清错误提示后再收起）。
      hideLedgerSwitching();
    }
  });

  /* 明暗模式三态切换：auto → light → dark → auto。
   *  按钮图标由 data-theme-mode 属性驱动（CSS 显隐对应 svg），该属性在
   *  applyTheme() 里同步 —— 这里只管改库 + 应用，不用手动刷按钮。 */
  const themeBtn = $('#btn-theme');
  bindSystemThemeListener();
  if (themeBtn) {
    themeBtn.addEventListener('click', async () => {
      const cur = DB.settings.theme || 'auto';
      const next = cur === 'auto' ? 'light' : cur === 'light' ? 'dark' : 'auto';
      try {
        await API.updateSettings({ theme: next });
        DB.settings.theme = next;
        applyTheme();
        await reload();
      } catch (err) { handleError(err); }
    });
  }

  bind('#btn-quick-add', 'click', () => {
    /* 「记一笔」按账本类型分派：企业 / 团队账本给借贷记账凭证表单
     * （N 借 M 贷），个人账本维持业务化表单（支出/收入/转账/兑币/证券）。
     * META.ledgerKind 由后端 meta 接口下发（读不到时按 personal 走，向后兼容）。 */
    if (META && (META.ledgerKind === 'enterprise' || META.ledgerKind === 'team')) {
      openVoucherForm();
    } else {
      openTxForm();
    }
  });

  /* 通知铃铛 */
  const bell = $('#btn-bell');
  const panel = $('#notif-panel');
  if (bell && panel) {
    bell.addEventListener('click', async (e) => {
      e.stopPropagation();
      if (panel.style.display === 'none') {
        await renderNotifPanel();
        panel.style.display = '';
      } else {
        panel.style.display = 'none';
      }
    });
    document.addEventListener('click', (e) => {
      if (panel.style.display !== 'none' && !panel.contains(e.target) && e.target !== bell && !bell.contains(e.target)) {
        panel.style.display = 'none';
      }
    });
  }
  /* AI 助手消费站内提醒（标记已读）后，铃铛角标要同步刷新 —— 两处同源，
     不能一边清了另一边还挂着红点。事件由 ai-assistant.js 在 ack / 刷新时派出。 */
  window.addEventListener('ledger:notifications-changed', () => { refreshBellBadge(); });

  bind('#btn-sidebar-toggle', 'click', async () => {
    const collapsed = !document.getElementById('app').classList.contains('sidebar-collapsed');
    document.getElementById('app').classList.toggle('sidebar-collapsed', collapsed);
    try {
      await API.updateSettings({ sidebarCollapsed: collapsed });
      DB.settings.sidebarCollapsed = collapsed;
    } catch (err) { handleError(err); }
  });

  /* 移动端侧栏抽屉：汉堡拉开、遮罩 / 菜单项点合上。
     桌面端 #btn-menu 被 CSS 隐藏，不会触发；sidebar-open 类也只在
     @media (max-width:680px) 下生效，桌面端是纯 no-op，所以无需 matchMedia 判定。 */
  const appEl = document.getElementById('app');
  const backdrop = $('#sidebar-backdrop');
  const setDrawer = (open) => {
    if (!appEl) return;
    appEl.classList.toggle('sidebar-open', open);
    /* 抽屉拉开时锁住背景滚动，免得背后内容跟着动 */
    document.body.style.overflow = open ? 'hidden' : '';
  };
  bind('#btn-menu', 'click', () => setDrawer(!appEl.classList.contains('sidebar-open')));
  if (backdrop) backdrop.addEventListener('click', () => setDrawer(false));
  /* 点菜单项 / 登出后合上抽屉 —— navTo 在 actions.js 的委托里异步执行，
     这里只管合抽屉，与导航互不干扰。用捕获阶段确保比导航委托先跑到也无所谓。 */
  const closeOnNav = (e) => {
    if (e.target.closest('[data-nav]') || e.target.closest('#btn-logout')) setDrawer(false);
  };
  const navEl = $('#nav');
  const navBottomEl = $('#nav-bottom');
  if (navEl) navEl.addEventListener('click', closeOnNav);
  if (navBottomEl) navBottomEl.addEventListener('click', closeOnNav);
  /* 从窄屏拉宽到桌面后，顺手清掉 sidebar-open 与滚动锁，免得残留 */
  window.addEventListener('resize', () => {
    if (window.innerWidth > 680 && appEl?.classList.contains('sidebar-open')) setDrawer(false);
  });

  /* 外观设置里菜单显隐切换后，重画左侧菜单（renderShell 只重画 #nav / #nav-bottom，
     不会冲掉设置页内容）。用事件解耦，避免 views 反向 import registry.js。 */
  window.addEventListener('ledger:nav-changed', renderShell);

  /* JSON 导入与壁纸上传 */
  document.addEventListener('change', async e => {
    const t = e.target;
    if (!(t instanceof HTMLInputElement)) return;

    /* 存储引擎改成两张可点卡片后，选中 WebDAV 要顺手把配置区展开 ——
       否则点完卡片，屏幕上还是「本地存储」那一屏内容（那屏此刻根本用不上），
       看起来像没反应。展开 / 收起只能动 <details> 的 open 属性，CSS 办不到，
       所以在这里补一下；切回本地存储则自动收起（配置值保留在 input 里，不丢）。 */
    if (t.type === 'radio' && t.name === 'storage-engine') {
      const card = t.closest('.card');
      const sec = card && card.querySelector('.storage-section');
      if (sec) sec.open = t.value === 'webdav';
      return;
    }

    if (t.type !== 'file' || !t.dataset.act) return;

    if (t.dataset.act === 'import-json') {
      const f = t.files[0]; if (!f) return;
      if (!confirm('将覆盖当前所有数据，确定导入？')) { t.value = ''; return; }
      try {
        await API.importStateFile(f);
        await reload();
        toast('导入成功', 'success');
      } catch (err) {
        handleError(err);
        toast('导入失败：' + (err.message || err), 'error');
      } finally { t.value = ''; }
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

/* 仅在 standalone 模式（装到桌面/主屏幕后以独立 App 形态打开）下禁用双指捏合缩放，
 * 让 PWA 用起来更像原生 App；普通浏览器里保留缩放，兼顾无障碍。
 *
 * 检测 standalone：标准 matchMedia('(display-mode: standalone)') 覆盖安卓 Chrome
 * 与新版浏览器；iOS Safari 另用 navigator.standalone（私有但长期稳定）。命中其一即算。
 *
 * 两道闸同时下：
 *   ① 动态把 viewport meta 写成 user-scalable=no —— 安卓 Chrome、旧版 iOS Safari、
 *      以及 standalone 下的 iOS Safari 都尊重这条；
 *   ② 拦 gesturestart —— iOS Safari 10+ 在浏览器模式会忽略 meta，standalone 下虽已尊重，
 *      仍挂上做双保险。gesturestart 是 iOS 私有事件，安卓/桌面不触发，无副作用。
 * 非 standalone（含桌面浏览器）直接 return，缩放照常可用。 */
function lockPinchZoom() {
  const standalone = window.matchMedia('(display-mode: standalone)').matches
                  || navigator.standalone === true;
  if (!standalone) return;

  const vp = document.querySelector('meta[name="viewport"]');
  if (vp) vp.setAttribute('content',
    'width=device-width,initial-scale=1,maximum-scale=1,minimum-scale=1,user-scalable=no,viewport-fit=cover');

  document.addEventListener('gesturestart', e => e.preventDefault(), { passive: false });
}

export async function init() {
  // 排在最前面：即使后端没起（离线冷启动），也希望 Service Worker 已经注册上，
  // 否则「打开就是白屏 + 无法连接后端」时连缓存外壳都用不上
  initPWA();
  lockPinchZoom();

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
    /* 这几个请求互不依赖，所以**并行发出**。原先是逐个 await：
       meta → me → state → ledgers → dashboard，五个串行往返。
       本机 localhost 上一个 RTT 不到 1ms，看不出差别；放到云服务器上
       每个 RTT 都是真实网络往返，串行会把首屏等待直接乘以倍数。

       ⚠️ 但**发出并行 ≠ 应用并行**：META 必须在主题/壁纸应用之前就位
       （`core/theme.js` 的 applyWallpaper 会访问 `META.wallpaperPresets`），
       所以 setMETA 不能挪到 loadState 之后 —— 那会抛 TypeError 并让整屏空白。
       因此这里让 meta 自己 resolve 时就地 setMETA，再把这个 Promise 作为
       「外观就绪」的门槛交给 loadState。user 缓存同理只需在 renderShell 前到位。 */
    const themeReady = API.meta().then(meta => { setMETA(meta); });
    const [, ,] = await Promise.all([
      themeReady,
      syncAuthUser(),   // 内部已 catch：失败沿用旧缓存，不挡启动
      loadState(themeReady),  // 内部已是 state + ledgers 并行
    ]);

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
    refreshBellBadge();
    /* 等到形象代码就位再往下：悬浮球是首屏就看得见的东西，而它要画的那只
       吉祥物是**懒加载**的（见 core/ai-mascots.js）—— 不等就是先出一个空球。
       这里 await 一次，后面交给「重绘前钩子」的 syncAiAssistant 是幂等的。 */
    await initAiAssistant();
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

/* ============================================================
 * 通知铃铛：面板渲染 + 角标更新
 * ============================================================ */
async function renderNotifPanel() {
  const panel = $('#notif-panel');
  if (!panel) return;
  try {
    const [notifs, unread] = await Promise.all([
      API.todoNotifications({ limit: 20 }),
      API.todoUnreadCount(),
    ]);
    const count = unread?.count || 0;
    updateBellBadge(count);
    if (!notifs.length) {
      panel.innerHTML = '<div class="empty" style="padding:20px;text-align:center">暂无通知</div>';
      return;
    }
    panel.innerHTML = notifs.map(n => `
      <div class="notif-item ${n.isRead ? '' : 'unread'}" data-notif-id="${n.id}">
        <div class="notif-dot"></div>
        <div style="flex:1;min-width:0">
          <div class="notif-title">${escapeHtml(n.title)}</div>
          ${n.body ? `<div class="notif-body">${escapeHtml(n.body)}</div>` : ''}
          <div class="notif-time">${n.createdAt ? fmtDateTime(n.createdAt) : ''}</div>
        </div>
      </div>
    `).join('') + `
      <div class="notif-footer">
        <a data-act="todo-mark-all-read" style="cursor:pointer;color:var(--accent)">全部已读</a>
        <a data-act="todo-view-all" style="cursor:pointer;color:var(--accent)">查看全部</a>
      </div>
    `;
    panel.querySelectorAll('.notif-item').forEach(item => {
      item.addEventListener('click', async () => {
        const id = item.dataset.notifId;
        if (!item.classList.contains('unread')) return;
        try { await API.markTodoNotificationRead(id); } catch { /* ignore */ }
        item.classList.remove('unread');
        const c = await API.todoUnreadCount();
        updateBellBadge(c?.count || 0);
      });
    });
    const markAll = panel.querySelector('[data-act="todo-mark-all-read"]');
    if (markAll) markAll.addEventListener('click', async () => {
      try { await API.markAllTodoNotificationsRead(); } catch { /* ignore */ }
      panel.querySelectorAll('.notif-item').forEach(i => i.classList.remove('unread'));
      updateBellBadge(0);
    });
    const viewAll = panel.querySelector('[data-act="todo-view-all"]');
    if (viewAll) viewAll.addEventListener('click', () => {
      panel.style.display = 'none';
      setUrl('todo');
    });
  } catch { /* 静默失败 */ }
}

function updateBellBadge(count) {
  const badge = $('#bell-badge');
  if (!badge) return;
  if (count > 0) {
    badge.textContent = count > 99 ? '99+' : String(count);
    badge.style.display = '';
  } else {
    badge.style.display = 'none';
  }
}

async function refreshBellBadge() {
  if (!MODULES?.todo) return;
  try {
    const r = await API.todoUnreadCount();
    updateBellBadge(r?.count || 0);
  } catch { /* 静默 */ }
}

export { updateBellBadge, refreshBellBadge };

init();
