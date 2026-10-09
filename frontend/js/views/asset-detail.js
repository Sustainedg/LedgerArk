/* ============================================================
 * 视图：资产详情（`#/assets/<assetId>`）—— 一件资产的完整档案。
 *
 * 两个标签：**附件** / **流水**。
 *
 * 为什么值得单独一页，而不是在列表卡片上展开
 * ------------------------------------------
 * 一件资产真正要看的是「它的凭证」与「它的钱从哪来」：
 * 房产的合同发票产权证、保单的几次理赔、车险的历年续保、修车记录。
 * 这些在 3 列网格的卡片里放不下，而「点进去看」也不该还要再点一次折叠区。
 *
 * 🚨 **流水是只读的**
 * 本模块与账本脱钩的硬边界是「从不写 transactions / journal_*」。这里把资产
 * 与流水关联起来，是为了回答「这笔资产的钱从哪来」，**不是为了能改流水** ——
 * 关联行（asset_tx_links）里只存两个 id，流水本身一个字都不动。
 * 想改那笔流水，请去流水页。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml } from '../core/dom.js';
import { fmtAmount, fmtDate } from '../core/format.js';
import {
  ASSET_CTX, ASSET_DETAIL, ASSET_DETAIL_TAB, setASSET_DETAIL,
} from '../core/store.js';
import { paintThumbs } from '../ui/gallery.js';
import { txAmountHTML, txMetaText, txTitle } from '../ui/tx-common.js';

/** 资产详情页需要的全部数据：基础信息 + 分组 + 附件 + 关联流水。
 *  **一个接口都不少地并行拉**：分组与流水互相独立，串行会让首屏慢一倍。 */
export async function loadAssetDetail(assetId) {
  const [item, albums, atts, links] = await Promise.all([
    API.assetItem(assetId),
    API.assetAlbums(assetId).catch(() => []),
    API.attachmentsList('asset', assetId).catch(() => []),
    API.assetLinks(assetId).catch(() => []),
  ]);
  setASSET_DETAIL({ item, albums: albums || [], attachments: atts || [], links: links || [] });
}

/* ------------------------------------------------------------
 * 头部：分类徽标 + 名称 + 基本属性 + 自定义字段
 * ------------------------------------------------------------ */
function headHTML(d) {
  const it = d.item || {};
  const custom = Object.entries(it.customFields || {})
    .filter(([, v]) => v !== '' && v != null)
    .map(([k, v]) => `<span class="af-tag">${escapeHtml(k)}${escapeHtml(v)}</span>`).join('');
  const bits = [
    it.acquiredAt ? `<span class="muted small">购入 ${fmtDate(it.acquiredAt)}</span>` : '',
    it.priceMinor ? `<span class="muted small">购入价 ¥${fmtAmount(it.price)}</span>` : '',
    it.location ? `<span class="muted small">📍${escapeHtml(it.location)}</span>` : '',
    it.identifier ? `<span class="muted small">🔖${escapeHtml(it.identifier)}</span>` : '',
  ].filter(Boolean).join(' ');
  return `<div class="ad-head">
    <div class="between" style="margin-bottom:10px">
      <button class="btn sm" data-act="asset-back-to-list">← 资产列表</button>
      <div class="row" style="gap:6px">
        <button class="btn sm" data-act="edit-asset-item" data-id="${it.id}">编辑</button>
        <button class="btn sm" data-act="del-asset-item" data-id="${it.id}">删除</button>
      </div>
    </div>
    <div style="font-weight:700;font-size:19px">${escapeHtml(it.name || '')}</div>
    ${bits ? `<div class="row" style="gap:10px;flex-wrap:wrap;margin-top:6px">${bits}</div>` : ''}
    ${custom ? `<div class="af-tags" style="margin-top:8px">${custom}</div>` : ''}
    ${it.note ? `<div class="muted small" style="margin-top:8px;white-space:pre-wrap">${escapeHtml(it.note)}</div>` : ''}
  </div>`;
}

/* ------------------------------------------------------------
 * 附件标签
 * ------------------------------------------------------------ */
function attachmentsTabHTML(d) {
  /* ⚠️ 宿主必须挂 `asset-albums`（`display:flex;flex-direction:column`）：
     不挂的话几个分区会被当成一排横排，缩略图挤成一列 —— 列表页挂了这个类，
     详情页漏了（实测才发现：两个分区并排、格子被压扁）。 */
  const host = `<div class="asset-albums" data-asset-detail-albums></div>`;
  return `<div class="muted small" style="margin-bottom:10px">
      凭证按类型分区，点文件看大图。要增删附件或改类型，请到「编辑」里的相册墙操作。
    </div>${host}`;
}

/* ------------------------------------------------------------
 * 流水标签
 * ------------------------------------------------------------ */
function txTabHTML(d) {
  const links = d.links || [];
  const bar = `<div class="between" style="margin-bottom:12px">
      <span class="muted small">关联 ${links.length} 笔流水 —— 只读，改流水请去流水页</span>
      <button class="btn primary sm" data-act="asset-link-tx" data-id="${d.item.id}">+ 关联流水</button>
    </div>`;
  if (!links.length) {
    return bar + `<div class="empty">还没有关联流水。<br><br>
      <span class="muted small">关联之后，这里能看到「这件资产的钱是从哪几笔支出进来的」，
      以及后来又花在它身上多少。<b>不会</b>因此改动流水本身。</span></div>`;
  }
  return bar + `<div class="list-card">${links.map(rowHTML).join('')}</div>`;
}

/** 一条关联流水。⚠️ 复用 `ui/tx-common.js` 的三个纯函数（与流水页同一套渲染），
 *  但**不复用 `txRow`** —— 它尾部硬编码了编辑 / 删除按钮，而这里的语境是
 *  「这笔流水属于这件资产」，那个「删除」按钮会让人误以为要删流水。 */
function rowHTML(l) {
  if (l.missing) {
    return `<div class="list-row ad-gone">
        <div>
          <div style="font-weight:600">流水已删除</div>
          <div class="muted small">关联还在，但那笔流水已被删除（可在回收站还原）</div>
        </div>
        <button class="btn sm" data-act="asset-unlink" data-id="${currentAssetId()}" data-link="${l.id}">解除关联</button>
      </div>`;
  }
  return `<div class="list-row">
      <div>
        <div style="font-weight:600">${txTitle(l)}</div>
        <div class="muted small">${txMetaText(l)}${l.note ? ' · ' + escapeHtml(l.note) : ''}</div>
      </div>
      <div class="row" style="gap:8px;align-items:center">
        ${txAmountHTML(l)}
        <button class="btn sm" data-act="asset-unlink" data-id="${currentAssetId()}" data-link="${l.id}">解除</button>
      </div>
    </div>`;
}

const currentAssetId = () => (ASSET_CTX || {}).assetId || '';

/* ------------------------------------------------------------
 * 外壳
 * ------------------------------------------------------------ */
export function renderAssetDetail(view) {
  const d = ASSET_DETAIL;
  if (!d || !d.item) {
    /* 「加载中」与「取不到」要分开：registry 的 load 会先把失效的 id 纠正掉
       再渲染列表，所以走到这里拿不到数据，正常的解释只有一个 —— 还在路上。
       兜底文案里给了出路，免得真出问题时用户只看到一个空页面。 */
    view.innerHTML = `<div class="empty">
      正在加载资产详情…<br><br>
      <a class="btn sm" href="#/assets" data-nav="assets">← 返回资产列表</a>
    </div>`;
    return;
  }
  const tab = ASSET_DETAIL_TAB || 'attachments';
  view.innerHTML = `
    ${headHTML(d)}
    <div class="tabs" style="margin:16px 0 14px">
      <button class="${tab === 'attachments' ? 'active' : ''}" data-act="asset-detail-tab" data-tab="attachments">附件</button>
      <button class="${tab === 'tx' ? 'active' : ''}" data-act="asset-detail-tab" data-tab="tx">流水${d.links && d.links.length ? ` (${d.links.length})` : ''}</button>
    </div>
    <div id="asset-detail-body">${tab === 'tx' ? txTabHTML(d) : attachmentsTabHTML(d)}</div>`;

  /* 附件按分区画：复用相册墙的只读渲染（缩略图鉴权 + 大图灯箱都在那一处）。 */
  if (tab === 'attachments') {
    const host = $('[data-asset-detail-albums]', view);
    if (host) {
      if (!d.attachments.length) {
        host.innerHTML = '<div class="empty">还没有附件。在「编辑」里往相册墙上传。</div>';
      } else {
        paintThumbs(host, d.attachments, d.albums, { limit: 8 });
      }
    }
  }
}
