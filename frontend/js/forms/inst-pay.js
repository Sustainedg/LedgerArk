/* ============================================================
 * 模态表单：分期「记一笔」/「提前结清」——按银行账单填**实际金额**。
 *
 * 为什么要这一步：银行的报价口径（计息基准 360/365、月供取整方式）各家不同，
 * 本程序算的是**合同口径的计划值**，与账单必然有零头差。所以计划表由算法负责、
 * 流水由用户按账单负责 —— 用户填进来的就是事实，系统照单全收并据此重算后续期，
 * 而不是把账单「纠正」成计划值。
 *
 * 默认值就是计划值：绝大多数期两者一致，直接点保存即可；只有对不上时才需要改。
 * 改动会写进流水备注（标注「实际金额」），事后可追溯这一期为什么与计划不同。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, num } from '../core/dom.js';
import { fmtMoney } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { INSTS } from '../core/store.js';

const findInst = id => (INSTS || []).find(x => x.id === id);
const rowOf = (inst, period) => (inst.schedule || []).find(r => r.index === period) || {};

/* ---------- 记一笔 ---------- */
export function openInstPayForm(id, period) {
  const inst = findInst(id);
  if (!inst) return toast('分期计划不存在', 'error');
  const row = rowOf(inst, period);
  const isLoan = (inst.repayMethod || 'flat') !== 'flat';
  const label = isLoan ? '利息' : '手续费';

  openModal({
    title: `第 ${period} 期 · 按实际金额记账`,
    body: `
      <div class="muted small" style="margin-bottom:12px">
        计划值：本金 ${fmtMoney(row.principal, inst.currency)} + ${label} ${fmtMoney(row.fee, inst.currency)}
        = ${fmtMoney(row.total, inst.currency)}。与银行账单不一致时按账单改，不改就直接保存。
        <br>改动只影响这一期的流水与剩余本金，<b>后续期会自动按新的剩余本金重算</b>。
      </div>
      <div class="grid grid-2">
        <div class="field"><label>实际本金</label><input class="input num" type="number" step="0.01" min="0" id="pay-p" value="${row.principal ?? 0}"></div>
        <div class="field"><label>实际${label}</label><input class="input num" type="number" step="0.01" min="0" id="pay-f" value="${row.fee ?? 0}"></div>
        <div class="field" style="grid-column:1/-1"><label>合计</label><div class="num" id="pay-total" style="font-weight:700;font-size:18px"></div></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="pay-ok">保存</button>`,
    onMount() {
      const p = $('#pay-p'), f = $('#pay-f');
      const sync = () => {
        $('#pay-total').textContent = fmtMoney(num(p.value) + num(f.value), inst.currency);
      };
      p.addEventListener('input', sync);
      f.addEventListener('input', sync);
      sync();
      $('#pay-ok').addEventListener('click', async () => {
        const actual = { principal: num(p.value), fee: num(f.value) };
        if (actual.principal + actual.fee <= 0) return toast('实际金额必须大于 0', 'error');
        try {
          const r = await API.payInstallment(id, period, actual);
          closeModal();
          await reload();
          const diff = num(r.actual?.principal) + num(r.actual?.fee) - num(row.total);
          toast(Math.abs(diff) < 0.01
            ? `第 ${period} 期已记账`
            : `第 ${period} 期已按实际金额记账（与计划差 ${diff > 0 ? '+' : ''}${diff.toFixed(2)}）`,
            'success');
          openInstDetail(id);
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ---------- 提前结清 ---------- */
export function openInstSettleForm(id) {
  const inst = findInst(id);
  if (!inst) return toast('分期计划不存在', 'error');
  const left = num(inst.summary?.remainSum);
  const periods = inst.periods - inst.paidPeriods;

  openModal({
    title: '提前结清',
    body: `
      <div class="muted small" style="margin-bottom:12px">
        剩余 ${periods} 期，计划余额 ${fmtMoney(left, inst.currency)}。
        银行结清通常还含违约金 / 结算日利息，<b>请按银行账单填实际结清金额</b>；
        留空则按计划余额记账。
      </div>
      <div class="field"><label>实际结清金额</label><input class="input num" type="number" step="0.01" min="0" id="st-amt" value="${left}"></div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="st-ok">确认结清</button>`,
    onMount() {
      $('#st-ok').addEventListener('click', async () => {
        const raw = $('#st-amt').value.trim();
        const amount = raw === '' ? undefined : num(raw);
        if (amount !== undefined && amount <= 0) return toast('结清金额必须大于 0', 'error');
        try {
          const r = await API.settleInstallment(id, amount);
          closeModal();
          await reload();
          const diff = num(r.settledAmount) - num(r.plannedAmount);
          toast(Math.abs(diff) < 0.01
            ? '已结清'
            : `已按实际金额结清（与计划差 ${diff > 0 ? '+' : ''}${diff.toFixed(2)}）`, 'success');
          openInstDetail(id);
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* 详情本身是弹窗，刷新它只能关掉旧的再开新的（动态导入避免循环依赖）。 */
let _detail = null;
function openInstDetail(id) {
  if (!_detail) {
    import('../views/installments.js')
      .then(m => { _detail = m.openInstDetail; })
      .catch(() => {});
  }
  if (_detail) _detail(id);
}
