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
import { fmtAmount, fmtBase, fmtDate, fmtYM } from '../core/format.js';
import { handleError, toast } from '../core/notify.js';
import { requestRender } from '../core/render-hook.js';
import {
  ASSET_CTX, ASSET_DETAIL, ASSET_DETAIL_TAB, ASSET_FIELDS_OPEN, ASSET_MONTH_MISSING, ASSET_MONTH_OPEN,
  ASSET_STATUS_CLASS, ASSET_TX_SEARCH, assetStatusLabel, setASSET_DETAIL, setASSET_FIELDS_OPEN,
} from '../core/store.js';
import { mountGallery } from '../ui/gallery.js';
import { txAmountHTML, txBadges, txMetaText, txTitle } from '../ui/tx-common.js';

/** 资产详情页需要的全部数据：基础信息 + 分组 + 附件 + 关联流水。
 *  **一个接口都不少地并行拉**：分组与流水互相独立，串行会让首屏慢一倍。 */
export async function loadAssetDetail(assetId) {
  const [item, albums, atts, linksResp] = await Promise.all([
    API.assetItem(assetId),
    API.assetAlbums(assetId).catch(() => []),
    API.attachmentsList('asset', assetId).catch(() => []),
    API.assetLinks(assetId).catch(() => ({ items: [], totals: null, months: [] })),
  ]);
  /* ⚠️ 这个接口的出参是 `{ items, totals, months }`：明细 + 金额汇总 + 按月小计一起给
     （口径全在后端 `services/links.py::_link_totals` / `_link_months`，前端不自己加总）。
     这里**拆开存**：`links` 保持**数组**形状，页面上那 8 处 `d.links.length` /
     月份分组一行都不用改；「历史成本」那块读 `linkTotals`，月份头上的小计读 `linkMonths`。
     `Array.isArray` 那道兜底是给缓存里的旧响应留的（老形状就是数组）。 */
  const links = Array.isArray(linksResp) ? linksResp : (linksResp.items || []);
  setASSET_DETAIL({
    item,
    albums: albums || [],
    attachments: atts || [],
    links,
    linkTotals: (linksResp && linksResp.totals) || null,
    linkMonths: (linksResp && linksResp.months) || [],
  });
}

/**
 * 重取并重绘当前这件资产的详情页。
 *
 * 给「在别处改了这笔关联流水」的调用方用（流水详情弹窗里编辑 / 删除之后）：
 * 这一页的流水是**独立拉的一份快照**（`ASSET_DETAIL.links`），账本那边的
 * `reload()` 不会顺带更新它 —— 不重新拉的话，页面上的金额、备注还是改之前的值。
 */
export async function refreshAssetDetail() {
  const id = (ASSET_CTX || {}).assetId;
  if (!id) return;
  await loadAssetDetail(id);
  await requestRender();
}

/**
 * 展开 / 收起「自定义信息」小节（详情页头部那块）。
 *
 * 🚨 **就地更新 DOM，不走 `requestRender()`**：这一页 load 要并行拉 4 个接口，
 *    为一次折叠全跑一遍是几十倍的浪费。状态存 `ASSET_FIELDS_OPEN` ——
 *    切到流水标签再切回来、或整页重绘之后，折叠状态都还在。
 */
export function toggleAssetFields() {
  setASSET_FIELDS_OPEN(!ASSET_FIELDS_OPEN);
  const sec = $('#ad-fields');
  if (!sec) return;                     // 不在详情页（点了不该点的入口），仅翻状态即可
  const body = sec.querySelector('.ad-kv');
  const caret = sec.querySelector('.ad-fields-a');
  const head = sec.querySelector('.ad-fields-h');
  if (body) body.hidden = !ASSET_FIELDS_OPEN;
  if (caret) caret.textContent = ASSET_FIELDS_OPEN ? '▾' : '▸';
  if (head) {
    head.setAttribute('aria-expanded', String(ASSET_FIELDS_OPEN));
    head.title = ASSET_FIELDS_OPEN ? '收起自定义信息' : '展开自定义信息';
  }
}

/* ------------------------------------------------------------
 * 头部：分类徽标 + 名称 + 基本属性 + 自定义字段
 * ------------------------------------------------------------ */

function headHTML(d) {
  const it = d.item || {};
  /* 自定义字段 ------------------------------------------------------------
     🚨 形态换过三轮：
       ① 「名值连写」的 chip（`品牌索尼`）—— 字段一多变成一排色块，
          分不清哪几个字是键、哪几个是值；
       ② 定宽两列的「键值表」—— 键名稍长就被压成两行，长值断得七零八落；
       ③ 带标题条的「灰底面板」—— 头部本来是一张玻璃卡，里面再套一块
          带边框的灰盒子，无论怎么排版都像「贴上去的表格」（用户仍不满意）。
     现在是**软性磁贴**：信息直接长在卡片上，不再嵌套面板 ——
     小节标题是一行「标签 + 发丝线」（与资产列表分组标题同一手法），
     每个字段是一块无边框的圆角磁贴（`--panel-3`），靠间距与底色区分，
     键名小字在上、值在下。`auto-fill + minmax(140px,1fr)` 让列数随宽度自适应，
     磁贴各自独立，长短值互不牵连。

     ⚠️ 空值过滤掉：后端可能存到空串（老数据 / 手工改过库），
     渲染成「品牌：」比不显示更让人困惑。 */
  const rows = Object.entries(it.customFields || {}).filter(([, v]) => v !== '' && v != null);
  /* 标题即开关（`data-act="asset-fields-toggle"`）：「自定义信息」是登记时随手填的
     一堆补充字段，看凭证 / 流水时它只是背景 —— 所以要能收起来。
     状态存 `ASSET_FIELDS_OPEN`（默认展开），折叠动作**就地更新 DOM**，
     不为一次折叠重跑这一页的 4 个接口（见 `toggleAssetFields`）。 */
  const custom = rows.length
    ? `<section class="ad-fields" id="ad-fields">
        <button type="button" class="ad-fields-h" data-act="asset-fields-toggle"
          aria-expanded="${ASSET_FIELDS_OPEN}"
          title="${ASSET_FIELDS_OPEN ? '收起自定义信息' : '展开自定义信息'}">
          <span class="ad-fields-a" aria-hidden="true">${ASSET_FIELDS_OPEN ? '▾' : '▸'}</span>
          <span>自定义信息</span>
          <span class="ad-fields-n">${rows.length} 项</span>
        </button>
        <div class="ad-kv"${ASSET_FIELDS_OPEN ? '' : ' hidden'}>${rows.map(([k, v]) =>
          `<div class="ad-kv-i"><span class="k">${escapeHtml(k)}</span><span class="v">${escapeHtml(v)}</span></div>`
        ).join('')}</div>
      </section>`
    : '';
  const bits = [
    it.acquiredAt ? `<span class="muted small">购入 ${fmtDate(it.acquiredAt)}</span>` : '',
    it.priceMinor ? `<span class="muted small">购入价 ¥${fmtAmount(it.price)}</span>` : '',
    it.location ? `<span class="muted small">📍${escapeHtml(it.location)}</span>` : '',
    it.identifier ? `<span class="muted small">🔖${escapeHtml(it.identifier)}</span>` : '',
  ].filter(Boolean).join(' ');
  /* 状态徽标：状态 2026-10-09 回到了「新增资产」表单里，那详情页就必须显示它 ——
     否则用户改完状态进来一看没有任何痕迹（「我明明改过」）。 */
  const status = it.status
    ? `<span class="badge ${ASSET_STATUS_CLASS[it.status] || ''}">${escapeHtml(assetStatusLabel(it.status))}</span>`
    : '';
  /* 历史成本：**有关联流水时才显示**（2026-10-10 用户要求）。
     它是「这件资产一共投进去多少钱」—— 数字来自**关联流水**，不是资产自己那个
     `price` 字段（那个是登记时手填的购入价，且表单里早已没有入口）。
     口径全部由后端算好下发（`services/links.py::_link_totals`）：
     只有 expense 计入成本、income 作抵扣、已删除的流水不计、一律折本位币。
     它是这一页唯一需要「一眼看到」的钱，所以独享**强调色底**的磁贴，
     与下面中性色的字段磁贴形成主次。 */
  const t = d.linkTotals;
  const cost = (t && t.count)
    ? `<div class="ad-cost">
        <span class="ad-cost-k">历史成本</span>
        <span class="ad-cost-v">${fmtBase(t.net)}</span>
        <span class="ad-cost-sub muted small">
          由 ${t.count} 笔关联流水汇总${t.income
            ? `：支出 ${fmtBase(t.expense)} − 收入 ${fmtBase(t.income)}`
            : ''}
        </span>
      </div>`
    : '';
  return `<div class="ad-head">
    <div class="between" style="margin-bottom:10px">
      <button class="btn sm" data-act="asset-back-to-list">← 资产列表</button>
      <div class="row" style="gap:6px">
        <button class="btn sm" data-act="edit-asset-item" data-id="${it.id}">编辑</button>
        <button class="btn sm" data-act="del-asset-item" data-id="${it.id}">删除</button>
      </div>
    </div>
    <div class="ad-title-row">
      <div style="font-weight:700;font-size:19px">${escapeHtml(it.name || '')}</div>
      ${status}
    </div>
    ${bits ? `<div class="row" style="gap:10px;flex-wrap:wrap;margin-top:6px">${bits}</div>` : ''}
    ${cost}
    ${custom}
    ${it.note ? `<div class="muted small" style="margin-top:10px;white-space:pre-wrap">${escapeHtml(it.note)}</div>` : ''}
  </div>`;
}

/* ------------------------------------------------------------
 * 附件标签
 * ------------------------------------------------------------ */
function attachmentsTabHTML(d) {
  const host = `<div class="asset-albums" data-asset-detail-albums></div>`;
  return `<div class="muted small" style="margin-bottom:10px">
      凭证按类型分区（合同 / 发票 / 保单…，类型自己建）：点分组右侧的「+」上传，
      点文件看大图，拖到别的类型头上即可换组。<br>
      鼠标移到图片上会出现「设为封面」—— 资产列表里的卡片只显示这一张图。
    </div>${host}`;
}

/* ------------------------------------------------------------
 * 流水标签：搜索框 + 按月折叠（默认全折叠）
 * ------------------------------------------------------------
 * ⚠️ **搜索是纯前端过滤**，不发请求：这一页的流水已经整份在 `ASSET_DETAIL.links`
 *    里（后端按日期倒序给全量），几百行以内。再走一次接口既慢又没意义。
 *
 * 折叠状态与搜索词在 `store.js::ASSET_MONTH_OPEN / ASSET_TX_SEARCH`：解除关联
 * 之后是**整页重绘**，放模块级变量会被当场重置。
 *
 * 🚨 **两块 DOM 分开，别合并**（踩过）：
 *    · `.foldbar`（搜索框 / 统计 / 展开按钮）**只画一次**，后续所有变化都只更新
 *      它的文字与显隐 —— 因为搜索是边打边搜，重画整条工具条会把输入框换掉，
 *      用户敲第二个字时**焦点就没了**（而且光标位置也丢）。
 *    · `#ad-tx-list`（月份组）会被反复重画，所以它的点击靠**事件委托**挂在容器上，
 *      而不是每次重画后重新 `addEventListener`。最初写成「重画后就地重绑」，
 *      结果是「展开一次之后就点不动了」—— 重画换掉了按钮，监听还挂在旧的上面。
 */
function txTabHTML(d) {
  const bar = `<div class="foldbar">
      <input class="input" id="ad-tx-q" maxlength="50" autocomplete="off" style="max-width:360px"
        placeholder="搜索已关联的流水：备注 / 分类 / 交易对象 / 账户 / 金额"
        value="${escapeHtml(ASSET_TX_SEARCH.q)}">
      <button class="btn sm" id="ad-tx-q-clear" title="清空搜索" style="${ASSET_TX_SEARCH.q.trim() ? '' : 'display:none'}">×</button>
      <div class="row" style="gap:8px;align-items:center;margin-left:auto;flex-wrap:wrap">
        <span class="muted small" id="ad-tx-stat"></span>
        ${(d.links || []).length ? '<button class="btn sm" id="ad-tx-fold-all"></button>' : ''}
        <button class="btn sm" data-act="asset-link-rules" data-id="${d.item.id}"
          title="符合条件的流水自动关联到这件资产">关联规则</button>
        <button class="btn primary sm" data-act="asset-link-tx" data-id="${d.item.id}">+ 关联流水</button>
      </div>
    </div>`;
  return bar + `<div id="ad-tx-list">${txListHTML(d)}</div>`;
}

/** 列表部分（月份组 / 各种空态）。**会被反复重画**，所以只能放纯渲染，不许绑事件。 */
function txListHTML(d) {
  const links = d.links || [];
  if (!links.length) {
    return `<div class="empty">还没有关联流水。<br><br>
      <span class="muted small">关联之后，这里能看到「这件资产的钱是从哪几笔支出出来的」，
      以及后来又花在它身上多少。<b>不会</b>因此改动流水本身。</span></div>`;
  }
  const hit = filterLinks(links);
  if (!hit.length) {
    return `<div class="empty" style="border:0;background:transparent">
      没有匹配「${escapeHtml(ASSET_TX_SEARCH.q.trim())}」的关联流水</div>`;
  }

  /* 按月分组。`links` 由后端按日期倒序给（`services/links.py::list_links`），
     所以同一月的行是连续的 —— 只跟上一组比键就够。`missing` 的行没有日期，
     单独归到一组沉到最后（它们本来就是「等着被还原或解绑」的）。 */
  const groups = monthGroups(hit);
  const allOpen = isAllOpen(groups);

  return `<div class="months">${groups.map(g => {
    const open = allOpen || ASSET_MONTH_OPEN.has(g.key);
    return `<div>
      <button class="month-head" data-ad-month="${escapeHtml(g.key)}" aria-expanded="${open}">
        <span class="month-caret">${open ? '▾' : '▸'}</span>
        <span>${escapeHtml(g.key === ASSET_MONTH_MISSING ? '已删除的流水' : fmtYM(g.key))}</span>
        <span class="muted small">${g.rows.length} 笔</span>
        ${monthSumHTML(g.key, d)}
      </button>
      <div class="month-body"${open ? '' : ' hidden'}>
        <div class="list-card">${g.rows.map(rowHTML).join('')}</div>
      </div>
    </div>`;
  }).join('')}</div>`;
}

/**
 * 折叠月那一行右侧的**金额小计** —— 🚨 **数字由后端下发**（`d.linkMonths`，
 * 口径见 `services/links.py::_link_months`），前端一个数都不加。
 *
 * 旧实现在这里把当月各行 `toBase(l.amount, l.currency)` 加起来，而 `toBase` 用的是
 * **当前汇率**；后端累计的却是每笔流水自带的 `baseAmount`（**当日**汇率冻结）。
 * 于是汇率变动过的月份，「各月合计」会和同一页头部那个「历史成本」差一块 ——
 * **同一个页面上的两个金额必须是同一个口径**。同理「哪些 type 算成本」这条判断
 * （只有 expense 计入、income 是抵扣、transfer/trade 不计）也只有后端一处。
 *
 * ⚠️ **搜索期间不显示小计**：后端给的是**全量**口径，而月标题下面挂的是筛选后的行 ——
 * 数字与行数对不上，比不显示更容易让人以为账错了。没有搜索词时两者同源。
 */
function monthSumHTML(monthKey, d) {
  if (ASSET_TX_SEARCH.q.trim()) return '';
  const m = (d.linkMonths || []).find(x => x.month === monthKey);
  if (!m || (!m.expense && !m.income)) return '';
  const bits = [];
  if (m.expense) bits.push(`<span class="month-sum exp">-${fmtBase(m.expense)}</span>`);
  if (m.income) bits.push(`<span class="month-sum inc">+${fmtBase(m.income)}</span>`);
  return `<span class="month-sums">${bits.join('')}</span>`;
}

/** 当前搜索词命中的行（空搜索 = 全部）。 */
const filterLinks = links => {
  const kw = ASSET_TX_SEARCH.q.trim().toLowerCase();
  return kw ? links.filter(l => searchText(l).includes(kw)) : links;
};

/** 按月分组（顺序即入参顺序，后端已经按日期倒序）。 */
function monthGroups(links) {
  const groups = [];
  for (const l of links || []) {
    const key = l.missing || !l.date ? ASSET_MONTH_MISSING : String(l.date).slice(0, 7);
    let g = groups[groups.length - 1];
    if (!g || g.key !== key) { g = { key, rows: [] }; groups.push(g); }
    g.rows.push(l);
  }
  return groups;
}

/** 「当前是否算全展开」—— 搜索期间恒为 true（见 txListHTML 里那条⚠️）。 */
const isAllOpen = groups =>
  !!ASSET_TX_SEARCH.q.trim() || groups.every(g => ASSET_MONTH_OPEN.has(g.key));

/** 一行能被搜到的文字：标题（分类/交易对象）+ 副信息（日期/账户/备注）+ 金额 + 币种。 */
function searchText(l) {
  if (l.missing) return '流水已删除 已删除';
  return `${txTitle(l)} ${txMetaText(l)} ${l.amount ?? ''} ${l.currency || ''}`.toLowerCase();
}


/** 一条关联流水。⚠️ 复用 `ui/tx-common.js` 的那几个纯函数（与流水页同一套渲染），
 *  但**不复用 `txRow`** —— 它尾部硬编码了编辑 / 删除按钮，而这里的语境是
 *  「这笔流水属于这件资产」，那个「删除」按钮会让人误以为要删流水。
 *
 *  🚨 行容器是 `.row2`（`.list-card` 里唯一定义过的那一个），**不是 `.list-row`**
 *     —— 后者在样式表里**一条规则都没有**：一行流水会退回成裸 div，标题、日期、
 *     金额、按钮各占一行竖着堆，`.amt` 也拿不到「粗体 + 收支色」，实测截图里
 *     整个流水 tab 就是一片散字（用户报「流水页面显示样式非常糟糕」）。 */
function rowHTML(l) {
  if (l.missing) {
    return `<div class="row2 ad-gone">
        <div class="meta">
          <div style="font-weight:600">流水已删除</div>
          <div class="muted small">关联还在，但那笔流水已被删除（可在回收站还原）</div>
        </div>
        <button class="btn sm" data-act="asset-unlink" data-id="${currentAssetId()}" data-link="${l.id}">解除关联</button>
      </div>`;
  }
  /* 整行可点 → 弹出这笔流水的**详情弹窗**（`views/tx-detail.js`），
     弹窗上有「编辑这笔流水」按钮，点开就是同一个 `openTxForm`。
     为什么不再跳去流水页定位：看一眼关联流水的细节是**就地**的事 ——
     跳走会丢掉资产上下文，用户还得自己找路回来。
     ⚠️ 行内那个「解除」按钮**不用**手动 stopPropagation：动作派发取的是
     `e.target.closest('[data-act]')` —— 点按钮时命中的是按钮自己（最近的那个）。 */
  return `<div class="row2 ad-tx-row" data-act="asset-tx-detail" data-id="${l.txId}"
      style="cursor:pointer" title="查看这笔流水的详情">
      <div class="meta">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <strong style="font-size:13.5px">${escapeHtml(txTitle(l))}</strong>
          ${txBadges(l)}
        </div>
        <div class="muted small" style="margin-top:2px">${txMetaText(l)}</div>
      </div>
      ${txAmountHTML(l)}
      <div class="row" style="gap:8px;align-items:center">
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

  if (tab === 'tx') { bindTxTab(view); return; }
  bindAttachmentsTab(view, d);
}

/* ------------------------------------------------------------
 * 附件标签：可编辑的相册墙（上传 / 自定义类型 / 拖动换组 / 删除）
 * ------------------------------------------------------------
 * 用的是 `ui/gallery.js::mountGallery()`（可编辑）；列表卡片上那张「封面」走
 * 同一个文件的 `paintCover()`（只读、只画一张）。
 *
 * 为什么把入口放在详情页而不是恢复「新增资产弹窗里的相册墙」（那是 2026-10-09
 * 按用户要求删掉的）：新增流程里有「保存」这个明确节点，**编辑已有资产时没有** ——
 * 挂在这里的相册墙必须是**即时生效**的，所以三件事都得当场落库：
 *   · 上传         → `mountGallery` 自己传（`refId` 是真实资产 id，上传即绑定）
 *   · 新建/改/删类型、拖动换组 → `mountGallery` 自己打 API
 *   · 删除某个附件 → 它只把 id 记进 `removedIds`（给「保存时统一删」的表单用），
 *                    这里由 `onChange` 当场删掉 —— 否则点了 ✕ 关掉页面又回来，
 *                    文件还在（用户会认为删除坏了）。
 */
function bindAttachmentsTab(view, d) {
  /* ⚠️ 宿主必须留 `asset-albums`（`display:flex;flex-direction:column`）：
     不挂的话几个分区会被当成一排横排，缩略图挤成一列（列表页挂了这个类，
     详情页当初漏了，实测才发现：两个分区并排、格子被压扁）。 */
  const host = $('[data-asset-detail-albums]', view);
  if (!host || !d.item) return;
  /* ⚠️ 不要在这里往 `host` 里补任何「空态文案」：`mountGallery` 的局部重画只换
     `.gal-list` 的内部，补在 host 上的节点**永远不会被清掉** —— 实测过，
     上传两个文件之后那句「还没有附件」还杵在统计行下面。引导写在标题那句说明里。 */
  mountGallery(host, {
    refType: 'asset',
    refId: d.item.id,
    albums: d.albums || [],
    coverId: d.item.coverAttachmentId || null,
    onChange: gallery => syncGallery(gallery),
    /* 设为封面（`null` = 取消封面，例如删掉的正好是封面那张）：
       落库走资产的 PATCH —— 封面是**资产的一个属性**，不是附件的属性
       （见 `models.AssetItem.cover_attachment_id` 的注释）。 */
    onCover: async attId => {
      await API.updateAssetItem(d.item.id, { coverAttachmentId: attId || null });
      if (ASSET_DETAIL && ASSET_DETAIL.item) ASSET_DETAIL.item.coverAttachmentId = attId || null;
    },
  });
}

/**
 * 相册墙是这一屏的**本地真相**（它自己维护 `current` / `albums`），每次变化回写 store。
 *
 * 不回写的话，「切到流水标签再切回来」会拿 `ASSET_DETAIL` 里那份旧数据重建相册墙 ——
 * 刚删掉的附件又冒出来、刚建的分类不见了。
 */
function syncGallery(gallery) {
  const d = ASSET_DETAIL;
  if (d) {
    d.attachments = (gallery.current || []).slice();
    d.albums = (gallery.albums || []).map(a => ({ id: a.id, name: a.name, icon: a.icon, sort: a.sort }));
    /* 封面也要回写：不然「切到流水标签再切回来」之后角标消失，
       用户会以为封面没设上（而列表卡片上其实已经是那张了）。 */
    if (d.item) d.item.coverAttachmentId = gallery.coverId || null;
  }
  drainRemoved(gallery);
}

/** 正在删附件的请求（防重入：`onChange` 每次重画都会调一次）。 */
let drainingRemoved = false;

/**
 * 把 `removedIds` 里的附件**当场删掉**（详情页没有「保存」这一步）。
 *
 * 取走即清空（`splice`）：`mountGallery` 在每次 `render()` 末尾都会 `onChange`，
 * 不取走的话同一个 id 会被反复删、控制台刷 404。
 */
async function drainRemoved(gallery) {
  if (drainingRemoved || !gallery.removedIds.length) return;
  drainingRemoved = true;
  const ids = gallery.removedIds.splice(0);
  try {
    for (const id of ids) await API.attachmentDelete(id);
  } catch (err) {
    handleError(err);
  } finally {
    drainingRemoved = false;
  }
}

/* ------------------------------------------------------------
 * 流水标签的交互：搜索 / 清除 / 展开收起
 * ------------------------------------------------------------
 * ⚠️ 只**重画列表那一段**（`#ad-tx-list`），两条红线：
 *   ① **不重画 `.foldbar`** —— 里面的搜索框正被编辑，换掉 DOM 就丢焦点、丢光标位置；
 *   ② **不走 `requestRender()`** —— 整页重绘会连头部、tab 一起重建，滚动位置与
 *      当前 tab 都得重新对一遍，而这里改的只是几十行列表。
 * 于是工具条上那些会变的东西（统计文字 / 展开按钮文案 / 清除按钮）由 `syncBar()`
 * 单独更新 —— 它们**不能**靠重画。
 */
function bindTxTab(view) {
  const body = $('#asset-detail-body', view);
  const list = $('#ad-tx-list', body);
  if (!body || !list) return;

  const paint = () => {
    list.innerHTML = txListHTML(ASSET_DETAIL || {});
    syncBar();
  };
  /** 同步工具条上会变的三样东西（它们所在的 DOM 不会被重画）。 */
  const syncBar = () => {
    const links = (ASSET_DETAIL || {}).links || [];
    const kw = ASSET_TX_SEARCH.q.trim();
    const stat = $('#ad-tx-stat', body);
    if (stat) {
      /* 只在**搜索时**给一句反馈（「匹配 3 / 12 笔」）。
         没搜索时那行原本写着「关联 12 笔 —— 只读，改流水请去流水页」，
         按用户要求删掉了：那句话占了工具栏最显眼的位置，说的却是页面已经
         写明的事（这是详情页、右边就是编辑入口）。 */
      stat.textContent = kw ? `匹配 ${filterLinks(links).length} / ${links.length} 笔` : '';
    }
    const clear = $('#ad-tx-q-clear', body);
    if (clear) clear.style.display = kw ? '' : 'none';
    const foldAll = $('#ad-tx-fold-all', body);
    if (foldAll) {
      const groups = links.length ? monthGroups(filterLinks(links)) : [];
      foldAll.textContent = groups.length && !isAllOpen(groups) ? '全部展开' : '全部收起';
      /* 搜索期间折叠是**没有意义**的（有命中就全部强制展开），给个说明免得
         用户点了没反应以为按钮坏了 —— 点它其实会先清掉搜索。 */
      foldAll.title = kw ? '清空搜索后即可折叠' : '';
    }
  };

  const q = $('#ad-tx-q', body);
  let timer = null;
  const applySoon = () => {
    clearTimeout(timer);
    timer = setTimeout(() => { ASSET_TX_SEARCH.q = q.value; paint(); }, 220);
  };
  if (q) {
    q.addEventListener('input', applySoon);
    q.addEventListener('keydown', e => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      clearTimeout(timer);
      ASSET_TX_SEARCH.q = q.value;
      paint();
    });
  }
  const clear = $('#ad-tx-q-clear', body);
  if (clear) {
    clear.addEventListener('click', () => {
      clearTimeout(timer);
      ASSET_TX_SEARCH.q = '';
      if (q) { q.value = ''; q.focus(); }
      paint();
    });
  }

  /* 月份头的点击**委托在容器上**：`list.innerHTML` 会被反复换掉，
     挂到按钮自己身上就只在第一次有效（这就是「展开之后就折叠不了」的原因）。 */
  list.addEventListener('click', e => {
    const head = e.target.closest('[data-ad-month]');
    if (!head) return;
    const k = head.dataset.adMonth;
    if (ASSET_MONTH_OPEN.has(k)) ASSET_MONTH_OPEN.delete(k);
    else ASSET_MONTH_OPEN.add(k);
    paint();
  });

  /* 打开这一屏就**自动应用一次关联规则** —— 用户要的「自动关联」落在这里。
     为什么不放在「加载详情页」时：用户可能只是来看附件的，没必要每次都扫一遍
     账本；而「打开流水列表」这个动作本身就说明他在关心流水。

     ⚠️ 不为它整页重绘（那会递归：重绘 → bindTxTab → 又 apply）。改为：有新增时
        调 `refreshAssetDetail()`，而它重绘后再 apply 一次只会得到 `added = 0`，
        于是收敛 —— 最多两轮。 */
  autoApplyRules();

  const foldAll = $('#ad-tx-fold-all', body);
  if (foldAll) {
    foldAll.addEventListener('click', () => {
      /* 搜索期间先撤掉搜索再折叠 —— 否则点了「全部收起」什么都没发生。 */
      if (ASSET_TX_SEARCH.q.trim()) {
        ASSET_TX_SEARCH.q = '';
        if (q) q.value = '';
        paint();
        return;
      }
      const keys = monthGroups((ASSET_DETAIL || {}).links || []).map(g => g.key);
      if (isAllOpen(monthGroups((ASSET_DETAIL || {}).links || []))) ASSET_MONTH_OPEN.clear();
      else keys.forEach(k => ASSET_MONTH_OPEN.add(k));
      paint();
    });
  }
  syncBar();
}

/**
 * 打开流水列表时**自动应用一次关联规则**（幂等、只增不减）。
 *
 * 有新增就整页刷新一次（「加了多少笔」要立刻看得见）；第二轮 apply 必然是
 * `added = 0`，于是收敛。失败静默 —— 规则跑不动不该挡住看流水这件事本身。
 */
async function autoApplyRules() {
  const id = (ASSET_CTX || {}).assetId;
  if (!id) return;
  try {
    const r = await API.applyAssetLinkRules(id);
    if (r && r.added > 0) {
      toast(`关联规则自动补了 ${r.added} 笔流水`, 'success');
      await refreshAssetDetail();
    }
  } catch (e) { /* 静默：见上 */ }
}
