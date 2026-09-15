/* ============================================================
 * 视图：持仓（按标的聚合，持仓科目唯一的展示出口）。
 * ============================================================ */
import { $, $$, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtBaseSigned, fmtPrice, fmtQty } from '../core/format.js';
import { POSITIONS, POS_KIND_FILTER } from '../core/store.js';
import { securityKindLabel } from '../ui/form-controls.js';

export function renderPositions(view) {
  const p = POSITIONS || { items: [], totals: {} };
  const items = p.items || [];
  const totals = p.totals || {};
  const kinds = Array.from(new Set(items.map(x => x.kind).filter(Boolean)));
  const shown = POS_KIND_FILTER.kind ? items.filter(x => x.kind === POS_KIND_FILTER.kind) : items;
  const unpriced = p.unpricedInstruments || [];

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">持仓按「标的」聚合，承载数量与成本的科目由系统自动维护，不出现在账户页。成本按「${escapeHtml(p.methodLabel || '移动加权平均')}」结转，可在设置页切换。</div>
      <div class="row" style="gap:8px">
        <div class="seg" id="pos-kind">
          <button data-k="">全部</button>
          ${kinds.map(k => `<button data-k="${escapeHtml(k)}">${escapeHtml(securityKindLabel(k))}</button>`).join('')}
        </div>
        <button class="btn" data-act="add-instrument">+ 新增标的</button>
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">持仓成本</div><div class="v">${fmtBase(num(totals.cost))}</div><div class="sub">${items.length} 只标的</div></div>
      <div class="kpi"><div class="label">当前市值</div><div class="v">${fmtBase(num(totals.marketValue))}</div><div class="sub">数量 × 最新单价</div></div>
      <div class="kpi ${num(totals.unrealized) >= 0 ? 'inc' : 'exp'}"><div class="label">未实现损益</div><div class="v">${fmtBaseSigned(num(totals.unrealized))}</div><div class="sub">市值 − 持仓成本</div></div>
      <div class="kpi ${num(totals.realized) >= 0 ? 'inc' : 'exp'}"><div class="label">已实现损益</div><div class="v">${fmtBaseSigned(num(totals.realized))}</div><div class="sub">已卖出部分累计</div></div>
    </div>

    ${unpriced.length ? `<div class="notice warn" style="margin-bottom:14px">
      以下标的还没有行情价，市值暂按<b>持仓成本价</b>估算（未实现损益因此为 0）。
      到「设置 · 币种与汇率」填一个单价，就会改按行情估值：
      ${unpriced.map(c => escapeHtml(c)).join('、')}
    </div>` : ''}

    ${shown.length
      ? `<div class="grid grid-2">${shown.map(posCardHTML).join('')}</div>`
      : `<div class="empty">${items.length ? '该类型下没有持仓' : '还没有持仓。到「记一笔 · 买入」里选一个资金账户和标的，持仓会自动出现在这里。'}</div>`}
  `;

  $$('#pos-kind button').forEach(b => {
    b.classList.toggle('active', b.dataset.k === POS_KIND_FILTER.kind);
    b.addEventListener('click', () => {
      POS_KIND_FILTER.kind = b.dataset.k;
      renderPositions(view);
    });
  });
}

/** 一只标的的持仓卡片：数量/均价/现价 + 成本/市值/浮动 + 已实现。 */

export function posCardHTML(x) {
  const pnl = num(x.unrealized);
  const real = num(x.realized);
  const qty = num(x.qty);
  const oversold = num(x.oversoldQty);
  return `<div class="card">
    <div class="between" style="margin-bottom:10px">
      <div style="min-width:0">
        <div style="font-weight:700;font-size:15px">${escapeHtml(x.name || x.code)}</div>
        <div class="muted small">
          ${escapeHtml(x.code)} · ${escapeHtml(securityKindLabel(x.kind))}
          ${x.priced ? '' : '<span class="badge warn" style="margin-left:6px">按成本价估算</span>'}
          ${qty <= 0 ? '<span class="badge" style="margin-left:6px">已清仓</span>' : ''}
          ${oversold > 0 ? `<span class="badge exp" style="margin-left:6px">超卖 ${escapeHtml(fmtQty(oversold))}</span>` : ''}
        </div>
      </div>
    </div>

    <div class="grid grid-3">
      <div><div class="muted small">持仓数量</div><div style="font-weight:700">${escapeHtml(fmtQty(qty))}</div></div>
      <div><div class="muted small">持仓均价</div><div style="font-weight:700">${escapeHtml(fmtPrice(x.avgCost))}</div></div>
      <div><div class="muted small">${x.priced ? '最新单价' : '成本价（无行情）'}</div><div style="font-weight:700">${escapeHtml(fmtPrice(x.price))}</div></div>
    </div>

    <div class="sep"></div>

    <div class="grid grid-3">
      <div><div class="muted small">持仓成本</div><div style="font-weight:700">${fmtBase(num(x.cost))}</div></div>
      <div><div class="muted small">当前市值</div><div style="font-weight:700">${fmtBase(num(x.marketValue))}</div></div>
      <div><div class="muted small">未实现损益</div><div style="font-weight:700;color:${pnl >= 0 ? 'var(--inc)' : 'var(--exp)'}">${fmtBaseSigned(pnl)}</div></div>
    </div>

    <div class="between" style="margin-top:10px">
      <span class="muted small">已实现损益（已卖出部分）</span>
      <span style="font-weight:700;color:${real >= 0 ? 'var(--inc)' : 'var(--exp)'}">${fmtBaseSigned(real)}</span>
    </div>
  </div>`;
}
