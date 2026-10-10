/* ============================================================
 * 视图：资产管理（`#/assets`）—— 家当清单
 * ------------------------------------------------------------
 * 这一页只做一件事：**把家当按分类铺出来给你看**，点卡片进详情。
 *
 * 🚨 2026-10-09 按用户要求砍掉了三层东西，别顺手加回来：
 *   · **顶部 4 个 KPI 卡片**（总数 / 分类数 / 购入价合计 / 价值最高分类）
 *     —— 进资产页是想看东西，不是看四个数字。
 *   · **分类筛选药丸**（全部 / 数码 / 房产…）→ 改成**卡片按分类分组显示**：
 *     资产就那几件到几十件，分组铺开一眼看完，比「先点一下分类才看得到那几件」
 *     少一步；分组标题本身就说明了「这是什么类别」。
 *   · **三个标签页**（资产 / 分类管理 / 回收站）→ 后两个是低频整理动作，
 *     搬去了**资产模块自己的设置子页**（`#/assets/settings`，2026-10-10 起分类
 *     与回收站又拆成了两个标签，见 `views/assets-admin.js`），
 *     这里只留「新增资产」旁边一个 ⚙ 图标。
 *
 * 保留的筛选只有**状态**与**关键词** —— 它们回答的是「哪几件我要找」，
 * 而分类已经用分组表达过了。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { fmtAmount, fmtDate } from '../core/format.js';
import { handleError } from '../core/notify.js';
import { ASSETS, ASSET_STATUS_CLASS, assetStatusLabel, setASSETS } from '../core/store.js';
import { clearAttachmentThumbs, paintCover } from '../ui/gallery.js';

/** 资产筛选条件。**导出后由 actions 就地改属性**（与 `TX_FILTER` / `WARDROBE_FILTER`
 *  同一做法：改完调 `refreshAssets()` 重取，后端负责真正过滤）。
 *  ⚠️ 没有 `categoryId`：分类已经用**分组**表达了（见文件头），再留一个筛选口
 *  等于同一件事有两种做法，用户还得想「我是该点分类还是该筛」。 */
export const ASSETS_FILTER = { status: '', keyword: '' };

/** 分类兜底（后端字典还没到时用），保证首屏不会出现一片「未分类」。 */
const FALLBACK_CATEGORIES = [
  { id: 'fallback-house', name: '房产', icon: '🏠', color: '#3b82f6' },
  { id: 'fallback-car', name: '汽车', icon: '🚗', color: '#ef4444' },
  { id: 'fallback-digital', name: '数码', icon: '💻', color: '#8b5cf6' },
];

/** itemId -> [附件对象]（卡片封面）；`ui/gallery.js::paintCover` 负责画。 */
const _attByItem = new Map();
/** itemId -> 关联流水笔数（卡片上的「流水 N」）。 */
const _txCountByItem = new Map();

/** 按 id 取一件资产（registry 的详情 guard 用：路由指向一件不存在的资产时退回列表）。 */
export const assetById = id => ((ASSETS || {}).items || []).find(x => x.id === id) || null;

/** 供 registry 取数用（筛选条件跟着链接之外的模块状态走）。 */
export function assetsQuery() {
  return {
    status: ASSETS_FILTER.status || undefined,
    keyword: ASSETS_FILTER.keyword || undefined,
  };
}

/**
 * 按当前筛选条件重取资产快照并**只重画内容区**（不整页重绘）。
 *
 * 与 `views/wardrobe.js::refreshWardrobe` 同一做法：筛选是**后端过滤**，前端只负责
 * 把条件发出去、把结果画回来。不做整页 `requestRender()` 是因为那会重建
 * 筛选条本身 —— 用户输到一半的搜索词会被抹掉。
 */
export async function refreshAssets() {
  try {
    setASSETS(await API.assets(assetsQuery()));
    paintItems();
  } catch (err) { handleError(err); }
}

/* ------------------------------------------------------------
 * 附件：拉清单 -> 交给相册墙画封面
 * ------------------------------------------------------------ */
async function loadAttachments(itemIds) {
  clearAttachmentThumbs();
  await Promise.all(itemIds.map(async id => {
    /* 附件与关联流水一起拉：卡片上只画**一张封面**，但「📎 附件 N / 🔗 流水 N」
       那行要计数（详情页里有什么，卡片上得看出来）。任一失败都不该挡住另一项。 */
    const [atts, linksResp] = await Promise.all([
      API.attachmentsList('asset', id).catch(() => []),
      API.assetLinks(id).catch(() => ({ items: [] })),
    ]);
    /* ⚠️ 关联流水接口的出参是 `{ items, totals }`（明细 + 金额汇总）——
       卡片只要笔数，所以取 `items`；`Array.isArray` 是给旧形状留的兜底。 */
    const links = Array.isArray(linksResp) ? linksResp : (linksResp.items || []);
    _attByItem.set(id, Array.isArray(atts) ? atts : []);
    _txCountByItem.set(id, links.length);
  }));
  /* 按卡片顺序**逐个**画：每张封面图都是一次带鉴权的 blob 请求，
     串行推进能让前面的卡片先出图；一次性全铺开反而互相抢带宽、一起变慢。 */
  for (const itemId of itemIds) {
    const host = document.querySelector(`[data-asset-cover="${itemId}"]`);
    const item = assetById(itemId);
    if (host && item) paintCover(host, _attByItem.get(itemId) || [], item.coverAttachmentId);
  }
  /* ⚠️ 卡片是**先**渲染、附件与流水计数**后**回来的，所以「附件 N / 流水 N」那行
     一开始是「暂无」。这里只换掉那一小块，不重画整张卡 —— 重画会把刚填好的
     封面图也冲掉（封面节点是复用的，重画等于白填一遍）。 */
  for (const itemId of itemIds) {
    const item = assetById(itemId);
    const bar = document.querySelector(`.card[data-asset-open="${itemId}"] .asset-more`);
    if (item && bar) bar.outerHTML = moreBar(item);
  }
}

/* ------------------------------------------------------------
 * 筛选条：状态 + 关键词（分类不在这里，见文件头）
 * ------------------------------------------------------------ */

/** 筛选条**默认折叠**（2026-10-09 按用户要求）。
 *
 *  进资产页是来看家当的，一排下拉与输入框天天摆在首屏，既是视觉噪音，
 *  也把卡片往下顶。⚠️ 但折叠**不等于藏起来**：生效中的条件数写在按钮上
 *  （`筛选 · 2`），否则用户会以为看到的是全部，而其实被上一次的条件过滤着 ——
 *  那种「我的东西少了」的错觉最难查。 */
let _filtersOpen = false;

/** 生效中的条件个数（0 = 没筛，按钮上就不带数字）。 */
const filtersActive = () => (ASSETS_FILTER.status ? 1 : 0) + (ASSETS_FILTER.keyword ? 1 : 0);

/**
 * 展开后的筛选面板 —— 就画在**「筛选」按钮的下方**（`#assets-filter-panel`）。
 *
 * 🚨 注意它**不含**「筛选」按钮本身：那个按钮在第一行、与「新增资产 / ⚙」并排
 * （见 `renderAssets`），而且在展开态**必须还在** —— 用户要靠再点它来收起。
 * 上一版是把按钮与面板画在一起、展开时把按钮换成了面板里的一个 ▴ 小图标，
 * 于是「再点筛选按钮收起」根本无从下手。
 */
function filterPanelHTML() {
  /* ⚠️ 状态选项**从后端字典来**（`domain/catalog.py` 是唯一真相）——
     写死三个 `<option>` 的话，字典改了这里不会跟着变，
     而界面看上去一切正常（那种漂移最难发现）。字典还没到就用同值的兜底。 */
  const rows = (ASSETS.statuses && ASSETS.statuses.length)
    ? ASSETS.statuses
    : [{ value: 'in_use', label: '在用' }, { value: 'idle', label: '闲置' }, { value: 'disposed', label: '已处置' }];
  /* <select> **刻意不用 data-act**：原生下拉里 click 事件常常先于 change 触发，
     走事件委托会读到**上一个**值。这里给 id，由 bindFilters() 直接听 change ——
     与 `views/wardrobe.js` / `views/tx.js` 的筛选条同一做法。
     ⚠️ 一行里「状态窄、搜索长」：状态只有四个取值（`asf-status` 定宽），
     搜索框要装下位置 / 车牌 / 备注那种长词（`asf-kw` 吃掉剩下的宽度）。 */
  return `<div class="asf-line">
    <select class="select asf-status" id="assets-status">
      <option value="">全部状态</option>
      ${rows.map(s => `<option value="${escapeHtml(s.value)}"${ASSETS_FILTER.status === s.value ? ' selected' : ''}>${escapeHtml(s.label)}</option>`).join('')}
    </select>
    <input class="input asf-kw" id="assets-search" placeholder="搜索名称 / 位置 / 车牌 / 备注（回车）"
      value="${escapeHtml(ASSETS_FILTER.keyword)}">
    <button class="btn" data-act="assets-search">搜索</button>
    <button class="btn" data-act="assets-reset">重置</button>
  </div>`;
}

/** 给筛选面板挂事件。**每次重画面板之后都要重新挂**（`innerHTML` 会丢掉监听器）。 */
function bindFilters() {
  const st = $('#assets-status');
  if (st) st.addEventListener('change', () => { ASSETS_FILTER.status = st.value; refreshAssets(); });
  const kw = $('#assets-search');
  if (kw) kw.addEventListener('keydown', e => {
    if (e.key !== 'Enter') return;
    ASSETS_FILTER.keyword = kw.value.trim();
    refreshAssets();
  });
}

/**
 * 只重画筛选那两块（按钮文案 + 下方面板）。**不重取数据** —— 开合与列表内容无关。
 *
 * ⚠️ 按钮是 `renderAssets` 里静态渲染的、**不参与重画**：它旁边就是「新增资产 / ⚙」，
 * 整行重画会连带把那两个按钮也换掉（闪一下、丢焦点）。这里只改它的文案与箭头。
 */
function paintFilters() {
  const n = filtersActive();
  const btn = $('#assets-filter-btn');
  if (btn) btn.textContent = `筛选${n ? ` · ${n}` : ''} ${_filtersOpen ? '▴' : '▾'}`;
  const tip = $('#assets-filter-tip');
  /* 折叠时提示「有筛选生效中」：否则用户以为看到的是全部，
     而其实被上一次的条件过滤着（那种「我的东西少了」的错觉最难查）。 */
  if (tip) tip.textContent = (n && !_filtersOpen) ? '有筛选生效中' : '';
  const panel = $('#assets-filter-panel');
  if (!panel) return;
  panel.innerHTML = _filtersOpen ? filterPanelHTML() : '';
  if (_filtersOpen) bindFilters();
}

/** 展开 / 收起筛选（`assets-toggle-filters` 动作调它；**再点一次同一个按钮就收起**）。 */
export function toggleAssetFilters() {
  _filtersOpen = !_filtersOpen;
  paintFilters();
}

/* ------------------------------------------------------------
 * 资产卡片
 * ------------------------------------------------------------ */
/* `statusLabel` 由调用方传进来（`core/store.js::assetStatusLabel`）—— 状态字典
   在快照里，卡片本身不该知道它存在哪。 */
function itemCardHTML(item, cat, statusLabel) {
  const icon = (cat && cat.icon) || '📦';
  const catName = (cat && cat.name) || '未分类';
  const price = item.priceMinor
    ? `<span class="muted small">购入价 ¥${fmtAmount(item.price)}</span>` : '';
  const acquired = item.acquiredAt ? `<span class="muted small">购入 ${fmtDate(item.acquiredAt)}</span>` : '';
  const loc = item.location ? `<span class="muted small">📍${escapeHtml(item.location)}</span>` : '';
  const ident = item.identifier ? `<span class="muted small">🔖${escapeHtml(item.identifier)}</span>` : '';
  const spec = [loc, ident].filter(Boolean).join(' ');
  /* 🚨 自定义字段**不在卡片上显示**（2026-10-09 按用户要求去掉）。
     它们没有固定条数也没有固定长度：塞进卡片会让每张卡高低不齐、把名称和状态挤没，
     而卡片的作用是「一眼认出这是哪件东西」—— 细节属于**详情页**
     （那边是键值表，见 `views/asset-detail.js::headHTML`）。 */
  return `<div class="card" data-asset-open="${item.id}" style="cursor:pointer">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">
          ${escapeHtml(icon)} ${escapeHtml(item.name)}
        </div>
        <div class="muted small">
          <span class="badge ${ASSET_STATUS_CLASS[item.status] || ''}">${escapeHtml(statusLabel)}</span>
        </div>
      </div>
      <div class="row" style="gap:4px">
        <button class="iconbtn" data-act="edit-asset-item" data-id="${item.id}" title="编辑">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
        </button>
        <button class="iconbtn" data-act="del-asset-item" data-id="${item.id}" title="删除">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
        </button>
      </div>
    </div>
    <div data-asset-cover="${item.id}" class="asset-cover" style="margin-bottom:8px"></div>
    ${spec ? `<div class="row" style="gap:10px;flex-wrap:wrap;margin-bottom:6px">${spec}</div>` : ''}
    ${item.note ? `<div class="muted small" style="margin-bottom:6px;white-space:pre-wrap">${escapeHtml(item.note)}</div>` : ''}
    <div class="row" style="gap:10px;flex-wrap:wrap">${price}${acquired}</div>
    ${moreBar(item)}
  </div>`;
}

/** 卡片底部的「详情」条。
 *
 *  🚨 这条不是装饰：**详情页（附件 / 流水两个 tab）唯一的入口原本是「整卡可点」，
 *  那是隐式的 —— 用户完全看不出点进去有什么，资产少的时候更容易以为功能没做。
 *  所以这里把「有几份附件 / 几笔流水」直接写在卡上，并给一个显式按钮。
 */
function moreBar(item) {
  const attN = (_attByItem.get(item.id) || []).length;
  const txN = _txCountByItem.get(item.id) || 0;
  /* ⚠️ 两个计数**各自成块、由 `gap` 拉开**（`.am-bits`），不要拼成一个字符串 ——
     拼起来中间只有一个空格，`📎 附件 2 🔗 流水 3` 会糊成一团（用户反馈「离得太近、
     很不协调」）。数字加粗，让「有几个」比「是什么」先跳出来。 */
  const bits = [
    attN ? `<span class="am-ic">📎 附件 <b>${attN}</b></span>` : '',
    txN ? `<span class="am-ic">🔗 流水 <b>${txN}</b></span>` : '',
  ].filter(Boolean).join('');
  return `<div class="asset-more">
    <span class="am-bits">${bits || '<span class="muted small">暂无附件与流水</span>'}</span>
    <button class="btn sm" data-act="asset-open" data-id="${item.id}">详情 ›</button>
  </div>`;
}

/* ------------------------------------------------------------
 * 分组：卡片按分类铺开
 * ------------------------------------------------------------ */

/**
 * 把资产按 `categoryId` 分成若干组，**顺序跟着分类字典走**（`sort` 升序）。
 *
 * ⚠️ 三个边界都要处理，否则「我的资产不见了」：
 *   · 空分类（一件资产都没有）**不显示** —— 那会是一排只有标题的空网格；
 *   · 分类字典还没到 / 分类被删了 ⇒ 那几件进「未分类」组，**排在最后**；
 *   · 一件资产都没有 ⇒ 返回空数组，由调用方出空态。
 */
function groupItems(items) {
  const cats = ((ASSETS || {}).categories && ASSETS.categories.length)
    ? ASSETS.categories
    : FALLBACK_CATEGORIES;
  const groups = cats.map(c => ({ cat: c, items: [] }));
  const byId = new Map(groups.map(g => [g.cat.id, g]));
  const orphan = { cat: { id: '', name: '未分类', icon: '📦', color: '#9ca3af' }, items: [] };
  for (const it of items || []) {
    const g = byId.get(it.categoryId);
    (g || orphan).items.push(it);
  }
  const out = groups.filter(g => g.items.length);
  if (orphan.items.length) out.push(orphan);
  return out;
}

/** 已经**收起**的分组（键 = 分类 id；「未分类」组的 id 是空串，用哨兵代替）。
 *
 *  默认**全部展开**：用户点标题才收起。状态是模块级的，所以在筛选、增删资产
 *  之后仍然保持 —— 收起一个组再操作别的东西，回来它不该自己弹开。 */
const _closedGroups = new Set();
const ORPHAN_GROUP = '__orphan__';

/** 点分组标题：展开 ⇄ 收起（`assets-toggle-group` 动作调它）。
 *
 *  ⚠️ 收起时**整块网格不渲染**（而不是 `display:none`）：几十张封面图各是一次
 *  带鉴权的 blob 请求，藏起来也得白拉一遍。不渲染 + 展开时重画，才是真的省。 */
export function toggleAssetGroup(id) {
  const key = id || ORPHAN_GROUP;
  if (_closedGroups.has(key)) _closedGroups.delete(key);
  else _closedGroups.add(key);
  paintItems();
}

/** 一个分组：可点的标题（箭头 + 图标 + 名称 + 件数）+ 该组的卡片网格。 */
function groupHTML(g, statusOf) {
  const color = g.cat.color || '#9ca3af';
  const closed = _closedGroups.has(g.cat.id || ORPHAN_GROUP);
  return `<section class="asset-group${closed ? ' is-closed' : ''}">
    <div class="asset-group-h" data-act="assets-toggle-group" data-id="${escapeHtml(g.cat.id || '')}"
         role="button" tabindex="0" title="${closed ? '展开' : '收起'}这一组">
      <span class="asset-group-a">${closed ? '▸' : '▾'}</span>
      <span class="asset-group-i" style="background:${escapeHtml(color)}22;color:${escapeHtml(color)}">${escapeHtml(g.cat.icon || '📦')}</span>
      <span class="asset-group-n">${escapeHtml(g.cat.name || '未分类')}</span>
      <span class="asset-group-c">${g.items.length} 件</span>
    </div>
    ${closed ? '' : `<div class="grid grid-3">
      ${g.items.map(i => itemCardHTML(i, g.cat, statusOf(i.status))).join('')}
    </div>`}
  </section>`;
}

/** 重画列表内容区（`#assets-content`）。
 *
 *  ⚠️ 这个函数也被 `refreshAssets()` 调用，而那一份可能在**用户已经切到别的视图
 *  之后**才回来（接口慢 / 用户手快）—— 此时页面骨架已经不在了，`$()` 是 null。
 *  所以先检查锚点存在，不存在就直接返回，不要往 null 上写 innerHTML。 */
function paintItems() {
  const content = $('#assets-content');
  if (!content) return;
  const items = (ASSETS || {}).items || [];
  if (!items.length) {
    /* 空态分两种：**一件都没有** vs **筛选后没有**。
       只说「还没有资产」的话，用户筛了个状态看到这句话会以为数据没了。 */
    const filtered = !!(ASSETS_FILTER.status || ASSETS_FILTER.keyword);
    content.innerHTML = filtered
      ? `<div class="empty">没有符合条件的资产，<a data-act="assets-reset" style="cursor:pointer">清除筛选</a></div>`
      : `<div class="empty">
           还没有资产，<a data-act="new-asset-item" style="cursor:pointer">立即新增</a>
           <div class="muted small" style="margin-top:14px;line-height:1.9">
             登记时除了名称与分类，其余信息都写成<b>自定义字段</b>（品牌 / 车牌号 / 保险到期日…，可选文本、数字、金额、日期）；<br>
             建好之后点卡片进入<b>详情</b>，可以关联<b>流水</b> —— 「这件资产的钱是从哪几笔支出来的」。
           </div>
         </div>`;
    return;
  }
  const groups = groupItems(items);
  content.innerHTML = groups.map(g => groupHTML(g, assetStatusLabel)).join('');
  loadAttachments(items.map(i => i.id)).catch(() => { /* 附件失败不影响列表 */ });
}

/* ------------------------------------------------------------
 * 外壳
 * ------------------------------------------------------------ */
/**
 * 资产页外壳。
 *
 * ⚙ 是指向资产模块设置子页的**真链接**（`#/assets/settings`），不是
 * `data-act` 动作：它是页面跳转，链接能中键新开、地址栏能直接分享；
 * 本模块其余跳转（详情页返回等）同样是链接。
 *
 * ⚠️ 模板字符串里**不能写 `{/* … *\/}`**（那是 JSX 的写法）：它会被当成字面文本
 * 原样渲染到页面上 —— 实测踩过，一段说明白纸黑字印在页头，像极了乱码。
 */
export function renderAssets(view) {
  /* 顶栏一行三件事：**筛选**（左） + **新增资产 / ⚙**（右）。
     展开筛选时，面板落在这一行的**下方**（`#assets-filter-panel`），
     而不是把这一行替换掉 —— 按钮得留在原地，用户要靠再点它收起。
     ⚠️ 这一行**不参与重画**（`paintFilters` 只改按钮文案与下方面板）：
     整行重画会把「新增资产 / ⚙」一起换掉，闪一下还丢焦点。
     也**没有说明文字**（2026-10-10 按用户要求删掉了那两句）——
     需要解释的地方（附件存哪、与账本无关）都在**新增资产**弹窗与模块文档里。 */
  view.innerHTML = `
    <div class="asset-bar" style="margin-bottom:14px">
      <button class="btn" id="assets-filter-btn" data-act="assets-toggle-filters">筛选 ▾</button>
      <span class="muted small" id="assets-filter-tip"></span>
      <div class="row" style="gap:6px;margin-left:auto">
        <button class="btn primary" data-act="new-asset-item" style="white-space:nowrap">新增资产</button>
        <a class="btn icon" href="#/assets/settings" title="资产管理设置（分类 / 回收站）">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
               stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="3"/>
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>
          </svg>
        </a>
      </div>
    </div>
    <div id="assets-filter-panel"></div>
    <div id="assets-content"></div>
  `;
  paintFilters();
  paintItems();
}
