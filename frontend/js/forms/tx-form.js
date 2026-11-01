/* ============================================================
 * 模态表单：记一笔 / 编辑流水（含兑币与买卖两种形态）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, $$, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fxPnlTag, todayStr } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import {
    DB,
    META,
    accById,
    curByCode,
    isFundingAcc,
    partyById,
    tagById,
  } from '../core/store.js';
import { openInstrumentForm } from '../forms/instrument.js';
import { createCombo, splitTagInput } from '../ui/combo.js';
import { transferTypeLabel, TRANSFER_TYPE_FALLBACK } from '../ui/tx-common.js';
import {
    firstCategory,
    insCodeDatalist,
    insCodeOptions,
    optAccounts,
    optCategories,
    optCurrencies,
    optFundingAccounts,
    optSecurityKinds,
  } from '../ui/form-controls.js';

/* ============================================================
 * 十七、模态表单
 * ============================================================ */

/* 兑币金额/汇率的展示精度：金额 2 位、成交汇率 6 位 */
export const rate6 = x => Math.round(num(x) * 1e6) / 1e6;
/** 金额保留两位（与后端的 round2 同一语义，用于买卖表单的金额联动）。 */

export const round2 = x => Math.round(num(x) * 100) / 100;

/** 兑币的默认账户对：优先沿用给定账户，否则取第一个未归档账户，
 *  再挑一个币种不同的账户作为转入方（兑币要求两边币种不同）。 */

export function pickFxPair(preferId, preferToId) {
  const live = DB.accounts.filter(a => !a.archived && isFundingAcc(a));
  const from = live.find(a => a.id === preferId) || live[0] || null;
  const differs = a => a && from && a.id !== from.id && a.currency !== from.currency;
  const to = live.find(a => a.id === preferToId && differs(a)) || live.find(differs) || null;
  return { accountId: from ? from.id : '', toAccountId: to ? to.id : '' };
}

/* 记一笔的五个页签：`[页签 key, 文案, 选中时的高亮 class]`。
 * ⚠️ 页签**常驻**在弹窗里，不随类型重建 —— 早先的写法是「取快照 → closeModal()
 *    → 重开一个新弹窗」，遮罩的淡入与弹窗的弹出两个动画因此被重放一遍，
 *   用户看到的就是「整页闪一下」。现在切类型只重建页签下面那一块 `#tx-fields`。
 *
 * 🚨 **页签 key 与 `data.type` 不是一回事**：买入 / 卖出在数据层仍是两个交易类型
 *   （`TxType` 里就是两个值，后端结账、损益、统计全按它们分派，绝不能合并），
 *   但页签上并成了一个「证券交易」，方向改由表单里的开关给。
 *   所以 `data-t` 用的是中性的 `trade`，落到 `data.type` 时要过一道
 *   `tabToType()` —— 少写这一步就会「切页签把买入变成支出」。 */
const TX_TAB_TONES = {
  expense: 'exp', income: 'inc', transfer: 'transfer', exchange: 'exchange', trade: 'trade',
};

/** 由后端下发的交易类型目录**派生**页签（2026-10-21）。
 *
 * 🚨 为什么是「派生」而不是「直接用目录」：页签 key 与 `data.type` 不是一回事 ——
 * 买入 / 卖出在数据层是**两个**交易类型（`TxType` 里就是两个值，后端结账、损益、
 * 统计全按它们分派），但页签上并成一个「证券交易」，方向由表单里的开关给。
 * 直接把 `META.transactionTypes` 当页签会多出两个页签。
 *
 * 因此映射规则只有一条：`buy` / `sell` 都归 `trade`，其余一型一签。
 * 加类型时后端目录一长，这里**自动**跟着长（这正是本次改造的目的：
 * 原先前端抄了一份硬编码清单，加类型不会自己长出来）。
 * 目录拿不到时（首屏竞态 / 老后端）退回最小可用的一份，避免渲染空页签栏。
 */
function txTabs() {
  const list = (META && Array.isArray(META.transactionTypes) && META.transactionTypes.length)
    ? META.transactionTypes
    : [{ v: 'expense', lbl: '支出' }, { v: 'income', lbl: '收入' },
       { v: 'transfer', lbl: '转账' }, { v: 'exchange', lbl: '兑币' },
       { v: 'buy', lbl: '买入' }, { v: 'sell', lbl: '卖出' }];
  const tabs = [];
  const seen = new Set();
  for (const t of list) {
    const key = (t.v === 'buy' || t.v === 'sell') ? 'trade' : t.v;
    if (seen.has(key)) continue;          // buy / sell 合成一个页签
    seen.add(key);
    tabs.push([key, key === 'trade' ? '证券交易' : t.lbl, TX_TAB_TONES[key] || '']);
  }
  return tabs;
}

/** 交易类型 → 它归属的页签 key（buy / sell 都落在 `trade`）。 */
const typeToTab = type => (type === 'buy' || type === 'sell' ? 'trade' : type);

/** 页签 key → 交易类型。`trade` 页签沿用当前方向，没在买卖态时默认「买入」。 */
function tabToType(tab, curType) {
  if (tab !== 'trade') return tab;
  return curType === 'sell' ? 'sell' : 'buy';
}

/** 新建标签的配色（按名字散列 ⇒ 同一个名字每次拿到的颜色一致）。 */
const TAG_COLORS = ['#4f6ef7', '#1f9d63', '#d98520', '#a259e6', '#1b9ddb', '#e04a4a', '#0d9488', '#c2417f'];

const tagColorOf = name => {
  let h = 0;
  for (const ch of String(name || '')) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  return TAG_COLORS[h % TAG_COLORS.length];
};

/** 买卖的金额公式（**唯一出口**）：
 *      买入金额 = 数量 × 单价 + 费用（手续费资本化进持仓成本，不进收支统计）
 *      卖出金额 = 数量 × 单价 − 费用（手续费冲减处置收入，计入已实现损益）
 *  费用的符号只在这里取一次 —— 别处别再各自 `± fee` 抄一遍，抄就一定会漂。 */
const tradeAmount = (type, qty, price, fee) =>
  round2(num(qty) * num(price) + (type === 'sell' ? -num(fee) : num(fee)));

/** 表单数据：编辑时来自流水本身，新建时来自 preset（切类型 / 新增标的带回来的快照）。 */
function txFormData(t, preset) {
  const fxPair = pickFxPair(preset.accountId, preset.toAccountId);
  const data = t ? { ...t } : {
    type: preset.type || 'expense',
    // 默认账户必须是资金账户：DB.accounts[0] 现在是「资产」根科目，不能当资金腿
    accountId: preset.accountId
      || (DB.accounts.find(isFundingAcc)?.id || DB.accounts[0]?.id || ''),
    toAccountId: preset.toAccountId || '',
    amount: preset.amount ?? '', toAmount: preset.toAmount ?? '',
    currency: preset.currency || DB.settings.baseCurrency, date: preset.date || todayStr(),
    time: preset.time || '',
    // 默认分类取该方向下第一个叶子：'other' 这个短码已被科目树叶子取代
    // 注意：这里还在对象字面量里，不能引用 data（TDZ），只能用 preset
    category: preset.category
      || firstCategory((preset.type || 'expense') === 'income' ? 'income' : 'expense'),
    partyId: preset.partyId || '',
    partyName: preset.partyName || '',
    // 转账的往来类型：编辑时取流水自己的值（老数据没有该字段 → 内转），
    // 切页签带回来的快照里没有 → 退回 internal（与后端序列化兜底同口径）。
    transferType: preset.transferType || (t ? (t.transferType || 'internal') : 'internal'),
    tagIds: preset.tagIds || [], tagNames: preset.tagNames || [], note: preset.note || '',
  };
  /* 🚨 `preset.type` 必须在**编辑模式**下也生效，且必须**在派生 isTrade 之前**。
     `data` 是 `{ ...t }`（t = 被编辑的那笔流水），它自带一个 type；不覆盖的话
     「编辑一笔买入、点方向切成卖出」会静默无效 —— 字段区按 buy 重建、保存也还是 buy。
     买入/卖出合并成一个页签之后这条路径才真正被走到（方向开关是唯一的换 type 入口），
     所以它从「编辑时切页签无效」变成了「方向开关无效」，但根因是同一个。 */
  if (preset.type) data.type = preset.type;

  const isExchange = data.type === 'exchange';
  const isTrade = data.type === 'buy' || data.type === 'sell';

  /* 兑币新建时自动配一对币种不同的账户；编辑时沿用流水自带的账户 */
  if (isExchange && !t) {
    data.accountId = fxPair.accountId || data.accountId;
    data.toAccountId = fxPair.toAccountId;
  }

  /* 买入/卖出：账户腿只剩**资金账户**（买入的付款方 / 卖出的收款方）。
     承载数量与成本的那条腿是「标的持仓科目」，由后端按标的代码自动维护 ——
     前端既不知道它的 id，也不需要知道（`/api/state` 里根本不下发）。 */
  if (isTrade) {
    data.accountId = preset.accountId || t?.fundAccountId || data.accountId
      || (DB.accounts.find(isFundingAcc)?.id || '');
    data.toAccountId = '';
  }

  /* 买卖的金额：编辑时 data 来自流水，但「切类型 / 新增标的」带回来的快照
     反映的是用户此刻填的内容，优先采用（0 视为未填，此时正好由联动重算）。 */
  if (isTrade && preset.amount) data.amount = preset.amount;

  /* 交易对象 / 标签的**名字**回填。编辑模式下 data 来自流水，只带 id；
     名字要从 DB 反查（流水本身不冗余存名字）。查不到就退化成空串 ——
     宁可让用户重敲一遍，也不要把一串 id 当名字显示在输入框里。 */
  data.partyName = data.partyName || (t ? (partyById(t.partyId)?.name || '') : '');
  data.tagNames = data.tagNames
    || (t ? (t.tagIds || []).map(id => tagById(id)?.name).filter(Boolean) : []);

  return data;
}

/** 字段区里那些「不落库、按当前形态现算」的显示值。 */
function txFormExtras(data, t, preset) {
  const isTransfer = data.type === 'transfer';
  const isExchange = data.type === 'exchange';
  const isBuy = data.type === 'buy';
  const isSell = data.type === 'sell';
  const isTrade = isBuy || isSell;

  /* 买入/卖出的**标的**：类型（股票 / 期货 / 基金 / 理财）+ 标的代码。
     类型缺省沿用编辑中那笔流水的标的类型，再退回第一个可选类型。 */
  const tradeKindVal = !isTrade ? '' : (
    preset.kind
    || (t && curByCode(t.instrument).kind)
    || (META.securityKinds || [])[0]?.v || '');
  const tradeInstrumentVal = !isTrade ? '' : (
    preset.instrument ?? (t ? (t.instrument || '') : ''));
  /* 标的名称：已注册的标的**自动带出**（并在表单里锁成只读 —— 注册表才是
     名称的真相源，改名字该去设置页改，不该在某笔流水里顺手改掉）；
     手输的新代码则是空的、需要用户填，保存时后端据此当场建那只标的。 */
  const tradeInsName = tradeInstrumentVal ? (curByCode(tradeInstrumentVal).name || '') : '';
  const tradeInsNameVal = !isTrade ? '' : (tradeInsName || preset.instrumentName || '');
  /* 名称是否是「跟着注册表走」的（决定输入框只读与否）：代码已注册 ⇒ 只读 */
  const tradeInsNameLocked = !!tradeInsName;

  /* 买入/卖出的数量和单价。
     用 `||` 而不是 `??`：切类型 / 新增标的带过来的快照里，空输入是数字 0，
     若用 `??` 会把这个 0 当成「已填」，编辑中的数量就被抹成 0 了。 */
  const tradeQtyVal = !isTrade ? '' : (preset.qty || (t && t.qty ? String(t.qty) : ''));
  const tradePriceVal = !isTrade ? '' : (preset.price || (t && t.price ? String(t.price) : ''));
  /* 费用（手续费 / 佣金）：纯前端联动字段，不落库 —— 它通过「金额」体现，
     金额公式见 `tradeAmount`。编辑时从存量数据反推：费用 = |金额 − 数量 × 单价|，
     但**方向要按买卖各取一次** —— 卖出那笔的 金额 < 数量×单价，
     直接照搬买入的减法会反推出一个负数手续费。 */
  const tradeFeeVal = !isTrade ? '' : (preset.fee || (
    t && num(t.amount) > 0 && num(t.qty) > 0 && num(t.price) > 0
      ? String(round2(
          (isSell ? -1 : 1) * (num(t.amount) - num(t.qty) * num(t.price))
        ))
      : ''
  ));

  /* 「成交汇率」是转出→转入的交叉汇率，纯前端联动字段，不落库。
     编辑时不能用后端的 t.rate —— 那是「转出币种→本位币」的结算汇率，语义不同，
     只能由 转入金额 / 转出金额 反推。 */
  const fxRateVal = !isExchange ? '' : (preset.fxRate ?? (
    t && num(t.amount) > 0 && num(t.toAmount) > 0
      ? String(rate6(num(t.toAmount) / num(t.amount)))
      : ''
  ));

  return {
    isTransfer, isExchange, isBuy, isSell, isTrade,
    tradeKindVal, tradeInstrumentVal, tradeInsNameVal, tradeInsNameLocked,
    tradeQtyVal, tradePriceVal, tradeFeeVal, fxRateVal,
  };
}

/** 字段区的 HTML：三种形态（兑币 / 买卖 / 收支转账）各一套。 */
function txFieldsHtml(data, x) {
  const { isTransfer, isExchange, isBuy, isTrade } = x;  if (isExchange) {
    return `
      <div class="grid grid-2">
        <div class="field"><label>转出账户</label><select class="select" id="tx-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>转入账户</label><select class="select" id="tx-to"><option value="">— 选择转入账户 —</option>${optAccounts(data.toAccountId, { forTransfer: true })}</select></div>
        <div class="field" style="grid-column:1/-1"><label>日期</label><div class="row" style="gap:8px"><input class="input" type="date" id="tx-date" value="${data.date}" style="flex:1.4"><input class="input" type="time" id="tx-time" value="${data.time || ''}" style="flex:1" title="可选时间，留空则只记到日期"></div></div>
        <div class="field"><label>转出金额 <span class="muted small" id="tx-from-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>转入金额 <span class="muted small" id="tx-to-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-to-amount" value="${data.toAmount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>成交汇率</label><input class="input num" type="number" step="0.000001" id="tx-rate" value="${x.fxRateVal}" placeholder="留空则按中间价"></div>
        <div class="field" style="grid-column:1/-1"><label>折算参考</label><div id="tx-fx-hint" class="muted small"></div></div>
        ${txCommonFields(data)}
      </div>`;
  }
  if (isTrade) {
    return `
      <div class="grid grid-2">
        <div class="field" style="grid-column:1/-1">
          <label>方向</label>
          <div class="type-tabs" id="tx-direction">
            <button type="button" data-dir="buy" class="${isBuy ? 'active buy' : ''}">买入</button>
            <button type="button" data-dir="sell" class="${isBuy ? '' : 'active sell'}">卖出</button>
          </div>
        </div>
        <div class="field"><label>资金账户 <span class="muted small">${isBuy ? '（付款方）' : '（收款方）'}</span></label><select class="select" id="tx-acc">${optFundingAccounts(data.accountId)}</select></div>
        <div class="field"><label>类型</label><select class="select" id="tx-kind">${optSecurityKinds(x.tradeKindVal)}</select></div>
        <div class="field">
          <label>标的代码 <span class="muted small">可直接输入新代码</span></label>
          <div class="row" style="gap:8px">
            <input class="input" id="tx-instrument" list="tx-ins-list" style="flex:1"
                   value="${escapeHtml(x.tradeInstrumentVal)}" placeholder="如 600519 / SH.600519 / AAPL" autocomplete="off">
            <button class="btn" type="button" id="tx-add-instrument" title="就地新建标的（不必先去设置）">+ 新增</button>
          </div>
          ${insCodeDatalist(x.tradeKindVal, 'tx-ins-list')}
        </div>
        <div class="field">
          <label>标的名称 <span class="muted small" id="tx-ins-name-hint">${x.tradeInsNameLocked ? '（跟随已有标的，不可改）' : '（新标的需填写）'}</span></label>
          <input class="input" id="tx-instrument-name" value="${escapeHtml(x.tradeInsNameVal)}"
                 placeholder="如 贵州茅台" maxlength="32" ${x.tradeInsNameLocked ? 'readonly' : ''}>
        </div>
        <div class="field"><label>${isBuy ? '买入数量' : '卖出数量'} <span class="muted small" id="tx-sec-cur"></span></label><input class="input num" type="number" step="0.00000001" id="tx-qty" value="${x.tradeQtyVal}" placeholder="0"></div>
        <div class="field"><label>成交单价</label><input class="input num" type="number" step="0.000001" id="tx-price" value="${x.tradePriceVal}" placeholder="0.00"></div>
        <div class="field"><label>费用 <span class="muted small">${isBuy ? '手续费 · 计入持仓成本' : '手续费 · 冲减卖出收入'}</span></label><input class="input num" type="number" step="0.01" id="tx-fee" value="${x.tradeFeeVal}" placeholder="0.00"></div>
        <div class="field"><label>日期</label><div class="row" style="gap:8px"><input class="input" type="date" id="tx-date" value="${data.date}" style="flex:1.4"><input class="input" type="time" id="tx-time" value="${data.time || ''}" style="flex:1" title="可选时间，留空则只记到日期"></div></div>
        <div class="field"><label>${isBuy ? '买入金额' : '卖出金额'} <span class="muted small" id="tx-amt-formula"></span> <span class="muted small" id="tx-fund-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        ${txCommonFields(data, false)}
      </div>`;
  }
  /* 字段顺序：**日期 → 金额 → 币种 → 账户**。
     日期在最前是「先问什么时候、再问多少钱」；币种必须在账户前面且紧挨着 ——
     账户下拉按币种过滤（选了人民币就只列人民币账户，见 `optAccounts`），
     两个框挨着才看得出这层依赖。转账要求两条腿同币种（跨币种要走兑币，
     后端 `_prepare_transaction` 会拦），所以转入账户也用同一个币种过滤。

     转账页签比收支多一个「类型」（内转 / 借款 / 还款 / 垫付 / 报销 / 收款 /
     预付）：内转就是原来的转账；其余六种是**往来**性质 —— 钱在「我」与
     交易对象之间走，交易对象框随类型出现（内转时隐藏，保持旧表单的干净）。
     方向由账户摆位表达（借入 = 转出腿放「应付借款」这类负债科目），
     往来余额的聚合展示留给后续专门的往来管理模块，这里只把口径记全。 */
  const tTypes = (META.transferTypes && META.transferTypes.length)
    ? META.transferTypes
    : Object.entries(TRANSFER_TYPE_FALLBACK).map(([v, lbl]) => ({ v, lbl }));
  const counterparty = isTransfer && data.transferType !== 'internal';
  return `
      <div class="grid grid-2">
        <div class="field"><label>日期</label><div class="row" style="gap:8px"><input class="input" type="date" id="tx-date" value="${data.date}" style="flex:1.4"><input class="input" type="time" id="tx-time" value="${data.time || ''}" style="flex:1" title="可选时间，留空则只记到日期"></div></div>
        <div class="field"><label>金额</label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>币种</label><select class="select" id="tx-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>${isTransfer ? '转出账户' : '账户'}</label><select class="select" id="tx-acc">${optAccounts(data.accountId, { currency: data.currency })}</select></div>
        ${isTransfer ? `<div class="field" style="grid-column:1/-1"><label>转入账户 / 科目</label><select class="select" id="tx-to"><option value="">— 选择转入账户 —</option>${optAccounts(data.toAccountId, { forTransfer: true, currency: data.currency })}</select></div>
        <div class="field"><label>类型</label><select class="select" id="tx-ttype">${tTypes.map(o => `<option value="${o.v}" ${o.v === data.transferType ? 'selected' : ''}>${escapeHtml(o.lbl)}</option>`).join('')}</select></div>
        ${counterparty ? `<div class="field" style="grid-column:1/-1"><label>方向解读 <span class="muted small">由转出 / 转入两个账户的摆位决定</span></label><div class="muted small" id="tx-ttype-hint" style="padding:8px 10px;border:1px dashed var(--border);border-radius:8px"></div></div>` : ''}` : ''}
        ${!isTransfer ? `<div class="field"><label>分类</label><select class="select" id="tx-cat">${optCategories(data.category, data.type === 'income' ? 'income' : 'expense')}</select></div>` : ''}
        ${txCommonFields(data, !isTransfer || counterparty)}
      </div>`;
}

/** 三种形态共用的尾巴：交易对象 / 标签 / 备注。
 *
 *  `withParty=false` 只用于**证券交易** —— 买入 / 卖出没有「交易对象」这一说
 *  （对手方是市场，不是某个商户），所以那个输入框整块不渲染，
 *  保存时也必须按「名字为空」处理（见 `openTxForm` 里的 `partyName`）。
 *  标签 / 备注 / 附件三块买卖照样要有，只是少了交易对象。
 *
 *  交易对象与标签都从「只能从下拉里选」改成了「**可以手输**」：
 *  两者都是**先在前端攒着，保存时才向后端要 id** —— 新建的标签 / 交易对象
 *  在用户点下「保存」之前根本不存在于库里，取消掉这次编辑就不该留下垃圾数据。
 *  候选列表的渲染与键盘导航在 `ui/combo.js`，这里只负责摆好 DOM。 */
function txCommonFields(data, withParty = true) {
  const names = data.tagNames || [];
  return `
        ${withParty ? `<div class="field combo" style="grid-column:1/-1">
          <label>交易对象 <span class="muted small">可输入名称，不存在则保存时新建</span></label>
          <input class="input" id="tx-party" value="${escapeHtml(data.partyName || '')}"
                 placeholder="如 星巴克" autocomplete="off" maxlength="64">
          <div class="combo-panel" id="tx-party-panel" hidden></div>
        </div>` : ''}
        <div class="field combo" style="grid-column:1/-1">
          <label>标签 <span class="muted small">回车或逗号确认，可直接输入新标签</span></label>
          <div class="pill-row" id="tx-tags">
            ${names.map(n => `<span class="pill active static" data-tag-name="${escapeHtml(n)}"><span class="swatch" style="background:${tagColorOf(n)}"></span>${escapeHtml(n)}<span class="x" data-tag-del="${escapeHtml(n)}" title="移除">×</span></span>`).join('')}
          </div>
          <input class="input" id="tx-tag-input" placeholder="输入标签名，多个用逗号分隔" autocomplete="off" maxlength="64">
          <div class="combo-panel" id="tx-tag-panel" hidden></div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="tx-note" value="${escapeHtml(data.note || '')}"></div>
        <div class="field" style="grid-column:1/-1">
          <label>附件</label>
          <div class="attachment-area">
            <div class="attachment-list" id="tx-attachment-list"></div>
            <button type="button" class="btn attachment-add-btn" id="tx-attachment-add">+ 添加附件</button>
            <input type="file" id="tx-attachment-input" multiple hidden>
          </div>
        </div>`;
}

/**
 * 打开「记一笔 / 编辑交易」弹窗。
 * @param {string|null} id  传 id = 编辑那一笔；不传 = 新增
 * @param {object} [preset] 预填字段（切类型 / 加完标的回到表单时用）
 * @param {() => Promise<void>|void} [onSaved] 这笔流水的数据**变了**（保存成功 /
 *        删除成功）之后的回调。给「从别处打开这个表单」的调用方用 ——
 *        例如资产详情页的流水详情弹窗：那笔流水改完之后，资产页手上那份
 *        `ASSET_DETAIL.links` 还是旧金额 / 旧备注，得重新拉一次。
 *        ⚠️ 在 `reload()` **之后**调用（回调里想读全局快照也能读到新的）。
 */
export function openTxForm(id, preset = {}, onSaved = null) {
  const t = id ? DB.transactions.find(x => x.id === id) : null;

  openModal({
    title: t ? '编辑交易' : '记一笔',
    body: `
      <div class="type-tabs" id="tx-type-tabs" style="margin-bottom:14px">
        ${txTabs().map(([k, label]) => `<button data-t="${k}">${label}</button>`).join('')}
      </div>
      <div id="tx-fields"></div>`,
    footer: `
      <span style="flex:1"></span>
      ${t ? '<button class="btn danger" data-act="delete-current-tx">删除</button>' : ''}
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="tx-save">保存</button>
    `,
    onMount(modal) {
      const tabsEl = $('#tx-type-tabs', modal);
      const fieldsEl = $('#tx-fields', modal);
      const scroller = modal.querySelector('.modal-b') || modal.querySelector('.modal') || modal;
      /* 当前形态的 data —— 页脚的保存/删除只绑一次，点的时候读它 */
      let cur = null;
      /* 附件状态：选文件后立即上传，不等保存。
         新建流水时没有 tx.id，附件先上传到临时 tempRefId，保存后 rebind 到真实 tx.id；
         编辑流水时 refId 直接用 t.id。currentAttachments 统一管理所有已上传附件。 */
      const tempRefId = t ? t.id : ('temp_' + Math.random().toString(36).slice(2, 10));
      let currentAttachments = [];
      let removedAttachmentIds = [];
      let uploadingFiles = [];

      /** 渲染附件列表：已上传项 + 上传中占位。每次切类型重建字段区后都要重渲。 */
      function renderAttachments() {
        const list = $('#tx-attachment-list', modal);
        if (!list) return;
        const items = currentAttachments.map(a => `
          <span class="attachment-item">
            <span class="att-icon">📄</span>
            <span class="att-name att-link" data-att-view="${a.id}" title="${escapeHtml(a.fileName || '')}">${escapeHtml(a.fileName || '未命名')}</span>
            <span class="att-status done">已上传</span>
            <span class="remove" data-att-del="${a.id}">×</span>
          </span>`).join('');
        const uploading = uploadingFiles.map(u => `
          <span class="attachment-item uploading">
            <span class="att-icon">⏳</span>
            <span class="att-name" title="${escapeHtml(u.name)}">${escapeHtml(u.name)}</span>
            <span class="att-status pending">上传中</span>
            <span class="remove" data-att-cancel="${u.id}" title="取消上传">×</span>
          </span>`).join('');
        list.innerHTML = items + uploading;
      }

      /** 把当前表单已填内容打包，供切换类型后重建时沿用 */
      const snapshot = nextType => ({
        type: nextType,
        accountId: $('#tx-acc').value,
        toAccountId: $('#tx-to') ? $('#tx-to').value : '',
        amount: num($('#tx-amount').value),
        toAmount: $('#tx-to-amount') ? num($('#tx-to-amount').value) : null,
        fxRate: $('#tx-rate') ? $('#tx-rate').value : null,
        qty: $('#tx-qty') ? num($('#tx-qty').value) : null,
        price: $('#tx-price') ? num($('#tx-price').value) : null,
        /* 可选时刻跟着日期一起走：切类型不该把用户填的时间弄丢 */
        time: $('#tx-time') ? $('#tx-time').value : '',
        /* 费用是纯前端联动字段（不落库），快照必须显式带上，
           否则「新增标的」往返一趟就把用户填的手续费弄丢了 */
        fee: $('#tx-fee') ? num($('#tx-fee').value) : null,
        /* 买卖表单的标的（类型 + 代码）也要跟着走：
           在「记一笔」里来回切类型时，用户刚选好的那只票不该被清空 */
        kind: $('#tx-kind') ? $('#tx-kind').value : undefined,
        instrument: $('#tx-instrument') ? $('#tx-instrument').value : undefined,
        /* 名称尤其要带上：手输的新代码还没注册，名称此刻**只存在于这个输入框**，
           不跟着走的话「切类型」或「+ 新增」往返一趟就要用户重填一遍 */
        instrumentName: $('#tx-instrument-name') ? $('#tx-instrument-name').value : '',
        currency: $('#tx-cur') ? $('#tx-cur').value : (accById($('#tx-acc').value) || {}).currency,
        date: $('#tx-date').value || todayStr(),
        time: $('#tx-time') ? $('#tx-time').value : '',
        category: $('#tx-cat') ? $('#tx-cat').value : firstCategory('expense'),
        /* 交易对象 / 标签现在都以**名字**为准（id 要到保存时才定，见 txCommonFields），
           所以快照带的是名字、**不带 partyId** —— 带着走会出现「名字改了、id 还是
           旧的」⇒ 改完名字保存后交易对象静默不变。保存时按名字重新解析。
           标签还要把输入框里没按回车的那截一起带上 ——
           否则「敲了卡卡,西西就切页签」会静默丢掉这两个标签。 */
        partyName: $('#tx-party') ? $('#tx-party').value.trim() : (cur?.partyName || ''),
        /* 转账的往来类型跟着快照走：切页签再切回来不该丢掉刚选的类型。
           非转账形态没有 #tx-ttype，回落到 internal（后端对非转账也归一成它）。 */
        transferType: $('#tx-ttype') ? $('#tx-ttype').value : (cur?.transferType || 'internal'),
        tagIds: [],
        tagNames: [
          ...Array.from(modal.querySelectorAll('#tx-tags .pill')).map(x => x.dataset.tagName),
          ...(modal.querySelector('#tx-tag-input') ? splitTagInput($('#tx-tag-input').value) : []),
        ],
        note: $('#tx-note').value,
      });

      /* 切类型：只重建下面的字段区，弹窗**不关不重开** ——
         关掉重开会让遮罩淡入、弹窗弹出两个动画重放一遍，体感就是整页闪一下。
         ⚠️ 快照必须在重建之前取 —— innerHTML 一换，原表单的 DOM 就没了。
         ⚠️ 传给 mount 的是**交易类型**而不是页签 key：买卖合成了一个页签，
         页签 key 得先过 `tabToType`（不在买卖态时点它 ⇒ 落到「买入」）。 */
      tabsEl.addEventListener('click', e => {
        const b = e.target.closest('button[data-t]');
        if (!b || (cur && b.dataset.t === typeToTab(cur.type))) return;
        mount(snapshot(tabToType(b.dataset.t, cur?.type)));
      });

      /** 按 preset 重建字段区并重绑事件：首次打开与切类型都走这里。 */
      function mount(nextPreset) {
        const data = txFormData(t, nextPreset);
        cur = data;
        /* 高亮当前页签（页签常驻，只换 class）。买卖态高亮的是合出来的
           「证券交易」页签，配色跟着方向走 —— 买入靛蓝、卖出琥珀，
           保留原先两个页签的视觉区分。 */
        $$('button[data-t]', tabsEl).forEach(b => {
          const isCur = b.dataset.t === typeToTab(data.type);
          const tone = b.dataset.t === 'trade' ? (data.type === 'sell' ? 'sell' : 'buy') : '';
          b.className = isCur ? `active ${tone || (txTabs().find(([k]) => k === b.dataset.t) || [])[2] || ''}` : '';
        });
        /* 形态不同字段数不同 ⇒ 弹窗高度会变，重建后把滚动位置还回去，
           免得用户翻到下面点一下页签又被弹回顶部。 */
        const keepScroll = scroller.scrollTop;
        fieldsEl.innerHTML = txFieldsHtml(data, txFormExtras(data, t, nextPreset));
        scroller.scrollTop = keepScroll;
        bindFields(data);
      }

      /** 绑定当前形态字段区的事件。字段区每次重建，所以这里每次都要重绑。 */
      function bindFields(data) {
        const type = data.type;
        const exchangeMode = type === 'exchange';
        const tradeMode = type === 'buy' || type === 'sell';
        const accSel = $('#tx-acc');
        const toSel = $('#tx-to');

        /* ------------------------------------------------------------
         * 交易对象：手输 + 联想。
         * 库里没有的名字**不在这里建** —— 只把名字留在输入框里，
         * 真正建档是点「保存」之后（见保存逻辑）。所以关掉弹窗不留垃圾数据。
         * ------------------------------------------------------------ */
        const partyEl = $('#tx-party', modal);
        if (partyEl) {
          createCombo({
            input: partyEl,
            list: $('#tx-party-panel', modal),
            getItems: () => DB.parties.map(p => ({ name: p.name, hint: p.kind })),
            onPick: () => { /* 名字已经填进输入框了，这里没有别的事要做 */ },
          });
        }

        /* ------------------------------------------------------------
         * 标签：手输 + 联想 + 逗号批量。
         * 已选项以 pill 呈现（pill 上的 × 负责移除），输入框只负责「再加一个」。
         * 逗号 / 回车 = 确认当前这一段；确认时先在库里找同名，找不到就**先挂成
         * 前端的 pill**，同样等保存时才真正建 —— 用户敲了「卡卡,西西」又点了
         * 取消，这两个字就不该出现在标签管理里。
         * ------------------------------------------------------------ */
        const tagWrap = modal.querySelector('#tx-tags');
        const tagInput = $('#tx-tag-input', modal);

        /** 重画已选 pill 行。cur.tagNames 是唯一真相源，DOM 只是它的投影。 */
        const paintTags = () => {
          if (!tagWrap) return;
          tagWrap.innerHTML = cur.tagNames.map(n => `<span class="pill active static" data-tag-name="${escapeHtml(n)}"><span class="swatch" style="background:${tagColorOf(n)}"></span>${escapeHtml(n)}<span class="x" data-tag-del="${escapeHtml(n)}" title="移除">×</span></span>`).join('');
        };

        /* 加一个标签。同名的只留一个（大小写不敏感，DB 里存的是什么就显示什么），
         * 已经选过的直接跳过 —— 重复添加没有意义，界面上多个一样的 pill 只会让人
         * 以为保存会存两条。 */
        const addTag = raw => {
          const name = String(raw || '').trim();
          if (!name) return false;
          const hit = DB.tags.find(x => String(x.name).toLowerCase() === name.toLowerCase());
          const finalName = hit ? hit.name : name;
          if (cur.tagNames.some(x => x.toLowerCase() === finalName.toLowerCase())) return false;
          cur.tagNames.push(finalName);
          paintTags();
          return true;
        };

        if (tagWrap) tagWrap.addEventListener('click', e => {
          const del = e.target.closest('[data-tag-del]');
          if (!del) return;
          cur.tagNames = cur.tagNames.filter(x => x !== del.dataset.tagDel);
          paintTags();
        });

        if (tagInput) {
          const tagCombo = createCombo({
            input: tagInput,
            list: $('#tx-tag-panel', modal),
            clearOnPick: true,
            getItems: () => DB.tags.map(tg => ({
              name: tg.name, color: tg.color,
              picked: cur.tagNames.some(x => x.toLowerCase() === String(tg.name).toLowerCase()),
            })),
            onPick: item => { addTag(item.name); tagInput.focus(); },
          });

          /* 逗号 = 确认这一段。必须在 combo 之前拦：combo 的 keydown 只认
             方向键 / 回车 / Esc，逗号会原样落进输入框。 */
          tagInput.addEventListener('keydown', e => {
            if (e.key !== ',' && e.key !== '，') return;
            e.preventDefault();
            e.stopPropagation();
            /* 输入框里可能有「卡卡,西西」这样一整串（用户先打完再补逗号），
               所以按分隔符全切一次，而不是只取光标前那一段。 */
            const parts = splitTagInput(tagInput.value);
            if (!parts.length) return;
            parts.forEach(addTag);
            tagInput.value = '';
            tagCombo.close();
          });
        }
        paintTags();

        /* ------------------------------------------------------------
         * 兑币：转出金额 / 成交汇率 / 转入金额 三项互相关联。
         * 以「被改动的那一项」为准补出其余项，绝不反向覆盖用户正在输入的字段。
         * 汇率与折本位币一律向后端要（/api/meta/fx-preview），
         * 保证表单上显示的数字就是最终落库的数字。
         * ------------------------------------------------------------ */
        let fxState = { key: '', rates: null, pnl: null };
        let linking = false;
        let pendingLink = null;
        let pnlTimer = null;

        if (exchangeMode) {
          const amtEl = $('#tx-amount'), rateEl = $('#tx-rate'), toAmtEl = $('#tx-to-amount');
          const dateEl = $('#tx-date');

          const pairOf = () => ({ from: accById(accSel.value), to: accById(toSel.value) });
          const pairUsable = () => {
            const { from, to } = pairOf();
            return !!(from && to && from.id !== to.id && from.currency !== to.currency);
          };

          async function loadRates() {
            const { from, to } = pairOf();
            if (!from || !to) { fxState = { key: '', rates: null }; return null; }
            const on = dateEl.value || todayStr();
            const key = `${from.currency}>${to.currency}@${on}`;
            if (fxState.key === key) return fxState.rates;
            try {
              fxState.rates = await API.fxPreview({
                fromCurrency: from.currency, toCurrency: to.currency, on,
              });
            } catch (err) { fxState.rates = null; }
            fxState.key = key;
            return fxState.rates;
          }

          function paint() {
            const box = $('#tx-fx-hint');
            if (!box) return;                     /* 弹窗可能已被关闭，定时器回调要防这一手 */
            const { from, to } = pairOf();
            $('#tx-from-cur').textContent = from ? from.currency : '';
            $('#tx-to-cur').textContent = to ? to.currency : '';
            if (!from || !to) { box.textContent = '请选择转出账户与转入账户'; return; }
            if (from.currency === to.currency) {
              box.innerHTML = `<span style="color:var(--exp)">兑币要求两边币种不同，当前都是 ${escapeHtml(from.currency)}</span>`;
              return;
            }
            if (!fxState.rates) { box.textContent = ''; return; }
            const bits = [
              `1 ${fxState.rates.fromCurrency} ≈ ${num(fxState.rates.crossRate).toFixed(4)} ${fxState.rates.toCurrency}`,
            ];
            const amt = num(amtEl.value);
            if (amt > 0) bits.push(`折本位币 ${fmtBase(amt * num(fxState.rates.fromRate))}`);
            bits.push('按当日中间价折算，与落库一致');
            /* 汇兑损益要看「实际转入金额」，后端算好再贴上来 —— 正为收益、负为损失 */
            box.innerHTML = escapeHtml(bits.join(' · '))
              + (fxState.pnl ? `<div style="margin-top:4px">${fxPnlTag(fxState.pnl.fxGain, '本次')}</div>` : '');
          }

          /* 转入金额每次按键都变，这里轻量防抖：落定 260ms 后再向后端要一次损益 */
          function schedulePnl() {
            if (pnlTimer) clearTimeout(pnlTimer);
            pnlTimer = setTimeout(async () => {
              pnlTimer = null;
              const { from, to } = pairOf();
              const amt = num(amtEl.value), toAmt = num(toAmtEl.value);
              if (!pairUsable() || !(amt > 0) || !(toAmt > 0)) {
                fxState.pnl = null;
                paint();
                return;
              }
              try {
                fxState.pnl = await API.fxPreview({
                  fromCurrency: from.currency, toCurrency: to.currency,
                  on: dateEl.value || todayStr(),
                  amount: amt, toAmount: toAmt,
                });
              } catch (err) { fxState.pnl = null; }
              paint();
            }, 260);
          }

          /** changed: accounts | amount | rate | toAmount | refresh */
          async function link(changed, { resetRate = false } = {}) {
            if (linking) { pendingLink = [changed, { resetRate }]; return; }
            linking = true;
            try {
              const rates = await loadRates();
              const amt = num(amtEl.value);
              if (changed === 'accounts' || changed === 'refresh') {
                /* 账户/日期一变，原成交汇率失效：按中间价重置（用户已填则保留） */
                if (rates && pairUsable() && (!rateEl.value || (resetRate && changed === 'accounts'))) {
                  rateEl.value = rates.crossRate ? String(rate6(rates.crossRate)) : '';
                }
                if (amt > 0 && !toAmtEl.value && num(rateEl.value) > 0) {
                  toAmtEl.value = String(round2(amt * num(rateEl.value)));
                }
              } else if (changed === 'amount' || changed === 'rate') {
                const rate = num(rateEl.value);
                if (amt > 0 && rate > 0) toAmtEl.value = String(round2(amt * rate));
              } else if (changed === 'toAmount') {
                const to = num(toAmtEl.value);
                if (amt > 0 && to > 0) rateEl.value = String(rate6(to / amt));
              }
              schedulePnl();
              paint();
            } finally {
              linking = false;
              if (pendingLink) {
                const [nextChanged, nextOpts] = pendingLink;
                pendingLink = null;
                link(nextChanged, nextOpts);
              }
            }
          }

          accSel.addEventListener('change', () => {
            const from = accById(accSel.value);
            const to = accById(toSel.value);
            /* 两边同币种时自动改选一个可用账户，减少手工纠错 */
            if (from && (!to || to.id === from.id || to.currency === from.currency)) {
              const cand = DB.accounts.find(a => !a.archived && isFundingAcc(a)
                && a.id !== from.id && a.currency !== from.currency);
              toSel.value = cand ? cand.id : '';
            }
            link('accounts', { resetRate: true });
          });
          toSel.addEventListener('change', () => link('accounts', { resetRate: true }));
          amtEl.addEventListener('input', () => link('amount'));
          rateEl.addEventListener('input', () => link('rate'));
          toAmtEl.addEventListener('input', () => link('toAmount'));
          dateEl.addEventListener('change', () => { fxState = { key: '', rates: null }; link('refresh'); });
          link('refresh');
        } else if (tradeMode) {
          /* 买入/卖出：金额 = 数量 × 单价 ± 费用，四项联动。
             金额**不再被强制**等于 数量 × 单价 —— 那个约束会让手续费无处安放，
             只能另开一笔支出，从而把手续费算进「生活支出」的统计里（G7）。

             账户腿只有**资金账户**（买入的付款方 / 卖出的收款方）。承载数量与成本的
             那条腿是后端按标的自动维护的「持仓科目」，前端拿不到它的 id 也不需要，
             所以「数量」的币种标签直接取**标的代码** —— 它才是数量的计价单位。 */
          const qtyEl = $('#tx-qty'), priceEl = $('#tx-price'), amtEl = $('#tx-amount');
          const feeEl = $('#tx-fee'), formulaEl = $('#tx-amt-formula');
          const secCurEl = $('#tx-sec-cur'), fundCurEl = $('#tx-fund-cur');
          const kindEl = $('#tx-kind'), insEl = $('#tx-instrument');
          const insNameEl = $('#tx-instrument-name'), insHintEl = $('#tx-ins-name-hint');

          /** 名称输入框跟随「代码是否已注册」在只读 / 可填之间切换。
           *  已注册 ⇒ 名称由注册表说了算（只读），避免在流水里顺手改掉一只票的名字；
           *  未注册 ⇒ 可填，保存时后端据此当场建档（`ledger.register_instrument`）。
           *
           *  ⚠️ 查表**必须用真注册表**，不能用 `curByCode()` —— 它查不到时会返回一个
           *  `{ code, name: code }` 的兜底对象，`name` 非空 ⇒ 未注册被误判成已注册，
           *  新标的的名称框会被锁成代码本身，用户再也填不进名称。
           *  归一化同样必须与后端一致（`strip().upper()`），否则用户打了小写，
           *  前端查不到、后端查得到，两侧对「这只标的注册了没有」判断相反。 */
          function paintInstrumentName() {
            if (!insNameEl) return;
            const code = ((insEl && insEl.value) || '').trim().toUpperCase();
            const row = code ? (DB.currencies || []).find(x => x.code === code) : null;
            const registered = !!(row && row.name);
            if (registered && insNameEl.value !== row.name) insNameEl.value = row.name;
            insNameEl.readOnly = registered;
            if (insHintEl) {
              insHintEl.textContent = registered ? '（跟随已有标的，不可改）' : '（新标的需填写）';
            }
          }

          function paintTradeLabels() {
            const acc = accById(accSel.value);
            if (fundCurEl) fundCurEl.textContent = acc ? acc.currency : '';
            if (secCurEl) {
              secCurEl.textContent = ((insEl && insEl.value) || '').trim().toUpperCase();
            }
            paintInstrumentName();
          }

          /* 方向开关：切 buy ⇄ sell 走的是和切页签同一套机制（快照 → 重建字段区），
             所以数量 / 单价 / 费用 / 标的全都会带过去，只有金额按新的费用符号重算。
             ⚠️ 必须重建而不能就地改几个文案 —— 费用提示（计入成本 / 冲减收入）
             与金额公式的正负号都是**按方向取的**，漏一处就会算错且不报错。 */
          const dirWrap = $('#tx-direction', modal);
          if (dirWrap) dirWrap.addEventListener('click', e => {
            const b = e.target.closest('button[data-dir]');
            if (!b || b.dataset.dir === type) return;
            mount(snapshot(b.dataset.dir));
          });

          /** 金额框的公式提示：让用户看得见「金额是算出来的，不用手填」。 */
          function paintTradeFormula() {
            if (!formulaEl) return;
            const qty = num(qtyEl.value), price = num(priceEl.value);
            const fee = num(feeEl && feeEl.value);
            formulaEl.textContent = (qty > 0 && price > 0)
              ? `= ${qty} × ${price} ${type === 'sell' ? '−' : '+'} ${fee}`
              : '（填数量与单价后自动计算）';
          }

          /* 「类型」只决定「标的代码」的**候选项**：换类型就重建 datalist，
             否则会留下一批与类型不符的建议项（选了会被后端按类型不符拒掉）。
             已填的代码不清空 —— 用户可能正要改类型来纠正它。 */
          if (kindEl) kindEl.addEventListener('change', () => {
            const listEl = document.getElementById('tx-ins-list');
            if (listEl) listEl.innerHTML = insCodeOptions(kindEl.value);
            paintTradeLabels();
          });
          if (insEl) {
            insEl.addEventListener('input', paintTradeLabels);
            insEl.addEventListener('change', paintTradeLabels);
          }

          /* 「+ 新增标的」：弹窗只有一个挂载点，所以先快照本表单、关掉它，
             再开「新增标的」；保存成功后带着新标的代码回到本表单。
             reload() 之后 DB.currencies 才含有新标的，下拉因此能选中它。 */
          const addInsBtn = $('#tx-add-instrument');
          if (addInsBtn) addInsBtn.addEventListener('click', () => {
            const keep = snapshot(type);
            closeModal();
            openInstrumentForm({ kind: keep.kind }, code => {
              /* 类型以新标的自己的 kind 为准：用户可能在新标的表单里改了类型，
                 沿用旧的会让「标的」下拉里根本列不出这只新票。 */
              const cur2 = DB.currencies.find(c => c.code === code);
              openTxForm(t ? t.id : null, {
                ...keep, kind: (cur2 && cur2.kind) || keep.kind, instrument: code,
              }, onSaved);   // 重开表单也要带着回调，否则这一趟的保存又「没人通知」
            });
          });

          let tradeLinking = false;
          function tradeLink(changed) {
            if (tradeLinking) return;
            tradeLinking = true;
            try {
              const qty = num(qtyEl.value), price = num(priceEl.value);
              const fee = num(feeEl && feeEl.value);
              if (changed === 'amount') {
                /* 手填金额 ⇒ 反推单价（已知总价反算单价的用法）。
                   费用方向仍按买卖取号：买 = (金额 − 费) / 量，卖 = (金额 + 费) / 量 */
                const amt = num(amtEl.value);
                const net = type === 'sell' ? amt + fee : amt - fee;
                if (amt > 0 && qty > 0) priceEl.value = String(rate6(net / qty));
              } else if (qty > 0 && price > 0) {
                /* 数量 / 单价 / 费用 任一变动，金额一律按公式重算 */
                amtEl.value = String(tradeAmount(type, qty, price, fee));
              }
              paintTradeFormula();
              paintTradeLabels();
            } finally {
              tradeLinking = false;
            }
          }

          qtyEl.addEventListener('input', () => tradeLink('qty'));
          priceEl.addEventListener('input', () => tradeLink('price'));
          amtEl.addEventListener('input', () => tradeLink('amount'));
          if (feeEl) feeEl.addEventListener('input', () => tradeLink('fee'));
          accSel.addEventListener('change', paintTradeLabels);
          paintTradeLabels();
          /* 重建后立刻按公式对一次账：切页签、+ 新增标的往返一趟回来，
             金额都该是「数量 × 单价 ± 费用」，而不是上次留下来的旧数。 */
          tradeLink('render');
        } else {
          /* ------------------------------------------------------------
           * 币种 ⇄ 账户：币种是账户下拉的**过滤条件**，账户是币种的**来源**。
           *  - 改币种 ⇒ 两个账户下拉都按新币种重列，选中的那条币种不符就退回「请选择」；
           *  - 改账户 ⇒ 把它的币种写进 `#tx-cur`，再重列（转账的另一条腿也跟着换）。
           * 两步都会重绘下拉，但**程序化改 `.value` 不触发 change**，
           * 所以不存在「改账户 → 改币种 → 又回头改账户」的回环。
           * ------------------------------------------------------------ */
          const curSel = $('#tx-cur');
          const repaintAccounts = () => {
            const cur = curSel ? curSel.value : '';
            /* 币种符不合的下拉就清空选择 —— 保留下来只会让用户存下一笔
               「账户与币种打架」的流水（报不报错看后端，看不出来是常态）。 */
            const keep = id => {
              const a = accById(id);
              return (a && (!cur || a.currency === cur)) ? a.id : '';
            };
            if (accSel) accSel.innerHTML = optAccounts(keep(accSel.value), { currency: cur });
            if (toSel) {
              toSel.innerHTML = `<option value="">— 选择转入账户 —</option>`
                + optAccounts(keep(toSel.value), { forTransfer: true, currency: cur });
            }
          };
          if (curSel) curSel.addEventListener('change', repaintAccounts);
          if (accSel) accSel.addEventListener('change', () => {
            const a = accById(accSel.value);
            if (a && curSel) curSel.value = a.currency;
            repaintAccounts();
          });
          if (toSel) toSel.addEventListener('change', () => {
            const a = accById(toSel.value);
            if (a && curSel) curSel.value = a.currency;
            repaintAccounts();
            paintTTypeHint();
          });

          /* ------------------------------------------------------------
           * 转账「类型」：内转 ⇄ 往来。往来类型一选，交易对象框要出现
           * （内转时它压根不该在），这只能靠重建字段区 —— 与切页签同一套
           * 机制（快照 → mount），金额 / 账户 / 标签全都跟着走，不丢字段。
           * ------------------------------------------------------------ */
          const ttypeSel = $('#tx-ttype', modal);
          if (ttypeSel) ttypeSel.addEventListener('change', () => {
            mount(snapshot(type));
          });

          /** 往来类型的方向提示：告诉用户「转出腿放在应付类科目 = 借入」。
           *  提示按**当前两个账户的实际性质**现算（负债转出 → 「借入 · 对方余额 −」
           *  这类读法），不预设用户建了什么科目 —— 往来科目是用户自建的，
           *  名称千差万别，只有性质（资产 / 负债）是可靠判据。 */
          function paintTTypeHint() {
            const hint = $('#tx-ttype-hint', modal);
            if (!hint) return;
            const from = accById(accSel.value);
            const to = toSel ? accById(toSel.value) : null;
            const ttype = $('#tx-ttype') ? $('#tx-ttype').value : 'internal';
            const lbl = transferTypeLabel(ttype) || ttype;
            if (!from || !to) { hint.textContent = '选择转出 / 转入账户后，这里会解读这笔往来的方向。'; return; }
            const fromLiab = from.nature === 'liability';
            const toLiab = to.nature === 'liability';
            if (fromLiab && !toLiab) {
              hint.innerHTML = `这笔 <b>${escapeHtml(lbl)}</b> 记作：<b>钱进入我方账户</b>（转出腿挂在负债科目「${escapeHtml(from.name)}」上）⇒ 交易对象往来余额 <b>−${escapeHtml(String(num($('#tx-amount').value) || 0))}</b>（${escapeHtml(lbl)}方向：我欠对方）。`;
            } else if (!fromLiab && toLiab) {
              hint.innerHTML = `这笔 <b>${escapeHtml(lbl)}</b> 记作：<b>钱流出我方账户</b>（转入腿挂在负债科目「${escapeHtml(to.name)}」上）⇒ 交易对象往来余额 <b>+${escapeHtml(String(num($('#tx-amount').value) || 0))}</b>（${escapeHtml(lbl)}方向：还掉 / 抵减我欠对方的往来）。`;
            } else if (!fromLiab && !toLiab) {
              hint.innerHTML = `两个账户都是资产类。若这是给出去的往来（${escapeHtml(lbl)}），应把「${escapeHtml(to.name)}」换成应收类科目（如「应收借款」，建为资产），交易对象余额才会 +；目前这样记不会形成往来方向。`;
            } else {
              hint.innerHTML = `两个账户都是负债类 —— 这种摆位记不出方向明确的往来，建议其中一腿换成资产类账户。`;
            }
          }
          if (ttypeSel) {
            paintTTypeHint();
            accSel.addEventListener('change', paintTTypeHint);
            const amtElForHint = $('#tx-amount');
            if (amtElForHint) amtElForHint.addEventListener('input', paintTTypeHint);
          }
        }

        /* 附件交互：字段区每次重建都要重绑，但状态在 onMount 顶层保留 */
        const attAddBtn = $('#tx-attachment-add', modal);
        const attInput = $('#tx-attachment-input', modal);
        if (attAddBtn) {
          attAddBtn.addEventListener('click', () => attInput.click());
          /* 选文件后立即上传，不等保存 */
          attInput.addEventListener('change', async () => {
            const files = Array.from(attInput.files);
            attInput.value = '';
            for (const f of files) {
              const controller = new AbortController();
              const uploadId = 'up_' + Math.random().toString(36).slice(2, 10);
              uploadingFiles.push({ id: uploadId, name: f.name, controller });
              renderAttachments();
              try {
                const att = await API.attachmentUpload(f, 'transaction', tempRefId, controller.signal);
                currentAttachments.push(att);
              } catch (e) {
                if (e.name === 'AbortError') {
                  /* 用户主动取消，不提示 */
                } else {
                  toast(`附件「${f.name}」上传失败`, 'error');
                }
              } finally {
                uploadingFiles = uploadingFiles.filter(u => u.id !== uploadId);
                renderAttachments();
              }
            }
          });
          $('#tx-attachment-list', modal).addEventListener('click', e => {
            const cancel = e.target.closest('[data-att-cancel]');
            if (cancel) {
              const id = cancel.dataset.attCancel;
              const u = uploadingFiles.find(x => x.id === id);
              if (u) u.controller.abort();
              return;
            }
            const del = e.target.closest('[data-att-del]');
            if (del) {
              const id = del.dataset.attDel;
              currentAttachments = currentAttachments.filter(a => a.id !== id);
              removedAttachmentIds.push(id);
              renderAttachments();
              return;
            }
            const view = e.target.closest('[data-att-view]');
            if (view) window.open(API.attachmentViewUrl(view.dataset.attView), '_blank');
          });
          renderAttachments();
        }
      }

      /* 保存 / 删除挂在页脚上（页脚不参与重建 ⇒ 只绑一次） */
      $('#tx-save', modal).addEventListener('click', async () => {
        const type = cur.type;
        const exchangeMode = type === 'exchange';
        const tradeMode = type === 'buy' || type === 'sell';
        const toSel = $('#tx-to');
        const accId = $('#tx-acc').value;
        const toId = toSel ? (toSel.value || null) : null;
        /* 交易对象 / 标签此刻还只是**名字**（可能一个都不存在于库里）。
           解析成 id 的动作放在保存流程里、所有必填校验都过了之后 ——
           校验没过就不该在库里留下刚敲进去的名字。
           🚨 证券交易**恒按「没有交易对象」处理**，不能走 `cur.partyName` 兜底：
           那个字段是「先填了交易对象、又切到证券交易」时快照带过来的残留
           （见 `snapshot()`），照单全收会给一笔买入凭空建档一个商户。 */
        /* 转账的往来类型（转账形态才有下拉；其他形态恒 internal）。
           提前到这里取值：下面的 partyName 计算与 v 构造都要读它。 */
        const v_transferType = type === 'transfer'
          ? ($('#tx-ttype') ? $('#tx-ttype').value : (cur.transferType || 'internal'))
          : 'internal';
        const partyName = tradeMode
          ? ''
          /* 内转转账也不带交易对象：往来转账切回内转时，快照里的 partyName 是
             残留（对象框已随字段区一起消失），照旧提交会给一笔普通转账挂上
             无意义的对象 —— 与证券交易那条同源的取舍。 */
          : (type === 'transfer' && v_transferType === 'internal')
          ? ''
          : ($('#tx-party') ? $('#tx-party').value : (cur.partyName || '')).trim();
        /* 输入框里可能还剩没按回车的那截（`卡卡,西西`），一并算进去 */
        const tagNames = [...cur.tagNames, ...splitTagInput($('#tx-tag-input')?.value)]
          .map(s => String(s).trim()).filter(Boolean);
        const v = {
          type,
          accountId: accId,
          toAccountId: toId,
          amount: num($('#tx-amount').value),
          date: $('#tx-date').value || todayStr(),
          /* 可选时刻：空串 → null（不记时刻），有值 → "HH:MM" */
          time: $('#tx-time') ? ($('#tx-time').value || null) : null,
          partyId: null,
          tagIds: [],
          note: $('#tx-note').value,
        };
        if (exchangeMode) {
          /* 只提交两笔实际金额；rate 不传，结算汇率一律由后端按当日中间价解析 */
          v.toAmount = num($('#tx-to-amount').value) || null;
        } else if (tradeMode) {
          v.qty = num($('#tx-qty').value);
          v.price = num($('#tx-price').value);
          /* 标的代码是**手输**的：后端据此解析（必要时新建）那条持仓腿。
             代码统一大写，与后端 `resolve_instrument` 的归一化一致 ——
             否则「600519」与「600519 」在本地查得到、到后端却是两只不同的标的。 */
          v.instrument = ($('#tx-instrument').value || '').trim().toUpperCase();
          /* 名称 / 类型：只在**这只标的还没注册过**时被后端采用（当场建档）。
             已注册的标的一律以注册表为准 —— 那两个输入框在前端也已锁成只读。 */
          v.instrumentKind = $('#tx-kind').value;
          v.instrumentName = ($('#tx-instrument-name').value || '').trim();
        } else {
          v.currency = $('#tx-cur').value;
          v.category = $('#tx-cat') ? $('#tx-cat').value : firstCategory('expense');
          /* 转账的往来类型：随表单提交（非转账形态由后端归一为 internal，
             这里只在转账形态下带这个字段，避免语义混入其他类型）。 */
          if (type === 'transfer') v.transferType = v_transferType;
        }

        if (!v.accountId) return toast('请选择账户', 'error');
        if (v.amount <= 0) return toast('请输入金额', 'error');
        if (type === 'transfer' && !v.toAccountId) return toast('请选择转入账户', 'error');
        if (type === 'transfer' && v.toAccountId === v.accountId) return toast('转入账户不能与转出账户相同', 'error');
        /* 往来类型的转账必须有交易对象 —— 与后端 _prepare_transaction 的校验同一条
           规则，前端先拦一道省一次网络往返；后端那道仍在（/import 之类的旁路靠它）。 */
        if (type === 'transfer' && v_transferType !== 'internal' && !partyName) {
          return toast(`往来类型（${transferTypeLabel(v_transferType)}）需填写交易对象`, 'error');
        }
        if (exchangeMode) {
          const from = accById(accId), to = accById(toId);
          if (!v.toAccountId) return toast('请选择转入账户', 'error');
          if (v.toAccountId === v.accountId) return toast('转入账户不能与转出账户相同', 'error');
          if (from && to && from.currency === to.currency) return toast('兑币的转出与转入账户币种必须不同', 'error');
          if (!(v.toAmount > 0)) return toast('请填写转入金额或成交汇率', 'error');
        }
        if (tradeMode) {
          if (!v.instrument) return toast('请填写标的代码', 'error');
          /* 未注册的代码要连名称一起带上，后端才能当场建档 ——
             没有名称的标的会在持仓页显示成一行代码，而且没有回头路可改。 */
          if (!DB.currencies.some(x => x.code === v.instrument) && !v.instrumentName) {
            return toast('这是新标的，请填写标的名称', 'error');
          }
          if (!v.instrumentKind) return toast('请选择标的类型', 'error');
          if (!(v.qty > 0)) return toast('请输入数量', 'error');
          if (!(v.price > 0)) return toast('请输入成交单价', 'error');
        }

        try {
          if (uploadingFiles.length > 0) return toast('请等待附件上传完成或取消上传', 'error');

          /* ---- 名字 → id：库里没有的当场建档 ----
             放在所有必填校验之后：表单没填对就返回的话，不该顺手建出一堆
             一次性的标签 / 交易对象。⚠️ 建档在「先标签后交易对象」也无妨 ——
             两者彼此独立，没有先后依赖；真建到一半失败，已建的那几个会在
             标签管理里以「0 次使用」的形态出现，与用户手工建等价。 */
          v.tagIds = [];
          for (const name of tagNames) {
            const hit = DB.tags.find(x => String(x.name).toLowerCase() === name.toLowerCase());
            /* 同名再建一次会被后端 `create_tag` 拒掉（RepositoryError「同名标签已存在」），
               所以这里先查再建；万一库里刚被别人建了（DB 快照过期），失败也别打断记账 ——
               标签只是附加信息，为它把整笔记账拦下来不划算。 */
            v.tagIds.push(hit ? hit.id : await API.createTag({ name, color: tagColorOf(name) })
              .then(t => t.id).catch(() => null));
          }
          v.tagIds = v.tagIds.filter(Boolean);

          if (partyName) {
            const hit = DB.parties.find(x => String(x.name).toLowerCase() === partyName.toLowerCase());
            if (hit) v.partyId = hit.id;
            else {
              /* 新建交易对象：`kind` 给默认的「商户」。`create_party` 不像
                 `create_tag` 那样查重名，所以前端必须自己先查过（上面查过了）。 */
              const p = await API.createParty({ name: partyName, kind: '商户' });
              v.partyId = p.id;
            }
          }

          /* 先建/改流水；新建模式下附件已上传到 tempRefId，需 rebind 到真实 tx.id */
          let txId;
          if (t) {
            await API.updateTransaction(t.id, v);
            txId = t.id;
          } else {
            const created = await API.createTransaction(v);
            txId = created.id;
            if (currentAttachments.length > 0) {
              try { await API.attachmentRebind('transaction', tempRefId, txId); }
              catch (e) { /* rebind 失败不阻断，附件仍挂在 tempRefId 下 */ }
            }
          }
          /* 删除标记删除的附件 */
          for (const id of removedAttachmentIds) {
            try { await API.attachmentDelete(id); }
            catch (e) { /* 删除失败不阻断 */ }
          }
          closeModal();
          await reload();
          toast(t ? '已更新' : '已保存', 'success');
          /* 调用方的页面可能手上还攥着旧数据（资产页的 `ASSET_DETAIL.links`
             就是一份独立取的快照）—— 保存后让它自己补一次。失败不阻断：
             数据已经存好了，回调嗝屁最多是那个页面显示旧值到下次刷新。 */
          if (onSaved) { try { await onSaved(); } catch (e) { /* 见上 */ } }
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
          /* 删除也是「这笔流水的数据变了」——资产页那边它会变成一条
             「流水已删除」，同样得让它重取一次。 */
          if (onSaved) { try { await onSaved(); } catch (e) { /* 不阻断 */ } }
        } catch (err) { handleError(err); }
      });

      mount(preset);

      /* 编辑模式：异步加载已绑定的附件（加载失败不阻断编辑） */
      if (t) {
        API.attachmentsList('transaction', t.id).then(list => {
          currentAttachments = Array.isArray(list) ? list : [];
          renderAttachments();
        }).catch(() => {});
      }
    },
  });
}
