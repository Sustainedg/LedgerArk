/* ============================================================
 * 视图：电子衣柜（衣物 / 标签管理）。
 *
 * 🚨 与账本数据**完全脱钩**：衣物不是资产、入手价不生成流水。
 *    这个页面只做渲染 —— 筛选、统计、类别/状态的中文名全部由后端下发
 *    （`GET /api/wardrobe` 一个聚合读模型），前端不维护第二套映射。
 *
 * 照片：走**既有附件机制**（refType='wardrobe'），后端按 storage.engine 落到
 * 云存储默认路径下的「电子衣柜」目录。缩略图必须**带 Authorization 头**取回
 * 再转 blob URL —— `/api/attachments/{id}/view` 要鉴权，直接塞进 <img src>
 * 会 401（同源请求不带 localStorage 里的 JWT）。
 * ============================================================ */
import { API } from '../core/api.js';
import { getToken } from '../core/auth.js';
import { $, escapeHtml } from '../core/dom.js';
import { fmtAmount, fmtDate } from '../core/format.js';
import { handleError } from '../core/notify.js';
import { WARDROBE, setWARDROBE } from '../core/store.js';

/** 当前标签页：items（衣物）/ tags（标签管理）。 */
let _tab = 'items';

/** 衣物筛选条件。**导出后由 actions 就地改属性**（与 `TX_FILTER` 同一做法：
 *  改完调 `reload()` 重取，后端负责真正过滤）。 */
export const WARDROBE_FILTER = { category: '', status: '', tagId: '', keyword: '' };

/** 类别兜底（后端字典还没到时用），保证首屏不会出现空的下拉 / 药丸。 */
const FALLBACK_CATEGORIES = [
  { value: 'clothes', label: '衣服' },
  { value: 'pants', label: '裤子' },
  { value: 'shoes', label: '鞋子' },
];

const CATEGORY_EMOJI = { clothes: '👕', pants: '👖', shoes: '👟' };
const STATUS_CLASS = { in_use: 'info', idle: 'warn', retired: '' };

/** 缩略图缓存：attId -> blob URL。重取时把旧的 revoke 掉，避免内存泄漏。 */
let _thumbCache = new Map();
/** 每件衣物的附件 id 列表：itemId -> [attId]。 */
let _attIndex = new Map();

export function setWardrobeTab(tab) { _tab = tab; }

/** 供 registry 取数用（筛选条件跟着链接之外的模块状态走）。 */
export function wardrobeQuery() {
  return {
    category: WARDROBE_FILTER.category || undefined,
    status: WARDROBE_FILTER.status || undefined,
    tagId: WARDROBE_FILTER.tagId || undefined,
    keyword: WARDROBE_FILTER.keyword || undefined,
  };
}

/**
 * 按当前筛选条件重取衣柜快照并**只重画内容区**（不整页重绘）。
 *
 * 与 `views/tx.js::refreshTxList` 同一做法：筛选是**后端过滤**，前端只负责
 * 把条件发出去、把结果画回来。不做整页 `requestRender()` 是因为那会重建
 * 筛选条本身 —— 用户输到一半的搜索词会被抹掉。
 */
export async function refreshWardrobe() {
  try {
    setWARDROBE(await API.wardrobe(wardrobeQuery()));
    paintContent();
  } catch (err) { handleError(err); }
}

/* ------------------------------------------------------------
 * 照片：带鉴权头取回 -> blob URL
 * ------------------------------------------------------------ */
async function thumbUrl(attId) {
  if (_thumbCache.has(attId)) return _thumbCache.get(attId);
  try {
    const resp = await fetch(API.attachmentViewUrl(attId), {
      headers: { 'Authorization': 'Bearer ' + getToken() },
      redirect: 'follow',
    });
    if (!resp.ok) return null;
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    _thumbCache.set(attId, url);
    return url;
  } catch {
    return null;   // 读不到就当没有照片，绝不挡住整个列表渲染
  }
}

function clearThumbs() {
  for (const url of _thumbCache.values()) {
    try { URL.revokeObjectURL(url); } catch { /* ignore */ }
  }
  _thumbCache = new Map();
  _attIndex = new Map();
}

async function loadPhotos(itemIds) {
  clearThumbs();
  await Promise.all(itemIds.map(async id => {
    try {
      const list = await API.attachmentsList('wardrobe', id);
      _attIndex.set(id, (Array.isArray(list) ? list : []).map(a => a.id));
    } catch {
      _attIndex.set(id, []);
    }
  }));
  // 先摆好占位，再逐张把 blob URL 填进去（图片解码比 DOM 慢，不让它挡首屏）
  document.querySelectorAll('[data-wardrobe-photos]').forEach(host => {
    const ids = _attIndex.get(host.dataset.wardrobePhotos) || [];
    if (!ids.length) { host.innerHTML = ''; return; }
    host.innerHTML = ids.map(aid =>
      `<span class="wardrobe-photo" data-act="wardrobe-view-att" data-id="${aid}" title="点击查看大图">…</span>`).join('');
  });
  for (const [itemId, ids] of _attIndex) {
    for (const aid of ids) {
      const url = await thumbUrl(aid);
      const host = document.querySelector(`[data-wardrobe-photos="${itemId}"] [data-id="${aid}"]`);
      if (!host) continue;
      host.innerHTML = url
        ? `<img src="${url}" alt="衣物照片" style="width:100%;height:100%;object-fit:cover;border-radius:8px">`
        : '<span class="muted small">图片读取失败</span>';
    }
  }
}

/* ------------------------------------------------------------
 * 概览 KPI
 * ------------------------------------------------------------ */
function kpisHTML(stats) {
  if (!stats) return '';
  const byCat = Object.fromEntries((stats.byCategory || []).map(x => [x.value, x]));
  return `<div class="grid grid-4" style="margin-bottom:16px">
    <div class="kpi"><div class="label">衣物总数</div><div class="v grad">${stats.total ?? 0}</div>
      <div class="sub">在穿 ${(stats.byStatus || []).find(s => s.value === 'in_use')?.count ?? 0} 件</div></div>
    <div class="kpi"><div class="label">衣服</div><div class="v">${byCat.clothes?.count ?? 0}</div><div class="sub">件</div></div>
    <div class="kpi"><div class="label">裤子</div><div class="v">${byCat.pants?.count ?? 0}</div><div class="sub">件</div></div>
    <div class="kpi"><div class="label">鞋子</div><div class="v">${byCat.shoes?.count ?? 0}</div><div class="sub">入手价合计 ¥${fmtAmount(stats.totalValue ?? 0)}</div></div>
  </div>`;
}

/* ------------------------------------------------------------
 * 筛选条
 * ------------------------------------------------------------ */
function filterHTML(cats, tags) {
  const pill = (value, label) => {
    const on = WARDROBE_FILTER.category === value;
    return `<button class="badge ${on ? 'accent' : ''}" style="cursor:pointer;border:1px solid var(--border)"
      data-act="wardrobe-filter-category" data-id="${value}">${label}</button>`;
  };
  /* 两个 <select> **刻意不用 data-act**：原生下拉里 click 事件常常先于 change 触发，
     走事件委托会读到**上一个**值（选中「闲置」却按「在穿」过滤）。
     这里给 id，由 bindFilters() 直接听 change —— 与 `views/tx.js` 的筛选条同一做法。 */
  return `<div class="between" style="margin-bottom:14px;gap:10px;flex-wrap:wrap">
    <div class="row" style="gap:6px;flex-wrap:wrap">
      ${pill('', '全部')}${cats.map(c => pill(c.value, c.label)).join('')}
      <select class="select" id="wardrobe-status" style="margin-left:6px">
        <option value="">全部状态</option>
        <option value="in_use" ${WARDROBE_FILTER.status === 'in_use' ? 'selected' : ''}>在穿</option>
        <option value="idle" ${WARDROBE_FILTER.status === 'idle' ? 'selected' : ''}>闲置</option>
        <option value="retired" ${WARDROBE_FILTER.status === 'retired' ? 'selected' : ''}>已淘汰</option>
      </select>
      <select class="select" id="wardrobe-tag">
        <option value="">全部标签</option>
        ${(tags || []).map(t => `<option value="${t.id}" ${WARDROBE_FILTER.tagId === t.id ? 'selected' : ''}>${escapeHtml(t.name)}</option>`).join('')}
      </select>
    </div>
    <div class="row" style="gap:6px">
      <input class="input" id="wardrobe-search" placeholder="搜索名称 / 品牌 / 颜色（回车）"
        value="${escapeHtml(WARDROBE_FILTER.keyword)}" style="width:220px">
      <button class="btn" data-act="wardrobe-search">搜索</button>
      <button class="btn" data-act="wardrobe-reset">重置</button>
    </div>
  </div>`;
}

/**
 * 给筛选条挂事件。**每次重画筛选条之后都要重新挂**（`innerHTML` 会丢掉监听器）。
 */
function bindFilters() {
  const st = $('#wardrobe-status');
  if (st) st.addEventListener('change', () => { WARDROBE_FILTER.status = st.value; refreshWardrobe(); });
  const tg = $('#wardrobe-tag');
  if (tg) tg.addEventListener('change', () => { WARDROBE_FILTER.tagId = tg.value; refreshWardrobe(); });
  const kw = $('#wardrobe-search');
  if (kw) kw.addEventListener('keydown', e => {
    if (e.key !== 'Enter') return;
    WARDROBE_FILTER.keyword = kw.value.trim();
    refreshWardrobe();
  });
}

/* ------------------------------------------------------------
 * 衣物卡片
 * ------------------------------------------------------------ */
function itemCardHTML(item, catLabel, statusLabel) {
  const tags = (item.tagIds || [])
    .map(id => (WARDROBE.tags || []).find(t => t.id === id))
    .filter(Boolean)
    .map(t => `<span class="badge" style="border-color:${t.color};color:${t.color}">${escapeHtml(t.name)}</span>`)
    .join(' ');
  const attrs = [item.color, item.brand, item.size].filter(Boolean).join(' · ');
  const price = item.priceMinor
    ? `<span class="muted small">入手价 ¥${fmtAmount(item.price)}</span>` : '';
  const acquired = item.acquiredAt ? `<span class="muted small">入手 ${fmtDate(item.acquiredAt)}</span>` : '';
  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">
          ${CATEGORY_EMOJI[item.category] || '🧺'} ${escapeHtml(item.name)}
        </div>
        <div class="muted small">
          <span class="badge">${escapeHtml(catLabel)}</span>
          <span class="badge ${STATUS_CLASS[item.status] || ''}">${escapeHtml(statusLabel)}</span>
        </div>
      </div>
      <div class="row" style="gap:4px">
        <button class="iconbtn" data-act="edit-wardrobe-item" data-id="${item.id}" title="编辑">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
        </button>
        <button class="iconbtn" data-act="del-wardrobe-item" data-id="${item.id}" title="删除">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
        </button>
      </div>
    </div>
    <div data-wardrobe-photos="${item.id}" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px"></div>
    ${attrs ? `<div class="muted small" style="margin-bottom:6px">${escapeHtml(attrs)}</div>` : ''}
    ${tags ? `<div class="row" style="gap:4px;flex-wrap:wrap;margin-bottom:6px">${tags}</div>` : ''}
    ${item.note ? `<div class="muted small" style="margin-bottom:6px;white-space:pre-wrap">${escapeHtml(item.note)}</div>` : ''}
    <div class="row" style="gap:10px;flex-wrap:wrap">${price}${acquired}</div>
  </div>`;
}

function renderItems() {
  const data = WARDROBE || {};
  const cats = (data.categories && data.categories.length) ? data.categories : FALLBACK_CATEGORIES;
  const catLabel = v => (cats.find(c => c.value === v) || {}).label || v;
  const statusLabel = v => ((data.statuses || []).find(s => s.value === v) || {}).label || v;

  $('#wardrobe-filters').innerHTML = filterHTML(cats, data.tags || []);
  bindFilters();
  $('#wardrobe-kpis').innerHTML = kpisHTML(data.stats);

  const items = data.items || [];
  if (!items.length) {
    $('#wardrobe-content').innerHTML =
      '<div class="empty">还没有衣物，<a data-act="new-wardrobe-item" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#wardrobe-content').innerHTML =
    `<div class="grid grid-3">${items.map(i => itemCardHTML(i, catLabel(i.category), statusLabel(i.status))).join('')}</div>`;
  loadPhotos(items.map(i => i.id)).catch(() => { /* 照片失败不影响列表 */ });
}

/* ------------------------------------------------------------
 * 标签管理
 * ------------------------------------------------------------ */
function tagCardHTML(t) {
  const usage = t.usageCount ?? 0;
  return `<div class="card">
    <div class="between">
      <div>
        <div style="font-weight:700;font-size:15px;display:flex;align-items:center;gap:8px">
          <span style="display:inline-block;width:12px;height:12px;border-radius:50%;background:${t.color}"></span>
          ${escapeHtml(t.name)}
        </div>
        <div class="muted small">${usage ? `${usage} 件衣物在用` : '暂未被使用'} · 排序 ${t.sort ?? 0}</div>
      </div>
      <div class="row" style="gap:4px">
        <button class="iconbtn" data-act="edit-wardrobe-tag" data-id="${t.id}" title="编辑">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
        </button>
        <button class="iconbtn" data-act="del-wardrobe-tag" data-id="${t.id}" title="删除">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
        </button>
      </div>
    </div>
  </div>`;
}

function renderTags() {
  const tags = (WARDROBE || {}).tags || [];
  /* 标签页没有筛选条（标签一共就几个，再筛反而是负担）—— 清掉上一屏留下的输入框，
     否则切回来会看见一排「能点但没反应」的控件。KPI 保留，切换时数字不跳。 */
  $('#wardrobe-filters').innerHTML = '';
  $('#wardrobe-kpis').innerHTML = kpisHTML((WARDROBE || {}).stats);
  if (!tags.length) {
    $('#wardrobe-content').innerHTML =
      '<div class="empty">还没有标签，<a data-act="new-wardrobe-tag" style="cursor:pointer">新增一个</a></div>';
    return;
  }
  $('#wardrobe-content').innerHTML = `<div class="grid grid-2">${tags.map(tagCardHTML).join('')}</div>`;
}

/** 按当前标签页画内容区（`items` / `tags` 两屏共用）。
 *
 *  这个函数也被 `refreshWardrobe()` 调用，而那一份可能在**用户已经切到别的视图之后**
 *  才回来（接口慢 / 用户手快）—— 此时页面骨架已经不在了，`$()` 全是 null。
 *  所以先检查锚点存在，不存在就直接返回，不要往 null 上写 innerHTML。 */
function paintContent() {
  if (!$('#wardrobe-content')) return;
  if (_tab === 'items') renderItems();
  else renderTags();
}

/* ------------------------------------------------------------
 * 外壳
 * ------------------------------------------------------------ */
export function renderWardrobe(view) {
  view.innerHTML = `
    <div class="tabs" style="margin-bottom:14px">
      <button class="${_tab === 'items' ? 'active' : ''}" data-act="wardrobe-tab-items">衣物</button>
      <button class="${_tab === 'tags' ? 'active' : ''}" data-act="wardrobe-tab-tags">标签管理</button>
    </div>
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">${_tab === 'items'
        ? '按 衣服 / 裤子 / 鞋子 归档衣物，照片存到云存储的「电子衣柜」目录。衣物数据与账本无关，不影响任何账务口径。'
        : '给衣物打季节标签（秋装 / 冬装 / 夏装），也可以自建。删标签只解除关联，不会删衣物。'}</div>
      <button class="btn primary" data-act="${_tab === 'items' ? 'new-wardrobe-item' : 'new-wardrobe-tag'}">
        ${_tab === 'items' ? '新增衣物' : '新增标签'}
      </button>
    </div>
    <div id="wardrobe-kpis"></div>
    <div id="wardrobe-filters"></div>
    <div id="wardrobe-content"></div>
  `;
  paintContent();
}
