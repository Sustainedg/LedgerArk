/* ============================================================
 * 设置 · 分类与标签
 * ------------------------------------------------------------
 * 三块内容：标签管理 / 交易对象管理 / 收入·支出分类树。
 *
 * 分类树（2026-10-14）支持**折叠**与**拖动改父**：
 *   · 折叠 —— 点节点左侧的箭头收起它整棵子树。纯 DOM 显隐，不重新取数。
 *   · 拖动 —— 把分类名拖到另一个分类上 ⇒ 成为它的子分类；拖到卡片标题上
 *     ⇒ 回到顶层。判据（谁能当落点、哪些移动非法）在 `acceptable()` 里一处写完，
 *     真正落库只发一个 `PATCH /api/accounts/{id}`（`parentId`），环检测与
 *     「有流水的科目不能挂子」由后端 `_guard_move` / `_guard_no_postings` 兜底。
 *
 * ⚠️ 账户分组管理原来也在这里，2026-10-14 移出：分组天然属于**账户页**
 * （那边本来就能就地改名、拖动换组），设置页再放一份只是让人在两处之间来回找。
 * 新建 / 编辑 / 删除分组的入口现在挂在账户页的分组行与工具栏上
 * （见 `views/accounts.js`），动作本身仍在 `actions/taxonomy.js`。
 * ============================================================ */
import { API } from '../../core/api.js';
import { escapeHtml } from '../../core/dom.js';
import { handleError, toast } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { DB } from '../../core/store.js';
import { accountSubtree, catRootId } from '../../ui/form-controls.js';

/* ------------------------------------------------------------
 * 分类树：行模型
 * ------------------------------------------------------------ */

/**
 * 某一棵树的**行**（含父指针 / 祖先链 / 有没有子节点）。
 *
 * `accountSubtree()` 只给扁平顺序与 depth，折叠与拖动还需要知道「谁是谁的祖先」——
 * 从 `DB.accounts` 的 `parentId` 反查出来，仍然只走这一条链，不另算一套层级。
 * 祖先链带环保护：历史脏数据里成环时不能把页面卡死。
 */
function catRows(nature) {
  const byId = new Map(DB.accounts.map(a => [a.id, a]));
  const hasChild = new Set();
  DB.accounts.forEach(a => { if (a.parentId) hasChild.add(a.parentId); });
  return accountSubtree(nature).filter(n => n.depth >= 1).map(n => {
    const a = byId.get(n.id) || {};
    const ancestors = [];
    const seen = new Set([n.id]);
    let p = a.parentId;
    while (p && !seen.has(p)) { seen.add(p); ancestors.push(p); p = (byId.get(p) || {}).parentId; }
    return {
      id: n.id, name: n.name, depth: n.depth,
      icon: a.icon || '', usageCount: n.usageCount || 0,
      parentId: a.parentId || '', ancestors, hasChildren: hasChild.has(n.id),
    };
  });
}

function catNodeHTML(n, fallbackIcon) {
  /* 「已有流水的科目不能再挂子科目」——与后端 `_guard_no_postings` 同一判据。
     这类节点**仍然可以拖动**（换父指针是允许的），只是不能当落点：
     拖上去会被后端 400，界面上先不给落点更省事。 */
  const canAccept = !n.usageCount;
  const toggle = n.hasChildren
    ? `<button type="button" class="iconbtn cat-toggle" data-cat-toggle="${n.id}" title="折叠 / 展开">▾</button>`
    : '<span class="cat-toggle-space"></span>';
  return `<div class="cat-node" data-cat-id="${n.id}" data-cat-parent="${n.parentId}"
      data-cat-ancestors="${n.ancestors.join(',')}"
      ${canAccept ? `data-cat-drop="${n.id}"` : ''}
      style="padding-left:${10 + (n.depth - 1) * 18}px">
    ${toggle}
    <span class="cat-ic">${escapeHtml(n.icon || fallbackIcon)}</span>
    <span class="cat-name" draggable="true" title="按住拖到别的分类上 = 成为它的子分类">${escapeHtml(n.name)}</span>
    ${n.usageCount ? `<span class="badge muted">${n.usageCount} 笔</span>` : ''}
    <span class="cat-acts">
      <button class="iconbtn" data-act="add-cat-child" data-id="${n.id}" title="加子分类">＋</button>
      <button class="iconbtn" data-act="edit-cat" data-id="${n.id}" title="编辑">✎</button>
      <button class="iconbtn" data-act="del-cat" data-id="${n.id}" title="删除">🗑</button>
    </span>
  </div>`;
}

/** 一张「分类树」卡片：收入或支出某一棵。根科目本身不渲染（由卡片标题代表）。 */
function catTreeCard(nature, title, fallbackIcon) {
  const rows = catRows(nature);
  const body = rows.length
    ? rows.map(n => catNodeHTML(n, fallbackIcon)).join('')
    : '<div class="muted small" style="padding:10px 12px">还没有分类，点上方「+ 添加顶层」新建第一个。</div>';
  return `
    <div class="card">
      <div class="card-h" data-cat-drop-root="${escapeHtml(catRootId(nature))}"
           title="把分类拖到这一行 = 移到顶层">
        <h3>${title}分类</h3>
        <button class="btn sm" data-act="add-cat" data-nature="${nature}">+ 添加顶层</button>
      </div>
      <div class="cat-tree" data-cat-tree="${nature}">${body}</div>
    </div>`;
}

export function mountSetTaxonomy(body) {
  body.innerHTML = `
    <div class="grid grid-2">
      <div class="card">
        <div class="card-h"><h3>标签管理</h3><button class="btn sm" data-act="add-tag">+ 添加标签</button></div>
        <div class="muted small" style="margin-bottom:8px">标签用于对交易进行多维度标记，方便统计与筛选。</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>颜色</th><th>名称</th><th>使用次数</th><th></th></tr></thead>
          <tbody>${DB.tags.map(t => {
    const cnt = DB.transactions.filter(tx => (tx.tagIds || []).includes(t.id)).length;
    return `<tr><td><span style="display:inline-block;width:18px;height:18px;border-radius:5px;background:${t.color}"></span></td><td>${escapeHtml(t.name)}</td><td>${cnt}</td><td><button class="iconbtn" data-act="edit-tag" data-id="${t.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-tag" data-id="${t.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td></tr>`;
  }).join('')}</tbody>
        </table></div>
      </div>

      <div class="card">
        <div class="card-h"><h3>交易对象管理</h3><button class="btn sm" data-act="add-party">+ 添加交易对象</button></div>
        <div class="muted small" style="margin-bottom:8px">交易对象即每笔交易的对手方：商户、个人、公司等。</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>名称</th><th>类型</th><th>使用次数</th><th></th></tr></thead>
          <tbody>${DB.parties.map(p => {
    const cnt = DB.transactions.filter(tx => tx.partyId === p.id).length;
    return `<tr><td>${escapeHtml(p.name)}</td><td><span class="badge">${escapeHtml(p.kind)}</span></td><td>${cnt}</td><td><button class="iconbtn" data-act="edit-party" data-id="${p.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-party" data-id="${p.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td></tr>`;
  }).join('')}</tbody>
        </table></div>
      </div>
    </div>

    <div class="grid grid-2" style="margin-top:14px">
      ${catTreeCard('income', '收入', '💰')}
      ${catTreeCard('expense', '支出', '🧾')}
    </div>
  `;

  bindCatCollapse(body);
  bindCatDrag(body);
}

/* ------------------------------------------------------------
 * 分类树：折叠 / 展开
 * ------------------------------------------------------------ */

/**
 * 折叠与展开是**纯 DOM 显隐**：把「祖先里有已收起节点」的行藏起来。
 * 不重新取数、不整块重绘，所以点一下是瞬时的。
 *
 * 「哪些节点被收起」的真相源就是按钮自己的 `is-collapsed` class ——
 * 不额外维护一份 Set，省得两个状态各自漂。
 */
function bindCatCollapse(scope) {
  scope.addEventListener('click', e => {
    const btn = e.target.closest('[data-cat-toggle]');
    if (!btn) return;
    /* 这一下点击**不能**再冒泡成别的行为：卡片标题上没有可点的东西，
       但保持这条习惯 —— 卡片区将来加交互时不会因为漏了它而误触发。 */
    e.preventDefault();
    e.stopPropagation();
    const folding = !btn.classList.contains('is-collapsed');
    btn.classList.toggle('is-collapsed', folding);
    btn.textContent = folding ? '▸' : '▾';
    applyCatCollapse(scope);
  });
}

/** 按「哪些节点被收起」重算每一行的显隐。 */
function applyCatCollapse(scope) {
  const folded = new Set(Array.from(scope.querySelectorAll('[data-cat-toggle].is-collapsed'))
    .map(b => b.dataset.catToggle));
  scope.querySelectorAll('[data-cat-id]').forEach(row => {
    const anc = (row.dataset.catAncestors || '').split(',').filter(Boolean);
    row.classList.toggle('is-hidden', anc.some(x => folded.has(x)));
  });
}

/* ------------------------------------------------------------
 * 分类树：拖动改父
 * ------------------------------------------------------------ */

/** 正在被拖动的分类 id。拖放期间只有一个，模块级变量比到处传参省事。 */
let draggingCat = null;

/**
 * 拖动**不改 DOM 顺序** —— 改的是父指针，形态上没法预览（子分类会跑到另一棵
 * 子树下面去），所以松手后一律重新取数重绘，不像账户页那样能在拖动过程中
 * 实时插入。落点用高亮表示。
 */
function bindCatDrag(scope) {
  let marked = null;
  const rowOf = id => scope.querySelector(`[data-cat-id="${id}"]`);
  const clearMark = () => { if (marked) marked.classList.remove('is-drop'); marked = null; };
  const mark = el => { if (marked === el) return; clearMark(); marked = el; el.classList.add('is-drop'); };

  scope.querySelectorAll('.cat-name[draggable]').forEach(el => {
    el.addEventListener('dragstart', e => {
      const row = el.closest('[data-cat-id]');
      if (!row) return;
      draggingCat = row.dataset.catId;
      el.classList.add('is-dragging');
      e.dataTransfer.effectAllowed = 'move';
      // Firefox 必须 setData，否则根本进不了拖动状态（Chrome 不设也行）
      e.dataTransfer.setData('text/plain', draggingCat);
    });
    el.addEventListener('dragend', () => {
      el.classList.remove('is-dragging');
      clearMark();
      draggingCat = null;
    });
  });

  /** 这个落点能不能收下当前被拖的分类。 */
  function acceptable(el) {
    const row = rowOf(draggingCat);
    if (!row) return false;
    const isRoot = el.dataset.catDropRoot !== undefined;
    if (isRoot) return row.dataset.catParent !== '';          // 已在顶层 ⇒ 挪了等于没挪
    const targetId = el.dataset.catDrop;
    if (!targetId || targetId === draggingCat) return false;
    const anc = (row.dataset.catAncestors || '').split(',').filter(Boolean);
    if (anc.includes(targetId)) return false;                 // 拖进自己的子孙 ⇒ 成环
    const trow = rowOf(targetId);
    return !trow || trow.dataset.catParent !== draggingCat;   // 已经是它的子 ⇒ 无变化
  }

  scope.querySelectorAll('[data-cat-drop], [data-cat-drop-root]').forEach(el => {
    el.addEventListener('dragover', e => {
      if (!draggingCat || !acceptable(el)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      mark(el);
    });
    /* 只有真的离开这个落点才撤销高亮：在它**内部**的子元素之间移动也会触发
       dragleave，不管这一手就会看到高亮一闪一闪的。 */
    el.addEventListener('dragleave', e => {
      if (!el.contains(e.relatedTarget)) clearMark();
    });
    el.addEventListener('drop', async e => {
      if (!draggingCat || !acceptable(el)) return;
      e.preventDefault();
      e.stopPropagation();
      const id = draggingCat;
      const targetId = el.dataset.catDropRoot !== undefined
        ? el.dataset.catDropRoot : el.dataset.catDrop;
      clearMark();
      try {
        await API.updateAccount(id, { parentId: targetId || null });
        await reload();
        toast('分类已移动', 'success');
      } catch (err) { handleError(err); }
    });
  });
}
