/* ============================================================
 * 设置页外壳：标签切换与各标签的数据预取。
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, num } from '../../core/dom.js';
import { todayStr } from '../../core/format.js';
import { tabHref } from '../../core/router.js';
import {
    CLOSINGS,
    DB,
    DBINFO,
    JR_FILTER,
    SET_TAB,
    setCLOSINGS,
    setDBINFO,
    setJRPAGE,
    setJRTRIAL,
    setTRASH,
  } from '../../core/store.js';
import { SETTINGS_TABS, render } from '../../registry.js';
import { renderJournal } from '../../views/journal.js';
import { mountSetAppearance } from '../../views/settings/appearance.js';
import { mountSetClosing } from '../../views/settings/closing.js';
import { mountSetCurrency } from '../../views/settings/currency.js';
import { mountSetData } from '../../views/settings/data.js';
import { mountSetDatabase } from '../../views/settings/database.js';
import { mountSetTaxonomy } from '../../views/settings/taxonomy.js';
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
 * 由 render() 在画骨架之前调 :func:`loadSettingsTabData`；本段只负责渲染。
 * ============================================================ */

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

export async function loadSettingsTabData() {
  if (SET_TAB === 'trash') {
    setTRASH(await API.trash({}));
  } else if (SET_TAB === 'journal') {
    setJRPAGE(await API.journalEntries(JR_FILTER));
    setJRTRIAL(await API.trialBalance({}));
  } else if (SET_TAB === 'closing') {
    setCLOSINGS(await API.closings());
  } else if (SET_TAB === 'database') {
    // 每次进标签都重取：用户可能在服务运行期间手改了 config.yaml，
    // 「待生效驱动 / 需要重启」必须反映磁盘现状，不能吃缓存。
    setDBINFO(await API.dbInfo());
  }
}

/** 数据库设定：拿不到就现取一份（「数据管理」标签也要用它的 driver 字段）。 */

export async function ensureDbInfo() {
  if (!DBINFO) DBINFO = await API.dbInfo();
  return DBINFO;
}

export function renderSettings(view) {
  view.innerHTML = `
    <div class="tabs" id="set-tabs">
      ${SETTINGS_TABS.map((x, i) => {
    const prev = SETTINGS_TABS[i - 1];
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
    case 'appearance': return mountSetAppearance(body);
    case 'currency': return mountSetCurrency(body);
    case 'taxonomy': return mountSetTaxonomy(body);
    case 'data': return mountSetData(body);
    case 'database': return mountSetDatabase(body);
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
