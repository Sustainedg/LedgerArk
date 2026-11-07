/* ============================================================
 * 系统架构只读页（设置 → 系统设置 → 系统信息 → 「系统架构」）
 * ------------------------------------------------------------
 * 正文**只来自** `GET /api/meta/architecture/{docId}` 的服务端渲染结果：
 * 前端不读 `/docs/...`、不解析 Markdown、不保存正文副本。清单接口只取一次，
 * 正文每次切标签都重新取（后端 `no-store`），所以改了 `docs/架构/` 后刷新即新。
 *
 * 与版本历史页同一套「独立二级页」做法：入口来自系统信息卡片的真链接，
 * 返回落回 `#/settings/storage`。本页不是侧栏菜单项（catalog 里 hidden）。
 *
 * 🚨 不允许出现裸 `#锚点` 链接：hash 路由会把 `#/arch...` 当成换页。
 *    Markdown 目录用按钮 + scrollIntoView（见 bindOutline）。
 * ============================================================ */
import { API } from '../core/api.js';
import { escapeHtml } from '../core/dom.js';
import { navTo } from '../core/router.js';

let DATA = null;         // 清单（documents[]），只来自后端
let LIST_ERROR = null;
let ACTIVE = 'overview';
let GEN = 0;             // 丢弃过期正文响应（快速切标签时）

const STATUS_LABEL = {
  available: '可用',
  missing: '暂缺',
  unavailable: '不可用',
  too_large: '过大',
};

export async function loadArchitectureList() {
  try {
    DATA = await API.architectureDocs();
    LIST_ERROR = null;
  } catch (err) {
    LIST_ERROR = err;
  }
}

function badge(status) {
  const cls = status === 'available' ? 'accent' : 'warn';
  return `<span class="badge ${cls}">${escapeHtml(STATUS_LABEL[status] || status)}</span>`;
}

function shell(docs) {
  const tabs = docs.map(d => `
    <button type="button" data-arch-tab="${escapeHtml(d.id)}"
      class="${d.id === ACTIVE ? 'active' : ''}">
      ${escapeHtml(d.title)}
      ${d.status !== 'available' ? `<span class="badge warn">${escapeHtml(STATUS_LABEL[d.status] || d.status)}</span>` : ''}
    </button>`).join('');

  return `
    <div class="between" style="margin-bottom:10px">
      <button class="btn sm" data-arch-back>← 返回系统设置</button>
      <span class="muted small">内容直接来自 <code>docs/架构/</code> · 文档更新后刷新即最新</span>
    </div>
    <div style="font-weight:700;font-size:18px">系统架构</div>
    <div class="muted small" style="margin-top:4px;line-height:1.8">
      五份架构资料的服务端同源渲染。只读展示，不提供编辑、上传或下载。
    </div>
    <div class="tabs arch-tabs" role="tablist" style="margin:14px 0 12px;overflow-x:auto">
      ${tabs}
    </div>
    <div class="card arch-card" data-arch-body>
      <div class="empty">加载中…</div>
    </div>`;
}

function retryShell() {
  return `
    <div class="between" style="margin-bottom:10px">
      <button class="btn sm" data-arch-back>← 返回系统设置</button>
    </div>
    <div class="card">
      <div class="notice warn">
        <strong>架构文档清单加载失败。</strong>
        ${escapeHtml(LIST_ERROR?.message || '请稍后重试')}
      </div>
      <button class="btn sm" data-arch-retry>重试</button>
    </div>`;
}

function renderDetail(body, doc) {
  if (doc.status !== 'available') {
    body.innerHTML = `
      <div class="card-h"><h3>${escapeHtml(doc.title)}</h3>${badge(doc.status)}</div>
      <div class="notice warn" data-arch-status="${escapeHtml(doc.status)}">
        ${escapeHtml(doc.message || '该文档暂不可用')}
      </div>`;
    return;
  }

  if (doc.kind === 'html') {
    body.innerHTML = `
      <div class="card-h"><h3>${escapeHtml(doc.title)}</h3>${badge(doc.status)}</div>
      <div class="muted small" style="margin-bottom:10px">架构图在隔离的沙箱中展示，页内锚点可跳转。</div>
      <div class="arch-frame-wrap">
        <iframe class="arch-frame" title="可视化架构图" sandbox=""
          referrerpolicy="no-referrer" loading="lazy"></iframe>
      </div>`;
    const frame = body.querySelector('iframe.arch-frame');
    /* 只把服务端返回的 html 原样赋给 srcdoc —— 不允许前端改写 / 拼接。 */
    if (frame) frame.srcdoc = doc.html || '';
    return;
  }

  const outline = (doc.outline || []).filter(i => i.level <= 3);
  const outlineHTML = outline.length ? `
    <nav class="arch-outline" aria-label="文档目录">
      <div class="arch-outline-title">目录</div>
      ${outline.map(i => `<button type="button" class="arch-outline-item"
        data-arch-jump="${escapeHtml(i.anchor)}"
        style="padding-left:${Math.max(0, (i.level - 2) * 12)}px">${escapeHtml(i.text || '（无标题）')}</button>`).join('')}
    </nav>` : '';

  body.innerHTML = `
    <div class="card-h"><h3>${escapeHtml(doc.title)}</h3>${badge(doc.status)}</div>
    <div class="arch-doc-layout ${outline.length ? 'has-outline' : ''}">
      ${outlineHTML}
      <div class="md-body arch-md" data-arch-content>${doc.html || ''}</div>
    </div>`;
}

function bind(view) {
  const back = view.querySelector('[data-arch-back]');
  if (back) back.addEventListener('click', () => navTo('settings', { tab: 'storage' }));

  const retry = view.querySelector('[data-arch-retry]');
  if (retry) retry.addEventListener('click', async () => {
    await loadArchitectureList();
    await renderArchitecture(view);
  });

  view.querySelectorAll('[data-arch-tab]').forEach(btn => {
    btn.addEventListener('click', async () => {
      if (btn.dataset.archTab === ACTIVE) return;
      ACTIVE = btn.dataset.archTab;
      await renderArchitecture(view);
    });
  });

  view.querySelectorAll('[data-arch-jump]').forEach(btn => {
    btn.addEventListener('click', () => {
      const el = document.getElementById(btn.dataset.archJump);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  });
}

export async function renderArchitecture(view) {
  const gen = ++GEN;
  if (LIST_ERROR) {
    view.innerHTML = retryShell();
    bind(view);
    return;
  }
  if (!DATA) {
    view.innerHTML = '<div class="empty">加载中…</div>';
    return;
  }

  const docs = DATA.documents || [];
  if (!docs.some(d => d.id === ACTIVE)) ACTIVE = docs[0]?.id || 'overview';
  view.innerHTML = shell(docs);
  bind(view);

  const body = view.querySelector('[data-arch-body]');
  if (!body) return;
  body.innerHTML = '<div class="empty">加载中…</div>';

  let doc;
  try {
    doc = await API.architectureDoc(ACTIVE);
  } catch (err) {
    if (gen !== GEN) return;
    body.innerHTML = `<div class="notice warn">该文档暂不可用：${escapeHtml(err.message || '请求失败')}</div>`;
    return;
  }
  if (gen !== GEN) return;       // 用户已经切到别的标签：丢弃这份过期响应
  renderDetail(body, doc);
}
