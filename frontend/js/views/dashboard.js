/* ============================================================
 * 视图：总览（数据来自 GET /api/dashboard）。
 * ============================================================ */
import { fmtBase } from '../core/format.js';
import { DASH, DB, curByCode } from '../core/store.js';
import { donutHTML, groupStructureHTML, monthlyBarsSVG } from '../ui/charts.js';
import { txRow } from '../ui/tx-common.js';
import { installModalFocus } from '../ui/focus.js';
import {
  emptyStateHTML,
  errorStateHTML,
  partialBannerHTML,
  stateActionHTML,
  stateLinkHTML,
} from '../ui/state.js';

/* ============================================================
 * 八、视图：总览（全部数据来自 GET /api/dashboard）
 * ============================================================ */
export function renderDashboard(view) {
  installModalFocus();
  const d = DASH;
  /* 取数失败由 registry 兜底；这里再挡一层「响应成功但结构不完整」，
     避免一个缺字段把整页打成白屏。重试走整页刷新（不自行发请求）。 */
  if (!d || !d.kpis) {
    view.innerHTML = errorStateHTML(
      '总览数据不完整，页面暂时无法渲染。',
      stateActionHTML('重新加载', 'id="dash-reload"'),
    );
    view.querySelector('#dash-reload')?.addEventListener('click', () => location.reload());
    return;
  }
  const k = d.kpis;
  const m = k.month || {};
  const partial = !d.monthlyTrend || !d.categoryBreakdown || !d.groupStructure || !d.recentTransactions;
  const sym = curByCode(DB.settings.baseCurrency).symbol;

  /* 没有账户时先引导「建账户」，而不是给一张全是 0 的 KPI 墙。
     账户数是后端下发的字段，这里只读不推断。 */
  if (!k.accountCount) {
    view.innerHTML = emptyStateHTML(
      '还没有账户',
      '先添加一个账户，总览才会有净资产、收支和结构数据。',
      stateLinkHTML('去添加账户', '#/accounts', 'data-nav="accounts"'),
    );
    return;
  }

  view.innerHTML = `
    ${partial ? partialBannerHTML('总览的部分模块没有返回数据，其余内容仍可查看。', stateActionHTML('重新加载', 'id="dash-reload"')) : ''}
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
        <div role="img" aria-label="近 6 个月收入与支出柱状图">
          ${d.monthlyTrend?.length ? monthlyBarsSVG(d.monthlyTrend) : emptyStateHTML('暂无趋势数据', '产生流水后这里会显示近 6 个月收支。')}
        </div>
      </div>
      <div class="card">
        <div class="card-h">
          <h3>本月支出构成</h3>
          <span class="muted small right">${m.label} · Top ${d.categoryBreakdown.segments.length}</span>
        </div>
        ${d.categoryBreakdown
          ? `<div role="img" aria-label="本月支出构成环形图">${donutHTML(d.categoryBreakdown, 'expense', '本月暂无支出')}</div>`
          : emptyStateHTML('暂无支出构成', '本月还没有支出流水。')}
      </div>
    </div>

    <div class="card" style="margin-bottom:18px">
      <div class="card-h">
        <h3>账户结构（按分组）</h3>
        <a class="btn sm" href="#/accounts" data-nav="accounts">查看详情 →</a>
      </div>
      ${d.groupStructure
        ? groupStructureHTML(d.groupStructure, k.netWorth)
        : emptyStateHTML('暂无账户结构', '添加账户后这里会按分组显示占比。')}
    </div>

    <div class="card">
      <div class="card-h">
        <h3>最近 ${d.recentTransactions.length} 笔交易</h3>
        <a class="btn sm right" href="#/tx" data-nav="tx">查看全部流水 →</a>
      </div>
      ${d.recentTransactions?.length
        ? `<div class="list-card">${d.recentTransactions.map(t => txRow(t)).join('')}</div>`
        : emptyStateHTML('还没有流水', '记下第一笔后，最近交易会出现在这里。', stateLinkHTML('查看流水明细', '#/tx', 'data-nav="tx"'))}
    </div>
  `;
  view.querySelector('#dash-reload')?.addEventListener('click', () => location.reload());
}
