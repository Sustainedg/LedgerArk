/* ============================================================
 * 个人记账工作台 · 前端应用
 * ------------------------------------------------------------
 * 前后端分离后，前端职责收敛为：
 *   ✔ 渲染（HTML / SVG 图表）与交互
 *   ✔ 表单的基础必填校验（业务规则以服务端为准）
 *   ✔ 展示层格式化（千分位、日期、图标映射）
 *
 * 前端**不再**承担：
 *   ✘ 余额计算、账单周期推算、分期计划推算
 *   ✘ 统计聚合（趋势 / 分类 / 排行 / 结构 / 币种分布）
 *   ✘ 数据持久化（原 localStorage 已由后端数据库取代）
 *
 * 数据流：API.state() -> DB（内存快照）-> 渲染函数读 DB
 *         任何写操作 -> API.xxx() -> reload() 重新拉快照并重绘
 * ============================================================ */
'use strict';

/* ============================================================
 * 一、运行期缓存（全部来自后端）
 * ============================================================ */
let DB = null;      // GET /api/state            全量快照（含服务端算好的余额、周期）
let META = null;    // GET /api/meta             静态目录（账户类型 / 分类 / 预设）
let DASH = null;    // GET /api/dashboard        总览聚合
let STATS = null;   // GET /api/stats            统计聚合
let TXPAGE = null;  // GET /api/transactions     当前页流水
let FXPAGE = null;  // GET /api/fx-pnl           已实现汇兑损益（明细页）
let JR_FILTER = { period: 'all' };
let JRPAGE = null;   // GET /api/journal/entries  凭证明细
let JRTRIAL = null;  // GET /api/journal/trial-balance 试算平衡表
let FX_FILTER = { period: 'all' };
/** 汇兑损益明细默认收起（统计页的那张卡片）。 */
let fxExpanded = false;
let RECON_BOARD = null; // GET /api/accounts/{id}/recon-board  账户对账面板（当期汇总 + 逐笔清单）
let RECONS = null;  // GET /api/reconciliations  当前账户的对账记录（含所属周期）
let INSTS = null;   // GET /api/installments     含还款计划的分期列表
let POSITIONS = null; // GET /api/positions      按标的聚合的持仓表（持仓科目唯一的展示出口）
let TRASH = null;   // GET /api/transactions/trash  回收站列表
let CLOSINGS = null; // GET /api/closings         月末结账计划（每期损益 + 封存状态）
/** GET /api/db/info —— 数据库设定总览（当前/待生效驱动、可切换项、连通性）。 */
let DBINFO = null;

/** 批量删除用：勾选的流水 id。只作用于当前一页，换页 / 换筛选条件即清空。 */
const TX_SEL = new Set();
/** 回收站里的勾选。 */
const TRASH_SEL = new Set();
/** 对账页的勾选 = 「这笔已核对」；进入页面时按后端下发的核对标记回填。 */
const RECON_SEL = new Set();
/** 当前已渲染页面的 id 列表 —— 「全选本页」与「是否全选」判断都靠它。 */
const PAGE_IDS = { tx: [], trash: [], recon: [] };

/**
 * 对账页的上下文：看哪个账户、锚在哪个日期（后端据此推算周期）。
 * `on` 为空表示「本期」——不用前端自己算周期，翻期也由后端回的锚点驱动。
 */
let RECON_CTX = { accountId: '', on: '' };

/** 设置页当前标签。设置里每块互不相干的功能各占一个标签，
 *  免得为了改一个汇率把整页从头滚到尾。 */
let SET_TAB = 'appearance';

/* ============================================================
 * 二、通用工具（纯展示层）
 * ============================================================ */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const num = x => Number(x) || 0;
const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

const fmtDate = d => {
  const x = new Date(d);
  if (isNaN(x)) return d;
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`;
};
const fmtMD = d => {
  const x = new Date(d);
  if (isNaN(x)) return d;
  return `${x.getMonth() + 1}月${x.getDate()}日`;
};
/** 日期+时间（回收站要显示「删除于 2026-09-14 12:30」）。 */
const fmtDateTime = d => {
  if (!d) return '—';
  const x = new Date(d);
  if (isNaN(x)) return String(d);
  return `${fmtDate(x)} ${String(x.getHours()).padStart(2, '0')}:${String(x.getMinutes()).padStart(2, '0')}`;
};
const todayStr = () => fmtDate(new Date());

/* 壁纸上传用的客户端图像压缩（纯图像处理，不含业务逻辑） */
function compressImage(file, maxW = 1600, q = 0.85) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => {
      const img = new Image();
      img.onload = () => {
        let { width: w, height: h } = img;
        if (w > maxW) { h = h * (maxW / w); w = maxW; }
        const c = document.createElement('canvas');
        c.width = w; c.height = h;
        c.getContext('2d').drawImage(img, 0, 0, w, h);
        try {
          const dataUrl = c.toDataURL('image/jpeg', q);
          if (dataUrl.length > 5 * 1024 * 1024 && q > 0.5) {
            return resolve(compressImage(file, maxW * 0.85, q - 0.15));
          }
          resolve(dataUrl);
        } catch (err) { reject(err); }
      };
      img.onerror = () => reject(new Error('图片加载失败'));
      img.src = fr.result;
    };
    fr.onerror = () => reject(new Error('文件读取失败'));
    fr.readAsDataURL(file);
  });
}

/* ============================================================
 * 三、展示层数据访问（全部读自后端快照）
 * ============================================================ */
const accById = id => DB.accounts.find(a => a.id === id);
const tagById = id => DB.tags.find(t => t.id === id);
const partyById = id => DB.parties.find(p => p.id === id);
const groupById = id => DB.groups.find(g => g.id === id);
const curByCode = c => DB.currencies.find(x => x.code === c) || { code: c, symbol: c, rate: 1, name: c };

const accountType = a => META.accountTypes.find(x => x.v === (a && a.type));
/** 负债判据统一走后端下发的 `nature`：`Account.nature` 由 type 推导，是唯一真相源。
 *  老口径靠前端 `META.accountTypes.liab` 再推一遍，等于和后端的 LIABILITY_TYPES
 *  平行维护第二套映射；只有老数据缺 nature 时才退回 type 推导。 */
const isLiability = a => !!(a && (a.nature
  ? a.nature === 'liability'
  : accountType(a) && accountType(a).liab));
/** 系统自动科目（汇兑损益 / 期初权益 / 结转损益）只参与分录演算，
 *  不作为用户可选的账户出现在下拉框里。 */
const isSystemAcc = a => !!(a && a.isSystem);
/** 计入净资产的两种性质：资产 / 负债（权益根科目同样不是资金账户）。 */
const WORTH_NATURES = ['asset', 'liability'];
/** **标的持仓科目**：后端按标的代码自动维护、承载数量与成本的那一个
 *  （`meta_data.holding`，见后端 `services.ledger._resolve_instrument_account`）。
 *  它不出现在 `/api/state` 的 accounts 里，前端本来看不到；这里留一道兜底，
 *  免得某个接口（如 /api/accounts、导入后的中间态）漏出来时被当成用户账户。 */
const isHoldingAcc = a => !!(a && (a.metaData || {}).holding);
/** 资金账户 —— 侧栏「账户 N」、账户下拉、账户卡片页的统一口径。
 *
 *  「分类 = 账户」之后 DB.accounts 里混进了收入 / 支出两棵科目树和 5 个根科目，
 *  所以除了排掉系统科目，还必须再卡两道：
 *  ① 只看 asset / liability 性质 —— 否则「餐饮」能被选成资金腿；
 *  ② 只看叶子 —— 「流动资产 / 信用负债」这类中间层只是聚合文件夹，
 *     算进来会让侧栏凭空多出好几个「账户」；
 *  ③ 排掉带 ``metaData.root`` 标记的根科目。**这一条不能靠 ② 兜住**：
 *     真实库里用户的账户是老数据、没有挂到树上，于是「资产 / 负债」两个根
 *     **没有子节点**，按 ② 反而是「叶子」——漏了这条侧栏就会多出两个假账户；
 *  ④ 排掉**标的持仓科目**（``metaData.holding``）—— 买卖只谈标的，不谈证券账户，
 *     这只科目是后端按标的自动维护的，不属于用户的资金账户。 */
const isFundingAcc = a => !!(a && !a.isSystem
  && WORTH_NATURES.includes(a.nature) && !a.hasChildren
  && !(a.metaData || {}).root && !isHoldingAcc(a));

/** 账户余额：后端算好随快照下发，前端只读取。 */
const accountBalance = id => num((DB.balances || {})[id]);
/** 账户当前账单周期：同样由后端下发。 */
const accountCycle = a => (DB.cycles || {})[a.id] || null;
/* 折算一律用后端下发的权威汇率（DB.rates，优先当日中间价）；
   币种表里那条 rate 只作兜底，避免前端自己算出一套与净资产不一致的数。 */
const toBase = (amt, code) => {
  const rate = num((DB.rates || {})[code]);
  return num(amt) * (rate || num(curByCode(code).rate));
};

function fmtMoney(amt, code, showSign) {
  const c = curByCode(code);
  const sign = amt < 0 ? '-' : (showSign && amt > 0 ? '+' : '');
  const v = Math.abs(num(amt)).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${sign}${c.symbol}${v}`;
}
const fmtBase = (amt, opts = {}) => fmtMoney(amt, DB.settings.baseCurrency, opts.sign);
function fmtSigned(amt, code) {
  const c = curByCode(code);
  const sign = amt > 0 ? '+' : (amt < 0 ? '-' : '');
  return `${sign}${c.symbol}${Math.abs(num(amt)).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}
/** 带正负号的本位币金额：+¥1,200.00 / -¥46.40 */
const fmtBaseSigned = amt => fmtSigned(amt, DB.settings.baseCurrency);

/** 数量 / 单价这类可能带很多小数的数字：先按精度四舍五入，再去掉尾随的 0。
 *  精度与后端一致 —— 数量是 ``qty_minor``（×1e8）、单价是 ``_micro``（×1e6）。 */
const trimNum = (v, dp) => {
  const f = Math.pow(10, dp);
  return String(Math.round(num(v) * f) / f);
};
const fmtQty = q => trimNum(q, 8);
const fmtPrice = v => trimNum(v, 6);

/**
 * 已实现汇兑损益的展示片段。后端一律「正 = 收益、负 = 损失」，前端只负责上色与措辞。
 * 金额为 0 或缺省时不输出任何内容（按中间价成交本来就没有损益）。
 */
function fxPnlTag(value, prefix = '汇兑损益') {
  if (value === null || value === undefined || value === '') return '';
  const v = num(value);
  if (!v) return '';
  const kind = v > 0 ? 'gain' : 'loss';
  const label = v > 0 ? '汇兑收益' : '汇兑损失';
  return `<span class="fx-pnl ${kind}">${prefix ? escapeHtml(prefix) + ' ' : ''}${label} ${fmtBaseSigned(v)}</span>`;
}

/* ============================================================
 * 四、取数与统一错误处理
 * ============================================================ */
function toast(msg, type = 'info') {
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  $('#toast').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .3s'; setTimeout(() => el.remove(), 300); }, 2600);
}

function handleError(err) {
  console.error('[ledger]', err);
  if (err && err.name === 'ApiError' && err.status === 0) {
    toast('后端服务不可达，请确认服务已启动', 'error');
  } else {
    toast((err && err.message) || '操作失败', 'error');
  }
}

async function loadState() {
  DB = await API.state();
  applyTheme(); applyAccent(); applyWallpaper();
}

/** 写操作统一出口：请求 -> 重新拉快照 -> 重绘 */
async function reload() {
  await loadState();
  await render();
}

/**
 * 重取静态目录（`GET /api/meta`）。
 *
 * META 只在启动时拉一次 —— 对账户类型、成本结转方法这类「装好就不动」的目录
 * 足够；但**标的类型是可增删改的目录**（设置页「标的类型」卡片），
 * 改完不重取，记一笔表单的类型下拉和 `instrumentKindLabel` 就还是旧的一批。
 * 重取失败时保持旧目录，不要因为一次刷新失败把整页表单打空。
 */
async function refreshMeta() {
  try { META = await API.meta(); } catch { /* 保持旧目录 */ }
}

/* ============================================================
 * 五、渲染核心
 * ============================================================ */
let currentView = 'dashboard';

const VIEWS = [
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
const SETTINGS_TABS = [
  { t: 'appearance', lbl: '外观', grp: 'config' },
  { t: 'currency', lbl: '币种与汇率', grp: 'config' },
  { t: 'taxonomy', lbl: '分类与标签', grp: 'config' },
  { t: 'data', lbl: '数据管理', grp: 'config' },
  { t: 'database', lbl: '数据库', grp: 'config' },
  { t: 'closing', lbl: '月末结账', grp: 'ledger' },
  { t: 'trash', lbl: '回收站', grp: 'ledger' },
  { t: 'journal', lbl: '凭证', grp: 'ledger' },
];

const settingsTabLabel = t => (SETTINGS_TABS.find(x => x.t === t) || {}).lbl || '';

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
const pickOne = (v, allowed, dflt) => (allowed.includes(v) ? v : dflt);

/** 周期段落的可选值（统计 / 汇兑 / 凭证三处的按钮组用的是同一套）。 */
const PERIODS = ['month', '3m', 'year', 'all'];

const isView = v => VIEWS.some(x => x.v === v);

/** 流水页的「无筛选」基线。裸链接（#/tx）与「重置筛选」共用，避免两处漂移。 */
function resetTxFilter() {
  Object.assign(TX_FILTER, {
    type: '', accountId: '', tagIds: [], partyId: '', currency: '',
    category: '', q: '', from: '', to: '', page: 0,
  });
}

/** 把当前内存状态编码成 hash。 */
function routeHash() {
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
function applyRoute(hash) {
  const [pathPart, queryPart] = String(hash || '').replace(/^#/, '').split('?');
  const seg = pathPart.split('/').filter(Boolean);
  const q = new URLSearchParams(queryPart || '');

  // 空地址 / 未知视图 → 总览
  currentView = isView(seg[0]) ? seg[0] : 'dashboard';

  if (currentView === 'settings') {
    const t = SETTINGS_TABS.find(x => x.t === seg[1]);
    SET_TAB = t ? t.t : 'appearance';
    if (SET_TAB === 'journal') JR_FILTER.period = pickOne(q.get('period'), PERIODS, 'all');
  } else if (currentView === 'recon') {
    RECON_CTX = { accountId: decodeURIComponent(seg[1] || ''), on: q.get('on') || '' };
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
let ROUTE_HASH = '';

/** 写地址栏：push=true 新增一条历史（导航），false 原地改写（视图内状态）。 */
function setUrl(h, push) {
  try {
    if (push) history.pushState(null, '', h);
    else history.replaceState(null, '', h);
  } catch (err) {
    // file:// 等不允许 pushState 的场景退回裸 hash；hashchange 会被 ROUTE_HASH 去重
    location.hash = h;
  }
}

/** 把内存状态同步到地址栏。不重绘 —— 调用方自己决定要不要 render。 */
function syncRoute(replace = false) {
  const h = routeHash();
  const changed = location.hash !== h;
  ROUTE_HASH = h;
  if (changed) setUrl(h, !replace);
  return h;
}

/** 前进 / 后退 / 手改地址栏：地址栏是真相源，据它重建状态并重绘。 */
async function onRouteEvent() {
  if (location.hash === ROUTE_HASH) return;   // 自己写的地址，已经渲染过了
  ROUTE_HASH = applyRoute(location.hash);
  if (location.hash !== ROUTE_HASH) setUrl(ROUTE_HASH, false);   // 地址规范化，不占历史
  RECON_SEL.clear();
  try { await render(); } catch (err) { handleError(err); }
}

/** 程序内导航的统一入口：改视图 → 写地址栏 → 重绘。 */
async function navTo(view, opts = {}) {
  currentView = view;
  if (opts.tab) SET_TAB = opts.tab;
  if (opts.recon) { RECON_CTX = { accountId: '', on: '', ...opts.recon }; RECON_SEL.clear(); }
  syncRoute(!!opts.replace);
  await render();
}

/** 视图内状态变了但没换页（翻期 / 换标签页内的筛选）：原地改写地址栏后整页重绘。 */
async function reroute() { syncRoute(true); await render(); }

/* 导航项 / 标签页的 href —— 真实的 <a>，可中键新标签打开、可右键复制链接。
   当前所在项用 routeHash() 保证「复制到的就是地址栏里那条」。 */
const viewHref = v => (v === currentView ? routeHash() : '#/' + v);
const tabHref = t => (currentView === 'settings' && t === SET_TAB ? routeHash() : '#/settings/' + t);

function renderShell() {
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

function navBadge(v) {
  // 「对账」已不是菜单项，差异提示改由总览的告警条 + 账户卡片上的差异徽标承担
  if (v === 'installments') {
    const active = DB.installments.filter(i => i.status === 'active').length;
    return active ? active : '';
  }
  return '';
}

/** 按当前视图向后端取数，再交给对应渲染函数。 */
async function render() {
  renderShell();
  const view = $('#view');
  view.innerHTML = '<div class="empty">加载中…</div>';
  try {
    switch (currentView) {
      case 'dashboard':
        DASH = await API.dashboard();
        renderDashboard(view);
        break;
      case 'stats':
        STATS = await API.stats({ period: STAT_FILTER.period });
        renderStats(view);
        break;
      case 'tx':
        TXPAGE = await API.transactions(txQuery());
        renderTx(view);
        break;
      case 'fx':
        FXPAGE = await API.fxPnl(FX_FILTER);
        renderFx(view);
        break;
      case 'recon':
        // 直接打开 #/recon（或链接里的账户已被删除）→ 退回账户页，地址栏也一并改回来
        if (!RECON_CTX.accountId || !accById(RECON_CTX.accountId)) {
          currentView = 'accounts';
          syncRoute(true);
          renderShell();
          renderAccounts(view);
          break;
        }
        RECON_BOARD = await API.reconBoard(RECON_CTX.accountId, { on: RECON_CTX.on });
        RECONS = await API.reconciliations({ accountId: RECON_CTX.accountId });
        renderReconBoard(view);
        break;
      case 'installments':
        INSTS = await API.installments();
        renderInstallments(view);
        break;
      case 'accounts':
        renderAccounts(view);
        break;
      case 'positions':
        POSITIONS = await API.positions();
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

/* ============================================================
 * 六、Modal 与表单片段
 * ============================================================ */
function openModal({ title, body, footer, large = false, onMount }) {
  const root = $('#modal-root');
  root.innerHTML = `
    <div class="modal-bg">
      <div class="modal ${large ? 'large' : ''}" data-modal>
        <div class="modal-h">
          <h3>${escapeHtml(title)}</h3>
          <button class="iconbtn close" data-close><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg></button>
        </div>
        <div class="modal-b">${body}</div>
        ${footer ? `<div class="modal-f">${footer}</div>` : ''}
      </div>
    </div>`;
  const bg = root.querySelector('.modal-bg');
  bg.addEventListener('mousedown', e => { bg._downOnBg = (e.target === bg); });
  bg.addEventListener('click', e => {
    if (e.target === bg) { closeModal(); return; }
    if (e.target.closest('[data-close]') && bg._downOnBg === false) closeModal();
  });
  if (onMount) onMount(bg);
}
function closeModal() { $('#modal-root').innerHTML = ''; }

function colorRow(name, value) {
  return `<div class="swatch-row" data-color="${name}">
    ${META.tagColors.map(c => `<button type="button" style="background:${c};${c === value ? 'outline:2px solid var(--text);outline-offset:1px' : ''}" data-c="${c}"></button>`).join('')}
  </div>`;
}
function bindColorRow(scope, name, defaultColor) {
  const wrap = scope.querySelector(`[data-color="${name}"]`);
  wrap.addEventListener('click', e => {
    const b = e.target.closest('[data-c]'); if (!b) return;
    wrap.querySelectorAll('[data-c]').forEach(x => x.style.outline = '');
    b.style.outline = '2px solid var(--text)'; b.style.outlineOffset = '1px';
    wrap.dataset.value = b.dataset.c;
  });
  wrap.dataset.value = defaultColor;
  return () => wrap.dataset.value || defaultColor;
}

/** 买入 / 卖出表单的那个「类型」下拉：**非现金标的**（债券 / 基金 / 股票 / 期货…）。
 *  选项由后端下发（`META.securityKinds`，由 `instrument_kinds` 目录过滤掉现金得到）——
 *  前端不再自己按 `kind !== 'currency'` 过滤一遍，加一种标的类型不会漏改这里。 */
const optSecurityKinds = selected => (META.securityKinds || [])
  .map(k => `<option value="${k.v}" ${k.v === selected ? 'selected' : ''}>${k.lbl}</option>`).join('');
const securityKindLabel = v => ((META.securityKinds || []).find(k => k.v === v) || {}).lbl || v;
/** 任意标的类型（**含现金**）的中文名。选项由后端 `META.instrumentKinds` 下发
 *  （= 现金 + `instrument_kinds` 目录），因此设置页与流水页都不必再维护一张
 *  「kind → 中文名」的平行映射 —— 那种映射加一种标的类型就会漏一处
 *  （期货就是这么被漏掉的）。兜底值取「现金」而不是「货币」：现金是
 *  `currency` 这个保留类型的显示名。 */
const instrumentKindLabel = v => (
  (META.instrumentKinds || []).find(k => k.v === v) || {}
).lbl || v || '现金';
/** 标的类型 → 徽标配色。**纯外观**：取值必须是 CSS 里真实存在的 badge 修饰类
 *  （accent / info / fx / warn / liab / inc / exp），未知类型退回 `accent` 兜底色，
 *  不会因为后端新增一种标的类型而渲染出一个没有样式的空徽标。
 *  `instrument_kinds` 是用户可增删改的目录，所以这里**只能**是「常见项预设 +
 *  通配兜底」，不能当成类型清单用。 */
const KIND_BADGE = { currency: 'accent', stock: 'info', fund: 'fx', bond: 'warn', future: 'liab' };
const kindBadge = v => KIND_BADGE[v] || 'accent';
/** 「标的代码」输入框的候选项（`<datalist>` 的 option 串）：**只给建议，不限制输入**。
 *  代码是手输的 —— 用户可能拿着一只从没录过的票直接记账，
 *  所以这里用 datalist 而不是 select。value 只放代码本身，
 *  名称由 `label` 显示（浏览器把 value 填进输入框，不会把 label 填进去）。 */
const insCodeOptions = kind => (DB.currencies || [])
  .filter(c => (c.kind || '') === kind)
  .map(c => `<option value="${c.code}" label="${escapeHtml(c.name)}"></option>`)
  .join('');
/** 上面那串 option 的 `<datalist>` 外壳（首次渲染用；
 *  换类型时就地重填 innerHTML 只需 `insCodeOptions`，不必再包一层）。 */
const insCodeDatalist = (kind, listId) =>
  `<datalist id="${listId}">${insCodeOptions(kind)}</datalist>`;
function optAccounts(selectedId, opts = {}) {
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  const used = new Set();
  let html = `<option value="">— 选择账户 —</option>`;
  groups.forEach(g => {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived && isFundingAcc(a));
    if (!accs.length) return;
    html += `<optgroup label="${escapeHtml(g.name)}">`;
    accs.forEach(a => {
      if (opts.skipLiab && isLiability(a)) return;
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
      used.add(a.id);
    });
    html += `</optgroup>`;
  });
  const others = DB.accounts.filter(a => !used.has(a.id) && !a.archived && isFundingAcc(a));
  if (others.length) {
    html += `<optgroup label="未分组">`;
    others.forEach(a => {
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
    });
    html += `</optgroup>`;
  }
  return html;
}
/** 买卖表单的账户下拉：**只剩资金账户**了（见 isFundingAcc）。
 *  保留这个具名封装而不是直接调 optAccounts，是为了让「买卖的账户腿 = 资金腿」
 *  这件事在表单代码里有一处可读的落点。 */
function optFundingAccounts(selectedId) {
  return optAccounts(selectedId);
}
const optCurrencies = selected => DB.currencies.map(c => `<option value="${c.code}" ${c.code === selected ? 'selected' : ''}>${c.symbol} ${c.code} · ${c.name}</option>`).join('');
/** 只列货币标的（kind=currency 或无 kind 的老数据），用于**资金账户的币种**选择。
 *  「标的（币种/证券）」那个二合一的下拉已随「统一标的」取消：账户只装钱，
 *  标的（股票 / 期货 / 基金 / 理财）一律在「记一笔 · 买入 / 卖出」里选。 */
const optFiatCurrencies = selected => DB.currencies.filter(c => !c.kind || c.kind === 'currency').map(c => `<option value="${c.code}" ${c.code === selected ? 'selected' : ''}>${c.symbol} ${c.code} · ${c.name}</option>`).join('');
const optAccountTypes = selected => META.accountTypes.map(t => `<option value="${t.v}" ${t.v === selected ? 'selected' : ''}>${t.lbl}</option>`).join('');
/** 单个分类 <option>：depth 缩进 + 父科目禁选（父只是聚合文件夹，
 *  挂流水上去会破坏「父 = 子树之和」这条上卷恒等式，净资产与统计会错且不报错）。 */
const catOptHTML = (c, suffix = '', selected = '') => {
  const pad = c.depth ? '　'.repeat(c.depth) : '';
  return `<option value="${c.v}"${c.v === selected ? ' selected' : ''}${c.disabled ? ' disabled' : ''}>${pad}${c.ic} ${escapeHtml(c.lbl)}${suffix}</option>`;
};
const optCategories = (selected, kind) => (META.categories[kind] || [])
  .map(c => catOptHTML(c, '', selected)).join('');
/** 该 kind 下第一个可选（叶子）分类，用作新建流水的默认值。
 *  写死 'other' 已经不成立 —— 短码分类早已被科目树叶子取代。
 *  优先取**顶层叶子**：否则默认会落到「餐饮 → 工作餐」这种二级子类上，
 *  用户只是随手记一笔，却帮他选了个很具体的分类。 */
const firstCategory = kind => {
  const rows = (META.categories[kind] || []).filter(c => !c.disabled);
  return (rows.find(c => !c.depth) || rows[0])?.v || '';
};
const optParties = selected => DB.parties.map(p => `<option value="${p.id}" ${p.id === selected ? 'selected' : ''}>${escapeHtml(p.name)} · ${p.kind}</option>`).join('');
const optGroups = selected => DB.groups.map(g => `<option value="${g.id}" ${g.id === selected ? 'selected' : ''}>${escapeHtml(g.name)}</option>`).join('');
const optIntervals = selected => META.installmentIntervals.map(i => `<option value="${i.v}" ${i.v === selected ? 'selected' : ''}>${i.lbl}</option>`).join('');

/* ============================================================
 * 七、通用图表片段（数据均由后端聚合）
 * ============================================================ */
function monthlyBarsSVG(months) {
  const max = Math.max(1, ...months.flatMap(m => [m.income, m.expense]));
  const W = 520, H = 180, padL = 36, padR = 8, padT = 10, padB = 28;
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const bw = innerW / Math.max(1, months.length);
  const yFor = v => padT + innerH - (v / max) * innerH;
  let bars = '';
  months.forEach((m, i) => {
    const xc = padL + i * bw + 4;
    const bw2 = bw - 8;
    bars += `<rect x="${xc}" y="${yFor(m.income)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(m.income) - padT))}" fill="var(--inc)" rx="2"/>`;
    bars += `<rect x="${xc + bw2 / 2 + 1}" y="${yFor(m.expense)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(m.expense) - padT))}" fill="var(--exp)" rx="2"/>`;
    bars += `<text x="${xc + bw2 / 2}" y="${H - 10}" text-anchor="middle" font-size="11" fill="var(--muted)">${m.label}</text>`;
  });
  let yax = '';
  for (let i = 0; i <= 4; i++) {
    const v = max * i / 4;
    const y = yFor(v);
    yax += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="2 4"/>`;
    yax += `<text x="${padL - 4}" y="${y + 3}" text-anchor="end" font-size="10" fill="var(--muted)">${Math.round(v)}</text>`;
  }
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:200px">
    ${yax}${bars}
    <g transform="translate(${padL},${padT - 2})">
      <rect width="9" height="9" fill="var(--inc)" rx="2"/><text x="14" y="8" font-size="11" fill="var(--text-2)">收入</text>
      <rect x="50" width="9" height="9" fill="var(--exp)" rx="2"/><text x="64" y="8" font-size="11" fill="var(--text-2)">支出</text>
    </g>
  </svg>`;
}

function trendChartSVG(rows) {
  if (!rows.length) return '<div class="empty">区间内没有数据</div>';
  const max = Math.max(1, ...rows.flatMap(r => [r.income, r.expense]));
  const W = 520, H = 200, padL = 40, padR = 8, padT = 10, padB = 30;
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const bw = innerW / rows.length;
  const yFor = v => padT + innerH - (v / max) * innerH;
  let html = '';
  rows.forEach((r, i) => {
    const xc = padL + i * bw;
    const bw2 = bw - 6;
    html += `<rect x="${xc + 2}" y="${yFor(r.income)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(r.income) - padT))}" fill="var(--inc)" rx="2"/>`;
    html += `<rect x="${xc + bw2 / 2 + 1}" y="${yFor(r.expense)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(r.expense) - padT))}" fill="var(--exp)" rx="2"/>`;
    html += `<text x="${xc + bw2 / 2}" y="${H - 12}" text-anchor="middle" font-size="10" fill="var(--muted)">${r.ym.slice(5)}月</text>`;
  });
  let yax = '';
  for (let i = 0; i <= 4; i++) {
    const v = max * i / 4;
    const y = yFor(v);
    yax += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="2 4"/>`;
    yax += `<text x="${padL - 4}" y="${y + 3}" text-anchor="end" font-size="10" fill="var(--muted)">${Math.round(v)}</text>`;
  }
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:210px">${yax}${html}</svg>`;
}

function donutHTML(breakdown, kind, emptyText) {
  const total = num(breakdown.total);
  if (total <= 0) return `<div class="empty">${emptyText}</div>`;
  const segs = breakdown.segments;
  const W = 170, H = 170, cx = W / 2, cy = H / 2, r = 58, ir = 42;
  let cur = -Math.PI / 2, paths = '';
  segs.forEach(seg => {
    const frac = num(seg.amount) / total;
    const a0 = cur, a1 = cur + frac * Math.PI * 2;
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0);
    const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
    const xi0 = cx + ir * Math.cos(a1), yi0 = cy + ir * Math.sin(a1);
    const xi1 = cx + ir * Math.cos(a0), yi1 = cy + ir * Math.sin(a0);
    paths += `<path d="M${x0} ${y0} A${r} ${r} 0 ${large} 1 ${x1} ${y1} L${xi0} ${yi0} A${ir} ${ir} 0 ${large} 0 ${xi1} ${yi1} Z" fill="${seg.color}"/>`;
    cur = a1;
  });
  const sym = curByCode(DB.settings.baseCurrency).symbol;
  const center = `<text x="${cx}" y="${cy - 3}" text-anchor="middle" font-size="11" fill="var(--muted)">支出合计</text>
    <text x="${cx}" y="${cy + 15}" text-anchor="middle" font-size="15" font-weight="700" fill="var(--text)">${sym}${Math.round(total).toLocaleString()}</text>`;
  const palette = META.categories[kind] || [];
  const legend = segs.map(seg => {
    const cat = palette.find(c => c.v === seg.key);
    const label = seg.key === '__other__' ? '其他' : (cat ? cat.ic + ' ' + cat.lbl : seg.key);
    return `<div class="row"><span class="sw" style="background:${seg.color}"></span><span>${label}</span>
      <span class="v">${sym}${Math.round(num(seg.amount)).toLocaleString()} · ${num(seg.percent).toFixed(1)}%</span></div>`;
  }).join('');
  return `<div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap">
    <svg viewBox="0 0 ${W} ${H}" style="width:170px;height:170px;flex:0 0 170px">${paths}${center}</svg>
    <div class="donut-legend" style="flex:1;min-width:180px">${legend}</div>
  </div>`;
}

function groupStructureHTML(rows, netWorth) {
  if (!rows.length) return '<div class="empty">暂无账户</div>';
  const blocks = rows.map(r => `<div class="hbar-row">
      <div class="lbl"><span style="display:inline-block;width:6px;height:12px;border-radius:3px;background:${r.color};margin-right:6px"></span>${escapeHtml(r.name)} <span class="muted small">(${r.accountCount})</span></div>
      <div class="bar-track"><div class="bar" style="width:${num(r.percent).toFixed(1)}%"></div></div>
      <div class="amt">${fmtBase(r.amount, { sign: r.amount < 0 })}</div>
    </div>`).join('');
  return `<div class="col" style="gap:6px">${blocks}</div>
    <div class="sep"></div>
    <div class="hbar-row"><div class="lbl"><strong>净资产</strong></div>
      <div class="bar-track"><div class="bar" style="background:linear-gradient(90deg,#4f6ef7,#7e51e8);width:100%"></div></div>
      <div class="amt"><strong>${fmtBase(netWorth)}</strong></div></div>`;
}

function rankedBarsHTML(rows, emptyText) {
  if (!rows.length) return `<div class="empty">${emptyText}</div>`;
  return rows.map(x => `<div class="hbar-row">
      <div class="lbl"><span class="dot" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${x.color || '#4f6ef7'};margin-right:6px"></span>${escapeHtml(x.name)}</div>
      <div class="bar-track"><div class="bar" style="width:${num(x.percent).toFixed(1)}%;background:${x.color || '#4f6ef7'}"></div></div>
      <div class="amt">${fmtBase(x.amount)}</div>
    </div>`).join('');
}

function currencyBarsHTML(rows) {
  if (!rows.length) return '<div class="empty">暂无账户</div>';
  return rows.map(r => {
    const cur = curByCode(r.currency);
    return `<div class="hbar-row">
      <div class="lbl">${cur.symbol} ${r.currency}</div>
      <div class="bar-track"><div class="bar" style="width:${num(r.percent).toFixed(1)}%"></div></div>
      <div class="amt">${fmtBase(r.amount)}</div>
    </div>`;
  }).join('');
}

/** 流水的主标题：兑币用「交易对象名 / 币种对」，其余用「交易对象名 / 分类名」。 */
function txTitle(t) {
  const party = partyById(t.partyId);
  const to = accById(t.toAccountId);
  const catLabel = ((META.categories[t.type === 'expense' ? 'expense' : 'income']) || [])
    .find(c => c.v === t.category)?.lbl || t.category;
  if (t.type === 'exchange') {
    return party ? party.name : `${t.currency} → ${to ? to.currency : '—'}`;
  }
  if (t.type === 'buy' || t.type === 'sell') {
    /* 标的是用户自己选的那个（`instrument`），不再是「另一条腿账户的币种」——
       持仓科目已经不下发到前端了，后端也不再暴露它的 id。 */
    const code = t.instrument || '';
    const insName = code ? (curByCode(code).name || code) : '';
    return party ? party.name : `${t.type === 'buy' ? '买入' : '卖出'}${insName ? ' ' + insName : ''}`;
  }
  return party ? party.name : catLabel;
}

/** 流水标题右侧的徽标：核对状态 + 交易类型 + **标的类型** + 标签。
 *
 *  `t.kind` 是**流水上冗余的标的类型快照**（买入/卖出记标的的类型，收入/支出/
 *  转账/兑币这些现金类变动一律 `currency`）。它不在渲染时回查 `curByCode()`
 *  ——那样改一次标的类型会把历史流水的归类一起改写。
 *  中文名走 `instrumentKindLabel`（后端 `META.instrumentKinds` 下发），
 *  因此用户在设置页新增一种类型，这里也能显示对。 */
function txBadges(t) {
  const tags = (t.tagIds || []).map(id => tagById(id)).filter(Boolean);
  return `
    ${t.reconciledAt ? '<span class="badge success">已核对</span>' : ''}
    ${t.type === 'transfer' ? '<span class="badge info">转账</span>' : ''}
    ${t.type === 'exchange' ? '<span class="badge fx">兑币</span>' : ''}
    ${t.type === 'buy' ? '<span class="badge buy">买入</span>' : ''}
    ${t.type === 'sell' ? '<span class="badge sell">卖出</span>' : ''}
    ${t.kind ? `<span class="badge ${kindBadge(t.kind)}">${escapeHtml(instrumentKindLabel(t.kind))}</span>` : ''}
    ${t.installmentId ? '<span class="badge liab">分期</span>' : ''}
    ${tags.slice(0, 3).map(tg => `<span class="chip"><span class="dot" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}`;
}

/** 流水行的副信息：日期 · 账户（→ 对方账户）· 备注。
 *
 *  买卖只显示**资金账户**（``fundAccountId``）：库里那两条腿的另一条是后端
 *  按标的自动维护的持仓科目，它不在 ``DB.accounts`` 里 —— 拿 ``accountId``
 *  去查会得到 undefined，界面上就会凭空出现一个「—」。 */
function txMetaText(t) {
  const isFx = t.type === 'exchange';
  const isTrade = t.type === 'buy' || t.type === 'sell';
  const acc = accById(isTrade ? t.fundAccountId : t.accountId);
  const to = accById(t.toAccountId);
  return `${fmtDate(t.date)} · ${escapeHtml(acc ? acc.name : '—')}`
    + ((t.type === 'transfer' || isFx) ? ` → ${escapeHtml(to ? to.name : '—')}` : '')
    + (isTrade ? ` · ${escapeHtml(t.instrument || '—')} ${escapeHtml(fmtQty(t.qty))} 份 @ ${escapeHtml(fmtPrice(t.price))}` : '')
    + (t.note ? ' · ' + escapeHtml(t.note) : '');
}

/** 流水行右侧金额块（含折本位币与兑币汇兑损益标记）。
    流水页与回收站共用，保证同一笔流水在两处的数字呈现完全一致。 */
function txAmountHTML(t) {
  const to = accById(t.toAccountId);
  const isFx = t.type === 'exchange';
  const isTrade = t.type === 'buy' || t.type === 'sell';
  const amt = num(t.amount);
  const sign = t.type === 'expense' ? '-' : t.type === 'income' ? '+' : '';
  const fxAmount = `${fmtMoney(amt, t.currency)} → ${fmtMoney(num(t.toAmount), to ? to.currency : '')}`;
  /* 买卖的金额腿是资金账户的币种（``t.currency``），数量腿的单位是标的自身 ——
     两者币种不同时数字不能相加，所以分开写：`数量 标的 · 金额`。 */
  const tradeAmount = isTrade
    ? `${escapeHtml(fmtQty(t.qty))} ${escapeHtml(t.instrument || '')} · ${fmtMoney(amt, t.currency)}`
    : '';

  return `<div style="text-align:right">
      ${isFx
        ? `<div class="amt">${fxAmount}</div>`
        : isTrade
        ? `<div class="amt ${t.type === 'buy' ? 'exp' : 'inc'}">${tradeAmount}</div>`
        : `<div class="amt ${t.type === 'expense' ? 'exp' : t.type === 'income' ? 'inc' : ''}">${sign}${fmtMoney(amt, t.currency).replace('-', '')}</div>`}
      ${t.currency !== DB.settings.baseCurrency
        ? `<div class="muted small">≈ ${fmtBase(num(t.baseAmount) || toBase(amt, t.currency))}</div>`
        : ''}
      ${isFx && num(t.fxAmount) ? `<div style="margin-top:2px">${fxPnlTag(t.fxAmount)}</div>` : ''}
    </div>`;
}

/** 单笔流水行。
    `opts.selectable` 为真时行首带勾选框；`opts.scope` 指定勾选归属的集合
    （流水页 `'tx'`、对账页 `'recon'`，缺省 `'tx'` —— 这样 `array.map(txRow)`
    这种把下标当参数传的既有写法行为不变）。 */
function txRow(t, opts = {}) {
  const scope = opts.scope || 'tx';
  const check = opts.selectable
    ? `<input type="checkbox" class="rowchk" data-sel-row="${scope}" data-id="${t.id}" ${selSet(scope).has(t.id) ? 'checked' : ''} aria-label="选择该流水">`
    : '';

  return `<div class="row2">
    ${check}
    <div style="min-width:0;flex:1">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <strong style="font-size:13.5px">${escapeHtml(txTitle(t))}</strong>
        ${txBadges(t)}
      </div>
      <div class="muted small" style="margin-top:2px">${txMetaText(t)}</div>
    </div>
    ${txAmountHTML(t)}
    <div class="row" style="gap:4px">
      <button class="iconbtn" data-act="edit-tx" data-id="${t.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="del-tx" data-id="${t.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>
  </div>`;
}

/** 回收站里的流水行。
    与 txRow 分开而不是加参数：删除态多一行「删除时间」、按钮换成了
    「恢复 / 彻底删除」，两者语义不同，硬塞进一个函数会到处是 if。 */
function trashRow(t) {
  return `<div class="row2">
    <input type="checkbox" class="rowchk" data-sel-row="trash" data-id="${t.id}" ${TRASH_SEL.has(t.id) ? 'checked' : ''} aria-label="选择该流水">
    <div style="min-width:0;flex:1">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <strong style="font-size:13.5px">${escapeHtml(txTitle(t))}</strong>
        <span class="badge warn">已删除</span>
        ${txBadges(t)}
      </div>
      <div class="muted small" style="margin-top:2px">${txMetaText(t)}</div>
      <div class="muted small" style="margin-top:2px">删除于 ${escapeHtml(fmtDateTime(t.deletedAt))}</div>
    </div>
    ${txAmountHTML(t)}
    <div class="row" style="gap:4px">
      <button class="btn sm" data-act="trash-restore" data-id="${t.id}">恢复</button>
      <button class="btn sm danger" data-act="trash-purge" data-id="${t.id}">彻底删除</button>
    </div>
  </div>`;
}

/* ============================================================
 * 八、视图：总览（全部数据来自 GET /api/dashboard）
 * ============================================================ */
function renderDashboard(view) {
  const d = DASH;
  const k = d.kpis;
  const m = k.month;
  const al = d.alerts;
  const sym = curByCode(DB.settings.baseCurrency).symbol;

  /* 待办：优先级排序已在服务端完成，前端只负责呈现并绑定动作 */
  const todos = d.todos || [];
  const todoHtml = todos.length ? `
    <div class="card" style="margin-bottom:14px;border-left:3px solid var(--warn)">
      <div class="card-h">
        <h3>今天要处理（${todos.length}）</h3>
        <button class="btn sm right" data-act="export-json">导出 JSON 备份</button>
      </div>
      <div class="col" style="gap:8px">
        ${todos.slice(0, 6).map(it => {
          if (it.kind === 'reconciliation') {
            return `<div class="row" style="gap:10px;align-items:center;justify-content:space-between">
              <div>
                <span class="badge ${it.overdue ? 'warn' : 'info'}" style="margin-right:6px">${it.overdue ? '逾期' : '本期'}</span>
                <strong>${escapeHtml(it.accountName)}</strong>
                <span class="muted small">本期 ${fmtMD(it.cycleStart)} ~ ${fmtMD(it.cycleEnd)} · ${escapeHtml(it.cycleLabel || '')}</span>
              </div>
              <button class="btn sm primary" data-act="recon" data-id="${it.accountId}">立即对账</button>
            </div>`;
          }
          const label = it.days < 0 ? `已逾期 ${-it.days} 天` : (it.days === 0 ? '今日到期' : `${it.days} 天后到期`);
          return `<div class="row" style="gap:10px;align-items:center;justify-content:space-between">
            <div>
              <span class="badge ${it.days < 0 ? 'warn' : 'info'}" style="margin-right:6px">${label}</span>
              <strong>${escapeHtml(it.name)}</strong>
              <span class="muted small">第 ${it.period}/${it.periods} 期 · ${fmtMoney(it.amount, it.currency)} · 到期 ${fmtDate(it.dueDate)}</span>
            </div>
            <button class="btn sm primary" data-act="inst-pay" data-id="${it.installmentId}" data-period="${it.period}">记一笔</button>
          </div>`;
        }).join('')}
      </div>
    </div>` : '';

  const backupTip = al.backupRecommended ? `
    <div class="card" style="margin-bottom:14px;display:flex;align-items:center;gap:10px;background:var(--warn-soft);border-color:transparent">
      <span style="font-size:18px">⚠️</span>
      <div style="flex:1">
        <strong>数据已积累 ${al.transactionCount} 条，建议定期导出备份</strong>
        <div class="muted small">账本已托管在服务端数据库中，仍建议定期导出 JSON 作为冷备。</div>
      </div>
      <button class="btn sm" data-act="export-json">立即导出</button>
      <label class="btn sm" style="cursor:pointer"><input type="file" accept=".json" data-act="import-json" style="display:none">导入</label>
    </div>` : '';

  view.innerHTML = `
    <div class="grid grid-4" style="margin-bottom:18px">
      <div class="kpi net">
        <div class="label"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5M2 12l10 5 10-5"/></svg>净资产</div>
        <div class="v">${fmtBase(k.netWorth, { sign: k.netWorth < 0 })}</div>
        <div class="sub">资产 ${fmtBase(k.assets)} − 负债 ${fmtBase(k.liab)}</div>
      </div>
      <div class="kpi">
        <div class="label"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 18V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2z"/></svg>账户数</div>
        <div class="v">${k.accountCount}</div>
        <div class="sub">分组 ${k.groupCount} · ${k.currencyCount} 种币种</div>
      </div>
      <div class="kpi inc">
        <div class="label">本月收入</div>
        <div class="v">${fmtBase(m.income, { sign: true })}</div>
        <div class="sub">${m.incomeCount} 笔</div>
      </div>
      <div class="kpi exp">
        <div class="label">本月支出</div>
        <div class="v">${fmtBase(m.expense, { sign: true })}</div>
        <div class="sub">${m.expenseCount} 笔 · 结余 ${fmtBase(m.net)}</div>
      </div>
    </div>

    ${todoHtml}
    ${backupTip}

    <div class="grid grid-2" style="margin-bottom:18px">
      <div class="card">
        <div class="card-h"><h3>近 6 个月收支</h3><span class="muted small right">单位 ${sym}</span></div>
        ${monthlyBarsSVG(d.monthlyTrend)}
      </div>
      <div class="card">
        <div class="card-h">
          <h3>本月支出构成</h3>
          <span class="muted small right">${m.label} · Top ${d.categoryBreakdown.segments.length}</span>
        </div>
        ${donutHTML(d.categoryBreakdown, 'expense', '本月暂无支出')}
      </div>
    </div>

    <div class="grid grid-2" style="margin-bottom:18px">
      <div class="card">
        <div class="card-h">
          <h3>账户结构（按分组）</h3>
          <a class="btn sm" href="#/accounts" data-nav="accounts">查看详情 →</a>
        </div>
        ${groupStructureHTML(d.groupStructure, k.netWorth)}
      </div>
      <div class="card">
        <div class="card-h"><h3>待办与提醒</h3></div>
        <div class="col" style="gap:10px">
          ${al.diffReconciliations
            ? `<div class="badge warn" style="font-size:12px;padding:6px 10px"><span>⚠</span> 有 ${al.diffReconciliations} 笔对账存在差异 <button class="btn sm" style="margin-left:8px" data-act="recon-diff">去处理</button></div>`
            : '<div class="badge success" style="font-size:12px;padding:6px 10px">✓ 所有账户对账无差异</div>'}
          ${al.activeInstallments ? `<div class="badge info" style="font-size:12px;padding:6px 10px"><span>⏰</span> ${al.activeInstallments} 个分期付款进行中 <a class="btn sm" style="margin-left:8px" href="#/installments" data-nav="installments">查看分期</a></div>` : ''}
          <div class="badge" style="font-size:12px;padding:6px 10px">💱 当前基准币种：<strong style="margin-left:4px">${DB.settings.baseCurrency}</strong> · 共 ${k.currencyCount} 种币种</div>
          <div class="badge" style="font-size:12px;padding:6px 10px">🗄 账本由服务端数据库托管，多端访问同一份数据</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-h">
        <h3>最近 ${d.recentTransactions.length} 笔交易</h3>
        <a class="btn sm right" href="#/tx" data-nav="tx">查看全部流水 →</a>
      </div>
      ${d.recentTransactions.length
        ? `<div class="list-card">${d.recentTransactions.map(t => txRow(t)).join('')}</div>`
        : '<div class="empty">暂无交易</div>'}
    </div>
  `;
}

/* ============================================================
 * 九、视图：账户
 * ============================================================ */
function renderAccounts(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div>
        <div class="muted small">为账户分组便于横向比较，支持资产/负债账户，对账、编辑、归档都在此完成。</div>
      </div>
      <div class="row" style="gap:8px">
        <button class="btn" data-act="manage-groups"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7h18M3 12h18M3 17h18"/></svg>管理分组</button>
        <button class="btn" data-act="manage-currencies"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 1v22M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>汇率设置</button>
        <button class="btn primary" data-act="new-account"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 5v14M5 12h14"/></svg>新增账户</button>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>汇率（兑基准币种 ${DB.settings.baseCurrency}）</h3><span class="muted small right">在「设置」中可批量调整</span></div>
      <div class="scroll-x" style="padding-bottom:4px">
        ${DB.currencies.map(c => `
          <div class="badge" style="font-size:12.5px;padding:6px 10px;background:var(--panel-2)">
            <strong>${c.symbol} ${c.code}</strong>
            <span class="muted">× ${num(c.rate).toFixed(4)}</span>
            ${c.code === DB.settings.baseCurrency ? '<span class="badge accent" style="margin-left:6px">基准</span>' : ''}
          </div>
        `).join('')}
      </div>
    </div>

    <div id="acc-list"></div>
  `;
  renderAccountList();
}

function renderAccountList() {
  const wrap = $('#acc-list');
  if (!wrap) return;
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  let html = '';
  for (const g of groups) {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived && isFundingAcc(a));
    if (!accs.length) continue;
    const sum = accs.reduce((a, x) => a + toBase(accountBalance(x.id), x.currency), 0);
    const hasLiab = accs.some(isLiability);
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:${g.color}"></span>
        <strong>${escapeHtml(g.name)}</strong>
        <span class="muted small">${accs.length} 个账户${hasLiab ? ' · 含负债' : ''}</span>
        <span class="right" style="font-variant-numeric:tabular-nums"><strong>${fmtBase(sum, { sign: sum < 0 })}</strong></span>
      </summary>
      <div class="grid grid-3" style="padding:8px 0 16px">${accs.map(accCardHTML).join('')}</div>
    </div>`;
  }
  const ungrouped = DB.accounts.filter(a => !a.groupId && !a.archived && isFundingAcc(a));
  if (ungrouped.length) {
    const sum = ungrouped.reduce((a, x) => a + toBase(accountBalance(x.id), x.currency), 0);
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:#737b95"></span>
        <strong>未分组</strong>
        <span class="muted small">${ungrouped.length} 个账户</span>
        <span class="right"><strong>${fmtBase(sum)}</strong></span>
      </summary>
      <div class="grid grid-3" style="padding:8px 0 16px">${ungrouped.map(accCardHTML).join('')}</div>
    </div>`;
  }
  /* 系统科目单独成组：它们是分录的对手方（余额由分录反推），
     不是用户持有的账户，因此**不计入任何余额合计**，也不给编辑 / 对账入口。 */
  const sysAccs = DB.accounts.filter(a => isSystemAcc(a) && !a.archived);
  if (sysAccs.length) {
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:#6b7280"></span>
        <strong>系统科目</strong>
        <span class="muted small">${sysAccs.length} 个 · 分录对手方</span>
        <span class="right muted small">不计入净资产</span>
      </summary>
      <div class="grid grid-3" style="padding:8px 0 16px">${sysAccs.map(accCardHTML).join('')}</div>
    </div>`;
  }
  const archived = DB.accounts.filter(a => a.archived && (isFundingAcc(a) || isSystemAcc(a)));
  if (archived.length) {
    html += `<details>
      <summary class="muted small" style="padding:6px 0">已归档账户（${archived.length}）</summary>
      <div class="grid grid-3">${archived.map(accCardHTML).join('')}</div>
    </details>`;
  }
  if (!html) html = `<div class="empty">还没有任何账户，<a data-act="new-account" style="cursor:pointer">立即新增</a></div>`;
  wrap.innerHTML = html;
}

function accCardHTML(a) {
  const bal = accountBalance(a.id);
  const t = accountType(a);
  const isSys = !!a.isSystem;
  const isFore = a.currency !== DB.settings.baseCurrency;
  const baseBal = toBase(bal, a.currency);
  const lastRecon = DB.reconciliations.filter(r => r.accountId === a.id).sort((x, y) => y.date.localeCompare(x.date))[0];
  const cur = accountCycle(a);
  const cycleLabel = cur ? cur.label : '每月 1 日 → 月底';
  if (isSys) { return sysAccCardHTML(a, bal, t); }
  return `<div class="acc-card">
    <div class="head">
      <div class="acc-ico" style="background:${t ? t.clr : '#737b95'}">${a.icon || (t ? t.lbl[0] : '账')}</div>
      <div style="min-width:0;flex:1">
        <div class="name">${escapeHtml(a.name)}</div>
        <div class="sub">${t ? t.lbl : a.type} · ${a.currency}${a.note ? ' · ' + escapeHtml(a.note) : ''}</div>
        <div class="muted small" style="margin-top:3px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <span class="badge" style="font-size:10.5px;padding:1px 7px">${cycleLabel}</span>
          ${cur ? `<span>本期 ${fmtMD(cur.start)} ~ ${fmtMD(cur.end)}</span>` : ''}
        </div>
      </div>
      <div style="display:flex;gap:4px">
        <button class="iconbtn" data-act="edit-account" data-id="${a.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="archive-account" data-id="${a.id}" title="${a.archived ? '取消归档' : '归档'}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 8v13H3V8M1 3h22v5H1zM10 12h4"/></svg></button>
        <button class="iconbtn" data-act="del-account" data-id="${a.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>
    <div class="between" style="align-items:flex-end">
      <div>
        <div class="muted small">余额${isFore ? `（${a.currency}）` : ''}</div>
        <div class="bal ${isLiability(a) ? 'liab' : ''} ${bal < 0 ? 'neg' : ''}">${fmtMoney(bal, a.currency)}</div>
        ${isFore ? `<div class="meta">≈ ${fmtBase(baseBal)}</div>` : ''}
      </div>
      <div style="text-align:right">
        <div class="muted small">${lastRecon ? '上次对账 ' + fmtMD(lastRecon.date) : '尚未对账'}</div>
        ${lastRecon && lastRecon.status === 'diff' ? `<span class="badge warn" style="margin-top:4px">差异 ${fmtSigned(lastRecon.diff, a.currency)}</span>` : ''}
      </div>
    </div>
    <div class="actions">
      <button class="btn sm" data-act="quick-tx" data-id="${a.id}">记一笔</button>
      <button class="btn sm" data-act="recon" data-id="${a.id}">对账</button>
      <button class="btn sm" data-act="acc-detail" data-id="${a.id}">明细</button>
    </div>
  </div>`;
}

/** 四个系统科目的余额含义（正 / 负都按「科目余额方向」显示）。 */
const SYS_ACC_HINT = {
  gl_income: '累计收入汇总 · 贷方余额，已计入总览与统计的收入',
  gl_expense: '累计支出汇总 · 借方余额，已计入总览与统计的支出',
  gl_fx: '累计已实现汇兑损益 · 正 = 净收益，负 = 净损失',
  gl_equity: '各账户期初余额的对方科目（净资产里的自有部分）',
};

/** 系统科目卡片：只读。它们是分录对手方，不给编辑 / 归档 / 对账 / 记一笔入口。 */
function sysAccCardHTML(a, bal, t) {
  const isFore = a.currency !== DB.settings.baseCurrency;
  const hint = SYS_ACC_HINT[a.id] || '系统自动科目，由分录演算';
  return `<div class="acc-card">
    <div class="head">
      <div class="acc-ico" style="background:${t ? t.clr : '#6b7280'}">${a.icon || (t ? t.lbl[0] : '系')}</div>
      <div style="min-width:0;flex:1">
        <div class="name">${escapeHtml(a.name)}</div>
        <div class="sub">${t ? t.lbl : a.type} · ${a.currency}</div>
        <div class="muted small" style="margin-top:3px">
          <span class="badge" style="font-size:10.5px;padding:1px 7px">系统科目</span>
        </div>
      </div>
    </div>
    <div class="between" style="align-items:flex-end">
      <div>
        <div class="muted small">余额${isFore ? `（${a.currency}）` : ''}</div>
        <div class="bal ${bal < 0 ? 'neg' : ''}">${fmtMoney(bal, a.currency)}</div>
        ${isFore ? `<div class="meta">≈ ${fmtBase(toBase(bal, a.currency))}</div>` : ''}
      </div>
    </div>
    <div class="muted small" style="margin-top:10px;line-height:1.5">${escapeHtml(hint)}</div>
  </div>`;
}

/* ============================================================
 * 九·二、视图：持仓（全部数据来自 GET /api/positions）
 * ------------------------------------------------------------
 * 为什么独立成页：买入 / 卖出时用户只选「资金账户 + 标的」，承载数量与成本的
 * 那条腿是**后端按标的自动维护的持仓科目**，它既不在账户页、也不在账户下拉里。
 * 没有一个独立出口，用户买完就无处可看 —— 这个页面就是那个出口。
 *
 * 页面只做渲染：数量 / 成本 / 市值 / 未实现 / 已实现全部由后端算好。
 * 「成本」与「市值」并列展示是刻意的：试算平衡表按成本口径、这里按当前价，
 * 两者之差正是未实现损益，界面必须让它看得见。
 * ============================================================ */
const POS_KIND_FILTER = { kind: '' };

function renderPositions(view) {
  const p = POSITIONS || { items: [], totals: {} };
  const items = p.items || [];
  const totals = p.totals || {};
  const kinds = Array.from(new Set(items.map(x => x.kind).filter(Boolean)));
  const shown = POS_KIND_FILTER.kind ? items.filter(x => x.kind === POS_KIND_FILTER.kind) : items;
  const unpriced = p.unpricedInstruments || [];

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">持仓按「标的」聚合，承载数量与成本的科目由系统自动维护，不出现在账户页。成本按「${escapeHtml(p.methodLabel || '移动加权平均')}」结转，可在设置页切换。</div>
      <div class="row" style="gap:8px">
        <div class="seg" id="pos-kind">
          <button data-k="">全部</button>
          ${kinds.map(k => `<button data-k="${escapeHtml(k)}">${escapeHtml(securityKindLabel(k))}</button>`).join('')}
        </div>
        <button class="btn" data-act="add-instrument">+ 新增标的</button>
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">持仓成本</div><div class="v">${fmtBase(num(totals.cost))}</div><div class="sub">${items.length} 只标的</div></div>
      <div class="kpi"><div class="label">当前市值</div><div class="v">${fmtBase(num(totals.marketValue))}</div><div class="sub">数量 × 最新单价</div></div>
      <div class="kpi ${num(totals.unrealized) >= 0 ? 'inc' : 'exp'}"><div class="label">未实现损益</div><div class="v">${fmtBaseSigned(num(totals.unrealized))}</div><div class="sub">市值 − 持仓成本</div></div>
      <div class="kpi ${num(totals.realized) >= 0 ? 'inc' : 'exp'}"><div class="label">已实现损益</div><div class="v">${fmtBaseSigned(num(totals.realized))}</div><div class="sub">已卖出部分累计</div></div>
    </div>

    ${unpriced.length ? `<div class="notice warn" style="margin-bottom:14px">
      以下标的还没有行情价，市值暂按<b>持仓成本价</b>估算（未实现损益因此为 0）。
      到「设置 · 币种与汇率」填一个单价，就会改按行情估值：
      ${unpriced.map(c => escapeHtml(c)).join('、')}
    </div>` : ''}

    ${shown.length
      ? `<div class="grid grid-2">${shown.map(posCardHTML).join('')}</div>`
      : `<div class="empty">${items.length ? '该类型下没有持仓' : '还没有持仓。到「记一笔 · 买入」里选一个资金账户和标的，持仓会自动出现在这里。'}</div>`}
  `;

  $$('#pos-kind button').forEach(b => {
    b.classList.toggle('active', b.dataset.k === POS_KIND_FILTER.kind);
    b.addEventListener('click', () => {
      POS_KIND_FILTER.kind = b.dataset.k;
      renderPositions(view);
    });
  });
}

/** 一只标的的持仓卡片：数量/均价/现价 + 成本/市值/浮动 + 已实现。 */
function posCardHTML(x) {
  const pnl = num(x.unrealized);
  const real = num(x.realized);
  const qty = num(x.qty);
  const oversold = num(x.oversoldQty);
  return `<div class="card">
    <div class="between" style="margin-bottom:10px">
      <div style="min-width:0">
        <div style="font-weight:700;font-size:15px">${escapeHtml(x.name || x.code)}</div>
        <div class="muted small">
          ${escapeHtml(x.code)} · ${escapeHtml(securityKindLabel(x.kind))}
          ${x.priced ? '' : '<span class="badge warn" style="margin-left:6px">按成本价估算</span>'}
          ${qty <= 0 ? '<span class="badge" style="margin-left:6px">已清仓</span>' : ''}
          ${oversold > 0 ? `<span class="badge exp" style="margin-left:6px">超卖 ${escapeHtml(fmtQty(oversold))}</span>` : ''}
        </div>
      </div>
    </div>

    <div class="grid grid-3">
      <div><div class="muted small">持仓数量</div><div style="font-weight:700">${escapeHtml(fmtQty(qty))}</div></div>
      <div><div class="muted small">持仓均价</div><div style="font-weight:700">${escapeHtml(fmtPrice(x.avgCost))}</div></div>
      <div><div class="muted small">${x.priced ? '最新单价' : '成本价（无行情）'}</div><div style="font-weight:700">${escapeHtml(fmtPrice(x.price))}</div></div>
    </div>

    <div class="sep"></div>

    <div class="grid grid-3">
      <div><div class="muted small">持仓成本</div><div style="font-weight:700">${fmtBase(num(x.cost))}</div></div>
      <div><div class="muted small">当前市值</div><div style="font-weight:700">${fmtBase(num(x.marketValue))}</div></div>
      <div><div class="muted small">未实现损益</div><div style="font-weight:700;color:${pnl >= 0 ? 'var(--inc)' : 'var(--exp)'}">${fmtBaseSigned(pnl)}</div></div>
    </div>

    <div class="between" style="margin-top:10px">
      <span class="muted small">已实现损益（已卖出部分）</span>
      <span style="font-weight:700;color:${real >= 0 ? 'var(--inc)' : 'var(--exp)'}">${fmtBaseSigned(real)}</span>
    </div>
  </div>`;
}

/* ============================================================
 * 十、视图：流水（筛选与分页均由后端完成）
 * ============================================================ */
const TX_FILTER = { type: '', accountId: '', tagIds: [], partyId: '', currency: '', category: '', q: '', from: '', to: '', page: 0 };
const TX_PAGE_SIZE = 50;

function txQuery() {
  return {
    ...txFilterBody(),
    page: TX_FILTER.page,
    size: TX_PAGE_SIZE,
  };
}

/** 只含筛选条件的请求体，供「删除筛选结果」复用同一套条件（不带分页）。 */
function txFilterBody() {
  return {
    type: TX_FILTER.type || undefined,
    accountId: TX_FILTER.accountId || undefined,
    tagIds: TX_FILTER.tagIds.length ? TX_FILTER.tagIds : undefined,
    partyId: TX_FILTER.partyId || undefined,
    currency: TX_FILTER.currency || undefined,
    category: TX_FILTER.category || undefined,
    q: TX_FILTER.q || undefined,
    from: TX_FILTER.from || undefined,
    to: TX_FILTER.to || undefined,
  };
}

function renderTx(view) {
  TX_SEL.clear();
  // 已结账的期间是封存的：这些月份连新增都会被后端 400 顶回来，
  // 与其等用户填完表再报错，不如在列表顶上先说清楚。
  const closed = (DB.closedPeriods || []);
  const lockHint = closed.length
    ? `<div class="badge warn" style="font-size:12px;padding:6px 10px;margin-bottom:12px">
         <span>🔒</span> ${closed.length} 个期间已结账（${closed.slice(-3).map(escapeHtml).join('、')}${closed.length > 3 ? ' 等' : ''}），
         这些月份的流水已锁定，需改动请先反结账
         <button class="btn sm" style="margin-left:8px" data-act="goto-closing">去月末结账</button>
       </div>`
    : '';
  view.innerHTML = `
    ${lockHint}
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">所有交易按时间倒序，支持按账户 / 类型 / 标签 / 交易对象 / 币种 / 日期范围筛选。</div>
      <button class="btn primary" data-act="new-tx">记一笔</button>
    </div>
    <div class="filter-bar">
      <div class="field compact">
        <label>类型</label>
        <select class="select" id="flt-type">
          <option value="">全部</option>
          <option value="expense">支出</option>
          <option value="income">收入</option>
          <option value="transfer">转账</option>
          <option value="exchange">兑币</option>
          <option value="buy">买入</option>
          <option value="sell">卖出</option>
        </select>
      </div>
      <div class="field compact">
        <label>账户</label>
        <select class="select" id="flt-acc"><option value="">全部</option>${optAccounts('')}</select>
      </div>
      <div class="field compact">
        <label>币种</label>
        <select class="select" id="flt-cur"><option value="">全部</option>${DB.currencies.map(c => `<option value="${c.code}">${c.symbol} ${c.code}</option>`).join('')}</select>
      </div>
      <div class="field compact">
        <label>交易对象</label>
        <select class="select" id="flt-party"><option value="">全部</option>${optParties('')}</select>
      </div>
      <div class="field compact">
        <label>分类</label>
        <select class="select" id="flt-cat">
          <option value="">全部</option>
          ${META.categories.expense.map(c => catOptHTML(c)).join('')}
          ${META.categories.income.map(c => catOptHTML(c, '（收入）')).join('')}
        </select>
      </div>
      <div class="field compact">
        <label>开始</label>
        <input class="input" id="flt-from" type="date">
      </div>
      <div class="field compact">
        <label>结束</label>
        <input class="input" id="flt-to" type="date">
      </div>
      <div class="field" style="flex:1;min-width:140px">
        <label>关键词</label>
        <input class="input" id="flt-q" placeholder="备注 / 标签 / 交易对象">
      </div>
      <button class="btn" id="flt-reset">重置</button>
      <button class="btn danger" data-act="tx-del-filtered" title="删除当前筛选条件下的全部流水（进回收站）">
        删除筛选结果
      </button>
    </div>

    <div id="tx-summary"></div>

    <div id="tx-list" class="card" style="padding:0"></div>
  `;
  $('#flt-type').value = TX_FILTER.type;
  $('#flt-acc').value = TX_FILTER.accountId;
  $('#flt-cur').value = TX_FILTER.currency;
  $('#flt-party').value = TX_FILTER.partyId;
  $('#flt-cat').value = TX_FILTER.category;
  $('#flt-from').value = TX_FILTER.from;
  $('#flt-to').value = TX_FILTER.to;
  $('#flt-q').value = TX_FILTER.q;

  ['flt-type', 'flt-acc', 'flt-cur', 'flt-party', 'flt-cat', 'flt-from', 'flt-to', 'flt-q'].forEach(id => {
    $('#' + id).addEventListener('input', debounce(async () => {
      TX_FILTER.type = $('#flt-type').value;
      TX_FILTER.accountId = $('#flt-acc').value;
      TX_FILTER.currency = $('#flt-cur').value;
      TX_FILTER.partyId = $('#flt-party').value;
      TX_FILTER.category = $('#flt-cat').value;
      TX_FILTER.from = $('#flt-from').value;
      TX_FILTER.to = $('#flt-to').value;
      TX_FILTER.q = $('#flt-q').value.trim();
      TX_FILTER.page = 0;
      // 换筛选条件后原来的勾选可能已经不在结果里，清空避免删到看不见的行
      TX_SEL.clear();
      await refreshTxList();
    }, 220));
  });
  $('#flt-reset').addEventListener('click', async () => {
    resetTxFilter();
    TX_SEL.clear();
    await refreshTxList();
  });

  paintTxSummary();
  paintTxList();
}

/** 只刷新列表区，避免整页重绘 */
async function refreshTxList() {
  try {
    TXPAGE = await API.transactions(txQuery());
    paintTxSummary();
    paintTxList();
    // 筛选 / 翻页写进地址栏（原地改写，不占历史）：链接可复制、刷新可复现
    syncRoute(true);
  } catch (err) { handleError(err); }
}

function paintTxSummary() {
  const box = $('#tx-summary');
  if (!box || !TXPAGE) return;
  const s = TXPAGE.summary;
  box.innerHTML = `<div class="grid grid-3" style="margin-bottom:10px">
    <div class="kpi"><div class="label">筛选结果</div><div class="v">${TXPAGE.total}</div><div class="sub">笔交易</div></div>
    <div class="kpi inc"><div class="label">收入合计</div><div class="v">${fmtBase(s.income)}</div><div class="sub">按基准币种折算</div></div>
    <div class="kpi exp"><div class="label">支出合计</div><div class="v">${fmtBase(s.expense)}</div><div class="sub">按基准币种折算</div></div>
  </div>`;
}

function paintTxList() {
  const list = $('#tx-list');
  if (!list || !TXPAGE) return;
  PAGE_IDS.tx = TXPAGE.items.map(t => t.id);

  if (!TXPAGE.items.length) {
    PAGE_IDS.tx = [];
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">没有匹配的交易</div>';
    return;
  }
  let h = selBarHTML('tx', `全选本页（${PAGE_IDS.tx.length}）`);
  h += '<div class="list-card">' + TXPAGE.items.map(t => txRow(t, { selectable: true })).join('') + '</div>';
  if (TXPAGE.pages > 1) {
    h += `<div class="between" style="padding:10px;border-top:1px solid var(--border)">
      <span class="muted small">第 ${TXPAGE.page + 1} / ${TXPAGE.pages} 页 · 共 ${TXPAGE.total} 笔</span>
      <div class="row" style="gap:6px">
        <button class="btn sm" id="tx-prev" ${TXPAGE.page === 0 ? 'disabled' : ''}>上一页</button>
        <button class="btn sm" id="tx-next" ${TXPAGE.page >= TXPAGE.pages - 1 ? 'disabled' : ''}>下一页</button>
      </div>
    </div>`;
  }
  list.innerHTML = h;
  syncSelUi('tx');
  if (TXPAGE.pages > 1) {
    // 翻页后本页内容全变，勾选一并清掉（勾选只作用于当前页）
    $('#tx-prev').onclick = async () => { TX_FILTER.page--; TX_SEL.clear(); await refreshTxList(); };
    $('#tx-next').onclick = async () => { TX_FILTER.page++; TX_SEL.clear(); await refreshTxList(); };
  }
}

/* ============================================================
 * 十一、批量勾选（流水页 / 回收站共用）
 * ------------------------------------------------------------
 * 勾选只作用于「当前已渲染的一页」：换页、改筛选条件、任何一次写操作
 * 之后都会清空。这样「已选 N 笔」永远等于页面上看得见的那 N 行，
 * 不会出现「删掉了看不见的行」。
 * ============================================================ */
const SEL_SETS = { tx: TX_SEL, trash: TRASH_SEL, recon: RECON_SEL };
const selSet = scope => SEL_SETS[scope] || TX_SEL;

/** 勾选工具条。scope = 'tx' | 'trash'。 */
function selBarHTML(scope, allLabel) {
  const n = selSet(scope).size;
  const isTx = scope === 'tx';
  return `<div class="selbar" data-selbar="${scope}">
    <label class="chk"><input type="checkbox" data-sel-all="${scope}"> ${escapeHtml(allLabel)}</label>
    <span class="muted small">已选 <strong data-sel-count="${scope}">${n}</strong> 笔</span>
    <div class="row" style="gap:6px;margin-left:auto">
      <button class="btn sm" data-act="${isTx ? 'tx-sel-clear' : 'trash-sel-clear'}" data-needs-sel>取消选择</button>
      ${isTx ? '' : '<button class="btn sm" data-act="trash-restore-sel" data-needs-sel>恢复选中</button>'}
      <button class="btn sm danger" data-act="${isTx ? 'tx-batch-delete' : 'trash-purge-sel'}" data-needs-sel>${isTx ? '删除选中' : '彻底删除选中'}</button>
    </div>
  </div>`;
}

/** 同步勾选相关 UI：计数、按钮可用性、行勾选框、全选框三态。 */
function syncSelUi(scope) {
  const sel = selSet(scope);
  const ids = PAGE_IDS[scope] || [];
  const bar = document.querySelector(`[data-selbar="${scope}"]`);
  if (!bar) return;

  bar.querySelectorAll(`[data-sel-count="${scope}"]`).forEach(el => { el.textContent = sel.size; });
  bar.querySelectorAll('[data-needs-sel]').forEach(b => { b.disabled = sel.size === 0; });

  document.querySelectorAll(`input[data-sel-row="${scope}"]`).forEach(box => {
    box.checked = sel.has(box.dataset.id);
  });

  const all = bar.querySelector(`[data-sel-all="${scope}"]`);
  if (all) {
    const picked = ids.filter(x => sel.has(x)).length;
    all.checked = ids.length > 0 && picked === ids.length;
    // 半选状态让用户一眼看出「本页没选全」
    all.indeterminate = picked > 0 && picked < ids.length;
  }
}

/* ============================================================
 * 十二、视图：回收站
 * ============================================================ */
function renderTrash(view) {
  TRASH_SEL.clear();
  const t = TRASH || { items: [], total: 0, byType: {} };
  const bt = t.byType || {};

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">删除的流水先进入回收站：不再计入余额、统计与复式分录，可随时恢复；彻底删除后无法找回。</div>
      <button class="btn danger" data-act="trash-clear" ${t.total ? '' : 'disabled'}>清空回收站</button>
    </div>

    <div class="grid grid-3" style="margin-bottom:10px">
      <div class="kpi"><div class="label">回收站</div><div class="v">${t.total}</div><div class="sub">笔已删除流水</div></div>
      <div class="kpi exp"><div class="label">其中支出</div><div class="v">${bt.expense || 0}</div><div class="sub">笔</div></div>
      <div class="kpi inc"><div class="label">其中收入</div><div class="v">${bt.income || 0}</div><div class="sub">笔</div></div>
    </div>

    <div id="trash-list" class="card" style="padding:0"></div>
  `;
  paintTrashList();
}

function paintTrashList() {
  const list = $('#trash-list');
  if (!list || !TRASH) return;
  PAGE_IDS.trash = TRASH.items.map(t => t.id);

  if (!TRASH.items.length) {
    PAGE_IDS.trash = [];
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">回收站是空的</div>';
    return;
  }

  let h = selBarHTML('trash', `全选（${PAGE_IDS.trash.length}）`);
  h += '<div class="list-card">' + TRASH.items.map(t => trashRow(t)).join('') + '</div>';
  if (TRASH.total > TRASH.items.length) {
    h += `<div class="between" style="padding:10px;border-top:1px solid var(--border)">
      <span class="muted small">仅显示最近 ${TRASH.items.length} / ${TRASH.total} 笔，可先彻底删除已显示的再继续</span>
    </div>`;
  }
  list.innerHTML = h;
  syncSelUi('trash');
}

/* ============================================================
 * 十三、视图：对账
 * ============================================================ */
function renderReconBoard(view) {
  const b = RECON_BOARD;
  if (!b) { view.innerHTML = '<div class="empty">账户不存在或已被删除</div>'; return; }
  const s = b.summary;
  const c = b.currency;

  /* 勾选状态**来自后端下发的核对标记**：重新进页面 / 刷新 / 换设备都能接着上次继续核对。
     勾选是「已核对」的唯一真相，提交时按全量同步（未勾选的会被标回未核对）。 */
  RECON_SEL.clear();
  b.items.forEach(t => { if (t.reconciledAt) RECON_SEL.add(t.id); });
  PAGE_IDS.recon = b.items.map(t => t.id);

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div>
        <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap">
          <a class="btn sm" href="#/accounts" data-nav="accounts">← 账户</a>
          <strong style="font-size:15px">${escapeHtml(b.accountIcon || '')} ${escapeHtml(b.accountName)}</strong>
          <span class="badge">${escapeHtml(c)}</span>
          <span class="badge" style="font-size:10.5px;padding:1px 7px">${escapeHtml(b.cycleLabel)}</span>
        </div>
        <div class="muted small" style="margin-top:6px">
          逐笔勾选与账单核对过的流水；也可以「全选本期」整体核对。对完点「完成对账」记下结论。
        </div>
      </div>
      <div class="row" style="gap:6px">
        <button class="btn" data-act="recon-prev">‹ 上一期</button>
        <button class="btn" data-act="recon-now">本期</button>
        <button class="btn" data-act="recon-next" ${b.hasNext ? '' : 'disabled title="本期没有下一期"'}>下一期 ›</button>
      </div>
    </div>

    <div class="card" style="margin-bottom:12px">
      <div class="card-h">
        <h3>账单周期 ${fmtDate(b.cycle.start)} ~ ${fmtDate(b.cycle.end)}</h3>
        <span class="muted small right">
          期初 ${fmtMoney(s.openingBalance, c)} · 转账净额 ${fmtSigned(s.transferNet, c)} · 共 ${s.count} 笔
        </span>
      </div>
      <div class="grid grid-4">
        <div class="kpi inc"><div class="label">总收入</div><div class="v">${fmtMoney(s.income, c)}</div><div class="sub">${s.incomeCount} 笔</div></div>
        <div class="kpi exp"><div class="label">总支出</div><div class="v">${fmtMoney(s.expense, c)}</div><div class="sub">${s.expenseCount} 笔</div></div>
        <div class="kpi"><div class="label">${b.isLiability ? '期末欠款' : '期末余额'}</div><div class="v">${fmtMoney(s.closingBalance, c)}</div><div class="sub">期初 + 收支 + 转账净额</div></div>
        <div class="kpi"><div class="label">已核对</div><div class="v">${s.reconciledCount} / ${s.count}</div><div class="sub">未核对 ${s.unreconciledCount} 笔</div></div>
      </div>
    </div>

    ${reconRecordHTML()}

    <div class="card" style="padding:0;margin-top:12px">
      <div class="card-h" style="padding:12px 14px">
        <h3>本期流水（供逐笔核对）</h3>
        <span class="muted small right">只统计收入与支出；转账 / 换币只看净额，不算收支</span>
      </div>
      <div id="recon-list"></div>
    </div>

    <div class="card" style="margin-top:12px">
      <div class="card-h"><h3>本账户对账记录</h3><span class="muted small right">共 ${(RECONS || []).length} 条</span></div>
      ${reconHistoryHTML()}
    </div>
  `;
  paintReconItems();
}

/** 本期对账记录卡：本期已平账 / 有差异 / 已调整，以及两个后续操作。 */
function reconRecordHTML() {
  const b = RECON_BOARD;
  const c = b.currency;
  const r = b.reconciliation;
  if (!r) {
    return `<div class="card">
      <div class="card-h"><h3>本期对账记录</h3></div>
      <div class="empty">本期还没有对账记录。勾选核对完点「完成对账」即可留下一条。</div>
    </div>`;
  }
  const status = r.status === 'balanced' ? '<span class="badge success">已平账</span>'
    : r.status === 'adjusted' ? '<span class="badge info">已调整</span>'
      : '<span class="badge warn">有差异</span>';
  return `<div class="card">
    <div class="card-h"><h3>本期对账记录</h3><span class="muted small right">对账日 ${fmtDate(r.date)}</span></div>
    <div class="grid grid-4">
      <div><div class="muted small">系统账面</div><div style="font-weight:700">${fmtMoney(r.systemBalance, c)}</div></div>
      <div><div class="muted small">对账单余额</div><div style="font-weight:700">${fmtMoney(r.statementBalance, c)}</div></div>
      <div><div class="muted small">差异</div><div class="${r.diff < 0 ? 'exp' : 'inc'}" style="font-weight:700">${fmtSigned(r.diff, c)}</div></div>
      <div><div class="muted small">状态</div><div>${status}</div></div>
    </div>
    ${r.note ? `<div class="muted small" style="margin-top:8px">备注：${escapeHtml(r.note)}</div>` : ''}
    <div class="row" style="gap:6px;margin-top:10px">
      ${r.status === 'diff' ? `<button class="btn sm primary" data-act="recon-adjust" data-id="${r.id}">按差异生成调整流水</button>` : ''}
      <button class="btn sm danger" data-act="del-recon" data-id="${r.id}">删除这条记录</button>
    </div>
  </div>`;
}

/** 本账户的历史对账记录（跨期），删除 / 调整入口都在这里。 */
function reconHistoryHTML() {
  const rows = (RECONS || []).slice().sort((a, b) => b.date.localeCompare(a.date));
  if (!rows.length) return '<div class="empty">本账户还没有对账记录</div>';
  const c = RECON_BOARD.currency;
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th>对账日</th><th>所属周期</th><th>账面余额</th><th>对账单余额</th><th>差异</th><th>状态</th><th>备注</th><th></th></tr></thead>
    <tbody>${rows.map(r => {
    const status = r.status === 'balanced' ? '<span class="badge success">已平账</span>'
      : r.status === 'adjusted' ? '<span class="badge info">已调整</span>'
        : '<span class="badge warn">待处理</span>';
    const isCur = RECON_BOARD.reconciliation && r.id === RECON_BOARD.reconciliation.id;
    return `<tr>
        <td>${fmtDate(r.date)}${isCur ? ' <span class="badge" style="font-size:10px;padding:1px 6px">本期</span>' : ''}</td>
        <td class="muted small">${r.cycle ? fmtMD(r.cycle.start) + ' ~ ' + fmtMD(r.cycle.end) : '—'}</td>
        <td>${fmtMoney(r.systemBalance, c)}</td>
        <td>${fmtMoney(r.statementBalance, c)}</td>
        <td class="${r.diff < 0 ? 'exp' : 'inc'}"><strong>${fmtSigned(r.diff, c)}</strong></td>
        <td>${status}</td>
        <td class="muted small">${escapeHtml(r.note || '')}</td>
        <td>
          <div class="row" style="gap:4px">
            ${r.status === 'diff' ? `<button class="btn sm primary" data-act="recon-adjust" data-id="${r.id}">调整</button>` : ''}
            <button class="iconbtn" data-act="del-recon" data-id="${r.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
          </div>
        </td>
      </tr>`;
  }).join('')}</tbody>
  </table></div>`;
}

/** 对账页的勾选工具条。data 属性与流水页 / 回收站同一套，好复用 syncSelUi()。 */
function reconSelBarHTML() {
  const total = (RECON_BOARD?.items || []).length;
  return `<div class="selbar" data-selbar="recon" style="padding:10px 14px;border-bottom:1px solid var(--border)">
    <label class="chk"><input type="checkbox" data-sel-all="recon"> 全选本期（${total} 笔）</label>
    <span class="muted small">已勾选 <strong data-sel-count="recon">${RECON_SEL.size}</strong> 笔</span>
    <div class="row" style="gap:6px;margin-left:auto">
      <button class="btn sm" data-act="recon-sel-clear" data-needs-sel>取消选择</button>
      <button class="btn sm primary" data-act="recon-complete" ${total ? '' : 'disabled'}>完成对账</button>
    </div>
  </div>`;
}

function paintReconItems() {
  const list = $('#recon-list');
  if (!list || !RECON_BOARD) return;
  if (!RECON_BOARD.items.length) {
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">本期没有流水，无需逐笔核对</div>';
    return;
  }
  list.innerHTML = reconSelBarHTML()
    + '<div class="list-card">'
    + RECON_BOARD.items.map(t => txRow(t, { selectable: true, scope: 'recon' })).join('')
    + '</div>';
  syncSelUi('recon');
}

/* ============================================================
 * 十二、视图：分期（还款计划由后端推算）
 * ============================================================ */
function renderInstallments(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">记录分期付款计划（房贷、车贷、信用卡分期、白条、花呗等），系统自动按周期生成待还清单并标记进度。</div>
      <button class="btn primary" data-act="new-inst">新增分期</button>
    </div>
    <div class="grid grid-2" id="inst-list"></div>
  `;
  if (!INSTS.length) {
    $('#inst-list').innerHTML = '<div class="empty">还没有分期付款计划，<a data-act="new-inst" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#inst-list').innerHTML = INSTS.map(instCardHTML).join('');
}

function instCardHTML(inst) {
  const acc = accById(inst.accountId);
  const party = partyById(inst.partyId);
  const info = inst.summary || {};
  const sched = inst.schedule || [];
  const paid = inst.paidPeriods;
  const pct = num(info.percent);
  const label = META.intervalLabels[inst.interval] || inst.interval;

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(inst.name)}</div>
        <div class="muted small">${party ? escapeHtml(party.name) + ' · ' : ''}${acc ? escapeHtml(acc.name) + ' · ' : ''}${inst.currency} · ${label}${inst.feeRate ? ' · 手续费率 ' + (inst.feeRate * 100).toFixed(2) + '%' : ''}</div>
      </div>
      <div class="row" style="gap:4px">
        ${inst.status === 'active' ? '<span class="badge info">进行中</span>' : '<span class="badge success">已结清</span>'}
        <button class="iconbtn" data-act="edit-inst" data-id="${inst.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="del-inst" data-id="${inst.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>

    <div class="grid grid-3" style="margin:8px 0 12px">
      <div><div class="muted small">总额</div><div style="font-weight:700;font-size:18px">${fmtMoney(inst.totalAmount, inst.currency)}</div></div>
      <div><div class="muted small">已付 / 期数</div><div style="font-weight:700;font-size:18px">${paid} / ${inst.periods}</div></div>
      <div><div class="muted small">剩余应还</div><div style="font-weight:700;font-size:18px">${fmtMoney(info.remainSum || 0, inst.currency)}</div></div>
    </div>

    <div class="progress"><span style="width:${pct}%"></span></div>
    <div class="between" style="margin-top:6px"><span class="muted small">进度 ${pct}%</span><span class="muted small">每期约 ${fmtMoney(info.perPeriod || 0, inst.currency)}</span></div>

    <div class="sep"></div>

    <div class="schedule">
      ${sched.slice(Math.max(0, paid - 1), paid + 4).map(r => `
        <div class="row ${r.paid ? 'paid' : ''}">
          <div class="idx">${r.index}</div>
          <div>
            <div style="font-weight:600">${fmtMoney(r.total, inst.currency)}</div>
            <div class="due">本金 ${fmtMoney(r.principal, inst.currency)}${r.fee ? ` · 费 ${fmtMoney(r.fee, inst.currency)}` : ''}</div>
          </div>
          <div class="due">到期 ${fmtDate(r.dueDate)}</div>
          <div>${r.paid ? '<span class="badge success">已付</span>' : '<span class="badge warn">待付</span>'}</div>
          <div>
            ${!r.paid && inst.status === 'active' ? `<button class="btn sm primary" data-act="inst-pay" data-id="${inst.id}" data-period="${r.index}">记一笔</button>` : ''}
          </div>
        </div>
      `).join('')}
      ${sched.length > paid + 4 ? `<div class="muted small" style="text-align:center;padding:6px">… 还有 ${sched.length - (paid + 4)} 期</div>` : ''}
    </div>

    <div class="row" style="gap:6px;margin-top:12px;flex-wrap:wrap">
      ${inst.status === 'active' ? `<button class="btn success sm" data-act="inst-settle" data-id="${inst.id}">提前结清</button>` : ''}
      <button class="btn sm" data-act="inst-toggle" data-id="${inst.id}">${inst.status === 'active' ? '标记结清' : '重新激活'}</button>
    </div>
  </div>`;
}

/* ============================================================
 * 十三、视图：统计（全部数据来自 GET /api/stats）
 * ============================================================ */
const STAT_FILTER = { period: '3m' };

function renderStats(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">按周期聚合数据，查看收支趋势、分类、标签、交易对象、币种和账户结构。</div>
      <div class="seg" id="stat-period">
        <button data-p="month">本月</button>
        <button data-p="3m">近 3 月</button>
        <button data-p="year">本年</button>
        <button data-p="all">全部</button>
      </div>
    </div>

    <div class="grid grid-4" id="stat-kpi" style="margin-bottom:14px"></div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>汇兑损益（已实现）</h3>
        <span class="muted small">已并入上方收入 / 支出</span>
        <button class="btn ghost small" id="stat-fx-toggle" type="button">展开明细</button>
      </div>
      <div id="stat-fx"></div>
    </div>

    <div class="grid grid-2" style="margin-bottom:14px">
      <div class="card">
        <div class="card-h"><h3>收支趋势（按月）</h3></div>
        <div id="stat-trend"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>支出分类</h3></div>
        <div id="stat-cat"></div>
      </div>
    </div>

    <div class="grid grid-2" style="margin-bottom:14px">
      <div class="card">
        <div class="card-h"><h3>标签消费排行</h3></div>
        <div id="stat-tags"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>交易对象排行</h3></div>
        <div id="stat-parties"></div>
      </div>
    </div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>账户结构（折算 ${DB.settings.baseCurrency}）</h3></div>
        <div id="stat-accs"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>币种分布</h3></div>
        <div id="stat-curs"></div>
      </div>
    </div>
  `;
  $$('#stat-period button').forEach(b => b.classList.toggle('active', b.dataset.p === STAT_FILTER.period));
  $$('#stat-period button').forEach(b => b.addEventListener('click', async () => {
    STAT_FILTER.period = b.dataset.p;
    $$('#stat-period button').forEach(x => x.classList.toggle('active', x === b));
    try {
      STATS = await API.stats({ period: STAT_FILTER.period });
      paintStats();
      syncRoute(true);
    } catch (err) { handleError(err); }
  }));
  $('#stat-fx-toggle').addEventListener('click', () => {
    fxExpanded = !fxExpanded;
    syncFxToggle();
  });
  paintStats();
}

/** 统计页「汇兑损益」卡片的展开按钮与明细列表状态同步；无记录时隐藏按钮。 */
function syncFxToggle() {
  const btn = $('#stat-fx-toggle');
  const list = $('#stat-fx-list');
  if (btn) btn.hidden = !list;
  if (btn) btn.textContent = fxExpanded ? '收起明细' : '展开明细';
  if (list) list.hidden = !fxExpanded;
}

function paintStats() {
  const s = STATS;
  const sum = s.summary;

  const fxSum = { gain: num(sum.fxGain), loss: num(sum.fxLoss) };
  const invSum = { gain: num(sum.investGain), loss: num(sum.investLoss), net: num(sum.investNet) };
  const incSub = [
    fxSum.gain ? `含汇兑收益 ${fmtBase(fxSum.gain)}` : '',
    invSum.gain ? `含投资盈利 ${fmtBase(invSum.gain)}` : '',
  ].filter(Boolean).join(' · ');
  const expSub = [
    fxSum.loss ? `含汇兑损失 ${fmtBase(fxSum.loss)}` : '',
    invSum.loss ? `含投资亏损 ${fmtBase(invSum.loss)}` : '',
  ].filter(Boolean).join(' · ');
  $('#stat-kpi').innerHTML = `
    <div class="kpi inc"><div class="label">收入</div><div class="v">${fmtBase(sum.income)}</div><div class="sub">${sum.incomeCount} 笔${incSub ? ` · ${incSub}` : ''}</div></div>
    <div class="kpi exp"><div class="label">支出</div><div class="v">${fmtBase(sum.expense)}</div><div class="sub">${sum.expenseCount} 笔${expSub ? ` · ${expSub}` : ''}</div></div>
    <div class="kpi net"><div class="label">结余</div><div class="v">${fmtBase(sum.net)}</div><div class="sub">${sum.net > 0 ? '储蓄' : '超支'}${invSum.net ? ` · 投资净${invSum.net > 0 ? '赚' : '亏'} ${fmtBase(Math.abs(invSum.net))}` : ''}</div></div>
    <div class="kpi"><div class="label">日均支出</div><div class="v">${fmtBase(sum.dailyAvgExpense)}</div><div class="sub">按 ${sum.days} 天计</div></div>
  `;

  $('#stat-fx').innerHTML = fxPanelHTML(s.fx || {});
  syncFxToggle();
  $('#stat-trend').innerHTML = trendChartSVG(s.trend);
  $('#stat-cat').innerHTML = donutHTML(s.categories, 'expense', '区间内没有支出');
  $('#stat-tags').innerHTML = rankedBarsHTML(s.tags, '没有标签数据');
  $('#stat-parties').innerHTML = rankedBarsHTML(s.parties, '没有交易对象数据');
  $('#stat-accs').innerHTML = groupStructureHTML(s.groupStructure, num((DB.netWorth || {}).net));
  $('#stat-curs').innerHTML = currencyBarsHTML(s.currencies);
}

/**
 * 汇兑损益面板：区间汇总 + 逐笔明细。
 * 数字全部由后端算好（GET /api/stats 的 fx 块 / GET /api/fx-pnl），前端只渲染。
 */
function fxPanelHTML(fx, { listId = 'stat-fx-list', collapsed = fxExpanded } = {}) {
  /* /api/fx-pnl 返回 {range, totals, items}；/api/stats 的 fx 块是扁平的，两种都认 */
  const t = fx.totals || fx || {};
  const count = num(t.count);
  if (!count) return '<div class="empty">区间内还没有兑币记录</div>';

  const gain = num(t.gain), loss = num(t.loss), net = num(t.net);
  const rows = (fx.items || []).map(r => `
    <div class="row2">
      <div style="min-width:0;flex:1">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <strong style="font-size:13.5px">${escapeHtml(r.fromCurrency)} → ${escapeHtml(r.toCurrency)}</strong>
          <span class="badge fx">兑币</span>
        </div>
        <div class="muted small" style="margin-top:2px">
          ${fmtDate(r.date)} · ${escapeHtml(r.fromAccountName || '—')} → ${escapeHtml(r.toAccountName || '—')}
          ${r.note ? ' · ' + escapeHtml(r.note) : ''}
        </div>
      </div>
      <div style="text-align:right">
        <div class="amt">${fmtMoney(num(r.amount), r.fromCurrency)} → ${fmtMoney(num(r.toAmount), r.toCurrency)}</div>
        <div class="muted small">≈ ${fmtBase(num(r.baseAmount))}</div>
      </div>
      <div style="text-align:right;min-width:130px">${fxPnlTag(r.fxAmount)}</div>
    </div>`).join('');

  return `
    <div class="row" style="gap:26px;flex-wrap:wrap;margin-bottom:10px">
      <div><div class="muted small">汇兑收益</div><div class="fx-pnl gain" style="font-size:15px">${fmtBase(gain)}</div></div>
      <div><div class="muted small">汇兑损失</div><div class="fx-pnl loss" style="font-size:15px">${fmtBase(loss)}</div></div>
      <div><div class="muted small">净额</div><div class="fx-pnl ${net > 0 ? 'gain' : net < 0 ? 'loss' : ''}" style="font-size:15px">${fmtBaseSigned(net)}</div></div>
      <div><div class="muted small">兑币笔数</div><div style="font-size:15px">${count}</div></div>
    </div>
    <div class="list-card" id="${listId}" ${collapsed ? 'hidden' : ''}>${rows}</div>
  `;
}

/* ============================================================
 * 十四、视图：汇兑（已实现汇兑损益明细）
 * ============================================================ */
const FX_PERIODS = [
  { p: 'all', lbl: '全部' },
  { p: 'year', lbl: '本年' },
  { p: '3m', lbl: '近 3 月' },
  { p: 'month', lbl: '本月' },
];

function fxRangeLabel(range) {
  if (!range || !range.from) return '全部时间';
  return `${range.from} ~ ${range.to || '今天'}`;
}

function renderFx(view) {
  const d = FXPAGE || { range: {}, totals: {}, items: [] };
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small" style="max-width:560px">
        兑币产生的<b>已实现</b>汇兑损益：转出腿按成交时的结算汇率（写库即冻结）、转入腿按交易日中间价折算，
        差额计入汇兑损益并已并入统计页的收入 / 支出。外币持仓的未实现浮盈浮亏不在此列。
      </div>
      <div class="seg" id="fx-period">
        ${FX_PERIODS.map(x => `<button data-p="${x.p}" class="${x.p === FX_FILTER.period ? 'active' : ''}">${x.lbl}</button>`).join('')}
      </div>
    </div>
    <div class="card">
      <div class="card-h"><h3>汇兑损益明细</h3><span class="muted small" id="fx-range">${fxRangeLabel(d.range)}</span></div>
      <div id="fx-panel">${fxPanelHTML(d, { listId: 'fx-detail-list', collapsed: false })}</div>
    </div>
  `;
  $$('#fx-period button').forEach(b => b.addEventListener('click', async () => {
    FX_FILTER.period = b.dataset.p;
    $$('#fx-period button').forEach(x => x.classList.toggle('active', x === b));
    try {
      FXPAGE = await API.fxPnl(FX_FILTER);
      $('#fx-panel').innerHTML = fxPanelHTML(FXPAGE, { listId: 'fx-detail-list', collapsed: false });
      const label = $('#fx-range');
      if (label) label.textContent = fxRangeLabel(FXPAGE.range);
      syncRoute(true);
    } catch (err) { handleError(err); }
  }));
}

/* ============================================================
 * 十五、视图：凭证（试算平衡 + 分录明细）
 * ============================================================ */
const JR_PERIODS = [
  { p: 'all', lbl: '全部' },
  { p: 'year', lbl: '本年' },
  { p: '3m', lbl: '近 3 月' },
  { p: 'month', lbl: '本月' },
];

function trialBalancedBadge(tb) {
  const totals = (tb && tb.totals) || {};
  if (!tb) return '<span class="muted small">未加载</span>';
  return tb.balanced
    ? '<span class="fx-pnl gain">借贷平衡</span>'
    : `<span class="fx-pnl loss">不平衡 · 差额 ${fmtBaseSigned(num(totals.diff))}</span>`;
}

function trialBalanceRows(tb) {
  const rows = (tb && tb.rows) || [];
  if (!rows.length) return '<div class="row2"><div class="meta muted">暂无分录</div></div>';
  return rows.map(r => `
    <div class="row2">
      <div class="meta">
        <strong style="font-size:13.5px">${escapeHtml(r.name)}</strong>
        ${r.isSystem ? '<span class="badge" style="margin-left:6px">系统</span>' : ''}
        <div class="muted small">${escapeHtml(r.nature || '—')} · ${escapeHtml(r.currency || '—')}</div>
      </div>
      <div style="min-width:96px;text-align:right;font-variant-numeric:tabular-nums" class="muted small">${fmtBase(r.debit)}</div>
      <div style="min-width:96px;text-align:right;font-variant-numeric:tabular-nums" class="muted small">${fmtBase(r.credit)}</div>
      <div style="min-width:112px;text-align:right;font-variant-numeric:tabular-nums"><strong>${fmtBaseSigned(r.balance)}</strong></div>
    </div>`).join('');
}

/** 凭证来源标签。结转凭证由月末结账自动生成，标出来免得被误读成业务流水。 */
function entrySourceLabel(e) {
  if (e.isOpening) return '期初建账';
  if (e.sourceType === 'closing') return '结转损益';
  return '流水';
}

function voucherHTML(e) {
  const lines = (e.lines || []).map(l => `
    <div class="muted small" style="display:flex;gap:8px;font-variant-numeric:tabular-nums">
      <span style="min-width:26px">${l.direction === 'debit' ? '借' : '贷'}</span>
      <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(l.accountName)}</span>
      <span style="min-width:96px;text-align:right">${escapeHtml(l.currency)} ${num(l.amount).toFixed(2)}</span>
      <span style="min-width:100px;text-align:right">${fmtBaseSigned(l.baseSigned)}</span>
    </div>`).join('');
  return `
    <div class="row2">
      <div class="meta">
        <strong style="font-size:13.5px">${escapeHtml(e.description || '(无摘要)')}</strong>
        <span class="badge${e.sourceType === 'closing' ? ' accent' : ''}" style="margin-left:6px">${entrySourceLabel(e)}</span>
        <div class="muted small">${e.date}</div>
        <div style="margin-top:6px;display:grid;gap:3px">${lines}</div>
      </div>
      <div style="min-width:124px;text-align:right;font-variant-numeric:tabular-nums">
        <div class="muted small">借 ${fmtBase(e.debit)}</div>
        <div class="muted small">贷 ${fmtBase(e.credit)}</div>
        <div>${e.balanced ? '' : '<span class="fx-pnl loss">未配平</span>'}</div>
      </div>
    </div>`;
}

function journalListHTML(page) {
  const items = (page && page.items) || [];
  return items.length
    ? items.map(voucherHTML).join('')
    : '<div class="row2"><div class="meta muted">该区间没有凭证</div></div>';
}

function journalCountHTML(page) {
  const n = (page && page.count) || 0;
  const bad = (page && page.unbalanced) || 0;
  return bad
    ? `${n} 张 · <span class="fx-pnl loss">${bad} 张未配平</span>`
    : `${n} 张 · 全部配平`;
}

function renderJournal(view) {
  const tb = JRTRIAL;
  const totals = (tb && tb.totals) || {};
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small" style="max-width:620px">
        这里是<b>账务口径</b>：每笔业务生成一张复式凭证，借贷必须相等；账户的期初余额也已入账
        （对方科目「期初权益」），因此全账借方合计恒等于贷方合计。
        月末结账会额外追加一张<b>「结转损益」</b>凭证，把当期损益结平到「结转损益」科目。
        账户页里的系统科目余额就是从这里反推的。
      </div>
      <div class="seg" id="jr-period">
        ${JR_PERIODS.map(x => `<button data-p="${x.p}" class="${x.p === JR_FILTER.period ? 'active' : ''}">${x.lbl}</button>`).join('')}
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>试算平衡表</h3>
        <span class="muted small">借 ${fmtBase(totals.debit)} · 贷 ${fmtBase(totals.credit)} · ${trialBalancedBadge(tb)}</span>
      </div>
      <div class="list-card">
        <div class="row2" style="color:var(--muted);font-weight:500">
          <div class="meta">科目</div>
          <div style="min-width:96px;text-align:right">借方合计</div>
          <div style="min-width:96px;text-align:right">贷方合计</div>
          <div style="min-width:112px;text-align:right">余额</div>
        </div>
        ${trialBalanceRows(tb)}
      </div>
    </div>

    <div class="card">
      <div class="card-h">
        <h3>凭证明细</h3>
        <span class="muted small" id="jr-range">${journalCountHTML(JRPAGE)}</span>
      </div>
      <div class="list-card" id="jr-list">${journalListHTML(JRPAGE)}</div>
    </div>
  `;
  $$('#jr-period button').forEach(b => b.addEventListener('click', async () => {
    JR_FILTER.period = b.dataset.p;
    $$('#jr-period button').forEach(x => x.classList.toggle('active', x === b));
    try {
      JRPAGE = await API.journalEntries(JR_FILTER);
      const list = $('#jr-list');
      const label = $('#jr-range');
      if (list) list.innerHTML = journalListHTML(JRPAGE);
      if (label) label.innerHTML = journalCountHTML(JRPAGE);
      syncRoute(true);
    } catch (err) { handleError(err); }
  }));
}

/* ============================================================
 * 十六、视图：设置（多标签）
 * ------------------------------------------------------------
 * 设置从「一页长滚动」改成标签页：每块互不相干的功能各占一个标签，
 * 免得为了改一条汇率把整页从头滚到底。
 *
 * 「回收站」「凭证」原本是左侧一级菜单，一并并入这里 —— 它们都是
 * 「偶尔进去处理一下」的账务工具，常驻菜单只会稀释天天要点的入口。
 *
 * 取数：只有需要额外数据的标签（结账 / 回收站 / 凭证）才发请求，
 * 由 render() 在画骨架之前调 :func:`loadSettingsTabData`；本段只负责渲染。
 * ============================================================ */

/** 标签上的计数徽标。0 / 空值不显示 —— 常驻红点会变成噪音。 */
function settingsTabBadge(t) {
  if (t === 'trash') return num((DB.counts || {}).trashed);
  if (t === 'closing') {
    // 只催「已经过完、且有账没结」的月份；当月还在记，不该提示
    const c = CLOSINGS;
    const today = (c && c.today) || todayStr();
    return ((c && c.items) || []).filter(i => !i.closed && i.periodEnd < today).length;
  }
  return 0;
}

/** 设置页各标签的取数入口（缺数据的标签才会真发请求）。 */
async function loadSettingsTabData() {
  if (SET_TAB === 'trash') {
    TRASH = await API.trash({});
  } else if (SET_TAB === 'journal') {
    JRPAGE = await API.journalEntries(JR_FILTER);
    JRTRIAL = await API.trialBalance({});
  } else if (SET_TAB === 'closing') {
    CLOSINGS = await API.closings();
  } else if (SET_TAB === 'database') {
    // 每次进标签都重取：用户可能在服务运行期间手改了 config.yaml，
    // 「待生效驱动 / 需要重启」必须反映磁盘现状，不能吃缓存。
    DBINFO = await API.dbInfo();
  }
}

/** 数据库设定：拿不到就现取一份（「数据管理」标签也要用它的 driver 字段）。 */
async function ensureDbInfo() {
  if (!DBINFO) DBINFO = await API.dbInfo();
  return DBINFO;
}

function renderSettings(view) {
  view.innerHTML = `
    <div class="tabs" id="set-tabs">
      ${SETTINGS_TABS.map((x, i) => {
    const prev = SETTINGS_TABS[i - 1];
    const sep = prev && prev.grp !== x.grp ? '<span class="tabs-sep"></span>' : '';
    const badge = settingsTabBadge(x.t);
    // 标签页也是真链接：每个设置标签一个子链接（#/settings/xxx）
    return `${sep}<a href="${tabHref(x.t)}" data-set-tab="${x.t}" class="${x.t === SET_TAB ? 'active' : ''}">${x.lbl}${badge ? `<span class="badge">${badge}</span>` : ''}</a>`;
  }).join('')}
    </div>
    <div id="set-body"></div>`;
  mountSettingsTab();
}

/** 把当前标签的内容画进 #set-body。 */
function mountSettingsTab() {
  const body = $('#set-body');
  if (!body) return;
  switch (SET_TAB) {
    case 'appearance': return mountSetAppearance(body);
    case 'currency': return mountSetCurrency(body);
    case 'taxonomy': return mountSetTaxonomy(body);
    case 'data': return mountSetData(body);
    case 'database': return mountSetDatabase(body);
    case 'closing': return mountSetClosing(body);
    // 回收站 / 凭证沿用原来的渲染函数，只是容器从整页换成标签面板
    case 'trash': return renderTrash(body);
    case 'journal': return renderJournal(body);
    default: body.innerHTML = '<div class="empty">未实现的设置项</div>';
  }
}

/* ------------------------------------------------------------
 * 标签：外观
 * ------------------------------------------------------------ */
function mountSetAppearance(body) {
  const wp = DB.settings.wallpaper || { id: 'none' };
  const accent = DB.settings.accent || 'indigo';
  const presets = META.wallpaperPresets;

  body.innerHTML = `
    <div class="card" style="max-width:820px">
      <div class="card-h"><h3>外观</h3><span class="muted small">主题色 + 壁纸 + 模式</span></div>

      <div class="field">
        <label>主题色（强调色）</label>
        <div class="accent-grid" id="accent-grid">
          ${META.accentPresets.map(p => `
            <button type="button" data-act="set-accent" data-v="${p.id}" class="${p.id === accent ? 'active' : ''}" title="${p.name}">
              <span class="swatch" style="background:linear-gradient(135deg,${p.c1} 0%,${p.c2} 100%)"></span>
            </button>
          `).join('')}
        </div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>明暗模式</label>
        <div class="row" style="gap:8px">
          <button class="btn ${DB.settings.theme === 'light' ? 'primary' : ''}" data-act="set-theme" data-v="light">☀ 浅色</button>
          <button class="btn ${DB.settings.theme === 'dark' ? 'primary' : ''}" data-act="set-theme" data-v="dark">🌙 深色</button>
        </div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>背景壁纸</label>
        <div class="wp-grid" id="wp-grid">
          ${presets.map(p => `
            <button type="button" data-act="set-wallpaper" data-v="${p.id}" class="${p.id === wp.id && !wp.custom ? 'active' : ''}" title="${p.name}">
              <span class="wp-thumb" style="${p.id === 'none' ? 'background:var(--panel-3)' : (p.id === 'dots' || p.id === 'grid') ? `background-color:${p.bg};background-image:${p.css};background-size:${p.size}` : `background:${p.css}`}"></span>
              <span class="wp-name">${p.name}</span>
            </button>
          `).join('')}
          ${wp.custom ? `
            <button type="button" data-act="set-wallpaper" data-v="custom" class="active" title="自定义">
              <span class="wp-thumb" style="background:url(${wp.custom}) center/cover"></span>
              <span class="wp-name">自定义</span>
            </button>
          ` : `
            <label style="cursor:pointer;border-radius:12px;border:2px dashed var(--border-strong);display:grid;place-items:center;aspect-ratio:4/3;color:var(--muted);font-size:11px">
              <input type="file" accept="image/*" data-act="upload-wallpaper" style="display:none">
              + 上传图片
            </label>
          `}
        </div>
        <div class="row" style="margin-top:10px;gap:14px;align-items:center">
          <div class="field" style="flex:1">
            <label>卡片透明度（${num(wp.opacity ?? 0.78).toFixed(2)}）</label>
            <input type="range" min="0.4" max="0.95" step="0.01" id="wp-opacity" value="${wp.opacity ?? 0.78}">
          </div>
          <div class="field" style="flex:1">
            <label>背景模糊（${wp.blur ?? 16}px）</label>
            <input type="range" min="0" max="28" step="1" id="wp-blur" value="${wp.blur ?? 16}">
          </div>
        </div>
        ${wp.custom || wp.id !== 'none' ? `<div class="row" style="margin-top:8px;gap:8px">
          <button class="btn sm" data-act="wp-reset">恢复默认（无壁纸）</button>
          ${wp.custom ? '<button class="btn sm danger" data-act="wp-remove-custom">删除自定义图片</button>' : ''}
        </div>` : ''}
      </div>
    </div>
  `;

  const opaInp = $('#wp-opacity');
  if (opaInp) {
    opaInp.addEventListener('input', e => { DB.settings.wallpaper.opacity = num(e.target.value); applyWallpaper(); });
    opaInp.addEventListener('change', async e => {
      try { await API.updateSettings({ wallpaper: { ...DB.settings.wallpaper, opacity: num(e.target.value) } }); }
      catch (err) { handleError(err); }
    });
  }
  const blurInp = $('#wp-blur');
  if (blurInp) {
    blurInp.addEventListener('input', e => { DB.settings.wallpaper.blur = num(e.target.value); applyWallpaper(); });
    blurInp.addEventListener('change', async e => {
      try { await API.updateSettings({ wallpaper: { ...DB.settings.wallpaper, blur: num(e.target.value) } }); }
      catch (err) { handleError(err); }
    });
  }
}

/* ------------------------------------------------------------
 * 标签：币种与汇率
 * ------------------------------------------------------------ */
function mountSetCurrency(body) {
  const methods = (META && META.costMethods) || [];
  const costMethod = DB.settings.costMethod || (META && META.defaultCostMethod) || 'wavg';
  body.innerHTML = `
    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>基准币种</h3></div>
      <div class="field">
        <label>所有净资产与统计图表都将按该币种折算显示</label>
        <select class="select" id="set-base">${optFiatCurrencies(DB.settings.baseCurrency)}</select>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>持仓成本结转</h3></div>
      <div class="field">
        <label>卖出时按哪种成本价结转 —— 决定已实现损益，也决定试算平衡表里证券科目的成本口径</label>
        <select class="select" id="set-cost-method">
          ${methods.map(m => `<option value="${m.v}" ${m.v === costMethod ? 'selected' : ''}>${m.lbl}</option>`).join('')}
        </select>
      </div>
      <div class="muted small" style="margin-top:8px" id="set-cost-desc">
        ${escapeHtml((methods.find(m => m.v === costMethod) || {}).desc || '')}
      </div>
      <div class="muted small" style="margin-top:6px">改动会重建全部会计分录，历史卖出的结转成本随之重算。</div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>标的类型</h3><button class="btn sm" data-act="add-kind">+ 添加类型</button></div>
      <div class="muted small" style="margin-bottom:8px">「记一笔」买入 / 卖出时的类型下拉，以及新增标的时的可选类型，都来自这份目录。改名称或排序不会影响历史流水（流水里存的是类型代码）。</div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>代码</th><th>名称</th><th>排序</th><th>使用中标的</th><th></th></tr></thead>
        <tbody>${(DB.instrumentKinds || []).slice().sort((a, b) => (a.sort - b.sort) || String(a.code).localeCompare(String(b.code))).map(k => {
      const used = (DB.currencies || []).filter(c => c.kind === k.code).length;
      return `<tr>
          <td><strong>${escapeHtml(k.code)}</strong></td>
          <td>${escapeHtml(k.name)}</td>
          <td>${k.sort}</td>
          <td>${used || '—'}</td>
          <td><button class="iconbtn" data-act="edit-kind" data-code="${k.code}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-kind" data-code="${k.code}" ${used ? 'disabled title="还有标的在用这个类型，先改掉那些标的的类型"' : 'title="删除"'}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td>
        </tr>`;
    }).join('')}</tbody>
      </table></div>
    </div>

    <div class="card">
      <div class="card-h"><h3>标的与汇率管理</h3><button class="btn sm" data-act="add-instrument">+ 添加标的</button></div>
      <div class="muted small" style="margin-bottom:8px">货币标的的汇率相对基准币种；证券标的的「汇率」即单价（1 份 = N 元）。</div>
      <div class="table-wrap"><table class="table" id="cur-table">
        <thead><tr><th>代码</th><th>名称</th><th>符号</th><th>类型</th><th>汇率/单价 (→${DB.settings.baseCurrency})</th><th></th></tr></thead>
        <tbody>${DB.currencies.map(c => `<tr>
          <td><strong>${c.code}</strong></td>
          <td>${escapeHtml(c.name)}</td>
          <td>${c.symbol}</td>
          <td><span class="badge ${kindBadge(c.kind)}">${escapeHtml(instrumentKindLabel(c.kind))}</span></td>
          <td><input class="input num" type="number" step="0.0001" data-cur-rate="${c.code}" value="${c.rate}" ${c.code === DB.settings.baseCurrency ? 'disabled' : ''}></td>
          <td>${c.code === DB.settings.baseCurrency
      ? '<span class="badge accent">基准</span>'
      : `<button class="iconbtn" data-act="del-cur" data-code="${c.code}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>`}</td>
        </tr>`).join('')}</tbody>
      </table></div>
    </div>
  `;

  $('#set-base').addEventListener('change', async e => {
    try {
      await API.updateSettings({ baseCurrency: e.target.value });
      toast('基准币种已更新', 'success');
      await reload();
    } catch (err) { handleError(err); }
  });

  $('#set-cost-method').addEventListener('change', async e => {
    try {
      await API.updateSettings({ costMethod: e.target.value });
      const desc = $('#set-cost-desc');
      if (desc) desc.textContent = (methods.find(m => m.v === e.target.value) || {}).desc || '';
      toast('成本结转方法已更新，分录已重建', 'success');
      await reload();
    } catch (err) { handleError(err); }
  });

  $$('#cur-table [data-cur-rate]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateCurrency(e.target.dataset.curRate, { rate: num(e.target.value) || 1 }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
}

/* ------------------------------------------------------------
 * 标签：分类与标签（标签 / 交易对象 / 账户分组）
 * ------------------------------------------------------------ */
function mountSetTaxonomy(body) {
  body.innerHTML = `
    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>标签管理</h3><button class="btn sm" data-act="add-tag">+ 添加标签</button></div>
        <div class="muted small" style="margin-bottom:8px">标签用于对交易进行多维度标记，方便统计与筛选。</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>颜色</th><th>名称</th><th>使用次数</th><th></th></tr></thead>
          <tbody>${DB.tags.map(t => {
    const cnt = DB.transactions.filter(tx => (tx.tagIds || []).includes(t.id)).length;
    return `<tr><td><span style="display:inline-block;width:18px;height:18px;border-radius:5px;background:${t.color}"></span></td><td>${escapeHtml(t.name)}</td><td>${cnt}</td><td><button class="iconbtn" data-act="edit-tag" data-id="${t.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-tag" data-id="${t.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td></tr>`;
  }).join('')}</tbody>
        </table></div>
      </div>

      <div class="card">
        <div class="card-h"><h3>交易对象管理</h3><button class="btn sm" data-act="add-party">+ 添加交易对象</button></div>
        <div class="muted small" style="margin-bottom:8px">交易对象即每笔交易的对手方：商户、个人、公司等。</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>名称</th><th>类型</th><th>使用次数</th><th></th></tr></thead>
          <tbody>${DB.parties.map(p => {
    const cnt = DB.transactions.filter(tx => tx.partyId === p.id).length;
    return `<tr><td>${escapeHtml(p.name)}</td><td><span class="badge">${escapeHtml(p.kind)}</span></td><td>${cnt}</td><td><button class="iconbtn" data-act="edit-party" data-id="${p.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-party" data-id="${p.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td></tr>`;
  }).join('')}</tbody>
        </table></div>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>账户分组管理</h3><button class="btn sm" data-act="add-group">+ 添加分组</button></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>顺序</th><th>颜色</th><th>名称</th><th>账户数</th><th></th></tr></thead>
        <tbody>${DB.groups.slice().sort((a, b) => a.sort - b.sort).map(g => {
    const cnt = DB.accounts.filter(a => a.groupId === g.id && isFundingAcc(a)).length;
    return `<tr>
            <td><input class="input num" type="number" data-grp-sort="${g.id}" value="${g.sort}" style="width:60px"></td>
            <td><input type="color" value="${g.color}" data-grp-color="${g.id}" style="width:34px;height:24px;border:0;background:transparent"></td>
            <td>${escapeHtml(g.name)}</td>
            <td>${cnt}</td>
            <td><button class="iconbtn" data-act="edit-group" data-id="${g.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-group" data-id="${g.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td>
          </tr>`;
  }).join('')}</tbody>
      </table></div>
    </div>
  `;

  $$('[data-grp-sort]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateGroup(e.target.dataset.grpSort, { sort: num(e.target.value) || 1 }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
  $$('[data-grp-color]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateGroup(e.target.dataset.grpColor, { color: e.target.value }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
}

/* ------------------------------------------------------------
 * 标签：数据管理
 * ------------------------------------------------------------ */
function mountSetData(body) {
  const c = DB.counts || {};
  body.innerHTML = `
    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>备份与恢复</h3></div>
        <div class="muted small" style="margin-bottom:10px">
          导出的 JSON 是完整账本（账户 / 流水 / 币种 / 标签 / 分期 / 对账 / 结账记录），
          可在任意机器上导入还原。
        </div>
        <div class="col" style="gap:8px">
          <button class="btn" data-act="export-json">导出 JSON 备份</button>
          <label class="btn" style="cursor:pointer"><input type="file" accept=".json" data-act="import-json" style="display:none">导入 JSON 备份</label>
        </div>
        <div class="sep"></div>
        <div class="muted small" style="margin-bottom:8px">危险操作 —— 不可撤销，建议先导出备份。</div>
        <div class="col" style="gap:8px">
          <button class="btn warn" data-act="reset-demo">重置为示例数据</button>
          <button class="btn danger" data-act="clear-all">清空所有数据</button>
        </div>
      </div>

      <div class="card">
        <div class="card-h"><h3>当前数据量</h3></div>
        <div class="sheet">
          <div class="sheet-row"><span class="k">账户</span><span class="v">${c.accounts || 0} 个</span></div>
          <div class="sheet-row"><span class="k">系统科目</span><span class="v">${c.systemAccounts || 0} 个</span></div>
          <div class="sheet-row"><span class="k">流水</span><span class="v">${c.transactions || 0} 笔</span></div>
          <div class="sheet-row"><span class="k">回收站</span><span class="v">${c.trashed || 0} 笔</span></div>
          <div class="sheet-row"><span class="k">分期计划</span><span class="v">${c.installments || 0} 个</span></div>
          <div class="sheet-row"><span class="k">对账记录</span><span class="v">${c.reconciliations || 0} 条</span></div>
          <div class="sheet-row"><span class="k">已结账期间</span><span class="v">${c.closings || 0} 期</span></div>
        </div>
        <div class="sep"></div>
        <div class="muted small" id="store-info">数据存储于服务端数据库。</div>
      </div>
    </div>
  `;

  ensureDbInfo().then(info => {
    const box = $('#store-info');
    if (!box) return;
    // 待生效驱动与原库不一致时，这里也要说清楚「重启后才换」。
    // 驱动名统一走 dbLabel —— 后端给的是驱动 id（sqlite），直接显示会是小写裸标识。
    const pending = info.restartRequired
      ? ` → 已配置为 <strong>${escapeHtml(dbLabel(info.configured))}</strong>（重启后生效）` : '';
    box.innerHTML = `数据存储于服务端 · 当前数据库：<strong>${escapeHtml(dbLabel(info.driver))}</strong>${pending}`;
  }).catch(() => { });
}

/* ------------------------------------------------------------
 * 标签：数据库
 *
 * 两件事都危险，但性质不同：
 *   · 切换驱动 = 改配置文件，重启后才换库，**当前数据不会跟过去**；
 *   · 清除账本数据 = 立刻清空当前库，不可撤销。
 * 所以两个动作都走「勾选确认」弹窗，不做成一键按钮。
 * ------------------------------------------------------------ */
const DB_LABEL = { sqlite: 'SQLite', postgresql: 'PostgreSQL' };
const dbLabel = id => DB_LABEL[id] || id || '—';

/** 文件大小展示（只描述体量，不参与任何计算）。 */
function fmtBytes(n) {
  let x = num(n);
  if (!(x > 0)) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  while (x >= 1024 && i < units.length - 1) { x /= 1024; i++; }
  return `${i === 0 ? x : x.toFixed(1)} ${units[i]}`;
}

/** 驱动项里那行「它连的是哪儿」。 */
function dbTargetHTML(o) {
  const bits = [`<code>${escapeHtml(o.target || '—')}</code>`];
  if (o.id === 'sqlite') {
    bits.push(o.exists
      ? `<span class="badge">已存在 ${fmtBytes(o.sizeBytes)}</span>`
      : '<span class="badge warn">文件不存在</span>');
  } else if (o.schema) {
    bits.push(`<span class="badge">schema ${escapeHtml(o.schema)}</span>`);
  }
  return bits.join(' ');
}

function dbOptionHTML(o, canSwitch) {
  const badges = [
    `<span class="badge">${escapeHtml(o.kind)}</span>`,
    o.active ? '<span class="badge accent">使用中</span>' : '',
    (o.pending && !o.active) ? '<span class="badge warn">待重启生效</span>' : '',
    !o.installed ? '<span class="badge exp">驱动包缺失</span>' : '',
  ].filter(Boolean).join(' ');

  // 已经配成它了 → 没什么可切；缺驱动包 → 切过去下次启动就崩，也不给切
  const blocked = !canSwitch || o.pending || !o.installed;
  let switchBtn = '';
  if (blocked) {
    // 说清「为什么不能切」。注意要区分两种 pending：
    //   · 使用中的那个本来就是 pending（配置=运行），这是常态，不是「等待重启」；
    //   · 非使用中的 pending 才是「已改配置、等重启生效」。
    const why = !canSwitch ? '环境变量接管中'
      : !o.installed ? '驱动包未安装'
        : o.active ? '当前使用中' : '已配置，等待重启';
    switchBtn = `<button class="btn sm" disabled title="${why}">${why}</button>`;
  } else {
    // 运行中的那个还能点：用于「撤销尚未重启的切换」
    switchBtn = `<button class="btn sm ${o.active ? '' : 'primary'}"
        data-act="db-switch" data-driver="${o.id}">${o.active ? '切回' : '切换到'}${escapeHtml(o.label)}</button>`;
  }

  return `<div class="db-opt ${o.active ? 'on' : ''}">
    <div class="db-opt-main">
      <div class="db-opt-t"><strong>${escapeHtml(o.label)}</strong>${badges}</div>
      <div class="muted small">${escapeHtml(o.summary)}</div>
      <div class="muted small">${dbTargetHTML(o)}</div>
      ${o.note ? `<div class="muted small">${escapeHtml(o.note)}</div>` : ''}
    </div>
    <div class="db-opt-act">
      <button class="btn sm" data-act="db-test" data-driver="${o.id}">测试连接</button>
      ${switchBtn}
    </div>
  </div>`;
}

function mountSetDatabase(body) {
  const info = DBINFO;
  if (!info) { body.innerHTML = '<div class="empty">加载中…</div>'; return; }

  const opts = info.options || [];
  const activeOpt = opts.find(o => o.active) || {};
  const pool = info.pool || {};
  const canSwitch = info.configWritable !== false;

  body.innerHTML = `
    ${info.restartRequired ? `
      <div class="notice warn" style="margin-bottom:14px">
        <strong>已改配置，等待重启。</strong>
        配置文件里写的是 <strong>${escapeHtml(dbLabel(info.configured))}</strong>，
        但当前进程仍连着 <strong>${escapeHtml(dbLabel(info.running))}</strong>。
        重启后端之后才会真正换库。
      </div>` : ''}
    ${info.envLock ? `
      <div class="notice warn" style="margin-bottom:14px">
        <strong>本页暂时不能切换。</strong>${escapeHtml(info.envLockHint)}
      </div>` : ''}

    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>当前数据库</h3><span class="muted small">运行中的连接</span></div>
        <div class="sheet">
          ${sheetRow('驱动', `${escapeHtml(dbLabel(info.running))} <span class="badge accent">使用中</span>`)}
          ${sheetRow('存储位置', `<code>${escapeHtml(activeOpt.target || '—')}</code>`)}
          ${sheetRow('连接串', `<code>${escapeHtml(info.url)}</code>`)}
          ${sheetRow('配置文件', `<code>${escapeHtml(info.configPath)}</code>`)}
          ${sheetRow('连接池', `size ${num(pool.pool_size)} · overflow ${num(pool.max_overflow)} · recycle ${num(pool.pool_recycle)}s`)}
        </div>
        <div class="sep"></div>
        <div class="muted small">
          ${info.envLock
            ? `数据库选择由环境变量 <code>${escapeHtml(info.envLock)}</code> 接管，配置文件里的 driver 不生效。`
            : `切换驱动就是改写上面这个配置文件里的 <code>database.driver</code>。`}
        </div>
      </div>

      <div class="card">
        <div class="card-h"><h3>切换数据库</h3><span class="muted small">重启后生效</span></div>
        <div class="muted small" style="margin-bottom:10px">
          切换<b>只改写配置文件</b>，当前进程不会跟着换库；
          重启后连的是<b>另一个库</b>，<b>当前账本数据不会迁移过去</b>。
          原库不会被删除 —— 把驱动切回来仍能读到它。
        </div>
        <div class="col" style="gap:10px">
          ${opts.map(o => dbOptionHTML(o, canSwitch)).join('')}
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>清除账本数据</h3><span class="muted small">不可撤销</span></div>
      <div class="muted small">
        把当前数据库里的账本数据清空，回到「刚装好」的状态：账户 / 流水 / 分期 / 对账 /
        结账记录 / 交易对象全部清掉，<b>币种、分组、标签、汇率中间价也一并清</b>，
        只留下系统科目与默认目录。
        与「数据管理 → 清空所有数据」的区别：后者会保留你自定义的币种与分组。
        只清数据、不动表结构，主题与壁纸设置也不受影响，另一个数据库更是完全不受影响。
        建议先到「数据管理」导出 JSON 备份。
      </div>
      <div class="row" style="gap:8px;margin-top:12px">
        <button class="btn danger" data-act="db-purge">清除账本数据</button>
      </div>
    </div>
  `;
}

/** 切换驱动前的警告弹窗 —— 必须勾选确认才能提交。 */
function openDbSwitchDialog(option) {
  const info = DBINFO || {};
  const c = DB.counts || {};
  const activeOpt = (info.options || []).find(o => o.active) || {};

  openModal({
    title: `切换到 ${dbLabel(option.id)}？`,
    body: `
      <div class="notice warn">
        <strong>请先确认这两件事：</strong>
        <ol style="margin:8px 0 0 18px;padding:0">
          <li><b>需要重启后端才会生效。</b>本页只改写 <code>config.yaml</code>，
              当前进程仍然连着 ${escapeHtml(dbLabel(info.running))}。</li>
          <li><b>数据不会跟着迁移。</b>重启后连的是另一个库
              <code>${escapeHtml(option.target || '—')}</code>，
              你现在的 ${num(c.accounts)} 个账户、${num(c.transactions)} 笔流水不会出现在那里
              （新库首次启动会灌入示例数据）。</li>
        </ol>
      </div>
      <div class="muted small" style="margin-top:12px">
        原库不会被删除 —— 把驱动切回 ${escapeHtml(dbLabel(activeOpt.id))} 就能重新读到这份数据。
        切换前建议先到「数据管理」导出 JSON 备份。
      </div>
      <label class="row" style="gap:8px;align-items:flex-start;margin-top:14px;cursor:pointer">
        <input type="checkbox" id="db-ack" style="margin-top:2px">
        <span>我已了解：<b>需要重启</b>，且新库中<b>看不到当前数据</b>。</span>
      </label>`,
    footer: `<button class="btn" data-close>取消</button>
             <button class="btn danger" id="db-go" disabled>确认切换</button>`,
    onMount(bg) {
      const ack = bg.querySelector('#db-ack');
      const go = bg.querySelector('#db-go');
      ack.addEventListener('change', () => { go.disabled = !ack.checked; });
      go.addEventListener('click', async () => {
        closeModal();
        try {
          const r = await API.dbSwitchDriver(option.id);
          await render();
          toast(r.changed
            ? `已写入配置：${dbLabel(r.configured)}。重启后端后生效`
            : `${dbLabel(r.configured)} 已经是当前配置，无需改动`, 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/** 清除账本数据前的确认弹窗 —— 同样必须勾选。 */
function openDbPurgeDialog() {
  const info = DBINFO || {};
  const c = DB.counts || {};
  const other = (info.options || []).find(o => !o.active) || {};

  openModal({
    title: '清除账本数据',
    body: `
      <div class="notice danger">
        <strong>此操作不可撤销。</strong>
        将清空 <b>${escapeHtml(dbLabel(info.running))}</b> 库里的账本数据，并恢复到「刚装好」的状态。
      </div>
      <div class="sheet" style="margin-top:12px">
        ${sheetRow('会清掉', `账户 ${num(c.accounts)} · 流水 ${num(c.transactions)} · 分期 ${num(c.installments)} · 对账 ${num(c.reconciliations)}`)}
        ${sheetRow('连这些也清', '币种 / 分组 / 标签 / 交易对象 / 汇率中间价')}
        ${sheetRow('会保留', '系统科目、默认目录、主题与壁纸设置')}
        ${sheetRow('所在数据库', escapeHtml(dbLabel(info.running)))}
      </div>
      <div class="muted small" style="margin-top:12px">
        只清数据、不动表结构；另一个数据库${other.id ? `（${escapeHtml(dbLabel(other.id))}）` : ''}完全不受影响。
        想留一份能恢复的备份，请先到「数据管理」导出 JSON。
      </div>
      <label class="row" style="gap:8px;align-items:flex-start;margin-top:14px;cursor:pointer">
        <input type="checkbox" id="purge-ack" style="margin-top:2px">
        <span>我已了解此操作<b>不可撤销</b>，并已导出备份（或确认不需要）。</span>
      </label>`,
    footer: `<button class="btn" data-close>取消</button>
             <button class="btn danger" id="purge-go" disabled>清除账本数据</button>`,
    onMount(bg) {
      const ack = bg.querySelector('#purge-ack');
      const go = bg.querySelector('#purge-go');
      ack.addEventListener('change', () => { go.disabled = !ack.checked; });
      go.addEventListener('click', async () => {
        closeModal();
        try {
          const r = await API.dbPurge();
          // 设置页每帧都会重新取数（render → loadSettingsTabData），
          // 所以不用手工清缓存，重拉即可
          await reload();
          const removed = (r && r.removed) || {};
          toast(`已清除账本数据（${num(removed.transactions)} 笔流水、${num(removed.accounts)} 个账户）`, 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ------------------------------------------------------------
 * 标签：月末结账
 * ------------------------------------------------------------ */
/** 结账单里的一行：左标题右数值。 */
const sheetRow = (k, v, cls = '') =>
  `<div class="sheet-row"><span class="k">${k}</span><span class="v ${cls}">${v}</span></div>`;

function closingRowsHTML(c) {
  const items = (c && c.items) || [];
  if (!items.length) {
    return '<div class="empty" style="border:0;background:transparent">还没有可结账的月份</div>';
  }
  return items.map(i => {
    const net = num(i.net), fx = num(i.fxNet);
    const swept = (i.sweptPeriods || []);
    // 结转额只对「已结账」的期间有意义：未结账时 carry == flows，说了等于没说
    const carryNote = i.closed && i.sweepsEarlier && swept.length
      ? `<div class="muted small">含 ${swept.join('、')}</div>` : '';
    return `<tr>
      <td>
        <strong>${escapeHtml(i.label)}</strong>
        <div class="muted small">${i.transactionCount} 笔</div>
      </td>
      <td style="color:var(--inc)">${fmtBase(i.income)}</td>
      <td style="color:var(--exp)">${fmtBase(i.expense)}</td>
      <td>
        <strong style="color:${net > 0 ? 'var(--inc)' : net < 0 ? 'var(--exp)' : 'inherit'}">${fmtBaseSigned(net)}</strong>
        ${fx ? `<div class="fx-pnl ${fx > 0 ? 'gain' : 'loss'}">汇兑 ${fmtBaseSigned(fx)}</div>` : ''}
      </td>
      <td>
        ${fmtBase(i.closingNetWorth)}
        <div class="muted small">期初 ${fmtBase(i.openingNetWorth)}</div>
      </td>
      <td>
        ${i.closed ? '<span class="badge accent">已结账</span>' : '<span class="badge">未结账</span>'}
        ${carryNote}
      </td>
      <td class="nowrap">
        <button class="btn sm ${i.closed ? '' : 'primary'}" data-act="closing-sheet" data-period="${i.period}">
          ${i.closed ? '看结账单' : '预览并结账'}
        </button>
        ${i.closed ? `<button class="btn sm danger" data-act="closing-reopen" data-period="${i.period}">反结账</button>` : ''}
      </td>
    </tr>`;
  }).join('');
}

function mountSetClosing(body) {
  const c = CLOSINGS || { items: [], summary: {} };
  const sum = c.summary || {};
  const today = c.today || todayStr();
  const pending = ((c.items) || []).filter(i => !i.closed && i.periodEnd < today).length;
  const carried = num(sum.carriedNet);

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small" style="max-width:760px">
        <b>月末结账</b>做两件事：把该期间的流水<b>封存</b>（不能再新增 / 修改 / 删除），
        并把当期收入、费用与汇兑损益<b>结转到「结转损益」科目</b>，让损益类科目在期末归零。
        结账是可逆的 —— 随时可以反结账，结转凭证会随之撤销并重算。
      </div>
      <div class="row" style="gap:8px;flex:0 0 auto">
        <input class="input" type="month" id="cl-period" style="width:150px" title="结账其他月份（含没有流水的月份）">
        <button class="btn sm" data-act="closing-other">结账该月份…</button>
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">已结账</div><div class="v">${sum.closedCount || 0}</div><div class="sub">个期间${sum.lastClosedPeriod ? ` · 最近 ${sum.lastClosedPeriod}` : ''}</div></div>
      <div class="kpi${pending ? ' warn' : ''}"><div class="label">待结账</div><div class="v">${pending}</div><div class="sub">个已结束的月份</div></div>
      <div class="kpi"><div class="label">建议结账</div><div class="v" style="font-size:19px">${c.suggestedPeriod ? escapeHtml(c.suggestedPeriod) : '—'}</div><div class="sub">${c.suggestedPeriod ? '最后一个有账的已结束月份' : '暂无可结账月份'}</div></div>
      <div class="kpi"><div class="label">累计已结转损益</div><div class="v" style="color:${carried > 0 ? 'var(--inc)' : carried < 0 ? 'var(--exp)' : 'inherit'}">${fmtBaseSigned(carried)}</div><div class="sub">已结账期间合计</div></div>
    </div>

    <div class="card" style="padding:0">
      <div class="card-h" style="padding:16px 18px 0">
        <h3>结账计划</h3>
        <span class="muted small ml">收入 / 支出为分录口径（按交易日汇率冻结），与统计页的重估口径在外币上会有差异</span>
      </div>
      <div class="table-wrap" style="margin-top:12px">
        <table class="table">
          <thead><tr><th>期间</th><th>收入</th><th>支出</th><th>结余</th><th>期末净资产</th><th>状态</th><th></th></tr></thead>
          <tbody>${closingRowsHTML(c)}</tbody>
        </table>
      </div>
    </div>
  `;
}

/** 结账单弹窗：预览（未结账）与回看（已结账）共用一张单子。 */
async function openClosingSheet(period) {
  let pv;
  try {
    pv = await API.closingPreview({ period });
  } catch (err) { return handleError(err); }

  const openable = !pv.alreadyClosed;
  const swept = pv.sweptPeriods || [];
  const earlier = pv.earlierOpenPeriods || [];
  const net = num(pv.net), carryNet = num(pv.carryNet), fx = num(pv.fxNet);
  const delta = num(pv.netWorthDelta);

  const body = `
    <div class="sheet">
      ${sheetRow('会计期间', `${escapeHtml(pv.label)} <span class="muted small">${pv.periodStart} ~ ${pv.periodEnd}</span>`)}
      ${sheetRow('本期笔数', `${pv.transactionCount} 笔`)}
      ${sheetRow('本期收入', fmtBase(pv.income), 'inc')}
      ${sheetRow('本期支出', fmtBase(pv.expense), 'exp')}
      ${fx ? sheetRow('本期汇兑损益', fmtBaseSigned(fx)) : ''}
      ${sheetRow('本期损益', fmtBaseSigned(net), net >= 0 ? 'inc' : 'exp')}
    </div>
    <div class="sep"></div>
    <div class="sheet">
      ${sheetRow('期初净资产', fmtBase(pv.openingNetWorth))}
      ${sheetRow('期末净资产', fmtBase(pv.closingNetWorth))}
      ${sheetRow('净资产变动', fmtBaseSigned(delta), delta >= 0 ? 'inc' : 'exp')}
    </div>
    <div class="sep"></div>
    <div class="sheet">
      ${sheetRow('本次结转损益', fmtBaseSigned(carryNet), 'big ' + (carryNet >= 0 ? 'inc' : 'exp'))}
      ${swept.length ? sheetRow('顺带结转更早期间', swept.join('、')) : ''}
    </div>
    ${openable && earlier.length ? `
      <div class="badge warn" style="margin-top:12px">
        ⚠ ${earlier.join('、')} 还没结账，本次会一并结转到 ${escapeHtml(pv.label)}
      </div>` : ''}
    <div class="muted small" style="margin-top:12px">
      ${openable
      ? '结账后该期间的流水不能再新增 / 修改 / 删除；如需改动，可在结账计划里反结账。'
      : '该期间已结账。反结账会撤销这张结转凭证并解除期间封存。'}
    </div>`;

  const footer = openable
    ? `<button class="btn ghost" data-close>取消</button>
       <button class="btn primary" id="closing-confirm">确认结账 ${escapeHtml(pv.label)}</button>`
    : '<button class="btn" data-close>关闭</button>';

  openModal({
    title: `结账单 · ${pv.label}`,
    body,
    footer,
    large: true,
    onMount: root => {
      const btn = root.querySelector('#closing-confirm');
      if (!btn) return;
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const r = await API.closePeriod({ period, note: '' });
          closeModal();
          await reload();
          toast(`${r.label} 已结账，结转损益 ${fmtBaseSigned(r.carryNet)}`, 'success');
        } catch (err) {
          btn.disabled = false;
          handleError(err);
        }
      });
    },
  });
}

/* ============================================================
 * 十七、模态表单
 * ============================================================ */

/* 兑币金额/汇率的展示精度：金额 2 位、成交汇率 6 位 */
const amt2 = x => Math.round(num(x) * 100) / 100;
const rate6 = x => Math.round(num(x) * 1e6) / 1e6;
/** 金额保留两位（与后端的 round2 同一语义，用于买卖表单的金额联动）。 */
const round2 = x => Math.round(num(x) * 100) / 100;

/** 兑币的默认账户对：优先沿用给定账户，否则取第一个未归档账户，
 *  再挑一个币种不同的账户作为转入方（兑币要求两边币种不同）。 */
function pickFxPair(preferId, preferToId) {
  const live = DB.accounts.filter(a => !a.archived && isFundingAcc(a));
  const from = live.find(a => a.id === preferId) || live[0] || null;
  const differs = a => a && from && a.id !== from.id && a.currency !== from.currency;
  const to = live.find(a => a.id === preferToId && differs(a)) || live.find(differs) || null;
  return { accountId: from ? from.id : '', toAccountId: to ? to.id : '' };
}

function openTxForm(id, preset = {}) {
  const t = id ? DB.transactions.find(x => x.id === id) : null;
  const fxPair = pickFxPair(preset.accountId, preset.toAccountId);
  const data = t ? { ...t } : {
    type: preset.type || 'expense',
    // 默认账户必须是资金账户：DB.accounts[0] 现在是「资产」根科目，不能当资金腿
    accountId: preset.accountId
      || (DB.accounts.find(isFundingAcc)?.id || DB.accounts[0]?.id || ''),
    toAccountId: preset.toAccountId || '',
    amount: preset.amount ?? '', toAmount: preset.toAmount ?? '',
    currency: preset.currency || DB.settings.baseCurrency, date: preset.date || todayStr(),
    // 默认分类取该方向下第一个叶子：'other' 这个短码已被科目树叶子取代
    // 注意：这里还在对象字面量里，不能引用 data（TDZ），只能用 preset
    category: preset.category
      || firstCategory((preset.type || 'expense') === 'income' ? 'income' : 'expense'),
    partyId: preset.partyId || '',
    tagIds: preset.tagIds || [], note: preset.note || '',
  };
  const isTransfer = data.type === 'transfer';
  const isExchange = data.type === 'exchange';
  const isBuy = data.type === 'buy';
  const isSell = data.type === 'sell';
  const isTrade = isBuy || isSell;

  /* 兑币新建时自动配一对币种不同的账户；编辑时沿用流水自带的账户 */
  if (isExchange && !t) {
    data.accountId = fxPair.accountId || data.accountId;
    data.toAccountId = fxPair.toAccountId;
  }

  /* 买入/卖出：账户腿只剩**资金账户**（买入的付款方 / 卖出的收款方）。
     承载数量与成本的那条腿是「标的持仓科目」，由后端按标的代码自动维护 ——
     前端既不知道它的 id，也不需要知道（`/api/state` 里根本不下发）。 */
  if (isTrade) {
    data.accountId = preset.accountId || t?.fundAccountId || data.accountId
      || (DB.accounts.find(isFundingAcc)?.id || '');
    data.toAccountId = '';
  }

  /* 买入/卖出的**标的**：类型（股票 / 期货 / 基金 / 理财）+ 标的代码。
     类型缺省沿用编辑中那笔流水的标的类型，再退回第一个可选类型。 */
  const tradeKindVal = !isTrade ? '' : (
    preset.kind
    || (t && curByCode(t.instrument).kind)
    || (META.securityKinds || [])[0]?.v || '');
  const tradeInstrumentVal = !isTrade ? '' : (
    preset.instrument ?? (t ? (t.instrument || '') : ''));
  /* 标的名称：已注册的标的**自动带出**（并在表单里锁成只读 —— 注册表才是
     名称的真相源，改名字该去设置页改，不该在某笔流水里顺手改掉）；
     手输的新代码则是空的、需要用户填，保存时后端据此当场建那只标的。 */
  const tradeInsName = tradeInstrumentVal ? (curByCode(tradeInstrumentVal).name || '') : '';
  const tradeInsNameVal = !isTrade ? '' : (tradeInsName || preset.instrumentName || '');
  /* 名称是否是「跟着注册表走」的（决定输入框只读与否）：代码已注册 ⇒ 只读 */
  const tradeInsNameLocked = !!tradeInsName;

  /* 买入/卖出的数量和单价。
     用 `||` 而不是 `??`：切类型 / 新增标的带过来的快照里，空输入是数字 0，
     若用 `??` 会把这个 0 当成「已填」，编辑中的数量就被抹成 0 了。 */
  const tradeQtyVal = !isTrade ? '' : (preset.qty || (t && t.qty ? String(t.qty) : ''));
  const tradePriceVal = !isTrade ? '' : (preset.price || (t && t.price ? String(t.price) : ''));
  /* 费用（手续费 / 佣金）：纯前端联动字段，不落库 —— 它通过「金额」体现：
       买入金额 = 数量 × 单价 + 费用（费用资本化进持仓成本，不进收支统计）
       卖出金额 = 数量 × 单价 − 费用（费用冲减处置收入，计入已实现损益）
     编辑时从存量数据反推：费用 = |金额 − 数量 × 单价|，但**方向要按买卖各取一次** ——
     卖出那笔的 金额 < 数量×单价，直接照搬买入的减法会反推出一个负数手续费。 */
  const tradeFeeVal = !isTrade ? '' : (preset.fee || (
    t && num(t.amount) > 0 && num(t.qty) > 0 && num(t.price) > 0
      ? String(round2(
          (isSell ? -1 : 1) * (num(t.amount) - num(t.qty) * num(t.price))
        ))
      : ''
  ));
  /* 买卖的金额：编辑时 data 来自流水，但「切类型 / 新增标的」带回来的快照
     反映的是用户此刻填的内容，优先采用（0 视为未填，此时正好由联动重算）。 */
  if (isTrade && preset.amount) data.amount = preset.amount;

  /* 「成交汇率」是转出→转入的交叉汇率，纯前端联动字段，不落库。
     编辑时不能用后端的 t.rate —— 那是「转出币种→本位币」的结算汇率，语义不同，
     只能由 转入金额 / 转出金额 反推。 */
  const fxRateVal = !isExchange ? '' : (preset.fxRate ?? (
    t && num(t.amount) > 0 && num(t.toAmount) > 0
      ? String(rate6(num(t.toAmount) / num(t.amount)))
      : ''
  ));

  openModal({
    title: t ? '编辑交易' : '记一笔',
    body: `
      <div class="type-tabs" id="tx-type-tabs" style="margin-bottom:14px">
        <button data-t="expense" class="${data.type === 'expense' ? 'active exp' : ''}">支出</button>
        <button data-t="income"  class="${data.type === 'income' ? 'active inc' : ''}">收入</button>
        <button data-t="transfer" class="${data.type === 'transfer' ? 'active transfer' : ''}">转账</button>
        <button data-t="exchange" class="${data.type === 'exchange' ? 'active exchange' : ''}">兑币</button>
        <button data-t="buy" class="${data.type === 'buy' ? 'active buy' : ''}">买入</button>
        <button data-t="sell" class="${data.type === 'sell' ? 'active sell' : ''}">卖出</button>
      </div>
      ${isExchange ? `
      <div class="grid grid-2">
        <div class="field"><label>转出账户</label><select class="select" id="tx-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>转入账户</label><select class="select" id="tx-to"><option value="">— 选择转入账户 —</option>${optAccounts(data.toAccountId)}</select></div>
        <div class="field"><label>转出金额 <span class="muted small" id="tx-from-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>转入金额 <span class="muted small" id="tx-to-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-to-amount" value="${data.toAmount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>成交汇率</label><input class="input num" type="number" step="0.000001" id="tx-rate" value="${fxRateVal}" placeholder="留空则按中间价"></div>
        <div class="field"><label>日期</label><input class="input" type="date" id="tx-date" value="${data.date}"></div>
        <div class="field" style="grid-column:1/-1"><label>折算参考</label><div id="tx-fx-hint" class="muted small"></div></div>
        <div class="field" style="grid-column:1/-1"><label>交易对象</label><select class="select" id="tx-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field" style="grid-column:1/-1">
          <label>标签（可多选）</label>
          <div class="pill-row" id="tx-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="tx-note" value="${escapeHtml(data.note || '')}"></div>
      </div>` : isTrade ? `
      <div class="grid grid-2">
        <div class="field"><label>${isBuy ? '资金账户' : '资金账户'} <span class="muted small">${isBuy ? '（付款方）' : '（收款方）'}</span></label><select class="select" id="tx-acc">${optFundingAccounts(data.accountId)}</select></div>
        <div class="field"><label>类型</label><select class="select" id="tx-kind">${optSecurityKinds(tradeKindVal)}</select></div>
        <div class="field">
          <label>标的代码 <span class="muted small">可直接输入新代码</span></label>
          <div class="row" style="gap:8px">
            <input class="input" id="tx-instrument" list="tx-ins-list" style="flex:1"
                   value="${escapeHtml(tradeInstrumentVal)}" placeholder="如 600519 / SH.600519 / AAPL" autocomplete="off">
            <button class="btn" type="button" id="tx-add-instrument" title="去设置里新增标的">+ 新增</button>
          </div>
          ${insCodeDatalist(tradeKindVal, 'tx-ins-list')}
        </div>
        <div class="field">
          <label>标的名称 <span class="muted small" id="tx-ins-name-hint">${tradeInsNameLocked ? '（跟随标的，去设置里改）' : '（新标的需填写）'}</span></label>
          <input class="input" id="tx-instrument-name" value="${escapeHtml(tradeInsNameVal)}"
                 placeholder="如 贵州茅台" maxlength="32" ${tradeInsNameLocked ? 'readonly' : ''}>
        </div>
        <div class="field"><label>${isBuy ? '买入数量' : '卖出数量'} <span class="muted small" id="tx-sec-cur"></span></label><input class="input num" type="number" step="0.00000001" id="tx-qty" value="${tradeQtyVal}" placeholder="0"></div>
        <div class="field"><label>成交单价</label><input class="input num" type="number" step="0.000001" id="tx-price" value="${tradePriceVal}" placeholder="0.00"></div>
        <div class="field"><label>费用 <span class="muted small">${isBuy ? '手续费 · 计入持仓成本' : '手续费 · 冲减卖出收入'}</span></label><input class="input num" type="number" step="0.01" id="tx-fee" value="${tradeFeeVal}" placeholder="0.00"></div>
        <div class="field"><label>${isBuy ? '买入金额' : '卖出金额'} <span class="muted small">（含手续费）</span> <span class="muted small" id="tx-fund-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>日期</label><input class="input" type="date" id="tx-date" value="${data.date}"></div>
        <div class="field" style="grid-column:1/-1"><label>交易对象</label><select class="select" id="tx-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field" style="grid-column:1/-1">
          <label>标签（可多选）</label>
          <div class="pill-row" id="tx-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="tx-note" value="${escapeHtml(data.note || '')}"></div>
      </div>` : `
      <div class="grid grid-2">
        <div class="field"><label>金额</label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>日期</label><input class="input" type="date" id="tx-date" value="${data.date}"></div>
        <div class="field"><label>${isTransfer ? '转出账户' : '账户'}</label><select class="select" id="tx-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="tx-cur">${optCurrencies(data.currency)}</select></div>
        ${isTransfer ? `<div class="field" style="grid-column:1/-1"><label>转入账户</label><select class="select" id="tx-to"><option value="">— 选择转入账户 —</option>${optAccounts(data.toAccountId)}</select></div>` : ''}
        ${!isTransfer ? `<div class="field"><label>分类</label><select class="select" id="tx-cat">${optCategories(data.category, data.type === 'income' ? 'income' : 'expense')}</select></div>` : ''}
        ${!isTransfer ? `<div class="field"><label>交易对象</label><select class="select" id="tx-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>` : ''}
        <div class="field" style="grid-column:1/-1">
          <label>标签（可多选）</label>
          <div class="pill-row" id="tx-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="tx-note" value="${escapeHtml(data.note || '')}"></div>
      </div>`}
    `,
    footer: `
      <span style="flex:1"></span>
      ${t ? '<button class="btn danger" data-act="delete-current-tx">删除</button>' : ''}
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="tx-save">保存</button>
    `,
    onMount(modal) {
      let type = data.type;
      const exchangeMode = type === 'exchange';
      const tradeMode = type === 'buy' || type === 'sell';

      /** 把当前表单已填内容打包，供切换类型后重建时沿用 */
      const snapshot = nextType => ({
        type: nextType,
        accountId: $('#tx-acc').value,
        toAccountId: $('#tx-to') ? $('#tx-to').value : '',
        amount: num($('#tx-amount').value),
        toAmount: $('#tx-to-amount') ? num($('#tx-to-amount').value) : null,
        fxRate: $('#tx-rate') ? $('#tx-rate').value : null,
        qty: $('#tx-qty') ? num($('#tx-qty').value) : null,
        price: $('#tx-price') ? num($('#tx-price').value) : null,
        /* 费用是纯前端联动字段（不落库），快照必须显式带上，
           否则「新增标的」往返一趟就把用户填的手续费弄丢了 */
        fee: $('#tx-fee') ? num($('#tx-fee').value) : null,
        /* 买卖表单的标的（类型 + 代码）也要跟着走：
           在「计一笔」里来回切类型时，用户刚选好的那只票不该被清空 */
        kind: $('#tx-kind') ? $('#tx-kind').value : undefined,
        instrument: $('#tx-instrument') ? $('#tx-instrument').value : undefined,
        /* 名称尤其要带上：手输的新代码还没注册，名称此刻**只存在于这个输入框**，
           不跟着走的话「切类型」或「+ 新增」往返一趟就要用户重填一遍 */
        instrumentName: $('#tx-instrument-name') ? $('#tx-instrument-name').value : '',
        currency: $('#tx-cur') ? $('#tx-cur').value : (accById($('#tx-acc').value) || {}).currency,
        date: $('#tx-date').value || todayStr(),
        category: $('#tx-cat') ? $('#tx-cat').value : firstCategory('expense'),
        partyId: $('#tx-party') ? $('#tx-party').value : '',
        tagIds: Array.from(modal.querySelectorAll('#tx-tags .pill.active')).map(x => x.dataset.tag),
        note: $('#tx-note').value,
      });

      /* 切换收支 / 转账 / 兑币需要重建表单（字段不同），把已填内容带过去。
         ⚠️ 必须在 closeModal() 之前取快照 —— 关掉弹窗后表单 DOM 就没了。 */
      $$('#tx-type-tabs button', modal).forEach(b => b.addEventListener('click', () => {
        if (b.dataset.t === type) return;
        const keep = snapshot(b.dataset.t);
        closeModal();
        openTxForm(t ? t.id : null, keep);
      }));

      const accSel = $('#tx-acc');
      const toSel = $('#tx-to');
      const tagWrap = modal.querySelector('#tx-tags');
      if (tagWrap) tagWrap.addEventListener('click', e => {
        const p = e.target.closest('.pill'); if (!p) return;
        p.classList.toggle('active');
      });

      /* ------------------------------------------------------------
       * 兑币：转出金额 / 成交汇率 / 转入金额 三项互相关联。
       * 以「被改动的那一项」为准补出其余项，绝不反向覆盖用户正在输入的字段。
       * 汇率与折本位币一律向后端要（/api/meta/fx-preview），
       * 保证表单上显示的数字就是最终落库的数字。
       * ------------------------------------------------------------ */
      let fxState = { key: '', rates: null, pnl: null };
      let linking = false;
      let pendingLink = null;
      let pnlTimer = null;

      if (exchangeMode) {
        const amtEl = $('#tx-amount'), rateEl = $('#tx-rate'), toAmtEl = $('#tx-to-amount');
        const dateEl = $('#tx-date');

        const pairOf = () => ({ from: accById(accSel.value), to: accById(toSel.value) });
        const pairUsable = () => {
          const { from, to } = pairOf();
          return !!(from && to && from.id !== to.id && from.currency !== to.currency);
        };

        async function loadRates() {
          const { from, to } = pairOf();
          if (!from || !to) { fxState = { key: '', rates: null }; return null; }
          const on = dateEl.value || todayStr();
          const key = `${from.currency}>${to.currency}@${on}`;
          if (fxState.key === key) return fxState.rates;
          try {
            fxState.rates = await API.fxPreview({
              fromCurrency: from.currency, toCurrency: to.currency, on,
            });
          } catch (err) { fxState.rates = null; }
          fxState.key = key;
          return fxState.rates;
        }

        function paint() {
          const box = $('#tx-fx-hint');
          if (!box) return;                       /* 弹窗可能已被关闭，定时器回调要防这一手 */
          const { from, to } = pairOf();
          $('#tx-from-cur').textContent = from ? from.currency : '';
          $('#tx-to-cur').textContent = to ? to.currency : '';
          if (!from || !to) { box.textContent = '请选择转出账户与转入账户'; return; }
          if (from.currency === to.currency) {
            box.innerHTML = `<span style="color:var(--exp)">兑币要求两边币种不同，当前都是 ${escapeHtml(from.currency)}</span>`;
            return;
          }
          if (!fxState.rates) { box.textContent = ''; return; }
          const bits = [
            `1 ${fxState.rates.fromCurrency} ≈ ${num(fxState.rates.crossRate).toFixed(4)} ${fxState.rates.toCurrency}`,
          ];
          const amt = num(amtEl.value);
          if (amt > 0) bits.push(`折本位币 ${fmtBase(amt * num(fxState.rates.fromRate))}`);
          bits.push('按当日中间价折算，与落库一致');
          /* 汇兑损益要看「实际转入金额」，后端算好再贴上来 —— 正为收益、负为损失 */
          box.innerHTML = escapeHtml(bits.join(' · '))
            + (fxState.pnl ? `<div style="margin-top:4px">${fxPnlTag(fxState.pnl.fxGain, '本次')}</div>` : '');
        }

        /* 转入金额每次按键都变，这里轻量防抖：落定 260ms 后再向后端要一次损益 */
        function schedulePnl() {
          if (pnlTimer) clearTimeout(pnlTimer);
          pnlTimer = setTimeout(async () => {
            pnlTimer = null;
            const { from, to } = pairOf();
            const amt = num(amtEl.value), toAmt = num(toAmtEl.value);
            if (!pairUsable() || !(amt > 0) || !(toAmt > 0)) {
              fxState.pnl = null;
              paint();
              return;
            }
            try {
              fxState.pnl = await API.fxPreview({
                fromCurrency: from.currency, toCurrency: to.currency,
                on: dateEl.value || todayStr(),
                amount: amt, toAmount: toAmt,
              });
            } catch (err) { fxState.pnl = null; }
            paint();
          }, 260);
        }

        /** changed: accounts | amount | rate | toAmount | refresh */
        async function link(changed, { resetRate = false } = {}) {
          if (linking) { pendingLink = [changed, { resetRate }]; return; }
          linking = true;
          try {
            const rates = await loadRates();
            const amt = num(amtEl.value);
            if (changed === 'accounts' || changed === 'refresh') {
              /* 账户/日期一变，原成交汇率失效：按中间价重置（用户已填则保留） */
              if (rates && pairUsable() && (!rateEl.value || (resetRate && changed === 'accounts'))) {
                rateEl.value = rates.crossRate ? String(rate6(rates.crossRate)) : '';
              }
              if (amt > 0 && !toAmtEl.value && num(rateEl.value) > 0) {
                toAmtEl.value = String(amt2(amt * num(rateEl.value)));
              }
            } else if (changed === 'amount' || changed === 'rate') {
              const rate = num(rateEl.value);
              if (amt > 0 && rate > 0) toAmtEl.value = String(amt2(amt * rate));
            } else if (changed === 'toAmount') {
              const to = num(toAmtEl.value);
              if (amt > 0 && to > 0) rateEl.value = String(rate6(to / amt));
            }
            schedulePnl();
            paint();
          } finally {
            linking = false;
            if (pendingLink) {
              const [nextChanged, nextOpts] = pendingLink;
              pendingLink = null;
              link(nextChanged, nextOpts);
            }
          }
        }

        accSel.addEventListener('change', () => {
          const from = accById(accSel.value);
          const to = accById(toSel.value);
          /* 两边同币种时自动改选一个可用账户，减少手工纠错 */
          if (from && (!to || to.id === from.id || to.currency === from.currency)) {
            const cand = DB.accounts.find(a => !a.archived && isFundingAcc(a)
              && a.id !== from.id && a.currency !== from.currency);
            toSel.value = cand ? cand.id : '';
          }
          link('accounts', { resetRate: true });
        });
        toSel.addEventListener('change', () => link('accounts', { resetRate: true }));
        amtEl.addEventListener('input', () => link('amount'));
        rateEl.addEventListener('input', () => link('rate'));
        toAmtEl.addEventListener('input', () => link('toAmount'));
        dateEl.addEventListener('change', () => { fxState = { key: '', rates: null }; link('refresh'); });
        link('refresh');
      } else if (tradeMode) {
        /* 买入/卖出：金额 = 数量 × 单价 ± 费用，四项联动。
           金额**不再被强制**等于 数量 × 单价 —— 那个约束会让手续费无处安放，
           只能另开一笔支出，从而把手续费算进「生活支出」的统计里（G7）。

           账户腿只有**资金账户**（买入的付款方 / 卖出的收款方）。承载数量与成本的
           那条腿是后端按标的自动维护的「持仓科目」，前端拿不到它的 id 也不需要，
           所以「数量」的币种标签直接取**标的代码** —— 它才是数量的计价单位。 */
        const qtyEl = $('#tx-qty'), priceEl = $('#tx-price'), amtEl = $('#tx-amount');
        const feeEl = $('#tx-fee');
        const secCurEl = $('#tx-sec-cur'), fundCurEl = $('#tx-fund-cur');
        const kindEl = $('#tx-kind'), insEl = $('#tx-instrument');
        const insNameEl = $('#tx-instrument-name'), insHintEl = $('#tx-ins-name-hint');

        /** 名称输入框跟随「代码是否已注册」在只读 / 可填之间切换。
         *  已注册 ⇒ 名称由注册表说了算（只读），避免在流水里顺手改掉一只票的名字；
         *  未注册 ⇒ 可填，保存时后端据此当场建档（`ledger.register_instrument`）。
         *
         *  ⚠️ 查表**必须用真注册表**，不能用 `curByCode()` —— 它查不到时会返回一个
         *  `{ code, name: code }` 的兜底对象，`name` 非空 ⇒ 未注册被误判成已注册，
         *  新标的的名称框会被锁成代码本身，用户再也填不进名称。
         *  归一化同样必须与后端一致（`strip().upper()`），否则用户打了小写，
         *  前端查不到、后端查得到，两侧对「这只标的注册了没有」判断相反。 */
        function paintInstrumentName() {
          if (!insNameEl) return;
          const code = ((insEl && insEl.value) || '').trim().toUpperCase();
          const row = code ? (DB.currencies || []).find(x => x.code === code) : null;
          const registered = !!(row && row.name);
          if (registered && insNameEl.value !== row.name) insNameEl.value = row.name;
          insNameEl.readOnly = registered;
          if (insHintEl) {
            insHintEl.textContent = registered ? '（跟随标的，去设置里改）' : '（新标的需填写）';
          }
        }

        function paintTradeLabels() {
          const acc = accById(accSel.value);
          if (fundCurEl) fundCurEl.textContent = acc ? acc.currency : '';
          if (secCurEl) {
            secCurEl.textContent = ((insEl && insEl.value) || '').trim().toUpperCase();
          }
          paintInstrumentName();
        }

        /* 「类型」只决定「标的代码」的**候选项**：换类型就重建 datalist，
           否则会留下一批与类型不符的建议项（选了会被后端按类型不符拒掉）。
           已填的代码不清空 —— 用户可能正要改类型来纠正它。 */
        if (kindEl) kindEl.addEventListener('change', () => {
          const listEl = document.getElementById('tx-ins-list');
          if (listEl) listEl.innerHTML = insCodeOptions(kindEl.value);
          paintTradeLabels();
        });
        if (insEl) {
          insEl.addEventListener('input', paintTradeLabels);
          insEl.addEventListener('change', paintTradeLabels);
        }

        /* 「+ 新增标的」：弹窗只有一个挂载点，所以先快照本表单、关掉它，
           再开「新增标的」；保存成功后带着新标的代码回到本表单。
           reload() 之后 DB.currencies 才含有新标的，下拉因此能选中它。 */
        const addInsBtn = $('#tx-add-instrument');
        if (addInsBtn) addInsBtn.addEventListener('click', () => {
          const keep = snapshot(type);
          closeModal();
          openInstrumentForm({ kind: keep.kind }, code => {
            /* 类型以新标的自己的 kind 为准：用户可能在新标的表单里改了类型，
               沿用旧的会让「标的」下拉里根本列不出这只新票。 */
            const cur = DB.currencies.find(c => c.code === code);
            openTxForm(t ? t.id : null, {
              ...keep, kind: (cur && cur.kind) || keep.kind, instrument: code,
            });
          });
        });

        let tradeLinking = false;
        function tradeLink(changed) {
          if (tradeLinking) return;
          tradeLinking = true;
          try {
            const qty = num(qtyEl.value);
            const price = num(priceEl.value);
            const fee = num(feeEl && feeEl.value);
            const amt = num(amtEl.value);
            /* 费用对两条腿的方向相反：买入是付出（+），卖出是净收（−） */
            const signed = type === 'buy' ? fee : -fee;
            if (changed === 'qty' || changed === 'price' || changed === 'fee') {
              if (qty > 0 && price > 0) amtEl.value = String(round2(qty * price + signed));
            } else if (changed === 'amount') {
              if (amt > 0 && qty > 0) priceEl.value = String(rate6((amt - signed) / qty));
            }
            paintTradeLabels();
          } finally {
            tradeLinking = false;
          }
        }

        qtyEl.addEventListener('input', () => tradeLink('qty'));
        priceEl.addEventListener('input', () => tradeLink('price'));
        amtEl.addEventListener('input', () => tradeLink('amount'));
        if (feeEl) feeEl.addEventListener('input', () => tradeLink('fee'));
        accSel.addEventListener('change', paintTradeLabels);
        paintTradeLabels();
      } else {
        if (accSel) accSel.addEventListener('change', () => {
          const a = accById(accSel.value);
          if (a) $('#tx-cur').value = a.currency;
        });
        if (toSel) toSel.addEventListener('change', () => {
          const a = accById(toSel.value);
          if (a) $('#tx-cur').value = a.currency;
        });
      }

      $('#tx-save').addEventListener('click', async () => {
        const accId = $('#tx-acc').value;
        const toId = toSel ? ($('#tx-to').value || null) : null;
        const v = {
          type,
          accountId: accId,
          toAccountId: toId,
          amount: num($('#tx-amount').value),
          date: $('#tx-date').value || todayStr(),
          partyId: $('#tx-party') ? ($('#tx-party').value || null) : null,
          tagIds: tagWrap ? Array.from(tagWrap.querySelectorAll('.pill.active')).map(x => x.dataset.tag) : [],
          note: $('#tx-note').value,
        };
        if (exchangeMode) {
          /* 只提交两笔实际金额；rate 不传，结算汇率一律由后端按当日中间价解析 */
          v.toAmount = num($('#tx-to-amount').value) || null;
        } else if (tradeMode) {
          v.qty = num($('#tx-qty').value);
          v.price = num($('#tx-price').value);
          /* 标的代码是**手输**的：后端据此解析（必要时新建）那条持仓腿。
             代码统一大写，与后端 `resolve_instrument` 的归一化一致 ——
             否则「600519」与「600519 」在本地查得到、到后端却是两只不同的标的。 */
          v.instrument = ($('#tx-instrument').value || '').trim().toUpperCase();
          /* 名称 / 类型：只在**这只标的还没注册过**时被后端采用（当场建档）。
             已注册的标的一律以注册表为准 —— 那两个输入框在前端也已锁成只读。 */
          v.instrumentKind = $('#tx-kind').value;
          v.instrumentName = ($('#tx-instrument-name').value || '').trim();
        } else {
          v.currency = $('#tx-cur').value;
          v.category = $('#tx-cat') ? $('#tx-cat').value : firstCategory('expense');
        }

        if (!v.accountId) return toast('请选择账户', 'error');
        if (v.amount <= 0) return toast('请输入金额', 'error');
        if (type === 'transfer' && !v.toAccountId) return toast('请选择转入账户', 'error');
        if (type === 'transfer' && v.toAccountId === v.accountId) return toast('转入账户不能与转出账户相同', 'error');
        if (exchangeMode) {
          const from = accById(accId), to = accById(toId);
          if (!v.toAccountId) return toast('请选择转入账户', 'error');
          if (v.toAccountId === v.accountId) return toast('转入账户不能与转出账户相同', 'error');
          if (from && to && from.currency === to.currency) return toast('兑币的转出与转入账户币种必须不同', 'error');
          if (!(v.toAmount > 0)) return toast('请填写转入金额或成交汇率', 'error');
        }
        if (tradeMode) {
          if (!v.instrument) return toast('请填写标的代码', 'error');
          /* 未注册的代码要连名称一起带上，后端才能当场建档 ——
             没有名称的标的会在持仓页显示成一行代码，而且没有回头路可改。 */
          if (!DB.currencies.some(x => x.code === v.instrument) && !v.instrumentName) {
            return toast('这是新标的，请填写标的名称', 'error');
          }
          if (!v.instrumentKind) return toast('请选择标的类型', 'error');
          if (!(v.qty > 0)) return toast('请输入数量', 'error');
          if (!(v.price > 0)) return toast('请输入成交单价', 'error');
        }

        try {
          if (t) await API.updateTransaction(t.id, v);
          else await API.createTransaction(v);
          closeModal();
          await reload();
          toast(t ? '已更新' : '已保存', 'success');
        } catch (err) { handleError(err); }
      });

      const delBtn = modal.querySelector('[data-act="delete-current-tx"]');
      if (delBtn) delBtn.addEventListener('click', async () => {
        if (!confirm('确定删除该交易？')) return;
        try {
          await API.deleteTransaction(t.id);
          closeModal();
          await reload();
          toast('已删除', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/** 新增标的（货币或证券）的弹窗表单。
 *
 *  :param preset: ``{ kind }`` —— 预选类型。从「记一笔 · 买入」的「+ 新增标的」
 *      进来时带着用户已经选好的类型，省一次重复选择；不传就是列表里的第一项。
 *  :param onSaved: 保存成功后的回调（收新标的代码）。买卖表单借它在加完标的后
 *      原地回到自己身上并选中那只新票 —— 弹窗只有一个挂载点，只能这样接力。
 */
function openInstrumentForm(preset = {}, onSaved = null) {
  /* 类型下拉来自后端（现金 + `instrument_kinds` 目录），**不在前端硬编码**：
     类型是用户可以在设置页增删改的，写死一份就会「设置里新建的类型这里选不到」。
     兜底只留一个现金，保证 META 还没加载时表单也不至于空着。 */
  const kinds = (META.instrumentKinds && META.instrumentKinds.length)
    ? META.instrumentKinds
    : [{ v: 'currency', lbl: '现金' }];
  const kindVal = preset.kind && kinds.some(k => k.v === preset.kind)
    ? preset.kind
    : kinds[0].v;
  openModal({
    title: '新增标的',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>标的类型</label>
          <select class="select" id="ins-kind">
            ${kinds.map(k => `<option value="${k.v}" ${k.v === kindVal ? 'selected' : ''}>${k.lbl}</option>`).join('')}
          </select>
        </div>
        <div class="field"><label>标的代码 <span class="muted small">字母 / 数字 / . _ - :</span></label><input class="input" id="ins-code" value="${escapeHtml(preset.code || '')}" placeholder="手输，如 600519 / SH.600519 / USD"></div>
        <div class="field"><label>标的名称</label><input class="input" id="ins-name" value="${escapeHtml(preset.name || '')}" placeholder="如 贵州茅台 / 美元"></div>
        <div class="field"><label>符号</label><input class="input" id="ins-symbol" placeholder="如 $ / 茅" maxlength="4"></div>
        <div class="field"><label>汇率/单价 (→${DB.settings.baseCurrency})</label><input class="input num" type="number" step="0.0001" id="ins-rate" value="1" placeholder="1.00"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ins-save">保存</button>`,
    onMount(modal) {
      $('#ins-save').addEventListener('click', async () => {
        const v = {
          kind: $('#ins-kind').value,
          code: $('#ins-code').value.trim().toUpperCase(),
          name: $('#ins-name').value.trim(),
          symbol: $('#ins-symbol').value.trim() || $('#ins-code').value.trim(),
          rate: num($('#ins-rate').value) || 1,
        };
        if (!v.code) return toast('请填写代码', 'error');
        if (!v.name) return toast('请填写名称', 'error');
        try {
          await API.createCurrency(v);
          closeModal();
          await reload();   // 先刷新：DB.currencies 有了它，标的下拉才选得中
          toast('已添加', 'success');
          if (onSaved) onSaved(v.code);
        } catch (err) { handleError(err); }
      });
    },
  });
}

/**
 * 标的类型的新增 / 编辑弹窗（设置页「标的类型」卡片）。
 *
 * `code` 是主键，**创建后不可改** —— 流水与标的都靠它归类，改了等于改写历史
 * （后端 patch 接口也只收 name / sort）。因此编辑态把代码框禁用并说明原因。
 */
function openInstrumentKindForm(code) {
  const list = DB.instrumentKinds || [];
  const k = code ? list.find(x => x.code === code) : null;
  const maxSort = list.reduce((m, x) => Math.max(m, num(x.sort)), 0);
  const data = k ? { ...k } : { code: '', name: '', sort: maxSort + 1 };
  openModal({
    title: k ? '编辑标的类型' : '新增标的类型',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>代码${k ? '（不可改）' : ''}</label>
          <input class="input" id="ik-code" value="${escapeHtml(data.code)}" ${k ? 'disabled' : ''} placeholder="小写英文，如 bond / crypto"></div>
        <div class="field"><label>名称</label><input class="input" id="ik-name" value="${escapeHtml(data.name)}" placeholder="如 债券 / 数字货币"></div>
        <div class="field"><label>排序</label><input class="input num" type="number" id="ik-sort" value="${data.sort}"></div>
      </div>
      <div class="muted small" style="margin-top:8px">
        ${k ? '代码创建后不可修改：流水与标的都按它归类，改了等于改写历史。'
      : '代码用「英文/数字/下划线」，会作为写入流水的类型值；名称只用于显示。'}
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ik-save">保存</button>`,
    onMount() {
      $('#ik-save').addEventListener('click', async () => {
        const name = $('#ik-name').value.trim();
        const sort = num($('#ik-sort').value) || 1;
        if (!name) return toast('请填写名称', 'error');
        try {
          if (k) {
            await API.updateInstrumentKind(k.code, { name, sort });
          } else {
            const c = $('#ik-code').value.trim().toLowerCase();
            if (!c) return toast('请填写代码', 'error');
            if (!/^[a-z][a-z0-9_]{0,15}$/.test(c)) {
              return toast('代码只能是小写字母开头、含小写字母/数字/下划线，最长 16 位', 'error');
            }
            await API.createInstrumentKind({ code: c, name, sort });
          }
          closeModal();
          await refreshMeta();  // 类型目录在 META 里，不重取表单下拉还是旧的一批
          await reload();
          toast(k ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openAccountForm(id) {
  const a = id ? accById(id) : null;
  const data = a ? { ...a } : {
    name: '', type: 'debit', currency: 'CNY', groupId: DB.groups[0]?.id || '',
    initialBalance: 0, icon: '', note: '', archived: false, cycleStartDay: 1, cycleEndDay: 31,
  };

  openModal({
    title: a ? '编辑账户' : '新增账户',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>账户名</label><input class="input" id="ac-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>类型</label><select class="select" id="ac-type">${optAccountTypes(data.type)}</select></div>
        <div class="field"><label>标的（币种/证券）</label><select class="select" id="ac-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>所属分组</label><select class="select" id="ac-grp"><option value="">— 未分组 —</option>${optGroups(data.groupId)}</select></div>
        <div class="field"><label>${isLiability(data) ? '初始欠款' : '初始余额'}</label><input class="input num" type="number" step="0.01" id="ac-init" value="${data.initialBalance}"></div>
        <div class="field"><label>图标（emoji 或文字）</label><input class="input" id="ac-icon" value="${escapeHtml(data.icon || '')}" maxlength="2"></div>
        <div class="field" style="grid-column:1/-1">
          <label>账单周期</label>
          <div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
            <span class="muted small">从每月</span>
            <input class="input num" type="number" min="1" max="28" id="ac-cycle-s" value="${data.cycleStartDay}" style="width:80px">
            <span class="muted small">日到</span>
            <input class="input num" type="number" min="1" max="31" id="ac-cycle-e" value="${data.cycleEndDay}" style="width:80px">
            <span class="muted small">日（含）。结束日 &lt; 开始日 表示跨月（如信用卡 5 号 → 次月 4 号）</span>
          </div>
          <div id="ac-cycle-preview" class="muted small" style="margin-top:4px"></div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="ac-note" value="${escapeHtml(data.note || '')}"></div>
        <div class="field" style="grid-column:1/-1"><label class="row" style="gap:6px;cursor:pointer"><span class="switch"><input type="checkbox" id="ac-arch" ${data.archived ? 'checked' : ''}><span></span></span> 归档（不计入总览，但仍保留历史）</label></div>
      </div>
    `,
    footer: `
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="ac-save">保存</button>
    `,
    onMount() {
      /* 周期预览由后端推算，保证与保存后的实际口径完全一致 */
      const refreshCyclePreview = debounce(async () => {
        const s = Math.min(28, Math.max(1, num($('#ac-cycle-s').value) || 1));
        const e = Math.min(31, Math.max(1, num($('#ac-cycle-e').value) || 31));
        const box = $('#ac-cycle-preview');
        try {
          const info = await API.cyclePreview({ startDay: s, endDay: e });
          box.textContent = `当前周期：${info.label} · 今日所在周期：${info.cycle.start} → ${info.cycle.end}`;
        } catch (err) { box.textContent = ''; }
      }, 150);
      $('#ac-cycle-s').addEventListener('input', refreshCyclePreview);
      $('#ac-cycle-e').addEventListener('input', refreshCyclePreview);
      refreshCyclePreview();

      $('#ac-save').addEventListener('click', async () => {
        const v = {
          name: $('#ac-name').value.trim(),
          type: $('#ac-type').value,
          currency: $('#ac-cur').value,
          groupId: $('#ac-grp').value || null,
          initialBalance: num($('#ac-init').value),
          icon: $('#ac-icon').value.trim(),
          note: $('#ac-note').value,
          archived: $('#ac-arch').checked,
          cycleStartDay: Math.min(28, Math.max(1, num($('#ac-cycle-s').value) || 1)),
          cycleEndDay: Math.min(31, Math.max(1, num($('#ac-cycle-e').value) || 31)),
        };
        if (!v.name) return toast('请填写账户名', 'error');
        try {
          if (a) await API.updateAccount(a.id, v);
          else await API.createAccount(v);
          closeModal();
          await reload();
          toast(a ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openGroupForm(id) {
  const g = id ? groupById(id) : null;
  const data = g ? { ...g } : { name: '', color: '#4f6ef7', sort: (DB.groups.length || 0) + 1 };
  openModal({
    title: g ? '编辑分组' : '新增分组',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="gp-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>排序</label><input class="input num" type="number" id="gp-sort" value="${data.sort}"></div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>${colorRow('gp-color', data.color)}</div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="gp-save">保存</button>`,
    onMount(modal) {
      const getColor = bindColorRow(modal, 'gp-color', data.color);
      $('#gp-save').addEventListener('click', async () => {
        const v = { name: $('#gp-name').value.trim(), sort: num($('#gp-sort').value) || 1, color: getColor() };
        if (!v.name) return toast('请填写名称', 'error');
        try {
          if (g) await API.updateGroup(g.id, v);
          else await API.createGroup(v);
          closeModal();
          await reload();
          toast(g ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openTagForm(id) {
  const t = id ? tagById(id) : null;
  const data = t ? { ...t } : { name: '', color: META.tagColors[Math.floor(Math.random() * META.tagColors.length)] };
  openModal({
    title: t ? '编辑标签' : '新增标签',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="tg-name" value="${escapeHtml(data.name)}"></div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>${colorRow('tg-color', data.color)}</div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="tg-save">保存</button>`,
    onMount(modal) {
      const getColor = bindColorRow(modal, 'tg-color', data.color);
      $('#tg-save').addEventListener('click', async () => {
        const v = { name: $('#tg-name').value.trim(), color: getColor() };
        if (!v.name) return toast('请填写标签名', 'error');
        try {
          if (t) await API.updateTag(t.id, v);
          else await API.createTag(v);
          closeModal();
          await reload();
          toast(t ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openPartyForm(id) {
  const p = id ? partyById(id) : null;
  const data = p ? { ...p } : { name: '', kind: '商户', tagIds: [] };
  openModal({
    title: p ? '编辑交易对象' : '新增交易对象',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="pt-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>类型</label>
          <select class="select" id="pt-kind">
            ${['商户', '个人', '公司', '其他'].map(k => `<option value="${k}" ${k === data.kind ? 'selected' : ''}>${k}</option>`).join('')}
          </select>
        </div>
        <div class="field" style="grid-column:1/-1">
          <label>默认标签（可多选）</label>
          <div class="pill-row" id="pt-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="pt-save">保存</button>`,
    onMount(modal) {
      const wrap = modal.querySelector('#pt-tags');
      wrap.addEventListener('click', e => {
        const el = e.target.closest('.pill'); if (!el) return;
        el.classList.toggle('active');
      });
      $('#pt-save').addEventListener('click', async () => {
        const v = {
          name: $('#pt-name').value.trim(),
          kind: $('#pt-kind').value,
          tagIds: Array.from(wrap.querySelectorAll('.pill.active')).map(x => x.dataset.tag),
        };
        if (!v.name) return toast('请填写名称', 'error');
        try {
          if (p) await API.updateParty(p.id, v);
          else await API.createParty(v);
          closeModal();
          await reload();
          toast(p ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/**
 * 进入某个账户的对账页。
 * `on` 留空 = 看「本期」，由后端按账户的账单周期推算 —— 前端不算周期。
 * 账户 id 会落进子路径（#/recon/acc_xxx），因此对账页也可以被收藏 / 分享。
 */
async function openReconBoard(accountId) {
  await navTo('recon', { recon: { accountId } });
}

/** 总览的「有 N 笔对账存在差异」→ 直接跳到最近一条差异所属账户的对账页。 */
async function openFirstDiffBoard() {
  const diffs = (DB.reconciliations || [])
    .filter(r => r.status === 'diff' && r.accountId && accById(r.accountId))
    .sort((a, b) => String(b.date).localeCompare(String(a.date)));
  if (!diffs.length) { toast('当前没有存在差异的对账记录', 'info'); return; }
  await openReconBoard(diffs[0].accountId);
}

/**
 * 「完成对账」确认弹窗：一次提交做完两件事 ——
 * 落逐笔核对标记（勾选的=已核对，未勾选的=未核对）+ 记下本期的对账结论。
 *
 * 对账单余额预填系统期末余额：不抄账单就是一个平账结论，抄了系统自己算差异。
 */
function openCompleteReconDialog() {
  const b = RECON_BOARD;
  if (!b) return;
  const s = b.summary;
  const c = b.currency;
  const balLabel = b.isLiability ? '系统欠款' : '系统期末余额';
  // 提示看的是**当前勾选**（相对本次提交而言），不是已落库的核对状态
  const pending = s.count - RECON_SEL.size;
  openModal({
    title: '完成对账',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>账户</label><input class="input" value="${escapeHtml(b.accountName)}" disabled></div>
        <div class="field"><label>账单周期</label><input class="input" value="${fmtDate(b.cycle.start)} ~ ${fmtDate(b.cycle.end)}" disabled></div>
        <div class="field"><label>已勾选核对</label><input class="input" value="${RECON_SEL.size} / ${s.count} 笔" disabled></div>
        <div class="field"><label>${balLabel}</label><input class="input" value="${fmtMoney(s.closingBalance, c)}" disabled></div>
        <div class="field" style="grid-column:1/-1">
          <label>对账单余额（${c}）</label>
          <input class="input num" type="number" step="0.01" id="rc-stmt" value="${s.closingBalance}">
          <div class="muted small" style="margin-top:4px">填银行 / 平台账单上写的余额，系统自动算差异并留记录；与系统一致即为平账。</div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注（可选）</label><input class="input" id="rc-note" placeholder="例如：9 月银行账单"></div>
        ${pending
          ? `<div class="badge warn" style="grid-column:1/-1;padding:6px 10px;font-size:12px">
               ⚠ 还有 ${pending} 笔没有勾选，完成对账后它们会被记成「未核对」</div>`
          : '<div class="badge success" style="grid-column:1/-1;padding:6px 10px;font-size:12px">✓ 本期流水已全部勾选核对</div>'}
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="rc-save">完成对账</button>`,
    onMount() {
      $('#rc-save').addEventListener('click', async () => {
        const body = {
          accountId: b.accountId,
          cycleStart: b.cycle.start,
          cycleEnd: b.cycle.end,
          // 全量提交：勾选状态就是核对结果的唯一真相，后端据此把未勾选的标回未核对
          transactionIds: [...RECON_SEL],
          statementBalance: num($('#rc-stmt').value),
          note: $('#rc-note').value,
        };
        try {
          const r = await API.completeReconciliation(body);
          const rec = r.reconciliation || {};
          closeModal();
          await reload();
          toast(rec.diff === 0
            ? `对账完成：核对 ${r.reconciledCount} 笔，账面无差异`
            : `对账完成：核对 ${r.reconciledCount} 笔，差异 ${fmtSigned(rec.diff, c)}`,
            rec.diff === 0 ? 'success' : 'warn');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openInstForm(id) {
  const inst = id
    ? (INSTS || []).find(x => x.id === id) || DB.installments.find(x => x.id === id)
    : null;
  const data = inst ? { ...inst } : {
    name: '', partyId: '',
    accountId: DB.accounts.find(isFundingAcc)?.id || DB.accounts[0]?.id || '',
    totalAmount: 0, currency: 'CNY',
    periods: 12, paidPeriods: 0, startDate: todayStr(), interval: 'monthly',
    feeRate: 0, category: firstCategory('expense'), tagIds: [], note: '', status: 'active',
  };
  openModal({
    title: inst ? '编辑分期' : '新增分期付款',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field"><label>计划名称</label><input class="input" id="in-name" value="${escapeHtml(data.name)}" placeholder="如：iPhone 分期"></div>
        <div class="field"><label>交易对象</label><select class="select" id="in-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field"><label>扣款账户</label><select class="select" id="in-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="in-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>总金额</label><input class="input num" type="number" step="0.01" id="in-total" value="${data.totalAmount}"></div>
        <div class="field"><label>手续费率</label><input class="input num" type="number" step="0.0001" id="in-fee" value="${data.feeRate || 0}"></div>
        <div class="field"><label>期数</label><input class="input num" type="number" id="in-periods" value="${data.periods}"></div>
        <div class="field"><label>已还期数</label><input class="input num" type="number" id="in-paid" value="${data.paidPeriods}"></div>
        <div class="field"><label>起始日期</label><input class="input" type="date" id="in-start" value="${data.startDate}"></div>
        <div class="field"><label>周期</label><select class="select" id="in-intv">${optIntervals(data.interval)}</select></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="in-note" value="${escapeHtml(data.note || '')}"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="in-save">保存</button>`,
    onMount() {
      $('#in-acc').addEventListener('change', () => {
        const a = accById($('#in-acc').value); if (a) $('#in-cur').value = a.currency;
      });
      $('#in-save').addEventListener('click', async () => {
        const v = {
          name: $('#in-name').value.trim(),
          partyId: $('#in-party').value || null,
          accountId: $('#in-acc').value,
          currency: $('#in-cur').value,
          totalAmount: num($('#in-total').value),
          feeRate: num($('#in-fee').value),
          periods: num($('#in-periods').value),
          paidPeriods: num($('#in-paid').value),
          startDate: $('#in-start').value || todayStr(),
          interval: $('#in-intv').value,
          note: $('#in-note').value,
          status: data.status || 'active',
          category: data.category || firstCategory('expense'),
          tagIds: data.tagIds || [],
        };
        if (!v.name) return toast('请填写计划名称', 'error');
        if (!v.accountId) return toast('请选择扣款账户', 'error');
        if (v.totalAmount <= 0) return toast('请输入总金额', 'error');
        if (v.periods <= 0) return toast('请输入正确的期数', 'error');
        if (v.paidPeriods > v.periods) return toast('已还期数不能大于总期数', 'error');
        try {
          if (inst) await API.updateInstallment(inst.id, v);
          else await API.createInstallment(v);
          closeModal();
          await reload();
          toast(inst ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ============================================================
 * 十八、动作派发（全部改为调用后端接口）
 * ============================================================ */
document.addEventListener('click', async e => {
  // 导航项 / 标签页都是 <a href="#/...">：中键、⌘+点击一律交还浏览器（新标签页打开），
  // 左键才拦下来走前端路由（这样右键复制到的子链接与地址栏一致）。
  const plain = e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;

  const nav = e.target.closest('[data-nav]');
  if (nav) {
    if (!plain) return;
    e.preventDefault();
    await navTo(nav.dataset.nav);
    return;
  }

  // 设置页的标签切换：改状态后整页重来一遍，由 render() 按标签决定要不要补取数
  const tab = e.target.closest('[data-set-tab]');
  if (tab) {
    if (!plain) return;
    e.preventDefault();
    await navTo('settings', { tab: tab.dataset.setTab });
    return;
  }

  const act = e.target.closest('[data-act]');
  if (!act) return;
  const a = act.dataset.act, id = act.dataset.id;

  const guard = async fn => { try { await fn(); } catch (err) { handleError(err); } };
  const wallpaperPatch = extra => ({
    id: 'none', custom: null,
    opacity: num(DB.settings.wallpaper.opacity),
    blur: num(DB.settings.wallpaper.blur),
    ...extra,
  });

  /* ---------- 账户 ---------- */
  if (a === 'new-account') return openAccountForm();
  if (a === 'edit-account') return openAccountForm(id);
  if (a === 'del-account') {
    if (!confirm('确定删除该账户？关联交易将一并被解除关联。')) return;
    return guard(async () => { await API.deleteAccount(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'archive-account') {
    return guard(async () => {
      const r = await API.archiveAccount(id);
      await reload();
      toast(r.archived ? '已归档' : '已取消归档', 'success');
    });
  }
  if (a === 'acc-detail') {
    TX_FILTER.accountId = id;
    TX_FILTER.page = 0;
    await navTo('tx');   // 连同筛选条件一起落到 #/tx?accountId=xxx，可直接分享
    return;
  }
  if (a === 'quick-tx') return openTxForm(null, { accountId: id });
  // 跳设置页要指明标签：账户分组在「分类与标签」、汇率表在「币种与汇率」。
  // （以前只切到设置页不切标签，`#cur-table` 不在 DOM 里，滚动过去是静默无效的。）
  if (a === 'manage-groups') {
    await navTo('settings', { tab: 'taxonomy' });
    toast('在「设置」中管理账户分组', 'info');
    return;
  }
  if (a === 'manage-currencies') {
    await navTo('settings', { tab: 'currency' });
    setTimeout(() => $('#cur-table')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60);
    return;
  }

  /* ---------- 流水 ---------- */
  if (a === 'new-tx') return openTxForm();
  if (a === 'edit-tx') return openTxForm(id);
  if (a === 'del-tx') {
    if (!confirm('确定删除该交易？删除后可在「回收站」中恢复。')) return;
    return guard(async () => {
      await API.deleteTransaction(id);
      await reload();
      toast('已移入回收站', 'success');
    });
  }

  /* ---------- 流水：批量删除（软删除，进回收站） ---------- */
  if (a === 'tx-sel-clear') { TX_SEL.clear(); syncSelUi('tx'); return; }

  if (a === 'tx-batch-delete') {
    const n = TX_SEL.size;
    if (!n) return toast('请先勾选要删除的流水', 'info');
    if (!confirm(`即将删除选中的 ${n} 笔流水。\n\n它们不再计入余额与统计，可在「回收站」中恢复。\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.batchDeleteTransactions({ ids: [...TX_SEL] });
      TX_SEL.clear();
      await reload();
      toast(`已删除 ${r.deleted} 笔，可在回收站恢复`, 'success');
    });
  }

  if (a === 'tx-del-filtered') {
    // 交给后端按同一套筛选条件匹配 —— 命中的是「全部符合条件」的流水，不只是当前页
    const n = TXPAGE ? TXPAGE.total : 0;
    if (!n) return toast('当前筛选没有匹配的流水', 'info');
    const pageNote = TXPAGE.pages > 1 ? `（跨全部 ${TXPAGE.pages} 页，不只是本页）` : '';
    if (!confirm(`即将删除当前筛选条件下的全部 ${n} 笔流水${pageNote}。\n\n它们不再计入余额与统计，可在「回收站」中恢复。\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.batchDeleteTransactions({ filter: txFilterBody() });
      TX_SEL.clear();
      await reload();
      toast(`已删除 ${r.deleted} 笔，可在回收站恢复`, 'success');
    });
  }

  /* ---------- 回收站 ---------- */
  if (a === 'trash-sel-clear') { TRASH_SEL.clear(); syncSelUi('trash'); return; }

  if (a === 'trash-restore' || a === 'trash-restore-sel') {
    const ids = a === 'trash-restore' ? [id] : [...TRASH_SEL];
    if (!ids.length) return toast('请先勾选要恢复的流水', 'info');
    return guard(async () => {
      const r = await API.restoreTransactions({ ids });
      TRASH_SEL.clear();
      await reload();
      toast(`已恢复 ${r.restored} 笔`, 'success');
    });
  }

  if (a === 'trash-purge' || a === 'trash-purge-sel') {
    const ids = a === 'trash-purge' ? [id] : [...TRASH_SEL];
    if (!ids.length) return toast('请先勾选要彻底删除的流水', 'info');
    if (!confirm(`将彻底删除 ${ids.length} 笔流水，删除后无法找回。\n\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.purgeTransactions({ ids });
      TRASH_SEL.clear();
      await reload();
      toast(`已彻底删除 ${r.purged} 笔`, 'success');
    });
  }

  if (a === 'trash-clear') {
    const n = TRASH ? TRASH.total : 0;
    if (!n) return;
    if (!confirm(`将清空回收站，彻底删除全部 ${n} 笔流水，删除后无法找回。\n\n确定继续？`)) return;
    return guard(async () => {
      const r = await API.purgeTransactions({ all: true });
      TRASH_SEL.clear();
      await reload();
      toast(`回收站已清空（${r.purged} 笔）`, 'success');
    });
  }

  /* ---------- 对账（账户对账页） ----------
     入口只有账户卡片 / 总览待办 / 总览差异提示三处 —— 对账天然是「某个账户」的事。 */
  if (a === 'recon') return openReconBoard(id);
  if (a === 'recon-diff') return openFirstDiffBoard();
  // 翻期用后端回传的锚点日期，前端不自己算周期。翻期属于「同一页换参数」，
  // 走 reroute() 原地改写地址栏（#/recon/<账户>?on=...），刷新后停在同一个账单周期。
  if (a === 'recon-prev') { RECON_CTX.on = RECON_BOARD.prevOn; await reroute(); return; }
  if (a === 'recon-next') { RECON_CTX.on = RECON_BOARD.nextOn; await reroute(); return; }
  if (a === 'recon-now') { RECON_CTX.on = ''; await reroute(); return; }
  if (a === 'recon-sel-clear') { RECON_SEL.clear(); syncSelUi('recon'); return; }
  if (a === 'recon-complete') return openCompleteReconDialog();
  if (a === 'recon-adjust') {
    return guard(async () => { await API.adjustReconciliation(id); await reload(); toast('已生成对账调整流水', 'success'); });
  }
  if (a === 'del-recon') {
    if (!confirm('确定删除该对账记录？\n\n逐笔核对的勾选标记不会被清掉。')) return;
    return guard(async () => { await API.deleteReconciliation(id); await reload(); toast('已删除', 'success'); });
  }

  /* ---------- 分期 ---------- */
  if (a === 'new-inst') return openInstForm();
  if (a === 'edit-inst') return openInstForm(id);
  if (a === 'del-inst') {
    if (!confirm('确定删除该分期付款计划？已记的流水不会被自动删除。')) return;
    return guard(async () => { await API.deleteInstallment(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'inst-pay') {
    const period = num(act.dataset.period);
    return guard(async () => {
      await API.payInstallment(id, period);
      await reload();
      toast(`第 ${period} 期已记账`, 'success');
    });
  }
  if (a === 'inst-settle') {
    const inst = (INSTS || []).find(x => x.id === id);
    const msg = inst && inst.summary
      ? `确认提前结清？剩余 ${inst.periods - inst.paidPeriods} 期共 ${fmtMoney(inst.summary.remainSum, inst.currency)}。`
      : '确认提前结清该分期？';
    if (!confirm(msg)) return;
    return guard(async () => { await API.settleInstallment(id); await reload(); toast('已结清', 'success'); });
  }
  if (a === 'inst-toggle') {
    return guard(async () => { await API.toggleInstallment(id); await reload(); toast('已更新', 'success'); });
  }

  /* ---------- 分组 / 标签 / 对象 / 币种 ---------- */
  if (a === 'add-group') return openGroupForm();
  if (a === 'edit-group') return openGroupForm(id);
  if (a === 'del-group') {
    if (!confirm('确定删除该分组？组内账户将变为未分组。')) return;
    return guard(async () => { await API.deleteGroup(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-tag') return openTagForm();
  if (a === 'edit-tag') return openTagForm(id);
  if (a === 'del-tag') {
    if (!confirm('确定删除该标签？')) return;
    return guard(async () => { await API.deleteTag(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-party') return openPartyForm();
  if (a === 'edit-party') return openPartyForm(id);
  if (a === 'del-party') {
    if (!confirm('确定删除该交易对象？')) return;
    return guard(async () => { await API.deleteParty(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-instrument') return openInstrumentForm();
  if (a === 'del-cur') {
    const code = act.dataset.code;
    if (!confirm(`删除币种 ${code}？`)) return;
    return guard(async () => { await API.deleteCurrency(code); await reload(); toast('已删除', 'success'); });
  }
  /* 标的类型是**用户可增删改**的目录：改完必须 refreshMeta()，
     否则记一笔表单的类型下拉与流水徽标的中文名还停留在旧目录。 */
  if (a === 'add-kind') return openInstrumentKindForm();
  if (a === 'edit-kind') return openInstrumentKindForm(act.dataset.code);
  if (a === 'del-kind') {
    const code = act.dataset.code;
    if (!confirm(`删除标的类型「${code}」？\n\n如果还有标的在用这个类型，后端会拒绝删除。`)) return;
    return guard(async () => {
      await API.deleteInstrumentKind(code);
      await refreshMeta();
      await reload();
      toast('已删除', 'success');
    });
  }

  /* ---------- 月末结账 ---------- */
  if (a === 'goto-closing') { await navTo('settings', { tab: 'closing' }); return; }
  if (a === 'closing-sheet') return openClosingSheet(act.dataset.period);
  if (a === 'closing-other') {
    const v = ($('#cl-period')?.value || '').trim();
    if (!v) return toast('请先选择要结账的月份', 'info');
    return openClosingSheet(v);
  }
  if (a === 'closing-reopen') {
    const period = act.dataset.period;
    if (!confirm(`确定反结账 ${period}？\n\n将撤销该期间的结转凭证并解除封存，之后该期间的流水可以再修改。`)) return;
    return guard(async () => {
      await API.reopenPeriod(period);
      await reload();
      toast(`${period} 已反结账`, 'success');
    });
  }

  /* ---------- 数据管理 ---------- */
  if (a === 'export-json') {
    return guard(async () => {
      const data = await API.exportState();
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = `ledger-backup-${todayStr()}.json`;
      link.click();
      URL.revokeObjectURL(link.href);
      toast('已导出', 'success');
    });
  }
  if (a === 'reset-demo') {
    if (!confirm('将清空当前数据并恢复为示例数据，确定？')) return;
    return guard(async () => { await API.resetDemo(); await reload(); toast('已恢复示例数据', 'success'); });
  }
  if (a === 'clear-all') {
    if (!confirm('将清空所有数据（账户/流水/分期/对账/标签等），仅保留币种表与分组。确定？')) return;
    if (!confirm('再次确认：此操作不可撤销！')) return;
    return guard(async () => { await API.clearAll(); await reload(); toast('已清空', 'success'); });
  }

  /* ---------- 数据库设定 ---------- */
  if (a === 'db-switch') {
    // 目标驱动的展示信息从最近一次快照里取 —— 弹窗要把「连的是哪个库」写清楚
    const opt = ((DBINFO && DBINFO.options) || []).find(o => o.id === act.dataset.driver);
    if (!opt) return handleError(new Error('没有该驱动（请刷新页面重试）'));
    return openDbSwitchDialog(opt);
  }
  if (a === 'db-test') {
    const driver = act.dataset.driver;
    act.disabled = true;
    const label = act.textContent;
    act.textContent = '测试中…';
    return guard(async () => {
      try {
        const r = await API.dbTest(driver);
        if (r.ok) {
          toast(r.message || `${dbLabel(driver)} 连接正常`, 'success');
        } else {
          toast(`${dbLabel(driver)} 连接失败：${r.error || '未知原因'}`, 'error');
        }
      } finally {
        act.disabled = false;
        act.textContent = label;
      }
    });
  }
  if (a === 'db-purge') {
    return openDbPurgeDialog();
  }

  /* ---------- 外观 ---------- */
  if (a === 'set-theme') {
    return guard(async () => {
      const r = await API.updateSettings({ theme: act.dataset.v });
      DB.settings.theme = r.theme;
      applyTheme();
      await reload();
      toast('主题已切换', 'success');
    });
  }
  if (a === 'set-accent') {
    return guard(async () => {
      const r = await API.updateSettings({ accent: act.dataset.v });
      DB.settings.accent = r.accent;
      applyAccent();
      await reload();
      toast('主题色已更新', 'success');
    });
  }
  if (a === 'set-wallpaper') {
    if (act.dataset.v === 'custom') return;
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch({ id: act.dataset.v }) });
      await reload();
    });
  }
  if (a === 'wp-reset') {
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch() });
      await reload();
      toast('已恢复默认背景', 'success');
    });
  }
  if (a === 'wp-remove-custom') {
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch() });
      await reload();
      toast('已删除自定义壁纸', 'success');
    });
  }
});

/* ============================================================
 * 十九、勾选框（全选本页 / 单行勾选）
 * ------------------------------------------------------------
 * 单独一个 change 委托，不与 click 派发混在一起：勾选是「状态」而非「动作」，
 * 只更新内存里的 Set 与相关 UI，不发任何请求。
 * ============================================================ */
document.addEventListener('change', e => {
  const box = e.target;
  if (!(box instanceof HTMLInputElement) || box.type !== 'checkbox') return;

  const scope = box.dataset.selAll || box.dataset.selRow;
  if (!scope) return;
  const sel = selSet(scope);

  if (box.dataset.selAll) {
    sel.clear();
    if (box.checked) (PAGE_IDS[scope] || []).forEach(x => sel.add(x));
  } else if (box.checked) {
    sel.add(box.dataset.id);
  } else {
    sel.delete(box.dataset.id);
  }
  syncSelUi(scope);
});

/* ============================================================
 * 二十、顶栏与文件导入
 * ============================================================ */
document.addEventListener('DOMContentLoaded', () => {
  $('#base-cur').addEventListener('change', async e => {
    try {
      await API.updateSettings({ baseCurrency: e.target.value });
      await reload();
    } catch (err) { handleError(err); }
  });

  $('#btn-theme').addEventListener('click', async () => {
    const next = DB.settings.theme === 'dark' ? 'light' : 'dark';
    try {
      await API.updateSettings({ theme: next });
      DB.settings.theme = next;
      applyTheme();
      await reload();
    } catch (err) { handleError(err); }
  });

  $('#btn-quick-add').addEventListener('click', () => openTxForm());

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
 * 二十、主题 / 壁纸应用（纯 DOM 操作）
 * ============================================================ */
function applyTheme() {
  document.documentElement.setAttribute('data-theme', DB.settings.theme || 'light');
  // 玻璃基色（--glass-rgb）与蒙版强度都随主题变化，切主题后必须重算
  applyWallpaper();
}
function applyAccent() {
  const id = DB.settings.accent || 'indigo';
  document.documentElement.setAttribute('data-accent', id);
  const m = document.querySelector('meta[name="theme-color"]');
  if (m) {
    const p = META.accentPresets.find(x => x.id === id) || META.accentPresets[0];
    m.setAttribute('content', p.c1);
  }
}
/* 壁纸明暗采样缓存：dataUrl -> 'dark' | 'light'
   pending 用于防止拖动透明度滑块时对同一张图重复采样 */
const WP_TONE = { key: '', tone: '', pending: '' };

/** 用 canvas 采样自定义壁纸的平均亮度，判定明暗基调；失败返回 null（交给主题兜底）。 */
function sampleWallpaperTone(dataUrl, cb) {
  const img = new Image();
  img.onload = () => {
    try {
      const S = 32;
      const cv = document.createElement('canvas');
      cv.width = cv.height = S;
      const ctx = cv.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(img, 0, 0, S, S);
      const px = ctx.getImageData(0, 0, S, S).data;
      let sum = 0, n = 0;
      for (let i = 0; i < px.length; i += 4) {
        if (px[i + 3] < 8) continue;              // 跳过全透明像素
        sum += 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
        n++;
      }
      cb(n ? (sum / n / 255 < 0.52 ? 'dark' : 'light') : null);
    } catch (e) {
      cb(null);                                  // 画布被污染等异常，交回主题兜底
    }
  };
  img.onerror = () => cb(null);
  img.src = dataUrl;
}

/**
 * 计算壁纸压色蒙版。
 * 蒙版基色永远跟主题走（把壁纸往主题方向拉），强度取决于壁纸与主题是否同调：
 * 同调时只加很轻的一层保留壁纸质感，冲突时加强以拉回文字对比度。
 */
function applyScrim(tone) {
  const root = document.documentElement;
  const themeDark = (DB.settings.theme || 'light') === 'dark';
  const mismatch = tone !== (themeDark ? 'dark' : 'light');
  root.style.setProperty('--scrim', themeDark ? '0,0,0' : '255,255,255');
  root.style.setProperty('--scrim-a', mismatch ? '0.34' : '0.12');
}

function applyWallpaper() {
  const wp = DB.settings.wallpaper || { id: 'none' };
  let css = 'none';
  let size = 'cover';
  const preset = META.wallpaperPresets.find(x => x.id === wp.id);
  if (wp.custom) {
    css = `url(${wp.custom})`;
  } else if (preset && preset.css) {
    css = preset.css;
    size = preset.size || 'cover';
  }
  const isNone = !wp.custom && (!wp.id || wp.id === 'none');
  document.body.setAttribute('data-wallpaper', isNone ? 'none' : (wp.id || 'custom'));

  const root = document.documentElement;
  if (isNone) {
    root.style.setProperty('--bg-image', 'none');
    root.style.setProperty('--bg-size', 'cover');
    // 引用主题变量而非写死颜色，切换明暗模式时自动跟随
    root.style.setProperty('--glass-bg', 'var(--panel)');
    root.style.setProperty('--glass-blur', '0px');
    root.style.setProperty('--scrim-a', '0');
    return;
  }

  const opacity = Math.max(0.4, Math.min(0.95, num(wp.opacity) || 0.78));
  const blur = Math.max(0, Math.min(28, num(wp.blur) || 16));
  // 壁纸与尺寸都通过变量交给 body 的多重背景（蒙版层 + 壁纸层）使用
  root.style.setProperty('--bg-image', css);
  root.style.setProperty('--bg-size', size);
  // 玻璃基色跟主题走（--glass-rgb），不能写死白色：
  // 深色主题下白玻璃 + 近白色文字 = 整页不可读，菜单栏和顶栏首当其冲。
  root.style.setProperty('--glass-bg', `rgba(var(--glass-rgb),${opacity})`);
  root.style.setProperty('--glass-blur', blur + 'px');

  // 壁纸基调：预设自带标注；自定义图用采样结果，未命中缓存先按主题兜底、采完再校正
  let tone;
  if (wp.custom) {
    tone = WP_TONE.key === wp.custom ? WP_TONE.tone : null;
  } else {
    tone = (preset && preset.tone) || 'auto';
  }
  if (!tone || tone === 'auto') tone = (DB.settings.theme || 'light') === 'dark' ? 'dark' : 'light';
  applyScrim(tone);

  if (wp.custom && WP_TONE.key !== wp.custom && WP_TONE.pending !== wp.custom) {
    const current = wp.custom;
    WP_TONE.pending = current;
    sampleWallpaperTone(current, t => {
      if (WP_TONE.pending === current) WP_TONE.pending = '';
      if (!t) return;
      WP_TONE.key = current;
      WP_TONE.tone = t;
      // 采样是异步的：期间用户可能已换图，只在仍是同一张图时重算蒙版
      const now = DB.settings.wallpaper || {};
      if (now.custom === current) applyScrim(t);
    });
  }
}

/* ============================================================
 * 二十一、启动
 * ============================================================ */
async function init() {
  const footApi = $('#foot-api');
  try {
    [META] = await Promise.all([API.meta()]);
    const info = await API.dbInfo().catch(() => null);

    await loadState();
    if (footApi) footApi.textContent = `API · ${info ? info.driver : '已连接'}`;
    $('#foot-store').textContent = `服务端 ${info ? info.driver : ''}`.trim();

    // 地址栏是真相源：先按 hash 建状态，再把空 / 非法 / 简写地址规范化
    // （#/settings → #/settings/appearance，空地址 → #/dashboard），然后才挂监听。
    ROUTE_HASH = applyRoute(location.hash);
    if (location.hash !== ROUTE_HASH) setUrl(ROUTE_HASH, false);
    window.addEventListener('popstate', onRouteEvent);
    window.addEventListener('hashchange', onRouteEvent);

    renderShell();
    await render();
  } catch (err) {
    $('#view').innerHTML = `
      <div class="empty">
        <div style="font-size:15px;margin-bottom:8px"><strong>无法连接后端服务</strong></div>
        <div class="muted small">请先启动后端：<code>python backend/run.py</code></div>
        <div class="muted small" style="margin-top:8px">${escapeHtml(err.message || String(err))}</div>
      </div>`;
    handleError(err);
  }
}

init();

