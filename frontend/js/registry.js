/* ============================================================
 * 视图注册表：一级菜单、设置标签、外壳渲染与 render 调度。
 *
 * 新增视图只需要在这里登记 —— 菜单、标题、取数、渲染都从这一份声明长出来。
 * ============================================================ */
import { API } from './core/api.js';
import { $, escapeHtml } from './core/dom.js';
import { handleError } from './core/notify.js';
import { onRouteEvent, syncRoute, viewHref } from './core/router.js';
import {
    DB,
    FX_FILTER,
    RECON_CTX,
    SET_TAB,
    STAT_FILTER,
    accById,
    currentView,
    setCurrentView,
    setDASH,
    setFXPAGE,
    setINSTS,
    setPOSITIONS,
    setRECONS,
    setRECON_BOARD,
    setSTATS,
    setTXPAGE,
  } from './core/store.js';
import { renderAccounts } from './views/accounts.js';
import { renderDashboard } from './views/dashboard.js';
import { renderFx } from './views/fx.js';
import { renderInstallments } from './views/installments.js';
import { renderPositions } from './views/positions.js';
import { renderReconBoard } from './views/recon.js';
import { loadSettingsTabData, renderSettings, settingsTabBadge } from './views/settings/index.js';
import { renderStats } from './views/stats.js';
import { renderTx, txQuery } from './views/tx.js';

export const VIEWS = [
  { v: 'dashboard', lbl: '总览', svg: '<path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/>' },
  { v: 'accounts', lbl: '账户', svg: '<path d="M20 4H4c-1.11 0-2 .89-2 2v12c0 1.1.89 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.11-.9-2-2-2zm0 14H4v-6h16v6zm0-10H4V6h16v2z"/>' },
  /* 持仓独立成页：买卖之后承载数量与成本的那些科目由后端按标的自动维护，
     不进账户页也不进账户下拉 —— 持仓必须有自己的落点，否则买完就无处可看。 */
  { v: 'positions', lbl: '持仓', svg: '<path d="M3 3h8v8H3V3zm10 0h8v5h-8V3zM3 13h8v8H3v-8zm10-3h8v11h-8V10z"/>' },
  { v: 'tx', lbl: '流水', svg: '<path d="M3 6h18v2H3zm0 5h18v2H3zm0 5h18v2H3z"/>' },
  { v: 'fx', lbl: '汇兑', svg: '<path d="M6.99 11L3 15l3.99 4v-3H14v-2H6.99v-3zM21 9l-3.99-4v3H10v2h7.01v3L21 9z"/>' },
  /* 「对账」不再是左侧一级菜单：对账天然属于**某一个账户**（账单周期、期初期末、
     逐笔核对都挂在账户上），常驻菜单只会让人先在空页上选账户。入口改到账户卡片上。
     这里保留这一项但标记 `hidden`，是为了让 renderShell 的页面标题 / 面包屑照旧工作。 */
  { v: 'recon', lbl: '对账', hidden: true, svg: '<path d="M19 3H5c-1.11 0-2 .89-2 2v14c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.11-.9-2-2-2zm-9 14l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/>' },
  { v: 'installments', lbl: '分期', svg: '<path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/>' },
  { v: 'stats', lbl: '统计', svg: '<path d="M3.5 18.49l6-6.01 4 4L22 6.92l-1.41-1.41-7.09 7.97-4-4L2 16.99z"/>' },
  { v: 'settings', lbl: '设置', svg: '<path d="M19.43 12.98c.04-.32.07-.65.07-.98 0-.33-.03-.66-.07-.98l2.11-1.65c.19-.15.24-.42.12-.64l-2-3.46c-.12-.22-.39-.3-.61-.22l-2.49 1c-.52-.4-1.08-.73-1.69-.98l-.38-2.65C14.46 2.18 14.25 2 14 2h-4c-.25 0-.46.18-.49.42l-.38 2.65c-.61.25-1.17.59-1.69.98l-2.49-1c-.23-.09-.49 0-.61.22l-2 3.46c-.13.22-.07.49.12.64l2.11 1.65c-.04.32-.07.65-.07.98 0 .33.03.66.07.98l-2.11 1.65c-.19.15-.24.42-.12.64l2 3.46c.12.22.39.3.61.22l2.49-1c.52.4 1.08.73 1.69.98l.38 2.65c.03.24.24.42.49.42h4c.25 0 .46-.18.49-.42l.38-2.65c.61-.25 1.17-.59 1.69-.98l2.49 1c.23.09.49 0 .61-.22l2-3.46c.12-.22.07-.49-.12-.64l-2.11-1.65zM12 15.5c-1.93 0-3.5-1.57-3.5-3.5s1.57-3.5 3.5-3.5 3.5 1.57 3.5 3.5-1.57 3.5-3.5 3.5z"/>' },
];

/**
 * 设置页的标签页。
 *
 * 「回收站」「凭证」原本是左侧一级菜单，但它们都属于「偶尔进去看一眼 / 处理一下」
 * 的账务工具，常驻菜单只会稀释导航；移进设置后左侧只剩下天天要点的入口。
 * `badge` 由 :func:`settingsTabBadge` 动态给出（如回收站待处理笔数）。
 *
 * 「数据库」放在 `config` 组最后：切库要重启 + 数据不随之迁移，
 * 与「数据管理」相邻但性质完全不同 —— 后者是备份恢复，它是存储后端本身。
 */

export const SETTINGS_TABS = [
  { t: 'appearance', lbl: '外观', grp: 'config' },
  { t: 'currency', lbl: '币种与汇率', grp: 'config' },
  { t: 'taxonomy', lbl: '分类与标签', grp: 'config' },
  { t: 'data', lbl: '数据管理', grp: 'config' },
  { t: 'database', lbl: '数据库', grp: 'config' },
  { t: 'closing', lbl: '月末结账', grp: 'ledger' },
  { t: 'trash', lbl: '回收站', grp: 'ledger' },
  { t: 'journal', lbl: '凭证', grp: 'ledger' },
];

export const settingsTabLabel = t => (SETTINGS_TABS.find(x => x.t === t) || {}).lbl || '';

/* ------------------------------------------------------------
 * 5.1 视图路由：每个视图一个「子链接」
 * ------------------------------------------------------------
 * 单页应用默认只有一个 URL —— 刷新必然回到初始视图，链接也没法分享。
 * 这里把「当前视图 + 视图内状态」编码进 location.hash：
 *
 *   #/dashboard                        总览
 *   #/accounts                         账户（只列资金账户）
 *   #/positions                        持仓（按标的聚合，后端自动维护的持仓科目）
 *   #/tx?accountId=acc_xxx&page=2      流水（筛选条件跟着链接走）
 *   #/fx?period=year                   汇兑（周期段落）
 *   #/installments                     分期
 *   #/stats?period=3m                  统计
 *   #/recon/acc_xxx?on=2026-08-01      对账（对账天然属于某账户 → 账户 id 走子路径）
 *   #/settings/database                设置（标签走子路径）
 *
 * 导航用 history.pushState 而不是直接改 location.hash：pushState 不派发
 * hashchange，程序内跳转不会「自己触发自己」再渲染一遍；只有用户前进 / 后退 /
 * 手改地址栏时才由 popstate / hashchange 统一走 :func:`onRouteEvent`。
 *
 * 视图内的软状态（筛选、翻页、周期）用 replaceState 原地改写 URL：链接始终
 * 可复制、可收藏、刷新可复现，但不会把浏览历史塞满。
 * ------------------------------------------------------------ */

/** 白名单取值：手改地址栏塞了非法值就退回默认值。 */

export function renderShell() {
  // `hidden` 的视图（对账）不进导航：它只通过账户卡片进入，但仍需参与标题 / 面包屑的查表
  // 导航项是真链接（`<a href="#/xxx">`）：可中键开新标签、右键复制子链接
  $('#nav').innerHTML = VIEWS.filter(v => !v.hidden).map(v => {
    const badge = navBadge(v.v);
    return `<a href="${viewHref(v.v)}" data-nav="${v.v}" class="${v.v === currentView ? 'active' : ''}">
      <svg viewBox="0 0 24 24" fill="currentColor">${v.svg}</svg>
      <span>${v.lbl}</span>
      ${badge ? `<span class="badge">${badge}</span>` : ''}
    </a>`;
  }).join('');

  const lbl = VIEWS.find(v => v.v === currentView)?.lbl || '';
  $('#page-title').textContent = lbl;
  $('#crumb').textContent = '工作台 / ' + lbl + (currentView === 'settings' ? ' / ' + settingsTabLabel(SET_TAB) : '');
  // 标题带上当前页面：收藏 / 多标签页时一眼分得清
  document.title = `${lbl} · 个人记账工作台`;

  $('#base-cur').innerHTML = DB.currencies
    .map(c => `<option value="${c.code}" ${c.code === DB.settings.baseCurrency ? 'selected' : ''}>${c.symbol} ${c.code} · ${c.name}</option>`)
    .join('');

  $('#foot-accounts').textContent = `账户 ${DB.counts.accounts}`;
  $('#foot-tx').textContent = `流水 ${DB.counts.transactions}`;
}

export function navBadge(v) {
  // 「对账」已不是菜单项，差异提示改由总览的告警条 + 账户卡片上的差异徽标承担
  if (v === 'installments') {
    const active = DB.installments.filter(i => i.status === 'active').length;
    return active ? active : '';
  }
  return '';
}

/** 按当前视图向后端取数，再交给对应渲染函数。 */

export async function render() {
  renderShell();
  const view = $('#view');
  view.innerHTML = '<div class="empty">加载中…</div>';
  try {
    switch (currentView) {
      case 'dashboard':
        setDASH(await API.dashboard());
        renderDashboard(view);
        break;
      case 'stats':
        setSTATS(await API.stats({ period: STAT_FILTER.period }));
        renderStats(view);
        break;
      case 'tx':
        setTXPAGE(await API.transactions(txQuery()));
        renderTx(view);
        break;
      case 'fx':
        setFXPAGE(await API.fxPnl(FX_FILTER));
        renderFx(view);
        break;
      case 'recon':
        // 直接打开 #/recon（或链接里的账户已被删除）→ 退回账户页，地址栏也一并改回来
        if (!RECON_CTX.accountId || !accById(RECON_CTX.accountId)) {
          setCurrentView('accounts');
          syncRoute(true);
          renderShell();
          renderAccounts(view);
          break;
        }
        setRECON_BOARD(await API.reconBoard(RECON_CTX.accountId, { on: RECON_CTX.on }));
        setRECONS(await API.reconciliations({ accountId: RECON_CTX.accountId }));
        renderReconBoard(view);
        break;
      case 'installments':
        setINSTS(await API.installments());
        renderInstallments(view);
        break;
      case 'accounts':
        renderAccounts(view);
        break;
      case 'positions':
        setPOSITIONS(await API.positions());
        renderPositions(view);
        break;
      case 'settings':
        await loadSettingsTabData();
        renderSettings(view);
        break;
      default:
        view.innerHTML = '<div class="empty">未实现</div>';
    }
  } catch (err) {
    view.innerHTML = `<div class="empty">加载失败：${escapeHtml(err.message || err)}</div>`;
    handleError(err);
  }
}
