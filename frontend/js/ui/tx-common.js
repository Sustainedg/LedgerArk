/* ============================================================
 * 流水行的通用片段：标题、徽标、金额、一行 HTML。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import {
    fmtBase,
    fmtDate,
    fmtDateTime,
    fmtMoney,
    fmtPrice,
    fmtQty,
    fxPnlTag,
  } from '../core/format.js';
import {
    DB,
    META,
    TRASH_SEL,
    accById,
    curByCode,
    partyById,
    tagById,
    toBase,
  } from '../core/store.js';
import { instrumentKindLabel, kindBadge } from '../ui/form-controls.js';
import { selSet } from '../ui/selection.js';

export function txTitle(t) {
  const party = partyById(t.partyId);
  const to = accById(t.toAccountId);
  const catLabel = ((META.categories[t.type === 'expense' ? 'expense' : 'income']) || [])
    .find(c => c.v === t.category)?.lbl || t.category;
  if (t.type === 'exchange') {
    return party ? party.name : `${t.currency} → ${to ? to.currency : '—'}`;
  }
  if (t.type === 'buy' || t.type === 'sell') {
    /* 标的是用户自己选的那个（`instrument`），不再是「另一条腿账户的币种」——
       持仓科目已经不下发到前端了，后端也不再暴露它的 id。 */
    const code = t.instrument || '';
    const insName = code ? (curByCode(code).name || code) : '';
    return party ? party.name : `${t.type === 'buy' ? '买入' : '卖出'}${insName ? ' ' + insName : ''}`;
  }
  return party ? party.name : catLabel;
}

/** 流水标题右侧的徽标：核对状态 + 交易类型 + **标的类型** + 标签。
 *
 *  `t.kind` 是**流水上冗余的标的类型快照**（买入/卖出记标的的类型，收入/支出/
 *  转账/兑币这些现金类变动一律 `currency`）。它不在渲染时回查 `curByCode()`
 *  ——那样改一次标的类型会把历史流水的归类一起改写。
 *  中文名走 `instrumentKindLabel`（后端 `META.instrumentKinds` 下发），
 *  因此用户在设置页新增一种类型，这里也能显示对。 */

export function txBadges(t) {
  const tags = (t.tagIds || []).map(id => tagById(id)).filter(Boolean);
  return `
    ${t.reconciledAt ? '<span class="badge success">已核对</span>' : ''}
    ${t.type === 'transfer' ? '<span class="badge info">转账</span>' : ''}
    ${t.type === 'exchange' ? '<span class="badge fx">兑币</span>' : ''}
    ${t.type === 'buy' ? '<span class="badge buy">买入</span>' : ''}
    ${t.type === 'sell' ? '<span class="badge sell">卖出</span>' : ''}
    ${t.kind ? `<span class="badge ${kindBadge(t.kind)}">${escapeHtml(instrumentKindLabel(t.kind))}</span>` : ''}
    ${t.installmentId ? '<span class="badge liab">分期</span>' : ''}
    ${tags.slice(0, 3).map(tg => `<span class="chip"><span class="dot" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}`;
}

/** 流水行的副信息：日期 · 账户（→ 对方账户）· 备注。
 *
 *  买卖只显示**资金账户**（``fundAccountId``）：库里那两条腿的另一条是后端
 *  按标的自动维护的持仓科目，它不在 ``DB.accounts`` 里 —— 拿 ``accountId``
 *  去查会得到 undefined，界面上就会凭空出现一个「—」。 */

export function txMetaText(t) {
  const isFx = t.type === 'exchange';
  const isTrade = t.type === 'buy' || t.type === 'sell';
  const acc = accById(isTrade ? t.fundAccountId : t.accountId);
  const to = accById(t.toAccountId);
  return `${fmtDate(t.date)} · ${escapeHtml(acc ? acc.name : '—')}`
    + ((t.type === 'transfer' || isFx) ? ` → ${escapeHtml(to ? to.name : '—')}` : '')
    + (isTrade ? ` · ${escapeHtml(t.instrument || '—')} ${escapeHtml(fmtQty(t.qty))} 份 @ ${escapeHtml(fmtPrice(t.price))}` : '')
    + (t.note ? ' · ' + escapeHtml(t.note) : '');
}

/** 流水行右侧金额块（含折本位币与兑币汇兑损益标记）。
    流水页与回收站共用，保证同一笔流水在两处的数字呈现完全一致。 */

export function txAmountHTML(t) {
  const to = accById(t.toAccountId);
  const isFx = t.type === 'exchange';
  const isTrade = t.type === 'buy' || t.type === 'sell';
  const amt = num(t.amount);
  const sign = t.type === 'expense' ? '-' : t.type === 'income' ? '+' : '';
  const fxAmount = `${fmtMoney(amt, t.currency)} → ${fmtMoney(num(t.toAmount), to ? to.currency : '')}`;
  /* 买卖的金额腿是资金账户的币种（``t.currency``），数量腿的单位是标的自身 ——
     两者币种不同时数字不能相加，所以分开写：`数量 标的 · 金额`。 */
  const tradeAmount = isTrade
    ? `${escapeHtml(fmtQty(t.qty))} ${escapeHtml(t.instrument || '')} · ${fmtMoney(amt, t.currency)}`
    : '';

  return `<div style="text-align:right">
      ${isFx
        ? `<div class="amt">${fxAmount}</div>`
        : isTrade
        ? `<div class="amt ${t.type === 'buy' ? 'exp' : 'inc'}">${tradeAmount}</div>`
        : `<div class="amt ${t.type === 'expense' ? 'exp' : t.type === 'income' ? 'inc' : ''}">${sign}${fmtMoney(amt, t.currency).replace('-', '')}</div>`}
      ${t.currency !== DB.settings.baseCurrency
        ? `<div class="muted small">≈ ${fmtBase(num(t.baseAmount) || toBase(amt, t.currency))}</div>`
        : ''}
      ${isFx && num(t.fxAmount) ? `<div style="margin-top:2px">${fxPnlTag(t.fxAmount)}</div>` : ''}
    </div>`;
}

/** 单笔流水行。
    `opts.selectable` 为真时行首带勾选框；`opts.scope` 指定勾选归属的集合
    （流水页 `'tx'`、对账页 `'recon'`，缺省 `'tx'` —— 这样 `array.map(txRow)`
    这种把下标当参数传的既有写法行为不变）。 */

export function txRow(t, opts = {}) {
  const scope = opts.scope || 'tx';
  const check = opts.selectable
    ? `<input type="checkbox" class="rowchk" data-sel-row="${scope}" data-id="${t.id}" ${selSet(scope).has(t.id) ? 'checked' : ''} aria-label="选择该流水">`
    : '';

  return `<div class="row2">
    ${check}
    <div style="min-width:0;flex:1">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <strong style="font-size:13.5px">${escapeHtml(txTitle(t))}</strong>
        ${txBadges(t)}
      </div>
      <div class="muted small" style="margin-top:2px">${txMetaText(t)}</div>
    </div>
    ${txAmountHTML(t)}
    <div class="row" style="gap:4px">
      <button class="iconbtn" data-act="edit-tx" data-id="${t.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="del-tx" data-id="${t.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>
  </div>`;
}

/** 回收站里的流水行。
    与 txRow 分开而不是加参数：删除态多一行「删除时间」、按钮换成了
    「恢复 / 彻底删除」，两者语义不同，硬塞进一个函数会到处是 if。 */

export function trashRow(t) {
  return `<div class="row2">
    <input type="checkbox" class="rowchk" data-sel-row="trash" data-id="${t.id}" ${TRASH_SEL.has(t.id) ? 'checked' : ''} aria-label="选择该流水">
    <div style="min-width:0;flex:1">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <strong style="font-size:13.5px">${escapeHtml(txTitle(t))}</strong>
        <span class="badge warn">已删除</span>
        ${txBadges(t)}
      </div>
      <div class="muted small" style="margin-top:2px">${txMetaText(t)}</div>
      <div class="muted small" style="margin-top:2px">删除于 ${escapeHtml(fmtDateTime(t.deletedAt))}</div>
    </div>
    ${txAmountHTML(t)}
    <div class="row" style="gap:4px">
      <button class="btn sm" data-act="trash-restore" data-id="${t.id}">恢复</button>
      <button class="btn sm danger" data-act="trash-purge" data-id="${t.id}">彻底删除</button>
    </div>
  </div>`;
}
