/* ============================================================
 * 投资 · 已实现损益
 *
 * 「已实现」= **已经卖出**、落袋为安的那部分盈亏（卖出收入 − 那批的持仓成本）。
 * 与「待实现（浮动）」的区别只在于有没有卖 —— 同一只票可以同时有两者。
 *
 * 成本走后端 `positions.sell_costs`（按设置里的 加权平均 / FIFO 结转），
 * 这里一列都不重算。改成本方法会同时改这里的每一个数，这是对的。
 * ============================================================ */
import { escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtBaseSigned, fmtQty } from '../../core/format.js';
import { INVESTMENT } from '../../core/store.js';

export function renderInvestRealized(body) {
  const b = (INVESTMENT && INVESTMENT.realized) || { items: [], lots: [], totals: {} };
  const items = b.items || [];
  const lots = b.lots || [];
  const total = num((b.totals || {}).amount);

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">
        已经卖出的部分累计盈亏。卖出收入减去那批的持仓成本；成本按设置里的方法结转。
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi ${total >= 0 ? 'gain' : 'loss'}"><div class="label">已实现合计</div><div class="v">${fmtBaseSigned(total)}</div><div class="sub">${items.length} 只标的</div></div>
      <div class="kpi"><div class="label">卖出笔数</div><div class="v">${lots.length}</div><div class="sub">逐笔明细见下</div></div>
      <div class="kpi"><div class="label">盈利标的</div>
        <div class="v" style="color:var(--gain)">${items.filter(i => num(i.amount) > 0).length}</div>
        <div class="sub">已落袋为安</div></div>
      <div class="kpi"><div class="label">亏损标的</div>
        <div class="v" style="color:var(--loss)">${items.filter(i => num(i.amount) < 0).length}</div>
        <div class="sub">卖出后亏损</div></div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">按标的</div>
      ${items.length ? `<table class="tbl"><thead><tr>
          <th>标的</th><th class="right">已实现损益</th>
        </tr></thead><tbody>
        ${items.map(i => `<tr>
          <td>${escapeHtml(i.name || i.code)} <span class="muted small">${escapeHtml(i.code)}</span></td>
          <td class="right" style="color:${num(i.amount) >= 0 ? 'var(--gain)' : 'var(--loss)'};font-weight:700">
            ${fmtBaseSigned(num(i.amount))}</td>
        </tr>`).join('')}
      </tbody></table>` : '<div class="muted small">还没有卖出的标的</div>'}
    </div>

    <div class="card">
      <div style="font-weight:700;margin-bottom:10px">逐笔卖出</div>
      ${lots.length ? `<table class="tbl"><thead><tr>
          <th>日期</th><th>标的</th><th class="right">数量</th>
          <th class="right">卖出收入</th><th class="right">成本</th><th class="right">损益</th>
        </tr></thead><tbody>
        ${lots.map(l => `<tr>
          <td>${escapeHtml(l.date || '')}</td>
          <td>${escapeHtml(l.code)}</td>
          <td class="right">${escapeHtml(fmtQty(l.qty))}</td>
          <td class="right">${fmtBase(num(l.proceeds))}</td>
          <td class="right">${fmtBase(num(l.cost))}</td>
          <td class="right" style="color:${num(l.pnl) >= 0 ? 'var(--gain)' : 'var(--loss)'};font-weight:700">
            ${fmtBaseSigned(num(l.pnl))}</td>
        </tr>`).join('')}
      </tbody></table>` : '<div class="muted small">范围内还没有卖出记录</div>'}
    </div>
  `;
}
