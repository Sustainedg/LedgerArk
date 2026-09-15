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

export const TX_PAGE_SIZE = 50;

export function txQuery() {
  return {
    ...txFilterBody(),
    page: TX_FILTER.page,
    size: TX_PAGE_SIZE,
  };
}

/** 只含筛选条件的请求体，供「删除筛选结果」复用同一套条件（不带分页）。 */

export function txFilterBody() {
  return {
    type: TX_FILTER.type || undefined,
    accountId: TX_FILTER.accountId || undefined,
    tagIds: TX_FILTER.tagIds.length ? TX_FILTER.tagIds : undefined,
    partyId: TX_FILTER.partyId || undefined,
    currency: TX_FILTER.currency || undefined,
    category: TX_FILTER.category || undefined,
    q: TX_FILTER.q || undefined,
    from: TX_FILTER.from || undefined,
    to: TX_FILTER.to || undefined,
  };
}

export function renderTx(view) {
  TX_SEL.clear();
  // 已结账的期间是封存的：这些月份连新增都会被后端 400 顶回来，
  // 与其等用户填完表再报错，不如在列表顶上先说清楚。
  const closed = (DB.closedPeriods || []);
  const lockHint = closed.length
    ? `<div class="badge warn" style="font-size:12px;padding:6px 10px;margin-bottom:12px">
         <span>🔒</span> ${closed.length} 个期间已结账（${closed.slice(-3).map(escapeHtml).join('、')}${closed.length > 3 ? ' 等' : ''}），
         这些月份的流水已锁定，需改动请先反结账
         <button class="btn sm" style="margin-left:8px" data-act="goto-closing">去月末结账</button>
       </div>`
    : '';
  view.innerHTML = `
    ${lockHint}
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">所有交易按时间倒序，支持按账户 / 类型 / 标签 / 交易对象 / 币种 / 日期范围筛选。</div>
      <button class="btn primary" data-act="new-tx">记一笔</button>
    </div>
    <div class="filter-bar">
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
        <label>开始</label>
        <input class="input" id="flt-from" type="date">
      </div>
      <div class="field compact">
        <label>结束</label>
        <input class="input" id="flt-to" type="date">
      </div>
      <div class="field" style="flex:1;min-width:140px">
        <label>关键词</label>
        <input class="input" id="flt-q" placeholder="备注 / 标签 / 交易对象">
      </div>
      <button class="btn" id="flt-reset">重置</button>
      <button class="btn danger" data-act="tx-del-filtered" title="删除当前筛选条件下的全部流水（进回收站）">
        删除筛选结果
      </button>
    </div>

    <div id="tx-summary"></div>

    <div id="tx-list" class="card" style="padding:0"></div>
  `;
  $('#flt-type').value = TX_FILTER.type;
  $('#flt-acc').value = TX_FILTER.accountId;
  $('#flt-cur').value = TX_FILTER.currency;
  $('#flt-party').value = TX_FILTER.partyId;
  $('#flt-cat').value = TX_FILTER.category;
  $('#flt-from').value = TX_FILTER.from;
  $('#flt-to').value = TX_FILTER.to;
  $('#flt-q').value = TX_FILTER.q;

  ['flt-type', 'flt-acc', 'flt-cur', 'flt-party', 'flt-cat', 'flt-from', 'flt-to', 'flt-q'].forEach(id => {
    $('#' + id).addEventListener('input', debounce(async () => {
      TX_FILTER.type = $('#flt-type').value;
      TX_FILTER.accountId = $('#flt-acc').value;
      TX_FILTER.currency = $('#flt-cur').value;
      TX_FILTER.partyId = $('#flt-party').value;
      TX_FILTER.category = $('#flt-cat').value;
      TX_FILTER.from = $('#flt-from').value;
      TX_FILTER.to = $('#flt-to').value;
      TX_FILTER.q = $('#flt-q').value.trim();
      TX_FILTER.page = 0;
      // 换筛选条件后原来的勾选可能已经不在结果里，清空避免删到看不见的行
      TX_SEL.clear();
      await refreshTxList();
    }, 220));
  });
  $('#flt-reset').addEventListener('click', async () => {
    resetTxFilter();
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
    paintTxSummary();
    paintTxList();
    // 筛选 / 翻页写进地址栏（原地改写，不占历史）：链接可复制、刷新可复现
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
  PAGE_IDS.tx = TXPAGE.items.map(t => t.id);

  if (!TXPAGE.items.length) {
    PAGE_IDS.tx = [];
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">没有匹配的交易</div>';
    return;
  }
  let h = selBarHTML('tx', `全选本页（${PAGE_IDS.tx.length}）`);
  h += '<div class="list-card">' + TXPAGE.items.map(t => txRow(t, { selectable: true })).join('') + '</div>';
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
    // 翻页后本页内容全变，勾选一并清掉（勾选只作用于当前页）
    $('#tx-prev').onclick = async () => { TX_FILTER.page--; TX_SEL.clear(); await refreshTxList(); };
    $('#tx-next').onclick = async () => { TX_FILTER.page++; TX_SEL.clear(); await refreshTxList(); };
  }
}
