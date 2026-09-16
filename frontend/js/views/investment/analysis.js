/* ============================================================
 * 投资 · 投资分析
 *
 * 三块：**资产构成**（现金一类、每种标的类型一类）、**集中度**（前 5 大持仓）、
 * **按币种**的现金分布。
 *
 * 归组是后端 `services.asset_mix.build_asset_groups` 算的 —— 账户详情页用的是
 * **同一个函数**。这里绝不自己按 `instrumentKind` 再归一遍：
 * 两处口径一旦分叉，表现是「账户详情说股票占 60%、投资分析说 55%」，两边都不报错。
 * ============================================================ */
import { escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtPrice, fmtQty } from '../../core/format.js';
import { INVESTMENT } from '../../core/store.js';

const pct = v => `${(num(v) * 100).toFixed(1)}%`;

export function renderInvestAnalysis(body) {
  const a = (INVESTMENT && INVESTMENT.analysis) || {};
  const groups = a.assetGroups || [];
  const conc = a.concentration || [];
  const byCur = a.byCurrency || [];
  const total = num(a.totalBase);

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">
        资产构成、持仓集中度与现金币种分布 —— 归组口径与账户详情页<b>同一函数</b>，不会分叉。
      </div>
    </div>
    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">投资总资产</div><div class="v">${fmtBase(total)}</div><div class="sub">现金 + 持仓市值</div></div>
      <div class="kpi"><div class="label">现金</div><div class="v">${fmtBase(num(a.cashBase))}</div><div class="sub">${total ? pct(num(a.cashBase) / total) : '—'}</div></div>
      <div class="kpi"><div class="label">持仓市值</div><div class="v">${fmtBase(num(a.holdingsBase))}</div><div class="sub">${total ? pct(num(a.holdingsBase) / total) : '—'}</div></div>
      <div class="kpi"><div class="label">标的种类</div><div class="v">${groups.length}</div><div class="sub">${conc.length} 只持仓</div></div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">资产构成</div>
      ${groups.length ? groups.map(g => groupRow(g)).join('')
      : '<div class="empty">范围内既没有现金也没有持仓</div>'}
    </div>

    <div class="grid grid-2">
      <div class="card">
        <div style="font-weight:700;margin-bottom:10px">持仓集中度（前 5）</div>
        ${conc.length ? `<table class="tbl"><thead><tr>
            <th>标的</th><th class="right">市值</th><th class="right">占比</th>
          </tr></thead><tbody>
          ${conc.map(r => `<tr>
            <td>${escapeHtml(r.name || r.code)} <span class="muted small">${escapeHtml(r.code)}</span></td>
            <td class="right">${fmtBase(num(r.base))}</td>
            <td class="right">${pct(r.share)}</td>
          </tr>`).join('')}
        </tbody></table>` : '<div class="muted small">还没有持仓</div>'}
        ${conc.length ? `<div class="muted small" style="margin-top:8px">
          集中度过高意味着单只标的的波动会主导整个投资页的数字。
        </div>` : ''}
      </div>

      <div class="card">
        <div style="font-weight:700;margin-bottom:10px">现金的币种分布</div>
        ${byCur.length ? `<table class="tbl"><thead><tr>
            <th>币种</th><th class="right">原币</th><th class="right">折本位</th>
          </tr></thead><tbody>
          ${byCur.map(r => `<tr>
            <td>${escapeHtml(r.name || r.currency)}</td>
            <td class="right">${escapeHtml(String(r.amount))}</td>
            <td class="right">${fmtBase(num(r.base))}</td>
          </tr>`).join('')}
        </tbody></table>` : '<div class="muted small">范围内没有现金</div>'}
      </div>
    </div>
  `;
}

function groupRow(g) {
  const share = num(g.share);
  return `<div style="margin-bottom:10px">
    <div class="between" style="margin-bottom:4px">
      <span style="font-weight:600">${escapeHtml(g.label)} <span class="muted small">${num(g.count)} 项</span></span>
      <span>${fmtBase(num(g.base))} <span class="muted small">${pct(share)}</span></span>
    </div>
    <div style="height:8px;border-radius:4px;background:var(--line);overflow:hidden">
      <div style="height:100%;width:${(share * 100).toFixed(2)}%;background:var(--accent)"></div>
    </div>
    ${(g.items || []).length ? `<div class="muted small" style="margin-top:4px">
      ${g.items.slice(0, 6).map(it => escapeHtml(it.name || it.code || '')).join('、')}${g.items.length > 6 ? ' …' : ''}
    </div>` : ''}
  </div>`;
}

/** 持仓行可能带数量 —— 明细里顺手带上（现金行没有 qty）。 */

export const itemSub = it => (it.qty === undefined || it.qty === null
  ? ''
  : ` · ${escapeHtml(fmtQty(it.qty))} × ${escapeHtml(fmtPrice(it.price))}`);
