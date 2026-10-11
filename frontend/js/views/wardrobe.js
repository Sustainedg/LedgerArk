/* ============================================================
 * 视图：电子衣柜（衣橱 / 搭配 / 衣柜专属设置）。
 *
 * 🚨 与账本数据**完全脱钩**：衣物不是资产。这个页面只做渲染 —— 筛选、统计、
 *    槽位/季节/状态的中文名全部由后端下发（`GET /api/wardrobe` 一个聚合读模型），
 *    前端不维护第二套映射。
 *
 * 衣橱模型（2026-10-11 网格陈列法）：一张照片 = 一张衣物卡片。槽位五分：
 * 上装 / 下装 / 外套 / 鞋子 / 配饰（服装 = 上装 + 下装 + 外套）。衣橱页按
 * 「服装 / 鞋子 / 配饰」三大组分区、组内按槽位分节；搭配页是**网格陈列框**：
 * 左列上装 / 下装同宽对齐、中列外套贯通两行、右列鞋子 + 配饰竖排各占半高。
 * （2026-10-11 下午改版：三等列；照片 object-fit:contain 完整显示不裁剪。）
 *
 * 「类型管理」不在标签页里 —— 它在**衣柜专属设置页**（点上传按钮旁的 ⚙ 进入，
 * 2026-10-11）：这是衣柜模块自己的设置页，不是全局设置中心，除了类型目录
 * 还管「照片统一规格」（上传自动抠图 + 统一尺寸，规格存在后端 settings）。
 *
 * 照片：走**既有附件机制**（refType='wardrobe'），后端按 storage.engine 落到
 * 云存储默认路径下的「电子衣柜」目录。缩略图必须**带 Authorization 头**取回
 * 再转 blob URL —— `/api/attachments/{id}/view` 要鉴权，直接塞进 <img src>
 * 会 401（同源请求不带 localStorage 里的 JWT）。
 * ============================================================ */
import { API } from '../core/api.js';
import { getToken } from '../core/auth.js';
import { $, escapeHtml } from '../core/dom.js';
import { handleError } from '../core/notify.js';
import { WARDROBE, setWARDROBE } from '../core/store.js';

/** 当前页面：items（衣橱）/ outfits（搭配）/ settings（衣柜专属设置）。 */
let _tab = 'items';

/** 衣物筛选条件。**导出后由 actions 就地改属性**（与 `TX_FILTER` 同一做法：
 *  改完调 `refreshWardrobe()` 重取，后端负责真正过滤）。 */
export const WARDROBE_FILTER = { slot: '', season: '', status: '', keyword: '' };

/** 槽位兜底（后端字典还没到时用），保证首屏不会出现空的分区。 */
const FALLBACK_SLOTS = [
  { value: 'top', label: '上装', group: 'clothing' },
  { value: 'bottom', label: '下装', group: 'clothing' },
  { value: 'coat', label: '外套', group: 'clothing' },
  { value: 'shoes', label: '鞋子', group: 'shoes' },
  { value: 'accessory', label: '配饰', group: 'accessory' },
];
const FALLBACK_GROUPS = [
  { value: 'clothing', label: '服装' },
  { value: 'shoes', label: '鞋子' },
  { value: 'accessory', label: '配饰' },
];
const FALLBACK_SEASONS = [
  { value: 'spring', label: '春' }, { value: 'summer', label: '夏' },
  { value: 'autumn', label: '秋' }, { value: 'winter', label: '冬' },
];

const SLOT_EMOJI = { top: '👕', bottom: '👖', coat: '🧥', shoes: '👟', accessory: '🧣' };
const STATUS_CLASS = { in_use: 'info', idle: 'warn', retired: '' };

/** 缩略图缓存：attId -> blob URL。重取时把旧的 revoke 掉，避免内存泄漏。 */
let _thumbCache = new Map();
/** 每件衣物的附件 id 列表：itemId -> [attId]。 */
let _attIndex = new Map();

export function setWardrobeTab(tab) { _tab = tab; }

/* ------------------------------------------------------------
 * 封面缩略图辅助（导出给搭配编辑器的照片菜单用）。
 *
 * 与下面 loadPhotos 的 `_thumbCache` 刻意**分开缓存**：loadPhotos 每次重画
 * 列表都会 revoke 全部旧 blob URL，如果菜单照片共用那份缓存，后台一次列表
 * 刷新就会把弹窗里的照片全部撤掉。这份缓存只在衣物变化时整体作废。
 * ------------------------------------------------------------ */
const _coverCache = new Map();   // itemId -> blobURL | null（null = 确实没照片，别反复请求）
const _coverPending = new Map(); // itemId -> Promise（同一 item 并发请求只打一次）

export function clearWardrobeCoverCache() {
  for (const url of _coverCache.values()) {
    if (url) { try { URL.revokeObjectURL(url); } catch { /* ignore */ } }
  }
  _coverCache.clear();
  _coverPending.clear();
}

/** 取一件衣物的封面 blob URL；没有照片返回 null（结果缓存，不重复打接口）。 */
export function wardrobeCoverUrl(itemId) {
  if (!itemId) return Promise.resolve(null);
  if (_coverCache.has(itemId)) return Promise.resolve(_coverCache.get(itemId));
  if (_coverPending.has(itemId)) return _coverPending.get(itemId);
  const p = (async () => {
    let url = null;
    try {
      const list = await API.attachmentsList('wardrobe', itemId);
      const first = (Array.isArray(list) ? list : [])[0];
      if (first) url = await thumbUrl(first.id);
    } catch { /* 读不到就当没有照片 */ }
    _coverCache.set(itemId, url);
    _coverPending.delete(itemId);
    return url;
  })();
  _coverPending.set(itemId, p);
  return p;
}

/** 供 registry 取数用（筛选条件跟着链接之外的模块状态走）。 */
export function wardrobeQuery() {
  return {
    slot: WARDROBE_FILTER.slot || undefined,
    season: WARDROBE_FILTER.season || undefined,
    status: WARDROBE_FILTER.status || undefined,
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
    clearWardrobeCoverCache();   // 衣物可能刚被编辑过，封面缓存整体作废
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

/** 批量取衣物照片。`cover` 模式只取每件的第一张（衣橱卡片封面）。 */
async function loadPhotos(itemIds, { cover = false } = {}) {
  clearThumbs();
  await Promise.all(itemIds.map(async id => {
    try {
      const list = await API.attachmentsList('wardrobe', id);
      let ids = (Array.isArray(list) ? list : []).map(a => a.id);
      if (cover) ids = ids.slice(0, 1);
      _attIndex.set(id, ids);
    } catch {
      _attIndex.set(id, []);
    }
  }));
  // 先摆好占位，再逐张把 blob URL 填进去（图片解码比 DOM 慢，不让它挡首屏）
  document.querySelectorAll('[data-wardrobe-photos]').forEach(host => {
    const ids = _attIndex.get(host.dataset.wardrobePhotos) || [];
    host.innerHTML = ids.length
      ? ids.map(aid =>
          `<span class="wardrobe-photo${cover ? ' cover' : ''}" data-act="wardrobe-view-att" data-id="${aid}" title="点击查看大图">…</span>`).join('')
      : `<span class="wardrobe-photo-empty">${escapeHtml(host.dataset.wardrobeEmoji || '🧺')}</span>`;
  });
  for (const [itemId, ids] of _attIndex) {
    for (const aid of ids) {
      const url = await thumbUrl(aid);
      const host = document.querySelector(`[data-wardrobe-photos="${itemId}"] [data-id="${aid}"]`);
      if (!host) continue;
      host.innerHTML = url
        ? `<img src="${url}" alt="衣物照片" style="width:100%;height:100%;object-fit:contain;background:#fff;border-radius:8px">`
        : '<span class="muted small">图片读取失败</span>';
    }
  }
}

/* ------------------------------------------------------------
 * 概览 KPI
 * ------------------------------------------------------------ */
function kpisHTML(stats) {
  if (!stats) return '';
  const bySlot = Object.fromEntries((stats.bySlot || []).map(x => [x.value, x]));
  const cell = (label, slot, emoji) => `
    <div class="kpi"><div class="label">${emoji} ${label}</div>
      <div class="v">${bySlot[slot]?.count ?? 0}</div><div class="sub">件</div></div>`;
  return `<div class="grid" style="grid-template-columns:repeat(6,1fr);margin-bottom:16px">
    <div class="kpi"><div class="label">衣物总数</div><div class="v grad">${stats.total ?? 0}</div>
      <div class="sub">在穿 ${(stats.byStatus || []).find(s => s.value === 'in_use')?.count ?? 0} 件</div></div>
    ${cell('上装', 'top', '👕')}
    ${cell('下装', 'bottom', '👖')}
    ${cell('外套', 'coat', '🧥')}
    ${cell('鞋子', 'shoes', '👟')}
    ${cell('配饰', 'accessory', '🧣')}
  </div>`;
}

/* ------------------------------------------------------------
 * 筛选条（衣橱页）
 * ------------------------------------------------------------ */
function filterHTML() {
  const data = WARDROBE || {};
  const slots = (data.slots && data.slots.length) ? data.slots : FALLBACK_SLOTS;
  const seasons = (data.seasons && data.seasons.length) ? data.seasons : FALLBACK_SEASONS;
  const pill = (value, label) => {
    const on = WARDROBE_FILTER.slot === value;
    return `<button class="badge ${on ? 'accent' : ''}" style="cursor:pointer;border:1px solid var(--border)"
      data-act="wardrobe-filter-slot" data-id="${value}">${label}</button>`;
  };
  /* 两个 <select> **刻意不用 data-act**：原生下拉里 click 事件常常先于 change 触发，
     走事件委托会读到**上一个**值。这里给 id，由 bindFilters() 直接听 change ——
     与 `views/tx.js` 的筛选条同一做法。 */
  return `<div class="between" style="margin-bottom:14px;gap:10px;flex-wrap:wrap">
    <div class="row" style="gap:6px;flex-wrap:wrap">
      ${pill('', '全部')}${slots.map(c => pill(c.value, c.label)).join('')}
      <select class="select" id="wardrobe-season" style="margin-left:6px">
        <option value="">全部季节</option>
        ${seasons.map(s => `<option value="${s.value}" ${WARDROBE_FILTER.season === s.value ? 'selected' : ''}>${escapeHtml(s.label)}季</option>`).join('')}
      </select>
      <select class="select" id="wardrobe-status">
        <option value="">全部状态</option>
        ${(data.statuses || []).map(s => `<option value="${s.value}" ${WARDROBE_FILTER.status === s.value ? 'selected' : ''}>${escapeHtml(s.label)}</option>`).join('')}
      </select>
    </div>
    <div class="row" style="gap:6px">
      <input class="input" id="wardrobe-search" placeholder="搜索名称 / 材质 / 存储位置 / 备注（回车）"
        value="${escapeHtml(WARDROBE_FILTER.keyword)}" style="width:240px">
      <button class="btn" data-act="wardrobe-search">搜索</button>
      <button class="btn" data-act="wardrobe-reset">重置</button>
    </div>
  </div>`;
}

/**
 * 给筛选条挂事件。**每次重画筛选条之后都要重新挂**（`innerHTML` 会丢掉监听器）。
 */
function bindFilters() {
  const se = $('#wardrobe-season');
  if (se) se.addEventListener('change', () => { WARDROBE_FILTER.season = se.value; refreshWardrobe(); });
  const st = $('#wardrobe-status');
  if (st) st.addEventListener('change', () => { WARDROBE_FILTER.status = st.value; refreshWardrobe(); });
  const kw = $('#wardrobe-search');
  if (kw) kw.addEventListener('keydown', e => {
    if (e.key !== 'Enter') return;
    WARDROBE_FILTER.keyword = kw.value.trim();
    refreshWardrobe();
  });
}

/* ------------------------------------------------------------
 * 衣橱页：按 大组(服装/鞋子/配饰) → 槽位(上装/下装/…) 分节的卡片墙。
 * 缩略图刻意做小（2026-10-11）：5 列栅格 + 1:1 照片区 —— 衣橱是「逛」的，
 * 一屏能看到越多件越好，大图交给点开大图。
 * ------------------------------------------------------------ */
function seasonBadges(item, seasonsDict) {
  return (item.seasons || [])
    .map(s => `<span class="badge">${escapeHtml(seasonsDict[s] || s)}季</span>`)
    .join(' ');
}

function itemCardHTML(item, statusLabel, seasonsDict) {
  const emoji = SLOT_EMOJI[item.slot] || '🧺';
  const title = item.name || item.typeName || '未命名';
  const badges = [
    item.typeName ? `<span class="badge accent">${escapeHtml(item.typeName)}</span>` : '',
    seasonBadges(item, seasonsDict),
    `<span class="badge ${STATUS_CLASS[item.status] || ''}">${escapeHtml(statusLabel)}</span>`,
  ].filter(Boolean).join(' ');
  const loc = item.storageLocation ? `<div class="muted small">📍 ${escapeHtml(item.storageLocation)}</div>` : '';
  const mat = item.material ? `<span class="muted small">${escapeHtml(item.material)}</span>` : '';
  return `<div class="card">
    <div data-wardrobe-photos="${item.id}" data-wardrobe-emoji="${emoji}"
      style="width:100%;aspect-ratio:1/1;display:flex;gap:6px;margin-bottom:8px"></div>
    <div class="between" style="margin-bottom:6px">
      <div style="font-weight:700;font-size:15px">${emoji} ${escapeHtml(title)}</div>
      <div class="row" style="gap:4px">
        <button class="iconbtn" data-act="edit-wardrobe-item" data-id="${item.id}" title="编辑">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
        </button>
        <button class="iconbtn" data-act="del-wardrobe-item" data-id="${item.id}" title="删除">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
        </button>
      </div>
    </div>
    <div class="row" style="gap:4px;flex-wrap:wrap;margin-bottom:6px">${badges}</div>
    ${mat ? `<div class="muted small" style="margin-bottom:4px">${mat}</div>` : ''}
    ${loc}
    ${item.note ? `<div class="muted small" style="margin-top:4px;white-space:pre-wrap">${escapeHtml(item.note)}</div>` : ''}
  </div>`;
}

function renderItems() {
  const data = WARDROBE || {};
  const slots = (data.slots && data.slots.length) ? data.slots : FALLBACK_SLOTS;
  const groups = (data.groups && data.groups.length) ? data.groups : FALLBACK_GROUPS;
  const seasonsDict = Object.fromEntries((data.seasons || FALLBACK_SEASONS).map(s => [s.value, s.label]));
  const statusLabel = v => ((data.statuses || []).find(s => s.value === v) || {}).label || v;

  $('#wardrobe-filters').innerHTML = filterHTML();
  bindFilters();
  $('#wardrobe-kpis').innerHTML = kpisHTML(data.stats);

  const items = data.items || [];
  if (!items.length) {
    $('#wardrobe-content').innerHTML =
      '<div class="empty">衣柜还是空的，<a data-act="new-wardrobe-item" style="cursor:pointer">上传第一张照片</a></div>';
    return;
  }

  // 按 大组 → 槽位 分节：服装（上装 / 下装）→ 鞋子 → 配饰
  const bySlot = Object.fromEntries(slots.map(s => [s.value, []]));
  for (const it of items) (bySlot[it.slot] || (bySlot[it.slot] = [])).push(it);
  const sections = [];
  for (const g of groups) {
    const groupSlots = slots.filter(s => (s.group || '') === g.value);
    for (const s of groupSlots) {
      const list = bySlot[s.value] || [];
      if (!list.length) continue;
      sections.push(`
        <div style="margin-bottom:18px">
          <div class="muted small" style="margin-bottom:8px;font-weight:700">
            ${g.label} · ${s.label}（${list.length}）</div>
          <div class="grid grid-5">${list.map(i => itemCardHTML(i, statusLabel(i.status), seasonsDict)).join('')}</div>
        </div>`);
    }
  }
  $('#wardrobe-content').innerHTML = sections.join('') ||
    '<div class="empty">当前筛选条件下没有衣物</div>';
  loadPhotos(items.map(i => i.id), { cover: true }).catch(() => { /* 照片失败不影响列表 */ });
}

/* ------------------------------------------------------------
 * 搭配页：**网格陈列法**（2026-10-11）。
 *
 *   ┌───────┬──────┬──────┐
 *   │  上装  │      │ 鞋子 │   左列：上装 / 下装 **同宽对齐**（一一对应，
 *   ├───────┤ 外套 ├──────┤   2026-10-11 下午起上装不再偏宽）；
 *   │  下装  │      │ 配饰 │   中列：外套贯通两行；右列：鞋子（上）+ 配饰（下）
 *   └───────┴──────┴──────┘   各占半高，正好与左列两行对齐。
 *
 * 格子尺寸固定（行高 190px，卡片整体拉长），照片 object-fit:contain
 * **完整显示不裁剪**（白底垫色）—— 衣物照统一 800×800 白底正方形，
 * contain 在同宽格里恰好铺满，老照片（非正方形）也能看全。
 * ------------------------------------------------------------ */
/** 网格陈列框的固定格子（陈列形状由 CSS grid-template-areas 定义）。 */
const OUTFIT_CELLS = [
  { key: 'top', label: '上装', emoji: '👕', area: 'top' },
  { key: 'bottom', label: '下装', emoji: '👖', area: 'bottom' },
  { key: 'shoes', label: '鞋子', emoji: '👟', area: 'shoes' },
  { key: 'coat', label: '外套', emoji: '🧥', area: 'coat' },
];

/** 陈列框里的一个格子：有衣物 → 照片填满 + 角标；空 → 浅虚线 + 槽位名兜底。 */
function outfitCellHTML(cell, item) {
  if (item) {
    return `<div class="wo-cell" style="grid-area:${cell.area}">
      <div class="wo-cell-media" data-wardrobe-photos="${item.id}" data-wardrobe-emoji="${cell.emoji}"></div>
      <span class="wo-cell-tag">${cell.label}</span>
    </div>`;
  }
  return `<div class="wo-cell empty" style="grid-area:${cell.area}">
    <span class="wo-cell-empty">${cell.emoji}<i>${cell.label}</i></span>
  </div>`;
}

/** 配饰格（右列下方）：0~N 枚小缩略图平铺；没有配饰画空格兜底。 */
function outfitAccCellHTML(accs) {
  if (!accs.length) {
    return `<div class="wo-cell empty" style="grid-area:acc">
      <span class="wo-cell-empty">🧣<i>配饰</i></span>
    </div>`;
  }
  return `<div class="wo-cell acc" style="grid-area:acc">
    <div class="wo-acc-list">${accs.map(a => `
      <span class="wo-acc-thumb" data-wardrobe-photos="${a.id}" data-wardrobe-emoji="🧣"
        title="${escapeHtml(a.name || a.typeName || '配饰')}"></span>`).join('')}</div>
    <span class="wo-cell-tag">配饰 ${accs.length}</span>
  </div>`;
}

function outfitCardHTML(o) {
  const accs = o.accessories || [];
  const cells = OUTFIT_CELLS.map(c => outfitCellHTML(c, o[c.key])).join('')
    + outfitAccCellHTML(accs);
  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div style="font-weight:700;font-size:15px">👗 ${escapeHtml(o.name)}</div>
      <div class="row" style="gap:4px">
        <button class="iconbtn" data-act="edit-wardrobe-outfit" data-id="${o.id}" title="编辑">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
        </button>
        <button class="iconbtn" data-act="del-wardrobe-outfit" data-id="${o.id}" title="删除">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
        </button>
      </div>
    </div>
    <div class="wo-grid">${cells}</div>
    ${o.note ? `<div class="muted small" style="margin-top:8px;white-space:pre-wrap">${escapeHtml(o.note)}</div>` : ''}
  </div>`;
}

function renderOutfits() {
  const outfits = (WARDROBE || {}).outfits || [];
  $('#wardrobe-filters').innerHTML = '';
  $('#wardrobe-kpis').innerHTML = kpisHTML((WARDROBE || {}).stats);
  if (!outfits.length) {
    $('#wardrobe-content').innerHTML =
      '<div class="empty">还没有搭配，<a data-act="new-wardrobe-outfit" style="cursor:pointer">新建一个网格陈列</a></div>';
    return;
  }
  $('#wardrobe-content').innerHTML =
    `<div class="grid grid-2">${outfits.map(outfitCardHTML).join('')}</div>`;
  // 四个位置 + 配饰的封面（空格子没有 data-wardrobe-photos 命中，selector 直接跳过）
  const ids = outfits.flatMap(o =>
    [o.top, o.bottom, o.shoes, o.coat, ...(o.accessories || [])].filter(Boolean).map(x => x.id));
  loadPhotos(ids, { cover: true }).catch(() => { /* 照片失败不影响列表 */ });
}

/* ------------------------------------------------------------
 * 类型目录：挂在槽位下的用户自建目录。
 * 🚨 2026-10-11 起不再是一个标签页 —— 迁入**衣柜专属设置页**（renderSettings），
 *    typesHTML() 抽出来供设置页复用。
 * ------------------------------------------------------------ */
function typeCardHTML(t, slotLabel) {
  const usage = t.usageCount ?? 0;
  return `<div class="card">
    <div class="between">
      <div>
        <div style="font-weight:700;font-size:15px">${SLOT_EMOJI[t.slot] || '🧺'} ${escapeHtml(t.name)}</div>
        <div class="muted small">${escapeHtml(slotLabel)} · ${usage ? `${usage} 件衣物在用` : '暂未被使用'} · 排序 ${t.sort ?? 0}</div>
      </div>
      <div class="row" style="gap:4px">
        <button class="iconbtn" data-act="edit-wardrobe-type" data-id="${t.id}" title="编辑">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
        </button>
        <button class="iconbtn" data-act="del-wardrobe-type" data-id="${t.id}" title="删除">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
        </button>
      </div>
    </div>
  </div>`;
}

/** 类型目录区块（设置页里的一节）。空态也在这里兜底。 */
function typesHTML() {
  const data = WARDROBE || {};
  const slots = (data.slots && data.slots.length) ? data.slots : FALLBACK_SLOTS;
  const slotLabel = v => (slots.find(s => s.value === v) || {}).label || v;
  const types = data.types || [];
  if (!types.length) {
    return '<div class="empty">还没有类型，<a data-act="new-wardrobe-type" style="cursor:pointer">新增一个</a>（如 T恤 / 衬衫 / 运动鞋）</div>';
  }
  // 按槽位分组展示（上装下的类型、下装下的类型……）
  const sections = slots.map(s => {
    const list = types.filter(t => t.slot === s.value);
    if (!list.length) return '';
    return `<div style="margin-bottom:16px">
      <div class="muted small" style="margin-bottom:8px;font-weight:700">${s.label}（${list.length}）</div>
      <div class="grid grid-2">${list.map(t => typeCardHTML(t, s.label)).join('')}</div>
    </div>`;
  }).join('');
  return sections || '<div class="empty">还没有类型</div>';
}

/* ------------------------------------------------------------
 * 衣柜专属设置页（2026-10-11）
 *
 * 只属于电子衣柜 —— 入口是上传按钮旁的 ⚙ 按钮，**不是全局设置中心**。
 * 两块内容：① 照片统一规格（上传自动抠图 + 统一为正方形白底，规格存后端
 * settings，`GET/PUT /api/wardrobe/settings`）；② 类型管理（原标签页迁入）。
 * ------------------------------------------------------------ */
function renderSettings() {
  $('#wardrobe-filters').innerHTML = '';
  $('#wardrobe-kpis').innerHTML = '';
  $('#wardrobe-content').innerHTML = `
    <div class="card" style="margin-bottom:16px">
      <div style="font-weight:700;font-size:15px;margin-bottom:6px">📐 照片统一规格</div>
      <div class="muted small" style="margin-bottom:10px">新上传的照片会自动抠图（纯色背景拍摄效果最好）并缩放为统一尺寸的正方形白底。只对之后上传的照片生效，已上传的不重处理。</div>
      <div class="row" style="gap:14px;flex-wrap:wrap;align-items:flex-end">
        <div class="field" style="margin:0">
          <label>规格边长（px，256~2000）</label>
          <input class="input num" type="number" id="ws-size" min="256" max="2000" step="32" style="width:150px">
        </div>
        <label style="cursor:pointer;display:inline-flex;align-items:center;gap:6px;padding:9px 0">
          <input type="checkbox" id="ws-matting"> 自动抠图
        </label>
        <button class="btn primary" data-act="wardrobe-save-settings">保存设置</button>
      </div>
    </div>
    <div class="between" style="margin-bottom:10px">
      <div style="font-weight:700;font-size:15px">🏷 类型管理</div>
      <button class="btn" data-act="new-wardrobe-type">新增类型</button>
    </div>
    ${typesHTML()}
  `;
  /* 回显当前规格 —— 失败就留空，保存时后端会兜默认值 */
  API.wardrobeSettings().then(conf => {
    const sizeEl = $('#ws-size'); if (sizeEl) sizeEl.value = conf.photoSize ?? 800;
    const matEl = $('#ws-matting'); if (matEl) matEl.checked = !!conf.photoMatting;
  }).catch(() => { /* 字典没到不挡渲染 */ });
}

/** 按当前标签页画内容区（`items` / `outfits` / `types` 三屏共用）。
 *
 *  这个函数也被 `refreshWardrobe()` 调用，而那一份可能在**用户已经切到别的视图之后**
 *  才回来（接口慢 / 用户手快）—— 此时页面骨架已经不在了，`$()` 全是 null。
 *  所以先检查锚点存在，不存在就直接返回，不要往 null 上写 innerHTML。 */
function paintContent() {
  if (!$('#wardrobe-content')) return;
  if (_tab === 'outfits') renderOutfits();
  else if (_tab === 'settings') renderSettings();
  else renderItems();
}

/* ------------------------------------------------------------
 * 外壳：标签页只有 衣橱 / 搭配 两个 —— 设置走 ⚙ 按钮进入独立页面。
 * ------------------------------------------------------------ */
export function renderWardrobe(view) {
  const isSettings = _tab === 'settings';
  const hints = {
    items: '按 上装 / 下装 / 外套 / 鞋子 / 配饰 归档衣物：上传一张照片、填好类型 / 材质 / 季节 / 存储位置。照片自动抠图并统一为正方形白底，存到云存储的「电子衣柜」目录，数据与账本无关。',
    outfits: '网格陈列法：左列上装 / 下装同宽对齐，中列外套贯通，右列鞋子 + 配饰竖排。照片完整显示不裁剪。点格子在右侧照片菜单里挑衣物，删衣物会自动从搭配里摘掉，搭配本身不会消失。',
    settings: '衣柜专属设置：照片统一规格与类型目录都在这里，只作用于电子衣柜 —— 不是全局设置中心。',
  };
  const btn = { items: '上传衣物', outfits: '新建搭配' };
  const act = { items: 'new-wardrobe-item', outfits: 'new-wardrobe-outfit' };
  view.innerHTML = `
    <div class="tabs" style="margin-bottom:14px">
      <button class="${_tab === 'items' ? 'active' : ''}" data-act="wardrobe-tab-items">衣橱</button>
      <button class="${_tab === 'outfits' ? 'active' : ''}" data-act="wardrobe-tab-outfits">搭配</button>
    </div>
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">${hints[_tab] || ''}</div>
      <div class="row" style="gap:6px">
        ${isSettings
          ? `<button class="btn" data-act="wardrobe-back">← 返回衣橱</button>`
          : `<button class="iconbtn" data-act="wardrobe-open-settings" title="衣柜设置">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
            </button>
            <button class="btn primary" data-act="${act[_tab] || 'new-wardrobe-item'}">${btn[_tab] || '上传衣物'}</button>`}
      </div>
    </div>
    <div id="wardrobe-kpis"></div>
    <div id="wardrobe-filters"></div>
    <div id="wardrobe-content"></div>
  `;
  paintContent();
}
