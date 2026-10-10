/* ============================================================
 * 模态表单：分期的「单期金额」与「口径校准」。
 *
 * 这两个是一对：
 *   · 单期金额 = **指定某一期**的值（未记账期写覆盖值，已记账期改流水）；
 *   · 口径校准 = 用若干期的实测值**反解银行口径**，后面各期自动跟着对齐。
 *
 * 为什么必须能逐期手填：银行的报价口径（360/365、促销利率、月供取整到元）
 * 与合同条款之间的差是**参数差**，不是「某期多还了几块钱」。硬套合同口径
 * 会让每一期都差一点，而差额随剩余本金放大。校准就是把这个参数差显式找出来。
 *
 * ⚠️ 两处都**不在前端复算任何金额**：拟合与推算全在后端（`/calibration`
 * 与排期接口是同一套实现）。前端只负责收数字、把残差如实显示出来。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtMoney } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { INSTS } from '../core/store.js';

const findInst = id => (INSTS || []).find(x => x.id === id);
const rowOf = (inst, period) =>
  (inst.schedule || []).find(r => r.index === period) || {};

/* ---------- 单期金额 ---------- */
export function openInstPeriodForm(id, period) {
  const inst = findInst(id);
  if (!inst) return toast('分期计划不存在', 'error');
  const row = rowOf(inst, period);
  const isLoan = (inst.repayMethod || 'flat') !== 'flat';
  const label = isLoan ? '利息' : '手续费';
  const recorded = row.source === 'recorded';

  openModal({
    title: `第 ${period} 期 · 金额`,
    body: `
      <div class="muted small" style="margin-bottom:12px">
        当前：本金 ${fmtMoney(row.principal, inst.currency)} + ${label} ${fmtMoney(row.fee, inst.currency)}
        = ${fmtMoney(row.total, inst.currency)}
        ${row.source === 'override' ? '<br><b>这一期已被手动覆盖</b>，改成下面的值即可。' : ''}
        ${recorded
          ? '<br>这一期<b>已记账</b>，保存会直接改那笔流水的金额（钱已出账，改的是事实）。'
          : '<br>这一期<b>未记账</b>，保存会写成覆盖值，只影响它之后的期，不产生流水。'}
        <br>改动只影响这一期与后续期，<b>已记账的期不会被回溯改写</b>。
      </div>
      <div class="grid grid-2">
        <div class="field"><label>本金</label>
          <input class="input num" type="number" step="0.01" min="0" id="pd-p" value="${row.principal ?? 0}"></div>
        <div class="field"><label>${label}</label>
          <input class="input num" type="number" step="0.01" min="0" id="pd-f" value="${row.fee ?? 0}"></div>
      </div>
      ${recorded ? `<div style="margin-top:14px"><button class="btn sm" id="pd-del">撤销这一期</button>
        <span class="muted small" style="margin-left:8px">删掉该期流水（进回收站，可恢复）并回退进度</span></div>` : ''}
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="pd-ok">保存</button>`,
    onMount() {
      $('#pd-ok').addEventListener('click', async () => {
        const body = { principal: num($('#pd-p').value), fee: num($('#pd-f').value) };
        if (body.principal + body.fee <= 0) return toast('金额必须大于 0', 'error');
        try {
          await API.setInstallmentPeriod(id, period, body);
          closeModal();
          await reload();
          toast('已更新该期金额', 'success');
        } catch (err) { handleError(err); }
      });
      const del = $('#pd-del');
      if (del) del.addEventListener('click', async () => {
        if (!confirm(`撤销第 ${period} 期？该期流水会移入回收站（可恢复），进度一并回退。`)) return;
        try {
          const r = await API.clearInstallmentPeriod(id, period);
          closeModal();
          await reload();
          toast(r.removedTransactions
            ? `已撤销第 ${period} 期（${r.removedTransactions} 笔流水可恢复）`
            : `已清除第 ${period} 期的覆盖值`, 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ---------- 口径校准 ---------- */
export function openInstCalibrateForm(id) {
  const inst = findInst(id);
  if (!inst) return toast('分期计划不存在', 'error');
  const rows = inst.schedule || [];
  /* 只有已记账的期才是「已发生的事实」，才配当拟合依据。 */
  const usable = rows.filter(r => r.source === 'recorded');
  const isFlat = (inst.repayMethod || 'flat') === 'flat';

  openModal({
    title: '按银行账单校准',
    large: true,
    body: `
      <div class="muted small" style="margin-bottom:12px">
        勾选<b>已经记过账</b>、且金额与银行账单一致的期，系统会反解出银行那一套口径
        （${isFlat ? '每期手续费' : '有效年利率'}）并重算后面所有期。
        ${isFlat
          ? '<br>均摊的每期手续费与余额无关，所以<b>读一期即全表对齐</b>，勾一期就够。'
          : '<br>贷款类只勾一期也能解出利率，<b>多勾几期更抗手抄误差</b>。'}
        <br>⚠️ 校准<b>不改合同条款</b>（总额 / 期数 / 合同利率原样保留），随时可一键还原。
      </div>
      ${usable.length
        ? `<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:6px;margin-bottom:14px">
            ${usable.map(r => `
              <label class="row" style="gap:6px;cursor:pointer;margin:0">
                <input type="checkbox" class="cal-p" value="${r.index}" ${r.index === usable[0].index ? 'checked' : ''}>
                <span>第 ${r.index} 期
                  <span class="muted small">${fmtMoney(r.principal + r.fee, inst.currency)}</span></span>
              </label>`).join('')}
           </div>`
        : '<div class="empty" style="margin-bottom:14px">还没有已记账的期。先用「记一笔」把对得上账单的期记下来，才能校准。</div>'}
      <div class="muted small" id="cal-fit" style="padding:10px;border:1px solid var(--line);border-radius:6px">—</div>
      ${inst.calibrated
        ? '<div style="margin-top:12px"><button class="btn sm" id="cal-reset">清除校准参数，还原合同口径</button></div>'
        : ''}
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>关闭</button>
             <button class="btn primary" id="cal-ok" ${usable.length ? '' : 'disabled'}>按勾选期校准并保存</button>`,
    onMount() {
      const fitBox = $('#cal-fit');
      const picked = () => Array.from(document.querySelectorAll('.cal-p:checked'))
        .map(el => Number(el.value));

      const showFit = async () => {
        const periods = picked();
        if (!periods.length) { fitBox.textContent = '—'; return; }
        fitBox.textContent = '试算中…';
        try {
          const r = await API.calibrateInstallment(id, periods, true);
          const f = r.fit || {};
          const parts = [`按 ${f.samples} 期拟合`];
          if (f.annualRate != null) parts.push(`有效年利率 ${(f.annualRate * 100).toFixed(4)}%`);
          if (f.payment != null) parts.push(`每期应还 ${fmtMoney(f.payment, inst.currency)}`);
          if (f.perFee != null) parts.push(`每期${isFlat ? '手续费' : '费用'} ${fmtMoney(f.perFee, inst.currency)}`);
          if (f.fixedFee) parts.push(`每期固定费用 ${fmtMoney(f.fixedFee, inst.currency)}`);
          parts.push(`残差合计 ${fmtMoney(f.residualTotal, inst.currency)}`);
          fitBox.innerHTML = escapeHtml(parts.join(' · ')) +
            (f.exact
              ? '<br><b>完全对齐</b>：这些期一个分都不差。'
              : `<br><span class="muted">最大偏差 ${fmtMoney(f.residualMax, inst.currency)}，保存后仍会按这组参数推算。</span>`) +
            (f.samples < 3
              ? '<br><span class="muted">⚠️ 勾选期数偏少：2 期时拟合必然零残差，那不代表真的对齐。</span>'
              : '');
        } catch (err) {
          fitBox.textContent = (err && err.message) || '试算失败';
        }
      };

      document.querySelectorAll('.cal-p').forEach(el =>
        el.addEventListener('change', showFit));
      showFit();

      const reset = $('#cal-reset');
      if (reset) reset.addEventListener('click', async () => {
        try {
          await API.resetInstallmentCalibration(id);
          closeModal();
          await reload();
          toast('已还原成合同口径', 'success');
        } catch (err) { handleError(err); }
      });

      $('#cal-ok').addEventListener('click', async () => {
        const periods = picked();
        if (!periods.length) return toast('请至少勾选一期', 'error');
        try {
          const r = await API.calibrateInstallment(id, periods, false);
          closeModal();
          await reload();
          const f = r.fit || {};
          toast(f.exact ? `已按 ${f.samples} 期校准，完全对齐`
                        : `已按 ${f.samples} 期校准（最大偏差 ${num(f.residualMax).toFixed(2)}）`, 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}
