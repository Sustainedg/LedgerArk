/* ============================================================
 * 视图：账户详情（一个账户的完整画像）。
 *
 * 入口是账户页那张卡片（整卡可点）—— 所以这里不做任何「选择账户」的控件，
 * 页面只回答一个问题：**这个账户里到底有什么**。
 * ============================================================ */
import { escapeHtml, num } from '../core/dom.js';
import { fmtAmount, fmtBase, fmtDate, fmtMD, fmtMoney, fmtPrice, fmtQty, fmtSigned } from '../core/format.js';
import { navTo } from '../core/router.js';
import { ACCOUNT_OV, accById, accountType, groupById, moduleEnabled } from '../core/store.js';
import { txRow } from '../ui/tx-common.js';
import { SYS_ACC_HINT } from './accounts.js';

/* ============================================================
 * 十四、视图：账户详情
 * ------------------------------------------------------------
 * 一页四块，各回答一个具体问题：
 *   ① 资产构成   —— 里面有什么（逐币种现金 + 经由本账户买入的持仓，**按资产类型归组**）
 *   ② 本期账单   —— 这段时间花了多少（口径与对账页同源，逐币种不混币）
 *   ③ 最近流水   —— 最近动了什么
 *   ④ 对账记录   —— 上次对账结论对不对得上
 * 数据一次取齐（`GET /api/accounts/{id}/overview`），页面不做任何业务计算 ——
 * 连「每一类资产占多少」都是后端算好放进 `assetGroups` 的。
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

/** ① 资产构成：明细按**资产类型**归组（后端 `assetGroups`），组头给这一类的小计与占比。
 *
 *  四列（数量 / 价格 / 本币价值 / 折本位）其实是**同一套算法**：`数量 × 价格 = 本币价值`，
 *  再折本位。差别只在「价格」是什么：
 *
 *  * **现金** —— 货币就是「价格为 1 的标的」，所以数量 = 原币金额、价格恒为 1、
 *    本币价值 = 原币金额（带该币种符号），折本位才是它换成本位币后的值；
 *  * **持仓** —— 数量是股 / 份数，价格是单价，而单价**隐含以本位币计价**，
 *    所以本币价值与折本位同值。这不是重复显示，是这个模型的事实（见 `domain/balances`）。
 *
 *  「类型」列恒按**资产类型**给：本位币（CNY 是本位币时的 CNY 那行）依然是「现金」——
 *  「基准币」是币种在折本位时的**角色**，不是一种资产类型；把它当成类型，
 *  同一个币种会因为改了本位币设置就在这张表里换一个身份，而钱的性质一点没变。
 *  基准币只作为「项目」列里一个弱化标记保留。
 */

function compositionHTML(d, ctx) {
  const { moneyCls, liab, pct } = ctx;
  const base = d.baseCurrency;
  const groups = d.assetGroups || [];
  /* 关停投资模块时投资页根本不存在，那句「去投资页看」就成了死链（点了落回总览）。
     四道闸管的是菜单 / 路由 / 设置标签，这种**写在别处的入口**同样得跟着关。 */
  const holdingHint = moduleEnabled('investment')
    ? '成本与盈亏请去 <a href="#/investment" data-nav="investment">投资</a> 页看。'
    : '成本与盈亏可在「设置 · 凭证」里按科目核对。';

  const shareCell = share => `
    <div class="share-cell">
      <div class="share-track"><span style="width:${Math.max(2, num(share) * 100).toFixed(1)}%"></span></div>
      <span class="muted small">${pct(share)}</span>
    </div>`;

  const rowHTML = (item, gi) => {
    const isCash = item.kind === 'cash';
    const name = `${escapeHtml(item.name)} <span class="muted small">${escapeHtml(item.code)}</span>`
      + (item.isBase ? ' <span class="muted small">基准币</span>' : '');
    const kindBadge = isCash
      ? `<span class="badge">${escapeHtml(item.typeLabel || '现金')}</span>`
      : `<span class="badge buy">${escapeHtml(item.typeLabel || item.instrumentKind || '标的')}</span>`;
    /* 数量只给数字、不拼符号：符号由「本币价值」那一列承担。 */
    const qtyCol = isCash ? escapeHtml(fmtAmount(item.amount)) : escapeHtml(fmtQty(item.qty));
    /* 价格：货币恒为 1（它就是「价格为 1 的标的」）；标的单价隐含以本位币计价。 */
    const priceCol = escapeHtml(isCash ? '1' : fmtPrice(item.price));
    const valueCol = fmtMoney(isCash ? item.amount : item.value, isCash ? item.code : base);
    return `<tr data-asset-item="${gi}">
      <td><strong>${name}</strong></td>
      <td>${kindBadge}</td>
      <td class="num">${qtyCol}</td>
      <td class="num muted">${priceCol}</td>
      <td class="num">${valueCol}</td>
      <td class="num">${fmtBase(item.base)}</td>
      <td>${shareCell(item.share)}</td>
    </tr>`;
  };

  const groupHTML = (g, gi) => {
    const items = g.items || [];
    /* 现金组数「几个币种」，标的组数「几只标的」—— 量词取自明细行自己的 kind，
       不在前端另建一张「类型 → 量词」的映射表（加一种标的类型就会漏一处）。 */
    const noun = (items[0] || {}).kind === 'cash' ? `${g.count} 个币种` : `${g.count} 只标的`;
    return `<tr class="grp-row" data-act="toggle-asset-group" data-id="${gi}">
      <td colspan="5"><span class="chev">▾</span><strong>${escapeHtml(g.label)}</strong> <span class="muted small">${noun}</span></td>
      <td class="num"><strong>${fmtBase(g.base)}</strong></td>
      <td>${shareCell(g.share)}</td>
    </tr>${items.map(item => rowHTML(item, gi)).join('')}`;
  };

  return `<div class="card" style="padding:0">
    <div class="card-h" style="padding:14px 16px 10px">
      <h3>${liab ? '欠款构成' : '资产构成'}</h3>
      <span class="muted small right">按资产类型归组 · 数量 × 价格 = 本币价值，折 ${escapeHtml(base)}</span>
    </div>
    ${groups.length ? `
      <div class="table-wrap" style="border:0;border-radius:0;background:transparent">
        <table class="table asset-table">
          <thead><tr>
            <th>项目</th><th>类型</th>
            <th style="text-align:right">数量</th><th style="text-align:right">价格</th>
            <th style="text-align:right">本币价值</th>
            <th style="text-align:right">折 ${escapeHtml(base)}</th><th>占比</th>
          </tr></thead>
          <tbody>${groups.map((g, i) => groupHTML(g, i)).join('')}</tbody>
          <tfoot><tr>
            <td colspan="5"><strong>${liab ? '欠款合计' : '资产合计'}</strong></td>
            <td style="text-align:right"><strong class="${moneyCls}">${fmtBase(d.totals.totalBase)}</strong></td>
            <td class="muted small">现金 ${pct(d.totals.totalBase ? num(d.totals.cashBase) / num(d.totals.totalBase) : 0)}</td>
          </tr></tfoot>
        </table>
      </div>
      <div class="muted small" style="padding:10px 16px 14px;display:grid;gap:5px">
        <div>现金的「价格」恒为 1 —— 货币就是「价格为 1 的标的」，所以数量 = 本币价值（原币金额），
          折 ${escapeHtml(base)} 才是它换成本位币后的值。</div>
        ${d.totals.holdingCount ? `<div>持仓的单价隐含以 ${escapeHtml(base)} 计价，「本币价值」与「折 ${escapeHtml(base)}」因此同值；
          而且这里只有<strong>数量与市值</strong>：成本按标的全账本结转，拆分到单个账户就是第二套算法 ——
          ${holdingHint}</div>` : ''}
      </div>`
      : '<div class="empty" style="margin:16px">这个账户还没有余额，也没有买入过标的。</div>'}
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
      与<a href="#/accounts" data-nav="accounts">账户</a>卡片同一口径。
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
    /* 差异列用 `pos` / `neg`，**不是** `inc` / `exp`：差异为正是「账面比对账单宽」，
       不是「收入」。用收支类名就会跟着「外观 → 收入 / 支出颜色」一起翻转，
       在红收绿支下变成「正差异 = 红」这种读不懂的状态。 */
    return `<tr>
      <td>${fmtDate(r.date)}</td>
      <td class="num">${fmtMoney(r.systemBalance, c)}</td>
      <td class="num">${fmtMoney(r.statementBalance, c)}</td>
      <td class="num ${num(r.diff) < 0 ? 'neg' : 'pos'}"><strong>${fmtSigned(r.diff, c)}</strong></td>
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
