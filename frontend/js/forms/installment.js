/* ============================================================
 * 模态表单：分期。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, debounce, escapeHtml, num } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, INSTS, accById, isFundingAcc } from '../core/store.js';
import {
    firstCategory,
    optAccounts,
    optCategories,
    optCurrencies,
    optDayCountBases,
    optIntervals,
    optParties,
    optRepayMethods,
  } from '../ui/form-controls.js';

/* ============================================================
 * 费率单位：**表单按百分数收，后端按小数存**。
 *
 * 2026-10-10 修一个 100 倍的单位事故：输入框标签写着「年利率（%）」，
 * 提交时却原样把用户填的数字当小数发出去 —— 填 `1`（本意 1%）被后端
 * 解释成年利率 100%，利息直接放大到本金的 29 倍。所以：
 *   · 读：库里的 0.01（= 1%）→ 表单显示 1
 *   · 写：表单的 1（用户写的就是百分数）→ 提交 0.01
 * 换算只在这两个函数里发生，别处一律不许碰 feeRate。
 * ============================================================ */
const rateToPercent = v => num(v) * 100;
const rateToFraction = v => num(v) / 100;

export function openInstForm(id) {
  const inst = id
    ? (INSTS || []).find(x => x.id === id) || DB.installments.find(x => x.id === id)
    : null;
  const data = inst ? { ...inst } : {
    name: '', partyId: '',
    accountId: DB.accounts.find(isFundingAcc)?.id || DB.accounts[0]?.id || '',
    totalAmount: 0, currency: 'CNY',
    periods: 12, paidPeriods: 0, startDate: todayStr(), interval: 'monthly',
    feeRate: 0, repayMethod: 'flat', dayCountBasis: 'monthly',
    category: firstCategory('expense'),
    interestCategory: '', tagIds: [], note: '', status: 'active',
  };
  openModal({
    title: inst ? '编辑分期' : '新增分期付款',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field"><label>计划名称</label><input class="input" id="in-name" value="${escapeHtml(data.name)}" placeholder="如：iPhone 分期"></div>
        <div class="field"><label>交易对象</label><select class="select" id="in-party"><option value="">— 无 —</option>${optParties(data.partyId)}</select></div>
        <div class="field"><label>扣款账户</label><select class="select" id="in-acc">${optAccounts(data.accountId)}</select></div>
        <div class="field"><label>币种</label><select class="select" id="in-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>总金额（本金）</label><input class="input num" type="number" step="0.01" id="in-total" value="${data.totalAmount}"></div>
        <div class="field">
          <label id="in-fee-label">总手续费率（%）</label>
          <input class="input num" type="number" step="0.0001" id="in-fee" value="${rateToPercent(data.feeRate)}">
          <div class="muted small" id="in-fee-hint"></div>
        </div>
        <div class="field"><label>还款方式</label><select class="select" id="in-method">${optRepayMethods(data.repayMethod || 'flat')}</select></div>
        <div class="field"><label>计息基准</label><select class="select" id="in-basis">${optDayCountBases(data.dayCountBasis || 'monthly')}</select><div class="muted small" id="in-basis-hint"></div></div>
        <div class="field"><label>期数</label><input class="input num" type="number" id="in-periods" value="${data.periods}"></div>
        <div class="field"><label>已还期数</label><input class="input num" type="number" id="in-paid" value="${data.paidPeriods}"></div>
        <div class="field"><label>起始日期</label><input class="input" type="date" id="in-start" value="${data.startDate}"></div>
        <div class="field"><label>周期</label><select class="select" id="in-intv">${optIntervals(data.interval)}</select></div>
        <div class="field"><label>本金分类</label><select class="select" id="in-cat">${optCategories(data.category || firstCategory('expense'), 'expense')}</select></div>
        <div class="field" id="f-icat" style="display:none"><label>利息分类</label><select class="select" id="in-icat"><option value="">— 并入本金分类 —</option>${optCategories(data.interestCategory || '', 'expense')}</select></div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="in-note" value="${escapeHtml(data.note || '')}"></div>
        <div class="field" style="grid-column:1/-1"><label>还款试算</label><div class="muted small" id="in-preview">—</div></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="in-save">保存</button>`,
    onMount() {
      $('#in-acc').addEventListener('change', () => {
        const a = accById($('#in-acc').value); if (a) $('#in-cur').value = a.currency;
      });
      /* 还款方式切换时的三件事：费率字段语义、利息分类可见性、计息基准可用性。
         ⚠️ 等额本息必须**锁死**按月基准并说明原因，而不是给一个形同虚设的开关：
         它的月供是合同约定固定额，换基准日只会让「合同额」与「按基准日算出来的
         息」互相矛盾（后端 prepare_plan 也会 400 拒绝）。 */
      const syncMethod = () => {
        const method = $('#in-method').value;
        const isLoan = method !== 'flat';
        $('#in-fee-label').textContent = isLoan ? '年利率（%）' : '总手续费率（%）';
        $('#in-fee-hint').textContent = isLoan
          ? '填 1 = 年利率 1%。按还款周期逐期计息，累计利息 ≠ 1% × 年数（如 100 万 360 期等额本息约 15.8%）。'
          : '填 1.5 = 整个分期的总手续费是本金的 1.5%（不是每年）。';
        $('#f-icat').style.display = isLoan ? '' : 'none';
        const basis = $('#in-basis');
        const lockBasis = method === 'equal_payment';
        basis.disabled = lockBasis;
        if (lockBasis && basis.value !== 'monthly') basis.value = 'monthly';
        $('#in-basis-hint').textContent = lockBasis
          ? '等额本息的月供按合同固定，不受计息基准影响'
          : '按 360 / 365 天计息时，每期利息 = 剩余本金 × 年利率 × 该期天数 ÷ 基准';
      };
      /* 试算一律向后端要（/api/meta/plan-preview），不在前端复算公式 ——
         两份算法必然漂移，而用户没法判断哪一份是对的。

         🚨 声明必须排在**所有**引用它的 addEventListener **之前**：
         `refreshPreview` 作为实参会被立即求值，而 `const` 在声明之前处于
         暂时性死区（TDZ）——`addEventListener('change', refreshPreview)`
         那行会抛 `Cannot access 'refreshPreview' before initialization`，
         把 onMount 剩下的代码**全部截断**（包括保存按钮的点击监听）。
         症状极其隐蔽：弹窗已经渲染好了，表单看上去完全正常，试算区永远停在
         「—」，用户点「保存」却毫无反应（既不发请求也不报错）。 */
      const refreshPreview = debounce(async () => {
        const total = num($('#in-total').value);
        const periods = num($('#in-periods').value);
        const box = $('#in-preview');
        if (total <= 0 || periods <= 0) { box.textContent = '请先填写本金与期数'; return; }
        try {
          const r = await API.planPreview({
            totalAmount: total,
            periods,
            feeRate: rateToFraction($('#in-fee').value),
            interval: $('#in-intv').value,
            repayMethod: $('#in-method').value,
            dayCountBasis: $('#in-basis').value,
            startDate: $('#in-start').value || todayStr(),
          });
          const s = r.summary || {};
          const rows = r.rows || [];
          const method = $('#in-method').value;
          const isLoan = method !== 'flat';
          const last = rows[rows.length - 1] || {};
          // 每期金额的含义随还款方式变：先息后本首期只还息，
          // 拿「首期总额」当月供显示会让人以为少算了本金。
          let perText;
          if (method === 'interest_first') {
            perText = `每期利息 ${num(last.fee)} · 末期还本付息 ${num(last.total)}`;
          } else if (method === 'equal_principal') {
            perText = `首期 ${num(s.perPeriod)} · 末期 ${num(last.total)}`;
          } else {
            perText = `每期应还 ${num(s.perPeriod)}`;
          }
          box.textContent = [
            perText,
            `${isLoan ? '利息' : '手续费'}合计 ${num(s.interestTotal)}`,
            `还款总额 ${num(s.grandTotal)}`,
            /* 🚨 比率**由后端算**（`domain/plans.py::summary` 的 `interestRatioPercent`），
               前端不做除法：试算与保存后的计划详情读的是同一个值。
               原来这里自己写 `interestTotal / totalAmount * 100` —— 看着只是「一个比率」，
               实际是**第三份口径**，与排期表、汇总表各算各的，出偏差时没人知道该信哪个。 */
            `利息占本金 ${num(s.interestRatioPercent)}%`,
          ].join(' · ');
        } catch (err) {
          box.textContent = err && err.message ? err.message : '试算失败';
        }
      }, 300);

      /* 监听注册统一放在 refreshPreview 声明**之后**（TDZ 的理由见上面那段注释）——
         顺序不能反，反了就是「保存按钮点不动」的那个静默故障。 */
      $('#in-method').addEventListener('change', () => { syncMethod(); refreshPreview(); });
      $('#in-basis').addEventListener('change', refreshPreview);
      ['in-total', 'in-fee', 'in-periods'].forEach(id =>
        $('#' + id).addEventListener('input', refreshPreview));
      $('#in-intv').addEventListener('change', refreshPreview);
      syncMethod();
      refreshPreview();

      $('#in-save').addEventListener('click', async () => {
        const v = {
          name: $('#in-name').value.trim(),
          partyId: $('#in-party').value || null,
          accountId: $('#in-acc').value,
          currency: $('#in-cur').value,
          totalAmount: num($('#in-total').value),
          feeRate: rateToFraction($('#in-fee').value),
          repayMethod: $('#in-method').value,
          dayCountBasis: $('#in-basis').value || 'monthly',
          periods: num($('#in-periods').value),
          paidPeriods: num($('#in-paid').value),
          startDate: $('#in-start').value || todayStr(),
          interval: $('#in-intv').value,
          note: $('#in-note').value,
          status: data.status || 'active',
          category: $('#in-cat').value || firstCategory('expense'),
          interestCategory: $('#in-method').value !== 'flat' ? ($('#in-icat').value || '') : '',
          tagIds: data.tagIds || [],
        };
        if (!v.name) return toast('请填写计划名称', 'error');
        if (!v.accountId) return toast('请选择扣款账户', 'error');
        if (v.totalAmount <= 0) return toast('请输入总金额', 'error');
        if (v.periods <= 0) return toast('请输入正确的期数', 'error');
        if (v.paidPeriods > v.periods) return toast('已还期数不能大于总期数', 'error');
        if (v.feeRate < 0) return toast('费率不能为负数', 'error');
        // 年利率 100% 起步基本是「把百分数当小数填了」或手误，直接拦下并说清楚
        if (v.repayMethod !== 'flat' && v.feeRate > 1) {
          return toast('年利率超过 100%，请确认填的是百分数（如年利率 1% 填 1）', 'error');
        }
        try {
          if (inst) await API.updateInstallment(inst.id, v);
          else await API.createInstallment(v);
          closeModal();
          await reload();
          toast(inst ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}
