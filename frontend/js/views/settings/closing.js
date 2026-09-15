/* ============================================================
 * 设置 · 月末结账
 * ============================================================ */
import { API } from '../../core/api.js';
import { escapeHtml, num } from '../../core/dom.js';
import { fmtBase, fmtBaseSigned, todayStr } from '../../core/format.js';
import { closeModal, openModal } from '../../core/modal.js';
import { handleError, toast } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { CLOSINGS } from '../../core/store.js';

export const sheetRow = (k, v, cls = '') =>
  `<div class="sheet-row"><span class="k">${k}</span><span class="v ${cls}">${v}</span></div>`;

export function closingRowsHTML(c) {
  const items = (c && c.items) || [];
  if (!items.length) {
    return '<div class="empty" style="border:0;background:transparent">还没有可结账的月份</div>';
  }
  return items.map(i => {
    const net = num(i.net), fx = num(i.fxNet);
    const swept = (i.sweptPeriods || []);
    // 结转额只对「已结账」的期间有意义：未结账时 carry == flows，说了等于没说
    const carryNote = i.closed && i.sweepsEarlier && swept.length
      ? `<div class="muted small">含 ${swept.join('、')}</div>` : '';
    return `<tr>
      <td>
        <strong>${escapeHtml(i.label)}</strong>
        <div class="muted small">${i.transactionCount} 笔</div>
      </td>
      <td style="color:var(--inc)">${fmtBase(i.income)}</td>
      <td style="color:var(--exp)">${fmtBase(i.expense)}</td>
      <td>
        <strong style="color:${net > 0 ? 'var(--inc)' : net < 0 ? 'var(--exp)' : 'inherit'}">${fmtBaseSigned(net)}</strong>
        ${fx ? `<div class="fx-pnl ${fx > 0 ? 'gain' : 'loss'}">汇兑 ${fmtBaseSigned(fx)}</div>` : ''}
      </td>
      <td>
        ${fmtBase(i.closingNetWorth)}
        <div class="muted small">期初 ${fmtBase(i.openingNetWorth)}</div>
      </td>
      <td>
        ${i.closed ? '<span class="badge accent">已结账</span>' : '<span class="badge">未结账</span>'}
        ${carryNote}
      </td>
      <td class="nowrap">
        <button class="btn sm ${i.closed ? '' : 'primary'}" data-act="closing-sheet" data-period="${i.period}">
          ${i.closed ? '看结账单' : '预览并结账'}
        </button>
        ${i.closed ? `<button class="btn sm danger" data-act="closing-reopen" data-period="${i.period}">反结账</button>` : ''}
      </td>
    </tr>`;
  }).join('');
}

export function mountSetClosing(body) {
  const c = CLOSINGS || { items: [], summary: {} };
  const sum = c.summary || {};
  const today = c.today || todayStr();
  const pending = ((c.items) || []).filter(i => !i.closed && i.periodEnd < today).length;
  const carried = num(sum.carriedNet);

  body.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small" style="max-width:760px">
        <b>月末结账</b>做两件事：把该期间的流水<b>封存</b>（不能再新增 / 修改 / 删除），
        并把当期收入、费用与汇兑损益<b>结转到「结转损益」科目</b>，让损益类科目在期末归零。
        结账是可逆的 —— 随时可以反结账，结转凭证会随之撤销并重算。
      </div>
      <div class="row" style="gap:8px;flex:0 0 auto">
        <input class="input" type="month" id="cl-period" style="width:150px" title="结账其他月份（含没有流水的月份）">
        <button class="btn sm" data-act="closing-other">结账该月份…</button>
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:14px">
      <div class="kpi"><div class="label">已结账</div><div class="v">${sum.closedCount || 0}</div><div class="sub">个期间${sum.lastClosedPeriod ? ` · 最近 ${sum.lastClosedPeriod}` : ''}</div></div>
      <div class="kpi${pending ? ' warn' : ''}"><div class="label">待结账</div><div class="v">${pending}</div><div class="sub">个已结束的月份</div></div>
      <div class="kpi"><div class="label">建议结账</div><div class="v" style="font-size:19px">${c.suggestedPeriod ? escapeHtml(c.suggestedPeriod) : '—'}</div><div class="sub">${c.suggestedPeriod ? '最后一个有账的已结束月份' : '暂无可结账月份'}</div></div>
      <div class="kpi"><div class="label">累计已结转损益</div><div class="v" style="color:${carried > 0 ? 'var(--inc)' : carried < 0 ? 'var(--exp)' : 'inherit'}">${fmtBaseSigned(carried)}</div><div class="sub">已结账期间合计</div></div>
    </div>

    <div class="card" style="padding:0">
      <div class="card-h" style="padding:16px 18px 0">
        <h3>结账计划</h3>
        <span class="muted small ml">收入 / 支出为分录口径（按交易日汇率冻结），与统计页的重估口径在外币上会有差异</span>
      </div>
      <div class="table-wrap" style="margin-top:12px">
        <table class="table">
          <thead><tr><th>期间</th><th>收入</th><th>支出</th><th>结余</th><th>期末净资产</th><th>状态</th><th></th></tr></thead>
          <tbody>${closingRowsHTML(c)}</tbody>
        </table>
      </div>
    </div>
  `;
}

/** 结账单弹窗：预览（未结账）与回看（已结账）共用一张单子。 */

export async function openClosingSheet(period) {
  let pv;
  try {
    pv = await API.closingPreview({ period });
  } catch (err) { return handleError(err); }

  const openable = !pv.alreadyClosed;
  const swept = pv.sweptPeriods || [];
  const earlier = pv.earlierOpenPeriods || [];
  const net = num(pv.net), carryNet = num(pv.carryNet), fx = num(pv.fxNet);
  const delta = num(pv.netWorthDelta);

  const body = `
    <div class="sheet">
      ${sheetRow('会计期间', `${escapeHtml(pv.label)} <span class="muted small">${pv.periodStart} ~ ${pv.periodEnd}</span>`)}
      ${sheetRow('本期笔数', `${pv.transactionCount} 笔`)}
      ${sheetRow('本期收入', fmtBase(pv.income), 'inc')}
      ${sheetRow('本期支出', fmtBase(pv.expense), 'exp')}
      ${fx ? sheetRow('本期汇兑损益', fmtBaseSigned(fx)) : ''}
      ${sheetRow('本期损益', fmtBaseSigned(net), net >= 0 ? 'inc' : 'exp')}
    </div>
    <div class="sep"></div>
    <div class="sheet">
      ${sheetRow('期初净资产', fmtBase(pv.openingNetWorth))}
      ${sheetRow('期末净资产', fmtBase(pv.closingNetWorth))}
      ${sheetRow('净资产变动', fmtBaseSigned(delta), delta >= 0 ? 'inc' : 'exp')}
    </div>
    <div class="sep"></div>
    <div class="sheet">
      ${sheetRow('本次结转损益', fmtBaseSigned(carryNet), 'big ' + (carryNet >= 0 ? 'inc' : 'exp'))}
      ${swept.length ? sheetRow('顺带结转更早期间', swept.join('、')) : ''}
    </div>
    ${openable && earlier.length ? `
      <div class="badge warn" style="margin-top:12px">
        ⚠ ${earlier.join('、')} 还没结账，本次会一并结转到 ${escapeHtml(pv.label)}
      </div>` : ''}
    <div class="muted small" style="margin-top:12px">
      ${openable
      ? '结账后该期间的流水不能再新增 / 修改 / 删除；如需改动，可在结账计划里反结账。'
      : '该期间已结账。反结账会撤销这张结转凭证并解除期间封存。'}
    </div>`;

  const footer = openable
    ? `<button class="btn ghost" data-close>取消</button>
       <button class="btn primary" id="closing-confirm">确认结账 ${escapeHtml(pv.label)}</button>`
    : '<button class="btn" data-close>关闭</button>';

  openModal({
    title: `结账单 · ${pv.label}`,
    body,
    footer,
    large: true,
    onMount: root => {
      const btn = root.querySelector('#closing-confirm');
      if (!btn) return;
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const r = await API.closePeriod({ period, note: '' });
          closeModal();
          await reload();
          toast(`${r.label} 已结账，结转损益 ${fmtBaseSigned(r.carryNet)}`, 'success');
        } catch (err) {
          btn.disabled = false;
          handleError(err);
        }
      });
    },
  });
}
