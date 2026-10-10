/* ============================================================
 * 计划列表：概览KPI + 每份合同一张卡。
 *
 * 卡上刻意**不展开期数明细**（那是 detail.js 的事）：一份 12 期合同会把
 * 列表撑成一屏，而用户在这一屏要回答的是「哪些合同还没摊完、什么时候到期、
 * 还欠多少」—— 期数明细是点开才需要的信息。
 * ============================================================ */
import { escapeHtml, num } from '../../core/dom.js';
import { fmtDate, fmtMoney } from '../../core/format.js';
import {
  INCOMESHARES, accById, partyById,
} from '../../core/store.js';

/** 状态徽标：三个状态对应三种业务含义，文案要说清「还能不能动」。 */
const STATUS_BADGE = {
  active: '<span class="badge info">分摊中</span>',
  done: '<span class="badge success">已摊完</span>',
  terminated: '<span class="badge warn">已终止</span>',
};

/** 收款账户 → 合同负债 → 收入科目，三段式说清这笔账怎么走的。 */
function flowText(p) {
  const acc = accById(p.accountId);
  const lia = accById(p.liabilityAccountId);
  const inc = accById(p.incomeAccountId);
  const nm = a => (a ? escapeHtml(a.name) : '<span class="muted">—</span>');
  return `${nm(acc)} → ${nm(lia)} → ${nm(inc)}`;
}

export function renderSharePlans(body) {
  const snap = INCOMESHARES || {};
  const plans = snap.plans || [];
  const s = snap.summary || {};

  body.innerHTML = `
    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi">
        <div class="label">合同总额</div>
        <div class="v">${fmtMoney(num(s.totalAmount), 'CNY')}</div>
        <div class="sub">${s.planCount || 0} 份合同 · 分摊中 ${s.activeCount || 0}</div>
      </div>
      <div class="kpi">
        <div class="label">已确认收入</div>
        <div class="v gain">${fmtMoney(num(s.releasedAmount), 'CNY')}</div>
        <div class="sub">按期摊销累计，已进损益</div>
      </div>
      <div class="kpi">
        <div class="label">剩余合同负债</div>
        <div class="v">${fmtMoney(num(s.liabilityBalance), 'CNY')}</div>
        <div class="sub">尚未履约的部分，仍是负债</div>
      </div>
      <div class="kpi">
        <div class="label">已摊完 / 已终止</div>
        <div class="v">${s.doneCount || 0} / ${s.terminatedCount || 0}</div>
        <div class="sub">摊完即不再有待摊销期次</div>
      </div>
    </div>
    <div class="grid grid-2">${plans.map(planCard).join('')}</div>
  `;
}

function planCard(p) {
  const party = partyById(p.partyId);
  const total = num(p.totalAmount);
  const done = p.executedCount || 0;
  const periods = p.periods || 1;
  const percent = Math.round((done / periods) * 100);
  const pending = p.status === 'active' && p.nextDueDate;

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div style="min-width:0">
        <div style="font-weight:700;font-size:15px">${escapeHtml(p.name)}</div>
        <div class="muted small">
          ${party ? escapeHtml(party.name) + ' · ' : ''}${escapeHtml(p.intervalLabel || p.interval)}
          · 收款 ${fmtDate(p.receivedAt)} · 首期 ${fmtDate(p.startDate)}
        </div>
      </div>
      <div class="row" style="gap:4px">
        ${STATUS_BADGE[p.status] || ''}
        <button class="iconbtn" data-act="edit-share" data-id="${p.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="del-share" data-id="${p.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>

    <div class="muted small" style="margin-bottom:10px">${flowText(p)}</div>

    <div class="grid grid-3" style="margin:8px 0 10px">
      <div>
        <div class="muted small">合同总额</div>
        <div style="font-weight:700;font-size:17px">${fmtMoney(total, p.currency)}</div>
      </div>
      <div>
        <div class="muted small">已确认收入</div>
        <div style="font-weight:700;font-size:17px;color:var(--gain,#22a06b)">${fmtMoney(num(p.releasedAmount), p.currency)}</div>
        <div class="muted small">每期约 ${fmtMoney(num(p.perPeriodAmount), p.currency)}</div>
      </div>
      <div>
        <div class="muted small">剩余合同负债</div>
        <div style="font-weight:700;font-size:17px">${fmtMoney(num(p.liabilityBalance), p.currency)}</div>
        ${num(p.refundedAmount) ? `<div class="muted small">已退款 ${fmtMoney(num(p.refundedAmount), p.currency)}</div>` : ''}
      </div>
    </div>

    <div class="muted small">已摊销 ${done} / ${periods} 期</div>
    <div style="height:6px;background:var(--line,#e8ebf2);border-radius:3px;margin:4px 0 10px;overflow:hidden">
      <div style="height:100%;width:${percent}%;background:var(--gain,#22a06b)"></div>
    </div>

    ${pending ? `<div class="notice" style="margin-bottom:10px">
      下期 <b>${p.nextIndex} / ${periods}</b> 期 ${fmtMoney(num(p.nextAmount), p.currency)}
      应于 <b>${fmtDate(p.nextDueDate)}</b> 摊销。
    </div>` : ''}

    ${p.receiptVoucherNo ? `<div class="muted small" style="margin-bottom:10px">收款凭证 ${escapeHtml(p.receiptVoucherNo)}</div>` : ''}

    <div class="row" style="gap:6px;flex-wrap:wrap">
      <button class="btn sm" data-act="share-detail" data-id="${p.id}">期数明细</button>
      ${p.canExecute ? `<button class="btn sm primary" data-act="share-execute" data-id="${p.id}">立即执行下一期</button>` : ''}
      ${p.canTerminate ? `<button class="btn sm danger" data-act="share-terminate" data-id="${p.id}">提前终止</button>` : ''}
    </div>
  </div>`;
}
