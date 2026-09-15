/* ============================================================
 * 视图：账户（只列资金账户，持仓科目不在此）。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtMD, fmtMoney, fmtSigned } from '../core/format.js';
import {
    DB,
    accountBalance,
    accountCycle,
    accountType,
    isFundingAcc,
    isLiability,
    isSystemAcc,
    toBase,
  } from '../core/store.js';

/* ============================================================
 * 九、视图：账户
 * ============================================================ */
export function renderAccounts(view) {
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

export function renderAccountList() {
  const wrap = $('#acc-list');
  if (!wrap) return;
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  let html = '';
  for (const g of groups) {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived && isFundingAcc(a));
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
  const ungrouped = DB.accounts.filter(a => !a.groupId && !a.archived && isFundingAcc(a));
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
  /* 系统科目单独成组：它们是分录的对手方（余额由分录反推），
     不是用户持有的账户，因此**不计入任何余额合计**，也不给编辑 / 对账入口。 */
  const sysAccs = DB.accounts.filter(a => isSystemAcc(a) && !a.archived);
  if (sysAccs.length) {
    html += `<div class="group-detail" open>
      <summary>
        <span class="bar" style="background:#6b7280"></span>
        <strong>系统科目</strong>
        <span class="muted small">${sysAccs.length} 个 · 分录对手方</span>
        <span class="right muted small">不计入净资产</span>
      </summary>
      <div class="grid grid-3" style="padding:8px 0 16px">${sysAccs.map(accCardHTML).join('')}</div>
    </div>`;
  }
  const archived = DB.accounts.filter(a => a.archived && (isFundingAcc(a) || isSystemAcc(a)));
  if (archived.length) {
    html += `<details>
      <summary class="muted small" style="padding:6px 0">已归档账户（${archived.length}）</summary>
      <div class="grid grid-3">${archived.map(accCardHTML).join('')}</div>
    </details>`;
  }
  if (!html) html = `<div class="empty">还没有任何账户，<a data-act="new-account" style="cursor:pointer">立即新增</a></div>`;
  wrap.innerHTML = html;
}

export function accCardHTML(a) {
  const bal = accountBalance(a.id);
  const t = accountType(a);
  const isSys = !!a.isSystem;
  const isFore = a.currency !== DB.settings.baseCurrency;
  const baseBal = toBase(bal, a.currency);
  const lastRecon = DB.reconciliations.filter(r => r.accountId === a.id).sort((x, y) => y.date.localeCompare(x.date))[0];
  const cur = accountCycle(a);
  const cycleLabel = cur ? cur.label : '每月 1 日 → 月底';
  if (isSys) { return sysAccCardHTML(a, bal, t); }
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

/** 四个系统科目的余额含义（正 / 负都按「科目余额方向」显示）。 */

export const SYS_ACC_HINT = {
  gl_income: '累计收入汇总 · 贷方余额，已计入总览与统计的收入',
  gl_expense: '累计支出汇总 · 借方余额，已计入总览与统计的支出',
  gl_fx: '累计已实现汇兑损益 · 正 = 净收益，负 = 净损失',
  gl_equity: '各账户期初余额的对方科目（净资产里的自有部分）',
};

/** 系统科目卡片：只读。它们是分录对手方，不给编辑 / 归档 / 对账 / 记一笔入口。 */

export function sysAccCardHTML(a, bal, t) {
  const isFore = a.currency !== DB.settings.baseCurrency;
  const hint = SYS_ACC_HINT[a.id] || '系统自动科目，由分录演算';
  return `<div class="acc-card">
    <div class="head">
      <div class="acc-ico" style="background:${t ? t.clr : '#6b7280'}">${a.icon || (t ? t.lbl[0] : '系')}</div>
      <div style="min-width:0;flex:1">
        <div class="name">${escapeHtml(a.name)}</div>
        <div class="sub">${t ? t.lbl : a.type} · ${a.currency}</div>
        <div class="muted small" style="margin-top:3px">
          <span class="badge" style="font-size:10.5px;padding:1px 7px">系统科目</span>
        </div>
      </div>
    </div>
    <div class="between" style="align-items:flex-end">
      <div>
        <div class="muted small">余额${isFore ? `（${a.currency}）` : ''}</div>
        <div class="bal ${bal < 0 ? 'neg' : ''}">${fmtMoney(bal, a.currency)}</div>
        ${isFore ? `<div class="meta">≈ ${fmtBase(toBase(bal, a.currency))}</div>` : ''}
      </div>
    </div>
    <div class="muted small" style="margin-top:10px;line-height:1.5">${escapeHtml(hint)}</div>
  </div>`;
}
