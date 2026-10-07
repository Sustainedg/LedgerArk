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
  { v: 'closing', lbl: '结账' },
];

const WINDOW_LABELS = { week: '本周', month: '本月', quarter: '本季', year: '本年' };

/* ── 标题自动生成 ──
 * 「任务标题模板」是派生任务的唯一文案来源（`todos.title` 是 NOT NULL），
 * 所以它不能空。但让用户照着 placeholder 手打 `{account_name}` 是没有必要的 ——
 * 这里按 condition_type 生成一个**本来就该长那样**的默认值，用户不碰也能存。
 *
 * 🚨 占位符名的三条纪律：
 * 1. 只能用 `modules/todo/domain/rules.py` 各 `evaluate_*` 实际注入的 kwargs
 *    （改这里必须同步改那里），`_SafeFormatter` 对未注入的键**静默保留 `{xxx}`**；
 * 2. `{category}` 注入的是 `params.category`，也就是**科目 id / 短码**（前端
 *    `optNatureTree` 的 option value 就是 id），不是中文名 —— 所以分类这一段
 *    **不能靠占位符**，得在生成时把中文名取出来直接写进标题；
 * 3. `{account_name}` / `{entity_title}` 注入的是展示名，可以放心用。
 */
function selectedLabel(sel) {
  const opt = sel && sel.selectedOptions && sel.selectedOptions[0];
  if (!opt) return '';
  return opt.textContent.replace(/[　\s]*└[　\s]*/g, '').replace(/[　\s]*·.*$/, '').trim();
}

function defaultTitle(type) {
  if (type === 'threshold') {
    const op = (OPERATORS.find(o => o.v === $('#rule-op').value) || {}).lbl || '低于';
    return `{account_name} 余额${op} {threshold} 元`;
  }
  if (type === 'frequency') {
    const win = WINDOW_LABELS[$('#rule-window').value] || '本月';
    const cat = $('#rule-cat').value
      ? selectedLabel($('#rule-cat'))
      : '全部分类';
    const metric = $('#rule-metric').value === 'amount'
      ? `金额超过 {amount} 元`
      : '笔数达到 {count} 笔';
    return `${win}「${cat}」${metric}`;
  }
  if (type === 'schedule') {
    return $('#rule-overdue-only').checked
      ? '{entity_title} 已逾期 {days} 天'
      : '{entity_title} 将于 {due_date} 到期（剩 {days} 天）';
  }
  return '';
}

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
        <div class="field" style="grid-column:1/-1"><label>任务标题模板</label><input class="input" id="rule-title-tpl" value="${escapeHtml(data.template?.title || '')}" placeholder="按条件类型自动生成，可直接改"></div>
      </div>
      <div id="cond-form">${conditionFormHTML(curType, data.params)}</div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="rule-save">保存</button>`,
    onMount() {
      const typeSel = $('#rule-type');
      const condWrap = $('#cond-form');
      const titleInput = $('#rule-title-tpl');

      /** 自动标题的「未被用户接管」判定：只有空值或上次自动生成的那一串才允许改写。
       *  编辑已有规则时 `autoTitle` 起始为 null，字段里存着用户自己的标题 → 直接跳过。 */
      let autoTitle = null;
      const fillAutoTitle = () => {
        if (titleInput.value.trim() && titleInput.value !== autoTitle) return;
        autoTitle = defaultTitle(curType);
        titleInput.value = autoTitle;
      };

      // 新增时先填一版；编辑时字段已有值，这里什么都不做。
      fillAutoTitle();

      typeSel.addEventListener('change', () => {
        curType = typeSel.value;
        condWrap.innerHTML = conditionFormHTML(curType, {});
        fillAutoTitle();
      });

      // 影响标题文案的选项（操作符 / 窗口 / 指标 / 仅逾期）改动后跟着重算。
      // 事件委托在容器上，换类型重建 innerHTML 不必重绑。
      condWrap.addEventListener('change', fillAutoTitle);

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