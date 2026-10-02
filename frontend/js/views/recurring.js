/* ============================================================
 * 视图：定期交易（排期预览由后端推算）。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtDate, fmtMoney } from '../core/format.js';
import { RECURRING, META, accById, partyById } from '../core/store.js';

const TX_TYPE_LABELS = {
  expense: '支出',
  income: '收入',
  transfer: '转账',
};

const TX_TYPE_BADGES = {
  expense: '<span class="badge warn">支出</span>',
  income: '<span class="badge success">收入</span>',
  transfer: '<span class="badge info">转账</span>',
};

export function renderRecurring(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">设定定期收支计划（房租、工资、订阅费、储蓄转账等），系统按周期自动记账或提醒手动确认。</div>
      <button class="btn primary" data-act="new-rec">新增计划</button>
    </div>
    <div class="grid grid-2" id="rec-list"></div>
  `;
  if (!RECURRING || !RECURRING.length) {
    $('#rec-list').innerHTML = '<div class="empty">还没有定期交易计划，<a data-act="new-rec" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#rec-list').innerHTML = RECURRING.map(recCardHTML).join('');
}

export function recCardHTML(rec) {
  const acc = accById(rec.accountId);
  const toAcc = accById(rec.toAccountId);
  const party = partyById(rec.partyId);
  const sched = rec.schedule || [];
  const label = rec.intervalLabel || META.intervalLabels?.[rec.interval] || rec.interval;
  const typeLabel = TX_TYPE_LABELS[rec.txType] || rec.txType;
  const typeBadge = TX_TYPE_BADGES[rec.txType] || '';
  const isTransfer = rec.txType === 'transfer';
  const isIndefinite = rec.periods === 0;

  const statusBadge = rec.status === 'active'
    ? '<span class="badge info">进行中</span>'
    : rec.status === 'paused'
      ? '<span class="badge warn">已暂停</span>'
      : '<span class="badge success">已完成</span>';

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(rec.name)}</div>
        <div class="muted small">${typeBadge} ${party ? escapeHtml(party.name) + ' · ' : ''}${acc ? escapeHtml(acc.name) : ''}${isTransfer && toAcc ? ' → ' + escapeHtml(toAcc.name) : ''} · ${rec.currency} · ${label}${isIndefinite ? ' · 无限期' : ''}</div>
      </div>
      <div class="row" style="gap:4px">
        ${statusBadge}
        <button class="iconbtn" data-act="edit-rec" data-id="${rec.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="del-rec" data-id="${rec.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>

    <div class="grid grid-3" style="margin:8px 0 12px">
      <div><div class="muted small">每期金额</div><div style="font-weight:700;font-size:18px">${fmtMoney(rec.amount, rec.currency)}</div></div>
      <div><div class="muted small">已执行 / 期数</div><div style="font-weight:700;font-size:18px">${rec.executedCount} / ${isIndefinite ? '∞' : rec.periods}</div></div>
      <div><div class="muted small">下次执行</div><div style="font-weight:700;font-size:18px">${rec.nextDate ? fmtDate(rec.nextDate) : '—'}</div></div>
    </div>

    ${rec.lastExecutedAt ? `<div class="muted small" style="margin-bottom:8px">上次执行：${fmtDate(rec.lastExecutedAt)}</div>` : ''}

    <div class="sep"></div>

    <div class="schedule">
      ${sched.slice(0, 5).map(r => `
        <div class="row">
          <div class="idx">${r.index}</div>
          <div>
            <div style="font-weight:600">${fmtMoney(r.amount, rec.currency)}</div>
            <div class="due">${typeLabel}</div>
          </div>
          <div class="due">${fmtDate(r.date)}</div>
          <div>${r.executed ? '<span class="badge success">已执行</span>' : '<span class="badge warn">待执行</span>'}</div>
          <div>
            ${!r.executed && rec.status === 'active' ? `<button class="btn sm primary" data-act="rec-execute" data-id="${rec.id}">执行</button>` : ''}
          </div>
        </div>
      `).join('')}
      ${sched.length > 5 ? `<div class="muted small" style="text-align:center;padding:6px">… 还有 ${sched.length - 5} 期</div>` : ''}
    </div>

    <div class="row" style="gap:6px;margin-top:12px;flex-wrap:wrap">
      ${rec.status === 'active' ? `<button class="btn sm" data-act="rec-skip" data-id="${rec.id}">跳过本期</button>` : ''}
      ${rec.status !== 'done' ? `<button class="btn sm" data-act="rec-toggle" data-id="${rec.id}">${rec.status === 'active' ? '暂停' : '恢复'}</button>` : ''}
    </div>
  </div>`;
}