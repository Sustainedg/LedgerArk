/* ============================================================
 * 视图：电子衣柜（相册 / 搭配 / 类型管理）。
 *
 * 🚨 与账本数据**完全脱钩**：衣物不是资产。这个页面只做渲染 —— 筛选、统计、
 *    槽位/季节/状态的中文名全部由后端下发（`GET /api/wardrobe` 一个聚合读模型），
 *    前端不维护第二套映射。
 *
 * 相册模型（2026-10-11 网格陈列法）：一张照片 = 一张衣物卡片。槽位五分：
 * 上装 / 下装 / 外套 / 鞋子 / 配饰（服装 = 上装 + 下装 + 外套）。相册页按
 * 「服装 / 鞋子 / 配饰」三大组分区、组内按槽位分节；搭配页是**网格陈列框**：
 * 上面一行上装、下面一行下装 + 鞋子、右侧一列外套、右下角配饰。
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

/** 当前标签页：items（相册）/ outfits（搭配）/ types（类型管理）。 */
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

/** 批量取衣物照片。`cover` 模式只取每件的第一张（相册卡片封面）。 */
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
 * 筛选条（相册页）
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
 * 相册页：按 大组(服装/鞋子/配饰) → 槽位(上装/下装/…) 分节的卡片墙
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
      style="width:100%;aspect-ratio:4/3;display:flex;gap:6px;margin-bottom:8px"></div>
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
          <div class="grid grid-3">${list.map(i => itemCardHTML(i, statusLabel(i.status), seasonsDict)).join('')}</div>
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
 *   ┌────────────┬──────┐
 *   │   上装      │      │
 *   ├─────┬──────┤ 外套 │   左区 2×2：上装占顶行整行；下装 + 鞋子占底行
 *   │ 下装 │ 鞋子 │      │   右列：外套（上）+ 配饰（右下角）
 *   ├─────┴──────┼──────┤
 *   │            │ 配饰 │   空格子画浅虚线兜底 —— 陈列框永远保持同一形状
 *   └────────────┴──────┘
 *
 * 格子尺寸固定（行高 118px），照片 object-fit:cover 填满 —— 不再让一张照片
 * 撑爆整张卡片（上一版 aspect-ratio:1 的教训）。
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

/** 右下角配饰格：0~N 枚小缩略图平铺；没有配饰画空格兜底。 */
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
 * 类型管理页：挂在槽位下的用户自建目录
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

function renderTypes() {
  const data = WARDROBE || {};
  const slots = (data.slots && data.slots.length) ? data.slots : FALLBACK_SLOTS;
  const slotLabel = v => (slots.find(s => s.value === v) || {}).label || v;
  const types = data.types || [];
  $('#wardrobe-filters').innerHTML = '';
  $('#wardrobe-kpis').innerHTML = kpisHTML(data.stats);
  if (!types.length) {
    $('#wardrobe-content').innerHTML =
      '<div class="empty">还没有类型，<a data-act="new-wardrobe-type" style="cursor:pointer">新增一个</a>（如 T恤 / 衬衫 / 运动鞋）</div>';
    return;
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
  $('#wardrobe-content').innerHTML = sections ||
    '<div class="empty">还没有类型</div>';
}

/** 按当前标签页画内容区（`items` / `outfits` / `types` 三屏共用）。
 *
 *  这个函数也被 `refreshWardrobe()` 调用，而那一份可能在**用户已经切到别的视图之后**
 *  才回来（接口慢 / 用户手快）—— 此时页面骨架已经不在了，`$()` 全是 null。
 *  所以先检查锚点存在，不存在就直接返回，不要往 null 上写 innerHTML。 */
function paintContent() {
  if (!$('#wardrobe-content')) return;
  if (_tab === 'outfits') renderOutfits();
  else if (_tab === 'types') renderTypes();
  else renderItems();
}

/* ------------------------------------------------------------
 * 外壳
 * ------------------------------------------------------------ */
export function renderWardrobe(view) {
  const hints = {
    items: '按 上装 / 下装 / 外套 / 鞋子 / 配饰 归档衣物：上传一张照片、填好类型 / 材质 / 季节 / 存储位置。照片存到云存储的「电子衣柜」目录，数据与账本无关。',
    outfits: '网格陈列法：上装一行、下装 + 鞋子一行、右侧外套、右下角配饰。点格子在右侧照片菜单里挑衣物，删衣物会自动从搭配里摘掉，搭配本身不会消失。',
    types: '类型挂在槽位下（上装里的 T恤 / 衬衫、外套里的风衣 / 羽绒服、鞋子里的运动鞋 / 皮鞋……）。删除类型前要先清掉用它衣物。',
  };
  const btn = { items: '上传衣物', outfits: '新建搭配', types: '新增类型' };
  const act = { items: 'new-wardrobe-item', outfits: 'new-wardrobe-outfit', types: 'new-wardrobe-type' };
  view.innerHTML = `
    <div class="tabs" style="margin-bottom:14px">
      <button class="${_tab === 'items' ? 'active' : ''}" data-act="wardrobe-tab-items">相册</button>
      <button class="${_tab === 'outfits' ? 'active' : ''}" data-act="wardrobe-tab-outfits">搭配</button>
      <button class="${_tab === 'types' ? 'active' : ''}" data-act="wardrobe-tab-types">类型管理</button>
    </div>
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">${hints[_tab] || ''}</div>
      <button class="btn primary" data-act="${act[_tab]}">${btn[_tab]}</button>
    </div>
    <div id="wardrobe-kpis"></div>
    <div id="wardrobe-filters"></div>
    <div id="wardrobe-content"></div>
  `;
  paintContent();
}
