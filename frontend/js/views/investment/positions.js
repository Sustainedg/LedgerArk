/* ============================================================
 * 投资 · 持仓数据
 *
 * 与旧「持仓」页的差别：这里只列**投资范围内**的标的（后端由买入流水的资金腿
 * 派生归属），并且每只票会披露「有几笔买入来自范围外」。
 *
 * 数字一个都不自己算：数量 / 成本 / 市值 / 未实现 / 已实现全部来自
 * `GET /api/investment` 的 `positions` 块，与账户详情页、试算平衡表同一出口。
 * ============================================================ */
import { $$, escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtBaseSigned, fmtPrice, fmtQty } from '../../core/format.js';
import { INVESTMENT, INVEST_KIND_FILTER } from '../../core/store.js';
import { securityKindLabel } from '../../ui/form-controls.js';

export function renderInvestPositions(body) {
  const p = (INVESTMENT && INVESTMENT.positions) || { items: [], totals: {} };
  const items = p.items || [];
  const totals = p.totals || {};
  const kinds = Array.from(new Set(items.map(x => x.instrumentKind).filter(Boolean)));
  const shown = INVEST_KIND_FILTER.kind
    ? items.filter(x => x.instrumentKind === INVEST_KIND_FILTER.kind)
    : items;
  const unpriced = p.unpricedInstruments || [];

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">
        只统计<b>投资范围内</b>的标的；归属由买入时的资金账户派生（持仓科目本身没有分组）。
        成本按「${escapeHtml(p.costMethodLabel || '移动加权平均')}」结转，可在设置页切换。
      </div>
      <div class="seg" id="inv-kind">
        <button data-k="">全部</button>
        ${kinds.map(k => `<button data-k="${escapeHtml(k)}">${escapeHtml(securityKindLabel(k))}</button>`).join('')}
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">持仓成本</div><div class="v">${fmtBase(num(totals.cost))}</div><div class="sub">${items.length} 只标的</div></div>
      <div class="kpi"><div class="label">当前市值</div><div class="v">${fmtBase(num(totals.marketValue))}</div><div class="sub">数量 × 最新单价</div></div>
      <div class="kpi ${num(totals.unrealized) >= 0 ? 'gain' : 'loss'}"><div class="label">未实现损益</div><div class="v">${fmtBaseSigned(num(totals.unrealized))}</div><div class="sub">市值 − 持仓成本</div></div>
      <div class="kpi ${num(totals.realized) >= 0 ? 'gain' : 'loss'}"><div class="label">已实现损益</div><div class="v">${fmtBaseSigned(num(totals.realized))}</div><div class="sub">已卖出部分累计</div></div>
    </div>

    ${unpriced.length ? `<div class="notice warn" style="margin-bottom:14px">
      以下标的还没有行情价，市值暂按<b>持仓成本价</b>估算（未实现损益因此为 0）。
      到「设置 · 币种与汇率」填一个单价，就会改按行情估值：
      ${unpriced.map(c => escapeHtml(c)).join('、')}
    </div>` : ''}

    ${shown.length
      ? `<div class="grid grid-2">${shown.map(cardHTML).join('')}</div>`
      : `<div class="empty">${items.length ? '该类型下没有持仓' : '投资范围内还没有持仓。到「记一笔 · 买入」用范围内的账户买一笔，它会自动出现在这里。'}</div>`}
  `;

  $$('#inv-kind button', body).forEach(b => {
    b.classList.toggle('active', b.dataset.k === INVEST_KIND_FILTER.kind);
    b.addEventListener('click', () => {
      INVEST_KIND_FILTER.kind = b.dataset.k;
      renderInvestPositions(body);
    });
  });
}

function cardHTML(x) {
  const pnl = num(x.unrealized);
  const real = num(x.realized);
  const qty = num(x.qty);
  const oversold = num(x.oversoldQty);
  const hitch = num(x.outOfScopeBuyCount);
  return `<div class="card">
    <div class="between" style="margin-bottom:10px">
      <div style="min-width:0">
        <div style="font-weight:700;font-size:15px">${escapeHtml(x.name || x.code)}</div>
        <div class="muted small">
          ${escapeHtml(x.code)} · ${escapeHtml(securityKindLabel(x.instrumentKind))}
          ${x.priced ? '' : '<span class="badge warn" style="margin-left:6px">按成本价估算</span>'}
          ${qty <= 0 ? '<span class="badge" style="margin-left:6px">已清仓</span>' : ''}
          ${oversold > 0 ? `<span class="badge exp" style="margin-left:6px">超卖 ${escapeHtml(fmtQty(oversold))}</span>` : ''}
        </div>
      </div>
    </div>

    <div class="grid grid-3" style="gap:10px">
      <div><div class="muted small">持仓数量</div><div style="font-weight:700;font-size:15px">${escapeHtml(fmtQty(qty))}</div></div>
      <div><div class="muted small">持仓均价</div><div style="font-weight:700;font-size:15px">${escapeHtml(fmtPrice(x.avgCost))}</div></div>
      <div><div class="muted small">${x.priced ? '最新单价' : '成本价（无行情）'}</div><div style="font-weight:700;font-size:15px">${escapeHtml(fmtPrice(x.price))}</div></div>
    </div>

    <div class="sep"></div>

    <div class="grid grid-3" style="gap:10px">
      <div><div class="muted small">持仓成本</div><div style="font-weight:700;font-size:15px">${fmtBase(num(x.cost))}</div></div>
      <div><div class="muted small">当前市值</div><div style="font-weight:700;font-size:15px">${fmtBase(num(x.marketValue))}</div></div>
      <div><div class="muted small">未实现损益</div><div style="font-weight:700;font-size:15px;color:${pnl >= 0 ? 'var(--gain)' : 'var(--loss)'}">${fmtBaseSigned(pnl)}</div></div>
    </div>

    <div class="between" style="margin-top:10px;padding-top:8px;border-top:1px dashed var(--border)">
      <span class="muted small">已实现损益（已卖出部分）</span>
      <span style="font-weight:700;color:${real >= 0 ? 'var(--gain)' : 'var(--loss)'}">${fmtBaseSigned(real)}</span>
    </div>

    ${hitch > 0 ? `<div class="notice" style="margin-top:10px">
      其中 <b>${hitch}</b> 笔买入（${fmtBase(num(x.outOfScopeBuyBase))}）来自<b>范围外</b>的账户。
      归属规则是「任一买入在范围内 ⇒ 整仓纳入」，所以这部分钱跟着进来了 ——
      不想要它就把那几笔买入改到范围内的账户上。
    </div>` : ''}
  </div>`;
}
