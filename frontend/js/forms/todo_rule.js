/* ============================================================
 * 模态表单：待办规则（新增 / 编辑）。
 *
 * 三类条件参数表单按 condition_type 切换：
 *   threshold  → 账户 + 操作符 + 阈值金额 + 币种
 *   frequency  → 分类 + 交易类型 + 窗口 + 指标 + 操作符 + 阈值
 *   schedule   → 来源类型 + 提前天数 + 仅逾期
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, TODO_RULES } from '../core/store.js';
import { optAccounts, optNatureTree } from '../ui/form-controls.js';

const CONDITION_TYPES = [
  { v: 'threshold', lbl: '阈值', desc: '账户余额越过某条线' },
  { v: 'frequency', lbl: '频次', desc: '时间窗口内流水笔数/金额越线' },
  { v: 'schedule', lbl: '时间', desc: '某来源实体即将/已经到期' },
];

const OPERATORS = [
  { v: 'lt', lbl: '低于' },
  { v: 'gt', lbl: '高于' },
  { v: 'lte', lbl: '不低于' },
  { v: 'gte', lbl: '不高于' },
];

const FREQ_OPERATORS = [
  { v: 'gt', lbl: '超过' },
  { v: 'gte', lbl: '达到' },
];

const WINDOWS = [
  { v: 'week', lbl: '本周' },
  { v: 'month', lbl: '本月' },
  { v: 'quarter', lbl: '本季' },
  { v: 'year', lbl: '本年' },
];

const METRICS = [
  { v: 'count', lbl: '按笔数' },
  { v: 'amount', lbl: '按金额' },
];

const TX_TYPES = [
  { v: '', lbl: '不限' },
  { v: 'expense', lbl: '支出' },
  { v: 'income', lbl: '收入' },
];

const SOURCE_TYPES = [
  { v: 'installment', lbl: '分期' },
  { v: 'recurring', lbl: '定期交易' },
];

function thresholdFormHTML(params) {
  const p = params || {};
  return `<div class="grid grid-2" id="cond-threshold">
    <div class="field"><label>监控账户</label><select class="select" id="rule-acc">${optAccounts(p.accountId || '')}</select></div>
    <div class="field"><label>比较操作</label><select class="select" id="rule-op">${OPERATORS.map(o => `<option value="${o.v}" ${o.v === (p.operator || 'lt') ? 'selected' : ''}>${o.lbl}</option>`).join('')}</select></div>
    <div class="field"><label>阈值金额（元）</label><input class="input num" type="number" step="0.01" id="rule-threshold" value="${p.thresholdMinor ? (p.thresholdMinor / 100).toFixed(2) : ''}"></div>
    <div class="field"><label>币种</label><input class="input" id="rule-currency" value="${escapeHtml(p.currency || 'CNY')}" readonly></div>
  </div>`;
}

function frequencyFormHTML(params) {
  const p = params || {};
  const catOptions = `<option value="">不限分类</option>`
    + optNatureTree('expense', p.category || '')
    + optNatureTree('income', p.category || '');
  return `<div class="grid grid-2" id="cond-frequency">
    <div class="field"><label>分类</label><select class="select" id="rule-cat">${catOptions}</select></div>
    <div class="field"><label>交易类型</label><select class="select" id="rule-txtype">${TX_TYPES.map(t => `<option value="${t.v}" ${t.v === (p.txType || '') ? 'selected' : ''}>${t.lbl}</option>`).join('')}</select></div>
    <div class="field"><label>时间窗口</label><select class="select" id="rule-window">${WINDOWS.map(w => `<option value="${w.v}" ${w.v === (p.window || 'month') ? 'selected' : ''}>${w.lbl}</option>`).join('')}</select></div>
    <div class="field"><label>统计指标</label><select class="select" id="rule-metric">${METRICS.map(m => `<option value="${m.v}" ${m.v === (p.metric || 'count') ? 'selected' : ''}>${m.lbl}</option>`).join('')}</select></div>
    <div class="field"><label>比较操作</label><select class="select" id="rule-freqop">${FREQ_OPERATORS.map(o => `<option value="${o.v}" ${o.v === (p.operator || 'gt') ? 'selected' : ''}>${o.lbl}</option>`).join('')}</select></div>
    <div class="field"><label>阈值</label><input class="input num" type="number" id="rule-freq-threshold" value="${p.threshold ?? ''}"></div>
  </div>`;
}

function scheduleFormHTML(params) {
  const p = params || {};
  return `<div class="grid grid-2" id="cond-schedule">
    <div class="field"><label>来源类型</label><select class="select" id="rule-source">${SOURCE_TYPES.map(s => `<option value="${s.v}" ${s.v === (p.sourceType || 'installment') ? 'selected' : ''}>${s.lbl}</option>`).join('')}</select></div>
    <div class="field"><label>提前几天提醒</label><input class="input num" type="number" id="rule-lead" value="${p.leadDays ?? ''}" placeholder="0=到期当天，留空=只提醒逾期"></div>
    <div class="field" style="grid-column:1/-1"><label><input type="checkbox" id="rule-overdue-only" ${p.overdueOnly ? 'checked' : ''}> 仅提醒已逾期（忽略未到期）</label></div>
  </div>`;
}

function conditionFormHTML(conditionType, params) {
  if (conditionType === 'threshold') return thresholdFormHTML(params);
  if (conditionType === 'frequency') return frequencyFormHTML(params);
  if (conditionType === 'schedule') return scheduleFormHTML(params);
  return '';
}

function collectParams(conditionType) {
  if (conditionType === 'threshold') {
    const acc = DB.accounts.find(a => a.id === $('#rule-acc').value);
    return {
      accountId: $('#rule-acc').value,
      operator: $('#rule-op').value,
      thresholdMinor: Math.round(num($('#rule-threshold').value) * 100),
      currency: acc?.currency || 'CNY',
    };
  }
  if (conditionType === 'frequency') {
    return {
      category: $('#rule-cat').value || null,
      txType: $('#rule-txtype').value || null,
      window: $('#rule-window').value,
      metric: $('#rule-metric').value,
      operator: $('#rule-freqop').value,
      threshold: num($('#rule-freq-threshold').value),
    };
  }
  if (conditionType === 'schedule') {
    const lead = $('#rule-lead').value;
    return {
      sourceType: $('#rule-source').value,
      leadDays: lead === '' ? null : num(lead),
      overdueOnly: $('#rule-overdue-only').checked,
    };
  }
  return {};
}

export function openTodoRuleForm(id) {
  const rule = id ? (TODO_RULES || []).find(x => x.id === id) : null;
  const data = rule ? { ...rule } : {
    name: '', conditionType: 'threshold', params: {}, template: { title: '', priority: 2 },
  };

  let curType = data.conditionType;

  openModal({
    title: rule ? '编辑规则' : '新增规则',
    large: true,
    body: `
      <div class="grid grid-2">
        <div class="field" style="grid-column:1/-1"><label>规则名称</label><input class="input" id="rule-name" value="${escapeHtml(data.name)}" placeholder="如：储蓄卡余额低于500元"></div>
        <div class="field"><label>条件类型</label><select class="select" id="rule-type">${CONDITION_TYPES.map(t => `<option value="${t.v}" ${t.v === curType ? 'selected' : ''}>${t.lbl} — ${t.desc}</option>`).join('')}</select></div>
        <div class="field"><label>派生任务优先级</label><select class="select" id="rule-pri">${[1, 2, 3].map(p => `<option value="${p}" ${p === (data.template?.priority || 2) ? 'selected' : ''}>${p === 1 ? '高' : p === 2 ? '中' : '低'}</option>`).join('')}</select></div>
        <div class="field" style="grid-column:1/-1"><label>任务标题模板</label><input class="input" id="rule-title-tpl" value="${escapeHtml(data.template?.title || '')}" placeholder="如：账户 {account_name} 余额低于 {threshold}"></div>
      </div>
      <div id="cond-form">${conditionFormHTML(curType, data.params)}</div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="rule-save">保存</button>`,
    onMount() {
      const typeSel = $('#rule-type');
      const condWrap = $('#cond-form');

      typeSel.addEventListener('change', () => {
        curType = typeSel.value;
        condWrap.innerHTML = conditionFormHTML(curType, {});
      });

      $('#rule-save').addEventListener('click', async () => {
        const name = $('#rule-name').value.trim();
        if (!name) return toast('请填写规则名称', 'error');
        const titleTpl = $('#rule-title-tpl').value.trim();
        if (!titleTpl) return toast('请填写任务标题模板', 'error');

        const params = collectParams(curType);
        if (curType === 'threshold' && !params.accountId) return toast('请选择监控账户', 'error');
        if (curType === 'threshold' && params.thresholdMinor <= 0) return toast('请输入阈值金额', 'error');
        if (curType === 'frequency' && params.threshold <= 0) return toast('请输入阈值', 'error');

        const body = {
          name,
          conditionType: curType,
          params,
          template: {
            title: titleTpl,
            priority: Number($('#rule-pri').value),
          },
        };
        try {
          if (rule) await API.updateTodoRule(rule.id, body);
          else await API.createTodoRule(body);
          closeModal();
          await reload();
          toast(rule ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}