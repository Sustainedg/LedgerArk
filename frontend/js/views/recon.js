/* ============================================================
 * 视图：对账（对账天然属于某个账户，故账户 id 走子路径）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtDate, fmtMD, fmtMoney, fmtSigned } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { navTo } from '../core/router.js';
import { reload } from '../core/session.js';
import {
    DB,
    PAGE_IDS,
    RECONS,
    RECON_BOARD,
    RECON_SEL,
    accById,
  } from '../core/store.js';
import { syncSelUi } from '../ui/selection.js';
import { txRow } from '../ui/tx-common.js';

/* ============================================================
 * 十三、视图：对账
 * ============================================================ */
export function renderReconBoard(view) {
  const b = RECON_BOARD;
  if (!b) { view.innerHTML = '<div class="empty">账户不存在或已被删除</div>'; return; }
  const s = b.summary;
  const c = b.currency;

  /* 勾选状态**来自后端下发的核对标记**：重新进页面 / 刷新 / 换设备都能接着上次继续核对。
     勾选是「已核对」的唯一真相，提交时按全量同步（未勾选的会被标回未核对）。 */
  RECON_SEL.clear();
  b.items.forEach(t => { if (t.reconciledAt) RECON_SEL.add(t.id); });
  PAGE_IDS.recon = b.items.map(t => t.id);

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div>
        <div class="row" style="gap:8px;align-items:center;flex-wrap:wrap">
          <a class="btn sm" href="#/accounts" data-nav="accounts">← 账户</a>
          <strong style="font-size:15px">${escapeHtml(b.accountIcon || '')} ${escapeHtml(b.accountName)}</strong>
          <span class="badge">${escapeHtml(c)}</span>
          <span class="badge" style="font-size:10.5px;padding:1px 7px">${escapeHtml(b.cycleLabel)}</span>
        </div>
        <div class="muted small" style="margin-top:6px">
          逐笔勾选与账单核对过的流水；也可以「全选本期」整体核对。对完点「完成对账」记下结论。
        </div>
      </div>
      <div class="row" style="gap:6px">
        <button class="btn" data-act="recon-prev">‹ 上一期</button>
        <button class="btn" data-act="recon-now">本期</button>
        <button class="btn" data-act="recon-next" ${b.hasNext ? '' : 'disabled title="本期没有下一期"'}>下一期 ›</button>
      </div>
    </div>

    <div class="card" style="margin-bottom:12px">
      <div class="card-h">
        <h3>账单周期 ${fmtDate(b.cycle.start)} ~ ${fmtDate(b.cycle.end)}</h3>
        <span class="muted small right">
          期初 ${fmtMoney(s.openingBalance, c)} · 转账净额 ${fmtSigned(s.transferNet, c)} · 共 ${s.count} 笔
        </span>
      </div>
      <div class="grid grid-4">
        <div class="kpi inc"><div class="label">总收入</div><div class="v">${fmtMoney(s.income, c)}</div><div class="sub">${s.incomeCount} 笔</div></div>
        <div class="kpi exp"><div class="label">总支出</div><div class="v">${fmtMoney(s.expense, c)}</div><div class="sub">${s.expenseCount} 笔</div></div>
        <div class="kpi"><div class="label">${b.isLiability ? '期末欠款' : '期末余额'}</div><div class="v">${fmtMoney(s.closingBalance, c)}</div><div class="sub">期初 + 收支 + 转账净额</div></div>
        <div class="kpi"><div class="label">已核对</div><div class="v">${s.reconciledCount} / ${s.count}</div><div class="sub">未核对 ${s.unreconciledCount} 笔</div></div>
      </div>
    </div>

    ${reconRecordHTML()}

    <div class="card" style="padding:0;margin-top:12px">
      <div class="card-h" style="padding:12px 14px">
        <h3>本期流水（供逐笔核对）</h3>
        <span class="muted small right">只统计收入与支出；转账 / 换币只看净额，不算收支</span>
      </div>
      <div id="recon-list"></div>
    </div>

    <div class="card" style="margin-top:12px">
      <div class="card-h"><h3>本账户对账记录</h3><span class="muted small right">共 ${(RECONS || []).length} 条</span></div>
      ${reconHistoryHTML()}
    </div>
  `;
  paintReconItems();
}

/** 本期对账记录卡：本期已平账 / 有差异 / 已调整，以及两个后续操作。 */

export function reconRecordHTML() {
  const b = RECON_BOARD;
  const c = b.currency;
  const r = b.reconciliation;
  if (!r) {
    return `<div class="card">
      <div class="card-h"><h3>本期对账记录</h3></div>
      <div class="empty">本期还没有对账记录。勾选核对完点「完成对账」即可留下一条。</div>
    </div>`;
  }
  const status = r.status === 'balanced' ? '<span class="badge success">已平账</span>'
    : r.status === 'adjusted' ? '<span class="badge info">已调整</span>'
      : '<span class="badge warn">有差异</span>';
  return `<div class="card">
    <div class="card-h"><h3>本期对账记录</h3><span class="muted small right">对账日 ${fmtDate(r.date)}</span></div>
    <div class="grid grid-4">
      <div><div class="muted small">系统账面</div><div style="font-weight:700">${fmtMoney(r.systemBalance, c)}</div></div>
      <div><div class="muted small">对账单余额</div><div style="font-weight:700">${fmtMoney(r.statementBalance, c)}</div></div>
      <div><div class="muted small">差异</div><div class="${r.diff < 0 ? 'exp' : 'inc'}" style="font-weight:700">${fmtSigned(r.diff, c)}</div></div>
      <div><div class="muted small">状态</div><div>${status}</div></div>
    </div>
    ${r.note ? `<div class="muted small" style="margin-top:8px">备注：${escapeHtml(r.note)}</div>` : ''}
    <div class="row" style="gap:6px;margin-top:10px">
      ${r.status === 'diff' ? `<button class="btn sm primary" data-act="recon-adjust" data-id="${r.id}">按差异生成调整流水</button>` : ''}
      <button class="btn sm danger" data-act="del-recon" data-id="${r.id}">删除这条记录</button>
    </div>
  </div>`;
}

/** 本账户的历史对账记录（跨期），删除 / 调整入口都在这里。 */

export function reconHistoryHTML() {
  const rows = (RECONS || []).slice().sort((a, b) => b.date.localeCompare(a.date));
  if (!rows.length) return '<div class="empty">本账户还没有对账记录</div>';
  const c = RECON_BOARD.currency;
  return `<div class="table-wrap"><table class="table">
    <thead><tr><th>对账日</th><th>所属周期</th><th>账面余额</th><th>对账单余额</th><th>差异</th><th>状态</th><th>备注</th><th></th></tr></thead>
    <tbody>${rows.map(r => {
    const status = r.status === 'balanced' ? '<span class="badge success">已平账</span>'
      : r.status === 'adjusted' ? '<span class="badge info">已调整</span>'
        : '<span class="badge warn">待处理</span>';
    const isCur = RECON_BOARD.reconciliation && r.id === RECON_BOARD.reconciliation.id;
    return `<tr>
        <td>${fmtDate(r.date)}${isCur ? ' <span class="badge" style="font-size:10px;padding:1px 6px">本期</span>' : ''}</td>
        <td class="muted small">${r.cycle ? fmtMD(r.cycle.start) + ' ~ ' + fmtMD(r.cycle.end) : '—'}</td>
        <td>${fmtMoney(r.systemBalance, c)}</td>
        <td>${fmtMoney(r.statementBalance, c)}</td>
        <td class="${r.diff < 0 ? 'exp' : 'inc'}"><strong>${fmtSigned(r.diff, c)}</strong></td>
        <td>${status}</td>
        <td class="muted small">${escapeHtml(r.note || '')}</td>
        <td>
          <div class="row" style="gap:4px">
            ${r.status === 'diff' ? `<button class="btn sm primary" data-act="recon-adjust" data-id="${r.id}">调整</button>` : ''}
            <button class="iconbtn" data-act="del-recon" data-id="${r.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
          </div>
        </td>
      </tr>`;
  }).join('')}</tbody>
  </table></div>`;
}

/** 对账页的勾选工具条。data 属性与流水页 / 回收站同一套，好复用 syncSelUi()。 */

export function reconSelBarHTML() {
  const total = (RECON_BOARD?.items || []).length;
  return `<div class="selbar" data-selbar="recon" style="padding:10px 14px;border-bottom:1px solid var(--border)">
    <label class="chk"><input type="checkbox" data-sel-all="recon"> 全选本期（${total} 笔）</label>
    <span class="muted small">已勾选 <strong data-sel-count="recon">${RECON_SEL.size}</strong> 笔</span>
    <div class="row" style="gap:6px;margin-left:auto">
      <button class="btn sm" data-act="recon-sel-clear" data-needs-sel>取消选择</button>
      <button class="btn sm primary" data-act="recon-complete" ${total ? '' : 'disabled'}>完成对账</button>
    </div>
  </div>`;
}

export function paintReconItems() {
  const list = $('#recon-list');
  if (!list || !RECON_BOARD) return;
  if (!RECON_BOARD.items.length) {
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">本期没有流水，无需逐笔核对</div>';
    return;
  }
  list.innerHTML = reconSelBarHTML()
    + '<div class="list-card">'
    + RECON_BOARD.items.map(t => txRow(t, { selectable: true, scope: 'recon' })).join('')
    + '</div>';
  syncSelUi('recon');
}

export async function openReconBoard(accountId) {
  await navTo('recon', { recon: { accountId } });
}

/** 总览的「有 N 笔对账存在差异」→ 直接跳到最近一条差异所属账户的对账页。 */

export async function openFirstDiffBoard() {
  const diffs = (DB.reconciliations || [])
    .filter(r => r.status === 'diff' && r.accountId && accById(r.accountId))
    .sort((a, b) => String(b.date).localeCompare(String(a.date)));
  if (!diffs.length) { toast('当前没有存在差异的对账记录', 'info'); return; }
  await openReconBoard(diffs[0].accountId);
}

/**
 * 「完成对账」确认弹窗：一次提交做完两件事 ——
 * 落逐笔核对标记（勾选的=已核对，未勾选的=未核对）+ 记下本期的对账结论。
 *
 * 对账单余额预填系统期末余额：不抄账单就是一个平账结论，抄了系统自己算差异。
 */

export function openCompleteReconDialog() {
  const b = RECON_BOARD;
  if (!b) return;
  const s = b.summary;
  const c = b.currency;
  const balLabel = b.isLiability ? '系统欠款' : '系统期末余额';
  // 提示看的是**当前勾选**（相对本次提交而言），不是已落库的核对状态
  const pending = s.count - RECON_SEL.size;
  openModal({
    title: '完成对账',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>账户</label><input class="input" value="${escapeHtml(b.accountName)}" disabled></div>
        <div class="field"><label>账单周期</label><input class="input" value="${fmtDate(b.cycle.start)} ~ ${fmtDate(b.cycle.end)}" disabled></div>
        <div class="field"><label>已勾选核对</label><input class="input" value="${RECON_SEL.size} / ${s.count} 笔" disabled></div>
        <div class="field"><label>${balLabel}</label><input class="input" value="${fmtMoney(s.closingBalance, c)}" disabled></div>
        <div class="field" style="grid-column:1/-1">
          <label>对账单余额（${c}）</label>
          <input class="input num" type="number" step="0.01" id="rc-stmt" value="${s.closingBalance}">
          <div class="muted small" style="margin-top:4px">填银行 / 平台账单上写的余额，系统自动算差异并留记录；与系统一致即为平账。</div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注（可选）</label><input class="input" id="rc-note" placeholder="例如：9 月银行账单"></div>
        ${pending
          ? `<div class="badge warn" style="grid-column:1/-1;padding:6px 10px;font-size:12px">
               ⚠ 还有 ${pending} 笔没有勾选，完成对账后它们会被记成「未核对」</div>`
          : '<div class="badge success" style="grid-column:1/-1;padding:6px 10px;font-size:12px">✓ 本期流水已全部勾选核对</div>'}
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="rc-save">完成对账</button>`,
    onMount() {
      $('#rc-save').addEventListener('click', async () => {
        const body = {
          accountId: b.accountId,
          cycleStart: b.cycle.start,
          cycleEnd: b.cycle.end,
          // 全量提交：勾选状态就是核对结果的唯一真相，后端据此把未勾选的标回未核对
          transactionIds: [...RECON_SEL],
          statementBalance: num($('#rc-stmt').value),
          note: $('#rc-note').value,
        };
        try {
          const r = await API.completeReconciliation(body);
          const rec = r.reconciliation || {};
          closeModal();
          await reload();
          toast(rec.diff === 0
            ? `对账完成：核对 ${r.reconciledCount} 笔，账面无差异`
            : `对账完成：核对 ${r.reconciledCount} 笔，差异 ${fmtSigned(rec.diff, c)}`,
            rec.diff === 0 ? 'success' : 'warn');
        } catch (err) { handleError(err); }
      });
    },
  });
}
