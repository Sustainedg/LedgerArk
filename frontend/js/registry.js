/* ============================================================
 * 视图注册表：一级菜单、设置标签、外壳渲染与 render 调度。
 *
 * 新增视图只需要在这里登记 —— 菜单、标题、取数、渲染都从这一份声明长出来。
 * ============================================================ */
import { API } from './core/api.js';
import { VIEWS, settingsTabLabel } from './core/catalog.js';
import { $, escapeHtml } from './core/dom.js';
import { handleError } from './core/notify.js';
import { syncRoute, viewHref } from './core/router.js';
import {
    DB,
    FX_FILTER,
    ACCOUNT_CTX,
    RECON_CTX,
    SET_TAB,
    STAT_FILTER,
    accById,
    currentView,
    moduleEnabled,
    setACCOUNT_OV,
    setCurrentView,
    setDASH,
    setFXPAGE,
    setINSTS,
    setINVESTMENT,
    setRECONS,
    setRECON_BOARD,
    setSTATS,
    setTXPAGE,
} from './core/store.js';
import { renderAccountDetail } from './views/account.js';
import { renderAccounts } from './views/accounts.js';
import { renderDashboard } from './views/dashboard.js';
import { renderFx } from './views/fx.js';
import { renderInstallments } from './views/installments.js';
import { renderInvestment } from './views/investment/index.js';
import { renderReconBoard } from './views/recon.js';
import { renderSettings } from './views/settings/index.js';
import { loadSettingsTabData } from './views/settings/load.js';
import { renderStats } from './views/stats.js';
import { renderTx, txQuery } from './views/tx.js';

/**
 * 一级菜单里**可见**的视图。
 *
 * 两道过滤：
 *   ① `hidden` —— 属于某个账户的子页面（对账 / 账户详情），只从账户卡片进入；
 *   ② `module` —— 可关停的功能模块（投资）。**关了就不渲染**，
 *      这是「四道闸」里的第二道；漏了它就是「菜单没了但地址栏还能进」的半关停。
 */
export const visibleViews = () =>
  VIEWS.filter(v => !v.hidden && (!v.module || moduleEnabled(v.module)));

export function renderShell() {
  // `hidden` 的视图（对账）不进导航：它只通过账户卡片进入，但仍需参与标题 / 面包屑的查表
  // 导航项是真链接（`<a href="#/xxx">`）：可中键开新标签、右键复制子链接
  $('#nav').innerHTML = visibleViews().map(v => {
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
  document.title = `${lbl} · LedgerArk`;

  // 币种下拉只出现金类（排除证券标的），且只显示中文名（去掉符号与英文代码）
  $('#base-cur').innerHTML = DB.currencies
    .filter(c => !c.kind || c.kind === 'currency')
    .map(c => `<option value="${c.code}" ${c.code === DB.settings.baseCurrency ? 'selected' : ''}>${c.name}</option>`)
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
  dashboard: {
    load: async () => setDASH(await API.dashboard()),
    render: renderDashboard,
  },
  accounts: {
    render: renderAccounts,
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
    render: renderInvestment,
  },
  tx: {
    load: async () => setTXPAGE(await API.transactions(txQuery())),
    render: renderTx,
  },
  fx: {
    load: async () => setFXPAGE(await API.fxPnl(FX_FILTER)),
    render: renderFx,
  },
  recon: {
    // 直接打开 #/recon（或链接里的账户已被删除）→ 退回账户页，地址栏也一并改回来
    guard: () => !!(RECON_CTX.accountId && accById(RECON_CTX.accountId)),
    fallback: 'accounts',
    load: async () => {
      setRECON_BOARD(await API.reconBoard(RECON_CTX.accountId, { on: RECON_CTX.on }));
      setRECONS(await API.reconciliations({ accountId: RECON_CTX.accountId }));
    },
    render: renderReconBoard,
  },
  account: {
    // 同上：链接里的账户没了（或地址栏被手改成乱码）→ 退回账户页并改写地址
    guard: () => !!(ACCOUNT_CTX.accountId && accById(ACCOUNT_CTX.accountId)),
    fallback: 'accounts',
    load: async () => setACCOUNT_OV(await API.accountOverview(ACCOUNT_CTX.accountId)),
    render: renderAccountDetail,
  },
  installments: {
    load: async () => setINSTS(await API.installments()),
    render: renderInstallments,
  },
  stats: {
    load: async () => setSTATS(await API.stats({ period: STAT_FILTER.period })),
    render: renderStats,
  },
  settings: {
    load: loadSettingsTabData,
    render: renderSettings,
  },
};

/** 按当前视图向后端取数，再交给对应渲染函数。 */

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
    if (!v) {
      view.innerHTML = '<div class="empty">未实现</div>';
      return;
    }
    if (v.load) await v.load();
    v.render(view);
  } catch (err) {
    view.innerHTML = `<div class="empty">加载失败：${escapeHtml(err.message || err)}</div>`;
    handleError(err);
  }
}
