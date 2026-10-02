/* ============================================================
 * 模态表单：定期交易计划。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, RECURRING, accById, isFundingAcc, isTransferAcc } from '../core/store.js';
import {
    firstCategory,
    optAccounts,
    optCurrencies,
    optIntervals,
    optParties,
  } from '../ui/form-controls.js';

const TX_TYPES = [
  { v: 'expense', lbl: '支出' },
  { v: 'income', lbl: '收入' },
  { v: 'transfer', lbl: '转账' },
];

export function openRecForm(id) {
  const rec = id
    ? (RECURRING || []).find(x => x.id === id)
    : null;
  const data = rec ? { ...rec } : {
    name: '', partyId: '',
    txType: 'expense',
    accountId: DB.accounts.find(isFundingAcc)?.id || DB.accounts[0]?.id || '',
    toAccountId: '',
    amount: 0, currency: 'CNY',
    interval: 'monthly',
    startDate: todayStr(),
    periods: 0, executedCount: 0,
    category: firstCategory('expense'),
    tagIds: [], note: '', status: 'active',
  };

  const isTransfer = data.txType === 'transfer';

  openModal({
    title: rec ? '编辑定期交易' : '新增定期交易',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field"><label>计划名称</label><input class="input" id="rec-name" value="${escapeHtml(data.name)}" placeholder="如：每月房租"></div>
        <div class="field"><label>交易类型</label><select class="select" id="rec-type">${TX_TYPES.map(t => `<option value="${t.v}" ${t.v === data.txType ? 'selected' : ''}>${t.lbl}</option>`).join('')}</select></div>
        <div class="field" id="rec-acc-field"><label>${isTransfer ? '转出账户' : '扣款账户'}</label><select class="select" id="rec-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field" id="rec-toacc-field" style="${isTransfer ? '' : 'display:none'}"><label>转入账户</label><select class="select" id="rec-toacc">${optAccounts(data.toAccountId, { forTransfer: true })}</select></div>
        <div class="field" id="rec-party-field" style="${isTransfer ? 'display:none' : ''}"><label>交易对象</label><select class="select" id="rec-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="rec-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>每期金额</label><input class="input num" type="number" step="0.01" id="rec-amount" value="${data.amount}"></div>
        <div class="field"><label>总期数（0=无限期）</label><input class="input num" type="number" id="rec-periods" value="${data.periods}"></div>
        <div class="field"><label>起始日期</label><input class="input" type="date" id="rec-start" value="${data.startDate}"></div>
        <div class="field"><label>周期</label><select class="select" id="rec-intv">${optIntervals(data.interval)}</select></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="rec-note" value="${escapeHtml(data.note || '')}"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="rec-save">保存</button>`,
    onMount() {
      const typeSel = $('#rec-type');
      const accField = $('#rec-acc-field');
      const toAccField = $('#rec-toacc-field');
      const partyField = $('#rec-party-field');
      const accLabel = accField.querySelector('label');

      typeSel.addEventListener('change', () => {
        const isT = typeSel.value === 'transfer';
        toAccField.style.display = isT ? '' : 'none';
        partyField.style.display = isT ? 'none' : '';
        accLabel.textContent = isT ? '转出账户' : '扣款账户';
      });

      $('#rec-acc').addEventListener('change', () => {
        const a = accById($('#rec-acc').value); if (a) $('#rec-cur').value = a.currency;
      });

      $('#rec-save').addEventListener('click', async () => {
        const txType = typeSel.value;
        const v = {
          name: $('#rec-name').value.trim(),
          txType,
          accountId: $('#rec-acc').value,
          toAccountId: txType === 'transfer' ? $('#rec-toacc').value : null,
          partyId: txType !== 'transfer' ? ($('#rec-party').value || null) : null,
          currency: $('#rec-cur').value,
          amount: num($('#rec-amount').value),
          periods: num($('#rec-periods').value),
          startDate: $('#rec-start').value || todayStr(),
          interval: $('#rec-intv').value,
          note: $('#rec-note').value,
          status: data.status || 'active',
          category: data.category || firstCategory(txType),
          tagIds: data.tagIds || [],
        };
        if (!v.name) return toast('请填写计划名称', 'error');
        if (!v.accountId) return toast('请选择账户', 'error');
        if (txType === 'transfer' && !v.toAccountId) return toast('转账类型必须选择转入账户', 'error');
        if (v.amount <= 0) return toast('请输入每期金额', 'error');
        try {
          if (rec) await API.updateRecurring(rec.id, v);
          else await API.createRecurring(v);
          closeModal();
          await reload();
          toast(rec ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}