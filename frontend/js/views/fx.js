/* ============================================================
 * 视图：汇兑（已实现汇兑损益明细）。
 * ------------------------------------------------------------
 * `FX_PERIODS` / `fxPanelHTML` / `fxRangeLabel` 原在 `views/stats.js` 里，
 * 由本页 import 复用。2026-10-14 统计页整页移除，这三个出口就搬到了这里 ——
 * 它们本来就只服务「汇兑损益」这一件事（周期按钮组 + 明细面板），
 * 留在这一页比留在别处更合理。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, $$, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtBaseSigned, fmtDate, fmtMoney, fxPnlTag } from '../core/format.js';
import { handleError } from '../core/notify.js';
import { syncRoute } from '../core/router.js';
import { FXPAGE, FX_FILTER, setFXPAGE } from '../core/store.js';

export function renderFx(view) {
  const d = FXPAGE || { range: {}, totals: {}, items: [] };
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small" style="max-width:560px">
        兑币产生的<b>已实现</b>汇兑损益：转出腿按成交时的结算汇率（写库即冻结）、转入腿按交易日中间价折算，
        差额计入汇兑损益，并已并入总览页的收入 / 支出。外币持仓的未实现浮盈浮亏不在此列。
      </div>
      <div class="seg" id="fx-period">
        ${FX_PERIODS.map(x => `<button data-p="${x.p}" class="${x.p === FX_FILTER.period ? 'active' : ''}">${x.lbl}</button>`).join('')}
      </div>
    </div>
    <div class="card">
      <div class="card-h"><h3>汇兑损益明细</h3><span class="muted small" id="fx-range">${fxRangeLabel(d.range)}</span></div>
      <div id="fx-panel">${fxPanelHTML(d, { listId: 'fx-detail-list', collapsed: false })}</div>
    </div>
  `;
  $$('#fx-period button').forEach(b => b.addEventListener('click', async () => {
    FX_FILTER.period = b.dataset.p;
    $$('#fx-period button').forEach(x => x.classList.toggle('active', x === b));
    try {
      setFXPAGE(await API.fxPnl(FX_FILTER));
      $('#fx-panel').innerHTML = fxPanelHTML(FXPAGE, { listId: 'fx-detail-list', collapsed: false });
      const label = $('#fx-range');
      if (label) label.textContent = fxRangeLabel(FXPAGE.range);
      syncRoute(true);
    } catch (err) { handleError(err); }
  }));
}

/* ============================================================
 * 汇兑损益面板（区间汇总 + 逐笔明细）
 * ------------------------------------------------------------
 * 数字全部由后端算好（`GET /api/fx-pnl`；`/api/stats` 的 `fx` 块形状不同，
 * 这里两种都认，面板不自己算钱）。
 * ============================================================ */
export const FX_PERIODS = [
  { p: 'all', lbl: '全部' },
  { p: 'year', lbl: '本年' },
  { p: '3m', lbl: '近 3 月' },
  { p: 'month', lbl: '本月' },
];

export function fxRangeLabel(range) {
  if (!range || !range.from) return '全部时间';
  return `${range.from} ~ ${range.to || '今天'}`;
}

export function fxPanelHTML(fx, { listId = 'fx-detail-list', collapsed = false } = {}) {
  const t = fx.totals || fx || {};
  const count = num(t.count);
  if (!count) return '<div class="empty">区间内还没有兑币记录</div>';

  const gain = num(t.gain), loss = num(t.loss), net = num(t.net);
  const rows = (fx.items || []).map(r => `
    <div class="row2">
      <div style="min-width:0;flex:1">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <strong style="font-size:13.5px">${escapeHtml(r.fromCurrency)} → ${escapeHtml(r.toCurrency)}</strong>
          <span class="badge fx">兑币</span>
        </div>
        <div class="muted small" style="margin-top:2px">
          ${fmtDate(r.date)} · ${escapeHtml(r.fromAccountName || '—')} → ${escapeHtml(r.toAccountName || '—')}
          ${r.note ? ' · ' + escapeHtml(r.note) : ''}
        </div>
      </div>
      <div style="text-align:right">
        <div class="amt">${fmtMoney(num(r.amount), r.fromCurrency)} → ${fmtMoney(num(r.toAmount), r.toCurrency)}</div>
        <div class="muted small">≈ ${fmtBase(num(r.baseAmount))}</div>
      </div>
      <div style="text-align:right;min-width:130px">${fxPnlTag(r.fxAmount)}</div>
    </div>`).join('');

  return `
    <div class="row" style="gap:26px;flex-wrap:wrap;margin-bottom:10px">
      <div><div class="muted small">汇兑收益</div><div class="fx-pnl gain" style="font-size:15px">${fmtBase(gain)}</div></div>
      <div><div class="muted small">汇兑损失</div><div class="fx-pnl loss" style="font-size:15px">${fmtBase(loss)}</div></div>
      <div><div class="muted small">净额</div><div class="fx-pnl ${net > 0 ? 'gain' : net < 0 ? 'loss' : ''}" style="font-size:15px">${fmtBaseSigned(net)}</div></div>
      <div><div class="muted small">兑币笔数</div><div style="font-size:15px">${count}</div></div>
    </div>
    <div class="list-card" id="${listId}" ${collapsed ? 'hidden' : ''}>${rows}</div>
  `;
}
