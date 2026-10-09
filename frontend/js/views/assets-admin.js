/* ============================================================
 * 视图：资产的「管理」两块 —— **分类管理** + **回收站**
 * ------------------------------------------------------------
 * 它们原来挂在资产管理页的两个标签页上（`资产 / 分类管理 / 回收站`）。
 * 2026-10-09 按用户要求搬进**设置页**（`#/settings/assets`）：
 *
 *   · 资产页的主线是「看我的家当」——点卡片进详情、翻附件与流水。
 *     分类管理与回收站是**低频的整理动作**，跟主线挤在一排标签里，
 *     每次进资产页都要先无视它们。
 *   · 资产页只留一个「⚙」图标指向这里（在「新增资产」旁边）。
 *
 * ⚠️ 这个文件**只被设置页用**（`views/settings/load.js` 取数 +
 * `views/settings/index.js` 的 `assets` 标签渲染）。资产页与它没有依赖 ——
 * 所以资产模块关停时，设置页那个标签也一起消失（`SETTINGS_TABS` 上挂了
 * `module: 'assets'`），不会留下一个「点进去全是报错」的空标签。
 *
 * 🚨 命名注意：设置页**自己**已经有一个「回收站」标签（账本流水的回收站，
 * 在 `views/settings/trash.js`）。这里是**资产**回收站，标题必须写「资产回收站」，
 * 否则用户会在两个「回收站」之间迷路。
 * ============================================================ */
import { API } from '../core/api.js';
import { escapeHtml } from '../core/dom.js';
import { fmtAmount, fmtDate, fmtDateTime } from '../core/format.js';
import { ASSETS, ASSET_TRASH, setASSETS, setASSET_TRASH } from '../core/store.js';
import { requestRender } from '../core/render-hook.js';

/* ------------------------------------------------------------
 * 取数
 * ------------------------------------------------------------ */

/**
 * 设置页进「资产管理」标签时把两块数据都拉齐。
 *
 * ⚠️ 分类走 `/api/assets` 快照（与资产页同一份 `ASSETS`），**不是**单独的分类接口 ——
 * 这样「在设置页改完分类，回资产页看到的立刻是新的」不必再拉一次。
 * 回收站则每次进标签都重取：它是个会变的列表（别的标签 / 别处删除都会影响它）。
 */
export async function loadAssetAdminData() {
  const [snap, trash] = await Promise.all([
    API.assets({}).catch(() => null),
    API.assetTrash({}).catch(() => ({ items: [], total: 0 })),
  ]);
  if (snap) setASSETS(snap);
  setASSET_TRASH(trash || { items: [], total: 0 });
}

/**
 * 分类 / 回收站操作之后的统一收尾：重取两块数据 → **整页重绘**。
 *
 * 🚨 这里不能用资产页那套 `refreshAssets()`（只重画 `#assets-content`）：
 * 设置页里根本没有那个锚点，等于什么都没刷新 —— 用户删掉一个分类，
 * 界面上它还在（实测过这类「静默不刷新」，最容易被当成「删不掉」）。
 * 这两块都在设置页里操作，所以直接按设置页的方式重绘。
 */
export async function refreshAssetAdmin() {
  await loadAssetAdminData();
  await requestRender();
}

/* ------------------------------------------------------------
 * 渲染
 * ------------------------------------------------------------ */

/** 一个分类卡片（带「N 件资产在用」与编辑 / 删除）。 */
function categoryCardHTML(c) {
  const usage = c.usageCount ?? 0;
  return `<div class="card">
    <div class="between">
      <div>
        <div style="font-weight:700;font-size:15px;display:flex;align-items:center;gap:8px">
          <span style="display:inline-block;width:12px;height:12px;border-radius:50%;background:${escapeHtml(c.color || '#888')}"></span>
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

/** 回收站里的一件资产。**不复用列表卡片的 HTML** —— 删除态要多一个删除时间、
 *  按钮从「编辑 / 删除」换成「恢复 / 彻底删除」，语义不同，硬塞进同一个函数
 *  会到处是 if（与 `ui/tx-common.js` 把 `txRow` / `trashRow` 分开的理由一样）。 */
function trashRowHTML(t) {
  const cat = ((ASSETS || {}).categories || []).find(c => c.id === t.categoryId) || {};
  return `<div class="row2">
    <div style="min-width:0;flex:1">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <strong style="font-size:13.5px">${escapeHtml(cat.icon || '📦')} ${escapeHtml(t.name)}</strong>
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

/**
 * 资产管理设置页（`#/assets/settings`）—— **资产模块自己的子页**。
 *
 * 它**不在设置中心**：那是全账本级的配置（账本 / 币种 / 用户 / 存储…），
 * 而这里是「这件资产怎么归类、删掉的去哪找」—— 贴着资产本身，
 * 所以路由留在 `#/assets` 命名空间下（侧栏仍高亮「资产管理」、面包屑也对）。
 *
 * 🚨 别把它再挪回设置中心：两处的「返回」语境完全不同
 * （从这里返回是回资产列表，从设置中心返回是回上一个设置标签）。
 */
export function renderAssetSettings(view) {
  /* ⚠️ 「← 返回」放在**左上**，与资产详情页（`views/asset-detail.js` 的
     `<button data-act="asset-back-to-list">← 资产列表</button>`）以及账户 / 对账
     那几个二级页同构 —— 二级页的返回入口在东一个西一个，用户每次都要重新找。 */
  view.innerHTML = `
    <div class="between" style="margin-bottom:10px">
      <button class="btn sm" data-act="asset-back-to-list">← 资产列表</button>
    </div>
    <div style="font-weight:700;font-size:17px">资产管理设置</div>
    <div class="muted small" style="margin-top:4px;line-height:1.8">
      分类与回收站 —— 都是低频的整理动作，所以不占资产列表页的位置。
    </div>
    <div id="aa-body" style="margin-top:16px"></div>`;
  mountAssetAdmin(view.querySelector('#aa-body'));
}

/**
 * 把两块内容画进给定容器。
 * @param {HTMLElement} host
 */
export function mountAssetAdmin(host) {
  if (!host) return;
  const cats = (ASSETS || {}).categories || [];
  const tr = ASSET_TRASH || { items: [], total: 0 };
  const catBody = cats.length
    ? `<div class="grid grid-2">${cats.map(categoryCardHTML).join('')}</div>`
    : '<div class="empty">还没有分类，<a data-act="new-asset-category" style="cursor:pointer">新增一个</a></div>';
  const trashBody = (tr.items && tr.items.length)
    ? `<div class="list-card">${tr.items.map(trashRowHTML).join('')}</div>`
    : '<div class="empty" style="border:0;background:transparent">资产回收站是空的</div>';

  host.innerHTML = `
    <div class="aa-sec">
      <div class="between" style="margin-bottom:10px">
        <div class="muted small">
          资产分类（房产 / 汽车 / 数码…）是登记资产时的必选项，可以自建。<br>
          分类下还有资产时不能删除 —— 先把那些资产改到别的分类。
        </div>
        <button class="btn primary" data-act="new-asset-category">新增分类</button>
      </div>
      ${catBody}
    </div>

    <div class="aa-sec">
      <div class="between" style="margin-bottom:10px">
        <div class="muted small">
          删除的资产先进这里：不再出现在资产列表，<b>附件分组与关联的流水都原样保留</b>，随时可恢复。<br>
          彻底删除后无法找回 —— 但云盘里的文件仍然保留（清理走单独的任务）。
        </div>
        <button class="btn danger" data-act="asset-trash-clear" ${tr.total ? '' : 'disabled'}>清空回收站</button>
      </div>
      ${trashBody}
    </div>`;
}
