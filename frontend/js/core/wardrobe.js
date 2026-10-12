/* ============================================================
 * 衣柜共享数据层（core · 2026-10-11 自 views/wardrobe.js 下沉）。
 *
 * 为什么在 core：forms/wardrobe.js 需要封面缓存 / 格子顺序 / 快照刷新，
 * 留在 views 就会出现「forms → views」反向 import（2026-10-11 审查发现的
 * 全 forms 目录唯一反例）。core/api.js 本就持有 wardrobe 端点，
 * 模块专属前端数据层住 core 与之同例（与 session / catalog / render-hook
 * 同属破环件）。
 *
 * 内容：
 * - 快照加载 + 筛选状态（WARDROBE_FILTER 由 actions 就地改属性，与 TX_FILTER 同做法）
 * - 照片 blob URL（缩略图缓存按附件 id、封面缓存按衣物 id，两份刻意分开：
 *   列表重画会整体 revoke 缩略图缓存，封面缓存只随衣物变化作废，
 *   混用会把弹窗里的照片全部撤掉）
 * - 陈列框格子顺序（localStorage 同步快照；服务端权威值由 views 的
 *   syncOutfitOrder 异步 hydrate —— 渲染是同步的，不能等网络）
 * - 枚举兜底字典 + 槽位 emoji（唯一权威是后端 GET /api/wardrobe 下发的
 *   字典，这里只兜「字典还没到」的首屏；改槽位/季节/状态先改后端
 *   modules/wardrobe/domain/catalog.py，再同步这份兜底）
 * ============================================================ */
import { API } from './api.js';
import { getToken } from './auth.js';
import { setWARDROBE } from './store.js';

/* ------------------------------------------------------------
 * 筛选状态与快照加载
 * ------------------------------------------------------------ */
export const WARDROBE_FILTER = { slot: '', season: '', status: '', keyword: '' };

/** 当前筛选条件 → 接口查询参数（空值不传）。 */
export function wardrobeQuery() {
  return {
    slot: WARDROBE_FILTER.slot || undefined,
    season: WARDROBE_FILTER.season || undefined,
    status: WARDROBE_FILTER.status || undefined,
    keyword: WARDROBE_FILTER.keyword || undefined,
  };
}

/**
 * 按当前筛选条件取衣柜快照进 store，并作废封面缓存（衣物可能刚被编辑过）。
 * 只取数不渲染 —— 渲染归 views（refreshWardrobe = loadWardrobe + paintContent），
 * 表单保存后也走这里 + requestRender()，不必再 import views。
 */
export async function loadWardrobe(query) {
  setWARDROBE(await API.wardrobe(query || wardrobeQuery()));
  clearWardrobeCoverCache();
}

/* ------------------------------------------------------------
 * 缩略图（列表用）：attId -> blob URL。
 * 带鉴权头取回再转 blob —— /api/attachments/{id}/view 要鉴权，
 * 直接塞进 <img src> 会 401。
 * ------------------------------------------------------------ */
let _thumbCache = new Map();

export async function thumbUrl(attId) {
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

/** 整体作废缩略图缓存（revoke 全部 blob URL，避免内存泄漏）。 */
export function clearThumbCache() {
  for (const url of _thumbCache.values()) {
    try { URL.revokeObjectURL(url); } catch { /* ignore */ }
  }
  _thumbCache = new Map();
}

/* ------------------------------------------------------------
 * 封面（搭配编辑器照片菜单用）：itemId -> blobURL | null
 * （null = 确实没照片，别反复请求；同一 item 并发请求只打一次）。
 * ------------------------------------------------------------ */
const _coverCache = new Map();
const _coverPending = new Map();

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

/* ------------------------------------------------------------
 * 陈列框格子顺序（衣柜专属偏好，权威值在服务端 settings.wardrobe_outfit_order）
 * ------------------------------------------------------------ */
export const WO_OUTFIT_ORDER_DEFAULT = ['top', 'coat', 'shoes', 'bottom', 'acc'];
const _WO_ORDER_KEY = 'wardrobe.outfitOrder';

export function getOutfitOrder() {
  try {
    const raw = JSON.parse(localStorage.getItem(_WO_ORDER_KEY) || 'null');
    if (Array.isArray(raw) && raw.length === 5 && new Set(raw).size === 5 &&
        raw.every(k => WO_OUTFIT_ORDER_DEFAULT.includes(k))) return raw;
  } catch { /* 坏数据按默认处理 */ }
  return [...WO_OUTFIT_ORDER_DEFAULT];
}

export function setOutfitOrder(order) {
  try { localStorage.setItem(_WO_ORDER_KEY, JSON.stringify(order)); } catch { /* ignore */ }
}

/* ------------------------------------------------------------
 * 枚举兜底字典 + 槽位 emoji（首屏兜底；权威来自后端下发字典）
 * ------------------------------------------------------------ */
export const FALLBACK_SLOTS = [
  { value: 'top', label: '上装', group: 'clothing' },
  { value: 'bottom', label: '下装', group: 'clothing' },
  { value: 'coat', label: '外套', group: 'clothing' },
  { value: 'shoes', label: '鞋子', group: 'shoes' },
  { value: 'accessory', label: '配饰', group: 'accessory' },
];
export const FALLBACK_GROUPS = [
  { value: 'clothing', label: '服装' },
  { value: 'shoes', label: '鞋子' },
  { value: 'accessory', label: '配饰' },
];
export const FALLBACK_SEASONS = [
  { value: 'spring', label: '春' }, { value: 'summer', label: '夏' },
  { value: 'autumn', label: '秋' }, { value: 'winter', label: '冬' },
];
export const FALLBACK_STATUSES = [
  { value: 'in_use', label: '在穿' },
  { value: 'idle', label: '闲置' },
  { value: 'retired', label: '已淘汰' },
];

export const SLOT_EMOJI = { top: '👕', bottom: '👖', coat: '🧥', shoes: '👟', accessory: '🧣' };
