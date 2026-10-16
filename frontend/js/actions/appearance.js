/* ============================================================
 * 动作分片 · 外观与模块管理。
 * ============================================================ */
import { API } from '../core/api.js';
import { num } from '../core/dom.js';
import { handleError, toast } from '../core/notify.js';
import { refreshMeta, reload } from '../core/session.js';
import { DB, MODULES } from '../core/store.js';
import { applyAccent, applyGainColor, applyIncomeExpenseColor, applyTheme } from '../core/theme.js';

export function buildAppearanceActions({ act, guard, wallpaperPatch }) {
  return {
    /* ---------- 模块管理（设置页「模块管理」标签） ---------- */
    'module-toggle': async () => {
      const name = act.dataset.module;
      const cur = ((MODULES && MODULES.modules) || []).find(m => m.id === name);
      if (!cur) return handleError(new Error('没有该模块（请刷新页面重试）'));
      const next = !cur.running;
      // 停用只确认一句「入口会消失」。**刻意不说「数据会丢」** ——
      // 关停一个字都不删，把不可逆的吓人话挂在这里，用户就会以为不敢点，
      // 而「随时可逆」恰恰是这个开关的设计重点。
      if (!next && !confirm(
        `停用「${cur.label}」模块？\n\n`
        + '菜单入口与设置入口会立即消失（无需重启），接口也会一起下线。\n'
        + '账本数据不会删除，随时可以回到这里重新启用。')) return;
      return guard(async () => {
        await API.moduleToggle(name, next);
        // meta 决定菜单 / 路由 guard / 设置标签的可见性，必须**先**刷新它再重绘，
        // 否则重绘出来的还是关停前的菜单（这一步漏了就是「点了没反应」）。
        await refreshMeta();
        await reload();
        toast(`${cur.label}已${next ? '启用' : '停用'}${next ? '' : '：入口已下线，数据仍在'}`, 'success');
      });
    },

    /* ---------- 外观 ---------- */
    'set-theme': async () => {
      return guard(async () => {
        const r = await API.updateSettings({ theme: act.dataset.v });
        DB.settings.theme = r.theme;
        applyTheme();
        await reload();
        toast('主题已切换', 'success');
      });
    },
    'set-accent': async () => {
      return guard(async () => {
        const r = await API.updateSettings({ accent: act.dataset.v });
        DB.settings.accent = r.accent;
        applyAccent();
        await reload();
        toast('主题色已更新', 'success');
      });
    },
    'set-gain-color': async () => {
      return guard(async () => {
        const r = await API.updateSettings({ gainColor: act.dataset.v });
        DB.settings.gainColor = r.gainColor;
        applyGainColor();
        await reload();
        toast('涨跌颜色已切换', 'success');
      });
    },
    /* 收入 / 支出颜色（**记账语义**）。与上面 `set-gain-color` 那条刻意分开：
       一个在「外观」里管收支金额，一个在「模块管理 → 投资」里管涨跌盈亏。 */
    'set-income-expense-color': async () => {
      return guard(async () => {
        const r = await API.updateSettings({ incomeExpenseColor: act.dataset.v });
        DB.settings.incomeExpenseColor = r.incomeExpenseColor;
        applyIncomeExpenseColor();
        await reload();
        toast(act.dataset.v === 'red' ? '已切换为红收绿支' : '已切换为绿收红支', 'success');
      });
    },
    'set-wallpaper': async () => {
      if (act.dataset.v === 'custom') return;
      return guard(async () => {
        await API.updateSettings({ wallpaper: wallpaperPatch({ id: act.dataset.v }) });
        await reload();
      });
    },
    'wp-reset': async () => {
      return guard(async () => {
        await API.updateSettings({ wallpaper: wallpaperPatch() });
        await reload();
        toast('已恢复默认背景', 'success');
      });
    },
    'wp-remove-custom': async () => {
      return guard(async () => {
        await API.updateSettings({ wallpaper: wallpaperPatch() });
        await reload();
        toast('已删除自定义壁纸', 'success');
      });
    },
  };
}

/** 供汇总入口复用：壁纸补丁的默认形态（id/custom 清空，保留用户调过的透明度与模糊）。 */
export function makeWallpaperPatch() {
  return extra => ({
    id: 'none', custom: null,
    opacity: num(DB.settings.wallpaper.opacity),
    blur: num(DB.settings.wallpaper.blur),
    ...extra,
  });
}