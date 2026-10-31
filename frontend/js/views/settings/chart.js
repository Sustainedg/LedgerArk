/* ============================================================
 * 设置 · 科目管理（企业账本专属）
 * ------------------------------------------------------------
 * 科目树管理，按资产负债表 / 利润表的结构布局：
 *
 *   ┌─────────────┐  ┌─────────────┐
 *   │  资产科目    │  │  负债科目    │
 *   │             │  │  权益科目    │
 *   └─────────────┘  └─────────────┘
 *   ┌─────────────┐  ┌─────────────┐
 *   │  成本科目    │  │  损益科目    │
 *   │  (支出)     │  │  (收入)     │
 *   └─────────────┘  └─────────────┘
 *
 * 支持：
 *   · 修改科目名称、编码、图标
 *   · 添加子科目
 *   · 删除科目（无流水的叶子才能删）
 *   · 归档 / 启用（禁用后不出现在凭证录入下拉）
 *   · 折叠 / 展开子树（默认折叠）
 *
 * 本模块同时导出 mountSetChart（设置标签入口），
 * views/chart.js 的 renderChart 委托到这里。
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, escapeHtml } from '../../core/dom.js';
import { openModal, closeModal } from '../../core/modal.js';
import { handleError, toast } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { DB, META } from '../../core/store.js';
import { accountSubtree, catRootId } from '../../ui/form-controls.js';

/* 五要素的展示元数据（标签 / 颜色来自 META.natures，不硬编码第二份）。 */
const natureMeta = v => (META.natures || []).find(n => n.v === v) || { v, lbl: v, clr: '', desc: '' };

/** 某棵树的行模型（含编码 / 父指针 / 子标记 / 折叠所需的 ancestors）。 */
function chartRows(nature) {
  const byId = new Map(DB.accounts.map(a => [a.id, a]));
  const hasChild = new Set();
  DB.accounts.forEach(a => { if (a.parentId) hasChild.add(a.parentId); });
  return accountSubtree(nature).map(n => {
    const a = byId.get(n.id) || {};
    const ancestors = [];
    const seen = new Set([n.id]);
    let p = a.parentId;
    while (p && !seen.has(p)) { seen.add(p); ancestors.push(p); p = (byId.get(p) || {}).parentId; }
    return {
      id: n.id, name: n.name, code: a.code || '', depth: n.depth,
      icon: a.icon || '', usageCount: n.usageCount || 0, archived: a.archived || false,
      isSystem: a.isSystem || false,
      parentId: a.parentId || '', hasChildren: hasChild.has(n.id),
      ancestors,
    };
  });
}

/** 一行科目节点。编码前置且醒目。 */
function chartNodeHTML(n) {
  const canEdit = !n.isSystem && n.depth > 0;
  const canDelete = canEdit && !n.hasChildren && !n.usageCount;
  const codeStr = n.code || '—';
  const sysBadge = n.isSystem ? '<span class="badge muted">系统</span>' : '';
  const archBadge = n.archived ? '<span class="badge" style="background:rgba(215,133,32,.15);color:#d98520">已禁用</span>' : '';
  const usageBadge = n.usageCount ? `<span class="badge muted">${n.usageCount} 笔</span>` : '';
  /* depth=0 是根科目（卡片标题已代表），不需要单独一行渲染；
     depth>=2 的子科目默认折叠。 */
  if (n.depth === 0) return '';
  const indent = (n.depth - 1) * 22;
  const hiddenByDefault = n.depth >= 2 ? ' chart-row-collapsed' : '';
  return `<div class="chart-row${hiddenByDefault}" data-id="${n.id}"
      data-depth="${n.depth}" data-parent="${n.parentId}"
      data-ancestors="${n.ancestors.join(',')}"
      style="padding-left:${indent}px">
    ${n.hasChildren ? `<button type="button" class="iconbtn chart-toggle is-collapsed" data-cat-toggle="${n.id}" title="展开 / 折叠">▸</button>` : '<span class="chart-toggle-space"></span>'}
    <span class="chart-code">${escapeHtml(codeStr)}</span>
    <span class="chart-ic">${escapeHtml(n.icon || '')}</span>
    <span class="chart-name">${escapeHtml(n.name)}</span>
    ${sysBadge}${archBadge}${usageBadge}
    <span class="chart-acts">
      ${canEdit ? `<button class="iconbtn" data-act="edit-sub" data-id="${n.id}" title="编辑">✎</button>` : ''}
      ${canEdit && !n.archived ? `<button class="iconbtn" data-act="add-child" data-id="${n.id}" title="加子科目">＋</button>` : ''}
      ${canEdit ? `<button class="iconbtn" data-act="toggle-archive" data-id="${n.id}" title="${n.archived ? '启用' : '禁用'}">${n.archived ? '🔄' : '🔇'}</button>` : ''}
      ${canDelete ? `<button class="iconbtn" data-act="del-sub" data-id="${n.id}" title="删除">🗑</button>` : ''}
    </span>
  </div>`;
}

/**
 * 一张科目树卡片。
 * @param nature  要素性质（asset / liability / equity / income / expense）
 * @param title   卡片标题（可覆盖默认的 nature 中文）
 */
function chartTreeCard(nature, title) {
  const meta = natureMeta(nature);
  const rows = chartRows(nature);
  const rootId = catRootId(nature);
  const body = rows.length
    ? rows.map(n => chartNodeHTML(n)).join('')
    : '<div class="muted small" style="padding:10px 12px">还没有科目。</div>';
  return `
    <div class="card chart-card" data-nature="${nature}">
      <div class="card-h chart-card-h" style="border-left:3px solid ${meta.clr || 'transparent'};padding-left:10px;cursor:pointer"
           data-cat-toggle-card="${nature}">
        <span class="chart-card-toggle">▾</span>
        <h3>${title || meta.lbl + '科目'}</h3>
        <button class="btn sm" data-act="add-top" data-nature="${nature}" data-root="${escapeHtml(rootId)}" style="margin-left:auto">+ 添加</button>
      </div>
      <div class="chart-tree-body">${body}</div>
    </div>`;
}

/** 渲染整个科目管理页面到指定容器。 */
function renderChartHTML(container) {
  container.innerHTML = `
    <div class="chart-page">
      <div class="chart-header" style="margin-bottom:14px">
        <div class="muted small">管理企业科目的编码、名称、层级与启停。点击卡片标题展开 / 折叠科目树。根科目不可编辑，系统科目不可删除。</div>
      </div>

      <!-- 资产负债表布局：左资产，右负债+权益 -->
      <div class="grid grid-2">
        <div>${chartTreeCard('asset', '资产科目')}</div>
        <div>
          ${chartTreeCard('liability', '负债科目')}
          <div style="margin-top:14px">${chartTreeCard('equity', '权益科目')}</div>
        </div>
      </div>

      <!-- 利润表布局：左成本（支出），右损益（收入） -->
      <div class="grid grid-2" style="margin-top:14px">
        <div>${chartTreeCard('expense', '成本科目')}</div>
        <div>${chartTreeCard('income', '损益科目')}</div>
      </div>
    </div>
    <style>
      .chart-card { margin-bottom:0; }
      .chart-card-h { display:flex; align-items:center; gap:6px; user-select:none; }
      .chart-card-toggle { display:inline-block; width:16px; text-align:center; color:var(--muted); transition:transform .15s; }
      .chart-card-collapsed .chart-card-toggle { transform:rotate(-90deg); }
      .chart-card-collapsed .chart-tree-body { display:none; }

      .chart-row { display:flex; align-items:center; gap:6px; padding:5px 8px; border-radius:6px; }
      .chart-row:hover { background:var(--card-2, rgba(127,127,127,.06)); }
      .chart-row-collapsed { display:none; }
      .chart-toggle { width:20px; height:20px; flex-shrink:0; font-size:11px; color:var(--muted); transition:transform .15s; cursor:pointer; }
      .chart-toggle-space { width:20px; flex-shrink:0; }
      .chart-toggle:not(.is-collapsed) { transform:rotate(90deg); }
      .chart-toggle.is-collapsed { transform:none; }
      .chart-code { font-family:monospace; font-size:13px; font-weight:600; color:var(--accent, #4f6ef7); min-width:55px; text-align:right; flex-shrink:0; }
      .chart-ic { flex-shrink:0; }
      .chart-name { flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-weight:500; }
      .chart-acts { display:flex; gap:2px; flex-shrink:0; }
    </style>`;
  bindChartActions(container);
  bindCollapse(container);
}

/** 折叠 / 展开逻辑：卡片级与节点级。 */
function bindCollapse(scope) {
  /* 卡片级：点卡片标题展开 / 收起整棵树 */
  scope.addEventListener('click', e => {
    const cardH = e.target.closest('[data-cat-toggle-card]');
    if (!cardH) return;
    /* 不要在点「+ 添加」按钮时折叠 */
    if (e.target.closest('[data-act]')) return;
    const nature = cardH.dataset.catToggleCard;
    const card = scope.querySelector(`.chart-card[data-nature="${nature}"]`);
    if (!card) return;
    card.classList.toggle('chart-card-collapsed');
    const toggle = card.querySelector('.chart-card-toggle');
    if (toggle) toggle.textContent = card.classList.contains('chart-card-collapsed') ? '▸' : '▾';
  });

  /* 节点级：点 ▾ 展开 / 折叠直接子节点。
     初始状态：有子节点的行 ▸ 朝右（is-collapsed），子行隐藏。
     点一下 → 展开子行，图标变 ▾ 朝下。 */
  scope.addEventListener('click', e => {
    const btn = e.target.closest('[data-cat-toggle]');
    if (!btn) return;
    e.preventDefault();
    e.stopPropagation();
    const id = btn.dataset.catToggle;
    const folding = !btn.classList.contains('is-collapsed');
    btn.classList.toggle('is-collapsed', folding);
    btn.textContent = folding ? '▸' : '▾';
    toggleChildren(scope, id, folding);
  });
}

/** 切换某节点的所有后代行的显隐。 */
function toggleChildren(scope, parentId, hide) {
  const rows = scope.querySelectorAll(`.chart-row[data-parent="${parentId}"]`);
  rows.forEach(row => {
    if (hide) {
      row.classList.add('chart-row-collapsed');
    } else {
      row.classList.remove('chart-row-collapsed');
      /* 如果子节点自身也是折叠状态（之前被用户收起过），它的后代保持隐藏 */
      const childToggle = row.querySelector('.chart-toggle');
      if (childToggle && childToggle.classList.contains('is-collapsed')) {
        /* 子节点被折叠过 → 只展开它自己，不动它的后代 */
        return;
      }
    }
    /* 递归处理下一级 */
    const childId = row.dataset.id;
    if (childId) toggleChildren(scope, childId, hide);
  });
}

/** 绑定编辑 / 添加 / 删除 / 归档事件。 */
function bindChartActions(scope) {
  scope.addEventListener('click', async e => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.dataset.act;
    const id = btn.dataset.id;

    if (act === 'edit-sub') return openEditModal(id);
    if (act === 'add-child') return openAddModal(id, 'child');
    if (act === 'add-top') return openAddModal(null, 'top', btn.dataset.nature, btn.dataset.root);
    if (act === 'del-sub') return doDelete(id);
    if (act === 'toggle-archive') return doToggleArchive(id);
  });
}

/** 编辑科目弹窗。 */
function openEditModal(id) {
  const a = DB.accounts.find(x => x.id === id);
  if (!a) return toast('科目不存在', 'error');

  openModal({
    title: '编辑科目',
    body: `
      <div class="grid grid-2">
        <div class="field"><label>科目编码</label>
          <input class="input" id="ch-code" value="${escapeHtml(a.code || '')}" placeholder="如 1001"></div>
        <div class="field"><label>科目名称</label>
          <input class="input" id="ch-name" value="${escapeHtml(a.name)}"></div>
        <div class="field"><label>图标</label>
          <input class="input" id="ch-icon" value="${escapeHtml(a.icon || '')}" maxlength="2"></div>
        <div class="field"><label>同级排序</label>
          <input class="input num" type="number" id="ch-sort" value="${a.sort || 0}"></div>
      </div>
      <div class="field"><label>备注</label>
        <input class="input" id="ch-note" value="${escapeHtml(a.note || '')}"></div>`,
    footer: `<button class="btn" data-close>取消</button><button class="btn primary" id="ch-save">保存</button>`,
    onMount(modal) {
      $('#ch-save', modal).addEventListener('click', async () => {
        try {
          await API.updateAccount(id, {
            name: $('#ch-name', modal).value.trim(),
            code: $('#ch-code', modal).value.trim(),
            icon: $('#ch-icon', modal).value.trim(),
            sort: parseInt($('#ch-sort', modal).value) || 0,
            note: $('#ch-note', modal).value,
          });
          closeModal();
          await reload();
          toast('科目已更新', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/** 添加科目弹窗（子科目或顶层）。 */
function openAddModal(parentId, mode, nature, rootId) {
  const parent = parentId ? DB.accounts.find(x => x.id === parentId) : null;
  const pNature = parent ? parent.nature : (nature || 'asset');
  const pName = parent ? parent.name : natureMeta(pNature).lbl;

  openModal({
    title: parent ? `在「${parent.name}」下添加子科目` : `添加${natureMeta(pNature).lbl}科目`,
    body: `
      <div class="muted small" style="margin-bottom:10px">挂点：${escapeHtml(pName)}</div>
      <div class="grid grid-2">
        <div class="field"><label>科目编码</label>
          <input class="input" id="ch-code" placeholder="如 1122"></div>
        <div class="field"><label>科目名称</label>
          <input class="input" id="ch-name" placeholder="如：应收账款" autofocus></div>
        <div class="field"><label>图标</label>
          <input class="input" id="ch-icon" maxlength="2" placeholder="emoji"></div>
        <div class="field"><label>同级排序</label>
          <input class="input num" type="number" id="ch-sort" value="0"></div>
      </div>`,
    footer: `<button class="btn" data-close>取消</button><button class="btn primary" id="ch-save">添加</button>`,
    onMount(modal) {
      $('#ch-save', modal).addEventListener('click', async () => {
        const name = $('#ch-name', modal).value.trim();
        if (!name) return toast('请填写科目名称', 'error');
        try {
          await API.createAccount({
            name,
            code: $('#ch-code', modal).value.trim(),
            icon: $('#ch-icon', modal).value.trim(),
            sort: parseInt($('#ch-sort', modal).value) || 0,
            nature: pNature,
            type: 'none',
            parentId: parentId || rootId || catRootId(pNature) || null,
          });
          closeModal();
          await reload();
          toast('科目已添加', 'success');
        } catch (err) { handleError(err); }
      });
    },
  });
}

/** 删除科目。 */
async function doDelete(id) {
  const a = DB.accounts.find(x => x.id === id);
  if (!a) return;
  if (!confirm(`确定删除科目「${a.name}」？此操作不可撤销。`)) return;
  try {
    await API.deleteAccount(id);
    await reload();
    toast('科目已删除', 'success');
  } catch (err) { handleError(err); }
}

/** 切换归档（启用/禁用）。 */
async function doToggleArchive(id) {
  const a = DB.accounts.find(x => x.id === id);
  if (!a) return;
  try {
    await API.updateAccount(id, { archived: !a.archived });
    await reload();
    toast(a.archived ? '科目已启用' : '科目已禁用', 'success');
  } catch (err) { handleError(err); }
}

/** 设置标签入口。 */
export function mountSetChart(body) {
  renderChartHTML(body);
}
