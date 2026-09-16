/* ============================================================
 * 设置 · 外观
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, num } from '../../core/dom.js';
import { handleError } from '../../core/notify.js';
import { DB, META } from '../../core/store.js';
import { applyWallpaper } from '../../core/theme.js';

export function mountSetAppearance(body) {
  const wp = DB.settings.wallpaper || { id: 'none' };
  const accent = DB.settings.accent || 'indigo';
  const presets = META.wallpaperPresets;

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
        <label>涨跌颜色</label>
        <div class="row" style="gap:8px">
          <button class="btn ${DB.settings.gainColor !== 'red' ? 'primary' : ''}" data-act="set-gain-color" data-v="green">
            <span style="color:var(--inc)">▲</span> 绿涨 <span style="color:var(--exp)">▼</span> 红跌
          </button>
          <button class="btn ${DB.settings.gainColor === 'red' ? 'primary' : ''}" data-act="set-gain-color" data-v="red">
            <span style="color:var(--exp)">▲</span> 红涨 <span style="color:var(--inc)">▼</span> 绿跌
          </button>
        </div>
        <div class="muted small" style="margin-top:6px">投资页的盈亏颜色习惯：绿涨红跌为西方惯例，红涨绿跌为中国/亚洲市场惯例</div>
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
}

/* ------------------------------------------------------------
 * 标签：币种与汇率
 * ------------------------------------------------------------ */
