/* ============================================================
 * 投资 · 收益率统计
 *
 * 支持多种收益率计算方式（由设置中的 returnMethod 决定）：
 *   - 累计口径（净值法）：累计收益 = 期末资产 + 累计撤出 − 累计投入
 *     收益率 = 累计收益 / 累计投入（没投入过 ⇒ 无定义，显示「—」而不是 0）
 *   - 内部收益率（IRR）：考虑资金进出时点的年化收益率
 *     求解 Σ CF_i / (1+r)^((t_i−t_0)/365) = 0
 *   - 时间加权（TWR）：Modified Dietz 近似，剔除「大额出入金时点」的扰动
 *     R = (V_end + Σc_i) / Σ(−w_i·c_i)，w_i 为距期末天数占比
 *
 * 「投入 / 撤出」只看**跨过范围边界**的钱：范围外转入 = 投入，转出去 = 撤出。
 * 范围**内部**的买入、账户互转都不算 —— 否则同一笔钱会被计成两次投入，
 * 分母凭空翻倍、收益率腰斩，而且不报任何错。
 *
 * 账户的**期初余额也算投入**（`openingContributed`）：它是投资组合的**最初本金**，
 * 但它是账户属性、不是流水，所以不出现在任何一笔转账里。漏掉它的后果正好相反 ——
 * 本金被读成收益：建户设 1 万、什么都不做，界面上就凭空赚 1 万；
 * 再转 5000 进来，分母只有 5000、分子 10000，收益率算出 200%（真实是 0%）。
 * 所以「累计投入」下面会写一行构成（期初 X + 转入 Y），让这笔钱**看得见来路**。
 *
 * 累计口径下最下面那张恒等式对账是**故意露出来的**：它把收益按两种算法各算一遍
 * （现金流法 vs 损益分解法），差额 `gap` 超过 1 分钱就说明某一笔流水的分类错了。
 * 藏起来的话，用户只会觉得「收益率不太对」，永远查不到根因。
 * IRR / TWR 口径下不展示恒等式对账（这两种方法靠现金流完整性保证，不走恒等式）。
 *
 * 净值曲线图：后端按「现金流日期 + 每月月末 + 今天」回放估值，采样值已折本位币。
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, $$, escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtBaseSigned } from '../../core/format.js';
import { handleError } from '../../core/notify.js';
import { INVESTMENT, RETURNS_TABLE, setRETURNS_TABLE } from '../../core/store.js';

/* ------------------------------------------------------------
 * 收益率明细表（逐日 / 逐月 / 逐年，分页由后端完成）
 * ------------------------------------------------------------
 * 这张表是**按页取的**：`GET /api/investment/returns/series` 每页只回放
 * `size` 个日期的组合估值。逐日展开一个三年账本有 1000+ 行，全量取回来
 * 再在前端切片只是省了渲染 —— 数据库压力一分没少，而这恰恰是加这张表时
 * 最该避免的事（每行都要按 `up_to` 重算余额 + 取当日汇率）。
 * ------------------------------------------------------------ */

/** 每页条数 —— 与流水页（`views/tx.js` 的 `TX_PAGE_SIZE`）保持一致。
 *  同一个应用里两处的「每页 50 条」不同，只会让人以为某一处坏了。 */
const RETURNS_PAGE_SIZE = 50;

/** 粒度选项：`v` 与后端 `TABLE_GRAINS` 同源，顺序即按钮顺序（由细到粗）。 */
const GRAINS = [
  { v: 'day', lbl: '逐日', unit: '天' },
  { v: 'month', lbl: '逐月', unit: '个月' },
  { v: 'year', lbl: '逐年', unit: '年' },
];

const grainLabel = v => (GRAINS.find(g => g.v === v) || GRAINS[0]).lbl;
const grainUnit = v => (GRAINS.find(g => g.v === v) || GRAINS[0]).unit;

/** 比率 → 百分比；`null` / `undefined` 显示「—」。
 *  无定义与 0% 必须分开：0% 会被读成「不赚不赔」，那是另一个意思
 *  （与后端 `rate: None` 的约定配对，见 `build_returns_table`）。 */
function fmtRate(v) {
  if (v === null || v === undefined) return '—';
  return `${(num(v) * 100).toFixed(2)}%`;
}

/** 明细表的外壳（空壳，内容由 `paintReturnsTable` 填）。 */
function returnsTableCard() {
  return `
    <div class="card" style="margin-bottom:14px">
      <div class="between" style="margin-bottom:10px;flex-wrap:wrap;gap:8px">
        <div style="font-weight:700">收益率明细表</div>
        <div class="row" id="ret-grain" style="gap:4px"></div>
      </div>
      <div class="muted small" id="ret-caption" style="margin-bottom:10px"></div>
      <div id="ret-table"></div>
    </div>`;
}

/**
 * 取明细表当前页 —— **只有这一个函数会打这个接口**。
 *
 * 翻页与切粒度都走它，所以「请求参数」与 store 里的 `grain` / `page`
 * 不可能各说各话（两边各写一次请求，就会出现「按钮显示逐月、数据是逐日」）。
 */
export async function refreshReturnsTable() {
  const t = RETURNS_TABLE || {};
  try {
    setRETURNS_TABLE(await API.investmentReturnsSeries({
      grain: t.grain || 'day',
      page: t.page || 0,
      size: RETURNS_PAGE_SIZE,
    }));
    paintReturnsTable();
  } catch (err) { handleError(err); }
}

/** 重画粒度按钮 + 表格 + 分页条（不动上面的 KPI 与曲线）。
 *
 *  局部重画而不是整页 `renderInvestment()`：整页重绘会把净值曲线（几百个
 *  SVG 节点）也重建一遍，而翻页只影响这张表。 */
export function paintReturnsTable() {
  const box = $('#ret-table');
  const grainBox = $('#ret-grain');
  if (!box || !grainBox) return;

  const t = RETURNS_TABLE || {};
  const grain = t.grain || 'day';

  // ---- 粒度选择器（右上角）----
  grainBox.innerHTML = GRAINS.map(g =>
    `<button class="btn sm ${g.v === grain ? 'primary' : ''}" data-grain="${g.v}">${g.lbl}</button>`
  ).join('');
  $$('button[data-grain]', grainBox).forEach(btn => {
    btn.onclick = async () => {
      if (btn.dataset.grain === (RETURNS_TABLE.grain || 'day')) return;
      RETURNS_TABLE.grain = btn.dataset.grain;
      RETURNS_TABLE.page = 0;   // 换粒度必须回第一页：页数会变少
      await refreshReturnsTable();
    };
  });

  const cap = $('#ret-caption');
  if (cap) {
    cap.innerHTML = `按<b>${grainLabel(grain)}</b>统计，最新在前，每页 ${RETURNS_PAGE_SIZE} 条。`
      + `当期收益 = 本期 ΔV + ΔW − ΔC（剔掉期间出入金后剩下的投资损益）；`
      + `当期收益率以<b>上期末资产</b>为分母，未剔除期间内出入金的时点影响。`;
  }

  // ---- 三种状态：还没取过 / 取过但为空 / 有数据 ----
  if (t.items === undefined) {
    box.innerHTML = '<div class="empty">加载中…</div>';
    return;
  }
  if (!t.items.length) {
    box.innerHTML = `<div class="empty">投资范围内还没有可统计的记录
      （需要至少一笔转入 / 买入，或给账户设过期初余额）。</div>`;
    return;
  }

  const cell = v => (num(v) >= 0 ? 'var(--gain)' : 'var(--loss)');
  let h = `<div style="overflow-x:auto"><table class="tbl">
    <thead><tr>
      <th>日期</th>
      <th class="right">期末资产</th>
      <th class="right">累计投入</th>
      <th class="right">累计撤出</th>
      <th class="right">累计收益</th>
      <th class="right">累计收益率</th>
      <th class="right">当期收益</th>
      <th class="right">当期收益率</th>
    </tr></thead><tbody>${t.items.map(r => {
      const pp = (r.periodProfit === null || r.periodProfit === undefined)
        ? null : num(r.periodProfit);
      return `<tr>
        <td>${escapeHtml(String(r.date))}</td>
        <td class="right">${fmtBase(num(r.value))}</td>
        <td class="right">${fmtBase(num(r.contributed))}</td>
        <td class="right">${fmtBase(num(r.withdrawn))}</td>
        <td class="right" style="color:${cell(r.profit)};font-weight:700">${fmtBaseSigned(num(r.profit))}</td>
        <td class="right">${fmtRate(r.rate)}</td>
        <td class="right" style="color:${pp === null ? 'inherit' : cell(pp)}">${pp === null ? '—' : fmtBaseSigned(pp)}</td>
        <td class="right" style="color:${pp === null ? 'inherit' : cell(pp)}">${fmtRate(r.periodRate)}</td>
      </tr>`;
    }).join('')}</tbody></table></div>`;

  if (t.pages > 1) {
    h += `<div class="between" style="padding:10px 4px;border-top:1px solid var(--border)">
      <span class="muted small">第 ${t.page + 1} / ${t.pages} 页 · 共 ${t.total} ${grainUnit(grain)}</span>
      <div class="row" style="gap:6px">
        <button class="btn sm" id="ret-prev" ${t.page === 0 ? 'disabled' : ''}>上一页</button>
        <button class="btn sm" id="ret-next" ${t.page >= t.pages - 1 ? 'disabled' : ''}>下一页</button>
      </div>
    </div>`;
  }
  box.innerHTML = h;

  if (t.pages > 1) {
    $('#ret-prev').onclick = async () => { RETURNS_TABLE.page--; await refreshReturnsTable(); };
    $('#ret-next').onclick = async () => { RETURNS_TABLE.page++; await refreshReturnsTable(); };
  }
}

/** 「累计投入」卡片的副标题：期初余额 > 0 时把构成摊开，否则给原来的口径说明。 */
function contributedSub(r) {
  const opening = num(r.openingContributed);
  if (!(opening > 0)) return '跨过范围边界转入';
  return `期初 ${fmtBase(opening)} + 转入 ${fmtBase(num(r.contributed) - opening)}`;
}

/** 说明卡片里对「累计投入」的补注 —— 那笔期初本金不在任何一笔转账里，必须点名。 */
function contributedBreakdown(r) {
  const opening = num(r.openingContributed);
  if (!(opening > 0)) return '';
  return `<br>其中：累计投入 = 账户期初余额 ${fmtBase(opening)}（建户时的最初本金，不是流水）`
    + ` + 跨边界转入 ${fmtBase(num(r.contributed) - opening)}`;
}

export function renderInvestReturns(body) {
  const r = (INVESTMENT && INVESTMENT.returns) || {};
  const rec = r.reconcile || {};
  const rate = r.returnRate;
  const balanced = rec.balanced === true;
  const method = r.returnMethod || 'cumulative';

  const isXirr = method === 'xirr';
  const isTwr = method === 'twr';
  const rateLabel = isXirr ? '年化收益率' : '收益率';
  const rateSuffix = isXirr ? '%（年化）' : '%';

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">
        投入 / 撤出只看<b>跨过范围边界</b>的钱，外加账户的<b>期初余额</b>（最初本金）；
        范围内部的买入、账户互转不计入。
        当前口径：<b>${isXirr ? '内部收益率（IRR）' : isTwr ? '时间加权（TWR）' : '累计口径（净值法）'}</b>
      </div>
    </div>
    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">累计投入</div><div class="v">${fmtBase(num(r.contributed))}</div><div class="sub">${contributedSub(r)}</div></div>
      <div class="kpi"><div class="label">累计撤出</div><div class="v">${fmtBase(num(r.withdrawn))}</div><div class="sub">转出到范围外</div></div>
      <div class="kpi"><div class="label">期末资产</div><div class="v">${fmtBase(num(r.vEnd))}</div><div class="sub">现金 + 持仓市值</div></div>
      <div class="kpi ${num(r.profit) >= 0 ? 'gain' : 'loss'}">
        <div class="label">累计收益</div>
        <div class="v">${fmtBaseSigned(num(r.profit))}</div>
        <div class="sub">${rate === null || rate === undefined
          ? '尚未投入 · 收益率无定义'
          : `${rateLabel} ${(num(rate) * 100).toFixed(2)}${rateSuffix}`}</div>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">净值走势</div>
      ${netWorthChart(r.series)}
      <div class="muted small" style="margin-top:6px">
        按「现金流日期 + 每月月末 + 今天」回放估值；无行情录入的证券按成本价估算。
      </div>
    </div>

    ${returnsTableCard()}

    ${isTwr
      ? renderTwrExplanation(r, rate, rateLabel, rateSuffix)
      : isXirr
        ? renderXirrExplanation(r, rate, rateLabel, rateSuffix)
        : renderCumulativeExplanation(r, rate)}

    ${isXirr || isTwr ? '' : `
    <div class="card">
      <div class="between" style="margin-bottom:10px">
        <div style="font-weight:700">恒等式对账</div>
        <span class="badge ${balanced ? '' : 'exp'}">${balanced ? '已平' : '有差异'}</span>
      </div>
      <div class="muted small" style="margin-bottom:8px">
        同一笔收益用两种算法各算一遍，差额应当小于 1 分钱：
      </div>
      <table class="tbl"><tbody>
        <tr><td>① 现金流法（期末 + 撤出 − 投入）</td><td class="right">${fmtBaseSigned(num(rec.left))}</td></tr>
        <tr><td>② 损益分解（已实现 + 未实现 + 收益 − 费用 − 汇兑）</td><td class="right">${fmtBaseSigned(num(rec.right))}</td></tr>
        <tr><td><b>差额 ① − ②</b></td><td class="right"><b>${fmtBaseSigned(num(rec.gap))}</b></td></tr>
      </tbody></table>
      ${balanced
        ? `<div class="muted small" style="margin-top:8px">
            两法一致。多币种现金的<b>未实现</b>汇兑变动会让这个差额稳定地不为 0（那是真实信息，
            不是算错），差值本身也一并显示在这里，不藏。
          </div>`
        : `<div class="notice warn" style="margin-top:8px">
            差额超过 ${escapeHtml(String(rec.gap))} —— 通常意味着有某笔流水被分错了类
            （比如范围内的买入被当成投入）。请检查最近与投资账户相关的流水。
          </div>`}
    </div>`}
  `;

  // 明细表的数据**不在** INVESTMENT 快照里（它按页取），所以进这一页时才
  // 取第 0 页。`items === undefined` 是「还没取过」；已取过但为空
  // （范围内没有记录）是另一种状态，不能混 —— 否则空表每次进页面都会
  // 重新请求一遍，而它永远是空的。
  paintReturnsTable();
  if (RETURNS_TABLE.items === undefined) refreshReturnsTable();
}

/* ------------------------------------------------------------
 * 净值曲线（SVG 面积图 + 折线）
 * ------------------------------------------------------------ */
function netWorthChart(series) {
  const rows = (series || []).filter(p => p && typeof p.value === 'number');
  if (rows.length < 2) {
    return '<div class="empty">还没有足够的投资记录来画走势曲线（至少需要一笔转入/转出）。</div>';
  }

  const W = 560, H = 220, padL = 52, padR = 12, padT = 14, padB = 30;
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const values = rows.map(p => num(p.value));
  const min = Math.min(...values, 0);
  const max = Math.max(...values, 0) * 1.05 || 1;
  const span = max - min || 1;

  const xFor = i => padL + (i / Math.max(1, rows.length - 1)) * innerW;
  const yFor = v => padT + innerH - ((v - min) / span) * innerH;

  const linePt = rows.map((p, i) => `${xFor(i).toFixed(1)},${yFor(num(p.value)).toFixed(1)}`).join(' ');
  const area = `${padL},${padT + innerH} ${linePt} ${xFor(rows.length - 1).toFixed(1)},${padT + innerH}`;

  const last = rows[rows.length - 1];
  const lastX = xFor(rows.length - 1).toFixed(1);
  const lastY = yFor(num(last.value)).toFixed(1);

  let yax = '';
  for (let i = 0; i <= 4; i++) {
    const v = min + span * i / 4;
    const y = yFor(v);
    yax += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="2 4"/>`;
    yax += `<text x="${padL - 5}" y="${y + 3}" text-anchor="end" font-size="10" fill="var(--muted)">${fmtCompact(v)}</text>`;
  }

  const tickEvery = Math.max(1, Math.ceil(rows.length / 6));
  const xlab = rows
    .map((p, i) => i % tickEvery === 0 || i === rows.length - 1
      ? `<text x="${xFor(i)}" y="${H - 8}" text-anchor="middle" font-size="10" fill="var(--muted)">${p.date.slice(2)}</text>`
      : '')
    .join('');

  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" style="width:100%;max-width:720px;height:auto;display:block" role="img" aria-label="净值走势">
    ${yax}
    <polygon points="${area}" fill="var(--accent-soft)" opacity="0.55"/>
    <polyline points="${linePt}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/>
    <circle cx="${lastX}" cy="${lastY}" r="3.5" fill="var(--accent)"/>
    <text x="${lastX - 6}" y="${lastY - 8}" text-anchor="end" font-size="11" font-weight="700" fill="var(--text)">
      ${fmtBase(num(last.value))}
    </text>
    ${xlab}
  </svg>`;
}

function fmtCompact(v) {
  const abs = Math.abs(v);
  if (abs >= 1e8) return (v / 1e8).toFixed(1) + '亿';
  if (abs >= 1e4) return (v / 1e4).toFixed(1) + '万';
  return String(Math.round(v));
}

function renderCumulativeExplanation(r, rate) {
  return `
    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">收益率怎么算出来的</div>
      <div class="muted small">
        收益 = 期末资产 + 累计撤出 − 累计投入 = ${fmtBase(num(r.vEnd))} + ${fmtBase(num(r.withdrawn))} − ${fmtBase(num(r.contributed))}
        = <b>${fmtBaseSigned(num(r.profit))}</b>${contributedBreakdown(r)}
        ${rate === null || rate === undefined
          ? '<br>累计投入为 0 时「收益率」没有定义 —— 这里显示「—」而不是 0%，因为 0% 会被读成「不赚不赔」。'
          : `<br>收益率 = 累计收益 ÷ 累计投入 = ${fmtBaseSigned(num(r.profit))} ÷ ${fmtBase(num(r.contributed))} = <b>${(num(rate) * 100).toFixed(2)}%</b>`}
      </div>
      <div class="muted small" style="margin-top:8px">
        ⚠️ 这是<b>累计口径</b>（也叫总成本收益率），不是年化 / 内部收益率（IRR）：
        它不区分「三年前投的」和「上周投的」。要算考虑时间加权的收益率，请到设置中切换为 IRR。
      </div>
    </div>
  `;
}

function renderXirrExplanation(r, rate, rateLabel, rateSuffix) {
  return `
    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">收益率怎么算出来的</div>
      <div class="muted small">
        ${rateLabel}通过<b>内部收益率（IRR）</b>方法计算：把每笔外部现金流（投入/撤出）和期末资产
        组成 <code>(日期, 金额)</code> 序列，求解使净现值（NPV）为零的年化折现率 r：
      </div>
      <div class="muted small" style="margin-top:6px">
        <code>Σ CF_i / (1+r)^((t_i − t_0) / 365) = 0</code>
      </div>
      <div class="muted small" style="margin-top:8px">
        其中投入为负、撤出和期末资产为正。
        ${rate === null || rate === undefined
          ? '<br>IRR 算不出来（年化收益率超出 -99.99% ~ 10000% 区间，或现金流结构不构成解）—— 显示「—」。'
          : `<br>${rateLabel} = <b>${(num(rate) * 100).toFixed(2)}${rateSuffix}</b>`}
      </div>
      <div class="muted small" style="margin-top:8px">
        累计收益（参考）= 期末资产 + 累计撤出 − 累计投入 = ${fmtBase(num(r.vEnd))} + ${fmtBase(num(r.withdrawn))} − ${fmtBase(num(r.contributed))}
        = <b>${fmtBaseSigned(num(r.profit))}</b>${contributedBreakdown(r)}
        <br>累计口径收益率（参考）= ${r.contributed > 0 ? `${(num(r.profit) / num(r.contributed) * 100).toFixed(2)}%` : '—'}
      </div>
      <div class="muted small" style="margin-top:8px">
        IRR 与累计口径的差异来自资金进出的<b>时点</b>：早期投入的权重更大，
        近期投入的权重更小。IRR 是更准确的资金加权收益率。
      </div>
    </div>
  `;
}

function renderTwrExplanation(r, rate, rateLabel, rateSuffix) {
  return `
    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">收益率怎么算出来的</div>
      <div class="muted small">
        ${rateLabel}通过<b>时间加权（TWR）</b>方法计算 —— Modified Dietz 近似公式：
      </div>
      <div class="muted small" style="margin-top:6px">
        <code>R = (V_end + Σc_i) / Σ(−w_i · c_i)</code>，其中 <code>w_i = (期末 − t_i) / (期末 − t_0)</code>
      </div>
      <div class="muted small" style="margin-top:8px">
        早期投入权重高、近期投入权重低 —— 从而<b>剔除「恰好在上涨前补一大笔」的时点扰动</b>，
        反映投资本身的质量，而不是运气。
        ${rate === null || rate === undefined
          ? '<br>取出的加权权重大于投入时该口径无定义 —— 显示「—」。'
          : `<br>${rateLabel} = <b>${(num(rate) * 100).toFixed(2)}${rateSuffix}</b>`}
      </div>
      <div class="muted small" style="margin-top:8px">
        累计收益（参考）= 期末资产 + 累计撤出 − 累计投入 = ${fmtBase(num(r.vEnd))} + ${fmtBase(num(r.withdrawn))} − ${fmtBase(num(r.contributed))}
        = <b>${fmtBaseSigned(num(r.profit))}</b>${contributedBreakdown(r)}
        <br>累计口径收益率（参考）= ${r.contributed > 0 ? `${(num(r.profit) / num(r.contributed) * 100).toFixed(2)}%` : '—'}
      </div>
      <div class="muted small" style="margin-top:8px">
        严格 TWR 需要每个现金流时点的组合市值快照，这里用 Modified Dietz 近似 ——
        只需现金流日期与期末市值，对个人记账足够准确。
      </div>
    </div>
  `;
}