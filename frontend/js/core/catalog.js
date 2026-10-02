/* ============================================================
 * 视图目录：一级菜单与设置标签的声明（纯数据，无依赖）。
 *
 * 放在 core 是为了让 router 与 registry 都能查它，而不用彼此依赖。
 * ============================================================ */

export const VIEWS = [
  { v: 'dashboard', lbl: '总览', svg: '<path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/>' },
  { v: 'accounts', lbl: '账户', svg: '<path d="M20 4H4c-1.11 0-2 .89-2 2v12c0 1.1.89 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.11-.9-2-2-2zm0 14H4v-6h16v6zm0-10H4V6h16v2z"/>' },
  /* 投资：**取代**原来的「持仓」页。差别不只是改名 —— 它按「设置里选中的分组」
     圈定一个范围，只有范围内的账户与经由它们买入的标的才进来，并在这一个页面里
     同时给出 现金 / 投资分析 / 收益率 / 已实现 / 待实现 五个视角。
     ⚠️ 这是一个**可关停模块**：`meta.modules.investment` 为假时菜单不渲染、
     路由由 `guard` 退回总览、设置标签也不出现（四道闸，缺一就是半关停）。 */
  { v: 'investment', lbl: '投资', module: 'investment', svg: '<path d="M3 3h8v8H3V3zm10 0h8v5h-8V3zM3 13h8v8H3v-8zm10-3h8v11h-8V10z"/>' },
  { v: 'tx', lbl: '流水', svg: '<path d="M3 6h18v2H3zm0 5h18v2H3zm0 5h18v2H3z"/>' },
  { v: 'fx', lbl: '汇兑', svg: '<path d="M6.99 11L3 15l3.99 4v-3H14v-2H6.99v-3zM21 9l-3.99-4v3H10v2h7.01v3L21 9z"/>' },
  /* 「对账」不再是左侧一级菜单：对账天然属于**某一个账户**（账单周期、期初期末、
     逐笔核对都挂在账户上），常驻菜单只会让人先在空页上选账户。入口改到账户卡片上。
     这里保留这一项但标记 `hidden`，是为了让 renderShell 的页面标题 / 面包屑照旧工作。 */
  { v: 'recon', lbl: '对账', hidden: true, svg: '<path d="M19 3H5c-1.11 0-2 .89-2 2v14c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.11-.9-2-2-2zm-9 14l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/>' },
  /* 「账户详情」同理不进菜单：它天然属于**某一个账户**（余额构成、本期账单、
     最近流水都挂在账户上），入口是账户卡片本身（整卡可点）。同样标 `hidden`，
     只是为了让它参与页面标题 / 面包屑的查表。 */
  { v: 'account', lbl: '账户详情', hidden: true, svg: '<path d="M20 4H4c-1.11 0-2 .89-2 2v12c0 1.1.89 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.11-.9-2-2-2zm0 14H4v-6h16v6zm0-10H4V6h16v2z"/>' },
  { v: 'installments', lbl: '分期', module: 'installment', svg: '<path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/>' },
  { v: 'depreciations', lbl: '折旧', module: 'depreciation', svg: '<path d="M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zM20.71 7.04c.39-.39.39-1.02 0-1.41l-2.34-2.34a.9959.9959 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z"/>' },
  { v: 'recurring', lbl: '定期交易', module: 'recurring', svg: '<path d="M19 3h-1V1h-2v2H8V1H6v2H5c-1.11 0-1.99.9-1.99 2L3 19c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm0 16H5V8h14v11zM7 10h5v5H7z"/>' },
  /* AI 动态分析面板：可关停模块。支持多面板，每个面板在 registry.js 中动态生成导航项。
     此条目标记 hidden，实际菜单项由 registry.js 根据 DB.settings.aiPanelPanels 动态生成。 */
  { v: 'ai_panel', lbl: 'AI 分析', module: 'ai_panel', hidden: true, svg: '<path d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"/>' },
  { v: 'stats', lbl: '统计', svg: '<path d="M3.5 18.49l6-6.01 4 4L22 6.92l-1.41-1.41-7.09 7.97-4-4L2 16.99z"/>' },
  /* 「设置」**不在主菜单里滚动**：它是「配置」而不是「去哪儿看账」，
     常驻在菜单中间只会让天天要点的入口离鼠标更远。
     标 `bottom: true` ⇒ registry.js 把它渲染进侧栏底部的独立一组（分隔线之上是日常视图）。
     这一项**不进拖动排序**：底部只有它一个，排序没有意义；从 `navOrder` 里忽略它，
     也免得以后往底部再加一项时，和主菜单的顺序互相污染。 */
  { v: 'settings', lbl: '设置', bottom: true, svg: '<path d="M19.43 12.98c.04-.32.07-.65.07-.98 0-.33-.03-.66-.07-.98l2.11-1.65c.19-.15.24-.42.12-.64l-2-3.46c-.12-.22-.39-.3-.61-.22l-2.49 1c-.52-.4-1.08-.73-1.69-.98l-.38-2.65C14.46 2.18 14.25 2 14 2h-4c-.25 0-.46.18-.49.42l-.38 2.65c-.61.25-1.17.59-1.69.98l-2.49-1c-.23-.09-.49 0-.61.22l-2 3.46c-.13.22-.07.49.12.64l2.11 1.65c-.04.32-.07.65-.07.98 0 .33.03.66.07.98l-2.11 1.65c-.19.15-.24.42-.12.64l2 3.46c.12.22.39.3.61.22l2.49-1c.52.4 1.08.73 1.69.98l.38 2.65c.03.24.24.42.49.42h4c.25 0 .46-.18.49-.42l.38-2.65c.61-.25 1.17-.59 1.69-.98l2.49 1c.23.09.49 0 .61-.22l2-3.46c.12-.22.07-.49-.12-.64l-2.11-1.65zM12 15.5c-1.93 0-3.5-1.57-3.5-3.5s1.57-3.5 3.5-3.5 3.5 1.57 3.5 3.5-1.57 3.5-3.5 3.5z"/>' },
];

/**
 * 设置页的标签页。
 *
 * 「回收站」「凭证」原本是左侧一级菜单，但它们都属于「偶尔进去看一眼 / 处理一下」
 * 的账务工具，常驻菜单只会稀释导航；移进设置后左侧只剩下天天要点的入口。
 * `badge` 由 :func:`settingsTabBadge` 动态给出（如回收站待处理笔数）。
 *
 * 两个曾各自占一个标签的页面被合并 / 新增：
 *   · **`storage`（存储与数据）** 合并了原来的「数据管理」与「数据库」。两者是
 *     同一个问题的两半 —— 账本**内容**（备份 / 导入 / 清空）与这些内容的
 *     **存放位置**（SQLite 文件还是 PostgreSQL）。分开时，
 *     「清空所有数据」与「清除账本数据」这两个只差两个字、后果却不一样的按钮
 *     隔着一整次点击，而它们的说明本来就在互相引用。老地址
 *     `#/settings/data` 与 `#/settings/database` 由 `TAB_ALIASES` 归一过来。
 *   · **`modules`（模块管理）** 是新的：启用 / 停用整个功能模块（如投资）。
 *     它自己**不可被关停** —— 否则关掉投资之后连开关都进不去了。
 */

export const SETTINGS_TABS = [
  { t: 'profile', lbl: '用户资料', grp: 'config' },
  { t: 'users', lbl: '用户管理', grp: 'config', adminOnly: true },
  { t: 'appearance', lbl: '外观', grp: 'config' },
  { t: 'currency', lbl: '币种与汇率', grp: 'config' },
  { t: 'taxonomy', lbl: '分类与标签', grp: 'config' },
  { t: 'storage', lbl: '存储与数据', grp: 'config' },
  { t: 'modules', lbl: '模块管理', grp: 'config' },
  { t: 'closing', lbl: '月末结账', grp: 'ledger' },
  { t: 'trash', lbl: '回收站', grp: 'ledger' },
  { t: 'journal', lbl: '凭证', grp: 'ledger' },
];

export const settingsTabLabel = t => (SETTINGS_TABS.find(x => x.t === t) || {}).lbl || '';

/**
 * 合并 / 改名后留下的老设置标签别名 —— **收藏夹与聊天记录里的旧链接全靠它**。
 *
 * 少了这层映射，用户点开 `#/settings/database` 会落到「外观」（`SETTINGS_TABS`
 * 里找不到 `database` ⇒ 回退第一个标签），表现为「收藏突然跳到了别的页面」，
 * 而代码里没有任何报错。与 `VIEW_ALIASES` 是同一套做法。
 */
export const TAB_ALIASES = { data: 'storage', database: 'storage', investment: 'modules', ai_panel: 'modules' };

/** 把可能是旧名字的设置标签归一成现在的名字（不是别名就原样返回，空串表示「都不是」）。 */
export const canonicalTab = t =>
  (SETTINGS_TABS.some(x => x.t === t) ? t : (TAB_ALIASES[t] || ''));

/* ------------------------------------------------------------
 * 投资模块的 6 个子标签
 * ------------------------------------------------------------
 * 子标签走**子路径**（#/investment/returns），与设置标签同一套做法：
 * 可收藏、可分享、刷新可复现（编解码写在 router.js 的 VIEW_ROUTES 里）。
 *
 * 顺序即界面顺序，也是「默认标签」= 第一项（持仓数据）。
 * ------------------------------------------------------------ */
export const INVESTMENT_TABS = [
  { t: 'positions', lbl: '持仓数据' },
  { t: 'cash', lbl: '现金' },
  { t: 'analysis', lbl: '投资分析' },
  { t: 'returns', lbl: '收益率统计' },
  /* 「年度分析」紧跟在收益率统计后面：读的是**同一份**逐年数据（后端共用
     `_window_rows`），只是把它摊成「当年 / 累计」并做跨年对比。 */
  { t: 'annual', lbl: '年度分析' },
  { t: 'realized', lbl: '已实现损益' },
  /* 「待实现损益」= 还拿在手上、没卖掉的那部分浮动盈亏。措辞与「已实现」并列，
     界面上仍会补一个「浮动」的副标注 —— 只写「待实现」用户会以为是「还没到账的钱」。 */
  { t: 'unrealized', lbl: '待实现损益（浮动）' },
];

export const INVESTMENT_TAB_KEYS = INVESTMENT_TABS.map(x => x.t);

export const investTabLabel = t => (INVESTMENT_TABS.find(x => x.t === t) || {}).lbl || '';

/* ------------------------------------------------------------
 * 5.1 视图路由：每个视图一个「子链接」
 * ------------------------------------------------------------
 * 单页应用默认只有一个 URL —— 刷新必然回到初始视图，链接也没法分享。
 * 这里把「当前视图 + 视图内状态」编码进 location.hash：
 *
 *   #/dashboard                        总览
 *   #/accounts                         账户（只列资金账户）
 *   #/investment/returns               投资（子标签走子路径；#/positions 是它的老地址，自动跳过来）
 *   #/tx?accountId=acc_xxx&page=2      流水（筛选条件跟着链接走）
 *   #/fx?period=year                   汇兑（周期段落）
 *   #/installments                     分期
 *   #/stats?period=3m                  统计
 *   #/recon/acc_xxx?on=2026-08-01      对账（对账天然属于某账户 → 账户 id 走子路径）
 *   #/account/acc_xxx                  账户详情（整卡可点进入，同样把账户 id 走子路径）
 *   #/settings/storage                 设置（标签走子路径；#/settings/data 与
 *                                      #/settings/database 是它的老地址）
 *
 * 导航用 history.pushState 而不是直接改 location.hash：pushState 不派发
 * hashchange，程序内跳转不会「自己触发自己」再渲染一遍；只有用户前进 / 后退 /
 * 手改地址栏时才由 popstate / hashchange 统一走 :func:`onRouteEvent`。
 *
 * 视图内的软状态（筛选、翻页、周期）用 replaceState 原地改写 URL：链接始终
 * 可复制、可收藏、刷新可复现，但不会把浏览历史塞满。
 * ------------------------------------------------------------ */

/** 白名单取值：手改地址栏塞了非法值就退回默认值。 */

export const pickOne = (v, allowed, dflt) => (allowed.includes(v) ? v : dflt);

/** 周期段落的可选值（统计 / 汇兑 / 凭证三处的按钮组用的是同一套）。 */

export const PERIODS = ['month', '3m', 'year', 'all'];

export const isView = v => VIEWS.some(x => x.v === v);

/** 判断是否为 AI 面板动态视图（格式：ai_panel_{panelId}） */
export const isPanelView = v => typeof v === 'string' && v.startsWith('ai_panel_') && v !== 'ai_panel';

/**
 * 改名后留下的老路由别名 —— **收藏夹 / 聊天记录里的旧链接全靠它**。
 *
 * 少了这层映射，用户点开旧链接会掉到总览（`isView('positions')` 为假 ⇒ 默认视图），
 * 表现为「收藏突然失效」，而代码里没有任何报错。
 */
export const VIEW_ALIASES = { positions: 'investment' };

/** 把可能是旧名字的视图名归一成现在的名字（不是别名就原样返回，空串表示「都不是」）。 */
export const canonicalView = v => {
  if (isView(v)) return v;
  if (isPanelView(v)) return v;
  return VIEW_ALIASES[v] || '';
};

/** 视图 / 设置标签若标注了 `module`，则只有该模块开启时才渲染。
 *  判据函数放在 store.js（`moduleEnabled`）—— 本文件保持「纯数据、无依赖」。 */
export const moduleOf = item => item.module || '';

/* ------------------------------------------------------------
 * AI 面板预设图标
 * ------------------------------------------------------------
 * 每个面板可选用一个图标，在设置页的图标选择器中展示。
 * svg 是 SVG path 字符串，与 VIEWS 条目的 svg 格式一致。
 * ------------------------------------------------------------ */
export const PANEL_ICONS = {
  layers: { label: '图层', svg: '<path d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"/>' },
  chart: { label: '图表', svg: '<path d="M3.5 18.49l6-6.01 4 4L22 6.92l-1.41-1.41-7.09 7.97-4-4L2 16.99z"/>' },
  dashboard: { label: '仪表盘', svg: '<path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/>' },
  pie: { label: '饼图', svg: '<path d="M11 2v9h9c0-4.97-4.03-9-9-9zm0 11v9c4.97 0 9-4.03 9-9h-9zM2 11c0 4.97 4.03 9 9 9v-9H2z"/>' },
  trending: { label: '趋势', svg: '<path d="M16 6l2.29 2.29-4.88 4.88-4-4L2 16.59 3.41 18l6-6 4 4 6.3-6.29L22 12V6z"/>' },
  wallet: { label: '钱包', svg: '<path d="M21 18v1c0 1.1-.9 2-2 2H5c-1.11 0-2-.9-2-2V5c0-1.1.89-2 2-2h14c1.1 0 2 .9 2 2v1h-9c-1.11 0-2 .9-2 2v8c0 1.1.89 2 2 2h9zm-9-2h10V8H12v8zm4-2.5c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5z"/>' },
  lightbulb: { label: '灯泡', svg: '<path d="M9 21c0 .55.45 1 1 1h4c.55 0 1-.45 1-1v-1H9v1zm3-19C8.14 2 5 5.14 5 9c0 2.38 1.19 4.47 3 5.74V17c0 .55.45 1 1 1h6c.55 0 1-.45 1-1v-2.26c1.81-1.27 3-3.36 3-5.74 0-3.86-3.14-7-7-7z"/>' },
  star: { label: '星标', svg: '<path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"/>' },
  home: { label: '主页', svg: '<path d="M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z"/>' },
  insights: { label: '洞察', svg: '<path d="M9 21c0 .55.45 1 1 1h4c.55 0 1-.45 1-1v-1H9v1zm3-19C8.14 2 5 5.14 5 9c0 2.38 1.19 4.47 3 5.74V17c0 .55.45 1 1 1h6c.55 0 1-.45 1-1v-2.26c1.81-1.27 3-3.36 3-5.74 0-3.86-3.14-7-7-7z"/>' },
  savings: { label: '储蓄', svg: '<path d="M19.83 7.5l-2.27-2.27c.07.42.18.81.18 1.27 0 1.82-.93 3.42-2.34 4.34.34.38.67.8.97 1.25C17.61 11.36 19 9.55 19.83 7.5zM12 7c0-2.21-1.79-4-4-4S4 4.79 4 7s1.79 4 4 4 4-1.79 4-4zm3 9.5c0-2.49-3.67-4.5-8-4.5s-8 2.01-8 4.5V19h16v-2.5z"/>' },
  account_balance: { label: '余额', svg: '<path d="M4 10v7h3v-7H4zm6 0v7h3v-7h-3zM2 22h19v-3H2v3zm14-12v7h3v-7h-3zm-4.5-9L2 6v2h19V6L11.5 1z"/>' },
  receipt: { label: '账单', svg: '<path d="M18 17H6v-2h12v2zm0-4H6v-2h12v2zm0-4H6V7h12v2zM3 22l1.5-1.5L6 22l1.5-1.5L9 22l1.5-1.5L12 22l1.5-1.5L15 22l1.5-1.5L18 22l1.5-1.5L21 22V2l-1.5 1.5L18 2l-1.5 1.5L15 2l-1.5 1.5L12 2l-1.5 1.5L9 2 7.5 3.5 6 2 4.5 3.5 3 2v20z"/>' },
  calendar: { label: '日历', svg: '<path d="M19 3h-1V1h-2v2H8V1H6v2H5c-1.11 0-1.99.9-1.99 2L3 19c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm0 16H5V8h14v11zM7 10h5v5H7z"/>' },
  target: { label: '目标', svg: '<path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8zm0-12c-2.21 0-4 1.79-4 4s1.79 4 4 4 4-1.79 4-4-1.79-4-4-4z"/>' },
  rocket: { label: '火箭', svg: '<path d="M12 2.5c2.5 2.5 4 5.5 4 9 0 2-1 4-2 5l-2 2-2-2c-1-1-2-3-2-5 0-3.5 1.5-6.5 4-9zM6 16c-1 1-1.5 3-1.5 5h3c0-2 .5-4 1.5-5l-3 0zm12 0c1 1 1.5 3 1.5 5h-3c0-2-.5-4-1.5-5l3 0z"/>' },
  brain: { label: '分析', svg: '<path d="M12 2C8.13 2 5 5.13 5 9c0 1.74.66 3.31 1.73 4.5C5.66 14.69 5 16.26 5 18c0 2.21 1.79 4 4 4h6c2.21 0 4-1.79 4-4 0-1.74-.66-3.31-1.73-4.5C18.34 12.31 19 10.74 19 9c0-3.87-3.13-7-7-7z"/>' },
  shield: { label: '保障', svg: '<path d="M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4z"/>' },
  fire: { label: '热门', svg: '<path d="M13.5.67s.74 2.65.74 4.8c0 2.06-1.35 3.73-3.41 3.73-2.07 0-3.63-1.67-3.63-3.73l.03-.36C5.21 7.35 4 10.04 4 13c0 4.42 3.58 8 8 8s8-3.58 8-8C20 8.61 17.41 3.8 13.5.67z"/>' },
};

export function panelIconSvg(iconKey) {
  if (PANEL_ICONS[iconKey]) return PANEL_ICONS[iconKey].svg;
  if (iconKey && iconKey.length <= 4) {
    return `<text x="12" y="16" text-anchor="middle" font-size="14" fill="currentColor">${iconKey}</text>`;
  }
  return PANEL_ICONS.layers.svg;
}

/** 流水页的「无筛选」基线。裸链接（#/tx）与「重置筛选」共用，避免两处漂移。 */
