/* ============================================================
 * 投资 · 现金
 *
 * 范围内的资金账户，逐账户一行（钱包按母账户归并 —— 见 `memberIds`），
 * 每行把各币种**逐币种列出**再给折本位合计。
 *
 * 两条容易踩的线：
 *   ① **持仓科目绝不能出现在这里**（它是证券腿，不是钱）；
 *   ② 折本位是「各币种各自折完再相加」，不能先加原币 —— 与账户页同一口径。
 * 两条都由后端保证（它在 `scope` 里就做了归并），前端只画。
 * ============================================================ */
import { escapeHtml, num } from '../../core/dom.js';
import { fmtAmount, fmtBase } from '../../core/format.js';
import { INVESTMENT } from '../../core/store.js';

export function renderInvestCash(body) {
  const c = (INVESTMENT && INVESTMENT.cash) || { rows: [], byCurrency: [], totals: {} };
  const rows = c.rows || [];
  const byCur = c.byCurrency || [];
  const totals = c.totals || {};

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">
        投资范围内可以动用的现金（含负债账户的负数）。钱包按<b>整户</b>显示一行 ——
        底下的币种科目不单独成行，否则同一张卡会出现两次。
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">现金合计（折本位）</div><div class="v">${fmtBase(num(totals.base))}</div><div class="sub">${rows.length} 个账户</div></div>
      <div class="kpi"><div class="label">币种数</div><div class="v">${num(totals.currencyCount)}</div><div class="sub">${byCur.length ? '见下方按币种表' : '暂无'}</div></div>
      <div class="kpi"><div class="label">钱包 / 单账户</div>
        <div class="v">${rows.filter(r => r.isWallet).length} / ${rows.filter(r => !r.isWallet).length}</div>
        <div class="sub">钱包按整户归并</div></div>
      <div class="kpi"><div class="label">最大币种</div>
        <div class="v">${byCur.length ? escapeHtml(byCur[0].name || byCur[0].currency) : '—'}</div>
        <div class="sub">${byCur.length ? fmtBase(num(byCur[0].base)) : '暂无'}</div></div>
    </div>

    ${byCur.length ? `<div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">按币种</div>
      <table class="tbl"><thead><tr>
        <th>币种</th><th class="right">原币合计</th><th class="right">折本位</th>
      </tr></thead><tbody>
        ${byCur.map(r => `<tr>
          <td>${escapeHtml(r.name || r.currency)}</td>
          <td class="right">${escapeHtml(fmtAmount(r.amount))}</td>
          <td class="right">${fmtBase(num(r.base))}</td>
        </tr>`).join('')}
      </tbody></table>
    </div>` : ''}

    ${rows.length
      ? `<div class="grid grid-2">${rows.map(rowHTML).join('')}</div>`
      : `<div class="empty">范围内还没有现金账户。到「设置 · 投资」把账户所在的分组勾上。</div>`}
  `;
}

function rowHTML(r) {
  const base = num(r.base);
  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div style="min-width:0">
        <div style="font-weight:700">${escapeHtml(r.icon || '')} ${escapeHtml(r.name)}</div>
        <div class="muted small">
          ${r.isWallet ? `钱包 · ${(r.memberIds || []).length} 个币种科目` : '账户'}
          ${(r.groupIds || []).length ? ' · 已分组' : ''}
        </div>
      </div>
      <div style="text-align:right">
        <div style="font-weight:700;color:${base < 0 ? 'var(--loss)' : 'inherit'}">${fmtBase(base)}</div>
        <div class="muted small">折本位合计</div>
      </div>
    </div>

    <table class="tbl"><tbody>
      ${(r.amounts || []).map(a => `<tr>
        <td>${escapeHtml(a.name || a.currency)}${a.isBase ? '' : ` <span class="muted small">${escapeHtml(a.currency)}</span>`}</td>
        <td class="right">${escapeHtml(fmtAmount(a.amount))} ${escapeHtml(a.symbol || '')}</td>
        <td class="right muted small">${a.isBase ? '—' : fmtBase(num(a.base))}</td>
      </tr>`).join('')}
    </tbody></table>
  </div>`;
}
