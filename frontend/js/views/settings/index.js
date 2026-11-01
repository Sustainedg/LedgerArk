/* ============================================================
 * 设置页外壳：标签切换与骨架渲染。
 * ============================================================ */
import { getUser } from '../../core/auth.js';
import { SETTINGS_TABS } from '../../core/catalog.js';
import { $ } from '../../core/dom.js';

import { syncRoute, tabHref } from '../../core/router.js';
import { SET_TAB, LEDGERS, moduleEnabled, setSET_TAB } from '../../core/store.js';
import { mountSetAppearance } from '../../views/settings/appearance.js';

import { mountSetCurrency } from '../../views/settings/currency.js';
import { mountSetLedgers } from '../../views/settings/ledgers.js';
import { mountSetModules } from '../../views/settings/modules.js';
import { mountSetProfile } from '../../views/settings/profile.js';
import { mountSetStorage } from '../../views/settings/storage.js';
import { mountSetTaxonomy } from '../../views/settings/taxonomy.js';
import { mountSetChart } from '../../views/settings/chart.js';

/* ============================================================
 * 十六、视图：设置（多标签）
 * ------------------------------------------------------------
 * 设置从「一页长滚动」改成标签页：每块互不相干的功能各占一个标签，
 * 免得为了改一个基准币种把整页从头滚到尾。
 *
 * 「回收站」「凭证明细」「试算平衡表」原本是设置页的标签，2026-10-17 按用户要求
 * 提升为左侧一级菜单（见 `catalog.js` 的 `VIEWS`），不再在这里渲染。
 * 回收站不进菜单，只通过凭证明细页内的图标进入。
 *
 * 取数：只有需要额外数据的标签（系统设置 / 模块管理）才发请求，
 * 由 requestRender() 在画骨架之前调 :func:`loadSettingsTabData`；本段只负责渲染。
 * ============================================================ */

/**
 * 当前**可见**的设置标签。
 *
 * 标签可带两个账本类型标记：
 *   · `personalOnly` —— 仅个人账本显示（如「分类与标签」）
 *   · `enterpriseOnly` —— 仅企业/团队账本显示（如「科目管理」）
 * 判据来自账本列表（LEDGERS）的 kind 字段，与 `viewAllowedForLedgerKind` 同一思路。
 */
export const visibleTabs = () => {
  const lid = getUser()?.defaultLedgerId || '';
  const ledger = (LEDGERS || []).find(l => l.id === lid);
  const kind = ledger?.kind || 'personal';
  return SETTINGS_TABS.filter(x => {
    if (x.module && !moduleEnabled(x.module)) return false;
    if (x.adminOnly && !(getUser()?.isAdmin)) return false;
    if (x.personalOnly && kind !== 'personal') return false;
    if (x.enterpriseOnly && kind !== 'enterprise' && kind !== 'team') return false;
    return true;
  });
};

/** 标签上的计数徽标。0 / 空值不显示 —— 常驻红点会变成噪音。
 *  回收站徽标已随回收站视图一起搬到 `registry.js::navBadge`。 */
export function settingsTabBadge(t) {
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
    /* 「用户」= 我的资料 + 用户管理（后者仅管理员可见，由 profile.js 里的
       mountUsersSection 自己判），老标签 `users` 已被 TAB_ALIASES 归一到这里。 */
    case 'profile': return mountSetProfile(body);
    case 'ledgers': return mountSetLedgers(body);
    case 'appearance': return mountSetAppearance(body);
    case 'currency': return mountSetCurrency(body);
    case 'taxonomy': return mountSetTaxonomy(body);
    case 'chart': return mountSetChart(body);
    case 'storage': return mountSetStorage(body);
    case 'modules': return mountSetModules(body);
    default: body.innerHTML = '<div class="empty">未实现的设置项</div>';
  }
}

/* ------------------------------------------------------------
 * 标签：外观
 * ------------------------------------------------------------ */
