/* ============================================================
 * 表单控件片段：各类下拉与选项。
 * ============================================================ */
import { $, escapeHtml } from '../core/dom.js';
import {
    DB,
    META,
    curByCode,
    isFundingAcc,
    isLiability,
  } from '../core/store.js';

export const optSecurityKinds = selected => (META.securityKinds || [])
  .map(k => `<option value="${k.v}" ${k.v === selected ? 'selected' : ''}>${k.lbl}</option>`).join('');

export const securityKindLabel = v => ((META.securityKinds || []).find(k => k.v === v) || {}).lbl || v;
/** 任意标的类型（**含现金**）的中文名。选项由后端 `META.instrumentKinds` 下发
 *  （= 现金 + `instrument_kinds` 目录），因此设置页与流水页都不必再维护一张
 *  「kind → 中文名」的平行映射 —— 那种映射加一种标的类型就会漏一处
 *  （期货就是这么被漏掉的）。兜底值取「现金」而不是「货币」：现金是
 *  `currency` 这个保留类型的显示名。 */

export const instrumentKindLabel = v => (
  (META.instrumentKinds || []).find(k => k.v === v) || {}
).lbl || v || '现金';
/** 标的类型 → 徽标配色。**纯外观**：取值必须是 CSS 里真实存在的 badge 修饰类
 *  （accent / info / fx / warn / liab / inc / exp），未知类型退回 `accent` 兜底色，
 *  不会因为后端新增一种标的类型而渲染出一个没有样式的空徽标。
 *  `instrument_kinds` 是用户可增删改的目录，所以这里**只能**是「常见项预设 +
 *  通配兜底」，不能当成类型清单用。 */

export const KIND_BADGE = { currency: 'accent', stock: 'info', fund: 'fx', bond: 'warn', future: 'liab' };

export const kindBadge = v => KIND_BADGE[v] || 'accent';
/** 「标的代码」输入框的候选项（`<datalist>` 的 option 串）：**只给建议，不限制输入**。
 *  代码是手输的 —— 用户可能拿着一只从没录过的票直接记账，
 *  所以这里用 datalist 而不是 select。value 只放代码本身，
 *  名称由 `label` 显示（浏览器把 value 填进输入框，不会把 label 填进去）。 */

export const insCodeOptions = kind => (DB.currencies || [])
  .filter(c => (c.kind || '') === kind)
  .map(c => `<option value="${c.code}" label="${escapeHtml(c.name)}"></option>`)
  .join('');
/** 上面那串 option 的 `<datalist>` 外壳（首次渲染用；
 *  换类型时就地重填 innerHTML 只需 `insCodeOptions`，不必再包一层）。 */

export const insCodeDatalist = (kind, listId) =>
  `<datalist id="${listId}">${insCodeOptions(kind)}</datalist>`;

export function optAccounts(selectedId, opts = {}) {
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  const used = new Set();
  let html = `<option value="">— 选择账户 —</option>`;
  groups.forEach(g => {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived && isFundingAcc(a));
    if (!accs.length) return;
    html += `<optgroup label="${escapeHtml(g.name)}">`;
    accs.forEach(a => {
      if (opts.skipLiab && isLiability(a)) return;
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
      used.add(a.id);
    });
    html += `</optgroup>`;
  });
  const others = DB.accounts.filter(a => !used.has(a.id) && !a.archived && isFundingAcc(a));
  if (others.length) {
    html += `<optgroup label="未分组">`;
    others.forEach(a => {
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
    });
    html += `</optgroup>`;
  }
  return html;
}
/** 买卖表单的账户下拉：**只剩资金账户**了（见 isFundingAcc）。
 *  保留这个具名封装而不是直接调 optAccounts，是为了让「买卖的账户腿 = 资金腿」
 *  这件事在表单代码里有一处可读的落点。 */

export function optFundingAccounts(selectedId) {
  return optAccounts(selectedId);
}

export const optCurrencies = selected => DB.currencies.map(c => `<option value="${c.code}" ${c.code === selected ? 'selected' : ''}>${c.symbol} ${c.code} · ${c.name}</option>`).join('');
/** 只列货币标的（kind=currency 或无 kind 的老数据），用于**资金账户的币种**选择。
 *  「标的（币种/证券）」那个二合一的下拉已随「统一标的」取消：账户只装钱，
 *  标的（股票 / 期货 / 基金 / 理财）一律在「记一笔 · 买入 / 卖出」里选。 */

export const optFiatCurrencies = selected => DB.currencies.filter(c => !c.kind || c.kind === 'currency').map(c => `<option value="${c.code}" ${c.code === selected ? 'selected' : ''}>${c.symbol} ${c.code} · ${c.name}</option>`).join('');

export const optAccountTypes = selected => META.accountTypes.map(t => `<option value="${t.v}" ${t.v === selected ? 'selected' : ''}>${t.lbl}</option>`).join('');
/** 单个分类 <option>：depth 缩进 + 父科目禁选（父只是聚合文件夹，
 *  挂流水上去会破坏「父 = 子树之和」这条上卷恒等式，净资产与统计会错且不报错）。 */

export const catOptHTML = (c, suffix = '', selected = '') => {
  const pad = c.depth ? '　'.repeat(c.depth) : '';
  return `<option value="${c.v}"${c.v === selected ? ' selected' : ''}${c.disabled ? ' disabled' : ''}>${pad}${c.ic} ${escapeHtml(c.lbl)}${suffix}</option>`;
};

export const optCategories = (selected, kind) => (META.categories[kind] || [])
  .map(c => catOptHTML(c, '', selected)).join('');
/** 该 kind 下第一个可选（叶子）分类，用作新建流水的默认值。
 *  写死 'other' 已经不成立 —— 短码分类早已被科目树叶子取代。
 *  优先取**顶层叶子**：否则默认会落到「餐饮 → 工作餐」这种二级子类上，
 *  用户只是随手记一笔，却帮他选了个很具体的分类。 */

export const firstCategory = kind => {
  const rows = (META.categories[kind] || []).filter(c => !c.disabled);
  return (rows.find(c => !c.depth) || rows[0])?.v || '';
};

export const optParties = selected => DB.parties.map(p => `<option value="${p.id}" ${p.id === selected ? 'selected' : ''}>${escapeHtml(p.name)} · ${p.kind}</option>`).join('');

export const optGroups = selected => DB.groups.map(g => `<option value="${g.id}" ${g.id === selected ? 'selected' : ''}>${escapeHtml(g.name)}</option>`).join('');

export const optIntervals = selected => META.installmentIntervals.map(i => `<option value="${i.v}" ${i.v === selected ? 'selected' : ''}>${i.lbl}</option>`).join('');
