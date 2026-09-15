/* ============================================================
 * 视图：分期（还款计划由后端推算）。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtDate, fmtMoney } from '../core/format.js';
import { INSTS, META, accById, partyById } from '../core/store.js';

/* ============================================================
 * 十二、视图：分期（还款计划由后端推算）
 * ============================================================ */
export function renderInstallments(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">记录分期付款计划（房贷、车贷、信用卡分期、白条、花呗等），系统自动按周期生成待还清单并标记进度。</div>
      <button class="btn primary" data-act="new-inst">新增分期</button>
    </div>
    <div class="grid grid-2" id="inst-list"></div>
  `;
  if (!INSTS.length) {
    $('#inst-list').innerHTML = '<div class="empty">还没有分期付款计划，<a data-act="new-inst" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#inst-list').innerHTML = INSTS.map(instCardHTML).join('');
}

export function instCardHTML(inst) {
  const acc = accById(inst.accountId);
  const party = partyById(inst.partyId);
  const info = inst.summary || {};
  const sched = inst.schedule || [];
  const paid = inst.paidPeriods;
  const pct = num(info.percent);
  const label = META.intervalLabels[inst.interval] || inst.interval;

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(inst.name)}</div>
        <div class="muted small">${party ? escapeHtml(party.name) + ' · ' : ''}${acc ? escapeHtml(acc.name) + ' · ' : ''}${inst.currency} · ${label}${inst.feeRate ? ' · 手续费率 ' + (inst.feeRate * 100).toFixed(2) + '%' : ''}</div>
      </div>
      <div class="row" style="gap:4px">
        ${inst.status === 'active' ? '<span class="badge info">进行中</span>' : '<span class="badge success">已结清</span>'}
        <button class="iconbtn" data-act="edit-inst" data-id="${inst.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="del-inst" data-id="${inst.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>

    <div class="grid grid-3" style="margin:8px 0 12px">
      <div><div class="muted small">总额</div><div style="font-weight:700;font-size:18px">${fmtMoney(inst.totalAmount, inst.currency)}</div></div>
      <div><div class="muted small">已付 / 期数</div><div style="font-weight:700;font-size:18px">${paid} / ${inst.periods}</div></div>
      <div><div class="muted small">剩余应还</div><div style="font-weight:700;font-size:18px">${fmtMoney(info.remainSum || 0, inst.currency)}</div></div>
    </div>

    <div class="progress"><span style="width:${pct}%"></span></div>
    <div class="between" style="margin-top:6px"><span class="muted small">进度 ${pct}%</span><span class="muted small">每期约 ${fmtMoney(info.perPeriod || 0, inst.currency)}</span></div>

    <div class="sep"></div>

    <div class="schedule">
      ${sched.slice(Math.max(0, paid - 1), paid + 4).map(r => `
        <div class="row ${r.paid ? 'paid' : ''}">
          <div class="idx">${r.index}</div>
          <div>
            <div style="font-weight:600">${fmtMoney(r.total, inst.currency)}</div>
            <div class="due">本金 ${fmtMoney(r.principal, inst.currency)}${r.fee ? ` · 费 ${fmtMoney(r.fee, inst.currency)}` : ''}</div>
          </div>
          <div class="due">到期 ${fmtDate(r.dueDate)}</div>
          <div>${r.paid ? '<span class="badge success">已付</span>' : '<span class="badge warn">待付</span>'}</div>
          <div>
            ${!r.paid && inst.status === 'active' ? `<button class="btn sm primary" data-act="inst-pay" data-id="${inst.id}" data-period="${r.index}">记一笔</button>` : ''}
          </div>
        </div>
      `).join('')}
      ${sched.length > paid + 4 ? `<div class="muted small" style="text-align:center;padding:6px">… 还有 ${sched.length - (paid + 4)} 期</div>` : ''}
    </div>

    <div class="row" style="gap:6px;margin-top:12px;flex-wrap:wrap">
      ${inst.status === 'active' ? `<button class="btn success sm" data-act="inst-settle" data-id="${inst.id}">提前结清</button>` : ''}
      <button class="btn sm" data-act="inst-toggle" data-id="${inst.id}">${inst.status === 'active' ? '标记结清' : '重新激活'}</button>
    </div>
  </div>`;
}
