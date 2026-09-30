/* ============================================================
 * 设置页外壳：标签切换与骨架渲染。
 * ============================================================ */
import { getUser } from '../../core/auth.js';
import { SETTINGS_TABS } from '../../core/catalog.js';
import { $, num } from '../../core/dom.js';
import { todayStr } from '../../core/format.js';
import { syncRoute, tabHref } from '../../core/router.js';
import { CLOSINGS, DB, SET_TAB, moduleEnabled, setSET_TAB } from '../../core/store.js';
import { renderJournal } from '../../views/journal.js';
import { mountSetAppearance } from '../../views/settings/appearance.js';
import { mountSetClosing } from '../../views/settings/closing.js';
import { mountSetCurrency } from '../../views/settings/currency.js';
import { mountSetModules } from '../../views/settings/modules.js';
import { mountSetProfile } from '../../views/settings/profile.js';
import { mountSetStorage } from '../../views/settings/storage.js';
import { mountSetTaxonomy } from '../../views/settings/taxonomy.js';
import { mountSetUsers } from '../../views/settings/users.js';
import { renderTrash } from '../../views/trash.js';

/* ============================================================
 * 十六、视图：设置（多标签）
 * ------------------------------------------------------------
 * 设置从「一页长滚动」改成标签页：每块互不相干的功能各占一个标签，
 * 免得为了改一条汇率把整页从头滚到底。
 *
 * 「回收站」「凭证」原本是左侧一级菜单，一并并入这里 —— 它们都是
 * 「偶尔进去处理一下」的账务工具，常驻菜单只会稀释天天要点的入口。
 *
 * 取数：只有需要额外数据的标签（结账 / 回收站 / 凭证）才发请求，
 * 由 requestRender() 在画骨架之前调 :func:`loadSettingsTabData`；本段只负责渲染。
 * ============================================================ */

/**
 * 当前**可见**的设置标签。
 *
 * 这里的 `module` 过滤是为**将来的模块设置标签**留的闸：一旦某个模块把设置做成
 * `SETTINGS_TABS` 里的独立标签，关停它就必须让那个标签一起消失（否则用户还能进去
 * 改一堆配置，改完回头发现模块页根本不存在，会以为配置没保存上）。
 *
 * ⚠️ 但当前 `SETTINGS_TABS` 里**没有任何一项带 `module`** —— 4 个可关停模块
 * （investment / installment / depreciation / ai_panel）的设置都已收进「模块管理」弹窗，
 * 那道闸的实际落点是 `views/settings/modules.js::moduleHTML` 的齿轮渲染条件
 * （`m.running && MODULE_SETTINGS[m.id]`）。所以下面这个分支现在是**无数据可命中**的
 * 保留分支：别拿它去数「有几道闸」，也别删 —— 将来加模块标签时要靠它。
 */
export const visibleTabs = () => SETTINGS_TABS.filter(x => {
  if (x.module && !moduleEnabled(x.module)) return false;
  if (x.adminOnly && !(getUser()?.isAdmin)) return false;
  return true;
});

/** 标签上的计数徽标。0 / 空值不显示 —— 常驻红点会变成噪音。 */
export function settingsTabBadge(t) {
  if (t === 'trash') return num((DB.counts || {}).trashed);
  if (t === 'closing') {
    // 只催「已经过完、且有账没结」的月份；当月还在记，不该提示
    const c = CLOSINGS;
    const today = (c && c.today) || todayStr();
    return ((c && c.items) || []).filter(i => !i.closed && i.periodEnd < today).length;
  }
  return 0;
}

/** 设置页各标签的取数入口（缺数据的标签才会真发请求）。 */

export function renderSettings(view) {
  // 当前标签可能已经不可见：它所属的模块刚被关停（#/settings/investment），
  // 或者地址栏被手打成不存在的标签。落回第一个可见标签并把地址栏改回来 ——
  // 不处理的话，用户会停在一个「没有对应标签页」的设置面板上，
  // 改完回头发现菜单里根本没有那个模块。这是「四道闸」里第 ④ 道的运行时兜底。
  if (!visibleTabs().some(x => x.t === SET_TAB)) {
    setSET_TAB((visibleTabs()[0] || {}).t || 'appearance');
    syncRoute(true);   // replaceState：不占历史，也不重绘（避免递归）
  }
  view.innerHTML = `
    <div class="tabs" id="set-tabs">
      ${visibleTabs().map((x, i, all) => {
    const prev = all[i - 1];
    const sep = prev && prev.grp !== x.grp ? '<span class="tabs-sep"></span>' : '';
    const badge = settingsTabBadge(x.t);
    // 标签页也是真链接：每个设置标签一个子链接（#/settings/xxx）
    return `${sep}<a href="${tabHref(x.t)}" data-set-tab="${x.t}" class="${x.t === SET_TAB ? 'active' : ''}">${x.lbl}${badge ? `<span class="badge">${badge}</span>` : ''}</a>`;
  }).join('')}
    </div>
    <div id="set-body"></div>`;
  mountSettingsTab();
}

/** 把当前标签的内容画进 #set-body。 */

export function mountSettingsTab() {
  const body = $('#set-body');
  if (!body) return;
  switch (SET_TAB) {
    case 'profile': return mountSetProfile(body);
    case 'users': return mountSetUsers(body);
    case 'appearance': return mountSetAppearance(body);
    case 'currency': return mountSetCurrency(body);
    case 'taxonomy': return mountSetTaxonomy(body);
    case 'storage': return mountSetStorage(body);
    case 'modules': return mountSetModules(body);
    case 'closing': return mountSetClosing(body);
    // 回收站 / 凭证沿用原来的渲染函数，只是容器从整页换成标签面板
    case 'trash': return renderTrash(body);
    case 'journal': return renderJournal(body);
    default: body.innerHTML = '<div class="empty">未实现的设置项</div>';
  }
}

/* ------------------------------------------------------------
 * 标签：外观
 * ------------------------------------------------------------ */
