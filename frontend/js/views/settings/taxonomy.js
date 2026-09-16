/* ============================================================
 * 设置 · 分类与标签
 * ============================================================ */
import { API } from '../../core/api.js';
import { $$, escapeHtml, num } from '../../core/dom.js';
import { handleError } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { DB, isAccountRow } from '../../core/store.js';
import { accountSubtree } from '../../ui/form-controls.js';

/* 一张「分类树」卡片：收入或支出某一棵，按 depth 缩进成树形，每个节点带
   加子分类 / 编辑 / 删除。根科目本身不渲染（它是这棵树的树干，由卡片标题代表）。 */
function catTreeCard(nature, title, fallbackIcon) {
  const nodes = accountSubtree(nature).filter(n => n.depth >= 1);
  const rows = nodes.length ? nodes.map(n => `
    <div class="cat-node" style="padding-left:${10 + (n.depth - 1) * 18}px">
      <span class="cat-ic">${escapeHtml(n.icon || fallbackIcon)}</span>
      <span class="cat-name">${escapeHtml(n.name)}</span>
      ${n.usageCount ? `<span class="badge muted">${n.usageCount} 笔</span>` : ''}
      <span class="cat-acts">
        <button class="iconbtn" data-act="add-cat-child" data-id="${n.id}" title="加子分类">＋</button>
        <button class="iconbtn" data-act="edit-cat" data-id="${n.id}" title="编辑">✎</button>
        <button class="iconbtn" data-act="del-cat" data-id="${n.id}" title="删除">🗑</button>
      </span>
    </div>`).join('')
    : '<div class="muted small" style="padding:10px 12px">还没有分类，点上方「+ 添加顶层」新建第一个。</div>';
  return `
    <div class="card">
      <div class="card-h"><h3>${title}分类</h3>
        <button class="btn sm" data-act="add-cat" data-nature="${nature}">+ 添加顶层</button></div>
      <div class="cat-tree">${rows}</div>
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

    <div class="card" style="margin-top:14px">
      <div class="card-h"><h3>账户分组管理</h3><button class="btn sm" data-act="add-group">+ 添加分组</button></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>顺序</th><th>颜色</th><th>名称</th><th>账户数</th><th></th></tr></thead>
        <tbody>${DB.groups.slice().sort((a, b) => a.sort - b.sort).map(g => {
    // 「账户数」按整户算：多币种账户在账上是 N 条科目，但用户认它是一个账户
    const cnt = DB.accounts.filter(a => a.groupId === g.id && isAccountRow(a)).length;
    return `<tr>
            <td><input class="input num" type="number" data-grp-sort="${g.id}" value="${g.sort}" style="width:60px"></td>
            <td><input type="color" value="${g.color}" data-grp-color="${g.id}" style="width:34px;height:24px;border:0;background:transparent"></td>
            <td>${escapeHtml(g.name)}</td>
            <td>${cnt}</td>
            <td><button class="iconbtn" data-act="edit-group" data-id="${g.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button> <button class="iconbtn" data-act="del-group" data-id="${g.id}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button></td>
          </tr>`;
  }).join('')}</tbody>
        </table></div>
    </div>

    <div class="grid grid-2" style="margin-top:14px">
      ${catTreeCard('income', '收入', '💰')}
      ${catTreeCard('expense', '支出', '🧾')}
    </div>
  `;

  $$('[data-grp-sort]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateGroup(e.target.dataset.grpSort, { sort: num(e.target.value) || 1 }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
  $$('[data-grp-color]').forEach(inp => {
    inp.addEventListener('change', async e => {
      try { await API.updateGroup(e.target.dataset.grpColor, { color: e.target.value }); await reload(); }
      catch (err) { handleError(err); }
    });
  });
}

/* ------------------------------------------------------------
 * 标签：数据管理
 * ------------------------------------------------------------ */
