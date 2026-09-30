/* ============================================================
 * 设置 · 投资 —— 选择纳入投资模块的**分组**。
 *
 * 只干一件事：勾分组。其余（哪些账户、哪些标的进来）全部由后端派生，
 * 这里不去预判，也不复制一份「我认为会在范围内的账户」—— 那会变成第二个真相源。
 *
 * 三条容易做错的：
 *   ① 「一个分组都没勾」与「从没设置过」是**两件事**（`[]` vs `null`）。
 *      前者是「我真的不纳入任何账户」，后者走引导态。所以清空勾选要写 `[]`，
 *      而「回到未配置」要显式写 `null`（界面上给一个按钮，不藏在清空操作里）。
 *   ② 分组被删掉之后，它的 id 会留在设置里变成**幽灵 id**。后端会照原样保存
 *      并在 `scope.staleGroupIds` 里披露，这里也把它显示出来 —— 静默丢弃配置
 *      会让用户以为自己没勾上。
 *   ③ 勾完必须 `reload()`：投资页的数字来自 `/api/investment` 的快照，
 *      不重载的话标签切回去还是旧的。
 *   ④ 【最容易漏的一条】`reload()` **只重绘 `#view` 与侧栏**，而本设置现在挂在
 *      「模块管理 → 齿轮」的**弹窗**里（`#modal-root`，在 `#view` 之外）。所以写操作
 *      只调 `reload()` 是不够的：接口成功了、投资页也更新了，但**弹窗自己还停在
 *      「打开那一刻」的快照**（勾选状态、说明文字、按钮可用性全都不动），
 *      用户会以为没保存上。统一走 `afterWrite()` —— 它 `reload()` 之后自己把弹窗
 *      重挂一遍。（同一坑在 `views/settings/ai_panel.js` 已踩过并修掉。）
 * ============================================================ */
import { API } from '../../core/api.js';
import { $, $$, escapeHtml } from '../../core/dom.js';
import { handleError } from '../../core/notify.js';
import { reload } from '../../core/session.js';
import { DB, META } from '../../core/store.js';

/**
 * 弹窗内容容器的 id —— `views/settings/modules.js` 的 `openModal` 里写死的那个。
 *
 * 之所以要在这里认得它，是因为三个按钮（保存 / 清空 / 回到未配置）走的是**全局
 * 动作表**（`actions.js` 的 `invest-save-groups` 等），处理函数拿不到挂载时的 `body`，
 * 只能事后按 id 把弹窗找回来重挂。
 */
const MODAL_BODY_ID = 'module-settings-body';

/**
 * 写操作收口：背景页交给 `reload()`，弹窗自己重挂。
 *
 * `reload()` 先把 `DB.settings` 换成新值，重挂时才会读到刚写进去的口径 ——
 * 顺序不能反。弹窗不在 `#view` 里，`reload()` 碰不到它，所以这一刀必须补。
 */
async function afterWrite() {
  await reload();
  const body = document.getElementById(MODAL_BODY_ID);
  if (body) await mountSetInvestment(body);
}

/** 每个分组下有多少个资金账户 —— 让用户知道勾下去会带进来什么。 */
function groupAccountCount(groupId) {
  return (DB.accounts || []).filter(a => a.groupId === groupId && !a.isSystem
    && ['asset', 'liability'].includes(a.nature) && !a.hasChildren
    && !(a.metaData || {}).root && !(a.metaData || {}).holding).length;
}

export async function mountSetInvestment(body) {
  const groups = DB.groups || [];
  const picked = (DB.settings || {}).investmentGroupIds;
  const configured = Array.isArray(picked);
  const ids = configured ? picked : [];
  const stale = ids.filter(id => !groups.some(g => g.id === id));

  const returnMethod = (DB.settings || {}).returnMethod || 'cumulative';
  const returnMethods = (META && META.returnMethods) || [
    { v: 'cumulative', lbl: '累计口径（净值法）', desc: '总收益 ÷ 总投入，不考虑资金进出时点' },
    { v: 'xirr', lbl: '内部收益率（IRR）', desc: '考虑资金进出时点的年化收益率' },
    { v: 'twr', lbl: '时间加权（TWR）', desc: 'Modified Dietz 近似，剔除大额出入金时点的影响' },
  ];

  const gainColor = (DB.settings || {}).gainColor || 'green';

  body.innerHTML = `
    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">收益率计算方式</div>
      <div class="muted small" style="margin-bottom:12px">
        选择投资页「收益率统计」标签的计算口径。切换不影响账本数据，只改变收益率的展示方式。
      </div>
      <select class="select" data-return-method>
        ${returnMethods.map(m => `<option value="${escapeHtml(m.v)}" ${m.v === returnMethod ? 'selected' : ''}>${escapeHtml(m.lbl)}</option>`).join('')}
      </select>
      <div class="muted small" style="margin-top:8px">
        ${escapeHtml((returnMethods.find(m => m.v === returnMethod) || {}).desc || '')}
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">涨跌颜色</div>
      <div class="muted small" style="margin-bottom:12px">
        投资页的盈亏颜色习惯：绿涨红跌为西方惯例，红涨绿跌为中国/亚洲市场惯例。
      </div>
      <div class="row" style="gap:8px">
        <button class="btn ${gainColor !== 'red' ? 'primary' : ''}" data-act="set-gain-color" data-v="green">
          <span style="color:var(--inc)">▲</span> 绿涨 <span style="color:var(--exp)">▼</span> 红跌
        </button>
        <button class="btn ${gainColor === 'red' ? 'primary' : ''}" data-act="set-gain-color" data-v="red">
          <span style="color:var(--exp)">▲</span> 红涨 <span style="color:var(--inc)">▼</span> 绿跌
        </button>
      </div>
    </div>

    <div class="card" style="margin-bottom:14px">
      <div style="font-weight:700;margin-bottom:10px">投资范围</div>
      <div class="muted small" style="margin-bottom:12px">
        投资页只统计<b>勾选分组下的资金账户</b>，以及经由这些账户买入的标的。
        持仓科目本身没有分组（后端按标的自动维护），所以归属由<b>买入时的资金账户</b>决定：
        一只票只要有一笔买入来自范围内的账户，整仓就纳入。
      </div>

      ${groups.length ? `<div id="inv-groups">
        ${groups.map(g => {
    const on = ids.includes(g.id);
    const n = groupAccountCount(g.id);
    return `<label class="row" style="gap:8px;padding:8px 0;border-bottom:1px solid var(--line)">
            <input type="checkbox" data-inv-grp="${escapeHtml(g.id)}" ${on ? 'checked' : ''}>
            <span style="width:10px;height:10px;border-radius:3px;background:${escapeHtml(g.color || '#888')}"></span>
            <span style="flex:1">${escapeHtml(g.name)}</span>
            <span class="muted small">${n} 个资金账户</span>
          </label>`;
  }).join('')}
      </div>` : `<div class="empty">还没有分组。先到「账户」页给账户分个组，再回来勾选。</div>`}

      <div class="row" style="gap:8px;margin-top:14px">
        <button class="btn" data-act="invest-save-groups" ${groups.length ? '' : 'disabled'}>保存</button>
        <button class="btn" data-act="invest-clear-groups" ${configured ? '' : 'disabled'}>清空（不纳入任何账户）</button>
        <button class="btn" data-act="invest-unset-groups" ${configured ? '' : 'disabled'}>回到「未配置」</button>
        ${configured ? '<a class="btn" href="#/investment" style="margin-left:auto">去投资页看看 →</a>' : ''}
      </div>
    </div>

    ${stale.length ? `<div class="notice warn" style="margin-bottom:14px">
      设置里留着 ${stale.length} 个<b>已经删掉的分组 id</b>（${stale.map(escapeHtml).join('、')}）。
      它们不会让范围变宽，保存后会被清掉。
    </div>` : ''}

    <div class="card">
      <div style="font-weight:700;margin-bottom:10px">当前状态</div>
      <div class="muted small">
        ${configured
          ? `已配置：${ids.length ? `勾选 ${ids.length} 个分组` : '不纳入任何账户（空范围）'}。`
          : '<b>尚未配置</b> —— 投资页会显示引导卡片，而不是一个空页面。'}
      </div>
    </div>
  `;

  $$('#inv-groups input[type=checkbox]', body).forEach(cb => {
    cb.addEventListener('change', () => save(collect(body)));
  });

  const methodSelect = $('select[data-return-method]', body);
  if (methodSelect) {
    methodSelect.addEventListener('change', () => saveReturnMethod(methodSelect.value));
  }
}

function collect(body) {
  return $$('#inv-groups input[type=checkbox]', body)
    .filter(cb => cb.checked)
    .map(cb => cb.dataset.invGrp);
}

async function save(ids) {
  try {
    await API.updateSettings({ investmentGroupIds: ids });
    await afterWrite();
  } catch (err) {
    handleError(err);
  }
}

async function saveReturnMethod(method) {
  try {
    await API.updateSettings({ returnMethod: method });
    await afterWrite();
  } catch (err) {
    handleError(err);
  }
}

/** 三个按钮的动作（在 actions.js 里登记）。 */

export async function actInvestSaveGroups() {
  await save(collect(document));
}

export async function actInvestClearGroups() {
  await save([]);
}

export async function actInvestUnsetGroups() {
  try {
    await API.updateSettings({ investmentGroupIds: null });
    await afterWrite();
  } catch (err) {
    handleError(err);
  }
}
