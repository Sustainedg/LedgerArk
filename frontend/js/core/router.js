/* ============================================================
 * hash 子链接路由：状态 ⇄ URL 的编解码与导航。
 *
 * 换页 pushState、视图内软状态 replaceState —— 收口在这里，别在别处直接改 location.hash。
 * ============================================================ */
import { handleError } from '../core/notify.js';
import {
    FX_FILTER,
    JR_FILTER,
    RECON_CTX,
    RECON_SEL,
    ROUTE_HASH,
    SET_TAB,
    STAT_FILTER,
    TX_FILTER,
    currentView,
    setCurrentView,
    setRECON_CTX,
    setROUTE_HASH,
    setSET_TAB,
  } from '../core/store.js';
import { SETTINGS_TABS, VIEWS, render } from '../registry.js';

export const pickOne = (v, allowed, dflt) => (allowed.includes(v) ? v : dflt);

/** 周期段落的可选值（统计 / 汇兑 / 凭证三处的按钮组用的是同一套）。 */

export const PERIODS = ['month', '3m', 'year', 'all'];

export const isView = v => VIEWS.some(x => x.v === v);

/** 流水页的「无筛选」基线。裸链接（#/tx）与「重置筛选」共用，避免两处漂移。 */

export function resetTxFilter() {
  Object.assign(TX_FILTER, {
    type: '', accountId: '', tagIds: [], partyId: '', currency: '',
    category: '', q: '', from: '', to: '', page: 0,
  });
}

/** 把当前内存状态编码成 hash。 */

export function routeHash() {
  let path = '/' + currentView;
  const q = new URLSearchParams();

  if (currentView === 'settings') {
    path += '/' + SET_TAB;
    if (SET_TAB === 'journal') q.set('period', JR_FILTER.period);
  } else if (currentView === 'recon') {
    if (RECON_CTX.accountId) path += '/' + encodeURIComponent(RECON_CTX.accountId);
    if (RECON_CTX.on) q.set('on', RECON_CTX.on);
  } else if (currentView === 'tx') {
    const f = TX_FILTER;
    if (f.type) q.set('type', f.type);
    if (f.accountId) q.set('accountId', f.accountId);
    if (f.tagIds.length) q.set('tagIds', f.tagIds.join(','));
    if (f.partyId) q.set('partyId', f.partyId);
    if (f.currency) q.set('currency', f.currency);
    if (f.category) q.set('category', f.category);
    if (f.q) q.set('q', f.q);
    if (f.from) q.set('from', f.from);
    if (f.to) q.set('to', f.to);
    if (f.page > 0) q.set('page', String(f.page));
  } else if (currentView === 'stats') {
    q.set('period', STAT_FILTER.period);
  } else if (currentView === 'fx') {
    q.set('period', FX_FILTER.period);
  }

  const s = q.toString();
  return '#' + path + (s ? '?' + s : '');
}

/** 解析 hash 落回内存状态，返回规范化后的 hash（非法地址在此被纠正）。 */

export function applyRoute(hash) {
  const [pathPart, queryPart] = String(hash || '').replace(/^#/, '').split('?');
  const seg = pathPart.split('/').filter(Boolean);
  const q = new URLSearchParams(queryPart || '');

  // 空地址 / 未知视图 → 总览
  setCurrentView(isView(seg[0]) ? seg[0] : 'dashboard');

  if (currentView === 'settings') {
    const t = SETTINGS_TABS.find(x => x.t === seg[1]);
    setSET_TAB(t ? t.t : 'appearance');
    if (SET_TAB === 'journal') JR_FILTER.period = pickOne(q.get('period'), PERIODS, 'all');
  } else if (currentView === 'recon') {
    setRECON_CTX({ accountId: decodeURIComponent(seg[1] || ''), on: q.get('on') || '' });
  } else if (currentView === 'tx') {
    resetTxFilter();   // 先复位：裸链接 #/tx 应当回到「不带筛选」的流水页
    const f = TX_FILTER;
    f.type = q.get('type') || '';
    f.accountId = q.get('accountId') || '';
    f.tagIds = (q.get('tagIds') || '').split(',').map(s => s.trim()).filter(Boolean);
    f.partyId = q.get('partyId') || '';
    f.currency = q.get('currency') || '';
    f.category = q.get('category') || '';
    f.q = q.get('q') || '';
    f.from = q.get('from') || '';
    f.to = q.get('to') || '';
    f.page = Math.max(0, parseInt(q.get('page') || '0', 10) || 0);
  } else if (currentView === 'stats') {
    STAT_FILTER.period = pickOne(q.get('period'), PERIODS, '3m');
  } else if (currentView === 'fx') {
    FX_FILTER.period = pickOne(q.get('period'), PERIODS, 'all');
  }

  return routeHash();
}

/** 当前地址栏对应的规范 hash。onRouteEvent 靠它去重「自己写的地址」。 */

export function setUrl(h, push) {
  try {
    if (push) history.pushState(null, '', h);
    else history.replaceState(null, '', h);
  } catch (err) {
    // file:// 等不允许 pushState 的场景退回裸 hash；hashchange 会被 ROUTE_HASH 去重
    location.hash = h;
  }
}

/** 把内存状态同步到地址栏。不重绘 —— 调用方自己决定要不要 render。 */

export function syncRoute(replace = false) {
  const h = routeHash();
  const changed = location.hash !== h;
  setROUTE_HASH(h);
  if (changed) setUrl(h, !replace);
  return h;
}

/** 前进 / 后退 / 手改地址栏：地址栏是真相源，据它重建状态并重绘。 */

export async function onRouteEvent() {
  if (location.hash === ROUTE_HASH) return;   // 自己写的地址，已经渲染过了
  setROUTE_HASH(applyRoute(location.hash));
  if (location.hash !== ROUTE_HASH) setUrl(ROUTE_HASH, false);   // 地址规范化，不占历史
  RECON_SEL.clear();
  try { await render(); } catch (err) { handleError(err); }
}

/** 程序内导航的统一入口：改视图 → 写地址栏 → 重绘。 */

export async function navTo(view, opts = {}) {
  setCurrentView(view);
  if (opts.tab) SET_TAB = opts.tab;
  if (opts.recon) { RECON_CTX = { accountId: '', on: '', ...opts.recon }; RECON_SEL.clear(); }
  syncRoute(!!opts.replace);
  await render();
}

/** 视图内状态变了但没换页（翻期 / 换标签页内的筛选）：原地改写地址栏后整页重绘。 */

export async function reroute() { syncRoute(true); await render(); }

/* 导航项 / 标签页的 href —— 真实的 <a>，可中键新标签打开、可右键复制链接。
   当前所在项用 routeHash() 保证「复制到的就是地址栏里那条」。 */

export const viewHref = v => (v === currentView ? routeHash() : '#/' + v);

export const tabHref = t => (currentView === 'settings' && t === SET_TAB ? routeHash() : '#/settings/' + t);
