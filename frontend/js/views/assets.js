/* ============================================================
 * 视图：资产管理（资产 / 分类管理）。
 *
 * 🚨 与账本数据**完全脱钩**（同电子衣柜）：资产不是科目、购入价不生成流水。
 *    这个页面只做渲染 —— 筛选、统计、分类的中文名与图标全部由后端下发
 *    （`GET /api/assets` 一个聚合读模型），前端不维护第二套映射。
 *
 * 附件：走**既有附件机制**（refType='asset'），后端按 storage.engine 落到
 * 云存储默认路径下的「资产管理」目录。附件的网格展示、缩略图鉴权、大图预览
 * 统一交给 `ui/gallery.js`（表单与列表共用一套，相册墙的样式与交互只写一遍）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { fmtAmount, fmtDate, fmtDateTime } from '../core/format.js';
import { handleError } from '../core/notify.js';
import { ASSETS, ASSET_TRASH, setASSETS, setASSET_TRASH } from '../core/store.js';
import { clearAttachmentThumbs, paintThumbs } from '../ui/gallery.js';

/** 当前标签页：items（资产）/ categories（分类管理）。 */
let _tab = 'items';

/** 资产筛选条件。**导出后由 actions 就地改属性**（与 `TX_FILTER` / `WARDROBE_FILTER`
 *  同一做法：改完调 `refreshAssets()` 重取，后端负责真正过滤）。 */
export const ASSETS_FILTER = { categoryId: '', status: '', keyword: '' };

/** 分类兜底（后端字典还没到时用），保证首屏不会出现空的下拉 / 药丸。 */
const FALLBACK_CATEGORIES = [
  { id: 'fallback-house', name: '房产', icon: '🏠', color: '#3b82f6' },
  { id: 'fallback-car', name: '汽车', icon: '🚗', color: '#ef4444' },
  { id: 'fallback-digital', name: '数码', icon: '💻', color: '#8b5cf6' },
];

const STATUS_CLASS = { in_use: 'info', idle: 'warn', disposed: '' };

/** 每件资产的附件 / 分组：itemId -> [附件对象] / itemId -> [分组]。
 *  取缩略图、预览、分区展示的活全交给 `ui/gallery.js`（带鉴权取 blob URL +
 *  大图灯箱），这里只负责把数据拉回来。 */
const _attByItem = new Map();
const _albumsByItem = new Map();
/** itemId -> 关联流水笔数（卡片上的「流水 N」）。 */
const _txCountByItem = new Map();

/** 按 id 取一件资产（registry 的详情 guard 用：路由指向一件不存在的资产时退回列表）。 */
export const assetById = id => ((ASSETS || {}).items || []).find(x => x.id === id) || null;

export function setAssetsTab(tab) { _tab = tab; }

/** 当前是哪个 tab（registry 取数时要知道要不要拉回收站）。 */
export const currentAssetsTab = () => _tab;

/** 切到回收站 / 离开时重取该 tab 的数据。 */
export async function refreshAssetsTab() {
  if (_tab !== 'trash') return;
  setASSET_TRASH(await API.assetTrash({}).catch(() => ({ items: [], total: 0 })));
  paintContent();
}

/** 供 registry 取数用（筛选条件跟着链接之外的模块状态走）。 */
export function assetsQuery() {
  return {
    categoryId: ASSETS_FILTER.categoryId || undefined,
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
    paintContent();
  } catch (err) { handleError(err); }
}

/* ------------------------------------------------------------
 * 附件：拉清单 -> 交给相册墙画
 * ------------------------------------------------------------ */
async function loadAttachments(itemIds) {
  clearAttachmentThumbs();
  await Promise.all(itemIds.map(async id => {
    /* 分组、附件、关联流水一起拉：卡片上要分区展示（合同 2 / 发票 3），
       还要显示「流水 N」提示详情页里有什么。任一失败都不该挡住其余两项。 */
    const [atts, albums, links] = await Promise.all([
      API.attachmentsList('asset', id).catch(() => []),
      API.assetAlbums(id).catch(() => []),
      API.assetLinks(id).catch(() => []),
    ]);
    _attByItem.set(id, Array.isArray(atts) ? atts : []);
    _albumsByItem.set(id, Array.isArray(albums) ? albums : []);
    _txCountByItem.set(id, Array.isArray(links) ? links.length : 0);
  }));
  /* 按卡片顺序**逐个**画：每张缩略图都是一次带鉴权的 blob 请求，
     串行推进能让前面的卡片先出图；一次性全铺开反而互相抢带宽、一起变慢。 */
  for (const itemId of itemIds) {
    const host = document.querySelector(`[data-asset-attachments="${itemId}"]`);
    if (host) paintThumbs(host, _attByItem.get(itemId) || [], _albumsByItem.get(itemId) || []);
  }
  /* ⚠️ 卡片是**先**渲染、附件与流水计数**后**回来的，所以「附件 N / 流水 N」那行
     一开始是「暂无」。这里只换掉那一小块，不重画整张卡 —— 重画会把刚填好的
     缩略图也冲掉（缩略图节点是复用的，重画等于白填一遍）。 */
  for (const itemId of itemIds) {
    const item = assetById(itemId);
    const bar = document.querySelector(`.card[data-asset-open="${itemId}"] .asset-more`);
    if (item && bar) bar.outerHTML = moreBar(item);
  }
}

/* ------------------------------------------------------------
 * 概览 KPI
 * ------------------------------------------------------------ */
function kpisHTML(stats) {
  if (!stats) return '';
  const top = (stats.byCategory || []).filter(x => x.count > 0)
    .sort((a, b) => (b.valueMinor || 0) - (a.valueMinor || 0));
  const lead = top[0];
  return `<div class="grid grid-4" style="margin-bottom:16px">
    <div class="kpi"><div class="label">资产总数</div><div class="v grad">${stats.total ?? 0}</div>
      <div class="sub">在用 ${(stats.byStatus || []).find(s => s.value === 'in_use')?.count ?? 0} 件</div></div>
    <div class="kpi"><div class="label">分类数</div><div class="v">${(stats.byCategory || []).length}</div>
      <div class="sub">可自定义增删</div></div>
    <div class="kpi"><div class="label">购入价合计</div><div class="v">¥${fmtAmount(stats.totalValue ?? 0)}</div>
      <div class="sub">仅统计已填购入价的资产</div></div>
    <div class="kpi"><div class="label">价值最高分类</div><div class="v">${lead ? escapeHtml(lead.label) : '—'}</div>
      <div class="sub">${lead ? `¥${fmtAmount((lead.valueMinor || 0) / 100)}` : '暂无数据'}</div></div>
  </div>`;
}

/* ------------------------------------------------------------
 * 筛选条
 * ------------------------------------------------------------ */
function filterHTML(cats) {
  const pill = (value, label, icon) => {
    const on = ASSETS_FILTER.categoryId === value;
    return `<button class="badge ${on ? 'accent' : ''}" style="cursor:pointer;border:1px solid var(--border)"
      data-act="assets-filter-category" data-id="${value}">${icon ? escapeHtml(icon) + ' ' : ''}${escapeHtml(label)}</button>`;
  };
  /* <select> **刻意不用 data-act**：原生下拉里 click 事件常常先于 change 触发，
     走事件委托会读到**上一个**值。这里给 id，由 bindFilters() 直接听 change ——
     与 `views/wardrobe.js` / `views/tx.js` 的筛选条同一做法。 */
  return `<div class="between" style="margin-bottom:14px;gap:10px;flex-wrap:wrap">
    <div class="row" style="gap:6px;flex-wrap:wrap">
      ${pill('', '全部', '')}
      ${cats.map(c => pill(c.id, c.name, c.icon)).join('')}
      <select class="select" id="assets-status" style="margin-left:6px">
        <option value="">全部状态</option>
        <option value="in_use" ${ASSETS_FILTER.status === 'in_use' ? 'selected' : ''}>在用</option>
        <option value="idle" ${ASSETS_FILTER.status === 'idle' ? 'selected' : ''}>闲置</option>
        <option value="disposed" ${ASSETS_FILTER.status === 'disposed' ? 'selected' : ''}>已处置</option>
      </select>
    </div>
    <div class="row" style="gap:6px">
      <input class="input" id="assets-search" placeholder="搜索名称 / 位置 / 车牌 / 备注（回车）"
        value="${escapeHtml(ASSETS_FILTER.keyword)}" style="width:240px">
      <button class="btn" data-act="assets-search">搜索</button>
      <button class="btn" data-act="assets-reset">重置</button>
    </div>
  </div>`;
}

/** 给筛选条挂事件。**每次重画筛选条之后都要重新挂**（`innerHTML` 会丢掉监听器）。 */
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

/* ------------------------------------------------------------
 * 资产卡片
 * ------------------------------------------------------------ */
function itemCardHTML(item, cat, statusLabel) {
  const icon = (cat && cat.icon) || '📦';
  const catName = (cat && cat.name) || '';
  const price = item.priceMinor
    ? `<span class="muted small">购入价 ¥${fmtAmount(item.price)}</span>` : '';
  const acquired = item.acquiredAt ? `<span class="muted small">购入 ${fmtDate(item.acquiredAt)}</span>` : '';
  const loc = item.location ? `<span class="muted small">📍${escapeHtml(item.location)}</span>` : '';
  const ident = item.identifier ? `<span class="muted small">🔖${escapeHtml(item.identifier)}</span>` : '';
  const spec = [loc, ident].filter(Boolean).join(' ');
  /* 自定义字段：卡片上按「名: 值」平铺，**不限条数**（用户自己加的字段就是他要看的）；
     过滤空值是因为后端可能存到空串（老数据 / 手工改过库）。 */
  const custom = Object.entries(item.customFields || {})
    .filter(([, v]) => v !== '' && v != null)
    .map(([k, v]) => `<span class="af-tag" title="${escapeHtml(k)}">${escapeHtml(k)}${escapeHtml(v)}</span>`)
    .join('');
  return `<div class="card" data-asset-open="${item.id}" style="cursor:pointer">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">
          ${escapeHtml(icon)} ${escapeHtml(item.name)}
        </div>
        <div class="muted small">
          <span class="badge">${escapeHtml(catName)}</span>
          <span class="badge ${STATUS_CLASS[item.status] || ''}">${escapeHtml(statusLabel)}</span>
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
    <div data-asset-attachments="${item.id}" class="asset-albums" style="margin-bottom:8px"></div>
    ${spec ? `<div class="row" style="gap:10px;flex-wrap:wrap;margin-bottom:6px">${spec}</div>` : ''}
    ${custom ? `<div class="af-tags">${custom}</div>` : ''}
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
  const bits = [
    attN ? `📎 附件 ${attN}` : '',
    txN ? `🔗 流水 ${txN}` : '',
  ].filter(Boolean).join('');
  return `<div class="asset-more">
    <span class="muted small">${bits || '暂无附件与流水'}</span>
    <button class="btn sm" data-act="asset-open" data-id="${item.id}">详情 ›</button>
  </div>`;
}

function renderItems() {
  const data = ASSETS || {};
  const cats = (data.categories && data.categories.length) ? data.categories : FALLBACK_CATEGORIES;
  const catById = id => cats.find(c => c.id === id);
  const statusLabel = v => ((data.statuses || []).find(s => s.value === v) || {}).label || v;

  $('#assets-filters').innerHTML = filterHTML(cats);
  bindFilters();
  $('#assets-kpis').innerHTML = kpisHTML(data.stats);

  const items = data.items || [];
  if (!items.length) {
    $('#assets-content').innerHTML = `<div class="empty">
      还没有资产，<a data-act="new-asset-item" style="cursor:pointer">立即新增</a>
      <div class="muted small" style="margin-top:14px;line-height:1.9">
        新建时可以往<b>相册墙</b>里按类型上传凭证（合同 / 发票 / 保单…，类型自己起名）；<br>
        建好之后点卡片进入<b>详情</b>，那里有两个标签：<b>附件</b>与<b>流水</b>，<br>
        流水可以手动关联 —— 「这件资产的钱是从哪几笔支出来的」。
      </div>
    </div>`;
    return;
  }
  $('#assets-content').innerHTML =
    `<div class="grid grid-3">${items.map(i => itemCardHTML(i, catById(i.categoryId), statusLabel(i.status))).join('')}</div>`;
  loadAttachments(items.map(i => i.id)).catch(() => { /* 附件失败不影响列表 */ });
}

/* ------------------------------------------------------------
 * 分类管理
 * ------------------------------------------------------------ */
function categoryCardHTML(c) {
  const usage = c.usageCount ?? 0;
  return `<div class="card">
    <div class="between">
      <div>
        <div style="font-weight:700;font-size:15px;display:flex;align-items:center;gap:8px">
          <span style="display:inline-block;width:12px;height:12px;border-radius:50%;background:${c.color}"></span>
          ${escapeHtml(c.icon || '📦')} ${escapeHtml(c.name)}
        </div>
        <div class="muted small">${usage ? `${usage} 件资产在用` : '暂未被使用'} · 排序 ${c.sort ?? 0}</div>
      </div>
      <div class="row" style="gap:4px">
        <button class="iconbtn" data-act="edit-asset-category" data-id="${c.id}" title="编辑">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
        </button>
        <button class="iconbtn" data-act="del-asset-category" data-id="${c.id}" title="删除">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
        </button>
      </div>
    </div>
  </div>`;
}

function renderCategories() {
  const cats = (ASSETS || {}).categories || [];
  /* 分类页没有筛选条（分类一共就几个，再筛反而是负担）—— 清掉上一屏留下的输入框，
     否则切回来会看见一排「能点但没反应」的控件。KPI 保留，切换时数字不跳。 */
  $('#assets-filters').innerHTML = '';
  $('#assets-kpis').innerHTML = kpisHTML((ASSETS || {}).stats);
  if (!cats.length) {
    $('#assets-content').innerHTML =
      '<div class="empty">还没有分类，<a data-act="new-asset-category" style="cursor:pointer">新增一个</a></div>';
    return;
  }
  $('#assets-content').innerHTML = `<div class="grid grid-2">${cats.map(categoryCardHTML).join('')}</div>`;
}

/** 按当前标签页画内容区（`items` / `categories` 两屏共用）。
 *
 *  这个函数也被 `refreshAssets()` 调用，而那一份可能在**用户已经切到别的视图之后**
 *  才回来（接口慢 / 用户手快）—— 此时页面骨架已经不在了，`$()` 全是 null。
 *  所以先检查锚点存在，不存在就直接返回，不要往 null 上写 innerHTML。 */
/* ------------------------------------------------------------
 * 回收站
 * ------------------------------------------------------------ */
/** 回收站里的资产行。**不复用列表卡片的 HTML** —— 删除态要多一个删除时间、
 *  按钮从「编辑 / 删除」换成「恢复 / 彻底删除」，语义不同，硬塞进同一个函数
 *  会到处是 if（与 ``ui/tx-common.js`` 把 ``txRow`` / ``trashRow`` 分开的理由一样）。 */
function trashRowHTML(t) {
  const catName = ((ASSETS || {}).categories || []).find(c => c.id === t.categoryId) || {};
  return `<div class="row2">
    <div style="min-width:0;flex:1">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <strong style="font-size:13.5px">${escapeHtml(catName.icon || '📦')} ${escapeHtml(t.name)}</strong>
        <span class="badge warn">已删除</span>
        ${t.customFields && Object.keys(t.customFields).length
          ? `<span class="muted small">${escapeHtml(
              Object.entries(t.customFields).slice(0, 3).map(([k, v]) => `${k} ${v}`).join(' · '))}</span>`
          : ''}
      </div>
      <div class="muted small" style="margin-top:2px">
        ${t.priceMinor ? `购入价 ¥${fmtAmount(t.price)}　` : ''}
        ${t.acquiredAt ? `购入 ${fmtDate(t.acquiredAt)}　` : ''}
        ${t.location ? `📍${escapeHtml(t.location)}　` : ''}
        删除于 ${escapeHtml(t.deletedAt ? fmtDateTime(t.deletedAt) : '—')}
      </div>
    </div>
    <div class="row" style="gap:4px">
      <button class="btn sm" data-act="asset-trash-restore" data-id="${t.id}">恢复</button>
      <button class="btn sm danger" data-act="asset-trash-purge" data-id="${t.id}">彻底删除</button>
    </div>
  </div>`;
}

function renderTrash() {
  const tr = ASSET_TRASH || { items: [], total: 0 };
  /* 回收站 tab **不显示筛选条与 KPI** —— 那两个是给「活着的资产」用的。
     在这里显示 KPI 尤其误导：它们统计的是**未删除**的资产，于是回收站里躺着
     3 件时，页面顶上会写着「资产总数 0」，看着像出了 bug。 */
  $('#assets-filters').innerHTML = '';
  $('#assets-kpis').innerHTML = '';
  const body = tr.items && tr.items.length
    ? `<div class="list-card">${tr.items.map(trashRowHTML).join('')}</div>`
    : '<div class="empty" style="border:0;background:transparent">回收站是空的</div>';
  $('#assets-content').innerHTML = `
    <div class="between" style="margin-bottom:12px">
      <span class="muted small" style="max-width:640px;line-height:1.8">
        删除的资产先进回收站：不再出现在资产列表里，<b>附件分组与关联的流水都原样保留</b>，
        随时可以恢复。彻底删除后无法找回 —— 但云盘里的文件仍然保留（清理走单独的任务）。
      </span>
      <button class="btn danger" data-act="asset-trash-clear" ${tr.total ? '' : 'disabled'}>清空回收站</button>
    </div>
    ${body}`;
}

function paintContent() {
  if (!$('#assets-content')) return;
  if (_tab === 'items') renderItems();
  else if (_tab === 'trash') renderTrash();
  else renderCategories();
}

/* ------------------------------------------------------------
 * 外壳
 * ------------------------------------------------------------ */
export function renderAssets(view) {
  const trashN = (ASSET_TRASH && ASSET_TRASH.total) || 0;
  view.innerHTML = `
    <div class="tabs" style="margin-bottom:14px">
      <button class="${_tab === 'items' ? 'active' : ''}" data-act="assets-tab-items">资产</button>
      <button class="${_tab === 'categories' ? 'active' : ''}" data-act="assets-tab-categories">分类管理</button>
      <button class="${_tab === 'trash' ? 'active' : ''}" data-act="assets-tab-trash">
        回收站${trashN ? ` (${trashN})` : ''}
      </button>
    </div>
    ${_tab === 'trash' ? '' : `<div class="between" style="margin-bottom:14px">
      <div class="muted small">${_tab === 'items'
        ? '按分类登记家当（汽车 / 房子 / 数码…），附件存到云存储的「资产管理」目录。资产数据与账本无关，不影响任何账务口径。'
        : '管理资产分类（房产 / 汽车 / 数码…），可自建。分类下还有资产时不能删除，先把资产改到别的分类。'}</div>
      <button class="btn primary" data-act="${_tab === 'items' ? 'new-asset-item' : 'new-asset-category'}">
        ${_tab === 'items' ? '新增资产' : '新增分类'}
      </button>
    </div>`}
    <div id="assets-kpis"></div>
    <div id="assets-filters"></div>
    <div id="assets-content"></div>
  `;
  paintContent();
}
