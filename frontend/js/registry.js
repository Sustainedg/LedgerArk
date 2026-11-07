// AI生成
/* ============================================================
 * 视图注册表：一级菜单、设置标签、外壳渲染与 render 调度。
 *
 * 新增视图只需要在这里登记 —— 菜单、标题、取数、渲染都从这一份声明长出来。
 * ============================================================ */
import { API } from './core/api.js';
import { getUser } from './core/auth.js';
import { VIEWS, settingsTabLabel, panelIconSvg, isPanelView, viewAllowedForLedgerKind } from './core/catalog.js';
import { $, escapeHtml } from './core/dom.js';
import { handleError, toast } from './core/notify.js';
import { syncRoute, viewHref } from './core/router.js';
import { renderLedgerSwitcher } from './core/ledger-switch.js';   // 顶栏账本切换器（自绘，2026-10-27）
import { wardrobeQuery } from './core/wardrobe.js';   // 衣柜取数条件（2026-10-11 自 views 下沉）
import {
    DB,
    FX_FILTER,
    ACCOUNT_CTX,
    RECON_CTX,
    SET_TAB,
    JR_FILTER,
    accById,
    currentView,
    moduleEnabled,
    LEDGERS,
    setACCOUNT_OV,
    setCurrentView,
    setDASH,
    setFXPAGE,
    setINSTS,
    setDEPRS,
    setINVESTMENT,
    setRECURRING,
    setINCOMESHARES,
    setTODO_TASKS,
    setTODO_RULES,
    setWARDROBE,
    ASSET_CTX,
    ASSET_SUB_SETTINGS,
    setASSET_CTX,
    setASSETS,
    setAUDIT_PAGE,
    setAUDIT_STATS,
    setRECONS,
    setRECON_BOARD,
    setTXPAGE,
    setJRPAGE,
    setJRTRIAL,
    setLIABPAGE,
    setFS_BALANCE_SHEET,
    setFS_INCOME_STATEMENT,
    setFS_CASH_FLOW,
    FS_FILTER,
    setTRASH,
} from './core/store.js';
/* 首屏只需要 dashboard 一个视图 —— 它保持**静态导入**。
   其余视图全部走下面 lazy() 在首次进入时按需import。 */
import { renderDashboard } from './views/dashboard.js';

/**
 * 视图懒加载：把「导入这个视图模块」推迟到**第一次真正渲染它**的时候。
 *
 * 为什么值得做：改造前这里是 20 条静态 import，浏览器为了画第一屏要把
 * **整个 js/ 目录（实测 98 个模块、约 674 KB 未压缩）全部下载并解析一遍**，
 * 其中 90 多个是用户这一辈子可能都不会点开的页面。本机 localhost 上
 * 这只多花约 150ms，但部署到云服务器后，每个模块都是一次真实往返 ——
 * 实测 98 个模块 / 5 层依赖在 80ms RTT 下要走 1.2s。
 *
 * ⚠️ 两个必须成立的前提（改动前别破坏）：
 *
 *  1. **模块单例**：动态 import() 与静态 import 解析到**同一 URL**时返回
 *     **同一个模块实例**（浏览器的 module map 按 URL 去重）。所以
 *     `views/assets.js` 里的模块级粘性状态 `ASSETS_TAB` 仍然是共享的，
 *     「停在回收站标签」这个行为不会因为改了加载方式就分裂成两份状态。
 *     ——因此下面所有 import() **必须写在 registry.js 里**，路径基准与原来的
 *     静态 import 完全一致；挪到别的文件里写就会变成另一个 URL、另一份状态。
 *
 *  2. **render 变成 async**：`render()` 里对 `v.render(view)` 补了 await。
 *     视图模块的首次导入是一次网络往返，所以切到某个还没加载过的菜单时，
 *     会比原来多等这一下 ——换来的是首屏不再为它买单。模块一旦加载过，
 *     后续进入是缓存命中的 Promise，没有额外等待。
 */
const lazy = (path) => {
  let pending = null;
  return () => (pending ??= import(path));
};

const loadAccounts = lazy('./views/accounts.js');
const loadChart = lazy('./views/chart.js');
const loadAccount = lazy('./views/account.js');
const loadFx = lazy('./views/fx.js');
const loadInstallments = lazy('./views/installments.js');
const loadDepreciations = lazy('./views/depreciations.js');
const loadRecurring = lazy('./views/recurring.js');
const loadIncomeShare = lazy('./views/income_share/index.js');
const loadInvoices = lazy('./views/invoices.js');
const loadClosings = lazy('./views/closings.js');
const loadTodo = lazy('./views/todo.js');
const loadWardrobe = lazy('./views/wardrobe.js');
const loadAssetDetail = lazy('./views/asset-detail.js');
const loadAssets = lazy('./views/assets.js');
const loadAssetAdmin = lazy('./views/assets-admin.js');
const loadReports = lazy('./views/reports/index.js');
const loadChangelog = lazy('./views/changelog.js');
const loadArchitecture = lazy('./views/architecture.js');
const loadInvestment = lazy('./views/investment/index.js');
const loadRecon = lazy('./views/recon.js');
const loadClouddrive = lazy('./views/clouddrive.js');
const loadAudit = lazy('./views/audit.js');
const loadSettings = lazy('./views/settings/index.js');
const loadSettingsTabData = lazy('./views/settings/load.js');
const loadTx = lazy('./views/tx.js');
const loadJournal = lazy('./views/journal.js');
const loadTrialBalance = lazy('./views/trial-balance.js');
const loadLiabilities = lazy('./views/liabilities.js');
const loadFinancialStatements = lazy('./views/financial-statements.js');
const loadTrash = lazy('./views/trash.js');
const loadApiTest = lazy('./views/api-test.js');
/* AI 全屏聊天页：懒加载器同时承担两件事 —— 进 #/ai_chat 时渲染，离开时解绑（见 render）。 */
const loadAiChat = lazy('./views/ai-chat.js');
const loadMcp = lazy('./views/mcp.js');

/**
 * 一级菜单里**可见**的视图。
 *
 * 三道过滤：
 *   ① `hidden` —— 属于某个账户的子页面（对账 / 账户详情），只从账户卡片进入；
 *   ② `module` —— 可关停的功能模块（投资）。**关了就不渲染**，
 *      这是「四道闸」里的第二道；漏了它就是「菜单没了但地址栏还能进」的半关停。
 *   ③ `navHidden` —— 用户在外观设置里主动隐藏的视图。**底部项（设置）不过滤**，
 *      否则用户把自己锁在设置外面、再也进不去菜单管理页，属于不可逆误操作。
 */
export const visibleViews = () => {
  const hidden = DB?.settings?.navHidden || [];
  const lid = getUser()?.defaultLedgerId || '';
  const ledger = (LEDGERS || []).find(l => l.id === lid);
  const kind = ledger?.kind || '';
  /* 模块按账本类型过滤（与后端 module_states 的分类约束一致）：
   *   financial_statements → 系统级，仅企业可见（个人账本不渲染）
   *   wardrobe             → 个人专属，仅个人可见（企业账本不渲染）
   *   liabilities          → 个人专属，仅个人可见（企业账本不渲染）
   *   income_share         → 企业专属，仅企业可见（个人账本不渲染）
   * moduleEnabled() 是第二道防线（META.modules 的 per-ledger 状态），
   * 但类型过滤不依赖 META 刷新 —— 切账本后 LEDGERS 立即可用，META 异步重取，
   * 用 LEDGERS 的 kind 判断能避免「切了账本菜单还闪一下旧状态」。
   *
   * ⚠️ 这份判据的**唯一定义处**在 `core/catalog.js::viewAllowedForLedgerKind`：
   * 设置 · 外观的「左侧菜单」管理器（views/settings/appearance.js）共用它。
   * 2026-10-24 之前两边各写一份、漂移成「侧栏没有财务报表、菜单管理里却有」。 */
  return VIEWS.filter(v => !v.hidden
    && (!v.module || moduleEnabled(v.module))
    && (v.bottom || !hidden.includes(v.v))
    && viewAllowedForLedgerKind(v.v, kind)
  );
};

/**
 * 把可见视图分成「主菜单」与「底部」两组（底部目前只有设置）。
 *
 * 分组只认声明里的 `bottom: true`，**不认视图名** —— 以后往底部再放一项
 * （例如「帮助」），在 `VIEWS` 里标一下即可，这里与拖动逻辑都不用改。
 */
export const mainViews = () => visibleViews().filter(v => !v.bottom);

export const bottomViews = () => visibleViews().filter(v => v.bottom);

/**
 * 主菜单的渲染顺序 = **用户自定义顺序 ⊕ 声明顺序**。
 *
 * `DB.settings.navOrder` 为 NULL（老库升级后 / 从未拖过）或空数组 → 直接用声明顺序。
 * 有值时：**拖过的按其中顺序排在前面，没出现过的按声明顺序补在后面**。
 *
 * 「补在后面」不是可有可无的细节：光按 `navOrder` 渲染的话，用户第一次拖动之后，
 * 以后每加一个视图都得回来手动加入，否则它**静默不出现在菜单里** ——
 * 那属于「视图不见了」这类最难查的问题。反向不必处理：用户删过的视图 id
 * 在 `visibleViews()` 里找不到对应项，自然落空（`navOrder` 里那一条也就失效了）。
 */
export function orderedMainViews() {
  const list = mainViews();

  // 动态添加报表中心视图项（每个面板一个导航入口），跳过用户已隐藏的面板。
  // ⚠️ navHidden / navOrder 里存的可能是**老前缀** ai_panel_<panelId>（更名前
  //    保存的），这里同一面板的两个 id 都要查 —— 否则升级后「用户隐藏过的面板
  //    突然又出现」/「拖过的顺序悄悄丢一段」。
  const navHidden = DB?.settings?.navHidden || [];
  const legacyHidden = vid => navHidden.includes(vid) || navHidden.includes(`ai_panel_${vid.slice('reports_'.length)}`);
  if (moduleEnabled('reports')) {
    const panels = DB?.settings?.reportsPanels;
    if (panels && panels.length) {
      for (const panel of panels) {
        const vid = `reports_${panel.id}`;
        if (legacyHidden(vid)) continue;
        list.push({
          v: vid,
          lbl: panel.name || '分析报表',
          module: 'reports',
          svg: panelIconSvg(panel.icon || 'dashboard'),
          panelId: panel.id,
        });
      }
    } else if (!legacyHidden('reports_default')) {
      // 兜底：reportsPanels 还没从后端加载时，显示默认面板
      list.push({
        v: 'reports_default',
        lbl: DB?.settings?.reportsName || '分析报表',
        module: 'reports',
        svg: panelIconSvg('dashboard'),
        panelId: 'default',
      });
    }
  }

  const saved = DB && DB.settings ? DB.settings.navOrder : null;
  if (!Array.isArray(saved) || !saved.length) return list;
  // 老前缀归一：navOrder 里存的 ai_panel_<panelId> 按 reports_<panelId> 参与排序
  const canon = v => (typeof v === 'string' && v.startsWith('ai_panel_'))
    ? `reports_${v.slice('ai_panel_'.length)}` : v;
  const seen = new Set();
  const head = [];
  for (const raw of saved) {
    const v = canon(raw);
    if (seen.has(v)) continue;
    seen.add(v);
    const hit = list.find(x => x.v === v);
    if (hit) head.push(hit);
  }
  return [...head, ...list.filter(x => !seen.has(x.v))];
}

/**
 * 把 ``orderedMainViews()`` 的扁平列表按 ``navGroups`` 拆成「分组段 + 平铺段」。
 *
 * 返回值是一个数组，元素有两种：
 *   ``{ type: 'group', id, name, collapsed, items: [view, ...] }``
 *   ``{ type: 'flat', items: [view, ...] }``
 *
 * 规则：
 *   · 出现在某个分组 ``items`` 里的视图 → 进该分组，按分组内声明顺序；
 *   · 没出现在任何分组里的视图 → 进平铺段，按 ``orderedMainViews`` 的顺序；
 *   · 分组里声明了但当前不可见的视图 id（被隐藏 / 模块关停）→ 自然落空，不渲染；
 *   · 分组本身按 ``navGroups`` 数组顺序渲染。
 *
 * 分组数据里存的是视图 id；这里用 ``orderedMainViews()`` 的结果做 id → view 查表，
 * 因此「分组里有一个已经不存在的视图 id」不会画坏界面，只是那一项不出现。
 */
export function groupedNav() {
  const flat = orderedMainViews();
  const byId = new Map(flat.map(v => [v.v, v]));
  const groups = DB?.settings?.navGroups || [];
  const claimed = new Set();

  const segments = [];
  for (const g of groups) {
    if (!g || !g.id) continue;
    const items = (g.items || []).map(id => byId.get(id)).filter(Boolean);
    if (!items.length) continue;          // 空分组不渲染（免得留一个光秃秃的折叠头）
    for (const v of items) claimed.add(v.v);
    segments.push({ type: 'group', id: g.id, name: g.name || '分组', collapsed: !!g.collapsed, items });
  }

  const leftover = flat.filter(v => !claimed.has(v.v));
  if (leftover.length) segments.push({ type: 'flat', items: leftover });
  return segments;
}

/** 渲染 #nav 的 innerHTML：分组段包在可折叠的 .nav-group 里，平铺段照旧。 */
function renderNavHTML() {
  return groupedNav().map(seg => {
    if (seg.type === 'flat') {
      return seg.items.map(v => navItem(v)).join('');
    }
    const itemsHtml = seg.items.map(v => navItem(v, { inGroup: true })).join('');
    const collapsedCls = seg.collapsed ? ' collapsed' : '';
    return `<div class="nav-group${collapsedCls}" data-group="${seg.id}">
      <button type="button" class="nav-group-head" data-group-toggle="${seg.id}">
        <svg class="nav-group-arrow" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9l6 6 6-6"/></svg>
        <span class="nav-group-name">${escapeHtml(seg.name)}</span>
      </button>
      <div class="nav-group-items">${itemsHtml}</div>
    </div>`;
  }).join('');
}

 /** 菜单项 HTML。主菜单额外带 `draggable`（底部那组不进排序，见 catalog.js 的说明）。 */
function navItem(v, { inGroup = false } = {}) {
  const badge = navBadge(v.v);
  /* 菜单项是真链接（`<a href="#/xxx">`）：可中键开新标签、右键复制子链接。
     拖动**不接管点击** —— 原生 DnD 里「按下后移动」才算拖动，
     纯点击依旧走事件委托里的正常导航，不必自己做「位移阈值」。 */
  const drag = v.bottom ? '' : 'draggable="true" title="按住拖动可调整菜单顺序"';
  const cls = [v.v === currentView ? 'active' : '', inGroup ? 'in-group' : ''].filter(Boolean).join(' ');
  return `<a href="${viewHref(v.v)}" data-nav="${v.v}" ${drag}
    class="${cls}">
    <svg viewBox="0 0 24 24" fill="currentColor">${v.svg}</svg>
    <span>${v.lbl}</span>
    ${badge ? `<span class="badge">${badge}</span>` : ''}
  </a>`;
}

export function renderShell() {
  // 动态注册报表中心视图渲染器（每个面板一个视图 ID）
  if (DB?.settings?.reportsPanels) {
    for (const panel of DB.settings.reportsPanels) {
      const viewId = `reports_${panel.id}`;
      if (!VIEW_RENDERERS[viewId]) {
        VIEW_RENDERERS[viewId] = {
          guard: () => moduleEnabled('reports'),
          fallback: 'dashboard',
          render: async (view) => (await loadReports()).renderReportsPanel(view, panel.id),
        };
      }
    }
  } else if (!VIEW_RENDERERS['reports_default']) {
    // 兜底（2026-10-20 顺手修的存量 bug）：全新账号 reports_panels 还是
    // NULL，侧栏会走 orderedMainViews() 的兜底分支显示 reports_default 菜单项，
    // 但渲染器没注册 ⇒ 点进去是「未实现」。这里把兜底视图的渲染器也补上，
    // 走 reports 静态路由同一个分支（它自己会重定向到第一个面板）。
    VIEW_RENDERERS['reports_default'] = {
      guard: () => moduleEnabled('reports'),
      fallback: 'dashboard',
      render: async (view) => (await loadReports()).renderReportsPanel(view, 'default'),
    };
  }

  $('#nav').innerHTML = renderNavHTML();
  const user = getUser();
  $('#nav-bottom').innerHTML = bottomViews().map(navItem).join('') + (user ? `<a class="nav-item" href="javascript:void(0)" id="btn-logout" title="登出"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/></svg><span>${escapeHtml(user.displayName || user.username)}</span></a>` : '');
  bindNavDrag();
  const lo = document.getElementById('btn-logout');
  if (lo) lo.addEventListener('click', () => { if (confirm('确定登出？')) { import('./core/auth-view.js').then(m => m.logout()); } });

  // 页面标题：静态视图从 VIEWS 查表，动态面板视图从面板数据查
  let lbl = VIEWS.find(v => v.v === currentView)?.lbl || '';
  if (!lbl && isPanelView(currentView)) {
    const panelId = currentView.replace('reports_', '');
    const panel = DB?.settings?.reportsPanels?.find(p => p.id === panelId);
    lbl = panel?.name || '分析报表';
  }
  $('#page-title').textContent = lbl;
  $('#crumb').textContent = '工作台 / ' + lbl + (currentView === 'settings' ? ' / ' + settingsTabLabel(SET_TAB) : '');
  document.title = `${lbl} · LedgerArk`;

  $('#base-cur').innerHTML = DB.currencies
    .filter(c => !c.kind || c.kind === 'currency')
    .map(c => `<option value="${c.code}" ${c.code === DB.settings.baseCurrency ? 'selected' : ''}>${c.name}</option>`)
    .join('');

  // 顶栏账本切换器：自绘「按钮 + 下拉面板」（2026-10-27，core/ledger-switch.js）。
  // 原生 select 只在移动端（≤680px）露面 —— 桌面端那格从一眼单调的下拉框
  // 变成带类型徽标的切换器，展开是账本卡片列表。
  renderLedgerSwitcher();
}

/* ------------------------------------------------------------
 * 主菜单拖动排序 + 分组折叠
 * ------------------------------------------------------------
 * 用原生 HTML5 拖放而不是 pointer 事件：菜单项是 `<a href>`，
 * 原生 `draggable` 与链接默认行为（中键新标签 / 右键复制）不冲突，
 * 也不用手写「位移超过 N 像素才算拖动、否则算点击」那一套。
 *
 * 拖动过程中**直接改写 DOM 顺序**（实时预览插入结果），松手时才把最终顺序写回后端。
 * 插入位置的视觉反馈就是「那一项真的挪过去了」，因此不需要额外的占位线。
 *
 * 分组引入两种额外交互：
 *   · 点分组头 → 折叠 / 展开（存 navGroups[*].collapsed）；
 *   · 把菜单项拖到分组头上 / 分组项之间 → 跨分组移动（松手时重建 navGroups + navOrder）。
 * ------------------------------------------------------------ */

/** 给当前渲染出来的主菜单挂上拖动 + 分组折叠处理。**每次重绘后都要重新挂**（innerHTML 会丢掉监听器）。 */
function bindNavDrag() {
  const nav = $('#nav');
  if (!nav) return;
  let dragging = null;

  /* 分组头：点击折叠 / 展开；同时作为拖放目标（拖到头上 = 放进该分组最前面）。 */
  nav.querySelectorAll('.nav-group-head').forEach(head => {
    head.addEventListener('click', () => {
      const grp = head.closest('.nav-group');
      if (!grp) return;
      grp.classList.toggle('collapsed');
      saveNavGroups();
    });

    head.addEventListener('dragover', e => {
      if (!dragging) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      const items = grp_items(head);
      if (!items.length) return;
      /* 拖到分组头 = 放在该分组最前面：把 dragging 挪到第一个子项之前。 */
      if (dragging !== items[0]) items.insertBefore(dragging, items[0]);
    });
    head.addEventListener('drop', e => e.preventDefault());
  });

  /* 分组项容器也是 drop target：拖到空白处 = 追加到末尾。 */
  nav.querySelectorAll('.nav-group-items').forEach(container => {
    container.addEventListener('dragover', e => {
      if (!dragging) return;
      /* 只在拖到容器本身（而非某个 <a> 子项）时生效 —— 子项有自己的 dragover。 */
      if (e.target !== container) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      if (dragging.parentNode !== container || container.lastChild !== dragging) {
        container.appendChild(dragging);
      }
    });
    container.addEventListener('drop', e => e.preventDefault());
  });

  const items = nav.querySelectorAll('a[data-nav]');
  items.forEach(a => {
    a.addEventListener('dragstart', e => {
      dragging = a;
      a.classList.add('dragging');
      e.dataTransfer.effectAllowed = 'move';
      // Firefox 必须 setData，否则根本进不了拖动状态（Chrome 不设也行）
      e.dataTransfer.setData('text/plain', a.dataset.nav);
    });

    a.addEventListener('dragover', e => {
      // 不 preventDefault 就既看不到「可放置」光标，也不会触发 drop ——
      // 而且**拖链接**的默认动作是导航：不放行就等于把「拖了一下」变成「跳转」。
      e.preventDefault();
      if (!dragging || dragging === a) return;
      const r = a.getBoundingClientRect();
      const after = e.clientY > r.top + r.height / 2;
      a.parentNode.insertBefore(dragging, after ? a.nextSibling : a);
    });

    a.addEventListener('drop', e => e.preventDefault());

    a.addEventListener('dragend', () => {
      a.classList.remove('dragging');
      dragging = null;
      saveNavLayout();
    });
  });
}

/** 取分组头对应的 .nav-group-items 元素。 */
function grp_items(head) {
  const grp = head.closest('.nav-group');
  return grp ? grp.querySelector('.nav-group-items') : null;
}

/**
 * 把**当前 DOM 结构**（= 用户眼睛看到的顺序与分组归属）存回后端。
 *
 * 同时重建 ``navOrder``（全部可见视图 id 的扁平顺序）与 ``navGroups``（分组定义）。
 * 先就地改 DB.settings 再发请求：本地立即一致，之后任何一次重绘都是新布局，
 * 不必等接口返回。请求失败**不回滚**（与原 saveNavOrder 同口径）。
 */
async function saveNavLayout() {
  const nav = $('#nav');
  if (!nav || !DB || !DB.settings) return;

  const navOrder = [];
  const navGroups = [];

  for (const child of nav.children) {
    if (child.classList.contains('nav-group')) {
      const gid = child.dataset.group;
      const name = child.querySelector('.nav-group-name')?.textContent || '分组';
      const collapsed = child.classList.contains('collapsed');
      const itemEls = [...child.querySelectorAll('.nav-group-items > a[data-nav]')];
      const ids = itemEls.map(a => a.dataset.nav);
      navOrder.push(...ids);
      if (ids.length) navGroups.push({ id: gid, name, items: ids, collapsed });
    } else if (child.tagName === 'A' && child.dataset.nav) {
      navOrder.push(child.dataset.nav);
    }
  }

  const curOrder = DB.settings.navOrder;
  const curGroups = DB.settings.navGroups;
  const orderChanged = !(Array.isArray(curOrder) && curOrder.length === navOrder.length && curOrder.every((v, i) => v === navOrder[i]));
  const groupsChanged = JSON.stringify(curGroups || []) !== JSON.stringify(navGroups);

  if (!orderChanged && !groupsChanged) return;

  DB.settings.navOrder = navOrder;
  DB.settings.navGroups = navGroups;
  const patch = {};
  if (orderChanged) patch.navOrder = navOrder;
  if (groupsChanged) patch.navGroups = navGroups;
  try {
    await API.updateSettings(patch);
  } catch (err) {
    handleError(err);
  }
}

/** 只存分组折叠状态（点分组头时用，顺序没变）。 */
async function saveNavGroups() {
  const nav = $('#nav');
  if (!nav || !DB || !DB.settings) return;
  const navGroups = [];
  for (const child of nav.children) {
    if (!child.classList.contains('nav-group')) continue;
    const gid = child.dataset.group;
    const name = child.querySelector('.nav-group-name')?.textContent || '分组';
    const collapsed = child.classList.contains('collapsed');
    const ids = [...child.querySelectorAll('.nav-group-items > a[data-nav]')].map(a => a.dataset.nav);
    if (ids.length) navGroups.push({ id: gid, name, items: ids, collapsed });
  }
  if (JSON.stringify(DB.settings.navGroups || []) === JSON.stringify(navGroups)) return;
  DB.settings.navGroups = navGroups;
  try {
    await API.updateSettings({ navGroups });
  } catch (err) {
    handleError(err);
  }
}

export function navBadge(v) {
  /* 数字**由后端下发**（`GET /api/state` 的 `counts.installmentsActive` /
     `depreciationsActive`），前端只渲染。此前在这里
     `DB.installments.filter(i => i.status === 'active' && …)` 自己数 ——
     「什么算进行中」这条判据因此存在两份，而它们分列在两个文件里，
     改一处漏一处时界面上的角标会安静地变成错的（不报错、不白屏）。
     `kind_of`（老库无 kind 列时默认 payment）与写接口的守卫是同一份判据。 */
  const c = DB.counts || {};
  if (v === 'installments') return c.installmentsActive || '';
  if (v === 'depreciations') return c.depreciationsActive || '';
  return '';
}

/* ------------------------------------------------------------
 * 视图注册表：取数与渲染
 * ------------------------------------------------------------
 * 以前是一段 switch：加一个视图要同时改「菜单」「路由编码」「路由解码」
 * 「render 分支」四处，其中编码与解码还是**分开写的两处手写对称逻辑** ——
 * 漏一侧的表现是「筛选刷新后静默丢失」，不报错也不白屏，最难查。
 *
 * 现在每个视图声明自己怎么取数、怎么渲染；带参数的视图在 router.js 的
 * VIEW_ROUTES 里把编码与解码写在**同一个对象**里，物理上无法单边漂移。
 *
 * `guard` + `fallback`：进入条件不满足时的退路（目前只有对账会用）。
 * ------------------------------------------------------------ */
export const VIEW_RENDERERS = {
  /* 首屏视图：静态导入，无需懒加载（见上方说明） */
  dashboard: {
    load: async () => setDASH(await API.dashboard()),
    render: renderDashboard,
  },
  accounts: {
    render: async (v) => (await loadAccounts()).renderAccounts(v),
  },
  /* 科目管理（企业账本专属）：五要素科目树管理 —— 改名 / 编码 / 加子科目 /
     删除 / 归档。与个人账本的「账户管理」+「分类与标签」对位。
     guard 判账本类型，企业 / 团队以外的账本粘老链接 #/chart 直接退回总览。 */
  chart: {
    guard: () => {
      const lid = getUser()?.defaultLedgerId || '';
      const ledger = (LEDGERS || []).find(l => l.id === lid);
      const kind = ledger?.kind || '';
      return kind === 'enterprise' || kind === 'team';
    },
    fallback: 'dashboard',
    render: async (v) => (await loadChart()).renderChart(v),
  },
  investment: {
    /* 关停闸第三道：**路由进不来**。
       模块关掉时后端根本不注册 `/api/investment`（404 不是 500），
       所以必须在这里挡住取数，否则用户会看到「加载失败：404」——
       那是把「按设计关停」渲染成了「服务出故障」。
       老收藏 / 老链接（#/positions 已被别名归一到这里）同样走这条退路。 */
    guard: () => moduleEnabled('investment'),
    fallback: 'dashboard',
    load: async () => setINVESTMENT(await API.investment()),
    render: async (v) => (await loadInvestment()).renderInvestment(v),
  },
  tx: {
    load: async () => setTXPAGE(await API.transactions((await loadTx()).txQuery())),
    render: async (v) => (await loadTx()).renderTx(v),
  },
  fx: {
    load: async () => setFXPAGE(await API.fxPnl(FX_FILTER)),
    render: async (v) => (await loadFx()).renderFx(v),
  },
  /* 负债管理（个人账本专属）：经过负债科目的往来转账按对象归组。
     guard 判账本类型而不只是菜单可见性 —— 企业 / 团队账本里直接粘
     `#/liabilities` 也要退回总览（后端接口同样回 404，拦在取数之前）。
     判据用 LEDGERS 的 kind（切账本立即可判），与 wardrobe 的 guard 同款；
     账本未加载时放行，让后端 404 兜底，不卡在白屏。 */
  liabilities: {
    guard: () => {
      const lid = getUser()?.defaultLedgerId || '';
      const ledger = (LEDGERS || []).find(l => l.id === lid);
      return !ledger || ledger.kind === 'personal';
    },
    fallback: 'dashboard',
    load: async () => setLIABPAGE(await API.liabilities()),
    render: async (v) => (await loadLiabilities()).renderLiabilities(v),
  },
  recon: {
    // 直接打开 #/recon（或链接里的账户已被删除）→ 退回账户页，地址栏也一并改回来
    guard: () => !!(RECON_CTX.accountId && accById(RECON_CTX.accountId)),
    fallback: 'accounts',
    load: async () => {
      setRECON_BOARD(await API.reconBoard(RECON_CTX.accountId, { on: RECON_CTX.on }));
      setRECONS(await API.reconciliations({ accountId: RECON_CTX.accountId }));
    },
    render: async (v) => (await loadRecon()).renderReconBoard(v),
  },
  account: {
    // 同上：链接里的账户没了（或地址栏被手改成乱码）→ 退回账户页并改写地址
    guard: () => !!(ACCOUNT_CTX.accountId && accById(ACCOUNT_CTX.accountId)),
    fallback: 'accounts',
    load: async () => setACCOUNT_OV(await API.accountOverview(ACCOUNT_CTX.accountId)),
    render: async (v) => (await loadAccount()).renderAccountDetail(v),
  },
  /* 版本历史：只读说明页，无参数、无守卫。入口只有一处 ——
     设置 → 系统设置 → 「系统信息」卡片上的按钮（另有收藏 / 直接粘地址）。
     取到的那份载荷缓存在模块内（见 views/changelog.js），所以「进来看一眼又出去、
     再进来」不会重复打接口。 */
  changelog: {
    load: async () => (await loadChangelog()).loadChangelog(),
    render: async (v) => (await loadChangelog()).renderChangelog(v),
  },
  /* 系统架构：只读二级页，无参数、无 guard。
     入口是「系统信息」卡片上的真链接；正文按标签按需取（不一次拉五份大文档）。
     清单失败时页面自己显示重试卡片，所以这里不抛错覆盖成通用兜底。 */
  architecture: {
    load: async () => (await loadArchitecture()).loadArchitectureList(),
    render: async (v) => (await loadArchitecture()).renderArchitecture(v),
  },
  /* 操作日志（审计）：列表 + 汇总两个只读接口，**只认当前账本**
     （没有范围档位，见 `views/audit.js` 抬头）。
     无 `guard`：它不是可关停模块 —— 关掉投资模块，操作照样要被记下来。

     ⚠️ 两个接口都**不发 `scope`** ⇒ 一起落在后端的缺省值（当前账本）上。
     若只给其中一个塞个别的 scope，就会出现「计数按一个口径、列表按另一个」
     这种自相矛盾的页面。 */
  audit: {
    load: async () => {
      const A = await loadAudit();
      setAUDIT_PAGE(await API.auditLogs(A.auditQuery()));
      setAUDIT_STATS(await API.auditOverview({}));
    },
    render: async (v) => (await loadAudit()).renderAudit(v),
  },
  /* 凭证明细（独立一级菜单视图）：凭证明细列表 + 筛选 + 分页。
     2026-10-17 从设置标签提升出来，并与试算平衡表拆成两个独立页面。
     取数只需 journalEntries（凭证明细列表）；试算平衡表有自己的页面与取数。 */
  journal: {
    load: async () => setJRPAGE(await API.journalEntries(JR_FILTER)),
    render: async (v) => (await loadJournal()).renderJournal(v),
  },
  /* 试算平衡表（独立一级菜单视图）：全账借贷合计与余额。
     不随凭证明细的区间筛选变化 —— 永远是全账口径，无 period 参数。 */
  trial_balance: {
    load: async () => setJRTRIAL(await API.trialBalance({})),
    render: async (v) => (await loadTrialBalance()).renderTrialBalance(v),
  },
  /* 财务报表（可关停模块）：资产负债表 + 利润表。
     关停闸第三道：路由进不来。后端关停时不注册 /api/financial_statements
     （404 而非 500），guard 先判 moduleEnabled 挡住取数。
     **仅企业 / 团队账本可见**：个人账本不需要财务报表，guard 同时判账本类型。 */
  financial_statements: {
    guard: () => {
      if (!moduleEnabled('financial_statements')) return false;
      const lid = getUser()?.defaultLedgerId || '';
      const ledger = (LEDGERS || []).find(l => l.id === lid);
      /* 账本不存在 / 未加载时放行（让后端 404 兜底，不卡在白屏） */
      return !ledger || ledger.kind !== 'personal';
    },
    fallback: 'dashboard',
    load: async () => {
      setFS_BALANCE_SHEET(await API.balanceSheet({}));
      setFS_INCOME_STATEMENT(await API.incomeStatement(FS_FILTER));
      setFS_CASH_FLOW(await API.cashFlow(FS_FILTER));
    },
    render: async (v) => (await loadFinancialStatements()).renderFinancialStatements(v),
  },
  /* 回收站（hidden 视图）：软删除的流水，可恢复 / 彻底删除。
     不进左侧菜单 —— 只通过凭证明细页内的回收站图标进入。 */
  trash: {
    load: async () => setTRASH(await API.trash({})),
    render: async (v) => (await loadTrash()).renderTrash(v),
  },
  /* AI 助手「全屏聊天页」（hidden 视图，声明见 catalog.js 的 ai_chat）：
     这一页**不在这里取数** —— 会话列表与消息历史全部由 core/ai-assistant.js 抽出的
     共享聊天控制器负责（它是会话的唯一来源，全屏页只是它的第二个挂载点）。
     所以没有 `load`；取数发生在视图内部 attach 之后（见 views/ai-chat.js 抬头）。 */
  ai_chat: {
    /* 关停闸第三道：**路由进不来**。ai_assistant 关停时后端不注册 /api/ai-assistant
       （404 而非 500），用户从收藏夹 / 聊天记录里点开 #/ai_chat 就会看到
       「加载失败：404」—— 那是把「按设计关停」渲染成了「服务出故障」。
       fallback 回总览，与 investment / wardrobe / financial_statements 同款。 */
    guard: () => moduleEnabled('ai_assistant'),
    fallback: 'dashboard',
    render: async (v) => (await loadAiChat()).renderAiChat(v),
  },
  installments: {
    guard: () => moduleEnabled('installment'),
    fallback: 'dashboard',
    load: async () => setINSTS(await API.installments()),
    render: async (v) => (await loadInstallments()).renderInstallments(v),
  },
  depreciations: {
    guard: () => moduleEnabled('depreciation'),
    fallback: 'dashboard',
    load: async () => setDEPRS(await API.depreciations()),
    render: async (v) => (await loadDepreciations()).renderDepreciations(v),
  },
  recurring: {
    guard: () => moduleEnabled('recurring'),
    fallback: 'dashboard',
    load: async () => setRECURRING(await API.recurring()),
    render: async (v) => (await loadRecurring()).renderRecurring(v),
  },
  income_share: {
    /* 关停闸第三道：路由进不来。后端关停时不注册 `/api/income-share`
       （404 而非 500），这里挡住取数，否则用户看到「加载失败：404」——
       那是把「按设计关停」渲染成了「服务出故障」。
       关停不影响已记账的账：收款 / 摊销流水与凭证照旧参与试算平衡，
       只是不再自动摊销。 */
    guard: () => {
      if (!moduleEnabled('income_share')) return false;
      const lid = getUser()?.defaultLedgerId || '';
      const ledger = (LEDGERS || []).find(l => l.id === lid);
      return !ledger || ledger.kind === 'enterprise' || ledger.kind === 'team';
    },
    fallback: 'dashboard',
    load: async () => setINCOMESHARES(await API.incomeShares()),
    render: async (v) => (await loadIncomeShare()).renderIncomeShare(v),
  },
  closings: {
    /* 月末结账（企业 / 团队账本专属）。guard 在取数前判账本类型：
       个人账本直接粘 #/closings 时退回总览，且不会发出任何 closings 请求。 */
    guard: () => {
      const lid = getUser()?.defaultLedgerId || '';
      const ledger = (LEDGERS || []).find(l => l.id === lid);
      return !ledger || ledger.kind === 'enterprise' || ledger.kind === 'team';
    },
    fallback: 'dashboard',
    render: async (v) => (await loadClosings()).renderClosings(v),
  },
  invoices: {
    /* 发票管理（企业账本专属）：销项 / 进项 / 费用小票。
       仅企业 / 团队账本可见 —— guard 判账本类型，与 income_share 同款。
       不是可关停模块 —— 发票是企业账本的基础功能，路由常驻注册。 */
    guard: () => {
      const lid = getUser()?.defaultLedgerId || '';
      const ledger = (LEDGERS || []).find(l => l.id === lid);
      return !ledger || ledger.kind === 'enterprise' || ledger.kind === 'team';
    },
    fallback: 'dashboard',
    render: async (v) => (await loadInvoices()).renderInvoices(v),
  },
  todo: {
    guard: () => moduleEnabled('todo'),
    fallback: 'dashboard',
    load: async () => {
      setTODO_TASKS(await API.todoTasks());
      setTODO_RULES(await API.todoRules());
    },
    render: async (v) => (await loadTodo()).renderTodo(v),
  },
  wardrobe: {
    /* 关停闸第三道：模块关掉时后端根本不注册 `/api/wardrobe`（404 不是 500），
       所以必须在这里挡住取数，否则用户会看到「加载失败：404」——
       那是把「按设计关停」渲染成了「服务出故障」。
       **仅个人账本可用**：企业账本里 guard 直接拦，不依赖 META 刷新。 */
    guard: () => {
      if (!moduleEnabled('wardrobe')) return false;
      const lid = getUser()?.defaultLedgerId || '';
      const ledger = (LEDGERS || []).find(l => l.id === lid);
      return !ledger || ledger.kind === 'personal';
    },
    fallback: 'dashboard',
    load: async () => setWARDROBE(await API.wardrobe(wardrobeQuery())),
    render: async (v) => (await loadWardrobe()).renderWardrobe(v),
  },
  assets: {
    /* 关停闸第三道：模块关掉时后端根本不注册 `/api/assets`（404 不是 500），
       所以必须在这里挡住取数，否则用户会看到「加载失败：404」——
       那是把「按设计关停」渲染成了「服务出故障」。 */
    guard: () => moduleEnabled('assets'),
    /* ⚠️ 这里**只判模块开关**，不判「资产 id 是否有效」——
       fallback 指向自己是**没有用的**：registry 判完 guard 失败后回退到 fallback，
       拿到的还是同一个渲染器，接着照样跑 load。
    资产有效性必须在 load 里、**store 刷新之后**判（见下）。 */
    fallback: 'dashboard',
    /* **同一个 view id** 扛三个页面，靠 `ASSET_CTX` 分流：
       `#/assets` 列表 / `#/assets/settings` 资产管理设置 / `#/assets/<id>` 详情。
       复用同一个 view id 是为了让侧栏高亮 / 面包屑 / 模块 guard 都不用写第二遍。 */
    load: async () => {
          /* 两个模块的懒加载器都在这里首次用到，因此这个视图的模块图
             （assets.js + asset-detail.js）在进入本页时才被拉下来。 */
          const A = await loadAssets();
          /* 详情页也要连全局快照一起取：卡片上的分类徽标、以及 `txTitle` /
             `txMetaText` 用的分类 / 账户 / 标签对照表都在 ASSETS 里，缺了会渲染成空白。 */
          setASSETS(await API.assets(A.assetsQuery()));

          /* 🚨 资产 id 的有效性**必须在这里、且在 store 刷新之后**判。
             之前放在 guard 里是错的：guard 跑的时候 store 可能还是**上一次的快照**，
             甚至是空的（首次直接访问详情页），于是「列表里没有它」被误判成
             「资产不存在」→ fallback 到自己 → load 又照旧发详情请求 → 404
             「加载失败：资产 不存在」（实测踩过：打开回收站里那件资产的详情页必现）。

             顺带说明为什么不能在 guard 里判：`fallback: 'assets'` 就是它自己，
             判失败后回退到的还是同一个渲染器，guard 不会被再检查一次。 */
          /* 子页 `#/assets/settings`（分类管理 + 资产回收站）要的是另一份数据，
             提前返回，不走下面「详情」那一套。 */
          if (ASSET_CTX.sub === ASSET_SUB_SETTINGS) {
            await (await loadAssetAdmin()).loadAssetAdminData();
            return;
          }

          if (ASSET_CTX.assetId && !A.assetById(ASSET_CTX.assetId)) {
            setASSET_CTX({ assetId: '' });
            syncRoute(true);
            toast('该资产已被删除，或现在在回收站里', 'error');
          }

          if (ASSET_CTX.assetId) {
            await (await loadAssetDetail()).loadAssetDetail(ASSET_CTX.assetId);
          }
        },
        /* ⚠️ 必须是**函数**而不是 `cond ? A : B`：对象字面量在模块加载时就求值了，
           那时 `ASSET_CTX.assetId` 还是空的 —— 于是 detail 分支永远进不去，
           点卡片只会「URL 变了、页面还是列表」（实测踩过）。 */
        render: async (v) => {
          if (ASSET_CTX.sub === ASSET_SUB_SETTINGS) return (await loadAssetAdmin()).renderAssetSettings(v);
          return ASSET_CTX.assetId
            ? (await loadAssetDetail()).renderAssetDetail(v)
            : (await loadAssets()).renderAssets(v);
        },
      },
      reports: {
        guard: () => moduleEnabled('reports'),
        fallback: 'dashboard',
        render: async (view) => {
          // 模块首页：重定向到第一个面板（老路由 #/ai_panel 由 VIEW_ALIASES 归一到这里）
          const panels = DB?.settings?.reportsPanels || [];
          const firstPanelId = panels[0]?.id || 'default';
          (await loadReports()).renderReportsPanel(view, firstPanelId);
        },
      },
      clouddrive: {
        load: async () => (await loadClouddrive()).loadClouddrive(),
        render: async (v) => (await loadClouddrive()).renderClouddrive(v),
      },
      api_test: {
        render: async (v) => (await loadApiTest()).renderApiTest(v),
      },
      /* MCP 配置（底部工具页）：配置片段 + 运行时 tools/list。
         无 guard：它不是可关停模块，也不依赖账本类型 —— 任何登录用户
         都能看到「怎么把本服务挂进 dsh」。（工具清单取不到时页面自己降级，
         见 views/mcp.js 抬头。） */
      mcp: {
        render: async (v) => (await loadMcp()).renderMcp(v),
      },
      settings: {
        load: async () => (await loadSettingsTabData()).loadSettingsTabData(),
        render: async (v) => (await loadSettings()).renderSettings(v),
      },
    };

/** 按当前视图向后端取数，再交给对应渲染函数。 */

/* 上一次渲染过的视图 id。这里**只有一个用途**：从 AI 全屏聊天页离开时，
   解绑它对共享聊天控制器的挂载点（见 render 里的说明）。 */
let lastRenderedView = '';

export async function render() {
  renderShell();
  const view = $('#view');
  view.innerHTML = '<div class="empty">加载中…</div>';
  try {
    let v = VIEW_RENDERERS[currentView];
    if (v && v.guard && !v.guard()) {
      setCurrentView(v.fallback);
      syncRoute(true);
      renderShell();
      v = VIEW_RENDERERS[v.fallback];
    }
    /* 离开 AI 全屏聊天页 → 解绑它对共享聊天控制器的挂载。
       为什么必须显式做：控制器是**模块级单例**，弹窗与全屏页是它的两个挂载点；
       上一行的 innerHTML 已经把全屏页那棵 DOM 清掉了，若不解绑，控制器之后每次
       状态变化仍会回调到那棵离线的树上（视图自己也用 isConnected 兜过底，
       这里是主动的一手，保证「离开就干净」而不是「下次状态变化才干净」）。
       ⚠️ 位置在 guard 之后：模块被关停时当前视图会被改成 fallback（dashboard），
       这一句照样成立，不会把「关停回退」变成「留在页面上」。 */
    if (lastRenderedView === 'ai_chat' && currentView !== 'ai_chat') {
      try { (await loadAiChat()).teardownAiChat(); } catch { /* 拆卸失败不该挡导航 */ }
    }
    lastRenderedView = currentView;
    if (!v) {
      view.innerHTML = '<div class="empty">未实现</div>';
      return;
    }
    if (v.load) await v.load();
    /* ⚠️ 这里**必须 await**：视图模块改成了懒加载（见文件上方 lazy() 的说明），
       `v.render` 因此变成 async ——首次进入某个菜单时它要先 import 那个模块。
       漏掉 await 会让它返回一个尚未落地的 Promise：页面停在「加载中…」，
       而 import 失败还会被吞成静默空白，连报错都没有。 */
    await v.render(view);
  } catch (err) {
    view.innerHTML = `<div class="empty">加载失败：${escapeHtml(err.message || err)}</div>`;
    handleError(err);
  }
}
