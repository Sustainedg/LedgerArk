/* ============================================================
 * 视图：账户详情（一个账户的完整画像）。
 *
 * 入口是账户页那张卡片（整卡可点）—— 所以这里不做任何「选择账户」的控件，
 * 页面只回答一个问题：**这个账户里到底有什么**。
 * ============================================================ */
import { escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtDate, fmtMD, fmtMoney, fmtPrice, fmtQty, fmtSigned } from '../core/format.js';
import { navTo } from '../core/router.js';
import { ACCOUNT_OV, accById, accountType, groupById } from '../core/store.js';
import { securityKindLabel } from '../ui/form-controls.js';
import { txRow } from '../ui/tx-common.js';
import { SYS_ACC_HINT } from './accounts.js';

/* ============================================================
 * 十四、视图：账户详情
 * ------------------------------------------------------------
 * 一页四块，各回答一个具体问题：
 *   ① 余额构成   —— 里面有什么（逐币种现金 + 经由本账户买入的持仓）
 *   ② 本期账单   —— 这段时间花了多少（口径与对账页同源，逐币种不混币）
 *   ③ 最近流水   —— 最近动了什么
 *   ④ 对账记录   —— 上次对账结论对不对得上
 * 数据一次取齐（`GET /api/accounts/{id}/overview`），页面不做任何业务计算。
 * ============================================================ */
export function renderAccountDetail(view) {
  const d = ACCOUNT_OV;
  if (!d) {
    view.innerHTML = '<div class="empty">账户不存在或已被删除</div>';
    return;
  }
  const a = d.account;
  const t = accountType(a);
  const group = a.groupId ? groupById(a.groupId) : null;
  const base = d.baseCurrency;
  const totals = d.totals;
  const liab = d.isLiability;
  const curLabel = liab ? '欠款' : '余额';
  const moneyCls = liab ? 'liab' : '';
  const pct = v => `${(num(v) * 100).toFixed(1)}%`;

  const kpiValue = (label, value, sub, cls = '') => `
    <div class="kpi ${cls}">
      <div class="label">${label}</div>
      <div class="v">${value}</div>
      <div class="sub">${sub}</div>
    </div>`;

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px;align-items:flex-start;gap:14px">
      <div class="row" style="gap:12px;align-items:center;min-width:0">
        <a class="btn sm" href="#/accounts" data-nav="accounts">← 账户</a>
        <div class="acc-ico" style="background:${t ? t.clr : '#737b95'}">${a.icon || (t ? t.lbl[0] : '账')}</div>
        <div style="min-width:0">
          <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap">
            <strong style="font-size:18px;letter-spacing:-.2px">${escapeHtml(a.name)}</strong>
            <span class="badge">${escapeHtml(t ? t.lbl : a.type)}</span>
            ${group ? `<span class="chip"><span class="dot" style="background:${escapeHtml(group.color)}"></span>${escapeHtml(group.name)}</span>` : '<span class="chip">未分组</span>'}
            ${d.isWallet ? `<span class="badge accent">${totals.currencyCount} 个币种</span>` : ''}
            ${d.isSystem ? '<span class="badge">系统科目</span>' : ''}
            ${a.archived ? '<span class="badge warn">已归档</span>' : ''}
          </div>
          <div class="muted small" style="margin-top:5px">
            ${escapeHtml(d.cycle.label)} · 本期 ${fmtMD(d.cycle.start)} ~ ${fmtMD(d.cycle.end)}
            ${a.note ? ' · ' + escapeHtml(a.note) : ''}
          </div>
        </div>
      </div>
      <div class="row" style="gap:6px;flex-wrap:wrap;justify-content:flex-end">
        ${d.isSystem ? '' : `
          <button class="btn" data-act="quick-tx" data-id="${a.id}">记一笔</button>
          ${d.canReconcile ? `<button class="btn" data-act="recon" data-id="${a.id}">对账</button>` : ''}
          <button class="btn" data-act="edit-account" data-id="${a.id}">编辑</button>
          <button class="btn" data-act="archive-account" data-id="${a.id}">${a.archived ? '取消归档' : '归档'}</button>
          <button class="btn danger" data-act="del-account" data-id="${a.id}">删除</button>`}
      </div>
    </div>

    ${d.isSystem ? `<div class="notice" style="margin-bottom:14px">${escapeHtml(SYS_ACC_HINT[a.id] || '系统自动科目，由分录演算，不是用户持有的账户。')}</div>` : ''}

    <div class="grid grid-4" style="margin-bottom:16px">
      ${kpiValue(`折 ${escapeHtml(base)} 合计`, fmtBase(totals.totalBase, { sign: liab }), liab ? '全部币种折本位欠款' : '全部币种折本位', 'net')}
      ${kpiValue('其中 · 现金', fmtBase(totals.cashBase), `${totals.currencyCount} 个币种`)}
      ${kpiValue('其中 · 持仓', fmtBase(totals.holdingsBase), totals.holdingCount ? `${totals.holdingCount} 只标的（按市值）` : '本账户没有买入过标的')}
      ${kpiValue('本期流水', `${d.cycle.total.count} 笔`, `已核对 ${d.cycle.total.reconciledCount} / ${d.cycle.total.count}`)}
    </div>

    ${compositionHTML(d, { moneyCls, liab, pct })}

    ${cycleHTML(d)}

    <div class="card" style="margin-top:14px">
      <div class="card-h">
        <h3>最近流水</h3>
        <span class="muted small right">
          共 ${totals.transactionCount} 笔 · 只显示最近 ${d.recentTransactions.length} 笔
          ${d.scope.length === 1 && d.recentTransactions.length
            ? `<button class="btn sm ghost" data-act="acc-tx" data-id="${d.scope[0].id}" style="margin-left:6px">查看全部 →</button>`
            : ''}
        </span>
      </div>
      ${d.recentTransactions.length
        ? `<div class="list-card">${d.recentTransactions.map(x => txRow(x)).join('')}</div>`
        : '<div class="empty">这个账户还没有流水。点右上角「记一笔」开始记账。</div>'}
      ${d.scope.length > 1 ? `<div class="muted small" style="margin-top:10px">
        这是整户流水（${d.scope.map(s => escapeHtml(s.currency)).join(' / ')} 合并显示）。
        要只看某个币种，用下面「本期账单」里那一行的「n 笔 →」。
      </div>` : ''}
    </div>

    ${d.canReconcile ? reconHTML(d) : ''}
  `;
}

/** ① 余额构成：逐币种现金 + 经由本账户买入的持仓，折本位并给出占比。 */

function compositionHTML(d, ctx) {
  const { moneyCls, liab, pct } = ctx;
  const base = d.baseCurrency;
  const rows = d.assets.map(item => {
    const isCash = item.kind === 'cash';
    const name = isCash
      ? item.name
      : `${item.name} <span class="muted small">${escapeHtml(item.code)}</span>`;
    const kindBadge = isCash
      ? (item.isBase
        ? `<span class="badge accent">基准币</span>`
        : `<span class="badge">现金</span>`)
      : `<span class="badge buy">${escapeHtml(securityKindLabel(item.instrumentKind))}</span>`;
    const qtyCol = isCash
      ? `<span class="muted small">${escapeHtml(item.code)}</span>`
      : `${escapeHtml(fmtQty(item.qty))} <span class="muted small">@ ${escapeHtml(fmtPrice(item.price))}</span>`;
    return `<tr>
      <td><strong>${name}</strong></td>
      <td>${kindBadge}</td>
      <td class="num">${qtyCol}</td>
      <td class="num">${fmtMoney(item.kind === 'cash' ? item.amount : item.value, isCash ? item.code : base)}</td>
      <td class="num">${fmtBase(item.base)}</td>
      <td>
        <div class="share-cell">
          <div class="share-track"><span style="width:${Math.max(2, num(item.share) * 100).toFixed(1)}%"></span></div>
          <span class="muted small">${pct(item.share)}</span>
        </div>
      </td>
    </tr>`;
  }).join('');

  return `<div class="card" style="padding:0">
    <div class="card-h" style="padding:14px 16px 10px">
      <h3>${liab ? '欠款构成' : '资产构成'}</h3>
      <span class="muted small right">现金按原币金额 · 持仓按「数量 × 单价」折 ${escapeHtml(base)}</span>
    </div>
    ${d.assets.length ? `
      <div class="table-wrap" style="border:0;border-radius:0;background:transparent">
        <table class="table asset-table">
          <thead><tr>
            <th>项目</th><th>类型</th><th style="text-align:right">数量 / 币种</th>
            <th style="text-align:right">金额</th><th style="text-align:right">折 ${escapeHtml(base)}</th><th>占比</th>
          </tr></thead>
          <tbody>${rows}</tbody>
          <tfoot><tr>
            <td colspan="4"><strong>${liab ? '欠款合计' : '资产合计'}</strong></td>
            <td style="text-align:right"><strong class="${moneyCls}">${fmtBase(d.totals.totalBase)}</strong></td>
            <td class="muted small">现金 ${pct(d.totals.totalBase ? num(d.totals.cashBase) / num(d.totals.totalBase) : 0)}</td>
          </tr></tfoot>
        </table>
      </div>`
      : '<div class="empty" style="margin:16px">这个账户还没有余额，也没有买入过标的。</div>'}
    ${d.totals.holdingCount ? `<div class="muted small" style="padding:10px 16px 14px">
        持仓只有<strong>数量与市值</strong>：成本按标的全账本结转，拆分到单个账户就是第二套算法 ——
        成本与盈亏请去<a href="#/positions" data-nav="positions">持仓</a>页看。
      </div>` : ''}
  </div>`;
}

/** ② 本期账单：**逐币种**给期初 / 收入 / 支出 / 转账净额 / 期末。
 *
 *  为什么不先折本位再相加：转账与换币不是收支，把两个币种的数先折算再相加，
 *  得到的是一个银行账单上根本不存在的数。折本位只出现在合计行（期末余额）。
 */

function cycleHTML(d) {
  const base = d.baseCurrency;
  const body = d.cycle.rows.map(r => `<tr>
    <td><strong>${escapeHtml(r.currency)}</strong>${r.isBase ? ' <span class="badge accent">基准币</span>' : ''}</td>
    <td class="num">${fmtMoney(r.opening, r.currency)}</td>
    <td class="num inc">${fmtMoney(r.income, r.currency)}</td>
    <td class="num exp">${fmtMoney(r.expense, r.currency)}</td>
    <td class="num">${fmtSigned(r.transferNet, r.currency)}</td>
    <td class="num"><strong>${fmtMoney(r.closing, r.currency)}</strong></td>
    <td class="muted small nowrap">${r.count} 笔
      ${r.count ? `<button class="btn sm ghost" data-act="acc-tx" data-id="${r.accountId}" style="padding:1px 6px;font-size:11.5px">查看 →</button>` : ''}
      <br>已核对 ${r.reconciledCount}</td>
  </tr>`).join('');

  return `<div class="card" style="padding:0;margin-top:14px">
    <div class="card-h" style="padding:14px 16px 10px">
      <h3>本期账单 ${escapeHtml(d.cycle.label)}</h3>
      <span class="muted small right">${fmtDate(d.cycle.start)} ~ ${fmtDate(d.cycle.end)}</span>
    </div>
    <div class="table-wrap" style="border:0;border-radius:0;background:transparent">
      <table class="table asset-table">
        <thead><tr>
          <th>币种</th><th style="text-align:right">期初</th>
          <th style="text-align:right">收入</th><th style="text-align:right">支出</th>
          <th style="text-align:right">转账净额</th><th style="text-align:right">期末</th><th>流水</th>
        </tr></thead>
        <tbody>${body}</tbody>
        <tfoot><tr>
          <td colspan="5" class="muted small">期末余额折 ${escapeHtml(base)}（各币种分别折算后相加）</td>
          <td style="text-align:right"><strong>${fmtBase(d.cycle.total.closingBase)}</strong></td>
          <td class="muted small">共 ${d.cycle.total.count} 笔</td>
        </tr></tfoot>
      </table>
    </div>
    <div class="muted small" style="padding:10px 16px 14px">
      只算收入与支出；转账 / 换币 / 买卖对资金账户的影响记在「转账净额」里，不算收支 ——
      与<a href="#/accounts" data-nav="accounts">账户</a>卡片和统计页同一口径。
    </div>
  </div>`;
}

/** ④ 对账记录：这个账户（整户）最近几次对账的结论。 */

function reconHTML(d) {
  if (!d.reconciliations.length) {
    return `<div class="card" style="margin-top:14px">
      <div class="card-h"><h3>对账记录</h3><span class="muted small right">共 0 条</span></div>
      <div class="empty">还没有对账记录。点上方「对账」逐笔核对本期流水，留下一条结论。</div>
    </div>`;
  }
  /* 对账记录挂在**具体那条币种科目**上（钱包是把每个币种各对一次），
     所以金额的币种要按记录自己的 accountId 查 —— 拿主币种一刀切，
     多币种账户的第二条记录就会显示成「港币余额配 ¥ 符号」。 */
  const curOf = r => {
    const owner = accById(r.accountId);
    return ((owner && owner.currency) || d.account.currency || d.baseCurrency);
  };
  const rows = d.reconciliations.map(r => {
    const c = curOf(r);
    const status = r.status === 'balanced' ? '<span class="badge success">已平账</span>'
      : r.status === 'adjusted' ? '<span class="badge info">已调整</span>'
        : '<span class="badge warn">有差异</span>';
    return `<tr>
      <td>${fmtDate(r.date)}</td>
      <td class="num">${fmtMoney(r.systemBalance, c)}</td>
      <td class="num">${fmtMoney(r.statementBalance, c)}</td>
      <td class="num ${num(r.diff) < 0 ? 'exp' : 'inc'}"><strong>${fmtSigned(r.diff, c)}</strong></td>
      <td>${status}</td>
      <td class="muted small">${escapeHtml(r.note || '')}</td>
    </tr>`;
  }).join('');
  return `<div class="card" style="padding:0;margin-top:14px">
    <div class="card-h" style="padding:14px 16px 10px">
      <h3>对账记录</h3>
      <span class="muted small right">最近 ${d.reconciliations.length} 条 · 金额按各自币种</span>
    </div>
    <div class="table-wrap" style="border:0;border-radius:0;background:transparent">
      <table class="table">
        <thead><tr><th>对账日</th><th style="text-align:right">系统账面</th><th style="text-align:right">对账单</th><th style="text-align:right">差异</th><th>状态</th><th>备注</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  </div>`;
}

/** 整卡点击的落点：账户详情页。`onRouteEvent` 之外的入口只有这一个。 */

export async function openAccountDetail(accountId) {
  await navTo('account', { account: { accountId } });
}
