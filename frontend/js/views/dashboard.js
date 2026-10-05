/* ============================================================
 * 视图：总览（数据来自 GET /api/dashboard）。
 * ============================================================ */
import { fmtBase } from '../core/format.js';
import { DASH, DB, curByCode } from '../core/store.js';
import { donutHTML, groupStructureHTML, monthlyBarsSVG } from '../ui/charts.js';
import { txRow } from '../ui/tx-common.js';

/* ============================================================
 * 八、视图：总览（全部数据来自 GET /api/dashboard）
 * ============================================================ */
export function renderDashboard(view) {
  const d = DASH;
  const k = d.kpis;
  const m = k.month;

  const sym = curByCode(DB.settings.baseCurrency).symbol;


  view.innerHTML = `
    <div class="grid grid-4" style="margin-bottom:18px">
      <div class="kpi net">
        <div class="label"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5M2 12l10 5 10-5"/></svg>净资产</div>
        <div class="v">${fmtBase(k.netWorth, { sign: k.netWorth < 0 })}</div>
        <div class="sub">资产 ${fmtBase(k.assets)} − 负债 ${fmtBase(k.liab)}</div>
      </div>
      <div class="kpi">
        <div class="label"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 18V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2z"/></svg>账户数</div>
        <div class="v">${k.accountCount}</div>
        <div class="sub">分组 ${k.groupCount} · ${k.currencyCount} 种币种</div>
      </div>
      <div class="kpi inc">
        <div class="label">本月收入</div>
        <div class="v">${fmtBase(m.income, { sign: true })}</div>
        <div class="sub">${m.incomeCount} 笔</div>
      </div>
      <div class="kpi exp">
        <div class="label">本月支出</div>
        <div class="v">${fmtBase(m.expense, { sign: true })}</div>
        <div class="sub">${m.expenseCount} 笔 · 结余 ${fmtBase(m.net)}</div>
      </div>
    </div>


    <div class="grid grid-2" style="margin-bottom:18px">
      <div class="card">
        <div class="card-h"><h3>近 6 个月收支</h3><span class="muted small right">单位 ${sym}</span></div>
        ${monthlyBarsSVG(d.monthlyTrend)}
      </div>
      <div class="card">
        <div class="card-h">
          <h3>本月支出构成</h3>
          <span class="muted small right">${m.label} · Top ${d.categoryBreakdown.segments.length}</span>
        </div>
        ${donutHTML(d.categoryBreakdown, 'expense', '本月暂无支出')}
      </div>
    </div>

    <div class="card" style="margin-bottom:18px">
      <div class="card-h">
        <h3>账户结构（按分组）</h3>
        <a class="btn sm" href="#/accounts" data-nav="accounts">查看详情 →</a>
      </div>
      ${groupStructureHTML(d.groupStructure, k.netWorth)}
    </div>

    <div class="card">
      <div class="card-h">
        <h3>最近 ${d.recentTransactions.length} 笔交易</h3>
        <a class="btn sm right" href="#/tx" data-nav="tx">查看全部流水 →</a>
      </div>
      ${d.recentTransactions.length
        ? `<div class="list-card">${d.recentTransactions.map(t => txRow(t)).join('')}</div>`
        : '<div class="empty">暂无交易</div>'}
    </div>
  `;
}
