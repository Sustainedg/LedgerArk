/* ============================================================
 * 期数明细弹窗：一张合同的「第 1/12 期 … 第 12/12 期」全表。
 *
 * 每行四件事，用户在这一点上要能自己把账对上：
 *   期号 · 金额 · 计划执行日 / 实际记账日 · 状态 + **关联凭证编号**
 *
 * 「关联凭证编号」是这一页存在的理由 —— 它把「这笔摊销对应哪张凭证」
 * 摆在明面上，于是「合同负债科目为什么少了 100」不需要再去凭证明细页里找。
 * ============================================================ */
import { API } from '../../core/api.js';
import { escapeHtml, num } from '../../core/dom.js';
import { fmtDate, fmtMoney } from '../../core/format.js';
import { openModal } from '../../core/modal.js';
import { handleError } from '../../core/notify.js';
import { accById, partyById } from '../../core/store.js';

const nm = id => {
  const a = accById(id);
  return a ? escapeHtml(a.name) : '<span class="muted">—</span>';
};

/** 一行期数。「未执行」也给一行执行按钮 —— 用户要能补任意一期，不只是下一期。 */
function periodRow(p, r) {
  const overdue = !r.executed && r.dueDate < new Date().toISOString().slice(0, 10);
  return `<div class="row" style="padding:6px 0;border-bottom:1px solid var(--line,#eef1f6)">
    <div style="width:56px;font-weight:600">${r.index} / ${p.periods}</div>
    <div style="width:110px">${fmtMoney(num(r.amount), p.currency)}</div>
    <div style="width:110px" class="muted small">${fmtDate(r.dueDate)}</div>
    <div style="flex:1;min-width:0">
      ${r.executed
        ? `<span class="badge success">已执行</span>
           <span class="muted small">记账于 ${fmtDate(r.executedAt)}</span>
           ${r.voucherNo ? `<span class="muted small"> · 凭证 ${escapeHtml(r.voucherNo)}</span>` : ''}`
        : `<span class="badge ${overdue ? 'warn' : ''}">${overdue ? '待执行（已到期）' : '未执行'}</span>`}
    </div>
    <div style="width:96px;text-align:right">
      ${!r.executed && p.canExecute
        ? `<button class="btn sm" data-act="share-execute-period" data-id="${p.id}" data-period="${r.index}">执行</button>`
        : ''}
    </div>
  </div>`;
}

function bodyHTML(p) {
  const party = partyById(p.partyId);
  const rows = p.periodRows || [];
  return `
    <div class="muted small" style="margin-bottom:10px">
      ${party ? escapeHtml(party.name) + ' · ' : ''}${escapeHtml(p.intervalLabel || p.interval)}
      · 收款 ${fmtDate(p.receivedAt)} · 首期分摊 ${fmtDate(p.startDate)}
      ${p.receiptVoucherNo ? ` · 收款凭证 ${escapeHtml(p.receiptVoucherNo)}` : ''}
    </div>

    <div class="grid grid-3" style="margin-bottom:12px">
      <div><div class="muted small">合同总额</div><div style="font-weight:700">${fmtMoney(num(p.totalAmount), p.currency)}</div></div>
      <div><div class="muted small">已确认收入</div><div style="font-weight:700;color:var(--gain,#22a06b)">${fmtMoney(num(p.releasedAmount), p.currency)}</div></div>
      <div><div class="muted small">剩余合同负债</div><div style="font-weight:700">${fmtMoney(num(p.liabilityBalance), p.currency)}</div></div>
    </div>

    <div class="notice" style="margin-bottom:12px">
      资金流：<b>${nm(p.accountId)}</b>（收款）
      → <b>${nm(p.liabilityAccountId)}</b>（合同负债，每期借记）
      → <b>${nm(p.incomeAccountId)}</b>（收入，每期贷记）
    </div>

    <div class="row" style="font-weight:600;font-size:13px;color:var(--muted,#737b95);padding-bottom:4px">
      <div style="width:56px">期号</div>
      <div style="width:110px">分摊金额</div>
      <div style="width:110px">计划执行日</div>
      <div style="flex:1">状态 / 凭证编号</div>
      <div style="width:96px;text-align:right"></div>
    </div>
    <div style="max-height:320px;overflow:auto">${rows.map(r => periodRow(p, r)).join('')}</div>
  `;
}

/**
 * 打开期数明细。
 *
 * ⚠️ 每次写操作（执行 / 终止）之后都由 ``actions/income_share.js`` **重新拉一次
 * 再重开**本弹窗，而不是就地改 DOM：本模块的每一个数都由后端算（期数状态要看
 * 流水、凭证号要按顺序现算），前端补一手就等于多一份会漂的口径。
 * 多一次往返换「永远不会不一致」，划算。
 *
 * 🚨 本函数**只读**、不挂任何 document 级监听 —— 监听统一在
 * ``actions/income_share.js`` 那一张表里。在弹窗里addEventListener 且
 * ``once:false``，每次打开就多一个处理器，点几次「执行」之后一次点击会
 * 触发好几遍（表现为「刚补完一期，弹窗自己刷新了七八次」）。
 */
export async function openShareDetail(planId) {
  let plan;
  try {
    plan = await API.incomeShare(planId);
  } catch (err) { handleError(err); return; }

  openModal({
    title: `${plan.name} · 期数明细`,
    large: true,
    body: bodyHTML(plan),
    footer: `<span style="flex:1"></span>
      ${plan.canExecute ? `<button class="btn primary" data-act="share-execute-reopen" data-id="${plan.id}">立即执行下一期</button>` : ''}
      ${plan.canTerminate ? `<button class="btn danger" data-act="share-terminate" data-id="${plan.id}">提前终止</button>` : ''}
      <button class="btn" data-close>关闭</button>`,
  });

  return plan;
}
