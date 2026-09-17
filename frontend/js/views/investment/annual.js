/* ============================================================
 * 投资 · 年度分析
 *
 * **逐年一行**：年末资产 / 当年投入 / 当年撤出 / 当年收益 / 累计……
 * 数据来自 `GET /api/investment` 的 `annual` 块（切换标签不打网络）。
 *
 * 三个口径要点 —— 都是刻意的定义，不是近似：
 *
 *   1. 本年没走完 ⇒ 那一行截至**今天**（行里标「未走完」），不是去年的数。
 *      年度分析要能回答「今年到现在赚了多少」，而不是等 12-31 之后才有。
 *
 *   2. 「当年收益」= 本年累计收益 − 上年累计收益，展开就是
 *      ΔV + 当年撤出 − 当年投入 —— 剔掉当年资本进出之后剩下的投资损益。
 *      首年没有「上一年末」，但**有定义**：组合在起始日之前不存在，
 *      累计收益按定义是 0，所以首年收益 = 年末累计收益。
 *
 *   3. 首年收益率的分母是**累计投入**（首年之前没有「上期末资产」），
 *      其余年份是**上期末资产**。行里的 `rateBasis` 记着用的是哪个，
 *      界面上如实写出 —— 两种分母**不能横向比较**，所以
 *      「最佳 / 最差年份」按**收益金额**排，不按收益率排。
 *
 * 数据与「收益率统计 · 逐年」是同一份计算（后端共用 `_window_rows`），
 * 所以本页每一行的「年末资产 / 累计收益」与那张表逐字相同。
 * ============================================================ */
import { escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtBaseSigned } from '../../core/format.js';
import { INVESTMENT } from '../../core/store.js';

/** 比率 → 百分比；无定义显示「—」（0% 是「不赚不赔」，另一个意思）。 */
function fmtRate(v) {
  if (v === null || v === undefined) return '—';
  return `${(num(v) * 100).toFixed(2)}%`;
}

/** 柱顶 / 轴标的紧凑金额（万元 / 亿元）。 */
function fmtCompact(v) {
  const abs = Math.abs(v);
  if (abs >= 1e8) return (v / 1e8).toFixed(1) + '亿';
  if (abs >= 1e4) return (v / 1e4).toFixed(1) + '万';
  return String(Math.round(v));
}

/** 单元格颜色：涨红跌绿（国内习惯，与全站一致）。 */
const cell = v => (num(v) >= 0 ? 'var(--gain)' : 'var(--loss)');

export function renderInvestAnnual(body) {
  const a = (INVESTMENT && INVESTMENT.annual) || {};
  const items = a.items || [];
  const t = a.totals;

  if (!items.length || !t) {
    body.innerHTML = `
      <div class="empty">
        投资范围内还没有可统计的记录 —— 年度分析需要至少一笔转入 / 买入，
        或给账户设过期初余额。
      </div>`;
    return;
  }

  const span = t.firstYear === t.lastYear
    ? `${t.firstYear} 年`
    : `${t.firstYear} – ${t.lastYear}`;

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">
        逐年统计，<b>最新年份在前</b>。往年取 12-31，<b>本年截至今天</b>（标「未走完」）；
        每一项都折成${escapeHtml(a.baseCurrency || '本位币')}。
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi">
        <div class="label">统计年数</div>
        <div class="v">${t.yearCount} 年</div>
        <div class="sub">${escapeHtml(span)}${t.partial ? ' · 本年未走完' : ''}</div>
      </div>
      <div class="kpi ${t.bestYear && num(t.bestYear.profit) >= 0 ? 'gain' : 'loss'}">
        <div class="label">最佳年份</div>
        <div class="v">${t.bestYear ? `${t.bestYear.year} 年` : '—'}</div>
        <div class="sub">${t.bestYear
          ? `${fmtBaseSigned(num(t.bestYear.profit))} · ${fmtRate(t.bestYear.rate)}`
          : '暂无数据'}</div>
      </div>
      <div class="kpi ${t.worstYear && num(t.worstYear.profit) < 0 ? 'loss' : ''}">
        <div class="label">最差年份</div>
        <div class="v">${t.worstYear ? `${t.worstYear.year} 年` : '—'}</div>
        <div class="sub">${t.worstYear
          ? `${fmtBaseSigned(num(t.worstYear.profit))} · ${fmtRate(t.worstYear.rate)}`
          : '暂无数据'}</div>
      </div>
      <div class="kpi ${num(t.totalProfit) >= 0 ? 'gain' : 'loss'}">
        <div class="label">年均收益</div>
        <div class="v">${fmtBaseSigned(num(t.avgYearProfit))}</div>
        <div class="sub">累计 ${fmtBaseSigned(num(t.totalProfit))} ÷ ${t.yearCount} 年
          （算术平均，不是年化）</div>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">逐年收益</div>
      ${yearBars(items)}
      <div class="muted small" style="margin-top:6px">
        每根柱子是那一年的<b>当年收益</b>（已剔掉当年转入与撤出）。
        ${t.partial
          ? '带 <b>*</b> 的年份<b>尚未走完</b>（截至今天，柱身用虚线描边与半透明区分）。'
          : ''}
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="between" style="margin-bottom:10px;flex-wrap:wrap;gap:8px">
        <div style="font-weight:700">年度明细</div>
        <div class="muted small">
          盈利 ${t.positiveYears} 年 · 亏损 ${t.negativeYears} 年 · 持平 ${t.flatYears} 年
        </div>
      </div>
      <div style="overflow-x:auto"><table class="tbl">
        <thead><tr>
          <th>年份</th>
          <th class="right">年末资产</th>
          <th class="right">当年投入</th>
          <th class="right">当年撤出</th>
          <th class="right">当年收益</th>
          <th class="right">当年收益率</th>
          <th class="right">累计收益</th>
          <th class="right">累计收益率</th>
        </tr></thead><tbody>${items.map(r => {
          const yp = (r.yearProfit === null || r.yearProfit === undefined) ? null : num(r.yearProfit);
          return `<tr>
            <td>
              <b>${r.year}</b>
              ${r.partial
                ? `<span class="badge" style="margin-left:6px">未走完</span>
                   <div class="muted small">截至 ${escapeHtml(String(r.asOf).slice(5))}</div>`
                : ''}
            </td>
            <td class="right">${fmtBase(num(r.value))}</td>
            <td class="right">${num(r.yearContributed) ? fmtBase(num(r.yearContributed)) : '—'}</td>
            <td class="right">${num(r.yearWithdrawn) ? fmtBase(num(r.yearWithdrawn)) : '—'}</td>
            <td class="right" style="color:${yp === null ? 'inherit' : cell(yp)};font-weight:700">
              ${yp === null ? '—' : fmtBaseSigned(yp)}</td>
            <td class="right">${fmtRate(r.yearRate)}${
              r.rateBasis === 'cost' && r.yearRate !== null && r.yearRate !== undefined
                ? '<div class="muted small">以累计投入为分母</div>' : ''}</td>
            <td class="right" style="color:${cell(r.profit)}">${fmtBaseSigned(num(r.profit))}</td>
            <td class="right">${fmtRate(r.rate)}</td>
          </tr>`;
        }).join('')}</tbody></table></div>
    </div>

    <div class="card">
      <div style="font-weight:700;margin-bottom:10px">这些数字是怎么来的</div>
      <div class="muted small">
        <b>取数日</b>：往年取该年 12-31，本年取<b>今天</b> —— 所以本年那一行是「年初到现在」，
        不是去年的数（行里标「未走完」）。<br>
        <b>当年收益</b> = 本年累计收益 − 上年累计收益 = Δ年末资产 + 当年撤出 − 当年投入。
        展开后就是把当年进出的钱减掉、剩下的投资损益；首年以 0 为起点。
        （累计收益 = 期末资产 + 累计撤出 − 累计投入，与「收益率统计」同一口径。）<br>
        <b>当年收益率</b>：其余年份的分母是<b>上期末资产</b>；<b>首年</b>没有「上期末资产」，
        改用<b>累计投入</b>作分母（表里单独标注）。两种分母不能横向比较，
        所以「最佳 / 最差年份」按<b>收益金额</b>排，不按收益率排。<br>
        <b>年均收益</b> = 累计收益 ÷ 年数，是算术平均，<b>不是</b>年化收益率
        （要年化请到「收益率统计」把口径切到 IRR）。
      </div>
    </div>
  `;
}

/* ------------------------------------------------------------
 * 逐年收益柱状图（SVG）
 * ------------------------------------------------------------
 * 单系列、带零轴：正柱涨红、负柱跌绿。年份从左到右，
 * 最后一根若是「未走完」的年份，用虚线描边提示口径不同。
 * ------------------------------------------------------------ */
function yearBars(items) {
  // 数据倒序（最新在前），画图要时间正序
  const rows = items.slice().reverse().map(r => ({
    year: r.year,
    value: num(r.yearProfit),
    partial: r.partial === true,
  }));
  if (!rows.length) return '<div class="empty">还没有年度数据。</div>';

  const W = 560, H = 200, padL = 56, padR = 12, padT = 16, padB = 28;
  const innerW = W - padL - padR, innerH = H - padT - padB;

  const values = rows.map(r => r.value);
  const max = Math.max(...values, 0);
  const min = Math.min(...values, 0);
  const span = (max - min) || 1;
  const yFor = v => padT + innerH - ((v - min) / span) * innerH;
  const y0 = yFor(0);

  const step = innerW / rows.length;
  const bw = Math.max(6, Math.min(46, step * 0.55));
  const xFor = i => padL + step * i + (step - bw) / 2;

  // 横向网格（4 条）+ 金额刻度
  let grid = '';
  for (let i = 0; i <= 4; i++) {
    const v = min + span * i / 4;
    const y = yFor(v);
    grid += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}"
      stroke="var(--border)" stroke-dasharray="2 4"/>`
      + `<text x="${padL - 5}" y="${(y + 3).toFixed(1)}" text-anchor="end" font-size="10"
      fill="var(--muted)">${fmtCompact(v)}</text>`;
  }

  const bars = rows.map((r, i) => {
    const x = xFor(i);
    const top = Math.min(yFor(r.value), y0);
    const h = Math.max(1.5, Math.abs(yFor(r.value) - y0));
    const color = r.value >= 0 ? 'var(--gain)' : 'var(--loss)';
    const label = r.value >= 0
      ? `<text x="${(x + bw / 2).toFixed(1)}" y="${(top - 5).toFixed(1)}" text-anchor="middle"
          font-size="10" font-weight="700" fill="${color}">${fmtCompact(r.value)}</text>`
      : `<text x="${(x + bw / 2).toFixed(1)}" y="${(top + h + 12).toFixed(1)}" text-anchor="middle"
          font-size="10" font-weight="700" fill="${color}">${fmtCompact(r.value)}</text>`;
    return `<rect x="${x.toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}"
        height="${h.toFixed(1)}" rx="2" fill="${color}" opacity="${r.partial ? 0.55 : 0.9}"
        ${r.partial ? 'stroke="var(--muted)" stroke-dasharray="3 3"' : ''}/>`
      + label
      + `<text x="${(x + bw / 2).toFixed(1)}" y="${H - 8}" text-anchor="middle" font-size="10"
          fill="var(--muted)">${r.year}${r.partial ? '*' : ''}</text>`;
  }).join('');

  // 图例（「* = 当年未走完」）**不画在图里**：最后一根柱的 x 轴标签就在那附近，
  // 空间不够必然叠字。改由下面那行说明承担 —— 图里只留柱上的 `*` 与虚线描边。
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet"
      style="width:100%;max-width:720px;height:auto;display:block" role="img" aria-label="逐年收益">
    ${grid}
    <line x1="${padL}" y1="${y0.toFixed(1)}" x2="${W - padR}" y2="${y0.toFixed(1)}"
      stroke="var(--muted)" stroke-width="1"/>
    ${bars}
  </svg>`;
}
