/* ============================================================
 * 设置 · 外观
 * ============================================================ */
import { API } from '../../core/api.js';
import { getUser } from '../../core/auth.js';
import { $, num } from '../../core/dom.js';
import { handleError } from '../../core/notify.js';
import { DB, META, LEDGERS, moduleEnabled } from '../../core/store.js';
import { VIEWS, panelIconSvg, viewAllowedForLedgerKind } from '../../core/catalog.js';
import { applyWallpaper } from '../../core/theme.js';

export function mountSetAppearance(body) {
  const wp = DB.settings.wallpaper || { id: 'none' };
  const accent = DB.settings.accent || 'indigo';
  /* 收支颜色方案：只认 `red`（红收绿支）；其余（含老库/未配置的 undefined）都是
     默认的 `green`（绿收红支）。前端不在这里兜一个默认值写回库里 —— 与 gainColor 同口径。 */
  const ieColor = DB.settings.incomeExpenseColor === 'red' ? 'red' : 'green';
  const presets = META.wallpaperPresets;

  /* 左侧菜单可管理项 = 静态主菜单项 + 报表中心动态项。
     底部项（设置）与子页面（hidden）不在此列 —— 前者始终保留以免锁死，
     后者本就不进菜单。已关停模块的入口也不展示（连模块都没有，隐藏入口无意义）。

     ⚠️ **还要按账本类型过滤**（2026-10-24 修的 bug）：财务报表 / 收入分摊只属于
     企业账本，负债管理 / 电子衣柜只属于个人账本。侧栏（registry.visibleViews）
     早就在做这层过滤，但这里漏了 —— 个人账本用户点开「设置 · 外观 → 左侧菜单」，
     会看到一个侧栏里根本没有的「财务报表」开关，勾选也毫无作用，只能让人困惑。
     判据与侧栏**同源**（core/catalog.js::viewAllowedForLedgerKind），别再各写一份。
     kind 取自 LEDGERS（切账本立即可用），与 visibleViews 的口径一致。 */
  const lid = getUser()?.defaultLedgerId || '';
  const kind = ((LEDGERS || []).find(l => l.id === lid) || {}).kind || '';
  const navItems = VIEWS
    .filter(v => !v.hidden && !v.bottom
      && (!v.module || moduleEnabled(v.module))
      && viewAllowedForLedgerKind(v.v, kind))
    .map(v => ({ v: v.v, lbl: v.lbl, svg: v.svg }));
  if (moduleEnabled('reports')) {
    const panels = DB?.settings?.reportsPanels;
    if (panels && panels.length) {
      for (const p of panels) {
        navItems.push({ v: `reports_${p.id}`, lbl: p.name || '分析报表', svg: panelIconSvg(p.icon || 'dashboard') });
      }
    } else {
      navItems.push({ v: 'reports_default', lbl: DB?.settings?.reportsName || '分析报表', svg: panelIconSvg('dashboard') });
    }
  }
  const navHidden = DB.settings.navHidden || [];
  const navGroups = DB.settings.navGroups || [];
  /* 视图 id → 所属分组 id 的查表。 */
  const vidToGroup = new Map();
  for (const g of navGroups) {
    for (const vid of (g.items || [])) vidToGroup.set(vid, g.id);
  }
  /* 按 navOrder 排序菜单项（与侧栏渲染顺序一致）。 */
  const navOrder = DB.settings.navOrder || [];
  const orderedItems = [...navItems].sort((a, b) => {
    const ia = navOrder.indexOf(a.v), ib = navOrder.indexOf(b.v);
    if (ia === -1 && ib === -1) return 0;
    if (ia === -1) return 1;
    if (ib === -1) return -1;
    return ia - ib;
  });
  const hiddenSet = new Set(navHidden);
  const itemRow = (it) => {
    const hidden = hiddenSet.has(it.v);
    return `<div class="nav-mgr-item" data-v="${it.v}" draggable="true">
      <label class="nav-mgr-check" title="显示/隐藏">
        <input type="checkbox" data-act="nav-toggle" data-v="${it.v}" ${hidden ? '' : 'checked'}>
      </label>
      <svg viewBox="0 0 24 24" fill="currentColor" class="nav-mgr-icon">${it.svg}</svg>
      <span class="nav-mgr-label${hidden ? ' is-hidden' : ''}">${it.lbl}</span>
      <span class="nav-mgr-grip" title="拖动排序或移入分组">⠿</span>
    </div>`;
  };

  body.innerHTML = `
    <div class="card" style="max-width:820px">
      <div class="card-h"><h3>外观</h3><span class="muted small">主题色 + 壁纸 + 模式</span></div>

      <div class="field">
        <label>主题色（强调色）</label>
        <div class="accent-grid" id="accent-grid">
          ${META.accentPresets.map(p => `
            <button type="button" data-act="set-accent" data-v="${p.id}" class="${p.id === accent ? 'active' : ''}" title="${p.name}">
              <span class="swatch" style="background:linear-gradient(135deg,${p.c1} 0%,${p.c2} 100%)"></span>
            </button>
          `).join('')}
        </div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>明暗模式</label>
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <button class="btn ${(DB.settings.theme || 'auto') === 'auto' ? 'primary' : ''}" data-act="set-theme" data-v="auto">🌓 自动</button>
          <button class="btn ${DB.settings.theme === 'light' ? 'primary' : ''}" data-act="set-theme" data-v="light">☀ 浅色</button>
          <button class="btn ${DB.settings.theme === 'dark' ? 'primary' : ''}" data-act="set-theme" data-v="dark">🌙 深色</button>
        </div>
        <div class="muted small" style="margin-top:6px">「自动」跟随系统明暗设置，系统切换时自动跟随。</div>
      </div>

      <div class="sep"></div>

      <div class="field">
        <label>收入 / 支出颜色</label>
        <div class="muted small" style="margin-bottom:8px">
          只影响<b>收支金额</b>的染色：流水与回收站的金额、收支合计卡片、记一笔的收支页签、月度柱状图。
          投资页的涨跌盈亏是<b>另一项独立设置</b>（模块管理 → 投资 → 涨跌颜色），在这里怎么选都不会动它。
        </div>
        <!-- 预览直接读 --amt-inc / --amt-exp，与切换后生效的是同一对变量 —— 所见即所改 -->
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <button class="btn ${ieColor === 'red' ? '' : 'primary'}" data-act="set-income-expense-color" data-v="green">
            <span style="color:var(--inc);font-weight:800">+100</span>&nbsp;收入
            <span style="color:var(--muted)">·</span>
            <span style="color:var(--exp);font-weight:800">−100</span>&nbsp;支出
            <span style="margin-left:8px">绿收红支</span>
          </button>
          <button class="btn ${ieColor === 'red' ? 'primary' : ''}" data-act="set-income-expense-color" data-v="red">
            <span style="color:var(--exp);font-weight:800">+100</span>&nbsp;收入
            <span style="color:var(--muted)">·</span>
            <span style="color:var(--inc);font-weight:800">−100</span>&nbsp;支出
            <span style="margin-left:8px">红收绿支</span>
          </button>
        </div>
      </div>

      <div class="sep"></div>

      <div class="field">

        <label>背景壁纸</label>
        <div class="wp-grid" id="wp-grid">
          ${presets.map(p => `
            <button type="button" data-act="set-wallpaper" data-v="${p.id}" class="${p.id === wp.id && !wp.custom ? 'active' : ''}" title="${p.name}">
              <span class="wp-thumb" style="${p.id === 'none' ? 'background:var(--panel-3)' : (p.id === 'dots' || p.id === 'grid') ? `background-color:${p.bg};background-image:${p.css};background-size:${p.size}` : `background:${p.css}`}"></span>
              <span class="wp-name">${p.name}</span>
            </button>
          `).join('')}
          ${wp.custom ? `
            <button type="button" data-act="set-wallpaper" data-v="custom" class="active" title="自定义">
              <span class="wp-thumb" style="background:url(${wp.custom}) center/cover"></span>
              <span class="wp-name">自定义</span>
            </button>
          ` : `
            <label style="cursor:pointer;border-radius:12px;border:2px dashed var(--border-strong);display:grid;place-items:center;aspect-ratio:4/3;color:var(--muted);font-size:11px">
              <input type="file" accept="image/*" data-act="upload-wallpaper" style="display:none">
              + 上传图片
            </label>
          `}
        </div>
        <div class="row" style="margin-top:10px;gap:14px;align-items:center">
          <div class="field" style="flex:1">
            <label>卡片透明度（${num(wp.opacity ?? 0.78).toFixed(2)}）</label>
            <input type="range" min="0.4" max="0.95" step="0.01" id="wp-opacity" value="${wp.opacity ?? 0.78}">
          </div>
          <div class="field" style="flex:1">
            <label>背景模糊（${wp.blur ?? 16}px）</label>
            <input type="range" min="0" max="28" step="1" id="wp-blur" value="${wp.blur ?? 16}">
          </div>
        </div>
        ${wp.custom || wp.id !== 'none' ? `<div class="row" style="margin-top:8px;gap:8px">
          <button class="btn sm" data-act="wp-reset">恢复默认（无壁纸）</button>
          ${wp.custom ? '<button class="btn sm danger" data-act="wp-remove-custom">删除自定义图片</button>' : ''}
        </div>` : ''}
      </div>
    </div>

    <div class="card" style="max-width:820px;margin-top:14px">
      <div class="card-h">
        <h3>左侧菜单</h3>
        <span class="muted small">显隐 · 分组 · 排序</span>
        <button class="btn sm" data-act="nav-group-create" style="margin-left:auto">+ 新建分组</button>
      </div>
      <div class="muted small" style="margin-bottom:10px">
        勾选控制显隐；拖动 ⠿ 调整顺序或移入/移出分组；点分组名可重命名。隐藏后仍可通过地址栏访问，底部「设置」始终保留。
      </div>
      <div id="nav-mgr" class="nav-mgr">
        ${navGroups.map(g => {
          const items = (g.items || []).map(v => orderedItems.find(it => it.v === v)).filter(Boolean);
          return `<div class="nav-mgr-group" data-gid="${g.id}">
            <div class="nav-mgr-group-head">
              <svg viewBox="0 0 24 24" fill="currentColor" class="nav-mgr-group-icon"><path d="M3 6h18v2H3zm0 5h18v2H3zm0 5h18v2H3z"/></svg>
              <input type="text" data-act="nav-group-rename" data-gid="${g.id}" value="${g.name || '分组'}" class="nav-mgr-group-name" maxlength="16">
              <span class="muted small">${items.length} 项</span>
              <button class="btn sm danger" data-act="nav-group-delete" data-gid="${g.id}" title="删除分组">删除</button>
            </div>
            <div class="nav-mgr-group-items" data-gid="${g.id}">
              ${items.map(itemRow).join('')}
              ${items.length === 0 ? '<div class="nav-mgr-empty muted small">拖动菜单项到此处归入分组</div>' : ''}
            </div>
          </div>`;
        }).join('')}
        <div class="nav-mgr-ungrouped">
          ${navGroups.length ? '<div class="nav-mgr-ungrouped-label muted small">未分组</div>' : ''}
          <div class="nav-mgr-ungrouped-items" data-gid="">
            ${orderedItems.filter(it => !vidToGroup.has(it.v)).map(itemRow).join('')}
          </div>
        </div>
      </div>
    </div>
  `;

  const opaInp = $('#wp-opacity');
  if (opaInp) {
    opaInp.addEventListener('input', e => { DB.settings.wallpaper.opacity = num(e.target.value); applyWallpaper(); });
    opaInp.addEventListener('change', async e => {
      try { await API.updateSettings({ wallpaper: { ...DB.settings.wallpaper, opacity: num(e.target.value) } }); }
      catch (err) { handleError(err); }
    });
  }
  const blurInp = $('#wp-blur');
  if (blurInp) {
    blurInp.addEventListener('input', e => { DB.settings.wallpaper.blur = num(e.target.value); applyWallpaper(); });
    blurInp.addEventListener('change', async e => {
      try { await API.updateSettings({ wallpaper: { ...DB.settings.wallpaper, blur: num(e.target.value) } }); }
      catch (err) { handleError(err); }
    });
  }

  /* 菜单显隐切换：勾选 = 显示（从 navHidden 移除），取消勾选 = 隐藏（加入 navHidden）。
     先改本地 DB 再发请求，最后派发事件让 app.js 重画左侧菜单 ——
     不直接 import registry.js 是为了保持 views 不反向依赖 registry（顶层调度器）。 */
  body.querySelectorAll('[data-act="nav-toggle"]').forEach(inp => {
    inp.addEventListener('change', async () => {
      const vid = inp.dataset.v;
      const cur = new Set(DB.settings.navHidden || []);
      if (inp.checked) cur.delete(vid);
      else cur.add(vid);
      const next = [...cur];
      DB.settings.navHidden = next;
      try {
        await API.updateSettings({ navHidden: next });
        window.dispatchEvent(new CustomEvent('ledger:nav-changed'));
      } catch (err) { handleError(err); }
    });
  });

  /* —— 分组管理 ——
     分组数据存在 DB.settings.navGroups，结构 [{id, name, items, collapsed}]。
     所有改动都先改本地 DB 再发请求，最后派发 ledger:nav-changed 让 app.js 重画侧栏。 */

  const saveNavGroups = async (next) => {
    DB.settings.navGroups = next;
    try {
      await API.updateSettings({ navGroups: next });
      window.dispatchEvent(new CustomEvent('ledger:nav-changed'));
    } catch (err) { handleError(err); }
  };

  /* 从 DOM 重建 navGroups + navOrder（拖拽后统一保存）。 */
  const readLayout = () => {
    const mgr = body.querySelector('#nav-mgr');
    if (!mgr) return { groups: [], order: [] };
    const groups = [];
    const order = [];
    mgr.querySelectorAll('.nav-mgr-group').forEach(gEl => {
      const gid = gEl.dataset.gid;
      const name = gEl.querySelector('.nav-mgr-group-name')?.value?.trim() || '分组';
      const items = [...gEl.querySelectorAll('.nav-mgr-group-items > .nav-mgr-item')].map(el => el.dataset.v);
      order.push(...items);
      if (items.length) groups.push({ id: gid, name, items, collapsed: false });
    });
    const ungrouped = mgr.querySelector('.nav-mgr-ungrouped-items');
    if (ungrouped) {
      for (const el of ungrouped.querySelectorAll('.nav-mgr-item')) order.push(el.dataset.v);
    }
    return { groups, order };
  };

  const saveLayout = async () => {
    const { groups, order } = readLayout();
    const groupsChanged = JSON.stringify(DB.settings.navGroups || []) !== JSON.stringify(groups);
    const orderChanged = JSON.stringify(DB.settings.navOrder || []) !== JSON.stringify(order);
    if (!groupsChanged && !orderChanged) return;
    DB.settings.navGroups = groups;
    DB.settings.navOrder = order;
    const patch = {};
    if (groupsChanged) patch.navGroups = groups;
    if (orderChanged) patch.navOrder = order;
    try {
      await API.updateSettings(patch);
      window.dispatchEvent(new CustomEvent('ledger:nav-changed'));
    } catch (err) { handleError(err); }
  };

  /* 新建分组：先更新本地 DB 并立即重画（分组瞬间出现），API 异步保存。 */
  const createBtn = body.querySelector('[data-act="nav-group-create"]');
  if (createBtn) {
    createBtn.addEventListener('click', () => {
      const cur = DB.settings.navGroups || [];
      const gid = 'g_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
      DB.settings.navGroups = [...cur, { id: gid, name: `分组 ${cur.length + 1}`, items: [], collapsed: false }];
      mountSetAppearance(body);
      saveNavGroups(DB.settings.navGroups);
    });
  }

  /* 重命名分组：失焦或按 Enter 时保存，不重画整个面板（只更新侧栏）。 */
  body.querySelectorAll('[data-act="nav-group-rename"]').forEach(inp => {
    const commit = async () => {
      const gid = inp.dataset.gid;
      const name = inp.value.trim() || '分组';
      if (name === inp.defaultValue) return;  // 没改就不发请求
      inp.value = name;
      inp.defaultValue = name;
      const cur = DB.settings.navGroups || [];
      DB.settings.navGroups = cur.map(g => g.id === gid ? { ...g, name } : g);
      try {
        await API.updateSettings({ navGroups: DB.settings.navGroups });
        window.dispatchEvent(new CustomEvent('ledger:nav-changed'));
      } catch (err) { handleError(err); }
    };
    inp.addEventListener('blur', commit);
    inp.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); inp.blur(); } });
  });

  /* 删除分组。 */
  body.querySelectorAll('[data-act="nav-group-delete"]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const gid = btn.dataset.gid;
      const cur = DB.settings.navGroups || [];
      const grp = cur.find(g => g.id === gid);
      if (grp && grp.items?.length && !confirm(`将删除分组「${grp.name}」，其中 ${grp.items.length} 个菜单项回到未分组。确定？`)) return;
      await saveNavGroups(cur.filter(g => g.id !== gid));
      mountSetAppearance(body);
    });
  });

  /* —— 拖拽：菜单项可在未分组与各分组之间拖动 —— */
  {
    const mgr = body.querySelector('#nav-mgr');
    if (mgr) {
      let dragging = null;

      /* 拖放后刷新空分组提示：有菜单项就移除提示，没有就加上。 */
      const refreshEmptyHints = () => {
        mgr.querySelectorAll('.nav-mgr-group-items').forEach(container => {
          const hasItems = container.querySelector('.nav-mgr-item');
          const hint = container.querySelector('.nav-mgr-empty');
          if (hasItems && hint) hint.remove();
          if (!hasItems && !hint) {
            const el = document.createElement('div');
            el.className = 'nav-mgr-empty muted small';
            el.textContent = '拖动菜单项到此处归入分组';
            container.appendChild(el);
          }
        });
      };

      mgr.querySelectorAll('.nav-mgr-item').forEach(item => {
        item.addEventListener('dragstart', e => {
          dragging = item;
          item.classList.add('dragging');
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', item.dataset.v);
        });
        item.addEventListener('dragover', e => {
          e.preventDefault();
          if (!dragging || dragging === item) return;
          const r = item.getBoundingClientRect();
          const after = e.clientY > r.top + r.height / 2;
          item.parentNode.insertBefore(dragging, after ? item.nextSibling : item);
          refreshEmptyHints();
        });
        item.addEventListener('drop', e => e.preventDefault());
        item.addEventListener('dragend', () => {
          item.classList.remove('dragging');
          dragging = null;
          refreshEmptyHints();
          saveLayout();
        });
      });
      /* 分组项容器作为 drop target：拖到空白处追加到末尾。 */
      mgr.querySelectorAll('.nav-mgr-group-items, .nav-mgr-ungrouped-items').forEach(container => {
        container.addEventListener('dragover', e => {
          if (!dragging || e.target !== container) return;
          e.preventDefault();
          if (dragging.parentNode !== container || container.lastChild !== dragging) {
            container.appendChild(dragging);
            refreshEmptyHints();
          }
        });
        container.addEventListener('drop', e => e.preventDefault());
      });
      /* 分组头作为 drop target：拖到头上 = 放进该分组最前面。 */
      mgr.querySelectorAll('.nav-mgr-group-head').forEach(head => {
        head.addEventListener('dragover', e => {
          if (!dragging) return;
          e.preventDefault();
          const items = head.nextElementSibling;
          if (!items || !items.classList.contains('nav-mgr-group-items')) return;
          const first = items.querySelector('.nav-mgr-item');
          if (!first) items.appendChild(dragging);
          else if (dragging !== first) items.insertBefore(dragging, first);
          refreshEmptyHints();
        });
        head.addEventListener('drop', e => e.preventDefault());
      });
    }
  }
}

/* ------------------------------------------------------------
 * 标签：币种与汇率
 * ------------------------------------------------------------ */
