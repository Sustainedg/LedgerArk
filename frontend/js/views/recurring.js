/* ============================================================
 * 视图：定期交易（排期预览由后端推算）。
 *
 * 列表化设计：每行一个计划，点击行打开详情弹窗看完整 schedule，
 * 与分期 / 折旧页面保持同一套交互与样式
 * （inst-row / depr-row / rec-row 三者同构）。
 * 原先是 grid-2 卡片网格，schedule 直接铺在卡内，信息密度过高、
 * 移动端每张卡占满整屏，改为列表后每行只放核心摘要。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtDate, fmtMoney } from '../core/format.js';
import { RECURRING, META, accById, partyById } from '../core/store.js';
import { openModal } from '../core/modal.js';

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

/* 进度：有限期按已执行 / 期数推算；无限期（periods=0）不画进度，
   期数栏用 ∞ 表示。已完成的无限期计划按 100% 收口。 */
function recPercent(rec) {
  if (rec.periods > 0) return Math.min(100, Math.round(num(rec.executedCount) / rec.periods * 100));
  return rec.status === 'done' ? 100 : 0;
}

export function renderRecurring(view) {
  view.innerHTML = `
    <div class="rec-head">
      <button class="btn primary" data-act="new-rec">新增计划</button>
    </div>
    <div class="rec-list" id="rec-list"></div>
  `;
  if (!RECURRING || !RECURRING.length) {
    $('#rec-list').innerHTML = '<div class="empty">还没有定期交易计划，<a data-act="new-rec" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#rec-list').innerHTML = RECURRING.map(recRowHTML).join('');
}

/* ---------- 紧凑单行 ----------
 * 一行展示：状态点 + 名称 + 副信息 + 关键数字 + 迷你进度 + 操作图标。
 * 整行可点（data-rec-open）打开详情弹窗；行内 data-act 按钮由全局委托拦截，
 * 不会触发行点击（参见 actions.js 中 `!e.target.closest('[data-act]')` 判据）。 */
export function recRowHTML(rec) {
  const acc = accById(rec.accountId);
  const toAcc = accById(rec.toAccountId);
  const party = partyById(rec.partyId);
  const label = rec.intervalLabel || META.intervalLabels?.[rec.interval] || rec.interval;
  const isTransfer = rec.txType === 'transfer';
  const isIndefinite = rec.periods === 0;
  const pct = recPercent(rec);
  const isActive = rec.status === 'active';
  const isPaused = rec.status === 'paused';
  const dotCls = isActive ? 'active' : isPaused ? 'paused' : 'done';
  const dotTip = isActive ? '进行中' : isPaused ? '已暂停' : '已完成';
  const sub = [
    party ? escapeHtml(party.name) : '',
    acc ? escapeHtml(acc.name) : '',
    isTransfer && toAcc ? '→ ' + escapeHtml(toAcc.name) : '',
    rec.currency,
    label,
    isIndefinite ? '无限期' : '',
  ].filter(Boolean).join(' · ');

  return `<div class="rec-row" data-rec-open="${rec.id}">
    <div class="rec-dot ${dotCls}" title="${dotTip}"></div>
    <div class="rec-main">
      <div class="rec-name">${escapeHtml(rec.name)}</div>
      <div class="rec-sub muted small">${sub}</div>
    </div>
    <div class="rec-nums num">
      <span class="rec-total">${fmtMoney(rec.amount, rec.currency)}</span>
      <span class="muted small">${rec.executedCount}/${isIndefinite ? '∞' : rec.periods}期</span>
      <span class="rec-next">下次 ${rec.nextDate ? fmtDate(rec.nextDate) : '—'}</span>
    </div>
    <div class="rec-progress" title="进度 ${pct}%">
      <div class="progress mini"><span style="width:${pct}%"></span></div>
    </div>
    <div class="rec-tools">
      <button class="iconbtn" data-act="edit-rec" data-id="${rec.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="del-rec" data-id="${rec.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>
  </div>`;
}

/* ---------- 详情弹窗内容 ----------
 * 弹窗内展示完整信息：元信息 + 三栏数据 + 进度条 + 完整 schedule + 操作按钮。
 * schedule 由后端预览未来期（已执行期不在其中），故每期只读展示；
 * 「执行本期」放在底部操作栏 —— 定期交易的执行接口只认「下一期」，
 * 不像折旧那样能按期号计提，所以不逐期放按钮，避免点了第 3 期却执行第 1 期的误导。 */
export function recDetailHTML(rec) {
  const acc = accById(rec.accountId);
  const toAcc = accById(rec.toAccountId);
  const party = partyById(rec.partyId);
  const sched = rec.schedule || [];
  const label = rec.intervalLabel || META.intervalLabels?.[rec.interval] || rec.interval;
  const typeLabel = TX_TYPE_LABELS[rec.txType] || rec.txType;
  const typeBadge = TX_TYPE_BADGES[rec.txType] || '';
  const isTransfer = rec.txType === 'transfer';
  const isIndefinite = rec.periods === 0;
  const pct = recPercent(rec);
  const isActive = rec.status === 'active';
  const isPaused = rec.status === 'paused';
  const statusBadge = isActive
    ? '<span class="badge info">进行中</span>'
    : isPaused
      ? '<span class="badge warn">已暂停</span>'
      : '<span class="badge success">已完成</span>';
  const metaSub = [
    party ? escapeHtml(party.name) : '',
    acc ? escapeHtml(acc.name) : '',
    isTransfer && toAcc ? '→ ' + escapeHtml(toAcc.name) : '',
    rec.currency,
    label,
    isIndefinite ? '无限期' : '',
  ].filter(Boolean).join(' · ');

  return `
    <div class="rec-detail-meta">
      <div class="muted small">${metaSub}</div>
      ${statusBadge}
    </div>

    <div class="grid grid-3 rec-stats" style="margin:8px 0 12px">
      <div><div class="muted small">每期金额</div><div style="font-weight:700;font-size:18px">${fmtMoney(rec.amount, rec.currency)}</div></div>
      <div><div class="muted small">已执行 / 期数</div><div style="font-weight:700;font-size:18px">${rec.executedCount} / ${isIndefinite ? '∞' : rec.periods}</div></div>
      <div><div class="muted small">下次执行</div><div style="font-weight:700;font-size:18px">${rec.nextDate ? fmtDate(rec.nextDate) : '—'}</div></div>
    </div>

    <div class="progress"><span style="width:${pct}%"></span></div>
    <div class="rec-progress-info">
      <span class="muted small">进度 ${pct}%</span>
      <span class="muted small">${typeBadge} ${escapeHtml(typeLabel)}</span>
      ${rec.lastExecutedAt ? `<span class="muted small">上次执行 ${fmtDate(rec.lastExecutedAt)}</span>` : ''}
    </div>

    <div class="muted small" style="font-weight:700;margin:14px 0 8px;text-transform:uppercase;letter-spacing:.5px">排期预览</div>
    <div class="schedule rec-schedule">
      ${sched.length ? sched.map(r => `
        <div class="rec-sched-row">
          <div class="rec-sched-idx">${r.index}</div>
          <div class="rec-sched-amt">${fmtMoney(r.amount, rec.currency)}</div>
          <div class="rec-sched-due">${fmtDate(r.date)}</div>
          <div class="rec-sched-side">
            <span class="rec-sched-stat">${r.executed ? '<span class="badge success">已执行</span>' : '<span class="badge warn">待执行</span>'}</span>
          </div>
        </div>
      `).join('') : '<div class="muted small" style="padding:10px;text-align:center">暂无后续排期</div>'}
    </div>

    <div class="row rec-detail-actions">
      ${isActive && rec.nextDate ? `<button class="btn sm primary" data-act="rec-execute" data-id="${rec.id}">执行本期</button>` : ''}
      ${isActive ? `<button class="btn sm" data-act="rec-skip" data-id="${rec.id}">跳过本期</button>` : ''}
      ${rec.status !== 'done' ? `<button class="btn sm" data-act="rec-toggle" data-id="${rec.id}">${isActive ? '暂停' : '恢复'}</button>` : ''}
    </div>
  `;
}

/* ---------- 打开详情弹窗 ---------- */
export function openRecDetail(id) {
  const rec = (RECURRING || []).find(x => x.id === id);
  if (!rec) return;
  openModal({
    title: rec.name || '定期交易详情',
    large: true,
    body: recDetailHTML(rec),
  });
}
