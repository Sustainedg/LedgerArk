/* ============================================================
 * hash 子链接路由：状态 ⇄ URL 的编解码与导航。
 *
 * 换页 pushState、视图内软状态 replaceState —— 收口在这里，别在别处直接改 location.hash。
 * ============================================================ */
import {
    INVESTMENT_TAB_KEYS,
    PERIODS,
    canonicalTab,
    canonicalView,
    pickOne,
} from '../core/catalog.js';
import { handleError } from '../core/notify.js';
import { requestRender } from '../core/render-hook.js';
import {
    ACCOUNT_CTX,
    ASSET_ADMIN_TAB,
    ASSET_CTX,
    AUDIT_FILTER,
    FX_FILTER,
    FS_FILTER,
    INVEST_TAB,
    JR_FILTER,
    RECON_CTX,
    RECON_SEL,
    ROUTE_HASH,
    SET_TAB,
    TX_FILTER,
    currentView,
    setACCOUNT_CTX,
    setASSET_ADMIN_TAB,
    setASSET_CTX,
    setASSET_DETAIL_TAB,
    setCurrentView,
    setINVEST_TAB,
    setRECON_CTX,
    setROUTE_HASH,
    setSET_TAB,
    ASSET_SUB_SETTINGS,
} from '../core/store.js';


export function resetTxFilter() {
  Object.assign(TX_FILTER, {
    type: '', accountId: '', tagIds: [], partyId: '', currency: '',
    category: '', userId: '', q: '', from: '', to: '', page: 0,
  });
}

/** 操作日志的「无筛选」基线。裸链接（`#/audit`）与「重置筛选」共用，
 *  避免两处漂移 —— 与 `resetTxFilter` 同一套做法。
 *
 *  🚨 **键名必须与 `store.js::AUDIT_FILTER` 的字面量逐字一致**：
 *  这里少了哪个键，`decode` 复位时就漏清哪个键，表现是「换个链接点进来
 *  还留着上一个链接的筛选」，而代码里没有任何报错。 */
export function resetAuditFilter() {
  Object.assign(AUDIT_FILTER, {
    action: '', targetType: '', userId: '', q: '', from: '', to: '', page: 0,
  });
}

/* ------------------------------------------------------------
 * 视图路由表：状态 ⇄ URL
 * ------------------------------------------------------------
 * 只有「URL 里带参数」的视图需要登记（其余地址就是 #/view 本身）。
 *
 * 关键：一个视图的 encode 与 decode 写在**同一个对象**里。
 * 以前它们分处 routeHash / applyRoute 两条 if 链，是手写对称逻辑 ——
 * 漏掉某一侧字段的表现是「筛选刷新后静默丢失」，不报错、不白屏，
 * 是本项目最难查的一类退化。现在物理上无法单边漂移。
 *
 * 新增带参视图 = 在这里加一项，routeHash / applyRoute 都不用动。
 * ------------------------------------------------------------ */
export const VIEW_ROUTES = {
  settings: {
    encode: ({ q, seg }) => {
      seg.push(SET_TAB);
    },
    decode: ({ q, seg }) => {
      /* 「凭证明细」「回收站」2026-10-17 从设置标签提升为一级菜单视图。
         老收藏 / 聊天记录里的 `#/settings/journal` / `#/settings/trash`
         必须重定向到 `#/journal` / `#/trash`，否则会落到第一个设置标签
         （外观），表现为「收藏突然跳到了别的页面」。这里直接改视图并
         把查询参数也一并转过去，applyRoute 返回的规范 hash 会把地址栏
         也一并改过来。 */
      if (seg[1] === 'journal') {
        setCurrentView('journal');
        JR_FILTER.period = pickOne(q.get('period'), PERIODS, 'all');
        return;
      }
      if (seg[1] === 'trash') { setCurrentView('trash'); return; }
      // 老标签名经别名归一（#/settings/database ⇒ storage），
      // 认不出来的一律落回第一个标签 —— 与未知视图落总览同一套做法
      setSET_TAB(canonicalTab(seg[1]) || 'appearance');
    },
  },
  recon: {
    encode: ({ q, seg }) => {
      if (RECON_CTX.accountId) seg.push(encodeURIComponent(RECON_CTX.accountId));
      if (RECON_CTX.on) q.set('on', RECON_CTX.on);
    },
    decode: ({ q, seg }) => {
      setRECON_CTX({ accountId: decodeURIComponent(seg[1] || ''), on: q.get('on') || '' });
    },
  },
  /* 账户详情：整卡可点进去的那一页。**没有查询参数** —— 详情页上不做筛选，
     要看某一段流水由流水页（#/tx?accountId=…）承担，两个页面各司其职。 */
  /* 资产详情：`#/assets` 就是列表（无 id），`#/assets/<assetId>` 是那一件。
   * 刻意**复用同一个 view id** 而不是新开 `asset_detail`：侧栏高亮、面包屑、
   * 模块开关 guard 全都自动对，不用在两处各写一遍。 */
  assets: {
    encode: ({ seg, q }) => {
      /* 第二段是**子页**优先：站上 `#/assets/settings` 时不该再拼 assetId
         （那个 id 属于「刚看过的那一件」，拼上去会变成 `#/assets/settings/as_xxx`）。 */
      if (ASSET_CTX.sub) seg.push(ASSET_CTX.sub);
      else if (ASSET_CTX.assetId) seg.push(encodeURIComponent(ASSET_CTX.assetId));
      /* 设置子页的**标签**（分类设置 / 资产回收站）走查询参数，不占路径段 ——
         路径段已经被 `settings` 占了，再加一段就是 `#/assets/settings/trash`，
         而 `settings` 后面那段在 decode 里本该是 assetId 的位置，读起来自相矛盾。
         默认标签（分类）**不写进地址**：少一个无信息量的 `?tab=categories`。 */
      if (ASSET_CTX.sub === ASSET_SUB_SETTINGS && ASSET_ADMIN_TAB !== 'categories') {
        q.set('tab', ASSET_ADMIN_TAB);
      }
    },
    decode: ({ q, seg }) => {
      const s = decodeURIComponent(seg[1] || '');
      /* ⚠️ `settings` 是**子页**而不是资产 id，必须在这里就分开 ——
         当成 id 传下去的话，registry 会拿它去 `assetById()` 里查，
         查不到 ⇒ 命中「该资产已被删除」的兜底 ⇒ 地址栏被改写 + 弹一个
         与事实不符的 toast（页面还是能开，但用户会以为自己的东西没了）。 */
      if (s === ASSET_SUB_SETTINGS) {
        setASSET_CTX({ sub: s, assetId: '' });
        /* 手打成 `#/assets/settings?tab=xxx` 时只认 `trash`：认不出来的落回分类设置，
           与 settings 页 `canonicalTab` 的兜底同一套做法（别让地址栏能停在一个不存在的标签上）。 */
        setASSET_ADMIN_TAB(q.get('tab') === 'trash' ? 'trash' : 'categories');
      }
      /* 回到 `#/assets`（无参数）时顺手清掉上一个的上下文，
       * 否则「从详情返回列表」后 ASSET_CTX 还指着已离开的那一件。 */
      else setASSET_CTX({ sub: '', assetId: s });
    },
  },
  account: {
    encode: ({ seg }) => {
      if (ACCOUNT_CTX.accountId) seg.push(encodeURIComponent(ACCOUNT_CTX.accountId));
    },
    decode: ({ seg }) => {
      setACCOUNT_CTX({ accountId: decodeURIComponent(seg[1] || '') });
    },
  },
  tx: {
    encode: ({ q }) => {
      const f = TX_FILTER;
      if (f.type) q.set('type', f.type);
      if (f.accountId) q.set('accountId', f.accountId);
      if (f.tagIds.length) q.set('tagIds', f.tagIds.join(','));
      if (f.partyId) q.set('partyId', f.partyId);
      if (f.currency) q.set('currency', f.currency);
      if (f.category) q.set('category', f.category);
      /* 记账人：值是后端下发的（真实 id 或「无记账人」的哨兵），原样带走 ——
         这一页**不解释**这个值是什么意思，只负责别让它在刷新后丢掉。 */
      if (f.userId) q.set('userId', f.userId);
      if (f.q) q.set('q', f.q);
      if (f.from) q.set('from', f.from);
      if (f.to) q.set('to', f.to);
      if (f.page > 0) q.set('page', String(f.page));
    },
    decode: ({ q }) => {
      resetTxFilter();   // 先复位：裸链接 #/tx 应当回到「不带筛选」的流水页
      const f = TX_FILTER;
      f.type = q.get('type') || '';
      f.accountId = q.get('accountId') || '';
      f.tagIds = (q.get('tagIds') || '').split(',').map(s => s.trim()).filter(Boolean);
      f.partyId = q.get('partyId') || '';
      f.currency = q.get('currency') || '';
      f.category = q.get('category') || '';
      f.userId = q.get('userId') || '';
      f.q = q.get('q') || '';
      f.from = q.get('from') || '';
      f.to = q.get('to') || '';
      f.page = Math.max(0, parseInt(q.get('page') || '0', 10) || 0);
    },
  },
  /* 投资：7 个子标签走子路径（#/investment/returns）。
     encode / decode 同写一处，与其余带参视图同一套规矩。 */
  investment: {
    encode: ({ seg }) => { seg.push(INVEST_TAB); },
    decode: ({ seg }) => {
      setINVEST_TAB(pickOne(seg[1], INVESTMENT_TAB_KEYS, 'positions'));
    },
  },
  fx: {
    encode: ({ q }) => q.set('period', FX_FILTER.period),
    decode: ({ q }) => { FX_FILTER.period = pickOne(q.get('period'), PERIODS, 'all'); },
  },
  /* 凭证明细（独立一级菜单视图）：period 走查询参数，与汇兑页同一套做法。
     从设置标签提升出来后，地址从 `#/settings/journal?period=all` 变成
     `#/journal?period=all`，老地址由 settings 的 decode 重定向过来。 */
  journal: {
    encode: ({ q }) => q.set('period', JR_FILTER.period),
    decode: ({ q }) => { JR_FILTER.period = pickOne(q.get('period'), PERIODS, 'all'); },
  },
  /* 财务报表：利润表的区间筛选走查询参数（与凭证明细同一套做法）。 */
  financial_statements: {
    encode: ({ q }) => q.set('period', FS_FILTER.period),
    decode: ({ q }) => { FS_FILTER.period = pickOne(q.get('period'), PERIODS, 'all'); },
  },
  /* 操作日志：筛选条件全走查询参数（没有「哪一条日志」这种子路径概念）。
   * 与流水页同一套做法：软状态原地改写地址栏，链接可复制、刷新可复现。
   *
   * 🚨 **`scope` 不进地址栏**：这一页只认当前账本（详见 `views/audit.js`
   * 抬头）。老书签里的 `?scope=all` 之类会被**直接忽略** —— 解码器根本不读它。 */
  audit: {
    encode: ({ q }) => {
      const f = AUDIT_FILTER;
      if (f.action) q.set('action', f.action);
      if (f.targetType) q.set('targetType', f.targetType);
      if (f.userId) q.set('userId', f.userId);
      if (f.q) q.set('q', f.q);
      if (f.from) q.set('from', f.from);
      if (f.to) q.set('to', f.to);
      if (f.page > 0) q.set('page', String(f.page));
    },
    decode: ({ q }) => {
      resetAuditFilter();   // 先复位：裸链接 #/audit 应当回到「当前账本、无筛选」
      const f = AUDIT_FILTER;
      f.action = q.get('action') || '';
      f.targetType = q.get('targetType') || '';
      f.userId = q.get('userId') || '';
      f.q = q.get('q') || '';
      f.from = q.get('from') || '';
      f.to = q.get('to') || '';
      f.page = Math.max(0, parseInt(q.get('page') || '0', 10) || 0);
    },
  },
};

/** 把当前内存状态编码成 hash。 */

export function routeHash() {
  const seg = [currentView];
  const q = new URLSearchParams();
  VIEW_ROUTES[currentView]?.encode?.({ q, seg });
  const s = q.toString();
  return '#/' + seg.join('/') + (s ? '?' + s : '');
}

/** 解析 hash 落回内存状态，返回规范化后的 hash（非法地址在此被纠正）。 */

export function applyRoute(hash) {
  const [pathPart, queryPart] = String(hash || '').replace(/^#/, '').split('?');
  const seg = pathPart.split('/').filter(Boolean);
  const q = new URLSearchParams(queryPart || '');

  // 空地址 / 未知视图 → 总览；**旧视图名经别名归一**（#/positions ⇒ #/investment）
  setCurrentView(canonicalView(seg[0]) || 'dashboard');
  VIEW_ROUTES[currentView]?.decode?.({ q, seg });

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
  try { await requestRender(); } catch (err) { handleError(err); }
}

/** 程序内导航的统一入口：改视图 → 写地址栏 → 重绘。 */

export async function navTo(view, opts = {}) {
  setCurrentView(view);
  if (opts.tab) setSET_TAB(opts.tab);
  if (opts.investTab) setINVEST_TAB(opts.investTab);
  if (opts.recon) {
    setRECON_CTX({ accountId: '', on: '', ...opts.recon });
    RECON_SEL.clear();
  }
  if (opts.account) setACCOUNT_CTX({ accountId: '', ...opts.account });
  if (opts.asset) setASSET_CTX({ assetId: '', sub: '', ...opts.asset });
  if (opts.assetTab) setASSET_DETAIL_TAB(opts.assetTab);
  if (opts.assetAdminTab) setASSET_ADMIN_TAB(opts.assetAdminTab);
  syncRoute(!!opts.replace);
  await requestRender();
}

/** 视图内状态变了但没换页（翻期 / 换标签页内的筛选）：原地改写地址栏后整页重绘。 */

export async function reroute() { syncRoute(true); await requestRender(); }

/* 导航项 / 标签页的 href —— 真实的 <a>，可中键新标签打开、可右键复制链接。
   当前所在项用 routeHash() 保证「复制到的就是地址栏里那条」。 */

export const viewHref = v => (v === currentView ? routeHash() : '#/' + v);

export const tabHref = t => (currentView === 'settings' && t === SET_TAB ? routeHash() : '#/settings/' + t);

/** 投资子标签的 href —— 同样是真链接（可中键、可复制）。 */

export const investTabHref = t =>
  (currentView === 'investment' && t === INVEST_TAB ? routeHash() : '#/investment/' + t);
