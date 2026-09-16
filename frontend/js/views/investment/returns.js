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
 * 累计口径下最下面那张恒等式对账是**故意露出来的**：它把收益按两种算法各算一遍
 * （现金流法 vs 损益分解法），差额 `gap` 超过 1 分钱就说明某一笔流水的分类错了。
 * 藏起来的话，用户只会觉得「收益率不太对」，永远查不到根因。
 * IRR / TWR 口径下不展示恒等式对账（这两种方法靠现金流完整性保证，不走恒等式）。
 *
 * 净值曲线图：后端按「现金流日期 + 每月月末 + 今天」回放估值，采样值已折本位币。
 * ============================================================ */
import { escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtBaseSigned } from '../../core/format.js';
import { INVESTMENT } from '../../core/store.js';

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
        投入 / 撤出只看<b>跨过范围边界</b>的钱；范围内部的买入、账户互转不计入。
        当前口径：<b>${isXirr ? '内部收益率（IRR）' : isTwr ? '时间加权（TWR）' : '累计口径（净值法）'}</b>
      </div>
    </div>
    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">累计投入</div><div class="v">${fmtBase(num(r.contributed))}</div><div class="sub">跨过范围边界转入</div></div>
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
        = <b>${fmtBaseSigned(num(r.profit))}</b>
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
        = <b>${fmtBaseSigned(num(r.profit))}</b>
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
        = <b>${fmtBaseSigned(num(r.profit))}</b>
        <br>累计口径收益率（参考）= ${r.contributed > 0 ? `${(num(r.profit) / num(r.contributed) * 100).toFixed(2)}%` : '—'}
      </div>
      <div class="muted small" style="margin-top:8px">
        严格 TWR 需要每个现金流时点的组合市值快照，这里用 Modified Dietz 近似 ——
        只需现金流日期与期末市值，对个人记账足够准确。
      </div>
    </div>
  `;
}