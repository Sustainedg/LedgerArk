/* ============================================================
 * 通用图表片段（数据均由后端聚合，这里只画）。
 * ============================================================ */
import { escapeHtml, num } from '../core/dom.js';
import { fmtBase } from '../core/format.js';
import { DB, META, curByCode } from '../core/store.js';

/* ============================================================
 * 七、通用图表片段（数据均由后端聚合）
 * ============================================================ */
export function monthlyBarsSVG(months) {
  const max = Math.max(1, ...months.flatMap(m => [m.income, m.expense]));
  const W = 520, H = 180, padL = 36, padR = 8, padT = 10, padB = 28;
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const bw = innerW / Math.max(1, months.length);
  const yFor = v => padT + innerH - (v / max) * innerH;
  let bars = '';
  months.forEach((m, i) => {
    const xc = padL + i * bw + 4;
    const bw2 = bw - 8;
    bars += `<rect x="${xc}" y="${yFor(m.income)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(m.income) - padT))}" fill="var(--amt-inc)" rx="2"/>`;
    bars += `<rect x="${xc + bw2 / 2 + 1}" y="${yFor(m.expense)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(m.expense) - padT))}" fill="var(--amt-exp)" rx="2"/>`;
    bars += `<text x="${xc + bw2 / 2}" y="${H - 10}" text-anchor="middle" font-size="11" fill="var(--muted)">${m.label}</text>`;
  });
  let yax = '';
  for (let i = 0; i <= 4; i++) {
    const v = max * i / 4;
    const y = yFor(v);
    yax += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="2 4"/>`;
    yax += `<text x="${padL - 4}" y="${y + 3}" text-anchor="end" font-size="10" fill="var(--muted)">${Math.round(v)}</text>`;
  }
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:200px">
    ${yax}${bars}
    <g transform="translate(${padL},${padT - 2})">
      <rect width="9" height="9" fill="var(--amt-inc)" rx="2"/><text x="14" y="8" font-size="11" fill="var(--text-2)">收入</text>
      <rect x="50" width="9" height="9" fill="var(--amt-exp)" rx="2"/><text x="64" y="8" font-size="11" fill="var(--text-2)">支出</text>
    </g>
  </svg>`;
}

export function trendChartSVG(rows) {
  if (!rows.length) return '<div class="empty">区间内没有数据</div>';
  const max = Math.max(1, ...rows.flatMap(r => [r.income, r.expense]));
  const W = 520, H = 200, padL = 40, padR = 8, padT = 10, padB = 30;
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const bw = innerW / rows.length;
  const yFor = v => padT + innerH - (v / max) * innerH;
  let html = '';
  rows.forEach((r, i) => {
    const xc = padL + i * bw;
    const bw2 = bw - 6;
    html += `<rect x="${xc + 2}" y="${yFor(r.income)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(r.income) - padT))}" fill="var(--amt-inc)" rx="2"/>`;
    html += `<rect x="${xc + bw2 / 2 + 1}" y="${yFor(r.expense)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(r.expense) - padT))}" fill="var(--amt-exp)" rx="2"/>`;
    html += `<text x="${xc + bw2 / 2}" y="${H - 12}" text-anchor="middle" font-size="10" fill="var(--muted)">${r.ym.slice(5)}月</text>`;
  });
  let yax = '';
  for (let i = 0; i <= 4; i++) {
    const v = max * i / 4;
    const y = yFor(v);
    yax += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="2 4"/>`;
    yax += `<text x="${padL - 4}" y="${y + 3}" text-anchor="end" font-size="10" fill="var(--muted)">${Math.round(v)}</text>`;
  }
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:210px">${yax}${html}</svg>`;
}

export function donutHTML(breakdown, kind, emptyText) {
  const total = num(breakdown.total);
  if (total <= 0) return `<div class="empty">${emptyText}</div>`;
  const segs = breakdown.segments;
  const W = 170, H = 170, cx = W / 2, cy = H / 2, r = 58, ir = 42;
  let cur = -Math.PI / 2, paths = '';
  segs.forEach(seg => {
    const frac = num(seg.amount) / total;
    const a0 = cur, a1 = cur + frac * Math.PI * 2;
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0);
    const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
    const xi0 = cx + ir * Math.cos(a1), yi0 = cy + ir * Math.sin(a1);
    const xi1 = cx + ir * Math.cos(a0), yi1 = cy + ir * Math.sin(a0);
    paths += `<path d="M${x0} ${y0} A${r} ${r} 0 ${large} 1 ${x1} ${y1} L${xi0} ${yi0} A${ir} ${ir} 0 ${large} 0 ${xi1} ${yi1} Z" fill="${seg.color}"/>`;
    cur = a1;
  });
  const sym = curByCode(DB.settings.baseCurrency).symbol;
  const center = `<text x="${cx}" y="${cy - 3}" text-anchor="middle" font-size="11" fill="var(--muted)">支出合计</text>
    <text x="${cx}" y="${cy + 15}" text-anchor="middle" font-size="15" font-weight="700" fill="var(--text)">${sym}${Math.round(total).toLocaleString()}</text>`;
  const palette = META.categories[kind] || [];
  const legend = segs.map(seg => {
    const cat = palette.find(c => c.v === seg.key);
    const label = seg.key === '__other__' ? '其他' : (cat ? cat.ic + ' ' + cat.lbl : seg.key);
    return `<div class="row"><span class="sw" style="background:${seg.color}"></span><span>${label}</span>
      <span class="v">${sym}${Math.round(num(seg.amount)).toLocaleString()} · ${num(seg.percent).toFixed(1)}%</span></div>`;
  }).join('');
  return `<div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap">
    <svg viewBox="0 0 ${W} ${H}" style="width:170px;height:170px;flex:0 0 170px">${paths}${center}</svg>
    <div class="donut-legend" style="flex:1;min-width:180px">${legend}</div>
  </div>`;
}

export function groupStructureHTML(rows, netWorth) {
  if (!rows.length) return '<div class="empty">暂无账户</div>';
  const blocks = rows.map(r => `<div class="hbar-row">
      <div class="lbl"><span style="display:inline-block;width:6px;height:12px;border-radius:3px;background:${r.color};margin-right:6px"></span>${escapeHtml(r.name)} <span class="muted small">(${r.accountCount})</span></div>
      <div class="bar-track"><div class="bar" style="width:${num(r.percent).toFixed(1)}%"></div></div>
      <div class="amt">${fmtBase(r.amount, { sign: r.amount < 0 })}</div>
    </div>`).join('');
  return `<div class="col" style="gap:6px">${blocks}</div>
    <div class="sep"></div>
    <div class="hbar-row"><div class="lbl"><strong>净资产</strong></div>
      <div class="bar-track"><div class="bar" style="background:linear-gradient(90deg,#4f6ef7,#7e51e8);width:100%"></div></div>
      <div class="amt"><strong>${fmtBase(netWorth)}</strong></div></div>`;
}

export function rankedBarsHTML(rows, emptyText) {
  if (!rows.length) return `<div class="empty">${emptyText}</div>`;
  return rows.map(x => `<div class="hbar-row">
      <div class="lbl"><span class="dot" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${x.color || '#4f6ef7'};margin-right:6px"></span>${escapeHtml(x.name)}</div>
      <div class="bar-track"><div class="bar" style="width:${num(x.percent).toFixed(1)}%;background:${x.color || '#4f6ef7'}"></div></div>
      <div class="amt">${fmtBase(x.amount)}</div>
    </div>`).join('');
}

export function currencyBarsHTML(rows) {
  if (!rows.length) return '<div class="empty">暂无账户</div>';
  return rows.map(r => {
    const cur = curByCode(r.currency);
    return `<div class="hbar-row">
      <div class="lbl">${cur.symbol} ${r.currency}</div>
      <div class="bar-track"><div class="bar" style="width:${num(r.percent).toFixed(1)}%"></div></div>
      <div class="amt">${fmtBase(r.amount)}</div>
    </div>`;
  }).join('');
}

/** 流水的主标题：兑币用「交易对象名 / 币种对」，其余用「交易对象名 / 分类名」。 */
