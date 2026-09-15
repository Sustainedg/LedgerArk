/* ============================================================
 * 视图：回收站（软删除的流水，可恢复 / 彻底删除）。
 * ============================================================ */
import { $ } from '../core/dom.js';
import { PAGE_IDS, TRASH, TRASH_SEL } from '../core/store.js';
import { selBarHTML, syncSelUi } from '../ui/selection.js';
import { trashRow } from '../ui/tx-common.js';

/* ============================================================
 * 十二、视图：回收站
 * ============================================================ */
export function renderTrash(view) {
  TRASH_SEL.clear();
  const t = TRASH || { items: [], total: 0, byType: {} };
  const bt = t.byType || {};

  view.innerHTML = `
    <div class="between" style="margin-bottom:14px">
      <div class="muted small">删除的流水先进入回收站：不再计入余额、统计与复式分录，可随时恢复；彻底删除后无法找回。</div>
      <button class="btn danger" data-act="trash-clear" ${t.total ? '' : 'disabled'}>清空回收站</button>
    </div>

    <div class="grid grid-3" style="margin-bottom:10px">
      <div class="kpi"><div class="label">回收站</div><div class="v">${t.total}</div><div class="sub">笔已删除流水</div></div>
      <div class="kpi exp"><div class="label">其中支出</div><div class="v">${bt.expense || 0}</div><div class="sub">笔</div></div>
      <div class="kpi inc"><div class="label">其中收入</div><div class="v">${bt.income || 0}</div><div class="sub">笔</div></div>
    </div>

    <div id="trash-list" class="card" style="padding:0"></div>
  `;
  paintTrashList();
}

export function paintTrashList() {
  const list = $('#trash-list');
  if (!list || !TRASH) return;
  PAGE_IDS.trash = TRASH.items.map(t => t.id);

  if (!TRASH.items.length) {
    PAGE_IDS.trash = [];
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">回收站是空的</div>';
    return;
  }

  let h = selBarHTML('trash', `全选（${PAGE_IDS.trash.length}）`);
  h += '<div class="list-card">' + TRASH.items.map(t => trashRow(t)).join('') + '</div>';
  if (TRASH.total > TRASH.items.length) {
    h += `<div class="between" style="padding:10px;border-top:1px solid var(--border)">
      <span class="muted small">仅显示最近 ${TRASH.items.length} / ${TRASH.total} 笔，可先彻底删除已显示的再继续</span>
    </div>`;
  }
  list.innerHTML = h;
  syncSelUi('trash');
}
