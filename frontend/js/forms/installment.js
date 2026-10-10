/* ============================================================
 * 模态表单：分期。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, INSTS, accById, isFundingAcc } from '../core/store.js';
import {
    firstCategory,
    optAccounts,
    optCategories,
    optCurrencies,
    optIntervals,
    optParties,
    optRepayMethods,
  } from '../ui/form-controls.js';

export function openInstForm(id) {
  const inst = id
    ? (INSTS || []).find(x => x.id === id) || DB.installments.find(x => x.id === id)
    : null;
  const data = inst ? { ...inst } : {
    name: '', partyId: '',
    accountId: DB.accounts.find(isFundingAcc)?.id || DB.accounts[0]?.id || '',
    totalAmount: 0, currency: 'CNY',
    periods: 12, paidPeriods: 0, startDate: todayStr(), interval: 'monthly',
    feeRate: 0, repayMethod: 'flat', category: firstCategory('expense'),
    interestCategory: '', tagIds: [], note: '', status: 'active',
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
        <div class="field"><label>总金额（本金）</label><input class="input num" type="number" step="0.01" id="in-total" value="${data.totalAmount}"></div>
        <div class="field"><label id="in-fee-label">总手续费率（%）</label><input class="input num" type="number" step="0.0001" id="in-fee" value="${data.feeRate || 0}"></div>
        <div class="field"><label>还款方式</label><select class="select" id="in-method">${optRepayMethods(data.repayMethod || 'flat')}</select></div>
        <div class="field"><label>期数</label><input class="input num" type="number" id="in-periods" value="${data.periods}"></div>
        <div class="field"><label>已还期数</label><input class="input num" type="number" id="in-paid" value="${data.paidPeriods}"></div>
        <div class="field"><label>起始日期</label><input class="input" type="date" id="in-start" value="${data.startDate}"></div>
        <div class="field"><label>周期</label><select class="select" id="in-intv">${optIntervals(data.interval)}</select></div>
        <div class="field"><label>本金分类</label><select class="select" id="in-cat">${optCategories(data.category || firstCategory('expense'), 'expense')}</select></div>
        <div class="field" id="f-icat" style="display:none"><label>利息分类</label><select class="select" id="in-icat"><option value="">— 并入本金分类 —</option>${optCategories(data.interestCategory || '', 'expense')}</select></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="in-note" value="${escapeHtml(data.note || '')}"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="in-save">保存</button>`,
    onMount() {
      $('#in-acc').addEventListener('change', () => {
        const a = accById($('#in-acc').value); if (a) $('#in-cur').value = a.currency;
      });
      // 还款方式切换：贷款类方式下费率字段是「年利率」，并放开利息分类
      const syncMethod = () => {
        const isLoan = $('#in-method').value !== 'flat';
        $('#in-fee-label').textContent = isLoan ? '年利率（%）' : '总手续费率（%）';
        $('#f-icat').style.display = isLoan ? '' : 'none';
      };
      $('#in-method').addEventListener('change', syncMethod);
      syncMethod();
      $('#in-save').addEventListener('click', async () => {
        const v = {
          name: $('#in-name').value.trim(),
          partyId: $('#in-party').value || null,
          accountId: $('#in-acc').value,
          currency: $('#in-cur').value,
          totalAmount: num($('#in-total').value),
          feeRate: num($('#in-fee').value),
          repayMethod: $('#in-method').value,
          periods: num($('#in-periods').value),
          paidPeriods: num($('#in-paid').value),
          startDate: $('#in-start').value || todayStr(),
          interval: $('#in-intv').value,
          note: $('#in-note').value,
          status: data.status || 'active',
          category: $('#in-cat').value || firstCategory('expense'),
          interestCategory: $('#in-method').value !== 'flat' ? ($('#in-icat').value || '') : '',
          tagIds: data.tagIds || [],
        };
        if (!v.name) return toast('请填写计划名称', 'error');
        if (!v.accountId) return toast('请选择扣款账户', 'error');
        if (v.totalAmount <= 0) return toast('请输入总金额', 'error');
        if (v.periods <= 0) return toast('请输入正确的期数', 'error');
        if (v.paidPeriods > v.periods) return toast('已还期数不能大于总期数', 'error');
        if (v.repayMethod !== 'flat' && v.feeRate < 0) return toast('年利率不能为负数', 'error');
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
