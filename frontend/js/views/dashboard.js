/* ============================================================
 * 视图：总览（数据来自 GET /api/dashboard）。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { fmtBase, fmtDate, fmtMD, fmtMoney } from '../core/format.js';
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
  const al = d.alerts;
  const sym = curByCode(DB.settings.baseCurrency).symbol;

  /* 待办：优先级排序已在服务端完成，前端只负责呈现并绑定动作 */
  const todos = d.todos || [];
  const todoHtml = todos.length ? `
    <div class="card" style="margin-bottom:14px;border-left:3px solid var(--warn)">
      <div class="card-h">
        <h3>今天要处理（${todos.length}）</h3>
        <button class="btn sm right" data-act="export-json">导出 JSON 备份</button>
      </div>
      <div class="col" style="gap:8px">
        ${todos.slice(0, 6).map(it => {
          if (it.kind === 'reconciliation') {
            return `<div class="row" style="gap:10px;align-items:center;justify-content:space-between">
              <div>
                <span class="badge ${it.overdue ? 'warn' : 'info'}" style="margin-right:6px">${it.overdue ? '逾期' : '本期'}</span>
                <strong>${escapeHtml(it.accountName)}</strong>
                <span class="muted small">本期 ${fmtMD(it.cycleStart)} ~ ${fmtMD(it.cycleEnd)} · ${escapeHtml(it.cycleLabel || '')}</span>
              </div>
              <button class="btn sm primary" data-act="recon" data-id="${it.accountId}">立即对账</button>
            </div>`;
          }
          const label = it.days < 0 ? `已逾期 ${-it.days} 天` : (it.days === 0 ? '今日到期' : `${it.days} 天后到期`);
          return `<div class="row" style="gap:10px;align-items:center;justify-content:space-between">
            <div>
              <span class="badge ${it.days < 0 ? 'warn' : 'info'}" style="margin-right:6px">${label}</span>
              <strong>${escapeHtml(it.name)}</strong>
              <span class="muted small">第 ${it.period}/${it.periods} 期 · ${fmtMoney(it.amount, it.currency)} · 到期 ${fmtDate(it.dueDate)}</span>
            </div>
            <button class="btn sm primary" data-act="inst-pay" data-id="${it.installmentId}" data-period="${it.period}">记一笔</button>
          </div>`;
        }).join('')}
      </div>
    </div>` : '';

  const backupTip = al.backupRecommended ? `
    <div class="card" style="margin-bottom:14px;display:flex;align-items:center;gap:10px;background:var(--warn-soft);border-color:transparent">
      <span style="font-size:18px">⚠️</span>
      <div style="flex:1">
        <strong>数据已积累 ${al.transactionCount} 条，建议定期导出备份</strong>
        <div class="muted small">账本已托管在服务端数据库中，仍建议定期导出 JSON 作为冷备。</div>
      </div>
      <button class="btn sm" data-act="export-json">立即导出</button>
      <label class="btn sm" style="cursor:pointer"><input type="file" accept=".json" data-act="import-json" style="display:none">导入</label>
    </div>` : '';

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

    ${todoHtml}
    ${backupTip}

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

    <div class="grid grid-2" style="margin-bottom:18px">
      <div class="card">
        <div class="card-h">
          <h3>账户结构（按分组）</h3>
          <a class="btn sm" href="#/accounts" data-nav="accounts">查看详情 →</a>
        </div>
        ${groupStructureHTML(d.groupStructure, k.netWorth)}
      </div>
      <div class="card">
        <div class="card-h"><h3>待办与提醒</h3></div>
        <div class="col" style="gap:10px">
          ${al.diffReconciliations
            ? `<div class="badge warn" style="font-size:12px;padding:6px 10px"><span>⚠</span> 有 ${al.diffReconciliations} 笔对账存在差异 <button class="btn sm" style="margin-left:8px" data-act="recon-diff">去处理</button></div>`
            : '<div class="badge success" style="font-size:12px;padding:6px 10px">✓ 所有账户对账无差异</div>'}
          ${al.activeInstallments ? `<div class="badge info" style="font-size:12px;padding:6px 10px"><span>⏰</span> ${al.activeInstallments} 个分期付款进行中 <a class="btn sm" style="margin-left:8px" href="#/installments" data-nav="installments">查看分期</a></div>` : ''}
          <div class="badge" style="font-size:12px;padding:6px 10px">💱 当前基准币种：<strong style="margin-left:4px">${DB.settings.baseCurrency}</strong> · 共 ${k.currencyCount} 种币种</div>
          <div class="badge" style="font-size:12px;padding:6px 10px">🗄 账本由服务端数据库托管，多端访问同一份数据</div>
        </div>
      </div>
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
