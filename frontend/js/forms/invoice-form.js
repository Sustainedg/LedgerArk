/* ============================================================
 * 模态表单：发票录入 / 编辑（企业账本专属）。
 * ------------------------------------------------------------
 * 销项发票 / 进项发票 / 费用小票三种类型共用一个表单，
 * 由 ``kind`` 字段区分。
 *
 * 金额三段式：
 *   · 不含税金额（amount）+ 税额（taxAmount）= 价税合计（totalAmount）
 *   · 给了税率（taxRate）时自动算税额与合计
 *   · 也可以手填三者，后端校验一致性
 *
 * 可选关联：交易对象（party）、科目（account）、流水（transaction）。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { openModal, closeModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { API } from '../core/api.js';
import { DB } from '../core/store.js';

const KIND_LABELS = { sales: '销项发票', purchase: '进项发票', expense: '费用小票' };
const STATUS_OPTS = [
  { v: 'draft', lbl: '草稿' },
  { v: 'verified', lbl: '已验证' },
  { v: 'void', lbl: '作废' },
];
const TAX_RATES = [
  { v: '', lbl: '不征税' },
  { v: '0.01', lbl: '1%' },
  { v: '0.03', lbl: '3%' },
  { v: '0.05', lbl: '5%' },
  { v: '0.06', lbl: '6%' },
  { v: '0.09', lbl: '9%' },
  { v: '0.1', lbl: '10%' },
  { v: '0.13', lbl: '13%' },
];

/**
 * 打开发票表单。
 * @param {object} data  现有发票数据（编辑）或 { kind } （新增）
 * @param {function} onSaved  保存成功后的回调
 */
export async function openInvoiceForm(data = {}, onSaved) {
  const isEdit = !!data.id;
  const kind = data.kind || 'sales';
  const kindLabel = KIND_LABELS[kind] || '发票';

  /* 交易对象选项 */
  const partyOpts = (DB.parties || []).map(p =>
    `<option value="${p.id}" ${data.partyId === p.id ? 'selected' : ''}>${escapeHtml(p.name)}</option>`
  ).join('');

  /* 科目选项（叶子科目） */
  const parents = new Set((DB.accounts || []).filter(a => !a.archived).map(a => a.parentId).filter(Boolean));
  const accountOpts = (DB.accounts || [])
    .filter(a => !a.archived && !a.isSystem && !parents.has(a.id))
    .map(a => `<option value="${a.id}" ${data.accountId === a.id ? 'selected' : ''}>${escapeHtml(a.name)}</option>`)
    .join('');

  /* 当前税率 */
  const curTaxRate = data.taxRate != null ? String(data.taxRate) : '';
  const taxRateOpts = TAX_RATES.map(r =>
    `<option value="${r.v}" ${r.v === curTaxRate ? 'selected' : ''}>${r.lbl}</option>`
  ).join('');

  /* 状态 */
  const curStatus = data.status || 'draft';
  const statusOpts = STATUS_OPTS.map(s =>
    `<option value="${s.v}" ${s.v === curStatus ? 'selected' : ''}>${s.lbl}</option>`
  ).join('');

  const body = `
    <div class="inv-form">
      <div class="form-row">
        <label>类型</label>
        <select id="inv-kind" class="form-input">
          ${Object.entries(KIND_LABELS).map(([v, lbl]) =>
            `<option value="${v}" ${v === kind ? 'selected' : ''}>${lbl}</option>`
          ).join('')}
        </select>
      </div>
      <div class="form-row">
        <label>开票日期</label>
        <input type="date" id="inv-date" class="form-input" value="${data.issueDate || todayStr()}">
      </div>
      <div class="form-row">
        <label>发票号码</label>
        <input type="text" id="inv-number" class="form-input" value="${escapeHtml(data.invoiceNumber || '')}" placeholder="如 12345678">
      </div>
      <div class="form-row">
        <label>发票代码</label>
        <input type="text" id="inv-code" class="form-input" value="${escapeHtml(data.invoiceCode || '')}" placeholder="如 1100">
      </div>
      <div class="form-row">
        <label>交易对象</label>
        <select id="inv-party" class="form-input">
          <option value="">— 无 —</option>
          ${partyOpts}
        </select>
      </div>
      <div class="form-row">
        <label>不含税金额</label>
        <input type="number" id="inv-amount" class="form-input" step="0.01" min="0" value="${data.amount ?? ''}" placeholder="0.00">
      </div>
      <div class="form-row">
        <label>税率</label>
        <select id="inv-tax-rate" class="form-input">${taxRateOpts}</select>
      </div>
      <div class="form-row">
        <label>税额</label>
        <input type="number" id="inv-tax-amount" class="form-input" step="0.01" min="0" value="${data.taxAmount ?? ''}" placeholder="0.00">
      </div>
      <div class="form-row">
        <label>价税合计</label>
        <input type="number" id="inv-total" class="form-input" step="0.01" min="0" value="${data.totalAmount ?? ''}" placeholder="0.00">
      </div>
      <div class="form-row">
        <label>关联科目</label>
        <select id="inv-account" class="form-input">
          <option value="">— 无 —</option>
          ${accountOpts}
        </select>
      </div>
      <div class="form-row">
        <label>分类 / 用途</label>
        <input type="text" id="inv-category" class="form-input" value="${escapeHtml(data.category || '')}" placeholder="如 差旅费 / 办公用品 / 咨询服务">
      </div>
      <div class="form-row">
        <label>状态</label>
        <select id="inv-status" class="form-input">${statusOpts}</select>
      </div>
      <div class="form-row">
        <label>备注</label>
        <textarea id="inv-note" class="form-input" rows="2">${escapeHtml(data.note || '')}</textarea>
      </div>
    </div>
  `;

  const footer = `
    <button class="btn" id="inv-cancel">取消</button>
    <button class="btn btn-primary" id="inv-save">保存</button>
  `;

  openModal({ title: `${isEdit ? '编辑' : '新增'}${kindLabel}`, body, footer, large: true });

  /* ---- 实时算税 ---- */
  const amountEl = $('#inv-amount');
  const taxRateEl = $('#inv-tax-rate');
  const taxAmountEl = $('#inv-tax-amount');
  const totalEl = $('#inv-total');

  function autoCalc() {
    const amount = num(amountEl.value);
    const rate = num(taxRateEl.value);
    if (rate > 0 && amount > 0) {
      const tax = Math.round(amount * rate * 100) / 100;
      taxAmountEl.value = tax.toFixed(2);
      totalEl.value = (amount + tax).toFixed(2);
    } else if (rate === 0) {
      taxAmountEl.value = '0.00';
      totalEl.value = amount.toFixed(2);
    }
  }
  amountEl.addEventListener('input', autoCalc);
  taxRateEl.addEventListener('change', autoCalc);

  /* ---- 取消 ---- */
  $('#inv-cancel').addEventListener('click', closeModal);

  /* ---- 保存 ---- */
  $('#inv-save').addEventListener('click', async () => {
    const payload = {
      kind: $('#inv-kind').value,
      issueDate: $('#inv-date').value || undefined,
      invoiceNumber: $('#inv-number').value.trim(),
      invoiceCode: $('#inv-code').value.trim(),
      partyId: $('#inv-party').value || null,
      amount: num($('#inv-amount').value),
      taxAmount: num($('#inv-tax-amount').value),
      totalAmount: num($('#inv-total').value),
      taxRate: taxRateEl.value ? num(taxRateEl.value) : null,
      currency: DB.settings?.baseCurrency || 'CNY',
      accountId: $('#inv-account').value || null,
      category: $('#inv-category').value.trim(),
      status: $('#inv-status').value,
      note: $('#inv-note').value.trim(),
    };

    try {
      if (isEdit) {
        await API.updateInvoice(data.id, payload);
        toast('已保存');
      } else {
        await API.createInvoice(payload);
        toast('已录入');
      }
      closeModal();
      if (onSaved) await onSaved();
    } catch (err) {
      handleError(err);
    }
  });
}
