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
import { FS_BALANCE_SHEET, FS_INCOME_STATEMENT, FS_CASH_FLOW, FS_FILTER, LEDGERS, DB } from '../core/store.js';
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
let tab = 'balance';   // 'balance' | 'income' | 'cashflow'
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
    <div class="fs-section" data-collapsed="1">
      <div class="row2 fs-sec-h fs-toggle" role="button" tabindex="0" aria-expanded="false">
        <div class="meta"><span class="fs-caret">▸</span>${escapeHtml(section.label)}</div>
        <div class="amt">${fmtBase(section.total)}</div>
      </div>
      <div class="fs-rows">${sectionRows(section)}</div>
    </div>
  `;
}

/* ---- 科目分组展开 / 折叠 ----
 * 默认折叠（只看分组合计），点击标题展开看每个子账户。
 * 合计 / 总计行（fs-subtotal / fs-grand）不在 fs-section 内，始终可见。
 */
function toggleSection(sec) {
  const collapsed = sec.dataset.collapsed === '1';
  sec.dataset.collapsed = collapsed ? '0' : '1';
  const header = sec.querySelector('.fs-toggle');
  if (header) header.setAttribute('aria-expanded', collapsed ? 'true' : 'false');
}

function syncExpandAllBtn(view) {
  const btn = view.querySelector('[data-fs-expand-all]');
  if (!btn) return;
  const secs = view.querySelectorAll('.fs-section');
  if (!secs.length) return;
  const allOpen = [...secs].every(s => s.dataset.collapsed === '0');
  btn.dataset.fsExpandAll = allOpen ? '0' : '1';
  btn.textContent = allOpen ? '折叠全部' : '展开全部';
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
    <div class="fs-desc muted small">
      <b>资产负债表</b><span class="fs-desc-detail">是某一时点的财务快照：你手上的资产 = 你欠的负债 + 你真正拥有的权益。
      资产按<b>市值</b>计价（金融投资用当前行情），备抵科目（累计折旧 / 摊销）显示为减项，
      持仓浮动盈亏以「未实现损益」单列在权益侧，使两边配平。</span>
      <br>会计准则：<b>${escapeHtml(stdDesc)}</b><span class="fs-desc-detail">（创建账本时选定，不可变更）</span>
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
    <div class="fs-desc muted small">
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
        <div class="fs-section" data-collapsed="1">
          <div class="row2 fs-sec-h fs-toggle" role="button" tabindex="0" aria-expanded="false">
            <div class="meta"><span class="fs-caret">▸</span>${escapeHtml(inc.label || '收入')}</div>
            <div class="amt tone-inc">${fmtBase(inc.total)}</div>
          </div>
          <div class="fs-rows">
            ${(inc.rows || []).map(r => `
              <div class="row2" style="padding-left:20px">
                <div class="meta">${r.icon ? r.icon + ' ' : ''}${escapeHtml(r.name)}</div>
                <div class="amt">${fmtBase(r.amount)}</div>
              </div>
            `).join('')}
          </div>
        </div>

        <div class="fs-section" data-collapsed="1" style="margin-top:8px">
          <div class="row2 fs-sec-h fs-toggle" role="button" tabindex="0" aria-expanded="false">
            <div class="meta"><span class="fs-caret">▸</span>${escapeHtml(exp.label || '支出')}</div>
            <div class="amt tone-exp">${fmtBase(exp.total)}</div>
          </div>
          <div class="fs-rows">
            ${(exp.rows || []).map(r => `
              <div class="row2" style="padding-left:20px">
                <div class="meta">${r.icon ? r.icon + ' ' : ''}${escapeHtml(r.name)}</div>
                <div class="amt">${fmtBase(r.amount)}</div>
              </div>
            `).join('')}
          </div>
        </div>

        <div class="row2 fs-grand" style="margin-top:8px">
          <div class="meta">${netLabel}</div>
          <div class="amt ${is.net >= 0 ? 'tone-inc' : 'tone-exp'}">${fmtBase(is.net)}</div>
        </div>
      </div>
    </div>
  `;
}

/* ---- 现金流量表 ---- */
function renderCashFlowStatement() {
  const cf = FS_CASH_FLOW;
  if (!cf) return '<div class="muted center" style="padding:40px">加载中…</div>';

  const range = cf.range || {};
  const stdDesc = cf.standardLabel || currentStandardLabel();

  const activityBlock = (act, label, tone) => {
    if (!act) return '';
    const inflows = act.inflows || [];
    const outflows = act.outflows || [];
    const rows = [
      ...inflows.map(r => `<div class="row2" style="padding-left:20px">
        <div class="meta">${escapeHtml(r.note || '流入')}</div>
        <div class="amt tone-inc">+${fmtBase(r.amount)}</div>
      </div>`),
      ...outflows.map(r => `<div class="row2" style="padding-left:20px">
        <div class="meta">${escapeHtml(r.note || '流出')}</div>
        <div class="amt tone-exp">−${fmtBase(r.amount)}</div>
      </div>`),
    ];
    return `
      <div class="fs-section" data-collapsed="1">
        <div class="row2 fs-sec-h fs-toggle" role="button" tabindex="0" aria-expanded="false">
          <div class="meta"><span class="fs-caret">▸</span>${escapeHtml(label)}</div>
          <div class="amt ${tone}">${fmtBase(act.net)}</div>
        </div>
        <div class="fs-rows">${rows.join('')}</div>
      </div>
    `;
  };

  return `
    <div class="fs-desc muted small">
      <b>现金流量表</b>（直接法）反映一定期间内现金的流入与流出，
      按经营活动 / 投资活动 / 筹资活动三大类分类。
      ${range.from ? `区间：${fmtDate(range.from)} ~ ${range.to ? fmtDate(range.to) : '至今'}` : '从建账起累计'}
      · 准则：<b>${escapeHtml(stdDesc)}</b>
    </div>

    <div class="card" style="max-width:560px">
      <div class="card-h">
        <h3>现金流量表</h3>
        <span class="muted small">${PERIOD_LABELS[FS_FILTER.period] || ''}</span>
      </div>
      <div class="list-card">
        ${activityBlock(cf.operating, '经营活动现金流', cf.operating && cf.operating.net >= 0 ? 'tone-inc' : 'tone-exp')}
        ${activityBlock(cf.investing, '投资活动现金流', cf.investing && cf.investing.net >= 0 ? 'tone-inc' : 'tone-exp')}
        ${activityBlock(cf.financing, '筹资活动现金流', cf.financing && cf.financing.net >= 0 ? 'tone-inc' : 'tone-exp')}
        <div class="row2 fs-grand" style="margin-top:8px">
          <div class="meta">现金净增加额</div>
          <div class="amt ${cf.netChange >= 0 ? 'tone-inc' : 'tone-exp'}">${fmtBase(cf.netChange)}</div>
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
    <div class="fs-tabs">
      <button class="chip ${tab === 'balance' ? 'on' : ''}" data-tab="balance">资产负债表</button>
      <button class="chip ${tab === 'income' ? 'on' : ''}" data-tab="income">利润表</button>
      <button class="chip ${tab === 'cashflow' ? 'on' : ''}" data-tab="cashflow">现金流量表</button>
      ${(tab === 'income' || tab === 'cashflow') ? `<span class="fs-periods">${periodButtons()}</span>` : ''}
      <span class="fs-toolbar-right">
        <button class="chip" data-fs-expand-all="1">展开全部</button>
        <span class="muted small fs-std">准则：${escapeHtml(currentStandardLabel())}</span>
      </span>
    </div>
    ${tab === 'balance' ? renderBalanceSheet() : tab === 'income' ? renderIncomeStatement() : renderCashFlowStatement()}
  `;

  // tab 切换
  view.querySelectorAll('[data-tab]').forEach(btn => {
    btn.addEventListener('click', () => {
      tab = btn.dataset.tab;
      renderFinancialStatements(view);
    });
  });

  // 区间切换（利润表 / 现金流量表）
  view.querySelectorAll('[data-period]').forEach(btn => {
    btn.addEventListener('click', async () => {
      FS_FILTER.period = btn.dataset.period;
      syncRoute();
      const { setFS_INCOME_STATEMENT, setFS_CASH_FLOW } = await import('../core/store.js');
      setFS_INCOME_STATEMENT(await API.incomeStatement(FS_FILTER));
      setFS_CASH_FLOW(await API.cashFlow(FS_FILTER));
      renderFinancialStatements(view);
    });
  });

  // 科目分组展开 / 折叠（点击标题或键盘 Enter / Space）
  view.querySelectorAll('.fs-toggle').forEach(h => {
    h.addEventListener('click', () => {
      toggleSection(h.closest('.fs-section'));
      syncExpandAllBtn(view);
    });
    h.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        h.click();
      }
    });
  });

  // 展开全部 / 折叠全部
  view.querySelectorAll('[data-fs-expand-all]').forEach(btn => {
    btn.addEventListener('click', () => {
      const wantExpand = btn.dataset.fsExpandAll === '1';
      view.querySelectorAll('.fs-section').forEach(sec => {
        sec.dataset.collapsed = wantExpand ? '0' : '1';
        const header = sec.querySelector('.fs-toggle');
        if (header) header.setAttribute('aria-expanded', wantExpand ? 'true' : 'false');
      });
      btn.dataset.fsExpandAll = wantExpand ? '0' : '1';
      btn.textContent = wantExpand ? '折叠全部' : '展开全部';
    });
  });
}

/* ---- 最小 HTML 转义 ---- */
function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}