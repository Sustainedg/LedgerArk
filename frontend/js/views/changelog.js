/* ============================================================
 * 版本历史页（设置 → 系统设置 → 系统信息 → 「版本历史」按钮）
 * ------------------------------------------------------------
 * 每一版**改了什么**，由新到旧列出来。数据来自后端
 * `GET /api/meta/version-history`（真相源 = `backend/app/core/changelog.py`）——
 * 前端**不存副本**：版本号与变更记录必须同源，否则「当前版本」与
 * 「最新一条记录」会各自漂移，而且不报错（见该模块开头的说明）。
 *
 * 为什么是**独立页面**而不是设置中心的一个标签：
 *   · 它只读、而且会长（一版几十条），挤在设置标签的面板里要一层套一层地滚；
 *   · 从「系统信息」卡片点进来，返回要回的是**系统设置那一个标签**，
 *     独立页面的返回语义才明确（同 asset-detail 等二级页，返回入口都在左上角）。
 *
 * 🚨 **本文件里不许出现裸 `#锚点` 链接**（如 `<a href="#ver-0.02">`）。
 * 这是一个 hash 路由的单页应用，改 `location.hash` 会被 router.js 当成
 * **换页**：`#ver-0.02` 解出来是个不存在的视图，直接把人弹回总览 ——
 * 而且不报错。要跳转就用 `data-ver-jump` + `scrollIntoView()`（见下）。
 * ============================================================ */
import { API } from '../core/api.js';
import { escapeHtml } from '../core/dom.js';
import { navTo } from '../core/router.js';

/* 上一次取到的载荷。进页面取一次、本会话内再进不重发 —— 版本记录在一次
   发布周期里是常量。整页刷新（F5）会重新构造模块，自然重新取一遍。 */
let DATA = null;

export async function loadChangelog() {
  DATA = await API.versionHistory();
}

/** 「当前版本尚未登记变更记录」的提示 —— 发版时忘了往 changelog.py 加一条。
 *
 *  刻意做成**显式提示而不是报错**：那是开发期的记账疏忽，不该让设置页打不开；
 *  但也绝不能静默 —— 那会让人以为「这一版什么也没改」。 */
function unreleasedNotice(d) {
  if (d.currentReleased !== false) return '';
  return `
    <div class="notice warn" style="margin-bottom:14px">
      <strong>当前版本 ${escapeHtml(d.current)} 尚未登记变更记录。</strong>
      页面里最新的一条是 ${escapeHtml((d.releases[0] || {}).label || '（无）')}。
      发版时请在 <code>backend/app/core/changelog.py</code> 的 <code>RELEASES</code>
      最前面补一条，再改 <code>core/version.py</code> 的版本号。
    </div>`;
}

/** 顶部的一行版本跳转（版本多于一条时才出现）。
 *
 *  ⚠️ 用 `<button>` + `scrollIntoView()` 而不是 `<a href="#ver-x">`：见文件开头
 *  那段「不许出现裸 #锚点」的说明。 */
function versionIndex(releases) {
  if (releases.length < 2) return '';
  return `<div class="ver-index">
    ${releases.map(r => `<button class="chip" data-ver-jump="ver-${escapeHtml(r.version)}">
      ${escapeHtml(r.label)}<span class="muted">${escapeHtml(r.date || '')}</span></button>`).join('')}
  </div>`;
}

/** 一版里各类变更的条数（如 `新增 26 · 修复 6`），顺序照后端给的类型目录。 */
function statsLine(r, types) {
  const n = {};
  for (const c of r.changes || []) n[c.type] = (n[c.type] || 0) + 1;
  return types.filter(t => n[t.v]).map(t => `${escapeHtml(t.lbl)} ${n[t.v]}`).join(' · ');
}

/** 一条版本的正文：各类变更**分组**列出（新增一组、修复一组…）。
 *
 *  分组而不是照原始顺序平铺：一版的条目是混着写的（先内核、再模块、最后修复），
 *  平铺着看很难一眼数出「这一版到底修了几个问题」。组内仍保持声明顺序 ——
 *  那是作者按重要性排的。 */
function groupsHTML(r, types) {
  const byType = new Map(types.map(t => [t.v, []]));
  const unknown = [];
  for (const c of r.changes || []) {
    (byType.has(c.type) ? byType.get(c.type) : unknown).push(c);
  }
  if (unknown.length) {
    /* 类型目录由后端下发（`types`），这里出现了目录外的键 ⇒ 后端加了类型但
       忘了往 CHANGE_TYPES 里登记。不吞掉、不猜中文名，原样列在「其他」里。 */
    byType.set('__other__', unknown);
  }

  const sections = [...byType.entries()]
    .filter(([, items]) => items.length)
    .map(([key, items]) => {
      const meta = types.find(t => t.v === key);
      const lbl = meta ? meta.lbl : '其他';
      const cls = meta ? `ver-t ${key}` : 'ver-t';
      return `<div class="ver-grp">
        <div class="ver-grp-h">
          <span class="${cls}">${escapeHtml(lbl)}</span>
          <span class="muted small">${items.length} 项</span>
        </div>
        <ul class="ver-list">
          ${items.map(c => `<li>${escapeHtml(c.text)}</li>`).join('')}
        </ul>
      </div>`;
    })
    .join('');

  return sections || '<div class="muted small">这一版没有登记任何变更条目。</div>';
}

/** 一条版本（`<details>`：最新一条默认展开，历史版本折叠着，点标题展开）。 */
function releaseHTML(r, i, types, current) {
  const isCurrent = r.version === current.version;
  const stats = statsLine(r, types);
  return `
    <details class="card ver" id="ver-${escapeHtml(r.version)}" ${i === 0 ? 'open' : ''}>
      <summary class="ver-sum">
        <span class="ver-tag">${escapeHtml(r.label)}</span>
        <span class="ver-sum-main">
          <span class="ver-title">${escapeHtml(r.title || '未命名版本')}</span>
          ${isCurrent ? '<span class="badge accent">当前版本</span>' : ''}
        </span>
        <span class="ver-sum-sub muted small">
          ${escapeHtml(r.date || '')}${stats ? ` · ${stats}` : ''}
        </span>
      </summary>
      ${r.summary ? `<div class="ver-summary muted">${escapeHtml(r.summary)}</div>` : ''}
      ${groupsHTML(r, types)}
    </details>`;
}

export function renderChangelog(view) {
  const d = DATA;
  if (!d) { view.innerHTML = '<div class="empty">加载中…</div>'; return; }

  const releases = d.releases || [];
  const types = d.types || [];

  view.innerHTML = `
    <div class="between" style="margin-bottom:10px">
      <button class="btn sm" data-ver-back>← 返回系统设置</button>
      <span class="muted small">当前版本 <strong>${escapeHtml(d.current || '—')}</strong></span>
    </div>
    ${unreleasedNotice(d)}
    <div style="font-weight:700;font-size:18px">版本历史</div>
    <div class="muted small" style="margin-top:4px;line-height:1.8">
      每一版改了什么。版本号与这份记录同源于后端的
      <code>core/version.py</code> 与 <code>core/changelog.py</code>，界面上不另存一份。
      ${releases.length ? `共 ${releases.length} 个版本。` : ''}
    </div>
    ${versionIndex(releases)}
    <div class="ver-body">
      ${releases.length
        ? releases.map((r, i) => releaseHTML(r, i, types, d)).join('')
        : '<div class="empty">还没有任何版本记录。</div>'}
    </div>`;

  /* 事件绑定：本页只有一个返回按钮与（可选的）版本跳转，直接就地挂监听，
     不进 `actions/` 注册表 —— 那套是给「全局/多视图共用」的动作准备的。 */
  const back = view.querySelector('[data-ver-back]');
  if (back) {
    /* 返回到「系统设置」那个标签：显式指定 tab，不依赖「用户是从哪进来的」——
       本页可以被收藏、可以刷新、可以粘贴给别的会话，历史栈未必有上一页。 */
    back.addEventListener('click', () => navTo('settings', { tab: 'storage' }));
  }
  view.querySelectorAll('[data-ver-jump]').forEach(btn => {
    btn.addEventListener('click', () => {
      /* 用 getElementById 而不是 `querySelector('#…')`：id 里带版本号的点
         （`ver-0.01`），直接拼进选择器要转义，漏转义就是一个静默的不跳转。 */
      const el = document.getElementById(btn.dataset.verJump);
      if (!el) return;
      el.open = true;
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  });
}
