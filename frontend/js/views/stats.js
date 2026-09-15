/* ============================================================
 * 视图：统计（数据来自 GET /api/stats）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, $$, escapeHtml, num } from '../core/dom.js';
import {
    fmtBase,
    fmtBaseSigned,
    fmtDate,
    fmtMoney,
    fxPnlTag,
  } from '../core/format.js';
import { handleError } from '../core/notify.js';
import { syncRoute } from '../core/router.js';
import {
    DB,
    STATS,
    STAT_FILTER,
    fxExpanded,
    setFxExpanded,
    setSTATS,
  } from '../core/store.js';
import {
    currencyBarsHTML,
    donutHTML,
    groupStructureHTML,
    rankedBarsHTML,
    trendChartSVG,
  } from '../ui/charts.js';

export function renderStats(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">按周期聚合数据，查看收支趋势、分类、标签、交易对象、币种和账户结构。</div>
      <div class="seg" id="stat-period">
        <button data-p="month">本月</button>
        <button data-p="3m">近 3 月</button>
        <button data-p="year">本年</button>
        <button data-p="all">全部</button>
      </div>
    </div>

    <div class="grid grid-4" id="stat-kpi" style="margin-bottom:14px"></div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h">
        <h3>汇兑损益（已实现）</h3>
        <span class="muted small">已并入上方收入 / 支出</span>
        <button class="btn ghost small" id="stat-fx-toggle" type="button">展开明细</button>
      </div>
      <div id="stat-fx"></div>
    </div>

    <div class="grid grid-2" style="margin-bottom:14px">
      <div class="card">
        <div class="card-h"><h3>收支趋势（按月）</h3></div>
        <div id="stat-trend"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>支出分类</h3></div>
        <div id="stat-cat"></div>
      </div>
    </div>

    <div class="grid grid-2" style="margin-bottom:14px">
      <div class="card">
        <div class="card-h"><h3>标签消费排行</h3></div>
        <div id="stat-tags"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>交易对象排行</h3></div>
        <div id="stat-parties"></div>
      </div>
    </div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>账户结构（折算 ${DB.settings.baseCurrency}）</h3></div>
        <div id="stat-accs"></div>
      </div>
      <div class="card">
        <div class="card-h"><h3>币种分布</h3></div>
        <div id="stat-curs"></div>
      </div>
    </div>
  `;
  $$('#stat-period button').forEach(b => b.classList.toggle('active', b.dataset.p === STAT_FILTER.period));
  $$('#stat-period button').forEach(b => b.addEventListener('click', async () => {
    STAT_FILTER.period = b.dataset.p;
    $$('#stat-period button').forEach(x => x.classList.toggle('active', x === b));
    try {
      setSTATS(await API.stats({ period: STAT_FILTER.period }));
      paintStats();
      syncRoute(true);
    } catch (err) { handleError(err); }
  }));
  $('#stat-fx-toggle').addEventListener('click', () => {
    setFxExpanded(!fxExpanded);
    syncFxToggle();
  });
  paintStats();
}

/** 统计页「汇兑损益」卡片的展开按钮与明细列表状态同步；无记录时隐藏按钮。 */

export function syncFxToggle() {
  const btn = $('#stat-fx-toggle');
  const list = $('#stat-fx-list');
  if (btn) btn.hidden = !list;
  if (btn) btn.textContent = fxExpanded ? '收起明细' : '展开明细';
  if (list) list.hidden = !fxExpanded;
}

export function paintStats() {
  const s = STATS;
  const sum = s.summary;

  const fxSum = { gain: num(sum.fxGain), loss: num(sum.fxLoss) };
  const invSum = { gain: num(sum.investGain), loss: num(sum.investLoss), net: num(sum.investNet) };
  const incSub = [
    fxSum.gain ? `含汇兑收益 ${fmtBase(fxSum.gain)}` : '',
    invSum.gain ? `含投资盈利 ${fmtBase(invSum.gain)}` : '',
  ].filter(Boolean).join(' · ');
  const expSub = [
    fxSum.loss ? `含汇兑损失 ${fmtBase(fxSum.loss)}` : '',
    invSum.loss ? `含投资亏损 ${fmtBase(invSum.loss)}` : '',
  ].filter(Boolean).join(' · ');
  $('#stat-kpi').innerHTML = `
    <div class="kpi inc"><div class="label">收入</div><div class="v">${fmtBase(sum.income)}</div><div class="sub">${sum.incomeCount} 笔${incSub ? ` · ${incSub}` : ''}</div></div>
    <div class="kpi exp"><div class="label">支出</div><div class="v">${fmtBase(sum.expense)}</div><div class="sub">${sum.expenseCount} 笔${expSub ? ` · ${expSub}` : ''}</div></div>
    <div class="kpi net"><div class="label">结余</div><div class="v">${fmtBase(sum.net)}</div><div class="sub">${sum.net > 0 ? '储蓄' : '超支'}${invSum.net ? ` · 投资净${invSum.net > 0 ? '赚' : '亏'} ${fmtBase(Math.abs(invSum.net))}` : ''}</div></div>
    <div class="kpi"><div class="label">日均支出</div><div class="v">${fmtBase(sum.dailyAvgExpense)}</div><div class="sub">按 ${sum.days} 天计</div></div>
  `;

  $('#stat-fx').innerHTML = fxPanelHTML(s.fx || {});
  syncFxToggle();
  $('#stat-trend').innerHTML = trendChartSVG(s.trend);
  $('#stat-cat').innerHTML = donutHTML(s.categories, 'expense', '区间内没有支出');
  $('#stat-tags').innerHTML = rankedBarsHTML(s.tags, '没有标签数据');
  $('#stat-parties').innerHTML = rankedBarsHTML(s.parties, '没有交易对象数据');
  $('#stat-accs').innerHTML = groupStructureHTML(s.groupStructure, num((DB.netWorth || {}).net));
  $('#stat-curs').innerHTML = currencyBarsHTML(s.currencies);
}

/**
 * 汇兑损益面板：区间汇总 + 逐笔明细。
 * 数字全部由后端算好（GET /api/stats 的 fx 块 / GET /api/fx-pnl），前端只渲染。
 */

export function fxPanelHTML(fx, { listId = 'stat-fx-list', collapsed = fxExpanded } = {}) {
  /* /api/fx-pnl 返回 {range, totals, items}；/api/stats 的 fx 块是扁平的，两种都认 */
  const t = fx.totals || fx || {};
  const count = num(t.count);
  if (!count) return '<div class="empty">区间内还没有兑币记录</div>';

  const gain = num(t.gain), loss = num(t.loss), net = num(t.net);
  const rows = (fx.items || []).map(r => `
    <div class="row2">
      <div style="min-width:0;flex:1">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <strong style="font-size:13.5px">${escapeHtml(r.fromCurrency)} → ${escapeHtml(r.toCurrency)}</strong>
          <span class="badge fx">兑币</span>
        </div>
        <div class="muted small" style="margin-top:2px">
          ${fmtDate(r.date)} · ${escapeHtml(r.fromAccountName || '—')} → ${escapeHtml(r.toAccountName || '—')}
          ${r.note ? ' · ' + escapeHtml(r.note) : ''}
        </div>
      </div>
      <div style="text-align:right">
        <div class="amt">${fmtMoney(num(r.amount), r.fromCurrency)} → ${fmtMoney(num(r.toAmount), r.toCurrency)}</div>
        <div class="muted small">≈ ${fmtBase(num(r.baseAmount))}</div>
      </div>
      <div style="text-align:right;min-width:130px">${fxPnlTag(r.fxAmount)}</div>
    </div>`).join('');

  return `
    <div class="row" style="gap:26px;flex-wrap:wrap;margin-bottom:10px">
      <div><div class="muted small">汇兑收益</div><div class="fx-pnl gain" style="font-size:15px">${fmtBase(gain)}</div></div>
      <div><div class="muted small">汇兑损失</div><div class="fx-pnl loss" style="font-size:15px">${fmtBase(loss)}</div></div>
      <div><div class="muted small">净额</div><div class="fx-pnl ${net > 0 ? 'gain' : net < 0 ? 'loss' : ''}" style="font-size:15px">${fmtBaseSigned(net)}</div></div>
      <div><div class="muted small">兑币笔数</div><div style="font-size:15px">${count}</div></div>
    </div>
    <div class="list-card" id="${listId}" ${collapsed ? 'hidden' : ''}>${rows}</div>
  `;
}

/* ============================================================
 * 十四、视图：汇兑（已实现汇兑损益明细）
 * ============================================================ */
export const FX_PERIODS = [
  { p: 'all', lbl: '全部' },
  { p: 'year', lbl: '本年' },
  { p: '3m', lbl: '近 3 月' },
  { p: 'month', lbl: '本月' },
];

export function fxRangeLabel(range) {
  if (!range || !range.from) return '全部时间';
  return `${range.from} ~ ${range.to || '今天'}`;
}
