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
 *
 * 视觉与凭证明细视图（views/journal.js 的 .voucher-t）同源：
 * 一张「会计科目 × 借方金额 × 贷方金额」的分录表，借方行在上、
 * 贷方行在下，表尾合计行实时校验借贷平衡。
 *
 *   · 借方行 / 贷方行**同表分区**（上借下贷），行首「借/贷」标记，结构清晰；
 *   · 金额输入**千分位实时格式化**（1,234,567.89），位数一目了然；
 *   · 支持**上传附件**（复用 mountAttachments，refType='transaction'，
 *     新建时 tempRefId → 保存后 rebind 到真实流水 id）。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { todayStr } from '../core/format.js';
import { openModal, closeModal } from '../core/modal.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import { DB } from '../core/store.js';
import { accountLabel } from '../ui/form-controls.js';
import { mountAttachments } from './attachments.js';

/* 可选作凭证行的科目：全部叶子科目（含资金 / 应收应付 / 损益）。
 * 根科目与中间层不出现 —— 往它们身上记账没有会计意义。
 * label 带编码前缀（如「1001 库存现金」），按编码排序方便查找。 */
const voucherAccountOptions = () => {
  const parents = new Set(DB.accounts.filter(a => !a.archived).map(a => a.parentId).filter(Boolean));
  return DB.accounts
    .filter(a => !a.archived && !a.isSystem && !parents.has(a.id))
    .map(a => ({ v: a.id, lbl: accountLabel(a) }))
    .sort((a, b) => a.lbl.localeCompare(b.lbl, 'zh'));
};

/** 空行模板（direction 固定，不可切换 —— 分区决定方向）。 */
const emptyLine = direction => ({ accountId: '', direction, amount: '', summary: '' });

/* ------------------------------------------------------------
 * 金额千分位格式化
 *   输入框显示带千分位的字符串（"1,234,567.89"），内部存原始数字。
 *   聚焦时去逗号方便编辑，失焦时格式化显示。
 * ------------------------------------------------------------ */
function formatAmountDisplay(raw) {
  if (raw === '' || raw == null) return '';
  const n = num(raw);
  if (!isFinite(n)) return '';
  const s = String(raw).replace(/,/g, '');
  const dotIdx = s.indexOf('.');
  const intPart = dotIdx >= 0 ? s.slice(0, dotIdx) : s;
  const decPart = dotIdx >= 0 ? s.slice(dotIdx + 1).slice(0, 2) : '';
  const intFmt = Number(intPart || '0').toLocaleString('zh-CN');
  return decPart !== '' ? `${intFmt}.${decPart}` : (dotIdx >= 0 ? `${intFmt}.` : intFmt);
}
function parseAmountDisplay(display) { return String(display || '').replace(/,/g, ''); }

const fmt2 = v => num(v).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/* ------------------------------------------------------------
 * 分录表 HTML
 *   与 journal 视图的 .voucher-t 同一套视觉语言：
 *   表头「会计科目 | 借方金额 | 贷方金额 | 摘要」，
 *   借方行在上、贷方行在下，行首标「借/贷」。
 *   每行：科目下拉 | 金额输入(仅对应方向有输入框) | 摘要 | 删除
 * ------------------------------------------------------------ */

/** 单行 HTML。借方行的金额落在「借方金额」列，贷方行落在「贷方金额」列，
 *  另一列留空 —— 与纸质记账凭证「一行只落一边」的画法一致。 */
const lineHtml = (line, idx, accOpts) => {
  const isDr = line.direction === 'debit';
  const amtVal = escapeHtml(formatAmountDisplay(line.amount));
  const dirTag = isDr ? '<span class="vc-dir debit">借</span>' : '<span class="vc-dir credit">贷</span>';
  /* 借方行：科目列 + 金额输入(借) + 空(贷) + 摘要 + 删除
     贷方行：科目列 + 空(借) + 金额输入(贷) + 摘要 + 删除 */
  return `
    <tr class="vc-row ${line.direction}" data-idx="${idx}">
      <td class="vc-acc-cell">
        ${dirTag}
        <select class="select vc-acc" title="选择科目">${accOpts.map(o =>
          `<option value="${escapeHtml(o.v)}" ${o.v === line.accountId ? 'selected' : ''}>${escapeHtml(o.lbl)}</option>`).join('')}</select>
      </td>
      <td class="vch-num vc-amt-cell">${isDr
        ? `<input class="input num vc-amt" type="text" inputmode="decimal" placeholder="0.00" value="${amtVal}" data-raw="${escapeHtml(line.amount)}">`
        : ''}</td>
      <td class="vch-num vc-amt-cell">${!isDr
        ? `<input class="input num vc-amt" type="text" inputmode="decimal" placeholder="0.00" value="${amtVal}" data-raw="${escapeHtml(line.amount)}">`
        : ''}</td>
      <td class="vc-sum-cell"><input class="input vc-sum" type="text" placeholder="摘要（可选）" value="${escapeHtml(line.summary || '')}"></td>
      <td class="vc-del-cell"><button type="button" class="iconbtn vc-del" data-line-del title="删除此行">×</button></td>
    </tr>`;
};

/** 借贷分录表完整 HTML（表头 + 借方行 + 贷方行 + 合计行）。 */
const voucherTableHtml = (lines, accOpts) => {
  const debitLines = lines.filter(l => l.direction === 'debit');
  const creditLines = lines.filter(l => l.direction === 'credit');
  const globalIdx = (arr, i) => lines.indexOf(arr[i]);
  const debitRows = debitLines.map((l, i) => lineHtml(l, globalIdx(debitLines, i), accOpts)).join('');
  const creditRows = creditLines.map((l, i) => lineHtml(l, globalIdx(creditLines, i), accOpts)).join('');
  const debitTotal = debitLines.reduce((s, l) => s + num(l.amount), 0);
  const creditTotal = creditLines.reduce((s, l) => s + num(l.amount), 0);
  const balanced = Math.abs(debitTotal - creditTotal) < 0.005 && debitTotal > 0;
  const diff = Math.round((debitTotal - creditTotal) * 100) / 100;
  return `
    <table class="voucher-t vc-table">
      <thead>
        <tr>
          <th>会计科目</th>
          <th class="vch-num">借方金额</th>
          <th class="vch-num">贷方金额</th>
          <th class="vc-sum-th">摘要</th>
          <th class="vc-del-th"></th>
        </tr>
      </thead>
      <tbody>
        ${debitRows}
        ${creditRows}
      </tbody>
      <tfoot>
        <tr class="vc-add-row">
          <td colspan="5">
            <button type="button" class="btn sm ghost vc-add" data-line-add="debit">+ 借方行</button>
            <button type="button" class="btn sm ghost vc-add" data-line-add="credit">+ 贷方行</button>
          </td>
        </tr>
        <tr class="vc-totals ${balanced ? 'ok' : 'diff'}">
          <td>合计</td>
          <td class="vch-num dr">${fmt2(debitTotal)}</td>
          <td class="vch-num cr">${fmt2(creditTotal)}</td>
          <td colspan="2">${balanced
            ? '<span class="fx-pnl gain">借贷平衡</span>'
            : `<span class="fx-pnl loss">差额 ${fmt2(diff)}</span>`}</td>
        </tr>
      </tfoot>
    </table>`;
};

/** 凭证表单补充样式（复用全局 .voucher-t，仅追加少量录入控件样式）。 */
const VC_CSS = `
  <style>
  /* 表头行 —— 复用全局 .voucher-t 的 table-layout:auto，列宽自动分配 */
  .vc-table th, .vc-table td { vertical-align: middle; }
  .vc-table .vc-sum-th { width: 30%; }
  .vc-table .vc-del-th { width: 32px; white-space: nowrap; }

  /* 科目列：行首借/贷标记 + 下拉 */
  .vc-acc-cell { display: flex; align-items: center; gap: 6px; }
  .vc-acc-cell .select { padding: 6px 8px; font-size: 12.5px; }
  .vc-dir {
    font-weight: 700; font-size: 12px; flex: none; width: 18px; text-align: center;
    border-radius: 4px; line-height: 20px;
  }
  .vc-dir.debit { color: var(--accent-strong); }
  .vc-dir.credit { color: var(--exp); }

  /* 金额单元格：输入框撑满列宽，右对齐等宽数字 */
  .vc-amt-cell { padding: 3px 10px !important; }
  .vc-amt {
    width: 100%; text-align: right; padding: 6px 8px; font-size: 13px; font-weight: 600;
    font-variant-numeric: tabular-nums; font-family: var(--font-num);
  }
  .vc-amt::placeholder { font-weight: 400; color: var(--muted); }

  /* 摘要列 */
  .vc-sum-cell { padding: 3px 10px !important; }
  .vc-sum { padding: 6px 8px; font-size: 12.5px; }

  /* 删除按钮 */
  .vc-del-cell { padding: 3px 6px !important; text-align: center; }
  .vc-del { width: 26px; height: 26px; line-height: 26px; font-size: 16px; }

  /* 加行按钮行 */
  .vc-add-row td { border-bottom: 0 !important; padding: 8px 10px !important; }
  .vc-add-row .btn { margin-right: 6px; }

  /* 合计行 */
  .vc-totals td { font-size: 13px; }
  .vc-totals .vch-num { font-size: 14px; }
  .vc-totals.diff .vch-num { color: var(--exp); }
  .vc-totals.ok .vch-num { color: var(--text); }

  /* 借/贷行交替底色（极淡），辅助视觉分区 —— 复用全局 --accent-soft / --exp-soft，
     自动跟随 accent 主题与暗色模式 */
  .vc-row.debit td { background: var(--accent-soft); }
  .vc-row.credit td { background: var(--exp-soft); }
  .vc-row:hover td { background: var(--panel-2); }

  /* 附件区：复用 tx-form 的 .attachment-area 结构 */
  </style>`;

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
      ${VC_CSS}
      <div class="grid grid-2" style="margin-bottom:14px">
        <div class="field">
          <label>日期</label>
          <input class="input" type="date" id="vc-date" value="${t ? t.date : todayStr()}">
        </div>
        <div class="field">
          <label>凭证字 / 备注</label>
          <input class="input" type="text" id="vc-note"
            placeholder="如：10 月第 3 号记账凭证" value="${escapeHtml((t && t.note) || '')}">
        </div>
      </div>
      <div id="vc-table-wrap"></div>
      <div class="field" style="margin-top:14px">
        <label>附件 / 票据</label>
        <div class="attachment-area">
          <div class="attachment-list" id="vc-attachment-list"></div>
          <button type="button" class="btn attachment-add-btn" id="vc-attachment-add">+ 添加附件</button>
          <input type="file" id="vc-attachment-input" multiple hidden>
        </div>
      </div>`,
    footer: `
      <span style="flex:1"></span>
      ${t ? '<button class="btn danger" data-act="delete-voucher">删除</button>' : ''}
      <button class="btn" data-close>取消</button>
      <button class="btn primary" id="vc-save">保存</button>
    `,
    onMount(modal) {
      const tableWrap = $('#vc-table-wrap', modal);

      function paintTable() {
        const accOpts = voucherAccountOptions();
        tableWrap.innerHTML = voucherTableHtml(lines, accOpts);
        bindAllAmounts();
      }

      /* 只刷新合计行（输入金额时频繁调用，不重画表）。 */
      function refreshTotals() {
        const debitTotal = lines.filter(l => l.direction === 'debit').reduce((s, l) => s + num(l.amount), 0);
        const creditTotal = lines.filter(l => l.direction === 'credit').reduce((s, l) => s + num(l.amount), 0);
        const balanced = Math.abs(debitTotal - creditTotal) < 0.005 && debitTotal > 0;
        const diff = Math.round((debitTotal - creditTotal) * 100) / 100;
        const footRow = modal.querySelector('.vc-totals');
        if (!footRow) return;
        const drCell = footRow.querySelector('.vch-num.dr');
        const crCell = footRow.querySelector('.vch-num.cr');
        const statusCell = footRow.querySelector('td:last-child');
        if (drCell) drCell.textContent = fmt2(debitTotal);
        if (crCell) crCell.textContent = fmt2(creditTotal);
        if (statusCell) statusCell.innerHTML = balanced
          ? '<span class="fx-pnl gain">借贷平衡</span>'
          : `<span class="fx-pnl loss">差额 ${fmt2(diff)}</span>`;
        footRow.classList.toggle('ok', balanced);
        footRow.classList.toggle('diff', !balanced);
      }

      function readRow(rowEl) {
        const idx = Number(rowEl.dataset.idx);
        const amtInput = rowEl.querySelector('.vc-amt');
        const rawAmount = amtInput ? parseAmountDisplay(amtInput.value) : (lines[idx]?.amount || '');
        lines[idx] = {
          ...lines[idx],
          accountId: rowEl.querySelector('.vc-acc').value,
          amount: rawAmount,
          summary: rowEl.querySelector('.vc-sum').value,
        };
        if (amtInput) amtInput.dataset.raw = rawAmount;
      }

      function bindAmountInput(rowEl) {
        const amtInput = rowEl.querySelector('.vc-amt');
        if (!amtInput) return;
        amtInput.addEventListener('input', () => {
          const raw = parseAmountDisplay(amtInput.value);
          amtInput.dataset.raw = raw;
          const idx = Number(rowEl.dataset.idx);
          if (lines[idx]) lines[idx].amount = raw;
          refreshTotals();
        });
        amtInput.addEventListener('blur', () => {
          const raw = parseAmountDisplay(amtInput.value);
          if (raw === '' || isNaN(Number(raw))) { amtInput.value = ''; }
          else { amtInput.value = formatAmountDisplay(raw); }
        });
        amtInput.addEventListener('focus', () => {
          const raw = amtInput.dataset.raw || parseAmountDisplay(amtInput.value);
          amtInput.value = raw;
        });
      }

      function bindAllAmounts() {
        modal.querySelectorAll('.vc-row').forEach(bindAmountInput);
      }

      /* 事件委托：科目/摘要输入 → 收行数据 */
      const body = modal.querySelector('.modal-b') || modal;
      body.addEventListener('input', e => {
        const row = e.target.closest('.vc-row');
        if (!row) return;
        if (e.target.classList.contains('vc-amt')) return;
        readRow(row);
      });

      /* 事件委托：删除行 / 加行 */
      body.addEventListener('click', e => {
        const delBtn = e.target.closest('[data-line-del]');
        if (delBtn) {
          const row = delBtn.closest('.vc-row');
          const idx = Number(row.dataset.idx);
          const dir = lines[idx].direction;
          const sameDirCount = lines.filter(l => l.direction === dir).length;
          if (sameDirCount <= 1) return toast(`${dir === 'debit' ? '借方' : '贷方'}至少保留一行`, 'info');
          lines.splice(idx, 1);
          paintTable();
          return;
        }
        const addBtn = e.target.closest('[data-line-add]');
        if (addBtn) {
          const direction = addBtn.dataset.lineAdd;
          lines.push(emptyLine(direction));
          paintTable();
          const rows = modal.querySelectorAll(`.vc-row.${direction}`);
          const last = rows[rows.length - 1]?.querySelector('.vc-acc');
          if (last) last.focus();
          return;
        }
      });

      /* ===== 附件 ===== */
      const attachmentState = mountAttachments({
        modal, prefix: 'vc', refType: 'transaction', item: t, noun: '附件', icon: '📄',
      });

      /* 保存 */
      $('#vc-save', modal).addEventListener('click', async () => {
        modal.querySelectorAll('.vc-row').forEach(readRow);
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
            accountId: l.accountId, direction: l.direction,
            amount: num(l.amount), summary: (l.summary || '').trim(),
          })),
        };
        try {
          let txId;
          if (t) { await API.updateVoucher(t.id, body); txId = t.id; }
          else { const created = await API.createVoucher(body); txId = created?.id || created; }
          if (attachmentState) {
            if (!t && txId && attachmentState.tempRefId?.startsWith('temp_')) {
              try { await API.attachmentRebind('transaction', attachmentState.tempRefId, txId); }
              catch (e) { /* rebind 失败不阻断 */ }
            }
            for (const aid of attachmentState.removedIds) {
              try { await API.attachmentDelete(aid); } catch (e) { /* 删除失败不阻断 */ }
            }
          }
          closeModal();
          await reload();
          toast(t ? '凭证已更新' : '凭证已保存', 'success');
        } catch (err) { handleError(err); }
      });

      /* 删除 */
      const delBtn = modal.querySelector('[data-act="delete-voucher"]');
      if (delBtn) delBtn.addEventListener('click', async () => {
        if (!confirm('确定删除该凭证？删除后可在「回收站」中恢复。')) return;
        try {
          await API.deleteVoucher(t.id);
          closeModal();
          await reload();
          toast('已移入回收站', 'success');
        } catch (err) { handleError(err); }
      });

      paintTable();
    },
  });
}
