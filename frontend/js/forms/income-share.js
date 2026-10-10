/* ============================================================
 * 模态表单：收入分摊计划（新建 / 编辑 / 提前终止）。
 *
 * 新建表单的三个科目选择器**分别按性质过滤**（资产 / 负债 / 收入），
 * 而不是给一个「全部账户」下拉让用户自己挑 —— 合同负债挂到收入科目上，
 * 凭证照样配平、试算平衡照样是平的，只有合同负债余额永远对不上，
 * 而那种错在界面上完全看不出来。所以能在**选择时**就不给出错的选项。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import {
  DB, INCOMESHARES, accById, isFundingAcc,
} from '../core/store.js';
import { optCurrencies, optParties } from '../ui/form-controls.js';

const INTERVALS = [
  { v: 'monthly', lbl: '按月' },
  { v: 'biweekly', lbl: '按双周' },
  { v: 'quarterly', lbl: '按季' },
];

/**
 * 按**科目性质**列叶子科目。收入分摊的三个腿各有硬性性质要求
 * （资产 / 负债 / 收入），所以过滤条件就是 ``nature``，不能靠名字猜。
 *
 * 叶子判定用 ``!a.hasChildren`` —— 与 store 里的 ``isFundingAcc`` 同一判据：
 * 父科目只是聚合文件夹，选了它流水就挂到聚合节点上，
 * 「父 = 子树之和」被破坏，净资产与统计从此对不上（而且不报错）。
 */
function optByNature(nature, selectedId) {
  const list = (DB.accounts || []).filter(
    a => !a.archived && !a.isSystem && !a.hasChildren
      && !(a.metaData || {}).root && a.nature === nature,
  );
  if (!list.length) return '<option value="">— 没有可用科目 —</option>';
  return '<option value="">— 选择科目 —</option>'
    + list.map(a => `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>`
      + `${a.icon || ''} ${escapeHtml(a.name)}</option>`).join('');
}

const hasNature = nature => (DB.accounts || []).some(
  a => !a.archived && !a.isSystem && !a.hasChildren && a.nature === nature,
);

/** 没有负债 / 收入叶子科目时的引导 —— 那是新建这类合同的**前置条件**。 */
function missingNatureNotice() {
  const lacks = [];
  if (!hasNature('liability')) lacks.push('负债类（合同负债）');
  if (!hasNature('income')) lacks.push('收入类（主营业务收入等）');
  if (!lacks.length) return '';
  return `<div class="notice warn" style="margin-bottom:12px">
    账本里还没有 <b>${lacks.join(' / ')}</b> 的叶子科目。
    收入分摊需要「合同负债」与「收入」两个科目才能生成分录 ——
    没有它们凭证就凑不出这两条腿。请先到「账户」里新建对应性质的子科目。
  </div>`;
}

const firstFunding = () => (DB.accounts || []).find(isFundingAcc)?.id || '';
const findPlan = id => ((INCOMESHARES && INCOMESHARES.plans) || []).find(p => p.id === id);

/* ------------------------------------------------------------------
 * 编辑：只开放三个「不影响账」的字段
 * ------------------------------------------------------------------ */
function openEditForm(existing) {
  openModal({
    title: '编辑分摊计划',
    body: `<div class="grid grid-2">
        <div class="field" style="grid-column:1/-1"><label>客户名称 / 业务摘要</label>
          <input class="input" id="sh-name" value="${escapeHtml(existing.name)}"></div>
        <div class="field"><label>交易对象</label>
          <select class="select" id="sh-party"><option value="">— 无 —</option>${optParties(existing.partyId)}</select></div>
        <div class="field"><label>备注</label>
          <input class="input" id="sh-note" value="${escapeHtml(existing.note || '')}"></div>
      </div>
      <div class="notice" style="margin-top:12px">
        合同总额、分摊期数、三个科目与起始日在建立后不可修改 ——
        已摊销的期次是既成事实，改动会让合同负债余额与合同对不上且无从解释。
        需要调整请「提前终止」后重新新建。
      </div>`,
    footer: '<span style="flex:1"></span><button class="btn" data-close>取消</button>'
      + '<button class="btn primary" id="sh-save">保存</button>',
    onMount() {
      $('#sh-save').addEventListener('click', async () => {
        const name = $('#sh-name').value.trim();
        if (!name) return toast('请填写客户名称 / 业务摘要', 'error');
        try {
          await API.updateIncomeShare(existing.id, {
            name,
            partyId: $('#sh-party').value || null,
            note: $('#sh-note').value,
          });
          closeModal();
          await reload();
          toast('已更新', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/* ------------------------------------------------------------------
 * 新建
 * ------------------------------------------------------------------ */
function openCreateForm() {
  openModal({
    title: '新建收入分摊计划',
    large: true,
    body: `${missingNatureNotice()}
      <div class="notice" style="margin-bottom:12px">
        建立计划会<b>立即生成收款凭证</b>：借<b>收款账户</b> / 贷<b>合同负债</b>；
        合同负债要等每期摊销才逐笔转入收入科目。
      </div>
      <div class="grid grid-2">
        <div class="field" style="grid-column:1/-1"><label>客户名称 / 业务摘要</label>
          <input class="input" id="sh-name" placeholder="如：某某公司年度服务费"></div>
        <div class="field"><label>合同总额</label>
          <input class="input num" type="number" step="0.01" id="sh-total" placeholder="1200"></div>
        <div class="field"><label>币种</label>
          <select class="select" id="sh-cur">${optCurrencies('CNY')}</select></div>
        <div class="field"><label>收款账户（借方）</label>
          <select class="select" id="sh-acc">${optByNature('asset', firstFunding())}</select></div>
        <div class="field"><label>合同负债账户（贷方过渡）</label>
          <select class="select" id="sh-lia">${optByNature('liability', '')}</select></div>
        <div class="field"><label>目标收入账户（最终贷方）</label>
          <select class="select" id="sh-inc">${optByNature('income', '')}</select></div>
        <div class="field"><label>分摊期数</label>
          <input class="input num" type="number" id="sh-periods" value="12"></div>
        <div class="field"><label>收款日期</label>
          <input class="input" type="date" id="sh-received" value="${todayStr()}"></div>
        <div class="field"><label>开始分摊日期（第 1 期）</label>
          <input class="input" type="date" id="sh-start" value="${todayStr()}"></div>
        <div class="field"><label>分摊周期</label>
          <select class="select" id="sh-interval">${
            INTERVALS.map(i => `<option value="${i.v}">${i.lbl}</option>`).join('')
          }</select></div>
        <div class="field"><label>交易对象</label>
          <select class="select" id="sh-party"><option value="">— 无 —</option>${optParties('')}</select></div>
        <div class="field"><label>备注</label>
          <input class="input" id="sh-note"></div>
      </div>
      <div class="muted small" style="margin-top:8px" id="sh-hint"></div>`,
    footer: '<span style="flex:1"></span><button class="btn" data-close>取消</button>'
      + '<button class="btn primary" id="sh-save">保存并生成收款凭证</button>',
    onMount() {
      /* 每期金额只是**预估**：真正的分摊由后端算，且末期要吃掉除不尽的余数。
         所以这里写「约」，并说明余数去向 —— 给一个精确到分的假象会让用户
         在看到末期多几毛钱时以为系统算错了。 */
      const hint = $('#sh-hint');
      const refreshHint = () => {
        const total = num($('#sh-total').value);
        const n = num($('#sh-periods').value) || 0;
        hint.textContent = total > 0 && n > 0
          ? `每期约 ${(total / n).toFixed(2)} —— 末期会自动吃掉除不尽的余数，`
            + '保证各期之和严格等于总额'
          : '';
      };
      $('#sh-total').addEventListener('input', refreshHint);
      $('#sh-periods').addEventListener('input', refreshHint);
      refreshHint();

      /* 收款账户的币种带出合同币种（合同负债与收入都是本位币科目，
         摊销按本位币记账，这里不做换算）。 */
      $('#sh-acc').addEventListener('change', () => {
        const a = accById($('#sh-acc').value);
        if (a) $('#sh-cur').value = a.currency;
      });

      $('#sh-save').addEventListener('click', async () => {
        const v = {
          name: $('#sh-name').value.trim(),
          totalAmount: num($('#sh-total').value),
          currency: $('#sh-cur').value,
          accountId: $('#sh-acc').value,
          liabilityAccountId: $('#sh-lia').value,
          incomeAccountId: $('#sh-inc').value,
          periods: num($('#sh-periods').value),
          startDate: $('#sh-start').value || todayStr(),
          interval: $('#sh-interval').value,
          receivedAt: $('#sh-received').value || todayStr(),
          partyId: $('#sh-party').value || null,
          note: $('#sh-note').value,
        };
        if (!v.name) return toast('请填写客户名称 / 业务摘要', 'error');
        if (!(v.totalAmount > 0)) return toast('请输入合同总额', 'error');
        if (!v.accountId) return toast('请选择收款账户', 'error');
        if (!v.liabilityAccountId) return toast('请选择合同负债账户', 'error');
        if (!v.incomeAccountId) return toast('请选择目标收入账户', 'error');
        if (!(v.periods >= 1)) return toast('分摊期数至少为 1 期', 'error');
        try {
          await API.createIncomeShare(v);
          closeModal();
          await reload();
          toast('已建立计划并生成收款凭证', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

export function openShareForm(id) {
  const existing = id ? findPlan(id) : null;
  if (existing) openEditForm(existing);
  else openCreateForm();
}

/* ------------------------------------------------------------------
 * 提前终止（含退款决策）
 * ------------------------------------------------------------------ */
export function openShareTerminateForm(id) {
  const plan = findPlan(id);
  if (!plan) return toast('计划不存在，请刷新页面', 'error');

  const remain = num(plan.liabilityBalance);
  const pending = (plan.periods || 0) - (plan.executedCount || 0);
  const nm = aid => {
    const a = accById(aid);
    return a ? escapeHtml(a.name) : '<span class="muted">—</span>';
  };

  openModal({
    title: '提前终止分摊计划',
    body: `
      <div class="notice warn" style="margin-bottom:12px">
        终止会<b>作废全部 ${pending} 个未执行期次</b>，之后不再自动摊销。
        已摊销的 ${plan.executedCount} 期<b>不受影响</b>（它们是既成事实）。
      </div>

      <div class="grid grid-3" style="margin-bottom:12px">
        <div><div class="muted small">合同总额</div>
          <div style="font-weight:700">${escapeHtml(fmtMoneyOf(plan.totalAmount, plan.currency))}</div></div>
        <div><div class="muted small">已确认收入</div>
          <div style="font-weight:700">${escapeHtml(fmtMoneyOf(plan.releasedAmount, plan.currency))}</div></div>
        <div><div class="muted small">剩余合同负债</div>
          <div style="font-weight:700">${escapeHtml(fmtMoneyOf(plan.liabilityBalance, plan.currency))}</div></div>
      </div>

      ${remain > 0 ? `
        <div class="field" style="margin-bottom:10px">
          <label>是否把剩余的 ${escapeHtml(fmtMoneyOf(plan.liabilityBalance, plan.currency))} 退给客户？</label>
          <div class="row" style="gap:14px;margin-top:6px">
            <label class="row" style="gap:6px;cursor:pointer">
              <input type="radio" name="sh-refund" value="1" checked> 生成退款凭证
            </label>
            <label class="row" style="gap:6px;cursor:pointer">
              <input type="radio" name="sh-refund" value="0"> 不退款，仅终止
            </label>
          </div>
        </div>
        <div class="notice" id="sh-refund-preview" style="margin-bottom:12px"></div>
      ` : `
        <div class="notice" style="margin-bottom:12px">
          该计划的合同负债已摊销完毕，没有剩余负债需要退款。
        </div>
      `}

      <div class="field"><label>终止备注（会写进退款凭证摘要）</label>
        <input class="input" id="sh-term-note" placeholder="如：客户提前解约，按合同退回未履约部分"></div>`,
    footer: '<span style="flex:1"></span><button class="btn" data-close>取消</button>'
      + '<button class="btn danger" id="sh-term-save">确认终止</button>',
    onMount() {
      /* 退款是**要动钱的**，所以把将要生成的那张凭证原文摆出来让用户确认，
         而不是只给一个「确定退款吗」。终止后原始分录不会消失（只能作废），
         让用户看见自己批准的是什么，比多问一句「你确定吗」有用得多。 */
      const preview = $('#sh-refund-preview');
      const renderPreview = () => {
        if (!preview) return;
        const refund = document.querySelector('input[name="sh-refund"]:checked');
        if (!refund || refund.value !== '1') {
          preview.innerHTML = '将<b>不</b>生成退款凭证：剩余合同负债仍挂在账上，'
            + '需要你之后自行处理（例如另记一笔退款）。';
          return;
        }
        preview.innerHTML = `将生成退款凭证：<br />
          借 <b>${nm(plan.liabilityAccountId)}</b> ${escapeHtml(fmtMoneyOf(plan.liabilityBalance, plan.currency))}
          /贷 <b>${nm(plan.accountId)}</b> ${escapeHtml(fmtMoneyOf(plan.liabilityBalance, plan.currency))}`;
      };
      document.querySelectorAll('input[name="sh-refund"]')
        .forEach(el => el.addEventListener('change', renderPreview));
      renderPreview();

      $('#sh-term-save').addEventListener('click', async () => {
        const refund = document.querySelector('input[name="sh-refund"]:checked');
        const refundFlag = !!(refund && refund.value === '1' && remain > 0);
        if (refundFlag
            && !confirm(`确认退回 ${fmtMoneyOf(plan.liabilityBalance, plan.currency)} 给客户？`)) {
          return;
        }
        try {
          const res = await API.terminateIncomeShare(plan.id, {
            refund: refundFlag,
            note: $('#sh-term-note').value,
          });
          closeModal();
          await reload();
          toast(res.refundedThisTime > 0
            ? `已终止并生成退款凭证 ${res.refundVoucherNo || ''}`
            : '已终止，未发生退款', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/** 金额格式化的小工具（与 core/format 同口径，这里只为了少引一个模块名）。 */
function fmtMoneyOf(v, currency) {
  const n = num(v) || 0;
  return `${n.toFixed(2)} ${currency || ''}`.trim();
}
