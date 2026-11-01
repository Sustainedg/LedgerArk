/* ============================================================
 * 投资 · 待实现损益（浮动）
 *
 * 「待实现」= 还拿在手上、没卖掉的那部分浮动盈亏（当前市值 − 剩余持仓成本）。
 * 措辞上仍补一个「浮动」：只写「待实现」容易被读成「还没到账的钱」，
 * 而它的真实含义是「卖了才会变成真的」。
 *
 * ⚠️ 没有配行情价的标的，市值按**成本价**兜底 ⇒ 待实现损益恒为 0。
 * 这类标的会单独列在下面（与持仓页同一份 `unpricedInstruments`）——
 * 不提示的话用户会以为「这只票居然一分不赚」，其实是没给它价格。
 * ============================================================ */
import { escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtBaseSigned, fmtPrice, fmtQty } from '../../core/format.js';
import { INVESTMENT } from '../../core/store.js';
import { kpiCard, kpiGrid } from '../../ui/form-controls.js';

export function renderInvestUnrealized(body) {
  const b = (INVESTMENT && INVESTMENT.unrealized) || { items: [], totals: {}, unpricedInstruments: [] };
  const items = b.items || [];
  const t = b.totals || {};
  const unpriced = b.unpricedInstruments || [];

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">
        还没卖出的部分，按当前单价估算 —— <b>浮动</b>盈亏，卖了才会变成已实现。
      </div>
    </div>

    ${kpiGrid([
      kpiCard('持仓成本', fmtBase(num(t.cost)), '剩余未卖部分'),
      kpiCard('当前市值', fmtBase(num(t.marketValue)), '数量 × 最新单价'),
      kpiCard('待实现损益', fmtBaseSigned(num(t.unrealized)), '市值 − 成本', num(t.unrealized) >= 0 ? 'gain' : 'loss'),
      kpiCard('浮动率', num(t.cost) > 0 ? (num(t.unrealized) / num(t.cost) * 100).toFixed(2) + '%' : '—', '待实现 / 持仓成本', num(t.unrealized) >= 0 ? 'gain' : 'loss'),
    ])}

    ${unpriced.length ? `<div class="notice warn" style="margin-bottom:14px">
      以下标的还没有行情价，市值按<b>持仓成本价</b>估算，因此它们的待实现损益显示为 0：
      ${unpriced.map(c => escapeHtml(c)).join('、')}。
      当前界面无录入入口，经 API 写入日价后即可按行情估值。
    </div>` : ''}

    ${items.length ? `<div class="card"><table class="tbl"><thead><tr>
        <th>标的</th><th class="right">数量</th><th class="right">均价</th>
        <th class="right">现价</th><th class="right">成本</th>
        <th class="right">市值</th><th class="right">待实现损益</th>
      </tr></thead><tbody>
      ${items.map(i => `<tr>
        <td>${escapeHtml(i.name || i.code)}
          ${i.priced ? '' : '<span class="badge warn" style="margin-left:4px">按成本价估算</span>'}
          <div class="muted small">${escapeHtml(i.code)}</div></td>
        <td class="right">${escapeHtml(fmtQty(i.qty))}</td>
        <td class="right">${escapeHtml(fmtPrice(i.avgCost))}</td>
        <td class="right">${escapeHtml(fmtPrice(i.price))}</td>
        <td class="right">${fmtBase(num(i.cost))}</td>
        <td class="right">${fmtBase(num(i.marketValue))}</td>
        <td class="right" style="color:${num(i.unrealized) >= 0 ? 'var(--gain)' : 'var(--loss)'};font-weight:700">
          ${fmtBaseSigned(num(i.unrealized))}</td>
      </tr>`).join('')}
    </tbody></table></div>` : '<div class="empty">投资范围内还没有持仓</div>'}
  `;
}
