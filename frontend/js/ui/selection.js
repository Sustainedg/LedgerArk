/* ============================================================
 * 批量勾选：三个作用域（流水 / 回收站 / 对账）共用一套。
 * ============================================================ */
import { escapeHtml } from '../core/dom.js';
import { PAGE_IDS, RECON_SEL, TRASH_SEL, TX_SEL } from '../core/store.js';

/* ============================================================
 * 十九、勾选框（全选本页 / 单行勾选）
 * ------------------------------------------------------------
 * 单独一个 change 委托，不与 click 派发混在一起：勾选是「状态」而非「动作」，
 * 只更新内存里的 Set 与相关 UI，不发任何请求。
 * ============================================================ */
document.addEventListener('change', e => {
  const box = e.target;
  if (!(box instanceof HTMLInputElement) || box.type !== 'checkbox') return;

  const scope = box.dataset.selAll || box.dataset.selRow;
  if (!scope) return;
  const sel = selSet(scope);

  if (box.dataset.selAll) {
    sel.clear();
    if (box.checked) (PAGE_IDS[scope] || []).forEach(x => sel.add(x));
  } else if (box.checked) {
    sel.add(box.dataset.id);
  } else {
    sel.delete(box.dataset.id);
  }
  syncSelUi(scope);
});

/* ============================================================
 * 十一、批量勾选（流水页 / 回收站共用）
 * ------------------------------------------------------------
 * 勾选只作用于「当前已渲染的一页」：换页、改筛选条件、任何一次写操作
 * 之后都会清空。这样「已选 N 笔」永远等于页面上看得见的那 N 行，
 * 不会出现「删掉了看不见的行」。
 * ============================================================ */
export const SEL_SETS = { tx: TX_SEL, trash: TRASH_SEL, recon: RECON_SEL };

export const selSet = scope => SEL_SETS[scope] || TX_SEL;

/** 勾选工具条。scope = 'tx' | 'trash'。 */

export function selBarHTML(scope, allLabel) {
  const n = selSet(scope).size;
  const isTx = scope === 'tx';
  return `<div class="selbar" data-selbar="${scope}" style="${n === 0 ? 'display:none' : ''}">
    <label class="chk"><input type="checkbox" data-sel-all="${scope}"> ${escapeHtml(allLabel)}</label>
    <span class="muted small">已选 <strong data-sel-count="${scope}">${n}</strong> 笔</span>
    <div class="row" style="gap:6px;margin-left:auto">
      <button class="btn sm" data-act="${isTx ? 'tx-sel-clear' : 'trash-sel-clear'}" data-needs-sel>取消选择</button>
      ${isTx ? '' : '<button class="btn sm" data-act="trash-restore-sel" data-needs-sel>恢复选中</button>'}
      <button class="btn sm danger" data-act="${isTx ? 'tx-batch-delete' : 'trash-purge-sel'}" data-needs-sel>${isTx ? '删除选中' : '彻底删除选中'}</button>
    </div>
  </div>`;
}

/** 同步勾选相关 UI：计数、按钮可用性、行勾选框、全选框三态。 */

export function syncSelUi(scope) {
  const sel = selSet(scope);
  const ids = PAGE_IDS[scope] || [];
  const bar = document.querySelector(`[data-selbar="${scope}"]`);
  if (!bar) return;

  bar.style.display = sel.size > 0 ? '' : 'none';

  bar.querySelectorAll(`[data-sel-count="${scope}"]`).forEach(el => { el.textContent = sel.size; });
  bar.querySelectorAll('[data-needs-sel]').forEach(b => { b.disabled = sel.size === 0; });

  document.querySelectorAll(`input[data-sel-row="${scope}"]`).forEach(box => {
    box.checked = sel.has(box.dataset.id);
  });

  const all = bar.querySelector(`[data-sel-all="${scope}"]`);
  if (all) {
    const picked = ids.filter(x => sel.has(x)).length;
    all.checked = ids.length > 0 && picked === ids.length;
    // 半选状态让用户一眼看出「本页没选全」
    all.indeterminate = picked > 0 && picked < ids.length;
  }
}
