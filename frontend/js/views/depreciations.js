/* ============================================================
 * 视图：折旧摊销（计提计划由后端推算）。
 *
 * 列表化设计：每行一个折旧项，点击行打开详情弹窗看完整 schedule，
 * 与分期页面保持同一套交互与样式（inst-row / inst-detail 对应 depr-row / depr-detail）。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtDate, fmtMoney } from '../core/format.js';
import { DEPRS, META, accById } from '../core/store.js';
import { openModal } from '../core/modal.js';

export function renderDepreciations(view) {
  view.innerHTML = `
    <div class="depr-head">
      <button class="btn primary" data-act="new-depr">新增折旧</button>
    </div>
    <div class="depr-list" id="depr-list"></div>
  `;
  if (!DEPRS.length) {
    $('#depr-list').innerHTML = '<div class="empty">还没有折旧摊销计划，<a data-act="new-depr" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#depr-list').innerHTML = DEPRS.map(deprRowHTML).join('');
}

/* ---------- 紧凑单行 ----------
 * 一行展示：状态点 + 名称 + 副信息 + 关键数字 + 迷你进度 + 操作图标。
 * 整行可点（data-depr-open）打开详情弹窗；行内 data-act 按钮由全局委托拦截，
 * 不会触发行点击（参见 actions.js 中 `!e.target.closest('[data-act]')` 判据）。 */
export function deprRowHTML(depr) {
  const acc = accById(depr.accountId);
  const contra = accById(depr.contraAccountId);
  const info = depr.summary || {};
  const paid = depr.paidPeriods;
  const pct = num(info.percent);
  const label = META.intervalLabels[depr.interval] || depr.interval;
  const isActive = depr.status === 'active';
  const sub = [
    acc ? escapeHtml(acc.name) : '',
    contra ? '备抵 ' + escapeHtml(contra.name) : '',
    depr.currency,
    label,
  ].filter(Boolean).join(' · ');

  return `<div class="depr-row" data-depr-open="${depr.id}">
    <div class="depr-dot ${isActive ? 'active' : 'done'}" title="${isActive ? '进行中' : '已提完'}"></div>
    <div class="depr-main">
      <div class="depr-name">${escapeHtml(depr.name)}</div>
      <div class="depr-sub muted small">${sub}</div>
    </div>
    <div class="depr-nums num">
      <span class="depr-total">${fmtMoney(depr.totalAmount, depr.currency)}</span>
      <span class="muted small">${paid}/${depr.periods}期</span>
      <span class="depr-remain ${isActive ? 'warn' : ''}">余 ${fmtMoney(info.netValue || 0, depr.currency)}</span>
    </div>
    <div class="depr-progress" title="进度 ${pct}%">
      <div class="progress mini"><span style="width:${pct}%"></span></div>
    </div>
    <div class="depr-tools">
      <button class="iconbtn" data-act="edit-depr" data-id="${depr.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="del-depr" data-id="${depr.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>
  </div>`;
}

/* ---------- 详情弹窗内容 ----------
 * 弹窗内展示完整信息：元信息 + 三栏数据 + 进度条 + 完整 schedule + 操作按钮。 */
export function deprDetailHTML(depr) {
  const acc = accById(depr.accountId);
  const contra = accById(depr.contraAccountId);
  const info = depr.summary || {};
  const sched = depr.schedule || [];
  const paid = depr.paidPeriods;
  const pct = num(info.percent);
  const label = META.intervalLabels[depr.interval] || depr.interval;
  const isActive = depr.status === 'active';

  return `
    <div class="depr-detail-meta">
      <div class="muted small">${acc ? escapeHtml(acc.name) + ' · ' : ''}${contra ? '备抵 ' + escapeHtml(contra.name) + ' · ' : ''}${depr.currency} · ${label}</div>
      ${isActive ? '<span class="badge info">进行中</span>' : '<span class="badge success">已提完</span>'}
    </div>

    <div class="grid grid-3 depr-stats" style="margin:8px 0 12px">
      <div><div class="muted small">原值</div><div style="font-weight:700;font-size:18px">${fmtMoney(depr.totalAmount, depr.currency)}</div></div>
      <div><div class="muted small">已计提 / 期数</div><div style="font-weight:700;font-size:18px">${paid} / ${depr.periods}</div></div>
      <div><div class="muted small">净值</div><div style="font-weight:700;font-size:18px">${fmtMoney(info.netValue || 0, depr.currency)}</div></div>
    </div>

    <div class="progress"><span style="width:${pct}%"></span></div>
    <div class="depr-progress-info">
      <span class="muted small">进度 ${pct}%</span>
      <span class="muted small">每期约 ${fmtMoney(info.perPeriod || 0, depr.currency)}</span>
    </div>

    <div class="muted small" style="font-weight:700;margin:14px 0 8px;text-transform:uppercase;letter-spacing:.5px">计提计划</div>
    <div class="schedule depr-schedule">
      ${sched.map(r => `
        <div class="depr-sched-row ${r.paid ? 'paid' : ''}">
          <div class="depr-sched-idx">${r.index}</div>
          <div class="depr-sched-amt">${fmtMoney(r.principal, depr.currency)}</div>
          <div class="depr-sched-due">${fmtDate(r.dueDate)}</div>
          <div class="depr-sched-side">
            <span class="depr-sched-stat">${r.paid ? '<span class="badge success">已计提</span>' : ''}</span>
            <span class="depr-sched-acts">
              ${!r.paid && isActive ? `<button class="btn sm primary" data-act="depr-accrue" data-id="${depr.id}" data-period="${r.index}">计提</button>` : ''}
            </span>
          </div>
        </div>
      `).join('')}
    </div>

    <div class="row depr-detail-actions">
      <button class="btn sm" data-act="depr-toggle" data-id="${depr.id}">${isActive ? '标记提完' : '重新激活'}</button>
    </div>
  `;
}

/* ---------- 打开详情弹窗 ---------- */
export function openDeprDetail(id) {
  const depr = (DEPRS || []).find(x => x.id === id);
  if (!depr) return;
  openModal({
    title: depr.name || '折旧详情',
    large: true,
    body: deprDetailHTML(depr),
  });
}