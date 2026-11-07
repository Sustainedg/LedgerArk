/* ============================================================
 * 流水行的通用片段：标题、徽标、金额、一行 HTML。
 * ============================================================ */
import { escapeHtml, num } from '../core/dom.js';
import { getUser } from '../core/auth.js';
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
    memberLabel,
    partyById,
    tagById,
    toBase,
    walletOf,
} from '../core/store.js';
import { instrumentKindLabel, kindBadge } from '../ui/form-controls.js';
import { selSet } from '../ui/selection.js';

/** 收入分摊三型的中文名。优先用后端 ``/api/meta`` 下发的 ``shareTypeLabels``，
 *  本地常量仅作首屏兜底（meta 未到时）。与后端 ``domain/double_entry.SHARE_SUMMARY_VERBS`` 同源。
 *
 * 这三个类型是**系统生成**的（见后端 ``domain/balances``），用户不能手工创建，
 * 所以它们不在流水表单的类型下拉里 —— 但它们会出现在流水页 / 明细 / 对账，
 * 于是这里必须认得它们，否则会显示成裸的英文 ``share_receipt``。 */
const SHARE_TYPE_LABELS_FALLBACK = {
  share_receipt: '收款挂账',
  share_release: '摊销确认收入',
  share_refund: '提前终止退款',
};
const shareTypeLabel = type => (META.shareTypeLabels && META.shareTypeLabels[type]) || SHARE_TYPE_LABELS_FALLBACK[type] || type;

const isShareTx = t => typeof t.type === 'string' && t.type.startsWith('share_');

/** 转账往来类型的中文名与徽标。目录唯一真相源在后端
 *  ``modules/personal/domain/catalog.TRANSFER_TYPES``（经 ``/api/meta`` 的
 *  ``transferTypes`` 下发）；这里只留一份首屏兜底，meta 未到时顶一下 ——
 *  与 ``SHARE_TYPE_LABELS_FALLBACK`` 同一条纪律：兜底只求「别显示裸代码」，
 *  不追求与后端逐字同步（真正措辞以后端目录为准）。 */
const TRANSFER_TYPE_FALLBACK = {
  internal: '内转', loan: '借款', repay: '还款', advance: '垫付',
  reimburse: '报销', collect: '收款', prepay: '预付',
};
export { TRANSFER_TYPE_FALLBACK };

/** 某笔转账是否「往来」性质（非内转）。注意老数据可能没有 transferType 字段 ——
 *  ``undefined`` 与 'internal' 都按内转处理，与后端序列化的兜底口径一致。 */
export const isCounterpartyTx = t => t.type === 'transfer'
  && !!t.transferType && t.transferType !== 'internal';

/** 往来类型中文名：目录（META.transferTypes）优先，本地表兜底。 */
export const transferTypeLabel = v =>
  ((META.transferTypes || []).find(x => x.v === v) || {}).lbl
  || TRANSFER_TYPE_FALLBACK[v] || v;

/** 账户在流水行里的显示名：**取钱包母账户名**（`招行储蓄卡`），不取币种叶子名
 *  （`招行储蓄卡 · 人民币`）。
 *
 *  母账户才是用户心里「一个账户」；叶子名上的 `· 人民币` 是复式记账的内部口径
 *  （一个币种一个科目，见 `core/store.js` 的「钱包」一节）。转账两条腿在界面上
 *  本就是**同一个真实账户名对同一个真实账户名**，把这个内部后缀带出来只会让
 *  「招行储蓄卡 · 人民币 转至 花呗 · 人民币」变长而没有任何新信息。
 *  非钱包账户（老数据里散落的单币种账户）没有母账户，返回它自己的名字。 */
const accDisplayName = id => {
  const leaf = accById(id);
  if (!leaf) return '';
  return (walletOf(id) || leaf).name;
};

export function txTitle(t) {
  const party = partyById(t.partyId);
  const to = accById(t.toAccountId);
  /* 借贷记账凭证：标题写「记账凭证 + 备注或首行科目」。
     它没有账户腿（account_id / to_account_id 恒空），也不属于
     「支出/收入 → 分类」那套业务化封装 —— 标题取备注，
     没备注就取第一行凭证行的科目名（lines 由列表接口逐行下发）。 */
  if (t.type === 'voucher') {
    if (t.note && t.note.trim()) return t.note.trim();
    const first = (t.lines || [])[0];
    const acc = first ? accById(first.accountId) : null;
    return acc ? `记账凭证 · ${acc.name}` : '记账凭证';
  }
  if (isShareTx(t)) {
    /* 收入分摊：标题写「动作 + 对方科目」。`category` 对收款 / 退款是合同负债、
       对摊销是收入科目 —— 三种都能当作「这条腿记在哪个科目上」来读，
       所以统一用它，比按 type 分别硬编码三套更不容易错。 */
    const label = shareTypeLabel(t.type);
    return party ? `${label} · ${party.name}` : label;
  }
  /* 转账：标题写「A 转至 B」。
     🚨 这一支**必须在分类查找之前**。转账没有真正的分类 —— 表单不给它选分类，
     保存时落的是**支出树里那个「其他」叶子**（`expense` 的 `exp_other`）。
     原先它一路落到下面那句分类查找里，而那句查的是 **income** 树（非 expense
     的类型都查 income）⇒ 永远查不到 ⇒ 标题渲染成**裸的科目 id**
     `exp_other__u_xxx`。用户看到的就是一串英文字母。
     两个账户名走 `accDisplayName`（钱包母账户名），与副信息行同一口径。 */
  if (t.type === 'transfer') {
    /* 往来转账（借款 / 还款 / 垫付…）：标题写「类型 · 交易对象」——
       与收入分摊三型同一句式。账户对降到副信息行去（见 txMetaText），
       往来场景里「跟谁」比「哪个账户」重要，两句话挤在标题里会互相埋没。
       内转维持「A 转至 B」不变（没有对象可写）。 */
    if (isCounterpartyTx(t)) {
      const lbl = transferTypeLabel(t.transferType);
      return party ? `${lbl} · ${party.name}` : lbl;
    }
    const from = accDisplayName(t.accountId);
    const toName = t.toAccountId ? accDisplayName(t.toAccountId) : '';
    return from || toName ? `${from || '—'} 转至 ${toName || '—'}` : '转账';
  }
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
    ${t.type === 'voucher' ? '<span class="badge liab">凭证</span>' : ''}
    ${t.type === 'transfer' && isCounterpartyTx(t)
      ? `<span class="badge liab">${escapeHtml(transferTypeLabel(t.transferType))}</span>`
      : t.type === 'transfer' ? '<span class="badge info">转账</span>' : ''}
    ${t.type === 'exchange' ? '<span class="badge fx">兑币</span>' : ''}
    ${t.type === 'buy' ? '<span class="badge buy">买入</span>' : ''}
    ${t.type === 'sell' ? '<span class="badge sell">卖出</span>' : ''}
    ${isShareTx(t) ? `<span class="badge liab">${escapeHtml(shareTypeLabel(t.type))}</span>` : ''}
    ${t.kind ? `<span class="badge ${kindBadge(t.kind)}">${escapeHtml(instrumentKindLabel(t.kind))}</span>` : ''}
    ${t.installmentId ? '<span class="badge liab">分期</span>' : ''}
    ${tags.slice(0, 3).map(tg => `<span class="chip"><span class="dot" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}`;
}

/** 这笔是谁记的（``transactions.user_id`` → 显示名）。**查不到名字时才回空串** ——
 *  由 :func:`txActorLabel` 决定要不要显示、显示成什么。
 *
 *  两级取值，**顺序不能反**：
 *
 *    ① `t.actor.displayName` —— 后端**逐行下发**的姓名（后端
 *       `serializers.user_labels()`）。它是**权威**的：`userId` 只能靠当前账本的
 *       成员表翻译，而**记账人是可以被移出账本的**（成员关系比流水短命），
 *       那种情况下 `members` 里查不到、页面只剩裸 id `u_xxx`（实测复现过）。
 *       ⇒ 名字必须由后端给，不能指望前端拿成员表硬翻。
 *
 *    ② `DB.members`（`GET /api/state` 的 `members`，**只覆盖当前成员**）—— 兜底。
 *       后端只在**读接口**下发 `actor`（流水列表 / 详情 / 回收站 / `/api/state`）；
 *       **写接口**（新建 / 修改的返回值）不下发，因为写的人就是请求者本人、
 *       他一定在成员表里，没必要为它多开一次 `users` 查询。本地乐观插入的行同理。
 *
 *  与操作日志页（`views/audit.js`）是**同一套口径、同一个字段名 `actor`** ——
 *  两条链显示的是同一个人的同一个名字；早先各写一份的结果就是「日志里叫得出
 *  名字、流水里只剩裸 id」。 */

export function txActorName(t) {
  const a = t && t.actor;
  if (a && (a.displayName || a.username)) return a.displayName || a.username;
  return memberLabel(t && t.userId);
}

/** 列表行上要不要显示「记账人」，显示成什么。
 *
 *  **只在信息量不为零时显示** —— 单成员账本里「我记的」是废话，每行挂一个
 *  自己的名字只会把标签 / 徽标挤成一团。三个分支：
 *    · 多成员账本 ⇒ 一律显示（谁记的是个真问题）；
 *    · 单成员账本 + 我记的 ⇒ 空串（不渲染）；
 *    · 单成员账本 + `userId` 为空 ⇒ **显示「系统」**。
 *      这不是占位符：定时任务（定期交易 / 收入分摊 / 折旧）生成的流水
 *      `user_id` 是空的，真相比「什么都不显示」有用 —— 用户正是靠它看出
 *      「这一笔不是我记的」。
 *
 *  ⚠️ 与详情页的分工：详情页**永远**显示这一格（那一页的职责就是把全部字段摊开，
 *  一屏只有一个弹窗，不会吵）。列表页负责「被噪音淹没之前先别说话」。
 *
 *  名字一律走 :func:`txActorName`（后端 `actor` 优先），**裸 id 只是最后兜底**：
 *  只有「后端没下发 `actor`（写接口回参 / 本地乐观行）**且** 这人不在当前成员表
 *  里」才会走到它 —— 正常读路径下这条分支已经不可达。 */

export function txActorLabel(t) {
  const me = getUser();
  const shared = ((DB && DB.members) || []).length > 1;
  const mine = !!(me && t && t.userId && t.userId === me.id);
  if (!shared && mine) return '';
  return txActorName(t) || (t && t.userId ? t.userId : '系统');
}

/** 记账人徽标（列表行用，见 :func:`txActorLabel` 的显示条件）。不显示时返回空串。 */

export function txActorBadge(t) {
  const label = txActorLabel(t);
  return label ? `<span class="badge" title="记账人">${escapeHtml(label)}</span>` : '';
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
  /* 转账：账户对已经进了**标题**（`A 转至 B`，见 :func:`txTitle`），这里就不再
     原样重复一遍 —— 同一笔账说两遍只会把备注挤到行尾，而列表行的信息量没增加。
     日期 + 备注足够；账户与金额分别在标题与右侧金额块里。 */
  /* 转账：内转的账户对已经进了**标题**（`A 转至 B`，见 :func:txTitle），这里就不再
     原样重复一遍 —— 同一笔账说两遍只会把备注挤到行尾，而列表行的信息量没增加。
     日期 + 备注足够；账户与金额分别在标题与右侧金额块里。
     往来转账（借款 / 还款 / …）反过来：标题让给了「类型 · 对象」，
     账户对就在这里补出来 —— 钱从哪个科目出的（应付借款还是银行）正是
     往来余额的方向依据，一行里必须看得见。 */
  if (t.type === 'transfer') {
    if (isCounterpartyTx(t)) {
      const from = accDisplayName(t.accountId);
      const toName = t.toAccountId ? accDisplayName(t.toAccountId) : '';
      return `${fmtDate(t.date)}${t.time ? ' ' + t.time : ''} · ${escapeHtml(from || '—')} → ${escapeHtml(toName || '—')}`
        + (t.note ? ` · ${escapeHtml(t.note)}` : '');
    }
    return `${fmtDate(t.date)}${t.time ? ' ' + t.time : ''}${t.note ? ' · ' + escapeHtml(t.note) : ''}`;
  }
  /* 收入分摊三型也是「两个科目之间」的钱流动，所以同样显示 `A → B`。
     不显示的话，流水页上只会看到「合同负债 · 借方科目」，用户完全看不出
     这笔钱从哪来、到哪去 —— 而这正是这个模块最需要一眼看懂的事。 */
  const twoLeg = isFx || isShareTx(t);
  return `${fmtDate(t.date)}${t.time ? ' ' + t.time : ''} · ${escapeHtml(acc ? acc.name : '—')}`
    + (twoLeg ? ` → ${escapeHtml(to ? to.name : '—')}` : '')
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
        ${txActorBadge(t)}
      </div>
      <div class="muted small" style="margin-top:2px">${txMetaText(t)}</div>
    </div>
    ${txAmountHTML(t)}
    <div class="row" style="gap:4px">
      <button class="iconbtn" data-act="edit-tx" data-id="${t.id}" title="编辑" aria-label="编辑流水 ${escapeHtml(txTitle(t))}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="del-tx" data-id="${t.id}" title="删除" aria-label="删除流水 ${escapeHtml(txTitle(t))}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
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
        ${txActorBadge(t)}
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
