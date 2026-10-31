/* ============================================================
 * 视图：操作日志（审计）—— 「谁在什么时候动了哪一条数据」。
 *
 * 🚨 **本页永远只看「当前账本」。** 顶栏切到哪本账本，这里就是哪本的日志 ——
 * 与流水 / 凭证 / 账户那几页同一套口径，页面上**没有任何范围档位**。
 *
 * 为什么不做档位（2026-10-15 改）
 * ------------------------------
 * 这一页早先有三档观察范围，其中两档会**越过当前账本**：
 *   · `mine` —— 「我干过什么」，按 `user_id` 过滤、**不管账本**；
 *   · `all`  —— 「这台机器上发生过什么」，跨账本，仅管理员。
 * 于是「切了账本还看得见别本的操作」成了可能，而界面上没有任何提示 ——
 * 与「在哪个账本就看哪个账本」直接冲突。现在整段去掉：
 *   · 想看「我自己在这本账上干过什么」→ 用「操作人」下拉选自己。它和档位
 *     不是一回事：下拉是**叠加在本账本之上**的条件，永远越不出当前账本。
 *   · 跨账本视角（`scope=mine` / `scope=all`）**接口仍然支持**（留给排查与
 *     运维），只是页面不再暴露：本页**一个 `scope` 参数都不发**，后端缺省值
 *     正好就是「当前账本」（`services/audit.py::DEFAULT_SCOPE`）。
 *     ⚠️ 别把「接口还支持」读成「本页也能用」——那是 `?scope=` 直连接口的
 *     能力，不是这个页面的特性；本页连 `scope` 都不进地址栏。
 *
 * 数据全部来自两个**只读**接口（见 `core/api.js` 的同名段）：
 *   · `GET /api/audit/logs`     —— 当前页日志（每行自带 `actor` 操作人）
 *   · `GET /api/audit/overview` —— 顶部计数 + 三个筛选下拉的取值域
 *
 * 两条与别处不同的规矩（都踩过才写下来）
 * --------------------------------------
 * 1. **筛选栏不参与局部重绘**（与 `views/tx.js` 同一套做法）。关键词输入框
 *    每敲一个字都会 debounce 刷新，若它自己也跟着重绘，光标会当场丢失。
 *    所以重绘的只有 `#audit-kpi` / `#audit-actors` / `#audit-list` 三块，
 *    下拉的**选项**由 `paintAudit()` 单独补。
 *
 * 2. **没有任何 `data-act`。** 这一页的交互（筛选、翻页、点操作人）
 *    全是本页专属、不进动作表，直接用局部 `addEventListener` 绑定 ——
 *    见 `views/tx.js` 的筛选栏。动作表是给「按钮 → 全局动作」那张表用的，
 *    往里面塞一次性页面逻辑，只会让那张表越来越不像一张表。
 * ============================================================ */
import { API } from '../core/api.js';
import { $, $$, debounce, escapeHtml } from '../core/dom.js';
import { fmtDateTime } from '../core/format.js';
import { openModal } from '../core/modal.js';
import { handleError } from '../core/notify.js';
import { resetAuditFilter, syncRoute } from '../core/router.js';
import { AUDIT_PAGE_SIZE } from '../core/catalog.js';
import {
  AUDIT_FILTER,
  AUDIT_PAGE,
  AUDIT_STATS,
  setAUDIT_PAGE,
  setAUDIT_STATS,
} from '../core/store.js';

/** 动作 → 徽标配色。只有「建设性」与「破坏性」两端着色，其余用默认灰 ——
 *  12 种动作各给一个颜色，等于没有颜色。 */
const ACTION_BADGE = {
  create: 'success',
  restore: 'info',
  update: 'info',
  delete: 'warn',
  purge: 'warn',
  clear: 'warn',
};

/** 当前有多少个筛选条件处于激活状态（用于折叠按钮上的计数徽标）。 */
function activeFilterCount() {
  let n = 0;
  if (AUDIT_FILTER.userId) n++;
  if (AUDIT_FILTER.action) n++;
  if (AUDIT_FILTER.targetType) n++;
  if (AUDIT_FILTER.q) n++;
  if (AUDIT_FILTER.from) n++;
  if (AUDIT_FILTER.to) n++;
  return n;
}

/** 列表请求参数。**刻意不发 `scope`**：本页只认当前账本，而后端的缺省值
 *  就是「当前账本」（`services/audit.py::DEFAULT_SCOPE`）。发一个恒等于缺省的
 *  参数没有意义，还会让人误以为这一页有范围可调。
 *  `from` / `to` 两个前端键在这里映射成后端的 `dateFrom` / `dateTo`
 *  （后端带下划线的查询参数都有 `alias`，前端按 camelCase 发，见 `core/api.js::qs`）。 */
export function auditQuery() {
  return {
    userId: AUDIT_FILTER.userId || undefined,
    action: AUDIT_FILTER.action ? [AUDIT_FILTER.action] : undefined,
    targetType: AUDIT_FILTER.targetType ? [AUDIT_FILTER.targetType] : undefined,
    q: AUDIT_FILTER.q || undefined,
    dateFrom: AUDIT_FILTER.from || undefined,
    dateTo: AUDIT_FILTER.to || undefined,
    page: AUDIT_FILTER.page,
    size: AUDIT_PAGE_SIZE,
  };
}

/** 单条日志行。
 *  列表里显示「动作 + 资源名」与「时间 · 操作人」—— 端点、目标 id、IP 等
 *  细节收到点击展开的详情弹窗里（见 `openDetail`），避免列表信息过载。
 *  业务详情由后端**单独下发**（`detail` 字段），在标题下方显示 ——
 *  ⚠️ 不靠拆 `summary` 的 `·` 分隔符：账户名可以合法地含 `·`
 *  （币种子账户名如「余额宝 · 人民币」），拆开会把它拆断。 */
function logRow(r, idx) {
  const actor = r.actor || {};
  const who = actor.displayName || actor.username || r.userId || '系统';
  const title = (r.actionLabel || r.action) + (r.targetLabel || r.targetType || '其他');
  const detail = r.detail || '';
  return `<div class="row2 audit-row" data-idx="${idx}">
    <div style="min-width:0;flex:1">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        <strong style="font-size:13.5px">${escapeHtml(title)}</strong>
        <span class="badge ${ACTION_BADGE[r.action] || ''}">${escapeHtml(r.actionLabel || r.action)}</span>
      </div>
      ${detail ? `<div class="muted small" style="margin-top:1px">${escapeHtml(detail)}</div>` : ''}
      <div class="muted small" style="margin-top:2px">${escapeHtml(fmtDateTime(r.createdAt))} · 记账人 ${escapeHtml(who)}</div>
    </div>
    <span class="badge ${r.status >= 400 ? 'warn' : 'success'}">${r.status}</span>
  </div>`;
}

/** 点击日志行 → 弹窗显示完整详情（含端点、目标 id、IP 等列表里省略的字段）。 */
function openDetail(r) {
  const actor = r.actor || {};
  const who = actor.displayName || actor.username || r.userId || '系统';
  const title = (r.actionLabel || r.action) + (r.targetLabel || r.targetType || '其他');
  const endpoint = r.method && r.path ? `${r.method} ${r.path}` : '';
  /* 业务详情由后端单独下发（`detail`），不拆 summary —— 账户名可含 `·`。 */
  const detail = r.detail || '';
  const dlRow = (label, value) => {
    if (value === null || value === undefined || value === '') return '';
    return `<div class="audit-dl-row"><span class="audit-dl-label">${escapeHtml(label)}</span><span class="audit-dl-value">${escapeHtml(String(value))}</span></div>`;
  };
  openModal({
    title: '操作详情',
    body: `
      <div class="audit-detail-hero">
        <strong style="font-size:15px">${escapeHtml(title)}</strong>
        <span class="badge ${ACTION_BADGE[r.action] || ''}">${escapeHtml(r.actionLabel || r.action)}</span>
        <span class="badge ${r.status >= 400 ? 'warn' : 'success'}">${r.status}</span>
      </div>
      <div class="audit-dl">
        ${dlRow('业务详情', detail)}
        ${dlRow('完整摘要', r.summary)}
        ${dlRow('操作人', who)}
        ${dlRow('时间', fmtDateTime(r.createdAt))}
        ${dlRow('资源类型', r.targetLabel || r.targetType)}
        ${dlRow('目标 ID', r.targetId)}
        ${dlRow('接口', endpoint)}
        ${dlRow('状态码', r.status != null ? String(r.status) : '')}
        ${dlRow('来源 IP', r.ip)}
        ${dlRow('日志 ID', r.id)}
      </div>
    `,
  });
}

/* ------------------------------------------------------------
 * 三块数据区，各自「填 + 绑」成对出现。
 * ⚠️ 三个 `paintXxx` 都是**独立入口**（不是一个大函数里的三个分支）：
 *   操作人榜**必须**在列表为空时也照常可用 —— 合成一个函数的话，
 *   「本页没有记录」的提前 return 会顺手把操作人榜的监听器一起跳过，
 *   表现是「当前筛选没有结果，又点不动任何操作人」，页面死在那里。
 * ------------------------------------------------------------ */

function paintKpi() {
  const box = $('#audit-kpi');
  if (!box) return;
  const st = AUDIT_STATS || {};
  const actors = st.actors || [];
  box.innerHTML = `<div class="grid grid-3" style="margin-bottom:10px">
    <div class="kpi"><div class="label">范围内日志</div><div class="v">${st.total || 0}</div><div class="sub">条记录</div></div>
    <div class="kpi"><div class="label">今日操作</div><div class="v">${st.today || 0}</div><div class="sub">条（今天 0 点起）</div></div>
    <div class="kpi"><div class="label">涉及的人</div><div class="v">${actors.length}</div><div class="sub">位操作人</div></div>
  </div>`;
}

/** 操作人榜：点一下 = 只看这个人（再点一下取消）。
 *  这是「看到每个用户动了哪些数据」最短的一条路径 —— 比在下拉里找名字快一步。 */
function paintActors() {
  const box = $('#audit-actors');
  if (!box) return;
  const actors = (AUDIT_STATS || {}).actors || [];
  if (!actors.length) { box.innerHTML = ''; return; }
  box.innerHTML = `<div class="card" style="margin-bottom:10px">
    <div class="card-h"><h3>操作人</h3><span class="muted small">点一下只看这个人的操作</span></div>
    <div class="row" style="flex-wrap:wrap;gap:6px">
      ${actors.map(a => {
        const on = AUDIT_FILTER.userId === a.userId;
        const name = a.displayName || a.username || a.userId || '系统';
        return `<button class="btn sm ${on ? 'primary' : ''}" data-actor="${escapeHtml(a.userId || '')}">`
          + `${escapeHtml(name)} <span class="badge">${a.count}</span></button>`;
      }).join('')}
    </div>
  </div>`;
  $$('#audit-actors [data-actor]').forEach(el => {
    el.addEventListener('click', async () => {
      const id = el.dataset.actor;
      AUDIT_FILTER.userId = AUDIT_FILTER.userId === id ? '' : id;
      AUDIT_FILTER.page = 0;
      const sel = $('#audit-flt-user');
      if (sel) sel.value = AUDIT_FILTER.userId;
      await refreshAudit();
    });
  });
}

function paintList() {
  const list = $('#audit-list');
  if (!list || !AUDIT_PAGE) return;
  const items = AUDIT_PAGE.items || [];
  if (!items.length) {
    list.innerHTML = '<div class="empty" style="border:0;background:transparent">这个范围里还没有操作记录</div>';
    return;
  }
  let h = '<div class="list-card">' + items.map((r, i) => logRow(r, i)).join('') + '</div>';
  if (AUDIT_PAGE.pages > 1) {
    h += `<div class="between" style="padding:10px;border-top:1px solid var(--border)">
      <span class="muted small">第 ${AUDIT_PAGE.page + 1} / ${AUDIT_PAGE.pages} 页 · 共 ${AUDIT_PAGE.total} 条</span>
      <div class="row" style="gap:6px">
        <button class="btn sm" id="audit-prev" ${AUDIT_PAGE.page === 0 ? 'disabled' : ''}>上一页</button>
        <button class="btn sm" id="audit-next" ${AUDIT_PAGE.page >= AUDIT_PAGE.pages - 1 ? 'disabled' : ''}>下一页</button>
      </div>
    </div>`;
  }
  list.innerHTML = h;
  /* 点击行 → 弹窗详情。用局部监听（见文件头第 2 条：本页不进动作表）。 */
  $$('#audit-list .audit-row[data-idx]').forEach(el => {
    el.addEventListener('click', () => {
      const idx = parseInt(el.dataset.idx, 10);
      const row = items[idx];
      if (row) openDetail(row);
    });
  });
  const prev = $('#audit-prev');
  const next = $('#audit-next');
  if (prev) prev.onclick = async () => { AUDIT_FILTER.page--; await refreshAudit(); };
  if (next) next.onclick = async () => { AUDIT_FILTER.page++; await refreshAudit(); };
}

/** 筛选下拉的**选项**随范围变化 ⇒ 每次重绘时重建。
 *  ⚠️ 只重建 `<option>`，不重建 `<select>` 本身 —— 监听器挂在 select 上，
 *  换掉整个 select 就等于把监听器一起丢掉（点了不报错、就是不生效）。
 *  动作 / 资源两项只列**本范围内出现过**的（`present`）：列一个选出来必然
 *  空白的选项，看起来就像功能坏了。 */
function paintFilterOptions() {
  const st = AUDIT_STATS || {};
  const fill = (id, items, valueOf, labelOf, keep) => {
    const sel = $(id);
    if (!sel) return;
    sel.innerHTML = '<option value="">全部</option>' + items.map(x => {
      const v = valueOf(x);
      return `<option value="${escapeHtml(v)}">${escapeHtml(labelOf(x))}</option>`;
    }).join('');
    sel.value = keep || '';
  };
  fill('#audit-flt-user', st.actors || [],
    a => a.userId || '', a => `${a.displayName || a.username || a.userId}`, AUDIT_FILTER.userId);
  fill('#audit-flt-action', (st.actions || []).filter(x => x.present),
    x => x.action, x => `${x.label}`, AUDIT_FILTER.action);
  fill('#audit-flt-target', (st.targetTypes || []).filter(x => x.present),
    x => x.type, x => `${x.label}`, AUDIT_FILTER.targetType);
}

/** 更新筛选按钮上的激活条件计数徽标（折叠时也能看到有几条筛选在生效）。 */
function paintFilterToggle() {
  const count = activeFilterCount();
  const badge = $('#audit-flt-count');
  if (badge) {
    badge.textContent = String(count);
    badge.style.display = count > 0 ? '' : 'none';
  }
}

/** 重绘**数据区**（不动筛选栏，见文件头第 2 条）。 */
export function paintAudit() {
  paintFilterToggle();
  paintKpi();
  paintFilterOptions();
  paintActors();
  paintList();
}

/** 重新取数并只重绘数据区；同时把地址栏同步成当前筛选（可复制、可收藏）。 */
export async function refreshAudit() {
  try {
    setAUDIT_PAGE(await API.auditLogs(auditQuery()));
    /* 概览与列表**必须落在同一个范围**，否则会出现「计数按一个口径、列表按另一个」
       的自相矛盾页面。两边都**不发 `scope`** ⇒ 都落在后端的同一个缺省值（当前账本）上。 */
    setAUDIT_STATS(await API.auditOverview({}));
    paintAudit();
    syncRoute(true);
  } catch (err) { handleError(err); }
}

export function renderAudit(view) {
  const hasFilter = activeFilterCount() > 0;
  view.innerHTML = `
    <div class="audit-toolbar">
      <button class="btn sm" id="audit-flt-toggle" aria-expanded="${hasFilter}">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 5h18l-7 8v6l-4 2v-8L3 5z"/></svg>
        筛选
        <span class="badge" id="audit-flt-count" ${hasFilter ? '' : 'style="display:none"'}>${activeFilterCount()}</span>
      </button>
    </div>

    <div class="filter-bar" id="audit-flt-bar" ${hasFilter ? '' : 'style="display:none"'}>
      <div class="audit-flt-selects">
        <div class="field compact">
          <label>操作人</label>
          <select class="select" id="audit-flt-user"><option value="">全部</option></select>
        </div>
        <div class="field compact">
          <label>动作</label>
          <select class="select" id="audit-flt-action"><option value="">全部</option></select>
        </div>
        <div class="field compact">
          <label>资源</label>
          <select class="select" id="audit-flt-target"><option value="">全部</option></select>
        </div>
      </div>
      <div class="audit-flt-dates">
        <div class="field compact">
          <label>开始</label>
          <input class="input" id="audit-flt-from" type="date">
        </div>
        <span class="audit-flt-dash">-</span>
        <div class="field compact">
          <label>结束</label>
          <input class="input" id="audit-flt-to" type="date">
        </div>
      </div>
      <div class="audit-flt-search">
        <div class="field" style="flex:1;min-width:0">
          <label>关键词</label>
          <input class="input" id="audit-flt-q" placeholder="摘要 / 接口路径 / 目标 id">
        </div>
        <button class="btn" id="audit-flt-reset">重置</button>
      </div>
    </div>

    <div id="audit-kpi"></div>
    <div id="audit-actors"></div>
    <div id="audit-list" class="card" style="padding:0"></div>
  `;

  /* 筛选栏折叠 / 展开：点一下切显示。有激活条件时初始展开，否则折叠。 */
  $('#audit-flt-toggle').addEventListener('click', () => {
    const bar = $('#audit-flt-bar');
    const hidden = bar.style.display === 'none';
    bar.style.display = hidden ? '' : 'none';
    $('#audit-flt-toggle').setAttribute('aria-expanded', String(hidden));
  });

  $('#audit-flt-from').value = AUDIT_FILTER.from;
  $('#audit-flt-to').value = AUDIT_FILTER.to;
  $('#audit-flt-q').value = AUDIT_FILTER.q;

  ['audit-flt-user', 'audit-flt-action', 'audit-flt-target'].forEach(id => {
    $('#' + id).addEventListener('change', async () => {
      AUDIT_FILTER.userId = $('#audit-flt-user').value;
      AUDIT_FILTER.action = $('#audit-flt-action').value;
      AUDIT_FILTER.targetType = $('#audit-flt-target').value;
      AUDIT_FILTER.page = 0;
      await refreshAudit();
    });
  });
  ['audit-flt-from', 'audit-flt-to', 'audit-flt-q'].forEach(id => {
    $('#' + id).addEventListener('input', debounce(async () => {
      AUDIT_FILTER.from = $('#audit-flt-from').value;
      AUDIT_FILTER.to = $('#audit-flt-to').value;
      AUDIT_FILTER.q = $('#audit-flt-q').value.trim();
      AUDIT_FILTER.page = 0;
      await refreshAudit();
    }, 220));
  });
  $('#audit-flt-reset').addEventListener('click', async () => {
    resetAuditFilter();
    $('#audit-flt-user').value = '';
    $('#audit-flt-action').value = '';
    $('#audit-flt-target').value = '';
    $('#audit-flt-from').value = '';
    $('#audit-flt-to').value = '';
    $('#audit-flt-q').value = '';
    await refreshAudit();
  });

  paintAudit();
}
