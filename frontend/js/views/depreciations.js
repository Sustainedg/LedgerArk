/* ============================================================
 * 视图：折旧摊销（计提计划由后端推算）。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtDate, fmtMoney } from '../core/format.js';
import { DEPRS, META, accById } from '../core/store.js';

export function renderDepreciations(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">记录折旧与摊销计划（固定资产折旧、无形资产摊销、预付费用摊销等），系统自动按周期生成计提清单并标记进度。</div>
      <button class="btn primary" data-act="new-depr">新增折旧</button>
    </div>
    <div class="grid grid-2" id="depr-list"></div>
  `;
  if (!DEPRS.length) {
    $('#depr-list').innerHTML = '<div class="empty">还没有折旧摊销计划，<a data-act="new-depr" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#depr-list').innerHTML = DEPRS.map(deprCardHTML).join('');
}

export function deprCardHTML(depr) {
  const acc = accById(depr.accountId);
  const contra = accById(depr.contraAccountId);
  const info = depr.summary || {};
  const sched = depr.schedule || [];
  const paid = depr.paidPeriods;
  const pct = num(info.percent);
  const label = META.intervalLabels[depr.interval] || depr.interval;
  const netValue = num(depr.totalAmount) - num(info.remainSum || 0) * 0;

  return `<div class="card">
    <div class="between" style="margin-bottom:8px">
      <div>
        <div style="font-weight:700;font-size:15px">${escapeHtml(depr.name)}</div>
        <div class="muted small">${acc ? escapeHtml(acc.name) + ' · ' : ''}${contra ? '备抵: ' + escapeHtml(contra.name) + ' · ' : ''}${depr.currency} · ${label}</div>
      </div>
      <div class="row" style="gap:4px">
        ${depr.status === 'active' ? '<span class="badge info">进行中</span>' : '<span class="badge success">已提完</span>'}
        <button class="iconbtn" data-act="edit-depr" data-id="${depr.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
        <button class="iconbtn" data-act="del-depr" data-id="${depr.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
      </div>
    </div>

    <div class="grid grid-3" style="margin:8px 0 12px">
      <div><div class="muted small">原值</div><div style="font-weight:700;font-size:18px">${fmtMoney(depr.totalAmount, depr.currency)}</div></div>
      <div><div class="muted small">已计提 / 期数</div><div style="font-weight:700;font-size:18px">${paid} / ${depr.periods}</div></div>
      <div><div class="muted small">净值</div><div style="font-weight:700;font-size:18px">${fmtMoney(info.netValue || 0, depr.currency)}</div></div>
    </div>

    <div class="progress"><span style="width:${pct}%"></span></div>
    <div class="between" style="margin-top:6px"><span class="muted small">进度 ${pct}%</span><span class="muted small">每期约 ${fmtMoney(info.perPeriod || 0, depr.currency)}</span></div>

    <div class="sep"></div>

    <div class="schedule">
      ${sched.slice(Math.max(0, paid - 1), paid + 4).map(r => `
        <div class="row ${r.paid ? 'paid' : ''}">
          <div class="idx">${r.index}</div>
          <div>
            <div style="font-weight:600">${fmtMoney(r.total, depr.currency)}</div>
            <div class="due">计提 ${fmtMoney(r.principal, depr.currency)}</div>
          </div>
          <div class="due">到期 ${fmtDate(r.dueDate)}</div>
          <div>${r.paid ? '<span class="badge success">已计提</span>' : '<span class="badge warn">待计提</span>'}</div>
          <div>
            ${!r.paid && depr.status === 'active' ? `<button class="btn sm primary" data-act="depr-accrue" data-id="${depr.id}" data-period="${r.index}">计提</button>` : ''}
          </div>
        </div>
      `).join('')}
      ${sched.length > paid + 4 ? `<div class="muted small" style="text-align:center;padding:6px">… 还有 ${sched.length - (paid + 4)} 期</div>` : ''}
    </div>

    <div class="row" style="gap:6px;margin-top:12px;flex-wrap:wrap">
      <button class="btn sm" data-act="depr-toggle" data-id="${depr.id}">${depr.status === 'active' ? '标记提完' : '重新激活'}</button>
    </div>
  </div>`;
}