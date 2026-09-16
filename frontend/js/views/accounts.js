/* ============================================================
 * 视图：账户（只列资金账户，持仓科目不在此）。
 *
 * 出的是**钱包**：一个真实世界账户一张卡（哪怕它在账上是好几个币种科目）。
 * 卡上把每个币种各列一行、右上角给折本位合计 —— 底层 N 条科目、界面一张卡。
 *
 * **整卡可点**（`data-acc-open`）→ 该账户的详情页（`#/account/<id>`）；
 * 卡内按钮走 `data-act`，不会连带跳页（见 `actions.js` 的 click 委托）。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtMD, fmtMoney, fmtSigned } from '../core/format.js';
import {
    DB,
    accountBalance,
    accountCycle,
    accountType,
    groupById,
    isAccountRow,
    isLiability,
    isSystemAcc,
    isWalletAcc,
    rowBaseTotal,
    toBase,
    walletChildrenOf,
} from '../core/store.js';

/* ============================================================
 * 九、视图：账户
 * ============================================================ */
export function renderAccounts(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:12px;gap:14px;align-items:flex-start">
      <div class="muted small" style="max-width:56ch">
        一个真实账户一张卡：多币种各占一行，折本位合计在金额区顶部。
        <strong>点卡片</strong>进入该账户的完整页面（资产构成 / 本期账单 / 最近流水 / 对账记录）。
      </div>
      <div class="row" style="gap:8px;flex:0 0 auto">
        <button class="btn" data-act="manage-groups"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7h18M3 12h18M3 17h18"/></svg>管理分组</button>
        <button class="btn" data-act="manage-currencies"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 1v22M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>汇率设置</button>
        <button class="btn primary" data-act="new-account"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 5v14M5 12h14"/></svg>新增账户</button>
      </div>
    </div>

    ${netWorthStripHTML()}

    <div class="card" style="margin-bottom:14px;padding:14px 16px">
      <div class="between" style="margin-bottom:10px">
        <strong style="font-size:13.5px">汇率（兑基准币种 ${escapeHtml(DB.settings.baseCurrency)}）</strong>
        <span class="muted small">在「设置 · 币种与汇率」中可批量调整</span>
      </div>
      <div class="rate-strip">
        ${DB.currencies.map(c => `
          <div class="rate-cell ${c.code === DB.settings.baseCurrency ? 'is-base' : ''}">
            <div class="rate-code"><strong>${escapeHtml(c.code)}</strong>
              ${c.code === DB.settings.baseCurrency ? '<span class="badge accent">基准</span>' : ''}</div>
            <div class="rate-val num">${escapeHtml(c.symbol)} ${num(c.rate).toFixed(4)}</div>
          </div>
        `).join('')}
      </div>
    </div>

    <div id="acc-list"></div>
  `;
  renderAccountList();
}

/**
 * 页头那一条「总资产 / 总负债 / 净资产」。
 *
 * 数字直接取后端算好的 `DB.netWorth`（与总览页同一个口径），**不在这里汇总卡片** ——
 * 卡片口径是「折本位余额之和」，与净资产口径（含持仓市值）本来就不是一回事，
 * 两处各算一遍就会有两个「总资产」，而用户只会相信其中一个。
 */
function netWorthStripHTML() {
  const nw = DB.netWorth || {};
  const base = DB.settings.baseCurrency;
  return `<div class="acc-strip">
    <div class="acc-strip-item">
      <span class="k">总资产</span>
      <span class="v num">${fmtBase(num(nw.assets))}</span>
      <span class="muted small">含持仓市值</span>
    </div>
    <div class="acc-strip-item">
      <span class="k">总负债</span>
      <span class="v num liab">${fmtBase(num(nw.liab))}</span>
      <span class="muted small">信用卡 / 贷款 / 花呗</span>
    </div>
    <div class="acc-strip-item">
      <span class="k">净资产</span>
      <span class="v num grad">${fmtBase(num(nw.net))}</span>
      <span class="muted small">折 ${escapeHtml(base)} · 与总览页同口径</span>
    </div>
  </div>`;
}

export function renderAccountList() {
  const wrap = $('#acc-list');
  if (!wrap) return;
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  let html = '';
  const rowsAll = DB.accounts.filter(a => !a.archived && isAccountRow(a));

  const groupBlock = (g, rows) => {
    const sum = rows.reduce((acc, r) => acc + rowBaseTotal(r), 0);
    const hasLiab = rows.some(r => isLiability(r));
    return `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:${g.color}"></span>
        <strong>${escapeHtml(g.name)}</strong>
        <span class="muted small">${rows.length} 个账户${hasLiab ? ' · 含负债' : ''}</span>
        <span class="right group-sum"><span class="muted small">合计</span>
          <strong class="num">${fmtBase(sum, { sign: sum < 0 })}</strong></span>
      </summary>
      <div class="acc-grid">${rows.map(cardOf).join('')}</div>
    </div>`;
  };

  for (const g of groups) {
    const rows = rowsAll.filter(r => r.groupId === g.id);
    if (!rows.length) continue;
    html += groupBlock(g, rows);
  }
  const loose = rowsAll.filter(r => !r.groupId);
  if (loose.length) {
    const sum = loose.reduce((acc, r) => acc + rowBaseTotal(r), 0);
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:#737b95"></span>
        <strong>未分组</strong>
        <span class="muted small">${loose.length} 个账户</span>
        <span class="right group-sum"><span class="muted small">合计</span>
          <strong class="num">${fmtBase(sum, { sign: sum < 0 })}</strong></span>
      </summary>
      <div class="acc-grid">${loose.map(cardOf).join('')}</div>
    </div>`;
  }
  /* 系统科目单独成组：它们是分录的对手方（余额由分录反推），
     不是用户持有的账户，因此**不计入任何余额合计**，也不给编辑 / 对账入口，
     卡片本身也不可点 —— 没有「详情」可看。 */
  const sysAccs = DB.accounts.filter(a => isSystemAcc(a) && !a.archived);
  if (sysAccs.length) {
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:#6b7280"></span>
        <strong>系统科目</strong>
        <span class="muted small">${sysAccs.length} 个 · 分录对手方</span>
        <span class="right muted small">不计入净资产</span>
      </summary>
      <div class="acc-grid">${sysAccs.map(cardOf).join('')}</div>
    </div>`;
  }
  /* 归档同样只出「整户」：钱包归档时后端会把它的币种科目一起归档，
     一行就是一张卡，不会出现「一个账户归一次档要归好几张」的观感。 */
  const archived = DB.accounts.filter(a => a.archived && (isAccountRow(a) || isSystemAcc(a)));
  if (archived.length) {
    html += `<details>
      <summary class="muted small" style="padding:6px 0">已归档账户（${archived.length}）</summary>
      <div class="acc-grid">${archived.map(cardOf).join('')}</div>
    </details>`;
  }
  if (!html) html = `<div class="empty">还没有任何账户，<a data-act="new-account" style="cursor:pointer">立即新增</a></div>`;
  wrap.innerHTML = html;
}

/** 一行 = 一个账户。 */
export const cardOf = a => accountCardHTML(a);

/** 一个记账主体在库里的**若干条科目腿**：钱包是它的币种子科目，其余账户就是自己。
 *
 *  卡片上「各币种各一行」与「折本位合计」都从这里长出来 —— 只此一处，
 *  免得「合计」和「逐行」用了两份不同的取数逻辑（那正是对不上账的经典起点）。
 */
function legsOf(a) {
  const kids = isWalletAcc(a) ? walletChildrenOf(a.id) : [a];
  return kids.map(k => {
    const balance = accountBalance(k.id);
    return { id: k.id, currency: k.currency, balance, base: toBase(balance, k.currency) };
  });
}

/** 卡内「记一笔 / 对账」落在哪条腿上：优先基准币，否则第一条。
 *  多币种账户在这个按钮上只能选一条腿，选完弹窗里还能再改账户 —— 默认给最常用的那条。 */
const primaryLeg = (legs, a) =>
  legs.find(l => l.currency === DB.settings.baseCurrency) || legs[0]
  || { id: a.id, currency: a.currency, balance: 0, base: 0 };

/** 账户卡片。三种形态（钱包 / 单币种账户 / 系统科目）共用一个骨架：
 *  抬头（图标 + 名称 + 操作）→ 金额区 → 状态行 → 动作行。
 *  骨架相同是关键 —— 一张卡与另一张卡的同一块信息落在同一行，扫一眼就能横向比较。 */
export function accountCardHTML(a) {
  const t = accountType(a);
  const sys = isSystemAcc(a);
  const liab = isLiability(a);
  const wallet = isWalletAcc(a);
  const legs = legsOf(a);
  const totalBase = legs.reduce((s, l) => s + l.base, 0);
  const multi = legs.length > 1;
  const primary = primaryLeg(legs, a);
  const cycle = accountCycle(a);
  const group = a.groupId ? groupById(a.groupId) : null;
  const baseCur = DB.settings.baseCurrency;

  const legIds = new Set(legs.map(l => l.id));
  const recons = (DB.reconciliations || [])
    .filter(r => legIds.has(r.accountId))
    .sort((x, y) => String(y.date).localeCompare(String(x.date)));
  const lastRecon = recons[0];
  const diffRecon = recons.find(r => r.status === 'diff');

  const subParts = [
    t ? t.lbl : a.type,
    multi ? `${legs.length} 个币种` : '',
    group ? group.name : '未分组',
  ].filter(Boolean);

  const head = `<div class="acc-head">
    <div class="acc-ico" style="background:${t ? t.clr : '#737b95'}">${a.icon || (t ? t.lbl[0] : '账')}</div>
    <div class="acc-id">
      <div class="name">${escapeHtml(a.name)}</div>
      <div class="sub">${escapeHtml(subParts.join(' · '))}</div>
    </div>
    ${sys ? '' : `<div class="acc-tools">
      <button class="iconbtn" data-act="edit-account" data-id="${a.id}" title="编辑账户"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="archive-account" data-id="${a.id}" title="${a.archived ? '取消归档' : '归档'}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 8v13H3V8M1 3h22v5H1zM10 12h4"/></svg></button>
      <button class="iconbtn" data-act="del-account" data-id="${a.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>`}
  </div>`;

  /* 金额区：**只有一个主数字**。多币种时主数字是「折本位合计」、明细是各币种；
     单币种时主数字就是那一笔原币余额（折本位只在不是基准币时作为副行出现）。
     之所以不做成「左侧原币 + 右侧合计」两张并列的数字：单币种下它们是同一个数，
     并排显示两张一样的金额，正是原先那张卡看起来最不协调的地方。 */
  let money;
  if (!legs.length) {
    money = `<div class="acc-total"><span class="k">${liab ? '欠款' : '余额'}</span>
      <span class="v bal total" data-acc-total>${fmtMoney(0, a.currency)}</span></div>`;
  } else if (multi) {
    money = `<div class="acc-total">
        <span class="k">折 ${escapeHtml(baseCur)} 合计</span>
        <span class="v bal total ${liab ? 'liab' : ''}" data-acc-total>${fmtBase(totalBase, { sign: liab })}</span>
      </div>
      <div class="acc-legs">
        ${legs.map(l => `<div class="leg">
          <span class="leg-cur">${escapeHtml(l.currency)}</span>
          <span class="leg-amt num ${l.balance < 0 ? 'neg' : ''}">${fmtMoney(l.balance, l.currency)}</span>
          ${l.currency === baseCur ? '' : `<span class="muted small num">≈ ${fmtBase(l.base)}</span>`}
        </div>`).join('')}
      </div>`;
  } else {
    const l = legs[0];
    money = `<div class="acc-total">
      <span class="k">${liab ? '欠款' : '余额'}（${escapeHtml(l.currency)}）</span>
      <span class="v bal total ${l.balance < 0 ? 'neg' : ''}" data-acc-total>${fmtMoney(l.balance, l.currency)}</span>
      ${l.currency === baseCur ? '' : `<span class="muted small num">≈ ${fmtBase(l.base)}</span>`}
    </div>`;
  }

  /* 状态行：账单周期 + 对账结论。全是徽标，**同一行**，不再散落成「右下角两个口径」。 */
  const meta = `<div class="acc-meta">
    <span class="badge">${escapeHtml(cycle ? cycle.label : '每月 1 日 → 月底')}</span>
    ${cycle ? `<span class="muted small">本期 ${fmtMD(cycle.start)} ~ ${fmtMD(cycle.end)}</span>` : ''}
    ${diffRecon
      ? `<span class="badge warn">对账差异 ${fmtSigned(diffRecon.diff, primary ? primary.currency : a.currency)}</span>`
      : lastRecon
        ? `<span class="badge success">上次对账 ${fmtMD(lastRecon.date)}</span>`
        : '<span class="badge">尚未对账</span>'}
  </div>`;

  const foot = sys
    ? `<div class="acc-foot muted small">${escapeHtml(SYS_ACC_HINT[a.id] || '系统自动科目，由分录演算')}</div>`
    : `<div class="acc-foot">
        <button class="btn sm" data-act="quick-tx" data-id="${primary.id}">记一笔</button>
        <button class="btn sm" data-act="recon" data-id="${primary.id}">对账</button>
        <button class="btn sm ghost" data-act="acc-detail" data-id="${a.id}">详情 →</button>
      </div>`;

  const attrs = sys
    ? `data-acc-id="${a.id}"`
    : `data-acc-id="${a.id}" data-acc-open="${a.id}" role="button" tabindex="0" title="查看 ${escapeHtml(a.name)} 的完整信息"`;

  return `<div class="acc-card ${liab ? 'is-liab' : ''} ${sys ? 'is-sys' : ''}" ${wallet ? `data-wallet="${a.id}"` : ''} ${attrs}>
    ${head}
    <div class="acc-money">${money}</div>
    ${sys ? '' : meta}
    ${foot}
  </div>`;
}

/** 四个系统科目的余额含义（正 / 负都按「科目余额方向」显示）。 */

export const SYS_ACC_HINT = {
  gl_income: '累计收入汇总 · 贷方余额，已计入总览与统计的收入',
  gl_expense: '累计支出汇总 · 借方余额，已计入总览与统计的支出',
  gl_fx: '累计已实现汇兑损益 · 正 = 净收益，负 = 净损失',
  gl_equity: '各账户期初余额的对方科目（净资产里的自有部分）',
};
