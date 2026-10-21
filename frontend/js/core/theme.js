/* ============================================================
 * 主题 / 壁纸应用（纯 DOM 操作）。
 * ============================================================ */
import { num } from '../core/dom.js';
import { DB, META } from '../core/store.js';

/* ============================================================
 * 二十、主题 / 壁纸应用（纯 DOM 操作）
 * ============================================================ */

/** 把存储里的 theme 值（``auto`` / ``light`` / ``dark``）解析成实际生效的明暗。
 *
 *  ``auto`` 跟随系统 ``prefers-color-scheme``；``light`` / ``dark`` 是显式选择。
 *  所有读「当前是不是深色」的地方（applyTheme / applyScrim / 顶栏图标）都走这里，
 *  不各自重复 matchMedia 判定 —— 否则四处各写一份，改口径要改四处。 */
export function resolvedTheme() {
  const t = DB.settings.theme || 'auto';
  if (t !== 'auto') return t;
  return (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light';
}

export function applyTheme() {
  document.documentElement.setAttribute('data-theme', resolvedTheme());
  /* 同步顶栏切换按钮的 data-theme-mode —— 图标显隐靠这个属性（见 style.css）。
     applyTheme 在启动 / 切换 / reload 后都会跑，在这里同步一处全覆盖，
     app.js 的点击处理里就不用各自再调。按钮未登录时不存在，判空跳过。 */
  const btn = document.getElementById('btn-theme');
  if (btn) btn.setAttribute('data-theme-mode', DB.settings.theme || 'auto');
  // 玻璃基色（--glass-rgb）与蒙版强度都随主题变化，切主题后必须重算
  applyWallpaper();
}

/** ``theme === 'auto'`` 时，系统明暗变了要跟着切。
 *
 *  只挂一次：matchMedia 的 change 事件在用户拖系统滑块 / 日落自动切换时触发。
 *  非 auto 模式下用户已显式选了 light / dark，系统怎么变都不该跟着动 ——
 *  监听器内部按 ``resolvedTheme`` 重新计算，只改 data-theme，不写库。 */
let _systemThemeBound = false;
export function bindSystemThemeListener() {
  if (_systemThemeBound) return;
  _systemThemeBound = true;
  const mq = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)');
  if (!mq) return;
  mq.addEventListener('change', () => {
    if ((DB.settings.theme || 'auto') !== 'auto') return;
    document.documentElement.setAttribute('data-theme', resolvedTheme());
    applyWallpaper();
  });
}

export function applyAccent() {
  const id = DB.settings.accent || 'indigo';
  document.documentElement.setAttribute('data-accent', id);
  const m = document.querySelector('meta[name="theme-color"]');
  if (m) {
    const p = META.accentPresets.find(x => x.id === id) || META.accentPresets[0];
    m.setAttribute('content', p.c1);
  }
}

export function applyGainColor() {
  const mode = DB.settings.gainColor || 'green';
  document.documentElement.setAttribute('data-gain-color', mode);
}

/** 收入 / 支出颜色（外观设置）。
 *
 *  ⚠️ 与 `applyGainColor()` **是两件事、两个属性**，不要合并：
 *  涨跌色（`--gain`/`--loss`）只作用于投资页的盈亏，收支色（`--amt-inc`/`--amt-exp`）
 *  作用于收入 / 支出金额。合起来就再也选不出「投资红涨绿跌 + 记账绿收红支」这种组合。
 *
 *  属性值直接落 `green` / `red`（缺省 `green` = 绿收红支，与库里默认一致）；
 *  只有 `red` 那条在 CSS 里有规则，`green` 落到 `:root` 的默认指向。 */
export function applyIncomeExpenseColor() {
  const mode = DB.settings.incomeExpenseColor || 'green';
  document.documentElement.setAttribute('data-income-expense-color', mode);
}

/* 壁纸明暗采样缓存：dataUrl -> 'dark' | 'light'
   pending 用于防止拖动透明度滑块时对同一张图重复采样 */

export const WP_TONE = { key: '', tone: '', pending: '' };

/** 用 canvas 采样自定义壁纸的平均亮度，判定明暗基调；失败返回 null（交给主题兜底）。 */

export function sampleWallpaperTone(dataUrl, cb) {
  const img = new Image();
  img.onload = () => {
    try {
      const S = 32;
      const cv = document.createElement('canvas');
      cv.width = cv.height = S;
      const ctx = cv.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(img, 0, 0, S, S);
      const px = ctx.getImageData(0, 0, S, S).data;
      let sum = 0, n = 0;
      for (let i = 0; i < px.length; i += 4) {
        if (px[i + 3] < 8) continue;              // 跳过全透明像素
        sum += 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
        n++;
      }
      cb(n ? (sum / n / 255 < 0.52 ? 'dark' : 'light') : null);
    } catch (e) {
      cb(null);                                  // 画布被污染等异常，交回主题兜底
    }
  };
  img.onerror = () => cb(null);
  img.src = dataUrl;
}

/**
 * 计算壁纸压色蒙版。
 * 蒙版基色永远跟主题走（把壁纸往主题方向拉），强度取决于壁纸与主题是否同调：
 * 同调时只加很轻的一层保留壁纸质感，冲突时加强以拉回文字对比度。
 */

export function applyScrim(tone) {
  const root = document.documentElement;
  const themeDark = resolvedTheme() === 'dark';
  const mismatch = tone !== (themeDark ? 'dark' : 'light');
  root.style.setProperty('--scrim', themeDark ? '0,0,0' : '255,255,255');
  root.style.setProperty('--scrim-a', mismatch ? '0.34' : '0.12');
}

export function applyWallpaper() {
  const wp = DB.settings.wallpaper || { id: 'none' };
  let css = 'none';
  let size = 'cover';
  const preset = META.wallpaperPresets.find(x => x.id === wp.id);
  if (wp.custom) {
    css = `url(${wp.custom})`;
  } else if (preset && preset.css) {
    css = preset.css;
    size = preset.size || 'cover';
  }
  const isNone = !wp.custom && (!wp.id || wp.id === 'none');
  document.body.setAttribute('data-wallpaper', isNone ? 'none' : (wp.id || 'custom'));

  const root = document.documentElement;
  if (isNone) {
    root.style.setProperty('--bg-image', 'none');
    root.style.setProperty('--bg-size', 'cover');
    // 引用主题变量而非写死颜色，切换明暗模式时自动跟随
    root.style.setProperty('--glass-bg', 'var(--panel)');
    root.style.setProperty('--glass-blur', '0px');
    root.style.setProperty('--scrim-a', '0');
    return;
  }

  const opacity = Math.max(0.4, Math.min(0.95, num(wp.opacity) || 0.78));
  const blur = Math.max(0, Math.min(28, num(wp.blur) || 16));
  // 壁纸与尺寸都通过变量交给 body 的多重背景（蒙版层 + 壁纸层）使用
  root.style.setProperty('--bg-image', css);
  root.style.setProperty('--bg-size', size);
  // 玻璃基色跟主题走（--glass-rgb），不能写死白色：
  // 深色主题下白玻璃 + 近白色文字 = 整页不可读，菜单栏和顶栏首当其冲。
  root.style.setProperty('--glass-bg', `rgba(var(--glass-rgb),${opacity})`);
  root.style.setProperty('--glass-blur', blur + 'px');

  // 壁纸基调：预设自带标注；自定义图用采样结果，未命中缓存先按主题兜底、采完再校正
  let tone;
  if (wp.custom) {
    tone = WP_TONE.key === wp.custom ? WP_TONE.tone : null;
  } else {
    tone = (preset && preset.tone) || 'auto';
  }
  if (!tone || tone === 'auto') tone = resolvedTheme() === 'dark' ? 'dark' : 'light';
  applyScrim(tone);

  if (wp.custom && WP_TONE.key !== wp.custom && WP_TONE.pending !== wp.custom) {
    const current = wp.custom;
    WP_TONE.pending = current;
    sampleWallpaperTone(current, t => {
      if (WP_TONE.pending === current) WP_TONE.pending = '';
      if (!t) return;
      WP_TONE.key = current;
      WP_TONE.tone = t;
      // 采样是异步的：期间用户可能已换图，只在仍是同一张图时重算蒙版
      const now = DB.settings.wallpaper || {};
      if (now.custom === current) applyScrim(t);
    });
  }
}
