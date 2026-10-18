/* ============================================================
 * 视图：财务报表（资产负债表 + 利润表）。
 * ------------------------------------------------------------
 * 独立一级菜单页面，系统级模块（不可禁用）。
 * **仅企业 / 团队账本可见** —— 个人账本不渲染入口、路由 guard 拦截。
 *
 * 数据全部来自后端 /api/financial_statements/*，前端只负责画。
 * 余额与估值由后端 services/balances.py 统一计算（唯一出口）。
 *
 * 会计准则在**创建账本时选定，不可变更** —— 页面只显示当前准则，
 * 不提供切换入口（要换准则只能新建账本）。
 *
 * 两张报表用 tab 切换：
 *   · 资产负债表 —— 资产 = 负债 + 权益（时点报表，无区间筛选）
 *   · 利润表     —— 收入 − 支出 = 净利润（期间报表，有 period 筛选）
 * ============================================================ */
import { fmtBase, fmtDate } from '../core/format.js';
import { FS_BALANCE_SHEET, FS_INCOME_STATEMENT, FS_FILTER, LEDGERS, DB } from '../core/store.js';
import { syncRoute } from '../core/router.js';
import { PERIODS } from '../core/catalog.js';
import { API } from '../core/api.js';
import { getUser } from '../core/auth.js';

const PERIOD_LABELS = { month: '本月', '3m': '近三月', year: '本年', all: '累计' };

const STANDARD_LABELS = {
  general: '企业会计准则',
  small_business: '小企业会计准则',
  non_profit: '事业单位会计准则',
};

/* ---- 子标签 ---- */
let tab = 'balance';   // 'balance' | 'income'
export function setFSTab(v) { tab = v; }

/* ---- 渲染辅助 ---- */
function sectionRows(section) {
  if (!section || !section.rows || !section.rows.length) return '';
  return section.rows.map(r => `
    <div class="row2">
      <div class="meta">${r.icon ? r.icon + ' ' : ''}${escapeHtml(r.name)}</div>
      <div class="amt${r.amount < 0 ? ' neg' : ''}">${fmtBase(r.amount, { sign: false })}</div>
    </div>
  `).join('');
}

function sectionBlock(section) {
  if (!section || !section.rows || !section.rows.length) return '';
  return `
    <div class="fs-section">
      <div class="row2 fs-sec-h">
        <div class="meta">${escapeHtml(section.label)}</div>
        <div class="amt">${fmtBase(section.total)}</div>
      </div>
      ${sectionRows(section)}
    </div>
  `;
}

/* ---- 当前账本的会计准则（从 LEDGERS 读，不可切换） ---- */
function currentStandardLabel() {
  const lid = getUser()?.defaultLedgerId || '';
  const ledger = (LEDGERS || []).find(l => l.id === lid);
  const std = ledger?.accountingStandard || 'general';
  return STANDARD_LABELS[std] || std;
}

/* ---- 资产负债表 ---- */
function renderBalanceSheet() {
  const bs = FS_BALANCE_SHEET;
  if (!bs) return '<div class="muted center" style="padding:40px">加载中…</div>';

  const a = bs.assets || {};
  const l = bs.liabilities || {};
  const e = bs.equity || {};
  const eqLabel = bs.equityTotalLabel || '权益合计';
  const leLabel = bs.liabEquityTotalLabel || '负债 + 权益合计';
  const stdDesc = bs.standardLabel || currentStandardLabel();

  return `
    <div class="muted small" style="margin-bottom:14px;max-width:680px">
      <b>资产负债表</b>是某一时点的财务快照：你手上的资产 = 你欠的负债 + 你真正拥有的权益。
      资产按<b>市值</b>计价（金融投资用当前行情），备抵科目（累计折旧 / 摊销）显示为减项，
      持仓浮动盈亏以「未实现损益」单列在权益侧，使两边配平。
      <br>会计准则：<b>${escapeHtml(stdDesc)}</b>（创建账本时选定，不可变更）
      ${bs.balanced ? '' : '<br><b class="tone-exp">⚠️ 两边未配平</b>，差额 ' + fmtBase(bs.diff) + '，请检查分录。'}
    </div>

    <div class="fs-grid">
      <!-- 资产侧 -->
      <div class="card">
        <div class="card-h">
          <h3>资产</h3>
          <span class="muted small">合计 ${fmtBase(a.total)}</span>
        </div>
        <div class="list-card">
          ${(a.sections || []).map(s => sectionBlock(s)).join('')}
          <div class="row2 fs-grand">
            <div class="meta">资产总计</div>
            <div class="amt">${fmtBase(a.total)}</div>
          </div>
        </div>
      </div>

      <!-- 负债 + 权益侧 -->
      <div class="card">
        <div class="card-h">
          <h3>负债 + ${e.sections && e.sections[0] ? e.sections[0].label : '权益'}</h3>
          <span class="muted small">合计 ${fmtBase((l.total || 0) + (e.total || 0))}</span>
        </div>
        <div class="list-card">
          ${(l.sections || []).map(s => sectionBlock(s)).join('')}
          <div class="row2 fs-subtotal">
            <div class="meta">负债合计</div>
            <div class="amt">${fmtBase(l.total)}</div>
          </div>
          ${(e.sections || []).map(s => sectionBlock(s)).join('')}
          <div class="row2 fs-subtotal">
            <div class="meta">${eqLabel}</div>
            <div class="amt">${fmtBase(e.total)}</div>
          </div>
          <div class="row2 fs-grand">
            <div class="meta">${leLabel}</div>
            <div class="amt">${fmtBase((l.total || 0) + (e.total || 0))}</div>
          </div>
        </div>
      </div>
    </div>
  `;
}

/* ---- 利润表 ---- */
function renderIncomeStatement() {
  const is = FS_INCOME_STATEMENT;
  if (!is) return '<div class="muted center" style="padding:40px">加载中…</div>';

  const inc = is.income || {};
  const exp = is.expense || {};
  const range = is.range || {};
  const netLabel = is.netLabel || '本期净利润';
  const stdDesc = is.standardLabel || currentStandardLabel();

  return `
    <div class="muted small" style="margin-bottom:14px;max-width:680px">
      <b>利润表</b>是一段时间的经营成果：收入 − 支出 = 净利润。
      ${range.from ? `区间：${fmtDate(range.from)} ~ ${range.to ? fmtDate(range.to) : '至今'}` : '从建账起累计'}
      · 准则：<b>${escapeHtml(stdDesc)}</b>
    </div>

    <div class="card" style="max-width:520px">
      <div class="card-h">
        <h3>利润表</h3>
        <span class="muted small">${PERIOD_LABELS[FS_FILTER.period] || ''}</span>
      </div>
      <div class="list-card">
        <div class="row2 fs-sec-h">
          <div class="meta">${escapeHtml(inc.label || '收入')}</div>
          <div class="amt tone-inc">${fmtBase(inc.total)}</div>
        </div>
        ${(inc.rows || []).map(r => `
          <div class="row2" style="padding-left:20px">
            <div class="meta">${r.icon ? r.icon + ' ' : ''}${escapeHtml(r.name)}</div>
            <div class="amt">${fmtBase(r.amount)}</div>
          </div>
        `).join('')}

        <div class="row2 fs-sec-h" style="margin-top:8px">
          <div class="meta">${escapeHtml(exp.label || '支出')}</div>
          <div class="amt tone-exp">${fmtBase(exp.total)}</div>
        </div>
        ${(exp.rows || []).map(r => `
          <div class="row2" style="padding-left:20px">
            <div class="meta">${r.icon ? r.icon + ' ' : ''}${escapeHtml(r.name)}</div>
            <div class="amt">${fmtBase(r.amount)}</div>
          </div>
        `).join('')}

        <div class="row2 fs-grand" style="margin-top:8px">
          <div class="meta">${netLabel}</div>
          <div class="amt ${is.net >= 0 ? 'tone-inc' : 'tone-exp'}">${fmtBase(is.net)}</div>
        </div>
      </div>
    </div>
  `;
}

/* ---- 区间切换 ---- */
function periodButtons() {
  return PERIODS.map(p => `
    <button class="chip ${FS_FILTER.period === p ? 'on' : ''}" data-period="${p}">
      ${PERIOD_LABELS[p] || p}
    </button>
  `).join('');
}

/* ---- 主渲染 ---- */
export function renderFinancialStatements(view) {
  view.innerHTML = `
    <div class="fs-tabs" style="margin-bottom:14px;display:flex;gap:8px;align-items:center;flex-wrap:wrap">
      <button class="chip ${tab === 'balance' ? 'on' : ''}" data-tab="balance">资产负债表</button>
      <button class="chip ${tab === 'income' ? 'on' : ''}" data-tab="income">利润表</button>
      ${tab === 'income' ? `<span style="margin-left:12px">${periodButtons()}</span>` : ''}
      <span style="margin-left:auto" class="muted small">准则：${escapeHtml(currentStandardLabel())}</span>
    </div>
    ${tab === 'balance' ? renderBalanceSheet() : renderIncomeStatement()}
  `;

  // tab 切换
  view.querySelectorAll('[data-tab]').forEach(btn => {
    btn.addEventListener('click', () => {
      tab = btn.dataset.tab;
      renderFinancialStatements(view);
    });
  });

  // 区间切换（利润表）
  view.querySelectorAll('[data-period]').forEach(btn => {
    btn.addEventListener('click', async () => {
      FS_FILTER.period = btn.dataset.period;
      syncRoute();
      const { setFS_INCOME_STATEMENT } = await import('../core/store.js');
      setFS_INCOME_STATEMENT(await API.incomeStatement(FS_FILTER));
      renderFinancialStatements(view);
    });
  });
}

/* ---- 最小 HTML 转义 ---- */
function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}