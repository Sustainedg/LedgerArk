/* ============================================================
 * 视图：月末结账 / 反结账（企业 / 团队账本专属）。
 * ------------------------------------------------------------
 * 页面只消费后端字段：金额、可结 / 可反状态、阻塞期间、权限和预览令牌
 * 全部来自 API。前端不做任何金额、结转范围或账期顺序计算。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import { fmtBase, fmtDate } from '../core/format.js';
import { openModal, closeModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { API } from '../core/api.js';

const ERROR_HINTS = {
  invalid_period: '期间格式应为 YYYY-MM。',
  closing_not_supported: '月末结账仅适用于企业 / 团队账本。',
  closing_role_required: '仅账本 owner / admin 可结账 / 反结账。',
  period_not_closed: '该期间尚未结账，不能反结账。',
  period_already_closed: '该期间已结账，请勿重复操作。',
  period_not_started: '该期间尚未开始，不能对未来期间结账。',
  earlier_period_open: '存在更早的未结账期间，请按月份顺序先结账。',
  later_period_closed: '存在更晚的已结账期间，请按逆序先反结账。',
  preview_stale: '账务数据已变化，请重新预览后再结账。',
  ledger_has_closed_periods: '账本仍有已结账期间，请先按逆序反结账。',
};

function reasonOf(err) {
  return (err && ERROR_HINTS[err.code]) || (err && err.message) || '操作失败';
}

function blockText(block) {
  if (!block) return '';
  const periods = (block.periods || []).join('、');
  return periods ? `${block.message}（${periods}）` : block.message;
}

function statusBadge(item) {
  return item.closed
    ? '<span class="inv-status tag-verified">已结账</span>'
    : '<span class="muted small">未结账</span>';
}

function renderSummary(data) {
  const sm = data.summary || {};
  return `
    <div class="inv-summary">
      <div class="inv-stat"><span class="lbl">已结账</span><span class="val">${sm.closedCount ?? 0}</span></div>
      <div class="inv-stat"><span class="lbl">未结账</span><span class="val">${sm.openCount ?? 0}</span></div>
      <div class="inv-stat"><span class="lbl">最近结账</span><span class="val">${escapeHtml(sm.lastClosedPeriod || '—')}</span></div>
      <div class="inv-stat"><span class="lbl">已结转净额</span><span class="val">${fmtBase(sm.carriedNet ?? 0)}</span></div>
    </div>`;
}

function renderToolbar(data) {
  const range = data.selectableRange || {};
  const defaultPeriod = data.nextClosablePeriod || data.suggestedPeriod
    || range.toPeriod || '';
  const canClose = !!data.permissions?.canClose;
  return `
    <div class="card" style="margin-bottom:12px">
      <div class="card-h"><h3>选择期间</h3></div>
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:12px">
        <input id="closing-period" class="input" type="month"
               min="${escapeHtml(range.fromPeriod || '')}"
               max="${escapeHtml(range.toPeriod || '')}"
               value="${escapeHtml(defaultPeriod)}">
        ${canClose
          ? '<button class="btn btn-primary" id="closing-preview">预览并结账</button>'
          : '<span class="muted small">当前角色仅可查看，结账 / 反结账需要账本 owner 或 admin。</span>'}
        <span class="muted small">可选择空月份封存；未来月份由服务端拒绝。</span>
      </div>
    </div>`;
}

function renderItem(item) {
  const closeBlock = blockText(item.closeBlock);
  const reopenBlock = blockText(item.reopenBlock);
  let action = '<span class="muted small">—</span>';
  if (item.closed && item.canReopen) {
    action = `<button class="btn" data-reopen-period="${escapeHtml(item.period)}">反结账</button>`;
  } else if (!item.closed && item.canClose) {
    action = `<button class="btn" data-close-period="${escapeHtml(item.period)}">结账</button>`;
  }
  return `
    <div class="row2 closing-row" data-period="${escapeHtml(item.period)}">
      <div class="meta">
        <div><b>${escapeHtml(item.label || item.period)}</b> ${statusBadge(item)}</div>
        <div class="muted small">
          ${escapeHtml(item.period)} · 流水 ${item.transactionCount ?? 0} 笔
          ${item.closedAt ? ` · 结账于 ${escapeHtml(fmtDate(item.closedAt))}` : ''}
          ${item.note ? ` · 备注：${escapeHtml(item.note)}` : ''}
        </div>
        ${closeBlock ? `<div class="tone-exp small">${escapeHtml(closeBlock)}</div>` : ''}
        ${reopenBlock ? `<div class="tone-exp small">${escapeHtml(reopenBlock)}</div>` : ''}
      </div>
      <div class="amt" style="min-width:160px;text-align:right">
        <div>本期净额 ${fmtBase(item.net ?? 0)}</div>
        <div class="muted small">本次结转 ${fmtBase(item.carryNet ?? 0)}</div>
        <div class="muted small">期末净资产 ${fmtBase(item.closingNetWorth ?? 0)}</div>
        <div style="margin-top:6px">${action}</div>
      </div>
    </div>`;
}

function renderList(data) {
  const items = data.items || [];
  if (!items.length) {
    return '<div class="empty">暂无可显示的期间。仍可在上方选择当前月份并结账（空月份按 0 金额封存）。</div>';
  }
  return `<div class="card"><div class="card-h"><h3>结账期间</h3>
      <span class="muted small">建议：${escapeHtml(data.suggestedPeriod || '—')} · 下一可结：${escapeHtml(data.nextClosablePeriod || '—')}</span>
    </div><div class="list-card">${items.map(renderItem).join('')}</div></div>`;
}

export async function renderClosings(view) {
  let data;
  try {
    data = await API.closings();
  } catch (err) {
    view.innerHTML = `<div class="empty">加载失败：${escapeHtml(reasonOf(err))}</div>`;
    handleError(err);
    return;
  }

  view.innerHTML = `
    <div class="closings-page">
      <div class="muted small" style="margin-bottom:10px">
        结账会封存该月流水并结转损益；反结账会撤销该月结转凭证并自动重算该月及以后。
        已结账月份需要先反结账才能修改流水。
      </div>
      ${renderSummary(data)}
      ${renderToolbar(data)}
      ${renderList(data)}
    </div>`;

  const previewButton = $('#closing-preview', view);
  if (previewButton) {
    previewButton.addEventListener('click', () => {
      const period = $('#closing-period', view)?.value;
      if (!period) { toast('请选择结账期间', 'warn'); return; }
      openPreview(view, period);
    });
  }
  view.querySelectorAll('[data-close-period]').forEach(btn => {
    btn.addEventListener('click', () => openPreview(view, btn.dataset.closePeriod));
  });
  view.querySelectorAll('[data-reopen-period]').forEach(btn => {
    btn.addEventListener('click', () => openReopen(view, btn.dataset.reopenPeriod));
  });
}

/* ============================================================
 * 预览 → 结账确认闭环（`docs/规范/coding-standards.md` §12.8 / 架构 §13.13.3）
 * ------------------------------------------------------------
 * 🚨 `preview_stale` **必须重新拉预览**，不能只关掉弹层让用户自己再点一次：
 *    结账令牌是「预览时那一版数据」的摘要，服务端一旦判定陈旧，旧弹层里的金额
 *    与令牌**同时作废**。只刷新列表（`renderClosings`）不会带上新令牌 ——
 *    用户照旧点确认，只会再吃一次 `preview_stale`。所以在这里**自动重开预览**：
 *    刷新列表（金额 / 阻塞字段）→ 重新 `GET /api/closings/preview` 拿新令牌 → 重新弹确认。
 *
 * `retryOnStale` 是**防环开关**：一次自动重试足够覆盖「确认期间恰好有人改账」的真实
 * 竞争；连续两次陈旧说明数据仍在飞速变动，此时停在列表页给出可执行提示，由用户重试，
 * 绝不无限递归拉预览。
 * ============================================================ */
export async function openPreview(view, period, retryOnStale = true) {
  let preview;
  try {
    preview = await API.closingPreview(period);
  } catch (err) {
    toast(reasonOf(err), 'error');
    return;
  }

  if (!preview.closable) {
    toast(blockText(preview.closeBlock) || '该期间当前不可结账', 'warn');
    return;
  }

  const swept = (preview.sweptPeriods || []).join('、');
  const body = `
    <div class="list-card">
      <div class="row2"><div class="meta">期间</div><div class="amt">${escapeHtml(preview.period)}</div></div>
      <div class="row2"><div class="meta">本期收入</div><div class="amt">${fmtBase(preview.income ?? 0)}</div></div>
      <div class="row2"><div class="meta">本期支出</div><div class="amt">${fmtBase(preview.expense ?? 0)}</div></div>
      <div class="row2"><div class="meta">本次结转净额</div><div class="amt">${fmtBase(preview.carryNet ?? 0)}</div></div>
      <div class="row2"><div class="meta">期末净资产</div><div class="amt">${fmtBase(preview.closingNetWorth ?? 0)}</div></div>
      ${swept ? `<div class="row2"><div class="meta">顺带结转更早期间</div><div class="amt">${escapeHtml(swept)}</div></div>` : ''}
    </div>
    <div style="margin-top:12px">
      <label class="muted small" for="closing-note">结账备注（可选，最多 200 字）</label>
      <input id="closing-note" class="input" maxlength="200" style="width:100%;margin-top:6px" placeholder="例如：本月凭证已复核">
    </div>
    <div class="muted small" style="margin-top:10px">
      确认后该月将被封存，并自动重算该月及以后。预览金额与落库金额使用同一服务端计算。
    </div>`;

  openModal({
    title: `结账确认 · ${preview.period}`,
    body,
    footer: `
      <button class="btn" data-close>取消</button>
      <button class="btn btn-primary" id="closing-confirm">确认结账</button>`,
    onMount: (root) => {
      root.querySelector('#closing-confirm').addEventListener('click', async () => {
        const note = root.querySelector('#closing-note')?.value || '';
        try {
          await API.closePeriod({
            period: preview.period,
            note,
            previewToken: preview.previewToken,
          });
          closeModal();
          toast(`已结账 ${preview.period}`, 'success');
          await renderClosings(view);
        } catch (err) {
          if (err?.code === 'preview_stale') {
            /* 令牌作废：刷新列表 → 重新拉预览并重新弹确认（同 §12.8「preview_stale 必须
             * 重新拉预览」）。这里 reset 掉令牌持有者，绝不静默按旧值结账。 */
            closeModal();
            toast(reasonOf(err), 'warn');
            await renderClosings(view);
            if (retryOnStale) await openPreview(view, period, false);
            return;
          }
          toast(reasonOf(err), 'error');
        }
      });
    },
  });
}

function openReopen(view, period) {
  openModal({
    title: `反结账确认 · ${period}`,
    body: `
      <p>反结账将解除 <b>${escapeHtml(period)}</b> 的封存，撤销该月结转损益凭证，并自动重算该月及以后。</p>
      <p class="muted small">该月流水将恢复可编辑；其他月份的结账状态不会被改变。</p>`,
    footer: `
      <button class="btn" data-close>取消</button>
      <button class="btn btn-danger" id="closing-reopen-confirm">确认反结账</button>`,
    onMount: (root) => {
      root.querySelector('#closing-reopen-confirm').addEventListener('click', async () => {
        try {
          await API.reopenPeriod(period);
          closeModal();
          toast(`已反结账 ${period}`, 'success');
          await renderClosings(view);
        } catch (err) {
          toast(reasonOf(err), 'error');
        }
      });
    },
  });
}
