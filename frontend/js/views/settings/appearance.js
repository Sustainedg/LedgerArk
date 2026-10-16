/* ============================================================
 * 设置 · 外观
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, num } from '../../core/dom.js';
import { handleError } from '../../core/notify.js';
import { DB, META, moduleEnabled } from '../../core/store.js';
import { VIEWS, panelIconSvg } from '../../core/catalog.js';
import { applyWallpaper } from '../../core/theme.js';

export function mountSetAppearance(body) {
  const wp = DB.settings.wallpaper || { id: 'none' };
  const accent = DB.settings.accent || 'indigo';
  /* 收支颜色方案：只认 `red`（红收绿支）；其余（含老库/未配置的 undefined）都是
     默认的 `green`（绿收红支）。前端不在这里兜一个默认值写回库里 —— 与 gainColor 同口径。 */
  const ieColor = DB.settings.incomeExpenseColor === 'red' ? 'red' : 'green';
  const presets = META.wallpaperPresets;

  /* 左侧菜单可管理项 = 静态主菜单项 + 分析报表动态项。
     底部项（设置）与子页面（hidden）不在此列 —— 前者始终保留以免锁死，
     后者本就不进菜单。已关停模块的入口也不展示（连模块都没有，隐藏入口无意义）。 */
  const navItems = VIEWS
    .filter(v => !v.hidden && !v.bottom && (!v.module || moduleEnabled(v.module)))
    .map(v => ({ v: v.v, lbl: v.lbl, svg: v.svg }));
  if (moduleEnabled('ai_panel')) {
    const panels = DB?.settings?.aiPanelPanels;
    if (panels && panels.length) {
      for (const p of panels) {
        navItems.push({ v: `ai_panel_${p.id}`, lbl: p.name || '分析报表', svg: panelIconSvg(p.icon || 'layers') });
      }
    } else {
      navItems.push({ v: 'ai_panel_default', lbl: DB?.settings?.aiPanelName || '分析报表', svg: panelIconSvg('layers') });
    }
  }
  const navHidden = DB.settings.navHidden || [];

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
        <div class="row" style="gap:8px">
          <button class="btn ${DB.settings.theme === 'light' ? 'primary' : ''}" data-act="set-theme" data-v="light">☀ 浅色</button>
          <button class="btn ${DB.settings.theme === 'dark' ? 'primary' : ''}" data-act="set-theme" data-v="dark">🌙 深色</button>
        </div>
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
            <span style="color:var(--amt-inc);font-weight:800">+100</span>&nbsp;收入
            <span style="color:var(--muted)">·</span>
            <span style="color:var(--amt-exp);font-weight:800">−100</span>&nbsp;支出
            <span style="margin-left:8px">绿收红支</span>
          </button>
          <button class="btn ${ieColor === 'red' ? 'primary' : ''}" data-act="set-income-expense-color" data-v="red">
            <span style="color:var(--amt-inc);font-weight:800">+100</span>&nbsp;收入
            <span style="color:var(--muted)">·</span>
            <span style="color:var(--amt-exp);font-weight:800">−100</span>&nbsp;支出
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
      <div class="card-h"><h3>左侧菜单</h3><span class="muted small">勾选要显示的入口</span></div>
      <div class="muted small" style="margin-bottom:10px">
        取消勾选即可隐藏对应菜单入口，隐藏后仍可通过地址栏直接访问。底部「设置」始终保留，以免无法回到本页。
      </div>
      <div class="col" style="gap:4px" id="nav-manage-list">
        ${navItems.map(it => `
          <label class="row" style="gap:10px;align-items:center;cursor:pointer;padding:6px 8px;border-radius:8px">
            <input type="checkbox" data-act="nav-toggle" data-v="${it.v}" ${navHidden.includes(it.v) ? '' : 'checked'}>
            <svg viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;color:var(--muted)">${it.svg}</svg>
            <span>${it.lbl}</span>
          </label>
        `).join('')}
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
}

/* ------------------------------------------------------------
 * 标签：币种与汇率
 * ------------------------------------------------------------ */
