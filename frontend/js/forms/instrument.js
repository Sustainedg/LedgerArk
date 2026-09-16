/* ============================================================
 * 模态表单：标的与标的类型。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { closeModal, openModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { refreshMeta, reload } from '../core/session.js';
import { DB, META } from '../core/store.js';

export function openInstrumentForm(preset = {}, onSaved = null) {
  /* 类型下拉来自后端（现金 + `instrument_kinds` 目录），**不在前端硬编码**：
     类型是用户可以在设置页增删改的，写死一份就会「设置里新建的类型这里选不到」。
     兜底只留一个现金，保证 META 还没加载时表单也不至于空着。 */
  const kinds = (META.instrumentKinds && META.instrumentKinds.length)
    ? META.instrumentKinds
    : [{ v: 'currency', lbl: '现金' }];
  const kindVal = preset.kind && kinds.some(k => k.v === preset.kind)
    ? preset.kind
    : kinds[0].v;
  openModal({
    title: '新增标的',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>标的类型</label>
          <select class="select" id="ins-kind">
            ${kinds.map(k => `<option value="${k.v}" ${k.v === kindVal ? 'selected' : ''}>${k.lbl}</option>`).join('')}
          </select>
        </div>
        <div class="field"><label>标的代码 <span class="muted small">字母 / 数字 / . _ - :</span></label><input class="input" id="ins-code" value="${escapeHtml(preset.code || '')}" placeholder="手输，如 600519 / SH.600519 / USD"></div>
        <div class="field"><label>标的名称</label><input class="input" id="ins-name" value="${escapeHtml(preset.name || '')}" placeholder="如 贵州茅台 / 美元"></div>
        <div class="field"><label>符号</label><input class="input" id="ins-symbol" placeholder="如 $ / 茅" maxlength="4"></div>
        <div class="field"><label>汇率/单价 (→${DB.settings.baseCurrency})</label><input class="input num" type="number" step="0.0001" id="ins-rate" value="1" placeholder="1.00"></div>
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ins-save">保存</button>`,
    onMount(modal) {
      $('#ins-save').addEventListener('click', async () => {
        const v = {
          kind: $('#ins-kind').value,
          code: $('#ins-code').value.trim().toUpperCase(),
          name: $('#ins-name').value.trim(),
          symbol: $('#ins-symbol').value.trim() || $('#ins-code').value.trim(),
          rate: num($('#ins-rate').value) || 1,
        };
        if (!v.code) return toast('请填写代码', 'error');
        if (!v.name) return toast('请填写名称', 'error');
        try {
          await API.createCurrency(v);
          closeModal();
          await reload();   // 先刷新：DB.currencies 有了它，标的下拉才选得中
          toast('已添加', 'success');
          if (onSaved) onSaved(v.code);
        } catch (err) { handleError(err); }
      });
    },
  });
}

/**
 * 标的类型的新增 / 编辑弹窗（设置页「标的类型」卡片）。
 *
 * `code` 是主键，**创建后不可改** —— 流水与标的都靠它归类，改了等于改写历史
 * （后端 patch 接口也只收 name / sort）。因此编辑态把代码框禁用并说明原因。
 */

export function openInstrumentKindForm(code) {
  const list = DB.instrumentKinds || [];
  const k = code ? list.find(x => x.code === code) : null;
  const maxSort = list.reduce((m, x) => Math.max(m, num(x.sort)), 0);
  const data = k ? { ...k } : { code: '', name: '', unit: '', sort: maxSort + 1 };
  openModal({
    title: k ? '编辑标的类型' : '新增标的类型',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>代码${k ? '（不可改）' : ''}</label>
          <input class="input" id="ik-code" value="${escapeHtml(data.code)}" ${k ? 'disabled' : ''} placeholder="小写英文，如 bond / crypto"></div>
        <div class="field"><label>名称</label><input class="input" id="ik-name" value="${escapeHtml(data.name)}" placeholder="如 债券 / 数字货币"></div>
        <div class="field"><label>单位</label><input class="input" id="ik-unit" value="${escapeHtml(data.unit || '')}" maxlength="4" placeholder="股 / 份 / 张 / 手"></div>
        <div class="field"><label>排序</label><input class="input num" type="number" id="ik-sort" value="${data.sort}"></div>
      </div>
      <div class="muted small" style="margin-top:8px">
        ${k ? '代码创建后不可修改：流水与标的都按它归类，改了等于改写历史。'
      : '代码用「英文/数字/下划线」，会作为写入流水的类型值；名称只用于显示。'}
        单位只影响措辞（凭证摘要「买入 1000 股 贵州茅台」），留空就不提单位。
      </div>
    `,
    footer: `<span style="flex:1"></span><button class="btn" data-close>取消</button><button class="btn primary" id="ik-save">保存</button>`,
    onMount() {
      $('#ik-save').addEventListener('click', async () => {
        const name = $('#ik-name').value.trim();
        const unit = $('#ik-unit').value.trim();
        const sort = num($('#ik-sort').value) || 1;
        if (!name) return toast('请填写名称', 'error');
        try {
          if (k) {
            await API.updateInstrumentKind(k.code, { name, unit, sort });
          } else {
            const c = $('#ik-code').value.trim().toLowerCase();
            if (!c) return toast('请填写代码', 'error');
            if (!/^[a-z][a-z0-9_]{0,15}$/.test(c)) {
              return toast('代码只能是小写字母开头、含小写字母/数字/下划线，最长 16 位', 'error');
            }
            await API.createInstrumentKind({ code: c, name, unit, sort });
          }
          closeModal();
          await refreshMeta();  // 类型目录在 META 里，不重取表单下拉还是旧的一批
          await reload();
          toast(k ? '已更新' : '已新增', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}
