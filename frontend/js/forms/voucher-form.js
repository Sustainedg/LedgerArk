/* ============================================================
 * 模态表单：借贷记账凭证（企业账本「记一笔」）。
 *
 * 企业账本里「记一笔」不再是业务化表单（支出/收入/转账），
 * 而是会计原生形态：N 借 M 贷、行级摘要、借贷合计实时校验。
 * 凭证头 = 一条 type="voucher" 的流水（金额 = 借方合计），
 * 各借贷腿在 voucher_lines 子表 —— 后端重建分录，前端只管编辑。
 *
 * 入口分派见 app.js / actions/tx.js：按 META.ledgerKind 决定
 * 打开本表单还是业务化的 tx-form。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { openModal, closeModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB, accById } from '../core/store.js';
import { optAccounts, accountLabel } from '../ui/form-controls.js';

/* 可选作凭证行的科目：全部叶子科目（含资金 / 应收应付 / 损益）。
 * 根科目与中间层不出现 —— 往它们身上记账没有会计意义。
 * label 带编码前缀（如「1001 库存现金」），按编码排序方便查找。 */
const voucherAccountOptions = () => {
  const parents = new Set(DB.accounts.filter(a => !a.archived).map(a => a.parentId).filter(Boolean));
  return DB.accounts
    .filter(a => !a.archived && !a.isSystem && !parents.has(a.id))
    .map(a => ({
      v: a.id,
      lbl: accountLabel(a),
    }))
    .sort((a, b) => a.lbl.localeCompare(b.lbl, 'zh'));
};

/** 空行模板（direction 由按钮组给）。 */
const emptyLine = direction => ({
  accountId: '',
  direction,
  amount: '',
  summary: '',
});

/** 一行的 HTML。`idx` 是行在数组里的下标（渲染用，不落库）。 */
const lineHtml = (line, idx, accOpts) => `
  <div class="vc-row" data-idx="${idx}">
    <button type="button" class="btn sm vc-dir ${line.direction}" data-dir-toggle
            title="点击切换借/贷">${line.direction === 'debit' ? '借' : '贷'}</button>
    <select class="select vc-acc">${accOpts.map(o =>
      `<option value="${escapeHtml(o.v)}" ${o.v === line.accountId ? 'selected' : ''}>${escapeHtml(o.lbl)}</option>`).join('')}</select>
    <input class="input num vc-amt" type="number" step="0.01" min="0" placeholder="0.00"
           value="${line.amount !== '' && line.amount != null ? line.amount : ''}">
    <input class="input vc-sum" type="text" placeholder="摘要（可选）" value="${escapeHtml(line.summary || '')}">
    <button type="button" class="iconbtn vc-del" data-line-del title="删除此行">×</button>
  </div>`;

/** 借贷合计行。不平衡时红字提示差额 —— 与后端校验同一口径（本位币），
 *  前端只做即时反馈，真正的拦截在保存时（跨币种行只有后端知道汇率）。 */
const totalsHtml = lines => {
  const debit = lines.filter(l => l.direction === 'debit')
    .reduce((s, l) => s + num(l.amount), 0);
  const credit = lines.filter(l => l.direction === 'credit')
    .reduce((s, l) => s + num(l.amount), 0);
  const balanced = Math.abs(debit - credit) < 0.005 && debit > 0;
  const diff = Math.round((debit - credit) * 100) / 100;
  return `
    <div class="vc-totals ${balanced ? 'ok' : 'diff'}">
      <span>借方合计 <b>${debit.toFixed(2)}</b></span>
      <span>贷方合计 <b>${credit.toFixed(2)}</b></span>
      ${balanced ? '<span class="vc-bal">✓ 借贷平衡</span>'
                 : `<span class="vc-diff">差额 ${diff.toFixed(2)}（借 − 贷）</span>`}
    </div>`;
};

/**
 * 打开借贷凭证表单。
 * @param {string|null} id 编辑已有凭证的流水 id；null = 新建
 * @param {object} preset 预填：`accountId` 时首行预选「借 该科目」
 *        （账户页「记一笔」入口用）。
 */
export function openVoucherForm(id = null, preset = {}) {
  const t = id ? DB.transactions.find(x => x.id === id) : null;
  if (id && (!t || t.type !== 'voucher')) {
    toast('该流水不是借贷记账凭证', 'error');
    return;
  }

  /* 行状态：新建给一借一贷两行空行；编辑从流水的 lines 还原。
   * preset.accountId（账户页入口）预填首行借方科目。 */
  let lines = t
    ? (t.lines || []).map(l => ({
        accountId: l.accountId,
        direction: l.direction,
        amount: String(num(l.amount)),
        summary: l.summary || '',
      }))
    : [
        { ...emptyLine('debit'), accountId: preset.accountId || '' },
        emptyLine('credit'),
      ];

  openModal({
    title: t ? '编辑凭证' : '记一笔 · 借贷凭证',
    large: true,
    body: `
      <div class="field" style="display:grid;grid-template-columns:2fr 2fr;gap:10px;margin-bottom:10px">
        <div class="field"><label>日期</label><input class="input" type="date" id="vc-date"
          value="${t ? t.date : todayStr()}"></div>
        <div class="field"><label>凭证字 / 备注</label><input class="input" type="text" id="vc-note"
          placeholder="如：10 月第 3 号记账凭证" value="${escapeHtml((t && t.note) || '')}"></div>
      </div>
      <div id="vc-lines"></div>
      <div style="margin:6px 0 10px">
        <button type="button" class="btn sm" data-line-add="debit">+ 借方行</button>
        <button type="button" class="btn sm" data-line-add="credit">+ 贷方行</button>
      </div>
      <div id="vc-totals"></div>
      <style>
        .vc-row { display:grid; grid-template-columns:52px 1.4fr 110px 1.2fr 30px; gap:6px; margin-bottom:6px; align-items:center; }
        .vc-dir { font-weight:700; }
        .vc-dir.debit { color:#3a8fe0; }
        .vc-dir.credit { color:#e04a4a; }
        .vc-totals { display:flex; gap:18px; padding:10px 12px; border-radius:10px; background:var(--card-2, rgba(127,127,127,.08)); font-size:13px; }
        .vc-totals.diff { background:rgba(224,74,74,.12); }
        .vc-bal { color:#1f9d63; font-weight:700; }
        .vc-diff { color:#e04a4a; font-weight:700; }
      </style>`,
    footer: `
      <span style="flex:1"></span>
      ${t ? '<button class="btn danger" data-act="delete-voucher">删除</button>' : ''}
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="vc-save">保存</button>
    `,
    onMount(modal) {
      const linesEl = $('#vc-lines', modal);
      const totalsEl = $('#vc-totals', modal);

      /* 画全部行 + 合计。行内容不聚焦 —— 重画发生在增删行之后，
       * 用户正在输入的框不该被 innerHTML 换掉。 */
      function paint() {
        const accOpts = voucherAccountOptions();
        linesEl.innerHTML = lines.map((l, i) => lineHtml(l, i, accOpts)).join('');
        totalsEl.innerHTML = totalsHtml(lines);
      }

      /* 从 DOM 收一行（按 data-idx 定位），不整表重收 ——
       * 单行内改值不需要触发重画。 */
      function readRow(rowEl) {
        const idx = Number(rowEl.dataset.idx);
        lines[idx] = {
          ...lines[idx],
          accountId: rowEl.querySelector('.vc-acc').value,
          amount: rowEl.querySelector('.vc-amt').value,
          summary: rowEl.querySelector('.vc-sum').value,
        };
      }

      function refreshTotals() {
        totalsEl.innerHTML = totalsHtml(lines);
      }

      /* 输入：只更新数据 + 合计，不重画行（重画会丢焦点） */
      linesEl.addEventListener('input', e => {
        const row = e.target.closest('.vc-row');
        if (!row) return;
        readRow(row);
        if (e.target.classList.contains('vc-amt')) refreshTotals();
      });

      /* 借/贷切换：换 class + 文案，同样不整行重画 */
      linesEl.addEventListener('click', e => {
        const dirBtn = e.target.closest('[data-dir-toggle]');
        if (dirBtn) {
          const row = dirBtn.closest('.vc-row');
          const idx = Number(row.dataset.idx);
          lines[idx].direction = lines[idx].direction === 'debit' ? 'credit' : 'debit';
          dirBtn.textContent = lines[idx].direction === 'debit' ? '借' : '贷';
          dirBtn.className = `btn sm vc-dir ${lines[idx].direction}`;
          refreshTotals();
          return;
        }
        const delBtn = e.target.closest('[data-line-del]');
        if (delBtn) {
          if (lines.length <= 2) return toast('凭证至少保留两行', 'info');
          lines.splice(Number(delBtn.closest('.vc-row').dataset.idx), 1);
          paint();
        }
      });

      /* 加行 */
      modal.querySelectorAll('[data-line-add]').forEach(btn => {
        btn.addEventListener('click', () => {
          lines.push(emptyLine(btn.dataset.lineAdd));
          paint();
          const last = linesEl.querySelector('.vc-row:last-child .vc-acc');
          if (last) last.focus();
        });
      });

      /* 保存 */
      $('#vc-save', modal).addEventListener('click', async () => {
        /* 先把当前 DOM 的输入收干净（焦点还在输入框里时没有 input 事件可依赖的最后一步） */
        linesEl.querySelectorAll('.vc-row').forEach(readRow);

        const debit = lines.filter(l => l.direction === 'debit');
        const credit = lines.filter(l => l.direction === 'credit');
        if (!debit.length || !credit.length) return toast('凭证必须同时有借方行与贷方行', 'error');
        if (lines.some(l => !l.accountId)) return toast('每一行都要选择科目', 'error');
        if (lines.some(l => !(num(l.amount) > 0))) return toast('每一行金额都必须大于 0', 'error');

        const dTotal = debit.reduce((s, l) => s + num(l.amount), 0);
        const cTotal = credit.reduce((s, l) => s + num(l.amount), 0);
        if (Math.abs(dTotal - cTotal) >= 0.005) {
          return toast(`借贷不平：借方 ${dTotal.toFixed(2)} / 贷方 ${cTotal.toFixed(2)}`, 'error');
        }

        const body = {
          date: $('#vc-date', modal).value || todayStr(),
          note: $('#vc-note', modal).value.trim(),
          lines: lines.map(l => ({
            accountId: l.accountId,
            direction: l.direction,
            amount: num(l.amount),
            summary: (l.summary || '').trim(),
          })),
        };
        try {
          if (t) await API.updateVoucher(t.id, body);
          else await API.createVoucher(body);
          closeModal();
          await reload();
          toast(t ? '凭证已更新' : '凭证已保存', 'success');
        } catch (err) {
          handleError(err);
        }
      });

      /* 删除（软删除进回收站，与流水同一口径） */
      const delBtn = modal.querySelector('[data-act="delete-voucher"]');
      if (delBtn) delBtn.addEventListener('click', async () => {
        if (!confirm('确定删除该凭证？删除后可在「回收站」中恢复。')) return;
        try {
          await API.deleteVoucher(t.id);
          closeModal();
          await reload();
          toast('已移入回收站', 'success');
        } catch (err) {
          handleError(err);
        }
      });

      paint();
    },
  });
}
