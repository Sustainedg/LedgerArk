/* ============================================================
 * 模态表单：账户。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, debounce, escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, accById, isLiability } from '../core/store.js';
import { optAccountTypes, optCurrencies, optGroups } from '../ui/form-controls.js';

export function openAccountForm(id) {
  const a = id ? accById(id) : null;
  const data = a ? { ...a } : {
    name: '', type: 'debit', currency: 'CNY', groupId: DB.groups[0]?.id || '',
    initialBalance: 0, icon: '', note: '', archived: false, cycleStartDay: 1, cycleEndDay: 31,
  };

  openModal({
    title: a ? '编辑账户' : '新增账户',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>账户名</label><input class="input" id="ac-name" value="${escapeHtml(data.name)}"></div>
        <div class="field"><label>类型</label><select class="select" id="ac-type">${optAccountTypes(data.type)}</select></div>
        <div class="field"><label>标的（币种/证券）</label><select class="select" id="ac-cur">${optCurrencies(data.currency)}</select></div>
        <div class="field"><label>所属分组</label><select class="select" id="ac-grp"><option value="">— 未分组 —</option>${optGroups(data.groupId)}</select></div>
        <div class="field"><label>${isLiability(data) ? '初始欠款' : '初始余额'}</label><input class="input num" type="number" step="0.01" id="ac-init" value="${data.initialBalance}"></div>
        <div class="field"><label>图标（emoji 或文字）</label><input class="input" id="ac-icon" value="${escapeHtml(data.icon || '')}" maxlength="2"></div>
        <div class="field" style="grid-column:1/-1">
          <label>账单周期</label>
          <div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
            <span class="muted small">从每月</span>
            <input class="input num" type="number" min="1" max="28" id="ac-cycle-s" value="${data.cycleStartDay}" style="width:80px">
            <span class="muted small">日到</span>
            <input class="input num" type="number" min="1" max="31" id="ac-cycle-e" value="${data.cycleEndDay}" style="width:80px">
            <span class="muted small">日（含）。结束日 &lt; 开始日 表示跨月（如信用卡 5 号 → 次月 4 号）</span>
          </div>
          <div id="ac-cycle-preview" class="muted small" style="margin-top:4px"></div>
        </div>
        <div class="field" style="grid-column:1/-1"><label>备注</label><input class="input" id="ac-note" value="${escapeHtml(data.note || '')}"></div>
        <div class="field" style="grid-column:1/-1"><label class="row" style="gap:6px;cursor:pointer"><span class="switch"><input type="checkbox" id="ac-arch" ${data.archived ? 'checked' : ''}><span></span></span> 归档（不计入总览，但仍保留历史）</label></div>
      </div>
    `,
    footer: `
      <span style="flex:1"></span>
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="ac-save">保存</button>
    `,
    onMount() {
      /* 周期预览由后端推算，保证与保存后的实际口径完全一致 */
      const refreshCyclePreview = debounce(async () => {
        const s = Math.min(28, Math.max(1, num($('#ac-cycle-s').value) || 1));
        const e = Math.min(31, Math.max(1, num($('#ac-cycle-e').value) || 31));
        const box = $('#ac-cycle-preview');
        try {
          const info = await API.cyclePreview({ startDay: s, endDay: e });
          box.textContent = `当前周期：${info.label} · 今日所在周期：${info.cycle.start} → ${info.cycle.end}`;
        } catch (err) { box.textContent = ''; }
      }, 150);
      $('#ac-cycle-s').addEventListener('input', refreshCyclePreview);
      $('#ac-cycle-e').addEventListener('input', refreshCyclePreview);
      refreshCyclePreview();

      $('#ac-save').addEventListener('click', async () => {
        const v = {
          name: $('#ac-name').value.trim(),
          type: $('#ac-type').value,
          currency: $('#ac-cur').value,
          groupId: $('#ac-grp').value || null,
          initialBalance: num($('#ac-init').value),
          icon: $('#ac-icon').value.trim(),
          note: $('#ac-note').value,
          archived: $('#ac-arch').checked,
          cycleStartDay: Math.min(28, Math.max(1, num($('#ac-cycle-s').value) || 1)),
          cycleEndDay: Math.min(31, Math.max(1, num($('#ac-cycle-e').value) || 31)),
        };
        if (!v.name) return toast('请填写账户名', 'error');
        try {
          if (a) await API.updateAccount(a.id, v);
          else await API.createAccount(v);
          closeModal();
          await reload();
          toast(a ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}
