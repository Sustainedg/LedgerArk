/* ============================================================
 * 视图：账户（只列资金账户，持仓科目不在此）。
 *
 * 出的是**钱包**：一个真实世界账户一张卡（哪怕它在账上是好几个币种科目）。
 * 卡上把每个币种各列一行、右上角给折本位合计 —— 底层 N 条科目、界面一张卡。
 *
 * **整卡可点**（`data-acc-open`）→ 该账户的详情页（`#/account/<id>`）；
 * 卡内按钮走 `data-act`，不会连带跳页（见 `actions.js` 的 click 委托）。
 *
 * 分组行的两件事都**不走动作表**，直接在渲染后绑 DOM（与主菜单拖动排序
 * 同一套思路，见 `registry.js::bindNavDrag`；账户分组的编辑/删除按钮则走 `data-act`）：
 *   · 折叠 / 展开 —— 用原生 `<details>`。原先写的是 `<div open>` 套 `<summary>`，
 *     而 `<summary>` 一旦脱离 `<details>` 就不具备折叠语义，点了没有任何反应；
 *   · **点分组名就地改名**（鼠标移到这一行就能看见铅笔）—— 「未分组」那一行
 *     同样可点：改完先建分组、再把这一筐账户整批挂进去。所以「先把卡片拖到
 *     一起、再顺手给这堆起个名」是通的，不必先去设置页建分组再逐个分配。
 *
 * 卡片可拖动换分组：原生 HTML5 拖放 —— 拖动期间**直接改 DOM 顺序**（所见即所得），
 * 松手才把最终结果写回。落点是 `PATCH /api/accounts/{id}` 的 `groupId` / `sort`：
 * 分组是账户自身的属性，没有第二份「分组 → 账户清单」的真相源。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, escapeHtml, num } from '../core/dom.js';
import { fmtBase, fmtMD, fmtMoney, fmtSigned } from '../core/format.js';
import { handleError, toast } from '../core/notify.js';
import { reload } from '../core/session.js';
import {
    DB,
    accountBalance,
    accountCycle,
    accountType,
    groupById,
    isAccountRow,
    isLiability,
    isSystemAcc,
    isWalletAcc,
    rowBaseTotal,
    toBase,
    walletChildrenOf,
} from '../core/store.js';

/* ============================================================
 * 九、视图：账户
 * ============================================================ */
export function renderAccounts(view) {
  view.innerHTML = `
    <div class="row" style="justify-content:flex-end;gap:8px;margin-bottom:12px">
      <button class="btn" data-act="add-group"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7h18M3 12h18M3 17h18"/></svg>新建分组</button>
      <button class="btn" data-act="manage-currencies"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 1v22M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>汇率设置</button>
      <button class="btn primary" data-act="new-account"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 5v14M5 12h14"/></svg>新增账户</button>
    </div>

    ${netWorthStripHTML()}

    <div id="acc-list"></div>
  `;
  renderAccountList();
}

/**
 * 页头那一条「总资产 / 总负债 / 净资产」。
 *
 * 数字直接取后端算好的 `DB.netWorth`（与总览页同一个口径），**不在这里汇总卡片** ——
 * 卡片口径是「折本位余额之和」，与净资产口径（含持仓市值）本来就不是一回事，
 * 两处各算一遍就会有两个「总资产」，而用户只会相信其中一个。
 *
 * 三块只留「标题 + 数字」：标的口径（含持仓市值 / 折基准币种这些）写在下面
 * 会把一条总览压成三行小字，而这行本来就是用来**一眼扫过**的。
 */
function netWorthStripHTML() {
  const nw = DB.netWorth || {};
  return `<div class="acc-strip">
    <div class="acc-strip-item">
      <span class="k">总资产</span>
      <span class="v num">${fmtBase(num(nw.assets))}</span>
    </div>
    <div class="acc-strip-item">
      <span class="k">总负债</span>
      <span class="v num liab">${fmtBase(num(nw.liab))}</span>
    </div>
    <div class="acc-strip-item">
      <span class="k">净资产</span>
      <span class="v num grad">${fmtBase(num(nw.net))}</span>
    </div>
  </div>`;
}

/** 「未分组」这一筐的哨兵值：真实分组 id 形如 `g_daily__l_xxxxxxxxx`，不会撞上它。 */
const NO_GROUP = '-';

/**
 * 分组行右侧的「编辑 / 删除」两个小按钮。
 *
 * 分组管理**属于账户页**（2026-10-14 从设置页移过来）：分组名点一下就能改、
 * 账户卡片直接拖进拖出，再跳到设置里管同一件事只是让人多跑一趟。
 * 两个按钮都是 `data-act`，由全局 click 委托接走（`actions/taxonomy.js`
 * 的 `edit-group` / `del-group`），因此这里不绑任何事件。
 *
 * ⚠️ 「未分组」不是库里的记录，没有 id 可编辑 / 删除，它那一行不渲染按钮。
 */
const groupActsHTML = id => `
  <span class="grp-acts">
    <button class="iconbtn" data-act="edit-group" data-id="${id}" title="编辑分组（名称 / 颜色 / 排序）"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
    <button class="iconbtn" data-act="del-group" data-id="${id}" title="删除分组"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
  </span>`;

/** 账户卡片的排序：`sort` 是拖动写回来的**显式顺序**，同名同值时退回按名称。
 *
 *  `sort` 全为 0（老数据、刚建的账户）时这等价于原来的「后端按名称排序」，
 *  所以这条口径本身不改变任何既有页面的观感。 */
const byCardOrder = (x, y) =>
  (num(x.sort) - num(y.sort)) || String(x.name).localeCompare(String(y.name), 'zh');

export function renderAccountList() {
  const wrap = $('#acc-list');
  if (!wrap) return;
  const groups = DB.groups.slice().sort((a, b) => a.sort - b.sort);
  let html = '';
  const rowsAll = DB.accounts.filter(a => !a.archived && isAccountRow(a)).sort(byCardOrder);

  const groupBlock = (g, rows) => {
    const sum = rows.reduce((acc, r) => acc + rowBaseTotal(r), 0);
    const hasLiab = rows.some(r => isLiability(r));
    return `<details class="group-detail" open>
      <summary data-drop-head="${g.id}">
        <span class="bar" style="background:${g.color}"></span>
        <strong class="grp-name" data-rename-group="${g.id}" title="点击改名">${escapeHtml(g.name)}<svg class="grp-pen" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></strong>
        <span class="muted small">${rows.length} 个账户${hasLiab ? ' · 含负债' : ''}</span>
        <span class="right group-sum"><span class="muted small">合计</span>
          <strong class="num">${fmtBase(sum, { sign: sum < 0 })}</strong></span>
        ${groupActsHTML(g.id)}
      </summary>
      <div class="acc-grid" data-drop-group="${g.id}">${rows.map(cardOf).join('')}</div>
    </details>`;
  };

  for (const g of groups) {
    const rows = rowsAll.filter(r => r.groupId === g.id);
    if (!rows.length) continue;
    html += groupBlock(g, rows);
  }
  const loose = rowsAll.filter(r => !r.groupId);
  if (loose.length) {
    const sum = loose.reduce((acc, r) => acc + rowBaseTotal(r), 0);
    /* 「未分组」不是库里的一条记录，是「groupId 为空」的兜底筐 —— 所以它的
       改名入口不是改某个分组的名字，而是**拿这个名字建一个分组、把这一筐
       账户整批挂进去**（见 renameGroup）。 */
    html += `<details class="group-detail" open>
      <summary data-drop-head="${NO_GROUP}">
        <span class="bar" style="background:#737b95"></span>
        <strong class="grp-name" data-rename-group="${NO_GROUP}" title="点击命名：会新建一个分组并把这里的账户整批放进去">未分组<svg class="grp-pen" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></strong>
        <span class="muted small">${loose.length} 个账户</span>
        <span class="right group-sum"><span class="muted small">合计</span>
          <strong class="num">${fmtBase(sum, { sign: sum < 0 })}</strong></span>
      </summary>
      <div class="acc-grid" data-drop-group="${NO_GROUP}">${loose.map(cardOf).join('')}</div>
    </details>`;
  }
  /* 系统科目单独成组：它们是分录的对手方（余额由分录反推），
     不是用户持有的账户，因此**不计入任何余额合计**，也不给编辑 / 对账入口，
     卡片本身也不可点 —— 没有「详情」可看。
     它**不是拖动落点**：把一张真账户卡丢进「系统科目」只会让人以为它成了对手方。 */
  const sysAccs = DB.accounts.filter(a => isSystemAcc(a) && !a.archived).sort(byCardOrder);
  if (sysAccs.length) {
    html += `<details class="group-detail" open>
      <summary>
        <span class="bar" style="background:#6b7280"></span>
        <strong>系统科目</strong>
        <span class="muted small">${sysAccs.length} 个 · 分录对手方</span>
        <span class="right muted small">不计入净资产</span>
      </summary>
      <div class="acc-grid">${sysAccs.map(cardOf).join('')}</div>
    </details>`;
  }
  /* 归档同样只出「整户」：钱包归档时后端会把它的币种科目一起归档，
     一行就是一张卡，不会出现「一个账户归一次档要归好几张」的观感。 */
  const archived = DB.accounts.filter(a => a.archived && (isAccountRow(a) || isSystemAcc(a)));
  if (archived.length) {
    html += `<details>
      <summary class="muted small" style="padding:6px 0">已归档账户（${archived.length}）</summary>
      <div class="acc-grid">${archived.map(cardOf).join('')}</div>
    </details>`;
  }
  if (!html) html = `<div class="empty">还没有任何账户，<a data-act="new-account" style="cursor:pointer">立即新增</a></div>`;
  wrap.innerHTML = html;
  bindAccountBoard(wrap);
}

/** 一行 = 一个账户。 */
export const cardOf = a => accountCardHTML(a);

/** 一个记账主体在库里的**若干条科目腿**：钱包是它的币种子科目，其余账户就是自己。
 *
 *  卡片上「各币种各一行」与「折本位合计」都从这里长出来 —— 只此一处，
 *  免得「合计」和「逐行」用了两份不同的取数逻辑（那正是对不上账的经典起点）。
 */
function legsOf(a) {
  const kids = isWalletAcc(a) ? walletChildrenOf(a.id) : [a];
  return kids.map(k => {
    const balance = accountBalance(k.id);
    return { id: k.id, currency: k.currency, balance, base: toBase(balance, k.currency) };
  });
}

/** 卡内「记一笔 / 对账」落在哪条腿上：优先基准币，否则第一条。
 *  多币种账户在这个按钮上只能选一条腿，选完弹窗里还能再改账户 —— 默认给最常用的那条。 */
const primaryLeg = (legs, a) =>
  legs.find(l => l.currency === DB.settings.baseCurrency) || legs[0]
  || { id: a.id, currency: a.currency, balance: 0, base: 0 };

/** 账户卡片。三种形态（钱包 / 单币种账户 / 系统科目）共用一个骨架：
 *  抬头（图标 + 名称 + 操作）→ 金额区 → 状态行 → 动作行。
 *  骨架相同是关键 —— 一张卡与另一张卡的同一块信息落在同一行，扫一眼就能横向比较。 */
export function accountCardHTML(a) {
  const t = accountType(a);
  const sys = isSystemAcc(a);
  const liab = isLiability(a);
  const wallet = isWalletAcc(a);
  const legs = legsOf(a);
  const totalBase = legs.reduce((s, l) => s + l.base, 0);
  const multi = legs.length > 1;
  const primary = primaryLeg(legs, a);
  const cycle = accountCycle(a);
  const group = a.groupId ? groupById(a.groupId) : null;
  const baseCur = DB.settings.baseCurrency;

  const legIds = new Set(legs.map(l => l.id));
  const recons = (DB.reconciliations || [])
    .filter(r => legIds.has(r.accountId))
    .sort((x, y) => String(y.date).localeCompare(String(x.date)));
  const lastRecon = recons[0];
  const diffRecon = recons.find(r => r.status === 'diff');

  const subParts = [
    t ? t.lbl : a.type,
    multi ? `${legs.length} 个币种` : '',
    group ? group.name : '未分组',
  ].filter(Boolean);

  const head = `<div class="acc-head">
    <div class="acc-ico" style="background:${t ? t.clr : '#737b95'}">${a.icon || (t ? t.lbl[0] : '账')}</div>
    <div class="acc-id">
      <div class="name">${escapeHtml(a.name)}</div>
      <div class="sub">${escapeHtml(subParts.join(' · '))}</div>
    </div>
    ${sys ? '' : `<div class="acc-tools">
      <button class="iconbtn" data-act="edit-account" data-id="${a.id}" title="编辑账户"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg></button>
      <button class="iconbtn" data-act="archive-account" data-id="${a.id}" title="${a.archived ? '取消归档' : '归档'}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 8v13H3V8M1 3h22v5H1zM10 12h4"/></svg></button>
      <button class="iconbtn" data-act="del-account" data-id="${a.id}" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg></button>
    </div>`}
  </div>`;

  /* 金额区：**只有一个主数字**。多币种时主数字是「折本位合计」、明细是各币种；
     单币种时主数字就是那一笔原币余额（折本位只在不是基准币时作为副行出现）。
     之所以不做成「左侧原币 + 右侧合计」两张并列的数字：单币种下它们是同一个数，
     并排显示两张一样的金额，正是原先那张卡看起来最不协调的地方。 */
  let money;
  if (!legs.length) {
    money = `<div class="acc-total"><span class="k">${liab ? '欠款' : '余额'}</span>
      <span class="v bal total" data-acc-total>${fmtMoney(0, a.currency)}</span></div>`;
  } else if (multi) {
    money = `<div class="acc-total">
        <span class="k">折 ${escapeHtml(baseCur)} 合计</span>
        <span class="v bal total ${liab ? 'liab' : ''}" data-acc-total>${fmtBase(totalBase, { sign: liab })}</span>
      </div>
      <div class="acc-legs">
        ${legs.map(l => `<div class="leg">
          <span class="leg-cur">${escapeHtml(l.currency)}</span>
          <span class="leg-amt num ${l.balance < 0 ? 'neg' : ''}">${fmtMoney(l.balance, l.currency)}</span>
          ${l.currency === baseCur ? '' : `<span class="muted small num">≈ ${fmtBase(l.base)}</span>`}
        </div>`).join('')}
      </div>`;
  } else {
    const l = legs[0];
    money = `<div class="acc-total">
      <span class="k">${liab ? '欠款' : '余额'}（${escapeHtml(l.currency)}）</span>
      <span class="v bal total ${l.balance < 0 ? 'neg' : ''}" data-acc-total>${fmtMoney(l.balance, l.currency)}</span>
      ${l.currency === baseCur ? '' : `<span class="muted small num">≈ ${fmtBase(l.base)}</span>`}
    </div>`;
  }

  /* 状态行：账单周期 + 对账结论。全是徽标，**同一行**，不再散落成「右下角两个口径」。 */
  const meta = `<div class="acc-meta">
    <span class="badge">${escapeHtml(cycle ? cycle.label : '每月 1 日 → 月底')}</span>
    ${cycle ? `<span class="muted small">本期 ${fmtMD(cycle.start)} ~ ${fmtMD(cycle.end)}</span>` : ''}
    ${diffRecon
      ? `<span class="badge warn">对账差异 ${fmtSigned(diffRecon.diff, primary ? primary.currency : a.currency)}</span>`
      : lastRecon
        ? `<span class="badge success">上次对账 ${fmtMD(lastRecon.date)}</span>`
        : '<span class="badge">尚未对账</span>'}
  </div>`;

  const foot = sys
    ? `<div class="acc-foot muted small">${escapeHtml(SYS_ACC_HINT[a.id] || '系统自动科目，由分录演算')}</div>`
    : `<div class="acc-foot">
        <button class="btn sm" data-act="quick-tx" data-id="${primary.id}">记一笔</button>
        <button class="btn sm" data-act="recon" data-id="${primary.id}">对账</button>
        <button class="btn sm ghost" data-act="acc-detail" data-id="${a.id}">详情 →</button>
      </div>`;

  const attrs = sys
    ? `data-acc-id="${a.id}"`
    : `data-acc-id="${a.id}" data-acc-open="${a.id}" role="button" tabindex="0" title="查看 ${escapeHtml(a.name)} 的完整信息"`;
  /* 只有「真账户、且没归档」可拖：系统科目进了任何分组都会让人以为它成了
     对手方；归档卡片在「已归档」那一块里，而那一块不是落点 —— 拖了也无处可放。 */
  const draggable = (!sys && !a.archived) ? ' draggable="true" data-acc-drag="1"' : '';

  return `<div class="acc-card ${liab ? 'is-liab' : ''} ${sys ? 'is-sys' : ''}" ${wallet ? `data-wallet="${a.id}"` : ''} ${attrs}${draggable}>
    ${head}
    <div class="acc-money">${money}</div>
    ${sys ? '' : meta}
    ${foot}
  </div>`;
}

/** 四个系统科目的余额含义（正 / 负都按「科目余额方向」显示）。 */

export const SYS_ACC_HINT = {
  gl_income: '累计收入汇总 · 贷方余额，已计入总览的收入',
  gl_expense: '累计支出汇总 · 借方余额，已计入总览的支出',
  gl_fx: '累计已实现汇兑损益 · 正 = 净收益，负 = 净损失',
  gl_equity: '各账户期初余额的对方科目（净资产里的自有部分）',
};

/* ============================================================
 * 分组行的就地改名 / 卡片的拖动换组
 *
 * 全部直接绑在**刚渲染出来的 DOM** 上（`renderAccountList` 每次重建 `#acc-list`
 * 的 innerHTML，监听器会一起丢掉，所以必须在末尾重新挂一次）。
 * ============================================================ */

/** 正在被拖动的卡片。拖放期间只有一张，模块级变量比到处传参省事。 */
let draggingCard = null;

function bindAccountBoard(wrap) {
  bindGroupRename(wrap);
  bindCardDrag(wrap);
}

/* ---------- 分组名：点一下就地改 ---------- */

function bindGroupRename(wrap) {
  wrap.querySelectorAll('[data-rename-group]').forEach(el => {
    el.addEventListener('click', e => {
      /* 这个点击**不能**继续冒泡成 `<summary>` 的折叠切换：同一行上，
         点名字 = 改名、点别处 = 展开/收起，两者必须分得开。 */
      e.preventDefault();
      e.stopPropagation();
      startGroupRename(el);
    });
  });

  /* 分组行上的「编辑 / 删除」按钮同理不能顺带把这组折叠起来 —— `<summary>`
     的默认动作就是切换展开，必须在 summary 这一层 `preventDefault`。
     🚨 但**不能**用 `stopPropagation`：动作是全局 click 委托在 document 上接的，
     拦住冒泡等于把按钮本身也一起废掉（点了没反应，还不报错）。 */
  wrap.querySelectorAll('summary[data-drop-head]').forEach(sum => {
    sum.addEventListener('click', e => {
      if (e.target.closest('[data-act]')) e.preventDefault();
    });
  });
}

/** 把分组名变成输入框。回车 / 失焦提交，Esc 放弃。
 *
 *  「未分组」的提交语义不同：它要**先建分组**再把这一筐账户挂进去 ——
 *  库里没有「未分组」这条记录，改名改的其实是「新建一个分组」。 */
function startGroupRename(el) {
  if (el.querySelector('input')) return;   // 已经在编辑中（点输入框也会走到这）
  const groupId = el.dataset.renameGroup;
  const isLoose = groupId === NO_GROUP;
  const group = isLoose ? null : groupById(groupId);
  if (!isLoose && !group) return;

  const saved = el.innerHTML;              // 放弃时原样弹回（含那个铅笔图标）
  const old = isLoose ? '' : group.name;
  const loose = isLoose ? looseAccountIds() : [];

  const input = document.createElement('input');
  input.className = 'input grp-name-input';
  input.type = 'text';
  input.maxLength = 64;
  input.value = old;
  input.placeholder = isLoose ? '给这组账户起个名字' : '分组名';
  el.textContent = '';
  el.appendChild(input);
  const fit = () => { input.style.width = `${Math.min(26, Math.max(7, input.value.length + 2))}ch`; };
  fit();
  input.addEventListener('input', fit);
  input.focus();
  input.select();

  let done = false;
  const finish = async commit => {
    if (done) return;
    done = true;
    const name = input.value.trim();
    if (!commit || !name || name === old) { el.innerHTML = saved; return; }
    try {
      if (isLoose) {
        const created = await API.createGroup({ name });
        for (const id of loose) await API.updateAccount(id, { groupId: created.id });
        toast(loose.length ? `已建分组「${name}」，${loose.length} 个账户已归入` : `已建分组「${name}」`, 'success');
      } else {
        await API.updateGroup(groupId, { name });
        toast('分组已改名', 'success');
      }
      await reload();
    } catch (err) { handleError(err); el.innerHTML = saved; }
  };

  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
  });
  input.addEventListener('blur', () => finish(true));
}

/** 当前「未分组」筐里的账户 id（拖动之后仍以页面上的实际排布为准）。 */
function looseAccountIds() {
  const grid = document.querySelector(`.acc-grid[data-drop-group="${NO_GROUP}"]`);
  return grid ? Array.from(grid.querySelectorAll('.acc-card')).map(c => c.dataset.accId) : [];
}

/* ---------- 卡片：拖到任意分组 ---------- */

function bindCardDrag(wrap) {
  let dropped = false;
  let marked = null;   // 当前高亮的落点。dragover 每秒触发几十次，别每次都扫一遍 DOM

  const clearMarks = () => {
    if (marked) marked.classList.remove('is-drop');
    marked = null;
  };
  const markDrop = el => {
    if (marked === el) return;
    clearMarks();
    marked = el;
    el.classList.add('is-drop');
  };

  wrap.querySelectorAll('.acc-card[data-acc-drag]').forEach(card => {
    card.addEventListener('dragstart', e => {
      draggingCard = card;
      dropped = false;
      card.classList.add('is-dragging');
      e.dataTransfer.effectAllowed = 'move';
      // Firefox 必须 setData，否则根本进不了拖动状态（Chrome 不设也行）
      e.dataTransfer.setData('text/plain', card.dataset.accId);
    });

    card.addEventListener('dragend', () => {
      card.classList.remove('is-dragging');
      clearMarks();
      const moved = draggingCard;
      draggingCard = null;
      if (!moved) return;
      /* 松手时没落在任何分组上（丢在空白处 / 按了 Esc）⇒ 拿服务端的顺序重画一遍，
         不然那张卡会**停在拖动过程中的临时位置**上，看着像改成功了。 */
      if (!dropped) { renderAccountList(); return; }
      persistCardMove(moved);
    });
  });

  // 落点一：分组里的卡片网格 —— 边拖边按鼠标位置实时插入
  wrap.querySelectorAll('.acc-grid[data-drop-group]').forEach(grid => {
    grid.addEventListener('dragover', e => {
      if (!draggingCard) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      markDrop(grid);
      placeCard(grid, e);
    });
    grid.addEventListener('drop', e => {
      if (!draggingCard) return;
      e.preventDefault();
      dropped = true;
    });
  });

  // 落点二：分组表头 —— 拖到这一步就整组挂到队尾（收起的分组顺便展开）
  wrap.querySelectorAll('summary[data-drop-head]').forEach(sum => {
    sum.addEventListener('dragover', e => {
      if (!draggingCard) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      markDrop(sum);
    });
    sum.addEventListener('drop', e => {
      if (!draggingCard) return;
      e.preventDefault();
      const details = sum.closest('details');
      if (details) details.open = true;
      const grid = details && details.querySelector('.acc-grid');
      if (grid) grid.appendChild(draggingCard);
      dropped = true;
    });
  });
}

/** 把被拖的卡片插到鼠标当前指向的那个位置。 */
function placeCard(grid, e) {
  const others = Array.from(grid.querySelectorAll('.acc-card')).filter(c => c !== draggingCard);
  // 第一张「鼠标还没越过中点」的卡，就是要插到它前面的那张；都没有就挂到队尾
  const before = others.find(c => !pointerPast(c, e));
  grid.insertBefore(draggingCard, before || null);
}

/** 鼠标是否已经越过这张卡。网格是**多列**布局：同行比左右，换行比上下。 */
function pointerPast(card, e) {
  const r = card.getBoundingClientRect();
  const sameRow = e.clientY >= r.top && e.clientY <= r.bottom;
  return sameRow ? e.clientX > r.left + r.width / 2 : e.clientY > r.top + r.height / 2;
}

/** 松手后把「眼睛看到的顺序」写回后端。 */
async function persistCardMove(card) {
  const grid = card.closest('.acc-grid');
  if (!grid) { renderAccountList(); return; }
  const zone = grid.dataset.dropGroup;
  const groupId = zone === NO_GROUP ? null : zone;
  const ids = Array.from(grid.querySelectorAll('.acc-card')).map(c => c.dataset.accId);
  const at = ids.indexOf(card.dataset.accId);
  if (at < 0) { renderAccountList(); return; }

  /* 优先只写**被拖的这一张**：新位置落在一个空隙里就取「前一张的 sort + 1」。
     空隙用光了（相邻两张的 sort 挨着 / 落在队首且队首 sort 就是 0）才把整组
     按序号重排 —— 空口子一旦拉开，之后每次拖动都只需一次请求。
     全组重排是 O(N) 次 PATCH，而后端每次改账户都要重建凭证，所以能少发就少发。 */
  const sortOf = id => num((DB.accounts.find(x => x.id === id) || {}).sort);
  const prev = at > 0 ? sortOf(ids[at - 1]) : null;
  const next = at < ids.length - 1 ? sortOf(ids[at + 1]) : null;

  let target = null;
  if (prev === null && next === null) target = 0;
  else if (prev === null) target = next > 0 ? next - 1 : null;
  else if (next === null) target = prev + 1;
  else if (next - prev > 1) target = prev + 1;

  // 目标状态：至少包含被拖的那张；重排时把整组按序号摊平
  const want = target === null
    ? ids.map((id, i) => ({ id, sort: i }))
    : [{ id: card.dataset.accId, sort: target }];

  const jobs = want.filter(w => {
    const a = DB.accounts.find(x => x.id === w.id);
    if (!a) return false;
    return (a.groupId || null) !== groupId || num(a.sort) !== w.sort;
  });
  if (!jobs.length) { renderAccountList(); return; }

  try {
    // 串行发送：本地库并发写容易撞锁，而且顺序写才能真正保证落库次序
    for (const j of jobs) await API.updateAccount(j.id, { groupId, sort: j.sort });
    await reload();
    toast('已移动账户', 'success');
  } catch (err) { handleError(err); renderAccountList(); }
}
