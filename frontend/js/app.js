/* ============================================================
 * 个人记账工作台 · 前端应用
 * ------------------------------------------------------------
 * 前后端分离后，前端职责收敛为：
 *   ✔ 渲染（HTML / SVG 图表）与交互
 *   ✔ 表单的基础必填校验（业务规则以服务端为准）
 *   ✔ 展示层格式化（千分位、日期、图标映射）
 *
 * 前端**不再**承担：
 *   ✘ 余额计算、账单周期推算、分期计划推算
 *   ✘ 统计聚合（趋势 / 分类 / 排行 / 结构 / 币种分布）
 *   ✘ 数据持久化（原 localStorage 已由后端数据库取代）
 *
 * 数据流：API.state() -> DB（内存快照）-> 渲染函数读 DB
 *         任何写操作 -> API.xxx() -> reload() 重新拉快照并重绘
 * ============================================================ */
'use strict';

/* ============================================================
 * 一、运行期缓存（全部来自后端）
 * ============================================================ */
let DB = null;      // GET /api/state            全量快照（含服务端算好的余额、周期）
let META = null;    // GET /api/meta             静态目录（账户类型 / 分类 / 预设）
let DASH = null;    // GET /api/dashboard        总览聚合
let STATS = null;   // GET /api/stats            统计聚合
let TXPAGE = null;  // GET /api/transactions     当前页流水
let RECONS = null;  // GET /api/reconciliations  含所属周期的对账记录
let INSTS = null;   // GET /api/installments     含还款计划的分期列表

/* ============================================================
 * 二、通用工具（纯展示层）
 * ============================================================ */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const num = x => Number(x) || 0;
const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

const fmtDate = d => {
  const x = new Date(d);
  if (isNaN(x)) return d;
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`;
};
const fmtMD = d => {
  const x = new Date(d);
  if (isNaN(x)) return d;
  return `${x.getMonth() + 1}月${x.getDate()}日`;
};
const todayStr = () => fmtDate(new Date());

/* 壁纸上传用的客户端图像压缩（纯图像处理，不含业务逻辑） */
function compressImage(file, maxW = 1600, q = 0.85) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => {
      const img = new Image();
      img.onload = () => {
        let { width: w, height: h } = img;
        if (w > maxW) { h = h * (maxW / w); w = maxW; }
        const c = document.createElement('canvas');
        c.width = w; c.height = h;
        c.getContext('2d').drawImage(img, 0, 0, w, h);
        try {
          const dataUrl = c.toDataURL('image/jpeg', q);
          if (dataUrl.length > 5 * 1024 * 1024 && q > 0.5) {
            return resolve(compressImage(file, maxW * 0.85, q - 0.15));
          }
          resolve(dataUrl);
        } catch (err) { reject(err); }
      };
      img.onerror = () => reject(new Error('图片加载失败'));
      img.src = fr.result;
    };
    fr.onerror = () => reject(new Error('文件读取失败'));
    fr.readAsDataURL(file);
  });
}

/* ============================================================
 * 三、展示层数据访问（全部读自后端快照）
 * ============================================================ */
const accById = id => DB.accounts.find(a => a.id === id);
const tagById = id => DB.tags.find(t => t.id === id);
const partyById = id => DB.parties.find(p => p.id === id);
const groupById = id => DB.groups.find(g => g.id === id);
const curByCode = c => DB.currencies.find(x => x.code === c) || { code: c, symbol: c, rate: 1, name: c };

const accountType = a => META.accountTypes.find(x => x.v === (a && a.type));
const isLiability = a => !!(a && accountType(a) && accountType(a).liab);

/** 账户余额：后端算好随快照下发，前端只读取。 */
const accountBalance = id => num((DB.balances || {})[id]);
/** 账户当前账单周期：同样由后端下发。 */
const accountCycle = a => (DB.cycles || {})[a.id] || null;
const toBase = (amt, code) => num(amt) * num(curByCode(code).rate);

function fmtMoney(amt, code, showSign) {
  const c = curByCode(code);
  const sign = amt < 0 ? '-' : (showSign && amt > 0 ? '+' : '');
  const v = Math.abs(num(amt)).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${sign}${c.symbol}${v}`;
}
const fmtBase = (amt, opts = {}) => fmtMoney(amt, DB.settings.baseCurrency, opts.sign);
function fmtSigned(amt, code) {
  const c = curByCode(code);
  const sign = amt > 0 ? '+' : (amt < 0 ? '-' : '');
  return `${sign}${c.symbol}${Math.abs(num(amt)).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/* ============================================================
 * 四、取数与统一错误处理
 * ============================================================ */
function toast(msg, type = 'info') {
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  $('#toast').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .3s'; setTimeout(() => el.remove(), 300); }, 2600);
}

function handleError(err) {
  console.error('[ledger]', err);
  if (err && err.name === 'ApiError' && err.status === 0) {
    toast('后端服务不可达，请确认服务已启动', 'error');
  } else {
    toast((err && err.message) || '操作失败', 'error');
  }
}

async function loadState() {
  DB = await API.state();
  applyTheme(); applyAccent(); applyWallpaper();
}

/** 写操作统一出口：请求 -> 重新拉快照 -> 重绘 */
async function reload() {
  await loadState();
  await render();
}

/* ============================================================
 * 五、渲染核心
 * ============================================================ */
let currentView = 'dashboard';

const VIEWS = [
  { v: 'dashboard', lbl: '总览', svg: '<path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/>' },
  { v: 'accounts', lbl: '账户', svg: '<path d="M20 4H4c-1.11 0-2 .89-2 2v12c0 1.1.89 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.11-.9-2-2-2zm0 14H4v-6h16v6zm0-10H4V6h16v2z"/>' },
  { v: 'tx', lbl: '流水', svg: '<path d="M3 6h18v2H3zm0 5h18v2H3zm0 5h18v2H3z"/>' },
  { v: 'recon', lbl: '对账', svg: '<path d="M19 3H5c-1.11 0-2 .89-2 2v14c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.11-.9-2-2-2zm-9 14l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/>' },
  { v: 'installments', lbl: '分期', svg: '<path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/>' },
  { v: 'stats', lbl: '统计', svg: '<path d="M3.5 18.49l6-6.01 4 4L22 6.92l-1.41-1.41-7.09 7.97-4-4L2 16.99z"/>' },
  { v: 'settings', lbl: '设置', svg: '<path d="M19.43 12.98c.04-.32.07-.65.07-.98 0-.33-.03-.66-.07-.98l2.11-1.65c.19-.15.24-.42.12-.64l-2-3.46c-.12-.22-.39-.3-.61-.22l-2.49 1c-.52-.4-1.08-.73-1.69-.98l-.38-2.65C14.46 2.18 14.25 2 14 2h-4c-.25 0-.46.18-.49.42l-.38 2.65c-.61.25-1.17.59-1.69.98l-2.49-1c-.23-.09-.49 0-.61.22l-2 3.46c-.13.22-.07.49.12.64l2.11 1.65c-.04.32-.07.65-.07.98 0 .33.03.66.07.98l-2.11 1.65c-.19.15-.24.42-.12.64l2 3.46c.12.22.39.3.61.22l2.49-1c.52.4 1.08.73 1.69.98l.38 2.65c.03.24.24.42.49.42h4c.25 0 .46-.18.49-.42l.38-2.65c.61-.25 1.17-.59 1.69-.98l2.49 1c.23.09.49 0 .61-.22l2-3.46c.12-.22.07-.49-.12-.64l-2.11-1.65zM12 15.5c-1.93 0-3.5-1.57-3.5-3.5s1.57-3.5 3.5-3.5 3.5 1.57 3.5 3.5-1.57 3.5-3.5 3.5z"/>' },
];

function renderShell() {
  $('#nav').innerHTML = VIEWS.map(v => {
    const badge = navBadge(v.v);
    return `<button data-nav="${v.v}" class="${v.v === currentView ? 'active' : ''}">
      <svg viewBox="0 0 24 24" fill="currentColor">${v.svg}</svg>
      <span>${v.lbl}</span>
      ${badge ? `<span class="badge">${badge}</span>` : ''}
    </button>`;
  }).join('');

  $('#page-title').textContent = VIEWS.find(v => v.v === currentView)?.lbl || '';
  $('#crumb').textContent = '工作台 / ' + (VIEWS.find(v => v.v === currentView)?.lbl || '');

  $('#base-cur').innerHTML = DB.currencies
    .map(c => `<option value="${c.code}" ${c.code === DB.settings.baseCurrency ? 'selected' : ''}>${c.symbol} ${c.code} · ${c.name}</option>`)
    .join('');

  $('#foot-accounts').textContent = `账户 ${DB.counts.accounts}`;
  $('#foot-tx').textContent = `流水 ${DB.counts.transactions}`;
}

function navBadge(v) {
  if (v === 'recon') {
    const diffs = DB.reconciliations.filter(r => r.status === 'diff').length;
    return diffs ? diffs : '';
  }
  if (v === 'installments') {
    const active = DB.installments.filter(i => i.status === 'active').length;
    return active ? active : '';
  }
  return '';
}

/** 按当前视图向后端取数，再交给对应渲染函数。 */
async function render() {
  renderShell();
  const view = $('#view');
  view.innerHTML = '<div class="empty">加载中…</div>';
  try {
    switch (currentView) {
      case 'dashboard':
        DASH = await API.dashboard();
        renderDashboard(view);
        break;
      case 'stats':
        STATS = await API.stats({ period: STAT_FILTER.period });
        renderStats(view);
        break;
      case 'tx':
        TXPAGE = await API.transactions(txQuery());
        renderTx(view);
        break;
      case 'recon':
        RECONS = await API.reconciliations();
        renderRecon(view);
        break;
      case 'installments':
        INSTS = await API.installments();
        renderInstallments(view);
        break;
      case 'accounts':
        renderAccounts(view);
        break;
      case 'settings':
        renderSettings(view);
        break;
      default:
        view.innerHTML = '<div class="empty">未实现</div>';
    }
  } catch (err) {
    view.innerHTML = `<div class="empty">加载失败：${escapeHtml(err.message || err)}</div>`;
    handleError(err);
  }
}

/* ============================================================
 * 六、Modal 与表单片段
 * ============================================================ */
function openModal({ title, body, footer, large = false, onMount }) {
  const root = $('#modal-root');
  root.innerHTML = `
    <div class="modal-bg">
      <div class="modal ${large ? 'large' : ''}" data-modal>
        <div class="modal-h">
          <h3>${escapeHtml(title)}</h3>
          <button class="iconbtn close" data-close><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg></button>
        </div>
        <div class="modal-b">${body}</div>
        ${footer ? `<div class="modal-f">${footer}</div>` : ''}
      </div>
    </div>`;
  const bg = root.querySelector('.modal-bg');
  bg.addEventListener('mousedown', e => { bg._downOnBg = (e.target === bg); });
  bg.addEventListener('click', e => {
    if (e.target === bg) { closeModal(); return; }
    if (e.target.closest('[data-close]') && bg._downOnBg === false) closeModal();
  });
  if (onMount) onMount(bg);
}
function closeModal() { $('#modal-root').innerHTML = ''; }

function colorRow(name, value) {
  return `<div class="swatch-row" data-color="${name}">
    ${META.tagColors.map(c => `<button type="button" style="background:${c};${c === value ? 'outline:2px solid var(--text);outline-offset:1px' : ''}" data-c="${c}"></button>`).join('')}
  </div>`;
}
function bindColorRow(scope, name, defaultColor) {
  const wrap = scope.querySelector(`[data-color="${name}"]`);
  wrap.addEventListener('click', e => {
    const b = e.target.closest('[data-c]'); if (!b) return;
    wrap.querySelectorAll('[data-c]').forEach(x => x.style.outline = '');
    b.style.outline = '2px solid var(--text)'; b.style.outlineOffset = '1px';
    wrap.dataset.value = b.dataset.c;
  });
  wrap.dataset.value = defaultColor;
  return () => wrap.dataset.value || defaultColor;
}

function optAccounts(selectedId, opts = {}) {
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  const used = new Set();
  let html = `<option value="">— 选择账户 —</option>`;
  groups.forEach(g => {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived);
    if (!accs.length) return;
    html += `<optgroup label="${escapeHtml(g.name)}">`;
    accs.forEach(a => {
      if (opts.skipLiab && isLiability(a)) return;
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
      used.add(a.id);
    });
    html += `</optgroup>`;
  });
  const others = DB.accounts.filter(a => !used.has(a.id) && !a.archived);
  if (others.length) {
    html += `<optgroup label="未分组">`;
    others.forEach(a => {
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
    });
    html += `</optgroup>`;
  }
  return html;
}
const optCurrencies = selected => DB.currencies.map(c => `<option value="${c.code}" ${c.code === selected ? 'selected' : ''}>${c.symbol} ${c.code} · ${c.name}</option>`).join('');
const optAccountTypes = selected => META.accountTypes.map(t => `<option value="${t.v}" ${t.v === selected ? 'selected' : ''}>${t.lbl}</option>`).join('');
const optCategories = (selected, kind) => (META.categories[kind] || []).map(c => `<option value="${c.v}" ${c.v === selected ? 'selected' : ''}>${c.ic} ${c.lbl}</option>`).join('');
const optParties = selected => DB.parties.map(p => `<option value="${p.id}" ${p.id === selected ? 'selected' : ''}>${escapeHtml(p.name)} · ${p.kind}</option>`).join('');
const optGroups = selected => DB.groups.map(g => `<option value="${g.id}" ${g.id === selected ? 'selected' : ''}>${escapeHtml(g.name)}</option>`).join('');
const optIntervals = selected => META.installmentIntervals.map(i => `<option value="${i.v}" ${i.v === selected ? 'selected' : ''}>${i.lbl}</option>`).join('');

/* ============================================================
 * 七、通用图表片段（数据均由后端聚合）
 * ============================================================ */
function monthlyBarsSVG(months) {
  const max = Math.max(1, ...months.flatMap(m => [m.income, m.expense]));
  const W = 520, H = 180, padL = 36, padR = 8, padT = 10, padB = 28;
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const bw = innerW / Math.max(1, months.length);
  const yFor = v => padT + innerH - (v / max) * innerH;
  let bars = '';
  months.forEach((m, i) => {
    const xc = padL + i * bw + 4;
    const bw2 = bw - 8;
    bars += `<rect x="${xc}" y="${yFor(m.income)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(m.income) - padT))}" fill="var(--inc)" rx="2"/>`;
    bars += `<rect x="${xc + bw2 / 2 + 1}" y="${yFor(m.expense)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(m.expense) - padT))}" fill="var(--exp)" rx="2"/>`;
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
      <rect width="9" height="9" fill="var(--inc)" rx="2"/><text x="14" y="8" font-size="11" fill="var(--text-2)">收入</text>
      <rect x="50" width="9" height="9" fill="var(--exp)" rx="2"/><text x="64" y="8" font-size="11" fill="var(--text-2)">支出</text>
    </g>
  </svg>`;
}

function trendChartSVG(rows) {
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
    html += `<rect x="${xc + 2}" y="${yFor(r.income)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(r.income) - padT))}" fill="var(--inc)" rx="2"/>`;
    html += `<rect x="${xc + bw2 / 2 + 1}" y="${yFor(r.expense)}" width="${bw2 / 2 - 1}" height="${Math.max(2, innerH - (yFor(r.expense) - padT))}" fill="var(--exp)" rx="2"/>`;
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

function donutHTML(breakdown, kind, emptyText) {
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

function groupStructureHTML(rows, netWorth) {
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

function rankedBarsHTML(rows, emptyText) {
  if (!rows.length) return `<div class="empty">${emptyText}</div>`;
  return rows.map(x => `<div class="hbar-row">
      <div class="lbl"><span class="dot" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${x.color || '#4f6ef7'};margin-right:6px"></span>${escapeHtml(x.name)}</div>
      <div class="bar-track"><div class="bar" style="width:${num(x.percent).toFixed(1)}%;background:${x.color || '#4f6ef7'}"></div></div>
      <div class="amt">${fmtBase(x.amount)}</div>
    </div>`).join('');
}

function currencyBarsHTML(rows) {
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

/** 单笔流水行 */
function txRow(t) {
  const acc = accById(t.accountId);
  const to = accById(t.toAccountId);
  const party = partyById(t.partyId);
  const tags = (t.tagIds || []).map(id => tagById(id)).filter(Boolean);
  let sign = '', amt = num(t.amount);
  if (t.type === 'expense') sign = '-';
  else if (t.type === 'income') sign = '+';
  const catLabel = ((META.categories[t.type === 'expense' ? 'expense' : 'income']) || []).find(c => c.v === t.category)?.lbl || t.category;

  return `<div class="row2">
    <div style="min-width:0;flex:1">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <strong style="font-size:13.5px">${escapeHtml(party ? party.name : catLabel)}</strong>
        ${t.type === 'transfer' ? '<span class="badge info">转账</span>' : ''}
        ${t.installmentId ? '<span class="badge liab">分期</span>' : ''}
        ${tags.slice(0, 3).map(tg => `<span class="chip"><span class="dot" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
      </div>
      <div class="muted small" style="margin-top:2px">
        ${fmtDate(t.date)} · ${escapeHtml(acc ? acc.name : '—')}
        ${t.type === 'transfer' ? ` → ${escapeHtml(to ? to.name : '—')}` : ''}
        ${t.note ? ' · ' + escapeHtml(t.note) : ''}
      </div>
    </div>
    <div style="text-align:right">
      <div class="amt ${t.type === 'expense' ? 'exp' : t.type === 'income' ? 'inc' : ''}">${sign}${fmtMoney(amt, t.currency).replace('-', '')}</div>
      ${t.currency !== DB.settings.baseCurrency ? `<div class="muted small">≈ ${fmtBase(toBase(amt, t.currency))}</div>` : ''}
    </div>
    <div class="row" style="gap:4px">
      <button class="iconbtn" data-act="edit-tx" data-id="${t.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="del-tx" data-id="${t.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>
  </div>`;
}

/* ============================================================
 * 八、视图：总览（全部数据来自 GET /api/dashboard）
 * ============================================================ */
function renderDashboard(view) {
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
          <button class="btn sm" data-nav="accounts">查看详情 →</button>
        </div>
        ${groupStructureHTML(d.groupStructure, k.netWorth)}
      </div>
      <div class="card">
        <div class="card-h"><h3>待办与提醒</h3></div>
        <div class="col" style="gap:10px">
          ${al.diffReconciliations
            ? `<div class="badge warn" style="font-size:12px;padding:6px 10px"><span>⚠</span> 有 ${al.diffReconciliations} 笔对账存在差异 <button class="btn sm" style="margin-left:8px" data-nav="recon">去处理</button></div>`
            : '<div class="badge success" style="font-size:12px;padding:6px 10px">✓ 所有账户对账无差异</div>'}
          ${al.activeInstallments ? `<div class="badge info" style="font-size:12px;padding:6px 10px"><span>⏰</span> ${al.activeInstallments} 个分期付款进行中 <button class="btn sm" style="margin-left:8px" data-nav="installments">查看分期</button></div>` : ''}
          <div class="badge" style="font-size:12px;padding:6px 10px">💱 当前基准币种：<strong style="margin-left:4px">${DB.settings.baseCurrency}</strong> · 共 ${k.currencyCount} 种币种</div>
          <div class="badge" style="font-size:12px;padding:6px 10px">🗄 账本由服务端数据库托管，多端访问同一份数据</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-h">
        <h3>最近 ${d.recentTransactions.length} 笔交易</h3>
        <button class="btn sm right" data-nav="tx">查看全部流水 →</button>
      </div>
      ${d.recentTransactions.length
        ? `<div class="list-card">${d.recentTransactions.map(txRow).join('')}</div>`
        : '<div class="empty">暂无交易</div>'}
    </div>
  `;
}

/* ============================================================
 * 九、视图：账户
 * ============================================================ */
function renderAccounts(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div>
        <div class="muted small">为账户分组便于横向比较，支持资产/负债账户，对账、编辑、归档都在此完成。</div>
      </div>
      <div class="row" style="gap:8px">
        <button class="btn" data-act="manage-groups"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7h18M3 12h18M3 17h18"/></svg>管理分组</button>
        <button class="btn" data-act="manage-currencies"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 1v22M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>汇率设置</button>
        <button class="btn primary" data-act="new-account"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 5v14M5 12h14"/></svg>新增账户</button>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div class="card-h"><h3>汇率（兑基准币种 ${DB.settings.baseCurrency}）</h3><span class="muted small right">在「设置」中可批量调整</span></div>
      <div class="scroll-x" style="padding-bottom:4px">
        ${DB.currencies.map(c => `
          <div class="badge" style="font-size:12.5px;padding:6px 10px;background:var(--panel-2)">
            <strong>${c.symbol} ${c.code}</strong>
            <span class="muted">× ${num(c.rate).toFixed(4)}</span>
            ${c.code === DB.settings.baseCurrency ? '<span class="badge accent" style="margin-left:6px">基准</span>' : ''}
          </div>
        `).join('')}
      </div>
    </div>

    <div id="acc-list"></div>
  `;
  renderAccountList();
}

function renderAccountList() {
  const wrap = $('#acc-list');
  if (!wrap) return;
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  let html = '';
  for (const g of groups) {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived);
    if (!accs.length) continue;
    const sum = accs.reduce((a, x) => a + toBase(accountBalance(x.id), x.currency), 0);
    const hasLiab = accs.some(isLiability);
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:${g.color}"></span>
        <strong>${escapeHtml(g.name)}</strong>
        <span class="muted small">${accs.length} 个账户${hasLiab ? ' · 含负债' : ''}</span>
        <span class="right" style="font-variant-numeric:tabular-nums"><strong>${fmtBase(sum, { sign: sum < 0 })}</strong></span>
      </summary>
      <div class="grid grid-3" style="padding:8px 0 16px">${accs.map(accCardHTML).join('')}</div>
    </div>`;
  }
  const ungrouped = DB.accounts.filter(a => !a.groupId && !a.archived);
  if (ungrouped.length) {
    const sum = ungrouped.reduce((a, x) => a + toBase(accountBalance(x.id), x.currency), 0);
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:#737b95"></span>
        <strong>未分组</strong>
        <span class="muted small">${ungrouped.length} 个账户</span>
        <span class="right"><strong>${fmtBase(sum)}</strong></span>
      </summary>
      <div class="grid grid-3" style="padding:8px 0 16px">${ungrouped.map(accCardHTML).join('')}</div>
    </div>`;
  }
  const archived = DB.accounts.filter(a => a.archived);
  if (archived.length) {
    html += `<details>
      <summary class="muted small" style="padding:6px 0">已归档账户（${archived.length}）</summary>
      <div class="grid grid-3">${archived.map(accCardHTML).join('')}</div>
    </details>`;
  }
  if (!html) html = `<div class="empty">还没有任何账户，<a data-act="new-account" style="cursor:pointer">立即新增</a></div>`;
  wrap.innerHTML = html;
}

function accCardHTML(a) {
  const bal = accountBalance(a.id);
  const t = accountType(a);
  const isFore = a.currency !== DB.settings.baseCurrency;
  const baseBal = toBase(bal, a.currency);
  const lastRecon = DB.reconciliations.filter(r => r.accountId === a.id).sort((x, y) => y.date.localeCompare(x.date))[0];
  const cur = accountCycle(a);
  const cycleLabel = cur ? cur.label : '每月 1 日 → 月底';
  return `<div class="acc-card">
    <div class="head">
      <div class="acc-ico" style="background:${t ? t.clr : '#737b95'}">${a.icon || (t ? t.lbl[0] : '账')}</div>
      <div style="min-width:0;flex:1">
        <div class="name">${escapeHtml(a.name)}</div>
        <div class="sub">${t ? t.lbl : a.type} · ${a.currency}${a.note ? ' · ' + escapeHtml(a.note) : ''}</div>
        <div class="muted small" style="margin-top:3px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <span class="badge" style="font-size:10.5px;padding:1px 7px">${cycleLabel}</span>
          ${cur ? `<span>本期 ${fmtMD(cur.start)} ~ ${fmtMD(cur.end)}</span>` : ''}
        </div>
      </div>
      <div style="display:flex;gap:4px">
        <button class="iconbtn" data-act="edit-account" data-id="${a.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="archive-account" data-id="${a.id}" title="${a.archived ? '取消归档' : '归档'}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 8v13H3V8M1 3h22v5H1zM10 12h4"/></svg></button>
        <button class="iconbtn" data-act="del-account" data-id="${a.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>
    <div class="between" style="align-items:flex-end">
      <div>
        <div class="muted small">余额${isFore ? `（${a.currency}）` : ''}</div>
        <div class="bal ${isLiability(a) ? 'liab' : ''} ${bal < 0 ? 'neg' : ''}">${fmtMoney(bal, a.currency)}</div>
        ${isFore ? `<div class="meta">≈ ${fmtBase(baseBal)}</div>` : ''}
      </div>
      <div style="text-align:right">
        <div class="muted small">${lastRecon ? '上次对账 ' + fmtMD(lastRecon.date) : '尚未对账'}</div>
        ${lastRecon && lastRecon.status === 'diff' ? `<span class="badge warn" style="margin-top:4px">差异 ${fmtSigned(lastRecon.diff, a.currency)}</span>` : ''}
      </div>
    </div>
    <div class="actions">
      <button class="btn sm" data-act="quick-tx" data-id="${a.id}">记一笔</button>
      <button class="btn sm" data-act="recon" data-id="${a.id}">对账</button>
      <button class="btn sm" data-act="acc-detail" data-id="${a.id}">明细</button>
    </div>
  </div>`;
}

/* ============================================================
 * 十、视图：流水（筛选与分页均由后端完成）
 * ============================================================ */
const TX_FILTER = { type: '', accountId: '', tagIds: [], partyId: '', currency: '', category: '', q: '', from: '', to: '', page: 0 };
const TX_PAGE_SIZE = 50;

function txQuery() {
  return {
    type: TX_FILTER.type || undefined,
    accountId: TX_FILTER.accountId || undefined,
    tagIds: TX_FILTER.tagIds.length ? TX_FILTER.tagIds : undefined,
    partyId: TX_FILTER.partyId || undefined,
    currency: TX_FILTER.currency || undefined,
    category: TX_FILTER.category || undefined,
    q: TX_FILTER.q || undefined,
    from: TX_FILTER.from || undefined,
    to: TX_FILTER.to || undefined,
    page: TX_FILTER.page,
    size: TX_PAGE_SIZE,
  };
}

function renderTx(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">所有交易按时间倒序，支持按账户 / 类型 / 标签 / 交易对象 / 币种 / 日期范围筛选。</div>
      <button class="btn primary" data-act="new-tx">记一笔</button>
    </div>
    <div class="filter-bar">
      <div class="field compact">
        <label>类型</label>
        <select class="select" id="flt-type">
          <option value="">全部</option>
          <option value="expense">支出</option>
          <option value="income">收入</option>
          <option value="transfer">转账</option>
        </select>
      </div>
      <div class="field compact">
        <label>账户</label>
        <select class="select" id="flt-acc"><option value="">全部</option>${optAccounts('')}</select>
      </div>
      <div class="field compact">
        <label>币种</label>
        <select class="select" id="flt-cur"><option value="">全部</option>${DB.currencies.map(c => `<option value="${c.code}">${c.symbol} ${c.code}</option>`).join('')}</select>
      </div>
      <div class="field compact">
        <label>交易对象</label>
        <select class="select" id="flt-party"><option value="">全部</option>${optParties('')}</select>
      </div>
      <div class="field compact">
        <label>分类</label>
        <select class="select" id="flt-cat">
          <option value="">全部</option>
          ${META.categories.expense.map(c => `<option value="${c.v}">${c.ic} ${c.lbl}</option>`).join('')}
          ${META.categories.income.map(c => `<option value="${c.v}">${c.ic} ${c.lbl}（收入）</option>`).join('')}
        </select>
      </div>
      <div class="field compact">
        <label>开始</label>
        <input class="input" id="flt-from" type="date">
      </div>
      <div class="field compact">
        <label>结束</label>
        <input class="input" id="flt-to" type="date">
      </div>
      <div class="field" style="flex:1;min-width:140px">
        <label>关键词</label>
        <input class="input" id="flt-q" placeholder="备注 / 标签 / 交易对象">
      </div>
      <button class="btn" id="flt-reset">重置</button>
    </div>

    <div id="tx-summary"></div>

    <div id="tx-list" class="card" style="padding:0"></div>
  `;
  $('#flt-type').value = TX_FILTER.type;
  $('#flt-acc').value = TX_FILTER.accountId;
  $('#flt-cur').value = TX_FILTER.currency;
  $('#flt-party').value = TX_FILTER.partyId;
  $('#flt-cat').value = TX_FILTER.category;
  $('#flt-from').value = TX_FILTER.from;
  $('#flt-to').value = TX_FILTER.to;
  $('#flt-q').value = TX_FILTER.q;

  ['flt-type', 'flt-acc', 'flt-cur', 'flt-party', 'flt-cat', 'flt-from', 'flt-to', 'flt-q'].forEach(id => {
    $('#' + id).addEventListener('input', debounce(async () => {
      TX_FILTER.type = $('#flt-type').value;
      TX_FILTER.accountId = $('#flt-acc').value;
      TX_FILTER.currency = $('#flt-cur').value;
      TX_FILTER.partyId = $('#flt-party').value;
      TX_FILTER.category = $('#flt-cat').value;
      TX_FILTER.from = $('#flt-from').value;
      TX_FILTER.to = $('#flt-to').value;
      TX_FILTER.q = $('#flt-q').value.trim();
      TX_FILTER.page = 0;
      await refreshTxList();
    }, 220));
  });
  $('#flt-reset').addEventListener('click', async () => {
    Object.assign(TX_FILTER, { type: '', accountId: '', tagIds: [], partyId: '', currency: '', category: '', q: '', from: '', to: '', page: 0 });
    await refreshTxList();
  });

  paintTxSummary();
  paintTxList();
}

/** 只刷新列表区，避免整页重绘 */
async function refreshTxList() {
  try {
    TXPAGE = await API.transactions(txQuery());
    paintTxSummary();
    paintTxList();
  } catch (err) { handleError(err); }
}

function paintTxSummary() {
  const box = $('#tx-summary');
  if (!box || !TXPAGE) return;
  const s = TXPAGE.summary;
  box.innerHTML = `<div class="grid grid-3" style="margin-bottom:10px">
    <div class="kpi"><div class="label">筛选结果</div><div class="v">${TXPAGE.total}</div><div class="sub">笔交易</div></div>
    <div class="kpi inc"><div class="label">收入合计</div><div class="v">${fmtBase(s.income)}</div><div class="sub">按基准币种折算</div></div>
    <div class="kpi exp"><div class="label">支出合计</div><div class="v">${fmtBase(s.expense)}</div><div class="sub">按基准币种折算</div></div>
  </div>`;
}

function paintTxList() {
  const list = $('#tx-list');
  if (!list || !TXPAGE) return;
  if (!TXPAGE.items.length) {
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">没有匹配的交易</div>';
    return;
  }
  let h = '<div class="list-card">' + TXPAGE.items.map(txRow).join('') + '</div>';
  if (TXPAGE.pages > 1) {
    h += `<div class="between" style="padding:10px;border-top:1px solid var(--border)">
      <span class="muted small">第 ${TXPAGE.page + 1} / ${TXPAGE.pages} 页 · 共 ${TXPAGE.total} 笔</span>
      <div class="row" style="gap:6px">
        <button class="btn sm" id="tx-prev" ${TXPAGE.page === 0 ? 'disabled' : ''}>上一页</button>
        <button class="btn sm" id="tx-next" ${TXPAGE.page >= TXPAGE.pages - 1 ? 'disabled' : ''}>下一页</button>
      </div>
    </div>`;
  }
  list.innerHTML = h;
  if (TXPAGE.pages > 1) {
    $('#tx-prev').onclick = async () => { TX_FILTER.page--; await refreshTxList(); };
    $('#tx-next').onclick = async () => { TX_FILTER.page++; await refreshTxList(); };
  }
}

/* ============================================================
 * 十一、视图：对账
 * ============================================================ */
function renderRecon(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">定期对账可发现漏记、错记或在途交易。对账时记录对账单余额，与系统账面比较，处理差异。</div>
      <button class="btn primary" data-act="new-recon">新建对账</button>
    </div>

    <div class="grid grid-2" style="margin-bottom:14px">
      <div class="card">
        <div class="card-h"><h3>账户对账状态</h3></div>
        ${reconStatusHTML()}
      </div>
      <div class="card">
        <div class="card-h"><h3>对账小贴士</h3></div>
        <div class="col" style="gap:8px;color:var(--text-2)">
          <div>1. <strong>对账日</strong> 通常选择月末或账单日；输入银行/支付平台给出的对账单余额。</div>
          <div>2. 提交对账后，系统自动计算<strong>账面余额</strong>并比对差异。</div>
          <div>3. 存在差异时，可生成<strong>对账调整</strong>流水（带「对账调整」标签），或在备注中写明原因待查。</div>
          <div>4. 信用卡/花呗的<strong>负债账户</strong>同样支持对账，系统按欠款额计算。</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-h"><h3>对账记录</h3><span class="muted small right">共 ${RECONS.length} 条</span></div>
      ${reconTableHTML()}
    </div>
  `;
}

function reconStatusHTML() {
  const accs = DB.accounts.filter(a => !a.archived);
  if (!accs.length) return '<div class="empty">暂无账户</div>';
  const rows = accs.map(a => {
    const last = RECONS.filter(r => r.accountId === a.id).sort((x, y) => y.date.localeCompare(x.date))[0];
    const cur = accountCycle(a);
    const cycleLabel = cur ? cur.label : '—';
    let inThisCycle = false;
    if (last && cur) inThisCycle = last.date >= cur.start && last.date <= cur.end;
    return `<div class="row2">
      <div style="width:40px;font-size:18px">${a.icon || '💼'}</div>
      <div class="meta">
        <div><strong>${escapeHtml(a.name)}</strong> <span class="muted small">${a.currency}</span></div>
        <div class="muted small">账面 ${fmtMoney(accountBalance(a.id), a.currency)} · 周期：${cycleLabel}</div>
        <div class="muted small">${cur ? `本期 ${fmtMD(cur.start)} ~ ${fmtMD(cur.end)}` : ''}${inThisCycle ? ' <span class="badge success" style="font-size:10px;padding:1px 6px">已对账</span>' : last ? ' <span class="badge warn" style="font-size:10px;padding:1px 6px">未在本期</span>' : ''}</div>
      </div>
      <div style="min-width:140px;text-align:right">
        ${last ? `<div class="muted small">${fmtMD(last.date)}</div>
          ${last.status === 'balanced' ? '<span class="badge success">已平账</span>' : last.status === 'adjusted' ? '<span class="badge info">已调整</span>' : '<span class="badge warn">差异 ' + fmtSigned(last.diff, a.currency) + '</span>'}`
      : '<span class="badge">未对账</span>'}
      </div>
      <button class="btn sm" data-act="recon" data-id="${a.id}">对账</button>
    </div>`;
  }).join('');
  return `<div class="list-card">${rows}</div>`;
}

function reconTableHTML() {
  const rows = RECONS.slice().sort((a, b) => b.date.localeCompare(a.date));
  if (!rows.length) return '<div class="empty">还没有对账记录</div>';
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th>对账日</th><th>账户</th><th>所属周期</th><th>账面余额</th><th>对账单余额</th><th>差异</th><th>状态</th><th>备注</th><th></th></tr></thead>
    <tbody>${rows.map(r => {
    const acc = accById(r.accountId);
    const cur = r.currency || (acc ? acc.currency : 'CNY');
    const status = r.status === 'balanced' ? '<span class="badge success">已平账</span>' : r.status === 'adjusted' ? '<span class="badge info">已调整</span>' : '<span class="badge warn">待处理</span>';
    return `<tr>
        <td>${fmtDate(r.date)}</td>
        <td>${acc ? escapeHtml(acc.icon || '') + ' ' + escapeHtml(acc.name) : '—'}</td>
        <td class="muted small">${r.cycle ? fmtMD(r.cycle.start) + ' ~ ' + fmtMD(r.cycle.end) : '—'}</td>
        <td>${fmtMoney(r.systemBalance, cur)}</td>
        <td>${fmtMoney(r.statementBalance, cur)}</td>
        <td class="${r.diff < 0 ? 'exp' : 'inc'}"><strong>${fmtSigned(r.diff, cur)}</strong></td>
        <td>${status}</td>
        <td class="muted small">${escapeHtml(r.note || '')}</td>
        <td>
          <div class="row" style="gap:4px">
            ${r.status === 'diff' ? `<button class="btn sm primary" data-act="recon-adjust" data-id="${r.id}">调整</button>` : ''}
            <button class="iconbtn" data-act="del-recon" data-id="${r.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
          </div>
        </td>
      </tr>`;
  }).join('')}</tbody>
  </table></div>`;
}

/* ============================================================
 * 十二、视图：分期（还款计划由后端推算）
 * ============================================================ */
function renderInstallments(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">记录分期付款计划（房贷、车贷、信用卡分期、白条、花呗等），系统自动按周期生成待还清单并标记进度。</div>
      <button class="btn primary" data-act="new-inst">新增分期</button>
    </div>
    <div class="grid grid-2" id="inst-list"></div>
  `;
  if (!INSTS.length) {
    $('#inst-list').innerHTML = '<div class="empty">还没有分期付款计划，<a data-act="new-inst" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#inst-list').innerHTML = INSTS.map(instCardHTML).join('');
}

function instCardHTML(inst) {
  const acc = accById(inst.accountId);
  const party = partyById(inst.partyId);
  const info = inst.summary || {};
  const sched = inst.schedule || [];
  const paid = inst.paidPeriods;
  const pct = num(info.percent);
  const label = META.intervalLabels[inst.interval] || inst.interval;

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(inst.name)}</div>
        <div class="muted small">${party ? escapeHtml(party.name) + ' · ' : ''}${acc ? escapeHtml(acc.name) + ' · ' : ''}${inst.currency} · ${label}${inst.feeRate ? ' · 手续费率 ' + (inst.feeRate * 100).toFixed(2) + '%' : ''}</div>
      </div>
      <div class="row" style="gap:4px">
        ${inst.status === 'active' ? '<span class="badge info">进行中</span>' : '<span class="badge success">已结清</span>'}
        <button class="iconbtn" data-act="edit-inst" data-id="${inst.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="del-inst" data-id="${inst.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>

    <div class="grid grid-3" style="margin:8px 0 12px">
      <div><div class="muted small">总额</div><div style="font-weight:700;font-size:18px">${fmtMoney(inst.totalAmount, inst.currency)}</div></div>
      <div><div class="muted small">已付 / 期数</div><div style="font-weight:700;font-size:18px">${paid} / ${inst.periods}</div></div>
      <div><div class="muted small">剩余应还</div><div style="font-weight:700;font-size:18px">${fmtMoney(info.remainSum || 0, inst.currency)}</div></div>
    </div>

    <div class="progress"><span style="width:${pct}%"></span></div>
    <div class="between" style="margin-top:6px"><span class="muted small">进度 ${pct}%</span><span class="muted small">每期约 ${fmtMoney(info.perPeriod || 0, inst.currency)}</span></div>

    <div class="sep"></div>

    <div class="schedule">
      ${sched.slice(Math.max(0, paid - 1), paid + 4).map(r => `
        <div class="row ${r.paid ? 'paid' : ''}">
          <div class="idx">${r.index}</div>
          <div>
            <div style="font-weight:600">${fmtMoney(r.total, inst.currency)}</div>
            <div class="due">本金 ${fmtMoney(r.principal, inst.currency)}${r.fee ? ` · 费 ${fmtMoney(r.fee, inst.currency)}` : ''}</div>
          </div>
          <div class="due">到期 ${fmtDate(r.dueDate)}</div>
          <div>${r.paid ? '<span class="badge success">已付</span>' : '<span class="badge warn">待付</span>'}</div>
          <div>
            ${!r.paid && inst.status === 'active' ? `<button class="btn sm primary" data-act="inst-pay" data-id="${inst.id}" data-period="${r.index}">记一笔</button>` : ''}
          </div>
        </div>
      `).join('')}
      ${sched.length > paid + 4 ? `<div class="muted small" style="text-align:center;padding:6px">… 还有 ${sched.length - (paid + 4)} 期</div>` : ''}
    </div>

    <div class="row" style="gap:6px;margin-top:12px;flex-wrap:wrap">
      ${inst.status === 'active' ? `<button class="btn success sm" data-act="inst-settle" data-id="${inst.id}">提前结清</button>` : ''}
      <button class="btn sm" data-act="inst-toggle" data-id="${inst.id}">${inst.status === 'active' ? '标记结清' : '重新激活'}</button>
    </div>
  </div>`;
}

/* ============================================================
 * 十三、视图：统计（全部数据来自 GET /api/stats）
 * ============================================================ */
const STAT_FILTER = { period: '3m' };

function renderStats(view) {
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
      STATS = await API.stats({ period: STAT_FILTER.period });
      paintStats();
    } catch (err) { handleError(err); }
  }));
  paintStats();
}

function paintStats() {
  const s = STATS;
  const sum = s.summary;

  $('#stat-kpi').innerHTML = `
    <div class="kpi inc"><div class="label">收入</div><div class="v">${fmtBase(sum.income)}</div><div class="sub">${sum.incomeCount} 笔</div></div>
    <div class="kpi exp"><div class="label">支出</div><div class="v">${fmtBase(sum.expense)}</div><div class="sub">${sum.expenseCount} 笔</div></div>
    <div class="kpi net"><div class="label">结余</div><div class="v">${fmtBase(sum.net)}</div><div class="sub">${sum.net > 0 ? '储蓄' : '超支'}</div></div>
    <div class="kpi"><div class="label">日均支出</div><div class="v">${fmtBase(sum.dailyAvgExpense)}</div><div class="sub">按 ${sum.days} 天计</div></div>
  `;

  $('#stat-trend').innerHTML = trendChartSVG(s.trend);
  $('#stat-cat').innerHTML = donutHTML(s.categories, 'expense', '区间内没有支出');
  $('#stat-tags').innerHTML = rankedBarsHTML(s.tags, '没有标签数据');
  $('#stat-parties').innerHTML = rankedBarsHTML(s.parties, '没有交易对象数据');
  $('#stat-accs').innerHTML = groupStructureHTML(s.groupStructure, num((DB.netWorth || {}).net));
  $('#stat-curs').innerHTML = currencyBarsHTML(s.currencies);
}

/* ============================================================
 * 十四、视图：设置
 * ============================================================ */
function renderSettings(view) {
  const wp = DB.settings.wallpaper || { id: 'none' };
  const accent = DB.settings.accent || 'indigo';
  const presets = META.wallpaperPresets;

  view.innerHTML = `
    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>外观</h3><span class="muted small">主题色 + 壁纸 + 模式</span></div>

        <div class="field">
          <label>主题色（强调色）</label>
          <div class="accent-grid" id="accent-grid">
            ${META.accentPresets.map(p => `
              <button type="button" data-act="set-accent" data-v="${p.id}" class="${p.id === accent ? 'active' : ''}" title="${p.name}">
                <span class="swatch" style="background:linear-gradient(135deg,${p.c1} 0%,${p.c2} 100%)"></span>
              </button>
            `).join('')}
          </div>
        </div>

        <div class="sep"></div>

        <div class="field">
          <label>明暗模式</label>
          <div class="row" style="gap:8px">
            <button class="btn ${DB.settings.theme === 'light' ? 'primary' : ''}" data-act="set-theme" data-v="light">☀ 浅色</button>
            <button class="btn ${DB.settings.theme === 'dark' ? 'primary' : ''}" data-act="set-theme" data-v="dark">🌙 深色</button>
          </div>
        </div>

        <div class="sep"></div>

        <div class="field">
          <label>背景壁纸</label>
          <div class="wp-grid" id="wp-grid">
            ${presets.map(p => `
              <button type="button" data-act="set-wallpaper" data-v="${p.id}" class="${p.id === wp.id && !wp.custom ? 'active' : ''}" title="${p.name}">
                <span class="wp-thumb" style="${p.id === 'none' ? 'background:var(--panel-3)' : (p.id === 'dots' || p.id === 'grid') ? `background-color:${p.bg};background-image:${p.css};background-size:${p.size}` : `background:${p.css}`}"></span>
                <span class="wp-name">${p.name}</span>
              </button>
            `).join('')}
            ${wp.custom ? `
              <button type="button" data-act="set-wallpaper" data-v="custom" class="active" title="自定义">
                <span class="wp-thumb" style="background:url(${wp.custom}) center/cover"></span>
                <span class="wp-name">自定义</span>
              </button>
            ` : `
              <label style="cursor:pointer;border-radius:12px;border:2px dashed var(--border-strong);display:grid;place-items:center;aspect-ratio:4/3;color:var(--muted);font-size:11px">
                <input type="file" accept="image/*" data-act="upload-wallpaper" style="display:none">
                + 上传图片
              </label>
            `}
          </div>
          <div class="row" style="margin-top:10px;gap:14px;align-items:center">
            <div class="field" style="flex:1">
              <label>卡片透明度（${num(wp.opacity ?? 0.78).toFixed(2)}）</label>
              <input type="range" min="0.4" max="0.95" step="0.01" id="wp-opacity" value="${wp.opacity ?? 0.78}">
            </div>
            <div class="field" style="flex:1">
              <label>背景模糊（${wp.blur ?? 16}px）</label>
              <input type="range" min="0" max="28" step="1" id="wp-blur" value="${wp.blur ?? 16}">
            </div>
          </div>
          ${wp.custom || wp.id !== 'none' ? `<div class="row" style="margin-top:8px;gap:8px">
            <button class="btn sm" data-act="wp-reset">恢复默认（无壁纸）</button>
            ${wp.custom ? '<button class="btn sm danger" data-act="wp-remove-custom">删除自定义图片</button>' : ''}
          </div>` : ''}
        </div>
      </div>

      <div class="card">
        <div class="card-h"><h3>基准币种</h3></div>
        <div class="field">
          <label>所有净资产与统计图表都将按该币种折算显示</label>
          <select class="select" id="set-base">${optCurrencies(DB.settings.baseCurrency)}</select>
        </div>
        <div class="sep"></div>
        <div class="field">
          <label>数据管理</label>
          <div class="col" style="gap:8px">
            <button class="btn" data-act="export-json">导出 JSON 备份</button>
            <label class="btn" style="cursor:pointer"><input type="file" accept=".json" data-act="import-json" style="display:none">导入 JSON 备份</label>
            <button class="btn warn" data-act="reset-demo">重置为示例数据</button>
            <button class="btn danger" data-act="clear-all">清空所有数据</button>
          </div>
          <div class="muted small" style="margin-top:8px" id="store-info">数据存储于服务端数据库。</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-h"><h3>汇率管理</h3><button class="btn sm" data-act="add-cur">+ 添加币种</button></div>
      <div class="muted small" style="margin-bottom:8px">所有汇率相对基准币种（${DB.settings.baseCurrency}）。基准币种汇率固定为 1。</div>
      <div class="table-wrap"><table class="table" id="cur-table">
        <thead><tr><th>代码</th><th>名称</th><th>符号</th><th>汇率 (→${DB.settings.baseCurrency})</th><th></th></tr></thead>
        <tbody>${DB.currencies.map(c => `<tr>
          <td><strong>${c.code}</strong></td>
          <td>${escapeHtml(c.name)}</td>
          <td>${c.symbol}</td>
          <td><input class="input num" type="number" step="0.0001" data-cur-rate="${c.code}" value="${c.rate}" ${c.code === DB.settings.baseCurrency ? 'disabled' : ''}></td>
          <td>${c.code === DB.settings.baseCurrency
      ? '<span class="badge accent">基准</span>'
      : `<button class="iconbtn" data-act="del-cur" data-code="${c.code}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>`}</td>
        </tr>`).join('')}</tbody>
      </table></div>
    </div>

    <div class="grid grid-2" style="margin-top:14px">
      <div class="card">
        <div class="card-h"><h3>标签管理</h3><button class="btn sm" data-act="add-tag">+ 添加标签</button></div>
        <div class="muted small" style="margin-bottom:8px">标签用于对交易进行多维度标记，方便统计与筛选。</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>颜色</th><th>名称</th><th>使用次数</th><th></th></tr></thead>
          <tbody>${DB.tags.map(t => {
    const cnt = DB.transactions.filter(tx => (tx.tagIds || []).includes(t.id)).length;
    return `<tr><td><span style="display:inline-block;width:18px;height:18px;border-radius:5px;background:${t.color}"></span></td><td>${escapeHtml(t.name)}</td><td>${cnt}</td><td><button class="iconbtn" data-act="edit-tag" data-id="${t.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-tag" data-id="${t.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td></tr>`;
  }).join('')}</tbody>
        </table></div>
      </div>

      <div class="card">
        <div class="card-h"><h3>交易对象管理</h3><button class="btn sm" data-act="add-party">+ 添加交易对象</button></div>
        <div class="muted small" style="margin-bottom:8px">交易对象即每笔交易的对手方：商户、个人、公司等。</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>名称</th><th>类型</th><th>使用次数</th><th></th></tr></thead>
          <tbody>${DB.parties.map(p => {
    const cnt = DB.transactions.filter(tx => tx.partyId === p.id).length;
    return `<tr><td>${escapeHtml(p.name)}</td><td><span class="badge">${escapeHtml(p.kind)}</span></td><td>${cnt}</td><td><button class="iconbtn" data-act="edit-party" data-id="${p.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-party" data-id="${p.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td></tr>`;
  }).join('')}</tbody>
        </table></div>
      </div>
    </div>

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>账户分组管理</h3><button class="btn sm" data-act="add-group">+ 添加分组</button></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>顺序</th><th>颜色</th><th>名称</th><th>账户数</th><th></th></tr></thead>
        <tbody>${DB.groups.slice().sort((a, b) => a.sort - b.sort).map(g => {
    const cnt = DB.accounts.filter(a => a.groupId === g.id).length;
    return `<tr>
            <td><input class="input num" type="number" data-grp-sort="${g.id}" value="${g.sort}" style="width:60px"></td>
            <td><input type="color" value="${g.color}" data-grp-color="${g.id}" style="width:34px;height:24px;border:0;background:transparent"></td>
            <td>${escapeHtml(g.name)}</td>
            <td>${cnt}</td>
            <td><button class="iconbtn" data-act="edit-group" data-id="${g.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-group" data-id="${g.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td>
          </tr>`;
  }).join('')}</tbody>
      </table></div>
    </div>
  `;

  $('#set-base').addEventListener('change', async e => {
    try {
      await API.updateSettings({ baseCurrency: e.target.value });
      toast('基准币种已更新', 'success');
      await reload();
    } catch (err) { handleError(err); }
  });

  API.dbInfo().then(info => {
    const box = $('#store-info');
    if (box) box.textContent = `数据存储于服务端 · 数据库：${info.driver}`;
  }).catch(() => { });

  const opaInp = $('#wp-opacity');
  if (opaInp) {
    opaInp.addEventListener('input', e => { DB.settings.wallpaper.opacity = num(e.target.value); applyWallpaper(); });
    opaInp.addEventListener('change', async e => {
      try { await API.updateSettings({ wallpaper: { ...DB.settings.wallpaper, opacity: num(e.target.value) } }); }
      catch (err) { handleError(err); }
    });
  }
  const blurInp = $('#wp-blur');
  if (blurInp) {
    blurInp.addEventListener('input', e => { DB.settings.wallpaper.blur = num(e.target.value); applyWallpaper(); });
    blurInp.addEventListener('change', async e => {
      try { await API.updateSettings({ wallpaper: { ...DB.settings.wallpaper, blur: num(e.target.value) } }); }
      catch (err) { handleError(err); }
    });
  }

  $$('#cur-table [data-cur-rate]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateCurrency(e.target.dataset.curRate, { rate: num(e.target.value) || 1 }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
  $$('[data-grp-sort]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateGroup(e.target.dataset.grpSort, { sort: num(e.target.value) || 1 }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
  $$('[data-grp-color]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateGroup(e.target.dataset.grpColor, { color: e.target.value }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
}

/* ============================================================
 * 十五、模态表单
 * ============================================================ */
function openTxForm(id, preset = {}) {
  const t = id ? DB.transactions.find(x => x.id === id) : null;
  const data = t ? { ...t } : {
    type: preset.type || 'expense',
    accountId: preset.accountId || (DB.accounts[0]?.id || ''),
    toAccountId: '',
    amount: '', currency: DB.settings.baseCurrency, date: todayStr(),
    category: 'other', partyId: '', tagIds: [], note: '',
  };
  const isTransfer = data.type === 'transfer';

  openModal({
    title: t ? '编辑交易' : '记一笔',
    body: `
      <div class="type-tabs" id="tx-type-tabs" style="margin-bottom:14px">
        <button data-t="expense" class="${data.type === 'expense' ? 'active exp' : ''}">支出</button>
        <button data-t="income"  class="${data.type === 'income' ? 'active inc' : ''}">收入</button>
        <button data-t="transfer" class="${data.type === 'transfer' ? 'active transfer' : ''}">转账</button>
      </div>
      <div class="grid grid-2">
        <div class="field"><label>金额</label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>日期</label><input class="input" type="date" id="tx-date" value="${data.date}"></div>
        <div class="field"><label>${isTransfer ? '转出账户' : '账户'}</label><select class="select" id="tx-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="tx-cur">${optCurrencies(data.currency)}</select></div>
        ${isTransfer ? `<div class="field" style="grid-column:1/-1"><label>转入账户</label><select class="select" id="tx-to"><option value="">— 选择转入账户 —</option>${optAccounts(data.toAccountId)}</select></div>` : ''}
        ${!isTransfer ? `<div class="field"><label>分类</label><select class="select" id="tx-cat">${optCategories(data.category, data.type === 'income' ? 'income' : 'expense')}</select></div>` : ''}
        ${!isTransfer ? `<div class="field"><label>交易对象</label><select class="select" id="tx-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>` : ''}
        <div class="field" style="grid-column:1/-1">
          <label>标签（可多选）</label>
          <div class="pill-row" id="tx-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="tx-note" value="${escapeHtml(data.note || '')}"></div>
      </div>
    `,
    footer: `
      <span style="flex:1"></span>
      ${t ? '<button class="btn danger" data-act="delete-current-tx">删除</button>' : ''}
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="tx-save">保存</button>
    `,
    onMount(modal) {
      let type = data.type;

      /* 切换收支/转账需要重建表单（字段不同），把已填内容带过去 */
      $$('#tx-type-tabs button', modal).forEach(b => b.addEventListener('click', () => {
        if (b.dataset.t === type) return;
        const keep = {
          type: b.dataset.t,
          accountId: $('#tx-acc').value,
          toAccountId: $('#tx-to') ? $('#tx-to').value : '',
          amount: num($('#tx-amount').value),
          currency: $('#tx-cur').value,
          date: $('#tx-date').value || todayStr(),
          category: $('#tx-cat') ? $('#tx-cat').value : 'other',
          partyId: $('#tx-party') ? $('#tx-party').value : '',
          tagIds: Array.from(modal.querySelectorAll('#tx-tags .pill.active')).map(x => x.dataset.tag),
          note: $('#tx-note').value,
        };
        closeModal();
        openTxForm(t ? t.id : null, keep);
      }));

      const accSel = $('#tx-acc');
      if (accSel) accSel.addEventListener('change', () => {
        const a = accById(accSel.value);
        if (a) $('#tx-cur').value = a.currency;
      });
      const toSel = $('#tx-to');
      if (toSel) toSel.addEventListener('change', () => {
        const a = accById(toSel.value);
        if (a) $('#tx-cur').value = a.currency;
      });
      const tagWrap = modal.querySelector('#tx-tags');
      if (tagWrap) tagWrap.addEventListener('click', e => {
        const p = e.target.closest('.pill'); if (!p) return;
        p.classList.toggle('active');
      });

      $('#tx-save').addEventListener('click', async () => {
        const v = {
          type,
          accountId: $('#tx-acc').value,
          toAccountId: toSel ? ($('#tx-to').value || null) : null,
          amount: num($('#tx-amount').value),
          currency: $('#tx-cur').value,
          date: $('#tx-date').value || todayStr(),
          category: $('#tx-cat') ? $('#tx-cat').value : 'other',
          partyId: $('#tx-party') ? ($('#tx-party').value || null) : null,
          tagIds: tagWrap ? Array.from(tagWrap.querySelectorAll('.pill.active')).map(x => x.dataset.tag) : [],
          note: $('#tx-note').value,
        };
        if (!v.accountId) return toast('请选择账户', 'error');
        if (v.amount <= 0) return toast('请输入金额', 'error');
        if (type === 'transfer' && !v.toAccountId) return toast('请选择转入账户', 'error');
        if (type === 'transfer' && v.toAccountId === v.accountId) return toast('转入账户不能与转出账户相同', 'error');

        try {
          if (t) await API.updateTransaction(t.id, v);
          else await API.createTransaction(v);
          closeModal();
          await reload();
          toast(t ? '已更新' : '已保存', 'success');
        } catch (err) { handleError(err); }
      });

      const delBtn = modal.querySelector('[data-act="delete-current-tx"]');
      if (delBtn) delBtn.addEventListener('click', async () => {
        if (!confirm('确定删除该交易？')) return;
        try {
          await API.deleteTransaction(t.id);
          closeModal();
          await reload();
          toast('已删除', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openAccountForm(id) {
  const a = id ? accById(id) : null;
  const data = a ? { ...a } : {
    name: '', type: 'debit', currency: 'CNY', groupId: DB.groups[0]?.id || '',
    initialBalance: 0, icon: '', note: '', archived: false, cycleStartDay: 1, cycleEndDay: 31,
  };

  openModal({
    title: a ? '编辑账户' : '新增账户',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>账户名</label><input class="input" id="ac-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>类型</label><select class="select" id="ac-type">${optAccountTypes(data.type)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="ac-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>所属分组</label><select class="select" id="ac-grp"><option value="">— 未分组 —</option>${optGroups(data.groupId)}</select></div>
        <div class="field"><label>${isLiability(data) ? '初始欠款' : '初始余额'}</label><input class="input num" type="number" step="0.01" id="ac-init" value="${data.initialBalance}"></div>
        <div class="field"><label>图标（emoji 或文字）</label><input class="input" id="ac-icon" value="${escapeHtml(data.icon || '')}" maxlength="2"></div>
        <div class="field" style="grid-column:1/-1">
          <label>账单周期</label>
          <div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
            <span class="muted small">从每月</span>
            <input class="input num" type="number" min="1" max="28" id="ac-cycle-s" value="${data.cycleStartDay}" style="width:80px">
            <span class="muted small">日到</span>
            <input class="input num" type="number" min="1" max="31" id="ac-cycle-e" value="${data.cycleEndDay}" style="width:80px">
            <span class="muted small">日（含）。结束日 &lt; 开始日 表示跨月（如信用卡 5 号 → 次月 4 号）</span>
          </div>
          <div id="ac-cycle-preview" class="muted small" style="margin-top:4px"></div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="ac-note" value="${escapeHtml(data.note || '')}"></div>
        <div class="field" style="grid-column:1/-1"><label class="row" style="gap:6px;cursor:pointer"><span class="switch"><input type="checkbox" id="ac-arch" ${data.archived ? 'checked' : ''}><span></span></span> 归档（不计入总览，但仍保留历史）</label></div>
      </div>
    `,
    footer: `
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="ac-save">保存</button>
    `,
    onMount() {
      /* 周期预览由后端推算，保证与保存后的实际口径完全一致 */
      const refreshCyclePreview = debounce(async () => {
        const s = Math.min(28, Math.max(1, num($('#ac-cycle-s').value) || 1));
        const e = Math.min(31, Math.max(1, num($('#ac-cycle-e').value) || 31));
        const box = $('#ac-cycle-preview');
        try {
          const info = await API.cyclePreview({ startDay: s, endDay: e });
          box.textContent = `当前周期：${info.label} · 今日所在周期：${info.cycle.start} → ${info.cycle.end}`;
        } catch (err) { box.textContent = ''; }
      }, 150);
      $('#ac-cycle-s').addEventListener('input', refreshCyclePreview);
      $('#ac-cycle-e').addEventListener('input', refreshCyclePreview);
      refreshCyclePreview();

      $('#ac-save').addEventListener('click', async () => {
        const v = {
          name: $('#ac-name').value.trim(),
          type: $('#ac-type').value,
          currency: $('#ac-cur').value,
          groupId: $('#ac-grp').value || null,
          initialBalance: num($('#ac-init').value),
          icon: $('#ac-icon').value.trim(),
          note: $('#ac-note').value,
          archived: $('#ac-arch').checked,
          cycleStartDay: Math.min(28, Math.max(1, num($('#ac-cycle-s').value) || 1)),
          cycleEndDay: Math.min(31, Math.max(1, num($('#ac-cycle-e').value) || 31)),
        };
        if (!v.name) return toast('请填写账户名', 'error');
        try {
          if (a) await API.updateAccount(a.id, v);
          else await API.createAccount(v);
          closeModal();
          await reload();
          toast(a ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openGroupForm(id) {
  const g = id ? groupById(id) : null;
  const data = g ? { ...g } : { name: '', color: '#4f6ef7', sort: (DB.groups.length || 0) + 1 };
  openModal({
    title: g ? '编辑分组' : '新增分组',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="gp-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>排序</label><input class="input num" type="number" id="gp-sort" value="${data.sort}"></div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>${colorRow('gp-color', data.color)}</div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="gp-save">保存</button>`,
    onMount(modal) {
      const getColor = bindColorRow(modal, 'gp-color', data.color);
      $('#gp-save').addEventListener('click', async () => {
        const v = { name: $('#gp-name').value.trim(), sort: num($('#gp-sort').value) || 1, color: getColor() };
        if (!v.name) return toast('请填写名称', 'error');
        try {
          if (g) await API.updateGroup(g.id, v);
          else await API.createGroup(v);
          closeModal();
          await reload();
          toast(g ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openTagForm(id) {
  const t = id ? tagById(id) : null;
  const data = t ? { ...t } : { name: '', color: META.tagColors[Math.floor(Math.random() * META.tagColors.length)] };
  openModal({
    title: t ? '编辑标签' : '新增标签',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="tg-name" value="${escapeHtml(data.name)}"></div>
        <div class="field" style="grid-column:1/-1"><label>颜色</label>${colorRow('tg-color', data.color)}</div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="tg-save">保存</button>`,
    onMount(modal) {
      const getColor = bindColorRow(modal, 'tg-color', data.color);
      $('#tg-save').addEventListener('click', async () => {
        const v = { name: $('#tg-name').value.trim(), color: getColor() };
        if (!v.name) return toast('请填写标签名', 'error');
        try {
          if (t) await API.updateTag(t.id, v);
          else await API.createTag(v);
          closeModal();
          await reload();
          toast(t ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openPartyForm(id) {
  const p = id ? partyById(id) : null;
  const data = p ? { ...p } : { name: '', kind: '商户', tagIds: [] };
  openModal({
    title: p ? '编辑交易对象' : '新增交易对象',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>名称</label><input class="input" id="pt-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>类型</label>
          <select class="select" id="pt-kind">
            ${['商户', '个人', '公司', '其他'].map(k => `<option value="${k}" ${k === data.kind ? 'selected' : ''}>${k}</option>`).join('')}
          </select>
        </div>
        <div class="field" style="grid-column:1/-1">
          <label>默认标签（可多选）</label>
          <div class="pill-row" id="pt-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="pt-save">保存</button>`,
    onMount(modal) {
      const wrap = modal.querySelector('#pt-tags');
      wrap.addEventListener('click', e => {
        const el = e.target.closest('.pill'); if (!el) return;
        el.classList.toggle('active');
      });
      $('#pt-save').addEventListener('click', async () => {
        const v = {
          name: $('#pt-name').value.trim(),
          kind: $('#pt-kind').value,
          tagIds: Array.from(wrap.querySelectorAll('.pill.active')).map(x => x.dataset.tag),
        };
        if (!v.name) return toast('请填写名称', 'error');
        try {
          if (p) await API.updateParty(p.id, v);
          else await API.createParty(v);
          closeModal();
          await reload();
          toast(p ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openReconForm(presetAccId) {
  openModal({
    title: '新建对账',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>账户</label><select class="select" id="rc-acc">${optAccounts(presetAccId || (DB.accounts[0]?.id || ''))}</select></div>
        <div class="field"><label>对账日</label><input class="input" type="date" id="rc-date" value="${todayStr()}"></div>
        <div class="field" style="grid-column:1/-1"><label>对账单余额</label><input class="input num" type="number" step="0.01" id="rc-stmt" value="0"></div>
        <div class="field" style="grid-column:1/-1"><label>备注（可选）</label><input class="input" id="rc-note" placeholder="例如：8月银行账单"></div>
        <div class="muted small" id="rc-info" style="grid-column:1/-1"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="rc-save">保存对账</button>`,
    onMount() {
      /* 账面余额与周期全部由后端推算：GET /api/accounts/{id}/statement?on= */
      const refresh = async () => {
        const acc = accById($('#rc-acc').value);
        const box = $('#rc-info');
        if (!acc) { box.textContent = ''; return; }
        const date = $('#rc-date').value || todayStr();
        try {
          const info = await API.accountStatement(acc.id, date);
          box.innerHTML = `
            <div>账户周期：<strong>${escapeHtml(info.cycleLabel)}</strong></div>
            <div>对账日（${info.on}）所在周期：<strong>${fmtMD(info.cycle.start)} ~ ${fmtMD(info.cycle.end)}</strong></div>
            <div>上一期：${fmtMD(info.lastCycle.start)} ~ ${fmtMD(info.lastCycle.end)}　·　下一期：${fmtMD(info.nextCycle.start)} ~ ${fmtMD(info.nextCycle.end)}</div>
            <div style="margin-top:4px">系统账面余额：<strong>${fmtMoney(info.balance, info.currency)}</strong>${isLiability(acc) ? '（欠款额）' : ''}</div>
          `;
        } catch (err) { box.textContent = ''; }
      };

      (async () => {
        const acc = accById($('#rc-acc').value);
        if (acc) {
          try {
            const info = await API.accountStatement(acc.id, todayStr());
            $('#rc-date').value = info.lastCycle.end;
          } catch (err) { /* 保持默认日期 */ }
        }
        refresh();
      })();

      $('#rc-acc').addEventListener('change', async () => {
        const acc = accById($('#rc-acc').value);
        if (acc) {
          try {
            const info = await API.accountStatement(acc.id, todayStr());
            $('#rc-date').value = info.cycle.end;
          } catch (err) { /* ignore */ }
        }
        refresh();
      });
      $('#rc-date').addEventListener('change', refresh);

      $('#rc-save').addEventListener('click', async () => {
        const acc = accById($('#rc-acc').value);
        if (!acc) return toast('请选择账户', 'error');
        const body = {
          accountId: acc.id,
          date: $('#rc-date').value || todayStr(),
          statementBalance: num($('#rc-stmt').value),
          note: $('#rc-note').value,
        };
        try {
          const r = await API.createReconciliation(body);
          closeModal();
          await reload();
          toast(r.diff === 0 ? '对账完成，账面无差异' : `对账完成，差异 ${fmtSigned(r.diff, r.currency || acc.currency)}`,
            r.diff === 0 ? 'success' : 'warn');
        } catch (err) { handleError(err); }
      });
    },
  });
}

function openInstForm(id) {
  const inst = id
    ? (INSTS || []).find(x => x.id === id) || DB.installments.find(x => x.id === id)
    : null;
  const data = inst ? { ...inst } : {
    name: '', partyId: '', accountId: DB.accounts[0]?.id || '', totalAmount: 0, currency: 'CNY',
    periods: 12, paidPeriods: 0, startDate: todayStr(), interval: 'monthly',
    feeRate: 0, category: 'other', tagIds: [], note: '', status: 'active',
  };
  openModal({
    title: inst ? '编辑分期' : '新增分期付款',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field"><label>计划名称</label><input class="input" id="in-name" value="${escapeHtml(data.name)}" placeholder="如：iPhone 分期"></div>
        <div class="field"><label>交易对象</label><select class="select" id="in-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field"><label>扣款账户</label><select class="select" id="in-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="in-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>总金额</label><input class="input num" type="number" step="0.01" id="in-total" value="${data.totalAmount}"></div>
        <div class="field"><label>手续费率</label><input class="input num" type="number" step="0.0001" id="in-fee" value="${data.feeRate || 0}"></div>
        <div class="field"><label>期数</label><input class="input num" type="number" id="in-periods" value="${data.periods}"></div>
        <div class="field"><label>已还期数</label><input class="input num" type="number" id="in-paid" value="${data.paidPeriods}"></div>
        <div class="field"><label>起始日期</label><input class="input" type="date" id="in-start" value="${data.startDate}"></div>
        <div class="field"><label>周期</label><select class="select" id="in-intv">${optIntervals(data.interval)}</select></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="in-note" value="${escapeHtml(data.note || '')}"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="in-save">保存</button>`,
    onMount() {
      $('#in-acc').addEventListener('change', () => {
        const a = accById($('#in-acc').value); if (a) $('#in-cur').value = a.currency;
      });
      $('#in-save').addEventListener('click', async () => {
        const v = {
          name: $('#in-name').value.trim(),
          partyId: $('#in-party').value || null,
          accountId: $('#in-acc').value,
          currency: $('#in-cur').value,
          totalAmount: num($('#in-total').value),
          feeRate: num($('#in-fee').value),
          periods: num($('#in-periods').value),
          paidPeriods: num($('#in-paid').value),
          startDate: $('#in-start').value || todayStr(),
          interval: $('#in-intv').value,
          note: $('#in-note').value,
          status: data.status || 'active',
          category: data.category || 'other',
          tagIds: data.tagIds || [],
        };
        if (!v.name) return toast('请填写计划名称', 'error');
        if (!v.accountId) return toast('请选择扣款账户', 'error');
        if (v.totalAmount <= 0) return toast('请输入总金额', 'error');
        if (v.periods <= 0) return toast('请输入正确的期数', 'error');
        if (v.paidPeriods > v.periods) return toast('已还期数不能大于总期数', 'error');
        try {
          if (inst) await API.updateInstallment(inst.id, v);
          else await API.createInstallment(v);
          closeModal();
          await reload();
          toast(inst ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ============================================================
 * 十六、动作派发（全部改为调用后端接口）
 * ============================================================ */
document.addEventListener('click', async e => {
  const nav = e.target.closest('[data-nav]');
  if (nav) { currentView = nav.dataset.nav; await render(); return; }

  const act = e.target.closest('[data-act]');
  if (!act) return;
  const a = act.dataset.act, id = act.dataset.id;

  const guard = async fn => { try { await fn(); } catch (err) { handleError(err); } };
  const wallpaperPatch = extra => ({
    id: 'none', custom: null,
    opacity: num(DB.settings.wallpaper.opacity),
    blur: num(DB.settings.wallpaper.blur),
    ...extra,
  });

  /* ---------- 账户 ---------- */
  if (a === 'new-account') return openAccountForm();
  if (a === 'edit-account') return openAccountForm(id);
  if (a === 'del-account') {
    if (!confirm('确定删除该账户？关联交易将一并被解除关联。')) return;
    return guard(async () => { await API.deleteAccount(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'archive-account') {
    return guard(async () => {
      const r = await API.archiveAccount(id);
      await reload();
      toast(r.archived ? '已归档' : '已取消归档', 'success');
    });
  }
  if (a === 'acc-detail') {
    currentView = 'tx';
    TX_FILTER.accountId = id;
    TX_FILTER.page = 0;
    await render();
    return;
  }
  if (a === 'quick-tx') return openTxForm(null, { accountId: id });
  if (a === 'manage-groups') { currentView = 'settings'; await render(); toast('在「设置」中管理账户分组', 'info'); return; }
  if (a === 'manage-currencies') {
    currentView = 'settings';
    await render();
    setTimeout(() => $('#cur-table')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60);
    return;
  }

  /* ---------- 流水 ---------- */
  if (a === 'new-tx') return openTxForm();
  if (a === 'edit-tx') return openTxForm(id);
  if (a === 'del-tx') {
    if (!confirm('确定删除该交易？')) return;
    return guard(async () => { await API.deleteTransaction(id); await reload(); toast('已删除', 'success'); });
  }

  /* ---------- 对账 ---------- */
  if (a === 'new-recon') return openReconForm();
  if (a === 'recon') return openReconForm(id);
  if (a === 'recon-adjust') {
    return guard(async () => { await API.adjustReconciliation(id); await reload(); toast('已生成对账调整流水', 'success'); });
  }
  if (a === 'del-recon') {
    if (!confirm('确定删除该对账记录？')) return;
    return guard(async () => { await API.deleteReconciliation(id); await reload(); toast('已删除', 'success'); });
  }

  /* ---------- 分期 ---------- */
  if (a === 'new-inst') return openInstForm();
  if (a === 'edit-inst') return openInstForm(id);
  if (a === 'del-inst') {
    if (!confirm('确定删除该分期付款计划？已记的流水不会被自动删除。')) return;
    return guard(async () => { await API.deleteInstallment(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'inst-pay') {
    const period = num(act.dataset.period);
    return guard(async () => {
      await API.payInstallment(id, period);
      await reload();
      toast(`第 ${period} 期已记账`, 'success');
    });
  }
  if (a === 'inst-settle') {
    const inst = (INSTS || []).find(x => x.id === id);
    const msg = inst && inst.summary
      ? `确认提前结清？剩余 ${inst.periods - inst.paidPeriods} 期共 ${fmtMoney(inst.summary.remainSum, inst.currency)}。`
      : '确认提前结清该分期？';
    if (!confirm(msg)) return;
    return guard(async () => { await API.settleInstallment(id); await reload(); toast('已结清', 'success'); });
  }
  if (a === 'inst-toggle') {
    return guard(async () => { await API.toggleInstallment(id); await reload(); toast('已更新', 'success'); });
  }

  /* ---------- 分组 / 标签 / 对象 / 币种 ---------- */
  if (a === 'add-group') return openGroupForm();
  if (a === 'edit-group') return openGroupForm(id);
  if (a === 'del-group') {
    if (!confirm('确定删除该分组？组内账户将变为未分组。')) return;
    return guard(async () => { await API.deleteGroup(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-tag') return openTagForm();
  if (a === 'edit-tag') return openTagForm(id);
  if (a === 'del-tag') {
    if (!confirm('确定删除该标签？')) return;
    return guard(async () => { await API.deleteTag(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-party') return openPartyForm();
  if (a === 'edit-party') return openPartyForm(id);
  if (a === 'del-party') {
    if (!confirm('确定删除该交易对象？')) return;
    return guard(async () => { await API.deleteParty(id); await reload(); toast('已删除', 'success'); });
  }
  if (a === 'add-cur') {
    const code = prompt('币种代码（如 USD）：');
    if (!code) return;
    return guard(async () => {
      await API.createCurrency({ code: code.trim().toUpperCase() });
      await reload();
      toast('已添加', 'success');
    });
  }
  if (a === 'del-cur') {
    const code = act.dataset.code;
    if (!confirm(`删除币种 ${code}？`)) return;
    return guard(async () => { await API.deleteCurrency(code); await reload(); toast('已删除', 'success'); });
  }

  /* ---------- 数据管理 ---------- */
  if (a === 'export-json') {
    return guard(async () => {
      const data = await API.exportState();
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = `ledger-backup-${todayStr()}.json`;
      link.click();
      URL.revokeObjectURL(link.href);
      toast('已导出', 'success');
    });
  }
  if (a === 'reset-demo') {
    if (!confirm('将清空当前数据并恢复为示例数据，确定？')) return;
    return guard(async () => { await API.resetDemo(); await reload(); toast('已恢复示例数据', 'success'); });
  }
  if (a === 'clear-all') {
    if (!confirm('将清空所有数据（账户/流水/分期/对账/标签等），仅保留币种表与分组。确定？')) return;
    if (!confirm('再次确认：此操作不可撤销！')) return;
    return guard(async () => { await API.clearAll(); await reload(); toast('已清空', 'success'); });
  }

  /* ---------- 外观 ---------- */
  if (a === 'set-theme') {
    return guard(async () => {
      const r = await API.updateSettings({ theme: act.dataset.v });
      DB.settings.theme = r.theme;
      applyTheme();
      await reload();
      toast('主题已切换', 'success');
    });
  }
  if (a === 'set-accent') {
    return guard(async () => {
      const r = await API.updateSettings({ accent: act.dataset.v });
      DB.settings.accent = r.accent;
      applyAccent();
      await reload();
      toast('主题色已更新', 'success');
    });
  }
  if (a === 'set-wallpaper') {
    if (act.dataset.v === 'custom') return;
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch({ id: act.dataset.v }) });
      await reload();
    });
  }
  if (a === 'wp-reset') {
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch() });
      await reload();
      toast('已恢复默认背景', 'success');
    });
  }
  if (a === 'wp-remove-custom') {
    return guard(async () => {
      await API.updateSettings({ wallpaper: wallpaperPatch() });
      await reload();
      toast('已删除自定义壁纸', 'success');
    });
  }
});

/* ============================================================
 * 十七、顶栏与文件导入
 * ============================================================ */
document.addEventListener('DOMContentLoaded', () => {
  $('#base-cur').addEventListener('change', async e => {
    try {
      await API.updateSettings({ baseCurrency: e.target.value });
      await reload();
    } catch (err) { handleError(err); }
  });

  $('#btn-theme').addEventListener('click', async () => {
    const next = DB.settings.theme === 'dark' ? 'light' : 'dark';
    try {
      await API.updateSettings({ theme: next });
      DB.settings.theme = next;
      applyTheme();
      await reload();
    } catch (err) { handleError(err); }
  });

  $('#btn-quick-add').addEventListener('click', () => openTxForm());

  /* JSON 导入与壁纸上传 */
  document.addEventListener('change', e => {
    const t = e.target;
    if (!(t instanceof HTMLInputElement)) return;
    if (t.type !== 'file' || !t.dataset.act) return;

    if (t.dataset.act === 'import-json') {
      const f = t.files[0]; if (!f) return;
      const r = new FileReader();
      r.onload = async () => {
        try {
          const obj = JSON.parse(r.result);
          if (!obj || !Array.isArray(obj.accounts)) throw new Error('JSON 缺少 accounts 字段');
          if (!confirm('将覆盖当前所有数据，确定导入？')) { t.value = ''; return; }
          await API.importState(obj);
          await reload();
          toast('导入成功', 'success');
        } catch (err) {
          handleError(err);
          toast('导入失败：' + (err.message || err), 'error');
        } finally { t.value = ''; }
      };
      r.readAsText(f);
      return;
    }

    if (t.dataset.act === 'upload-wallpaper') {
      const f = t.files[0]; if (!f) return;
      if (!f.type.startsWith('image/')) { toast('请选择图片文件', 'error'); t.value = ''; return; }
      compressImage(f, 1600, 0.85).then(async dataUrl => {
        await API.updateSettings({
          wallpaper: {
            id: 'custom', custom: dataUrl,
            opacity: num(DB.settings.wallpaper.opacity),
            blur: num(DB.settings.wallpaper.blur),
          },
        });
        await reload();
        toast('自定义壁纸已设置', 'success');
      }).catch(err => {
        toast('图片处理失败：' + (err.message || err), 'error');
      }).finally(() => { t.value = ''; });
      return;
    }
  });
});

/* ============================================================
 * 十八、主题 / 壁纸应用（纯 DOM 操作）
 * ============================================================ */
function applyTheme() {
  document.documentElement.setAttribute('data-theme', DB.settings.theme || 'light');
  // 玻璃基色（--glass-rgb）与蒙版强度都随主题变化，切主题后必须重算
  applyWallpaper();
}
function applyAccent() {
  const id = DB.settings.accent || 'indigo';
  document.documentElement.setAttribute('data-accent', id);
  const m = document.querySelector('meta[name="theme-color"]');
  if (m) {
    const p = META.accentPresets.find(x => x.id === id) || META.accentPresets[0];
    m.setAttribute('content', p.c1);
  }
}
/* 壁纸明暗采样缓存：dataUrl -> 'dark' | 'light'
   pending 用于防止拖动透明度滑块时对同一张图重复采样 */
const WP_TONE = { key: '', tone: '', pending: '' };

/** 用 canvas 采样自定义壁纸的平均亮度，判定明暗基调；失败返回 null（交给主题兜底）。 */
function sampleWallpaperTone(dataUrl, cb) {
  const img = new Image();
  img.onload = () => {
    try {
      const S = 32;
      const cv = document.createElement('canvas');
      cv.width = cv.height = S;
      const ctx = cv.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(img, 0, 0, S, S);
      const px = ctx.getImageData(0, 0, S, S).data;
      let sum = 0, n = 0;
      for (let i = 0; i < px.length; i += 4) {
        if (px[i + 3] < 8) continue;              // 跳过全透明像素
        sum += 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
        n++;
      }
      cb(n ? (sum / n / 255 < 0.52 ? 'dark' : 'light') : null);
    } catch (e) {
      cb(null);                                  // 画布被污染等异常，交回主题兜底
    }
  };
  img.onerror = () => cb(null);
  img.src = dataUrl;
}

/**
 * 计算壁纸压色蒙版。
 * 蒙版基色永远跟主题走（把壁纸往主题方向拉），强度取决于壁纸与主题是否同调：
 * 同调时只加很轻的一层保留壁纸质感，冲突时加强以拉回文字对比度。
 */
function applyScrim(tone) {
  const root = document.documentElement;
  const themeDark = (DB.settings.theme || 'light') === 'dark';
  const mismatch = tone !== (themeDark ? 'dark' : 'light');
  root.style.setProperty('--scrim', themeDark ? '0,0,0' : '255,255,255');
  root.style.setProperty('--scrim-a', mismatch ? '0.34' : '0.12');
}

function applyWallpaper() {
  const wp = DB.settings.wallpaper || { id: 'none' };
  let css = 'none';
  const preset = META.wallpaperPresets.find(x => x.id === wp.id);
  if (wp.custom) {
    css = `url(${wp.custom})`;
    document.body.style.backgroundSize = 'cover';
  } else if (preset && preset.css) {
    css = preset.css;
    document.body.style.backgroundSize = preset.size || 'cover';
  } else {
    document.body.style.backgroundSize = '';
  }
  const isNone = !wp.custom && (!wp.id || wp.id === 'none');
  document.body.setAttribute('data-wallpaper', isNone ? 'none' : (wp.id || 'custom'));

  const root = document.documentElement;
  if (isNone) {
    root.style.setProperty('--bg-image', 'none');
    // 引用主题变量而非写死颜色，切换明暗模式时自动跟随
    root.style.setProperty('--glass-bg', 'var(--panel)');
    root.style.setProperty('--glass-blur', '0px');
    root.style.setProperty('--scrim-a', '0');
    document.body.style.backgroundImage = '';
    return;
  }

  const opacity = Math.max(0.4, Math.min(0.95, num(wp.opacity) || 0.78));
  const blur = Math.max(0, Math.min(28, num(wp.blur) || 16));
  document.body.style.backgroundImage = css;
  root.style.setProperty('--bg-image', css);
  // 玻璃基色跟主题走（--glass-rgb），不能写死白色：
  // 深色主题下白玻璃 + 近白色文字 = 整页不可读，菜单栏和顶栏首当其冲。
  root.style.setProperty('--glass-bg', `rgba(var(--glass-rgb),${opacity})`);
  root.style.setProperty('--glass-blur', blur + 'px');

  // 壁纸基调：预设自带标注；自定义图用采样结果，未命中缓存先按主题兜底、采完再校正
  let tone;
  if (wp.custom) {
    tone = WP_TONE.key === wp.custom ? WP_TONE.tone : null;
  } else {
    tone = (preset && preset.tone) || 'auto';
  }
  if (!tone || tone === 'auto') tone = (DB.settings.theme || 'light') === 'dark' ? 'dark' : 'light';
  applyScrim(tone);

  if (wp.custom && WP_TONE.key !== wp.custom && WP_TONE.pending !== wp.custom) {
    const current = wp.custom;
    WP_TONE.pending = current;
    sampleWallpaperTone(current, t => {
      if (WP_TONE.pending === current) WP_TONE.pending = '';
      if (!t) return;
      WP_TONE.key = current;
      WP_TONE.tone = t;
      // 采样是异步的：期间用户可能已换图，只在仍是同一张图时重算蒙版
      const now = DB.settings.wallpaper || {};
      if (now.custom === current) applyScrim(t);
    });
  }
}

/* ============================================================
 * 十九、启动
 * ============================================================ */
async function init() {
  const footApi = $('#foot-api');
  try {
    [META] = await Promise.all([API.meta()]);
    const info = await API.dbInfo().catch(() => null);

    await loadState();
    if (footApi) footApi.textContent = `API · ${info ? info.driver : '已连接'}`;
    $('#foot-store').textContent = `服务端 ${info ? info.driver : ''}`.trim();

    renderShell();
    await render();
  } catch (err) {
    $('#view').innerHTML = `
      <div class="empty">
        <div style="font-size:15px;margin-bottom:8px"><strong>无法连接后端服务</strong></div>
        <div class="muted small">请先启动后端：<code>python backend/run.py</code></div>
        <div class="muted small" style="margin-top:8px">${escapeHtml(err.message || String(err))}</div>
      </div>`;
    handleError(err);
  }
}

init();

