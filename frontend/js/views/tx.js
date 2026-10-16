/* ============================================================
 * 视图：流水（筛选与分页均由后端完成）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, debounce, escapeHtml } from '../core/dom.js';
import { fmtBase } from '../core/format.js';
import { handleError } from '../core/notify.js';
import { resetTxFilter, syncRoute } from '../core/router.js';
import {
    DB,
    META,
    PAGE_IDS,
    TXPAGE,
    TX_FILTER,
    TX_SEL,
    setTXPAGE,
  } from '../core/store.js';
import { catOptHTML, optAccounts, optParties } from '../ui/form-controls.js';
import { selBarHTML, syncSelUi } from '../ui/selection.js';
import { txRow } from '../ui/tx-common.js';

export const TX_PAGE_SIZE = 20;

export function txQuery() {
  return {
    ...txFilterBody(),
    page: TX_FILTER.page,
    size: TX_PAGE_SIZE,
  };
}

/** 只含筛选条件的请求体，供导出复用同一套条件（不带分页）。 */

export function txFilterBody() {
  return {
    type: TX_FILTER.type || undefined,
    accountId: TX_FILTER.accountId || undefined,
    tagIds: TX_FILTER.tagIds.length ? TX_FILTER.tagIds : undefined,
    partyId: TX_FILTER.partyId || undefined,
    currency: TX_FILTER.currency || undefined,
    category: TX_FILTER.category || undefined,
    userId: TX_FILTER.userId || undefined,
    q: TX_FILTER.q || undefined,
    from: TX_FILTER.from || undefined,
    to: TX_FILTER.to || undefined,
  };
}

function hasActiveFilter() {
  return !!(TX_FILTER.type || TX_FILTER.accountId || TX_FILTER.currency ||
    TX_FILTER.partyId || TX_FILTER.category || TX_FILTER.userId || TX_FILTER.q ||
    TX_FILTER.from || TX_FILTER.to || TX_FILTER.tagIds.length);
}

/** 把 `TX_FILTER` 灌回筛选栏的控件。**两处调用**：整页渲染后、点「重置」后。
 *
 *  必成对：只复位状态不复位控件的话，界面会显示「未筛选」而列表是筛过的
 *  （或反过来）—— 两边对不上还不报错，是这一页最容易骗人的一种退化。 */
function syncTxFilterUi() {
  $('#flt-type').value = TX_FILTER.type;
  $('#flt-acc').value = TX_FILTER.accountId;
  $('#flt-cur').value = TX_FILTER.currency;
  $('#flt-party').value = TX_FILTER.partyId;
  $('#flt-cat').value = TX_FILTER.category;
  $('#flt-user').value = TX_FILTER.userId;
  $('#flt-from').value = TX_FILTER.from;
  $('#flt-to').value = TX_FILTER.to;
  $('#flt-q').value = TX_FILTER.q;
}

/** 「记账人」下拉的选项 —— 取值域**由后端下发**（`TXPAGE.actors`），而不是 `DB.members`。
 *
 *  🚨 为什么不能用成员表：记账人**可能已经被移出账本**（成员关系比流水短命），
 *  拿成员表当取值域就会出现「列表里看得见这个人记的账、下拉里却找不到他」——
 *  同一件事在操作日志页（`views/audit.js`）也踩过。
 *
 *  后端那份取值域与列表用的是**同一个筛选范围**（只是不含「记账人」这一条），
 *  所以「下拉里有的选项一定选得出」。选项值**原样回传**给 `?userId=`，
 *  包括「无记账人」那一项 —— 本页不解释那个值是什么意思。 */
export function paintTxActors() {
  const sel = $('#flt-user');
  if (!sel) return;
  const opts = (TXPAGE && TXPAGE.actors) || [];
  const keep = TX_FILTER.userId;
  sel.innerHTML = '<option value="">全部</option>' + opts.map(a =>
    `<option value="${escapeHtml(a.userId)}">${escapeHtml(a.displayName)}（${a.count}）</option>`
  ).join('');
  /* 选中的人**可能不在这批选项里**（他名下的流水被别的筛选条件滤光了，
   * 或者链接里带着一个已经失效的值）——补一个占位项，否则 select 会悄悄跳回
   * 「全部」：界面说「全部」、列表却是筛过的，两边对不上。 */
  if (keep && !opts.some(a => a.userId === keep)) {
    sel.insertAdjacentHTML('beforeend',
      `<option value="${escapeHtml(keep)}">（已无匹配流水）</option>`);
  }
  sel.value = keep || '';
}

export function renderTx(view) {
  TX_SEL.clear();
  view.innerHTML = `
    <div class="between" style="margin-bottom:10px">
      <div class="row" style="gap:8px;align-items:center">
        <button class="btn sm" id="flt-toggle">筛选 ▸</button>
      </div>
      <div class="row" style="gap:6px">
        <select class="select sm" id="tx-export-fmt" style="width:auto">
          <option value="csv">CSV</option>
          <option value="json">JSON</option>
        </select>
        <button class="btn" data-act="tx-export" title="导出流水">导出</button>
        <button class="btn" data-act="tx-import" title="导入流水">导入</button>
      </div>
    </div>
    <div class="filter-bar" id="flt-bar" style="display:none">
      <div class="field compact">
        <label>类型</label>
        <select class="select" id="flt-type">
          <option value="">全部</option>
          <option value="expense">支出</option>
          <option value="income">收入</option>
          <option value="transfer">转账</option>
          <option value="exchange">兑币</option>
          <option value="buy">买入</option>
          <option value="sell">卖出</option>
        </select>
      </div>
      <div class="field compact">
        <label>账户</label>
        <select class="select" id="flt-acc"><option value="">全部</option>${optAccounts('')}</select>
      </div>
      <div class="field compact">
        <label>币种</label>
        <select class="select" id="flt-cur"><option value="">全部</option>${DB.currencies.map(c => `<option value="${c.code}">${c.symbol} ${c.code}</option>`).join('')}</select>
      </div>
      <div class="field compact">
        <label>交易对象</label>
        <select class="select" id="flt-party"><option value="">全部</option>${optParties('')}</select>
      </div>
      <div class="field compact">
        <label>分类</label>
        <select class="select" id="flt-cat">
          <option value="">全部</option>
          ${META.categories.expense.map(c => catOptHTML(c)).join('')}
          ${META.categories.income.map(c => catOptHTML(c, '（收入）')).join('')}
        </select>
      </div>
      <div class="field compact">
        <label>记账人</label>
        <!-- 选项由 paintTxActors() 从后端下发的取值域填 —— 见那个函数的注释：
             不能用 DB.members（记账人可能已被移出账本）。 -->
        <select class="select" id="flt-user"><option value="">全部</option></select>
      </div>
      <div class="field" style="min-width:200px">
        <label>日期</label>
        <div class="row" style="gap:6px;align-items:center">
          <input class="input" id="flt-from" type="date" style="flex:1;min-width:0">
          <span class="muted" style="flex:none">-</span>
          <input class="input" id="flt-to" type="date" style="flex:1;min-width:0">
        </div>
      </div>
      <div class="field" style="flex:1;min-width:140px">
        <label>关键词</label>
        <input class="input" id="flt-q" placeholder="备注 / 标签 / 交易对象">
      </div>
      <button class="btn" id="flt-reset">重置</button>
    </div>

    <div id="tx-summary"></div>

    <div id="tx-list" class="card" style="padding:0"></div>
  `;
  /* 先填「记账人」的选项、再把状态灌回控件 —— 顺序反了的话，select 会在选项
     还是空的时候被赋值，随即被 `paintTxActors` 重建 innerHTML 重置回「全部」。 */
  paintTxActors();
  syncTxFilterUi();

  const fltToggle = $('#flt-toggle');
  const fltBar = $('#flt-bar');
  if (hasActiveFilter()) {
    fltBar.style.display = '';
    fltToggle.textContent = '筛选 ▾';
  }
  fltToggle.addEventListener('click', () => {
    const shown = fltBar.style.display !== 'none';
    fltBar.style.display = shown ? 'none' : '';
    fltToggle.textContent = shown ? '筛选 ▸' : '筛选 ▾';
  });

  ['flt-type', 'flt-acc', 'flt-cur', 'flt-party', 'flt-cat', 'flt-user',
   'flt-from', 'flt-to', 'flt-q'].forEach(id => {
    $('#' + id).addEventListener('input', debounce(async () => {
      TX_FILTER.type = $('#flt-type').value;
      TX_FILTER.accountId = $('#flt-acc').value;
      TX_FILTER.currency = $('#flt-cur').value;
      TX_FILTER.partyId = $('#flt-party').value;
      TX_FILTER.category = $('#flt-cat').value;
      TX_FILTER.userId = $('#flt-user').value;
      TX_FILTER.from = $('#flt-from').value;
      TX_FILTER.to = $('#flt-to').value;
      TX_FILTER.q = $('#flt-q').value.trim();
      TX_FILTER.page = 0;
      TX_SEL.clear();
      await refreshTxList();
    }, 220));
  });
  $('#flt-reset').addEventListener('click', async () => {
    resetTxFilter();
    syncTxFilterUi();   // 状态复位了、控件也得跟着复位（否则界面与列表对不上）
    TX_SEL.clear();
    await refreshTxList();
  });

  paintTxSummary();
  paintTxList();
}

/** 只刷新列表区，避免整页重绘 */

export async function refreshTxList() {
  try {
    setTXPAGE(await API.transactions(txQuery()));
    // 「记账人」的取值域与列表**同一次请求**下发（后端保证同一个口径），
    // 所以每次刷新都要跟着重填 —— 筛选一变，可选的记账人也在变。
    paintTxActors();
    paintTxSummary();
    paintTxList();
    syncRoute(true);
  } catch (err) { handleError(err); }
}

export function paintTxSummary() {
  const box = $('#tx-summary');
  if (!box || !TXPAGE) return;
  const s = TXPAGE.summary;
  box.innerHTML = `<div class="grid grid-3" style="margin-bottom:10px">
    <div class="kpi"><div class="label">筛选结果</div><div class="v">${TXPAGE.total}</div><div class="sub">笔交易</div></div>
    <div class="kpi inc"><div class="label">收入合计</div><div class="v">${fmtBase(s.income)}</div><div class="sub">按基准币种折算</div></div>
    <div class="kpi exp"><div class="label">支出合计</div><div class="v">${fmtBase(s.expense)}</div><div class="sub">按基准币种折算</div></div>
  </div>`;
}

export function paintTxList() {
  const list = $('#tx-list');
  if (!list || !TXPAGE) return;
  const items = TXPAGE.items || [];
  PAGE_IDS.tx = items.map(t => t.id);

  if (!items.length) {
    PAGE_IDS.tx = [];
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">没有匹配的交易</div>';
    return;
  }
  let h = selBarHTML('tx', `全选本页（${PAGE_IDS.tx.length}）`);
  h += '<div class="list-card">' + items.map(t => txRow(t, { selectable: true })).join('') + '</div>';
  if (TXPAGE.pages > 1) {
    h += `<div class="between" style="padding:10px;border-top:1px solid var(--border)">
      <span class="muted small">第 ${TXPAGE.page + 1} / ${TXPAGE.pages} 页 · 共 ${TXPAGE.total} 笔</span>
      <div class="row" style="gap:6px">
        <button class="btn sm" id="tx-prev" ${TXPAGE.page === 0 ? 'disabled' : ''}>上一页</button>
        <button class="btn sm" id="tx-next" ${TXPAGE.page >= TXPAGE.pages - 1 ? 'disabled' : ''}>下一页</button>
      </div>
    </div>`;
  }
  list.innerHTML = h;
  syncSelUi('tx');
  if (TXPAGE.pages > 1) {
    $('#tx-prev').onclick = async () => { TX_FILTER.page--; TX_SEL.clear(); await refreshTxList(); };
    $('#tx-next').onclick = async () => { TX_FILTER.page++; TX_SEL.clear(); await refreshTxList(); };
  }
}
