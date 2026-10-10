/* ============================================================
 * 表单控件片段：各类下拉与选项。
 * ============================================================ */
import { escapeHtml } from '../core/dom.js';
import {
    DB,
    META,
    curByCode,
    isFundingAcc,
    isTransferAcc,
    isLiability,
    isContraAcc,
    NON_FUNDING_ASSET_TYPES,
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
  const test = opts.forTransfer ? isTransferAcc : isFundingAcc;
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  const used = new Set();
  let html = `<option value="">— 选择账户 —</option>`;
  groups.forEach(g => {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived && test(a));
    if (!accs.length) return;
    html += `<optgroup label="${escapeHtml(g.name)}">`;
    accs.forEach(a => {
      if (opts.skipLiab && isLiability(a)) return;
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
      used.add(a.id);
    });
    html += `</optgroup>`;
  });
  const others = DB.accounts.filter(a => !used.has(a.id) && !a.archived && test(a));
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

export const optFiatCurrencies = selected => DB.currencies.filter(c => !c.kind || c.kind === 'currency').map(c => `<option value="${c.code}" ${c.code === selected ? 'selected' : ''}>${c.name}</option>`).join('');

export const optAccountTypes = selected => META.accountTypes.map(t => `<option value="${t.v}" ${t.v === selected ? 'selected' : ''}>${t.lbl}</option>`).join('');
/** **科目性质** —— 「新增科目」弹窗的第一问。数据源是后端 ``META.natures``
 *  （五大会计要素），前端不自己维护第二份中文名。
 *  🚨 别把它和下面那个 ``optAccountTypes`` 搞混：那是**第三层**的业务子类型
 *  （储蓄卡 / 信用卡 …），只对资产 / 负债叶子有意义；``nature`` 才是决定
 *  这科目属于哪棵树、净资产怎么算的那一层。 */

export const natureLabel = v => ((META.natures || []).find(n => n.v === v) || {}).lbl || v || '—';

export const optAccountTypesFor = (nature, selected) => META.accountTypes
  .filter(t => (nature === 'liability') === !!t.liab)
  .map(t => `<option value="${t.v}" ${t.v === selected ? 'selected' : ''}>${t.lbl}</option>`).join('');
/** 按科目性质过滤后的业务子类型。**负债树只给负债类**（信用卡 / 贷款），
 *  资产树只给资产类 —— 「资产 + 信用卡」这种自相矛盾的组合从源头就选不出来，
 *  不需要等后端去纠正。 */

export function descendantIds(id) {
  const kids = DB.accounts.filter(a => a.parentId === id).map(a => a.id);
  const out = [];
  kids.forEach(k => { out.push(k); out.push(...descendantIds(k)); });
  return out;
}
/** 某科目的全部后代（自身不包括）。把自己或后代选成父科目 = 成环，
 *  后端 `_guard_move` 会拦，但拦得住错误拦不住困惑 —— 不如选项里就不给。 */

export function accountSubtree(nature) {
  const pool = DB.accounts.filter(a => a.nature === nature && !a.isSystem);
  const kids = new Map();
  pool.forEach(a => {
    const key = pool.some(p => p.id === a.parentId) ? a.parentId : '';
    if (!kids.has(key)) kids.set(key, []);
    kids.get(key).push(a);
  });
  kids.forEach(list => list.sort((x, y) => (x.sort - y.sort)
    || String(x.name).localeCompare(String(y.name))));
  const rows = [];
  const walk = (pid, depth, seen) => (kids.get(pid) || []).forEach(a => {
    if (seen.has(a.id)) return;                 // 环：出现过就不再往下走
    seen.add(a.id);
    rows.push({ id: a.id, name: a.name, depth, usageCount: a.usageCount || 0, archived: a.archived });
    walk(a.id, depth + 1, seen);
  });
  walk('', 0, new Set());
  return rows;
}
/** 某一棵树的**深度优先扁平行**（含 depth / usageCount），供树形下拉渲染。
 *  父指针指向本树之外（历史脏数据）的节点一律上提为根，避免它们悄悄从树上消失。 */

export function optNatureTree(nature, selectedId, opts = {}) {
  const skip = opts.skipIds || [];
  const keep = opts.keepIds || [];
  return accountSubtree(nature)
    .filter(a => !skip.includes(a.id) && (!a.archived || keep.includes(a.id)))
    .map(a => {
      const pad = a.depth ? '　'.repeat(a.depth) + '└ ' : '';
      const used = a.usageCount ? ' · 已有流水，不能再挂子' : '';
      return `<option value="${a.id}"${a.id === selectedId ? ' selected' : ''}${a.usageCount ? ' disabled' : ''}>${pad}${escapeHtml(a.name)}${used}</option>`;
    }).join('');
}
/** **某一棵树**的父科目下拉（三层动线里的第二层：先在第一层选了「性质 / 哪棵树」，
 *  再在这里选挂到这棵树的哪一节下）。顶层那一项就是该性质的根科目本身。
 *  🚨 有流水的科目置灰：往它下面挂子科目会让它的历史流水从叶子口径里凭空消失
 *  （后端 `_guard_no_postings` 同样会拦），判据是后端下发的 `usageCount`。 */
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

/** 分期还款方式下拉（均摊 / 等额本息 / 等额本金 / 先息后本）。
 *  选项由后端 ``META.repayMethods`` 下发，前端不维护第二份映射。 */
export const optRepayMethods = selected => (META.repayMethods || [])
  .map(m => `<option value="${m.v}" ${m.v === selected ? 'selected' : ''}>${m.lbl}</option>`).join('');

export const repayMethodLabel = v => ((META.repayMethods || []).find(m => m.v === v) || {}).lbl || '均摊';

/** 分期计息基准下拉（按月 / 360 天 / 365 天）。选项来自后端 `META.dayCountBases`。 */
export const optDayCountBases = selected => (META.dayCountBases || [])
  .map(b => `<option value="${b.v}" ${b.v === selected ? 'selected' : ''}>${b.lbl}</option>`).join('');

export const dayCountBasisLabel = v =>
  ((META.dayCountBases || []).find(b => b.v === v) || {}).lbl || '按月（年利率 ÷ 期数）';
export function optNonFundingAccounts(selectedId) {
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  const used = new Set();
  let html = `<option value="">— 选择原值科目 —</option>`;
  groups.forEach(g => {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived
      && NON_FUNDING_ASSET_TYPES.includes(a.type) && !a.hasChildren);
    if (!accs.length) return;
    html += `<optgroup label="${escapeHtml(g.name)}">`;
    accs.forEach(a => {
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
      used.add(a.id);
    });
    html += `</optgroup>`;
  });
  const others = DB.accounts.filter(a => !used.has(a.id) && !a.archived
    && NON_FUNDING_ASSET_TYPES.includes(a.type) && !a.hasChildren);
  if (others.length) {
    html += `<optgroup label="未分组">`;
    others.forEach(a => {
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
    });
    html += `</optgroup>`;
  }
  return html;
}

export function optContraAccounts(selectedId) {
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  const used = new Set();
  let html = `<option value="">— 选择备抵科目 —</option>`;
  groups.forEach(g => {
    const accs = DB.accounts.filter(a => a.groupId === g.id && !a.archived && isContraAcc(a));
    if (!accs.length) return;
    html += `<optgroup label="${escapeHtml(g.name)}">`;
    accs.forEach(a => {
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
      used.add(a.id);
    });
    html += `</optgroup>`;
  });
  const others = DB.accounts.filter(a => !used.has(a.id) && !a.archived && isContraAcc(a));
  if (others.length) {
    html += `<optgroup label="未分组">`;
    others.forEach(a => {
      html += `<option value="${a.id}" ${a.id === selectedId ? 'selected' : ''}>${a.icon || ''} ${escapeHtml(a.name)} (${curByCode(a.currency).symbol})</option>`;
    });
    html += `</optgroup>`;
  }
  return html;
}
