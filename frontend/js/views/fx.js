/* ============================================================
 * 视图：汇兑（已实现汇兑损益明细）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, $$ } from '../core/dom.js';
import { handleError } from '../core/notify.js';
import { syncRoute } from '../core/router.js';
import { FXPAGE, FX_FILTER, setFXPAGE } from '../core/store.js';
import { FX_PERIODS, fxPanelHTML, fxRangeLabel } from '../views/stats.js';

export function renderFx(view) {
  const d = FXPAGE || { range: {}, totals: {}, items: [] };
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small" style="max-width:560px">
        兑币产生的<b>已实现</b>汇兑损益：转出腿按成交时的结算汇率（写库即冻结）、转入腿按交易日中间价折算，
        差额计入汇兑损益并已并入统计页的收入 / 支出。外币持仓的未实现浮盈浮亏不在此列。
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
