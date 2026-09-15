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
  } from '../core/store.js';
import { openInstrumentForm } from '../forms/instrument.js';
import {
    firstCategory,
    insCodeDatalist,
    insCodeOptions,
    optAccounts,
    optCategories,
    optCurrencies,
    optFundingAccounts,
    optParties,
    optSecurityKinds,
  } from '../ui/form-controls.js';

/* ============================================================
 * 十七、模态表单
 * ============================================================ */

/* 兑币金额/汇率的展示精度：金额 2 位、成交汇率 6 位 */
export const amt2 = x => Math.round(num(x) * 100) / 100;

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

export function openTxForm(id, preset = {}) {
  const t = id ? DB.transactions.find(x => x.id === id) : null;
  const fxPair = pickFxPair(preset.accountId, preset.toAccountId);
  const data = t ? { ...t } : {
    type: preset.type || 'expense',
    // 默认账户必须是资金账户：DB.accounts[0] 现在是「资产」根科目，不能当资金腿
    accountId: preset.accountId
      || (DB.accounts.find(isFundingAcc)?.id || DB.accounts[0]?.id || ''),
    toAccountId: preset.toAccountId || '',
    amount: preset.amount ?? '', toAmount: preset.toAmount ?? '',
    currency: preset.currency || DB.settings.baseCurrency, date: preset.date || todayStr(),
    // 默认分类取该方向下第一个叶子：'other' 这个短码已被科目树叶子取代
    // 注意：这里还在对象字面量里，不能引用 data（TDZ），只能用 preset
    category: preset.category
      || firstCategory((preset.type || 'expense') === 'income' ? 'income' : 'expense'),
    partyId: preset.partyId || '',
    tagIds: preset.tagIds || [], note: preset.note || '',
  };
  const isTransfer = data.type === 'transfer';
  const isExchange = data.type === 'exchange';
  const isBuy = data.type === 'buy';
  const isSell = data.type === 'sell';
  const isTrade = isBuy || isSell;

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
  /* 费用（手续费 / 佣金）：纯前端联动字段，不落库 —— 它通过「金额」体现：
       买入金额 = 数量 × 单价 + 费用（费用资本化进持仓成本，不进收支统计）
       卖出金额 = 数量 × 单价 − 费用（费用冲减处置收入，计入已实现损益）
     编辑时从存量数据反推：费用 = |金额 − 数量 × 单价|，但**方向要按买卖各取一次** ——
     卖出那笔的 金额 < 数量×单价，直接照搬买入的减法会反推出一个负数手续费。 */
  const tradeFeeVal = !isTrade ? '' : (preset.fee || (
    t && num(t.amount) > 0 && num(t.qty) > 0 && num(t.price) > 0
      ? String(round2(
          (isSell ? -1 : 1) * (num(t.amount) - num(t.qty) * num(t.price))
        ))
      : ''
  ));
  /* 买卖的金额：编辑时 data 来自流水，但「切类型 / 新增标的」带回来的快照
     反映的是用户此刻填的内容，优先采用（0 视为未填，此时正好由联动重算）。 */
  if (isTrade && preset.amount) data.amount = preset.amount;

  /* 「成交汇率」是转出→转入的交叉汇率，纯前端联动字段，不落库。
     编辑时不能用后端的 t.rate —— 那是「转出币种→本位币」的结算汇率，语义不同，
     只能由 转入金额 / 转出金额 反推。 */
  const fxRateVal = !isExchange ? '' : (preset.fxRate ?? (
    t && num(t.amount) > 0 && num(t.toAmount) > 0
      ? String(rate6(num(t.toAmount) / num(t.amount)))
      : ''
  ));

  openModal({
    title: t ? '编辑交易' : '记一笔',
    body: `
      <div class="type-tabs" id="tx-type-tabs" style="margin-bottom:14px">
        <button data-t="expense" class="${data.type === 'expense' ? 'active exp' : ''}">支出</button>
        <button data-t="income"  class="${data.type === 'income' ? 'active inc' : ''}">收入</button>
        <button data-t="transfer" class="${data.type === 'transfer' ? 'active transfer' : ''}">转账</button>
        <button data-t="exchange" class="${data.type === 'exchange' ? 'active exchange' : ''}">兑币</button>
        <button data-t="buy" class="${data.type === 'buy' ? 'active buy' : ''}">买入</button>
        <button data-t="sell" class="${data.type === 'sell' ? 'active sell' : ''}">卖出</button>
      </div>
      ${isExchange ? `
      <div class="grid grid-2">
        <div class="field"><label>转出账户</label><select class="select" id="tx-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>转入账户</label><select class="select" id="tx-to"><option value="">— 选择转入账户 —</option>${optAccounts(data.toAccountId)}</select></div>
        <div class="field"><label>转出金额 <span class="muted small" id="tx-from-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>转入金额 <span class="muted small" id="tx-to-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-to-amount" value="${data.toAmount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>成交汇率</label><input class="input num" type="number" step="0.000001" id="tx-rate" value="${fxRateVal}" placeholder="留空则按中间价"></div>
        <div class="field"><label>日期</label><input class="input" type="date" id="tx-date" value="${data.date}"></div>
        <div class="field" style="grid-column:1/-1"><label>折算参考</label><div id="tx-fx-hint" class="muted small"></div></div>
        <div class="field" style="grid-column:1/-1"><label>交易对象</label><select class="select" id="tx-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field" style="grid-column:1/-1">
          <label>标签（可多选）</label>
          <div class="pill-row" id="tx-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="tx-note" value="${escapeHtml(data.note || '')}"></div>
      </div>` : isTrade ? `
      <div class="grid grid-2">
        <div class="field"><label>${isBuy ? '资金账户' : '资金账户'} <span class="muted small">${isBuy ? '（付款方）' : '（收款方）'}</span></label><select class="select" id="tx-acc">${optFundingAccounts(data.accountId)}</select></div>
        <div class="field"><label>类型</label><select class="select" id="tx-kind">${optSecurityKinds(tradeKindVal)}</select></div>
        <div class="field">
          <label>标的代码 <span class="muted small">可直接输入新代码</span></label>
          <div class="row" style="gap:8px">
            <input class="input" id="tx-instrument" list="tx-ins-list" style="flex:1"
                   value="${escapeHtml(tradeInstrumentVal)}" placeholder="如 600519 / SH.600519 / AAPL" autocomplete="off">
            <button class="btn" type="button" id="tx-add-instrument" title="去设置里新增标的">+ 新增</button>
          </div>
          ${insCodeDatalist(tradeKindVal, 'tx-ins-list')}
        </div>
        <div class="field">
          <label>标的名称 <span class="muted small" id="tx-ins-name-hint">${tradeInsNameLocked ? '（跟随标的，去设置里改）' : '（新标的需填写）'}</span></label>
          <input class="input" id="tx-instrument-name" value="${escapeHtml(tradeInsNameVal)}"
                 placeholder="如 贵州茅台" maxlength="32" ${tradeInsNameLocked ? 'readonly' : ''}>
        </div>
        <div class="field"><label>${isBuy ? '买入数量' : '卖出数量'} <span class="muted small" id="tx-sec-cur"></span></label><input class="input num" type="number" step="0.00000001" id="tx-qty" value="${tradeQtyVal}" placeholder="0"></div>
        <div class="field"><label>成交单价</label><input class="input num" type="number" step="0.000001" id="tx-price" value="${tradePriceVal}" placeholder="0.00"></div>
        <div class="field"><label>费用 <span class="muted small">${isBuy ? '手续费 · 计入持仓成本' : '手续费 · 冲减卖出收入'}</span></label><input class="input num" type="number" step="0.01" id="tx-fee" value="${tradeFeeVal}" placeholder="0.00"></div>
        <div class="field"><label>${isBuy ? '买入金额' : '卖出金额'} <span class="muted small">（含手续费）</span> <span class="muted small" id="tx-fund-cur"></span></label><input class="input num" type="number" step="0.01" id="tx-amount" value="${data.amount ?? ''}" placeholder="0.00"></div>
        <div class="field"><label>日期</label><input class="input" type="date" id="tx-date" value="${data.date}"></div>
        <div class="field" style="grid-column:1/-1"><label>交易对象</label><select class="select" id="tx-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field" style="grid-column:1/-1">
          <label>标签（可多选）</label>
          <div class="pill-row" id="tx-tags">
            ${DB.tags.map(tg => `<span class="pill ${((data.tagIds || []).includes(tg.id)) ? 'active' : ''}" data-tag="${tg.id}"><span class="swatch" style="background:${tg.color}"></span>${escapeHtml(tg.name)}</span>`).join('')}
          </div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="tx-note" value="${escapeHtml(data.note || '')}"></div>
      </div>` : `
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
      </div>`}
    `,
    footer: `
      <span style="flex:1"></span>
      ${t ? '<button class="btn danger" data-act="delete-current-tx">删除</button>' : ''}
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="tx-save">保存</button>
    `,
    onMount(modal) {
      let type = data.type;
      const exchangeMode = type === 'exchange';
      const tradeMode = type === 'buy' || type === 'sell';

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
        /* 费用是纯前端联动字段（不落库），快照必须显式带上，
           否则「新增标的」往返一趟就把用户填的手续费弄丢了 */
        fee: $('#tx-fee') ? num($('#tx-fee').value) : null,
        /* 买卖表单的标的（类型 + 代码）也要跟着走：
           在「计一笔」里来回切类型时，用户刚选好的那只票不该被清空 */
        kind: $('#tx-kind') ? $('#tx-kind').value : undefined,
        instrument: $('#tx-instrument') ? $('#tx-instrument').value : undefined,
        /* 名称尤其要带上：手输的新代码还没注册，名称此刻**只存在于这个输入框**，
           不跟着走的话「切类型」或「+ 新增」往返一趟就要用户重填一遍 */
        instrumentName: $('#tx-instrument-name') ? $('#tx-instrument-name').value : '',
        currency: $('#tx-cur') ? $('#tx-cur').value : (accById($('#tx-acc').value) || {}).currency,
        date: $('#tx-date').value || todayStr(),
        category: $('#tx-cat') ? $('#tx-cat').value : firstCategory('expense'),
        partyId: $('#tx-party') ? $('#tx-party').value : '',
        tagIds: Array.from(modal.querySelectorAll('#tx-tags .pill.active')).map(x => x.dataset.tag),
        note: $('#tx-note').value,
      });

      /* 切换收支 / 转账 / 兑币需要重建表单（字段不同），把已填内容带过去。
         ⚠️ 必须在 closeModal() 之前取快照 —— 关掉弹窗后表单 DOM 就没了。 */
      $$('#tx-type-tabs button', modal).forEach(b => b.addEventListener('click', () => {
        if (b.dataset.t === type) return;
        const keep = snapshot(b.dataset.t);
        closeModal();
        openTxForm(t ? t.id : null, keep);
      }));

      const accSel = $('#tx-acc');
      const toSel = $('#tx-to');
      const tagWrap = modal.querySelector('#tx-tags');
      if (tagWrap) tagWrap.addEventListener('click', e => {
        const p = e.target.closest('.pill'); if (!p) return;
        p.classList.toggle('active');
      });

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
          if (!box) return;                       /* 弹窗可能已被关闭，定时器回调要防这一手 */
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
                toAmtEl.value = String(amt2(amt * num(rateEl.value)));
              }
            } else if (changed === 'amount' || changed === 'rate') {
              const rate = num(rateEl.value);
              if (amt > 0 && rate > 0) toAmtEl.value = String(amt2(amt * rate));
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
        const feeEl = $('#tx-fee');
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
            insHintEl.textContent = registered ? '（跟随标的，去设置里改）' : '（新标的需填写）';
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
            const cur = DB.currencies.find(c => c.code === code);
            openTxForm(t ? t.id : null, {
              ...keep, kind: (cur && cur.kind) || keep.kind, instrument: code,
            });
          });
        });

        let tradeLinking = false;
        function tradeLink(changed) {
          if (tradeLinking) return;
          tradeLinking = true;
          try {
            const qty = num(qtyEl.value);
            const price = num(priceEl.value);
            const fee = num(feeEl && feeEl.value);
            const amt = num(amtEl.value);
            /* 费用对两条腿的方向相反：买入是付出（+），卖出是净收（−） */
            const signed = type === 'buy' ? fee : -fee;
            if (changed === 'qty' || changed === 'price' || changed === 'fee') {
              if (qty > 0 && price > 0) amtEl.value = String(round2(qty * price + signed));
            } else if (changed === 'amount') {
              if (amt > 0 && qty > 0) priceEl.value = String(rate6((amt - signed) / qty));
            }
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
      } else {
        if (accSel) accSel.addEventListener('change', () => {
          const a = accById(accSel.value);
          if (a) $('#tx-cur').value = a.currency;
        });
        if (toSel) toSel.addEventListener('change', () => {
          const a = accById(toSel.value);
          if (a) $('#tx-cur').value = a.currency;
        });
      }

      $('#tx-save').addEventListener('click', async () => {
        const accId = $('#tx-acc').value;
        const toId = toSel ? ($('#tx-to').value || null) : null;
        const v = {
          type,
          accountId: accId,
          toAccountId: toId,
          amount: num($('#tx-amount').value),
          date: $('#tx-date').value || todayStr(),
          partyId: $('#tx-party') ? ($('#tx-party').value || null) : null,
          tagIds: tagWrap ? Array.from(tagWrap.querySelectorAll('.pill.active')).map(x => x.dataset.tag) : [],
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
        }

        if (!v.accountId) return toast('请选择账户', 'error');
        if (v.amount <= 0) return toast('请输入金额', 'error');
        if (type === 'transfer' && !v.toAccountId) return toast('请选择转入账户', 'error');
        if (type === 'transfer' && v.toAccountId === v.accountId) return toast('转入账户不能与转出账户相同', 'error');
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

/** 新增标的（货币或证券）的弹窗表单。
 *
 *  :param preset: ``{ kind }`` —— 预选类型。从「记一笔 · 买入」的「+ 新增标的」
 *      进来时带着用户已经选好的类型，省一次重复选择；不传就是列表里的第一项。
 *  :param onSaved: 保存成功后的回调（收新标的代码）。买卖表单借它在加完标的后
 *      原地回到自己身上并选中那只新票 —— 弹窗只有一个挂载点，只能这样接力。
 */
