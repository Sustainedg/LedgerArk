/* ============================================================
 * 视图：凭证（试算平衡 + 分录明细）。
 * ------------------------------------------------------------
 * 凭证明细按**会计凭证**的版式渲染：抬头是「凭证号 / 来源 / 日期 / 摘要」，
 * 下面是「会计科目 × 借方 × 贷方」的分录表，末尾一行合计 —— 借贷两栏
 * 一行只落一边，与纸质记账凭证的画法一致。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, $$, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtBaseSigned, fmtPrice, fmtQty } from '../core/format.js';
import { handleError } from '../core/notify.js';
import { syncRoute } from '../core/router.js';
import { DB, JRPAGE, JRTRIAL, JR_FILTER, setJRPAGE } from '../core/store.js';

/* ============================================================
 * 十五、视图：凭证（试算平衡 + 分录明细）
 * ============================================================ */
export const JR_PERIODS = [
  { p: 'all', lbl: '全部' },
  { p: 'year', lbl: '本年' },
  { p: '3m', lbl: '近 3 月' },
  { p: 'month', lbl: '本月' },
];

export function trialBalancedBadge(tb) {
  const totals = (tb && tb.totals) || {};
  if (!tb) return '<span class="muted small">未加载</span>';
  return tb.balanced
    ? '<span class="fx-pnl gain">借贷平衡</span>'
    : `<span class="fx-pnl loss">不平衡 · 差额 ${fmtBaseSigned(num(totals.diff))}</span>`;
}

export function trialBalanceRows(tb) {
  const rows = (tb && tb.rows) || [];
  if (!rows.length) return '<div class="row2"><div class="meta muted">暂无分录</div></div>';
  return rows.map(r => `
    <div class="row2">
      <div class="meta">
        <strong style="font-size:13.5px">${escapeHtml(r.name)}</strong>
        ${r.isSystem ? '<span class="badge" style="margin-left:6px">系统</span>' : ''}
        <div class="muted small">${escapeHtml(r.nature || '—')} · ${escapeHtml(r.currency || '—')}</div>
      </div>
      <div style="min-width:96px;text-align:right;font-variant-numeric:tabular-nums" class="muted small">${fmtBase(r.debit)}</div>
      <div style="min-width:96px;text-align:right;font-variant-numeric:tabular-nums" class="muted small">${fmtBase(r.credit)}</div>
      <div style="min-width:112px;text-align:right;font-variant-numeric:tabular-nums"><strong>${fmtBaseSigned(r.balance)}</strong></div>
    </div>`).join('');
}

/** 凭证来源标签。结转凭证由月末结账自动生成，标出来免得被误读成业务流水。 */

export function entrySourceLabel(e) {
  if (e.isOpening) return '期初建账';
  if (e.sourceType === 'closing') return '结转损益';
  return '流水';
}

/**
 * 分录行：一行只落借方或贷方其中一栏，另一栏留空 —— 会计凭证的通行画法。
 *
 * 科目名取后端下发的 `label`：买卖凭证的两条腿是「资金账户·腿类型」
 * （`现金钱包·股票` / `现金钱包·现金`），其余就是科目本名。
 * 副行分两种，都由后端标好：**数量腿**（买卖的持仓那一条）写「数量 + 单价」，
 * 外币行写「原币 + 汇率」；本位币普通行没有副行。
 */

export function voucherLineHTML(l) {
  const isDr = l.direction === 'debit';
  const base = Math.abs(num(l.baseSigned));
  const foreign = DB.settings && l.currency && l.currency !== DB.settings.baseCurrency;
  const sub = l.isQty
    ? `${escapeHtml(l.currency)} · 数量 ${escapeHtml(fmtQty(l.amount))}`
      + `${l.unit ? ' ' + escapeHtml(l.unit) : ''} · 均价 ${fmtPrice(l.rate)}`
    : (foreign
      ? `原币 ${escapeHtml(l.currency)} ${num(l.amount).toFixed(2)} · 汇率 ${fmtPrice(l.rate)}`
      : '');
  return `
    <tr>
      <td>
        <div class="vch-acc">${escapeHtml(l.label || l.accountName)}</div>
        ${sub ? `<div class="vch-sub">${sub}</div>` : ''}
      </td>
      <td class="vch-num${isDr ? ' dr' : ''}">${isDr ? fmtBase(base) : ''}</td>
      <td class="vch-num${isDr ? '' : ' cr'}">${isDr ? '' : fmtBase(base)}</td>
    </tr>`;
}

export function voucherHTML(e) {
  const rows = (e.lines || []).map(voucherLineHTML).join('');
  return `
    <article class="voucher${e.balanced ? '' : ' unbalanced'}">
      <div class="voucher-h">
        <span class="voucher-no">${escapeHtml(e.voucherNo || '—')}</span>
        <span class="badge${e.sourceType === 'closing' ? ' accent' : ''}">${entrySourceLabel(e)}</span>
        <span class="muted small">共 ${(e.lines || []).length} 行</span>
        <span class="voucher-date">${e.isOpening ? '期初' : escapeHtml(e.date)}</span>
      </div>
      <div class="voucher-desc">摘要：${escapeHtml(e.description || '(无摘要)')}</div>
      <div class="voucher-t-wrap">
        <table class="voucher-t">
          <thead>
            <tr><th>会计科目</th><th class="vch-num">借方金额</th><th class="vch-num">贷方金额</th></tr>
          </thead>
          <tbody>${rows}</tbody>
          <tfoot>
            <tr>
              <td>合计</td>
              <td class="vch-num">${fmtBase(e.debit)}</td>
              <td class="vch-num">${fmtBase(e.credit)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <div class="voucher-f">
        ${e.balanced ? '<span class="fx-pnl gain">借贷平衡</span>' : '<span class="fx-pnl loss">未配平 · 借贷不等</span>'}
      </div>
    </article>`;
}

export function journalListHTML(page) {
  const items = (page && page.items) || [];
  return items.length
    ? items.map(voucherHTML).join('')
    : '<div class="empty">该区间没有凭证</div>';
}

export function journalCountHTML(page) {
  const n = (page && page.count) || 0;
  const bad = (page && page.unbalanced) || 0;
  return bad
    ? `${n} 张 · <span class="fx-pnl loss">${bad} 张未配平</span>`
    : `${n} 张 · 全部配平`;
}

export function renderJournal(view) {
  const tb = JRTRIAL;
  const totals = (tb && tb.totals) || {};
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small" style="max-width:620px">
        这里是<b>账务口径</b>：每笔业务生成一张复式凭证，借贷必须相等；账户的期初余额也已入账
        （对方科目「期初权益」），因此全账借方合计恒等于贷方合计。
        月末结账会额外追加一张<b>「结转损益」</b>凭证，把当期损益结平到「结转损益」科目。
        账户页里的系统科目余额就是从这里反推的。
      </div>
      <div class="seg" id="jr-period">
        ${JR_PERIODS.map(x => `<button data-p="${x.p}" class="${x.p === JR_FILTER.period ? 'active' : ''}">${x.lbl}</button>`).join('')}
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>试算平衡表</h3>
        <span class="muted small">借 ${fmtBase(totals.debit)} · 贷 ${fmtBase(totals.credit)} · ${trialBalancedBadge(tb)}</span>
      </div>
      <div class="list-card">
        <div class="row2" style="color:var(--muted);font-weight:500">
          <div class="meta">科目</div>
          <div style="min-width:96px;text-align:right">借方合计</div>
          <div style="min-width:96px;text-align:right">贷方合计</div>
          <div style="min-width:112px;text-align:right">余额</div>
        </div>
        ${trialBalanceRows(tb)}
      </div>
    </div>

    <div class="card">
      <div class="card-h">
        <h3>凭证明细</h3>
        <span class="muted small" id="jr-range">${journalCountHTML(JRPAGE)}</span>
      </div>
      <div class="voucher-list" id="jr-list">${journalListHTML(JRPAGE)}</div>
    </div>
  `;
  $$('#jr-period button').forEach(b => b.addEventListener('click', async () => {
    JR_FILTER.period = b.dataset.p;
    $$('#jr-period button').forEach(x => x.classList.toggle('active', x === b));
    try {
      setJRPAGE(await API.journalEntries(JR_FILTER));
      const list = $('#jr-list');
      const label = $('#jr-range');
      if (list) list.innerHTML = journalListHTML(JRPAGE);
      if (label) label.innerHTML = journalCountHTML(JRPAGE);
      syncRoute(true);
    } catch (err) { handleError(err); }
  }));
}
