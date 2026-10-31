/* ============================================================
 * 视图：发票管理（企业账本专属）。
 * ------------------------------------------------------------
 * 独立一级菜单页面，仅企业 / 团队账本可见。
 * 支持销项发票 / 进项发票 / 费用小票三种类型的录入、查看、编辑、删除。
 *
 * 数据来自后端 /api/invoices，前端只负责画和交互。
 * 发票是独立业务登记，不直接写流水 / 分录 —— 原始凭证的数字化归档。
 *
 * 三个子标签按类型分：销项 / 进项 / 费用小票，
 * 每个标签下列出该类型的发票卡片，顶部有「新增」按钮。
 * ============================================================ */
import { $, $$, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtDate, todayStr } from '../core/format.js';
import { openModal, closeModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { API } from '../core/api.js';
import { DB, INVOICES, setINVOICES } from '../core/store.js';
import { openInvoiceForm } from '../forms/invoice-form.js';

/* ---- 子标签 ---- */
const TABS = [
  { v: 'sales', lbl: '销项发票', icon: '📤' },
  { v: 'purchase', lbl: '进项发票', icon: '📥' },
  { v: 'expense', lbl: '费用小票', icon: '🧾' },
];
let tab = 'sales';
export function setInvoiceTab(v) { tab = v; }

/* ---- 状态筛选 ---- */
let statusFilter = ''; // '' | 'draft' | 'verified' | 'void'

const STATUS_LABELS = { draft: '草稿', verified: '已验证', void: '作废' };
const STATUS_CLS = { draft: 'tag-draft', verified: 'tag-verified', void: 'tag-void' };

/* ---- 汇总 ---- */
function summary(items) {
  const total = items.reduce((s, i) => s + num(i.totalAmount), 0);
  const tax = items.reduce((s, i) => s + num(i.taxAmount), 0);
  const amount = items.reduce((s, i) => s + num(i.amount), 0);
  return { count: items.length, amount, tax, total };
}

/* ---- 渲染 ---- */
export async function renderInvoices(view) {
  /* 取数 */
  let data;
  try {
    data = await API.invoices({ kind: tab, status: statusFilter || undefined });
    setINVOICES(data);
  } catch (err) {
    view.innerHTML = `<div class="empty">加载失败：${escapeHtml(err.message || err)}</div>`;
    handleError(err);
    return;
  }

  const items = data.items || [];
  const sm = summary(items);

  view.innerHTML = `
    <div class="invoices-page">
      ${renderToolbar()}
      ${renderSummary(sm)}
      ${renderList(items)}
    </div>
  `;
  bindActions(view);
}

function renderToolbar() {
  const tabsHtml = TABS.map(t => `
    <button class="inv-tab ${t.v === tab ? 'active' : ''}" data-tab="${t.v}">
      <span>${t.icon}</span> ${t.lbl}
    </button>
  `).join('');

  const statusOpts = [
    { v: '', lbl: '全部' },
    { v: 'draft', lbl: '草稿' },
    { v: 'verified', lbl: '已验证' },
    { v: 'void', lbl: '作废' },
  ];
  const statusHtml = statusOpts.map(o =>
    `<option value="${o.v}" ${o.v === statusFilter ? 'selected' : ''}>${o.lbl}</option>`
  ).join('');

  return `
    <div class="inv-toolbar">
      <div class="inv-tabs">${tabsHtml}</div>
      <div class="inv-actions">
        <select id="inv-status-filter" class="inv-select">${statusHtml}</select>
        <button class="btn btn-primary" id="btn-new-invoice">+ 新增${TABS.find(t => t.v === tab)?.lbl || '发票'}</button>
      </div>
    </div>
  `;
}

function renderSummary(sm) {
  return `
    <div class="inv-summary">
      <div class="inv-stat">
        <span class="lbl">数量</span>
        <span class="val">${sm.count}</span>
      </div>
      <div class="inv-stat">
        <span class="lbl">不含税金额</span>
        <span class="val">${fmtBase(sm.amount)}</span>
      </div>
      <div class="inv-stat">
        <span class="lbl">税额</span>
        <span class="val">${fmtBase(sm.tax)}</span>
      </div>
      <div class="inv-stat">
        <span class="lbl">价税合计</span>
        <span class="val">${fmtBase(sm.total)}</span>
      </div>
    </div>
  `;
}

function renderList(items) {
  if (!items.length) {
    return `<div class="empty">暂无${TABS.find(t => t.v === tab)?.lbl || ''}，点击右上角「新增」录入</div>`;
  }
  return `<div class="inv-list">${items.map(renderCard).join('')}</div>`;
}

function renderCard(inv) {
  const statusBadge = `<span class="inv-status ${STATUS_CLS[inv.status] || ''}">${escapeHtml(STATUS_LABELS[inv.status] || inv.status)}</span>`;
  const numStr = inv.invoiceNumber ? `№ ${escapeHtml(inv.invoiceNumber)}` : '';
  const codeStr = inv.invoiceCode ? `代码 ${escapeHtml(inv.invoiceCode)}` : '';
  const party = inv.partyName ? `· ${escapeHtml(inv.partyName)}` : '';
  const category = inv.category ? `<span class="inv-cat">${escapeHtml(inv.category)}</span>` : '';
  const taxRate = num(inv.taxRate) > 0 ? `${(num(inv.taxRate) * 100).toFixed(0)}%` : '—';

  return `
    <div class="inv-card" data-id="${inv.id}">
      <div class="inv-card-h">
        <div class="inv-card-title">
          ${numStr ? `<span class="inv-num">${numStr}</span>` : ''}
          ${codeStr ? `<span class="inv-code">${codeStr}</span>` : ''}
          ${statusBadge}
        </div>
        <div class="inv-card-date">${fmtDate(inv.issueDate)}</div>
      </div>
      <div class="inv-card-body">
        <div class="inv-card-party">${party || '—'}</div>
        ${category}
        <div class="inv-card-amts">
          <div class="row2">
            <div class="meta">不含税</div>
            <div class="amt">${fmtBase(inv.amount)}</div>
          </div>
          <div class="row2">
            <div class="meta">税额（${taxRate}）</div>
            <div class="amt">${fmtBase(inv.taxAmount)}</div>
          </div>
          <div class="row2 inv-total">
            <div class="meta">价税合计</div>
            <div class="amt">${fmtBase(inv.totalAmount)}</div>
          </div>
        </div>
        ${inv.note ? `<div class="inv-note">${escapeHtml(inv.note)}</div>` : ''}
      </div>
      <div class="inv-card-f">
        <button class="btn-sm" data-action="edit" data-id="${inv.id}">编辑</button>
        <button class="btn-sm btn-danger" data-action="delete" data-id="${inv.id}">删除</button>
      </div>
    </div>
  `;
}

/* ---- 交互 ---- */
function bindActions(view) {
  /* 标签切换 */
  view.querySelectorAll('.inv-tab').forEach(btn => {
    btn.addEventListener('click', () => {
      tab = btn.dataset.tab;
      statusFilter = '';
      renderInvoices(view);
    });
  });

  /* 状态筛选 */
  const sf = view.querySelector('#inv-status-filter');
  if (sf) sf.addEventListener('change', () => {
    statusFilter = sf.value;
    renderInvoices(view);
  });

  /* 新增 */
  const newBtn = view.querySelector('#btn-new-invoice');
  if (newBtn) newBtn.addEventListener('click', async () => {
    await openInvoiceForm({ kind: tab }, async () => { await renderInvoices(view); });
  });

  /* 编辑 / 删除 */
  view.querySelectorAll('[data-action]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const id = btn.dataset.id;
      const action = btn.dataset.action;
      if (action === 'edit') {
        try {
          const inv = await API.getInvoice(id);
          await openInvoiceForm(inv, async () => { await renderInvoices(view); });
        } catch (err) { handleError(err); }
      } else if (action === 'delete') {
        if (!confirm('确定删除该发票？')) return;
        try {
          await API.deleteInvoice(id);
          toast('已删除');
          await renderInvoices(view);
        } catch (err) { handleError(err); }
      }
    });
  });
}
