/* ============================================================
 * 视图：分期（还款计划由后端推算）。
 *
 * 列表化设计：每行一个分期项，点击行打开详情弹窗看完整 schedule，
 * 以压缩视觉压力（原卡片网格把 schedule 直接铺在卡内，信息密度过高）。
 * ============================================================ */
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtDate, fmtMoney } from '../core/format.js';
import { INSTS, META, accById, partyById } from '../core/store.js';
import { openModal } from '../core/modal.js';
import { dayCountBasisLabel, repayMethodLabel } from '../ui/form-controls.js';

/** flat（均摊）的费率是「全程总费率」；贷款类方式的费率是「年利率」。 */
const rateLabel = inst => {
  if (!inst.feeRate) return '';
  const isLoan = (inst.repayMethod || 'flat') !== 'flat';
  return (isLoan ? '年利率 ' : '费率 ') + (inst.feeRate * 100).toFixed(2) + '%';
};

/* 每期数字的来源徽标（`plan_rows` 的 source 字段）。
   为什么必须在界面上标出来：同一条「¥4,320.00」可能来自银行账单、也可能来自
   合同推算 —— 长得一模一样时，用户没法判断自己看到的是不是账单上的数，
   也就无从判断「到底还差多少」。
   ⚠️ 配色只用 style.css 里**真正定义过**的 badge 类（inc / accent / info）——
   写一个不存在的（如 `success`）会静默退化成无样式胶囊，不报错但看不出层级。 */
const SOURCE_BADGE = {
  recorded:   { lbl: '已记账', cls: 'inc',     tip: '这一期已记账，金额来自流水（银行账单口径）' },
  override:   { lbl: '已手填', cls: 'accent', tip: '你为这一期手填过金额，未记账，不产生流水' },
  calibrated: { lbl: '已校准', cls: 'info',    tip: '按实测拟合出的银行口径（有效利率/每期费用）推算' },
  contract:   { lbl: '',         cls: '',      tip: '' },
};

/* ============================================================
 * 十二、视图：分期（还款计划由后端推算）
 * ============================================================ */
export function renderInstallments(view) {
  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">记录分期付款计划（房贷、车贷、信用卡分期、白条、花呗等），系统自动按周期生成待还清单并标记进度。点击列表项查看完整还款计划。</div>
      <button class="btn primary" data-act="new-inst">新增分期</button>
    </div>
    <div class="inst-list" id="inst-list"></div>
  `;
  if (!INSTS.length) {
    $('#inst-list').innerHTML = '<div class="empty">还没有分期付款计划，<a data-act="new-inst" style="cursor:pointer">立即新增</a></div>';
    return;
  }
  $('#inst-list').innerHTML = INSTS.map(instRowHTML).join('');
}

/* ---------- 紧凑单行 ----------
 * 一行展示：状态点 + 名称 + 副信息 + 关键数字 + 迷你进度 + 操作图标。
 * 整行可点（data-inst-open）打开详情弹窗；行内 data-act 按钮由全局委托拦截，
 * 不会触发行点击（参见 actions.js 中 `!e.target.closest('[data-act]')` 判据）。 */
export function instRowHTML(inst) {
  const acc = accById(inst.accountId);
  const party = partyById(inst.partyId);
  const info = inst.summary || {};
  const paid = inst.paidPeriods;
  const pct = num(info.percent);
  const label = META.intervalLabels[inst.interval] || inst.interval;
  const isActive = inst.status === 'active';
  const sub = [
    party ? escapeHtml(party.name) : '',
    acc ? escapeHtml(acc.name) : '',
    inst.currency,
    repayMethodLabel(inst.repayMethod),
    (inst.dayCountBasis && inst.dayCountBasis !== 'monthly')
      ? dayCountBasisLabel(inst.dayCountBasis).replace(/（.*?）/g, '') : '',
    label,
    rateLabel(inst),
  ].filter(Boolean).join(' · ');

  return `<div class="inst-row" data-inst-open="${inst.id}">
    <div class="inst-dot ${isActive ? 'active' : 'done'}" title="${isActive ? '进行中' : '已结清'}"></div>
    <div class="inst-main">
      <div class="inst-name">${escapeHtml(inst.name)}</div>
      <div class="inst-sub muted small">${sub}</div>
    </div>
    <div class="inst-nums num">
      <span class="inst-total">${fmtMoney(inst.totalAmount, inst.currency)}</span>
      <span class="muted small">${paid}/${inst.periods}期</span>
      <span class="inst-remain ${isActive ? 'warn' : ''}">余 ${fmtMoney(info.remainSum || 0, inst.currency)}</span>
    </div>
    <div class="inst-progress" title="进度 ${pct}%">
      <div class="progress mini"><span style="width:${pct}%"></span></div>
    </div>
    <div class="inst-tools">
      <button class="iconbtn" data-act="edit-inst" data-id="${inst.id}" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="del-inst" data-id="${inst.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>
  </div>`;
}

/* ---------- 详情弹窗内容 ----------
 * 弹窗内展示完整信息：三栏数据 + 进度条 + 完整 schedule（不再滑动窗口）+ 操作按钮。 */
export function instDetailHTML(inst) {
  const acc = accById(inst.accountId);
  const party = partyById(inst.partyId);
  const info = inst.summary || {};
  const sched = inst.schedule || [];
  const paid = inst.paidPeriods;
  const pct = num(info.percent);
  const label = META.intervalLabels[inst.interval] || inst.interval;
  const isActive = inst.status === 'active';
  const isLoan = (inst.repayMethod || 'flat') !== 'flat';
  const feeWord = isLoan ? '息' : '费';
  const basis = (META.dayCountBases || []).find(b => b.v === (inst.dayCountBasis || 'monthly'));
  const basisLabel = basis && basis.v !== 'monthly' ? `，计息基准 ${basis.lbl}` : '';

  return `
    <div class="between" style="margin-bottom:10px">
      <div class="muted small">${party ? escapeHtml(party.name) + ' · ' : ''}${acc ? escapeHtml(acc.name) + ' · ' : ''}${inst.currency} · ${repayMethodLabel(inst.repayMethod)} · ${label}${rateLabel(inst) ? ' · ' + rateLabel(inst) : ''}</div>
      ${isActive ? '<span class="badge info">进行中</span>' : '<span class="badge success">已结清</span>'}
    </div>

    <div class="grid grid-3" style="margin:8px 0 12px">
      <div><div class="muted small">总额</div><div style="font-weight:700;font-size:18px">${fmtMoney(inst.totalAmount, inst.currency)}</div></div>
      <div><div class="muted small">已付 / 期数</div><div style="font-weight:700;font-size:18px">${paid} / ${inst.periods}</div></div>
      <div><div class="muted small">剩余应还</div><div style="font-weight:700;font-size:18px">${fmtMoney(info.remainSum || 0, inst.currency)}</div></div>
    </div>

    <div class="progress"><span style="width:${pct}%"></span></div>
    <div class="between" style="margin-top:6px;margin-bottom:14px">
      <span class="muted small">进度 ${pct}%</span>
      ${num(info.interestTotal) ? `<span class="muted small">${isLoan ? '利息' : '手续费'}合计 ${fmtMoney(info.interestTotal, inst.currency)}</span>` : ''}
      <span class="muted small">${isLoan ? '首期' : '每期'}约 ${fmtMoney(info.perPeriod || 0, inst.currency)}</span>
    </div>

    <div class="muted small" style="font-weight:700;margin-bottom:8px;text-transform:uppercase;letter-spacing:.5px">还款计划</div>
    <div class="schedule">
      ${sched.map(r => {
        /* 已按银行账单改过的期：显示实际值，并标出与合同口径的差额。
           差额 ≤ 1 分不提示 —— 逐期取整到分本身就会产生这种零头。 */
        const d = num(r.diff);
        const showDiff = !!r.plannedTotal && Math.abs(d) >= 0.01;
        /* 每期数字的**来源**必须写出来：已记账=事实、手填=用户指定、
           校准=按实测参数推算、合同=原始推算。四种来路在界面上长得一样，
           用户就没法判断「这个数为什么和我以为的不一样」。 */
        const src = SOURCE_BADGE[r.source];
        return `
        <div class="row ${r.paid ? 'paid' : ''}">
          <div class="idx">${r.index}</div>
          <div>
            <div style="font-weight:600">${fmtMoney(r.total, inst.currency)}${
              src ? ` <span class="badge ${src.cls}" title="${src.tip}">${src.lbl}</span>` : ''}${
              showDiff ? ` <span class="muted small">（计划 ${fmtMoney(r.plannedTotal, inst.currency)}）</span>` : ''}</div>
            <div class="due">本金 ${fmtMoney(r.principal, inst.currency)}${r.fee ? ` · ${feeWord} ${fmtMoney(r.fee, inst.currency)}` : ''}${
              showDiff ? ` · <span class="muted small">实际（差 ${d > 0 ? '+' : ''}${d.toFixed(2)}）</span>` : ''}</div>
          </div>
          <div class="due">到期 ${fmtDate(r.dueDate)}</div>
          <div>${r.paid ? '<span class="badge success">已付</span>' : '<span class="badge warn">待付</span>'}</div>
          <div style="display:flex;gap:6px;justify-content:flex-end">
            ${!r.paid && isActive ? `<button class="btn sm primary" data-act="inst-pay" data-id="${inst.id}" data-period="${r.index}">记一笔</button>` : ''}
            <button class="btn sm" data-act="inst-period" data-id="${inst.id}" data-period="${r.index}"
              title="${r.paid ? '修改这一期的金额（会改已记流水）' : '手填这一期的金额（覆盖计划值）'}">金额</button>
          </div>
        </div>`;
      }).join('')}
    </div>

    <div class="muted small" style="margin-top:12px;line-height:1.6">
      计划按「逐期计息、四舍五入到分、末期一次性调整」计算${basisLabel}。
      银行报价口径各家不同（计息基准 360/365、月供取整方式），所以<b>记账时按银行账单填实际金额</b>：
      差额会摆在明面上，后续期按新的剩余本金自动重算，计划本身不被改写。
    </div>

    <div class="row" style="gap:6px;margin-top:14px;flex-wrap:wrap">
      <button class="btn sm" data-act="inst-calibrate" data-id="${inst.id}">
        ${inst.calibrated ? '重新校准口径' : '按银行账单校准'}</button>
      ${isActive ? `<button class="btn success sm" data-act="inst-settle" data-id="${inst.id}">提前结清</button>` : ''}
      <button class="btn sm" data-act="inst-toggle" data-id="${inst.id}">${isActive ? '标记结清' : '重新激活'}</button>
    </div>
    ${inst.calibrated ? `<div class="muted small" style="margin-top:8px;line-height:1.6">
      当前按<b>实测校准口径</b>推算未还期${inst.calibRate ? `（有效年利率 ${(inst.calibRate * 100).toFixed(4)}%）` : ''}。
      <b>合同条款没有被改动</b>（总额 / 期数 / 合同利率原样保留），可随时一键还原。
    </div>` : ''}
  `;
}

/* ---------- 打开详情弹窗 ---------- */
export function openInstDetail(id) {
  const inst = (INSTS || []).find(x => x.id === id);
  if (!inst) return;
  openModal({
    title: inst.name || '分期详情',
    large: true,
    body: instDetailHTML(inst),
  });
}
