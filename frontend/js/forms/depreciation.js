/* ============================================================
 * 模态表单：折旧摊销。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, DEPRS, META, accById, NON_FUNDING_ASSET_TYPES, isContraAcc } from '../core/store.js';
import {
    firstCategory,
    optContraAccounts,
    optCurrencies,
    optIntervals,
    optNonFundingAccounts,
  } from '../ui/form-controls.js';

export function openDeprForm(id) {
  const depr = id
    ? (DEPRS || []).find(x => x.id === id) || DB.installments.find(x => x.id === id)
    : null;
  const data = depr ? { ...depr } : {
    name: '',
    accountId: DB.accounts.find(a => NON_FUNDING_ASSET_TYPES.includes(a.type))?.id || '',
    contraAccountId: DB.accounts.find(isContraAcc)?.id || '',
    totalAmount: 0, currency: 'CNY',
    periods: 36, paidPeriods: 0, startDate: todayStr(), interval: 'monthly',
    category: firstCategory('expense'), tagIds: [], note: '', status: 'active',
  };
  openModal({
    title: depr ? '编辑折旧' : '新增折旧摊销',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field"><label>计划名称</label><input class="input" id="in-name" value="${escapeHtml(data.name)}" placeholder="如：笔记本电脑折旧"></div>
        <div class="field"><label>原值科目</label><select class="select" id="in-acc">${optNonFundingAccounts(data.accountId)}</select></div>
        <div class="field"><label>备抵科目</label><select class="select" id="in-contra">${optContraAccounts(data.contraAccountId)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="in-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>原值金额</label><input class="input num" type="number" step="0.01" id="in-total" value="${data.totalAmount}"></div>
        <div class="field"><label>计提期数</label><input class="input num" type="number" id="in-periods" value="${data.periods}"></div>
        <div class="field"><label>已计提期数</label><input class="input num" type="number" id="in-paid" value="${data.paidPeriods}"></div>
        <div class="field"><label>开始计提日</label><input class="input" type="date" id="in-start" value="${data.startDate}"></div>
        <div class="field"><label>计提间隔</label><select class="select" id="in-intv">${optIntervals(data.interval)}</select></div>
        <div class="field"><label>折旧费用分类</label><select class="select" id="in-cat">${(function(){const cats=META.categories.expense||[];return cats.map(c=>{const pad=c.depth?'　'.repeat(c.depth):'';return `<option value="${c.v}"${c.v===data.category?' selected':''}>${pad}${c.ic||''} ${escapeHtml(c.lbl)}</option>`}).join('')})()}</select></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="in-note" value="${escapeHtml(data.note || '')}"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="in-save">保存</button>`,
    onMount() {
      $('#in-acc').addEventListener('change', () => {
        const a = accById($('#in-acc').value); if (a) $('#in-cur').value = a.currency;
      });
      $('#in-save').addEventListener('click', async () => {
        const v = {
          name: $('#in-name').value.trim(),
          accountId: $('#in-acc').value,
          contraAccountId: $('#in-contra').value,
          currency: $('#in-cur').value,
          totalAmount: num($('#in-total').value),
          periods: num($('#in-periods').value),
          paidPeriods: num($('#in-paid').value),
          startDate: $('#in-start').value || todayStr(),
          interval: $('#in-intv').value,
          note: $('#in-note').value,
          status: data.status || 'active',
          category: $('#in-cat').value || firstCategory('expense'),
          tagIds: data.tagIds || [],
          kind: 'depreciation',
        };
        if (!v.name) return toast('请填写计划名称', 'error');
        if (!v.accountId) return toast('请选择原值科目', 'error');
        if (!v.contraAccountId) return toast('请选择备抵科目', 'error');
        if (v.totalAmount <= 0) return toast('请输入原值金额', 'error');
        if (v.periods <= 0) return toast('请输入正确的期数', 'error');
        if (v.paidPeriods > v.periods) return toast('已计提期数不能大于总期数', 'error');
        try {
          if (depr) await API.updateDepreciation(depr.id, v);
          else await API.createDepreciation(v);
          closeModal();
          await reload();
          toast(depr ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}